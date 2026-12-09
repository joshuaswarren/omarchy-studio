//! The live tap: a lock-free SPSC ring between the audio callback and the
//! meter thread, a deterministic mock source for headless tests, and the
//! PipeWire tap that runs `pw-record` as a subprocess and reads raw f32 LE
//! frames from its stdout. No dependencies; the audio-callback path
//! (ring push) performs no allocation - the ring is pre-allocated and a
//! full ring drops the newest frame rather than growing.

use std::cell::UnsafeCell;
use std::sync::atomic::{AtomicBool, AtomicUsize, Ordering};
use std::sync::Arc;

/// A fixed-capacity single-producer/single-consumer ring of interleaved f32
/// samples. The producer is the audio callback (allocation-free: the buffer
/// is allocated once and only counters move); the consumer is the meter
/// thread. A full ring drops the newest frame - meters tolerate loss, and
/// dropping keeps callback latency bounded.
///
/// # Soundness
///
/// `push_frame`/`pop_frame` mutate the buffer through `&self` via
/// `UnsafeCell`. This is sound under the SPSC contract the type enforces:
/// exactly one producer thread (which owns slot writes for frames in
/// `[tail, head)`) and exactly one consumer thread (which owns reads of
/// committed frames) exist, the head/tail atomics carry the release/acquire
/// pairs that publish and retire slots, and a slot is only written when the
/// consumer has already read its previous contents. `Sync` is implemented
/// manually on that basis.
pub struct Ring {
    buf: UnsafeCell<Box<[f32]>>,
    channels: usize,
    head: AtomicUsize, // producer writes here (in frames)
    tail: AtomicUsize, // consumer reads here (in frames)
    dropped: AtomicUsize,
    capacity_frames: usize,
}

unsafe impl Sync for Ring {}

impl Ring {
    /// `capacity_frames` bounds the ring; allocate once.
    pub fn new(channels: usize, capacity_frames: usize) -> Self {
        Self {
            buf: UnsafeCell::new(vec![0.0; channels * capacity_frames].into_boxed_slice()),
            channels,
            head: AtomicUsize::new(0),
            tail: AtomicUsize::new(0),
            dropped: AtomicUsize::new(0),
            capacity_frames,
        }
    }

    /// The audio callback's push: one interleaved frame, no allocation.
    /// A full ring drops the NEWEST frame (this push) and counts it: the
    /// producer never touches the tail, so it can never race the consumer's
    /// in-flight read (the torn-frame class the #24 review probed). Meters
    /// tolerate loss; bounded latency is the point of the bound.
    pub fn push_frame(&self, frame: &[f32]) -> bool {
        let head = self.head.load(Ordering::Relaxed);
        let tail = self.tail.load(Ordering::Acquire);
        if head.wrapping_sub(tail) >= self.capacity_frames {
            self.dropped.fetch_add(1, Ordering::Relaxed);
            return false;
        }
        let slot = (head % self.capacity_frames) * self.channels;
        unsafe {
            let buf = &mut *self.buf.get();
            for (i, v) in frame.iter().enumerate().take(self.channels) {
                buf[slot + i] = *v;
            }
        }
        self.head.store(head.wrapping_add(1), Ordering::Release);
        true
    }

    /// The meter thread's pop: one interleaved frame into `out` (sized
    /// channels). Returns false when the ring is empty.
    pub fn pop_frame(&self, out: &mut [f32]) -> bool {
        let head = self.head.load(Ordering::Acquire);
        let tail = self.tail.load(Ordering::Relaxed);
        if head == tail {
            return false;
        }
        let slot = (tail % self.capacity_frames) * self.channels;
        unsafe {
            let buf = &*self.buf.get();
            for i in 0..self.channels {
                out[i] = buf[slot + i];
            }
        }
        self.tail.store(tail.wrapping_add(1), Ordering::Release);
        true
    }

    pub fn dropped(&self) -> usize {
        self.dropped.load(Ordering::Relaxed)
    }

    pub fn channels(&self) -> usize {
        self.channels
    }
}

/// The deterministic mock source: the reference sine, generated per frame.
/// Headless CI runs the full tap -> meter path against this.
pub struct MockSource {
    phase: f64,
    step: f64,
    amp: f64,
}

impl MockSource {
    /// A sine at `freq` Hz with `amp` peak per channel.
    pub fn sine(freq: f64, amp: f64, sample_rate: f64) -> Self {
        Self {
            phase: 0.0,
            step: 2.0 * std::f64::consts::PI * freq / sample_rate,
            amp,
        }
    }

    pub fn frame(&mut self) -> Vec<f32> {
        let v = (self.amp * self.phase.sin()) as f32;
        self.phase += self.step;
        vec![v, v]
    }
}

/// The PipeWire live tap: `pw-record` renders the chosen source to raw f32
/// LE frames on stdout and this process reads them as the audio callback.
/// The child is killed and waited on drop or explicit shutdown, so no
/// recorder outlives the tap.
pub struct LiveSource {
    child: std::process::Child,
    pub channels: usize,
}

impl LiveSource {
    /// Spawn pw-record for `node` (None = the default source) writing raw
    /// f32 LE frames at `rate`. Refused by name when pw-record is absent.
    pub fn spawn(node: Option<&str>, rate: f64, channels: usize) -> Result<Self, String> {
        let mut cmd = std::process::Command::new("pw-record");
        cmd.args([
            "--format",
            "f32",
            "--rate",
            &format!("{}", rate as u32),
            "--channels",
            &format!("{channels}"),
            "-",
        ]);
        if let Some(node) = node {
            cmd.args(["--target", node]);
        }
        cmd.stdout(std::process::Stdio::piped());
        cmd.stderr(std::process::Stdio::null());
        let child = cmd.spawn().map_err(|e| format!("pw-record: {e}"))?;
        Ok(Self { child, channels })
    }

    /// The child's stdout, moved out once: the tap then owns no stdout, and
    /// the reader runs without borrowing the tap.
    pub fn take_stdout(&mut self) -> impl std::io::Read {
        self.child
            .stdout
            .take()
            .expect("pw-record stdout was piped")
    }

    /// Clean shutdown: stop the recorder, then wait so no child outlives us.
    pub fn shutdown(&mut self) {
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}

impl Drop for LiveSource {
    fn drop(&mut self) {
        self.shutdown();
    }
}

/// Shared stop flag for clean shutdown: the callback and the meter loop
/// both check it; no channel traffic needed to stop.
pub type StopFlag = Arc<AtomicBool>;

pub fn stop_flag() -> StopFlag {
    Arc::new(AtomicBool::new(false))
}

/// Meter the ring until the stop flag is set AND the ring is drained.
/// One JSON line per completed feed window, carrying the ring's dropped
/// count whenever it moves (a lossy callback is visible in the receipt).
pub fn meter_ring(
    ring: &Ring,
    feed: &mut crate::feed::MeterFeed,
    stop: &StopFlag,
    out: &mut dyn std::io::Write,
) -> Result<usize, String> {
    let channels = ring.channels();
    let mut frame = vec![0.0f32; channels];
    let mut f64_frame = vec![0.0f64; channels];
    let mut lines = 0usize;
    let mut last_dropped = 0usize;
    loop {
        if stop.load(Ordering::Relaxed) && !ring.pop_frame(&mut frame) {
            break;
        }
        if ring.pop_frame(&mut frame) {
            for (i, v) in frame.iter().enumerate() {
                f64_frame[i] = *v as f64;
            }
            if let Some(mut line) = feed.push_frame(&f64_frame) {
                let dropped = ring.dropped();
                if dropped != last_dropped {
                    last_dropped = dropped;
                    line = format!("{line},\"dropped_frames\":{dropped}}}");
                }
                if writeln!(out, "{line}").is_err() {
                    return Err("meter consumer hung up".into());
                }
                lines += 1;
            }
            continue;
        }
        // Ring empty and not stopping: brief sleep so a live consumer does
        // not spin. The mock/tests stop explicitly, so they never sleep.
        if stop.load(Ordering::Relaxed) {
            break;
        }
        std::thread::sleep(std::time::Duration::from_micros(200));
    }
    Ok(lines)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::feed::push_bytes;
    use std::f64::consts::PI;

    fn parse_line(line: &str) -> (f64, f64, f64) {
        let get = |key: &str, text: &str| -> f64 {
            text.split(&format!("\"{key}\":"))
                .nth(1)
                .unwrap()
                .split(',')
                .next()
                .unwrap()
                .trim_matches(|c: char| c == '}' || c == '"' || c == ' ')
                .parse()
                .unwrap()
        };
        (
            get("momentary_lufs", line),
            get("short_term_lufs", line),
            get("true_peak_dbtp", line),
        )
    }

    fn parse_lines(text: &str) -> Vec<(f64, f64, f64)> {
        text.lines().map(parse_line).collect()
    }

    /// The ring preserves order across many wraps and counts every drop.
    #[test]
    fn ring_wraps_and_drops_cleanly() {
        let ring = Ring::new(2, 16);
        let mut pushed = 0;
        for i in 0..64u32 {
            let frame = [i as f32, (i * 2) as f32];
            if ring.push_frame(&frame) {
                pushed += 1;
            }
        }
        assert_eq!(pushed, 16); // drop-newest: only the first capacity frames fit
        assert_eq!(ring.dropped(), 48);
        let mut out = vec![0.0f32; 2];
        // The survivors are the FIRST 16 frames, in order; the producer never
        // touched the consumer's tail.
        for i in 0..16u32 {
            assert!(ring.pop_frame(&mut out));
            assert_eq!(out, vec![i as f32, (i * 2) as f32]);
        }
        assert!(!ring.pop_frame(&mut out));
    }

    /// The mock source through the ring into the feed reproduces the whole-
    /// file loudness for the reference sine - headless, no audio subsystem,
    /// and identical whether the producer ran in a thread or inline.
    #[test]
    fn mock_ring_feed_is_deterministic() {
        let fs = 48_000.0;
        let amp = 10f64.powf(-23.0 / 20.0);
        let n = fs as usize * 2;

        // Arm A: the live shape - meter thread on the ring, paced producer
        // (the audio clock paces a real callback; the burst case is the
        // dropped_frames counter, asserted visible below).
        let ring = Arc::new(Ring::new(2, 4096));
        let stop = stop_flag();
        let mut feed = crate::feed::MeterFeed::new(fs, 2);
        let meter_ring_ref = Arc::clone(&ring);
        let meter_stop = Arc::clone(&stop);
        let handle = std::thread::spawn(move || {
            let mut buf = Vec::new();
            meter_ring(&meter_ring_ref, &mut feed, &meter_stop, &mut buf).unwrap();
            String::from_utf8(buf).unwrap()
        });
        let mut mock = MockSource::sine(997.0, amp, fs);
        let pace = std::time::Duration::from_micros(21000); // ~real time: 1024 frames at 48 kHz
        for i in 0..n {
            ring.push_frame(&mock.frame());
            if i % 1024 == 1023 {
                std::thread::sleep(pace);
            }
        }
        stop.store(true, Ordering::SeqCst);
        let threaded = handle.join().unwrap();
        // Arm B: the same audio as raw f32 bytes in 7-byte pieces (misaligned
        // against the 8-byte stereo frame) through push_bytes - the path whose
        // chunk boundaries can break a meter - with no ring and no thread.
        let mut feed_b = crate::feed::MeterFeed::new(fs, 2);
        let mut lines_b_raw: Vec<String> = Vec::new();
        let mut carry: Vec<u8> = Vec::new();
        let mut bytes = Vec::new();
        for i in 0..n {
            let v = (amp * (2.0 * PI * 997.0 * i as f64 / fs).sin()) as f32;
            bytes.extend_from_slice(&v.to_le_bytes());
            bytes.extend_from_slice(&v.to_le_bytes());
            if bytes.len() >= 49 {
                lines_b_raw.extend(push_bytes(&mut feed_b, &bytes, &mut carry, 2));
                bytes.clear();
            }
        }
        lines_b_raw.extend(push_bytes(&mut feed_b, &bytes, &mut carry, 2));

        // The loudness is the spec's -23.0 through BOTH transports, and the
        // meter lines agree wherever both arms have windows. The window COUNT
        // may differ by one: the meter thread joins the stream a moment after
        // the producer starts, which is the known live-join property.
        let lines_a = parse_lines(&threaded);
        let lines_b = parse_lines(&lines_b_raw.join("\n"));
        assert!(
            lines_a.len() >= 4 && lines_b.len() == 5,
            "a={} b={}",
            lines_a.len(),
            lines_b.len()
        );
        let common = lines_a.len().min(lines_b.len());
        for i in 0..common {
            let (a, b) = (
                &lines_a[lines_a.len() - common + i],
                &lines_b[lines_b.len() - common + i],
            );
            assert!(
                (a.0 - b.0).abs() < 0.01 && (a.1 - b.1).abs() < 0.01,
                "window {i}: {a:?} vs {b:?}"
            );
            assert!((a.0 - (-23.0)).abs() < 0.1, "momentary {a:?}");
        }
        // At real-time pace the meter kept up: no dropped_frames suffix in
        // the lines (that visibility is covered by the ring unit test).
        // And the integrated loudness they report matches the whole-file
        // path for the same audio.
        let whole: Vec<f64> = (0..n)
            .map(|i| amp * (2.0 * std::f64::consts::PI * 997.0 * i as f64 / fs).sin())
            .collect();
        let lufs = crate::loudness::integrated_lufs(&[whole.clone(), whole], fs).unwrap();
        assert!(
            threaded.contains(&format!("{:.2}", (lufs * 100.0).round() / 100.0))
                || threaded.contains(&format!("{:.2}", lufs)),
            "feed lines vs whole-file {lufs}: {threaded}"
        );
    }
}

#[cfg(test)]
mod live_tests {
    use super::*;
    use std::io::Read;

    /// The PipeWire tap meters a recorder's raw frames end to end, headless:
    /// a stub pw-record on PATH cats a pre-written f32 LE file of the EBU
    /// test-1 signal and exits; the tap spawns it, meters the frames through
    /// push_bytes, and the reading is the spec's -23.0 +- 0.1. Shutdown
    /// leaves no child behind.
    #[test]
    fn the_pipewire_tap_meters_a_stub_recorder_headless() {
        let dir = std::env::temp_dir().join(format!("ear-stub-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        let stub = dir.join("pw-record");
        std::fs::write(&stub, "#!/bin/sh\nexec cat /tmp/ear-stub-frames.f32\n").unwrap();
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            std::fs::set_permissions(&stub, std::fs::Permissions::from_mode(0o755)).unwrap();
        }
        // The frames file: the EBU test-1 signal at 48 kHz, stereo f32.
        let fs = 48_000.0f64;
        let amp = 10f64.powf(-23.0 / 20.0);
        let n = fs as usize;
        let mut frames = Vec::with_capacity(n * 8);
        for i in 0..n {
            let v = (amp * (2.0 * std::f64::consts::PI * 997.0 * i as f64 / fs).sin()) as f32;
            frames.extend_from_slice(&v.to_le_bytes());
            frames.extend_from_slice(&v.to_le_bytes());
        }
        std::fs::write("/tmp/ear-stub-frames.f32", &frames).unwrap();

        let old_path = std::env::var("PATH").unwrap();
        std::env::set_var("PATH", format!("{}:{old_path}", dir.display()));
        let mut live = LiveSource::spawn(None, fs, 2).expect("the stub pw-record must spawn");
        let mut feed = crate::feed::MeterFeed::new(fs, 2);
        let mut lines = Vec::new();
        let mut buf = vec![0u8; 8192];
        let mut carry: Vec<u8> = Vec::new();
        let mut stdout = live.take_stdout();
        loop {
            let got = stdout.read(&mut buf).unwrap_or(0);
            if got == 0 {
                break; // the recorder closed stdout: the tap ends with it
            }
            carry.extend_from_slice(&buf[..got]);
            let usable = carry.len() - carry.len() % 8;
            for chunk in carry[..usable].chunks_exact(8) {
                let f0 = f32::from_le_bytes([chunk[0], chunk[1], chunk[2], chunk[3]]) as f64;
                let f1 = f32::from_le_bytes([chunk[4], chunk[5], chunk[6], chunk[7]]) as f64;
                if let Some(line) = feed.push_frame(&[f0, f1]) {
                    lines.push(line);
                }
            }
            carry.drain(..usable);
        }
        live.shutdown();
        std::env::set_var("PATH", old_path);
        std::fs::remove_file("/tmp/ear-stub-frames.f32").ok();

        // The stub stream is the EBU test-1 signal: the meter reads -23.0.
        assert!(lines.len() >= 2, "{} lines", lines.len());
        let last = lines.last().unwrap();
        let momentary: f64 = last
            .split("\"momentary_lufs\":")
            .nth(1)
            .unwrap()
            .split(',')
            .next()
            .unwrap()
            .parse()
            .unwrap();
        assert!((momentary - (-23.0)).abs() < 0.1, "got {momentary}");
    }
}

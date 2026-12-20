//! End-to-end tests of the omarchy-studio-ear binary: the file report, the
//! stdin `serve` feed, and argument handling. They run the built binary, so
//! they cover what the unit tests cannot: exit status, stdout versus stderr,
//! chunk-split input, a consumer that hangs up, and flags with no value.

use std::io::{BufRead, BufReader, Write};
use std::path::PathBuf;
use std::process::{Command, Stdio};

const BIN: &str = env!("CARGO_BIN_EXE_omarchy-studio-ear");

struct Scratch(PathBuf);

impl Scratch {
    fn new(tag: &str) -> Self {
        let dir = std::env::temp_dir().join(format!("ear-cli-{tag}-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        Scratch(dir)
    }
    fn path(&self, name: &str) -> PathBuf {
        self.0.join(name)
    }
}

impl Drop for Scratch {
    fn drop(&mut self) {
        let _ = std::fs::remove_dir_all(&self.0);
    }
}

fn sine(channels: usize, seconds: f64, amp: f32) -> Vec<f32> {
    let frames = (48_000.0 * seconds) as usize;
    let mut out = Vec::with_capacity(frames * channels);
    for n in 0..frames {
        let s = amp * (2.0 * std::f64::consts::PI * 1000.0 * n as f64 / 48_000.0).sin() as f32;
        for _ in 0..channels {
            out.push(s);
        }
    }
    out
}

fn pcm_bytes(samples: &[f32]) -> Vec<u8> {
    samples.iter().flat_map(|s| s.to_le_bytes()).collect()
}

fn f32_wav(channels: u16, samples: &[f32]) -> Vec<u8> {
    let data = samples.len() * 4;
    let mut b = Vec::with_capacity(44 + data);
    b.extend_from_slice(b"RIFF");
    b.extend_from_slice(&(36 + data as u32).to_le_bytes());
    b.extend_from_slice(b"WAVEfmt ");
    b.extend_from_slice(&16u32.to_le_bytes());
    b.extend_from_slice(&3u16.to_le_bytes());
    b.extend_from_slice(&channels.to_le_bytes());
    b.extend_from_slice(&48_000u32.to_le_bytes());
    b.extend_from_slice(&(48_000 * 4 * channels as u32).to_le_bytes());
    b.extend_from_slice(&(4 * channels).to_le_bytes());
    b.extend_from_slice(&32u16.to_le_bytes());
    b.extend_from_slice(b"data");
    b.extend_from_slice(&(data as u32).to_le_bytes());
    for s in samples {
        b.extend_from_slice(&s.to_le_bytes());
    }
    b
}

struct Out {
    ok: bool,
    code: Option<i32>,
    stdout: String,
    stderr: String,
}

fn run(args: &[&str]) -> Out {
    let o = Command::new(BIN)
        .args(args)
        .stdin(Stdio::null())
        .output()
        .unwrap();
    Out {
        ok: o.status.success(),
        code: o.status.code(),
        stdout: String::from_utf8_lossy(&o.stdout).into_owned(),
        stderr: String::from_utf8_lossy(&o.stderr).into_owned(),
    }
}

/// Run `serve`, writing `input` in pieces of `chunk` bytes (0 = one write).
fn serve(args: &[&str], input: &[u8], chunk: usize) -> Out {
    let mut child = Command::new(BIN)
        .arg("serve")
        .args(args)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .unwrap();
    let mut stdin = child.stdin.take().unwrap();
    let data = input.to_vec();
    let writer = std::thread::spawn(move || {
        let step = if chunk == 0 { data.len().max(1) } else { chunk };
        for piece in data.chunks(step) {
            if stdin.write_all(piece).is_err() {
                break;
            }
        }
    });
    let o = child.wait_with_output().unwrap();
    writer.join().unwrap();
    Out {
        ok: o.status.success(),
        code: o.status.code(),
        stdout: String::from_utf8_lossy(&o.stdout).into_owned(),
        stderr: String::from_utf8_lossy(&o.stderr).into_owned(),
    }
}

fn field(line: &str, key: &str) -> f64 {
    let at = line
        .find(&format!("\"{key}\":"))
        .unwrap_or_else(|| panic!("no {key} in {line}"));
    let rest = &line[at + key.len() + 3..];
    let end = rest.find([',', '}']).unwrap();
    rest[..end]
        .parse()
        .unwrap_or_else(|_| panic!("{key} is not a number in {line}"))
}

fn assert_clean_error(out: &Out, needle: &str) {
    assert!(!out.ok, "expected failure, stdout: {}", out.stdout);
    assert_ne!(
        out.code,
        Some(101),
        "panicked instead of a clean error: {}",
        out.stderr
    );
    assert!(
        !out.stderr.contains("panicked"),
        "panic text: {}",
        out.stderr
    );
    assert!(
        out.stderr.contains(needle),
        "stderr lacks {needle:?}: {}",
        out.stderr
    );
}

// ---- file mode ------------------------------------------------------------

#[test]
fn file_report_scales_6_02_db_per_doubling_and_peaks_at_the_amplitude() {
    let dir = Scratch::new("file");
    let quiet = dir.path("quiet.wav");
    let loud = dir.path("loud.wav");
    std::fs::write(&quiet, f32_wav(2, &sine(2, 3.0, 0.1))).unwrap();
    std::fs::write(&loud, f32_wav(2, &sine(2, 3.0, 0.2))).unwrap();
    let q = run(&[quiet.to_str().unwrap()]);
    let l = run(&[loud.to_str().unwrap()]);
    assert!(q.ok && l.ok, "{} {}", q.stderr, l.stderr);
    assert_eq!(q.stdout.lines().count(), 1, "one JSON line");
    let delta = field(l.stdout.trim(), "lufs_i") - field(q.stdout.trim(), "lufs_i");
    assert!(
        (delta - 6.02).abs() < 0.02,
        "doubling the amplitude moved LUFS-I by {delta}"
    );
    let tp = field(l.stdout.trim(), "true_peak_dbtp");
    assert!(
        (tp - (-13.98)).abs() < 0.2,
        "0.2 amplitude is -13.98 dBFS, got {tp} dBTP"
    );
    assert_eq!(field(l.stdout.trim(), "channels"), 2.0);
    assert_eq!(field(l.stdout.trim(), "sample_rate"), 48_000.0);
    assert_eq!(field(l.stdout.trim(), "seconds"), 3.0);
    assert!((field(l.stdout.trim(), "stereo_correlation") - 1.0).abs() < 1e-6);
}

#[test]
fn identical_channels_read_3_db_louder_than_one_channel() {
    let dir = Scratch::new("mono");
    let mono = dir.path("mono.wav");
    let stereo = dir.path("stereo.wav");
    std::fs::write(&mono, f32_wav(1, &sine(1, 3.0, 0.1))).unwrap();
    std::fs::write(&stereo, f32_wav(2, &sine(2, 3.0, 0.1))).unwrap();
    let m = run(&[mono.to_str().unwrap()]);
    let s = run(&[stereo.to_str().unwrap()]);
    let delta = field(s.stdout.trim(), "lufs_i") - field(m.stdout.trim(), "lufs_i");
    assert!(
        (delta - 3.01).abs() < 0.02,
        "channel sum moved LUFS-I by {delta}"
    );
}

#[test]
fn silence_reports_null_loudness_and_peak_not_a_number() {
    let dir = Scratch::new("silent");
    let path = dir.path("silent.wav");
    std::fs::write(&path, f32_wav(2, &vec![0.0f32; 48_000 * 2 * 2])).unwrap();
    let out = run(&[path.to_str().unwrap()]);
    assert!(out.ok, "{}", out.stderr);
    assert!(out.stdout.contains("\"lufs_i\":null"), "{}", out.stdout);
    assert!(
        out.stdout.contains("\"true_peak_dbtp\":null"),
        "{}",
        out.stdout
    );
    assert!(
        !out.stdout.contains("NaN") && !out.stdout.contains("inf"),
        "{}",
        out.stdout
    );
}

#[test]
fn the_file_path_is_json_escaped_in_the_report() {
    let dir = Scratch::new("escape");
    let path = dir.path("a\u{1f}b\"c.wav");
    std::fs::write(&path, f32_wav(1, &sine(1, 1.0, 0.1))).unwrap();
    let out = run(&[path.to_str().unwrap()]);
    assert!(out.ok, "{}", out.stderr);
    assert!(out.stdout.contains("a\\u001fb\\\"c.wav"), "{}", out.stdout);
    assert!(
        !out.stdout.contains("\\u{"),
        "Rust Debug escape is not JSON: {}",
        out.stdout
    );
}

#[test]
fn file_mode_errors_are_clean_and_name_the_problem() {
    let dir = Scratch::new("errs");
    assert_clean_error(&run(&[]), "usage:");
    let missing = dir.path("nope.wav");
    assert_clean_error(&run(&[missing.to_str().unwrap()]), "nope.wav");
    let junk = dir.path("junk.wav");
    std::fs::write(&junk, b"not a wav file at all").unwrap();
    let out = run(&[junk.to_str().unwrap()]);
    assert!(
        !out.ok && !out.stderr.contains("panicked"),
        "{}",
        out.stderr
    );
    assert!(
        out.stdout.is_empty(),
        "no report for an unreadable file: {}",
        out.stdout
    );
}

// ---- serve mode ---------------------------------------------------------------

#[test]
fn serve_emits_one_line_per_400_ms_window_with_the_full_meter_set() {
    let input = pcm_bytes(&sine(2, 1.0, 0.1));
    let out = serve(&[], &input, 0);
    assert!(out.ok, "{}", out.stderr);
    let lines: Vec<&str> = out.stdout.lines().collect();
    assert_eq!(
        lines.len(),
        2,
        "1.0 s holds two closed 0.4 s windows: {}",
        out.stdout
    );
    assert!((field(lines[0], "t_s") - 0.4).abs() < 1e-9);
    assert!((field(lines[1], "t_s") - 0.8).abs() < 1e-9);
    for key in [
        "momentary_lufs",
        "short_term_lufs",
        "true_peak_dbtp",
        "spectrum_db",
        "stereo_correlation",
        "crest_db",
        "masking_pairs",
    ] {
        assert!(
            lines[0].contains(&format!("\"{key}\":")),
            "no {key} in {}",
            lines[0]
        );
    }
    assert!((field(lines[1], "stereo_correlation") - 1.0).abs() < 1e-6);
}

#[test]
fn serve_output_does_not_depend_on_how_stdin_is_chunked() {
    let input = pcm_bytes(&sine(2, 1.0, 0.1));
    let whole = serve(&[], &input, 0);
    // 7 and 1 byte pieces split every frame (8 bytes) mid-sample.
    for chunk in [7usize, 1, 4099] {
        let split = serve(&[], &input, chunk);
        assert!(split.ok, "{}", split.stderr);
        assert_eq!(
            split.stdout, whole.stdout,
            "chunk size {chunk} changed the meter lines"
        );
    }
}

#[test]
fn a_trailing_partial_frame_is_ignored_not_an_error() {
    let mut input = pcm_bytes(&sine(2, 1.0, 0.1));
    let whole = serve(&[], &input, 0);
    input.extend_from_slice(&[0x12, 0x34, 0x56]);
    let out = serve(&[], &input, 0);
    assert!(out.ok, "{}", out.stderr);
    assert_eq!(out.stdout, whole.stdout);
}

#[test]
fn serve_mono_reads_a_one_channel_stream() {
    let input = pcm_bytes(&sine(1, 1.0, 0.1));
    let out = serve(&["--channels", "1"], &input, 0);
    assert!(out.ok, "{}", out.stderr);
    assert_eq!(out.stdout.lines().count(), 2);
}

#[test]
fn serve_ends_quietly_when_the_meter_consumer_hangs_up() {
    let mut child = Command::new(BIN)
        .arg("serve")
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .unwrap();
    let mut stdin = child.stdin.take().unwrap();
    let feeder = std::thread::spawn(move || {
        let second = pcm_bytes(&sine(2, 1.0, 0.1));
        // Up to 30 s of audio; the child must stop reading long before that.
        for _ in 0..30 {
            if stdin.write_all(&second).is_err() {
                return true;
            }
        }
        false
    });
    let mut first = String::new();
    {
        let mut reader = BufReader::new(child.stdout.take().unwrap());
        reader.read_line(&mut first).unwrap();
    }
    assert!(first.contains("\"t_s\":0.400"), "{first}");
    let out = child.wait_with_output().unwrap();
    assert!(
        out.status.success(),
        "stderr: {}",
        String::from_utf8_lossy(&out.stderr)
    );
    assert!(
        feeder.join().unwrap(),
        "the child kept reading stdin after its consumer left"
    );
}

// ---- argument handling -------------------------------------------------------------

#[test]
fn serve_refuses_unsupported_options_with_a_clean_error() {
    assert_clean_error(
        &serve(&["--channels", "3"], b"", 0),
        "channels must be 1 or 2",
    );
    assert_clean_error(
        &serve(&["--channels", "0"], b"", 0),
        "channels must be 1 or 2",
    );
    assert_clean_error(&serve(&["--rate", "44100"], b"", 0), "48000");
    assert_clean_error(&serve(&["--bogus"], b"", 0), "unknown argument --bogus");
    assert_clean_error(&serve(&["--rate", "fast"], b"", 0), "--rate");
    assert_clean_error(&serve(&["--channels", "two"], b"", 0), "--channels");
}

#[test]
fn serve_flags_with_no_value_are_a_clean_error_not_a_panic() {
    assert_clean_error(&serve(&["--rate"], b"", 0), "--rate needs a value");
    assert_clean_error(&serve(&["--channels"], b"", 0), "--channels needs a value");
}

#[test]
fn tap_refuses_bad_options_before_it_starts_a_recorder() {
    assert_clean_error(&run(&["tap", "--channels", "5"]), "channels must be 1 or 2");
    assert_clean_error(&run(&["tap", "--rate", "96000"]), "48000");
    assert_clean_error(&run(&["tap", "--bogus"]), "unknown tap argument --bogus");
    assert_clean_error(&run(&["tap", "--node"]), "--node needs a value");
    assert_clean_error(&run(&["tap", "--rate"]), "--rate needs a value");
    assert_clean_error(&run(&["tap", "--channels"]), "--channels needs a value");
}

#[test]
fn the_controls_calibration_table_runs_green_from_the_cli() {
    let out = run(&["controls"]);
    assert!(out.ok, "{}", out.stderr);
    assert!(
        out.stdout.contains("controls passed: the meter finds what was planted"),
        "{}",
        out.stdout
    );
    assert!(!out.stdout.contains("FAIL"), "{}", out.stdout);
    assert_clean_error(&run(&["controls", "--bogus"]), "controls takes no arguments");
}

#[test]
fn analyze_and_dspgate_flags_with_no_value_stay_clean_errors() {
    assert_clean_error(&run(&["analyze", "--endpoint"]), "--endpoint needs a value");
    assert_clean_error(&run(&["analyze"]), "analyze needs a WAV path");
    assert_clean_error(
        &run(&["dspgate", "--peak-limit"]),
        "--peak-limit needs a value",
    );
    assert_clean_error(&run(&["dspgate"]), "dspgate needs a render directory");
}

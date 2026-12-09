//! The ear CLI. Three modes:
//!
//! - `omarchy-studio-ear <file.wav>`: one WAV in, one JSON line out with the
//!   gated integrated loudness, the 4x true peak, the whole-file 31-band
//!   spectrum, stereo correlation, crest factor and masking pairs.
//! - `omarchy-studio-ear serve --rate 48000 --channels 2`: raw f32 LE
//!   interleaved PCM frames on stdin, one JSON meter line per 400 ms window
//!   (momentary, 3 s short-term, window true peak, the same spectrum /
//!   correlation / crest / masking set per window) on stdout. Filter state
//!   persists across chunks, so the feed meters a live stream the same way
//!   the file path meters it whole.
//! - `omarchy-studio-ear tap [--node NAME]`: the PipeWire live tap - spawns
//!   `pw-record --raw` for the source, pushes its frames through the SPSC
//!   ring from a reader thread, and meters from the ring on this thread
//!   until the recorder closes. The ring is load-bearing here: it decouples
//!   the reader from the meter so a slow meter drops into the ring's
//!   counted-loss policy instead of stalling the recorder.

use std::io::{Read, Write};
use std::sync::atomic::Ordering;

fn parse_frame_bytes(
    feed: &mut omarchy_studio_ear::feed::MeterFeed,
    bytes: &[u8],
    carry: &mut Vec<u8>,
    frame: &mut [f64],
    channels: usize,
    out: &mut impl Write,
) -> Result<(), String> {
    let frame_bytes = channels * 4;
    carry.extend_from_slice(bytes);
    let usable = carry.len() - carry.len() % frame_bytes;
    for chunk in carry[..usable].chunks_exact(frame_bytes) {
        for (i, sample_bytes) in chunk.chunks_exact(4).enumerate() {
            frame[i] = f32::from_le_bytes([
                sample_bytes[0],
                sample_bytes[1],
                sample_bytes[2],
                sample_bytes[3],
            ]) as f64;
        }
        if let Some(line) = feed.push_frame(frame) {
            if writeln!(out, "{line}").is_err() {
                return Err("meter consumer hung up".into());
            }
        }
    }
    carry.drain(..usable);
    Ok(())
}

fn serve(rate: f64, channels: usize) -> Result<(), String> {
    let mut feed = omarchy_studio_ear::feed::MeterFeed::new(rate, channels);
    let mut stdin = std::io::stdin().lock();
    let mut buf = vec![0u8; 8192];
    let mut carry: Vec<u8> = Vec::new();
    let mut frame = vec![0.0f64; channels];
    let out = std::io::stdout();
    let mut out = out.lock();
    loop {
        let got = stdin.read(&mut buf).map_err(|e| e.to_string())?;
        if got == 0 {
            break;
        }
        if parse_frame_bytes(
            &mut feed,
            &buf[..got],
            &mut carry,
            &mut frame,
            channels,
            &mut out,
        )
        .is_err()
        {
            // The meter consumer hung up; a live feed ends quietly.
            return Ok(());
        }
    }
    Ok(())
}

fn tap(node: Option<String>, rate: f64, channels: usize) -> Result<(), String> {
    let mut live = omarchy_studio_ear::tap::LiveSource::spawn(node.as_deref(), rate, channels)?;
    let ring = std::sync::Arc::new(omarchy_studio_ear::tap::Ring::new(channels, rate as usize));
    let stop = omarchy_studio_ear::tap::stop_flag();
    let ring_ref = std::sync::Arc::clone(&ring);
    let stop_ref = std::sync::Arc::clone(&stop);
    // The reader thread is the audio path: it pushes frames into the ring
    // (allocation-free) until the recorder closes its stdout, then sets the
    // stop flag so the meter drains and exits.
    let mut stdout = live.take_stdout();
    let reader = std::thread::spawn(move || {
        let mut buf = vec![0u8; 8192];
        let mut carry: Vec<u8> = Vec::new();
        let mut frame = vec![0.0f32; channels];
        loop {
            let got = match stdout.read(&mut buf) {
                Ok(0) => break,
                Err(e) => {
                    eprintln!("tap: read error {e}");
                    break;
                }
                Ok(n) => n,
            };
            carry.extend_from_slice(&buf[..got]);
            let usable = carry.len() - carry.len() % (channels * 4);
            for chunk in carry[..usable].chunks_exact(channels * 4) {
                for (i, sample_bytes) in chunk.chunks_exact(4).enumerate() {
                    frame[i] = f32::from_le_bytes([
                        sample_bytes[0],
                        sample_bytes[1],
                        sample_bytes[2],
                        sample_bytes[3],
                    ]);
                }
                ring_ref.push_frame(&frame);
            }
            carry.drain(..usable);
        }
        stop_ref.store(true, Ordering::SeqCst);
    });
    let mut feed = omarchy_studio_ear::feed::MeterFeed::new(rate, channels);
    let out = std::io::stdout();
    let mut out = out.lock();
    // A hung-up meter consumer (tap | head -n 2) ends the tap quietly, the
    // same way serve mode does; the recorder is shut down BEFORE the reader
    // joins, so an endless stream cannot block the reader's stdout read
    // forever (wFK's repro on #24).
    let result = match omarchy_studio_ear::tap::meter_ring(&ring, &mut feed, &stop, &mut out) {
        Err(e) if e.contains("hung up") => return Ok(()),
        other => other,
    };
    live.shutdown();
    reader.join().expect("the reader thread must not panic");
    result.map(|_| ())
}

fn main() -> Result<(), String> {
    let args: Vec<String> = std::env::args().skip(1).collect();
    if args.first().map(|a| a == "tap").unwrap_or(false) {
        let mut node: Option<String> = None;
        let mut rate = 48_000.0f64;
        let mut channels = 2usize;
        let mut at = 1usize;
        while at < args.len() {
            match args[at].as_str() {
                "--node" => {
                    node = Some(args[at + 1].clone());
                    at += 2;
                }
                "--rate" => {
                    rate = args[at + 1].parse().map_err(|e| format!("--rate: {e}"))?;
                    at += 2;
                }
                "--channels" => {
                    channels = args[at + 1]
                        .parse()
                        .map_err(|e| format!("--channels: {e}"))?;
                    at += 2;
                }
                other => return Err(format!("unknown tap argument {other}")),
            }
        }
        if channels != 1 && channels != 2 {
            return Err(format!("channels must be 1 or 2, got {channels}"));
        }
        if rate != 48_000.0 {
            return Err(format!("only 48000 Hz is supported, got {rate}"));
        }
        return tap(node, rate, channels);
    }
    if args.first().map(|a| a == "serve").unwrap_or(false) {
        let mut rate = 48_000.0f64;
        let mut channels = 2usize;
        let mut at = 1usize;
        while at < args.len() {
            match args[at].as_str() {
                "--rate" => {
                    rate = args[at + 1].parse().map_err(|e| format!("--rate: {e}"))?;
                    at += 2;
                }
                "--channels" => {
                    channels = args[at + 1]
                        .parse()
                        .map_err(|e| format!("--channels: {e}"))?;
                    at += 2;
                }
                other => return Err(format!("unknown argument {other}")),
            }
        }
        if channels != 1 && channels != 2 {
            return Err(format!("channels must be 1 or 2, got {channels}"));
        }
        if rate != 48_000.0 {
            return Err(format!("only 48000 Hz is supported, got {rate}"));
        }
        return serve(rate, channels);
    }
    let path = args.first().ok_or(
        "usage: omarchy-studio-ear <file.wav> | serve --rate R --channels C | tap [--node NAME]",
    )?;
    let bytes = std::fs::read(path).map_err(|e| format!("{path}: {e}"))?;
    let wav = omarchy_studio_ear::wav::parse_wav(&bytes)?;
    let lufs = omarchy_studio_ear::loudness::integrated_lufs(&wav.channels, wav.sample_rate);
    let tp = omarchy_studio_ear::peak::true_peak_dbtp(&wav.channels);
    let refs: Vec<&[f64]> = wav.channels.iter().map(Vec::as_slice).collect();
    let mut analyzer = omarchy_studio_ear::spectrum::Analyzer::new(32_768, wav.sample_rate);
    let levels = analyzer.band_levels_mean(&refs);
    let correlation = omarchy_studio_ear::measures::stereo_correlation(&refs);
    let crest = omarchy_studio_ear::measures::crest_db(&refs);
    let pairs = omarchy_studio_ear::spectrum::masking_pairs(&levels);
    let lufs = match lufs {
        Ok(v) => format!("{v:.2}"),
        Err(_) => "null".into(),
    };
    let tp = if tp.is_finite() {
        format!("{tp:.2}")
    } else {
        "null".into()
    };
    let spectrum_db: Vec<String> = levels
        .iter()
        .map(|l| l.map_or_else(|| "null".into(), |v| format!("{v:.2}")))
        .collect();
    let correlation = correlation.map_or_else(|| "null".into(), |v| format!("{v:.3}"));
    let crest = crest.map_or_else(|| "null".into(), |v| format!("{v:.2}"));
    let masking_pairs: Vec<String> = pairs
        .iter()
        .map(|p| {
            format!(
                "{{\"masker_hz\":{},\"masked_hz\":{},\"depth_db\":{:.2}}}",
                p.0, p.1, p.2
            )
        })
        .collect();
    println!(
        "{{\"file\":{:?},\"lufs_i\":{},\"true_peak_dbtp\":{},\"seconds\":{:.3},\"sample_rate\":{},\"channels\":{},\"spectrum_db\":[{}],\"stereo_correlation\":{},\"crest_db\":{},\"masking_pairs\":[{}]}}",
        path,
        lufs,
        tp,
        wav.seconds,
        wav.sample_rate,
        wav.channels.len(),
        spectrum_db.join(","),
        correlation,
        crest,
        masking_pairs.join(",")
    );
    Ok(())
}

//! The ear CLI. Two modes:
//!
//! - `omarchy-studio-ear <file.wav>`: one WAV in, one JSON line out with the
//!   gated integrated loudness and the 4x true peak.
//! - `omarchy-studio-ear serve --rate 48000 --channels 2`: raw f32 LE
//!   interleaved PCM frames on stdin, one JSON meter line per 400 ms window
//!   (momentary, 3 s short-term, window true peak) on stdout. Filter state
//!   persists across chunks, so the feed meters a live stream the same way
//!   the file path meters it whole.

use std::io::Read;

fn serve(rate: f64, channels: usize) -> Result<(), String> {
    let mut feed = omarchy_studio_ear::feed::MeterFeed::new(rate, channels);
    let mut stdin = std::io::stdin().lock();
    let frame_bytes = channels * 4;
    let mut buf = vec![0u8; frame_bytes.max(1) * 1024];
    let mut carry: Vec<u8> = Vec::new();
    let out = std::io::stdout();
    let mut out = out.lock();
    loop {
        let got = stdin.read(&mut buf).map_err(|e| e.to_string())?;
        if got == 0 {
            break;
        }
        carry.extend_from_slice(&buf[..got]);
        let usable = carry.len() - carry.len() % frame_bytes;
        for chunk in carry[..usable].chunks_exact(frame_bytes) {
            let mut frame = Vec::with_capacity(channels);
            for sample_bytes in chunk.chunks_exact(4) {
                frame.push(f32::from_le_bytes([
                    sample_bytes[0],
                    sample_bytes[1],
                    sample_bytes[2],
                    sample_bytes[3],
                ]) as f64);
            }
            if let Some(line) = feed.push_frame(&frame) {
                use std::io::Write;
                if writeln!(out, "{line}").is_err() {
                    // The meter consumer hung up; a live feed ends quietly.
                    return Ok(());
                }
            }
        }
        carry.drain(..usable);
    }
    Ok(())
}

fn main() -> Result<(), String> {
    let args: Vec<String> = std::env::args().skip(1).collect();
    if args.first().map(|a| a == "tap").unwrap_or(false) {
        let mut node: Option<String> = None;
        let mut rate = 48_000.0;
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
                    at += 1;
                }
                "--channels" => {
                    channels = args[at + 1]
                        .parse()
                        .map_err(|e| format!("--channels: {e}"))?;
                    at += 1;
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
        let mut live = omarchy_studio_ear::tap::LiveSource::spawn(node.as_deref(), rate, channels)?;
        let mut feed = omarchy_studio_ear::feed::MeterFeed::new(rate, channels);
        let mut out = std::io::stdout().lock();
        let mut buf = vec![0u8; 8192];
        let mut carry: Vec<u8> = Vec::new();
        let mut stdout = live.take_stdout();
        loop {
            let got = match stdout.read(&mut buf) {
                Ok(0) | Err(_) => break,
                Ok(n) => n,
            };
            carry.extend_from_slice(&buf[..got]);
            let usable = carry.len() - carry.len() % (channels * 4);
            for chunk in carry[..usable].chunks_exact(channels * 4) {
                let mut frame = Vec::with_capacity(channels);
                for sample_bytes in chunk.chunks_exact(4) {
                    frame.push(f32::from_le_bytes([
                        sample_bytes[0],
                        sample_bytes[1],
                        sample_bytes[2],
                        sample_bytes[3],
                    ]) as f64);
                }
                if let Some(line) = feed.push_frame(&frame) {
                    use std::io::Write;
                    if writeln!(out, "{line}").is_err() {
                        return Ok(()); // the meter consumer hung up
                    }
                }
            }
            carry.drain(..usable);
        }
        live.shutdown();
        return Ok(());
    }
    if args.first().map(|a| a == "serve").unwrap_or(false) {
        let mut rate = 48_000.0;
        let mut channels = 2usize;
        let mut at = 1usize;
        while at + 1 < args.len() {
            match args[at].as_str() {
                "--rate" => rate = args[at + 1].parse().map_err(|e| format!("--rate: {e}"))?,
                "--channels" => {
                    channels = args[at + 1]
                        .parse()
                        .map_err(|e| format!("--channels: {e}"))?
                }
                other => return Err(format!("unknown argument {other}")),
            }
            at += 2;
        }
        if channels != 1 && channels != 2 {
            return Err(format!("channels must be 1 or 2, got {channels}"));
        }
        if rate != 48_000.0 {
            return Err(format!("only 48000 Hz is supported, got {rate}"));
        }
        return serve(rate, channels);
    }
    let path = args
        .first()
        .ok_or("usage: omarchy-studio-ear <file.wav> | serve --rate R --channels C")?;
    let bytes = std::fs::read(path).map_err(|e| format!("{path}: {e}"))?;
    let wav = omarchy_studio_ear::wav::parse_wav(&bytes)?;
    let lufs = omarchy_studio_ear::loudness::integrated_lufs(&wav.channels, wav.sample_rate);
    let tp = omarchy_studio_ear::peak::true_peak_dbtp(&wav.channels);
    let lufs = match lufs {
        Ok(v) => format!("{v:.2}"),
        Err(_) => "null".into(),
    };
    let tp = if tp.is_finite() {
        format!("{tp:.2}")
    } else {
        "null".into()
    };
    println!(
        "{{\"file\":{:?},\"lufs_i\":{},\"true_peak_dbtp\":{},\"seconds\":{:.3},\"sample_rate\":{},\"channels\":{}}}",
        path, lufs, tp, wav.seconds, wav.sample_rate, wav.channels.len()
    );
    Ok(())
}

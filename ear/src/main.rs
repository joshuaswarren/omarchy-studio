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

fn serve(rate: f64, channels: usize) -> Result<(), String> {
    let mut feed = omarchy_studio_ear::feed::MeterFeed::new(rate, channels);
    let mut stdin = std::io::stdin().lock();
    let mut buf = vec![0u8; 8192];
    let mut carry: Vec<u8> = Vec::new();
    let out = std::io::stdout();
    let mut out = out.lock();
    loop {
        let got = stdin.read(&mut buf).map_err(|e| e.to_string())?;
        if got == 0 {
            break;
        }
        for line in
            omarchy_studio_ear::feed::push_bytes(&mut feed, &buf[..got], &mut carry, channels)
        {
            if writeln!(out, "{line}").is_err() {
                // The meter consumer hung up; a live feed ends quietly.
                return Ok(());
            }
        }
    }
    Ok(())
}

/// The PipeWire stream latency the tap asks for: `<frames>/<rate>` such as
/// `64/48000` (~1.3 ms), the same PIPEWIRE_LATENCY shape eurorack-omarchy
/// honors. Rejects anything else so a typo can never reach pw-record.
fn valid_latency(l: &str) -> bool {
    match l.split('/').collect::<Vec<_>>().as_slice() {
        [frames, rate] => [frames, rate].iter().all(|p| {
            !p.is_empty() && p.bytes().all(|b| b.is_ascii_digit()) && p.parse::<u32>().unwrap_or(0) > 0
        }),
        _ => false,
    }
}

fn tap(node: Option<String>, rate: f64, channels: usize, latency: Option<&str>) -> Result<(), String> {
    let mut live =
        omarchy_studio_ear::tap::LiveSource::spawn(node.as_deref(), rate, channels, latency)?;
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
            omarchy_studio_ear::feed::drain_frames(&mut carry, &buf[..got], &mut frame, |f| {
                ring_ref.push_frame(f);
            });
        }
        stop_ref.store(true, Ordering::SeqCst);
    });
    let mut feed = omarchy_studio_ear::feed::MeterFeed::new(rate, channels);
    let out = std::io::stdout();
    let mut out = out.lock();
    // A hung-up meter consumer (tap | head -n 2) ends the tap quietly, the
    // same way serve mode does; the recorder is shut down BEFORE the reader
    // joins, so an endless stream cannot block the reader's stdout read
    // forever (the #24 review repro).
    let result = match omarchy_studio_ear::tap::meter_ring(&ring, &mut feed, &stop, &mut out) {
        Err(e) if e.contains("hung up") => return Ok(()),
        other => other,
    };
    live.shutdown();
    reader.join().expect("the reader thread must not panic");
    result.map(|_| ())
}

fn flag_value<'a>(args: &'a [String], at: usize, flag: &str) -> Result<&'a str, String> {
    args.get(at + 1)
        .map(String::as_str)
        .ok_or_else(|| format!("{flag} needs a value"))
}

fn main() -> Result<(), String> {
    let args: Vec<String> = std::env::args().skip(1).collect();
    if args.first().map(|a| a == "tap").unwrap_or(false) {
        let mut node: Option<String> = None;
        let mut rate = 48_000.0f64;
        let mut channels = 2usize;
        let mut latency: Option<String> = None;
        let mut at = 1usize;
        while at < args.len() {
            match args[at].as_str() {
                "--node" => {
                    node = Some(flag_value(&args, at, "--node")?.to_string());
                    at += 2;
                }
                "--rate" => {
                    rate = flag_value(&args, at, "--rate")?
                        .parse()
                        .map_err(|e| format!("--rate: {e}"))?;
                    at += 2;
                }
                "--channels" => {
                    channels = flag_value(&args, at, "--channels")?
                        .parse()
                        .map_err(|e| format!("--channels: {e}"))?;
                    at += 2;
                }
                "--latency" => {
                    latency = Some(flag_value(&args, at, "--latency")?.to_string());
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
        if let Some(l) = &latency {
            if !valid_latency(l) {
                return Err(format!(
                    "--latency must be a PipeWire frames/rate like 64/48000, got {l}"
                ));
            }
        }
        return tap(node, rate, channels, latency.as_deref());
    }
    if args.first().map(|a| a == "serve").unwrap_or(false) {
        let mut rate = 48_000.0f64;
        let mut channels = 2usize;
        let mut at = 1usize;
        while at < args.len() {
            match args[at].as_str() {
                "--rate" => {
                    rate = flag_value(&args, at, "--rate")?
                        .parse()
                        .map_err(|e| format!("--rate: {e}"))?;
                    at += 2;
                }
                "--channels" => {
                    channels = flag_value(&args, at, "--channels")?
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
    if args.first().map(|a| a == "analyze").unwrap_or(false) {
        return analyze(&args[1..]);
    }
    if args.first().map(|a| a == "dspgate").unwrap_or(false) {
        return dspgate(&args[1..]);
    }
    if args.first().map(|a| a == "controls").unwrap_or(false) {
        if args.len() != 1 {
            return Err("controls takes no arguments".into());
        }
        // Known-answer calibration for the meters and gate B3.2: exit 0 when
        // every control passes, 1 otherwise (the sdsp-bus controls pattern).
        let code = omarchy_studio_ear::controls::main();
        if code == 0 {
            return Ok(());
        }
        return Err("controls: the meter failed its known-answer calibration".into());
    }
    let path = args.first().ok_or(
        "usage: omarchy-studio-ear <file.wav> | analyze <file.wav> [--endpoint URL] [--model M] [--prompt P] | dspgate <render-dir> [--peak-limit LINEAR] [--expect-hash SHA256] | controls | serve --rate R --channels C | tap [--node NAME] [--latency FRAMES/RATE]",
    )?;
    let bytes = std::fs::read(path).map_err(|e| format!("{path}: {e}"))?;
    let wav = omarchy_studio_ear::wav::parse_wav(&bytes)?;
    println!("{}", file_report(path, &wav));
    Ok(())
}

fn file_report(path: &str, wav: &omarchy_studio_ear::wav::Wav) -> String {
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
    format!(
        "{{\"file\":\"{}\",\"lufs_i\":{},\"true_peak_dbtp\":{},\"seconds\":{:.3},\"sample_rate\":{},\"channels\":{},\"spectrum_db\":[{}],\"stereo_correlation\":{},\"crest_db\":{},\"masking_pairs\":[{}]}}",
        omarchy_studio_ear::analyze::json_escape(path),
        lufs,
        tp,
        wav.seconds,
        wav.sample_rate,
        wav.channels.len(),
        spectrum_db.join(","),
        correlation,
        crest,
        masking_pairs.join(",")
    )
}

// `dspgate <render-dir>` is gate B3.2 for generated effects: the dir
// holds impulse/silence/noise/stress6db/sweep WAVs plus timing.txt
// (ns per 64-sample block). Prints the verdict JSON; exit 1 on fail.
// --peak-limit overrides the stress-render peak bound (linear FS,
// default 4.0 = +12 dBFS).
fn dspgate(args: &[String]) -> Result<(), String> {
    use omarchy_studio_ear::dspgate;
    let mut dir: Option<&str> = None;
    let mut peak_limit = dspgate::STRESS_MAX_PEAK;
    let mut expect_hash: Option<String> = None;
    let mut at = 0usize;
    while at < args.len() {
        match args[at].as_str() {
            "--peak-limit" => {
                peak_limit = args
                    .get(at + 1)
                    .ok_or("--peak-limit needs a value")?
                    .parse::<f64>()
                    .map_err(|e| format!("--peak-limit must be a linear FS number: {e}"))?;
                at += 2;
            }
            "--expect-hash" => {
                let h = args.get(at + 1).ok_or("--expect-hash needs a value")?;
                if h.len() != 64 || !h.chars().all(|c| c.is_ascii_hexdigit()) {
                    return Err("--expect-hash must be 64 lowercase hex digits (SHA-256)".into());
                }
                expect_hash = Some(h.to_lowercase());
                at += 2;
            }
            other if dir.is_none() => {
                dir = Some(other);
                at += 1;
            }
            other => return Err(format!("unknown dspgate argument {other}")),
        }
    }
    let dir = dir.ok_or("dspgate needs a render directory")?;
    let timing = std::fs::read_to_string(format!("{dir}/timing.txt"))
        .map_err(|e| format!("{dir}/timing.txt: {e}"))?;
    let (doc, pass) = dspgate::evaluate(
        dir,
        |name| std::fs::read(format!("{dir}/{name}")).map_err(|e| e.to_string()),
        &timing,
        peak_limit,
        expect_hash.as_deref(),
    );
    println!("{doc}");
    if pass {
        Ok(())
    } else {
        Err(format!("dspgate: {dir} failed the safety harness"))
    }
}

// `analyze <file.wav>` is the perceptual leg of issue #5: it runs the
// deterministic meter set locally, posts the WAV to an
// OpenAI-audio-compatible endpoint (Music Flamingo / Audio Flamingo 3
// served on omarchy-mlx, a GPU box, or omarchy-cluster) with a
// mix-critique prompt, and prints one JSON document with both halves.
// Defaults read OMARCHY_STUDIO_ANALYZE_URL / _MODEL so a studio host sets
// them once; a dead endpoint still yields the telemetry, with an `error`
// field and a non-zero exit.
fn analyze(args: &[String]) -> Result<(), String> {
    use omarchy_studio_ear::analyze;
    let mut path: Option<&str> = None;
    let mut endpoint = std::env::var("OMARCHY_STUDIO_ANALYZE_URL")
        .unwrap_or_else(|_| "http://127.0.0.1:8080/v1/chat/completions".into());
    let mut model = std::env::var("OMARCHY_STUDIO_ANALYZE_MODEL")
        .unwrap_or_else(|_| "music-flamingo".into());
    let mut prompt = analyze::DEFAULT_PROMPT.to_string();
    let mut at = 0usize;
    while at < args.len() {
        match args[at].as_str() {
            "--endpoint" => {
                endpoint = args.get(at + 1).ok_or("--endpoint needs a value")?.clone();
                at += 2;
            }
            "--model" => {
                model = args.get(at + 1).ok_or("--model needs a value")?.clone();
                at += 2;
            }
            "--prompt" => {
                prompt = args.get(at + 1).ok_or("--prompt needs a value")?.clone();
                at += 2;
            }
            other if path.is_none() => {
                path = Some(other);
                at += 1;
            }
            other => return Err(format!("unknown analyze argument {other}")),
        }
    }
    let path = path.ok_or("analyze needs a WAV path")?;
    let bytes = std::fs::read(path).map_err(|e| format!("{path}: {e}"))?;
    let wav = omarchy_studio_ear::wav::parse_wav(&bytes)?;
    let telemetry = file_report(path, &wav);
    let request = analyze::build_request(&model, &prompt, &bytes);
    let perceptual = match analyze::post_json(&endpoint, &request)
        .and_then(|resp| {
            analyze::extract_message_content(&resp)
                .ok_or_else(|| "no message content in response".to_string())
        }) {
        Ok(text) => {
            format!(
                "{{\"model\":\"{}\",\"endpoint\":\"{}\",\"text\":\"{}\"}}",
                analyze::json_escape(&model),
                analyze::json_escape(&endpoint),
                analyze::json_escape(&text)
            )
        }
        Err(e) => {
            eprintln!("analyze: {e}");
            format!(
                "{{\"model\":\"{}\",\"endpoint\":\"{}\",\"error\":\"{}\"}}",
                analyze::json_escape(&model),
                analyze::json_escape(&endpoint),
                analyze::json_escape(&e)
            )
        }
    };
    println!("{{\"telemetry\":{telemetry},\"perceptual\":{perceptual}}}");
    if perceptual.contains("\"error\"") {
        return Err("analyze: the model endpoint failed (telemetry still reported)".into());
    }
    Ok(())
}

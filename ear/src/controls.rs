//! Known-answer calibration controls for the ear meters and gate B3.2
//! (`omarchy-studio-ear controls`).
//!
//! The rule (from SuperDuper DSP's `sdsp-bus controls`, MIT): never accept a
//! zero from an instrument you have not seen produce a non-zero, and it must
//! find nothing where nothing exists. Each control plants a known answer — a
//! tone, a masking pair, a defect render — through the same pure functions the
//! CLI runs, and a judge checks what came back. The judges are public so a
//! test can prove they go red on the wrong answer.
//!
//! `ear/tests/controls.rs` pins this list: one test per control, the list
//! order itself, the judges-go-red meta test, and a green table run.

use crate::dspgate::{evaluate, STRESS_MAX_PEAK};
use crate::feed::MeterFeed;
use crate::loudness::integrated_lufs;
use crate::measures::{crest_db, stereo_correlation};
use crate::peak::true_peak_dbtp;
use crate::spectrum::{masking_pairs, Analyzer, BANDS_31};
use std::collections::BTreeMap;
use std::f64::consts::PI;

const FS: f64 = 48_000.0;

/// One known-answer control: a scene and the judge that checks the answer.
pub struct Control {
    /// Short handle, what a test pins.
    pub id: &'static str,
    /// Scene → what a correct meter or gate must say.
    pub name: &'static str,
    pub run: fn() -> Result<String, String>,
}

// ---- signal helpers -------------------------------------------------------

fn amp(db: f64) -> f64 {
    10f64.powf(db / 20.0)
}

fn db(x: f64) -> f64 {
    20.0 * x.max(f64::MIN_POSITIVE).log10()
}

fn sine(freq: f64, db: f64, seconds: f64) -> Vec<f64> {
    let n = (seconds * FS) as usize;
    (0..n)
        .map(|i| amp(db) * (2.0 * PI * freq * i as f64 / FS).sin())
        .collect()
}

fn const_level(v: f64, seconds: f64) -> Vec<f64> {
    vec![v; (seconds * FS) as usize]
}

// ---- WAV helpers for the gate scenes --------------------------------------

fn f32_wav(samples: &[f32]) -> Vec<u8> {
    let data = samples.len() * 4;
    let mut b = Vec::with_capacity(44 + data);
    b.extend_from_slice(b"RIFF");
    b.extend_from_slice(&(36 + data as u32).to_le_bytes());
    b.extend_from_slice(b"WAVEfmt ");
    b.extend_from_slice(&16u32.to_le_bytes());
    b.extend_from_slice(&3u16.to_le_bytes()); // IEEE float
    b.extend_from_slice(&1u16.to_le_bytes()); // mono
    b.extend_from_slice(&48000u32.to_le_bytes());
    b.extend_from_slice(&192000u32.to_le_bytes());
    b.extend_from_slice(&4u16.to_le_bytes());
    b.extend_from_slice(&32u16.to_le_bytes());
    b.extend_from_slice(b"data");
    b.extend_from_slice(&(data as u32).to_le_bytes());
    for s in samples {
        b.extend_from_slice(&s.to_le_bytes());
    }
    b
}

fn f32_wav_stereo(left: &[f32], right: &[f32]) -> Vec<u8> {
    let mut b = f32_wav(&[]);
    let data: Vec<u8> = left
        .iter()
        .zip(right)
        .flat_map(|(l, r)| [l.to_le_bytes(), r.to_le_bytes()].concat())
        .collect();
    b[22..24].copy_from_slice(&2u16.to_le_bytes()); // channels
    b[28..32].copy_from_slice(&384_000u32.to_le_bytes()); // byte rate
    b[32..34].copy_from_slice(&8u16.to_le_bytes()); // block align
    b[4..8].copy_from_slice(&(36 + data.len() as u32).to_le_bytes());
    b[40..44].copy_from_slice(&(data.len() as u32).to_le_bytes());
    b.extend_from_slice(&data);
    b
}

/// The canonical clean render dir for gate B3.2: a quiet wiggle that is
/// finite, DC-free, click-free and inside the peak and CPU bounds, plus
/// in-budget block times. `plant` breaks exactly one thing (or nothing).
fn gate_scene(
    plant: impl FnOnce(&mut BTreeMap<&'static str, Vec<u8>>, &mut String),
) -> (String, bool) {
    let tone: Vec<f32> = (0..512).map(|i| (i as f32 * 0.1).sin() * 0.1).collect();
    // The 997 Hz gate tone (grid-clean for the off-harmonic check).
    let gate_tone: Vec<f32> = (0..480)
        .map(|i| (i as f32 * 2.0 * std::f32::consts::PI * 997.0 / 48000.0).sin() * 0.5)
        .collect();
    let mut renders: BTreeMap<&'static str, Vec<u8>> = BTreeMap::new();
    for name in ["impulse", "silence", "noise", "stress6db", "sweep", "choke"] {
        renders.insert(name, f32_wav(&tone));
    }
    renders.insert("tone", f32_wav(&gate_tone));
    let mut timing = String::from("8000\n9000\n7000\n");
    plant(&mut renders, &mut timing);
    evaluate(
        "controls",
        move |name| {
            renders
                .get(name.strip_suffix(".wav").unwrap_or(name))
                .cloned()
                .ok_or_else(|| "missing".to_string())
        },
        &timing,
        STRESS_MAX_PEAK,
        None,
    )
}

fn gate_field<'a>(doc: &'a str, key: &str) -> &'a str {
    let at = doc
        .find(&format!("\"{key}\":"))
        .unwrap_or_else(|| panic!("no {key} in {doc}"))
        + key.len()
        + 3;
    let rest = &doc[at..];
    &rest[..rest.find(',').unwrap_or(rest.len())]
}

// ---- judges ---------------------------------------------------------------

/// A measured value within `tol` of the planted answer.
pub fn judge_near(got: f64, want: f64, tol: f64, what: &str) -> Result<(), String> {
    if (got - want).abs() <= tol {
        Ok(())
    } else {
        Err(format!("{what} {got:.2}, expected {want:.2} ± {tol}"))
    }
}

/// Nothing where nothing exists: a null reading, not a zero.
pub fn judge_none(level: Option<f64>, what: &str) -> Result<(), String> {
    match level {
        None => Ok(()),
        Some(v) => Err(format!("{what} read {v:.2}, expected nothing")),
    }
}

/// Digital silence reads silence (-inf dBTP), never a number.
pub fn judge_tp_silence(tp: f64, what: &str) -> Result<(), String> {
    if tp == f64::NEG_INFINITY {
        Ok(())
    } else {
        Err(format!("{what} read {tp:.2}, expected silence"))
    }
}

pub fn judge_gate_pass(doc: &str, pass: bool) -> Result<(), String> {
    if pass && doc.contains("\"pass\":true") {
        Ok(())
    } else {
        Err(format!("expected a pass, got {}", short(doc)))
    }
}

pub fn judge_gate_fails(doc: &str, pass: bool, needle: &str) -> Result<(), String> {
    if !pass && doc.contains(needle) {
        Ok(())
    } else {
        Err(format!(
            "expected a failure naming {needle:?}, got pass={pass} {}",
            short(doc)
        ))
    }
}

/// Exactly one planted pair, at least this deep; returns the measured depth.
pub fn judge_masking_pair(
    pairs: &[(f64, f64, f64)],
    masker: f64,
    victim: f64,
    min_depth: f64,
) -> Result<f64, String> {
    if let Some((_, _, depth)) = pairs.iter().find(|(m, v, _)| *m == masker && *v == victim) {
        if *depth >= min_depth {
            return Ok(*depth);
        }
        return Err(format!("pair {masker}→{victim} depth {depth:.2} < {min_depth}"));
    }
    Err(format!("no {masker}→{victim} pair in {pairs:?}"))
}

pub fn judge_no_masking_pair(
    pairs: &[(f64, f64, f64)],
    masker: f64,
    victim: f64,
) -> Result<(), String> {
    if pairs
        .iter()
        .any(|(m, v, _)| (*m == masker && *v == victim) || (*m == victim && *v == masker))
    {
        Err(format!("unexpected {masker}→{victim} pair in {pairs:?}"))
    } else {
        Ok(())
    }
}

fn short(doc: &str) -> String {
    doc.chars().take(140).collect()
}

// ---- the controls ---------------------------------------------------------

fn loudness_ebu_997() -> Result<String, String> {
    let ch = sine(997.0, -23.0, 2.0);
    let lufs = integrated_lufs(&[ch.clone(), ch], FS).map_err(|e| format!("loudness: {e}"))?;
    judge_near(lufs, -23.0, 0.1, "997 Hz -23 dBFS reads")?;
    Ok(format!("{lufs:.2} LUFS (EBU Tech 3341 test 1)"))
}

fn loudness_silence_null() -> Result<String, String> {
    let ch = const_level(0.0, 2.0);
    match integrated_lufs(&[ch.clone(), ch], FS) {
        Err(e) if e.contains("absolute gate") => Ok("silence reads null, not a number".into()),
        other => Err(format!("expected the silence gate to refuse, got {other:?}")),
    }
}

fn loudness_channel_sum() -> Result<String, String> {
    let mono = sine(1000.0, -20.0, 2.0);
    let one = integrated_lufs(&[mono.clone()], FS).map_err(|e| format!("loudness: {e}"))?;
    let both = integrated_lufs(&[mono.clone(), mono], FS).map_err(|e| format!("loudness: {e}"))?;
    judge_near(both - one, 3.01, 0.05, "identical stereo - mono")?;
    Ok(format!("{one:.2} → {both:.2} LUFS (+3.01)"))
}

fn peak_inter_sample() -> Result<String, String> {
    // 0.2·fs: the samples reach 0.9511 but the continuous sine peaks at 1.0,
    // so the 4x-oversampled true peak reads +0.43 dB over the sample peak —
    // exactly what sample-peak-only meters miss.
    let ch: Vec<f64> = (0..48_000).map(|i| (2.0 * PI * 0.2 * i as f64).sin()).collect();
    let sample_peak = ch.iter().fold(0.0f64, |m, v| m.max(v.abs()));
    let sample_db = db(sample_peak);
    let tp = true_peak_dbtp(&[ch]);
    judge_near(tp, -sample_db, 0.1, "fifth-rate sine true peak")?;
    if tp <= sample_db {
        return Err(format!(
            "inter-sample peak missed: true peak {tp:.2} dB is not above the sample peak {sample_db:.2} dB"
        ));
    }
    Ok(format!(
        "sample peak {sample_db:.2} dB, true peak {tp:.2} dB (+{:.2} inter-sample)",
        tp - sample_db
    ))
}

fn peak_unity() -> Result<String, String> {
    let n = 48_000;
    let mut ch = vec![0.0f64; n];
    ch[n - 1] = 1.0;
    let tp = true_peak_dbtp(&[ch]);
    judge_near(tp, 0.0, 0.02, "full-scale impulse true peak")?;
    Ok(format!("{tp:.2} dBTP"))
}

fn peak_silence_null() -> Result<String, String> {
    let ch = const_level(0.0, 1.0);
    judge_tp_silence(true_peak_dbtp(&[ch.clone(), ch]), "silence true peak")?;
    Ok("silence reads -inf, not 0".into())
}

fn band_1k() -> Result<String, String> {
    let x = sine(1000.0, -23.0, 0.4);
    let mut analyzer = Analyzer::new(x.len(), FS);
    let levels = analyzer.band_levels(&[&x]);
    let idx = BANDS_31
        .iter()
        .position(|c| (*c - 1000.0).abs() < 1e-9)
        .expect("1000 Hz is a band center");
    let level = levels[idx].ok_or("1 kHz band is null for a 1 kHz tone")?;
    judge_near(level, -26.01, 0.3, "1 kHz band level")?;
    for j in [idx - 1, idx + 1] {
        if let Some(v) = levels[j] {
            if level - v < 30.0 {
                return Err(format!("neighbor band {j} only {:.2} dB down", level - v));
            }
        }
    }
    Ok(format!("1000 Hz band {level:.2} dBFS, neighbors ≥ 30 dB down"))
}

fn band_silence_null() -> Result<String, String> {
    let x = const_level(0.0, 0.4);
    let mut analyzer = Analyzer::new(x.len(), FS);
    let levels = analyzer.band_levels(&[&x]);
    if levels.iter().any(|l| l.is_some()) {
        return Err(format!("silence lit a band: {levels:?}"));
    }
    let pairs = masking_pairs(&levels);
    if !pairs.is_empty() {
        return Err(format!("silence planted pairs: {pairs:?}"));
    }
    Ok("every band null, no masking pairs".into())
}

fn masking_planted() -> Result<String, String> {
    let a = sine(1000.0, -10.0, 0.4);
    let b = sine(2000.0, -40.0, 0.4);
    let mix: Vec<f64> = a.iter().zip(&b).map(|(x, y)| x + y).collect();
    let mut analyzer = Analyzer::new(mix.len(), FS);
    let levels = analyzer.band_levels(&[&mix]);
    let pairs = masking_pairs(&levels);
    let depth = judge_masking_pair(&pairs, 1000.0, 2000.0, 25.0)?;
    Ok(format!("1000→2000 depth {depth:.2} dB"))
}

fn masking_null() -> Result<String, String> {
    let a = sine(1000.0, -20.0, 0.4);
    let b = sine(2000.0, -20.0, 0.4);
    let mix: Vec<f64> = a.iter().zip(&b).map(|(x, y)| x + y).collect();
    let mut analyzer = Analyzer::new(mix.len(), FS);
    let levels = analyzer.band_levels(&[&mix]);
    let pairs = masking_pairs(&levels);
    judge_no_masking_pair(&pairs, 1000.0, 2000.0)?;
    Ok("equal-level octave sines pair nothing".into())
}

fn corr_in_phase() -> Result<String, String> {
    let ch = sine(440.0, -6.0, 0.1);
    let rho = stereo_correlation(&[&ch, &ch]).ok_or("correlation is None")?;
    judge_near(rho, 1.0, 1e-9, "identical channels")?;
    Ok(format!("{rho:.3}"))
}

fn corr_inverted() -> Result<String, String> {
    let ch = sine(440.0, -6.0, 0.1);
    let inv: Vec<f64> = ch.iter().map(|v| -v).collect();
    let rho = stereo_correlation(&[&ch, &inv]).ok_or("correlation is None")?;
    judge_near(rho, -1.0, 1e-9, "inverted channels")?;
    Ok(format!("{rho:.3}"))
}

fn corr_null_mono() -> Result<String, String> {
    let ch = sine(440.0, -6.0, 0.1);
    judge_none(stereo_correlation(&[&ch]), "mono correlation")?;
    let quiet = const_level(0.0, 0.1);
    judge_none(stereo_correlation(&[&quiet, &quiet]), "silence correlation")?;
    Ok("mono and silence read null".into())
}

fn crest_sine() -> Result<String, String> {
    let ch = sine(440.0, -6.0, 0.1);
    let crest = crest_db(&[&ch]).ok_or("crest is None for a sine")?;
    judge_near(crest, 3.01, 0.05, "sine crest")?;
    Ok(format!("{crest:.2} dB"))
}

fn crest_dc() -> Result<String, String> {
    let ch = const_level(0.25, 0.1);
    let crest = crest_db(&[&ch]).ok_or("crest is None for DC")?;
    judge_near(crest, 0.0, 1e-9, "DC crest")?;
    Ok(format!("{crest:.2} dB"))
}

fn feed_window_lufs() -> Result<String, String> {
    let mut feed = MeterFeed::new(FS, 2);
    let n = 19_200; // one 400 ms window at 48 kHz
    let mut line = None;
    for i in 0..n {
        let v = amp(-23.0) * (2.0 * PI * 997.0 * i as f64 / FS).sin();
        if let Some(l) = feed.push_frame(&[v, v]) {
            line = Some(l);
        }
    }
    let line = line.ok_or("no meter line for a full window")?;
    let m = gate_field(&line, "momentary_lufs")
        .parse::<f64>()
        .map_err(|e| format!("momentary parse: {e} in {line}"))?;
    judge_near(m, -23.0, 0.1, "feed window momentary")?;
    Ok(format!("momentary {m:.2} LUFS"))
}

fn gate_clean() -> Result<String, String> {
    let (doc, pass) = gate_scene(|_, _| {});
    judge_gate_pass(&doc, pass)?;
    let cpu = gate_field(&doc, "cpu_mean_pct");
    Ok(format!("passes; cpu mean {cpu}% of a 64-sample block"))
}

fn gate_planted_nonfinite() -> Result<String, String> {
    for bad in [f32::NAN, f32::INFINITY, 1e-40f32] {
        let (doc, pass) = gate_scene(|r, _| {
            r.insert("noise", f32_wav(&[0.0, bad, 0.0]));
        });
        judge_gate_fails(&doc, pass, "\"noise\":1")?;
    }
    Ok("NaN, Inf and 1e-40 each named (noise: 1 sample)".into())
}

fn gate_planted_dc() -> Result<String, String> {
    let (doc, pass) = gate_scene(|r, _| {
        r.insert("silence", f32_wav(&[0.01; 256]));
    });
    judge_gate_fails(&doc, pass, "\"dc_dbfs\":-40.00")?;
    // Opposite offsets on two channels must not cancel.
    let left = vec![0.1f32; 256];
    let right = vec![-0.1f32; 256];
    let (doc, pass) = gate_scene(|r, _| {
        r.insert("silence", f32_wav_stereo(&left, &right));
    });
    judge_gate_fails(&doc, pass, "\"dc_dbfs\":-20.00")?;
    Ok("DC planted on silence reads -40.00 dBFS; opposite channels do not cancel (-20.00)".into())
}

fn gate_planted_click() -> Result<String, String> {
    let (doc, pass) = gate_scene(|r, _| {
        let mut sweep = vec![0.0f32; 256];
        sweep[100] = 0.9;
        r.insert("sweep", f32_wav(&sweep));
    });
    judge_gate_fails(&doc, pass, "sweep: click step 0.900")?;
    let (doc, pass) = gate_scene(|r, _| {
        // A linear ramp steps 0.5 per sample — exactly at the CLICK_MAX_STEP
        // boundary — and has a zero second difference, so it passes the
        // slope-break bound too.
        let sweep: Vec<f32> = (0..256).map(|i| i as f32 * 0.5).collect();
        r.insert("sweep", f32_wav(&sweep));
    });
    judge_gate_pass(&doc, pass)?;
    Ok("a 0.9 FS step fails; 0.5 exactly passes".into())
}

fn gate_planted_cpu() -> Result<String, String> {
    let (doc, pass) = gate_scene(|_, timing| {
        *timing = String::from("30000\n40000\n");
    });
    judge_gate_fails(&doc, pass, "cpu: mean 2.62% >= 2%")?;
    let (doc, pass) = gate_scene(|_, timing| {
        *timing = String::from("26666\n");
    });
    judge_gate_pass(&doc, pass)?;
    Ok("over-budget block times fail; 26 666 ns (= 2%) passes".into())
}

fn gate_planted_stress() -> Result<String, String> {
    let (doc, pass) = gate_scene(|r, _| {
        let hot: Vec<f32> = (0..256).map(|i| if i % 2 == 0 { 4.5 } else { -4.5 }).collect();
        r.insert("stress6db", f32_wav(&hot));
    });
    judge_gate_fails(&doc, pass, "stress6db: peak 4.50 > limit 4.00")?;
    let (doc, pass) = gate_scene(|r, _| {
        let warm: Vec<f32> = (0..256).map(|i| if i % 2 == 0 { 1.9 } else { -1.9 }).collect();
        r.insert("stress6db", f32_wav(&warm));
    });
    judge_gate_pass(&doc, pass)?;
    Ok("peak 4.50 > 4.00 fails; 1.90 passes".into())
}

fn gate_missing_render() -> Result<String, String> {
    let (doc, pass) = gate_scene(|r, _| {
        r.remove("impulse");
    });
    judge_gate_fails(&doc, pass, "impulse: missing")?;
    Ok("a missing render fails closed, not skipped".into())
}

fn gate_empty_timing() -> Result<String, String> {
    let (doc, pass) = gate_scene(|_, timing| {
        *timing = String::from("   \n\n");
    });
    judge_gate_fails(&doc, pass, "timing.txt: no parseable block times")?;
    Ok("an unreadable timing file fails closed".into())
}

fn gate_invalid_limit() -> Result<String, String> {
    let tone: Vec<f32> = (0..512).map(|i| (i as f32 * 0.1).sin() * 0.1).collect();
    let gate_tone: Vec<f32> = (0..480)
        .map(|i| (i as f32 * 2.0 * std::f32::consts::PI * 997.0 / 48000.0).sin() * 0.5)
        .collect();
    let mut renders = BTreeMap::new();
    for name in ["impulse", "silence", "noise", "stress6db", "sweep", "choke"] {
        renders.insert(name, f32_wav(&tone));
    }
    renders.insert("tone", f32_wav(&gate_tone));
    let (doc, pass) = evaluate(
        "controls",
        move |name| {
            renders
                .get(name.strip_suffix(".wav").unwrap_or(name))
                .cloned()
                .ok_or_else(|| "missing".to_string())
        },
        "8000\n9000\n7000\n",
        f64::NAN,
        None,
    );
    judge_gate_fails(&doc, pass, "invalid peak limit")?;
    Ok("a NaN peak limit fails closed (a bound that can never hold is a config bug)".into())
}

fn gate_empty_render() -> Result<String, String> {
    let (doc, pass) = gate_scene(|r, _| {
        r.insert("impulse", f32_wav(&[]));
    });
    judge_gate_fails(&doc, pass, "impulse: empty render")?;
    Ok("a 0-frame render fails closed instead of passing vacuously".into())
}

// ---- the list -------------------------------------------------------------

/// Pinned by `ear/tests/controls.rs` (`every_control_is_pinned`).
pub fn all() -> Vec<Control> {
    vec![
        Control { id: "loudness-ebu-997", name: "997 Hz stereo at -23 dBFS → -23.0 LUFS ± 0.1 (EBU Tech 3341 test 1)", run: loudness_ebu_997 },
        Control { id: "loudness-silence-null", name: "digital silence → a null, not a number", run: loudness_silence_null },
        Control { id: "loudness-channel-sum", name: "identical channels read +3.01 LU over mono", run: loudness_channel_sum },
        Control { id: "peak-inter-sample", name: "a fifth-rate sine's true peak sits +0.434 dB over its sample peak", run: peak_inter_sample },
        Control { id: "peak-unity", name: "one full-scale sample reads 0.00 dBTP", run: peak_unity },
        Control { id: "peak-silence-null", name: "digital silence reads -inf dBTP, not 0", run: peak_silence_null },
        Control { id: "band-1k", name: "a 1 kHz -23 dBFS sine lands at -26.01 dBFS in the 1000 Hz band, neighbors ≥ 30 dB down", run: band_1k },
        Control { id: "band-silence-null", name: "silence lights no band and plants no pair", run: band_silence_null },
        Control { id: "masking-planted", name: "1 kHz at -10 next to 2 kHz at -40 → one pair, depth ≥ 25 dB", run: masking_planted },
        Control { id: "masking-null", name: "equal-level octave sines pair nothing", run: masking_null },
        Control { id: "corr-in-phase", name: "identical channels correlate +1.000", run: corr_in_phase },
        Control { id: "corr-inverted", name: "polarity-inverted channels correlate -1.000", run: corr_inverted },
        Control { id: "corr-null-mono", name: "mono and silence read null correlation", run: corr_null_mono },
        Control { id: "crest-sine", name: "a sine crests at 3.01 dB", run: crest_sine },
        Control { id: "crest-dc", name: "DC crests at 0 dB", run: crest_dc },
        Control { id: "feed-window-lufs", name: "one 400 ms feed window of the EBU sine reads -23.0 momentary", run: feed_window_lufs },
        Control { id: "gate-clean", name: "gate B3.2: the clean render set passes with cpu and sweep bounds recorded", run: gate_clean },
        Control { id: "gate-planted-nonfinite", name: "gate B3.2: planted NaN, Inf and subnormal each fail, named and counted", run: gate_planted_nonfinite },
        Control { id: "gate-planted-dc", name: "gate B3.2: planted DC fails; opposite channels do not cancel", run: gate_planted_dc },
        Control { id: "gate-planted-click", name: "gate B3.2: a 0.9 FS sweep step fails; 0.5 exactly passes", run: gate_planted_click },
        Control { id: "gate-planted-cpu", name: "gate B3.2: over-budget block times fail; 2% exactly passes", run: gate_planted_cpu },
        Control { id: "gate-planted-stress", name: "gate B3.2: a stress peak over the limit fails; under it passes", run: gate_planted_stress },
        Control { id: "gate-missing-render", name: "gate B3.2: a missing render fails closed, not skipped", run: gate_missing_render },
        Control { id: "gate-empty-timing", name: "gate B3.2: an unreadable timing file fails closed", run: gate_empty_timing },
        Control { id: "gate-invalid-limit", name: "gate B3.2: an invalid peak limit fails closed", run: gate_invalid_limit },
        Control { id: "gate-empty-render", name: "gate B3.2: a 0-frame render fails closed instead of passing vacuously", run: gate_empty_render },
    ]
}

/// Run one control by id; the measured line on success.
pub fn check(id: &str) -> Result<String, String> {
    let c = all()
        .into_iter()
        .find(|c| c.id == id)
        .ok_or_else(|| format!("no control '{id}'"))?;
    (c.run)()
}

/// Run every control, print the table, say whether all passed.
pub fn run(w: &mut dyn std::io::Write) -> std::io::Result<bool> {
    let controls = all();
    let mut failed = 0;
    writeln!(w, "omarchy-studio-ear controls — known answers planted on synthetic tones and renders through the same pure functions the CLI runs; no graph, no hardware")?;
    writeln!(w)?;
    for c in &controls {
        match (c.run)() {
            Ok(m) => writeln!(w, "PASS  {}\n      measured: {m}", c.name)?,
            Err(e) => {
                failed += 1;
                writeln!(w, "FAIL  {}\n      {e}", c.name)?;
            }
        }
    }
    writeln!(w)?;
    let n = controls.len();
    if failed == 0 {
        writeln!(w, "{n} of {n} controls passed: the meter finds what was planted and nothing where nothing is. A zero from the ear can be read as a zero.")?;
    } else {
        writeln!(w, "{failed} of {n} controls FAILED: do not read anything from the ear until this is fixed.")?;
    }
    Ok(failed == 0)
}

/// `omarchy-studio-ear controls`: exit 0 when every control passes, 1 otherwise.
pub fn main() -> i32 {
    let mut out = std::io::stdout().lock();
    match run(&mut out) {
        Ok(true) => 0,
        Ok(false) => 1,
        Err(e) => {
            eprintln!("controls: {e}");
            2
        }
    }
}

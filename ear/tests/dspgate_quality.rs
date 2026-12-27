//! Gate B3.2 tonal regression: the verdict numbers for a fixed pass-through
//! render set are pinned to `tests/dspgate.snap` — a change in what the gate
//! measures (including the sweep render's 1 kHz band level and crest, the
//! effect's tonal fingerprint) fails until the snapshot is re-recorded on
//! purpose:
//!
//! ```text
//! OMARCHY_STUDIO_UPDATE_SNAPSHOTS=1 cargo test -p omarchy-studio-ear --test dspgate_quality
//! ```

use omarchy_studio_ear::dspgate::{evaluate, STRESS_MAX_PEAK};
use omarchy_studio_ear::snapshot::Suite;

const N: usize = 48_000;

/// Same generator, same seed and mean subtraction as the B3.2 bench renderer
/// (packaging/omarchy-studio-base/clap-render.c): the probes are the reference
/// stimuli, bit for bit.
fn noise() -> Vec<f32> {
    let mut rng = 0x9e37_79b9u32;
    let mut v: Vec<f64> = Vec::with_capacity(N);
    for _ in 0..N {
        rng ^= rng << 13;
        rng ^= rng >> 17;
        rng ^= rng << 5;
        v.push(rng as f64 / 2147483648.0 - 1.0);
    }
    let mean = v.iter().sum::<f64>() / N as f64;
    v.iter().map(|x| (x - mean) as f32).collect()
}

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

fn render(name: &str) -> Vec<u8> {
    match name {
        "impulse" => {
            let mut v = vec![0.0f32; N];
            v[0] = 1.0;
            f32_wav(&v)
        }
        "silence" => f32_wav(&vec![0.0f32; N]),
        "noise" => f32_wav(&noise()),
        "stress6db" => {
            let doubled: Vec<f32> = noise().iter().map(|x| x * 2.0).collect();
            f32_wav(&doubled)
        }
        "sweep" | "choke" => {
            let v: Vec<f32> = (0..N)
                .map(|i| {
                    (0.5 * (2.0 * std::f64::consts::PI * 1000.0 * i as f64 / 48_000.0).sin()) as f32
                })
                .collect();
            f32_wav(&v)
        }
        "tone" => {
            // The 997 Hz gate reference: whole cycles do not exist under
            // 48 kHz, so leakage sits a few dB of residual below total —
            // still far under the off-harmonic bound.
            let v: Vec<f32> = (0..N)
                .map(|i| {
                    (0.5 * (2.0 * std::f64::consts::PI * 997.0 * i as f64 / 48_000.0).sin()) as f32
                })
                .collect();
            f32_wav(&v)
        }
        _ => unreachable!("unknown probe {name}"),
    }
}

fn field<'a>(doc: &'a str, key: &str) -> &'a str {
    let at = doc
        .find(&format!("\"{key}\":"))
        .unwrap_or_else(|| panic!("no {key} in {doc}"))
        + key.len()
        + 3;
    let rest = &doc[at..];
    &rest[..rest.find(',').unwrap_or(rest.len())]
}

#[test]
fn gate_verdict_numbers_are_snapshot_pinned() {
    let mut renders = std::collections::BTreeMap::new();
    for name in ["impulse", "silence", "noise", "stress6db", "sweep", "tone", "choke"] {
        renders.insert(name, render(name));
    }
    let (doc, pass) = evaluate(
        "probe",
        move |name| {
            renders
                .get(name.strip_suffix(".wav").unwrap_or(name))
                .cloned()
                .ok_or_else(|| "missing".to_string())
        },
        "8000\n9000\n7000\n",
        STRESS_MAX_PEAK,
        None,
    );
    assert!(pass, "{doc}");

    let mut s = Suite::new(
        "dspgate",
        concat!(env!("CARGO_MANIFEST_DIR"), "/tests/dspgate.snap"),
    )
    .default_tolerance(0.02);
    s.record("dc_dbfs", field(&doc, "dc_dbfs").parse().unwrap());
    s.record("sweep_max_step", field(&doc, "sweep_max_step").parse().unwrap());
    s.record("stress_peak", field(&doc, "stress_peak").parse().unwrap());
    s.record("cpu_mean_pct", field(&doc, "cpu_mean_pct").parse().unwrap());
    s.record("cpu_max_pct", field(&doc, "cpu_max_pct").parse().unwrap());
    s.record(
        "sweep_band_1000_db",
        field(&doc, "sweep_band_1000_db").parse().unwrap(),
    );
    s.record("sweep_crest_db", field(&doc, "sweep_crest_db").parse().unwrap());
    s.finish();

    // And the non-vacuity sentinel saw the probes: every render carried frames.
    assert!(doc.contains("\"frames\":{\"impulse\":48000"), "{doc}");
}

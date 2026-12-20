# Third-party attribution

## PHARMAKON v3.3.5 (MIT)

Ported DSP primitives from [alex-gerek/PHARMAKON](https://github.com/alex-gerek/PHARMAKON),
MIT License, Copyright (c) 2026 Lex Gerek:

- `ear/src/loudness.rs` — `k_weight_coeffs`: the bilinear-transform
  K-weighting biquad formulation (K = tan(pi * f0 / fs)) from
  `remaster_engine._get_k_weighting_biquads`, and the EBU Tech 3341 Cases 1-5
  expectations from `tests/test_ebu_tech3341_compliance.py`.
- `ear/src/resonance.rs` — the Line-vs-Bump Resonance Detector v2
  (`remaster_engine.detect_resonances_v2`, `_rv2_*`: 200 Hz running-median
  partial strip, 1-octave log baseline, 1/96-octave grid, persistence
  filtering) and the gain-matched null-delta helper
  (`compute_null_delta`).
- `ear/src/peak.rs` — the thresholded 16x true-peak verify
  (`_tp_envelope_1x` / `_upsampled_peak`, `PRECISE_VERIFY_OVERSAMPLE = 16`,
  4x screen then 16x within 0.75 dB).

These are original re-implementations in Rust of the upstream algorithms;
no Python code, assets, or auto-updater code is vendored. The upstream
repository is licensed MIT, which permits this reuse with attribution.

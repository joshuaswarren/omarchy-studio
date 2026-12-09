# ear v0.1 meters — measured evidence

Lane w7B, 2026-12-09. Crate: `ear/` (omarchy-studio-ear). Everything below is
reproducible with `cargo test` inside `ear/` and the CLI.

## EBU Tech 3341 test 1 through the whole path

Fixture: `ear/tests/data/ebu_tech_3341_test1_48k.wav` (stereo, 997 Hz, -23 dBFS
peak per channel, 48 kHz — supplied by wFK for PR #22 review).

- Command: `cargo test --test ebu_fixture` (2 tests) and
  `omarchy-studio-ear tests/data/ebu_tech_3341_test1_48k.wav`.
- Result: `lufs_i -23.00`, `true_peak_dbtp -22.99` — within the EBU's ±0.1 LU
  of the spec's -23.0. The pre-fix build read -23.44 (wrong RLB coefficients;
  see the #22 review round).

## The reference sine (calibration)

- Command: `cargo test --lib` — the EBU test.
- The stereo 997 Hz sine at -23 dBFS peak per channel designs -23 LUFS under
  the -0.691 offset because the cascade measures +0.691 dB at 997 Hz (verified
  by direct z-response of the spec coefficients). The test asserts -23.0 ± 0.1.

## The inter-sample peak

- Command: `cargo test sees_the_inter_sample_peak` — a sine at fs·0.2 whose
  sampled phases miss its peak (sample peak 0.9511) reads +0.434 dB above the
  sample peak, the analytic 20·log10(1/0.9511), within 0.1 dB.

## The FIR tail (Codex P1 on #22)

- Command: `cargo test --test ebu_fixture true_peak_sees` — a full-scale
  impulse TAPS/2 frames before the stream end surfaces on the 4x grid (finite,
  > -40 dBTP) only because the true-peak scan now covers the filter's group
  delay; the pre-fix loop missed it entirely (-inf).

## Scope

v0.1 meters mono/stereo at 48 kHz; other rates and channel layouts are refused
by name (the 48 kHz K-weight table is applied exactly or not at all). The
real-time feed (`serve`) is chunk-invariant: the same frames in different
stdin chunk sizes produce byte-identical meter lines (tested with 7-byte
pieces against 8-byte stereo frames).

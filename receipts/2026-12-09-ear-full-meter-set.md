# ear B1.2 meter set — 31-band spectrum, stereo correlation, crest, masking pairs

Lane w7T, 2026-12-09. Crate: `ear/` (omarchy-studio-ear). Host: AMD EPYC
7443P container (x86_64, no audio hardware needed — all evidence is the
synthetic-fixture path; the PipeWire tap itself is unchanged). Reproduce
with `cargo test` inside `ear/` and the commands below.

## Gate coverage

`GATES.md` B1.2: "Deterministic Rust/C++ telemetry outputs valid JSON:
Integrated/Short-term/Momentary LUFS, True Peak (dBTP), 31-band spectrum,
stereo correlation, crest factor, and frequency-masking pairs."

Before this change the telemetry emitted LUFS-I / momentary / short-term /
true peak. This change adds the remaining four meters to both JSON paths
and fixes one spec defect found en route (true peak was measured on the
K-weighted window; BS.1770-4 measures the unweighted signal — the shelf
would inflate TP by up to ~4 dB at high frequencies).

## Test suite

- Command: `cargo test` inside `ear/`.
- Result: 28 tests, all pass — 21 lib (loudness, peak, feed, spectrum,
  measures, tap ring) + 3 `ebu_fixture` + 1 `tap_live` (stub pw-record
  subprocess end-to-end) + 3 `wfk_tap_probe`.
- New tests pin: sine → correct third-octave band at RMS level
  (-23 dBFS peak sine reads -26.01 dBFS RMS in-band); Welch mean
  invariance; identical channels correlate +1.000 / inverted -1.000 /
  unrelated ~0; sine crest 3.01 dB; a -10 dBFS 1 kHz component reports
  the masking pair `1000 -> 2000, depth 30.00`; silent neighbors are NOT
  pairs (nothing to mask); TP on a 15 kHz -6 dBFS sine reads ~-6 dBTP,
  not the K-shelf-lifted value; silence emits nulls not NaN.

## File mode (EBU Tech 3341 fixture, stereo 997 Hz -23 dBFS)

Command: `omarchy-studio-ear ear/tests/data/ebu_tech_3341_test1_48k.wav`

```json
{"file":"ear/tests/data/ebu_tech_3341_test1_48k.wav","lufs_i":-23.00,"true_peak_dbtp":-22.99,"seconds":20.000,"sample_rate":48000,"channels":2,"spectrum_db":[-110.22,...,-26.01@1kHz,...,-126.82],"stereo_correlation":1.000,"crest_db":3.01,"masking_pairs":[]}
```

`masking_pairs` empty is correct: a lone sine leaves no audible neighbor
band to bury (victim floor -70 dBFS, same threshold as the loudness
absolute gate).

## Serve mode (live window lines)

Command: generated stereo f32 stream (-10 dBFS 1 kHz + -40 dBFS 2 kHz,
1.6 s) piped to `omarchy-studio-ear serve --rate 48000 --channels 2`.

Per 400 ms window:

```json
{"t_s":0.400,"momentary_lufs":-9.99,"short_term_lufs":-9.99,"true_peak_dbtp":-9.97,"spectrum_db":[...,-13.01@1kHz,...,-43.01@2kHz,...],"stereo_correlation":1.000,"crest_db":3.01,"masking_pairs":[{"masker_hz":1000,"masked_hz":2000,"depth_db":30.00}]}
```

Every line parses as JSON; `spectrum_db` is exactly 31 entries (ISO
centers 20 Hz–20 kHz), `masking_pairs` carries
`{masker_hz, masked_hz, depth_db}` objects.

## Determinism

- Two identical serve runs: `diff` empty — byte-identical lines.
- Chunk-independence suite test: f64 frame feed vs f32 bytes fed in
  7-byte pieces produce identical lines (the feed normalizes input to
  f32 precision — its input domain is f32 PCM).
- Two identical file-mode runs: identical output.
- No dependencies, fixed iteration order, f64 math — unchanged crate
  contract.
- Review fix (w89, head `e7c7563`): `pair_band_powers` zeroed the real
  FFT pad but not the imaginary pad, so the stereo `serve` spectrum was
  corrupted from window 2 (band 0 read -103.6 dB reused vs -183.3 fresh).
  Fixed by zeroing `im[analysis_len..]`; regression test
  `a_reused_analyzer_zeros_both_pads_between_calls` fails pre-fix and the
  feed test now closes two windows and asserts identical spectra.
  Post-fix live check: band 0 = -175.07 on every window.

## CPU on the telemetry path (B1.1 budget)

60 s stereo 48 kHz through `serve`, release build:

- Before (LUFS/TP only): user 0.595 s + sys 0.045 s ≈ **1.07%** of one core.
- After (full B1.2 set): user 0.415 s + sys 0.036 s ≈ **0.75%** of one core.

The added meters are faster than the old baseline because the change also
fixes two structural costs: the serve path allocated a Vec per frame
(~2.9 M allocs/minute — `parse_frame_bytes` now reuses a scratch frame
like `tap.rs` already did), the TP FIR is rewritten in polyphase form
(bit-identical products/order, no per-tap index division), and stereo
band powers come from one real-packed FFT (`a + i·b`) instead of two.

## Scope notes

- `masking_pairs` reports ordered band pairs within one octave where the
  masker exceeds an *audible* (>= -70 dBFS) neighbor by >= 10 dB, worst 8
  by depth. The definition is documented in `spectrum.rs`.
- File mode reports the whole-file Welch mean spectrum plus whole-file
  correlation/crest; windows in `serve`/`tap` report the same fields per
  400 ms window.
- Mono input emits `"stereo_correlation":null`; silent windows emit
  null bands/crest, not NaN.

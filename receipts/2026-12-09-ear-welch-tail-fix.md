# Receipt — ear Welch trailing-window correction (2026-12-09)

Follow-up to merged PR #28 (`0c89a2e`).

## Findings

Post-merge review identified two issues in the deterministic file-mode meter
output:

1. `Analyzer.band_levels_mean` counted a trailing partial analysis window as a
   full window. Because the spectrum normalization still uses the full
   window's `sum(w^2)`, that short tail under-reads and lowers the mean.
2. The true-peak regression comment described the K-weighting shelf as about
   +10 dB at 15 kHz. The implemented BS.1770-4 biquads give approximately
   +4 dB there; the assertion itself already checked the unweighted value.

## Change

- A trailing partial window is dropped after at least one full window has
  contributed to the Welch mean. A clip shorter than one analysis window still
  uses its only available partial window.
- The comment now says approximately +4 dB at 15 kHz.
- Added a regression test that compares an aligned -20 dBFS 1 kHz sine with the
  same sine 500 samples past the analysis window, on mono and stereo inputs.

## Evidence

Independent file-mode reproduction on `x86_64`, 48 kHz mono WAV, -20 dBFS
peak 1 kHz sine:

- Before: 32,768 samples -> `spectrum_db[17] = -23.01`; 33,268 samples ->
  `spectrum_db[17] = -24.15`.
- After: 32,768 samples -> `spectrum_db[17] = -23.01`; 33,268 samples ->
  `spectrum_db[17] = -23.01`.

Negative control: with only the new trailing-window guards removed and the new
test kept, `a_trailing_partial_window_does_not_drag_the_welch_mean_down`
failed. With the fix restored, `cargo test` reports 22 lib tests, 3 EBU fixture
tests, 1 live-tap test and 3 probe tests passing (29 total).

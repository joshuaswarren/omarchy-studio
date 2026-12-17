# Receipt — WAV reader and non-finite sample tests for the ear, and five bugs they found

- Date: 2026-12-17
- Scope: `ear/tests/wav.rs`, `ear/tests/nonfinite.rs`, `ear/src/wav.rs`, `ear/src/measures.rs`,
  `ear/src/peak.rs`, `ear/src/feed.rs`, `STATUS.md`

## Why

`parse_wav` reads every file the gates and the analysis report take, and it had three unit tests
(16-bit stereo, 32-bit float, garbage). Sample scaling for 24-bit, the chunk walk, and each refusal
were not pinned. A probe with a float WAV that holds one NaN sample also showed that the meters
disagreed about what a bad sample means.

## Bugs found and fixed

1. `crest_db` and `stereo_correlation` returned NaN for a file or window with a NaN or infinite sample.
   The file report and the live feed printed `"crest_db":NaN`, which is not valid JSON. Both now return
   `None`, printed as `null`.
2. `true_peak_dbtp` hid a NaN sample: `f64::max` drops NaN, so a file with a NaN reported the peak of
   the rest (-20.00 dBTP in the probe). It now reads NaN, printed as `null`.
3. One non-finite sample in the live feed poisoned the recursive K-weighting filter. From then on the
   momentary and short-term loudness read -3077.22 LUFS (the silence floor) for the rest of the
   stream, and the first bad window read the floor too. The filter now sees silence for a bad sample,
   the window's loudness reads `null`, and loudness recovers on the next clean window (short-term
   recovers once the bad window leaves the 3 s ring).
4. `parse_wav` checked that the data length was a multiple of the sample width, not the frame width. A
   stereo file whose data stopped in the middle of a frame lost the partial frame silently. It now
   refuses with `data length does not align to the frame width`.
5. `parse_wav` checked the format only while decoding, so an unsupported format with no samples (for
   example 4-bit ADPCM, or 24-bit extensible, with an empty data chunk) was accepted, and a 4-bit file
   got the misleading `does not align` message. The format is now checked first and named:
   `unsupported WAV format 2 at 4 bits`.

## What the tests pin (26 tests)

- `ear/tests/wav.rs` (21): 16-bit scaling by 32768 and byte order; stereo channel order; 24-bit sign
  extension, byte order, scaling, and channel order; 32-bit float passthrough; an empty data chunk; LIST,
  fact, and trailing chunks skipped; odd-size chunk padding; `data` before `fmt`; a missing pad byte on
  the last chunk; short trailing bytes; an untrusted RIFF size; and each refusal with its exact words
  (not RIFF/WAVE at 43 bytes, RIFX, AVI; no fmt; no data; a chunk longer than the file, including a
  streamed file with size `0xFFFFFFFF`; fmt under 16 bytes; zero rate; 0, 3, and 6 channels; unsupported
  format and depth pairs; empty and partial frames).
- `ear/tests/nonfinite.rs` (5): NaN, +inf, and -inf in crest, correlation (either channel), and true
  peak; a live window with a bad sample reports `null` for momentary, short-term, true peak, and crest
  and never `NaN` or `inf`; the next clean window reads the real loudness, the short-term value
  recovers after the bad window leaves the ring, and both keep two decimals; the file report for a
  stereo float WAV with a NaN or infinite sample prints `null` for loudness, true peak, correlation,
  and crest.

## Verified here (dev container)

- `cargo test --offline` in `ear/` after the last edit: all suites pass (87 tests: 61 before, 26 new).
- Mutation check on copies of the four sources, each with its own build: 39 mutants, 39 fail the suite.
  They cover the size and magic checks, the chunk loop and padding, every `fmt` offset, the length
  and rate checks, the channel limit, the format list, the frame width, all scaling and sign rules, the
  seconds, the non-finite guards in crest, correlation, and peak, the feed's filter, power, and loudness
  paths, and the JSON number formatting. The first pass left one survivor (decimals in the feed line);
  a check now kills it.
- Neighbors after the last edit: `tests/test_audio_mcp_ear.sh` and `tests/test_b22_ear_merge.py` pass.
  `rustfmt --check` is clean for the files changed here.

## Not checked

- `tests/test_clap_render.sh`: skipped here (no CLAP headers). Its `dspgate` path, which uses
  `parse_wav`, is covered by the `dspgate` integration tests that pass.
- `cargo clippy`: not installed in this toolchain.
- Files with the extensible format (`0xFFFE`) stay refused, as before; this change does not add
  support for them.
- Real-world WAVs from other recorders beyond the hand-built ones.

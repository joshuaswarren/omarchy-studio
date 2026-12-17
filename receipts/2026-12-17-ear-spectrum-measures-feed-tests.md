# Receipt — ear spectrum, correlation, true-peak and stream tests, and one bug they found

- Date: 2026-12-17
- Scope: `ear/tests/spectrum_edges.rs`, `ear/tests/measures_peak_stream.rs`, `ear/src/spectrum.rs`,
  `ear/src/feed.rs`, `ear/src/main.rs`, `ear/src/tap.rs` (test only), `STATUS.md`

## Why

A mutation sweep over the ear sources (one operator changed per mutant) found modules the suite did not
pin: 35 surviving mutants in `spectrum.rs`, 5 in `measures.rs`, 4 in `peak.rs`, 2 in `feed.rs`, 1 in
`tap.rs`. They were real gaps: nothing checked the band map, the window, the Welch averaging, the
masking limits, mean removal in the correlation, the sign of a true peak, or the tap's drop report.

## Bug found and fixed

`Analyzer::band_levels_mean` decided "a partial window counts only when no full window exists" with one
counter for the whole call. The first channel pair set it, so a short input with three or more channels
(a surround file shorter than one analysis window) lost every channel after the first pair: the spectrum
was the mean of the first two channels only. The test is now per channel group. A new test failed before
the fix (band 31.5 read -36.25 dB, expected -35.39) and passes after.

## Duplicate removed

The byte-to-frame splitter existed three times (`feed::push_bytes`, `serve`, and the `tap` reader). Now
`feed::drain_frames` is the one splitter; `push_bytes` and the `tap` reader call it, and `serve` calls
`push_bytes`. `serve` writes a chunk's lines after splitting the chunk, not between frames; the output
bytes are the same.

## A false test comment corrected

Two tests said they fed the meter in 7-byte pieces, "misaligned against the 8-byte stereo frame". They fed
one whole frame, or seven whole frames, at a time, so no partial frame ever reached the splitter. Both
now cut the stream every 7 bytes.

## What the tests pin (20 new tests)

- Band levels equal an independent plain-DFT reference to 1e-10 of total power, at 48 kHz (zero pad,
  energy above the 22.4 kHz edge) and at 8 kHz (energy on both sides of the 17.8 Hz edge); stereo and
  three-channel levels are the channel mean; a short input reads as the zero-padded input; a long one
  reads as its first window.
- Welch mean: three full windows, exactly two windows, a dropped partial tail, one window, a short
  input, stereo, odd channel counts, unequal channel lengths (including one shorter than a window),
  four short channels, and empty input.
- Masking: depth exactly 10 dB counts, 9.99 does not; a victim at exactly -70 dB counts, -70.01 does not;
  reach is three bands in both directions at both ends of the range, not four; silent bands and a band
  against itself never pair; the eight deepest pairs, deepest first, ties by masker then victim.
- Correlation ignores DC offset, is +1 for gain plus offset, -1 inverted, and `None` for mono, no
  channels, unequal or empty channels, and a constant channel; a third channel is ignored. Crest pools all
  channels.
- True peak equals an independent windowed-sinc design (49 taps, per-phase unity gain) for a negative DC
  block, an alternating signal, impulses, and an impulse after silence.
- `drain_frames` yields the same frames for every chunk size from 1 to 19 bytes and keeps the partial
  frame in the carry; `push_bytes` meters a stream cut at 1, 3, 7, 9 and 13 bytes like the whole stream.
- `meter_ring` writes `dropped_frames` inside the JSON object on the first line after the count moves,
  not on the next line while it is unchanged, and never from a ring that dropped nothing; a closed
  consumer ends it with a "hung up" error.

## Verified here (dev container)

- `cargo test --offline` in `ear/` after the last edit: 132 passed, 0 failed across all test binaries.
- Mutation sweep after the new tests, 170 mutants in `spectrum.rs`, 34 in `measures.rs`, 40 in `peak.rs`,
  36 in `feed.rs`, 25 in `tap.rs`, a mutant counted as killed on a failed test or a hang:
  `measures.rs` and `tap.rs` 0 survivors; `spectrum.rs` 35 down to 8, then to 7 after one more
  unequal-length case (re-swept lines 225-270 only, with the guarded runner: 31 mutants, 26 killed, 2 did
  not build, 3 survived); `peak.rs` 4 down to 3; `feed.rs` 2 down to 1 (the splitter survivor is gone).
  The survivors left are equivalent mutants: `spectrum.rs:54` (swap of equal indices), `:111` (a longer
  unused bin table), `:114` twice (a bin frequency equal to an irrational band edge), `:244` and `:263`
  (an exact-end test that the loop head repeats), `peak.rs:23` (the centre tap is renormalised to 1),
  `:76` (extra zero output), `:78` (the two branches compute the same sum), `feed.rs:82` (the ring holds
  7.5 windows, never an exact multiple).
- The final sweep ran in one serial, niced worker with every cargo call under
  `timeout --kill-after=2s -s KILL`; its job deadline passed once and left no process and no scratch
  directory behind.
- Neighbor suites run after the last edit are listed in the PR body.

## Not checked

- `cargo clippy` (not installed here).
- A live `tap` against PipeWire (`pw-record` is absent). The reader thread now calls `drain_frames`; the
  mock-source and ring tests cover that path, a real recorder does not.
- The judgment that each remaining survivor is equivalent comes from reading the code, not from a tool.
- The guarded full re-sweep of `spectrum.rs` did not finish inside its 58-minute job limit (serial, niced);
  only lines 225-270 were re-swept with it. The other figures come from the earlier four-worker run of the
  same mutants against the same tests, except the one case added afterwards.

# Receipt — ear gate B3.2, analyze client, and loudness edge tests, and five bugs they found

- Date: 2026-12-17
- Scope: `ear/tests/dspgate.rs`, `ear/tests/analyze_edges.rs`, `ear/tests/loudness_edges.rs`,
  `ear/src/dspgate.rs`, `ear/src/analyze.rs`, `ear/src/loudness.rs`, `STATUS.md`

## How the gaps were found

An operator-mutation sweep (each comparison, arithmetic, and `abs`/`min`/`max` swapped one at a time,
the whole ear suite run per mutant) over `dspgate.rs`, `loudness.rs`, and `analyze.rs`. 128 mutants
built. 26 survived (dspgate 13, loudness 4, analyze 9), and each survivor was read to see whether the
suite could not see a real behavior. That led to the tests below and to reading the code around them.

## Bugs found and fixed

1. Gate B3.2 measured DC on all channels pooled. A stereo render with +0.1 on the left and -0.1 on the
   right has a pooled mean of exactly zero and passed the DC bound. `dc_dbfs` now takes the channel with
   the largest offset.
2. Gate B3.2 summed `timing.txt` block times as `u64`. Two values of `u64::MAX` overflow: a debug build
   panics (seen in the test run), and a release build wraps to a tiny mean, which the CPU bound would
   read as a pass (language default; not run here). The sum is now in `f64`.
3. The gate's verdict JSON wrote `render_dir` and each failure line with Rust's `{:?}`. A control
   character in the directory name came out as `\u{1}`, which is not a JSON escape. They now go through
   `json_escape`, as the file report does.
4. The analyze client's chunked-body reader added a size read from the wire to an offset without a check.
   A chunk size of `ffffffffffffffff` overflowed and panicked (debug), so a broken or hostile endpoint
   could crash `analyze`. It now returns `chunked body: truncated chunk`.
5. `integrated_lufs` hid a NaN or infinite sample that sat late in a file. The K-weighting filter turns
   one NaN into NaN for every later block, those blocks read as silence and fall under the absolute
   gate, and the clean first part was reported as the file's loudness. It now returns `non-finite sample`.

## What the tests pin (25 tests)

- `ear/tests/dspgate.rs` (11 added, 20 total): DC per channel, with the sign ignored and the empty cases;
  `max_step` in both directions and never across channels; a falling click; the click bound is inclusive
  at 0.5; a negative stress peak; the peak limit is inclusive; the subnormal boundary at the smallest
  normal `f32`, both signs; failure lines for NaN counts; CPU budget edges at 26666 and 26668 ns, blank
  lines, padding, CRLF, and each unparseable timing line refused whole; absurd block times; JSON escaping.
- `ear/tests/analyze_edges.rs` (8): a stub endpoint sends raw replies. Huge chunk sizes; chunk
  extensions, uppercase hex, trailers, empty body; each broken chunked body with its message;
  only a `Transfer-Encoding` header that lists `chunked` turns deframing on; status 199/200/204/299/300
  and the malformed-status and no-blank-line errors; every JSON string escape in the content extractor;
  16 malformed shapes return `None` without panicking; spacing around the colon.
- `ear/tests/loudness_edges.rs` (6): exactly one 400 ms block is enough, one frame less is not; a last
  block that ends at the last frame counts; the relative gate drops a passage 25 LU down and keeps one 6
  LU down; the absolute gate; stereo adds 3.01 LU; argument errors; a NaN or infinity late in either
  channel is an error.

## Verified here (dev container)

- `cargo test --offline` in `ear/` after the last edit: 112 tests pass (87 before, 25 new).
- The operator sweep again after the new tests: 100 mutants built, 8 survive (before: 26 of 128). All 8
  are equal or unreachable: the decimal `F32_MIN_POSITIVE` against `<=`, the exact 2.00% CPU and
  -60 dBFS bounds (not reachable with a finite input), `v > 0.0` on an infinity, a `String` capacity
  hint, and the two exact-equality float gates in `loudness.rs`.
- 12 targeted mutants of the new code (each fix, the escaping, the CRLF check, off-by-one on the chunk
  end): 12 killed. The first pass left one survivor (a chunk ending one byte short of its CRLF); a test
  now kills it.
- The new tests fail without the fixes: the DC, timing-overflow, JSON-escape, chunk-size, and
  late-NaN tests each failed on the old source.
- `rustfmt --check` is clean for the changed files.

## Not checked

- A release build's wrap on the timing sum.
- Real endpoints: the stub sends hand-written replies.
- `tests/test_clap_render.sh` (no CLAP headers here); it drives `dspgate`, whose integration tests pass.
- `cargo clippy` (not installed).

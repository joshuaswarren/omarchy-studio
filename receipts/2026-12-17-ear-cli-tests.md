# Receipt — end-to-end tests of the omarchy-studio-ear binary, and three bugs they found

- Date: 2026-12-17
- Scope: `ear/tests/cli.rs`, `ear/src/main.rs`, `STATUS.md`

## Why

The ear crate has unit tests for each meter and integration tests for `dspgate`, `analyze`, and
the tap probe. Nothing ran the built binary through its file report, its `serve` feed, or its
argument parser. Exit status, stdout versus stderr, a stream split mid-frame, and a consumer
that hangs up were not covered.

## Bugs found and fixed (each failed `cli.rs` before the fix)

1. `serve --rate`, `serve --channels`, `tap --node`, `tap --rate`, and `tap --channels` with no
   value panicked with exit 101 (`index out of bounds` at `main.rs:179` and `main.rs:148`). They now
   exit with `<flag> needs a value`, the same message `analyze` and `dspgate` already gave.
2. The file report wrote the path with Rust's `{:?}`. A path holding a control character
   printed `\u{1f}`, which is not valid JSON. The path now goes through `analyze::json_escape`,
   so the same character prints `\u001f`.

Three tests failed before the fix: the `serve` flag test, the `tap` flag test, and the path
escape test. The other 11 new tests passed on the unfixed binary.

## What the tests pin

- File report: doubling the amplitude moves LUFS-I by 6.02 dB (within 0.02), a 0.2-amplitude
  sine peaks at -13.98 dBTP (within 0.2), two identical channels read 3.01 dB above one channel
  (within 0.02), and silence reports `null` for LUFS-I and true peak, never NaN or inf. A 1 kHz
  mono sine at 0.1 amplitude reads -23.00 LUFS-I.
- `serve`: one JSON line per 400 ms window with the full meter set (1.0 s gives two lines at
  `t_s` 0.400 and 0.800); output is byte-identical for stdin chunks of 1, 7, and 4099 bytes and
  for one write; a trailing partial frame is ignored; mono works; the process exits 0 when its
  consumer closes stdout, and stops reading stdin.
- Argument errors are clean (no panic, exit not 101, stderr names the flag) for `serve`, `tap`,
  `analyze`, and `dspgate`: bad channel counts, a rate other than 48000, unknown arguments,
  non-numeric values, and flags with no value.

## Verified here (dev container, no PipeWire, no sound hardware)

- `cargo test --offline` in `ear/` after the last edit: 22 unit tests, 9 `analyze_http`, 14 `cli`,
  9 `dspgate`, 3 `ebu_fixture`, 1 `tap_live`, 3 `wfk_tap_probe`, all passing. `tests/test_audio_mcp_ear.sh` passes.
- Mutation check on a copy of the crate: 7 mutants (window 0.4 to 0.5 s, partial-frame carry
  dropped, consumer hang-up ignored, channel bound moved, rate check removed, file path
  unescaped, flag value error removed). All 7 fail `cli.rs`. A first attempt at the channel
  bound mutant changed nothing, so it was redone and then failed the suite.
- `rustfmt --check` on `ear/tests/cli.rs`: clean. `cargo fmt --check` reports differences in
  `analyze.rs` that were there before this change; they are left alone.

## Not checked

- `tap` was tested only up to argument validation. No `pw-record` ran, so a real PipeWire tap
  is still covered only by the existing `tap_live` and `wfk_tap_probe` tests.
- The loudness values are checked by ratio and by a -23.00 reference for one signal. They are
  not compared to an external meter here.

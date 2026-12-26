# Receipt — per-DAW loopback RTL tool and its headless tests (no hardware run)

- Date: 2026-12-25
- Scope: `tools/pipe-audio/daw_rtl.py`, `tests/test_daw_rtl.py`, `.github/workflows/squeal-share.yml`,
  `benchmarks/README.md`, `STATUS.md`
- Host: dev container, kernel `Linux 7.0.14-36-pve x86_64`, Python 3.11.2, code commit `b1216ee`. No PipeWire,
  JACK, DAW, audio interface or loopback cable: **no latency was measured and none is claimed here.**

## Why

Gates A2 and A5 need the round-trip latency with the DAW in the monitoring path, not only the bare engine that
`benchmarks/rtl/loopback.sh` measures, and the result has to be a file another script can read.

## What was built

`tools/pipe-audio/daw_rtl.py` patches, per pass and per DAW (REAPER, Ardour, Bitwig),
`jack_delay:out -> DAW input 1 -> DAW output 1 -> playback -> cable -> capture -> jack_delay:in`. For the pass it
removes the links that would corrupt that loop: anything feeding the DAW's input (WirePlumber's capture -> DAW
link would feed the DAW its own delayed output), anything else `jack_delay:out` feeds (WirePlumber links a new
client to the default sink, a shortcut past the DAW), and anything but the cable's capture port feeding
`jack_delay:in`. Every link it changed is put back afterwards, also on Ctrl-C. It writes
`receipts/pipe-audio/YYYY-MM-DD-<daw>-rtl.json` and a `…-rtl.results.txt` in `loopback.sh`'s row format that
`benchmarks/gate.sh A2.3` scores; the verdict line goes into the JSON next to the rows. Exit 0 only when every
selected DAW reads `ok`; `no_reading`, `suspect`, `no_xruns`, `wiring_failed` and `daw_not_running` are written
as such, never as numbers. The DAWs must already be running with a track monitoring input 1 dry at unity gain to
output 1; the tool never launches or edits a DAW.

## Source formats the fake follows, so the parsers are pinned to something

- `jack_lsp -cptL` (jack-example-tools `tools/lsp.c`): port name at column 0, each connection as `   <port>`,
  `\ttotal latency = N frames`, `properties: input,output,physical,terminal,`, then `\t<type>`.
- `jack_iodelay` (jack2 `tests/iodelay.cpp`): `Signal below threshold...` with no loop, otherwise
  `%10.3lf frames %10.3lf ms total roundtrip latency`, `\textra loopback latency: %u frames`,
  `\tuse %u for the backend arguments -I and -O`, then ` ??` when the fit error is above 0.2 and ` Inv` on
  inverted polarity. The rows in `receipts/2026-12-02-volt276-loopback-rtl/` show the same reading line from
  the real tool on hardware.
- `jack_connect` / `jack_disconnect` (same source tree): exit 0 only once the link change was confirmed.
- `benchmarks/rtl/xrunc.c`, `benchmarks/env.sh`, `benchmarks/gate.sh`: this repo, run for real in the tests.

## Bug found by the tests

The restore bookkeeping ran after the wiring calls, so a Ctrl-C between a successful `jack_connect` and its
bookkeeping left the DAW's output link behind. The interrupt test caught it; the links are now booked before
they are changed.

## Verified here (dev container, no PipeWire, JACK, DAW or cable)

- `python3 -m pytest -q tests/test_daw_rtl.py` on `b1216ee`: **14 passed, 2 subtests passed** (84 s).
- Mutation check on the committed `daw_rtl.py`, one mutant at a time, whole file with `-x`: **32 mutants, 32
  fail the suite**. The first cut had two survivors: a noise link into `jack_delay:in` was not modelled by the
  fake (it now is, and flags the reading `??`), and a skip for loops that failed to wire only changed timing
  (it was deleted). Both changes are in `b1216ee`.
- `ruff check` on both files: clean. `pytest --collect-only tests/`: 298 tests, the 14 new ones included.
- `actionlint .github/workflows/squeal-share.yml`: only the pre-existing SC2242 on the `exit ${{ … }}` line of
  the publish job.

## Not checked

- Any real PipeWire host. The DAW client names (`reaper`, `ardour`, `bitwig` as substrings), channel 1 as the
  monitored port, `system:capture_1` / `system:playback_1` or else the first physical audio port under pw-jack,
  and the reading's settle time (passes are 5 s or more because the Dec 2 rows took about 2.5 s to settle) are
  assumptions from the tools' sources and the earlier receipts, not observations.
- Quantum forcing: the tool measures whatever `omarchy-studio quantum profile` has set and records it.
- Gate A2.3 is scored per DAW on its rows as a convenience; it does not make A2.1 to A2.3 pass.

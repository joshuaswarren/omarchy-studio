# Receipt — headless tests for the xrun counter, and one bug they found

- Date: 2026-12-17
- Scope: `tests/test_xrunc.sh`, `tests/fixtures/jack/`, `benchmarks/rtl/xrunc.c`, `STATUS.md`

## Why

`benchmarks/rtl/xrunc.c` is the JACK client behind the xrun counts in gates A2.3 and A3.2: `loopback.sh`
and `soak.sh` run it, then read its `xruns=N` line. It had no test, because it needs JACK headers and a
JACK server. The new suite builds it against a small scripted fake JACK (`tests/fixtures/jack/`), so its
calls, output, exit codes, argument handling, and the sine it writes can be checked on any host with `cc`.

## Bug found and fixed

The seconds argument went through `atoi`. A mistyped length measured nothing and passed: `xrunc 0`,
`xrunc abc`, and an empty argument printed `xruns=0 in 0 s` and exited 0, which `soak.sh` and
`loopback.sh` read as a clean run. A negative number reached `sleep` as a huge unsigned value, about 136
years. `xrunc 1x` was accepted as 1. Now a length that is not a whole number from 1 to `INT_MAX` prints
`usage: xrunc [seconds]` and exits 2 before any JACK client opens.

## What the tests pin (61 checks)

- Build: the source compiles with `-Wall -Wextra -Werror`.
- A normal run: the call order (open without starting a server, both callbacks, two audio output ports,
  activate, two connects, close), the `bufsize=B rate=R` header from the server, `xruns=N in S s`, an
  empty stderr, and a measurement that lasts the requested time. No argument means 60 s.
- Counting: the exact count for 0, 3, and 250 xruns; counting does not fail the run.
- Failures: no server, a failed first or second port registration, and a failed activate each exit 1
  with the message, print no count, and stop before the next call. A failed connect (no playback ports)
  is best effort: the run still counts and exits 0.
- Arguments: 0, -5, abc, 1x, empty, and 99999999999 each exit 2 with the usage and open no client.
- The signal: every frame of both channels equals `0.005 * sin(2*pi*440*n/rate)` to within 1e-7, for
  48 kHz with 64-frame periods, 44.1 kHz with 128-frame periods, across 5000 cycles with no drift, and
  the first frame is zero.

## Verified here (dev container, no JACK installed)

- `bash tests/test_xrunc.sh` after the last edit: 61 passed, 0 failed (about 45 s).
- Mutation check on copies of `xrunc.c`: 34 mutants, 34 fail the suite (33 by behavior, one by the
  `-Werror` build: dropping the xrun callback leaves `on_xrun` unused). They cover the count, the
  amplitude, frequency, step, phase wrap, and each channel, the open options and name, the default
  length, each argument rule and exit code, every failure path, both port flags, both connects, the
  header, the flush, the wait, the summary format, and the close. The first pass left one survivor
  (the 60 s default); the no-argument test now runs longer to kill it.
- Neighbors after the last edit: `test_bench_run_modes.sh` 127, `test_bench_gate.sh` 55,
  `test_bench_run.sh` 40, `test_bench_harness.sh` 30, `test_pkgbuild.py` OK. `shellcheck` reports
  nothing for the new test.

## Not checked

- Real JACK or PipeWire-JACK. The fake models only the calls `xrunc.c` makes, and fires the xrun
  callbacks and process cycles inside `jack_activate`, on the calling thread. Real servers call them
  from another thread.
- The 60 s default is only shown to exceed 7 s; a mutant that sets it to 8 to 59 s would survive.
- `jack_connect` to real `system:playback_*` ports, and any xrun count from real hardware.

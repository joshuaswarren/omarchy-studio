# Receipt — headless tests for the benchmark run modes, and four bugs they found

- Date: 2026-12-17
- Scope: `tests/test_bench_run_modes.sh`, `benchmarks/env.sh`, `benchmarks/soak/soak.sh`,
  `benchmarks/cyclictest/cyclictest.sh`, `benchmarks/rtl/loopback.sh`, `STATUS.md`

## Why

`tests/test_bench_harness.sh` covers the parsers (`cyclictest.sh parse`, `soak.sh check`). The parts
that run on a studio host and produce the numbers for gates A1.2, A2.3, and A3.2 had no test:
`cyclictest.sh run`, `soak.sh run`, `rtl/loopback.sh`, and `env.sh`. The new suite puts shell shims
for `cyclictest`, `stress-ng`, `jackd`, `jack_iodelay`, `jack_connect`, `pw-jack`, `pw-metadata`,
`pw-top`, `pipewire`, `wireplumber`, and the xrun counter on `PATH`, so the real scripts run end to end.

## Bugs found and fixed

Each one failed a new test before the fix.

1. `env.sh` printed `pipewire: libpipewire` and `wireplumber: n/a`. Both daemons print the program
   name, then `Compiled with lib<name> X`, then `Linked with lib<name> X` (from the PipeWire and
   WirePlumber sources). The script took word 3 of the compiled line, which is the library name, and
   word 3 of the first line, which is empty. It now takes the last word of the `Linked with` line and
   falls back to the `Compiled with` line. Every receipt header made with the old script had no usable
   version.
2. `soak.sh run` stopped at the first ERR failure. `cmd_check` calls `exit`, and `run` called it in the
   main shell, so after an ERR delta the script never printed the `soak Ns: xruns=...` summary, never
   checked the audio and AI load exit codes, and never printed the closing `FAIL`. It still exited 1.
   It now calls `cmd_check` in a subshell, as the lines after the call always assumed.
3. `cyclictest.sh run` ignored the exit status of `stress-ng`. A `stress-ng` that failed to start
   (a bad option, a missing capability) left the "stress" row measured with no load, and the run
   exited 0. It now exits 1 with `stress-ng failed: the stress run was not under load`.
4. `loopback.sh` accepted any mode word. A mistyped mode (`wp`, `PW`) ran as `pw` mode but skipped the
   exit trap, so `clock.force-quantum` stayed forced on the live engine. An unknown mode now prints the
   usage and exits 2 before anything runs.

## What the tests pin (127 checks)

- `cyclictest.sh run`: the unloaded run comes first; default and overridden `cyclictest` and
  `stress-ng` command lines; both result files and both metrics lines; a missing tool is a clear
  error and starts nothing; a failed unloaded run starts no load; a failed stress run exits 1 and
  stops the `stress-ng` it started; a cyclictest with no histogram fails the run.
- `soak.sh run`: a clean run ends with `PASS` and exit 0; an ERR delta, a nonzero xrun count, a failed
  audio load, a failed AI load, a load that never measured, and no ALSA nodes each end with `FAIL`
  and exit 1; each of those still prints the summary line; the per-run log files; a dry run names the
  slices, never prints a bare `PASS`, and exits 0; without `systemd-run` no slice is named.
- `loopback.sh`: row format (tag, size, run, seconds, bufsize, status, latency, extra latency, reading
  count, distinct values, xruns, ERR deltas as end-start, ALSA period and buffer); size then run
  order; the 60 s run only when `X60=1`; the quantum is forced per size and cleared at exit;
  `PW_FORCE=0` never touches it; clients go through `pw-jack` in `pw` mode and run directly in `raw`;
  `jackd` gets the device, rate, period, and period count; each failure status (`CONNECT_IN_FAILED`,
  `CONNECT_OUT_FAILED`, `XRUNC_FAILED`, `NO_READING`) sets exit 1, while a nonzero xrun count is
  recorded and does not.
- `env.sh`: the linked version wins over the compiled-with version; the quantum is the last
  `clock.quantum`, not `clock.force-quantum`; each missing tool reads `n/a`.

## Verified here (dev container, none of the real tools installed)

- `bash tests/test_bench_run_modes.sh` after the last edit: 127 passed, 0 failed (about 30 s).
- Mutation check on copies of the four scripts: 34 mutants, 34 fail the suite (versions, the exit
  call, each load exit code, the xrun checks, each slice name, the dry-run exit, the stress exit
  status and kill, every command-line option, the mode check, each failure status, the exit code, the
  exit trap, the force switch, the device and period count, the ERR column order, `X60`, `RUNS`,
  `SIZES`, and `pw-jack`). The first pass left two survivors (`X60=0` still ran the 60 s run, and the
  `stress-ng` left running after a failed stress run); two tests now kill them.
- Neighbors after the last edit: `test_bench_gate.sh` 55, `test_bench_run.sh` 40,
  `test_bench_harness.sh` 30, `test_pkgbuild.py` OK. `shellcheck` reports the same 4 findings in the
  scripts as before the change.

## Not checked

- Real `cyclictest`, `stress-ng`, JACK, PipeWire, and WirePlumber. The shims reproduce the documented
  output shapes only; the `--version` format for fix 1 comes from the PipeWire and WirePlumber
  sources, not from a run of the installed programs.
- `rtl/xrunc.c` (needs JACK headers; none here), so the real xrun counter is not exercised.
- Any measured latency or gate result: this change adds no numbers.

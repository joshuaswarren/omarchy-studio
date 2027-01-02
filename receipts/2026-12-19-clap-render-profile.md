# Receipt — paced worst-block deadline profiler (`omarchy-studio-clap-render --profile`)

The bench renderer (`receipts/2026-12-16-clap-render.md`) records one `process()`
time per block but runs the blocks back to back, so a block that is late because
the thread was not scheduled looks the same as a block that is slow, and nothing
says which knob was moving when it happened. `--profile` adds a second mode to
the same binary that answers those questions.

Written from the CLAP specification and this repository's own contract. No
third-party profiler source was read or copied.

## What landed

`omarchy-studio-clap-render --profile [options] <src|plugin.clap> <render-dir>`
runs the plugin as a deadline profiler and writes `<render-dir>/profile.txt`
(key=value lines, also printed). Without `--profile` nothing changes: the WAV
renders, `timing.txt` and the exit codes are the ones the 40 existing checks pin.

- **Paced.** Each 64-frame block starts at its real-time deadline (absolute
  `clock_nanosleep`), so a descheduled or slow block is a missed deadline. A
  block that runs past the next deadline is one miss, not a backlog: the
  schedule restarts from its end.
- **Phases.** 128 unscored warm-up blocks, then steady white noise, then each
  automatable continuous param swept min → max → min on its own over 64 blocks
  (every other param held at its declared default), then a NaN/+Inf/−Inf burst
  followed by clean noise. Every phase starts with `reset()`.
- **Knob attribution.** Per phase: p99 and max wall time, `max_cpu_ns` (the most
  on-CPU time any one block used, from `CLOCK_THREAD_CPUTIME_ID`), and misses.
  `hot_*` names the phase, block, param and param value of the largest on-CPU
  block. A host stall cannot inflate it, so it names the knob; `worst_*` names
  the block that finished latest against its deadline and classes it `cpu`
  (it alone used more than the budget), `late` (it started late) or
  `preempted` (most of its wall time was off the CPU).
- **NaN/Inf recovery.** After the burst the output must be finite again within
  `--recover-ms` (default 500). `nan_recovery_blocks` is how many clean-input
  blocks it took, `-1` if it never recovered. Non-finite output on finite input
  is a failure of its own.
- **Load.** `--load stress` starts competing float and strided-store threads
  (`--load-threads N`, default 2 when pinned and one per online CPU otherwise)
  on the profiled core (`--cpu N`); `load_spins` proves they ran. `--rt PRIO`
  asks for `SCHED_FIFO` and refuses if the kernel will not grant it, and the
  policy reported is read back from the kernel.
- **Gate.** `--budget-pct` (default 100) is a share of the 1.333 ms block
  period. Exit 0 pass, 1 usage or load error, 2 a profile assertion failed.
  `--no-deadline-gate` reports misses without failing on them, for hosts that
  cannot promise a quiet core; NaN/Inf and non-finite failures still apply.
- PKGBUILD: `-lpthread` on the renderer build, pkgrel 11 → 12 and the new
  `clap-render.c` sha256.

## Verified

Test host (x86_64): Debian 12 container, gcc 12.2.0 and clang 18.1.8, 24
logical CPUs, CLAP 1.2.x headers, load average 240 to 280 for the whole
session, so the timing tests are written to hold on a very busy host. The
renderer also builds `-Werror` clean on aarch64 (the laptop below) with clang
23.1.1 and gcc 16.1.1.

- `bash tests/test_clap_render_profile.sh`: 103 checks. Ten fixture plugins in
  `tests/fixtures/clap/fixture.c` each carry one known defect: a second param
  that burns 100 ms of CPU above 0.8 (attributed to that param by `hot_param`,
  its sweep's `max_cpu_ns` and the gain sweep staying cheap), the same defect as
  a sleep (wall slow, CPU idle), a NaN that latches forever, a 12000-frame delay
  line that returns NaN for exactly 188 blocks (250.67 ms) and then clears, a
  NaN on clean input, and a reset that leaves a knob high unless the host sends
  the declared defaults. `tests/fixtures/clap/profile_unit.c` unit-tests the
  block classification, p99/max and the non-finite count against the shipped
  source. Option errors each have a specific message.
  Three consecutive runs on the final tree: 103/103 each, at a load average of
  about 200.
- `bash tests/test_clap_render.sh` (existing, WAVs and the gate): 40/40, on the
  changed renderer and fixture.
- `python3 -m pytest tests/test_pkgbuild.py`: 23/23 (the checksum matches).
- Mutation: 38 single-edit mutants of the profiler (pacing removed, miss never
  counted, budget and recovery limits off by a factor or by one, the burst made
  silent, the recovery window unscored, the sweep stuck on the first param,
  defaults not restored, the load threads never started, a pin or `SCHED_FIFO`
  refusal ignored, p99/max taken from the wrong index, each classification
  boundary flipped, a failure exit code of 1, the gate inverted or ignored, the
  resync after a long block removed, and others), each built from a scratch
  copy and run against the test: 38/38 killed on the final tree. Two earlier
  survivors (`recovery-off-by-one`, `kind-cpu-ge`) needed an absolute
  188-block / 250.67 ms check and a one-nanosecond boundary case; a third
  (`defaults-not-restored`) needed the fixture whose reset leaves a knob high.
- The first full runs of the test failed on this host in ways that were the
  test's, not the profiler's, and each was fixed rather than retried: a
  100000% budget still lost to a 400 ms host stall (now gate-off for non-timing
  checks and three attempts for the one tolerance claim), the global worst block
  was a host stall instead of the fixture's defect (attribution now asserts
  `hot_*`, which a stall cannot move, and checks `worst_*` only for coherence),
  and a pin to CPU 0 failed because this host's cpuset excludes it (the test now
  pins to an allowed CPU, and the renderer's message names the CPU).

## Real plugins (not a claim about those plugins)

A 16-inch M1 Max laptop (aarch64, Arch Linux ARM, 8 performance + 2 efficiency
cores), shared with other jobs, the profiler pinned to its idlest performance
core (`taskset -c 5`, 91% idle over the second before the run), LSP A/B tester
CLAP (`in.lsp-plug.ab_tester_x2_mono`, `lsp-plugins-clap` 1.2.37),
`--profile --no-deadline-gate`, 1640 scored blocks:

| run | misses | worst block | worst kind | hot block (max CPU) | non-finite | NaN recovery |
| --- | --- | --- | --- | --- | --- | --- |
| plain | 9 | `process()` 2 µs, started 2.96 ms after its deadline | `late` | 8.5 µs (noise) | 0 | 0 blocks |
| `--load stress --load-threads 2 --cpu 5` | 3 | `process()` 3 µs, started 4.53 ms late | `late` | 7.8 µs (nan_recovery) | 0 | 0 blocks |

Both misses are scheduler wake-up latency on SCHED_OTHER, not plugin cost: every
block used under 10 µs of CPU. One run each: the stress run missing fewer blocks
than the plain run is noise, not an effect of the load. Surge XT Effects 1.3.4
crashes (SIGSEGV inside the plugin, called from `plug->process()`) under the
unmodified main renderer as well, with no output, so it is not profiled here.

## Not covered

- `--rt` was never granted. On both hosts the user's rtprio limit is 0 and the
  kernel answers `Operation not permitted`, which the renderer reports and exits
  1 on (checked by hand on the x86_64 host: `cannot get SCHED_FIFO priority 1:
  Operation not permitted`). The test accepts either outcome, so the granted
  path and the `fifo:N` readback are untested.
- No `--rt` or isolated-core profile of any plugin: the deadline numbers above
  are for a shared host and say nothing about the live tier.
- The profile drives one stereo block at a time with the renderer's minimal host
  (no GUI, no latency report, no `thread-check`); a plugin that needs a richer
  host fails to start, as it does for the WAV renders.

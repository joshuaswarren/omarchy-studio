# Benchmarks

Every performance claim in `omarchy-studio` must be backed by a reproducible run committed under [`../receipts/`](../receipts/).

## Required Measurements

1. **Kernel Scheduling Jitter (`cyclictest`)**
   - Unloaded baseline vs. synthetic CPU + NVMe I/O stress (`stress-ng`).
   - Report min, avg, p99, p99.9, and max latency in microseconds (µs).
   - Gate: `p99.9 < 100 µs` on the kernel the stock install ships (run stock first; `PREEMPT_RT` numbers only where the baseline misses).

2. **Physical Loopback Round-Trip Latency (RTL)**
   - Measured with a physical TRS cable from Output 1 -> Input 1 using `jack_iodelay` (or equivalent sample-accurate impulse measurement).
   - Required matrix: **48 kHz** at **32**, **64**, and **128** samples.
   - Always record: OS/kernel version, PipeWire/WirePlumber version, audio interface model, reported buffer latency vs. **actual measured loopback RTL (ms)**, and xrun count.
   - Matched comparisons against macOS CoreAudio and/or Windows ASIO must use the **same physical audio interface** and same cable.

3. **Concurrent Audio + On-Device AI Soak (10 Minutes)**
   - Run a multi-track DAW session + live input monitoring at **64 samples @ 48 kHz** pinned to `audio-rt.slice` (P-cores).
   - Simultaneously saturate `studio-ai.slice` (E-cores + GPU/ANE) with a real concurrent on-device ML workload (e.g., stem separation or LLM inference).
   - Gate: **0 PipeWire xruns** across the full 10-minute window.

## Gate Evaluator (`gate.sh`)

`benchmarks/gate.sh` turns a harness output file into the GATES.md verdict, so a receipt carries a command and its exit code instead of a hand comparison. It prints one `PASS|FAIL <gate> ...` line and exits 0, 1, or 2 (usage). Evidence that is absent, unparseable, or from a dry run is a FAIL.

| Gate | Command | Bar |
| :--- | :--- | :--- |
| A1.2 | `gate.sh A1.2 <tag>-stress.txt` | cyclictest `p99.9 < 100 µs`; percentiles come from `cyclictest.sh parse`, with no second implementation |
| A2.3 | `gate.sh A2.3 <tag>-results.txt` | every `buf=64` run (including `x60`): `status=ok`, RTL `< 6.5 ms`, `xruns=0` |
| A3.2 | `gate.sh A3.2 <soak output>` | `soak.sh` printed its final bare `PASS` line and no `FAIL` line. The `PASS err_start=…` line from the ERR check is printed before xruns are measured, so it is not a verdict |

The bars are the GATES.md values; `A12_LIMIT_US`, `A23_LIMIT_MS`, and `A23_BUFSIZE` override them for a different target. Tests: `tests/test_bench_gate.sh`.

## Full pass (`run.sh`)

`benchmarks/run.sh [--tag TAG] [--out DIR] [--stages a12,a23,a32]` runs the three harnesses in order on a studio host with the loopback cable fitted (about 15 minutes), evaluates each result with `gate.sh`, and writes `receipts/<tag>/<tag>-run.md`. The receipt holds the `env.sh` block, each harness command with its exit code, each gate line, and a final verdict.

A stage passes only when its harness exits 0 and its gate prints `PASS`. A stage you leave out is reported `NOT RUN`, never `PASS`. The exit status is 0 only when every selected stage passed. `MODE` (`pw` or `raw`), `SIZES` (default `32 64 128`), and `SOAK_SECS` (default `600`) pass through to the harnesses. Tests: `tests/test_bench_run.sh`, with fake harnesses.

## Sample-patch batch conformance (`eurorack_batch.py`)

`benchmarks/eurorack_batch.py` runs eurorack-omarchy's headless `eurorack-conformance` over a directory of sample patches: `record` twice, then `verify --strict` against the first record. It fails when a patch did not render or was skipped, on any non-finite or subnormal sample, when the two records disagree on a rack's Float32 SHA-256, when the manifest block/rate is not the one requested, or when `verify` exits non-zero. At `--block 128 --rate 48000` the manifest deadline must be 2666.67 us, the Live quantum period.

```
benchmarks/eurorack_batch.py --bin eurorack-conformance --samples eurorack-omarchy/samples \
  --plugin libeurorack_orchestra.so --out DIR [--max-over-deadline-pct N]
```

Per-block timing is reported but gated only when `--max-over-deadline-pct` is given: set it from a baseline on a quiet, pinned host, never from a loaded one. Hashes are compared between the two records, not against a committed value, because they are per architecture and compiler. The 25 orchestral samples need `libeurorack_orchestra.so` (`cmake --build build --target eurorack_orchestra`). Tests: `tests/test_eurorack_batch.py` (fake `eurorack-conformance`; the real-binary test runs when `EURORACK_CONFORMANCE` and `EURORACK_SAMPLES` are set). Receipt: `receipts/2026-12-19-eurorack-sample-batch-conformance.md`.

## Verified ABBA xrun ladder (`rtl/live_abba.py`)

`benchmarks/rtl/live_abba.py` measures `omarchy-studio on` and `live on` against a no-studio baseline at quantum 128 / 48 kHz: rungs L0 (nothing), L1 (`on`), L2 (`live on`) in the order `L0 (L1 L2 L2 L1)(L2 L1 L1 L2) L0`, one 60 s `xrunc` soak per leg plus the ALSA ERR delta. It never trusts the CLI: before and after every soak it reads the real RT-slice cpuset, PipeWire affinity, governors, audio IRQ affinity, sibling-slice effective cpusets and sysctls (and, with `--load N`, where each CPU spinner may run) and drops any leg whose state is not what its rung claims; a rung with no valid leg is never "all zero", and an ALSA ERR counter that goes backwards invalidates the leg. It resets the governor, IRQ affinity and sysctl values the CLI leaves behind (`live off` keeps the governor and IRQ pins, `off` keeps the loaded sysctls), refuses to start if a studio session is already on, and on exit, including SIGTERM and an error, tears down and restores what it found.

```
benchmarks/rtl/live-abba.sh OUTDIR [--secs 60] [--load N]    # needs LIVE_ABBA_XRUNC=<built rtl/xrunc>
```

`live-abba.sh` stages the six `/usr/lib/omarchy-studio/rt` payload files from the repo when the package is not installed (and removes them), or uses an existing payload dir in place when its files are byte-identical to the repo's; a differing one is refused. Tests: `tests/test_live_abba.py`, `tests/test_live_abba_stage.py`, `tests/test_live_abba_row.py`. Receipt: `receipts/2026-12-19-m1-live-quantum-abba.md`.

## Per-DAW loopback RTL (`tools/pipe-audio/daw_rtl.py`)

`tools/pipe-audio/daw_rtl.py` measures the round-trip latency of each DAW's **input-monitoring path** on PipeWire-JACK — REAPER, Ardour, Bitwig — with `jack_iodelay`, and writes `receipts/pipe-audio/YYYY-MM-DD-<daw>-rtl.json` plus a `gate.sh`-readable `…-rtl.results.txt` per DAW. Same cable as the harness above (interface output 1 -> input 1). Each DAW must already be running with a track that monitors input 1 dry at unity gain to output 1: the tool never launches or edits a DAW. It rewires JACK for the pass (`jack_delay:out` -> DAW input 1 -> DAW output 1 -> playback -> cable -> capture -> `jack_delay:in`, without WirePlumber's capture -> DAW link, which would feed the DAW its own delayed output), then puts back the links it removed from the DAW's input and takes down the DAW-output link it added, also on Ctrl-C; the `jack_delay:*` links go with the `jack_iodelay` it starts, and it refuses to run while another `jack_iodelay` is up. The session manager may link the new client while it is being wired, so a failed link change counts only if the graph still disagrees, and the loop is swept once more before the reading (once, not continuously: a link that lands after that sweep stays, and `jack_iodelay` usually flags the poorer fit with `??`, which the tool reports as `suspect`).

```
tools/pipe-audio/daw_rtl.py [--out DIR] [--runs N] [--secs S] [--port-in P] [--port-out P] [DAW ...]   # XRUNC=<built rtl/xrunc>
```

Each receipt carries the `env.sh` block, the commit, the exact command, the loop as wired, JACK's own capture and playback latency at the DAW's ports (`reported`, the buffer math) next to the measured RTL, every reading of every pass, the xrun count, and `benchmarks/gate.sh A2.3`'s verdict on the DAW's rows. Exit 0 only when every selected DAW reads `ok`; `no_reading` (the DAW is not passing audio, or there is no cable), `suspect` (`jack_iodelay` flagged the fit), `no_xruns`, `wiring_failed`, `daw_not_running` and `daw_ports_incomplete` are written as such, never as numbers. Tests: `tests/test_daw_rtl.py` (a scripted fake of `jack_lsp`, `jack_connect`, `jack_iodelay` and `xrunc` in the real tools' output formats, plus a hand-written verbatim `jack_lsp -cptL` listing; no PipeWire, DAW or cable). No hardware receipt yet — the first run needs a cabled loopback interface. Bitwig entries use the receipt template and measurement log in [`../receipts/2026-12-26-bitwig-pipewire-latency-template.md`](../receipts/2026-12-26-bitwig-pipewire-latency-template.md).

## REAPER round trip through PipeWire (`rtl/reaper_rtl.sh`)

`benchmarks/rtl/reaper_rtl.sh` measures what REAPER itself adds to a loop's round-trip latency. REAPER runs headless, driven by `rtl/reaper/rtl.lua`, with the JSFX probe `rtl/reaper/omarchy_rtl_probe` on an armed track: it sends a 16-sample burst every second and times the return's onset on the record input on one sample counter, so the result is exact in samples and independent of REAPER's recorded-item latency compensation. The standalone JACK client `vloop` (same algorithm) runs through the same loop first, so the two numbers differ only by what REAPER adds; `xrunc` and a once-a-second `pw-top` sample count xruns.

```
REPO=$PWD                                             # the repository root
$REPO/benchmarks/rtl/reaper/headless-setup.sh /tmp/hl      # REAPER (x86_64 or aarch64) + headless libSwell.so + probe + clients (about 10 s)
$REPO/benchmarks/rtl/reaper/graph.sh up /tmp/pw-rt         # private PipeWire instance with the loop sink
# instead of the line above, with this repo's pipewire.conf.d drop-ins under /tmp/xdg-config:
#   $REPO/benchmarks/rtl/reaper/graph.sh up /tmp/pw-rt /tmp/xdg-config
mkdir -p /tmp/rtl-results && cd /tmp/rtl-results
# REAPER_DIR's arch segment follows the build: reaper_linux_x86_64 or reaper_linux_aarch64.
PIPEWIRE_RUNTIME_DIR=/tmp/pw-rt REAPER_DIR=/tmp/hl/reaper_linux_x86_64/REAPER \
  VLOOP=/tmp/hl/vloop XRUNC=/tmp/hl/xrunc $REPO/benchmarks/rtl/reaper_rtl.sh virtual
$REPO/benchmarks/rtl/reaper_rtl.sh summarize virtual-results.txt
$REPO/benchmarks/rtl/reaper/graph.sh down /tmp/pw-rt
```

The loop is a null sink whose playback ports feed its own monitor: REAPER out -> sink -> monitor -> REAPER in, no converters. That is the software path only, never a physical loopback RTL: the interface's converters and USB buffering come on top, and gates A2.1/A2.3 need the cable. With a cable fitted, `PORT_IN`/`PORT_IN2`/`PORT_OUT`/`PORT_OUT2` point the same harness at the interface's ports. `PW_FORCE=1` (default) forces each quantum with `clock.force-quantum`; `PW_FORCE=0` leaves it to the PipeWire config, which is how a drop-in such as `51-omarchy-studio-jack-latency.conf` is measured. `graph.sh` stops exactly the processes it started, by the pids it recorded.

Headless REAPER is REAPER's stock Linux build with `libSwell.so` rebuilt from WDL with `NOGDK=1`, as REAPER's own `readme-linux.txt` describes, plus this repo's `reaper/headless-swell-autoclick.patch` so the first-run and evaluation dialogs are answered instead of blocking. Tests: `tests/test_vloop.sh` (the probe algorithm against a scripted fake JACK with a loop of known length), `tests/test_reaper_rtl.sh` (the harness against stub PipeWire tools and clients). Receipt: `receipts/2026-12-27-reaper-pipewire-virtual-loopback-rtl.md`.

Next to `tools/pipe-audio/daw_rtl.py` above: that loop holds `jack_iodelay` and REAPER and reads two quanta (the 2026-12-26 receipt), this one holds REAPER alone and reads one. Each client hop through the sink is one graph cycle; REAPER adds none of its own in either.

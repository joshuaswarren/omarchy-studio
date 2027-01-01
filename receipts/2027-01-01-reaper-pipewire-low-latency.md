# 2027-01-01: REAPER low-latency PipeWire receipt — buffer and quantum settings recorded, round trip measured on Debian 13

## What this measures, and what it does not

REAPER's own contribution to round-trip latency, measured in samples with no hardware in the
loop: the audio path is REAPER's JACK output -> a PipeWire null sink -> that sink's monitor ->
REAPER's JACK input. Nothing in it converts or buffers audio the way an interface does, so the
numbers are the **software path only**. They are not a physical loopback RTL, they do not close
gate A2.1 or A2.3, and the interface's converters and USB queues come on top of them (the
2026-12-02 Volt 276 receipt measured 16.5 ms at 64 samples through PipeWire on a real
interface, against the 1.33 ms software path measured here).

This is the REAPER low-latency receipt of goal G20. Next to the
[2026-12-27](2026-12-27-reaper-pipewire-virtual-loopback-rtl.md) and
[2026-12-31](2026-12-31-reaper-pipewire-virtual-loopback-rtl.md) passes (Debian 12, 6 vCPU),
this pass re-verifies the same REAPER build on a **different, newer stack** — Debian 13
(trixie) with trixie's native `pipewire 1.4.2-1` / `wireplumber 0.5.8-2` packages, 2 vCPU —
and adds what those passes left in prose: the exact REAPER and PipeWire buffer/quantum
**settings** are recorded as raw dumps (not just inferred from the result rows), and the
committed evidence is guarded by a contract test
([`tests/test_reaper_low_latency.py`](../tests/test_reaper_low_latency.py)) that runs in CI and
fails the moment the evidence stops supporting the claim.

Headline: at every quantum from 32 to 1024, REAPER's round trip was exactly **one quantum**,
identical to a standalone JACK client through the same loop, `min == max` in every reading of
every run of the pass. At the low-latency setting — **48 kHz, 64-sample quantum** — REAPER's
measured software round trip is **64 samples = 1.333 ms**, strictly below the Track-A
6.5 ms budget. The readings in ms for the other quanta are 0.67 ms at 32, 2.67 ms at 128,
5.33 ms at 256, 10.67 ms at 512, 21.33 ms at 1024. The harness exit code is 1: bursts were
lost to xruns at 32–128 samples on this loaded non-RT host ("MISSES" rows below) — an xrun
statement, not a latency one; every reading that came back was exact.

## Setup

- Host: an x86_64 LXC container (2 vCPU, 20 GB RAM) on a Proxmox host, Debian 13 (trixie),
  kernel `7.0.14-37-pve`. No audio device is visible (`/dev/snd` absent, `interfaces: n/a` in
  `env.txt`), so the measurement is a software-path control, not a physical RTL. The container
  grants no real-time priority (`ulimit -r` is 0): every audio thread ran `SCHED_OTHER` with
  no RT priority (`scheduling.txt`, `scheduling-during-64.txt`). Load average during the pass
  was about 120–165 on 2 vCPUs (other tenants), so the xrun counts below are what a loaded,
  non-RT, over-subscribed host produces, not what the studio host with `audio-rt.slice` does.
- PipeWire `1.4.2-1` (`pipewire`, `pipewire-bin`, `pipewire-jack`, plus `libpipewire-0.3-*`
  and `libspa-0.2-*`) and WirePlumber `0.5.8-2` — the **native trixie packages** (`inputs.txt`),
  run as a private instance on its own runtime dir (`graph.sh up /tmp/pw-rt`). The graph runs
  at `clock.rate` 48000, `clock.allowed-rates` `[ 48000 ]`, `clock.quantum` 1024 by default,
  `clock.min-quantum` 32, `clock.max-quantum` 2048 (`quantum-settings-before.txt`).
- REAPER `7.86/linux-x86_64` — the same stock tarball as 2026-12-27/31, sha256
  `c2f9d861…03bedb` (`inputs.txt`), evaluation licence, **headless**: `libSwell.so` rebuilt
  here from WDL `7e63ee35806a28d44cf02e7236a5c20ab34a5b2e` with `NOGDK=1` plus
  [`headless-swell-autoclick.patch`](../benchmarks/rtl/reaper/headless-swell-autoclick.patch),
  this time with trixie's gcc 14.2.0, so its sha256 (`16f0c0f1…`) differs from the
  bookworm-gcc builds of the earlier receipts (`1eaf48d6…`); the patch and the WDL commit are
  unchanged. REAPER ran in JACK mode (`linux_audio_mode=0` in `reaper.ini`) through
  PipeWire's JACK shim — no jackd, no Xvfb — with `device MODE true JACK`, `BSIZE` equal to
  the graph quantum in every run. The version was read back at run time:
  `reaper 7.86/linux-x86_64` in every run log.
- Probe: the JSFX [`omarchy_rtl_probe`](../benchmarks/rtl/reaper/omarchy_rtl_probe) on one
  track (record input pair 1/2, monitor on, armed), driven by
  [`rtl.lua`](../benchmarks/rtl/reaper/rtl.lua) with the transport playing; it sends 16-sample
  bursts once a second and times their return in samples, independent of REAPER's
  latency-compensation bookkeeping. Reference client: `vloop`
  ([`vloop.c`](../benchmarks/rtl/reaper/vloop.c)), the same algorithm as a plain JACK client
  through the same loop. `xrunc` counts xruns beside the 60 s runs; `pw-top -b` ERR increases
  are summed over once-a-second samples.
- Harness: [`reaper_rtl.sh`](../benchmarks/rtl/reaper_rtl.sh) — three 8 s runs and one 60 s
  run per size for `vloop` and then REAPER, each a fresh process, at the six sizes
  `32 64 128 256 512 1024` (48 runs, 17.5 minutes, `console.txt`). `PW_FORCE=1` (the default)
  forces each size with `clock.force-quantum` and resets it to 0 on exit
  (`quantum-settings-after.txt`).

## Buffer and quantum settings (recorded)

This is the part goal G20 asks the receipt to record, as dumps rather than prose:

- **PipeWire quantum settings** — before the pass (`quantum-settings-before.txt`):
  `clock.rate` 48000, `clock.allowed-rates` `[ 48000 ]`, `clock.quantum` 1024,
  `clock.min-quantum` 32, `clock.max-quantum` 2048, `clock.force-quantum` 0,
  `clock.force-rate` 0. During the 64-frame leg (`quantum-settings-forced-64.txt`, captured
  mid-run): **`clock.force-quantum` 64**, the same lever the studio CLI drives
  (`omarchy-studio quantum 64`, `omarchy-studio quantum profile studio|live|balanced` for
  256 / 128 / 1024 frames at 48 kHz). After the pass (`quantum-settings-after.txt`) the force
  is back to 0 — the harness trap does not leave the graph mutated.
- **REAPER's buffer is the graph quantum.** `reaper.ini` selects the PipeWire JACK device
  with `linux_audio_mode=0`; there is no separate REAPER buffer setting in this mode.
  REAPER's device reports the graph quantum as its buffer — `device BSIZE true 64` at the
  64-frame setting — and every `reaper` row of the pass shows `quantum=64 bsize=64`: the
  client saw exactly the buffer the graph ran, at every size (`results.txt`,
  `reported-latency.txt`).
- **What REAPER compensates with is not the buffer**: `GetInputOutputLatency()` returned
  input 0 / output 0 samples and `GetOutputLatency()` 0.0 s at every quantum
  (`reported-latency.txt`), while the measured round trip is one quantum — so material
  recorded against this graph lands one quantum late unless the device latency is set by hand
  in REAPER's Preferences > Audio > Device.
- **A client-side JACK `node.latency` request is not a substitute on PipeWire 1.4.2**: the
  2026-12-27 receipt measured the repo's JACK latency drop-in leave the graph at 1024 with
  `node.lock-quantum=true` on REAPER's node. Force the clock (or use the studio CLI) instead.

## Reproduce

```sh
sudo apt-get install --no-install-recommends pipewire pipewire-bin pipewire-jack wireplumber \
  libjack-jackd2-dev build-essential git curl xz-utils pkg-config   # trixie native 1.4.2/0.5.8
REPO=<this checkout>
"$REPO/benchmarks/rtl/reaper/headless-setup.sh" /tmp/hl   # downloads REAPER 7.86, pins sha256, builds libSwell, vloop, xrunc
"$REPO/benchmarks/rtl/reaper/graph.sh" up /tmp/pw-rt      # private PipeWire + WirePlumber + loop sink
PIPEWIRE_RUNTIME_DIR=/tmp/pw-rt pw-metadata -n settings > quantum-settings-before.txt
mkdir -p /tmp/rtl && cd /tmp/rtl
PIPEWIRE_RUNTIME_DIR=/tmp/pw-rt REAPER_DIR=/tmp/hl/reaper_linux_x86_64/REAPER \
  VLOOP=/tmp/hl/vloop XRUNC=/tmp/hl/xrunc \
  SIZES="32 64 128 256 512 1024" RUNS=3 X60=1 X60SECS=60 \
  "$REPO/benchmarks/rtl/reaper_rtl.sh" final
"$REPO/benchmarks/rtl/reaper_rtl.sh" summarize final-results.txt
"$REPO/benchmarks/rtl/reaper/graph.sh" down /tmp/pw-rt    # stops exactly the pids it recorded
```

Pass `SIZES`/`RUNS`/`X60` explicitly and do not reuse a shell that exported leftovers from a
shorter run — this pass's first attempt silently inherited `RUNS=1 X60=0` from a smoke test in
the same shell and produced one-row-per-size output before it was rerun with the full protocol.
On a studio desktop with a cable, the same steps plus `PORT_IN`/`PORT_OUT` set to the
interface's capture/playback ports measure the physical round trip; `X60SECS=600` gives the
ten-minute soak of gate A5.2.

## Results (48 kHz, virtual loop, final pass)

| Client | Quantum | BSIZE seen by the client | RTL short runs (samples) | RTL 60 s (samples) | RTL 60 s (ms) | Xruns in 60 s: own callback / xrunc | pw-top ERR increases in 60 s | Status |
| :--- | ---: | ---: | :--- | ---: | ---: | ---: | ---: | :--- |
| vloop | 32 | 32 | 32 / 32 / 32 | 32 | 0.67 | 215 / 224 | 6621 | MISSES x1 |
| reaper | 32 | 32 | 32 / 32 / 32 | 32 | 0.67 | NA / 65 | 14587 | MISSES x2 |
| vloop | 64 | 64 | 64 / 64 / 64 | 64 | 1.33 | 67 / 66 | 2842 | MISSES x1 |
| reaper | 64 | 64 | 64 / 64 / 64 | 64 | 1.33 | NA / 30 | 5275 | MISSES x2 |
| vloop | 128 | 128 | 128 / 128 / 128 | 128 | 2.67 | 7 / 7 | 457 | ok |
| reaper | 128 | 128 | 128 / 128 / 128 | 128 | 2.67 | NA / 3 | 643 | MISSES x1 |
| vloop | 256 | 256 | 256 / 256 / 256 | 256 | 5.33 | 1 / 0 | 52 | ok |
| reaper | 256 | 256 | 256 / 256 / 256 | 256 | 5.33 | NA / 0 | 66 | ok |
| vloop | 512 | 512 | 512 / 512 / 512 | 512 | 10.67 | 1 / 0 | 4 | ok |
| reaper | 512 | 512 | 512 / 512 / 512 | 512 | 10.67 | NA / 0 | 1 | ok |
| vloop | 1024 | 1024 | 1024 / 1024 / 1024 | 1024 | 21.33 | 1 / 0 | 0 | ok |
| reaper | 1024 | 1024 | 1024 / 1024 / 1024 | 1024 | 21.33 | NA / 0 | 0 | ok |

The table is `reaper_rtl.sh summarize results.txt`, unchanged. "MISSES" means a burst never
came back (lost with a cycle in an xrun): at 32 samples one of vloop's runs and two of
REAPER's, at 64 one of vloop's and two of REAPER's, at 128 REAPER's 60 s run. Every reading
that did come back was exactly one quantum, `min == max`, for both clients at every size —
the same result as 2026-12-27 and 2026-12-31 on a third host and a newer, native package set.

## Where the round trip goes

Buffer math for the software path: one PipeWire graph cycle is one quantum; a client cannot
read what it wrote in the same cycle, so the floor for this loop is one quantum. Measured: one
quantum, at every size, for a plain JACK client and for REAPER alike. So the round trip a
REAPER user hears when monitoring a live input through REAPER on PipeWire costs **exactly the
JACK cycle, nothing more**: no REAPER-side buffer, no extra cycle in PipeWire's sink-to-monitor
path. At the low-latency setting (64 samples, 48 kHz) that is **1.333 ms** of software
latency against the 6.5 ms gate A2.3 budget for the whole physical round trip; the interface's
converters and USB queues are what decide that gate, and they are not in this loop.

## Xruns on this host

This container has no real-time priority, 2 vCPUs, and ran under a load average of about
120–165, so the small quanta are not xrun-free here and the counts are not a verdict about
Omarchy on the studio host. What they show is the shape: at 32 samples (0.67 ms cycles)
`xrunc` counted 65 xruns beside REAPER in 60 s and vloop's own callback 215; at 64 samples
30 beside REAPER and two lost bursts; at 128 samples 3; at 256, 512 and 1024 samples REAPER's
60 s runs had 0 `xrunc` xruns and no lost burst. `pw-top`'s summed node `ERR` rises far
faster than either callback count: it counts each late cycle at the node, the JACK callbacks
count a subset, and neither is hidden in the table. The load dropped to 55–99 by capture time,
after the pass.

## Gates

- A2.1 and A2.3 (physical cable loopback RTL, < 6.5 ms at 64 samples with 0 xruns): **not
  evaluated**. This is a virtual loop on a host without an interface or real-time scheduling.
  The harness is ready for the cabled run (`PORT_IN`/`PORT_OUT`).
- A5.2 (record and monitor a live input at 64 samples, 0 dropouts for 10 minutes): **not met
  here** — 30 `xrunc` xruns in REAPER's 60 s run at 64 samples on this loaded non-RT
  container. Unmeasured on the studio host.
- Software-path low-latency rule (measured in-graph RTL strictly below the Track-A 6.5 ms
  budget at 48 kHz / 64 samples, control matching): **PASS** — 1.333 ms, exactly one quantum,
  guarded in CI by `tests/test_reaper_low_latency.py`.

## Tests

`tests/test_reaper_low_latency.py` 11/11 (new: the committed evidence passes the low-latency
gate — 64-sample REAPER rows read exactly one quantum below the budget, the `vloop` control
reads the same, quantum settings dumps and `linux_audio_mode=0` are recorded, REAPER's 0/0
reported latency is recorded next to the measured round trip — and mutants fail: a planted
512-sample reading, an unstable reading, empty settings dumps, the wrong device mode).
`tests/test_reaper_rtl.sh` 30/30, `tests/test_vloop.sh` 78/78, `tests/test_xrunc.sh` 61/61
unchanged at the receipt commit. CI: the docs-lint lane runs the contract test on every PR.

## Raw output

[`2027-01-01-reaper-pipewire-low-latency/`](2027-01-01-reaper-pipewire-low-latency/):
`results.txt` (48 lines, the pass) and `console.txt` (start line with versions and the graph
settings, the pass output verbatim, the harness exit code); `quantum-settings-before.txt`,
`quantum-settings-forced-64.txt`, `quantum-settings-after.txt` (the recorded PipeWire quantum
settings at each stage); `reaper.ini` (REAPER's side of the device setting);
`settingsdemo-results.txt` (the dedicated forced-64 demonstration leg the settings dumps were
captured beside); `reported-latency.txt` (the `device BSIZE`/`RESULT`/`reported` lines of
every headless REAPER run); `reaper-64-x60-log.txt` / `vloop-64-x60-log.txt` /
`reaper-32-x60-log.txt` / `xrunc-reaper-64-log.txt` (the 60 s logs at the small quanta);
`pwtop-reaper-32-x60.txt` and `pwtop-reaper-64-x60.txt` (`pw-top -b` sample series);
`scheduling.txt` and `scheduling-during-64.txt` (`chrt -p` per audio thread — `SCHED_OTHER`,
priority 0 — taken beside the demonstration leg right after the pass);
`env.txt` (the `benchmarks/env.sh` block); `inputs.txt` (sha256 of every input, package
versions, the container); `pipewire-daemon.txt` and `wireplumber-daemon.txt` (the private
instance's logs); `libswell-build.txt`; `scripts/capture.sh` (the artifact-capture script
used for this dir, kept so the receipts stay repeatable).

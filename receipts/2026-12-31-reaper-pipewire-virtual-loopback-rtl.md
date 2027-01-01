# 2026-12-31: REAPER round-trip latency through PipeWire, virtual loop (software path), headless

## What this measures, and what it does not

REAPER's own contribution to round-trip latency, measured in samples with no hardware in the
loop: the audio path is REAPER's JACK output -> a PipeWire null sink -> that sink's monitor ->
REAPER's JACK input. Nothing in it converts or buffers audio the way an interface does, so the
numbers are the **software path only**. They are not a physical loopback RTL, they do not close
gate A2.1 or A2.3, and the interface's converters and USB queues come on top of them (the
2026-12-02 Volt 276 receipt measured 16.5 ms at 64 samples through PipeWire on a real
interface, against the 1.33 ms software path measured here). What this adds is a fresh,
independently verified measurement anyone can repeat without a cable or a display, on the same
harness that runs unchanged on a cabled interface.

Headline: at every quantum from 32 to 1024, REAPER's round trip was exactly **one quantum**,
identical to a standalone JACK client through the same loop, `min == max` in all 48 runs of the
pass. REAPER's engine adds no buffering of its own to the live-input round trip. At 64 samples
that is **1.33 ms measured software round-trip latency** at 48 kHz; the readings in ms for the
other quanta are 0.67 ms at 32, 2.67 ms at 128, 5.33 ms at 256, 10.67 ms at 512, 21.33 ms at
1024.

This run replicates the [2026-12-27 receipt](2026-12-27-reaper-pipewire-virtual-loopback-rtl.md)
on a different host at a later kernel and re-measures the same REAPER build: same one-quantum
reading at every size. Next to the
[2026-12-26 receipt](2026-12-26-reaper-pipewire-latency.md), whose loop also contains
`jack_iodelay` and reads two graph cycles, this loop contains REAPER alone and reads one.
Together the three say the same thing: each hop costs one graph cycle, and REAPER adds none of
its own in either measurement.

## Setup

- Host: an x86_64 LXC container (6 vCPU, 20 GB RAM, AMD EPYC 7443P) on a Proxmox host,
  Debian 12 (bookworm), kernel `7.0.14-37-pve`. No audio device is visible (`/dev/snd` absent,
  `interfaces: n/a` in `env.txt`), so the measurement is a software-path control, not a
  physical RTL.
- PipeWire / pipewire-jack `1.4.2-1~bpo12+1` and WirePlumber `0.5.8-1~bpo12+1` from
  bookworm-backports, no separate JACK server, PipeWire data threads `SCHED_OTHER` (this
  container grants no rtprio: `ulimit -r = 0`, `scheduling.txt`). A private PipeWire and
  WirePlumber instance on its own runtime dir (`graph.sh up /tmp/pw-rt`), with hardware
  discovery irrelevant since no hardware exists in the container.
- REAPER `7.86/linux-x86_64` (rev `f6d046`, Nov 13 2026), stock tarball from reaper.fm,
  sha256 `c2f9d861…03bedb` (`inputs.txt`), evaluation licence, **headless**: `libSwell.so`
  built from WDL `7e63ee35806a28d44cf02e7236a5c20ab34a5b2e` with `NOGDK=1` plus
  [`benchmarks/rtl/reaper/headless-swell-autoclick.patch`](../benchmarks/rtl/reaper/headless-swell-autoclick.patch),
  prepared by [`benchmarks/rtl/reaper/headless-setup.sh`](../benchmarks/rtl/reaper/headless-setup.sh).
  REAPER ran in JACK mode (`linux_audio_mode=0`) through `pw-jack` — PipeWire's JACK shim, no
  jackd — with `device MODE true JACK`, `IDENT_IN JackIn`, `IDENT_OUT JackOut` in every log.
  The version was read back at run time: `reaper 7.86/linux-x86_64` in every run log.
- Probe: the JSFX [`benchmarks/rtl/reaper/omarchy_rtl_probe`](../benchmarks/rtl/reaper/omarchy_rtl_probe)
  on one track (record input pair 1/2, monitor on, armed), driven by
  [`benchmarks/rtl/reaper/rtl.lua`](../benchmarks/rtl/reaper/rtl.lua) with the transport playing.
  The probe sends 16-sample bursts once a second and times their return through the loop in
  samples; `inpeak` 0.500-0.505 in every run confirms input actually reached the track.
- Harness: [`benchmarks/rtl/reaper_rtl.sh`](../benchmarks/rtl/reaper_rtl.sh). Per quantum, three
  8 s runs and one 60 s run for `vloop` (a standalone JACK client as the loop's own reference)
  and then REAPER, each a fresh process. A run is `ok` when it has a reading, `min == max`, at
  most the one burst sent before the loop was wired had no reading, and all four links held.
  Three xrun counters are kept apart: the client's own JACK xrun callback (REAPER exposes none,
  hence `xruns=NA` on its rows), the separate `xrunc` client beside the 60 s runs, and the
  summed `pw-top -b` ERR increases sampled once per second. Xruns alone do not fail a run; the
  gate decides.
- The graph's force-quantum was reset to 0 on harness exit (`console.txt` records
  `clock.force-quantum=0` before the pass and the reset is part of the harness trap);
  `env.txt` was captured after the run.

## Reproduce

```sh
echo 'deb http://deb.debian.org/debian bookworm-backports main' | sudo tee /etc/apt/sources.list.d/bookworm-backports.list
sudo apt-get update
sudo apt-get install -t bookworm-backports pipewire pipewire-bin pipewire-jack wireplumber   # pipewire 1.4.2, wireplumber 0.5.8
sudo apt-get install libjack-jackd2-dev build-essential git curl xz-utils pkg-config
REPO=<this checkout>
"$REPO/benchmarks/rtl/reaper/headless-setup.sh" /tmp/hl   # downloads REAPER 7.86, pins sha256, builds libSwell, vloop, xrunc
"$REPO/benchmarks/rtl/reaper/graph.sh" up /tmp/pw-rt      # private PipeWire + WirePlumber + loop sink
mkdir -p /tmp/rtl && cd /tmp/rtl
PIPEWIRE_RUNTIME_DIR=/tmp/pw-rt REAPER_DIR=/tmp/hl/reaper_linux_x86_64/REAPER \
  VLOOP=/tmp/hl/vloop XRUNC=/tmp/hl/xrunc \
  SIZES="32 64 128 256 512 1024" "$REPO/benchmarks/rtl/reaper_rtl.sh" final
"$REPO/benchmarks/rtl/reaper_rtl.sh" summarize final-results.txt
"$REPO/benchmarks/rtl/reaper/graph.sh" down /tmp/pw-rt    # stops exactly the pids it recorded
```

Note: pass `SIZES` explicitly. With `SIZES` unset the harness's shell default expands as a
single word, so the whole size list is measured as one run at the graph's default quantum —
this pass was rerun after that was observed; only the explicit-`SIZES` data is in this receipt.
On a studio desktop with a cable, the same steps plus `PORT_IN`/`PORT_OUT` set to the
interface's capture/playback ports measure the physical round trip; `X60SECS=600` gives the
ten-minute soak of gate A5.2.

## Results (48 kHz, virtual loop, final pass)

| Client | Quantum | BSIZE seen by the client | RTL short runs (samples) | RTL 60 s (samples) | RTL 60 s (ms) | Xruns in 60 s: own callback / xrunc | pw-top ERR increases in 60 s | Status |
| :--- | ---: | ---: | :--- | ---: | ---: | ---: | ---: | :--- |
| vloop | 32 | 32 | 32 / 32 / 32 | 32 | 0.67 | 230 / 241 | 13184 | MISSES x1 |
| reaper | 32 | 32 | 32 / 32 / 32 | 32 | 0.67 | NA / 20 | 8120 | MISSES x1 |
| vloop | 64 | 64 | 64 / 64 / 64 | 64 | 1.33 | 46 / 43 | 1142 | ok |
| reaper | 64 | 64 | 64 / 64 / 64 | 64 | 1.33 | NA / 8 | 2258 | MISSES x2 |
| vloop | 128 | 128 | 128 / 128 / 128 | 128 | 2.67 | 2 / 1 | 192 | ok |
| reaper | 128 | 128 | 128 / 128 / 128 | 128 | 2.67 | NA / 1 | 290 | ok |
| vloop | 256 | 256 | 256 / 256 / 256 | 256 | 5.33 | 1 / 0 | 6 | ok |
| reaper | 256 | 256 | 256 / 256 / 256 | 256 | 5.33 | NA / 0 | 4 | ok |
| vloop | 512 | 512 | 512 / 512 / 512 | 512 | 10.67 | 1 / 0 | 8 | ok |
| reaper | 512 | 512 | 512 / 512 / 512 | 512 | 10.67 | NA / 0 | 2 | ok |
| vloop | 1024 | 1024 | 1024 / 1024 / 1024 | 1024 | 21.33 | 1 / 0 | 0 | ok |
| reaper | 1024 | 1024 | 1024 / 1024 / 1024 | 1024 | 21.33 | NA / 0 | 0 | ok |

The table is `reaper_rtl.sh summarize results.txt`, unchanged. "MISSES" means a burst never
came back (lost with a cycle in an xrun): at 32 samples one of vloop's and one of REAPER's runs;
at 64 samples one of REAPER's short runs and its 60 s run. Every reading that did come back was
one quantum, `min == max` in all 48 runs — vloop and REAPER alike.

## Where the round trip goes

Buffer math for the software path: one PipeWire graph cycle is one quantum; a client cannot
read what it wrote in the same cycle, so the floor for this loop is one quantum. Measured: one
quantum, at every size, for a plain JACK client and for REAPER alike. So the round trip a
REAPER user hears when monitoring a live input through REAPER on PipeWire costs **exactly the
JACK cycle, nothing more**: no REAPER-side buffer, no extra cycle in PipeWire's sink-to-monitor
path. At 64 samples that is 1.33 ms of software latency, against the 6.5 ms gate A2.3 budget
for the whole physical round trip; the interface's converters and USB queues are what decide
that gate, and they are not in this loop.

As on 2026-12-27, REAPER reports the device as having **no latency at all**:
`GetInputOutputLatency()` returned input 0 / output 0 samples and `GetOutputLatency()` 0.0 s in
every run of this pass (`reported-latency.txt`), while the measured software round trip is one
quantum. Material recorded against this graph therefore lands one quantum late on the timeline
in REAPER 7.86/PipeWire 1.4.2 unless the device's latency is set by hand in Preferences >
Audio > Device.

## Xruns on this host

This container has no real-time priority and ran under a load average of about 68 to 85, so the
small quanta are not xrun-free here and the counts are not a verdict about Omarchy on the
studio host. What they show is the shape: at 32 samples (0.67 ms cycles) `xrunc` counted 20
xruns beside REAPER in 60 s and vloop's own callback 230; at 64 samples 8 xruns beside REAPER
and two lost bursts; at 128 samples 1 xrun beside REAPER; at 256, 512 and 1024 samples REAPER's
60 s runs had 0 `xrunc` xruns and no lost burst. `pw-top`'s node `ERR` rises far faster than
either callback count (about 140 per second at 32 samples): it counts each late cycle at the
node, the JACK callbacks count a subset, and neither is hidden in the table.

## Gates

- A2.1 and A2.3 (physical cable loopback RTL, < 6.5 ms at 64 samples with 0 xruns): **not
  evaluated**. This is a virtual loop on a host without an interface or real-time scheduling.
  The harness is ready for the cabled run (`PORT_IN`/`PORT_OUT`).
- A5.2 (record and monitor a live input at 64 samples, 0 dropouts for 10 minutes): **not met
  here**, 8 `xrunc` xruns in REAPER's 60 s run at 64 samples on this loaded non-RT container.
  Unmeasured on the studio host.

## Tests

`tests/test_reaper_rtl.sh` 30/30, `tests/test_vloop.sh` 78/78, `tests/test_xrunc.sh` 61/61 —
all at the receipt commit.

## Raw output

[`2026-12-31-reaper-pipewire-virtual-loopback-rtl/`](2026-12-31-reaper-pipewire-virtual-loopback-rtl/):
`results.txt` (48 lines, the pass) and `console.txt` (the pass output including the start
block with versions and graph settings); `reaper-64-x60-log.txt`, `vloop-64-x60-log.txt` and
`reaper-128-x60-log.txt` (the 60 s logs at the gate quanta, with the per-second probe counters);
`xrunc-reaper-64-log.txt`; `pwtop-reaper-32-x60.txt` and `pwtop-reaper-64-x60.txt` (`pw-top -b`
sample series); `reported-latency.txt` (REAPER's `GetInputOutputLatency`/`GetOutputLatency`
readback for every run); `scheduling.txt` (process scheduling classes and rtprio limits);
`inputs.txt` (sha256 of every input, package versions, the container) and `env.txt` (the
`benchmarks/env.sh` block); `reaper.ini`; `pipewire-daemon.txt` and `wireplumber-daemon.txt`
(the private instance's logs); `libswell-build.txt`.

# 2026-12-27: REAPER round-trip latency through PipeWire, virtual loop (software path), headless

## What this measures, and what it does not

REAPER's own contribution to round-trip latency, measured in samples with no hardware in the
loop: the audio path is REAPER's JACK output -> a PipeWire null sink -> that sink's monitor ->
REAPER's JACK input. Nothing in it converts or buffers audio the way an interface does, so the
numbers are the **software path only**. They are not a physical loopback RTL, they do not
close gate A2.1 or A2.3, and the interface's converters and USB queues come on top of them
(the 2026-12-02 Volt 276 receipt measured 16.5 ms at 64 samples through PipeWire on a real
interface, against a 1.33 ms software path here). What this adds is a measurement anyone can
repeat without a cable or a display, and a harness that runs unchanged on a cabled interface.

Headline: at every quantum from 32 to 1024, REAPER's round trip was exactly **one quantum**,
identical to a standalone JACK client through the same loop, `min == max` in all 48 runs of the
final pass. REAPER's engine adds no buffering of its own to the live-input round trip.

Next to the [2026-12-26 receipt](2026-12-26-reaper-pipewire-latency.md), which measured the
same REAPER build a day earlier: its loop also contains `jack_iodelay`
(`jack_delay:out -> REAPER -> sink -> jack_delay:in`) and read 128 frames at 64 and 256 at 128,
two client-to-client hops. This loop contains REAPER alone and reads one quantum. Together the
two say the same thing: each hop through the sink costs one graph cycle, and REAPER adds none
of its own in either measurement. The harnesses differ in what drives REAPER (that one runs
`tools/pipe-audio/daw_rtl.py` and `jack_iodelay` against REAPER under Xvfb; this one runs a
headless REAPER with an in-engine probe and needs no display server), so
`docs/reaper-pipewire-latency.md` and this harness are two ways to take the same measurement
with a cable.

## Setup

- Host: an x86_64 LXC container (6 vCPU, 14 GB RAM) on a Proxmox host, Debian 12 (bookworm),
  kernel `7.0.14-36-pve`. No audio device is visible (`/dev/snd` absent, `interfaces: n/a`), and
  the container grants no real-time priority (`ulimit -r` is 0): every audio thread ran
  `SCHED_OTHER` at nice 0 (`pass2-scheduling.txt`). The load average reported inside the
  container during the runs was 74 to 139 on 6 vCPUs (other tenants), so the xrun counts below
  are what a non-RT, loaded host produces, not what the studio host with `audio-rt.slice` does.
- PipeWire `1.4.2-1~bpo12+1` (`pipewire`, `pipewire-bin`, `pipewire-jack`,
  `libpipewire-0.3-modules`, `libspa-0.2-modules`) and WirePlumber `0.5.8-1~bpo12+1` from
  bookworm-backports, run as a private instance on their own `PIPEWIRE_RUNTIME_DIR`
  (`graph.sh up`). The graph is driven by PipeWire's timer-driven `Dummy-Driver` at 48 kHz,
  default quantum 1024, `clock.min-quantum` 32, `clock.max-quantum` 2048; no `dbus`, no rtkit
  (`pipewire-daemon.txt`, `wireplumber-daemon.txt`).
- REAPER `7.86/linux-x86_64` (rev `f6d046`, Nov 13 2026), stock tarball from reaper.fm,
  sha256 `c2f9d861…03bedb` (`inputs.txt`), evaluation licence, **headless**: REAPER's
  `readme-linux.txt` documents building `libSwell.so` from WDL with `NOGDK=1`; this run used
  WDL `7e63ee35` plus this repo's `benchmarks/rtl/reaper/headless-swell-autoclick.patch`
  (33 added lines, sha256 of the built `libSwell.so` `1eaf48d6…f12b35`, bit-identical on two fresh
  builds). No Xvfb, X11, GL or GTK is involved; REAPER's own `dlopen("libGL.so.1")` fails and
  is harmless. Device: JACK (`linux_audio_mode=0` in `reaper.ini`, `reaper.ini`), client name
  `REAPER`, ports `REAPER:out1/out2` and `REAPER:in1/in2`, 48 kHz, 16-bit reported. The project
  rate is set to the device rate by the driver. REAPER version was read back at run time:
  `REAPER 7.86/linux-x86_64` in every log.
- Probe: the JSFX `benchmarks/rtl/reaper/omarchy_rtl_probe` on one track (record input 1/2,
  monitor on, armed, default performance flags), transport playing. Every second it writes a
  16-sample burst of 0.5 to the track output and times the **onset** of the return on the record
  input on the same sample counter, so the reading is exact in samples and independent of
  REAPER's recorded-item latency compensation. Reference client: `vloop`
  (`benchmarks/rtl/reaper/vloop.c`), the same algorithm as a plain JACK client, through the same
  loop, so the two numbers differ only by what REAPER adds. `xrunc` counts xruns beside the 60 s
  runs.
- Harness: `benchmarks/rtl/reaper_rtl.sh`. Per quantum, three 8 s runs and one 60 s run for
  `vloop` and then REAPER, each a fresh process (REAPER start to first reading about 3 s). A run
  is `ok` when it has a reading, `min == max`, at most the one burst sent before the loop was
  wired had no reading, and all four links held. Three xrun counters are kept apart: the
  client's own JACK xrun callback (`xruns`, REAPER exposes none), the `xrunc` client's callback
  (`xrunc`), and `pw-top`'s per-node `ERR` increases summed over once-a-second samples
  (`pw_err`; `pw-top` resets that counter whenever a node is reconfigured, so deltas are taken
  per sample). xruns alone do not fail a run; the gate decides. Sources are the files in
  this PR, with their sha256 in `inputs.txt`. Pass 2 and pass 1 ran on the driver before its
  `reported` log line was added after pass 2 for the variants; nothing in the measurement path
  changed between the two.

## Reproduce

On Debian 12 the packages were `pipewire-bin libpipewire-0.3-0 libpipewire-0.3-common
libpipewire-0.3-modules libspa-0.2-modules pipewire-jack wireplumber` from bookworm-backports
(13 MB download, 42 MB on disk with `--no-install-recommends`), plus `libjack-jackd2-dev` for
the JACK headers and `libasound2`, which REAPER links; Arch's `pipewire-jack` ships the
headers. Nothing display-related is needed. Then:

```sh
benchmarks/rtl/reaper/headless-setup.sh /tmp/hl        # download + sha256, WDL, headless libSwell, probe, vloop, xrunc (about 10 s)
benchmarks/rtl/reaper/graph.sh up /tmp/pw-rt           # private PipeWire + WirePlumber + loop sink
mkdir -p /tmp/rtl && cd /tmp/rtl
PIPEWIRE_RUNTIME_DIR=/tmp/pw-rt REAPER_DIR=/tmp/hl/reaper_linux_x86_64/REAPER \
  VLOOP=/tmp/hl/vloop XRUNC=/tmp/hl/xrunc $REPO/benchmarks/rtl/reaper_rtl.sh final
$REPO/benchmarks/rtl/reaper_rtl.sh summarize final-results.txt
benchmarks/rtl/reaper/graph.sh down /tmp/pw-rt         # stops exactly the pids it recorded
```

Variants: `PW_FORCE=0` leaves the quantum to the PipeWire config. For this repo's drop-in,
`graph.sh up /tmp/pw-rt /tmp/xdg-config` with the drop-in under
`/tmp/xdg-config/pipewire/pipewire.conf.d/`, then `PW_FORCE=0 SIZES=64 benchmarks/rtl/reaper_rtl.sh dropin`.
On a studio desktop the same steps are: install the drop-in to
`~/.config/pipewire/pipewire.conf.d/`, restart `pipewire`, set REAPER's audio device to JACK
(Preferences > Audio > Device, or `linux_audio_mode=0` in `reaper.ini`), and run the harness
against the user's instance (omit `PIPEWIRE_RUNTIME_DIR`). With a cable from the interface's
output 1 to input 1, set `PORT_IN=<capture port> PORT_IN2=… PORT_OUT=<playback port> PORT_OUT2=…`
and the same probe measures the physical round trip; `X60SECS=600` gives the 10-minute soak of
gate A5.2.

## Results (48 kHz, virtual loop, final pass)

| Client | Quantum | BSIZE seen by the client | RTL short runs (samples) | RTL 60 s (samples) | RTL 60 s (ms) | Xruns in 60 s: own callback / xrunc | pw-top ERR increases in 60 s | Status |
| :--- | ---: | ---: | :--- | ---: | ---: | ---: | ---: | :--- |
| vloop | 32 | 32 | 32 / 32 / 32 | 32 | 0.67 | 61 / 56 | 12679 | MISSES x1 |
| reaper | 32 | 32 | 32 / 32 / 32 | 32 | 0.67 | NA / 40 | 14878 | MISSES x2 |
| vloop | 64 | 64 | 64 / 64 / 64 | 64 | 1.33 | 18 / 19 | 2774 | ok |
| reaper | 64 | 64 | 64 / 64 / 64 | 64 | 1.33 | NA / 3 | 2368 | ok |
| vloop | 128 | 128 | 128 / 128 / 128 | 128 | 2.67 | 12 / 11 | 795 | ok |
| reaper | 128 | 128 | 128 / 128 / 128 | 128 | 2.67 | NA / 2 | 1324 | MISSES x1 |
| vloop | 256 | 256 | 256 / 256 / 256 | 256 | 5.33 | 1 / 0 | 169 | ok |
| reaper | 256 | 256 | 256 / 256 / 256 | 256 | 5.33 | NA / 0 | 313 | ok |
| vloop | 512 | 512 | 512 / 512 / 512 | 512 | 10.67 | 1 / 0 | 35 | ok |
| reaper | 512 | 512 | 512 / 512 / 512 | 512 | 10.67 | NA / 0 | 40 | ok |
| vloop | 1024 | 1024 | 1024 / 1024 / 1024 | 1024 | 21.33 | 1 / 0 | 0 | ok |
| reaper | 1024 | 1024 | 1024 / 1024 / 1024 | 1024 | 21.33 | NA / 0 | 0 | ok |

The table is `reaper_rtl.sh summarize pass2-results.txt`, unchanged. "MISSES" means a burst
never came back (lost with a cycle in an xrun): at 32 samples one of vloop's short runs and one
of REAPER's short runs plus its 60 s run; at 128 samples two bursts in REAPER's 60 s run. Every
reading that did come back was one quantum, in every run.

An independent first pass (`pass1-results.txt`, 48 runs, 19 min 48 s, same host, same graph)
gave the same one-quantum readings at every size for both clients. It ran the first revision of
the probe: REAPER's JSFX already sent 16-sample bursts, `vloop` still sent single samples, and
`xrunc` was only recorded beside REAPER's runs. Its xrun counts tell the same story: REAPER's
`xrunc` counted 24 / 2 / 0 / 0 / 1 / 0 in the 60 s runs from 32 to 1024, `vloop`'s own callback
260 / 57 / 12 / 3 / 1 / 1, with bursts lost at 32 and 64. Its `pw_err` column comes from an
earlier `pw-top` ERR rule (a before/after difference of a counter that resets on
reconfiguration), which is why those values are negative; the final pass's column is the
summed per-sample increase described under Setup.

### Variants

| Config | Quantum forced | BSIZE seen | RTL vloop / REAPER | Xruns |
| :--- | :--- | ---: | :--- | :--- |
| shipped config, nothing forced (`PW_FORCE=0`) | no | 1024 | 1024 / 1024 | 0 in six 8 s runs, `pw-top` ERR +0 |
| this repo's drop-in `jack.properties = { node.latency = 64/48000 }` (`PW_FORCE=0`) | no | **1024** | **1024 / 1024** | 0 in eight runs including two 60 s runs |
| probe track with `I_PERFFLAGS=3` (no anticipative FX, no media buffering), forced 64 | 64 | 64 | 64 / 64 | `vloop` 4/8 s, `pw-top` ERR +194 to +663 |

Two of those rows matter beyond this run:

> **Correction, 2026-12-30:** the drop-in row and the next bullet tested the file under
> `pipewire.conf.d`, which JACK clients do not read. From `jack.conf.d`, where the package installs
> it, the same drop-in gives REAPER 64 samples on the same PipeWire version. See the
> [follow-up receipt](2026-12-30-reaper-setup-verification.md#1-drop-in-location).

- The drop-in did not move this graph. With it installed and nothing forced, both clients still
  saw `bsize=1024` and measured 1024 samples, with `node.lock-quantum=true` on REAPER's node:
  PipeWire 1.4.2's JACK shim locks the graph quantum, so a client-arrived `node.latency`
  request does not lower it here. The 2026-12-02 receipt saw the same drop-in deliver 64
  samples on a hardware graph under PipeWire 1.6.12, so the difference is version- or
  graph-dependent and was not isolated further. Until that is understood, a 64-sample studio
  should not rely on the drop-in alone on this PipeWire version; `clock.force-quantum` (or
  `omarchy-studio quantum profile`, which uses it) is what moved the quantum here.
- REAPER reports the device as having no latency at all: `GetInputOutputLatency()` returns
  two values, input 0 and output 0 samples, and `GetOutputLatency()` is 0.0 s, at every
  quantum (`reported-latency.txt`, from `reported-results.txt`, a rerun after pass 2 with
  the driver logging that line; its readings are the same one quantum per size). While the
  measured round trip is
  one quantum, REAPER compensates recordings and playback by zero samples. Against the
  AGENTS.md rule to publish buffer math next to measured RTL: the driver reports 0/0 and the
  measured software round trip is 1 x quantum (21.33 ms at 1024, 1.33 ms at 64). Material
  recorded against this graph therefore lands one quantum late on the timeline in REAPER
  7.86/PipeWire 1.4.2 unless the device's latency is set by hand in Preferences > Audio >
  Device.

## Where the round trip goes

Buffer math for the software path: one PipeWire graph cycle is one quantum; a client cannot
read what it wrote in the same cycle, so the floor for this loop is one quantum. Measured: one
quantum, at every size, for a plain JACK client and for REAPER alike. So the round trip a
REAPER user hears when monitoring a live input through REAPER on PipeWire costs **exactly the
JACK cycle, nothing more**: no REAPER-side buffer, no extra cycle in PipeWire's sink-to-monitor
path. At 64 samples that is 1.33 ms of software latency, against the 6.5 ms gate A2.3 budget
for the whole physical round trip; the interface's converters and USB queues are what decide
that gate, and they are not in this loop.

What REAPER itself reports as the device latency (what it compensates recordings and playback
with) is in the variants section; it is a different number from the measured round trip, which
is why the probe measures on its own counter rather than trusting the reported figure.

## Xruns on this host

This container has no real-time priority and ran under a load average of 74 to 139, so the
small quanta are not xrun-free here and the counts are not a verdict about Omarchy on the
studio host. What they show is the shape: at 32 samples (0.67 ms cycles) `xrunc` counted 40
xruns beside REAPER in 60 s and bursts were lost; at 64 samples 3 xruns and no lost burst; at
128 samples 2 xruns and two lost bursts in REAPER's 60 s run; at 256, 512 and 1024 samples
REAPER's 60 s runs had 0 `xrunc` xruns and no lost burst. `vloop`'s own callback and `xrunc`
agree with each other within a few counts in every 60 s run, while `pw-top`'s node `ERR` rises
far faster (about 120 per second on the client node at 32 samples): it counts each late cycle
at the node, the JACK callback counts a subset, and neither is hidden in the table.

## What was learned about headless REAPER (all measured on this host)

- Startup blocks on two modal dialogs, REAPER's first-run "portable install, scan plugin
  paths?" (answered No) and the evaluation notice (answered Still Evaluating), and `-nosplash`
  does not skip them. The headless `libSwell.so` patch presses those buttons after 1.5 s and
  nothing else; a ReaScript error dialog, for instance, is left alone and the caller times out.
- A script passed on the command line runs; transport commands it issues during REAPER's own
  startup are dropped (`GetPlayState()` stays 0), so the driver starts the transport half a
  second in from a deferred loop.
- The record input reaches an armed, monitored track's FX chain only while the transport
  runs: stopped, the probe saw `inpeak=0.000`; playing, `0.500`. A plain monitored track with
  no FX does pass audio with the transport stopped (the 2026-12-26 receipt measured it that
  way), so the stopped-state monitor path does not run the FX chain.
- A block that is digital zero except for one interior sample does not leave REAPER's output
  chain (a 1-sample impulse train never reached the far side), while 16- and 1024-sample bursts
  and a single sample plus a -60 dBFS floor all do. The probe therefore sends bursts and times
  their onset.
- In JSFX, `in_pin:`/`out_pin:` lines are functional: `out_pin:none` disconnected the probe's
  output. `TrackFX_GetParam` returns a JSFX slider's actual value in its declared range.
- REAPER's JACK client is `REAPER` (uppercase) with ports `REAPER:out1`, `REAPER:in1`;
  `pw-top`'s `ERR` is reset by any node reconfiguration.

## Gates

- A2.1 and A2.3 (physical cable loopback RTL, < 6.5 ms at 64 samples with 0 xruns): **not
  evaluated**. This is a virtual loop on a host without an interface or real-time scheduling.
  The harness is ready for the cabled run (`PORT_IN`/`PORT_OUT`).
- A5.2 (record and monitor a live input at 64 samples, 0 dropouts for 10 minutes): **not met
  here**, 3 `xrunc` xruns in REAPER's 60 s run at 64 samples on this loaded non-RT container.
  Unmeasured on the studio host.

## Tests

`tests/test_vloop.sh` 78/78 (new: the probe algorithm against the scripted fake JACK with loops
of known length, block-aligned and not; the too-early-return rule; no feedback; the burst
shape; arguments; failure paths). `tests/test_reaper_rtl.sh` 30/30 (new: the harness against
stub PipeWire tools and clients: result lines, the uppercase client name, link counting, the
reset-proof ERR sum, which conditions fail a run, the force-quantum reset on exit, `PW_FORCE=0`,
`summarize`). `tests/test_xrunc.sh` 61/61 unchanged with the fixture extended to four ports,
`jack_deactivate` and a `FAKE_JACK_LOOP_DELAY` loop. Neighbours: `tests/test_bench_harness.sh`
30/30, `tests/test_bench_gate.sh` 55/55.

## Raw output

[`2026-12-27-reaper-pipewire-virtual-loopback-rtl/`](2026-12-27-reaper-pipewire-virtual-loopback-rtl/):
`pass2-results.txt` (48 lines, the final pass) with `pass2-pw-top-samples.txt`,
`pass2-scheduling.txt`, `pass2-console.txt`, both clients' 60 s logs at 256, the REAPER
`pw-top` sample files at 32 and 256 and the `xrunc` log at 32; `pass1-results.txt` with its
samples and scheduling snapshot; `default-`, `dropin-`, `perfflags3-` and `reported-results.txt`
with the two settings dumps, `reported-latency.txt` and `reaper-reported-latency-probe.txt`;
`inputs.txt` (sha256 of every input, package versions, the container) and `env.txt` (the
`benchmarks/env.sh` block); `reaper-strings-rev.txt`; `reaper.ini`;
`pipewire-daemon.txt` and `wireplumber-daemon.txt` (the private instance's logs);
`libswell-build.txt`.

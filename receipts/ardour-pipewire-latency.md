# 2026-12-31 — Ardour 9.10 on PipeWire-JACK at 48 kHz / 32 samples (in-graph round trip)

**Measured in-graph round trip: 64.000 frames = 1.333 ms at 48 kHz / 32-frame buffer** (3 passes,
identical final reading; worst single reading 64.002 frames = 1.3338 ms). Ardour's master bus adds
a constant **32 frames** over one 32-frame graph cycle — the same `quantum + 32` constant measured at
64 and 128 frames on 2026-12-27. **This is a software in-graph loop, not physical RTL**: no cable,
converters or USB interface were in the path, and audible dropouts were not assessed. **61 JACK
xruns** were counted over the three 8-second passes (13 / 6 / 42): the built-in Apple J316 codec's
playback period is 128 frames, larger than a 32-sample quantum.

![qpwgraph screenshot of the live PipeWire graph at 48 kHz / 32 samples: jack_delay in/out connected to ardour Master/audio_in 1 and Master/audio_out 1, beside the Ardour window showing Audio 48 kHz and I/O Latency 667 µs](ardour-pipewire-latency/qpwgraph-48000-32.png)

## 1. What this receipt does and does not measure

| Quantity | Definition | Measured here? |
| :--- | :--- | :--- |
| Graph quantum/rate at 32 samples | `pw-top` per-node QUANT/RATE, `xrunc`'s `bufsize`/`rate` | **Yes**: 32 / 48000 |
| In-graph round trip | `jack_delay:out -> ardour Master/audio_in 1 -> master bus -> Master/audio_out 1 -> jack_delay:in`, fully inside PipeWire-JACK | **Yes** (64.000 frames = 1.333 ms) |
| Xruns at 32 samples | JACK xrun callbacks (`xrunc`), node ERR counters (`pw-top`) | **Yes**: 13 / 6 / 42 per 8 s pass |
| Physical round-trip latency (RTL) | Electrical cable, interface output -> input (GATES A2.1/A2.3) | **No**: no loopback cable |
| Audible dropouts | Listening | **Not assessed** |

The in-graph number is **not** RTL and must not be compared with the 6.5 ms bar: it excludes
converters, the ALSA/USB buffering and the analog path. A 32-frame graph cycle is 0.667 ms; the
measured 64 frames are **2 graph cycles** (one quantum + Ardour's constant 32 frames).

**Related receipts.** Same host, same built-in codec, same Ardour major version, but at 64 and
128 samples with a pass-through control client: [Ardour on PipeWire-JACK at low latency
(2026-12-27)](../docs/pro-audio/ardour-pipewire-receipt.md) reads `quantum + 32` = 96 frames
(2.000 ms) at 64 and 160 frames (3.333 ms) at 128. Virtual-loop controls on other hosts:
[Ardour 7.3 virtual loopback](2026-12-27-ardour-pipewire-latency.md) (2 x quantum + 32, ephemeral
container, PipeWire 0.3.65) and [REAPER virtual loopback](2026-12-27-reaper-pipewire-virtual-loopback-rtl.md).
At 32 frames the in-graph reading continues the same line: **32 + 32 = 64**.

## 2. Hardware and software tested

| Item | Value |
| :--- | :--- |
| Computer | MacBook Pro (16-inch, M1 Max, 2021) (`aarch64`) |
| Audio device | Built-in Apple J316 codec (`platform-sound`); no USB interface attached, no cable |
| Kernel | `linux-aurora 7.3.0.aurora6-1` (running `7.3.0-6-2-egpu-ARCH`, `PREEMPT_DYNAMIC`) |
| PipeWire | `pipewire 1:1.6.12-1`, `pipewire-jack 1:1.6.12-1`, `pipewire-audio 1:1.6.12-1` |
| WirePlumber | `0.5.19-1` |
| Ardour | `ardour 9.10-1` (`/usr/lib/ardour9/ardour-9.10.0`, backend `JACK/Pipewire`) |
| JACK tools | `jack-example-tools 4-2` (`jack_iodelay`, `jack_lsp`, `jack_connect`), `alsa-lib 1.2.16.1-1` |
| Screenshot tool | `qpwgraph 1.0.5-1`, `grim` on the live Hyprland/Wayland session (3456x2234) |
| Load | loadavg 2.2-2.5 during the run (shared host; other lanes resident) |
| Measurement commit | `1a648767274cd9de1956dafd47cd272c6039c677` ([`loopback.sh`](../benchmarks/rtl/loopback.sh), [`xrunc.c`](../benchmarks/rtl/xrunc.c)) |

Pre-state: `clock.force-quantum = 0`, `clock.force-rate = 0`, `clock.quantum = 1024`,
`clock.rate = 48000`, `clock.min-quantum = 32`. Ardour's user config was a single 104-byte file
(`audio-backend=JACK`, no engine state — the first launch opens the Audio/MIDI Setup dialog on the
ALSA default), restored byte-identical afterwards.

## 3. Method

1. **Ardour session.** Converted the empty user config to the seeded form documented in the
   2026-12-27 receipt (backend `JACK/Pipewire` inside `<Extra><AudioMIDISetup><EngineStates>`,
   `sample-rate=48000`, `buffer-size=32`, plus `.a9` and `<no-memory-warning/>`), then launched
   `ardour9 -N g20probe32 -P -n -a` on the live desktop session. No separate `jackd` was started;
   PipeWire owned the graph clock.
2. **Route (master bus, no track).** Empty session, transport stopped; linked only
   `jack_delay:out -> ardour:Master/audio_in 1` and `ardour:Master/audio_out 1 -> jack_delay:in`.
   Ardour's auto-link `Master/audio_out 2 -> Built-in Audio Headphones:playback_FR` stayed; the
   headphones sink was muted (`wpctl set-mute` verified `[MUTED]` at volume 0.40) and served only
   to keep an ALSA node driving a hardware-clocked graph. No microphone was linked.
3. **Harness.** `benchmarks/rtl/loopback.sh pw` (the same harness as the 64-sample receipt):
   each run forces `clock.force-quantum 32`, starts `pw-jack jack_iodelay`, connects the two loop
   ports, runs `xrunc 8` (which prints `bufsize`/`rate` and counts xrun callbacks), and reads
   `jack_iodelay`'s last `total roundtrip latency`. `clock.force-rate 48000` was set for the run;
   the harness resets `clock.force-quantum` on exit and the wrapper restored both overrides.

Exact commands (executed on the host from the scratch harness directory):

```sh
pw-metadata -n settings 0 clock.force-rate 48000
PORT_IN='ardour:Master/audio_out 1' PORT_OUT='ardour:Master/audio_in 1' \
PW_FORCE=1 SIZES=32 RUNS=3 X60=0 ./loopback.sh pw ardour32
```

Evidence leg (quantum check and screenshot), same route recreated live:

```sh
pw-metadata -n settings 0 clock.force-quantum 32
pw-jack stdbuf -oL jack_iodelay &
pw-jack jack_connect 'ardour:Master/audio_out 1' jack_delay:in
pw-jack jack_connect jack_delay:out 'ardour:Master/audio_in 1'
timeout 10 pw-top -b > pwtop-active-quantum32.txt     # QUANT/RATE/ERR per node
qpwgraph & grim -o eDP-1 qpwgraph-48000-32.png         # screenshot of the connection graph
```

## 4. Results

**Round trip and xruns** (`raw/results.txt`, `raw/ardour32-iod-32-*.log`, `raw/ardour32-xr-32-*.log`):

| Run | `bufsize` | `rate` | Final reading | Frames (worst reading) | Xruns (8 s) | `extra loopback latency` |
| ---: | ---: | ---: | :--- | :--- | ---: | ---: |
| 1 | 32 | 48,000 Hz | 64.000 frames / 1.333 ms | 64.001 | 13 | 31 |
| 2 | 32 | 48,000 Hz | 64.000 frames / 1.333 ms | 64.000 | 6 | 31 |
| 3 | 32 | 48,000 Hz | 64.000 frames / 1.333 ms | 64.002 | 42 | 32 |

- `jack_iodelay` reports `new playback latency: [16, 16]` / `new capture latency: [16, 16]` per
  port group at this quantum (16 + 16 = 32 frames of the 64) and measured 64.000 frames end to end,
  stable to ±0.002 frame across 32 readings per pass.
- **Xruns are real and expected at 32 samples on this codec**: the built-in J316 playback period is
  128 frames (see the 2026-12-27 receipt), so a 32-frame graph resyncs continuously; the JACK
  counter recorded 13 / 6 / 42 xruns in the three 8-second passes. The round-trip readings stayed
  valid throughout; audible quality was not assessed.
- `pw-top` during the live 32-sample route (`raw/pwtop-active-quantum32.txt`): the driving ALSA
  capture node ran `R 84 QUANT=32 RATE=48000`; over the 10-second sample the node ERR counters moved
  ardour 198→205, jack_delay 3→24, ALSA capture 137→151.
- Ardour's own status bar in the screenshot shows **Audio: 48 kHz 0.7 ms** and
  **I/O Latency: 667 µs** (= 32 frames at 48 kHz).

**Screenshot** (`qpwgraph-48000-32.png`, taken 14:37:59Z with the route live): left, the Ardour
window (empty session, 48 kHz, I/O latency 667 µs, PDC 0); right, `qpwgraph` showing `jack_delay`
(`in`/`out`) and its green connections to `ardour` `Master/audio_in 1` and `Master/audio_out 1`,
with the `Built-in Audio Headphones playback_FR` link from Master out 2, the microphone source node
(unlinked), and the MIDI bridge nodes. A system notification overlaps the qpwgraph toolbar; the
graph area is unobstructed. Screenshot `identify`: PNG 3456x2234 sRGB, 708,640 bytes.

**Timestamped log** (`raw/timestamped-log.txt`, verbatim excerpt):

```text
utc=2026-12-31T14:36:20Z event=measurement-start pre_force_quantum=0 pre_force_rate=0
utc=2026-12-31T14:36:20Z event=clock-force rate=48000 quantum=32 command='pw-metadata -n settings 0 clock.force-rate 48000; harness forces quantum 32'
utc=2026-12-31T14:37:09Z event=measurement-complete rc=0 results=ardour32-results.txt
utc=2026-12-31T14:37:09Z event=clock-restored force_quantum=0 force_rate=0
utc=2026-12-31T14:37:52Z event=screenshot-start force_quantum=0 force_rate=0
utc=2026-12-31T14:37:54Z event=route-made command='pw-jack jack_connect "ardour:Master/audio_out 1" jack_delay:in'
utc=2026-12-31T14:37:54Z event=route-made command='pw-jack jack_connect jack_delay:out "ardour:Master/audio_in 1"'
utc=2026-12-31T14:37:59Z event=screenshot-taken file=/var/tmp/g20-ardour32/artifacts/qpwgraph-48000-32.png bytes=708640 command='grim -o eDP-1'
utc=2026-12-31T14:41:06Z event=ardour-config-restored sha256=e98838c28bb21054f425adbf5d5d4019da25a1dbcb591d35d302297e14e7d099
utc=2026-12-31T14:41:06Z event=clock-verified force_quantum=0 force_rate=0
```

**Status:** `ok` (3 passes wired and measured; in-graph/software only) — xruns present at 32 samples
on the built-in codec; physical RTL not measured; audible dropouts not assessed.

## 5. Limits and notes

- In-graph only: no electrical loopback, so this does **not** close GATES A2.1/A2.3 (which also
  require 32 samples on a class-compliant USB interface). The measurement is the Ardour master
  bus, not a record-armed input-monitored track; there is no 32-sample virtual-track reading here.
- The 32-frame pass is two cycles: one 32-frame graph cycle (JACK reported 16 in + 16 out) plus
  Ardour's constant 32 frames, consistent with the `quantum + 32` readings at 64 and 128 frames.
- The codec's 128-frame playback period is why the 32-sample setting xruns 6-42 times per 8 s;
  treat 32 samples as a latency ceiling check on this host, not a recommendation.
- Host was shared (loadavg ≈ 2.2-2.5); the reading was sample-stable regardless.
- The measurement ran against commit `1a648767274c` with the committed `benchmarks/rtl/loopback.sh`
  (sha256 `39af1afc…`) and `benchmarks/rtl/xrunc.c` (sha256 `f1f97404…`), copied unchanged to the host.

## 6. Raw artifacts

`receipts/ardour-pipewire-latency/` (SHA-256 in `SHA256SUMS`):

- `qpwgraph-48000-32.png` — the connection-graph screenshot described above.
- `raw/results.txt` — harness result lines (one per run).
- `raw/ardour32-iod-32-{1,2,3}.log`, `raw/ardour32-xr-32-{1,2,3}.log` — `jack_iodelay` and `xrunc` output per run.
- `raw/pwtop-active-quantum32.txt` — live `pw-top -b` sample at the forced 32-sample route (QUANT/RATE/ERR per node).
- `raw/pwtop-during-measurement.txt` — per-2 s `pw-top` snapshots during the measurement (single-sample batch; shows idle client rows only).
- `raw/timestamped-log.txt` — the timestamped event log quoted above.
- `raw/00-prestate.log`, `raw/pre-*.txt` — versions, metadata, wpctl and pw-top pre-state.
- `raw/ardour-stderr.log` — Ardour 9.10 launch log (user config loaded, no backend error).
- `raw/jack-ports-after-ardour.txt`, `raw/jack-connections-after-ardour.txt` — ports and auto-links after launch.
- `raw/screenshot-iodelay.log`, `raw/screenshot-jack-lsp.txt`, `raw/screenshot-jack-connections.txt`, `raw/screenshot-sink-volume.txt`, `raw/screenshot-identify.txt` — graph state captured with the screenshot (route live, sink `[MUTED]`).
- `scripts/` — `capture-pre.sh`, `start-ardour2.sh`, `run-measurement.sh`, `capture-screenshot.sh`, `capture-pwtop-active.sh`, `cleanup-host.sh`, `remove-scratch.sh`.
- `ardour-config-as-seeded/config` (buffer-size 32 engine state) and `config-pre-experiment` (the original 104-byte config).

Sanitization: the private hostname and PipeWire client user in `wpctl` output are replaced with
`studio-host`, the PipeWire session cookie is `<redacted>`, home-directory paths are shortened to
`~`, and trailing whitespace is trimmed from text artifacts.

## 7. Reproduce

```sh
# host prerequisites (Arch, PipeWire 1.6.12, jack-example-tools, ardour 9.10, qpwgraph, grim)
# 1. seed ~/.config/ardour9 as in ardour-config-as-seeded/ (config + .a9 + instant.xml with <no-memory-warning/>)
# 2. launch on the desktop session and wait for Master ports:
ardour9 -N g20probe32 -P -n -a
pw-jack jack_lsp | grep '^ardour:Master/'
# 3. measure (harness forces clock.force-quantum 32 per run, resets it at exit):
pw-metadata -n settings 0 clock.force-rate 48000
PORT_IN='ardour:Master/audio_out 1' PORT_OUT='ardour:Master/audio_in 1' \
  PW_FORCE=1 SIZES=32 RUNS=3 X60=0 ./loopback.sh pw ardour32
# 4. evidence: route live + pw-top -b + qpwgraph + grim (see scripts/capture-screenshot.sh)
# 5. restore clock.force-rate 0 and the pre-experiment config
```

## 8. Host changes and cleanup

Pre-registered and reverted on the host: Ardour launched on the live desktop session (stopped
afterwards; the experiment left three Ardour cache/config files that were removed), the Ardour
config seeded and restored to the original 104-byte file (sha256 `e98838c2…` verified), the
headphones sink muted during the route and unmuted at its 0.40 volume afterwards,
`clock.force-rate`/`clock.force-quantum` set only for the runs and verified back at `0`.
Scratch `/var/tmp/g20-ardour32` removed. No package, kernel, boot or firmware change.

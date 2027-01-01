# Record, mix, and export music and podcasts on PipeWire

The day-to-day Omarchy studio loop — set up the graph, record, mix, export — runs
entirely on PipeWire: REAPER and Ardour are JACK clients on `pipewire-jack`,
quick captures are `pw-record`, and every deliverable is a file you can measure.
This guide walks that loop with the steps that were verified end to end on
2026-12-30: a two-voice podcast call captured through a PipeWire bus, recorded
into headless REAPER 7.86 on PipeWire-JACK at 48 kHz / 128 frames with zero
xruns, mixed with a known -3 dB / +3 dB pan split, rendered to 24-bit WAV, and
transcoded to FLAC and MP3 that measured back exactly. Raw evidence: the
[workflow receipt](../receipts/2026-12-30-music-podcast-pipewire-workflow.md)
and its committed [raw evidence directory](../receipts/pipe-audio/workflow-48000-128/).

The lab had **no audio hardware** (container, no `/dev/snd`); its microphones and
speakers are PipeWire null sinks. Every command below is the same on Omarchy
hardware — only the node names change (`system:capture_1` instead of a bus
monitor). Only a run with a cabled interface can satisfy the [A2/A5 hardware
gates](../GATES.md); the REAPER and Ardour device setup and measurement
procedures for that are in the [REAPER latency guide](reaper-pipewire-latency.md)
and [Ardour latency guide](ardour-pipewire-latency.md), and every measured DAW
row with its pass/fail scope lives in the
[Pro Audio Verification Matrix](pro-audio/verification-matrix.md).

## Prerequisites

- Omarchy with PipeWire and WirePlumber (the default session), or
  [`omarchy-studio-base`](../README.md) for the tuned drop-ins.
- `pipewire-bin` (`pw-cli`, `pw-link`, `pw-record`, `pw-play`, `pw-metadata`,
  `pw-top`), `jack-example-tools` (`jack_lsp`, `jack_connect`, `jack_iodelay`),
  `wireplumber` (`wpctl`), `sox` and `ffmpeg` for measuring what you made.
- A DAW for tracking and mixing: REAPER (day-to-day setup in the
  [REAPER workflow guide](reaper-pro-audio-workflow.md) and device measurement
  in the [REAPER latency guide](reaper-pipewire-latency.md)), Ardour (the
  [Ardour guide](ardour-pipewire-latency.md), day-to-day session flow in the
  [Ardour workflow guide](ardour-pro-audio-workflow.md)), or Bitwig (talks to
  PipeWire natively; see its [latency notes](bitwig-pipewire-latency.md)).

## Check the graph before you record

```sh
wpctl status                     # sinks, sources, profile, volume
pw-jack jack_lsp -cptL           # every port, physical or client, with links
pw-top                           # who is running, at what quantum, and xruns
```

- Select the interface's **Pro Audio** profile for tracking (all channels, no
  rate resampling) — the [USB rule](../packaging/omarchy-studio-base/51-omarchy-studio-proaudio.conf)
  requests it automatically on matched devices. Mix on the normal profile with
  your monitors as the default sink: `wpctl set-default <ID>` from the number
  `wpctl status` shows. New playback clients land on the default sink: put
  headphones there, not your interface you are also tracking through.
- Pick the quantum by the work: **64 frames for tracking**, **128 or more for
  mixing and export**. The verified run forced 128/48000 with
  `pw-metadata -n settings 0 clock.force-quantum 128` (and `clock.force-rate
  48000`) and REAPER's device block read exactly 128 — the receipt logs `device
  BSIZE true 128`. Forcing the clock affects every client; save both values
  with `pw-metadata -n settings` first and restore those, not the defaults.

## Verified low-latency settings

Every setting below comes from a committed receipt on this repo's PipeWire
stack, summarized alongside the full cross-DAW scope in the
[Pro Audio Verification Matrix](pro-audio/verification-matrix.md).

### PipeWire and WirePlumber drop-ins

- **USB interface Pro Audio profile and ALSA buffer:**
  [`51-omarchy-studio-proaudio.conf`](../packaging/omarchy-studio-base/51-omarchy-studio-proaudio.conf)
  selects the Pro Audio profile on matched USB interfaces and sets a 4 × 32
  frame ALSA buffer with a 64-sample latency cap (9.15 ms physical loopback on
  a Volt 276 at 64 frames vs. 16.6 ms before; see the
  [Volt 276 USB buffer receipt](../receipts/2026-12-02-volt276-usb-buffer.md)).
  Raise that USB buffer before setting a quantum above 64 on a matched device.
- **PipeWire-JACK default quantum:** install
  [`51-omarchy-studio-jack-latency.conf`](../packaging/omarchy-studio-base/51-omarchy-studio-jack-latency.conf)
  under `~/.config/pipewire/jack.conf.d/` (or `/etc/pipewire/jack.conf.d/`).
  Placed in `pipewire.conf.d/`, the same file has no effect and REAPER stays at
  1024 frames ([setup verification receipt](../receipts/2026-12-30-reaper-setup-verification.md#1-drop-in-location)).
- **Runtime quantum and rate:** switch with `omarchy-studio quantum set 64`
  (tracking), `128` or `256` (mixing), or `0` (clear override), or directly via
  `pw-metadata -n settings 0 clock.force-rate 48000` and
  `pw-metadata -n settings 0 clock.force-quantum 64`. Save the prior values
  from `pw-metadata -n settings` first and restore them after the session.

### Verified DAW settings and measured receipts

| DAW | Verified device & buffer settings | Measured software-path / in-graph RTL @ 48 kHz | Receipts |
| :--- | :--- | :--- | :--- |
| **REAPER 7.86** | **JACK** (`linux_audio_mode=0` in `~/.config/REAPER/reaper.ini`; follows PipeWire quantum). For overdubs, set input manual offset in **Options → Preferences → Audio → Recording** because REAPER reports 0/0 latency on PipeWire-JACK. | **1.333 ms** at 64 frames / **2.667 ms** at 128 frames on Omarchy Pro Audio (M1 Max, Apple J316 codec: 21 / 1 xruns in 60 s) and headless x86_64; end-to-end podcast workflow at 128 frames recorded with **0 xruns in the 11 s recording window**. | [Omarchy Pro Audio](../receipts/2027-01-01-reaper-omarchy-proaudio-rtl.md) · [x86_64 low-latency](../receipts/2027-01-01-reaper-pipewire-low-latency.md) · [condensed](pro-audio/reaper-pipewire-receipt.md) · [workflow](../receipts/2026-12-30-music-podcast-pipewire-workflow.md) |
| **Ardour 9.10 / 7.3** | Ardour 9.10: backend **JACK/Pipewire** ([Ardour workflow guide](ardour-pro-audio-workflow.md)). Ardour 7.3 headless: backend **JACK**. Both follow the PipeWire quantum with a constant +32-sample Ardour offset. | **Ardour 9.10** (in-graph, `quantum + 32`): **2.000 ms** at 64 frames on Omarchy M1 Max (use 128 frames / 3.333 ms on the built-in J316 codec whose playback period is 128). **Ardour 7.3** (virtual sink loop, `2 × quantum + 32`): **3.333 ms** worst at 64 frames, **0 xruns** in three 8 s passes. | [Ardour 9.10 M1 Max](../receipts/2026-12-27-ardour-pipewire-64.md) · [condensed](pro-audio/ardour-pipewire-receipt.md) · [Ardour 7.3 virtual](../receipts/2026-12-27-ardour-pipewire-latency.md) |
| **Bitwig Studio 6.0.11** | Settings → Audio → **JACK**, block size **`auto`** (resolved at engine startup: force `clock.force-rate` / `clock.force-quantum` before launching Bitwig, and relaunch after changing them). | **1.333 ms** at 64 frames / **2.667 ms** at 128 frames (and 2.902 ms at 44.1 kHz / 128), **0 xruns** in all nine passes. | [Bitwig virtual](../receipts/2026-12-29-bitwig-pipewire-latency.md) · [condensed](pro-audio/bitwig-pipewire-receipt.md) |

All three DAW rows measure software-path or in-graph loops with no physical
cable or USB interface; they do not close the physical [A2.1/A2.3 or A5.2
gates](../GATES.md).

## Record

### In the DAW (REAPER shown; Ardour is the same shape)

1. Start REAPER against PipeWire, not a separate `jackd`:
   `pw-jack reaper`. In **Options → Preferences → Audio → Device** choose
   **JACK** (or set `linux_audio_mode=0` in `~/.config/REAPER/reaper.ini` while
   REAPER is closed). Verify this even on a fresh install: the first-run seeder
   in `omarchy-studio-base` currently writes `linux_audio_mode=2`, which opens
   **Dummy Audio** in REAPER 7.86
   ([setup verification](../receipts/2026-12-30-reaper-setup-verification.md#2-device-mode)).
2. One track per input, record-armed, software monitoring on, inputs 1/2 for
   the call. The verified session (`workflow_session.lua`) does exactly this:
   Guest on mono input 1, Host on mono input 2, both armed and monitored.
3. **Check the graph before you enable monitoring.** WirePlumber auto-links
   every new playback client to the default sink. If your monitored track's
   output lands on the same bus your inputs come from, you have a feedback
   loop. Read `pw-link -l` (or `pw-jack jack_lsp -c`) and disconnect anything
   like `REAPER:out1 -> PodcastBus:playback_FL`; route monitoring to the
   monitor/speaker sink instead. The e2e script performs exactly this guard
   and logs what it disconnected.
4. Record. The verified run: two tracks, `RECORDED items=2`, then
   `xruns=0 in 11 s` from the [JACK xrun counter](../benchmarks/rtl/xrunc.c)
   running through the window. Watch `pw-top` during real takes; the
   [xrun gate](../GATES.md) is zero dropouts, and the
   [REAPER receipt](../receipts/2026-12-26-reaper-pipewire-latency.md) shows
   the monitoring path adds ~2 graph cycles at 64 frames (2.667 ms at 48 kHz).

### Quick capture without a DAW

Print a call, a browser tab, or any bus to disk straight from PipeWire:

```sh
pw-record --record guest.wav &          # starts a capture stream
sleep 1
pw-link -l | grep -A3 'pw-record:input' # what did the session manager wire?
pw-link PodcastBus:monitor_FL pw-record:input_FL
pw-link PodcastBus:monitor_FR pw-record:input_FR
# ... talk / play ...
pkill -INT pw-record                    # SIGINT finalizes the WAV
```

**Trust the link, not the `--target`.** The verified finding on PipeWire 0.3.65 with
WirePlumber 0.4.13: `pw-record --target PodcastBus` still got linked to the
*default sink's* monitor (`pw-record:input_FL <- MonitorBus:monitor_FL` in
[capture-autolinks.txt](../receipts/pipe-audio/workflow-48000-128/capture-autolinks.txt))
— a silent capture of the wrong bus. `pw-play --target` behaved correctly, but
for recording, wire the exact monitor ports by hand as above and verify with
`pw-link -l` while it runs. On hardware, a real microphone appears as
`system:capture_N` and needs no of this; the lab's "microphone" was the sink
monitor because the container has no capture device (a true virtual
`Audio/Source` adapter produced no ports on this PipeWire build —
[labmic-finding.txt](../receipts/pipe-audio/workflow-48000-128/labmic-finding.txt)).

The capture measured clean: the -12 dBFS tone file read back at -15.12 dB RMS
(a pure sine's RMS sits 3 dB under its peak) with 446/885 Hz detected on the
two channels — unity through the bus ([capture-stats.txt](../receipts/pipe-audio/workflow-48000-128/capture-stats.txt)).

### Standing proof: the virtual two-mic multitrack test

[`tools/pipe-audio/podcast_multitrack_test.py`](../tools/pipe-audio/podcast_multitrack_test.py)
turns this section's discipline into an automated check. On a private PipeWire
daemon it creates **two virtual PipeWire sources** (`Audio/Source/Virtual`
null-audio nodes — the adapter that produced no ports on the 0.3.65 lab build
works on PipeWire 1.4.x), feeds each a distinct test tone (440 Hz and 997 Hz),
and records both **at the same time** to separate 48 kHz mono tracks. Every
link is explicit by port ID — the streams are created with `--target 0`, the
exact antidote to the `--target` autolink finding above — and the link set is
read back from the daemon before recording starts. Each track must then show
the expected content duration, its own tone at the generated amplitude, the
other mic's tone at least 28 dB down, and little residual once the own tone is
subtracted. The test then does what the Mix section preaches: it mixes the two
recorded tracks to one stereo master with a fixed command — guest hard left,
host hard right, `join` applies no gain — and gates the mixdown itself:

```sh
ffmpeg -nostdin -y -i track_a.wav -i track_b.wav \
  -filter_complex '[0:a][1:a]join=inputs=2:channel_layout=stereo[out]' \
  -map '[out]' -c:a pcm_s16le -ar 48000 mixdown.wav
ffmpeg -nostdin -i mixdown.wav -af ebur128=peak=true -f null -   # LUFS I, true peak
```

The mixdown must pass, against the limits this guide documents:

- 48 kHz stereo WAV whose tone-bearing content duration is within ±0.5 s of
  the recording length (same wiring-lead-in rule as the tracks);
- integrated loudness inside **−8.0 to −5.0 LUFS** — each amp-0.5 tone sits
  alone in its own stereo channel and EBU R128 sums channel energies, so the
  nominal two-tone master measures about **−6.4 LUFS**;
- true peak at or under **−4.0 dBTP** — the amp-0.5 tones measure about
  **−4.9 dBTP**: a pure sine's 4x-oversampled true peak overshoots its −6 dBFS
  sample peak, which is exactly what `peak=true` is for.

`--swap` and `--missing` are deliberate misrouting negative controls, and
`--loud` generates the tones +5.6 dB hot as a third: the per-track amplitude
checks scale with the generated amplitude and still pass, but the mixdown gate
must reject the over-loud master (measured −0.80 LUFS integrated, +0.60 dBTP).
All three must exit non-zero; `--selftest` proves they do:

```sh
python3 tools/pipe-audio/podcast_multitrack_test.py --secs 3 --selftest
```

Measured output: the
[2026-12-31 virtual multitrack receipt](../receipts/2026-12-31-podcast-multitrack-virtual.md)
for the recording stage and the
[2026-12-31 mixdown loudness receipt](../receipts/2026-12-31-podcast-mixdown-loudness.md)
for the mixdown gate (PipeWire 1.4.2, WirePlumber 0.5.8, ffmpeg 5.1.9 —
crosstalk −74 dB or better, nominal mixdown −6.40 LUFS / −4.90 dBTP against the
limits above, all three negative controls rejected, pytest 5/5), with the raw
selftest logs committed alongside them. The recorded WAVs and the mixdown are
not committed; the receipts list their sha256 fingerprints.

## Route

The podcast graph this guide verifies:

```text
guest call / interface playback        microphones (hardware: system:capture_*)
        PodcastBus (null sink on              |
        hardware: your interface)             |
        playback_FL/FR  <- call/file          |
        monitor_FL/FR    -> REAPER:in1/in2 ---+
                       REAPER tracks (armed, monitored)
                       REAPER:out1/2 -> Studio monitors (speakers/headphones)
```

Keep the **call bus** and the **monitor bus** separate. The call plays into a
sink whose monitor feeds the DAW inputs; your monitoring goes to a different
sink whose monitor feeds nothing. That is the one-wrong-link-away feedback trap
in a podcast session, and `pw-link -l` before recording is the check.

Useful tools: `pw-link A B` / `pw-link -d A B` for single links,
`pw-jack jack_connect 'REAPER:out1' 'system:playback_1'` if you think in JACK,
and `qpwgraph` for a saved patchbay view. The verified wiring snapshot is
[pw-links-recording.txt](../receipts/pipe-audio/workflow-48000-128/pw-links-recording.txt).

## Mix

Set gains and pans in the DAW, then **measure the result instead of trusting
the faders**. The verified session panned Guest hard left at -3 dB and Host
hard right at +3 dB, rendered, and measured the render: -18.03 dB RMS left and
-12.03 dB right against the -15.01 dB tone — deltas of -3.02 and +2.98 dB,
exactly the mix ([render-stats.txt](../receipts/pipe-audio/workflow-48000-128/render-stats.txt),
[phase4-verdict.txt](../receipts/pipe-audio/workflow-48000-128/phase4-verdict.txt)).

Metering commands that work anywhere:

```sh
sox mixdown.wav -n stats                     # per-channel peak/RMS
ffmpeg -i mixdown.wav -af ebur128=peak=true -f null -   # LUFS I, true peak
```

The verified render measured **-11.4 LUFS integrated**. Work to targets, not
gates: podcasts land near **-16 LUFS stereo / -19 LUFS mono** (Apple's guide),
music for streaming near **-14 LUFS** with **-1 dBTP** true peak. `omarchy-studio-ear`
([B1](../GATES.md)) will meter the live graph once its gate lands; `ffmpeg
ebur128` measures files today and is what the receipt quotes. The standing
multitrack test above applies exactly this discipline to a scripted mixdown —
the same `ebur128=peak=true` meter with pass/fail limits — and its `--loud`
control proves an over-loud master is rejected.

## Export

1. Render from the DAW: **File → Render project**, master mix, entire project,
   48 kHz, 24-bit WAV. The verified project is committed as
   [podcast-session.RPP](../receipts/pipe-audio/workflow-48000-128/podcast-session.RPP)
   — its `RENDER_CFG` (`ZXZhdxgAAQ==`, REAPER's 24-bit WAV block) is the same
   one [CI renders offline](../tests/test_clap_host_matrix.sh). Headless render
   is `pw-jack reaper -renderproject podcast-session.RPP`.
2. Measure the render: `ffprobe` for format, the `sox`/`ebur128` lines above
   for loudness. The verified render: 5.98 s, `pcm_s24le`, 48000 Hz, 2
   channels, 1724082 bytes ([render-ffprobe.json](../receipts/pipe-audio/workflow-48000-128/render-ffprobe.json)).
3. Deliverables:

```sh
ffmpeg -i mixdown.wav -c:a flac mixdown.flac    # archive: lossless, verified decode-identical
ffmpeg -i mixdown.wav -b:a 192k mixdown.mp3     # distribution: 192 kbit/s MP3
ffmpeg -i mixdown.flac -f wav -c:a pcm_s24le -  # decode check: RMS/Pk lines match the WAV
```

The FLAC decoded back bit-statistically identical to the render and the MP3
wrote at 192 kbit/s ([deliverable-*.txt](../receipts/pipe-audio/workflow-48000-128/deliverable-flac.txt)
in the receipt). Keep the project file next to the deliverables; the
[ableton-live-migration doc](ableton-live-migration.md) covers moving sessions
between DAWs via `.dawproject`.

## OBS video capture: PulseAudio vs PipeWire (issue #74)

When a session also needs screen or camera video, OBS is the usual tool — but
its audio capture backend decides whether the recording artifact risk below
applies. OBS is **not** part of `omarchy-studio-base`, so a Studio install that
adds OBS inherits upstream defaults.

Upstream OBS on Linux defaults to **PulseAudio monitor capture**. On a PipeWire
system that "PulseAudio" path is the `pipewire-pulse` compatibility shim, not
the native graph. The native capture source only exists after installing the
`obs-pipewire-audio-capture` plugin — OBS ships without it, so a stock install
**falls back to PulseAudio** whenever the plugin is absent, regardless of what
the desktop session runs.

### Known artifact risk

Recording through the PulseAudio monitor path is the commonly reported cause of
audio artifacts in Linux OBS recordings (the December 2026 thread flagged in
[#74](https://github.com/joshuaswarren/omarchy-studio/issues/74)). The user hears
garbled or corrupted audio in the recording while the live monitor sounds fine,
because the capture took the compat-layer route instead of a native PipeWire tap.

### Recommended PipeWire capture path

1. Install the plugin: `pacman -S obs-pipewire-audio-capture`.
2. In OBS, add an **Audio Output Capture (PipeWire)** source and pick the stream
   or node to record.
3. Verify during recording with `pw-top` that OBS holds a native PipeWire node
   and the xrun column stays at 0.

This is packaging work, not OBS configuration: the plugin registers the capture
source, so there is nothing to pre-seed in OBS settings. On Omarchy Studio the
plugin is listed as an `optdepend` in
[`packaging/omarchy-studio-base/PKGBUILD`](../packaging/omarchy-studio-base/PKGBUILD)
([PR #78](https://github.com/joshuaswarren/omarchy-studio/pull/78)), keeping
OBS itself opt-in per the base-is-trim rule. If OBS is ever promoted into the
day-one set, the plugin rides along as a hard dependency.

### Related hygiene from the same thread

- **Consistent sample rates**: the shipped PipeWire/WirePlumber drop-ins fix
  the graph rate and quantum
  ([51-omarchy-studio-jack-latency.conf](../packaging/omarchy-studio-base/51-omarchy-studio-jack-latency.conf)
  requests 64/48000); don't let OBS or a browser resample against it. Verify
  the negotiated rate with `pw-top` during the session.
- **Xrun checks**: watch the ERR column in `pw-top` while recording; artifacts
  with a clean capture path usually mean the quantum is too small for the
  current load.
- **Realtime scheduling** support is structural: `realtime-privileges` +
  `rtirq` + the `audio-rt.slice` drop-in ship in `omarchy-studio-base`
  (`rtprio 95` and memlock for the `audio` group; the slice's
  performance-core cpuset is written host-specifically by `omarchy-studio on`).

## What this proves, and what it does not

- **Proven in the lab:** the exact commands above — capture through a PipeWire
  bus, DAW routing and recording over `pipewire-jack` at a forced 128/48000,
  mix math measured in the render, offline render, and lossless/lossy
  deliverables — with zero counted xruns. Reproduce it with
  `tools/pipe-audio/workflow_e2e.sh <dir>` (build REAPER first with
  `benchmarks/rtl/reaper/headless-setup.sh`).
- **Not proven by the lab:** converter and USB round-trip latency, microphone
  gain, direct monitoring, and dropout-free behavior on real hardware. Those
  are the [A2.3/A5.2 gates](../GATES.md) and need the cabled-interface
  procedure from the [REAPER latency guide](reaper-pipewire-latency.md). A
  virtual run never qualifies, here or anywhere in this repo.

## Troubleshooting

- **`pw-record` produced a silent file** — the session manager wired the wrong
  monitor (the `--target` finding above). Disconnect and wire the bus you meant;
  verify with `pw-link -l` while recording.
- **Feedback howl when monitoring** — a monitored output landed on the capture
  bus. `pw-link -l`, find `out -> call-bus playback`, `pw-link -d` it. Never put
  the call bus monitor back into its own inputs.
- **Ports missing in `jack_lsp`** — no session manager on the graph, or the
  interface is still on a stereo profile instead of Pro Audio. Check
  `wpctl status` for the profile, and that `wireplumber` is running.
- **Dropouts during takes** — read `pw-top`; lower the quantum for tracking,
  move browsers to the default sink, and keep the graph quantum forced while
  measuring (restore `clock.force-*` afterwards).
- **Unattended (headless) REAPER hangs after a recording stop** — the "Files
  recorded" save prompt is a modal nobody can click. The
  [headless SWELL patch](../benchmarks/rtl/reaper/headless-swell-autoclick.patch)
  now presses its **Save All** button alongside the earlier OK/No/Yes labels;
  `SWELL_HEADLESS_DEBUG=<file>` logs every dialog it sees.

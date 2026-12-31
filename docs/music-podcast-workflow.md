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
and [committed lab output](../receipts/pipe-audio/workflow-48000-128/run.log).

The lab had **no audio hardware** (container, no `/dev/snd`); its microphones and
speakers are PipeWire null sinks. Every command below is the same on Omarchy
hardware — only the node names change (`system:capture_1` instead of a bus
monitor). Only a run with a cabled interface can satisfy the [A2/A5 hardware
gates](../GATES.md); the REAPER and Ardour device setup and measurement
procedures for that are in the [REAPER latency guide](reaper-pipewire-latency.md)
and [Ardour latency guide](ardour-pipewire-latency.md).

## Prerequisites

- Omarchy with PipeWire and WirePlumber (the default session), or
  [`omarchy-studio-base`](../README.md) for the tuned drop-ins.
- `pipewire-bin` (`pw-cli`, `pw-link`, `pw-record`, `pw-play`, `pw-metadata`,
  `pw-top`), `jack-example-tools` (`jack_lsp`, `jack_connect`, `jack_iodelay`),
  `wireplumber` (`wpctl`), `sox` and `ffmpeg` for measuring what you made.
- A DAW for tracking and mixing: REAPER (device setup in the
  [latency guide](reaper-pipewire-latency.md)), Ardour (the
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
- With `omarchy-studio-base` installed the same forcing has named commands:
  `omarchy-studio quantum set 64` takes `32|64|128|256|512|1024` (`0` clears
  the override, `omarchy-studio quantum show` reads the graph value back, and
  `omarchy-studio quantum profile live|studio|balanced` selects 128 / 256 /
  1024). For a live tracking session, `sudo omarchy-studio live on` pins the
  real-time audio slice to the performance cores and the rest of the user's
  work to the efficiency cores; `sudo omarchy-studio live off` restores the
  cpusets (governor and audio-IRQ affinity stay as set until reboot).

## Record

### In the DAW (REAPER shown; Ardour is the same shape)

1. Start REAPER against PipeWire, not a separate `jackd`:
   `pw-jack reaper`. In **Options → Preferences → Audio → Device** choose
   **JACK**. The `omarchy-studio-base` first-run seeder writes
   `linux_audio_mode=2`, which opens **Dummy Audio** in REAPER 7.86; `0` opens
   JACK ([setup-verification receipt](../receipts/2026-12-30-reaper-setup-verification.md),
   [REAPER workflow guide](reaper-pro-audio-workflow.md#set-up)).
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

**Trust the link, not the `--target`.** The verified finding on PipeWire 0.3.65
+ WirePlumber 0.4.13: `pw-record --target PodcastBus` still got linked to the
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

Create the two buses the graph names with the command the verified
[harness](../tools/pipe-audio/workflow_e2e.sh) runs (`object.linger = true`
keeps each node until it is destroyed):

```sh
pw-cli create-node adapter '{ factory.name = support.null-audio-sink node.name = PodcastBus media.class = Audio/Sink object.linger = true audio.position = [ FL FR ] monitor.channel-names = [ FL FR ] }'
pw-cli create-node adapter '{ factory.name = support.null-audio-sink node.name = MonitorBus media.class = Audio/Sink object.linger = true audio.position = [ FL FR ] monitor.channel-names = [ FL FR ] }'
```

Pick `PodcastBus` as the call or browser's playback device, then wire
`PodcastBus:monitor_FL` / `monitor_FR` to the DAW inputs with `pw-link`. When
the session ends, destroy both lingering nodes again with the `pw-cli destroy`
call that `omarchy-audio-mcp`'s `pipewire_remove_bus` uses:

```sh
pw-dump | jq -r '.[] | select(.info.props["node.name"] == "PodcastBus" or .info.props["node.name"] == "MonitorBus") | .id' \
  | xargs -r -n1 pw-cli destroy
```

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
music for streaming near **-14 LUFS** with **-1 dBTP** true peak. `ffmpeg
ebur128` measures files today and is what the receipt quotes. The in-repo
`omarchy-studio-ear` also measures a WAV file: `omarchy-studio-ear mixdown.wav`
prints one JSON object with `lufs_i`, `true_peak_dbtp`, `crest_db`,
`stereo_correlation`, a 31-band `spectrum_db` and `masking_pairs`
([file-mode receipt](../receipts/2026-12-09-ear-full-meter-set.md)). It is not
installed by `omarchy-studio-base`; build it with `cargo build --release` in
`ear/`, and `omarchy-studio-ear controls` runs the meter's known-answer
calibration. Its live PipeWire tap (`omarchy-studio-ear tap --node <node name>
--latency 64/48000`, 48 kHz, one or two channels) prints one meter line per
window, but the [B1 tap and meter gates](../GATES.md) are still open: treat the
live meter as a tool, not a passed gate.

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

**Stems (music).** For a mastering handoff, a remix, or a podcast with a
separate voice track, render each track or bus through the same dialog with
**Source: Stems (selected tracks)** (or the **Region render matrix** for
per-section stems). Keep one sample rate, bit depth, start time and length so
the stems sum against the master, and null-check the sum: invert the polarity
of one copy and confirm the summed meter reads silence, since any residual is
a gain, timing or processing difference rather than an edit. The steps are
instructions, not part of the lab receipt above.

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

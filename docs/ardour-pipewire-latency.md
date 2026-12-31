# Measure Ardour monitoring latency on PipeWire

For low-latency tracking, start at **48 kHz / 64 frames**. In this configuration Ardour uses the JACK API; PipeWire owns the graph clock. The [measured Ardour receipt](../receipts/2026-12-27-ardour-pipewire-latency.md) uses a virtual return to isolate the software path. For the lowest-buffer step on a hardware-clocked graph, the [48 kHz / 32-sample receipt](../receipts/ardour-pipewire-latency.md) measures Ardour 9.10 on PipeWire 1.6.12 at **64.000 frames = 1.333 ms** in-graph (quantum + Ardour's constant 32 frames), with xruns from the built-in codec's 128-frame playback period. To measure what goes through converters and USB queues, use the cable procedure below. For getting Ardour onto PipeWire-JACK day to day — verified backend setup, session workflow, and the hardware-clocked measured baseline — see the [Ardour pro audio workflow guide](ardour-pro-audio-workflow.md).

## Configure Ardour and PipeWire

1. Use `pipewire-jack`, not a separate `jackd` server. On Omarchy, install [the studio package](../README.md) or use the existing PipeWire + WirePlumber session. For the test, also have `jack-example-tools` or the distribution package providing `jack_lsp`, `jack_connect`, `jack_disconnect` and `jack_iodelay`, Python 3, Git, and a C compiler with JACK headers and `libjack`. Run as the desktop user from the repository root.
2. The [first-run config](../packaging/omarchy-studio-base/omarchy-studio-first-run) writes `audio-backend=JACK` only for a fresh Ardour configuration. For an existing configuration, open Ardour's Audio/MIDI Setup and select the **JACK** backend. Do not start `jackd`; PipeWire is the server through `pipewire-jack`.
3. Check `wpctl status` for the interface. Select its **Pro Audio** profile if available and verify the individual ports with `pw-jack jack_lsp -cptL`. The [USB rule](../packaging/omarchy-studio-base/51-omarchy-studio-proaudio.conf) requests this profile and caps the graph at 64 frames on matched devices. Don't force 128 there without [adjusting the USB buffer](../receipts/2026-12-02-volt276-usb-buffer.md).
4. In Ardour, set **Edit → Preferences → Monitoring → Record monitoring handled by** to Ardour's software monitoring. If Ardour is set to external monitoring, Ardour does not pass the measured input monitor signal.
5. The [JACK drop-in](../packaging/omarchy-studio-base/51-omarchy-studio-jack-latency.conf) requests `64/48000`; it isn't proof of the negotiated block size. Use `pw-top` during the run and check `runs[].bufsize` and `runs[].rate` in the result.

## Prepare the monitored track

Mute speakers, disconnect headphones, disable hardware direct monitoring and phantom power, and start with low output and input gain. Use a **line** output and line input, not a speaker output. Disconnect other audio clients. With monitoring off, patch interface output 1 to input 1 with a cable. In `qpwgraph` or `pw-jack jack_lsp -c`, verify there is **no capture → Ardour input** or capture → playback connection. Otherwise the cable can create positive feedback, including when the tool restores old links.

In a blank session create one mono audio track named `AAAMeasure`, record-arm it, enable input monitoring, keep it at unity gain, and remove all plug-ins and sends from the measured path. Leave transport stopped. `daw_rtl.py` currently chooses the first audio input and output ports whose JACK client name contains `ardour`; Ardour also exposes `Click`, `Master`, `LTC` and auditioner ports. The `AAAMeasure` name sorts before those ports. Before measuring, disconnect the track's automatic output links to the master bus so the first output is the direct monitored track output, then verify the exact ports:

```sh
pw-jack jack_lsp -cptL
pw-jack jack_disconnect 'ardour:AAAMeasure/audio_out 1' 'ardour:Master/audio_in 1'
pw-jack jack_disconnect 'ardour:AAAMeasure/audio_out 2' 'ardour:Master/audio_in 2'
```

The probe, not the interface input, feeds the track:

```text
jack_delay:out → ardour:AAAMeasure/audio_in 1 → dry input-monitored track
               → ardour:AAAMeasure/audio_out 1 → playback 1
               → physical cable → capture 1 → jack_delay:in
```

If the measured track is not the first Ardour audio input and output in `jack_lsp`, rename it, remove extra tracks, or do not use the current tool output as an Ardour measurement.

## Run and restore

Clock overrides affect **every** client. Work in an idle session. Save both `clock.force-*` values before changing them. Substitute the actual JACK port names from `jack_lsp` for the examples. Use a fresh `--out` directory for each take: same-day filenames repeat. Check for unexpected links during the run: the [xrun counter](../benchmarks/rtl/xrunc.c) also tries to feed a quiet 440 Hz tone to `system:playback_1` and `_2`. If that tone reaches the measured return, isolate the route and repeat.

```sh
pw-metadata -n settings
pw-jack jack_lsp -cptL
pw-metadata -n settings 0 clock.force-rate 48000
pw-metadata -n settings 0 clock.force-quantum 64
tools/pipe-audio/daw_rtl.py --out receipts/pipe-audio/cable-48000-64 \
  --port-out 'system:playback_1' --port-in 'system:capture_1' \
  --runs 3 --secs 8 ardour
```

Even on failure, disable monitoring, disarm, turn down the output, remove the cable and check `restore_failed` and `jack_lsp -c`. Restore the saved values, **not** the nominal `clock.quantum` and `clock.rate`. For a previously unforced session only:

```sh
pw-metadata -n settings 0 clock.force-quantum 0
pw-metadata -n settings 0 clock.force-rate 0
```

## Read the result

- Inspect `wired`, the selected ports and each run. `no_reading` means check the monitoring mode, record arm state, return level, mute state and path; `suspect` means the fit or polarity was flagged. `no_xruns` means the counter **failed**, not zero xruns. Check the compiler and JACK headers. Don't turn failed passes into zeroes.
- For three `ok` passes report the worst final reading (`rtl_ms`, `rtl_frames`) and summed `xruns`. `ok` means a usable reading, not dropout-free audio. Record audible issues separately or mark listening unassessed. File the JSON and `.results.txt` with the [receipt template](../receipts/2026-12-26-ardour-pipewire-latency-template.md). For a comparison, repeat with only the tested setting changed.
- One cycle is `1000 × frames / rate` ms (1.333 ms at 64/48000). Neither that calculation nor JACK's `reported` port delays measure round trip. The [A2.3](../GATES.md) numeric check is **< 6.5 ms and zero xruns at 64 frames**. It cannot verify a physical cable, sample rate or monitoring path. A virtual run never qualifies, nor do three short passes replace the A5.2 ten-minute live test.

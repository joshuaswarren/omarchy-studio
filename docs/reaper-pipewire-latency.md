# Measure REAPER monitoring latency on PipeWire

For everyday setup, tracking and overdub alignment, see the [REAPER workflow guide](reaper-pro-audio-workflow.md).

For low-latency tracking, start at **48 kHz / 64 frames**. REAPER uses the JACK API; PipeWire owns the graph clock. The [measured REAPER receipt](../receipts/2026-12-26-reaper-pipewire-latency.md) uses a virtual return to isolate the software path. To measure what goes through the converters and USB queues, use the cable procedure below.

## Set up the device

1. Use `pipewire-jack`, not a separate `jackd` server. On Omarchy, install [the studio package](../README.md) or use the existing PipeWire + WirePlumber session. For the test, also have `jack-example-tools` (`jack_lsp`, `jack_connect`, `jack_disconnect`, `jack_iodelay`), Python 3, Git and a C compiler with JACK headers and `libjack`. Run as the desktop user, from the repository root.
2. Check `wpctl status` for the interface. Select its **Pro Audio** profile if available and verify the individual ports with `pw-jack jack_lsp -cptL`. The [USB rule](../packaging/omarchy-studio-base/51-omarchy-studio-proaudio.conf) requests this profile and caps the graph at 64 frames on matched devices. Don't force 128 there without [adjusting the USB buffer](../receipts/2026-12-02-volt276-usb-buffer.md).
3. Launch `pw-jack reaper`. In **Options → Preferences → Audio → Device**, choose **JACK**, two inputs and two outputs. Leave **Auto-start jackd** and **Auto-connect jack audio channels to hardware** off for the test. Apply, then verify `REAPER:in1` and `REAPER:out1` in `pw-jack jack_lsp -c`. Check even on a new install: with REAPER 7.86 for Linux x86_64 the [first-run config](../packaging/omarchy-studio-base/omarchy-studio-first-run) (`linux_audio_mode=2`) opened **Dummy Audio** here. Selecting JACK manually exposed the ports.
4. The [JACK drop-in](../packaging/omarchy-studio-base/51-omarchy-studio-jack-latency.conf) requests `64/48000`; it isn't proof of the negotiated block size. Use `pw-top` during the run and check `runs[].bufsize` and `runs[].rate` in the result.

## Wire a safe test loop

Mute speakers, disconnect headphones, disable hardware direct monitoring and phantom power, and start with low output and input gain. Use a **line** output and line input, not a speaker output. Disconnect other audio clients. With monitoring off, patch interface output 1 to input 1 with a cable. In `qpwgraph` or `pw-jack jack_lsp -c`, verify there is **no capture → REAPER input** or capture → playback connection. Otherwise the cable can create positive feedback, including when the tool restores old links.

In a blank project arm one track, select mono input 1, turn on input monitoring and route through the master to outputs 1/2. Keep track and master at 0 dB, no FX, no other sends. Leave transport stopped. The probe, not the interface input, feeds the track:

```text
jack_delay:out → REAPER:in1 → dry track → REAPER:out1 → playback 1
               → physical cable → capture 1 → jack_delay:in
```

## Run and restore

Clock overrides affect **every** client. Work in an idle session. Save both `clock.force-*` values before changing them. Substitute the actual JACK port names from `jack_lsp` for the examples. Use a fresh `--out` directory for each take: same-day filenames repeat. Check for unexpected links during the run: the [xrun counter](../benchmarks/rtl/xrunc.c) also tries to feed a quiet 440 Hz tone to `system:playback_1` and `_2`. If that tone reaches the measured return, isolate the route and repeat.

```sh
pw-metadata -n settings
pw-jack jack_lsp -cptL
pw-metadata -n settings 0 clock.force-rate 48000
pw-metadata -n settings 0 clock.force-quantum 64
tools/pipe-audio/daw_rtl.py --out receipts/pipe-audio/cable-48000-64 \
  --port-out 'system:playback_1' --port-in 'system:capture_1' \
  --runs 3 --secs 8 reaper
```

Even on failure, disable monitoring, disarm, turn down the output, remove the cable and check `restore_failed` and `jack_lsp -c`. Restore the saved values, **not** the nominal `clock.quantum` and `clock.rate`. For a previously unforced session only:

```sh
pw-metadata -n settings 0 clock.force-quantum 0
pw-metadata -n settings 0 clock.force-rate 0
```

## Read the result

- Inspect `wired`, the selected ports and each run. `no_reading` means check the return level, mute state and path; `suspect` means the fit or polarity was flagged. `no_xruns` means the counter **failed**, not zero xruns. Check the compiler and JACK headers. Don't turn failed passes into zeroes.
- For three `ok` passes report the worst final reading (`rtl_ms`, `rtl_frames`) and summed `xruns`. `ok` means a usable reading, not dropout-free audio. Record audible issues separately or mark listening unassessed. File the JSON and `.results.txt` with a [completed receipt](../receipts/2026-12-26-reaper-pipewire-latency-template.md). For a comparison, repeat with only the tested setting changed.
- One cycle is `1000 × frames / rate` ms (1.333 ms at 64/48000). Neither that calculation nor JACK's `reported` port delays measure round trip. The [A2.3](../GATES.md) numeric check is **< 6.5 ms and zero xruns at 64 frames**. It cannot verify a physical cable, sample rate or monitoring path. A virtual run never qualifies, nor do three short passes replace the A5.2 ten-minute live test.

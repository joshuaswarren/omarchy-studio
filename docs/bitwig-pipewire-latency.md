# Measure Bitwig Studio monitoring latency on PipeWire

For low-latency tracking, start at **48 kHz / 64 frames**. Bitwig Studio uses the JACK API; PipeWire owns the graph clock. The [measured Bitwig receipt](../receipts/2026-12-29-bitwig-pipewire-latency.md) verifies Bitwig's input-monitor round trip: **1.333 ms at 48 kHz / 64 frames**, 2.667 ms at 48 kHz / 128 frames and 2.902 ms at 44.1 kHz / 128 frames — nine 8-second passes, **0 xruns**, every pass reading one graph cycle (worst 64.002 frames at the 64-frame setting). That receipt isolates the software path through a virtual PipeWire loopback: no cable, converters, USB interface or speakers were in the path, and physical RTL and audible dropouts were not assessed. To measure what goes through the converters and USB queues, use the cable procedure below.

## Set up Bitwig Studio and PipeWire

1. Use `pipewire-jack`, not a separate `jackd` server. On Omarchy, install [the studio package](../README.md) or use the existing PipeWire + WirePlumber session. For the test, also have `jack-example-tools` (`jack_lsp`, `jack_connect`, `jack_disconnect`, `jack_iodelay`), Python 3, Git and a C compiler with JACK headers and `libjack`. Run as the desktop user, from the repository root.
2. Force the clock **before launching Bitwig**: in the measured 6.0.11 engine, block size `auto` resolves once at startup, and a mid-session quantum change leaves it on the old size with a silent loop. Set the rate/quantum first (48 kHz / 64 to start), launch Bitwig afterwards, and relaunch Bitwig for every rate/quantum pair you measure. Leave **Settings → Audio → block size** on `auto` — the graph, not Bitwig, owns the buffer size. The [JACK drop-in](../packaging/omarchy-studio-base/51-omarchy-studio-jack-latency.conf) requests `64/48000`, but the request alone is not proof of the negotiated block size; check `pw-top` during the run and `runs[].bufsize` and `runs[].rate` in the result.
3. In **Settings → Audio**, set the driver to **JACK** and pick the device. Bitwig's device list shows PipeWire nodes; in the receipt's lab that device was the virtual `TestLoop` sink, on a desktop it is your interface. Apply, then verify the ports in `pw-jack jack_lsp -c`: the tool matches the JACK client name case-insensitively for `bitwig`.
4. Check `wpctl status` for the interface. Select its **Pro Audio** profile if available and verify the individual ports with `pw-jack jack_lsp -cptL`. The [USB rule](../packaging/omarchy-studio-base/51-omarchy-studio-proaudio.conf) requests this profile and caps the graph at 64 frames on matched devices. Don't force 128 there without [adjusting the USB buffer](../receipts/2026-12-02-volt276-usb-buffer.md).
5. Arm the measured track for input monitoring: select the track, set its input to the interface (mono), enable input monitoring, and route it dry through the master at unity gain with no FX or sends in the measured path. The receipt's route used track `Audio 2` with input `TestLoop` → `MONO monitor_FL`, monitoring on, transport stopped; the track fader stayed at the project default (`-10.0 dB` — gain shifts level, not the latency fit).
6. Container labs only: Bitwig 6.0.11 needs PipeWire-JACK **1.4.2** there — the system 0.3.65 `pipewire-jack` leaves the audio engine spinning with a silent monitor path — and on PipeWire 1.4.2 a `support.null-audio-sink` adapter does not build DSP/monitor ports without a session manager, so the lab used a small pass-through loopback client presented as an `Audio/Sink` node. On an Omarchy desktop with WirePlumber running, skip this; the [receipt](../receipts/2026-12-29-bitwig-pipewire-latency.md) carries the exact prefix, `vcable.c` source and launch commands. The 6.1.x series needs glibc 2.38, so that container measured the newest release that loads on glibc 2.36; demo mode was used and does not affect monitoring.

## Wire a safe test loop

Mute speakers, disconnect headphones, disable hardware direct monitoring and phantom power, and start with low output and input gain. Use a **line** output and line input, not a speaker output. Disconnect other audio clients. With monitoring off, patch interface output 1 to input 1 with a cable. In `qpwgraph` or `pw-jack jack_lsp -c`, verify there is **no capture → Bitwig input** or capture → playback connection. Otherwise the cable can create positive feedback, including when the tool restores old links.

In a blank project arm one track, select mono input 1, turn on input monitoring and route through the master to outputs 1/2. Keep track and master at 0 dB, no FX, no other sends. Leave transport stopped. The probe, not the interface input, feeds the track:

```text
jack_delay:out → Bitwig:in1 → dry monitored track → Bitwig:out1 → playback 1
               → physical cable → capture 1 → jack_delay:in
```

The receipt's verified virtual return has no cable stage; the loop closes inside the loopback client:

```text
jack_delay:out → Bitwig:in1 → dry monitored track → Bitwig:out1
               → TestLoop:playback_FL → TestLoop:monitor_FL → jack_delay:in
```

## Run and restore

Clock overrides affect **every** client. Work in an idle session. Save both `clock.force-*` values before changing them. Substitute the actual JACK port names from `jack_lsp` for the examples. Use a fresh `--out` directory for each take: same-day filenames repeat. Check for unexpected links during the run: the [xrun counter](../benchmarks/rtl/xrunc.c) also tries to feed a quiet 440 Hz tone to `system:playback_1` and `_2`. If that tone reaches the measured return, isolate the route and repeat.

For the verified virtual route (receipt's exact invocation; relaunch Bitwig after each `pw-metadata` pair):

```sh
pw-metadata -n settings
pw-jack jack_lsp -cptL
pw-metadata -n settings 0 clock.force-rate 48000
pw-metadata -n settings 0 clock.force-quantum 64
# launch Bitwig here, arm and monitor the track, then from the repository root:
tools/pipe-audio/daw_rtl.py --out receipts/pipe-audio/virtual-48000-64 \
  --port-out TestLoop:playback_FL --port-in TestLoop:monitor_FL \
  --runs 3 --secs 8 bitwig
```

For a cabled interface, use the physical ports instead:

```sh
tools/pipe-audio/daw_rtl.py --out receipts/pipe-audio/cable-48000-64 \
  --port-out 'system:playback_1' --port-in 'system:capture_1' \
  --runs 3 --secs 8 bitwig
```

Repeat per configuration (the receipt ran `48000:128`, `48000:64`, `44100:128`), forcing the clock and relaunching Bitwig for each pair. Even on failure, disable monitoring, disarm, turn down the output, remove the cable and check `restore_failed` and `pw-jack jack_lsp -c`. Restore the saved values, **not** the nominal `clock.quantum` and `clock.rate`. For a previously unforced session only:

```sh
pw-metadata -n settings 0 clock.force-quantum 0
pw-metadata -n settings 0 clock.force-rate 0
```

## Read the result

- Inspect `wired`, the selected ports and each run. `no_reading` means check the monitoring state, return level, mute state and path; `suspect` means the fit or polarity was flagged. `no_xruns` means the counter **failed**, not zero xruns. Check the compiler and JACK headers. Don't turn failed passes into zeroes.
- For three `ok` passes report the worst final reading (`rtl_ms`, `rtl_frames`) and summed `xruns`. `ok` means a usable reading, not dropout-free audio. Record audible issues separately or mark listening unassessed. File the JSON and `.results.txt` with the [receipt template](../receipts/2026-12-26-bitwig-pipewire-latency-template.md). For a comparison, repeat with only the tested setting changed.

What the verified receipt measured on this exact route ([raw evidence](../receipts/2026-12-29-bitwig-pipewire-latency.md), per-pass JSON and results committed alongside):

| Rate (Hz) | Buffer (frames) | Final RTL per pass (ms, measured) | Worst RTL (frames) | Xruns | Raw evidence |
| ---: | ---: | :--- | ---: | ---: | :--- |
| 48,000 | 64 | 1.333 / 1.333 / 1.333 | 64.002 | 0 | [JSON](../receipts/pipe-audio/virtual-48000-64/2026-12-29-bitwig-rtl.json) · [results](../receipts/pipe-audio/virtual-48000-64/2026-12-29-bitwig-rtl.results.txt) |
| 48,000 | 128 | 2.667 / 2.667 / 2.667 | 128.000 | 0 | [JSON](../receipts/pipe-audio/virtual-48000-128/2026-12-29-bitwig-rtl.json) · [results](../receipts/pipe-audio/virtual-48000-128/2026-12-29-bitwig-rtl.results.txt) |
| 44,100 | 128 | 2.902 / 2.903 / 2.902 | 128.000 | 0 | [JSON](../receipts/pipe-audio/virtual-44100-128/2026-12-29-bitwig-rtl.json) · [results](../receipts/pipe-audio/virtual-44100-128/2026-12-29-bitwig-rtl.results.txt) |

- Bitwig's monitored round trip is **exactly one graph cycle** (`1000 × frames / rate` ms; worst reading 64.002 frames at 64): the engine adds no buffering of its own, it tracks the PipeWire quantum. Neither that calculation nor JACK's `reported` port delays substitute for the measurement.
- This is a **software-path** result. The [A2.3](../GATES.md) numeric check is **< 6.5 ms and zero xruns at 64 frames**; the tool's scorer prints `PASS` for the 64-frame file and `FAIL` (no 64-frame rows) for the 128-frame files. A virtual run never qualifies as the physical A2 or live A5.2 test, and three short passes do not replace the A5.2 ten-minute live test.
- Don't compare numbers across loop classes: REAPER's [2026-12-26 series](../receipts/2026-12-26-reaper-pipewire-latency.md) — `jack_delay:out → REAPER → sink → jack_delay:in`, one extra sink hop — read **two** cycles at the same settings, while REAPER's [client-to-client loopback](../receipts/2026-12-27-reaper-pipewire-virtual-loopback-rtl.md) ([replicated 2026-12-31 on a second host](../receipts/2026-12-31-reaper-pipewire-virtual-loopback-rtl.md)) and this Bitwig series, which contain the DAW alone, both read exactly **one** quantum. Each sink hop costs one graph cycle; neither engine adds buffering of its own (see [the verification matrix](pro-audio/verification-matrix.md)).
- A cabled run through a real interface measures the converters and USB queues too; on the tested Volt 276 the packaged USB rules brought physical RTL from 16.6 ms to about 9.2 ms at 64 frames — see the [USB-buffer receipt](../receipts/2026-12-02-volt276-usb-buffer.md). Physical RTL (A2.3) for Bitwig remains open until someone runs the cable procedure above.
- The committed series is guarded in CI by [`tests/test_bitwig_low_latency.py`](../tests/test_bitwig_low_latency.py): it re-scores the 64-frame results with `benchmarks/gate.sh`, requires every run's `bufsize`/`rate` readback to match the forced clock, and rejects planted violations — so the receipt cannot silently drift from its evidence. The condensed page with the buffer/quantum settings is [`docs/pro-audio/bitwig-pipewire-receipt.md`](pro-audio/bitwig-pipewire-receipt.md).

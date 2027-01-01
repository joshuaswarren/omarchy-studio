# REAPER on PipeWire: pro audio workflow

How to set up REAPER 7 on Omarchy's PipeWire graph, track through it at low latency, and keep
overdubs in time. To measure your own interface, use the
[REAPER cable procedure](reaper-pipewire-latency.md).

## Verified latency

**2.667 ms measured round trip at 48 kHz / 64 frames, 0 xruns in three 8-second passes**, with REAPER
7.86 software-monitoring the test signal: [REAPER PipeWire latency receipt, 2026-12-26](../receipts/2026-12-26-reaper-pipewire-latency.md)
([raw JSON](../receipts/pipe-audio/virtual-48000-64/2026-12-26-reaper-rtl.json) ·
[raw results](../receipts/pipe-audio/virtual-48000-64/2026-12-26-reaper-rtl.results.txt)).

**This is software latency only.** The loop was virtual: no cable, converters or USB interface. It
does not meet the physical [A2.3 or A5.2 gates](../GATES.md), and no receipt here measures REAPER
through a real interface yet.

| Receipt | What was in the loop | 64 frames | 128 frames | Xruns at 64 frames |
| :--- | :--- | ---: | ---: | :--- |
| [2026-12-26](../receipts/2026-12-26-reaper-pipewire-latency.md), PipeWire 0.3.65 | REAPER and the `jack_iodelay` probe | 2.667 ms | 5.333 ms | 0 in 3 × 8 s |
| [2026-12-27](../receipts/2026-12-27-reaper-pipewire-virtual-loopback-rtl.md), PipeWire 1.4.2 | REAPER alone | 1.333 ms | 2.667 ms | 3 in 60 s |
| [2026-12-31](../receipts/2026-12-31-reaper-pipewire-virtual-loopback-rtl.md), PipeWire 1.4.2 | REAPER alone, replicated on a second host | 1.333 ms | 2.667 ms | 8 in 60 s |
| [2027-01-01](../receipts/2027-01-01-reaper-omarchy-proaudio-rtl.md), PipeWire 1.6.12 | REAPER alone, Omarchy Pro Audio, hardware-clocked graph | 1.333 ms | 2.667 ms | 21 in 60 s |

The first loop has one more client in it, which costs one more graph cycle. In the second, REAPER read
the same as a plain JACK client at every buffer size from 32 to 1024: it adds no buffering of its own.
The [2026-12-31 replication](../receipts/2026-12-31-reaper-pipewire-virtual-loopback-rtl.md) re-ran
that second loop on a different host (AMD EPYC LXC, PipeWire 1.4.2) and read exactly one quantum again,
`min == max` in all 48 runs. The first three receipts ran in containers. On the Omarchy laptop, the
built-in codec was active in the Pro Audio profile, but the measured return was still virtual.
Use the xrun counts as context, not as a forecast for your machine.

Your interface will add much more than REAPER does. A Universal Audio Volt 276 measured about 9.1 ms
through a cable at 64 frames with this repo's USB rule, [without REAPER in the path](../receipts/2026-12-02-volt276-usb-buffer.md).

## Set up

1. **Install [`omarchy-studio-base`](../README.md).** It brings REAPER, `pipewire-jack`, and the
   drop-in that asks for 64 frames at 48 kHz. Don't run a separate `jackd`.

2. **Select JACK in REAPER.** Go to **Options → Preferences → Audio → Device** and choose **JACK**,
   with the input and output counts you need. Do this even on a fresh install: the first-run config
   currently writes `linux_audio_mode=2`, which opens **Dummy Audio** in REAPER 7.86. To fix the file
   instead, quit REAPER and set this in `~/.config/REAPER/reaper.ini`:

   ```ini
   linux_audio_mode=0
   ```

   [Tested: `0` opens JACK, `2` opens Dummy Audio](../receipts/2026-12-30-reaper-setup-verification.md#2-device-mode).

3. **Check the drop-in's location** if you installed it by hand. It must be in `jack.conf.d`:

   ```sh
   install -Dm644 packaging/omarchy-studio-base/51-omarchy-studio-jack-latency.conf \
     ~/.config/pipewire/jack.conf.d/51-omarchy-studio-jack-latency.conf
   ```

   In `pipewire.conf.d` the same file has no effect and REAPER
   [stays at 1024 frames](../receipts/2026-12-30-reaper-setup-verification.md#1-drop-in-location).
   Restart REAPER after installing it.

4. **Select your interface's Pro Audio profile.** The package does this for matched USB interfaces.
   Check with `wpctl status`.

5. **Confirm what you got**, with REAPER open:

   ```sh
   pw-jack jack_lsp -c | grep -A2 REAPER    # REAPER:in1, REAPER:out1 and their links
   pw-top                                   # QUANT 64, RATE 48000 on the REAPER row
   ```

   No `REAPER` ports means REAPER is not on JACK: go back to step 2.

## Choose a buffer size

PipeWire sets the buffer. REAPER follows it, so change it from a terminal:

```sh
omarchy-studio quantum show
omarchy-studio quantum set 64     # tracking
omarchy-studio quantum set 256    # mixing, if plugins cause dropouts
omarchy-studio quantum set 0      # stop forcing; back to the drop-in's request
```

This changes every audio client, not only REAPER. **Don't go above 64 on a USB interface that uses the
packaged USB rule** without [raising its buffer first](../receipts/2026-12-02-volt276-usb-buffer.md):
at 128 and 256 the loop test there got no reading at all, and no error counter showed it.

## Track

1. Turn down your monitors. Create a track, choose its input, arm it, and turn on input monitoring.
2. Check the links before raising the level: `pw-jack jack_lsp -c`. If `REAPER:out1` feeds a sink
   whose monitor returns to `REAPER:in1`, you have a feedback loop.
3. Use either REAPER's monitoring or your interface's direct monitoring, not both. Together you hear
   the input twice.
4. If you monitor through effects, start the transport. In the headless tests, an armed track's FX
   chain [received input only while the transport was running](../receipts/2026-12-27-reaper-pipewire-virtual-loopback-rtl.md#what-was-learned-about-headless-reaper-all-measured-on-this-host);
   a track with no FX passed audio while stopped.
5. Keep `pw-top` open during takes. A rising `ERR` count means missed deadlines: use a larger buffer,
   within the USB limit above.

## Line up your overdubs

**Do this before recording overdubs.** REAPER saw a device latency of 0 in our tests, so it did not
correct for the round trip and recordings landed late:

| Buffer | Default | With the input offset set |
| ---: | :--- | :--- |
| 64 | 64 samples late in 3 of 3 takes | exact in 3 of 3 |
| 128 | 128 samples late in 2 of 3 takes, 256 in the third | exact in 3 of 3 |

[Measured on the virtual loop](../receipts/2026-12-30-reaper-setup-verification.md#3-overdub-placement).
Your interface will have a different, larger offset, so measure it:

1. Turn off monitoring on the record track and mute your speakers. Cable an interface **line output to
   a line input**.
2. Put a click on one track, play it out through that output, and record the return on a second track.
3. Zoom in and measure how many samples late the recorded click is. Repeat a few times: the takes
   should agree.
4. Go to **Options → Preferences → Audio → Recording** and add that number to **Input manual offset**
   (`adjrecmanlatin` in `reaper.ini`, which is how we set it in the test).
5. Record once more and confirm the click lines up. Repeat whenever you change the buffer size, sample
   rate or interface.

## Mix, use plugins, and export

- **Mixing:** latency matters less here, so use a larger buffer if your interface allows it.
- **Plugins:** use native Linux CLAP, VST3 or LV2 builds. REAPER is the one DAW here that has
  [loaded and run a prompt-built CLAP plugin](pro-audio/clap-host-compatibility.md). To make one,
  follow the [prompt-to-CLAP runbook](prompt-to-clap-pipeline.md).
- **Export:** use **File → Render**. The [music and podcast guide](music-podcast-workflow.md#export)
  covers formats, loudness checks and command-line rendering.

## If something is wrong

| Symptom | Check |
| :--- | :--- |
| No sound, and no `REAPER` ports in `jack_lsp` | REAPER is on Dummy Audio or another device. Repeat setup step 2. |
| `pw-top` shows 1024 | The drop-in is missing or in the wrong directory (setup step 3), or a forced buffer is set: `omarchy-studio quantum set 0`. |
| Silence after raising the buffer on a USB interface | You passed the USB rule's 64-frame cap. Go back to 64. |
| Overdubs are consistently late | Set the input offset, above. |
| Overdubs are late by varying amounts | Look for xruns in `pw-top` first. An offset can only correct a constant delay. |

## Not verified yet

- REAPER's round trip through a real interface at 64 frames (A2.3).
- Ten minutes of live monitoring at 64 frames with no dropouts (A5.2).

If you have an interface and a cable, run the [cable procedure](reaper-pipewire-latency.md) and file the
result with the [receipt template](../receipts/2026-12-26-reaper-pipewire-latency-template.md).

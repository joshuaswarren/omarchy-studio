# REAPER PipeWire low-latency measurement receipt

**Measurement date:** 2026-12-26

**Verdict:** **PASS, software-path control only** — 2.667 ms measured round trip at 48 kHz / 64 frames with zero counted xruns. This is below the 6.5 ms threshold, but because the loop used a virtual PipeWire sink rather than a cabled hardware interface it does **not** satisfy gate A2.3 or the live-studio gate A5.2.

This receipt condenses the completed run in [`receipts/2026-12-26-reaper-pipewire-latency.md`](../../receipts/2026-12-26-reaper-pipewire-latency.md). It exists to make the REAPER + PipeWire low-latency method, tested versions, and acceptance threshold explicit. Do not treat the numbers as physical interface latency: no cable, converter, USB queue, speaker, or microphone was in the measured path.

## Tested hardware and software

| Component | Tested version or identity |
| :--- | :--- |
| Host | UM250, AMD Ryzen 5 PRO 2500U, x86_64 |
| Kernel | Linux `7.0.14-35-pve` |
| OS environment | Debian 12 container under Xvfb, no `/dev/snd` hardware access |
| REAPER | `7.86/linux-x86_64`, revision `f6d046` |
| PipeWire / PipeWire-JACK | `0.3.65` (Debian `0.3.65-3+deb12u1`) |
| WirePlumber | Not present in the private test daemon (`n/a` in the raw receipt) |
| JACK tools | `jack_iodelay` from `jackd2` `1.9.21~dfsg-3` |
| Measurement tool | `tools/pipe-audio/daw_rtl.py` at commit `2a50d41f958f72d57f3c78b9e1935f0ff148b2d7` |
| Audio device | `TestLoop`, a `support.null-audio-sink` virtual stereo sink |

## Measurement methodology

1. Run REAPER through `pw-jack` against PipeWire's JACK implementation; do not start a separate `jackd` server.
2. Configure a blank REAPER project with one mono track on input 1, record-armed, input monitoring enabled, no FX, unity track and master gain, routed dry to output 1. Leave the transport stopped.
3. Use `pw-metadata` to force the graph clock under test. The target configuration is 48,000 Hz and 64 frames per quantum.
4. Wire the measurement loop:

   ```text
   jack_delay:out -> REAPER:in1 -> monitored dry REAPER track -> REAPER:out1
                  -> TestLoop:playback_FL -> TestLoop:monitor_FL -> jack_delay:in
   ```

   For a hardware run, the DAW output instead goes to interface playback 1, through a physical output-to-input cable, and returns through interface capture 1. That hardware variant is defined in [`docs/reaper-pipewire-latency.md`](../reaper-pipewire-latency.md), but it was not the run measured here.
5. Run three independent 8-second passes:

   ```sh
   tools/pipe-audio/daw_rtl.py \
     --out receipts/pipe-audio/virtual-48000-64 \
     --port-out TestLoop:playback_FL \
     --port-in TestLoop:monitor_FL \
     --runs 3 --secs 8 reaper
   ```

6. Use the final `jack_iodelay` reading from each pass, not buffer-size arithmetic. Confirm the actual `runs[].rate` and `runs[].bufsize` in the JSON receipt and count xruns with the JACK xrun callback. Inspect `status`, fit flags, wiring failures, and restoration failures before accepting any pass.
7. Keep the generated JSON and `.results.txt` files as raw evidence. Restore clock overrides and test wiring after the run.

## Pass/fail criteria

The numeric threshold is the Track A target from [`GATES.md`](../../GATES.md): **measured round-trip latency must be strictly below 6.5 ms at 48 kHz / 64 frames, with zero xruns**.

A pass is valid only when all of these are true:

- all three passes report `status=ok`;
- the actual measured rate is 48,000 Hz and buffer size is 64 frames;
- every final measured RTL is **< 6.5 ms**;
- every pass reports `xruns=0`;
- there are no suspect fit flags, wiring failures, or restoration failures;
- for a hardware gate claim, the loop includes a physical interface output-to-input cable and the exact interface model is recorded.

A virtual-loop run can pass as a software-path control, but it cannot satisfy physical gate A2.3 or the ten-minute live-input gate A5.2 even when its numeric result is below 6.5 ms.

## Measured results

| Rate | Buffer | RTL per pass | Worst measured RTL | Xruns | Raw evidence | Verdict |
| ---: | ---: | :--- | ---: | ---: | :--- | :--- |
| 48,000 Hz | 64 frames | 2.667 / 2.667 / 2.667 ms | 2.667 ms (128.001 frames) | 0 | [JSON](../../receipts/pipe-audio/virtual-48000-64/2026-12-26-reaper-rtl.json) · [results](../../receipts/pipe-audio/virtual-48000-64/2026-12-26-reaper-rtl.results.txt) | **PASS** as software-path control; **NOT A PHYSICAL A2.3 PASS** |
| 48,000 Hz | 128 frames | 5.333 / 5.333 / 5.333 ms | 5.333 ms (256.000 frames) | 0 | [JSON](../../receipts/pipe-audio/virtual-48000-128/2026-12-26-reaper-rtl.json) · [results](../../receipts/pipe-audio/virtual-48000-128/2026-12-26-reaper-rtl.results.txt) | Control row only; not the 64-frame target |
| 44,100 Hz | 128 frames | 5.805 / 5.805 / 5.805 ms | 5.805 ms (256.000 frames) | 0 | [JSON](../../receipts/pipe-audio/virtual-44100-128/2026-12-26-reaper-rtl.json) · [results](../../receipts/pipe-audio/virtual-44100-128/2026-12-26-reaper-rtl.results.txt) | Control row only; not the target rate or buffer |

## Interpretation and limits

- REAPER's virtual monitoring path measured approximately two graph cycles at 64 frames: 128.000-128.001 frames, or 2.667 ms at 48 kHz. This demonstrates that the REAPER + PipeWire-JACK software path can sit well below the 6.5 ms threshold in an idle, private graph.
- The run had no hardware interface, so it excludes converter delay, USB isochronous queueing, cable routing, direct-monitor interaction, and real-time scheduling behavior on a studio host.
- The earlier Volt 276 physical-loop receipts measured PipeWire without REAPER. Their latency cannot be added to or combined with this REAPER result.
- The next hardware receipt must repeat this exact monitored-REAPER path through a cabled class-compliant interface at 48 kHz / 64 frames, then run the ten-minute live monitoring soak required by A5.2.

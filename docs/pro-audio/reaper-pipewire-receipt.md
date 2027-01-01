# REAPER PipeWire low-latency measurement receipt

**Measurement date:** 2026-12-26, re-verified 2027-01-01 on Debian 13 / PipeWire 1.4.2 (trixie) — see the two sections at the bottom.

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

## Buffer and quantum settings (recorded)

What actually sets REAPER's buffer on PipeWire, as recorded in the
[2027-01-01 raw evidence](../../receipts/2027-01-01-reaper-pipewire-low-latency/):

- **REAPER's device is the graph.** `reaper.ini` selects the PipeWire JACK shim with
  `linux_audio_mode=0`; there is no separate REAPER buffer setting in this mode. REAPER's audio
  device reports the graph quantum as its buffer — `device BSIZE true 64` at the 64-frame
  setting — and every `reaper` row of the committed pass shows `quantum=64 bsize=64`: the
  client saw exactly the buffer the graph ran.
- **The quantum is set on the PipeWire side.** The lever that works is the `settings`
  metadata: `clock.force-quantum` (forced per size during the pass and reset to 0 on harness
  exit), `clock.force-rate`, and the graph defaults `clock.quantum` / `clock.min-quantum` /
  `clock.max-quantum` (1024 / 32 / 2048 at `clock.rate` 48000 in the private test graph;
  dumps in `quantum-settings-before.txt`, `quantum-settings-forced-64.txt` and
  `quantum-settings-after.txt`). This is the same knob the studio CLI drives:
  `omarchy-studio quantum 64`, or `omarchy-studio quantum profile studio|live|balanced`
  (256 / 128 / 1024 frames at 48 kHz).
- **A client-side JACK `node.latency` request is not a substitute on PipeWire 1.4.2**: the
  [2026-12-27 receipt](../../receipts/2026-12-27-reaper-pipewire-virtual-loopback-rtl.md)
  measured the repo's JACK latency drop-in leave the graph at 1024 with
  `node.lock-quantum=true` on REAPER's node. Force the clock (or use the studio CLI) instead.
- **What REAPER compensates with is not the buffer**: `GetInputOutputLatency()` returned
  input 0 / output 0 samples and `GetOutputLatency()` 0.0 s at every quantum
  (`reported-latency.txt`), while the measured round trip is one quantum. Material recorded
  against this graph lands late (usually one quantum in the virtual-loop tests; one of three
  uncorrected 128-frame takes landed 256 samples late) unless the input manual offset is
  measured and set by hand in REAPER's Options → Preferences → Audio → Recording (**Input
  manual offset**, `adjrecmanlatin`).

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

## Re-verification on Debian 13 / PipeWire 1.4.2 (2027-01-01)

The full harness protocol (three 8 s runs plus one 60 s run per size, the standalone JACK
control `vloop` first) was re-run in a second container: Debian 13 (trixie) with trixie's
native `pipewire 1.4.2-1` and `wireplumber 0.5.8-2` packages, 2 vCPU, no real-time priority,
load average 120–165 from other tenants. Full receipt:
[`receipts/2027-01-01-reaper-pipewire-low-latency.md`](../../receipts/2027-01-01-reaper-pipewire-low-latency.md).

| Client | Quantum | BSIZE seen by the client | RTL short runs (samples) | RTL 60 s (samples) | RTL 60 s (ms) | Xruns in 60 s: own callback / xrunc | Status |
| :--- | ---: | ---: | :--- | ---: | ---: | ---: | :--- |
| vloop | 32 | 32 | 32 / 32 / 32 | 32 | 0.67 | 215 / 224 | MISSES x1 |
| reaper | 32 | 32 | 32 / 32 / 32 | 32 | 0.67 | NA / 65 | MISSES x2 |
| vloop | 64 | 64 | 64 / 64 / 64 | 64 | 1.33 | 67 / 66 | MISSES x1 |
| reaper | 64 | 64 | 64 / 64 / 64 | 64 | 1.33 | NA / 30 | MISSES x2 |
| vloop | 128 | 128 | 128 / 128 / 128 | 128 | 2.67 | 7 / 7 | ok |
| reaper | 128 | 128 | 128 / 128 / 128 | 128 | 2.67 | NA / 3 | MISSES x1 |
| vloop | 256 | 256 | 256 / 256 / 256 | 256 | 5.33 | 1 / 0 | ok |
| reaper | 256 | 256 | 256 / 256 / 256 | 256 | 5.33 | NA / 0 | ok |
| vloop | 512 | 512 | 512 / 512 / 512 | 512 | 10.67 | 1 / 0 | ok |
| reaper | 512 | 512 | 512 / 512 / 512 | 512 | 10.67 | NA / 0 | ok |
| vloop | 1024 | 1024 | 1024 / 1024 / 1024 | 1024 | 21.33 | 1 / 0 | ok |
| reaper | 1024 | 1024 | 1024 / 1024 / 1024 | 1024 | 21.33 | NA / 0 | ok |

**Measured 64-sample round trip: exactly 64 samples = 1.333 ms at 48 kHz, `min == max` in
every reading that returned** — the same one-quantum result as 2026-12-27 and 2026-12-31, now
on a third host and a native trixie package set. "MISSES" marks bursts lost with a cycle in an
xrun under the loaded host (load average 120–165, no real-time priority, 2 vCPU); it is an
xrun statement, not a latency one: every reading that did come back was exactly one quantum.
The software-path budget (strictly below 6.5 ms at 64 frames) **passes**; the physical gates
A2.1/A2.3 and the live-studio gate A5.2 remain **not evaluated** here (no interface, no cable;
A5.2 additionally needs 0 dropouts for 10 minutes, which this loaded non-RT container does not
provide — 30 `xrunc` xruns beside REAPER's 60 s run at 64).

The committed evidence is guarded by `tests/test_reaper_low_latency.py` (runs in the
docs-lint CI lane): the 64-sample REAPER rows must read exactly one quantum below the Track-A
budget, the `vloop` control must read the same, the buffer/quantum settings dumps and
`linux_audio_mode=0` must be recorded, and planted violations (slower reading, unstable
reading, missing settings dumps, wrong device mode) must fail.

## Interpretation and limits

- REAPER's virtual monitoring path measured approximately two graph cycles at 64 frames: 128.000-128.001 frames, or 2.667 ms at 48 kHz. This demonstrates that the REAPER + PipeWire-JACK software path can sit well below the 6.5 ms threshold in an idle, private graph.
- The run had no hardware interface, so it excludes converter delay, USB isochronous queueing, cable routing, direct-monitor interaction, and real-time scheduling behavior on a studio host.
- The earlier Volt 276 physical-loop receipts measured PipeWire without REAPER. Their latency cannot be added to or combined with this REAPER result.
- The next hardware receipt must repeat this exact monitored-REAPER path through a cabled class-compliant interface at 48 kHz / 64 frames, then run the ten-minute live monitoring soak required by A5.2.

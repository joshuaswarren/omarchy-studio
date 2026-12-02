# 2026-12-02: Fixed USB buffer: PipeWire round trip under 10 ms at 64 samples

Same machine, interface, cable and harness as
[`2026-12-02-volt276-loopback-rtl.md`](2026-12-02-volt276-loopback-rtl.md): Universal Audio Volt 276 on an
Apple Silicon Mac mini, `linux-aurora` 7.1.12, PipeWire 1.6.12, WirePlumber 0.5.19, `pipewire-jack` 1.6.12,
monitor output 1 cabled to input 1, `jack_iodelay` at 48 kHz. Every PipeWire run below also had this repo's
`51-omarchy-studio-jack-latency.conf` (JACK clients at 64 samples).

Raw output: [`2026-12-02-volt276-usb-buffer/`](2026-12-02-volt276-usb-buffer/) holds every result row, the
WirePlumber rule each run used (`*-wp.conf`), the desktop-stream level checks and the run scripts
(`scripts-*.sh`; `exp.sh` writes one rule to `~/.config/wireplumber/wireplumber.conf.d/`, restarts
PipeWire and calls `benchmarks/rtl/loopback.sh`). Each row records the ALSA period and buffer the device
actually opened (`/proc/asound/card0/pcm0[pc]/sub0/hw_params`) and the `pw-top` ERR count of both Volt
nodes at the start and end of the run.

## Where the 8 ms went

With the shipped config, PipeWire opened the Volt with period 32 and buffer **32768** frames in both
directions. During a 64-sample run the playback status read `delay 528` with `avail 32624`, so about
144 frames sat in the ring buffer and about 384 frames (8.0 ms) sat in snd-usb-audio's URBs
(`e0-base`). The driver sizes its playback queue as URBs per period times periods per buffer, capped at
12 URBs and 18 ms (`data_ep_set_params` in `sound/usb/endpoint.c`). A 1024-period buffer always hits the
cap; `jackd -n 2` gets 4 URBs.

| Run | Rule on the USB nodes | ALSA period / buffer | RTL at 64 (ms) | Xruns |
| :--- | :--- | :--- | :--- | ---: |
| e0 | none (shipped) | 32 / 32768 | 15.47 / 16.52 / 16.60 | 0 |
| e1 | `period-size 64` | 32 / 32768 (PipeWire halves the period on batch devices) | 16.52 / 16.49 / 16.65 | 0 |
| e2 | `period-size 64`, `period-num 2` | 32 / 64; graph forced to 32, ERR 1377 | unusable | - |
| f1, h1, i1 | `period-num 4` | 32 / 128 | 6.97 / 9.08 / 9.48; 9.48 / 9.08 / 9.60; 6.82 / 9.73 / 9.62 | 0 |
| k1 (60 s) | `period-num 4` | 32 / 128 | 7.34 (6.77 to 7.95 over 60 s) | 0 |
| j1 | `period-num 4`, desktop stream opened the device first | 512 / 2048 | 25.45 / 26.17 / 26.89 | 0 |
| h2 | `disable-batch`, `period-size 64`, `period-num 2` | 64 / 128 | 8.24 / 10.13 / 10.11 | 0 |
| k2 (60 s) | same as h2 | 64 / 128 | 9.75 (8.95 to 10.34) | 0 |
| j2 | same as h2, desktop stream opened the device first | 64 / 128 | 9.16 / 8.74 / 9.69 | 0 |
| q1 | `disable-batch`, `period-size 64`, `period-num 4` | 64 / 256 | 12.17 / 12.45 / 12.17 | 0 |

`period-num` alone only helps when the DAW opens the device: a desktop stream at 1024 opens it with a
2048-frame buffer, and the buffer stays when the DAW drops the quantum to 64 (`j1`). A fixed period
size with `disable-batch` gives the same buffer whoever opens the device. RTL grows with the buffer
(128 frames: ~9.5 ms, 256 frames: ~12.2 ms), so the smallest buffer that stays clean wins.

## 32 samples: buffer and period size, not the CPU

| Run | Path | Period x periods (buffer) | RTL (ms) | Xruns per 8 s run |
| :--- | :--- | :--- | :--- | ---: |
| raw (first receipt) | raw ALSA `jackd` | 32 x 2 (64), 32 x 3 (96) | no lock | 315 to 881 |
| g3 | raw ALSA, pinned to the P cores | 32 x 3 (96) | no lock | 338 to 533 |
| g1, g4 | raw ALSA, g4 pinned | 48 x 2 (96) | no lock | 329 to 537 |
| g2 | raw ALSA | 48 x 3 (144) | 8.22 / 8.22 / 8.10 | 0 |
| n3 | raw ALSA | 32 x 4 (128) | 7.56 / 7.45 / 8.29 | 0 |
| n4 | raw ALSA | 32 x 5 (160) | 7.97 / 7.33 / 7.33 | 0 |
| n1 | PipeWire, `disable-batch`, `period-size 32`, `period-num 4` | 32 x 4 (128) | 8.23 / 8.20 / 8.17 | 0 |
| n2 | same rule, quantum 64 | 32 x 4 (128) | 9.26 / 9.26 / 9.01 | 0 |
| k4, k5 | PipeWire, `period-num 4` / `8` (batch halving leaves 16-frame periods) | 16 x 4 (64), 16 x 8 (128) | no lock | 0 counted |

With periods of 32 frames or more, every buffer under 128 frames lost lock and every buffer of 128 frames or
more held, on both paths. 16-frame periods lost lock even with a 128-frame buffer (k5), so the period size
matters too; the shipped rule fixes both at 32 x 4. Pinning `jackd` and its clients to the P cores
(`taskset -c 7-11`) changed nothing. The xHCI interrupt for this port lands on CPU 0 and the kernel is
`PREEMPT` (not RT), so interrupt latency stays a candidate for the remaining instability at 32 samples (see
r3 below). On the raw path 159 to 237 frames (3.3 to 4.9 ms) sit outside the
period buffers (n3, n4, g2), so 32 samples lands at 7.3 to 8.3 ms here, not 6 ms.

## The shipped rule

`51-omarchy-studio-proaudio.conf` now sets, on every USB ALSA node: `api.alsa.disable-batch = true`,
`api.alsa.period-size = 32`, `api.alsa.period-num = 4`, `node.max-latency = "64/48000"`. The latency
cap keeps the graph at 64 samples or less on these devices: with the 128-frame buffer a forced quantum
of 256 or 128 produced no `jack_iodelay` reading at all (`m1`, `m2`, `p3`), even though no counter
reported an error.

Verification of that exact rule (`scripts-batch12.sh`):

| Check | Result |
| :--- | :--- |
| Desktop stream alone (`pw-play --latency 1024`, -20 dBFS 1 kHz) recorded on input 1 | -41.4 dBFS peak, crest factor 1.42 (a clean sine is 1.41; the first receipt read -41.5 dBFS with `aplay` on raw ALSA). The graph ran at quantum 64 under the 1024 request. |
| DAW at 64 after the desktop stream opened the device | 9.74 / 8.98 / 9.87 ms; 60 s 9.15 ms (8.41 to 9.69), 0 xruns, ERR 0 |
| Forced quantum 32 | 8.82 / 8.57 / 7.87 ms, xruns 2 / 7 / 0, ERR on one Volt node +3 / +5 / 0 |
| The packaged file itself, installed as the only rule (`scripts-verify.sh`), JACK client at 64 | ALSA period 32 / buffer 128; 9.13 / 9.13 / 9.01 ms, 0 xruns, ERR 0 during the runs |

Before this change the same 64-sample check measured 16.6 ms, and 77.6 ms before the JACK drop-in.

## Limits

- Measured on one interface and one host. The rule matches every USB audio device, including USB speakers.
- A quantum above 64 is not available on USB interfaces while the rule is active. `jack_bufsize` or
  `pw-metadata ... clock.force-quantum` above 64 left `jack_iodelay` with no reading (m1, m2, p3). To trade latency for a larger
  buffer, copy the rule to `~/.config/wireplumber/wireplumber.conf.d/51-omarchy-studio-proaudio.conf` and
  change the USB node block to the q2 values: `period-size = 64`, `period-num = 4`, and delete the
  `node.max-latency` line (`q2-fixed64x4-q128-180341-wp.conf`: quantum 128 at 15.3 to 15.8 ms; 64 at 12.2 ms, q1).
- 32 samples is usable but not clean on this host: n1 had 0 xruns, r3 had 9 in 24 s.

# 2026-12-02: Volt 276 loopback round-trip latency, raw ALSA vs PipeWire-JACK

## Setup

- Machine: Apple Silicon Mac mini running Omarchy (Arch Linux ARM), kernel `linux-aurora` 7.1.12.
- Interface: Universal Audio Volt 276 (USB ID `2b5a:0023`), front USB port, USB 2.0 high speed (480 Mbit/s).
  ALSA offers 2 in / 2 out, `S32_LE` (24-bit) or `S16_LE`, at 44.1, 48, 88.2, 96, 176.4 and 192 kHz,
  asynchronous endpoints with a 125 µs packet interval (`/proc/asound/card0/stream0`).
- Cable: monitor output 1/L into input 1. Levels: a -20 dBFS 1 kHz sine on output 1 read back at
  -41.5 dBFS peak on input 1; input 2 stayed at the -93 dBFS noise floor.
- Tools: `jack_iodelay` (`jack-example-tools` 4-2), JACK2 `jackd` 1.9.22 for raw ALSA,
  PipeWire 1.6.12 + `pipewire-jack` 1.6.12 + WirePlumber 0.5.19 with this repo's Pro Audio drop-in.
  The user is in the `realtime` group (`rtprio 98`); PipeWire data threads ran `SCHED_RR` 20 through rtkit.
- Raw output: [`2026-12-02-volt276-loopback-rtl/`](2026-12-02-volt276-loopback-rtl/) holds every
  `*-results.txt` line (each with all distinct `jack_iodelay` readings of the run), the `pw-top` samples,
  the level check and the WirePlumber file used for the tuning probe.
- Harness: [`benchmarks/rtl/loopback.sh`](../benchmarks/rtl/loopback.sh) and its xrun counter
  [`benchmarks/rtl/xrunc.c`](../benchmarks/rtl/xrunc.c). Each buffer size gets three 8 s runs (each a fresh
  `jackd` start, or a fresh PipeWire device open after the 5 s suspend timeout) and one 60 s run.
  The RTL column is the last `jack_iodelay` reading of the run. Xruns come from the JACK xrun callback,
  and for PipeWire also from the `ERR` column of `pw-top -b`, sampled every 3 s during the forced-quantum
  matrix (170 samples, 400 Volt node rows in any state, all `ERR` 0).

Commands:

```sh
cc -O2 -o benchmarks/rtl/xrunc benchmarks/rtl/xrunc.c -ljack
DEV=hw:V276 benchmarks/rtl/loopback.sh raw raw                     # jackd -d alsa -n 2
DEV=hw:V276 NPER=3 SIZES="32 64" benchmarks/rtl/loopback.sh raw raw-n3
PW_FORCE=0 SIZES=default benchmarks/rtl/loopback.sh pw pw-default  # as shipped before this change
benchmarks/rtl/loopback.sh pw pw-force                             # clock.force-quantum per size
PW_FORCE=0 SIZES=64 benchmarks/rtl/loopback.sh pw pw-fix           # with 51-omarchy-studio-jack-latency.conf
# Tuning probe: pw-tuned-wireplumber-probe.conf copied to ~/.config/wireplumber/wireplumber.conf.d/,
# then: systemctl --user restart pipewire pipewire-pulse wireplumber
PW_FORCE=0 SIZES=64 benchmarks/rtl/loopback.sh pw pw-tuned
```

## Results (48 kHz)

| Path | Buffer | RTL run 1 / 2 / 3 (ms) | RTL 60 s run (ms) | Xruns in 60 s |
| :--- | ---: | :--- | ---: | ---: |
| raw ALSA, 2 periods | 32 | no lock | no lock | 4181 |
| raw ALSA, 3 periods | 32 | no lock | no lock | 2485 |
| raw ALSA, 2 periods | 64 | 8.70 / 8.72 / 8.70 | 8.83 | 0 |
| raw ALSA, 3 periods | 64 | 8.54 / 8.54 / 8.54 | 8.66 | 0 |
| raw ALSA, 2 periods | 128 | 11.33 / 11.20 / 11.33 | 12.33 | 0 |
| raw ALSA, 2 periods | 256 | 20.35 / 20.33 / 20.33 | 20.20 | 0 |
| PipeWire, shipped config (quantum 1024) | 1024 | 77.62 / 77.62 / 77.64 | 78.17 | 0 |
| PipeWire, forced quantum | 32 | no stable lock | no stable lock | 0 counted |
| PipeWire, forced quantum | 64 | 16.48 / 16.68 / 16.43 | 15.60 | 0 |
| PipeWire, forced quantum | 128 | 21.11 / 20.97 / 21.15 | 19.40 | 0 |
| PipeWire, forced quantum | 256 | 30.02 / 30.18 / 30.07 | 28.04 | 0 |
| PipeWire, this change (`node.latency = 64/48000`) | 64 | 16.60 / 16.71 / 16.72 | 15.60 | 0 |

"No lock": at 32 samples `jack_iodelay` read 0, nothing, or values from 128 ms to 1.26 s that changed
every reading. Raw ALSA logged hundreds of `alsa_pcm: xrun` lines per 8 s. Under PipeWire the
callback and `pw-top` both counted 0 xruns while the signal was lost, so a PipeWire xrun count of 0 at
32 samples does not mean clean audio. 32 samples is not usable on this host through this interface.

## Where the round trip goes

Buffer math for raw ALSA at 64 samples with 2 periods: 1 capture period + 2 playback periods
= 192 frames = 4.0 ms. Measured: 417.7 frames = 8.70 ms. The 225 extra frames (4.7 ms) sit outside
JACK's buffers. Across sizes and periods the extra was 153 to 231 frames (3.2 to 4.8 ms). It changed
between starts at the same size (128: 153 vs 159 vs 207 frames), which points at the start phase of
the USB packet stream against the period. Adding a third playback period moved the total by only
8 frames (417.7 to 409.7), so the USB playback queue, not JACK's ring buffer, sets the playback side.
The fixed part is the snd-usb-audio isochronous queues in both directions plus the converters' AD and
DA filter delay. This loopback cannot split those two; that needs the same cable on macOS (gate A2.2).

PipeWire at 64 samples adds 6.8 to 8.2 ms on top of raw ALSA. The reading climbs for the first ~3 s
of each run (from 11.06 ms to 16.58 ms over the first 12 readings at 64, 250 ms apart, in
`pw-force-iod-64-1.txt`) and then settles, which matches PipeWire's ALSA nodes building up their
buffer target after the device opens. A probe with `api.alsa.period-size = 64`,
`api.alsa.headroom = 0` and `api.alsa.disable-batch = true` on the USB nodes measured
14.81 / 14.94 / 14.81 ms and 14.60 ms over 60 s, a 1.8 ms gain. It is not part of this change:
it was measured on one interface only, and that run has no `pw-top` sample.

## Gates

- A2.1: 64 samples measured on both paths; 32 samples does not run on this interface and host.
- A2.3 (< 6.5 ms RTL at 64 samples, 0 xruns): not met. Raw ALSA 8.54 ms, PipeWire 16.6 ms.

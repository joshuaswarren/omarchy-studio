# 2026-12-18: jwm1 live PipeWire quantum-profile round-trip — attempt record, no trustworthy RTL

## Request and outcome

Main's #14087 asked for live hardware PipeWire round-trip testing of the three
quantum profiles (balanced 1024 / studio 256 / live 128 frames at 48 kHz,
`omarchy-studio quantum profile`) on an eligible Linux lab Mac, with
latency/xrun/glitch numbers.

**No trustworthy round-trip latency was captured.** The only physical loop
path available produces readings that cannot be trusted; the electrical
loopback the harness is designed for does not exist on the desk. What this
receipt does establish, with raw artifacts: the profile-switching mechanism
works, and the xrun behavior differs sharply by profile.

## Why there is no valid RTL number

- jack_iodelay measures a loop through `jack_delay:out -> playback -> physical
  path -> capture -> jack_delay:in`. A valid reading needs a stable, quiet,
  wideband path with flat response (the Dec 2 receipt used an electrical cable:
  Volt 276 monitor out into input 1, -20 dBFS tone reading back at -41.5 dBFS).
- jwm1 (13-inch M1 MacBook Pro) has no loopback cable on its desk. Its audio
  surface is the built-in J293 codec (headphones/headset), a StarTech USB
  interface (speaker out + mic in, no loop wiring between them), and a Logitech
  C920 webcam mic.
- StarTech out → StarTech mic: silent. Raw ALSA `speaker-test` on
  `plughw:Device,0` streams (verified `RUNNING` in
  `/proc/asound/card2/pcm0p/sub0/status`) but the mic records noise floor
  (peak 0.015 %FS, RMS 3.6e-5). Either the desk speakers are unpowered or the
  out/in pair is not wired to the same speaker. A transient in the first
  capture (peak 14 %FS over a 3.6e-5 RMS floor) was initially misread as
  signal; that was wrong and is recorded here as a correction.
- StarTech out → C920 webcam mic (air coupling): strong level (38 %FS) but the
  webcam's AGC, room reflections and the 32 kHz stream make jack_iodelay's
  correlation latch onto different reflection paths run-to-run. Measured
  readings ranged 28 ms to 1279 ms with multi-second outliers, so they are
  recorded as diagnostics only, never as RTL.
- jw14m2-linux has the same shape (built-in J414 codec + Logi webcam mic, no
  loopback interface) and was not run.

The `jack_iodelay` reading is therefore reported as **n/a (no valid loop)** for
all three profiles. Gate A2.1 (electrical loopback RTL at 32/64 samples) and
A2.2/A2.3 remain open on a host with a cabled loopback interface — the Volt 276
from the 2026-12-02 receipt is not currently attached to any lab Mac.

## What was measured (all runs on jwm1, PipeWire 1.6.12, pw-jack clients)

For each profile: `clock.force-quantum` set via `pw-metadata` (the same
mechanism `omarchy-studio quantum profile` uses), then the repo harness
`benchmarks/rtl/loopback.sh pw` with `PORT_IN`/`PORT_OUT` env overrides
(fixed in this session — see harness change below), three 8 s runs and one
60 s run. Xruns come from `xrunc` (JACK xrun callback) plus the `pw-top` ERR
delta on the two ALSA nodes.

| profile | quantum | requested | xruns (60 s run, xrunc) | pw-top ERR delta (60 s) | RTL |
| --- | --- | --- | --- | --- | --- |
| balanced | 1024 | 21.33 ms | 0 | 0/0 | n/a (no valid loop) |
| studio | 256 | 5.33 ms | 1 | 0/0 | n/a (no valid loop) |
| live | 128 | 2.67 ms | **141** | **174 / 15** (playback/capture) | n/a (no valid loop) |

The 8 s legs agree: live-128 xruns 23/15/22 with ERR deltas of tens per run,
studio-256 xruns 0–1, balanced-1024 xruns 0. Reading raw values: with the
webcam loop and its AGC, latency is unmeasurable, but the **xrun dimension is
independent of that**: at 128 frames the PipeWire graph on this host drops
hundreds of buffers per minute where 256 and 1024 drop none. On a host with
load 3.2 (several resident agent processes), `live` (2.67 ms budget) is not a
sustainable profile without core isolation; `studio` (5.33 ms) held clean.
Gate A3's `audio-rt.slice` core isolation is the designed countermeasure and
was not part of this run.

## Air-path diagnostic readings (NOT RTL — recorded for completeness)

- balanced 1024: 1023 ms / 450 ms / 708 ms / 173 ms (60 s)
- studio 256: 29 ms / 185 ms / 785 ms / 1245 ms (60 s)
- live 128: 824 ms / 1216 ms / 1053 ms / 1279 ms (60 s)

The spread (two orders of magnitude within one profile) is the reflection-path
latching described above, not audio-stack behavior.

## Harness change

`benchmarks/rtl/loopback.sh` hardcoded `system:capture_1`/`system:playback_1`.
Under `pw-jack` those alias names do not exist (the port list carries real node
names like `HD Pro Webcam C920 Analog Stereo:capture_FL`), and `jack_connect`
returns 0 without creating a link for unknown port names, which silently
produced empty loops. The harness now accepts `PORT_IN`/`PORT_OUT` env
overrides (defaults unchanged), so pw-mode loops on real port names work. This
unblocks pw-mode multi-card runs; the raw `jackd` mode keeps its
single-device `system:*` semantics.

## Commands

```sh
# one-time (jwm1): harness needs jack_iodelay (jack-example-tools) and xrunc
sudo pacman -S --needed jack-example-tools
cc -O2 -o benchmarks/rtl/xrunc benchmarks/rtl/xrunc.c -ljack -lm

# profile run (repeat per profile; env sets the loop endpoints)
export PORT_IN="HD Pro Webcam C920 Analog Stereo:capture_FL"
export PORT_OUT="USB Advanced Audio Device Analog Stereo:playback_FL"
export PW_FORCE=1
SIZES=1024 ./loopback.sh pw wG7-bal      # balanced profile
SIZES=256  ./loopback.sh pw wG7-studio   # studio profile
SIZES=128  ./loopback.sh pw wG7-live     # live profile

# signal probes that established the loop facts above
pw-play --target alsa_output.usb-StarTech.com_USB_Advanced_Audio_Device-00.analog-stereo /tmp/wG7-tone2.wav
pw-record --target alsa_input.usb-StarTech.com_USB_Advanced_Audio_Device-00.mono-fallback /tmp/wG7-mic.wav
speaker-test -c2 -twav -D plughw:Device,0 -l3   # raw ALSA, sink suspended first
```

## Cleanup

Defaults restored (`audio_effect.j293-convolver` sink, `omarchy_asahi_mic`
source), `clock.force-quantum` cleared to 0, no `jack_iodelay` processes left
running, no repository state changed on jwm1 beyond the fresh public-repo
clone and the two built harness binaries.

## Next step for the gate

Gate A2 needs an electrical loopback: either bring the Volt 276 (or any
class-compliant interface with in+out) back to a lab desk, or order a pair of
1/4"/3.5mm loopback cables for a desk interface. Nothing in the audio stack
blocks it; the harness is ready.

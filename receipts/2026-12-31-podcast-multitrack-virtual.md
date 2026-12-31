# Headless multitrack podcast recording on PipeWire virtual sources — receipt

**Date:** 2026-12-31

**Scope:** software path only — virtual PipeWire devices on a private daemon, no physical audio
interface, no audible output. Proves the multitrack routing test itself, including that its
negative controls are sensitive to swapped and missing routing.

## What landed

- [`tools/pipe-audio/podcast_multitrack_test.py`](../tools/pipe-audio/podcast_multitrack_test.py) —
  the test. It starts a private PipeWire daemon plus WirePlumber on their own
  `PIPEWIRE_RUNTIME_DIR` (the desktop session's graph is never touched), creates two virtual mono
  microphones (`Audio/Source/Virtual` null-audio nodes, `podcast_mic_a` / `podcast_mic_b`), feeds
  mic A a 440 Hz tone and mic B a 997 Hz tone with `pw-play`, and records both mics at the same
  time with two `pw-record` clients to separate 48 kHz mono WAV tracks. Every link is made
  explicitly with `pw-link` on port IDs — the streams are created with `--target 0`, so no
  autolinking policy decides any part of the routing — and the link set is read back from the
  daemon before the recording starts.
- [`tests/test_podcast_multitrack.py`](../tests/test_podcast_multitrack.py) — pytest wrapper
  (skips on hosts without the PipeWire tools).
- [`docs/music-podcast-workflow.md`](../docs/music-podcast-workflow.md) — the music/podcast
  workflow guide linking the script and this receipt.

## Checks each track must pass

1. 48 kHz mono WAV.
2. Tone-bearing content duration within ±0.5 s of the 3 s recording length (the file leads with
   a fraction of a second of wiring lead-in, so the content span — first-to-last sample above
   the noise floor — is what is measured).
3. Non-silent (rms ≥ 0.02).
4. Own tone at the generated amplitude (0.5 ± tolerance).
5. The other mic's tone below the crosstalk ceiling (amplitude ≤ 0.02, i.e. −28 dB).
6. Spectral purity: after the best-fit own tone is subtracted, residual/rms ≤ 0.3.

Tone analysis is an exact-frequency correlation (single-frequency DFT), dependency-free pure
Python — no numpy, no ffmpeg.

## Negative controls

- `--swap` wires each recorder to the wrong microphone. Measured: both tracks read the other
  mic's tone at full amplitude; the own-tone, crosstalk and purity checks fail; exit 1.
- `--missing` never links mic B's capture. Measured: `track_b.wav` carries no tone-bearing
  content; exit 1.
- `--selftest` runs the positive run plus both negative controls in fresh private instances and
  exits 0 only when the positive passes and both negatives exit non-zero.

## Measured output

Host: x86_64 LXC container on a Proxmox host, Debian 12 (bookworm), kernel `7.0.14-37-pve`,
no audio hardware visible (`/dev/snd` absent), PipeWire 1.4.2 + WirePlumber 0.5.8 from
bookworm-backports ([env.txt](2026-12-31-podcast-multitrack-virtual/env.txt)).
Full raw output: [selftest-output.txt](2026-12-31-podcast-multitrack-virtual/selftest-output.txt).
The recorded WAVs themselves are regenerable scratch audio and so are not committed (`.gitignore`
keeps `*.wav` out by policy); their sha256 fingerprints at measure time:

```text
f2cba286352d63e752006612dae9fb0c4280fd2c2cb2470e6f551cc5094a95e6  track_a.wav
4f5c2be386cccb108a513b4ef2197b3af1d76501025199fa05ba1aba528e87bd  track_b.wav
```

```text
$ python3 tools/pipe-audio/podcast_multitrack_test.py --secs 3 --selftest
== selftest: positive run (correct routing) ==
  PASS [track_a.wav] sample rate 48000: rate=48000
  PASS [track_a.wav] mono: channels=1
  PASS [track_a.wav] content duration within +/-0.5s of 3.0s: content=2.987s
  PASS [track_a.wav] non-silent: rms=0.3535
  PASS [track_a.wav] own tone (440 Hz) at the generated amplitude: amplitude=0.500
  PASS [track_a.wav] other tone (997 Hz) below crosstalk: amplitude=0.0001
  PASS [track_a.wav] spectral purity: residual/rms=0.000
  PASS [track_b.wav] (same seven checks, own/other tones exchanged)
RESULT mode=normal PASS
== selftest: negative control (swapped routing) ==
  FAIL [track_a.wav] own tone: amplitude=0.000 / other tone: amplitude=0.5000 / purity 1.000
  FAIL [track_b.wav] own tone: amplitude=0.000 / other tone: amplitude=0.5000 / purity 1.000
RESULT mode=swap FAIL
== selftest: negative control (missing routing) ==
  FAIL [track_b.wav] tone-bearing content present: empty or wrong-rate stream
RESULT mode=missing FAIL
== selftest summary ==
  PASS positive run passes
  PASS swapped routing is rejected (exit non-zero)
  PASS missing routing is rejected (exit non-zero)
SELFTEST PASS
```

```text
$ python3 -m pytest tests/test_podcast_multitrack.py -x -q
....                                                                     [100%]
4 passed in 42.23s
```

Measured crosstalk was −74 dB or better in both directions (other-tone amplitude 0.0001 against
an own-tone 0.5), consistent with two fully independent virtual devices: there is no shared
hardware path in the graph at all.

## Reproduce

On any host with PipeWire and WirePlumber (`pipewire pipewire-bin wireplumber` — no Pulse
compatibility layer, no D-Bus session, no audio hardware needed):

```sh
python3 tools/pipe-audio/podcast_multitrack_test.py --secs 3 --selftest
```

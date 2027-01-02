# Mixdown and loudness gate for the headless multitrack podcast test — receipt

**Date:** 2026-12-31

**Scope:** software path only — the same private-daemon PipeWire graph as the
[multitrack recording receipt](2026-12-31-podcast-multitrack-virtual.md), extended past the
recorded tracks to the podcast deliverable itself: one stereo mixdown master, metered with
`ffmpeg ebur128` against limits documented in the workflow guide. No physical audio interface,
no audible output, no loudness claim about real hardware or real voices.

## What landed

- [`tools/pipe-audio/podcast_multitrack_test.py`](../tools/pipe-audio/podcast_multitrack_test.py) —
  after the per-track checks, the test mixes the two recorded tracks to one stereo master with
  the exact command the
  [music/podcast workflow guide](../docs/music-podcast-workflow.md) documents — guest hard
  left, host hard right, `join` applies no gain — then gates the mixdown itself:

  ```sh
  ffmpeg -nostdin -y -i track_a.wav -i track_b.wav \
    -filter_complex '[0:a][1:a]join=inputs=2:channel_layout=stereo[out]' \
    -map '[out]' -c:a pcm_s16le -ar 48000 mixdown.wav
  ffmpeg -nostdin -i mixdown.wav -af ebur128=peak=true -f null -
  ```

  The mixdown must be a 48 kHz stereo WAV whose tone-bearing content duration matches the
  recording length (±0.5 s, same wiring-lead-in rule as the tracks), sit inside the documented
  integrated-loudness window (−8.0 to −5.0 LUFS) and stay under the documented true-peak
  ceiling (−4.0 dBTP). Metering parses the `ebur128=peak=true` Summary block exactly like
  `omarchy-audio-mcp`'s `pipewire_measure` does (`I:` and `Peak:` from the Summary split).
  `ffmpeg` joined `pipewire`/`wireplumber`/the pw tools in the script's and the pytest
  wrapper's required-tool lists, so hosts without it skip cleanly (exit 77).
- New negative control `--loud`: the tones are generated at 0.95 amplitude (+5.6 dB over the
  nominal 0.5). The per-track own-tone window now scales with the generated amplitude
  ([0.4, 1.3] × generated — the same 0.20–0.65 band as before at the nominal 0.5), so the
  per-track checks still pass and the over-loud master is rejected **by the mixdown loudness
  gate specifically**; `--selftest` asserts that gate failure explicitly.
- [`docs/music-podcast-workflow.md`](../docs/music-podcast-workflow.md) — the standing-proof
  section now lists the exact mixdown command and the three mixdown limits the test asserts;
  the Mix section cross-links it. The limits sit where the guide's production targets
  (−16 LUFS stereo podcast master, −1 dBTP ceiling) are discussed: the fixture masters are
  tones, so the asserted band is the tone-derived corridor around the measured nominal,
  measured with the same `ebur128` command that meters real masters.
- [`tests/test_podcast_multitrack.py`](../tests/test_podcast_multitrack.py) — new
  `test_over_loud_mixdown_input_exits_nonzero`; the positive-run test asserts the mixdown
  PASS lines; 5 tests total.

## Checks the mixdown must pass

1. 48 kHz stereo WAV (`pcm_s16le`).
2. Tone-bearing content duration within ±0.5 s of the 3 s recording length.
3. Integrated loudness inside −8.0 to −5.0 LUFS. Each amp-0.5 tone sits alone in its own
   channel and EBU R128 sums channel energies, so the nominal master measures ≈ −6.4 LUFS
   (a full-scale sine in every channel is 0 LUFS; the −3.01 dB/channel of an amp-0.5 sine plus
   the +3 dB channel-energy sum lands there).
4. True peak at or under −4.0 dBTP. The nominal master measures ≈ −4.9 dBTP: the 4x
   oversampled true peak of a pure sine overshoots its −6 dBFS sample peak, which is exactly
   what `peak=true` exists to catch.

## Measured output

Host: x86_64 LXC container on a Proxmox host, Debian 12 (bookworm), kernel `7.0.14-37-pve`,
no audio hardware visible, PipeWire 1.4.2 + WirePlumber 0.5.8 from bookworm-backports,
ffmpeg 5.1.9 ([env.txt](2026-12-31-podcast-mixdown-loudness/env.txt)).
Full raw output: [selftest-output.txt](2026-12-31-podcast-mixdown-loudness/selftest-output.txt).
The mixdown WAVs are regenerable scratch audio and are not committed (`.gitignore` keeps
`*.wav` out by policy); their sha256 fingerprints at measure time:

```text
be9f093703ef44e83eed7782da17a030a1209b29e446b5a67903303d59a15adb  positive/mixdown.wav
d813169b2901cfd54872877d32b5ee694bc0718bf884bf2a7fb14c534a35ddea  negative-loud/mixdown.wav
```

```text
$ python3 tools/pipe-audio/podcast_multitrack_test.py --secs 3 --selftest
  ... (per-track results as in the recording receipt)
  PASS [mixdown.wav] sample rate 48000: rate=48000
  PASS [mixdown.wav] stereo: channels=2
  PASS [mixdown.wav] content duration within +/-0.5s of 3.0s: content=2.944s (file 2.987s incl. wiring lead-in)
  PASS [mixdown.wav] integrated loudness within the documented window: I=-6.40 LUFS (window -8.0..-5.0)
  PASS [mixdown.wav] true peak under the documented ceiling: true peak=-4.90 dBTP (ceiling -4.0)
RESULT mode=normal PASS
== selftest: negative control (over-loud mixdown input) ==
  ... per-track checks pass at the generated 0.95 amplitude ...
  PASS [mixdown.wav] stereo: channels=2
  FAIL [mixdown.wav] integrated loudness within the documented window: I=-0.80 LUFS (window -8.0..-5.0)
  FAIL [mixdown.wav] true peak under the documented ceiling: true peak=0.60 dBTP (ceiling -4.0)
RESULT mode=loud FAIL
== selftest summary ==
  PASS positive run passes
  PASS swapped routing is rejected (exit non-zero)
  PASS missing routing is rejected (exit non-zero)
  PASS over-loud mixdown input is rejected (exit non-zero)
  PASS over-loud input trips the mixdown loudness gate specifically
SELFTEST PASS
```

```text
$ python3 -m pytest tests/test_podcast_multitrack.py -q
.....                                                                    [100%]
5 passed in 60.16s
```

Run-to-run spread across four measurements on this host: integrated loudness −6.40 LUFS every
run; true peak −5.30 to −4.90 dBTP (sine phase against the sample grid sets the overshoot), so
the −4.0 dBTP ceiling leaves ≈ 0.9 dB of measured headroom. The over-loud master measured
−0.80 LUFS / +0.60 dBTP — over the true-peak ceiling of 0 dBTP even before the test ceiling.

Negative-control notes:

- `--swap`: the two tracks fail their own-tone/crosstalk/purity checks and the run exits
  non-zero through the existing per-track gate. The swapped mixdown itself still meters
  −6.40 LUFS / −4.90 dBTP — identical energy, channels exchanged — which is why routing
  remains guarded per track and the loudness gate makes no routing claim.
- `--missing`: the never-linked mic's track has no content, and the mixdown fails
  `tone-bearing content present` before metering; exit non-zero either way.

## Reproduce

On any host with PipeWire, WirePlumber and ffmpeg (`pipewire pipewire-bin wireplumber ffmpeg`
— no Pulse compatibility layer, no D-Bus session, no audio hardware needed):

```sh
python3 tools/pipe-audio/podcast_multitrack_test.py --secs 3 --selftest
```

# Track B3 prompt-to-CLAP scaffold

`plugin.cpp` is a C++17 stereo CLAP effect with the entry point, factory,
descriptor, lifecycle, audio-port scan, parameter surface, and real-time
process loop in place. Prompt-generated DSP and knobs live in `prompt_dsp.h`:
the generator owns the parameter table, `processSample()`, and the block
render loop, while the CLAP ABI plumbing in `plugin.cpp` stays generic. Code
on the audio-thread path must not allocate, lock, perform I/O, or do
unbounded work.

The scaffold prompt ships one knob — **Gain** (linear, 0.0–4.0, default 1.0)
— driven by `CLAP_EVENT_PARAM_VALUE` automation events at their sample
offsets and by the params-extension `flush()` when the plugin is not
processing. `reset()` preserves parameter values per the CLAP contract.

## Test suite

Three ctest targets, run by the `plugin-test-suite` CI job (goal G20):

- `param_unit` — unit tests for `prompt_dsp.h` alone: knob-table metadata,
  clamp/parse/format round-trips, per-sample DSP math, and event-ordered
  block rendering. No dlopen, no host.
- `host_smoke` — the original basic host test: load the built `.clap`, walk
  the entry point and factory, pass one stereo block through.
- `integration_host` — loads the built `.clap` through the CLAP ABI like a
  host and asserts the full contract: no crash across the lifecycle
  (including hostile creation paths, broken output descriptors, zero-frame
  blocks, and unknown events), the correct parameter count and metadata, and
  expected audio output for known knob values. Expected values are hardcoded
  in the host so they cannot drift in lockstep with the header they test.

Build and run:

```sh
cmake -S plugins/track-b3 -B build/track-b3 -DCMAKE_BUILD_TYPE=Release
cmake --build build/track-b3 --parallel
ctest --test-dir build/track-b3 --output-on-failure
```

Realtime xrun test (the `headless-host-xruns` CI job; needs `pipewire` and
`pipewire-jack`, no sound card):

```sh
bash tests/test_track_b3_xruns.sh
```

It runs the built `.clap` in `benchmarks/rtl/xrunc-clap.c`, a headless JACK
host, on a private PipeWire graph at 128 frames / 48 kHz for 10 s. It fails on
any xrun, any `process()` call longer than its period, skipped cycles, or
output that is not the host's sine on both channels. A plugin that burns 3 ms
per block must be rejected by the same host. A heavily loaded machine can cause
xruns of its own; `max_process_us` in the output shows whether the plugin did.

Sanitizer lane (same lane as CI; findings are fatal):

```sh
cmake -S plugins/track-b3 -B build/track-b3-asan -DCMAKE_BUILD_TYPE=Debug -DTRACK_B3_SANITIZERS=ON
cmake --build build/track-b3-asan --parallel
ctest --test-dir build/track-b3-asan --output-on-failure
```

The build pins the upstream CLAP 1.2.11 headers with CMake `FetchContent` and
produces `build/track-b3/track-b3-prompt.clap` on Linux.

## Prompt-fixture probe (the CI gate)

`effect_probe.cpp` is the host-side behavioral gate for prompt-generated
effects. The `prompt-effect` lane of `.github/workflows/track-b3.yml`
regenerates the drive, reverb and voice fixtures from the prompts in
`tests/fixtures/prompts/` with the real toolchain
(`omarchy-studio synth prompt` -> `faust2clap`) and points ctest at the built
bundles:

```sh
cmake -S plugins/track-b3 -B build/track-b3 \
  -DPROMPT_EFFECT_CLAP=/path/to/drive-effect.clap \
  -DBROKEN_EFFECT_CLAP=/path/to/drive-effect-broken.clap \
  -DINVERTED_EFFECT_CLAP=/path/to/drive-effect-inverted.clap \
  -DREVERB_EFFECT_CLAP=/path/to/reverb-effect.clap
cmake --build build/track-b3 --parallel
ctest --test-dir build/track-b3 --output-on-failure
```

Probe tests register when the corresponding bundle paths are supplied:

- `prompt_effect_follows_parameter` — the processed 750 Hz tone barely departs
  from the input at `drive 0` and departs hard at `drive 100`: the parameter,
  not chance, specifies the difference. Silence in must give silence out (the
  DC rule), output must be finite and must not collapse.
- `prompt_effect_state_roundtrip` — `drive` set away from its default on one
  instance must read back the same value after a state save into a fresh
  instance's load, not the default.
- `broken_effect_fails_the_gate` — negative control against the deliberately
  broken sibling `tests/fixtures/prompts/drive-effect-broken.dsp` (a +0.05 DC
  bias). The probe's `expect-broken` mode passes only when the plugin is
  structurally the right effect — it loads, exposes stereo ports and the
  automatable `drive` parameter — *and* the measurement stages still reject
  it, so a wrong path, a corrupt bundle or a probe crash turns the control
  red instead of passing vacuously.
- `inverted_effect_fails_the_gate` — second negative control against
  `tests/fixtures/prompts/drive-effect-inverted.dsp`, which is clean on
  silence and finite everywhere but its control mapping is inverted (full
  distortion at `drive 0`): only the parameter-following measurements can
  catch it. A knob wired to nothing cannot serve here — Faust
  dead-code-eliminates unused hslider controls, so the defect has to live in
  the signal graph.
- `reverb_effect_headless_impulse` — loads, initializes and activates the
  generated stereo CLAP; an impulse at `mix 0` passes through unchanged,
  while `mix 1` produces a finite, measurable tail after 100 ms.
- `reverb_effect_state_roundtrip` — saves `mix` and restores it on a fresh
  instance, away from its default value.

### Note-driven instrument probe

`instrument_probe.cpp` is the host-side behavioral gate for the voice prompt
fixture `tests/fixtures/prompts/analog-voice.txt` (`analog saw voice, attack
5ms, release 400ms`). The prompt generates a Faust **instrument** — `declare
nvoices "8"` plus the `freq`/`gain`/`gate` poly convention controls that
faust2clap's `mydsp_poly` drives from CLAP note events — and the same probe
tests register when the built bundle is supplied:

```sh
cmake -S plugins/track-b3 -B build/track-b3 \
  -DVOICE_INSTRUMENT_CLAP=/path/to/analog-voice.clap
cmake --build build/track-b3 --parallel
ctest --test-dir build/track-b3 --output-on-failure
```

- `prompt_instrument_note_rings` — the plugin must describe itself as an
  instrument (no audio inputs, one stereo output, a CLAP-dialect note input).
  The probe renders pre-note silence, a CLAP note-on for note 69, a 0.5 s
  hold, a CLAP note-off and a 1 s tail: it asserts silence before the note-on,
  non-silent output while held, a measured pitch of 440 Hz (within 3%, from
  the rising zero crossings of the held window), and that the tail decays
  back to silence.
- `prompt_instrument_negative_control_silence` — the negative control: the
  same instrument, loaded and activated, gets a full render with **no note
  events at all** and must output silence.

The lane runs twice: plain, and with the plugin and probe both built under
`-fsanitize=address -fsanitize=undefined` (the plugin side is verified
instrumented — the lane fails unless libasan/libubsan are linked into every
bundle).

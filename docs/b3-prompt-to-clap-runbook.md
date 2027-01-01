# Track B3 Prompt-to-CLAP Build & Test Runbook

This is the build-and-test recipe for gate B3: turn a text prompt into a gated,
installed native `.clap` binary with exact commands, name the CI gate that
validates the artifact, and point at the passing test evidence. It stops at
"the gated `.clap` is installed and reloads"; the DAW hot-load/GUI half of the
recipe lives in the [end-to-end pipeline runbook](prompt-to-clap-pipeline.md)
and the host matrix it cites.

The committed evidence of record for this runbook is the PR #120 receipt
[`receipts/2026-12-31-g20-prompt-to-clap-post-118.md`](../receipts/2026-12-31-g20-prompt-to-clap-post-118.md)
(**PASS**). All commands below are quoted from that receipt's verified runs,
[`tests/test_synth_pipeline.sh`](../tests/test_synth_pipeline.sh), and the
`synth` usage strings in `packaging/omarchy-studio-base/omarchy-studio`.

## 1. Prerequisites

Arch is the supported toolchain (the CI gate runs the same packages):

```sh
sudo pacman -S --needed faust clap rust cmake git python
test -f /usr/include/clap/clap.h                 # CLAP 1.2.11 headers
faust --version | head -1                        # 2.95.5 from extra
command -v omarchy-studio omarchy-studio-ear omarchy-studio-clap-render
```

`omarchy-studio-ear` is the B3.2 dspgate, `omarchy-studio-clap-render` the
offline tone renderer, both shipped by `omarchy-studio-base`. On a dev host
without the package, build `ear/` and point `DSPGATE=` at the binary exactly as
[`tests/test_synth_pipeline.sh`](../tests/test_synth_pipeline.sh) does.

## 2. Prompt to gated `.clap` (exact commands)

```sh
omarchy-studio synth prompt 'lowpass at 2.5 khz with resonance 0.8' warm-lowpass.dsp
omarchy-studio synth run warm-lowpass.dsp render
```

`synth prompt "<text>" <out.dsp>` accepts the blocks `lowpass`, `highpass`,
`peak`, `drive`, plus `mix N%`, and a voice (`saw|square|triangle voice`,
`attack|release Nms`) that makes the prompt a note-driven instrument — 8
polyphonic voices over the `freq`/`gain`/`gate` convention controls, so host
note events sound it (one block per segment; hand-write the `.dsp` for
anything else). `synth run <src> <render-dir>` chains four stages:

1. **compile** — removes stale products and runs the real Track B3 argv,
   `faust2clap --no-install warm-lowpass.dsp`. `--no-install` is mandatory:
   upstream `faust2clap` would otherwise copy the *untested* plugin into
   `~/.clap`; the pipeline relocates `<name>-clap/build/<name>.clap` beside the
   `.dsp` instead.
2. **render** — required stimuli at 48 kHz in 64-frame blocks via
   `omarchy-studio-clap-render`.
3. **gate** — `omarchy-studio synth gate render`: the B3.2 dspgate (zero
   NaN/Inf/subnormal, DC < −60 dBFS, no sweep clicks, CPU < 2 % at 64/48) plus
   the structural validator, writing `render/gate.ok`.
4. **install** — only after a gate PASS, into `~/.clap/`.

Verify the gate verdict and the measured-binary == installed-binary binding
before opening any DAW (this is the evidence `tests/test_synth_pipeline.sh`
asserts too):

```sh
grep -q '"pass":true' render/gate.ok
test "$(sed -n 's/^build_sha256=//p' render/gate.ok)" = \
  "$(sha256sum warm-lowpass.clap | awk '{print $1}')"
test "$(sha256sum warm-lowpass.clap | awk '{print $1}')" = \
  "$(sha256sum "$HOME/.clap/warm-lowpass.clap" | awk '{print $1}')"
cat render/gate.ok
```

A Faust build waives exactly one structural rule —
`clap_validate_waived=plugin-requires-bypass` in `gate.ok` — because the
upstream Faust CLAP architecture exposes no host bypass parameter. NaN/Inf,
DC, click, stress, and CPU failures are never waived; an absent `gate.ok` or a
hash mismatch means stop.

Reload the installed artifact the way a DAW would after a rescan, and confirm
the knob the prompt asked for actually does something (from the PR #120
receipt's verified chain):

```sh
omarchy-studio-clap-render --set lowpass_cutoff=200   "$HOME/.clap/warm-lowpass.clap" low
omarchy-studio-clap-render --set lowpass_cutoff=20000 "$HOME/.clap/warm-lowpass.clap" high
# 997 Hz tone, RMS over 1 s: -31.71 dBFS at 200 Hz, -3.92 dBFS at 20 kHz
```

## 3. One-command machine check

```sh
bash tests/test_synth_pipeline.sh
```

18 checks covering prompt → Faust → `faust2clap` → gate → install → host
reload, plus the negative control (a naive filter without the generated
subnormal floor must FAIL the gate). The suite **skips** without the real
toolchain; a `SKIPPED` result is not evidence. `synth validate warm-lowpass.dsp`
or `synth validate "$HOME/.clap/warm-lowpass.clap"` runs the structural
validator standalone.

## 4. Track B3 scaffold plugin suite

The hand-written C++17 scaffold (`plugins/track-b3/`, CLAP 1.2.11 pinned via
CMake FetchContent) builds `track-b3-prompt.clap` plus unit and integration
test binaries:

```sh
cmake -S plugins/track-b3 -B build/b3 -DCMAKE_BUILD_TYPE=Release
cmake --build build/b3 --parallel && ctest --test-dir build/b3 --output-on-failure

# sanitizer lane (ASan + UBSan, ASLR pinned off)
cmake -S plugins/track-b3 -B build/b3-asan -DCMAKE_BUILD_TYPE=Debug -DTRACK_B3_SANITIZERS=ON
cmake --build build/b3-asan --parallel && ctest --test-dir build/b3-asan --output-on-failure
```

Expected: 3/3 per lane — `param_unit: 934 checks, 0 failed`, host smoke `ok`,
`b3-integration: PASS (1300 checks, 1 params, 64-frame blocks at 48000 Hz)`.

## 5. Adding another audio-effect prompt fixture

Use the committed drive-effect fixture as the template:
[`tests/fixtures/prompts/drive-effect.txt`](../tests/fixtures/prompts/drive-effect.txt).
The positive prompt is plain text, not a parallel JSON manifest: CI treats the
prompt itself as the source of truth and regenerates the `.dsp` on every run,
so generated source cannot drift from the fixture. The
[`reverb-effect.txt`](../tests/fixtures/prompts/reverb-effect.txt) fixture uses
the `reverb` block with a fixed decay/damping preset and an adjustable `mix`.
Its headless probe renders an impulse, checks for a wet tail after 100 ms,
and verifies the dry signal and saved mix state.

For the next grammar-supported effect, copy the drive pattern end to end:

1. **Prompt fixture.** Add `tests/fixtures/prompts/<effect>.txt` with one
   deterministic prompt accepted by `omarchy-studio synth prompt`. If the
   behavioral gate needs negative controls, commit minimal hand-written sibling
   `.dsp` fixtures beside it (as with `drive-effect-broken.dsp` and
   `drive-effect-inverted.dsp`) and make each defect impossible to remove
   accidentally — for example, Faust dead-code-eliminates an unused knob.
2. **Build entries.** In the `prompt-effect` lane of
   [`.github/workflows/track-b3.yml`](../.github/workflows/track-b3.yml), read
   the prompt alongside the drive and reverb prompts, generate
   `build/prompt-fx/<effect>.dsp`, copy generated and control DSP into
   `build/prompt-fx-asan/`, then compile every bundle with
   `omarchy-studio synth compile` in both trees. Keep the
   sanitizer-tree `ldd` assertions so the instrumented plugin build is proven,
   not assumed.
3. **ctest registration.** In
   [`plugins/track-b3/CMakeLists.txt`](../plugins/track-b3/CMakeLists.txt), add
   or generalize the role-based cache variables for the generated and control
   bundles, then register the `track_b3_effect_probe` tests inside
   `if(BUILD_TESTING)` only when those paths are set. Cover the positive
   parameter-following measurement, the state round trip, and negative controls
   whose expected failure stage is specific; use `expect-broken` for controls so
   a missing file, wrong effect or probe
   crash cannot pass vacuously. The default scaffold configure must still
   register only its original three tests.
4. **Evidence.** Run the Release and ASan + UBSan probe configures and
   `ctest --output-on-failure -V -R 'prompt_effect|broken_effect|inverted_effect|reverb_effect'`
   (or the new effect-specific test names) locally where the real Faust
   toolchain is available, then rely on the `prompt-effect` workflow for the
   plain and sanitizer CI verdicts. Update this runbook and the plugin README
   when the fixture matrix changes.
5. **Real-host load.** The ctest probe is the scaffold's own minimal host; a
   fixture that is also meant to run in a DAW needs the offline host render
   extended to it (the drive fixture's pattern: `tests/test_clap_host_matrix.sh`
   renders the fixture's prompt build wet, dry, missing and broken under Xvfb
   and `tools/clap_drive_check.py` scores the verdict — see    the [drive-effect host receipt](../receipts/2026-12-31-clap-host-drive-effect.md)
   and the [host-compatibility matrix](pro-audio/clap-host-compatibility.md)).
   The reverb fixture follows the same offline render with an impulse input:
   `tests/test_clap_host_matrix.sh` renders the impulse wet and with the FX chain
   bypassed, and `tools/clap_reverb_check.py` accepts only a finite, decaying tail
   while rejecting the bypassed control — see the
   [reverb-effect host receipt](../receipts/2026-12-31-reverb-prompt-reaper-impulse.md).

## 6. The CI gate that validates the artifact

**Path: [`.github/workflows/synth-pipeline.yml`](../.github/workflows/synth-pipeline.yml)**
(`Prompt-to-CLAP pipeline`). It runs on `main` pushes and PRs that touch the
pipeline sources — `synth/**`, `ear/**`, `tests/**`, `tools/ci-synth-suites.sh`,
`tools/clap_tone.py`, `tools/clap-host-load/**`, the pipeline docs and the
receipts it cites — and on demand (`gh workflow run
synth-pipeline.yml --ref main`, added by #120). Two jobs, each in an Arch
`base-devel` container with Faust 2.95.5 from `extra`:

- **`pipeline`** — installs `faust clap rust cmake git python`, pins
  clap-helpers `a380c97`, then runs `bash tests/test_synth_pipeline.sh` on the
  real toolchain (a `SKIPPED` line fails the job), the shell suites under
  `tools/ci-synth-suites.sh` as non-root `builder`, and `cargo test --release`
  in `ear/` (the B3.2 verdict's unit/integration tests). Uploads the
  `synth-pipeline-log` artifact (`pipeline.log`).
- **`clap-host-matrix`** — runs `tests/test_clap_host_matrix.py`,
  `tests/test_clap_host_load.py`, then `REQUIRE_REAPER=1 bash
  tests/test_clap_host_matrix.sh`: prompt-to-CLAP through REAPER as a real
  offline host render, with the Bitwig headless-CLI block and the Ardour
  no-native-CLAP fact probed and recorded, never faked. Uploads
  `build/clap-host-results.json` as the `clap-host-matrix` artifact.

The scaffold plugin has its own gate,
[`.github/workflows/track-b3.yml`](../.github/workflows/track-b3.yml):
`build-and-host-test` and `plugin-test-suite`, the latter building and
`ctest`-ing both the Release and the ASan + UBSan lanes of section 4 on every
`plugins/track-b3/**` change.

## 7. Passing test evidence — PR #120 (merged 2026-12-31)

Receipt of record: [`receipts/2026-12-31-g20-prompt-to-clap-post-118.md`](../receipts/2026-12-31-g20-prompt-to-clap-post-118.md)
— "Status: PASS". Raw CI on PR #120 ([`joshuaswarren/omarchy-studio#120`](https://github.com/joshuaswarren/omarchy-studio/pull/120)):

- **Prompt-to-CLAP pipeline** run
  [52961927686](https://github.com/joshuaswarren/omarchy-studio/actions/runs/52961927686)
  (head `9be5e80`): jobs `pipeline` and `clap-host-matrix` both SUCCESS.
  The receipt details the earlier head run
  [52960646780](https://github.com/joshuaswarren/omarchy-studio/actions/runs/52960646780)
  (`f7d5e13`), x86_64, Faust 2.95.5, GCC 16.2.1, both jobs succeeded:
  `tests/test_synth_pipeline.sh` **18 passed, 0 failed**; `test_studio_cli`
  323/0; `test_clap_render` 115/0; `test_clap_safety` 17/0; `test_asan_sweep`
  62/0; `test_clap_render_profile` 103/0; `test_drum1983` 9/0; `ear`
  `cargo test --release` 211/0 (1 ignored); host-matrix contract 13 OK +
  17 OK; and the REAPER offline host render with `REQUIRE_REAPER=1` cut the
  input tone by **27.88 dB** (−15.05 → −42.93 dB) — a real load+process pass.
- **Track B3 CLAP scaffold** run
  [52955590907](https://github.com/joshuaswarren/omarchy-studio/actions/runs/52955590907)
  (push to `main` at `2d55ae3`, the #118 merge): `build-and-host-test` 3/3,
  `plugin-test-suite` Release 3/3, `plugin-test-suite` ASan + UBSan 3/3
  (numbers reproduced locally; see the receipt).

These runs are the build-and-test half of gate B3. The live-host half
(B3.1 hot-load in Bitwig 6.0.11, REAPER 7.86, Ardour 9.11 via the VST3 shim,
with latency numbers) is
[`receipts/2026-12-31-clap-host-load.md`](../receipts/2026-12-31-clap-host-load.md),
and the per-host GUI recipe is
[section 3–6 of the pipeline runbook](prompt-to-clap-pipeline.md#3-common-live-verification-setup).

## 8. After your own run

Commit a dated receipt under `receipts/` with the raw command output, then —
only then — update [`docs/pro-audio/clap-host-compatibility.md`](pro-audio/clap-host-compatibility.md).
The full receipt checklist is [section 7 of the pipeline runbook](prompt-to-clap-pipeline.md#7-what-to-commit-after-a-successful-run).

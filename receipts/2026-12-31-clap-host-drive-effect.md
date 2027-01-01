# Receipt — headless REAPER host-load of the drive-effect prompt fixture (goal G20, 2026-12-31)

**Status: PASS.** The newest audio-effect prompt fixture
([`tests/fixtures/prompts/drive-effect.txt`](../tests/fixtures/prompts/drive-effect.txt),
`warm tape drive 65%`) is now loaded in a real Linux DAW without a display: REAPER
`-renderproject` under Xvfb renders a known input through the gated prompt-built CLAP,
and [`tools/clap_drive_check.py`](../tools/clap_drive_check.py) accepts only a render
that is finite, non-silent, not clipped, DC-clean and measurably different from the dry
render. A missing plugin and a deliberately broken plugin are negative controls that
must be rejected; a host without the probe reports `skipped`, never pass.

This extends the REAPER row of the [host-compatibility matrix](../docs/pro-audio/clap-host-compatibility.md)
(harness: `tests/test_clap_host_matrix.sh`) from the lowpass prompt plugin to the
drive fixture. The fixture's ctest lane (plain + sanitizer, PR #132) stays as is; that
probe is the Track B3 scaffold's own minimal host, not a DAW — this receipt closes the
"real host" half for the drive fixture.

## Environment

| | |
| :--- | :--- |
| Host | Debian 12 x86_64 container, AMD EPYC 7443P, no sound card, no RT priority |
| REAPER | `v7.86` (Arch `reaper 7.86-1` package, unpacked; run through `xvfb-run -a`) |
| Toolchain | Faust 2.95.5 (Arch `faust`, run from its own loader — the [pipeline receipt](2026-12-29-prompt-to-clap-pipeline.md) pattern), `faust2clap`, CLAP 1.2.11 headers, clap-helpers `a380c97` |
| Plugin | `omarchy-studio synth prompt "$(cat tests/fixtures/prompts/drive-effect.txt)"` → `drive-effect.dsp` → `synth compile` → `drive-effect.clap` (`org.faust.drive-effect`) |
| Broken control | `tests/fixtures/prompts/drive-effect-broken.dsp` → `drive-effect-broken.clap` (+0.05 DC bias, committed, "Do not fix") |

## Command

```sh
export PATH="$lab/bin:$PATH"          # faust (Arch loader wrapper) + faust2clap
export FAUST_LIB=/…/faust/usr/share/faust CLAP_SDK_DIR="$lab/sdk"
export CLAP_INCLUDE="$lab/sdk/clap-sdk/include"
export REAPER=/…/reaper/usr/lib/REAPER/reaper
REQUIRE_REAPER=1 bash tests/test_clap_host_matrix.sh
```

Full run output (REAPER row unchanged, drive row added):

```text
reaper compare: {"passed": true, "peak_delta_db": -17.509500292978473, "reference": {"channels": 2, "frames": 48000, "frequency": 996.9999978500773, "path": "/tmp/clap-host-matrix.z2zw0T/in.wav", "peak": 0.25, "peak_db": -12.041199826559248, "rate": 48000, "rms": 0.17677133709184 …, "rms_delta_db": -27.883784966483864}
drive-effect compare: {"checks": {"dc_offset": true, "differs_from_dry": true, "finite": true, "frames_match": true, "non_silent": true, "not_clipped": true, "same_material": true}, "dry": {"channels": 2, "dc": 0.0, "dc_db": -Infinity, "format": "int24", "frames": 48000, "nonfinite": 0, "path": "/tmp/clap-host-matrix.z2zw0T/drive-dry/tone.wav", "peak": 0.699981689453125, "peak_db": -3.0982664075284743, "rate": 48000, "rms_db": -6.108604218774495}, "passed": true, "rms_delta_db": 2.1027776002036322, "violations": [], "wet": {"channels": 2, "dc": 3.8345654805501306e-09, "dc_db": -168.32567683294877, "format": "int24", "frames": 48000, "nonfinite": 0, "path": "/tmp/clap-host-matrix.z2zw0T/drive-wet/tone.wav", "peak": 0.6666666269302368, "peak_db": -3.5218256988330063, "rate": 48000, "rms_db": -4.005826618570863}}
drive-effect controls: missing-plugin rejected, broken fixture rejected
test_clap_host_matrix: wrote /tmp/g20lab/results-evidence.json
```

Exit code 0 with `REQUIRE_REAPER=1` (CI strictness): both required rows `pass`.

## What the four renders showed

Input: 48 kHz stereo, 1 s, 997 Hz sine at 0.7 (−3.10 dBFS peak, −6.11 dB RMS), rendered
by `reaper -renderproject` under `xvfb-run` (no display; plugin resolved through the
CLAP scan cache, `CLAP_PATH` pointed at the build dir, 24-bit PCM):

| Render | Peak | RMS | What it proves |
| :--- | --- | --- | --- |
| wet (`drive-effect` in the FX chain) | 0.6667 (−3.52 dBFS) | −4.01 dBFS | the drive processed: +2.10 dB RMS over dry, soft-clip ceiling at 2/3, 0 non-finite samples, DC −168 dBFS |
| dry (no plugin) | 0.7000 | −6.11 dBFS | the reference the wet render must differ from |
| missing (wet project, empty `CLAP_PATH`, cache-less config dir) | 0.7000 | −6.11 dBFS | exactly what REAPER renders when the plugin cannot load — bit-identical to dry |
| broken (`drive-effect-broken`) | 0.7167 | −3.98 dBFS | the deliberately broken sibling renders fine; only the measurement catches it |

`tools/clap_drive_check.py` verdict on wet vs dry: `passed: true`, delta +2.103 dB,
DC offset 3.8e-09 (−168.3 dBFS), every check true. Both negative controls ran with
`--expect-broken` and were **rejected**:

```text
missing:  expect_broken=rejected  violations: ["wet render matches the dry control within 0.3 dB (delta 0.000 dB) — that is what a missing plugin renders"]
broken:   expect_broken=rejected  violations: ["DC offset 0.0500 (-26.0 dBFS) above 0.01"]
```

Results row (`drive_effect` in the host-matrix JSON):

```json
"drive_effect": {"name":"drive-effect fixture","status":"pass","probe":"offline-render","rms_delta_db":2.1,"dc_offset_db":-168.33,"missing_plugin_control":"rejected","broken_control":"rejected","exit":0}
```

## Skip and failure reporting (the contract)

- **Skipped, not passed.** Without REAPER/xvfb/faust the row is written as
  `"status":"skipped"` with the reason, a `SKIPPED` line goes to stdout, and nothing is
  claimed:

  ```text
  test_clap_host_matrix: drive-effect host probe SKIPPED (REAPER binary, plugin or xvfb-run missing)
  ```

- **Skip fails CI.** With `REQUIRE_REAPER=1` the same run exits 1:

  ```text
  test_clap_host_matrix: required offline render did not pass: reaper={'status': 'skipped', …}; drive_effect={'status': 'skipped', …}
  ```

- **Missing or broken plugin fails.** The two controls above are part of every run: a
  scorer that accepted a dry render (missing plugin) or the DC-biased render would flip
  `missing_plugin_control`/`broken_control` to `accepted` and fail the suite, as would
  a wet render equal to dry within 0.3 dB, silent, clipped, DC-shifted or non-finite.

## Deterministic coverage without a DAW

`python3 tests/test_clap_host_matrix.py` (23 tests) pins the scorer and the fixture to
the grammar: the prompt fixture regenerates through the real `synth prompt` grammar
(`drive = hslider("drive", 65, …)`, `ef.cubicnl(drive / 200, 0)`, full wet), the broken
siblings stay broken (the DC chain ends in `+(0.05)`, the inverted sibling maps
`(100 - drive)`), and the scorer is
exercised with synthetic WAVs — real drive pass, missing-plugin rejection, silence,
NaN/Inf, DC bias, truncation, and `--expect-broken` refusing vacuous passes (wrong
path, corrupt WAV).

## Scope notes

- This is a load-and-process proof at one knob setting (the fixture's default
  drive 65, mix 100%). Parameter-following assertions (drive 0 vs 100, state save) are
  the ctest lane's job; the offline host render cannot drive the knob without REAPER's
  opaque CLAP chunk format.
- The Bitwig and Ardour rows are unchanged and still `blocked`/`unsupported` per
  [`receipts/2026-12-30-clap-host-matrix.md`](2026-12-30-clap-host-matrix.md) and
  [`receipts/2026-12-31-clap-host-load.md`](2026-12-31-clap-host-load.md); the drive
  fixture has no claim there.

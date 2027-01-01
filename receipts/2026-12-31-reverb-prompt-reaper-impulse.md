# Receipt — reverb prompt fixture: impulse response in headless REAPER (goal G20, 2026-12-31)

**Status: PASS.** The Track B3 reverb prompt fixture
([`tests/fixtures/prompts/reverb-effect.txt`](../tests/fixtures/prompts/reverb-effect.txt),
`cathedral reverb, mix 35%`) is built through the real prompt-to-CLAP toolchain
(`omarchy-studio synth prompt` → `faust2clap`) and rendered in headless REAPER
`-renderproject` under Xvfb: one synthetic impulse (a one-sample click) goes through the
generated CLAP, and [`tools/clap_reverb_check.py`](../tools/clap_reverb_check.py) accepts
the render only when it is finite and carries a measurable, decaying tail after the
impulse. The same check **rejects a bypassed render** of the same project as its
negative control (`--expect-broken`), and the harness row fails if the control is not
rejected.

This extends the REAPER row of the [host-compatibility matrix](../docs/pro-audio/clap-host-compatibility.md)
(harness: `tests/test_clap_host_matrix.sh`, probe `reverb_effect`) — the reverb
counterpart of the [drive-effect host receipt](2026-12-31-clap-host-drive-effect.md).
The fixture's ctest lane (`effect_probe … reverb`, PR #139) probes the impulse tail
inside the Track B3 scaffold's own minimal host; this receipt is the real-DAW half.

## Environment

- Host: `worker-j7`, Linux 7.0.14-37-pve x86_64, Debian 12 (bookworm) container, 2
  threads, no `/dev/snd`.
- Faust **2.95.5** (`faust-2.95.5.tar.gz` release tarball built from source with the
  C and C++ backends; no LLVM backend) and its `tools/faust2appls/faust2clap`.
- CLAP SDK `e0657772aac32bb40ab383d9bc2e342ee77aab6a` (1.2.11) and clap-helpers
  `a380c978f429103e08afc1d17e9efbf3e3c96ee2`, via `CLAP_SDK_DIR` split layout.
- REAPER `7.86/linux-x86_64` tarball, headless `libSwell.so` (NOGDK), WDL
  `7e63ee35806a28d44cf02e7236a5c20ab34a5b2e`, built by
  `benchmarks/rtl/reaper/headless-setup.sh`; `audiodev=dummy` — the offline render
  needs no audio device.
- `cc` (Debian 12.2.0), cmake 3.25.1, rustc 1.101.0; pipeline helpers built from this
  tree: `omarchy-studio-clap-render`, `omarchy-studio-clap-validate`,
  `omarchy-studio-ear` (dspgate), `omarchy-studio` CLI.
- Run time: 2027-01-01T01:5xZ (2026-12-31 evening local).

## Command

Toolchain prefix `/tmp/g20-reverb` (`G20`, neutral path), sandboxed `HOME`.

```sh
export PATH="$G20/bin:$G20/faust-install/bin:$PATH"
export FAUST2CLAP=$G20/faust-2.95.5/tools/faust2appls/faust2clap
export CLAP_SDK_DIR=$G20/sdk CLAP_INCLUDE=$G20/sdk/clap-sdk/include
export CLAP_VALIDATE=$G20/bin/omarchy-studio-clap-validate
export SYNTH_RENDER=$G20/bin/omarchy-studio-clap-render
export DSPGATE=$G20/ear/omarchy-studio-ear
export REAPER=$G20/hl/reaper_linux_x86_64/REAPER/reaper
export HOME=$G20/home

# 1. fixture prompt -> Faust -> native .clap (same argv as the CI prompt-effect lane)
bash packaging/omarchy-studio-base/omarchy-studio synth prompt \
  "$(cat tests/fixtures/prompts/reverb-effect.txt)" $G20/lab/reverb-effect.dsp
#   omarchy-studio: wrote …/reverb-effect.dsp (1 block(s))
bash packaging/omarchy-studio-base/omarchy-studio synth compile $G20/lab/reverb-effect.dsp
#   faust2clap: built …/reverb-effect-clap/build/reverb-effect.clap
#   -> $G20/lab/reverb-effect.clap  (org.faust.reverb-effect,
#      sha256 b8a51320bada7e3048c91e235e7df82cca2f170bac48a2df56909ad62e760f74)

# 2. the headless-REAPER impulse check — one command (writes build/clap-host-results.json)
REQUIRE_REAPER=1 HOST_MATRIX_OUT=$G20/matrix-results.json bash tests/test_clap_host_matrix.sh
```

Exit code 0 with `REQUIRE_REAPER=1` (CI strictness): both required rows `pass`.
Relevant output:

```text
reaper compare:  … "rms_delta_db": -27.883784966483864   (the lowpass row, unchanged)
drive-effect compare: … "passed": true
drive-effect controls: missing-plugin rejected, broken fixture rejected
reverb-effect compare: {"checks": {"decay": "pass", "finite": "pass", "peak": "pass",
  "shape": "pass", "silence": "pass", "tail": "pass"}, "input": {"channels": 2,
  "frames": 48000, "rate": 48000}, "onset_frame": 0, "passed": true,
  "tail": {"early_db": -68.55859744423782, … "late_db": -84.6136499815025}, …}
reverb-effect control: bypassed rejected
test_clap_host_matrix: wrote …/matrix-results.json
```

The generated Faust source (`reverb-effect.dsp`) is the faucet's reverb prompt
grammar, unchanged from the CI lanes: `mix = hslider("mix", 0.35, 0, 1, 0.01)` and
`chain = _ : *(0.1) : re.mono_freeverb(0.84, 0.5, 0.25, 0)` wrapped in the usual
dry/wet + subnormal guard.

The same steps run by hand, one REAPER offline render at a time (`xvfb-run -a` +
`reaper -newinst -nosplash -ignoreerrors -cfgfile cfg/reaper.ini -renderproject FILE`,
`CLAP_PATH` pointed at the build, plugin resolved through the CLAP scan cache seeded
with id `org.faust.reverb-effect`):

```sh
python3 tools/clap_reverb_check.py write $G20/probe/imp.wav    # 1-sample click, 0.5, 48 kHz, 1 s
# wet.rpp:      FXCHAIN with <CLAP "CLAP: reverb-effect (omarchy-studio synth prompt)" org.faust.reverb-effect "">
# bypassed.rpp: the same FXCHAIN with the BYPASS 1 0 0 line REAPER itself saves for a bypassed FX
# dry.rpp:      no FXCHAIN
python3 tools/clap_reverb_check.py check $G20/probe/imp.wav $G20/probe/wet/out.wav
#   -> "passed": true, checks all "pass", tail -68.56 -> -84.61 dBFS
python3 tools/clap_reverb_check.py check $G20/probe/imp.wav $G20/probe/bypassed/out.wav
#   -> "passed": false, tail "fail", decay "fail"  (exit 1)
python3 tools/clap_reverb_check.py check --expect-broken $G20/probe/imp.wav $G20/probe/bypassed/out.wav
#   -> "expect_broken": "rejected"  (exit 0 — the negative control is rejected)
```

## What the renders showed

Input: stereo 48 kHz, 1 s, one frame of amplitude 0.5 at sample 0 and silence after
(16-bit PCM). Output: 24-bit PCM stereo 48 kHz, 48000 frames, rendered by REAPER
`-renderproject` under `xvfb-run` (no display, dummy audio device).

| Render | Peak | RMS | Tail 100–350 ms | Tail 350–600 ms | Verdict |
| :--- | ---: | ---: | ---: | ---: | :--- |
| **wet** (`reverb-effect` in the FX chain, mix 0.35) | 0.3250 (−9.76 dBFS) | −56.39 dBFS | **−68.56 dBFS** | **−84.61 dBFS** | **pass** (finite, tail present, 16.05 dB decay) |
| **bypassed** (same FXCHAIN, `BYPASS 1 0 0`) | 0.5000 | −52.83 dBFS | −240 dBFS (floor) | −240 dBFS (floor) | **rejected** (no tail; bit-identical to dry) |
| dry (no FXCHAIN, reference) | 0.5000 | −52.83 dBFS | −240 dBFS | −240 dBFS | rejected |

The bypassed render is **bit-identical to the no-FX dry render** (the two nonzero
samples are the click frame) — REAPER's `BYPASS 1 0 0` fxchain line really bypasses the
plugin, so the control tests exactly what it claims.

Wet render envelope, peak and RMS per 100 ms after the impulse (dBFS):

| Window (ms) | 0–100 | 100–200 | 200–300 | 300–400 | 400–500 | 500–600 | 600–700 | 700–800 | 800–900 | 900–1000 |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| peak | −9.76 | −46.78 | −59.07 | −65.52 | −68.74 | −73.44 | −81.50 | −85.91 | −89.78 | −94.67 |
| RMS | −46.46 | −65.35 | −73.11 | −79.13 | −84.50 | −89.88 | −94.73 | −99.72 | −104.49 | −109.16 |

A monotone decay across the whole second with no non-finite sample, peak 0.325 below
the 0.999 clip bound, DC 2.5e-05. That is the measurable decaying reverb tail.

Check verdicts (from the JSON):

```text
wet:      passed=true  checks={decay:pass, finite:pass, peak:pass, shape:pass, silence:pass, tail:pass}
          tail={early_db:-68.56 (frames 4800–16800), late_db:-84.61 (frames 16800–28800)}
bypassed: passed=false violations=["tail: RMS -240.00 dBFS over frames 4800-16800 is below -90.0 — no measurable tail (bypassed/dry render?)",
                                   "decay: late tail -240.00 dBFS is not below the early tail -240.00 dBFS by 3.0 dB"]
```

Results row (`reverb_effect` in the host-matrix JSON):

```json
"reverb_effect": {"name":"reverb-effect fixture","status":"pass","probe":"offline-render","tail_early_db":-68.56,"tail_late_db":-84.61,"bypassed_control":"rejected","exit":0}
```

## Thresholds and why the check cannot pass vacuously

`tools/clap_reverb_check.py` scores the wet render against the impulse input:

- **finite / peak / silence** — every sample finite, peak ≤ 0.999, total RMS above −80 dBFS.
- **tail** — RMS over the 250 ms band from onset+100 ms must stay above **−90 dBFS**.
  A one-sample click carries little energy, so the fixture's real tail sits at −68.6 dBFS
  there; a bypassed/dry render sits at the 24-bit floor (−144 dBFS, reported −240) — the
  threshold is far from both.
- **decay** — the band from 350 ms must be at least **3 dB** below the first band; the
  measured drop is 16.05 dB. A flat or growing tail fails.
- **shape / frames** — rate, channels and length must match the impulse.

`--expect-broken` exits 0 only when the file parses, is measurable and violates at least
one check, so a wrong path or corrupt render fails instead of passing vacuously. The
harness row is `pass` only when the wet render passes **and** the bypassed control is
rejected; otherwise the row is `fail` or `skipped`, never pass.

## Two honest negatives on the same build (not waived here)

The pre-install **B3.2 `dspgate`** on the reverb build's stimuli **fails**, and the
structural validator flags a single-knob rule. Neither is waived in this receipt and
neither is required by the host render; the reverb fixture is built with
`synth compile` (as the CI fixtures lanes do), not `synth run`/install:

```text
dspgate failures:
  - "sweep: slope-break click -7.7 dB > -18"   (the reverb rings on after the sweep stops)
  - "dc: -57.57 dBFS > -60"                     (marginal freeverb DC bleed)
  nan_inf_subnormal: all 0, stress_peak 1.78 (< 4), cpu_mean_pct 1.38
clap-validate rules:
  plugin-requires-bypass: fail   (the known faust2clap structural waiver)
  fender-studio-pro-generic-editor-single-knob: fail  (the prompt grammar's reverb
                                      preset exposes exactly one knob: mix)
```

Both failures are intrinsic to a one-knob ringing reverb and are left as recorded;
the CI `prompt-effect` lane likewise stops at `effect_probe`'s impulse-tail contract
(`wet tail peak after 100 ms > 1e-5`, dry transparent) for this fixture.

## Deterministic coverage without a DAW

`python3 tests/test_clap_host_matrix.py` — **31 tests, OK**, including the new
`ReverbCheckTool` cases (real decaying render passes; a bypassed/dry click and a flat
non-decaying tail are rejected; NaN/Inf, silence, missing/corrupt paths are rejected;
`write` emits exactly one click frame) and the harness wiring test (`clap_fxchain_bypassed`,
`BYPASS 1 0 0`, `--expect-broken`, `reverb_effect` covered by `REQUIRE_REAPER=1`).
`python3 tests/test_clap_host_load.py` — 17 tests, OK.

## Scope notes

- One knob setting: the fixture's default `mix 0.35`. Parameter-following (mix 0 vs 1)
  and state round-trip are the ctest lane's job (`effect_probe … reverb`), not this
  offline host render.
- There is no audio device: this is the offline `-renderproject` path, not a live
  JACK/PipeWire insertion (that is the [2026-12-29 REAPER live-insertion receipt](2026-12-29-prompt-clap-reaper.md)).
- The Bitwig and Ardour rows are unchanged (`skipped` / `unsupported`); the reverb
  fixture makes no claim there.

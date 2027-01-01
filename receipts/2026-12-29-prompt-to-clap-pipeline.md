# Receipt — prompt-to-CLAP pipeline on the real Faust toolchain (gate B3, goal G20)

`receipts/2026-12-09-synth-dspgate.md` and `receipts/2026-12-16-clap-render.md`
left one line open for B3.1: "real faust2clap/cmaj argv and DAW hot-load on a
toolchain host". PR #93 closes the toolchain half: a text prompt becomes a
Faust source, faust2clap builds the `.clap`, the B3.2 gate passes it, and the
installed binary is loaded again by the CLAP host — on Faust 2.95.5 here and
in CI. The DAW half (REAPER/Ardour rescanning `~/.clap`) is still a hardware
step; gate B3.1 stays unchecked.

## What landed

- `omarchy-studio synth prompt "<text>" <out.dsp>`: a deterministic grammar
  (blocks `lowpass|highpass|peak|drive`, `warm X` = a drive ahead of X, numbers
  in hz/khz/%/db, `resonance|q`, `at|freq`, `boost`, `cut`, global `mix|wet`,
  bare `wet`/`dry`) that emits Faust with one `hslider` per knob and an output
  floor `select2(abs(x) < 1e-15, x, 0)`. Each block kind appears at most once,
  so knob names stay unique for the host.
- `synth compile *.dsp` against the real `faust2clap`: `--no-install`, stale
  products removed first, the build relocated from `<name>-clap/build/` to
  `<name>.clap`, exit status checked.
- `synth render` records `build.toolchain`; `synth gate` waives only
  `plugin-requires-bypass` for `faust` builds and records
  `clap_validate_waived=plugin-requires-bypass` in `gate.ok`.
- `tests/test_synth_pipeline.sh` (real toolchain) and
  `.github/workflows/synth-pipeline.yml` (Arch container).

## What the real toolchain showed (none of this was visible to the fakes)

1. `faust2clap foo.dsp` **installs into `~/.clap` by itself** unless given
   `--no-install`. The old `synth compile` did not pass it, so a Faust plugin
   reached the user's plugin dir before the safety gate had rendered it.
2. It builds into `foo-clap/build/foo.clap`, not `foo.clap` where `synth
   render` looked, and its `.clap` is a 2.3 MB CMake MODULE build (generated
   DSP + `clap-plugin-impl.cpp` + clap-helpers).
3. A plain Faust IIR fails B3.2 on denormals: `fi.lowpass(2, cutoff)` leaves
   **342 subnormal samples** in the impulse render and 328 in the choke render.
   Faust's own `-ftz 1` only flushes the recursive states and still leaves 14
   (the output is a sum of products that can land in the subnormal range);
   the generated output floor is what passes. NaN/Inf are deliberately not
   masked: a broken plugin still fails the gate.
4. `faust2clap` reports each knob under its MapUI path segment with spaces
   folded to underscores (`lowpass_cutoff`), so the generator uses the
   identifier as the hslider label — what the DAW shows is what `synth render
   --set` takes.
5. The Faust CLAP architecture exposes **no `CLAP_PARAM_IS_BYPASS` parameter**
   (`grep -i bypass architecture/clap/*` is empty; a `checkbox("bypass")` is
   a plain stepped param), so `omarchy-studio-clap-validate`'s wrac rule
   `plugin-requires-bypass` cannot be met by any faust2clap build. Decision:
   waived for `faust` builds only, recorded in `gate.ok`, printed as a warning;
   `bypass-param-shape`, the Fender single-knob rule and every rule on `.c`
   builds still fail closed. The generator always emits at least two knobs
   (a block's plus `mix`), which is what the Fender rule needs.
6. `faust2clap` needs, beside `faust` and `cmake`, the CLAP SDK **and**
   clap-helpers on one include root or in the split layout
   `<dir>/clap-sdk/include` + `<dir>/clap-helpers/include`, found through
   `CLAP_SDK_DIR`. Arch's `clap` package ships only the SDK; CI pins
   `free-audio/clap-helpers` at `a380c978f429103e08afc1d17e9efbf3e3c96ee2`.
7. Ubuntu's `faust` 2.70.3 package has no `faust2clap` and no
   `share/faust/clap` architecture; Arch `extra/faust` 2.95.5 has both. The CI
   job therefore runs in `ghcr.io/archlinux/archlinux:base-devel`.

## Verified — x86_64, Debian 12 host, Faust 2.95.5 (Arch `extra/faust` run from a

private sysroot), clap 1.2.11 headers (Arch `clap`), clap-helpers `a380c97`,
cmake 3.25.1, cc 12.2.0, `omarchy-studio-ear` built from this tree

```
$ CLAP_SDK_DIR=<sdk2> CLAP_INCLUDE=<clap-include> PATH=<faust 2.95.5 bin>:$PATH bash tests/test_synth_pipeline.sh
test_synth_pipeline: faust: FAUST Version 2.95.5 | x86_64 | CC=cc (Debian 12.2.0-14+deb12u1) 12.2.0
test_synth_pipeline: 997 Hz tone through the installed plugin: cutoff 200 Hz -> -31.71 dBFS RMS, cutoff 20 kHz -> -3.92 dBFS RMS
test_synth_pipeline: 18 passed, 0 failed
test_synth_pipeline: PASS
```

The chain, step by step (prompt `lowpass at 2.5 khz with resonance 0.8`):

```
$ omarchy-studio synth prompt 'lowpass at 2.5 khz with resonance 0.8' warm-lowpass.dsp
omarchy-studio: wrote warm-lowpass.dsp (1 block(s)) — next: omarchy-studio synth run warm-lowpass.dsp <render-dir>
$ omarchy-studio synth run warm-lowpass.dsp render      # faust2clap -> clap-render -> ear dspgate -> install
faust2clap: built .../warm-lowpass-clap/build/warm-lowpass.clap
omarchy-studio: structural warning — plugin-requires-bypass waived for a faust2clap build (its CLAP architecture exposes no host bypass parameter)
omarchy-studio: installed .../clap/warm-lowpass.clap — rescan plugins in the DAW (or via omarchy-audio-mcp)
```

`render/gate.ok` (dspgate verdict, then the structural record):

```
dspgate: {"nan_inf_subnormal":{"impulse":0,"silence":0,"noise":0,"stress6db":0,"sweep":0,"tone":0,"choke":0},
 "dc_dbfs":-93.62,"sweep_max_step":0.07,"sweep_d2_dbfs":-40.45,"tone_d2_dbfs":-35.22,
 "tone_off_harmonic_db":-73.41,"choke_env_step_dbfs":-26.3,"stress_peak":1.46,
 "cpu_mean_pct":0.2,"cpu_max_pct":12.42,
 "render_hash":"c773d964dad689777cd0030fd6e778f5e673f419161c9e30f63b7c1db864ef7b","pass":true}
build_sha256=b0c30820904c05e8efb3e62c805a1fc8ead41096a0c03a04c49f8a3ae50c8d0e
clap_validate: {"plugin":"org.faust.warm-lowpass","params":3,"rules":{"plugin-requires-bypass":"fail",
 "bypass-param-shape":"pass","fender-studio-pro-generic-editor-single-knob":"pass",
 "luna-vst3-param-id-must-match-index":"skipped"},"failures":["plugin-requires-bypass: no host bypass parameter is exposed"],"pass":false}
clap_validate_waived=plugin-requires-bypass
$ sha256sum clap/warm-lowpass.clap
b0c30820904c05e8efb3e62c805a1fc8ead41096a0c03a04c49f8a3ae50c8d0e  clap/warm-lowpass.clap
```

The installed `.clap` reloaded by the host from the CLAP dir, as a DAW does
after a rescan (`--set` drives the knob the prompt asked for):

```
$ omarchy-studio-clap-render --set lowpass_cutoff=200   clap/warm-lowpass.clap low
$ omarchy-studio-clap-render --set lowpass_cutoff=20000 clap/warm-lowpass.clap high
997 Hz tone (0.9 peak), RMS over 1 s:  -31.71 dBFS at 200 Hz,  -3.92 dBFS at 20 kHz  (27.8 dB of travel)
```

Negative control — the same filter without the generated floor fails the gate,
so the PASS above is not vacuous:

```
$ omarchy-studio synth compile naive.dsp && omarchy-studio synth render naive.dsp nrender && omarchy-studio synth gate nrender
naive dspgate: {"nan_inf_subnormal":{"impulse":342,"silence":0,"noise":0,"stress6db":0,"sweep":0,"tone":0,"choke":328},"cpu_mean_pct":0.13,
 "pass":false,"failures":["impulse: 342 NaN/Inf/subnormal samples","choke: 328 NaN/Inf/subnormal samples"]}
naive synth gate rc: 1
```

Suites on the same host, CLAP headers and cargo present so nothing skips:
`tests/test_studio_cli.sh` **321/321** (was 259; the fake faust2clap now mirrors
the real layout and fails the test if `--no-install` is ever dropped),
`tests/test_clap_render.sh` 115/115, `tests/test_asan_sweep.sh` 62/62,
`tests/test_clap_render_profile.sh` 103/103, `tests/test_drum1983.sh` 9/9,
`tests/test_clap_safety.sh` 17/17, `python3 tests/test_pkgbuild.py` 23/23,
`cargo test --release` in `ear/` 211 passed, 0 failed. `actionlint` clean on the
new workflow.

## Verified — CI, `ghcr.io/archlinux/archlinux:base-devel`, x86_64, GCC 16.2.1, Faust 2.95.5 from `extra`

[Run 52507490459](https://github.com/joshuaswarren/omarchy-studio/actions/runs/52507490459)
on PR #93 (commit `69c3e16`), job `pipeline`:

```
FAUST Version 2.95.5
test_synth_pipeline: faust: FAUST Version 2.95.5 | x86_64 | CC=cc (GCC) 16.2.1 20260810
test_synth_pipeline: 997 Hz tone through the installed plugin: cutoff 200 Hz -> -31.71 dBFS RMS, cutoff 20 kHz -> -3.92 dBFS RMS
test_synth_pipeline: 18 passed, 0 failed
test_synth_pipeline: PASS
test_studio_cli: 321 passed, 0 failed
test_clap_render: 115 passed, 0 failed
test_clap_safety: 17 passed, 0 failed
test_asan_sweep: 62 passed, 0 failed
test_drum1983: 9 passed, 0 failed
test result: ok. ... (18 binaries, 211 passed, 0 failed, 1 ignored)
```

Two things CI needed that a developer host does not, both learned from failed
runs: the shell suites run as a non-root `builder` user, because the CLI suite
checks that unreadable files block writes and root cannot observe that; and the
container runs with `seccomp=unconfined`, because the ASan suites pin ASLR off
with `setarch -R` and Docker's default seccomp profile refuses
`personality(ADDR_NO_RANDOMIZE)`. The suites now probe `setarch -R true` instead
of trusting the binary. A `SKIPPED` line fails the job.

## Not verified here

- DAW hot-load: no REAPER/Ardour on this host or the runner. `synth install`
  lands the gated `.clap` in `~/.clap` and says to rescan; the rescan itself and
  the plugin running in a live graph are the open half of gate B3.1. Upstream
  Faust also ships a dynamic (`dynamic-faust.cpp`) CLAP that reloads a `.dsp`
  at runtime through a control file — the natural way to do a true hot reload —
  but nothing here has run it.
- `aarch64`: Arch ships `faust` for both arches; nothing in this PR was built
  on an Apple Silicon host.
- `cmaj` (`.cmajorpatch`) is unchanged and still unexercised.

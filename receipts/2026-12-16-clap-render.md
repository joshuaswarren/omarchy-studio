# Receipt — B3.2 bench renderer (`omarchy-studio-clap-render`)

The prompt-to-CLAP pipeline (issue #7, PR #36) enforced the render contract
but left the renderer itself unwritten (`receipts/2026-12-09-synth-dspgate.md`,
NOT CHECKED). This adds it.

## What landed

- `packaging/omarchy-studio-base/clap-render.c`, installed as
  `/usr/bin/omarchy-studio-clap-render`. It is a minimal CLAP host. It loads
  the compiled `.clap` that `synth install` later checks by sha256, so the gate
  measures the shipped binary whatever toolchain built it (faust2clap, cmaj).
  - Contract: `omarchy-studio-clap-render <src|plugin.clap> <render-dir>`. A
    non-`.clap` source maps to `<src minus ext>.clap`, the same rule as
    `synth render`.
  - Renders the factory's first plugin at 48 kHz in 64-frame blocks: 1 s each
    of impulse, silence, white noise (~0 dBFS peak), the same noise ×2
    (~+6 dBFS), and a 1 kHz tone at 0.5.
  - The `sweep` render also moves every automatable, continuous, writable
    parameter min → max → min, with one `CLAP_EVENT_PARAM_VALUE` per block.
    `reset()` runs before each render.
  - Writes the five WAVs as stereo 32-bit float, plus `timing.txt`: one
    `process()` time in ns per block across all five renders (3750 lines), so
    denormal slowdowns in a decaying tail count.
  - FTZ/DAZ stay off, so denormal outputs reach the gate.
  - The noise is made exactly zero-mean. dspgate's DC check reads the output
    mean, and the raw sample mean of 1 s of noise put a clean pass-through at
    −42 dBFS, which failed the −60 bound.
  - Refuses plugins with no audio input (the gate renders effects), libraries
    without `clap_entry`, and missing builds.
- `omarchy-studio synth render` uses the packaged renderer when `SYNTH_RENDER`
  is unset. An explicitly empty `SYNTH_RENDER` still refuses, as before.
- PKGBUILD: `makedepends=('clap')`, a `build()` step, the binary in `package()`,
  pkgrel 5 → 6, and the sha256 entries for `clap-render.c` and the changed
  `omarchy-studio`.

## Verified (x86_64, Debian 12 container, gcc 12.2.0, AMD EPYC 7443P; CLAP 1.2.11 headers)

`CLAP_INCLUDE=<clap-1.2.11>/include CLAP_TEMPLATE=<clap-1.2.11>/src/plugin-template.c bash tests/test_clap_render.sh`:
**42/42**. Real CLAP binaries run through `omarchy-studio synth render` and the
real `omarchy-studio-ear dspgate`:

- A clean gain fixture renders the full contract and passes the gate.
  `gate.ok` binds its sha256. The impulse passes at unity, the stress render
  peaks at +6 dBFS, the sweep drives the gain param to 2x, and every render is
  byte-reproducible.
- One fixture per defect fails the gate, each named: NaN, DC offset,
  click-on-param (this proves param events reach the plugin), and CPU over
  budget. None of them leaves a `gate.ok`.
- Upstream's own `src/plugin-template.c` (a third-party stereo pass-through)
  passes the gate and renders noise bit-identical to the unity fixture, so
  buffer wiring holds for code this repo did not write.
- The renderer builds with `-Wall -Wextra -Werror`. `shellcheck` is clean on
  the new test.

Mutants: removing the zero-mean step fails 3 checks, and suppressing the
sweep's param events fails 4.

Gate verdicts (`omarchy-studio-ear dspgate`):

```
template: {"nan_inf_subnormal":{"impulse":0,"silence":0,"noise":0,"stress6db":0,"sweep":0},"dc_dbfs":-93.62,"sweep_max_step":0.07,"stress_peak":2.02,"peak_limit":4.00,"cpu_mean_pct":0.00,"cpu_max_pct":0.80,"pass":true,"failures":[]}
fixture:  {"nan_inf_subnormal":{"impulse":0,"silence":0,"noise":0,"stress6db":0,"sweep":0},"dc_dbfs":-93.62,"sweep_max_step":0.13,"stress_peak":2.02,"peak_limit":4.00,"cpu_mean_pct":0.03,"cpu_max_pct":52.79,"pass":true,"failures":[]}
```

- −93.62 dBFS is the impulse render's own mean (1/48000).
- The 52.79% worst block is one scheduler hiccup on a shared container without
  RT priority. The gate bounds the mean.

PKGBUILD without pacman: all 17 sources match their sha256. `build()` and
`package()` run with makepkg.conf's default CFLAGS/LDFLAGS (FORTIFY 3, relro,
now, as-needed) and install `/usr/bin/omarchy-studio-clap-render`.
`extra/clap` 1.2.11 (arch `any`) is in Arch and in Arch Linux ARM for aarch64.

Unchanged: `test_studio_cli.sh` 146/146, `test_studio_status.sh` 22/22,
`test_plugin_floats.sh` 12/12, `test_bench_harness.sh` 30/30.

## NOT CHECKED

- `.clap` files from real `faust2clap` / `cmaj`: no toolchain on this host.
  The host follows the CLAP 1.2 ABI, which those tools target, and upstream's
  template plugin passes.
- `makepkg` on Arch, and aarch64: no Arch host here. The PKGBUILD functions
  were run directly, as above.
- Plugins needing host extensions (thread-pool, state, GUI): the host offers
  none, and a plugin that requires one fails `init` or `activate` and is
  refused.
- Multi-plugin factories: only the first plugin is rendered.
- DAW hot-load (B3.1) is unchanged by this PR.

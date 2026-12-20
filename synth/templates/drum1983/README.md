# drum1983 — the Counterfactual 1983 Drum template

A zero-ROM parametric drum voice: no samples anywhere, every sound derived
from geometry and clock.

```
alloy / plate / damping  ->  6-mode plate resonator bank (inharmonic ratios)
                         ->  variable-clock sample & hold
                         ->  switchable 6 / 8 / 12-bit vintage DAC
                         ->  VCA envelope, choke and voice steal
                         ->  DC blocker + reconstruction low-pass
```

## What is in here

- `drum1983.c` — the reference implementation as a CLAP plugin. This is the
  tested artifact: `tests/test_clap_render.sh` builds it (clean and one
  defect variant per gate check), renders it through
  `omarchy-studio-clap-render`, and runs the whole gate over the result,
  including the sanitizer corner sweep.
- `fit.sh` — the ear preset fitting hook: fit the parameters to a target
  recording by rendering candidates and scoring with `omarchy-studio-ear`
  (31-band spectrum, crest, true peak). Deterministic grid, no learning.

## Parameters

| name       | range    | default | meaning                                        |
|------------|----------|---------|------------------------------------------------|
| `alloy`    | 0..1     | 0.5     | inharmonicity spread of the plate modes        |
| `plate`    | 0..1     | 0.5     | geometry: fundamental 60..240 Hz               |
| `damping`  | 0..1     | 0.3     | decay time of the ring                         |
| `clock`    | 20..20000| 8000    | sample & hold rate (the vintage character)     |
| `dac_bits` | 6..12    | 8       | DAC depth, quantized to 6 / 8 / 12             |
| `vca_decay`| 0..1     | 0.5     | envelope length                                |
| `choke`    | 0..1     | 0       | >= 0.5 damps the voice in ~5 ms and holds it   |
| `level`    | 0..1     | 0.5     | output level, 4.4 dB under full scale at 1.0   |

The audio input is the trigger: a rising `|x|` over 0.25 fires the voice with
a 1 ms raised-cosine mallet and an LCG noise burst into the mode bank (no
sample table, a deterministic RNG reseeded on `reset`). A new strike while
the envelope is still up is a voice steal — the old voice is cut by the new
one. `choke >= 0.5` is the closed-hat: it damps the voice and holds it off.

## Building and rendering

```sh
cc -O2 -Wall -Wextra -Werror -shared -fPIC -I/usr/include \
  -o drum1983.clap drum1983.c -lm
omarchy-studio-clap-render --voice drum1983.clap /tmp/render
omarchy-studio synth gate /tmp/render
```

`--voice` adds the three probe renders the gate's voice checks read:
`choke.wav` (a strike whose choke flips at 250 ms), `retrigger.wav` (two
strikes 200 ms apart) and `steal.wav` (three strikes 50 ms apart), plus
`voice.txt`, the parameter values they rendered with. `--set name=value`
drives any parameter by name, which is how the sanitizer corner sweep and
the fit hook drive the template.

## Fitting a preset

```sh
synth/templates/drum1983/fit.sh target.wav drum1983.clap \
  omarchy-studio-clap-render omarchy-studio-ear preset.json
```

The preset JSON carries the fitted parameter values and the `build_sha256`
of the plugin it was fitted against, so a session can tell whether the
preset still describes the binary it will run.

## Porting to Cmajor / Faust

The C reference defines the DSP contract (topology above, the parameter
names, the trigger semantics). A `faust2clap` or `cmaj` build of the same
topology should reuse those names verbatim so presets and fits transfer.
That port wants a compile gate in CI before it ships — until then this
directory stays the single source of truth, and `drum1983.c` is what the
gate measures.

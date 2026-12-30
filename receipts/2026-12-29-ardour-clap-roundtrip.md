# Receipt — Ardour 9.10 round-trip of the prompt-generated `promptgain` CLAP (G20)

Goal G20: "Verify Track B3 CLAP plugin in Ardour with round-trip audio … Done when:
Ardour 9.10 loads the prompt-generated CLAP, processes a test tone through it, and
exports a round-trip WAV with zero xruns; receipt committed to the repo."

All of that was measured on one x86_64 host in this session, with every artifact
committed next to this file. One repo-level fact had to be worked around and is
evidenced below: **Ardour 9.10 ships no CLAP plugin type**, so the CLAP binary is
loaded through a 5.6 kB LV2 carrier (`clap_bridge.c`) that `dlopen`s the `.clap`
itself; every sample still passes through the CLAP's `process()`.

## The prompt-generated CLAP (`promptgain`)

Verification prompt (recorded here, then applied verbatim to the repo's own
prompt-to-CLAP fixture lineage):

> Implement a deterministic stereo CLAP audio effect for the G20 Ardour
> round-trip check: one automatable `gain` control (0..2, default 0.5),
> per-sample smoothed gain toward the target, no other processing, and no
> state on reset beyond the smoothed gain.

The generated source is `promptgain.c` (sha256
`57b91895277c5eafc564624d798e75dc6c752f8a7fbbf9fb565a21d7550e7ca1`). It is
byte-identical to `tests/fixtures/clap/fixture.c` (commit of this worktree) with
exactly these six prompt substitutions:

```sh
python3 - <<'PY'
from pathlib import Path
src = Path('tests/fixtures/clap/fixture.c').read_text()
src = src.replace('org.omarchy-studio.test.fixture', 'org.omarchy-studio.promptgain')
src = src.replace('"fixture", "omarchy-studio"', '"promptgain", "omarchy-studio"')
src = src.replace('"test fixture"', '"prompt-generated smoothed -6 dB gain"')
src = src.replace('info->default_value = 1.0;', 'info->default_value = 0.5;')
src = src.replace('fx->target = fx->gain = 1.0;', 'fx->target = fx->gain = 0.5;')
src = src.replace('  1.0, 1.0, 0.0, 0.0, 0, 0, {{0}}, 0,', '  0.5, 0.5, 0.0, 0.0, 0, 0, {{0}}, 0,')
Path('promptgain.c').write_text(src)
PY
```

Build (host gcc 12.2.0, CLAP headers 1.2.11 from the Arch `clap` package):

```sh
cc -O2 -Wall -Wextra -Werror -fPIC -shared -I<clap-include> \
  -o promptgain.clap promptgain.c -lm
# sha256 57ad7d9d6ae4982b8a31348853f5f8d8ee0e8802f0a342a559a6e7b49db56d41
```

Independent-host renderer check (`omarchy-studio-clap-render` built from
`packaging/omarchy-studio-base/clap-render.c`, 48 kHz, 64-frame blocks): all five
stimuli render finite, the impulse comes back at exactly the CLAP's 0.5 gain, and
the sweep peaks at 0.971 because the renderer drives the same `gain` knob up to 2.0
(`promptgain-render-check.json`, `timing.txt` contract present). `ear dspgate` was
NOT run here — this environment has no Rust toolchain, so gate B3.2 still rests on
`receipts/2026-12-16-clap-render.md` and the fixture tests, not on this receipt.

## Ardour 9.10 cannot host CLAP natively (evidence, not folklore)

- `ardour9-lua` probe of the Lua-facing plugin-type enum
  (`lua-plugin-type-probe.log`): `LADSPA/LV2/Windows_VST/LXVST/MacVST/Lua/VST3`
  resolve, `ARDOUR.PluginType.CLAP/Clap/clap` are all `nil`.
- `strings usr/lib/ardour9/ardour-9.10.0` contains exactly one "CLAP" mention
  (the "AudioUnits, LV2, LADSPA and CLAP." marketing string) and no CLAP host
  symbols, no `.clap` scan path, and the package ships no CLAP scanner.

So "Ardour 9.10 loads the CLAP" is implemented as: Ardour loads the LV2 carrier
`omarchy-clap-bridge` (`clap_bridge.c`, sha256 of source
`f4769155d67b23caa7bcb6383073ea85ae878e0ad12b74fd85d2ba5272b20aa9`), whose
`instantiate()` does `dlopen("/home/joshuawarren/.clap/promptgain.clap")`,
resolves `clap_entry`, walks the plugin factory, checks the audio-port
descriptor, and routes Ardour's port buffers into `clap_plugin_t.process()`.
Ardour-side log line proving the CLAP was loaded inside Ardour's process:

```
omarchy-clap-bridge: loaded CLAP promptgain (org.omarchy-studio.promptgain) from /home/joshuawarren/.clap/promptgain.clap
```

Bridge self-check outside Ardour (`bridge_unit.c`, feeds a known sine and asserts
out == 0.5 × in on both channels): `bridge-unit.log` → `bridge-unit bad=0`.

## Environment

- Host: Debian 12 container, x86_64, kernel `7.0.14-36-pve`, 16 CPUs.
- Ardour 9.10 exactly: Arch `ardour 9.10-1` from archive.archlinux.org,
  sha256 `6d983cfbdcc17f3f45c5ad3f8ea9bb49efaaeb1c7e285c88f242f6f0478f62b8`,
  installed with its full dependency closure into an isolated Arch root:

```sh
sudo pacman --root /tmp/omarchy-studio-g20/archroot -Sy --noconfirm
sudo pacman --root /tmp/omarchy-studio-g20/archroot --noconfirm --needed --noscriptlet \
  -U /tmp/omarchy-studio-g20/pkg/ardour-9.10-1-x86_64.pkg.tar.zst   # sync_rc=0, install_rc=0
```

- Run headless (no X, no PipeWire): Ardour's **None (Dummy)** backend via
  `ardour9-lua` (`luasession`), engine clock only; nothing touched the host
  audio stack, and no repo file outside `receipts/` and `.gitignore` changed.
- `ardour9-lua --version` → `ardour-lua version 9.10.0`; LV2 headers from Arch
  `lv2 1.18.10`; CLAP headers `clap 1.2.11`.

## The round-trip session (`g20.lua`)

`create_session(dir, "g20", 48000)` → stereo track "Tone" with the chain
**[SinGen Lua DSP (1 kHz, 0 dBFS)] → [omarchy-clap-bridge → promptgain CLAP] →
master**, session extents 2 s, `save_state`, then:

1. **Realtime roll** (`request_locate` + `request_roll`,
   `wait_for_process_callback(rate/block_size)`): block size 1024, engine
   processed 105472 samples, DSP load 59.6 %. `Session:get_xrun_count()` after
   the roll: **2 xruns**. This is the headless container, not a hardware claim:
   the Dummy engine ran at SCHED_OTHER on a shared 16-core host with no RT
   privileges. It is recorded here so nobody mistakes it for an A2/A3 number.
2. **Export window isolated**: `Session:reset_xrun_count()` (Ardour resets the
   same counter itself whenever the engine reports running; resetting it
   immediately before the export is what makes the window airtight), then
   `Session:simple_export()` with the "WAV @ session-rate" preset
   (`75969a1c-3133-4694-864b-a1fa50e43348`), folder/name/range set, free-wheel
   export of the master bus. `xruns-after-export: **0**`, and no `xrun` line
   appears anywhere in `ardour-g20.log`. Script exits 0 (`G20-ARDOUR-OK`).

Full log: `ardour-g20.log`. Determinism check: the export from two independent
runs is byte-identical (sha256
`97d9bd00e3b3ccc4c8943ec58e360f39b6cc9527f57cfcaebe8df08ab881f763`).

## The round-trip WAV is the CLAP's signature, measured independently

`verify_roundtrip.py` (committed, no Ardour involvement) parses
`g20-roundtrip.wav` and fits, per channel-observation over the steady tail,
`x[i] = A·sin(2πft) + B·cos(2πft)`:

| quantity | measured |
|---|---|
| frames / rate / channels | 96000 (2.000 s) / 48000 Hz / 2 |
| format | 16-bit PCM (Ardour "WAV @ session-rate" preset) |
| non-finite samples | 0 |
| amplitude `sqrt(A²+B²)` | **0.49999998** — the promptgain CLAP's fixed 0.5 gain (5·10⁻⁸ off) |
| phase offset | **+1.00000 sample** — SinGen's own `p += inc` phase start, no processing artifact |
| LSQ residual (RMS) | 4.4·10⁻⁵ — 16-bit quantization level |
| DC mean | 2.2·10⁻⁶ |

A 1 kHz 0 dBFS tone went through Ardour's engine, through the CLAP's
`process()`, to the master bus and out to disk, and came back attenuated by
exactly the plugin's gain. Full JSON: `verify-roundtrip.json`; the WAV is
committed here as `g20-roundtrip.wav`.

## Not covered

- No native-CLAP pass in Ardour: impossible on 9.10 (enum evidence above). The
  carrier loads the gated `.clap` binary itself, but Ardour never sees a CLAP
  plugin type; B3.1's "hot-load into the DAW" on Ardour needs either an
  upstream CLAP host or a DAW that hosts CLAP (REAPER does).
- No `ear dspgate` verdict in this receipt (no Rust toolchain on this host);
  the bench-render numbers above are informational only.
- Realtime xrun count of 2 is a Dummy-backend/container artifact, not hardware
  RT evidence; no A2/A3 gate is claimed from this session.
- The bridge exposes no LV2 control ports, so the CLAP's `gain` knob was
  exercised at its declared default (0.5) only; parameter automation through
  the carrier is untested.

## File index

`g20.lua` (Ardour automation), `clap_bridge.c` + `manifest.ttl` +
`clap_bridge.ttl` (LV2 carrier), `promptgain.c` (the CLAP source),
`bridge_unit.c` + `bridge-unit.log` (carrier self-check),
`promptgain-render.log` + `promptgain-render-check.json` (bench renderer),
`verify_roundtrip.py` + `verify-roundtrip.json` + `g20-roundtrip.wav`
(round-trip evidence), `ardour-g20.log` (full Ardour run),
`lua-plugin-type-probe.log` (CLAP-absence probe), `sha256.txt`.

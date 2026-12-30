# Receipt — CLAP host-compatibility matrix probes (goal G20, 2026-12-30)

**Status: REAPER PASS (load + tone processed). Bitwig BLOCKED (host CLI defect).
Ardour UNSUPPORTED (not a CLAP host).** Machine-readable matrix:
[`docs/pro-audio/clap-host-compatibility.json`](../docs/pro-audio/clap-host-compatibility.json),
document: [`docs/pro-audio/clap-host-compatibility.md`](../docs/pro-audio/clap-host-compatibility.md),
harness: `tests/test_clap_host_matrix.sh`, tone meter: `tools/clap_tone.py`.

This receipt commits the raw evidence from the 2026-12-30 verification session.
The live REAPER hot-load evidence from
[`2026-12-29-prompt-clap-reaper.md`](2026-12-29-prompt-clap-reaper.md) is
unchanged and still anchors gate B3.1.

## Environment

- Host: Linux x86_64 container, glibc 2.36 (Debian 12 base) with Arch packages
  unpacked into private prefixes — exactly the pattern the CI job uses with the
  real `ghcr.io/archlinux/archlinux:base-devel` image.
- REAPER 7.86-1 (Arch `extra` package, unpacked; run through `xvfb-run -a`).
- Faust 2.95.5 (Arch `extra`), `faust2clap`, CLAP 1.2.11 headers, clap-helpers
  `a380c978` (the same pin `.github/workflows/synth-pipeline.yml` uses).
- Plugin: `omarchy-studio synth prompt 'lowpass at 200 hz'` -> `g20host.clap`
  (the prompt-to-CLAP route, no hand-written DSP).

## REAPER — offline render PASS

```sh
bash tests/test_clap_host_matrix.sh   # REAPER_DIR=... CLAP_INCLUDE=... CLAP_SDK_DIR=...
```

Input: 48 kHz stereo, 1 s, 997 Hz sine at 0.25 (−12.04 dBFS peak, −15.05 dB
RMS), rendered by `reaper -renderproject` with the prompt plugin as the track's
only FX (scan cache pre-seeded by the harness, `CLAP_PATH` pointed at the build
dir). Rendered WAV: 48 kHz stereo 24-bit. Measurement with
`python3 tools/clap_tone.py compare in.wav render/tone.wav`:

```json
{"peak_delta_db": -17.509500292978473, "reference": {"channels": 2, "frames": 48000, "frequency": 996.9999978500773, "path": ".../in.wav", "peak": 0.25, "peak_db": -12.041199826559248, "rate": 48000, "rms": 0.1767713370918489, "rms_db": -15.051763061572501, "sample_width": 2, "seconds": 1.0}, "rendered": {"channels": 2, "frames": 48000, "frequency": 995.5453359454391, "path": ".../render/tone.wav", "peak": 0.033301591873168945, "peak_db": -29.550700119537723, "rate": 48000, "rms": 0.007135098583829691, "rms_db": -42.9320004394451, "sample_width": 3, "seconds": 1.0}, "rms_delta_db": -27.880237377872596}
```

A 200 Hz lowpass must cut a 997 Hz tone hard: **−27.88 dB RMS (−17.51 dB peak)**
measured, far beyond the −6 dB contract, with the plugin's id resolved through
REAPER's CLAP scan (`exit 0`, no dialogs). The same harness *fails* on a dry
render (~0 dB), which is what REAPER produces when the plugin is missing — the
exit code alone is never trusted. Results row:

```json
"reaper": {"name":"REAPER 7.x","status":"pass","probe":"offline-render","rms_delta_db":-27.88,"exit":0}
```

## Bitwig — BLOCKED (PluginHost CLI defect, reproduced)

`xvfb-run -a /opt/bitwig-studio/bin/BitwigPluginHost-X64-AVX2 test-local
/tmp/plugin-template.clap` (upstream free-audio `plugin-template.c`, a
standards-correct factory) — full raw output:

```
[2026-12-29 23:56:13.706 warning] Cannot use realtime priority
[2026-12-29 23:56:13.738 BITWIG_PLUGIN_HOST warning] Cannot use realtime priority


--------------------------------------------------------------------

Testing plugin /tmp/plugin-template.clap
Creating plug-in instance
[2026-12-29 23:56:13.738 BITWIG_PLUGIN_HOST info] About to create a CLAP plugin instance for  (/tmp/plugin-template.clap)
Segmentation fault
```

Exit 139. Instrumented plugin builds show the host calls `create_plugin` with
**an empty id** (`f_create:196 id= host=0x…`) — note the double space after
"instance for" in the log line — so a CLAP-correct factory that matches ids
returns NULL and Bitwig crashes. A factory modified to ignore the id gets
through `init`/`activate`/extension queries, then crashes in Bitwig's own
notification dispatch (`SIGSEGV` at `BitwigPluginHost-X64-AVX2+0xaca81`, a NULL
parent pointer in `LocalPluginHostProxy`) **before any `start_processing` or
`process` call** — on Bitwig 6.0.11 and 5.3.13 alike. The `host` action needs a
live Studio parent over a private pipe protocol, so there is no headless path
that can prove tone processing. The probe stays in the harness and reports
`blocked` until upstream ships a working CLI; this is not a plugin defect.

## Ardour — UNSUPPORTED (not a CLAP host)

Verified on 2026-12-30 against the Arch package (ardour 9.11), the nightly
bundle (`Ardour_x86_64-9.11.90-demo`) and the upstream source tree:

- `libs/ardour/luabindings.cc` `PluginType` enum lists `AudioUnit, LADSPA, LV2,
  Windows_VST, LXVST, MacVST, Lua, VST3` — **no CLAP plugin type**; `wscript`
  has LV2/VST3 options only; no `ardour-clap-scanner` ships.
- `strings -a lib/libardour.so.3 | grep -ci clap` → `0` in the nightly; the only
  "CLAP" string in `bin/ardour-9.11.90` is the GPL plugin-license FAQ.
- A `.clap` file in `/usr/lib/clap` or `~/.clap` is never discovered.
- Headless Ardour itself works (`ardour9-lua` create-session → insert a Lua/LV2
  processor → `simple_export`), so the harness can adopt Ardour the moment
  upstream adds a CLAP plugin type.

Until then, Ardour consumes the same Faust DSP through LV2; the matrix cannot
and does not claim a CLAP pass for it.

## CI wiring

`.github/workflows/synth-pipeline.yml` gained a `clap-host-matrix` job (Arch
container): installs `faust clap cmake python xorg-server-xvfb gtk3 reaper`,
builds the prompt plugin, runs `tests/test_clap_host_matrix.sh` and uploads
`build/clap-host-results.json` as an artifact. `python3
tests/test_clap_host_matrix.py` keeps the committed matrix, this document and
the workflow in sync in every environment (tone meter unit tests included).

Observed on PR #100, GitHub Actions run `52766777179` (2026-12-30): both
`pipeline` and `clap-host-matrix` completed SUCCESS. The uploaded results JSON
was:

```json
"reaper": {"name":"REAPER 7.x","status":"pass","probe":"offline-render","rms_delta_db":-27.88,"exit":0},
"bitwig": {"name":"Bitwig Studio 6","status":"skipped","probe":"pluginhost-cli","reason":"Bitwig PluginHost binary or xvfb-run missing"},
"ardour": {"name":"Ardour 9","status":"unsupported","native_clap_host":false,"reason":"no CLAP plugin type in Ardour 9 (source PluginType enum, nightly 9.11.90 bundle and package strings re-verified 2026-12-30)","version":"unknown"}
```

The first CI attempt exposed an undeclared REAPER runtime need
(`libSwell.so: undefined symbol: gdk_init_check`, exit 127); `gtk3` is now
installed explicitly in the job. Bitwig is absent from the CI image, so its row
is `skipped` there; the committed `blocked` verdict comes from the reproduced
local defect evidence above, not from the skipped CI row.

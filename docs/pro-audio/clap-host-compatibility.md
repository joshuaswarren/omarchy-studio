# CLAP Host Compatibility — prompt-to-CLAP in Bitwig, REAPER and Ardour

Status of the Track B3 prompt-to-CLAP plugin (what `omarchy-studio synth prompt`
generates and `synth run` gates, see the [pipeline receipt](../../receipts/2026-12-29-prompt-to-clap-pipeline.md))
in the three Linux DAWs this repository targets. For the linear build and
host-verification recipe, use the [prompt-to-CLAP pipeline runbook](../prompt-to-clap-pipeline.md);
this page remains the evidence matrix. Rows are evidence-backed, not
wishes: the machine-readable copy is [`clap-host-compatibility.json`](clap-host-compatibility.json),
the reusable probes are [`tests/test_clap_host_matrix.sh`](../../tests/test_clap_host_matrix.sh)
(REAPER offline tone render + the Bitwig CLI reproduction) and the tone meter is
[`tools/clap_tone.py`](../../tools/clap_tone.py).

| Host | Version probed | Prompt-to-CLAP loads | Test tone processed | Status | Evidence |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **REAPER 7.x** | 7.86, headless (no X) | yes — scanned `~/.clap`, `TrackFX_AddByName 'CLAP: g20low'` with `fx_ident org.faust.g20low`, live hot-load during playback | yes — 9/9 measured returns through the loaded plugin at 48 kHz, and the offline `-renderproject` tone harness: a prompt-built 200 Hz lowpass cut a 997 Hz tone by 27.88 dB RMS | **PASS** | [`receipts/2026-12-29-prompt-clap-reaper.md`](../../receipts/2026-12-29-prompt-clap-reaper.md) · [`receipts/2026-12-30-clap-host-matrix.md`](../../receipts/2026-12-30-clap-host-matrix.md) |
| **Bitwig Studio 6** | 6.0.11 (also 5.3.13), Xvfb | plugin instance creation starts, then the **host binary crashes** — not a plugin defect | no — `process()` is never reached | **BLOCKED (host CLI defect)** | [reproduction](#bitwig-pluginhost-cli-defect) below · [`receipts/2026-12-30-clap-host-matrix.md`](../../receipts/2026-12-30-clap-host-matrix.md) |
| **Ardour 9** | 9.10–9.11 (Arch, nightly 9.11.90) | **not possible** — Ardour has no CLAP plugin type at all | no — there is nothing to load | **UNSUPPORTED (not a CLAP host)** | [verification](#ardour-is-not-a-clap-host) below · [`receipts/2026-12-30-clap-host-matrix.md`](../../receipts/2026-12-30-clap-host-matrix.md) |
| **Ardour through the `clap-wrapper` VST3 shim** | Ardour 7.3 (Debian) headless `luasession`, drive effect | yes — the shim dlopens `drive.clap` inside Ardour; `/proc/<pid>/maps` shows the CLAP mapped | yes — offline 2 s wet/dry exports through the loaded plugin (997 Hz, RMS +15.55 dB, 3rd harmonic +132 dB over dry) and a 5 s realtime pass with 0 xruns | **PASS VIA SHIM (not native CLAP support)** | [automated host-load gate](#ardour-headless-host-load-through-the-vst3-shim-not-native-clap) below · [`receipts/2026-12-31-ardour-drive-clap-host-load.md`](../../receipts/2026-12-31-ardour-drive-clap-host-load.md) |

**Do not mark this matrix green for a host until a committed receipt or a green
run of `tests/test_clap_host_matrix.sh` shows its tone going through the loaded
plugin.** A silent render or a dry pass is a failure, not a pass.

## What "loads and processes a test tone" means here

1. **Load** — the host's plugin scanner or `AddByName` path resolves the
   prompt-generated CLAP by its descriptor id (`org.faust.<name>`), creates an
   instance from the gated binary and reports it as enabled.
2. **Process** — audio the host routes through the instance comes out changed
   the way the prompt says: the tone measurement (`tools/clap_tone.py`) reads
   the rendered WAV and requires the expected attenuation. Exit codes alone are
   never enough; REAPER renders "successfully" with a missing plugin and simply
   writes the dry input.

## REAPER — PASS

The live hot-load receipt is the strongest evidence: REAPER scanned the gated
native build at startup, ReaScript inserted `org.faust.g20low` into the running
project after the burst probe, bypassed it without stopping transport, and the
measured software round trip changed 8192 -> 8196 -> 8192 frames with zero xruns
([receipt](../../receipts/2026-12-29-prompt-clap-reaper.md)). On top of that,
`tests/test_clap_host_matrix.sh` runs an offline `reaper -renderproject` render
of a 997 Hz stereo tone through a fresh prompt build and passes only when the
rendered WAV is attenuated (200 Hz lowpass cuts a 997 Hz tone hard; a dry render
reads ~0 dB). The harness pre-seeds REAPER's CLAP scan cache by hand because a
fresh resource dir never writes one, and it needs `xvfb-run` because error paths
hang headless. Run it locally:

```sh
REAPER=/path/to/reaper_linux_x86_64/REAPER/reaper bash tests/test_clap_host_matrix.sh
```

On GitHub CI the prompt-to-CLAP pipeline job installs REAPER from the Arch
`extra` repository (the same package `omarchy-studio-base` depends on), runs the
harness and uploads `build/clap-host-results.json` as an artifact.

## Bitwig — BLOCKED (PluginHost CLI defect)

Bitwig Studio itself is a first-class CLAP host, but every headless entry point
into it is broken, so CI cannot yet prove tone processing:

- `BitwigPluginHost-X64-AVX2 test|test-local <plugin.clap>` passes
  `create_plugin` an **empty plugin id** (`id=""`), so any CLAP-correct factory
  that matches ids returns NULL and Bitwig then segfaults. This was verified
  with an instrumented build of this repo's fixture and with upstream's
  `plugin-template.c`; Bitwig 6.0.11 and 5.3.13 behave identically.
- A factory modified to ignore the id gets as far as `activate()`, then the host
  crashes in its own notification dispatch — still **before `process()`** — so
  no output can prove audio processing.
- There is no documented batch/render/export CLI for Bitwig Studio, and its
  project/device formats have no stable contract to author a headless render.

`tests/test_clap_host_matrix.sh` reproduces the crash on any machine with the
plugin host installed and records `blocked`. Upgrading this row to PASS needs
a Bitwig headless render path that exposes the rendered audio for measurement;
a `test-local` exit code by itself is not enough.

## Ardour — UNSUPPORTED (not a CLAP host)

Ardour 9 cannot load CLAP plugins; this is a hard vendor fact, not a packaging
gap. Verified on 2026-12-30 across the Arch package (9.11), the upstream source
tree (`master`) and the nightly bundle:

- `libs/ardour/luabindings.cc` `PluginType` enum: `AudioUnit, LADSPA, LV2,
  Windows_VST, LXVST, MacVST, Lua, VST3` — **no CLAP plugin type**; `wscript`
  builds LV2/VST3 support only, and no CLAP scanner ships (`ardour-vst-scanner`,
  `ardour-vst3-scanner` only).
- A `.clap` file placed in `/usr/lib/clap` or `~/.clap` is never discovered; the
  only "CLAP" string in the binary is the GPL plugin-license FAQ.
- Headless Ardour itself does work (`ardour9-lua` create session -> insert a
  Lua/LV2 processor -> offline export), so the moment upstream adds a CLAP
  plugin type, this repository can test it the same way — the harness structure
  is host-agnostic.

Until then the prompt-to-CLAP plugin targets REAPER and Bitwig; Ardour users
consume the same Faust DSP through its LV2 build. The GATES Track B3 DAW gate
(B3.1) stays anchored to the REAPER receipt.

## Ardour — headless host-load through the VST3 shim (not native CLAP)

Goal G20 wanted "a headless Ardour session loads the drive-effect CLAP, renders
a short region without host crashes or audio dropouts". Native CLAP is
impossible (section above), so the automated route is the pinned
`free-audio/clap-wrapper` VST3 shim from the [pipeline runbook](../prompt-to-clap-pipeline.md):
Ardour hosts `drive.vst3`, the wrapper dlopens `drive.clap` from `~/.clap`, and
the live leg proves the CLAP itself is mapped into Ardour's process
(`/proc/<pid>/maps`), which is the runbook's own strongest load evidence.

`tests/test_clap_ardour_host_load.sh` builds that end to end on the toolchain
(`synth prompt drive` -> `faust2clap` -> wrapper -> `ardour-vst3-scanner` ->
headless `luasession`) and gates two legs:

- **render** — offline export of a 2 s range through the loaded plugin, wet
  (drive 0.9 / mix 1) and dry (the same plugin with mix 0), measured by
  `tests/ardour-host-load/analyze_tone.py`: dry is a clean 997 Hz sine at
  SinGen's -18 dB gain, wet-dry RMS delta >= 3 dB, and the cubic shaper's third
  harmonic must rise >= 20 dB over dry while H2/H4 stay >= 10 dB below H3.
  Measured on Ardour 7.3: RMS +15.55 dB, third harmonic +132 dB, both exports
  with Ardour's own xrun counter at 0.
- **live** — Ardour's JACK backend on the private container-grade PipeWire lab,
  transport rolled ~5 s at a forced 128/48 kHz quantum: Ardour's xrun counter
  and the repo's `xrunc` client must both read 0, `drive.clap` must appear in
  Ardour's `/proc/<pid>/maps` (5 mappings measured), and `luasession` must exit
  cleanly. Host crashes fail the leg; there is no tolerance for them.

**Known interop finding, recorded rather than hidden:** Ardour deactivates VST3
processors on the RT thread at transport stop (`libs/ardour/plugin_insert.cc`
runs `Plugin::deactivate` from `run()`, still on upstream `master`), and the
wrapper forwards `setActive(false)` to `clapDeactivate` off-main. A CLAP built
with clap-helpers' `MisbehaviourHandler::Terminate` — the faust2clap default —
aborts Ardour there (`std::terminate` inside `clapDeactivate`; gdb backtrace in
the receipt). The gate therefore builds the shim's CLAP with the tolerant
`Ignore` handler: the misbehavior is still logged
(`thread-error: this code must be running on the main thread`, counted, <= 2
per run), the host survives, and the strict build's abort is pinned in the
results JSON. Upgrading to strict needs the wrapper or Ardour to keep CLAP
activate/deactivate on the CLAP main thread.

Results go to `build/ardour-host-load.json` (one `render` and one `live` block
per run). Missing toolchain SKIPs with the reason in the JSON; CI runs the gate
with `REQUIRE_ARDOUR=1` so a silently gone probe cannot pass the job.

## Reproduce

```sh
# Everything CI does, on a machine with the tools:
bash tests/test_clap_host_matrix.sh          # writes build/clap-host-results.json
bash tests/test_clap_ardour_host_load.sh     # writes build/ardour-host-load.json (G20)

# Just the tone meter:
python3 tools/clap_tone.py write /tmp/tone.wav --frequency 997
python3 tools/clap_tone.py analyze /tmp/tone.wav
python3 tools/clap_tone.py compare /tmp/in.wav /tmp/rendered.wav
python3 tools/clap_tone.py check-attenuation /tmp/in.wav /tmp/rendered.wav
```

Contract tests: `python3 tests/test_clap_host_matrix.py` keeps the committed
matrix, the document and the CI wiring in sync in every environment (including
the Ardour shim block and the host-load gate wiring); the shell harnesses need
the real hosts.

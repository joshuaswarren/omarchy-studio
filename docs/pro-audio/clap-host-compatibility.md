# CLAP Host Compatibility — prompt-to-CLAP in Bitwig, REAPER and Ardour

Status of the Track B3 prompt-to-CLAP plugin (what `omarchy-studio synth prompt`
generates and `synth run` gates, see the [pipeline receipt](../../receipts/2026-12-29-prompt-to-clap-pipeline.md))
in the three Linux DAWs this repository targets. For the linear build and
host-verification recipe, use the [prompt-to-CLAP pipeline runbook](../prompt-to-clap-pipeline.md);
this page remains the evidence matrix. Rows are evidence-backed, not
wishes: the machine-readable copy is [`clap-host-compatibility.json`](clap-host-compatibility.json),
the reusable probes are [`tests/test_clap_host_matrix.sh`](../../tests/test_clap_host_matrix.sh)
(REAPER offline tone render for the lowpass prompt plugin, the same render with its
negative controls for the [drive-effect prompt fixture](../../receipts/2026-12-31-clap-host-drive-effect.md),
and the Bitwig CLI reproduction) and the tone meters are
[`tools/clap_tone.py`](../../tools/clap_tone.py) and
[`tools/clap_drive_check.py`](../../tools/clap_drive_check.py).

| Host | Version probed | Prompt-to-CLAP loads | Test tone processed | Status | Evidence |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **REAPER 7.x** | 7.86, headless (no X) | yes — scanned `~/.clap`, `TrackFX_AddByName 'CLAP: g20low'` with `fx_ident org.faust.g20low`, live hot-load during playback | yes — 9/9 measured returns through the loaded plugin at 48 kHz, and the offline `-renderproject` tone harness: a prompt-built 200 Hz lowpass cut a 997 Hz tone by 27.88 dB RMS | **PASS** | [`receipts/2026-12-29-prompt-clap-reaper.md`](../../receipts/2026-12-29-prompt-clap-reaper.md) · [`receipts/2026-12-30-clap-host-matrix.md`](../../receipts/2026-12-30-clap-host-matrix.md) |
| **Bitwig Studio 6** | 6.0.11 (demo) under Xvfb, PipeWire driver | yes — `insertCLAPDevice("org.faust.g20host")` in the running application, `.clap` mapped by its plugin host | yes — live 997 Hz tone cut by 27.94 dB, the same as the plugin on its own | **PASS** in the application; its headless CLI is **BLOCKED** | [`receipts/2026-12-31-clap-host-load.md`](../../receipts/2026-12-31-clap-host-load.md) · CLI: [`receipts/2026-12-30-clap-host-matrix.md`](../../receipts/2026-12-30-clap-host-matrix.md) |
| **Ardour 9** | 9.10–9.11 (Arch, nightly 9.11.90) | **not natively** — Ardour has no CLAP plugin type at all; the same `.clap` loads behind a patched VST3 shim | through the shim only: 27.94–27.95 dB cut | **UNSUPPORTED (not a CLAP host)**; shim route works, but bypassing the plugin aborts Ardour | [verification](#ardour--unsupported-not-a-clap-host) below · [`receipts/2026-12-30-clap-host-matrix.md`](../../receipts/2026-12-30-clap-host-matrix.md) · shim: [`receipts/2026-12-31-clap-host-load.md`](../../receipts/2026-12-31-clap-host-load.md) |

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

### The drive-effect fixture in the same headless render

The newest audio-effect prompt fixture
([`tests/fixtures/prompts/drive-effect.txt`](../../tests/fixtures/prompts/drive-effect.txt),
`warm tape drive 65%`) goes through the same offline render as its own probe:
one 997 Hz input rendered wet (plugin in the FX chain), dry (no plugin),
missing (empty `CLAP_PATH`, cache-less config dir) and broken (the committed
DC-bias sibling fixture). [`tools/clap_drive_check.py`](../../tools/clap_drive_check.py)
accepts only a render that is finite, non-silent, not clipped, DC-clean and
≥ 0.3 dB away from the dry render, and both negative controls must be rejected —
a missing or deliberately broken plugin fails the suite, a host without the
probe reports `skipped`. Measured on REAPER v7.86 headless: wet RMS −4.01 dBFS
vs dry −6.11 dBFS (+2.10 dB through the drive), DC −168 dBFS
([receipt](../../receipts/2026-12-31-clap-host-drive-effect.md)).

## Bitwig — PASS in the application, headless CLI BLOCKED

[`tools/clap-host-load/run.sh bitwig`](../../tools/clap-host-load/run.sh) starts the real application,
inserts the plugin on a monitored track through a controller script and measures a live tone
([receipt](../../receipts/2026-12-31-clap-host-load.md)). That run passes at 1024 frames. At 64 and 128 frames the test container
dropped too much audio to score, so small-buffer use on real hardware is still unmeasured.

It needs a display and a one-time GUI setup, so CI cannot run it. The headless entry point CI could use is broken:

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
plugin host installed and records `blocked`; that is the CLI's status, not the
application's. A `test-local` exit code by itself would not be evidence either way.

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

Until then the prompt-to-CLAP plugin targets REAPER and Bitwig. Ardour users can
use the same Faust DSP through its LV2 build, or the same `.clap` behind a
`clap-wrapper` VST3 shim, which processed a live tone correctly on 9.11
([receipt](../../receipts/2026-12-31-clap-host-load.md)). The shim needs a patch to survive Ardour's plugin scan, and
bypassing or deactivating the plugin aborts Ardour, so save first and use `mix` = 0. The GATES Track B3 DAW gate
(B3.1) stays anchored to the REAPER receipt.

The shim route is also the one automated CI lane that loads Ardour for real:
`bash tests/test_clap_ardour_host_load.sh` (post-G20 follow-up, default lane in
the `ardour-host-load` job). Its verdict is
**PASS VIA SHIM (not native CLAP support)**. It builds `synth prompt drive` ->
faust2clap, wraps it with the same patched shim, scans it with
`ardour-vst3-scanner`, and drives a
headless `luasession` (no X) through a wet/dry export pair measured for tone,
harmonics and a >= 3 dB RMS delta, then a realtime JACK-on-PipeWire pass that
must hold 0 xruns in both Ardour's counter and the repo's `xrunc` with the
`.clap` mapped inside Ardour's process and a clean exit. The gate still builds
the CLAP with the tolerant misbehaviour handler — Ardour deactivates VST3
processors on the RT thread at transport stop, and a strict
`MisbehaviourHandler::Terminate` build aborts there (gdb backtrace in the
[CI-gate receipt](../../receipts/2027-01-01-ardour-ci-host-load.md)); the
misbehaviour lines are counted instead, and the abort is pinned in
`build/ardour-host-load.json`. Each CI run also carries a negative control:
the job re-runs the render leg against a truncated `drive.clap` and a
truncated `drive.vst3` module and fails unless the gate rejects both.

The same shim lane also proves **saved-session parameter recall** headlessly:
`bash tests/test_clap_ardour_saved_recall.sh` (the `ardour-saved-recall` CI
job). One headless `luasession` inserts the prompt-built `drive` VST3, sets
every parameter to a non-default target (`drive=0.38;mix=0.47` against
declared defaults `0.65;1.0`, refused if a target is not non-default), renders
`pre-save.wav` through the loaded plugin, and saves the session. A **new
process** reopens the saved session and must read every parameter back from
the plugin within `PARAM_TOL=1e-5`, and the reopened render must agree with
the pre-save render in level and third-harmonic ratio (a phase-invariant
spectral comparison — the stock Lua tone generator is not sample-aligned
across processes) while separating from a `defaults.wav` render by >= 3 dB.
The recalled state drives the DSP, not just a host shadow value. The route
also needed a second wrapper-adjacent fix, in the Faust CLAP architecture
itself this time: `activate()` re-runs `instanceResetUserInterface` after the
host's `flush()` values land, so an unpatched plugin silently reopens saved
sessions with the declared defaults. `tests/ardour-host-load/clap-arch-param-preserve.patch`
keeps the host-set values across `activate()`, and the harness fails without
it ([recall receipt](../../receipts/2027-01-01-ardour-saved-recall.md)). Two
negative controls keep that honest: one halves a value inside the saved CLAP
state (and the matching `<Port>` value) and must make the same reopen check
fail; the other (`NEGATIVE_ARCH=1`, on in CI) rebuilds the CLAP with the patch
reversed and must be rejected too, so the patch staying load-bearing is
re-proved on every CI run.

## Reproduce

```sh
# Everything CI does, on a machine with the tools:
bash tests/test_clap_host_matrix.sh          # writes build/clap-host-results.json
bash tests/test_clap_ardour_host_load.sh     # writes build/ardour-host-load.json (Ardour shim CI gate)
bash tests/test_clap_ardour_saved_recall.sh  # writes build/ardour-saved-recall.json (Ardour saved-session recall)

# Just the tone meter:
python3 tools/clap_tone.py write /tmp/tone.wav --frequency 997
python3 tools/clap_tone.py analyze /tmp/tone.wav
python3 tools/clap_tone.py compare /tmp/in.wav /tmp/rendered.wav
python3 tools/clap_tone.py check-attenuation /tmp/in.wav /tmp/rendered.wav

# A live tone through a running DAW (setup in the 2026-12-31 receipt):
bash tools/clap-host-load/run.sh reaper|ardour|bitwig "$LAB" "$LAB/evidence"
```

Contract tests: `python3 tests/test_clap_host_matrix.py` keeps the committed
matrix, the document and the CI wiring in sync in every environment; the shell
harness needs the real hosts.

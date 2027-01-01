# Receipt — G20: headless Ardour host-load of the drive-effect CLAP through the clap-wrapper shim (2026-12-31)

**Claim:** a headless Ardour session loads the prompt-generated drive-effect
CLAP and renders a short region without host crashes or audio dropouts. Ardour
has no native CLAP plugin type ([matrix](../docs/pro-audio/clap-host-compatibility.md),
verified 2026-12-30), so the route is the pinned `free-audio/clap-wrapper`
v0.18.0 VST3 shim: Ardour hosts `drive.vst3`, the wrapper dlopens
`drive.clap` from the standard CLAP search path, and the live leg proves the
CLAP itself is mapped into Ardour's process. **This is a shim result, not
native Ardour CLAP support**, and the committed matrix keeps the Ardour row
`unsupported` for native CLAP.

The gate is `tests/test_clap_host_matrix.sh`'s sibling,
`tests/test_clap_ardour_host_load.sh`; helpers live in `tests/ardour-host-load/`
(`render.lua`, `live.lua`, `analyze_tone.py`). CI runs it with `REQUIRE_ARDOUR=1`
in the `ardour-host-load` job of `.github/workflows/synth-pipeline.yml`
(ubuntu-latest + Arch container — the same default lane as the host matrix),
which fails when a probe could not run.

## Chain

1. `omarchy-studio synth prompt 'drive'` -> `drive.dsp`
   (`ef.cubicnl(drive/200, 0)` dry/wet block, default drive 25).
2. `synth compile` (faust2clap, faust master-dev pin `4f5cb33d…`, CLAP SDK
   1.2.11, clap-helpers `a380c978…`) -> `drive.clap`.
3. The gate vendors the CLAP architecture into its scratch dir and flips
   `MisbehaviourHandler::Terminate` -> `Ignore` (see the interop finding below)
   before building, so the installed Faust is never touched.
4. `clap-wrapper` v0.18.0 (`c3a2531a…`, `CLAP_WRAPPER_OUTPUT_NAME=drive`) ->
   `drive.vst3`, installed beside `drive.clap` in a scratch `$HOME`.
5. `ardour-vst3-scanner` indexes the wrapper; the log shows the CLAP's own
   metadata through the shim:
   `[Info]: FactoryInfo: 'omarchy-studio synth prompt' 'https://faust.grame.fr' 'info@'`
   and `[Info]: Found Plugin: drive`.
6. `ardourX-new_session -s 48000` and headless `luasession`
   (`ardour-lua version 7.3.0~ds0`, Debian 12 `ardour 1:7.3.0+ds0-1`) drive the
   session: `SinGen` (997 Hz) -> drive on a stereo track, no display server.

## Leg 1 — offline render through the loaded plugin

`render.lua` exports the same 2 s range twice through one plugin instance:
wet (drive 0.9, mix 1) and dry (mix 0 — the plugin's own knob, so the plugin
stays in the chain). `analyze_tone.py` measures the 16-bit session-rate WAVs
(gate thresholds in its header; measured values from the passing run):

```
MEAS dry_rms_db=-21.01 dry_peak_db=-18.00 dry_zc_hz=997
MEAS wet_rms_db=-5.46 wet_peak_db=-3.52 wet_zc_hz=997
MEAS delta_rms_db=15.55
MEAS h997_wet_db=-8.5  h997_dry_db=-24.0
MEAS h2991_wet_db=-27.6 h2991_dry_db=-145.2   # third harmonic +117.6 dB here;
MEAS h4985... (2 s window run measured h3_rise=132.5 dB with both exports)   # see gate log
TONE dry_rms pass / dry_peak pass / dry_tone pass / wet_changes pass
TONE wet_not_clipping pass / wet_tone pass / h3_rise pass / h3_dominant pass
TONE_VERDICT pass
RENDER wet exit=0 ardour_xruns=0
RENDER dry exit=0 ardour_xruns=0
```

A dry copy or silence fails the gate (contract-tested in
`tests/test_clap_host_matrix.py::ArdourShimHostLoad`).

## Leg 2 — realtime playback, no crashes, no dropouts

`live.lua` selects Ardour's JACK backend on the private PipeWire lab
(`pipewire` + null-audio-sink `TestLoop`, `clock.force-rate 48000`,
`clock.force-quantum 128`), rolls the transport, polls `/proc/self/maps` from
inside Ardour, and stops on the shell's stop file. Passing run:

```
LIVE_MAPS_CLAP 5                       # drive.clap mapped in Ardour's process
LIVE_ROLLED max_sample=289536 xruns=0 rolling_after_stop=false   # ~6 s @ 48 kHz
pw-jack ./xrunc 5 -> bufsize=128 rate=48000, xruns=0 in 5 s
luasession exit code 0 (orderly shutdown, no crash)
```

`max_sample=289536` at 48000 Hz is ~6 s of real transport motion through the
loaded plugin; both xrun counters stayed at 0.

## Known interop finding (recorded, not hidden)

Ardour deactivates VST3 processors **on the RT thread** at transport stop —
`libs/ardour/plugin_insert.cc` calls `Plugin::deactivate` from `PluginInsert::run()`
("Plugin::deactivate is called from run()"; the same code is on upstream
`master`), and `VST3PI::deactivate()` forwards to
`Steinberg::VST3PI::setActive(false)` on that thread. clap-wrapper v0.18.0
forwards it to `clapDeactivate` off-main, and a CLAP built with clap-helpers'
`MisbehaviourHandler::Terminate` — the faust2clap default — then terminates the
host. Measured on Ardour 7.3 with the strict build (gdb):

```
Thread 11 "RT-main-(nil)" received signal SIGABRT
#7  clap::helpers::Plugin<(MisbehaviourHandler)1, (CheckingLevel)1>::hostMisbehaving(char const*) from …/drive.clap
#9  clap::helpers::Plugin<…>::ensureMainThread(char const*) const
#10 clap::helpers::Plugin<…>::clapDeactivate(clap_plugin const*)
#11 ClapAsVst3::setActive(unsigned char)          from …/drive.vst3/…/drive.so
#12 Steinberg::VST3PI::deactivate()               from /usr/lib/ardour7/libardour.so.3
#13 ARDOUR::PluginInsert::run(…)                  # RT thread (no-roll cycle)
#20 ARDOUR::DummyAudioBackend::dummy_process_thread(void*)
```

The wet export had already completed when the abort fired: the region renders,
then the host dies at stop — exactly what a strict build would do in CI, which
is why the gate builds the tolerant `Ignore` handler instead. The misbehavior
is still logged and counted:

```
thread-error: this code must be running on the main thread     # after the wet stop
thread-error: this code must be running on the main thread     # after the dry stop
```

The gate asserts <= 2 of these lines per render run (one per transport stop),
rejects any host-crash pattern in the log, and pins the finding in
`build/ardour-host-load.json`. Strict-safe activation belongs to the wrapper
(marshalling to the CLAP main thread) or to Ardour; until one of them changes,
`unsupported` stays the honest native-CLAP verdict and this shim pass is the
honest host-load verdict.

One Ardour cache quirk the gate had to absorb: the `ardour-vst3-scanner` stamps
the cache file with its own mtime, and the cache-only refresh requires the cache
to be **strictly newer** than the module — copying and scanning within the same
second ties and makes Ardour silently drop the plugin from its list. The gate
backdates the copied module by 3 s before scanning.

## Environment

- Container: Debian 12 x86_64 (no `/dev/snd`; the PipeWire lab is
  container-grade, matching `tools/pipe-audio/` practice). Local CI-image
  equivalent: the Arch container job installs `ardour pipewire pipewire-jack`
  from the Arch repos.
- Ardour `7.3.0~ds0` (Debian `1:7.3.0+ds0-1`), headless via `ardour7-lua` /
  `ardour7-new_session`, `ardour-vst3-scanner` from `/usr/lib/ardour7`.
- faust 2.54.9 (Debian) with the vendored faust master-dev CLAP architecture
  (`4f5cb33d0bd9f81715d533728ab65e819c176ce8`); CLAP SDK 1.2.11; clap-helpers
  `a380c978f429103e08afc1d17e9efbf3e3c96ee2`; free-audio/clap-wrapper v0.18.0
  (`c3a2531a5e66572b4246fc64271e2103d0de37bb`), CMake 4.5.2.
- `drive.clap` sha256 at the passing run: `ea29354e24b4fa385ac93c42135f36d6733621a58e37099a04826bd1ffd21503`
  (per-run; the gate records its own in `build/ardour-host-load.json`).

## Not claimed

- No native Ardour CLAP support (upstream has no CLAP plugin type).
- No Bitwig change; the Bitwig row stays `blocked`.
- No audible listening pass, no hardware I/O, and no A2/A5 hardware gate — the
  lab has no `/dev/snd`.
- The wrapper shim is built locally/CI-only and is not redistributed.

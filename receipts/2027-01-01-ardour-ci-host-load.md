# Receipt — post-G20 follow-up: the drive-effect CLAP loaded in headless Ardour by the CI host-load gate (2027-01-01)

**Claim:** the `ardour-host-load` CI job on the default lane (Arch container,
Ardour from the repos) loads the prompt-generated drive-effect CLAP into a
headless Ardour session, renders a short region through it, and finishes
without host crashes or audio dropouts. The route is the same one the G20
hardware lane proved in
[`receipts/2026-12-31-clap-host-load.md`](2026-12-31-clap-host-load.md): the
`.clap` behind the patched `clap-wrapper` v0.18.0 VST3 shim, because Ardour has
no native CLAP plugin type. **This is a shim result — not native Ardour CLAP support** —
and the matrix row stays `UNSUPPORTED (not a CLAP host)`.

**CI evidence (PR #149):** the first green `ardour-host-load` run was
`Prompt-to-CLAP pipeline`
[run 53107410820](https://github.com/joshuaswarren/omarchy-studio/actions/runs/53107410820)
on `feecd38` — Arch container, `ardour 9.11-1`, 1m57s — before the negative
control landed:

```
new_session exit=134 after session creation (tolerated; host teardown finding)
render leg: tone=pass rms_delta=15.55dB h3_rise=149.3dB thread-errors=2
live leg: rolled 299008 frames, .clap mapped 5x, xruns ardour=0 xrunc=0
test_clap_ardour_host_load: PASS
```

The runs that carry the broken-artifact negative control:

- [run 53108301457](https://github.com/joshuaswarren/omarchy-studio/actions/runs/53108301457)
  on `abcc093` (the first head with `NEGATIVE_CONTROL=1`), job `ardour-host-load` SUCCESS.
- [run 53109380874](https://github.com/joshuaswarren/omarchy-studio/actions/runs/53109380874)
  on the PR's final head `c6edc7b` (the review fix-up commit), job `ardour-host-load` SUCCESS.
- The follow-up **main** pipeline run on the merge SHA
  (`74c0727`, PR #149 squash-merged 2027-01-01),
  [run 53110707617](https://github.com/joshuaswarren/omarchy-studio/actions/runs/53110707617),
  green with the same gate output.

```
render leg: tone=pass rms_delta=15.55dB h3_rise=141.4..145.2dB thread-errors=2
live leg: rolled 311296..322560 frames, .clap mapped 5x, xruns ardour=0 xrunc=0
negative control: rejected (broken plugin exit=135, broken shim exit=1)
test_clap_ardour_host_load: PASS
```

Gate: `tests/test_clap_ardour_host_load.sh` (helpers `tests/ardour-host-load/`).
Runbook entry: [`docs/prompt-to-clap-pipeline.md`](../docs/prompt-to-clap-pipeline.md) §6;
matrix block: `docs/pro-audio/clap-host-compatibility.json` →
`hosts.ardour.vst3_shim.ci_gate`.

## Chain (everything built from source in the gate's scratch dir)

1. `omarchy-studio synth prompt 'drive'` → `drive.dsp` (Faust `ef.cubicnl`
   dry/wet block, default drive 25), `synth compile` → `drive.clap`
   (faust2clap, vendored master-dev CLAP architecture
   `4f5cb33d0bd9f81715d533728ab65e819c176ce8`, CLAP SDK 1.2.11, clap-helpers
   `a380c978…`).
2. The CLAP is built with clap-helpers' **`MisbehaviourHandler::Ignore`** — the
   faust2clap default is `Terminate`, and the RT-thread finding below would
   abort the host at transport stop. The vendored copy is patched inside the
   gate's scratch dir; the installed Faust is never touched.
3. `clap-wrapper` v0.18.0 (`c3a2531a…`, `CLAP_WRAPPER_OUTPUT_NAME=drive`) +
   the canonical [`tools/clap-host-load/clap-wrapper-ardour-scan.patch`](../tools/clap-host-load/clap-wrapper-ardour-scan.patch)
   (Ardour 9.x's scanner activates the proxy with a 0..0 frame range before
   `setupProcessing`; the patch gives the proxy a valid default range so the
   scan survives) → `drive.vst3`.
4. `ardour-vst3-scanner` indexes the shim; the log shows the CLAP's own vendor
   metadata through the wrapper (`FactoryInfo: 'omarchy-studio synth prompt'
   'https://faust.grame.fr'`, `Found Plugin: drive`).
5. `ardourX-new_session -s 48000` + headless `luasession` drive the session:
   997 Hz `SinGen` source → drive on a stereo track, no display server.

## Leg 1 — offline render through the loaded plugin

`render.lua` exports the same 2 s range twice through one plugin instance:
wet (drive 0.9, mix 1) and dry (mix 0 via the plugin's own knob, so the plugin
stays in the chain). `analyze_tone.py` measures both WAVs (thresholds in its
header). Measured on the passing local run (Ardour 7.3, Debian 12 container,
no `/dev/snd`):

```
MEAS dry_rms_db=-21.01 dry_peak_db=-18.00 dry_zc_hz=997
MEAS wet_rms_db=-5.46 wet_peak_db=-3.52 wet_zc_hz=997
MEAS delta_rms_db=15.55          # gate: >= 3 dB
MEAS h3_rise=132.5               # 3rd harmonic over dry, gate: >= 20 dB; H2/H4 >= 10 dB below H3
TONE_VERDICT pass                # 8 sub-gates, all pass
RENDER wet exit=0 ardour_xruns=0 / RENDER dry exit=0 ardour_xruns=0
```

## Leg 2 — realtime playback, no crashes, no dropouts

`live.lua` selects Ardour's JACK backend on the private PipeWire lab
(`pipewire` + null-audio-sink `TestLoop`, forced 48000 Hz / 128 frames), rolls
the transport, polls `/proc/self/maps` from inside Ardour, and stops on the
shell's stop file. Passing run:

```
LIVE_MAPS_CLAP 5                      # drive.clap mapped in Ardour's process
LIVE_ROLLED max_sample=289536..314496 xruns=0   # ~6 s @ 48 kHz across two runs
pw-jack ./xrunc 5 -> bufsize=128 rate=48000 xruns=0
luasession exit code 0                # orderly shutdown, no crash pattern
```

A dry copy or silence fails the leg; a host crash pattern fails the gate
(both are contract-tested in `tests/test_clap_host_matrix.py`).

## CI lane run — Arch container, Ardour 9.11.0 (the same image the job uses)

Replicated in `ghcr.io/archlinux/archlinux:base-devel` (bootstrap chroot with
`base-devel faust clap cmake git python ardour pipewire pipewire-jack gdb`,
Ardour `9.11.0` from the Arch repos, `REQUIRE_ARDOUR=1 NEGATIVE_CONTROL=1`);
two consecutive full PASS runs (~60-75 s each), identical to the `ardour-host-load`
job:

```
render leg: tone=pass rms_delta=15.55dB h3_rise=139.1..146.1dB thread-errors=2
RENDER wet exit=0 ardour_xruns=0 / RENDER dry exit=0 ardour_xruns=0
live leg: rolled 299008..310272 frames, .clap mapped 5x, xruns ardour=0 xrunc=0
negative control: rejected (broken plugin exit=135, broken shim exit=1)
new_session exit=134 after session creation (tolerated; finding 5)
```

Ardour 9.11 matches the Ardour 7.3 local numbers on every gate: the RMS delta
is identical (+15.55 dB) and the 3rd-harmonic rise is even higher (139-146 dB
vs 132.5 dB); both legs hold 0 xruns with the `.clap` mapped in Ardour's
process.

## Negative control (CI runs it on every push)

`NEGATIVE_CONTROL=1` (set in the `ardour-host-load` job, which also greps the
log for `negative control: rejected` and fails the job without it) re-breaks
the two artifacts the gate just proved and re-runs the same headless render
leg against each:

- **broken plugin** — `drive.clap` truncated to 1 KiB (no longer a loadable
  CLAP): the host dies in the wrapper's instantiate path (SIGBUS, exit 135).
- **broken shim** — `drive.vst3`'s module `.so` truncated the same way:
  `render.lua` aborts with `drive plugin not found in the Ardour plugin list`
  (exit 1).

Both must fail: a timeout (124) and a run that still reached `RENDER_DONE` are
never counted as rejections. The originals are restored afterwards and the
verdict is recorded in `build/ardour-host-load.json` →
`ardour.negative_control`.

## Known interop findings (recorded, not hidden)

1. **RT-thread deactivation at transport stop.** Ardour deactivates VST3
   processors on the RT thread (`libs/ardour/plugin_insert.cc` calls
   `Plugin::deactivate` from `run()`, same code on upstream master), and
   clap-wrapper v0.18.0 forwards `setActive(false)` to `clapDeactivate`
   off-main. A CLAP built with clap-helpers' `MisbehaviourHandler::Terminate`
   (the faust2clap default) then **aborts the host at stop** — measured on
   Ardour 7.3 with the strict build, wet export already completed, gdb
   backtrace from `clapDeactivate` ← `ClapAsVst3::setActive` ←
   `Steinberg::VST3PI::deactivate` ← `ARDOUR::PluginInsert::run` on the RT
   thread. The gate therefore builds `Ignore`, asserts ≤ 2 logged
   `thread-error: this code must be running on the main thread` lines per run
   (one per transport stop), rejects any crash pattern, and pins the strict
   abort in `build/ardour-host-load.json`. Strict-safe activation needs the
   wrapper (or Ardour) to marshal activate/deactivate to the CLAP main thread.
   The hardware lane hit the same wall from the other side: bypassing the
   plugin (mix → 0 handled in-shim is fine, but Ardour-side bypass
   deactivates) aborts Ardour 9.11.0 — see the limits row in the matrix.
2. **Scanner cache timestamps.** `ardour-vst3-scanner` stamps the cache with
   its own mtime and Ardour's cache-only refresh accepts it only when
   **strictly newer** than the module; a same-second copy+scan tie silently
   drops the plugin from Ardour's list. The gate backdates the copied module
   by 3 s before scanning. The hardware lane's `run.sh` applies the same
   1-second-plus rule ("at least a full second newer than the module").

3. **Arch's package layout.** `ardour 9.11-1` (Arch) ships the raw binaries under
   `/usr/lib/ardour9/` with no rpath (`ardour-vst3-scanner`, `luasession`) and
   only some of them have `/usr/bin/ardour9-*` wrapper scripts — the scanner has
   none, so a bare invocation dies with
   `libpbd.so.4: cannot open shared object file` (seen on the first CI run). The
   gate therefore runs every discovered Ardour binary with its package lib dir
   on `LD_LIBRARY_PATH` (harmless on Debian, where the wrappers already do it).

4. **A stock script renamed between versions.** Ardour 7.x's sine generator
   descriptor is `SinGen`; from 9.x `share/scripts/singen.lua` registers as
   `Sine Wave Signal Generator` (seen on the second CI run). Both Lua helpers
   match either name.

5. **`new_session` exit abort on 9.11 (flaky).** The third CI run had
   `ardour9-new_session` write the session and then abort in its exit path
   (`FATAL: exception not rethrown`, core dumped); an earlier run of the same
   command exited 0. The gate treats the session file as the product: a
   non-zero `new_session` exit with the session present is recorded
   (`ardour.new_session_exit` in the results JSON) and tolerated; without the
   session file it fails.

6. **`new_audio_track` binding changed between versions.** 7.x binds the
   `route_group` argument as a raw `RouteGroup*` and expects `nil`; 9.x binds
   `std::shared_ptr<RouteGroup>` (`deriveWSPtrClass` + `addNilPtrConstructor`)
   and stock 9.x scripts pass `ARDOUR.RouteGroup()`. Passing `nil` on 9.11
   segfaults the luabridge call (measured in CI: exit 139 right after the
   drive uid log, before the track existed). Both Lua helpers now use
   `pcall(ARDOUR.RouteGroup)` — an object on 9.x, `nil` on 7.x where no
   constructor is bound.

7. **gdb cannot exec the `ardourX-lua` wrapper.** The gate's crash-backtrace
   retry ran `gdb --args ardour9-lua`, which answers
   `not in executable format: file format not recognized` (the Arch and Debian
   `ardourX-lua` binaries are `/bin/sh` scripts that export the package paths
   and `exec` the raw `luasession`). The retry now resolves the `exec` target
   and replays the wrapper's `export` lines, so a failing render leg really
   does print a backtrace (verified against a deliberately broken plugin).

8. **`jack_lsp` is not in the Arch image, so the lab-sink probe was blind.**
   `pw-jack jack_lsp` exits `jack_lsp: not found` there, which made
   `pw_has_sink` 0 and the JSON `sink: false` on every CI run while Ardour was
   in fact playing into `TestLoop`. The probe now counts the sink's ports with
   `pw-link -o` + `pw-link -i` (2 playback + 2 monitor = 4) and the live leg
   fails under `REQUIRE_ARDOUR=1` when the sink is missing — and also when the
   repo's `xrunc` client could not be built or printed no `xruns=` line, so
   "Ardour's counter and `xrunc` both read 0" is enforced instead of optional
   (independent review of PR #149 flagged both gaps).

## Environment

- Local verification (this receipt's numbers): Debian 12 x86_64 container,
  Ardour `7.3.0~ds0` headless (`ardour7-lua` / `ardour7-new_session`,
  `/usr/lib/ardour7/ardour-vst3-scanner`), faust 2.54.9 + vendored master-dev
  CLAP architecture, CLAP SDK 1.2.11, clap-helpers `a380c978…`, clap-wrapper
  v0.18.0 (`c3a2531a5e66572b4246fc64271e2103d0de37bb`), CMake 4.5.2,
  PipeWire with a null-audio-sink (no physical interface; no `/dev/snd`).
  Two consecutive full PASS runs (~75 s each).
- CI lane: ubuntu-latest + `ghcr.io/archlinux/archlinux:base-devel`,
  packages `faust clap cmake git python ardour pipewire pipewire-jack gdb`,
  Ardour 9.11.0 from the Arch repos, `REQUIRE_ARDOUR=1 NEGATIVE_CONTROL=1` (a
  SKIP fails the job and the negative control must be rejected), artifact
  `build/ardour-host-load.json` + gate log. The `ci_gate` row in
  `docs/pro-audio/clap-host-compatibility.json` links this receipt; its status
  follows the green CI run.

## Not claimed

- No native Ardour CLAP support (upstream has no CLAP plugin type).
- No physical-interface RTL, no audible listening pass, no A2/A5 hardware gate.
- No Bitwig or REAPER change; those rows are untouched.
- The patched wrapper shim is built locally/CI-only and is not redistributed.

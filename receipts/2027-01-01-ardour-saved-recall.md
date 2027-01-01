# Receipt — G20: saved-session parameter recall for the drive-effect CLAP in headless Ardour (2027-01-01)

**Claim:** `bash tests/test_clap_ardour_saved_recall.sh` loads the prompt-built
drive-effect CLAP through the existing headless Ardour shim route
([`tests/test_clap_ardour_host_load.sh`](../tests/test_clap_ardour_host_load.sh)'s
patched `clap-wrapper` VST3 path — Ardour still has no native CLAP plugin
type, and this remains **not native Ardour CLAP support**), sets every plugin
parameter to a non-default value in one headless process, saves the session,
reopens it in a **new process**, and asserts every recalled value within a
stated tolerance (`PARAM_TOL=1e-5`). A negative control that alters one value
inside the saved CLAP state makes the same reopen check fail. This receipt is
the local (Ardour 7.3, Debian) evidence; the CI lane is the
`ardour-saved-recall` job in `.github/workflows/synth-pipeline.yml`
(`REQUIRE_RECALL=1`: a SKIP is a job failure, so CI runs the test and never
skips it).

## The legs

1. **Build** (same chain as the host-load gate): `omarchy-studio synth prompt
   'drive'` from the committed fixture `tests/fixtures/prompts/drive-effect.txt`
   → `drive.dsp` → `drive.clap` (faust2clap, vendored master-dev CLAP
   architecture), wrapped with clap-wrapper v0.18.0 +
   [`clap-wrapper-ardour-scan.patch`](../tools/clap-host-load/clap-wrapper-ardour-scan.patch)
   → `drive.vst3`, indexed with the stock `ardour-vst3-scanner`.
2. **Parameter targets** are derived from the generated DSP source: the
   harness parses the `hslider(...)` declarations (name, init, min, max) and
   maps `SET_PARAMS_SPEC='drive=0.38;mix=0.47'` to parameter indices in DSP
   order. Declared defaults are drive 65 / mix 1 → normalized 0.65 / 1.0; a
   target that is not non-default, or a DSP parameter without a target, aborts
   the run ("target for X is not non-default", "no non-default target
   supplied").
3. **Create leg** (luasession process 1): 997 Hz `SinGen` → drive plugin on a
   stereo track; every parameter is set through
   `ARDOUR.LuaAPI.set_processor_param`; `pre-save.wav` (2 s) is exported
   **before** the save; `Session:save_state("")` writes
   `<scratch>/session/G20/G20.ardour`.
4. **Saved-state check**: the harness re-reads the saved XML and requires the
   per-parameter `<Port>` values and the decoded CLAP state chunk (count +
   one float per parameter, plain DSP units) to match the targets within
   `PARAM_TOL`. This is the anchor the negative control later corrupts.
5. **Verify leg** (luasession process 2 — the only state it shares with the
   create leg is the saved session directory): reopen via `load_session`,
   find the drive processor by name, and require
   `abs(recalled - expected) <= PARAM_TOL` for **every** parameter
   (`PARAMETERS_MATCH count=2 tolerance=1e-05`), exporting `post-save.wav`
   first and a `defaults.wav` second (after putting the parameters back to
   the DSP's declared init values).
6. **Audio evidence** (`analyze_recall.py`, phase-invariant): the stock Lua
   tone generator is not sample-aligned across processes or exports, so the
   comparison is spectral — Goertzel bins at 997 Hz and 3×997 Hz. Gates:
   level (h1 and RMS) agreement within 0.5 dB, h3−h1 ratio agreement within
   1.0 dB, and ≥ 3 dB separation of the post-save ratio from the defaults
   render (measured margin on this fixture: ~14.7 dB), so the check cannot
   pass vacuously.
7. **Negative control**: `alter_saved_recall.py` decodes the saved session's
   `<vst3><chunk>` (base64 VST3 state list → `Comp` component state), refuses
   to edit unless every float matches the plain targets (relative 1e-3),
   halves parameter 0 (38 → 19) **and the matching `<Port>` value**
   (0.38 → 0.19), re-encodes, and the harness runs the verify leg against the
   altered copy: the same reopen check must fail, and it must fail with a
   **parameter mismatch**, not a crash. Measured 2027-01-01: rejected with
   `got 0.189999997616 expected 0.379999995232` — the reopened value follows
   the chunk, but the port is altered too so the control cannot become a
   no-op on a host that restores parameters from `<Port>` instead.
8. **Negative arch control** (`NEGATIVE_ARCH=1`, on in CI): the harness
   rebuilds the identical CLAP from the same vendored arch with the
   parameter-preserve patch **reversed** (asserting the reversed tree no
   longer contains `fParamStateHeld`), swaps only the `.clap` under the
   scratch HOME, and repeats create + verify: the create leg must still save
   (rc=0) and the verify leg must fail with a parameter mismatch. Measured
   2027-01-01: rejected with `got 0.649999976158 expected 0.379999995232`
   (the unpatched build recalled the declared default 0.65). This re-proves
   on every CI run that the patch is load-bearing; if an arch pin bump ever
   moves the reset bug, the gate goes red instead of the doc silently
   claiming a fix that no longer exists.

## Measured (local PASS runs, Ardour 7.3.0, Debian 12, headless)

```
create leg: PARAM index=0 default=0.649999976158 target=0.38 value=0.379999995232
            PARAM index=1 default=1 target=0.47 value=0.469999998808  saved G20.ardour
SAVED_STATE ports=0=0.379999995232,1=0.469999998808 names=0=drive,1=mix chunk=present
verify leg: PARAMETERS_MATCH count=2 tolerance=1e-05
MEAS pre_rms_db=-16.76 pre_h1_db=-13.75 pre_h3_db=-59.34 pre_h3_ratio_db=-45.59 pre_zc_hz=997
MEAS post_rms_db=-16.76 post_h1_db=-13.75 post_h3_db=-59.34 post_h3_ratio_db=-45.59 post_zc_hz=997
MEAS defaults_rms_db=-8.72 defaults_h1_db=-5.72 defaults_h3_db=-36.58 defaults_h3_ratio_db=-30.87
RECALL_AUDIO_VERDICT pass
negative control: ALTERED index=0 before=38 after=19 port=0.38->0.19
negative control: rejected (VERIFY_FAIL parameter 0 differs after reopen: got 0.189999997616 expected 0.379999995232 tolerance 1e-05)
negative arch control: rejected (VERIFY_FAIL parameter 0 differs after reopen: got 0.649999976158 expected 0.379999995232 tolerance 1e-05)
test_clap_ardour_saved_recall: PASS
```

Two consecutive full PASS runs (57 s and 49 s; a third with
`NEGATIVE_ARCH=1`, 60 s, after the review round; the scratch dir with the
saved session, logs and WAVs is kept under `/tmp/ardour-saved-recall.*` with
`ARDOUR_RECALL_KEEP=1`).

## CI evidence (PR #154)

Latest PR-head run (the re-review head, with `NEGATIVE_ARCH=1`):
[53123807190](https://github.com/joshuaswarren/omarchy-studio/actions/runs/53123807190),
job `ardour-saved-recall` **SUCCESS** on Ardour 9.11 — not skipped,
`PARAMETERS_MATCH count=2 tolerance=1e-05`, and both controls rejected:

```
negative control: ALTERED index=0 before=38 after=19 port=0.38->0.19
negative control: rejected (VERIFY_FAIL parameter 0 differs after reopen: got 0.189999997616 expected 0.379999995232 tolerance 1e-05)
negative arch control: rejected (VERIFY_FAIL parameter 0 differs after reopen: got 0.649999976158 expected 0.379999995232 tolerance 1e-05)
test_clap_ardour_saved_recall: PASS
```

Earlier green run
[53120337366](https://github.com/joshuaswarren/omarchy-studio/actions/runs/53120337366)
(the re-review round's parent head, before `NEGATIVE_ARCH=1` existed), in the
Arch container with Ardour from the repos (`ardour-lua version 9.11.0`), job
`ardour-saved-recall` **SUCCESS (1m33s)** — the harness ran for real on 9.11
(not skipped) and the negative control was rejected. Job log:

```
create leg: PARAM index=0 default=0.649999976158 target=0.38 value=0.379999995232
            PARAM index=1 default=1 target=0.47 value=0.469999998808 saved G20.ardour
SAVED_STATE ports=0=0.379999995232,1=0.469999998808 names=0=drive,1=mix chunk=present
verify leg: PARAMETERS_MATCH count=2 tolerance=1e-05
RECALL_AUDIO_VERDICT pass
negative control: ALTERED index=0 before=38 after=19
negative control: rejected (VERIFY_FAIL parameter 0 differs after reopen: got 0.189999997616 expected 0.379999995232 tolerance 1e-05)
test_clap_ardour_saved_recall: wrote build/ardour-saved-recall.json
test_clap_ardour_saved_recall: PASS
```

All other PR #154 checks green on the same head: `ardour-host-load`, `pipeline`,
`clap-host-matrix`, `docs-lint-and-links`, `smoke` (squeal pytest lane, where
the new contract tests run) and CodeQL. Artifact: `ardour-saved-recall`
(`build/ardour-saved-recall.json`, the log and the scratch copy of the saved
session).

## The finding that made the test necessary: `activate()` resets host-set parameters

The first end-to-end run of the recall leg **failed**: the reopened session
reported drive 0.65 (the declared default) instead of 0.38, while Ardour's own
saved `<Port>` values held 0.38/0.47. Isolated (same scripts, create leg only,
unpatched arch, exported before the save, then the saved XML decoded):

```
ports: [('0', '0.37999999523162842'), ('1', '0.4699999988079071')]
                                             # what Ardour recorded (after the
                                             # session's own SinGen ports)
UNPATCHED saved CLAP state: (65.0, 1.0)      # what the plugin serialized
```

(A second probe with the older `drive` prompt fixture — defaults 25/1, set to
drive 0.9/mix 0.0 — showed the same shape: Ardour's ports held 0.9/0.0 while
the saved CLAP chunk held the declared defaults (25.0, 1.0).)

The host's `set_processor_param` calls land in the CLAP `params` extension's
`flush()` while the plugin is not processing; the vendored Faust CLAP
architecture stores those in the zones, but its `activate()` calls
`fDSP->init(sampleRate)`, which re-runs the generated
`instanceResetUserInterface()` and resets **every zone to its declared init
value** — after the host's values already arrived. On reopen the plugin then
reports defaults. The wrapper's VST3 state restore (the chunk the harness
edits for the negative control) runs before activation and cannot win against
that reset. Same build, patched architecture
([`tests/ardour-host-load/clap-arch-param-preserve.patch`](../tests/ardour-host-load/clap-arch-param-preserve.patch):
capture whether host values were received (`fParamStateHeld`, set by
`paramsFlush`/`stateLoad`/`paramsSetValue`) and re-apply them after `init()`
inside `activate()`), and the full recall passes. Reproduced failure with the
unpatched build, same harness scripts:

```
UNPATCHED saved CLAP state: (65.0, 1.0)
VERIFY_FAIL parameter 0 differs after reopen: got 0.649999976158 expected 0.379999995232 tolerance 1e-05
```

Why the REAPER sibling recall test
([`tests/test_reaper_saved_recall.sh`](../tests/test_reaper_saved_recall.sh))
never caught this: it passes against the same unpatched arch in CI, i.e.
REAPER re-delivers parameter values after activation while Ardour does not.
The patch is therefore applied to the vendored architecture inside the recall
harness's scratch dir (the installed Faust is never touched), consistent with
the host-load gate's existing patch-and-build pattern.

## Notes

- **Ardour 9.x enumerates the shim's MIDI-controller pseudo-parameters.** The
  first CI run of the harness failed in the create leg with
  `no non-default target supplied for plugin parameter 2` and
  `parameter count: 64` (the probe's cap): through the VST3 shim the
  clap-wrapper adds 16 channels x (CCs + program change) `MIDI/controller`
  parameters because the Faust CLAP note port advertises the MIDI dialect
  (`wrapasvst3.cpp setupWrapperSpecifics` -> `checkMIDIDialectSupport`), and
  Ardour 9.11 lists every one of them as automatable (Ardour 7.3 listed only
  the DSP's 2). "Every parameter" in this test therefore means every parameter
  **the compiled DSP declares** (the generated `.dsp`'s `hslider(...)` lines,
  in DSP order), not every automatable entry the host enumerates. The create
  leg now takes the DSP count from the harness, asserts the plugin exposes at
  least that many automatable parameters, asserts each read default matches
  the declared DSP default (pinning the index mapping), and sets exactly the
  DSP parameters. The saved-state check scopes its `<Port>`/`<Controllable>`
  lookup to the vst3 `<Processor>` element for the same reason (the Lua tone
  generator in the same session also has `parameter="0"`/`"1"` controllables).
- `flush()` during the set phase and `activate()` ordering is exactly the
  CLAP main-thread contract; the fix keeps zone writes on the plugin's own
  accounting (`fParamStateHeld`) and replays the last host values in
  `activate()` before any audio runs. `stateLoad` also sets the flag so a
  restored chunk survives a subsequent activate as well.
- The saved CLAP chunk carries **plain** (unnormalized) DSP values
  (`clap-arch.cpp` `stateSave`: uint32 count + one float per parameter), which
  is why the harness and the negative control work in plain units and the
  harness derives plain↔normalized from the DSP's own min/max.
- Ardour's session save writes both the `<Port>` shadow values and the shim's
  `<vst3><chunk>`; the recall assertion reads the plugin, which is the value
  that actually drives audio.
- The harness reuses the host-load gate's environment handling: explicit
  `LD_LIBRARY_PATH` for package-layout Ardour binaries, the strict-newer
  scanner-cache rule (3 s backdate), `MisbehaviourHandler` flip, tolerant
  `new_session` exit handling on 9.11, and the `SinGen`/`Sine Wave Signal
  Generator` dual match (details in
  [`receipts/2027-01-01-ardour-ci-host-load.md`](2027-01-01-ardour-ci-host-load.md)).

## Environment

- Local (this receipt's numbers): Debian 12 x86_64, Ardour `7.3.0~ds0`
  headless (`ardour7-lua`, `ardour7-new_session`,
  `/usr/lib/ardour7/ardour-vst3-scanner`), faust 2.54.9 + vendored master-dev
  CLAP architecture `4f5cb33d0bd9f81715d533728ab65e819c176ce8`, CLAP SDK
  1.2.11, clap-helpers `a380c978…`, clap-wrapper v0.18.0
  (`c3a2531a5e66572b4246fc64271e2103d0de37bb`), CMake 4.5.2. No display
  server, no `/dev/snd`; exports are offline.
- CI lane: ubuntu-latest + `ghcr.io/archlinux/archlinux:base-devel`, packages
  `faust clap cmake git python ardour`, Ardour 9.11 from the Arch repos,
  `REQUIRE_RECALL=1`, artifact `build/ardour-saved-recall.json` +
  `build/ardour-saved-recall/`. The `saved_recall` row in
  `docs/pro-audio/clap-host-compatibility.json`
  (`hosts.ardour.vst3_shim.saved_recall`) links this receipt.

## Not claimed

- Not native Ardour CLAP support: the `.clap` is loaded through the
  clap-wrapper VST3 shim, and the matrix row stays
  `UNSUPPORTED (not a CLAP host)`.
- No realtime/live claim: this receipt is a saved-state round trip with
  offline exports; the realtime/xrun evidence is the host-load gate's live leg
  (linked above).
- The `defaults.wav` separation threshold (≥ 3 dB) is calibrated to this
  drive-effect fixture (measured margin ~14.7 dB); a different DSP would need
  its own margin, which is why the harness computes it from renders rather
  than assuming it.

# Project Status & Session Handoff

**Last updated:** 2027-01-01

**Current Milestone:** `v0.1 — Day-One Studio + Benchmarks + Trimmed Agentic Track`  
**Repo:** <https://github.com/joshuaswarren/omarchy-studio>  
**Distribution state:** Standalone under `joshuaswarren/` (not yet promoted to `omacom/omarchy-pkgs`).

---

- 2027-01-01: PR #166 (xrunc-clap realtime host) is merged. `Squeal CI share` was red on main from
  PR #162 on, before #166: in a plain clone Squeal keeps pytest's tmp dir inside the project, so the
  stand-in `coreglass` package that `tests/test_ci_coreglass_kernel_proofs.py` imports had a new path
  every run and the file never got a result (issue #169). The test now starts that runner without
  the harness's `PYTHONPATH`. Verification in a plain clone on Python 3.12 with the pinned Squeal:
  25 of 26 test files current before, 26 of 26 after. That run still exited 1:
  `tests/test_podcast_multitrack.py` failed on the loaded test machine; it passes alone and on CI.
  Next: confirm the job is green on main.
- 2027-01-01: G14 kernel proof-receipt CI gate: the `coreglass-kernel-proof-receipts` job runs on
  every pull request and fails when a kernel registered in `coreglass-kernels.json` has no fresh
  Lean 4 proof receipt or a stale one. A receipt is Coreglass `lean_proof_bench.py` spec evidence
  bound to the exact kernel and proof bytes by SHA-256 (`source_sha256`/`proof_sha256`), so a
  kernel or proof change without a regenerated receipt is stale. The job pins one Coreglass commit
  that carries `specs/proof-coding.json`, must run exactly that checkout's `check-specs` runner,
  and must accept valid proof evidence and reject failed proof evidence every run (positive and
  negative controls), so an empty registry cannot pass vacuously. Verification: 62 hermetic gate
  tests, `114 passed, 4 skipped` combined with the spec-gate suite, and the real pinned runner at
  `63f5841e` passing fresh receipts and refusing stale kernel, stale proof, and missing receipt
  trees (exit 1 each). Receipt: `receipts/2027-01-01-g14-kernel-proof-receipt-gate.md`.
- 2027-01-01: Closed the remaining Goal G20 music/podcast workflow guide gaps:
  [`docs/pro-audio/verification-matrix.md`](docs/pro-audio/verification-matrix.md) now links
  directly to [`docs/music-podcast-workflow.md`](docs/music-podcast-workflow.md) and its
  committed workflow, multitrack, and mixdown receipts. Added a consolidated
  **Verified low-latency settings** section to `docs/music-podcast-workflow.md` covering the
  PipeWire/WirePlumber drop-ins (`51-omarchy-studio-proaudio.conf`, `jack.conf.d/` vs.
  `pipewire.conf.d/`), `omarchy-studio quantum` / `pw-metadata` clock overrides, and verified
  DAW settings + measured software-path receipts for REAPER 7.86 (`linux_audio_mode=0`),
  Ardour 9.10 (`JACK/Pipewire`) / 7.3 (`JACK`), and Bitwig Studio 6.0.11 (`JACK`, `auto`), and corrected
  two stale notes (the REAPER first-run seeder currently writes `linux_audio_mode=2`/Dummy
  Audio, and PR #78's `obs-pipewire-audio-capture` `optdepend` is merged). Fixed
  `tests/test_workflow_e2e.sh` (removed checks for uncommitted lab logs, made CLI refusal
  checks portable across hosts without PipeWire, and added matrix/low-latency contract checks)
  and wired it into `.github/workflows/docs-lint.yml`. Verified locally:
  `bash tests/test_workflow_e2e.sh` (67/67), `python3 tests/test_reaper_low_latency.py` (11/11),
  `python3 tests/test_bitwig_low_latency.py` (2/2), `ArdourLowLatencyReceipt` (1/1),
  `npx --yes markdownlint-cli2@0.25.0` (0 issues in 106 files), and `python3 tools/ci_docs_links.py`
  (0 failures across 861 links). Hardware gates A2.1/A2.3 and A5.2 remain open until
  cabled-interface runs land.
- 2027-01-01: **G26 offline 720p capture-to-OCR latency receipt on M1 8 GiB VM**
  ([receipt](receipts/2027-01-01-g26-m1-8g-vm-720p-ocr.md)): extended
  `eye/omarchy_studio_eye.py` with `--region X,Y,W,H`, X11 `scrot` capture, and
  per-phase timings (`capture_ms`, `ocr_ms`, `capture_backend`, `region`). Measured
  10 consecutive `1280x720` region captures (`320,180,1280,720` on a `1920x1080`
  Xvfb desktop) inside a kernel-isolated `unshare -n` namespace (`lo DOWN`, zero
  external routes) on a 4-vCPU / 8 GiB Apple M1 KVM guest: **200.0–462.1 ms
  end-to-end (median 310.4 ms, nearest-rank p95 462.1 ms, linear-interpolated p95
  452.2 ms, capture 23.6–27.2 ms, local `tesseract 5.5.6` OCR 174.7–437.7 ms)**,
  10/10 exact PNG `1280x720` IHDR and 9/9 verbatim OCR tokens, and `0` non-UNIX
  network syscalls under `strace` ([full trace](receipts/2027-01-01-g26-m1-8g-vm-720p-ocr/net.strace)).
  `tests/test_g26_eye.py` passes locally (`ruff` clean) and live on the guest
  (9 passed, 1 skipped without `node`). Gate `G26` marked `[x]` in `GATES.md`;
  macOS Vision JXA remains unmeasured on Darwin.
- 2027-01-01: Closed the remaining Ableton-to-Linux migration guide gap: the
  [Latency Verification](docs/ableton-live-migration.md#latency-verification) table in the
  migration guide predated the post-close-out G20 evidence and is now current. Added the
  REAPER-on-real-Omarchy-hardware row (7.86/`aarch64` MacBook Pro M1 Max, Pro Audio profile:
  **1.333 ms at 64 frames**, 2.667 ms at 128, matching the plain JACK control — the only REAPER
  measurement on an actual Omarchy install), the Ardour 7.3 x86_64 zero-xrun virtual-loopback
  row (3.333 ms worst at 64 frames, 0 xruns in nine passes, CI-replayed PASS), the 2027-01-01
  native-trixie REAPER re-verification (exactly one quantum at every quantum 32–1024, settings
  recorded as raw dumps), and the recorded-settings condensed receipts for REAPER and Bitwig.
  The table now cites evidence PRs #114/#124/#126/#156/#157/#158/#160 per row and notes that
  the docs-lint CI lane replays the committed REAPER/Bitwig evidence. Also recorded the
  migration-relevant overdub finding (REAPER reports 0/0 latency while recordings land late —
  usually one quantum in the virtual-loop tests, with one 256-sample outlier at 128 frames —
  unless the input manual offset is measured and set by hand in **Options → Preferences →
  Audio → Recording**) and pointed the migration checklist at the recorded buffer settings.
  Docs-only; no gates changed.
- 2027-01-01: Added the [Bitwig PipeWire low-latency receipt](docs/pro-audio/bitwig-pipewire-receipt.md)
  and its CI evidence check. Bitwig 6.0.11 used JACK with block size `auto` and PipeWire
  forced to 48 kHz / 64 frames: **1.333 ms measured virtual RTL, 0 JACK xruns** in
  three 8-second passes. `python3 tests/test_bitwig_low_latency.py` passed both tests,
  including negative cases; the numeric scorer replay passed all three 64-frame rows.
  Markdown lint and the link check reported zero failures. CI checks committed evidence;
  it does not launch Bitwig or close physical gates A2.1/A2.3 or A5.2.
  Next: repeat with a cabled class-compliant USB interface, then run the 10-minute live-input soak.
- 2027-01-01: Added a PR smoke regression for the
  [merged Ardour software-loopback receipt](receipts/2026-12-27-ardour-pipewire-latency.md)
  ([#84](https://github.com/joshuaswarren/omarchy-studio/pull/84)). At 48 kHz the measured
  64-frame Ardour/JACK buffer and PipeWire quantum yielded **3.333 ms** round trip versus
  **6.000 ms** at 128 frames. The 64-frame evidence check
  (`python3 -m unittest tests.test_daw_rtl.ArdourLowLatencyReceipt -v`) passes alongside
  the numeric replay (`runs=3 worst=3.333 ms < 6.5 ms, xruns=0`).
  This checks the committed measurement, not a new run. Next: repeat the cable procedure
  on a class-compliant USB interface to assess physical RTL and dropouts; A2 and A5.2
  remain open.
- 2027-01-01: [REAPER 7.86 on Omarchy PipeWire Pro Audio](receipts/2027-01-01-reaper-omarchy-proaudio-rtl.md):
  hardware-clocked software return measured **1.333 ms at 64 frames** and **2.667 ms at
  128 frames** (48 kHz), matching the plain JACK control in all 16 passes. REAPER's separate
  counter measured 21 and 1 xruns per 60 s respectively. ARM64 headless setup verified on the
  laptop; local harness tests: REAPER RTL 30/30, `vloop` 78/78, `xrunc` 61/61.
  Next: repeat with a cabled class-compliant USB interface and do the ten-minute zero-xrun
  monitoring soak before closing A2 or A5.2.
- 2027-01-01: **G20: REAPER low-latency PipeWire receipt** ([PR #158](https://github.com/joshuaswarren/omarchy-studio/pull/158), merged `06a26e6`) — buffer and quantum settings
  recorded plus measured round-trip latency on Linux, with a passing low-latency test.
  The headless harness (`benchmarks/rtl/reaper_rtl.sh`) re-ran the full protocol on a new
  stack: Debian 13 (trixie) native `pipewire 1.4.2-1` / `wireplumber 0.5.8-2`, 2 vCPU,
  no RT priority, loadavg 120–165. Every quantum 32–1024 reads exactly one quantum,
  `min == max` in every reading of every run of the 48-run pass; at 48 kHz / 64 samples
  the measured software round trip is **1.333 ms**, strictly below the Track-A 6.5 ms
  budget — identical to the 2026-12-27/31 passes on Debian 12. New for this receipt: the
  settings are recorded as dumps, not prose — `quantum-settings-before/forced-64/after.txt`
  (`clock.force-quantum` is the working lever, same as `omarchy-studio quantum`),
  `reaper.ini` (`linux_audio_mode=0`: REAPER's buffer IS the graph quantum, confirmed by
  `device BSIZE true 64` per leg) and `reported-latency.txt` (REAPER reports 0/0 while the
  measured round trip is one quantum — recordings land one quantum late unless the device
  latency is set by hand). New `tests/test_reaper_low_latency.py` (11/11 locally: evidence
  passes; planted slow/unstable/missing-settings/wrong-mode mutants all rejected) runs in the
  docs-lint CI lane. Receipt `receipts/2027-01-01-reaper-pipewire-low-latency.md` with raw
  artifacts; condensed receipt `docs/pro-audio/reaper-pipewire-receipt.md` gained a
  "Buffer and quantum settings" section and the re-verification table; the verification
  matrix REAPER row carries the second host. Physical gates A2.1/A2.3/A5.2 stay **not
  evaluated** (virtual loop, no interface, 30 `xrunc` xruns in the 60 s leg on the loaded
  non-RT container). Harness exit 1 is the MISSES statuses under load, not a wrong reading.
  PR CI on the head: docs-lint-and-links (including the new low-latency contract step, 11/11
  in the lane), coreglass-spec-gate, screen-to-action, squeal-share, prompt-to-CLAP and the
  dynamic lanes all SUCCESS; independent reviewer passed the exact head `85d2bbc` twice
  (pre- and post-rebase). Next: the cabled run on a class-compliant interface with
  `PORT_IN`/`PORT_OUT` on the studio host, then the 10-minute A5.2 soak.
- 2027-01-01: [PR #155](https://github.com/joshuaswarren/omarchy-studio/pull/155) refreshes
  the shipped CLI checksum and runs the packaging checks in PR smoke. It also closes the
  fake Eurorack socket before waiting for the server: the original handshake test timed
  out on Python 3.12, while the repaired file passes all 22 tests. The PKGBUILD contract
  passes all 23 tests. Coreglass gate tests now generate their temporary repositories outside
  the checkout so Squeal no longer treats random fixture paths as unrecorded repository inputs
  ([diagnostic run](https://github.com/joshuaswarren/omarchy-studio/actions/runs/53141278760)).
  The Squeal publish deadline and fail-on-nonzero behavior are unchanged.
  Next: confirm PR smoke rejects the deliberately bad checksum and passes on the corrected
  head, then verify the independent review and the post-merge main publish run.
- 2027-01-01: **G20: note-driven instrument prompt fixture in the Track B3 prompt-to-CLAP
  pipeline** (`tests/fixtures/prompts/analog-voice.txt` = `analog saw voice, attack 5ms,
  release 400ms`). `omarchy-studio synth prompt` grew a voice block (`saw|square|triangle`
  `voice`, `attack|release Nms`): the generated `.dsp` is a Faust instrument — `declare
  nvoices "8"` over the poly convention controls (`freq` <- MIDI key, `gain` <- velocity,
  `gate` <- held) that faust2clap's `mydsp_poly` drives from CLAP note events — with an
  `en.asr` envelope (`en.ar` releases when its attack completes and cannot hold a note) and
  no dry/wet mixer; the existing effect blocks chain on the voice. New
  `plugins/track-b3/instrument_probe.cpp` (ctest `prompt_instrument_note_rings`,
  `prompt_instrument_negative_control_silence`): asserts the INSTRUMENT shape (no audio
  inputs, one stereo output, CLAP note input), renders pre-note silence -> CLAP note-on 69
  -> 0.5 s hold -> note-off -> 1 s tail, and asserts silence before the note-on, non-silent
  output at 440 Hz (within 3%, measured from rising zero crossings) while held, and decay
  to silence after release; the negative control renders the same instrument with no note
  events and requires silence. The `.github/workflows/track-b3.yml` prompt-effect lane
  generates, compiles and probes `analog-voice` in the plain Release lane and again under
  ASan + UBSan. Probe controls verified with local stand-in instruments: a detuned voice
  fails `ring` (528.00 Hz measured), a droning voice fails `silent`. Verified end-to-end
  with faust 2.95.5 (the Arch version) + faust2clap + the pinned CLAP SDK/clap-helpers:
  instrument `.clap` reports "polyphonic, 8 voice(s) from the DSP's `declare nvoices`",
  `ring 69 440` measures pitch 440.00 Hz / rms 0.5721 / release tail 0.00e+00, both probe
  suites 8/8 in the Release and ASan+UBSan lanes locally; `bash tests/test_studio_cli.sh`
  349 passed, 0 failed; markdownlint 0 issues; `tools/ci_docs_links.py` failures: 0.
  **Merged (squash `70cf53f`, PR #152):** all PR checks green on the head — `prompt-effect`
  (run 53116165619) SUCCESS in 1m53s in the Arch container on faust 2.95.5/clap: plain and
  ASan lanes 8/8 with `prompt_instrument_note_rings` (pitch 440.00 Hz, rms 0.5721, release
  tail 0.00e+00) and `prompt_instrument_negative_control_silence` (silent) passing in
  both; post-merge main green: Track B3 run 53117446522 (prompt-effect 2m19s) and
  Prompt-to-CLAP pipeline run 53117446453.
- 2027-01-01: **G20 recalled-state gap closed: saved-session parameter recall for the
  prompt-built CLAP in headless Ardour** (`tests/test_clap_ardour_saved_recall.sh` +
  `tests/ardour-host-load/` helpers, new `ardour-saved-recall` job in `synth-pipeline.yml`,
  `REQUIRE_RECALL=1` — CI runs it, never skips it). The harness loads the drive-effect CLAP
  through the existing headless Ardour shim route, sets every parameter non-default
  (`drive=0.38;mix=0.47` vs declared defaults `0.65;1.0`, targets keyed by the generated
  DSP's own hslider names and refused if not non-default), renders `pre-save.wav`, saves the
  session, reopens it in a NEW luasession process and asserts every recalled value within
  `PARAM_TOL=1e-5`, with phase-invariant audio evidence (level and h3-h1 ratio agreement
  within stated dB tolerances vs the pre-save render, >= 3 dB separation from a defaults
  render). Negative control: `alter_saved_recall.py` halves one value inside the saved CLAP
  state chunk and the same reopen check must fail on a parameter mismatch (local:
  `VERIFY_FAIL parameter 0 differs after reopen: got 0.19 expected 0.38`). New finding, fixed
  in the harness's vendored arch copy
  (`tests/ardour-host-load/clap-arch-param-preserve.patch`): the Faust CLAP architecture's
  `activate()` re-runs `instanceResetUserInterface()` after the host's `flush()` values land,
  so an unpatched plugin reopens saved sessions with the declared defaults (measured: saved
  CLAP state held `65.0, 1.0` after the host set `38, 47`; REAPER's sibling recall test stays
  green on the same unpatched arch, so hosts differ in post-activation value re-delivery).
  Local PASS runs on Ardour 7.3/Debian (2 consecutive); receipt
  `receipts/2027-01-01-ardour-saved-recall.md`; matrix block
  `hosts.ardour.vst3_shim.saved_recall`; runbook section
  `docs/prompt-to-clap-pipeline.md` §6.1; contract tests in `tests/test_clap_host_matrix.py`
  (`ArdourSavedRecallHarness`). **CI (PR #154):** the `ardour-saved-recall` job ran the
  harness for real on Arch with Ardour 9.11.0 and passed in 1m33s (Prompt-to-CLAP pipeline
  run [53120337366](https://github.com/joshuaswarren/omarchy-studio/actions/runs/53120337366);
  create leg drive 0.65→0.38 / mix 1→0.47, `PARAMETERS_MATCH count=2 tolerance=1e-05`,
  `RECALL_AUDIO_VERDICT pass`, negative control `ALTERED index=0 before=38 after=19` →
  rejected with `VERIFY_FAIL parameter 0 differs after reopen`), along with every other
  check on the head (`ardour-host-load`, `pipeline`, `clap-host-matrix`, `docs-lint-and-links`,
  `smoke`). The first CI run exposed an Ardour-9-only wrinkle now handled by the harness:
  9.11 lists the shim's 16×MIDI-controller wrapper parameters as automatable, so "every
  parameter" means every parameter the compiled DSP declares (the harness takes the count
  from the generated `.dsp` and checks each read default against it) — noted in the receipt.
- 2027-01-01: **Post-G20 follow-up: the Ardour shim host-load gate now runs for real in CI on
  the default lane** (`tests/test_clap_ardour_host_load.sh` + `tests/ardour-host-load/`, new
  `ardour-host-load` job in `synth-pipeline.yml`, `REQUIRE_ARDOUR=1`). This is the automated
  gate the G20 archive entry below said was wanted "as post-G20 work": the hardware-lane
  receipt (`receipts/2026-12-31-clap-host-load.md`) proved Ardour 9.11.0 loading the
  prompt-generated `.clap` through the patched clap-wrapper shim on a real machine, but CI only
  checked the verdict scoring. The gate builds the whole chain in an Arch container
  (`faust clap cmake git python ardour pipewire pipewire-jack`): `synth prompt drive` ->
  faust2clap (vendored arch, tolerant `MisbehaviourHandler::Ignore` per the RT-deactivation
  finding) -> clap-wrapper v0.18.0 + the canonical
  `tools/clap-host-load/clap-wrapper-ardour-scan.patch` -> `ardour-vst3-scanner` -> headless
  `luasession`. Two measured legs: offline wet/dry export through the loaded plugin (997 Hz,
  RMS delta +15.55 dB >= 3, 3rd harmonic +120-133 dB over dry >= 20 with H2/H4 >= 10 dB below
  H3, ardour xruns 0) and a realtime JACK-on-PipeWire pass at forced 128/48 kHz (~6 s roll,
  `.clap` mapped 5x in Ardour's maps, ardour + repo `xrunc` xruns both 0, clean exit, no crash
  pattern tolerated). The matrix keeps Ardour `UNSUPPORTED (not a CLAP host)`; the shim block
  gained `ci_gate` ("PASS VIA SHIM (not native CLAP support)"), the doc gained the
  automated-lane paragraph, and `tests/test_clap_host_matrix.py` grew three contract tests
  (gate/JSON/doc/CI wiring; the gate SKIPs without a host and fails under `REQUIRE_ARDOUR=1`;
  the tone referee rejects dry-copy and silent renders). Verified locally (Ardour 7.3, Debian
  12 container, no `/dev/snd`): full gate PASS (~75 s; 289536-314496 frames rolled), 42
  contract tests green, YAML/JSON parse clean. **CI green (PR #149, `Prompt-to-CLAP
  pipeline` run 53107410820):** `ardour-host-load` SUCCESS in 1m57s on Arch `ardour 9.11-1` —
  render leg tone=pass (rms delta +15.55 dB, H3 rise +149.3 dB, 2 thread-error lines), live
  leg rolled 299008 frames with `.clap` mapped 5x and ardour/xrunc xruns 0/0; all PR checks
  green. The 9.x CI shakedown surfaced and fixed four real findings, all in the receipt: Arch
  ships raw `/usr/lib/ardour9` binaries with no rpath for the scanner (lib dir now on
  `LD_LIBRARY_PATH`), the stock sine generator renamed to "Sine Wave Signal Generator",
  `new_audio_track`'s route_group became a `shared_ptr<RouteGroup>` (nil segfaults — the
  lua helpers pass `ARDOUR.RouteGroup()` on 9.x via pcall), and `new_session`'s flaky exit
  abort (exit 134) is tolerated when the session file exists. Receipt:
  `receipts/2027-01-01-ardour-ci-host-load.md`. **Merged (squash `74c0727` on main):**
  two independent model lanes GREENed the exact head (`stencil/muse-glimmer-1.5` /
  ReviewPr149B, `zai/glm-5.3-flash` / ReviewPr149C, both on `c6edc7b`); the PR's last CI run
  (`Prompt-to-CLAP pipeline` [53109380874](https://github.com/joshuaswarren/omarchy-studio/actions/runs/53109380874))
  executed the gate — render tone=pass (+15.55 dB rms delta, H3 +141.4 dB, 2 thread-errors),
  live 322560 frames rolled, `.clap` mapped 5x, ardour + `xrunc` xruns 0/0 — and rejected the
  negative control (`broken plugin exit=135`, `broken shim exit=1`); the follow-up main
  pipeline run
  ([53110707617](https://github.com/joshuaswarren/omarchy-studio/actions/runs/53110707617)
  at the merge SHA) is green with the same gate output. The review also closed two live-leg
  gaps: CI fails when the repo `xrunc` client does not build or prints no `xruns=` line, and
  the lab-sink probe uses `pw-link` (the Arch image has no `jack_lsp`), gated at 4 `TestLoop`
  ports. Next: nothing open for this goal; Track A hardware gates remain the next milestone
  work.
- 2027-01-01: **G20 marked complete — goal record cleared.** Final close-out on top of the
  archive entry below and the [G20 final status doc](docs/g20-final-status.md), which stays the
  status doc of record (`State: Complete`). GitHub tracker re-verified at `origin/main` `f24ec85`:
  `gh issue list --state open` → 0 issues, `gh pr list --state open` → 0 PRs, milestone `v0.1`
  → 0 open, no open issue or PR references G20. The one straggler resolved in this pass:
  [#147](https://github.com/joshuaswarren/omarchy-studio/pull/147) (`g20/ardour-drive-clap-host-load`)
  closed as superseded — its evidence class (Ardour loading the prompt CLAP through the
  clap-wrapper shim, measured PASS rows) already ships on `main` in
  [`receipts/2026-12-31-clap-host-load.md`](receipts/2026-12-31-clap-host-load.md), the goal
  state's scope boundary records the per-fixture Bitwig/Ardour rows as documented non-extensions
  rather than open work, and the branch itself was unmergeable (pre-#118 base, three commits
  duplicating the already-merged #118/#119 ASLR work, conflicted so no `pull_request` gate
  workflow could even start). Its remote branch is the one deliberate exception to the zero-G20-refs
  state: kept because that exact CI-automation payload is merged nowhere, and recoverable as
  post-G20 scope if ever wanted. Project tracker: the last unarchived G20 assignment — the
  cancelled 2026-12-31 music/podcast-guide run, superseded by the merged
  [music/podcast workflow guide](docs/music-podcast-workflow.md) (#129, #134, #140) — is now
  archived, so every G20 run in the tracker is done+archived and nothing is queued or active
  for G20. Goal record cleared: no file in the repo tracks G20 as open work — the final-status
  doc says Complete, GATES.md B3.1/B3.2 stay checked with their committed evidence, and this
  entry closes the loop. Post-close-out hand-off: the promised revival of the #147 payload was
  opened minutes later as [#149](https://github.com/joshuaswarren/omarchy-studio/pull/149),
  deliberately shaped and titled **Post-G20** against current `main` (it still needs the
  concurrent STATUS-entry rebase before it can merge) — G20 itself stays closed and #149 lands
  or not under its own post-G20 scope, never as a G20 remainder. Exact next step:
  none for G20 — open work stays the cabled-interface
  RT gates in [GATES.md](GATES.md) (A2.x/A5.2 physical runs), which the final-status scope
  boundary keeps outside G20. Verified: `npx --yes markdownlint-cli2@0.25.0` and
  `python3 tools/ci_docs_links.py` clean on this change; `git diff --check` clean.
- 2026-12-31: **G20 archived.** Archive pass on top of the [G20 final status
  doc](docs/g20-final-status.md), which remains the status doc of record: all three G20 targets
  are merged and verified on `main`, and nothing in G20 scope is open or queued. Re-verified at
  `origin/main` `1eea35c` (#145): `gh issue list --state open` → 0 issues, `gh pr list --state
  open` → 0 PRs, milestone `v0.1` shows 0 open, the two G20 audit issues
  [#131](https://github.com/joshuaswarren/omarchy-studio/issues/131) and
  [#135](https://github.com/joshuaswarren/omarchy-studio/issues/135) stay closed, and #145 merged
  with every check on its final head passing (`pipeline` run 53084149450, `clap-host-matrix`,
  `smoke` run 53084149348, `docs-lint-and-links` run 53084149400, `screen-to-action`,
  `coreglass-spec-gate`); post-merge `main` at
  `1eea35c` keeps `Docs lint and links` (run 53087773020) and `Prompt-to-CLAP pipeline`
  (run 53087773058) SUCCESS. Branch hygiene: deleted all 23 stale G20 branches on
  `origin` — every G20 merged-PR head (#78, #99–#101, #104–#105, #109, #117, #119–#121, #125,
  #132–#134, #136–#137, #139–#142, #145), the closed-as-superseded #96 head `clap-ci-test-g20`,
  and the audit-declared throwaway `probe/tap-live-stress`; `git ls-remote --heads origin` now
  contains zero G20 refs. The two leftover archived-run worktrees (`g20/close-out-final`,
  `fix/obs-pipewire-capture-optdep`) were removed locally; the matching local branch names remain
  only as refs to merged or superseded commits because deleting branches outside a scratch clone
  needs explicit approval. Project tracker: both finished G20 runs (the PR-78 review run and the
  cancelled Ableton-checklist run) are archived, so the tracker queue is empty. Verified:
  `git ls-remote --heads origin | grep -ci g20` → 0; `npx --yes markdownlint-cli2@0.25.0` and
  `python3 tools/ci_docs_links.py` clean on this change; `git diff --check` clean.

- 2026-12-31: **Saved-project parameter recall for prompt-built CLAPs in headless REAPER.**
  New `tests/test_reaper_saved_recall.sh` (+ `tests/fixtures/reaper/saved_recall_{create,verify}.lua`,
  `tools/clap_tone.py check-match`): builds the canonical `drive-effect`
  (`warm tape drive 65%`) and `reverb-effect` (`cathedral reverb, mix 35%`) prompt fixtures with
  `synth prompt` + `faust2clap`, sets every plugin parameter to a non-default value (drive 65→38,
  mix 1→0.47; reverb mix 0.35→0.72), renders `pre-save.wav` in-process, saves, reopens in a **new**
  REAPER process, asserts every parameter within `PARAM_TOL=1e-5` and the post-save render within
  `AUDIO_TOL=1e-6` (`max_abs_diff 0.0` both fixtures), then strips the serialized CLAP `<STATE>`
  chunk from a copy and requires the recall check to fail on a parameter mismatch (drive back at
  65, mix back at 0.35). Missing REAPER / `xvfb-run` / toolchain prints `SKIP`, never `PASS`;
  `tests/test_clap_host_matrix.py` 39/39 OK enforces that. CI: `clap-host-matrix` job runs it,
  fails on `SKIP`, uploads the `reaper-saved-recall` artifact
  ([run 53083458875](https://github.com/joshuaswarren/omarchy-studio/actions/runs/53083458875) green).
  Docs: [runbook §4 step 8](docs/prompt-to-clap-pipeline.md). Next: nothing open — merge PR when the
  review condition holds.

- 2026-12-31: **G20 final status — closed.** [`docs/g20-final-status.md`](docs/g20-final-status.md)
  is the status doc of record: all three G20 targets — the Ableton Live migration guide, the
  Bitwig/REAPER/Ardour DAW receipts, and the Track B3 prompt-to-CLAP pipeline — are merged on
  `main` and verified, with no open TODOs in G20 scope. The close-out audit above extends through
  `ba4fdb0`: the late PRs [#138](https://github.com/joshuaswarren/omarchy-studio/pull/138),
  [#139](https://github.com/joshuaswarren/omarchy-studio/pull/139),
  [#140](https://github.com/joshuaswarren/omarchy-studio/pull/140),
  [#141](https://github.com/joshuaswarren/omarchy-studio/pull/141) and
  [#142](https://github.com/joshuaswarren/omarchy-studio/pull/142) are all merged — #142's
  `pipeline` and `clap-host-matrix` lanes ran green on its PR head
  ([run 53074379631](https://github.com/joshuaswarren/omarchy-studio/actions/runs/53074379631)),
  superseding the `Next:` lines in the reverb entries below — and no open issue references G20.
  Verified: branch fast-forwarded to `main` `ba4fdb0` before editing; `npx --yes
  markdownlint-cli2@0.25.0` 0 issues; `python3 tools/ci_docs_links.py` 0 failures across
  743 links (two bot-blocked Ableton HTTP 403 warnings); `git diff --check` clean.

- 2026-12-31: **G20 Track B3 reverb fixture impulse response in headless REAPER.**
  `tests/fixtures/prompts/reverb-effect.txt` (`cathedral reverb, mix 35%`) ->
  `synth prompt` -> Faust 2.95.5 -> `faust2clap` -> `org.faust.reverb-effect`
  (sha256 `b8a51320…760f74`), then `reaper -renderproject` under Xvfb renders a
  synthetic impulse (one-sample 0.5 click, 48 kHz, 1 s) through it. New
  `tools/clap_reverb_check.py` accepts only a finite render with a measurable,
  decaying tail: wet tail RMS **−68.56 → −84.61 dBFS** (100–350 / 350–600 ms,
  16.05 dB decay; peak −9.76 → −94.67 dBFS across 100 ms windows), `passed: true`.
  The same check **rejects the bypassed render** (same FXCHAIN with REAPER's
  `BYPASS 1 0 0`; bit-identical to dry, tail at the −240 dBFS floor):
  `--expect-broken` → `rejected`. `tests/test_clap_host_matrix.sh` gains the
  `reverb_effect` row (`REQUIRE_REAPER=1` exits 0; reaper lowpass row −27.88 dB
  unchanged, drive row pass), and `tests/test_clap_host_matrix.py` 31/31 OK.
  Honest negatives recorded, not waived: B3.2 dspgate fails this build on
  `sweep: slope-break click -7.7 dB > -18` (the reverb rings after the sweep stops)
  and `dc: -57.57 dBFS > -60`; clap-validate fails the one-knob rule (mix only).
  So the fixture stays on `synth compile` as its CI lane does, not `synth run`.
  Receipt `receipts/2026-12-31-reverb-prompt-reaper-impulse.md`. Next: run the
  `synth-pipeline` `clap-host-matrix` lane on a PR head.
- 2026-12-31: **G20 Track B3 reverb fixture.**
  [`reverb-effect.txt`](tests/fixtures/prompts/reverb-effect.txt) drives
  `omarchy-studio synth prompt` → Faust → `faust2clap` in the plain and ASan + UBSan
  builds of the `prompt-effect` lane. Local reproduction of the workflow build and
  probe steps on Linux x86_64 (Faust 2.54.9 compiler, upstream 2.95.5 `faust2clap`
  and architecture, GCC 12.2, CLAP 1.2.11): `ctest` passed all 9 tests per build,
  including 6/6 fixture probes per lane. The headless host reported
  `reverb loaded and initialized; dry impulse passed through, wet tail peak after 100 ms: 0.0129144`
  in both lanes at 48 kHz / 64 frames. The mix state reloaded at 0.8 (default 0.35);
  substituting the drive bundle failed the tail check. `ldd` confirmed both
  `libasan` and `libubsan` on the instrumented reverb bundle; `test_studio_cli.sh`
  passed 327 checks. The [initial Arch CI run](https://github.com/joshuaswarren/omarchy-studio/actions/runs/53064510664)
  also passed 6/6 fixture probes in each lane, with a wet tail peak of 0.0131244.
  Next: verify CI and review on the updated [PR #139](https://github.com/joshuaswarren/omarchy-studio/pull/139) head.
  See [runbook §5](docs/b3-prompt-to-clap-runbook.md#5-adding-another-audio-effect-prompt-fixture).
- 2026-12-31: Mixdown + loudness gate for the headless podcast test. The multitrack test now
  mixes its two recorded tracks to one stereo master with the guide's exact command
  (`join` hard-panned, no gain) and meters the mixdown with `ffmpeg ebur128=peak=true`,
  asserting duration, 48 kHz stereo format, integrated loudness inside −8.0..−5.0 LUFS and
  true peak ≤ −4.0 dBTP — limits documented in the
  [music/podcast workflow guide](docs/music-podcast-workflow.md). New `--loud` negative
  control (+5.6 dB-hot tones; the per-track amplitude window scales with the generated
  amplitude) fails the loudness gate specifically: measured −0.80 LUFS / +0.60 dBTP against
  the window. Nominal mixdown measured −6.40 LUFS / −4.90 dBTP; receipt
  `receipts/2026-12-31-podcast-mixdown-loudness.md` (PipeWire 1.4.2, ffmpeg 5.1.9,
  pytest 5/5). `ffmpeg` joins the required tools, so hosts without it skip (exit 77).
- 2026-12-31: Track B3 drive-effect fixture loads in a real DAW, headless. The host
  matrix's REAPER offline render now also runs the drive-effect prompt fixture
  (`tests/fixtures/prompts/drive-effect.txt`, `warm tape drive 65%`): one 997 Hz /
  0.7 / 1 s input rendered four times under Xvfb — wet (plugin in the FX chain), dry
  (no plugin), missing (empty `CLAP_PATH` + cache-less config dir) and broken (the
  committed DC-bias sibling) — and `tools/clap_drive_check.py` accepts only a render
  that is finite, non-silent, not clipped, DC-clean and ≥ 0.3 dB from the dry render;
  both negative controls are `--expect-broken` so a scorer that stops measuring fails
  red. Skips stay skipped in the results JSON and `REQUIRE_REAPER=1` (CI) fails on
  skip as well as fail. Measured on REAPER v7.86 headless (Arch reaper 7.86-1): wet
  RMS −4.01 dBFS vs dry −6.11 dBFS (+2.10 dB through the drive), DC −168 dBFS;
  missing-plugin and broken controls rejected. Receipt
  [`receipts/2026-12-31-clap-host-drive-effect.md`](receipts/2026-12-31-clap-host-drive-effect.md);
  the probe keeps its own REAPER config dir because REAPER rewrites the CLAP scan
  cache with a section per `.clap` it finds, and hand-appended sections in a shared
  config dir duplicate those entries — the first render after the append loads nothing
  (a dry render that looks exactly like a missing plugin). Verified:
  `python3 tests/test_clap_host_matrix.py` 23/23 (scorer units + fixture/harness
  contract), `python3 tests/test_clap_host_load.py` 17/17, and the full harness with
  `REQUIRE_REAPER=1` exit 0 on the real toolchain. Exact next step: none for G20 host
  load — Bitwig/Ardour rows stay blocked/unsupported pending their own receipts.
- 2026-12-31: Track B3 prompt-fixture expansion documentation.
  [`docs/b3-prompt-to-clap-runbook.md`](docs/b3-prompt-to-clap-runbook.md) now has a short
  section walking through the three edit points for a new audio-effect fixture: the prompt
  fixture under `tests/fixtures/prompts/`, the plain and sanitizer build entries in the
  `prompt-effect` workflow lane, and the conditional `track_b3_effect_probe` ctest
  registrations. It uses the merged drive-effect fixture as the working template and records
  two boundary facts explicitly: the positive prompt payload is plain text rather than a
  parallel JSON manifest, and the cathedral-reverb prompt remains a fail-closed negative
  case until the prompt grammar grows reverb DSP support. Verified: pinned markdownlint
  0.25.0 reports 0 issues in 97 files; `python3 tools/ci_docs_links.py` reports 0 failures
  across 653 links (two bot-blocked Ableton HTTP 403 warnings). Exact next step for a real
  reverberation fixture: add grammar/DSP support first, then follow runbook section 5.
- 2026-12-31: Headless multitrack podcast recording test on PipeWire virtual sources.
  [`tools/pipe-audio/podcast_multitrack_test.py`](tools/pipe-audio/podcast_multitrack_test.py)
  creates two virtual `Audio/Source/Virtual` microphones on a private PipeWire daemon (1.4.x —
  the adapter that grew no ports on the lab's 0.3.65 build works here), feeds them distinct tones
  (440/997 Hz), records both simultaneously to separate 48 kHz mono tracks with every link
  explicit by port ID (`--target 0` — the antidote to the guide's autolink finding), and checks
  per-track content duration, own-tone amplitude, crosstalk and spectral purity. `--swap` and
  `--missing` negative controls exit non-zero; `--selftest` proves both. Measured receipt
  `receipts/2026-12-31-podcast-multitrack-virtual.md` (crosstalk −74 dB or better, pytest 4/4);
  linked from the [music/podcast workflow guide](docs/music-podcast-workflow.md). Docs lint/link
  gate (`docs-lint.yml`) passes.
- 2026-12-31: **G20 close-out audit** against `main` at `54af301`, extended to `1f67627`. Every PR below
  is merged on `main`:

  | Done-when item | Merged PRs |
  | :--- | :--- |
  | Ableton migration guide | [#79](https://github.com/joshuaswarren/omarchy-studio/pull/79) (guide), [#123](https://github.com/joshuaswarren/omarchy-studio/pull/123), [#129](https://github.com/joshuaswarren/omarchy-studio/pull/129) |
  | Bitwig PipeWire receipt | [#94](https://github.com/joshuaswarren/omarchy-studio/pull/94), [#114](https://github.com/joshuaswarren/omarchy-studio/pull/114) (consolidated) |
  | REAPER PipeWire receipt | [#82](https://github.com/joshuaswarren/omarchy-studio/pull/82), [#85](https://github.com/joshuaswarren/omarchy-studio/pull/85), [#114](https://github.com/joshuaswarren/omarchy-studio/pull/114), [#124](https://github.com/joshuaswarren/omarchy-studio/pull/124) |
  | Ardour PipeWire receipt | [#84](https://github.com/joshuaswarren/omarchy-studio/pull/84), [#86](https://github.com/joshuaswarren/omarchy-studio/pull/86), [#114](https://github.com/joshuaswarren/omarchy-studio/pull/114), [#126](https://github.com/joshuaswarren/omarchy-studio/pull/126) |
  | Track B3 prompt-to-CLAP builds/tests | [#76](https://github.com/joshuaswarren/omarchy-studio/pull/76), [#93](https://github.com/joshuaswarren/omarchy-studio/pull/93), [#117](https://github.com/joshuaswarren/omarchy-studio/pull/117), [#118](https://github.com/joshuaswarren/omarchy-studio/pull/118), [#120](https://github.com/joshuaswarren/omarchy-studio/pull/120), [#125](https://github.com/joshuaswarren/omarchy-studio/pull/125), [#132](https://github.com/joshuaswarren/omarchy-studio/pull/132), [#136](https://github.com/joshuaswarren/omarchy-studio/pull/136) |

  Two gaps, both filed and closed. [#131](https://github.com/joshuaswarren/omarchy-studio/issues/131):
  the Ardour 64-sample manifest listed `raw/00-setup.log`, which was never committed. The entry is
  removed and the receipt now says so; no measured number depends on it.
  [#135](https://github.com/joshuaswarren/omarchy-studio/issues/135): the `ear` `tap_live` tests
  failed intermittently with "Text file busy" and turned the pipeline red on `main` once; after
  [#136](https://github.com/joshuaswarren/omarchy-studio/pull/136) a stress run had 0 failures in
  47,463 iterations, against 127 in 65,160 before. The podcast multitrack test,
  [#134](https://github.com/joshuaswarren/omarchy-studio/pull/134), is extra G20 workflow coverage.
  Verified: Track B3 Release build and `ctest` 3/3 passed locally at `54af301`; CLAP workflows green
  on `main` ([scaffold after #132](https://github.com/joshuaswarren/omarchy-studio/actions/runs/53044117040),
  [pipeline after #136](https://github.com/joshuaswarren/omarchy-studio/actions/runs/53048414138));
  `sha256sum -c` passes for all 158 remaining entries. Gates A2.1, A2.3 and A5.2 stay open; they
  need a cabled interface. Next step: those physical-interface runs.
- 2026-12-31: **Goal G20 — verified complete.** The completion set is merged on `main`:
  - **Ableton migration — verified complete:** the migration guide's Latency Verification rows
    cite the merged evidence inline, and the docs lint/link gate keeps those citations truthful
    ([#129](https://github.com/joshuaswarren/omarchy-studio/pull/129)).
  - **Bitwig/REAPER/Ardour receipts — verified complete:** the consolidated matched-harness
    PipeWire Pro Audio latency receipt covers all three DAWs and preserves the software-path vs
    physical-interface boundary ([#114](https://github.com/joshuaswarren/omarchy-studio/pull/114)).
  - **Track B3 CLAP pipeline — verified complete:** the plugin unit/integration suite and the
    post-merge prompt-to-CLAP build/test receipt verify the pipeline end to end
    ([#117](https://github.com/joshuaswarren/omarchy-studio/pull/117),
    [#120](https://github.com/joshuaswarren/omarchy-studio/pull/120)).
  - The companion music/podcast workflow and OBS PipeWire-capture guidance completing the broader
    G20 workflow-documentation set is merged in
    [#127](https://github.com/joshuaswarren/omarchy-studio/pull/127).

  This closes G20's documentation and software-verification scope. It does not close the separate
  physical-interface/RT gates A2.1, A2.3 or A5.2, which remain open below. Verified:
  `npx --yes markdownlint-cli2@0.25.0 STATUS.md` 0 issues; `python3 tools/ci_docs_links.py`
  0 failures across 611 links (two bot-blocked Ableton HTTP 403 warnings); `git diff --check` clean.
- 2026-12-31: G20 — the Ableton Live migration guide's Latency Verification section now cites the
  merged evidence PRs inline: an **Evidence PR** column per DAW row —
  [#114](https://github.com/joshuaswarren/omarchy-studio/pull/114) (consolidated matched-harness
  receipt for Bitwig, REAPER and Ardour),
  [#124](https://github.com/joshuaswarren/omarchy-studio/pull/124) (REAPER headless
  second-host replication), [#126](https://github.com/joshuaswarren/omarchy-studio/pull/126)
  (Ardour 48 kHz / 32-sample in-graph run) — plus the Ardour 32-sample numbers (1.333 ms in-graph,
  13 / 6 / 42 xruns in three 8 s passes) next to the 64-frame 2.000 ms row, and a
  link to the 32-sample procedure in the reproduce paragraph. New docs CI gate:
  [.github/workflows/docs-lint.yml](.github/workflows/docs-lint.yml) runs pinned
  markdownlint-cli2 0.25.0 (config `.markdownlint-cli2.jsonc`) over every tracked Markdown file
  and `tools/ci_docs_links.py`, which resolves every relative link against the git index,
  validates heading anchors with GitHub slug rules, and probes every http(s) URL; dead links fail
  the job and bot-blocked hosts (403/429) warn only. The first check run found real breaks, all
  fixed in this PR: the music/podcast receipt cited three lab files that were never committed
  (`run.log`, `reaper-session.log`, `xrunc-record.log`) — its prose now cites the committed
  evidence directory and marks the xrun row script-gated — `README.md` pointed `.dawproject` at
  the dead `dawproject.org` (TLS handshake refused; now the official Bitwig repo), and the
  music/podcast receipt had two `../../` links escaping the repo. Whitespace-only markdownlint
  fixes across GATES/ROADMAP/STATUS/receipts (blank lines around headings and lists, table
  delimiter spacing). Verified: markdownlint 0 issues in 94 files; link check 0 failures across
  581 links (two Ableton help-center URLs report bot-blocked 403 warnings, treated as pass).
  No gate claims change. Next step: none for this work — the open work stays the cabled
  physical-interface runs recorded below.
- 2026-12-31: G20 / issue #13 — [PipeWire foundation assessment](docs/pro-audio/pipewire-foundation-assessment.md):
  PipeWire + WirePlumber is selected as the pro-audio foundation, a replacement audio server and a
  systemic ALSA redesign are rejected, and the decision is grounded in the merged REAPER/Ardour/Bitwig
  receipts (REAPER and Bitwig at the PipeWire graph floor, Ardour a constant +32 samples above it).
  The assessment is explicit that this is not gate completion: physical DAW cable RTL, the ten-minute
  live-input soak, first-run REAPER/Ardour seeding fixes, one user-facing interface picker, desktop +
  Bluetooth coexistence, hardware-control coverage, Ardour xruns, and automatic overdub compensation
  remain open. README and the roadmap link the decision. Verified: branch fast-forwarded to
  `origin/main` `47272a4` before editing; relative-link check over README, ROADMAP, and the assessment
  -> all links resolve; `git diff --check` clean; `.venv/bin/pytest --collect-only -q tests/
  --ignore tests/test_b22_ear_merge.py` -> 407 collected; `.venv/bin/pytest -q tests/test_daw_rtl.py`
  -> 18 passed, 2 subtests passed; independent reviewer returned PASS. Exact next step after merge:
  correct the first-run REAPER/Ardour backend seeding, then produce the cabled-interface A2/A5.2
  receipts on real studio hardware.
- 2026-12-31: G20 — the [music/podcast workflow guide](docs/music-podcast-workflow.md) gained an
  **OBS audio capture: PulseAudio vs PipeWire** section documenting the trade-off from issue #74:
  when OBS falls back to PulseAudio monitor capture (upstream default; the `pipewire-pulse` shim
  on PipeWire systems), the known artifact risk reported in the flagged thread, and the
  recommended PipeWire capture path (`obs-pipewire-audio-capture` + "Audio Output Capture
  (PipeWire)" source, verified with `pw-top`). Facts are grounded in the maintainer's issue-74
  check (OBS is not in `omarchy-studio-base`; PR #78 proposes the plugin as an `optdepend`,
  still open) plus the thread's sample-rate/xrun/rt-sched notes mapped onto the shipped drop-ins.
  The section landed inside the existing workflow guide (a parallel lane had already created it
  with a verified end-to-end podcast receipt), and the README link now mentions it. Doc-only
  change; no gate affected. Exact next step: land PR #78, then add a measured OBS capture receipt.
- 2026-12-31: Independent replication of the headless REAPER PipeWire software-path RTL
  measurement in [receipts/2026-12-31-reaper-pipewire-virtual-loopback-rtl.md](receipts/2026-12-31-reaper-pipewire-virtual-loopback-rtl.md),
  new host (AMD EPYC 7443P LXC, kernel 7.0.14-37-pve, PipeWire 1.4.2 / WirePlumber 0.5.8 from
  bookworm-backports, REAPER 7.86 headless). 48 runs at 48 kHz: the round trip is exactly one
  quantum at every size for both `vloop` and REAPER, `min == max` everywhere — 1.33 ms measured
  at 64 samples, 0.67 ms at 32, 21.33 ms at 1024 — confirming the 2026-12-27 receipt: REAPER's
  engine adds no buffering of its own to the live-input round trip. REAPER again reports 0/0
  device latency while the real round trip is one quantum. No gate closes: virtual loop, no
  interface, non-RT loaded container (8 `xrunc` xruns in REAPER's 60 s run at 64 samples, so
  A5.2 not met here). Harness note: pass `SIZES` explicitly — the shell default expands as one
  word and measures the whole list as a single run at the default quantum. Tests at the receipt
  commit: `test_reaper_rtl.sh` 30/30, `test_vloop.sh` 78/78, `test_xrunc.sh` 61/61. Receipt is
  linked from [docs/reaper-pro-audio-workflow.md](docs/reaper-pro-audio-workflow.md) (latency
  table row plus replication prose), [docs/bitwig-pipewire-latency.md](docs/bitwig-pipewire-latency.md)
  (loop-classes note), [docs/ableton-live-migration.md](docs/ableton-live-migration.md) (REAPER
  row in the Latency Verification table) and [receipts/README.md](receipts/README.md).

- 2026-12-31: G20 — new [Track B3 prompt-to-CLAP build & test runbook](docs/b3-prompt-to-clap-runbook.md):
  the exact `omarchy-studio synth prompt` / `synth run` commands from a text prompt to a gated,
  hash-bound `~/.clap` install, the one-command machine check (`bash tests/test_synth_pipeline.sh`),
  the scaffold cmake/ctest Release + ASan lanes, the CI gate path that validates the artifact
  (`.github/workflows/synth-pipeline.yml` jobs `pipeline` and `clap-host-matrix`; `track-b3.yml` for
  the plugin suite), and the passing PR #120 test evidence (pipeline run 52961927686, scaffold run
  52955590907, receipt `receipts/2026-12-31-g20-prompt-to-clap-post-118.md`). Docs-only: the
  synth-pipeline path-filter contract (`tests/test_clap_host_matrix.py`) is unchanged. Verified: every quoted command
  matches the `synth` usage strings in `packaging/omarchy-studio-base/omarchy-studio` and the
  assertions in `tests/test_synth_pipeline.sh`; all relative links in the runbook resolve; this link.
  No gate claims change. Exact next step: none for this doc — open work stays the squeal timeout
  and the physical-interface A2/A5.2 runs recorded below.
- 2026-12-31: G20 — the Ableton migration guide links each merged DAW workflow guide at the point
  of choice: a guide block after the target-DAW table and inline pointers from the per-DAW
  JACK-backend step ([Bitwig Studio on PipeWire](docs/bitwig-pipewire-latency.md),
  [REAPER pro audio workflow](docs/reaper-pro-audio-workflow.md),
  [Ardour pro audio workflow](docs/ardour-pro-audio-workflow.md)), so a migrating reader goes from
  "choose the target" straight to the receipt-cited day-to-day guide. Verified: branch
  fast-forwarded to origin/main `0b203dc` before editing; all three link targets exist under
  `docs/` and the relative links resolve from `docs/ableton-live-migration.md`. No gate claims
  change. Next step: none for this guide — the open work stays the 64-frame RT re-runs and the
  physical-interface gate recorded below.
- 2026-12-31: G20 — the Ableton-to-Linux migration doc cluster is merged and live on `main`:
  [docs/ableton-live-migration.md](docs/ableton-live-migration.md) (Live 11 feature mapping,
  Session View transfer routes, PipeWire setup; PR #107 named its Latency Verification section and
  points every DAW row at a measured `receipts/` receipt) plus the three per-DAW workflow guides it
  routes to, all confirmed present on `main` at `0b203dc`: the
  [Bitwig Studio on PipeWire guide](docs/bitwig-pipewire-latency.md) (PR #110, 1.333 ms at
  48 kHz/64, 0 xruns in nine passes), the [Ardour 9.10 pro audio guide](docs/ardour-pro-audio-workflow.md)
  (PR #111, 2.000 ms in-graph at 64/48k from the hardware-clocked receipt), and the
  [REAPER pro audio guide](docs/reaper-pro-audio-workflow.md) (PR #113, 2.667 ms at 48 kHz/64,
  0 xruns in 3 × 8 s); the range also landed the [music/podcast end-to-end guide](docs/music-podcast-workflow.md)
  (PR #112). README indexes the guides. Verified: a relative-link check over README and the five
  docs — every link resolves except three lab-log references (`run.log`, `reaper-session.log`,
  `xrunc-record.log`) that PR #112 cited but never committed, so `bash tests/test_workflow_e2e.sh`
  fails on `main` with "FAIL receipt evidence missing ..." for exactly those files (the remaining
  failures here cascade from this container's missing pipewire, not a repo defect). All guide
  citations stay software-path/in-graph; A2/A2.3 and the live A5.2 track soak stay open. Exact
  next step: recover the three lab logs from the 2026-12-30 session into
  `receipts/pipe-audio/workflow-48000-128/` — or reword the #112 guide/receipt to cite only
  committed evidence and update the test's file list — so `tests/test_workflow_e2e.sh` is green on
  `main`, then resume the guides' cabled-interface runs.
- 2026-12-31: G20 — live CLAP host load plus round-trip latency for Bitwig 6.0.11, REAPER 7.86 and
  Ardour 9.11 on one PipeWire 1.6.12 graph (`receipts/2026-12-31-clap-host-load.md`, scripts in
  `tools/clap-host-load/`). The same gated `.clap` cut a live 997 Hz tone by 27.94–27.95 dB in all three at
  1024 frames, against −27.94 dB for the plugin alone; Ardour only through a patched `clap-wrapper` VST3.
  Bitwig moves from blocked to pass (its headless CLI stays blocked). RTL: 2 quanta in Bitwig and REAPER,
  +32 samples in Ardour. All 64-frame runs and Bitwig at 128 FAIL on dropouts in the non-RT 2-vCPU container.
  Open: bypassing the shimmed plugin aborts Ardour. Verified: `python3 tests/test_clap_host_load.py` and
  `python3 tests/test_clap_host_matrix.py`, and one live run per DAW with the final `run.sh`, which ties the
  `maps.txt` evidence to the DAW's own process tree. Next step: repeat the 64-frame runs on a studio machine
  with RT scheduling and a class-compliant USB interface.
- 2026-12-30: G20 — one consolidated PipeWire Pro Audio latency receipt for all three DAWs
  (`receipts/2026-12-30-pipewire-daw-latency.md`): the matched `tools/pipe-audio/daw_rtl.py`
  virtual-loop series for REAPER 7.86, Ardour 7.3 and Bitwig 6.0.11 in one table (9
  configurations × 3 passes, all `ok`, 0 xruns: REAPER 2.667 ms at 48 kHz/64, Ardour 3.333 ms,
  Bitwig 1.333 ms; 128- and 44.1 kHz rows included), per-DAW environment matrix (hosts, kernels,
  PipeWire/DAW versions, measurement-tool commits), the REAPER 32–1024 headless quantum sweep,
  the M1 Max hardware-clocked Ardour leg, the Volt 276 physical-interface budget, and the honest
  gate reading — software path only, A2.1/A2.3/A5.2 not closed; the engines sit at the graph floor
  (REAPER and Bitwig exactly one quantum, Ardour one quantum + 32 samples). `receipts/README.md`
  indexes it first and lost a duplicated Bitwig bullet. Verified: `.venv/bin/pytest
  --collect-only -q tests/ --ignore tests/test_b22_ear_merge.py` 383 collected,
  `.venv/bin/pytest -q tests/test_daw_rtl.py` 18 passed + 2 subtests. Exact next step: the cabled
  A2/A5.2 run on a class-compliant USB interface through all three DAWs — the only thing these
  receipts still owe.

## Completed

- 2027-01-02: Track B3 drum-plate instrument verified in Bitwig Studio over PipeWire (PR #174):
  bit-for-bit reproducible fixture build, manual insert instantiates in BitwigPluginHost with the
  full parameter surface at factory defaults, note-on/note-off verified acoustically from the
  arrangement capture (two velocity-ordered strikes, clean ring-out), xruns=0 in 12 s of playback
  at 48 kHz/1024 (PipeWire 1.4.2, Bitwig 6.0.11). Saved-project parameter recall documented as not
  verifiable in this environment: demo mode cannot save, and Bitwig 6.0.11's DAWproject import
  silently drops third-party ClapPlugin devices (reproduced). Receipt:
  [receipts/2027-01-02-bitwig-track-b3-instrument.md](receipts/2027-01-02-bitwig-track-b3-instrument.md).

- 2027-01-01 (PR #165): Studio host default-boot verification (G04): new runbook
  [docs/default-boot-verification.md](docs/default-boot-verification.md) plus receipt
  [receipts/2027-01-01-m5-default-boot-verification.md](receipts/2027-01-01-m5-default-boot-verification.md).
  On a fresh unattended boot `c1a8b724` of the studio host (pinned default set: `boot.bin`
  `d23d2342…`, kernel `7.3.0-k114c-ARCH-m5-3in1r2`, DT `k1152.dtb` `e55f1ada…`), read-only
  SSH checks confirmed StudioDisplay 5120x2880@60 active in Hyprland on `card2-DP-7`
  (Thunderbolt device `1-701` "Studio Display", USB hub present), Wi-Fi connected (−41 dBm,
  gateway RTT 9.6 ms), and wired `enP1p7s0` up at 10 Gbit/s full duplex holding the default
  route (gateway RTT 0.13 ms) — all PASS on one boot id. Wired interface names move with the
  adapter (`enu1` → `enP1p7s0`), so the runbook matches on the wired subnet, never one name.
  Next: re-run the runbook after any kernel/DT bump; sleep/resume, Studio Display on the other
  USB-C ports, and HDR stay out of scope.

- 2026-12-31: Squeal CI pin moved from stable `squeal--v0.1.812` to the fleet beta
  `squeal--v0.2.0-beta.265` (upstream commit `086b7e19`, prerelease published
  2026-12-31T23:05Z; upstream's notes say stable stays on 0.1.812). The only two pin sites are
  `tools/ci-squeal-install.sh` (archive URL, unpack dir, `--version` gate) and
  `SQUEAL_PIN_SHA256` in `.github/workflows/squeal-share.yml`. Verified: the old pin's hash
  `b9c87af1…` reproduced first as a methodology check; the new source archive hashed
  `b9db7c723dd6f49a408eeb1c8bde285d344c1a12326ef4d56aa896479745d91d` identically on two
  independent downloads (upstream publishes digests only for its platform tarballs, not the
  source archive, so this pin is computed here and anchored to the commit SHA). The edited
  installer run as CI runs it: `squeal.tar.gz: OK`, `0.2.0-beta.265`, rc=0 in 20 s; a zeroed
  checksum fails closed (rc=1, nothing written to `GITHUB_ENV`). CLI surface unchanged:
  `--help` is 409 lines on both versions with the same command set and signatures for
  `start`/`stop`/`run`/`export`/`ci`. Smoke-job steps locally: 382 tests collected, daemon
  `start`/`stop` rc=0, `tests/test_daw_rtl.py` 18 passed. Publish-job path locally without
  `ci publish`: `run pytest --wait` 395 passed / 7 skipped / 0 known failures over 20 test
  files, `export` 20 files / 402 results, and the beta read main's stable-exported
  `refs/squeal` baseline (CI run 52836402223). Exact next step: the rest of the fleet still
  pins `b9c87af1…` — `gh search code` lists SelfForge-Toolkit, coreglass, darkhorse, metal2vk,
  neuralsplice, omarchy-apple-dev, omarchy-cluster and omarchy-mlx — each needs the same tag
  and checksum for the coordinated rollout.
- 2026-12-31: PR #89 review hardening for G26 screen OCR: corrected macOS detection (`sys.platform`), Vision fast mode (`recognitionLevel = 1`), the emitted JXA newline escape, capture-backend availability fallback, `--image`/`--out` validation, and temporary-file cleanup; added five unit regression tests. Validated fixture OCR with tesseract 5.3.0 (`python3 tests/test_g26_eye.py`: 7 tests OK, live capture skipped headless; pytest 6 passed/1 skipped) plus clean Node syntax/Ruff/diff checks. The M1/M2 Vision measurement is still owed and gate G26 remains unchecked.
- 2026-12-31: [Ardour PipeWire 32-sample receipt](receipts/ardour-pipewire-latency.md):
  Ardour 9.10 on PipeWire-JACK 1.6.12, MacBook Pro 16-inch M1 Max built-in J316 codec,
  hardware-clocked graph, `clock.force-rate 48000` and forced 32-sample quantum
  (`benchmarks/rtl/loopback.sh pw`, 3 × 8 s): in-graph round trip **64.000 frames = 1.333 ms**
  in all three passes (quantum + Ardour's constant 32 frames, worst reading 64.002), with
  61 JACK xruns across the passes (13 / 6 / 42; the codec's playback period is 128 frames).
  `qpwgraph` screenshot of the live route, timestamped log and raw output committed; linked
  from [the Ardour guide](docs/ardour-pipewire-latency.md) and [receipts index](receipts/README.md).
  In-graph/software only — no physical RTL, audible dropouts unassessed; A2.1/A2.3 stay open.
- 2026-12-31: Track B3 CLAP plugin unit + integration test suite (goal G20): the scaffold gained
  its first real knob — `prompt_dsp.h` now owns the prompt-generated region (Gain, linear
  0.0–4.0, default 1.0) with sample-accurate `CLAP_EVENT_PARAM_VALUE` automation, a params
  extension (`count`/`get_info`/`get_value`/`value_to_text`/`text_to_value`/`flush`), and
  `reset()` preserving parameter values per the CLAP contract. `param_unit` tests the header
  without a host (934 checks: knob-table metadata, clamp/parse/format round-trips, per-sample
  math, event-ordered block rendering, undersized-event rejection); `integration_host` dlopens
  the built `.clap` and asserts the G20 contract with hardcoded expectations that cannot drift
  in lockstep with the header: no crash across the full lifecycle (hostile creation paths,
  broken output descriptors, zero-frame blocks, unknown/wrong-space/undersized events, null
  input rendering silence), parameter count 1 plus min/max/default/name/flags metadata, and
  exact audio output for power-of-two gains including mid-block automation splits.
  `prompt_dsp::dispatchEvent` centralizes hostile-event validation: only `header->size` bytes
  are valid memory for an event, so undersized payloads are never cast or read past their
  declared extent — added after exact-head independent review flagged the out-of-bounds read.
  New `plugin-test-suite` job in `.github/workflows/track-b3.yml` runs the suite in a Release
  build and again under ASan+UBSan (`-DTRACK_B3_SANITIZERS=ON`, findings fatal, leak detection
  on). Negative controls: mutating the default gain to 0.5 fails the integration host, and
  removing the payload-size gate fails both suites; reverting restores green. Verified on
  x86_64, Debian 12, GCC 12.2.0, CMake 3.25.1: `ctest` 3/3 passed in both lanes —
  `param_unit` 934/934, `host_smoke` ok, `b3-integration: PASS (1300 checks)`.
  Exact next step: when the generator fills the DSP seam, new knobs land in `prompt_dsp.h` plus
  hardcoded expectations in `integration_host.cpp` in the same change.
- 2026-12-31: Track B3 sanitizer lane pinned to ASLR-off (PR #118): `plugins/track-b3/CMakeLists.txt`
  probes `setarch -R true` at configure time and launches `param_unit`, `host_smoke` and
  `integration_host` through it when the probe works, because GCC ASan maps its shadow at a fixed
  offset and high-entropy ASLR segfaults instrumented binaries before `main()` (measured on this
  host, Debian 12 / GCC 12.2.0: `track_b3_param_unit` dies 15/60 runs unpinned, 0/60 pinned).
  Review follow-up: configure now states which path it took — `STATUS` when pinned, `WARNING` when
  the probe fails or `setarch` is missing — so a sanitizer lane that goes flaky again is
  diagnosable from the build log instead of looking like a plugin bug. Verified: sanitizer lane
  `ctest --repeat until-fail:20` 3/3, Release lane 3/3 with no launcher in `CTestTestfile.cmake`,
  and both fallback paths exercised (failing probe, no `setarch`). CI runs this lane in the
  `plugin-test-suite` job of `.github/workflows/track-b3.yml`; run 52944138536 on `1702c66` logged
  `sanitizer tests pinned with '/usr/bin/setarch -R' (ASLR off)` and passed 3/3. Merged as `2d55ae3`;
  the `main` push run 52955590907 logged the same pinned line and passed 3/3. Exact next step: none
  for this lane.
- 2026-12-31: Prompt-to-CLAP build and tests pass after the #118 merge (goal G20,
  [receipt](receipts/2026-12-31-g20-prompt-to-clap-post-118.md)). #118 started no pipeline run because
  `plugins/track-b3/**` is outside that workflow's path filter, so PR #120 ran it on `main` at `0a08548`
  plus a new `workflow_dispatch` trigger:
  [run 52960646780](https://github.com/joshuaswarren/omarchy-studio/actions/runs/52960646780) passed
  `test_synth_pipeline` 18/18, the six other shell suites, `ear` 211/211 (1 ignored) and the REAPER offline
  render (27.88 dB RMS below the input). The plugin suite passed 3/3 in Release and ASan+UBSan on `2d55ae3`
  ([run 52955590907](https://github.com/joshuaswarren/omarchy-studio/actions/runs/52955590907)).
  Merged as `e6a0e2f`; the `main` push run
  [run 52962381718](https://github.com/joshuaswarren/omarchy-studio/actions/runs/52962381718) passed both
  jobs on `e6a0e2f` (`test_synth_pipeline` 18/18 and the CLAP host matrix), so the prompt-to-CLAP pipeline
  is operational on `main`. The `Squeal CI share` deadline issue is addressed separately
  in the PR #155 entry above.
- 2026-12-31: G14 Coreglass coverage audit of the five target repos (coreglass, omarchy-ane,
  omarchy-mlx, neuralsplice, SelfForge-Toolkit) plus omarchy-studio
  ([receipt](receipts/2026-12-31-g14-spec-bundle-coverage.md), with a passing spec-gate job for
  each). No bundle is missing or stale on any `main`; four gaps were fixed in neuralsplice #634,
  omarchy-ane #1136, omarchy-mlx #3209 and SelfForge-Toolkit #629. Enforcement stays open:
  neuralsplice, coreglass and omarchy-studio have no required checks, omarchy-ane requires one of
  three, and 168 of 200 open PRs have not run every current gate. Exact
  next step: require the gates listed in the receipt by name on each repo's `main`, then rerun the
  open-PR count.
- 2026-12-30: [REAPER pro audio workflow guide](docs/reaper-pro-audio-workflow.md), citing the
  verified 2.667 ms software-path receipt (48 kHz / 64 frames, 0 xruns in 3 × 8 s). New
  [setup checks](receipts/2026-12-30-reaper-setup-verification.md) on a virtual loop: the drop-in
  gives REAPER 64 samples on PipeWire 1.4.2 from `jack.conf.d` (the 2026-12-27 receipt had tested
  `pipewire.conf.d`); `linux_audio_mode=0` is JACK in REAPER 7.86 and `2` is Dummy Audio; overdubs
  land late by the loop latency until the input offset is set. No A2/A5 gate claimed.
  Exact next step: change the first-run seeder and `tests/test_first_run.sh` from
  `linux_audio_mode=2` to `0` (A5.1), then run the REAPER cable procedure on a real interface.
- 2026-12-31: G20 gate closed — the prompt-to-CLAP filters and the plugin build/tests are verified
  green on main at `d21b406` (PR #105). `Prompt-to-CLAP pipeline` now runs `REQUIRE_REAPER=1`, so a
  CI run that cannot render through REAPER fails instead of recording `skipped`, and the contract
  test parses each event's own `paths:` block against the files the jobs read instead of counting
  occurrences. Proof both ways: swapping main @ `1a64876`'s filter back in makes
  `python3 tests/test_clap_host_matrix.py` fail 3/13 naming exactly the four missing inputs, and a
  throwaway doc-only change (closed PR #108) started the gate and passed it. [Run
  52872923309](https://github.com/joshuaswarren/omarchy-studio/actions/runs/52872923309) on main:
  `pipeline` and `clap-host-matrix` SUCCESS, 18 pipeline / 629 shell / 211 Rust checks passed,
  REAPER status `pass` at −27.88 dB with `rms_delta_db` and exit 0 in the uploaded JSON; a re-run of
  the same run was green again. [Scaffold run
  51879692330](https://github.com/joshuaswarren/omarchy-studio/actions/runs/51879692330) rebuilt the
  plugin and passed `host_smoke` 1/1 at a commit byte-identical to main for `plugins/track-b3/**`.
  Receipt: [`receipts/2026-12-31-g20-clap-ci-gate.md`](receipts/2026-12-31-g20-clap-ci-gate.md).
  Next: Bitwig/Ardour rows stay as they are until upstream provides a working headless host path.
- 2026-12-30: G20 CI verification: both prompt-to-CLAP event filters now include the runbook,
  both host matrix files and the REAPER receipt read by `tests/test_clap_host_matrix.py`.
  CI requires a passing REAPER render; a missing probe still records `skipped` locally.
  `python3 tests/test_clap_host_matrix.py` 13/13 OK after reproducing both missing path sets
  and the false green on a missing host. `ctest --repeat until-fail:10` passed all ten scaffold
  host loads. Verified [PR](https://github.com/joshuaswarren/omarchy-studio/actions/runs/52835391528)
  and [main](https://github.com/joshuaswarren/omarchy-studio/actions/runs/52836402312) logs:
  18 pipeline, 629 shell and 211 Rust checks passed, REAPER processed audio in both.
  [Scaffold CI](https://github.com/joshuaswarren/omarchy-studio/actions/runs/51879692330) built
  the plugin and passed `host_smoke` 1/1. Next: verify the stricter host check on PR and main
  in `clap-host-matrix` alongside `pipeline` before treating the new gate as green. Done in the
  2026-12-31 entry above.
- 2026-12-30: Published the generated G20 CLAP binary and raw host-load evidence in
  [`receipts/2026-12-30-g20-clap-binary/`](receipts/2026-12-30-g20-clap-binary/) with the
  summary receipt [`receipts/2026-12-30-g20-clap-binary.md`](receipts/2026-12-30-g20-clap-binary.md).
  Prompt `lowpass at 2.5 khz with resonance 0.8` -> Faust 2.95.5 -> native x86_64
  `g20sine.clap` (`16fbf227…e9112c20`) -> dspgate PASS (0 invalid samples, DC −93.62 dBFS,
  mean CPU 0.19%) -> gated install -> REAPER 7.86 live insertion. In REAPER, a 441 Hz sine
  burst ran at both 44.1 kHz and a literal 441 kHz device rate: 9/9 returns, 0 misses, 0 xruns
  in 12 s, 0 PipeWire node ERRs, empty REAPER/PipeWire stderr, and `/proc/<pid>/maps` proof that
  the gated `.clap` itself was loaded. Scope remains software-loop host verification at quantum
  8192 on a shared non-RT container, not a physical-interface or 64-frame gate. Landed via
  [PR #106](https://github.com/joshuaswarren/omarchy-studio/pull/106) from `g20/clap-binary-hostload`.
- 2026-12-30: Tightened the [Latency Verification](docs/ableton-live-migration.md#latency-verification)
  section of the Ableton migration guide: renamed it from "Verified latency evidence", and pointed
  the Ardour row at the measured [`receipts/2026-12-27-ardour-pipewire-64.md`](receipts/2026-12-27-ardour-pipewire-64.md)
  receipt (M1 Max, 2.000 ms in-graph, quantum + 32 samples) instead of only the analysis doc, so all
  three DAW rows now link receipts from `receipts/`. Added the Ardour virtual-loopback receipt link
  to the reproduce paragraph. Docs-only; no external links in the section and all 11 links resolve.
- 2026-12-30: [Bitwig Studio on PipeWire workflow guide](docs/bitwig-pipewire-latency.md) — the
  per-DAW sibling of the REAPER and Ardour guides: setup steps for Bitwig 6 on PipeWire-JACK
  (force the clock before launching — the measured 6.0.11 engine resolves block size `auto` once
  at startup, so relaunch per rate/quantum pair — Settings → Audio → JACK device selection, the
  armed input-monitored dry track), safe virtual-loopback and cabled routes, the exact
  `tools/pipe-audio/daw_rtl.py` invocations, and the measured table cited from the verified
  input-monitor round-trip receipt [`receipts/2026-12-29-bitwig-pipewire-latency.md`](receipts/2026-12-29-bitwig-pipewire-latency.md)
  (PR #94): 1.333 ms at 48 kHz / 64 frames, 2.667 ms at 48 kHz / 128, 2.902 ms at 44.1 kHz / 128,
  0 xruns in all nine passes — software path only, physical A2/A2.3 and live A5.2 stay open for
  Bitwig. Cross-linked from README, the Ableton migration guide (which pointed at "the Bitwig
  procedure embedded in its receipt"), the verification-matrix Reproduce list, and the receipts
  README (Bitwig line now matches the REAPER/Ardour setup-and-cable format). Verification:
  markdown link check over the guide and the four edited files, 0 broken local links.
  Exact next step: run the guide's cable procedure on a real interface to move Bitwig's row
  from software-path to physical RTL evidence.
- 2026-12-30: [Ardour 9.10 pro audio workflow guide](docs/ardour-pro-audio-workflow.md): the
  day-to-day half of the Ardour receipts. Verified setup steps for getting Ardour onto the
  `JACK/Pipewire` backend (the five source-traced Ardour 9.10 backend behaviors; seed
  `receipts/2026-12-27-ardour-pipewire-64/ardour-config-as-seeded/` because the first-run
  seeder's `audio-backend=JACK` write is inert), session/monitoring/quantum practice, and a
  measured baseline quoted only from the hardware-clocked receipt: **2.000 ms in-graph at
  64/48k (quantum + 32 samples)**, 13–15 xruns/60 s on the built-in J316 codec (run **128**
  there: 3.333 ms, 3/60 s), K1/S1 PASS, K2–K4 FAIL, physical RTL (A2.3) and the A5.2 track
  soak still open. Links the condensed receipt, the raw-artifact summary and PR #86;
  cross-linked from the README index, `receipts/README.md`, the verification matrix and the
  Ardour cable procedure. Verified this session: relative-link check across the five touched
  docs, `python3 tests/test_clap_host_matrix.py` 13/13 OK, distinct-model review PASS on the
  exact head. Exact next step: re-measure Ardour at 64 samples on a class-compliant USB
  interface to attack the open K3/K4 xrun bars with the cable procedure.
- 2026-12-30: Music/podcast workflow guide with a measured end-to-end run:
  [docs/music-podcast-workflow.md](docs/music-podcast-workflow.md) +
  [receipt](receipts/2026-12-30-music-podcast-pipewire-workflow.md). A real REAPER 7.86 on
  PipeWire-JACK (private 0.3.65 graph + WirePlumber 0.4.13, 48 kHz / 128 frames forced,
  `tools/pipe-audio/workflow_e2e.sh`) captured a two-voice call through a PipeWire bus with
  `pw-record` (level/frequency measured back at unity), recorded two armed tracks with
  `xruns=0`, mixed with a -3/+3 dB pan split that measured -3.02/+2.99 dB in the render,
  rendered 24-bit WAV offline, and produced a decode-identical FLAC plus a 192k MP3. Raw
  evidence in `receipts/pipe-audio/workflow-48000-128/` (run log, graph snapshots, saved
  `.RPP`, per-phase verdicts). Two findings documented: `pw-record --target` does not win on
  WirePlumber 0.4 (capture streams link to the default sink's monitor - wire monitors
  explicitly), and headless REAPER blocked on the "Files recorded" modal after a stop, fixed
  by teaching `benchmarks/rtl/reaper/headless-swell-autoclick.patch` its "Save All" button
  (no prior receipt used transport record, which is why it surfaced here). Static contract
  test: `bash tests/test_workflow_e2e.sh` 36/36. Lab is container-grade, no `/dev/snd`: no
  A2/A5 hardware gate claimed; the cabled-interface procedure stays in the latency guides.
- 2026-12-31: Track B3 audio-effect prompt fixture generated in CI and gated under ctest (G20):
  `tests/fixtures/prompts/drive-effect.txt` (`warm tape drive 65%`) is a stereo waveshaper
  drive — a different effect type than the low-pass filter the pipeline shell suite covers end
  to end and the gain knob the ctest scaffold suite covers. The `prompt-effect` lane of
  `.github/workflows/track-b3.yml` (Arch container) regenerates the Faust source from the
  prompt with `omarchy-studio synth prompt`, builds it and its deliberately broken sibling
  with the real `faust2clap`, and runs the new ctest probe
  `plugins/track-b3/effect_probe.cpp` — a plain Release pass, then again with plugin and probe
  both built under ASan + UBSan (the lane verifies libasan/libubsan are linked into every
  bundle, so instrumentation is proven, not assumed). The probe asserts: processed output
  departs from the 750 Hz input as the `drive` parameter specifies (mean abs diff small at
  drive 0, large at drive 100, finite, no collapse, silence in gives silence out), `drive`
  state survives save/reload into a fresh instance (`CLAP_EXT_STATE` roundtrip), and two
  deliberately broken fixtures fail the same probe under positive negative controls: the
  +0.05 DC bias sibling is rejected at the silence stage and the inverted-control sibling
  (full distortion at drive 0 — a disconnected knob is impossible here because Faust
  dead-code-eliminates unused hslider controls) at the parameter-following stage — `expect-broken` mode counts a rejection
  only when the plugin is structurally the right effect and the measurement stages bite, so a
  wrong path or probe crash cannot pass vacuously. CI evidence linked from the PR body.
- 2026-12-30: End-to-end [prompt-to-CLAP pipeline runbook](docs/prompt-to-clap-pipeline.md):
  one linear recipe from prompt -> Faust -> the real `faust2clap --no-install` argv -> B3.2
  gate/hash binding -> installed `.clap` -> host-load verification at 64/48 kHz with the
  `xrunc` 60-second zero-xrun plus audible-tone check. REAPER is the native PASS path; Bitwig
  instructions use the interactive host because its headless CLI is blocked; the Ardour section
  offers an explicitly non-native `clap-wrapper` VST3 shim because Ardour has no CLAP plugin type.
  The compatibility matrix boundaries are unchanged and cross-link the runbook; README and the
  Ableton migration guide link it. Contract verification: `python3 tests/test_clap_host_matrix.py`
  12/12 OK. The pinned `clap-wrapper` v0.18.0 CMake invocation was also build-checked with CMake
  4.5.2 through `Release/g20low.vst3/Contents/x86_64-linux/g20low.so`, receipt
  `receipts/2026-12-30-clap-wrapper-build.md`; no plugin instantiation or Ardour load is claimed.
  Exact next step: collect interactive Bitwig and shimmed-Ardour receipts before changing either row.
- 2026-12-30: Prompt-to-CLAP CI gate (`.github/workflows/synth-pipeline.yml`, from #93) now also
  triggers on `synth/**` and `tools/clap_tone.py`, which its suites run but its path filter missed.
  Verified: `python3 tests/test_clap_host_matrix.py` fails without the paths, 11/11 pass with them.
- 2026-12-30: CLAP host-compatibility matrix + integration harness for the prompt-to-CLAP plugin
  (`docs/pro-audio/clap-host-compatibility.md` + machine rows in `clap-host-compatibility.json`).
  Verified this session: REAPER 7.86 offline-renders a prompt-built 200 Hz lowpass under
  `tests/test_clap_host_matrix.sh` and the 997 Hz test tone comes out **−27.88 dB RMS**
  (`tools/clap_tone.py compare`, input −15.05 dB) — a real load+process pass with committed
  receipt `receipts/2026-12-30-clap-host-matrix.md`, joining the live hot-load receipt from
  2026-12-29. Bitwig's headless `PluginHost` CLI is **blocked** upstream: it passes
  `create_plugin` an empty id and crashes before `process()` (6.0.11 and 5.3.13, reproduced with
  upstream's own template plugin); no Studio CLI render path exists to substitute. Ardour is
  **unsupported** as a CLAP host (source `PluginType` enum, nightly 9.11.90 bundle and package
  strings; headless Lua/LV2 works, so the harness adopts it the moment upstream adds CLAP).
  The harness refuses to call a dry render a pass (REAPER exits 0 with a missing plugin), and
  `python3 tests/test_clap_host_matrix.py` keeps document, JSON, and CI wiring in sync.
  New `clap-host-matrix` CI job in `.github/workflows/synth-pipeline.yml` builds the prompt
  plugin on Arch with the real REAPER package and uploads `build/clap-host-results.json`.
  Gate B3.1 evidence stays on the REAPER receipts; Bitwig/Ardour rows stay honest until the
  hosts gain a testable path. The README now links the matrix, and unprobed Bitwig rows
  report `skipped` rather than borrowing the committed blocker. The REAPER verdict now also
  rejects silent renders instead of reading them as infinite attenuation. Branch verification:
  `python3 tests/test_clap_host_matrix.py` 10/10 OK, `pytest -q
  tests/test_clap_host_matrix.py` 10/10 passed, workflow YAML parsed, the shell harness wrote
  valid JSON with unavailable probes skipped, and the local Bitwig 6.0.11 CLI reproduced
  `blocked` against a valid fixture CLAP. GitHub PR #100 run `52766777179` then went green:
  `pipeline` and `clap-host-matrix` SUCCESS, with the uploaded CI JSON showing REAPER PASS at
  −27.88 dB RMS, Bitwig skipped because the proprietary host is not in the CI image, and
  Ardour unsupported. Exact next step: upgrade the Bitwig row only after upstream provides a
  working headless render/plugin-test path, and the Ardour row only after upstream adds a
  native CLAP plugin type.
- 2026-12-29: Expanded the [Ableton Live 11 migration guide](docs/ableton-live-migration.md)
  into a migration decision document: Bitwig/REAPER/Ardour feature matrix (including Session View,
  comping, warping, Max for Live, Push/control surfaces, video and plugin-format limits), exact
  PipeWire Pro Audio setup commands, and links to the measured Bitwig/REAPER/Ardour and Volt 276
  latency receipts with software-path vs physical-loop scope explicit. For #75, checked the
  [Session View routes](docs/ableton-live-migration.md#pick-a-transfer-route) against the Live 11,
  Bitwig and Ardour manuals. Markdown link check: no broken local links. Before moving a whole
  Set, compare a scene transition or the aligned stems against Live. No release gates changed.
- 2026-12-29: Single Pro Audio verification matrix at
  [`docs/pro-audio/verification-matrix.md`](docs/pro-audio/verification-matrix.md) integrating the
  three merged DAW receipts: REAPER 7.86 (PR #87, exactly one quantum at 32–1024, zero added
  buffering), Ardour 9.10 (PR #86, quantum + 32-sample constant, 2.000 ms at 64/48k, xrun bars
  open), Bitwig Studio 6.0.11 (PR #94, exactly one graph cycle, 0 xruns). Matrix is explicit that
  every row is software-path only — no physical gate (A2.1/A2.3/A5.2) is claimed. Linked from the
  README repository layout.
- 2026-12-29: Track B3 prompt-to-CLAP pipeline runs end to end on the real toolchain (PR #93):
  `omarchy-studio synth prompt "<text>" <out.dsp>` turns a prompt into Faust (lowpass, highpass,
  peak, drive + mix, one hslider per knob, an output floor that keeps IIR tails out of the
  subnormal range), `synth compile` drives faust2clap 2.95.5 with `--no-install` and relocates
  its `<name>-clap/build/<name>.clap`, and `synth run` builds, renders, gates (B3.2 PASS) and
  installs. `tests/test_synth_pipeline.sh` reloads the installed `.clap` in the host and measures
  the cutoff knob (-31.71 dBFS at 200 Hz vs -3.92 dBFS at 20 kHz on a 997 Hz tone); the same
  filter without the floor fails the gate. CI runs it on Arch with faust, clap and rust, plus the
  six shell suites that skip without CLAP headers and cargo. Receipt
  `receipts/2026-12-29-prompt-to-clap-pipeline.md`.
- 2026-12-29: [B3.1/B3.2 live DAW receipt](receipts/2026-12-29-prompt-clap-reaper.md):
  REAPER 7.86 inserted the gated prompt-generated Faust lowpass during playback. At 48 kHz /
  8192, measured software RTL was 170.667 ms dry, 170.750 ms enabled and 170.667 ms bypassed,
  9/9 bursts, zero PipeWire ERR and zero JACK xruns. `bash tests/test_synth_pipeline.sh` 18/18;
  `bash tests/test_reaper_rtl.sh` 30/30. Smaller buffers showed errors on this shared host.
  Next: repeat at 64 frames on an RT studio host with a cabled interface; no physical gate claimed.
- 2026-12-29: Bitwig Studio PipeWire input-monitor round-trip measured on the virtual loopback
  (PR pending): Bitwig 6.0.11 under pipewire-jack 1.4.2-1~bpo12+1 in the Debian 12 container lab,
  private daemon without WirePlumber, loopback `jack_delay:out → Bitwig:in1 → armed mono monitor
  → master → TestLoop:playback_FL → monitor_FL → jack_delay:in`. `daw_rtl.py --runs 3 --secs 8`
  read ok on all nine passes with zero xruns: 2.667 ms at 48 kHz/128, 1.333 ms at 48 kHz/64
  (gate A2.3 PASS), 2.902 ms at 44.1 kHz/128 — one graph cycle per route. Bitwig's engine
  resolves block-size `auto` only at launch, so each pair ran after a clock-forced relaunch.
  Receipt `receipts/2026-12-29-bitwig-pipewire-latency.md`; physical RTL and audible dropouts
  were not assessed.
- 2026-12-29: G26 replays two recorded 1920×1080 terminal frames through local
  Tesseract and `omarchy-studio quantum profile`. `python3 tests/test_screen_to_action.py -v`
  passed all 5 checks, including denial of a child socket attempt.
  [CI run 52488705691](https://github.com/joshuaswarren/omarchy-studio/actions/runs/52488705691)
  ran `python3 benchmarks/screen_to_action.py` and uploaded the [JSON receipt](receipts/2026-12-29-screen-to-action.json)
  with zero network calls. Capture measures PNG replay and dispatch ends at the local
  metadata sink, not a live compositor or PipeWire graph. Next: download the fresh
  `screen-to-action` artifact on any PR to inspect phase timings for that revision.
- 2026-12-29: `coreglass-spec-gate` runs on every pull request against Coreglass v1
  `276166bddf85`. Each tracked GPU or ANE kernel needs a sibling `<source>.coreglass.json`
  with the source SHA-256. ANE programs (`.mil`, `.ane`, `.hwx`, `.anec`, `.anep`) require
  `NUM-ULP-ACCURACY`, `ANE-TM-TIMEOUT-RANGE` and `ANE-TM-HEADROOM`. Local checks:
  `actionlint` clean; `python3.12 -m pytest -q tests/test_ci_coreglass_specs.py` with
  `COREGLASS_CHECKOUT` at the pin: 55 passed. The CLI checked 64 invariants, rejected
  11 planted violations and exited 1 on missing or stale CUDA and MIL evidence.
  No kernels ship yet. Next: commit measured evidence with the first kernel and
  check its observations in the CI report.
- 2026-12-29: Added the [Ableton Live 11 migration guide](docs/ableton-live-migration.md) covering track mapping, automation export/handoff, and the Track B3 prompt-to-native-CLAP pipeline. Linked it from `README.md` and `docs/ROADMAP.md`; docs-only, no gates changed.
- 2026-12-27: Added the condensed [REAPER PipeWire low-latency receipt](docs/pro-audio/reaper-pipewire-receipt.md): explicit measurement method, tested host/software versions, raw-evidence links, and a < 6.5 ms / zero-xrun pass-fail rule. It records the virtual 48 kHz / 64-frame control as a software-only pass (2.667 ms) and leaves the physical interface gate unclaimed.
- 2026-12-26: Added the [REAPER PipeWire guide](docs/reaper-pipewire-latency.md) and [measured virtual-loop receipt](receipts/2026-12-26-reaper-pipewire-latency.md). `daw_rtl.py --runs 3 --secs 8` through REAPER 7.86: 5.333 → 2.667 ms at 48 kHz (128 → 64 frames), 5.805 ms at 44.1 kHz / 128, zero counted xruns. Verified all nine rows against JSON and replayed the scorer. No hardware gate changed. Next: check the seeder's Dummy Audio selection on stock Omarchy and repeat through a cabled USB interface at 48 kHz / 64 and 32 frames.
- 2026-12-26: Added the Bitwig Studio PipeWire latency receipt template and measurement log (`receipts/2026-12-26-bitwig-pipewire-latency-template.md`) for `tools/pipe-audio/daw_rtl.py`; its 44.1 kHz / 128-sample row is explicitly a formatting example, not hardware evidence.
- 2026-12-26: Added separate REAPER and Ardour PipeWire-JACK latency receipt templates (`receipts/2026-12-26-reaper-pipewire-latency-template.md`, `receipts/2026-12-26-ardour-pipewire-latency-template.md`) with required hardware/version context, exact-command capture, measurement-log rows for sample rate, buffer/quantum, measured loopback RTL, dropout observations, xruns, and one completed format-example row per DAW. The examples are explicitly not hardware or DAW gate evidence.
- 2026-12-27: G26 screen capture + OCR pipeline (`eye/omarchy_studio_eye.py`, receipt `receipts/2026-12-27-g26-eye-ocr.md`): one `snap` command returns `text` + UTC `timestamp` + `elapsed_ms` as JSON; capture via macOS `screencapture`/Wayland `grim`/X11 `import`, OCR via macOS Vision (osascript/JXA, zero deps) with `tesseract` fallback. `tests/test_g26_eye.py` green on the committed fixture (382 ms end-to-end on the headless x86 dev container with the fallback backend); the < 500 ms M1/M2 Vision run and gate G26 still need Apple hardware. Gate `G26` added to `GATES.md` (Track C); gate-check parses 23 gates with 0 format errors.
- 2026-12-02: Fixed USB ALSA buffer (`receipts/2026-12-02-volt276-usb-buffer.md`): PipeWire opened USB interfaces with a 32768-frame buffer, so snd-usb-audio held ~8 ms in URBs. The Pro Audio drop-in now sets 4 x 32 frames with `disable-batch` and a 64-sample latency cap: 9.15 ms over 60 s at 64 samples with desktop audio open (was 16.6 ms), 8.2 ms at 32. On this host 32 samples needs periods of at least 32 frames and a buffer of at least 128 frames; with that it locks on raw ALSA (7.3 to 8.3 ms) and PipeWire.
- 2026-12-02: First physical loopback RTL receipt (`receipts/2026-12-02-volt276-loopback-rtl.md`), Volt 276 on an Apple Silicon Mac mini: raw ALSA 8.54 ms at 64 samples with 0 xruns; PipeWire-JACK at the shipped 1024 quantum 77.6 ms, fixed to 16.6 ms at 64 samples by the new `jack.conf.d` drop-in. 32 samples did not lock with 2 or 3 periods. Harness: `benchmarks/rtl/loopback.sh`.
- 2026-12-01: `omarchy-studio-base` 0.1.0-1 landed (PR #11 merged) and verified installed on hardware — a 16-inch Apple Silicon Omarchy laptop: `makepkg -si` from a fresh clone, the WirePlumber Pro Audio drop-in active, the first-run seeder wrote REAPER (`linux_audio_mode=2`, 48 kHz, 64 samples) and Ardour (`audio-backend=JACK`) configs, the Hyprland float rules sourced, and the full day-one plugin bundle present from the official repos on `aarch64`.
- 2026-11-27: Completed late-2026 state-of-the-art survey and three-layer architecture roadmap (`docs/ROADMAP.md`).
- 2026-11-27: Locked v1 scope and product decisions (`AGENTS.md`, `GATES.md`).
- 2026-11-27: Bootstrapped public repo, `packaging/omarchy-studio/` template, benchmark harness plan, and Milestone `v0.1` GitHub issues.
- 2026-11-29: Roadmap rewritten after external review — Wine and all Windows VST bridging out of scope (issue #9 closed), the model list out of `v0.1`, `PREEMPT_RT` out of gate A1 (stock baseline measured first), and the day-one native plugin bundle in (issue #8 rewritten as Track C).

## Active Tracks

| Track | Scope | Status | Next Issue / Action |
| :--- | :--- | :--- | :--- |
| **Track A — Day-One Studio & Benchmarks** | `omarchy-studio-base` (PipeWire-JACK, WirePlumber Pro Audio drop-in, REAPER/Ardour JACK defaults, Hyprland plugin-window rules, plugin bundle), `omarchy-studio-bench` on stock first, `audio-rt.slice`/`studio-ai.slice`, Waybar HUD, Limine freeze | Ready to start | Issue #1 (CLI + tuning) & Issue #2 (benchmark harness) |
| **Track B — Agentic Studio** | `omarchy-studio-ear` PipeWire tap + deterministic Rust DSP meters, `omarchy-audio-mcp`, Cmajor/Faust prompt-to-CLAP | Issues #5/#6/#7 code-complete; B2.2 wiring merged (ear telemetry in `pipewire_measure` + masking asserts in the mix demo, 2026-12-16); B3 faust2clap in CI (PR #93) and [live insertion in REAPER](receipts/2026-12-29-prompt-clap-reaper.md) verified | B1 physical pass needs a live Flamingo/AF3 endpoint; B2.2 physical pass needs the studio host with a built `ear` |
| **Track C — Native Plugin Bundle & Outreach** | Day-one bundle of free/open-source plugins as hard dependencies, short list of inexpensive native picks, plugin-maker and The Audio Programmer community outreach | Issue #8 code-complete (PR #37): manifest + verify/discover merged; outreach drafts in the private repo | A5 physical pass (fresh install + DAW scan, both arches); aarch64 builds for the three opt rows |

## Done (2026-12-27)

- Coreglass spec v1 CI gate: `.github/workflows/coreglass-specs.yml` pins
  `joshuaswarren/coreglass` at `f3ad0682c30bca126c8e54e566862dbc8bf805f9`,
  fetches it without credentials, and runs that checkout's
  `coreglass check-specs` on push, pull request, and manual dispatch.
  `tools/ci_coreglass_specs.py` fails closed unless the pin, runner origin,
  spec-pack schema, required numerics/GPU-register/anti-hang packs, report shape, and
  report-to-bundle correspondence all check out; it also plants 11 numerics,
  GPU-kernel, drift, evidence, and anti-hang violations that the pinned runner
  must reject.
  Local verification: 64/64 invariants hold and 11/11 planted violations rejected;
  `tests/test_ci_coreglass_specs.py` 24/24 with the real runner. GitHub Actions
  run `52069086372` on PR #83 passed with the same 64/11 result. Receipt
  `receipts/2026-12-27-coreglass-spec-ci.md`. PR #83 merged.
- Studio kernel follow-up: the gate now checks source-bound v1 evidence for
  tracked GPU kernels, not just the upstream bundle. A fixture with no receipt,
  stale measurements, excess registers or an unknown target fails. Next: when
  adding the first kernel, commit its measured `<source>.coreglass.json` and
  review the observations in the CI report. No GPU kernel ships in this tree.

## Done (2026-12-09)

- `ear/` full gate B1.2 meter set (PR #28 merged `0c89a2e`): the deterministic
  JSON now carries the 31-band third-octave spectrum, stereo correlation,
  crest factor and frequency-masking pairs alongside LUFS-I/M/ST and dBTP, on
  both the file line and the 400 ms serve/tap window line. Also fixes TP to
  read the unweighted window per BS.1770-4, drops a per-frame allocation in
  serve, and keeps the telemetry path at ~0.75% of one core (was ~1.07%).
  27/27 tests; receipt `receipts/2026-12-09-ear-full-meter-set.md`.
- `ear/` file-mode Welch correction (PR #29 merged `223a0ed`): a trailing
  partial analysis window no longer counts as a full one once a full window
  exists, so short clips no longer under-read band levels; clips shorter than
  one window keep their only estimate. Also corrected the 15 kHz K-weighting
  comment to ~+4 dB. 29/29 tests; receipt
  `receipts/2026-12-09-ear-welch-tail-fix.md`.
- `omarchy-studio` CLI + RT tuning + slice isolation (PR #30 merged
  `d3c137a`, issue #1): `on|off|status` stages/removes the sysctl, limits,
  udev, rtirq and `audio-rt.slice`/`studio-ai.slice` payload; AllowedCPUs
  drop-ins come from real hybrid sysfs (Intel `cpu_core`/`cpu_atom`, ARM
  `cpu_capacity`) with an honest uniform-topology fallback. `pre_remove`
  runs `off` for clean uninstall. 42/42 stub-root tests; makepkg 0.1.0-5
  builds clean. Gate A1's rtcqs/cyclictest evidence still needs a host.
- Studio Freeze tooling (issue #4, PR #34 merged `ddb9433`, gate A4.1):
  `omarchy-studio freeze <label>` wraps `omarchy-snapshot create` and
  writes a pin manifest to `/boot/omarchy-studio/freeze/` (ESP —
  root-subvol manifests would vanish on the rollback they verify) with
  the snapshot number, kernel/backend, pinned package versions and cfg
  sha256s; `snapper modify` stamps the description + empty
  cleanup-algorithm + important=yes so omarchy-update snapshots can't
  auto-prune the freeze; `freeze list|rollback|verify` complete the
  A4.2 break-and-rollback readout. 75/75 CLI stub tests. Physical
  boot-cycle receipt still owed on the studio host.
- Waybar Studio HUD + Hyprland plugin-float rules completed (issue #3, PR
  #32 merged `e9785a2` + follow-up PR #33 `3eab160`): status script now emits interface name (alsa_*
  node, tooltip line 1), DSP load % (max B/Q over the last pw-top
  snapshot) and logs xrun deltas to `~/.local/state/omarchy-studio/
  xruns.log`; `omarchy-studio quantum show|set|cycle` switches
  `clock.force-quantum` 32..1024 via pw-metadata and is wired to the
  module's `on-click`; plugin-float rules add Bitwig 6 and Studio One 7
  plus `noinitialfocus`/`no_initial_focus` on all four DAW editor classes
  so plugin windows can't steal Space transport. 22/22 status + 50/50 CLI
  stub tests; live Waybar/Hyprland verification still needs the studio
  host.
- `ear analyze` — the Flamingo/AF3 perceptual leg of issue #5 (PR #35
  merged `86a3432`, gate B1 wire contract): `analyze <file.wav>` runs the
  deterministic meter set locally, POSTs the WAV as base64 `input_audio`
  to an OpenAI-audio-compatible endpoint (omarchy-mlx / GPU /
  omarchy-cluster; `--endpoint`/`OMARCHY_STUDIO_ANALYZE_URL`,
  `--model`/`OMARCHY_STUDIO_ANALYZE_MODEL`, `--prompt`), and emits one
  merged `{telemetry, perceptual}` doc. Dead endpoint still prints
  telemetry with `error` + non-zero exit. Zero-dep hand-rolled HTTP/1.1:
  status-line code parse, hostname resolution, chunked de-framing,
  surrogate-pair decode — three live-stub bugs caught and fixed in
  review. 38/38 tests; real Flamingo serving + the B1 describe-a-mix
  pass still need the studio host + model.
- Benchmark harness legs for cyclictest + soak (issue #2, PR #31 merged `b2dcbae`):
  `benchmarks/cyclictest/cyclictest.sh` runs unloaded + stress-ng passes
  and parses `cyclictest -h` into samples/min/avg/p99/p99.9/max
  (per-thread histogram columns summed); `benchmarks/soak/soak.sh` runs
  the 10-minute audio+AI soak — ERR deltas on the ALSA nodes from
  `pw-top`, audio under `audio-rt.slice`, AI load under
  `studio-ai.slice`, PASS only on 0 delta + 0 xrunc xruns. `env.sh`
  emits the receipt env block. 22/22 parser tests; real-host runs still
  pending (no cyclictest/PipeWire in the dev container).

- `akai-fire/` + `packaging/omarchy-akai-fire/`: open Linux support for the Akai
  Fire controller (RGB pads, button LEDs, 128x64 OLED, touch encoders) over
  ALSA rawmidi, zero third-party deps. PR #16 `akai-fire-support`; 31 unit
  tests pass. Live-hardware proof pending device enumeration on the lab host.

## REAPER routing default (local branch)

The first-run setup now writes `autoclosetrackwnds=0` when it creates a REAPER profile. `bash -n` passed. Tests with temporary home directories confirmed the new preference alongside the JACK defaults, byte-for-byte preservation of an existing profile, and no setup after the marker is present.

Next for issue #3 is to launch REAPER from a fresh Studio profile on stock Omarchy and confirm that the mixer Routing window stays open while the pointer crosses from the mixer button into it.

## Studio's Hyprland Lua rules (local branch)

The base package now includes Lua rules for REAPER, Ardour, and the existing standalone plugin hosts. Studio's user service adds one guarded include to `hyprland.lua`, including for accounts that already ran audio setup. The package owns the Lua rules file. The include skips it if it is absent.

`makepkg --nodeps` built `omarchy-studio-base-0.1.0-4-x86_64.pkg.tar.zst`. Running the packaged setup twice in fresh and previously seeded profiles added the include once per account and preserved the existing profile's preferences. `bash -n`, `luac -p`, `Hyprland --verify-config`, and `hyprctl configerrors` passed for the Lua setup.

On an Intel NUC NUC10i5FNK with Omarchy 4.6.0-1 and Hyprland 0.57.2, the packaged rules were active in a nested session. REAPER 7.86 over XWayland kept the project tiled and ReaEQ floating. REAPER reported stopped → playing → stopped with Space on each focused window, and focus stayed on the selected window. ReaEQ's Parameter menu opened. The REAPER process used Dummy Audio and had no access to the host audio devices or sound servers.

Next for issue #3 is to land the rule changes and the Quickshell HUD, then verify floating editors and Space transport in Ardour 9, Bitwig 6, and Studio One 7. Confirm the REAPER setup during a normal Studio install when a clean test host is available.

## Bench gate evaluator and full-pass runner (2026-12-16)

`benchmarks/gate.sh` (#41 `52ffdbf`) turns the A1.2, A2.3 and A3.2 bars into a
fail-closed command. `benchmarks/run.sh` runs cyclictest, the 32/64/128
loopback matrix and the 10-minute soak, gates each result, and writes one
receipt. 40/40 in `tests/test_bench_run.sh` with fake harnesses. No gate has
been run on hardware: the A1.2, A2.3 and A3.2 verdicts stay open until
`run.sh` runs on a studio host. Receipt `receipts/2026-12-16-bench-runner.md`.

## REAPER round trip through PipeWire, headless (2026-12-27)

`benchmarks/rtl/reaper_rtl.sh` measures REAPER's own share of round-trip latency
with no hardware in the loop: REAPER runs headless (stock 7.86 with `libSwell.so`
rebuilt from WDL `7e63ee35` with `NOGDK=1` plus this repo's 33-line
`headless-swell-autoclick.patch`, so the first-run and evaluation dialogs are
answered instead of blocking), driven by `benchmarks/rtl/reaper/rtl.lua`, with the
JSFX probe `omarchy_rtl_probe` on an armed track timing 16-sample bursts back to
the record input on one sample counter. The loop is REAPER out -> a PipeWire
null sink -> its monitor -> REAPER in, i.e. the software path only; a plain JACK
client (`vloop`) runs through the same loop as the reference. Measured on a
non-RT x86_64 LXC container (Debian 12, PipeWire 1.4.2, WirePlumber 0.5.8, load
average 74 to 139), 48 runs at 48 kHz: the round trip is exactly one quantum at
every size for both clients, `min == max` everywhere (32 samples 0.67 ms, 64
1.33 ms, 1024 21.33 ms), so REAPER's engine adds nothing to the live-input round
trip. Xruns fell from 40 (`xrunc`, 60 s) at 32 samples to 0 at 256 and above.
Two findings beyond the number: this repo's `node.latency = 64/48000` drop-in did
not move the graph off 1024 on PipeWire 1.4.2 (REAPER's node carries
`node.lock-quantum=true`), and REAPER reports 0/0 device latency at every
quantum while the real round trip is one quantum. No gate closes: A2.1/A2.3
need the cable (`PORT_IN`/`PORT_OUT` point the same harness at an interface),
A5.2 saw 3 xruns in 60 s at 64 samples on this host. Tests: `test_vloop.sh`
78/78, `test_reaper_rtl.sh` 30/30, `test_xrunc.sh` 61/61 with the fake JACK
extended to four ports and a loop, `test_bench_harness.sh` 30/30,
`test_bench_gate.sh` 55/55. Receipt
`receipts/2026-12-27-reaper-pipewire-virtual-loopback-rtl.md`.

Next: run `reaper_rtl.sh` with a cabled interface on the studio host (the Volt
276 from the 2026-12-02 receipt) for the physical A2.1/A2.3 rows and the 10-minute
A5.2 soak, and check whether the `jack.properties` drop-in works on PipeWire
1.6.x graphs or whether `clock.force-quantum` should be the packaged default.

## Paced deadline profiler (2026-12-19)

`omarchy-studio-clap-render --profile` runs a CLAP plugin paced at the real
64-frame block period and reports, per phase and per swept knob, p99/max wall
time, on-CPU time, misses and the worst block's cause (`cpu`, `late`,
`preempted`), plus NaN/Inf recovery time and optional `--load stress`.
103 checks over ten defect fixtures, 38/38 mutants killed. Not covered: a
granted `--rt`, and any isolated-core or quiet-window run. Receipt
`receipts/2026-12-19-clap-render-profile.md`.

## omarchy-audio-mcp tool tests (2026-12-16)

`tests/test_audio_mcp_tools.py` pins the argv and the pre-command refusals of the PipeWire and
ALSA tools, including the `pipewire_remove_bus` ownership check. 17 tests pass with a stubbed
`mcp` and a recording runner; 14 of 15 source mutants fail it. The `pw-top` fixture is
synthetic, so the xrun parser is not yet checked against real output. Receipt
`receipts/2026-12-16-audio-mcp-tool-tests.md`.

## omarchy-audio-mcp REAPER backend tests (2026-12-17)

`tests/test_audio_mcp_reaper.py` pins the edit protocol of `reaper_backend.py` (hex request,
call order, clean-up on failure, one edit at a time, value bounds, exact tool set, single-owner
bridge lock). 22 tests pass with fake `server.*` and FastMCP; 17 of 17 source mutants fail it.
`reaper_edit.lua` itself is not run: the decoder test uses a Python port. Receipt
`receipts/2026-12-16-audio-mcp-reaper-tests.md`.

## omarchy-studio-ear binary tests and CLI fixes (2026-12-17)

`ear/tests/cli.rs` runs the built binary: file report, `serve` feed (window timing, chunk-split
stdin, partial frame, consumer hang-up) and argument errors for `serve`, `tap`, `analyze` and
`dspgate`. It found and this change fixes two bugs: flags with no value panicked `serve` and
`tap` (exit 101), and the file report wrote paths as invalid JSON. 14 new tests plus the 47
existing ear tests pass; 7 of 7 source mutants fail the suite. `tap` is tested only to argument
validation. Receipt `receipts/2026-12-17-ear-cli-tests.md`.

## Akai Fire device, OLED and CLI tests (2026-12-17)

`akai-fire/tests/` now covers `device.py`, `oled.py` and `cli.py` (93 new tests; 132 total pass).
They found and this change fixes three bugs: an out-of-grid pad or an out-of-range color wrapped
onto another pad or color, `oled.glyph` drew non-ASCII characters as lookalike letters, and a
malformed `--port` gave a traceback. 22 of 22 source mutants fail the suite. No real Akai Fire
was used. Receipt `receipts/2026-12-17-akai-fire-tests.md`.

## First-run service tests (2026-12-17)

`tests/test_first_run.sh` runs the first-login script in a throwaway HOME (48 checks, 13 cases).
It found and this change fixes two bugs: a `source` line for a conf file that was never copied, and
REAPER, Ardour, and the marker ignoring `XDG_CONFIG_HOME` while the Hyprland files followed it.
21 of 21 source mutants fail the suite. Not run under systemd, Hyprland, or a Lua interpreter.
Receipt `receipts/2026-12-17-first-run-tests.md`.

## Package contract tests (2026-12-17)

`tests/test_pkgbuild.py` checks the `omarchy-studio-base` PKGBUILD against its files and against what the
CLI, service, Waybar module, first-run script, uninstall hook and plugin manifest expect (23 tests, 28 of
28 mutants fail it). It found a stale `omarchy-studio-first-run` checksum left by the first-run change in
PR #47, which would have failed `makepkg`; fixed, `pkgrel` 8. `makepkg` itself was not run (no Arch host).
Receipt `receipts/2026-12-17-pkgbuild-contract-tests.md`.

## Live mode failure paths and CLI (2026-12-17)

`live/tests/test_live_hardening.py` adds 50 tests (63 total pass) for `omarchy-studio-live`: missing or
hung `pw-metadata` and `sudo`, damaged or edited state files, an atomic state write, and the command's
output and exit codes. They found and this change fixes five bugs, including a state file that was read
back unchecked before `off` wrote it into sysfs through `sudo -n tee`. 27 of 27 source mutants fail the
suite. Not run against a real cpufreq, PipeWire, or sudo rule. Receipt `receipts/2026-12-17-live-hardening.md`.

## Akai Fire rawmidi I/O and keepalive tests (2026-12-17)

`akai-fire/tests/` now exercises the rawmidi layer through a FIFO and the keepalive loop on a fake
clock (82 new tests, 214 total pass). They found and this change fixes six bugs: real-time MIDI bytes
other than `0xF8` (active sensing) cleared running status and dropped notes, a truncated SysEx swallowed
all later input, a second `close()` closed an unrelated descriptor, a stuck device hung every writer,
ports were ordered as text so `find_port` could pick the wrong card, and an unreadable port or a device
error gave a traceback instead of an audio-group hint. 35 of 35 source mutants fail the suite. No real
Akai Fire. Receipt `receipts/2026-12-17-rawmidi-io-tests.md`.

## Audio MCP server tests (2026-12-17)

`tests/test_audio_mcp_server.py` covers `server.py`: tool routing, one REAPER edit at a time, an edit
that finishes when its caller cancels, the worker launch, and the command-line path rules (21 tests,
31 of 31 source mutants fail it). It found one bug, fixed here: an empty `REAPER_MCP_BRIDGE_DIR` or
`XDG_CONFIG_HOME` made the bridge directory the current directory. Run against fakes of the `mcp`
package, not the real one. Receipt `receipts/2026-12-17-audio-mcp-server-tests.md`.

## Benchmark run-mode tests (2026-12-17)

`tests/test_bench_run_modes.sh` runs `cyclictest.sh run`, `soak.sh run`, `rtl/loopback.sh`, and `env.sh`
against shell shims of the audio and load tools (127 checks, 34 of 34 source mutants fail it). It found
and this change fixes four bugs: `env.sh` printed `libpipewire` and `n/a` instead of the versions,
`soak.sh run` stopped at the first ERR failure without its summary or load exit codes, `cyclictest.sh
run` exited 0 when `stress-ng` failed (an unloaded "stress" row), and `loopback.sh` ran a mistyped mode
as `pw` without its exit trap. No real PipeWire, JACK, or `cyclictest`. Receipt
`receipts/2026-12-17-bench-run-mode-tests.md`.

## Xrun counter tests (2026-12-17)

`tests/test_xrunc.sh` builds `benchmarks/rtl/xrunc.c` against a scripted fake JACK
(`tests/fixtures/jack/`) and checks its calls, output, exit codes, argument handling, and the 440 Hz sine
it writes (61 checks, 34 of 34 source mutants fail it). It found one bug, fixed here: a bad length such
as `0`, `abc`, or an empty argument printed `xruns=0 in 0 s` and exited 0 (read as a clean run), and a
negative length slept for about 136 years. Run against a fake, not a real JACK server. Receipt
`receipts/2026-12-17-xrunc-tests.md`.

## Ear WAV reader and non-finite sample tests (2026-12-17)

`ear/tests/wav.rs` and `ear/tests/nonfinite.rs` pin the WAV reader (scaling, byte order, chunk walk, every
refusal) and what the meters do with a NaN or infinite sample (26 tests, 39 of 39 source mutants fail
them). They found and this change fixes five bugs: crest and correlation printed `NaN` (not valid JSON),
true peak hid a NaN sample, one bad sample in the live feed left the loudness reading -3077 LUFS for the
rest of the stream, a stereo file cut inside a frame lost the partial frame silently, and an unsupported
format with no samples was accepted. Hand-built WAVs only. Receipt
`receipts/2026-12-17-ear-wav-and-nonfinite-tests.md`.

## Ear gate B3.2, analyze client, and loudness edge tests (2026-12-17)

An operator-mutation sweep over `dspgate.rs`, `loudness.rs`, and `analyze.rs` left 26 survivors; 25 new tests
(`ear/tests/dspgate.rs`, `analyze_edges.rs`, `loudness_edges.rs`) now leave 8, all equal or unreachable. They
found and this change fixes five bugs: gate B3.2 pooled DC across channels (opposite offsets cancelled),
it summed timing as `u64` (overflow panic in debug, wrap in release), its verdict JSON could hold an invalid
escape, the analyze client panicked on a chunk size of `ffffffffffffffff`, and loudness reported the clean part
of a file whose later samples held a NaN. Stub endpoints and hand-built WAVs only. Receipt
`receipts/2026-12-17-ear-gate-and-analyze-edge-tests.md`.

## Ear spectrum, correlation, true-peak and stream tests (2026-12-17)

A mutation sweep over `spectrum.rs`, `measures.rs`, `peak.rs`, `feed.rs`, and `tap.rs` left 47 survivors;
20 new tests (`ear/tests/spectrum_edges.rs`, `measures_peak_stream.rs`) now leave 11, all equivalent by
reading. Band levels are checked against an independent DFT, the true peak against an independent FIR
design. They found one bug, fixed here: the Welch whole-file spectrum dropped every channel after the first
pair when the input was shorter than one window. The byte-to-frame splitter existed three times; it is now
one (`feed::drain_frames`). Two tests that claimed to cut the stream mid-frame never did; they do now. No
live PipeWire tap. Receipt `receipts/2026-12-17-ear-spectrum-measures-feed-tests.md`.

## Exact Next Step for the Next Session

1. Land `omarchy-studio-base` (bundle + drop-ins + Hyprland rules) and `omarchy-studio-bench` (RTL/`cyclictest`/soak harness) — check which conditional bundle plugins build on `aarch64` before promoting them from `optdepends` to `depends`.
2. Repeat the Volt loopback on macOS with the same cable for gate A2.2, and re-test the USB buffer rule on a second interface and an `x86_64` host. Gate A2.3 (< 6.5 ms at 64) is not reachable on this host: ~3.3 to 4.9 ms sits outside the buffers even on raw ALSA.
3. Update this file and link receipt paths in `receipts/` before ending the session.

- Prompt-to-CLAP pipeline + B3.2 safety gate (issue #7, PR #36 merged
  `566c139`): `ear dspgate <render-dir> [--peak-limit LINEAR]` checks the
  render contract (impulse/silence/noise/stress6db/sweep/tone/choke.wav + timing.txt)
  for NaN/Inf/subnormal samples incl. the sweep, DC < -60 dBFS, sweep
  max-step <= 0.5 FS, mean CPU < 2% of a 64-sample block, and a finite
  stress-render peak <= 4.0 linear (+12 dBFS, flag-overridable,
  NaN/inf/non-positive limits fail closed). `omarchy-studio synth
  compile|render|gate|install|run` wires faust2clap/cmaj through the gate:
  render records the measured build's sha256, gate stamps it into
  gate.ok, install refuses any other .clap — a gated PASS cannot float.
  47/47 ear tests, 117/117 CLI tests. Receipt
  `receipts/2026-12-09-synth-dspgate.md`. B3.1's toolchain half closed
  2026-12-29 (PR #93, `receipts/2026-12-29-prompt-to-clap-pipeline.md`);
  the [REAPER run](receipts/2026-12-29-prompt-clap-reaper.md) verifies the DAW half.
- B3.2 bench renderer (2026-12-16): `omarchy-studio-clap-render` hosts
  the compiled .clap itself and writes the dspgate render contract;
  `synth render` uses it when SYNTH_RENDER is unset. 42/42 in
  `tests/test_clap_render.sh` through the real dspgate, including
  upstream CLAP's plugin-template.c. Receipt
  `receipts/2026-12-16-clap-render.md`. `synth run` on a faust2clap build
  is done (PR #93); a cmaj build and `makepkg` on Arch are still open.
- Day-one plugin bundle manifest + verify/discover (issue #8, PR #37
  merged `84cb060`): `plugin-bundle.txt` (installed to
  /usr/share/omarchy-studio/) names every bundle/opt/pick plugin with
  pkg, formats, license, arches, tier. `plugins verify` is the gate A5
  bundle check: pacman -Q installed, -Qi license declared (LC_ALL=C
  pinned; 'None' = no license), -Qkk checksums clean, -Ql ships a real
  plugin artifact — arch-aware, fail-closed. `plugins discover` scans
  system + user CLAP/LV2/VST3 dirs as the DAW-visibility smoke check.
  146/146 CLI tests; receipt `receipts/2026-12-09-plugin-bundle.md`.
  Still open for A5: the physical fresh-install + DAW-scan pass on
  x86_64 and aarch64.
- omarchy-audio-mcp (issue #6, outside-contributor PR #20 merged
  `3342ede`): see the section below. B2.1 hardware-verified by the
  contributor (edit + native Undo through total-reaper-mcp).

## Done (2026-12-10)

- Issue audit: #1-#8 and #13 commented with the merge SHAs that deliver
  each issue's tooling (#30 `d3c137a`, #31 `b2dcbae` + #14 `e1d890d` +
  #15 `b05f9f1`, #27 `da367c7` + #32 `e9785a2` + #33 `3eab160`,
  #34 `ddb9433`, #22-#26/#28/#29/#35, #20 `3342ede`, #36 `566c139`,
  #37 `84cb060`). Every issue's code is merged; all remain open on
  their on-host gates (A1-A5 physical passes, B1 live-model pass, B2.2
  ear wiring, B3.1 toolchain).
- Walzer evaluation + opt-in spike (issue #21): the five gate questions
  answered on the issue — walzer's engine is headless-reusable
  (native `music-render` + `npm run render -- --wasm`) and deterministic
  by construction (stateless hash RNG, seed in the score, determinism +
  native/WASM agreement tested in its CI). `omarchy-studio sketch
  render|verify` wraps it opt-in via `WALZER_DIR`/`WALZER_RENDER`;
  `verify` double-renders and sha256-compares. A real walzer round trip
  passes bit-identical; a relative song path now resolves against the
  caller, not the checkout. 175/175 CLI tests; receipt
  `receipts/2026-12-10-walzer-sketch-spike.md`.

## Audio MCP implementation for issue #6

Added a local MCP server for PipeWire, ALSA mixers, and REAPER 7 through the
installed total-reaper-mcp bridge. In an isolated REAPER and PipeWire session,
the mix demo measured −21.0 LUFS before a level automation edit, −26.2 LUFS
after it, and −21.0 LUFS after native Undo. Also verified track, MIDI, FX, and
gain edits and Undo, a stereo virtual bus, isolated clock overrides and device
profile switching, and a same-value write to the Scarlett 2i2 Direct Monitor
control. B2.1 passed. The wheel built and includes the native Undo ReaScript.

Next for issue #6 is to connect Studio Ear's masking measurement from #5 to the
same edit and Undo exercise and verify B2.2. Commands and results are in the
[scratch mix receipt](receipts/2026-12-06-audio-mcp-reaper.md).

## eurorack-omarchy interop (2026-12-17)

- `omarchy-audio-mcp` now merges a running eurorack-omarchy's rack tools:
  `eurorack_backend.py` probes `$XDG_RUNTIME_DIR/eurorack.sock`
  (`EURORACK_MCP_SOCKET` override, empty disables), speaks its newline
  JSON-RPC `2024-11-05` handshake, and `serve()` lists eurorack's 21 tools
  after the local and REAPER ones, serialized behind its own lock. Missing,
  refusing, or broken sockets degrade to the local+REAPER set with one
  stderr line. `tests/test_audio_mcp_eurorack.py`: 19 tests against a real
  Unix-socket fake of the eurorack server — handshake, framing, result and
  `isError` mapping, merge order, serialization, graceful fallback. 21/21
  existing server tests still pass.
- `omarchy-studio-ear tap --latency 64/48000` pins the tap's PipeWire stream
  quantum via `PIPEWIRE_LATENCY` on the `pw-record` child (the
  eurorack-omarchy profile mechanism); malformed values are refused before
  spawn. 3 new tests in `ear/tests/tap_live.rs` (env forwarding, untouched
  env without the flag, 8 rejection cases); full `cargo test` green.
- `tests/test_clap_render.sh` §2b adopts eurorack's seeded byte-exact
  render-parity pattern: a Python reference regenerates the xorshift32
  seeded stimulus and asserts the `noise`/`stress6db`/`silence`/`impulse`
  WAV payloads match bit-exact. Skipped on this host (no CLAP headers) —
  runs wherever `test_clap_render.sh` runs.
- `docs/eurorack-interop.md` records the verified wire contract plus the
  packaging fact: eurorack's CI 404s on
  `omacom/omarchy-pkgs/pkgbuilds/eurorack*/PKGBUILD` because no such
  directory exists (426 pkgbuilds, none eurorack) — the package was never
  added, not an auth or path issue. `omacom/omarchy-mac-installer`
  untouched per scope rules.
- Not checked here: a live eurorack instance (none on this host) and the
  `test_clap_render.sh` parity section (needs CLAP headers + cc).

## Done (2026-12-18)

- Track A A1.1/A1.2 harness tests verified green and recorded (PR #58):
  `tests/test_studio_cli.sh` 175/175 (the `rtcqs`-style `status` checklist —
  audio group, rt limits, governor, swappiness, inotify, hpet, preemption,
  core isolation, pro-audio profile, enabled state, 0-warnings/0-failures
  summary) and `tests/test_bench_gate.sh` 55/55 (the `gate.sh A1.2`
  p99.9 < 100 µs evaluator: parse reuse, pass/fail/edge/100 µs-is-a-fail,
  junk and missing-file fail-closed). Harness tests documented and
  passing; gates stay open until hardware receipts exist — A1.1 needs an
  rtcqs run on a fresh install with `omarchy-studio on`, A1.2 needs
  loaded `cyclictest` baselines on the shipped x86_64 kernel and Apple
  Silicon (`linux-aurora`). No new code in this PR.

## audio-rt.slice live apply/verify on hardware (2026-12-18)

`on` now actually applies the slice: user-manager copies under
`/etc/systemd/user/`, persistent `Slice=`+`CPUAffinity=` service drop-ins
for pipewire/pulse/wireplumber, and restart-by-cgroup-reality (`Slice=`
cannot change on a running unit; `show -p Slice` reports the definition,
not the cgroup). `off` symmetrically restarts services still inside
`audio-rt.slice` instead of leaving them pinned. 192/192 CLI tests
(9 new), PKGBUILD contract green.

Measured on a 13-inch M1 MacBook Pro (jwm1), 60 s `xrunc` legs at
quantum 128 on an identical pro-audio-profile graph: control 1167/1169
xruns, isolated (slice + affinity 4-7) 1150/1181 — **isolation is
neutral** on this workload; the ~1170 xruns belong to the pro-audio
graph state (ALSA ERR stays 0 through every leg, so the misses are
client/graph-side). The morning's 141 xruns/60 s baseline was a
different (stereo-profile) graph. Host restored (`off` verified
affinity `0-7`, package removed). Receipt
`receipts/2026-12-18-jwm1-audio-rt-slice-isolation.md` with raw legs in
`benchmarks/rtl/receipts-2026-12-18-jwm1-audio-rt-slice/`. Gate A3's
0-xrun bar stays open; next lever is the pro-audio profile config on
this USB path.

## `live` tier: 0 xruns at quantum 128 on M1 (2026-12-19)

`omarchy-studio live on|off|status` adds a per-session isolation tier on top
of the slice machinery, and `on` now writes the RT slice's cpuset directly:

- Root cause: `pipewire.service` is a **user**-manager unit; the slice's
  `AllowedCPUs` is parsed but never written to `cpuset.cpus` — the knob does
  not exist until `+cpuset` is enabled down the user's cgroup chain, and the
  user manager does not write it even then. `on` enables the chain and
  writes `cpuset.cpus` directly as root (the `Slice=`/`CPUAffinity=`
  service drop-ins stay the pin's first line).
- `live on` adds the recording-session levers: P-core `performance`
  governor, audio IRQ (`snd`/`usb`/`xhci`) affinity to P-cores, and sibling
  user slices (`session`/`app`/`app-graphical`/`background`/`init.scope`)
  confined to the E-cores.
- `live off`/`off` clear every cpuset.cpus the studio wrote (`echo >` —
  an empty cpulist resets to inherit; `: >` sends no write() and silently
  leaves the masks live).
- Measured ladder on the M1 (60 s soaks, quantum 128 @ 48 kHz): 34 → 22
  (pin only) → 1 (+governor+IRQ) → **0 xruns** (full live tier, two runs).
  Receipt: `receipts/2026-12-19-live-tier-128.md`. Reconciled with the #62
  slice-apply machinery: `on` keeps its service restarts; the direct cpuset
  write covers the slice beyond the three named services.
- `tests/test_studio_cli.sh`: live stubs cover the pin, sibling
  confinement, governor scope, IRQ write, marker, and `live off` cleanup.

Next: cross-family review of the exact head, then merge. `live off` could
restore governor/IRQ from saved state; a user@ restart or new login may
need `live on` re-run.

## Sample-patch batch conformance (2026-12-19)

`benchmarks/eurorack_batch.py` records eurorack-omarchy's 60 sample patches twice with
`eurorack-conformance` (block 128 @ 48 kHz, the Live quantum) and verifies the first record
`--strict`; it fails on an unrendered or skipped patch, non-finite/subnormal samples, run-to-run
SHA-256 drift, a manifest at the wrong block/rate, or a `verify` failure. Measured on upstream
`65f26b11` (x86_64, EPYC 7443P): 60/60 byte-exact between records and under `verify --strict`,
0 non-finite, 0 subnormal. `tests/test_eurorack_batch.py` 19 passed + 1 real-binary test
(skipped without `EURORACK_CONFORMANCE`/`EURORACK_SAMPLES`; run once for real); 18 mutants of the
judging rules all killed. Receipt `receipts/2026-12-19-eurorack-sample-batch-conformance.md`.

Not shown: that host was at load ~190, so its per-block timing (1.8 % of blocks over the 2.67 ms
deadline, not reproducible between legs) is not a deadline result, and nothing here measures
`audio-rt.slice` or the `live` tier. Next: an aarch64 build of eurorack on a quiet Apple Silicon
host, then this batch at block 128 with and without `live on`, gating timing with
`--max-over-deadline-pct` from the baseline. The M5 side of the 0-xrun soak needs its own
window (the `live` receipt is M1 only).

## Verified ABBA xrun ladder, round 1 on the 13-inch M1 (2026-12-19)

`benchmarks/rtl/live_abba.py` + `live-abba.sh` run L0 / L1 (`on`) / L2 (`live on`) as an ABBA ladder at quantum 128
and check the real cpuset, affinity, governor, IRQ, sysctl (and load-placement) state before and after every soak.
Round 1 (10 legs, no load) is a **falsification result**, not a pass: with leftover knobs reset the baseline was 1
and 0 xruns per 60 s (not the 34 or 141 the ask started from), so no rung could be told apart, and the four L2
legs were flagged invalid by a wrong harness check (`app-graphical.slice` sits under `app.slice`, not under the
user manager; fixed to read `cpuset.cpus.effective`). A counter that went backwards (ALSA ERR -4) now invalidates a
leg. Host restored exactly as found. Tests 72 + 4 subtests, 68 + 14 + 8 mutants killed.

Not run: round 2 (fixed checks, plus `--load 8` CPU spinners in `app.slice` whose placement is verified per rung).
It is implemented and tested, and its primitives were smoke-tested on the host, but the queue's host-quiet settle
(runnable load under 0.5) never passed while the desktop's own agent processes were running (0.75 to 0.8).
Next: a window with those agents paused, then the two rows in the receipt's `scripts/run-row.sh`
(`ABBA_LOAD=8`, `ABBA_LOAD=0`). The M5 is unmeasured. Receipt: `receipts/2026-12-19-m1-live-quantum-abba.md`.

## B3 parametric 1983 drum template + extended gate (2026-12-20)

`packaging/omarchy-studio-base/drum-plate.c` is a zero-ROM parametric drum
voice — alloy/plate modal bank (`geometry` crossfades mode-ratio tables,
`inharm` bends them), per-mode damping off `decay`, variable-clock S&H
(`clock`), a switchable 6/8/12-bit mid-tread DAC (`dac_bits`), envelope
VCA and an explicit choke (`choke` param + NOTE_CHOKE). Retriggers
superpose the strike on the ringing state and the VCA slews to the new
target over ~1 ms, so voice-steal and choke leave no click edge.

Renderer + gate now cover the full signal contract:

- `clap-render` sends every render the swept params' `default_value` at
  block 0 — before this, plugin param state persisted between renders and
  left the contract's later renders parked at param minima. A `choke`
  render fires a note timeline (ON/CHOKE/ON + voice-steal + CHOKE) via a
  real note-event queue, and `--param-corners` drives a strict
  min/max-checkered corner sweep used by the ASan/UBSan section of
  `tests/test_clap_render.sh`.
- `ear dspgate` gains `tone` (997 Hz) and `choke` in the render contract:
  steady-state off-harmonic residual on the tone render
  (`tone_off_harmonic_db`, bound `ALIAS_MAX_DB = -12.0 dB`) and an
  envelope-step check on choke (`choke_env_step_dbfs`). The envelope
  metric replaces raw second-difference there: the variable-clock S&H/DAC
  staircase is deliberate signal texture, while an energy cut is what a
  retrigger/choke defect actually leaves.
- `tests/test_clap_render.sh` section 7 runs the sanitized
  (`-fsanitize=address,undefined`) renderer and fixture/plugin builds
  under `--param-corners` and proves the corner drive reaches fx3's
  planted click edge.

Verified on x86_64: `cargo test --release` all green (211 passed, 0 failed);
`test_clap_render.sh` 115/115, `test_drum1983.sh` 9/9, `test_asan_sweep.sh`
62/62, `test_clap_render_profile.sh` 103/103, `test_clap_safety.sh` 17/17,
`test_studio_cli.sh` 259/259, `test_pkgbuild.py` 23/23.

## Track B3 prompt-to-CLAP scaffold (2026-12-25)

- Added `plugins/track-b3/`: a C++17 stereo pass-through CLAP effect scaffold with the entry point, factory, descriptor, lifecycle, stereo audio-port scan, zero-latency extension, and audio-thread-safe `processSample()` seam for generated DSP. CMake pins upstream CLAP 1.2.11 and builds `track-b3-prompt.clap` plus `track_b3_host_smoke`.
- Added `.github/workflows/track-b3.yml`: configures, compiles, and runs the basic host test on Ubuntu for pull requests touching the scaffold.
- Verified locally on x86_64: `cmake -S plugins/track-b3 -B build/track-b3 -DCMAKE_BUILD_TYPE=Release`, `cmake --build build/track-b3 --parallel`, and `ctest --test-dir build/track-b3 --output-on-failure` pass (1/1 host smoke test).

Merged in PR #76 (`bec96e5`) after exact-head independent review and green CI. Next: replace `processSample()` with generated DSP and connect the build to the existing B3.2 safety renderer/gate.

## Prompt-to-CLAP pipeline on the real Faust toolchain (2026-12-29)

- `omarchy-studio synth prompt "<text>" <out.dsp>`: deterministic grammar —
  blocks `lowpass|highpass|peak|drive` (`warm X` puts a drive ahead of X),
  numbers in hz/khz/%/db, `resonance|q`, `at|freq`, `boost`, `cut`, global
  `mix|wet` (bare `wet`/`dry`); one `hslider` per knob, each block kind at most
  once; the hslider labels are the identifiers because faust2clap reports knobs
  under their MapUI path segment with spaces folded to underscores. The output
  stage is `select2(abs(x) < 1e-15, x, 0)`: a plain Faust IIR leaves 342
  subnormal samples on its impulse tail and fails B3.2, while NaN/Inf still pass
  through so a broken plugin fails the gate.
- `synth compile *.dsp` runs `faust2clap --no-install` (it otherwise copies the
  plugin into `~/.clap` before any gate sees it), clears stale products first,
  relocates `<name>-clap/build/<name>.clap` to `<name>.clap`, and checks the
  exit status. `synth render` records `build.toolchain`; `synth gate` waives
  only `plugin-requires-bypass` for `faust` builds (Faust's CLAP architecture
  exposes no host bypass parameter) and records `clap_validate_waived` in
  `gate.ok`; every other rule, and every rule on `.c` builds, still fails closed.
- `tests/test_synth_pipeline.sh` (18/18) runs prompt → `synth run` → reload of
  the installed `.clap` in the host, measures the knob (-31.71 dBFS at 200 Hz
  vs -3.92 dBFS at 20 kHz on a 997 Hz tone) and proves the gate rejects the
  filter without the floor. `.github/workflows/synth-pipeline.yml` runs it in
  `ghcr.io/archlinux/archlinux:base-devel` with `faust`, `clap`, `rust`, pinned
  `free-audio/clap-helpers`, then the six shell suites that skip without CLAP
  headers and cargo and `cargo test` in `ear/`; a SKIPPED line fails the job.
- faust2clap needs the CLAP SDK **and** clap-helpers on one include root, or
  the split layout `<dir>/clap-sdk/include` + `<dir>/clap-helpers/include`
  through `CLAP_SDK_DIR`; Arch's `clap` package ships only the SDK. Ubuntu's
  faust 2.70 has no faust2clap at all.
- Verified on x86_64 with Faust 2.95.5 (Arch `extra/faust`, run from a private
  sysroot on this Debian host): `test_studio_cli.sh` 321/321, pipeline 18/18,
  `test_clap_render.sh` 115, `test_asan_sweep.sh` 62, profile 103, drum1983 9,
  clap_safety 17, `test_pkgbuild.py` 23, `cargo test --release` 211/211; the
  same numbers in CI on Arch (GCC 16.2.1,
  [run 52507490459](https://github.com/joshuaswarren/omarchy-studio/actions/runs/52507490459)).
  CI needed two things a developer host does not: the suites run as a non-root
  `builder` (unreadable files do not block writes for root) and the container
  runs with `seccomp=unconfined` so `setarch -R` can pin ASLR for the ASan
  suites, which now probe `setarch -R true` instead of trusting the binary.
  Receipt `receipts/2026-12-29-prompt-to-clap-pipeline.md`.
- B3.1 verifies live insertion, not in-place source reload. Upstream's
  `dynamic-faust.cpp` CLAP reloads a `.dsp` through a control file. The
  `plugins/track-b3` C++ scaffold keeps its pass-through seam; prompt-generated
  DSP rides the Faust path.

## Per-DAW loopback RTL tool (2026-12-25)

`tools/pipe-audio/daw_rtl.py` measures the input-monitoring round-trip latency of REAPER, Ardour and Bitwig
on PipeWire-JACK with `jack_iodelay` and writes `receipts/pipe-audio/YYYY-MM-DD-<daw>-rtl.json` plus a
`benchmarks/gate.sh`-readable `…-rtl.results.txt` per DAW. Per pass it patches
`jack_delay:out -> DAW input 1 -> DAW output 1 -> playback -> cable -> capture -> jack_delay:in` and drops
WirePlumber's capture -> DAW link (it feeds the DAW its own delayed output). It then puts back the links it
removed from the DAW's input and takes down the DAW-output link it added, also on Ctrl-C; the `jack_delay:*`
links go with the `jack_iodelay` it starts, and it refuses to run while another `jack_iodelay` is up. Each
receipt carries the `benchmarks/env.sh` block, the commit, the exact command, the loop as wired, JACK's
reported capture/playback latency at the DAW's ports next to the measured RTL, every reading, the xrun count,
and gate A2.3's verdict from `gate.sh`. Exit 0 only when every selected DAW reads `ok`; `no_reading`,
`suspect`, `no_xruns`, `wiring_failed`, `daw_not_running` and `daw_ports_incomplete` are written as such,
never as numbers. The DAWs must already be running with a track monitoring input 1 dry at unity gain to
output 1; the tool never launches or edits a DAW.

`tests/test_daw_rtl.py` (18 tests, about 90 s; the pull-request workflow job runs it) drives the tool against
a scripted fake of `pw-jack`, `jack_lsp`, `jack_connect`/`jack_disconnect`, `jack_iodelay` and `xrunc` whose
output follows the real tools' sources (jack-example-tools `tools/lsp.c`, jack2 `tests/iodelay.cpp`); the
fake flags a reading `??` the way the real tool does when a shortcut or a second feed is left in the loop,
and one test parses a hand-written verbatim `jack_lsp -cptL` listing. Three things were found and fixed before
merge. The interrupt test caught the restore bookkeeping running after the wiring calls, so a Ctrl-C between
a connect and its bookkeeping left the DAW's output link behind; it is booked first now. The PR review by a
different model caught that the fake printed `properties:` at column 0 while the real `jack_lsp -p`
tab-indents it: on hardware every DAW would have read `daw_not_running`. The parser now matches the source
and the verbatim listing pins it. Last, the session manager's links to a new client can land after the tool's
first snapshot: a failed connect now counts only if the graph still lacks the link, a second sweep before the
reading removes strays that arrived late, and the fake models that race. (One reviewer run also hit a
`wiring_failed` in a second pass that 35 reruns of that scenario did not reproduce; the likeliest cause is the
fake's `jack_iodelay` reading its state file mid-rewrite, so the fake now writes it atomically.) Mutation
check on the final file: 43 mutants, 43 fail the suite.

No latency number exists yet: this was a dev container with no PipeWire, JACK, DAW or cable. Next: on a host
with a cabled loopback interface (the Volt 276 of the 2026-12-02 receipt), open each DAW with a monitoring
track, run `python3 tools/pipe-audio/daw_rtl.py`, and treat that first run as a dry run until its numbers
make sense next to `benchmarks/rtl/loopback.sh` on the same cable. Receipt
`receipts/2026-12-25-daw-rtl-tool.md`.

## Ardour PipeWire latency guide and virtual measurement (2026-12-27)

`docs/ardour-pipewire-latency.md` documents the PipeWire-JACK/Ardour configuration,
software-monitoring setup, feedback precautions, port-order limitation in the current
measurement tool, clock override and restoration procedure. The Ardour receipt template
is now filled with measured values, and `receipts/2026-12-27-ardour-pipewire-latency.md`
records a virtual `TestLoop` measurement through Ardour 7.3.0~ds0 software input
monitoring: 3.333 ms at 48 kHz / 64 frames (160.004 frames maximum), 6.000 ms at 48 kHz / 128
frames, and 6.531 ms at 44.1 kHz / 128 frames, with zero JACK xruns in each of three
8-second passes per configuration. Raw JSON and `.results.txt` evidence is under
`receipts/pipe-audio/virtual-*/*ardour-rtl.*`; the 64-frame numeric A2.3 scorer passes,
but the virtual route is explicitly not physical A2 or live A5.2 gate evidence.

Verified in a private PipeWire 0.3.65 session on the UM250 Debian 12 container:
`daw_rtl.py` reported `ardour: ok rtl=3.333 ms (160.001 frames) xruns=0` at 48 kHz / 64,
clock overrides were restored to zero, all JSON rows are `ok`, `git diff --check` passes,
and `python3 -m unittest tests.test_daw_rtl -v` passes 18/18 in 93.320 s.

Next: repeat the same guide on physical studio hardware with a cable loopback, using the
Volt 276 or another class-compliant interface, and assess audible dropouts during the run.

## Ardour on PipeWire-JACK at 64 samples: in-graph round trip and xruns (2026-12-27)

Ardour 9.10-1 on PipeWire 1.6.12 / WirePlumber 0.5.19 (`linux-aurora` 7.3.0.aurora6-1), MacBook Pro
(16-inch, M1 Max, 2021), built-in J316 codec, stock tuning, loadavg 2.0-4.0, with the repo harness and
a pass-through JACK client as the same-boot control (3 x 8 s + 60 s per size, plus a 600 s soak).
With only the `jack.conf.d` 64-sample drop-in staged, the graph negotiates 64 / 48 kHz with
`clock.force-quantum` at 0 (quantum gate passes). One round trip through Ardour's master bus costs
quantum + 32 samples: **96 samples = 2.000 ms at 64** (control 64 = 1.333 ms), 160 = 3.333 ms at 128.
The virtual-loop Ardour receipt above (`receipts/2026-12-27-ardour-pipewire-latency.md`, Ardour 7.3,
PipeWire 0.3.65, x86_64) reads 2 x quantum + 32 (160 at 64, 288 at 128): the same constant +32 in
both setups, so it is Ardour-side, not platform- or version-specific.
Xruns at 64: **13-15 per 60 s with Ardour against 1 and 1 for the control**, 72 in the 600 s soak; at
128, 3 per 60 s. Physical RTL (A2.3) is **not evaluated**: no loopback cable was available on this
host (none was on any lab Mac at the 2026-12-18 receipt either).
Two measured causes for the 64-sample xruns: the J316 playback period is 128 frames (PipeWire journal
`hw:AppleJ316,1p: follower avail:192 … target:64`, 749 suppressed resyncs), and Ardour's own node logs
+82 ERR per 10 min where the control's logs 0.

Package findings, not fixed here: `audio-backend=JACK` is inert in Ardour 9.10. It opens on JACK only
with an `<Extra><AudioMIDISetup>` state whose backend is `JACK/Pipewire`, plus the `.a9` marker (first-run
wizard) and `instant.xml` `<no-memory-warning/>` (modal nag); three launches silently opened ALSA. The
config that worked is committed under `receipts/2026-12-27-ardour-pipewire-64/ardour-config-as-seeded/`.
Omarchy's `asahi-jack-switch.lua` throws on JACK client appearance and re-creates ALSA nodes mid-run.

Receipt: `docs/pro-audio/ardour-pipewire-receipt.md`, raw in `receipts/2026-12-27-ardour-pipewire-64/`.
Next: teach the first-run seeder to write that state and the two markers (A5.1); run the 64-sample
electrical loopback on a class-compliant USB interface, since the built-in codec cannot host the
64-sample gate; isolate Ardour's constant +32 samples.

## Cross-device eGPU inference scheduler (2026-12-28)

`studio-ai/` adds the vendor-independent `omarchy-studio-ai` package and
`omarchy-egpu-scheduler` CLI. A discovery adapter supplies normalized device
stats; when at least two healthy external GPUs are present, the scheduler
weighted-waterfills divisible inference batches so recipient devices finish at
level utilization where enough work exists. The default hard ceiling is 85% of
each device's rated capacity, internal/unhealthy devices are excluded, and
oversubscribed or already-over-cap states fail closed instead of returning a
partial schedule. No vendor telemetry or physical eGPU was used here.

Verified in this worktree: `python3 tests/test_egpu_scheduler.py` passes 8/8,
including the CLI integration test with mock device stats (two eGPUs finish at
70% utilization, assigned 60/120 units proportional to rated capacity, both
below the cap); `python3 -m py_compile studio-ai/omarchy_studio_ai/*.py
tests/test_egpu_scheduler.py receipts/2026-12-28-egpu-load-balancer/random_invariant.py`
passes; a seeded 1000-case randomized invariant check placed all work with
every final utilization at or below the cap; `python3 -m pip wheel --no-deps
--no-build-isolation --wheel-dir <temporary-directory> ./studio-ai` built the
package wheel successfully.
Receipt `receipts/2026-12-28-egpu-load-balancer.md`.

Next: connect the normalized `DeviceStats` inventory contract to a concrete
omarchy-cluster/vendor telemetry poller and exercise the schedule handoff with
a real inference worker.

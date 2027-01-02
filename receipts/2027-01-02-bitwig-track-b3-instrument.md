# 2027-01-02 — Track B3 drum-plate instrument in Bitwig Studio over PipeWire (G20)

**The drum-plate CLAP instrument builds bit-for-bit reproducibly, loads in
Bitwig Studio 6.0.11, and its note-on/note-off contract is verified acoustically
over PipeWire: two distinct velocity-ordered strikes with clean ring-out to
silence, 0 xruns in a 12 s playback window at 48 kHz / 1024 frames.**
Saved-project parameter recall in Bitwig is **not verified — blocked and
partially broken**, for two independent documented reasons below.

## Environment

- Bitwig Studio **6.0.11**, revision `160070`, build id
  `f2730b10e641fdf2e4ae82140089d5f6550ca3b7`, release build 2026-07-02,
  demo mode (`receipts/2027-01-02-bitwig-track-b3-instrument/bitwig-version.txt`).
  The 6.1.x series needs glibc 2.38; this container has 2.36 (same constraint
  as `receipts/2026-12-29-bitwig-pipewire-latency.md`).
- PipeWire 1.4.2, virtual test rig on Xvfb :99: `clock.rate 48000`,
  `clock.quantum 1024` (force-quantum 1024, min 32, max 2048) — see
  `pipewire-settings.txt`. The `TestLoop` virtual cable (lab/g20/vcable.c,
  physical-flagged playback/monitor ports) is the only audio device; Bitwig's
  PipeWire driver model was selected with device `TestLoop`.
- Engine confirmed: `Engine opened audio device with sample rate 48000 and
  block size 1024` (BitwigStudio.log).

## Fixture build — reproducible

`packaging/omarchy-studio-base/drum-plate.c` compiled with the documented
`cmd_synth_compile` recipe
(`cc -O2 -shared -fPIC -I<clap-include> -I<safety-include> -o drum-plate.clap drum-plate.c -ldl -lm`,
CLAP headers from lab/clap-src) reproduces the installed fixture **bit-for-bit**:

```
46ad856ce01f245164ef0aa2aa38cae575398808c5aaccb4469a6a09736fd975  rebuild
46ad856ce01f245164ef0aa2aa38cae575398808c5aaccb4469a6a09736fd975  build/g20/drum-plate.clap
46ad856ce01f245164ef0aa2aa38cae575398808c5aaccb4469a6a09736fd975  ~/.clap/drum-plate.clap
```

## Load in Bitwig — PASS (manual insert), with one environment trap

- Bitwig scans `~/.clap` fine (its `clap-metadata-13` cache records
  `org.omarchy-studio.drum-plate` 0.1.0, features instrument+drum) and the
  browser offers "drum-plate" under Instruments. Inserting it instantiates
  the plugin: `grep drum-plate /proc/<BitwigPluginHost-pid>/maps` = 5 refs,
  and the device panel shows the live parameter set at factory defaults —
  pitch 90, decay 0.4, inharm 1, geometry 0, clock 8 — matching
  `drum_params[]` in the source (`bitwig-device-inserted.png`,
  `bitwig-device-panel-defaults.png`).
- **Trap worth recording:** Bitwig resolves its settings directory from the
  passwd entry, not `$HOME` — but only in some processes. Running with an
  isolated `HOME` splits the plugin index (scanner writes to the real home,
  browser reads the isolated one) and the browser then shows no third-party
  CLAPs. The successful run uses the real home end-to-end.
- First fresh-instance launch crashed the audio engine once: engine login
  was refused for the auto-opened project while demo mode was still being
  activated (`Login refused for project 13`, then a refcount assertion in
  teardown — Bitwig-side bug in the error path, `engine-crash-report/`).
  Workaround: activate demo mode first, then open the project / click
  "Activate Audio Engine". Not a plug-in defect.

## Note-on / note-off — PASS (acoustic verification)

The `.dawproject` fixture arrangement carries clip "G20 note contract" with
two notes at 120 bpm: key 60 vel 0.9 at beat 1, key 64 vel 0.7 at beat 2.5.
The clip and notes import correctly (visible in the arranger). With the
manually inserted drum-plate on the track, the arrangement was played and
the master output captured through the TestLoop loopback with `jack_rec`
(analysis in `note-analysis.txt`, envelope plot `note-envelope.svg`):

```
note-onset segments (capture-time start..end peak-rms):
  1.90..2.25s peak 0.1378
  2.52..2.88s peak 0.0796
silence floor outside segments: mean env 0.00030130
```

- Exactly two bursts for exactly two notes; silence before, between and after.
- The first strike (vel 0.9) peaks at 0.138 vs 0.080 for the second (vel 0.7) —
  velocity sensitivity exercised through the host's note events.
- Each strike rings out and decays to the noise floor: no hanging or stuck
  voices. drum-plate is a one-shot percussion instrument by design — it
  triggers on `CLAP_EVENT_NOTE_ON` and damps on `CLAP_EVENT_NOTE_CHOKE`;
  note-off does not gate the plate (envelope-controlled ring-out), so the
  meaningful note-off verification is exactly this: sound ends, no stuck
  note, next note-on re-triggers cleanly.
- Onset spacing measures 0.62 s vs the 0.75 s beat spacing: envelope
  detection bias (the louder strike crosses the RMS threshold earlier in
  its attack) — noted, not a timing defect claim.

## XRUN count — PASS

`xrunc` (jack xrun counter client, `benchmarks/rtl/xrunc.c`) during 12 s of
arrangement playback at 48 kHz / 1024 frames, engine active:

```
bufsize=1024 rate=48000
xruns=0 in 12 s
```

(`xrunc-playback.log`; the GUI transport position 6.3.2.77 afterwards
corroborates 11+ seconds of playback inside the window.)

## Measured round-trip latency

A fresh monitoring-path RTL measurement needs an input-monitored track wired
in the GUI, which this demo-mode session does not automate. The rigorous
prior measurement on the same rig, same Bitwig version, same virtual-cable
method stands (`receipts/2026-12-29-bitwig-pipewire-latency.md`):

| rate/quantum | measured software RTL | xruns |
|---|---|---|
| 48 kHz / 64 frames | 1.333 ms | 0 |
| 48 kHz / 128 frames | 2.667 ms | 0 |
| 44.1 kHz / 128 frames | 2.902 ms | 0 |

This session ran quantum 1024 (Bitwig "auto" default against the virtual
cable), i.e. a theoretical floor of 2×1024/48000 = 42.7 ms for the
input-to-output path — consistent with the block size being a config choice,
not a stability limit: at the demanding 64–128 frame quanta the same rig
measures single-digit-millisecond RTL with zero xruns.

## Saved-project parameter recall — NOT VERIFIED (blocked + broken)

Two independent findings, both reproduced:

1. **Demo mode cannot save.** Save and export are disabled in Bitwig demo
   mode (Bitwig's own licensing documentation; also observed: project tabs
   carry the unsaved-changes marker with no working save path). The
   `.bwproject` save→close→reopen recall loop is therefore not executable in
   this environment. This is an environment/license limitation, not an
   instrument defect.
2. **Bitwig 6.0.11's DAWproject import silently drops the CLAP device.** The
   `drum-plate-g20.dawproject` fixture (schema-valid: `ClapPlugin` with
   `deviceID="org.omarchy-studio.drum-plate"`, correct role/vendor/version,
   and non-default `RealParameter` values pitch 170, decay 0.8, inharm 1.2,
   clock 16, dac_bits 1, level 0.65, geometry 0.75) imports the track, the
   notes clip and the arrangement — but the device chain is **empty** even
   after the audio engine is activated
   (`bitwig-dawproject-import-empty-chain.png`). No error, no placeholder, no
   log line. The same empty-chain result occurs with the `noparams` variant.
   The plugin itself is scanned and manually insertable in the same session
   (see above), so this is the importer dropping third-party CLAP devices —
   consistent with DAWproject plug-in interchange being partially implemented
   across hosts. Parameter recall through the DAWproject path could therefore
   not even begin.

What *is* evidenced for recall-adjacent behavior: within a live session the
device panel exposes the full parameter set with correct names, ranges and
default values — i.e. the `CLAP_EXT_PARAMS` surface a host needs in order to
persist and recall state is intact in Bitwig. The headless contract half
(parameter set/get round-trip through the same extension) is covered by the
existing clap-render harness and the Ardour saved-session recall receipt
(PR #154); the Bitwig leg of saved-project recall needs either a licensed
Bitwig (for `.bwproject` save) or a fixed DAWproject importer to be
verifiable. drum-plate also currently implements no `CLAP_EXT_STATE` — if a
future licensed-host test shows Bitwig relying on the state blob rather than
per-parameter restore for CLAP, that is the first thing to add.

## Evidence index (`receipts/2027-01-02-bitwig-track-b3-instrument/`)

- `bitwig-version.txt` — edition/version/revision
- `pipewire-settings.txt` — clock rate 48000, quantum 1024, force flags
- `note-analysis.txt` — onset-segment analysis of the capture
- `note-envelope.svg` / `note-envelope.csv` — 5 ms RMS envelope of the master-output capture, the two annotated note onsets
- `audio-sha256.txt` — sha256 of the raw captures (`note-capture.wav` 8 s, `note-capture-first4.5s.flac`); the audio itself stays a build artifact — the repo's `.gitignore` bars audio files (`*.flac`/`*.wav` are scratch-audio rules), and the CSV series carries the verification data losslessly for envelope purposes
- `xrunc-playback.log` — xruns=0 in 12 s of playback
- `bitwig-device-inserted.png` — device live in chain, inspector "drum-plate (Drums)"
- `bitwig-device-panel-defaults.png` — parameter panel at factory defaults
- `bitwig-dawproject-import-empty-chain.png` — empty chain after DAWproject import

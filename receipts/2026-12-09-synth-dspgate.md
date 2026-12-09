# Receipt: synth pipeline + dspgate safety harness (issue #7 / gate B3)

Date: 2026-12-09
Branch: synth-gate

## Scope

Issue #7 / gate B3: prompt-to-native-CLAP live DSP synthesis. The prompt->
source step is the agent's job; this PR ships the deterministic pipeline
and the mandatory safety gate around it.

## What landed

- `ear/src/dspgate.rs` + `omarchy-studio-ear dspgate <render-dir>` —
  gate B3.2 over a render directory holding
  `impulse/silence/noise/stress6db/sweep.wav` + `timing.txt` (ns per
  64-sample block):
  - 0 NaN / Inf / subnormal samples across the four stress renders
    (subnormal = nonzero below f32::MIN_POSITIVE; survives the f32 WAV
    parse as f64).
  - DC offset < -60 dBFS (worst across the four stress renders; -inf on
    exact silence).
  - Sweep click bound: max per-sample step <= 0.5 FS (a mid-level tone
    sweeps ~0.07; a hard click is ~1.0).
  - CPU: mean per-block process time < 2% of the 64-sample block at
    48 kHz (26.7 us); verdict reports mean and max.
  - Output peak bound on the +6 dBFS stress render: finite samples must
    stay <= --peak-limit (default 4.0 linear = +12 dBFS) so a runaway
    finite gain never reaches the monitors. Fails closed.
  - Fails closed: any missing/unparseable render or timing file fails
    the gate. Prints one verdict JSON; exit 1 on fail.
- `omarchy-studio synth compile|render|gate|install|run`:
  - `compile`: `.dsp` -> $FAUST2CLAP, `.cmajorpatch` -> $CMAJOR
    (defaults `faust2clap` / `cmaj`); removes the stale target .clap
    first, then requires it to exist after.
  - `render`: runs $SYNTH_RENDER (toolchain bench wrapper); deletes the
    six contract files + gate.ok first so stale renders can't pass, then
    enforces the contract — missing any file is a die.
  - `gate`: `$DSPGATE dspgate <dir> [extra args]`; forwards extras like
    `--peak-limit`; writes `gate.ok` verdict marker on PASS, removes
    it on FAIL.
  - `install`: `<file.clap> <render-dir>` — requires that dir's `gate.ok`;
    there is no ungated install path. Copies to `~/.clap/` (CLAP_DIR).
  - `run`: compile -> render -> gate -> install; install only after PASS.

## Verified

- `cargo test` (ear): 46/46 — dspgate.rs adds 8: clean pass, NaN/Inf/
  subnormal each fail, DC > -60 fails, sweep click fails, non-finite sweep samples fail
  (NaN slips max's accumulator, Inf skips the click guard),
  peak-over-limit fails closed + --peak-limit override,
  over-budget CPU + missing-file fail-closed, cpu_pct math.
- `test_studio_cli.sh` 103/103 (+25 synth: extension dispatch, no-toolchain
  fail-closed, empty-render contract, gate argv, run chain install,
  gate-fail aborts install).
- test_studio_status 22/22, test_plugin_floats 12/12; makepkg clean.

## NOT CHECKED (needs toolchain / host)

- Real `faust2clap` / `cmaj` argv beyond `<src>` / `compile <src>` — no
  toolchain on this host; env overrides isolate the difference.
- A real bench renderer (`SYNTH_RENDER` wrapper) producing the five WAVs
  + timing.txt — the contract is enforced but the renderer itself is
  toolchain-specific and unwritten (needs faust/cmajor on host).
- Actual .clap hot-load + DAW rescan (omarchy-audio-mcp path exists now
  that #20 merged).

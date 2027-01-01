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
    finite gain never reaches the monitors. Fails closed, including
    on a NaN/inf/non-positive --peak-limit (a bound that can never
    hold is a config bug, not a pass).
  - Fails closed: any missing/unparseable render or timing file fails
    the gate. Prints one verdict JSON; exit 1 on fail.
- `omarchy-studio synth compile|render|gate|install|run`:
  - `compile`: `.dsp` -> $FAUST2CLAP, `.cmajorpatch` -> $CMAJOR
    (defaults `faust2clap` / `cmaj`); removes the stale target .clap
    first, then requires it to exist after.
  - `render`: requires the compiled build up front (`<src>` itself if
    it is a .clap, else `<src minus ext>.clap`), runs $SYNTH_RENDER
    (toolchain bench wrapper) after deleting the six contract files +
    gate.ok + build.sha256 so stale outputs can't pass, enforces the
    contract — missing any file is a die — then records the build's
    sha256 into build.sha256.
  - `gate`: requires `build.sha256` (a dir without it was never made by
    `synth render`); runs `$DSPGATE dspgate <dir> [extra args]`,
    forwarding extras like `--peak-limit`; on PASS writes `gate.ok` =
    verdict JSON + `build_sha256=<hash>`, on FAIL removes it.
  - `install`: `<file.clap> <render-dir>` — requires that dir's `gate.ok`
    AND that the file's sha256 equals the `build_sha256=` the gate
    recorded, so only the measured build can be installed. Copies to
    `~/.clap/` (CLAP_DIR).
  - `run`: compile -> render -> gate -> install; install only after PASS.

## Verified

- `cargo test` (ear): 47/47 — dspgate.rs adds 9: clean pass, NaN/Inf/
  subnormal each fail, DC > -60 fails, sweep click fails, non-finite sweep samples fail
  (NaN slips max's accumulator, Inf skips the click guard),
  peak-over-limit fails closed + --peak-limit override,
  NaN/inf/zero/negative --peak-limit fails closed, over-budget CPU +
  missing-file fail-closed, cpu_pct math.
- `test_studio_cli.sh` 117/117 (+39 synth: extension dispatch, no-toolchain
  fail-closed, no-compiled-build refusal, build.sha256 recorded + wiped
  on re-render, gate refuses a dir without it, gate.ok binds
  build_sha256=, install refuses a .clap that is not the measured build,
  empty-render contract, stale-render invalidation, gated install
  refusals, gate-fail aborts install, --peak-limit passthrough).
- test_studio_status 22/22, test_plugin_floats 12/12; makepkg clean.

## NOT CHECKED (needs toolchain / host)

- Real `faust2clap` / `cmaj` argv beyond `<src>` / `compile <src>` — no
  toolchain on this host; env overrides isolate the difference.
- A real bench renderer (`SYNTH_RENDER` wrapper) producing the five WAVs and
  `timing.txt` — the contract is enforced but the renderer itself is
  toolchain-specific and unwritten (needs faust/cmajor on host).
- Actual .clap hot-load + DAW rescan (omarchy-audio-mcp path exists now
  that #20 merged).

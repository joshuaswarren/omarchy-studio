# Receipt — Prompt-to-CLAP CI gate triggers and plugin build/test stability (goal G20, 2026-12-31)

**Status: PASS.** The prompt-to-CLAP gate (`.github/workflows/synth-pipeline.yml`) starts for every
repository file its jobs read, and all plugin build/test work it covers is green in CI at the head of
main. Host claim unchanged: REAPER native PASS, Bitwig blocked upstream, Ardour not a native CLAP host.

Document: [`docs/pro-audio/clap-host-compatibility.md`](../docs/pro-audio/clap-host-compatibility.md)
· runbook: [`docs/prompt-to-clap-pipeline.md`](../docs/prompt-to-clap-pipeline.md)
· harness: `tests/test_clap_host_matrix.sh` · contract: `tests/test_clap_host_matrix.py`

## What changed

- **#101** (`87f1a68`) added `synth/**` and `tools/clap_tone.py` to both event filters: the gate's
  suites build `synth/templates/drum1983` and take the REAPER verdict from `tools/clap_tone.py`, and
  neither path started the gate.
- **#105** (`d21b406`) added `docs/prompt-to-clap-pipeline.md`,
  `docs/pro-audio/clap-host-compatibility.md`, `docs/pro-audio/clap-host-compatibility.json` and
  `receipts/2026-12-29-prompt-clap-reaper.md` to both filters, and made `clap-host-matrix` run
  `REQUIRE_REAPER=1 bash tests/test_clap_host_matrix.sh`, so CI fails when the REAPER probe cannot run
  instead of recording `skipped`. The contract test now parses each event's own `paths:` block and
  requires set equality with the files the jobs read, instead of counting occurrences in the file.

## Fail side — the old filter is really red, not merely different

At #105's head, replacing only `.github/workflows/synth-pipeline.yml` with main @ `1a64876`'s copy:

```sh
$ python3 tests/test_clap_host_matrix.py
FAIL: test_gate_triggers_on_every_source_it_runs (event='pull_request')
Items in the second set but not the first:
  'docs/prompt-to-clap-pipeline.md'
  'docs/pro-audio/clap-host-compatibility.md'
  'docs/pro-audio/clap-host-compatibility.json'
  'receipts/2026-12-29-prompt-clap-reaper.md'
Ran 13 tests ... FAILED (failures=3)
```

With the head workflow restored: `Ran 13 tests ... OK`.

## Runtime-read inventory

Every path either job reads, and the filter entry that covers it (both events):

| Read by the jobs | Covered by |
| :--- | :--- |
| `tests/test_synth_pipeline.sh`, the six suites, `tests/fixtures/**` | `tests/**` |
| `tools/ci-synth-suites.sh` | `tools/ci-synth-suites.sh` |
| `tools/clap_tone.py` (REAPER verdict) | `tools/clap_tone.py` |
| `packaging/omarchy-studio-base/**` — `omarchy-studio`, `clap-render.c`, `clap-validate.c`, `clap_safety.h` | `packaging/omarchy-studio-base/**` |
| `ear/**` — built by `cargo build`/`cargo test`, `DSPGATE` | `ear/**` |
| `synth/templates/drum1983` | `synth/**` |
| runbook, host matrix Markdown + JSON, REAPER receipt | four explicit entries (#105) |
| the workflow file itself | `.github/workflows/synth-pipeline.yml` |

Nothing under `benchmarks/` or `live/` is read from the tree by these two jobs (`live/` appears only as
CLI runtime state under a temp root in `tests/test_studio_cli.sh`), so no glob is missing and none of
the added entries is dead. The receipt requirement is derived from the matrix JSON's `pass` rows, so a
future pass claim without a matching filter entry fails the contract test rather than slipping through.

## Trigger proof on a doc-only change

A throwaway branch (PR #108, closed unmerged) appended one comment to `docs/prompt-to-clap-pipeline.md`
and changed nothing else. Run `52873486708`:

```
pipeline: success
clap-host-matrix: success
```

That is the case #105 fixes: before it, this diff started nothing. The `Track B3 CLAP scaffold`
workflow correctly did not run (no `plugins/track-b3/**` change).

## Plugin build and test — main @ d21b406

`Prompt-to-CLAP pipeline`, [run 52872923309](https://github.com/joshuaswarren/omarchy-studio/actions/runs/52872923309)
(push, attempt 1 and a re-run attempt 2, both SUCCESS):

```sh
REQUIRE_REAPER=1 bash tests/test_clap_host_matrix.sh      # step 7, success
```

| Suite | Result |
| :--- | :--- |
| `tests/test_synth_pipeline.sh` — prompt → Faust → `faust2clap --no-install` → B3.2 gate → install | 18 passed, 0 failed (`PASS`) |
| `tests/test_studio_cli.sh` | 323 passed |
| `tests/test_clap_render.sh` | 115 passed |
| `tests/test_clap_safety.sh` | 17 passed |
| `tests/test_asan_sweep.sh` | 62 passed |
| `tests/test_clap_render_profile.sh` | 103 passed |
| `tests/test_drum1983.sh` | 9 passed |
| `ear` `cargo test --release` | 211 passed, 0 failed (1 ignored) |

Installed-plugin reload measurement from the same run's log: a 997 Hz tone through the gate-installed
`.clap` reads −31.71 dBFS RMS at a 200 Hz cutoff and −3.92 dBFS RMS at 20 kHz.

Uploaded artifact `clap-host-results.json`:

```json
{"reaper":{"name":"REAPER 7.x","status":"pass","probe":"offline-render","rms_delta_db":-27.88,"exit":0},
 "bitwig":{"name":"Bitwig Studio 6","status":"skipped","probe":"pluginhost-cli","reason":"Bitwig PluginHost binary or xvfb-run missing"},
 "ardour":{"name":"Ardour 9","status":"unsupported","native_clap_host":false,"reason":"no CLAP plugin type in Ardour 9 ..."}}
```

`Track B3 CLAP scaffold`, [run 51879692330](https://github.com/joshuaswarren/omarchy-studio/actions/runs/51879692330)
(re-run on `bec96e5`): `build-and-host-test` SUCCESS, `track-b3-prompt.clap` and `track_b3_host_smoke`
built, `1/1 Test #1: host_smoke ... Passed`, 100% tests passed. `plugins/track-b3/**` and
`.github/workflows/track-b3.yml` are byte-identical between that commit and main, so the run still
describes today's scaffold.

## Local checks in this session

```sh
$ cmake -S plugins/track-b3 -B /tmp/tb3 -DCMAKE_BUILD_TYPE=Release && cmake --build /tmp/tb3 && ctest --test-dir /tmp/tb3
100% tests passed, 0 tests failed out of 1

$ python3 tests/test_clap_host_matrix.py
Ran 13 tests in 0.725s
OK
```

## Known limits

- Bitwig and Ardour rows are unchanged and unclaimed: Bitwig's headless `PluginHost` CLI still exits
  before `process()`, and Ardour 9 still has no native CLAP plugin type.
- `benchmarks/rtl/xrunc-clap.c` is a CLAP host harness that builds no `.clap` and no workflow runs it;
  it is not part of this gate.
- The `clap-wrapper` VST3 shim route in the runbook is compile-only evidence
  ([receipt](2026-12-30-clap-wrapper-build.md)); no plugin instantiation is claimed.

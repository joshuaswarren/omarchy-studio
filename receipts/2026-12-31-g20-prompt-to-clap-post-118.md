# Receipt — prompt-to-CLAP build and tests after #118 (goal G20, 2026-12-31)

**Status: PASS.** With #118 (`2d55ae3`) merged, the prompt-to-CLAP pipeline and the Track B3 plugin suite
both build and pass. These are build and offline-render results, not latency or live-host measurements.

## Which tree each run tested

| Workflow | Run | Tree |
| :--- | :--- | :--- |
| `Track B3 CLAP scaffold` | [52955590907](https://github.com/joshuaswarren/omarchy-studio/actions/runs/52955590907), push to `main` | `2d55ae3`, the #118 merge |
| `Prompt-to-CLAP pipeline` | [52960646780](https://github.com/joshuaswarren/omarchy-studio/actions/runs/52960646780), pull request #120 | `8ae7331`: `main` at `0a08548` (#119) plus `f7d5e13` |

The pipeline container has no git, so its checkout log prints no commit. `8ae7331` is the #120 merge ref from
the GitHub API: parents `0a08548` and `f7d5e13` (the run's `head_sha`), created 3 s before the run.

PR #118 changed only `plugins/track-b3/CMakeLists.txt` and `STATUS.md`. Neither is in the pipeline's path
filter, so the merge started no pipeline run: the last one on `main`,
[52952557683](https://github.com/joshuaswarren/omarchy-studio/actions/runs/52952557683), is on `ed55694`,
the commit before it. `f7d5e13` adds only a `workflow_dispatch` trigger to `synth-pipeline.yml`, so the
pipeline can also be started by hand on `main`:

```sh
gh workflow run synth-pipeline.yml --ref main
```

## Prompt-to-CLAP pipeline — run 52960646780

Arch `base-devel` container, x86_64, Faust 2.95.5, GCC 16.2.1. Both jobs succeeded.

| Suite | Result |
| :--- | :--- |
| `tests/test_synth_pipeline.sh` — prompt → Faust → `faust2clap` → B3.2 gate → install → reload | 18 passed, 0 failed |
| `tests/test_studio_cli.sh` | 323 passed, 0 failed |
| `tests/test_clap_render.sh` | 115 passed, 0 failed |
| `tests/test_clap_safety.sh` | 17 passed, 0 failed |
| `tests/test_asan_sweep.sh` | 62 passed, 0 failed |
| `tests/test_clap_render_profile.sh` | 103 passed, 0 failed |
| `tests/test_drum1983.sh` | 9 passed, 0 failed |
| `ear`: `cargo test --release` | 211 passed, 0 failed, 1 ignored |
| `tests/test_clap_host_matrix.py` | 13 tests, OK |
| `tests/test_clap_host_load.py` | 17 tests, OK |
| `tests/test_clap_host_matrix.sh` with `REQUIRE_REAPER=1` | REAPER offline render pass, output 27.88 dB RMS below the input tone (−15.05 → −42.93 dB) |

```
test_synth_pipeline: faust: FAUST Version 2.95.5 | x86_64 | CC=cc (GCC) 16.2.1 20260810
test_synth_pipeline: 997 Hz tone through the installed plugin: cutoff 200 Hz -> -31.71 dBFS RMS, cutoff 20 kHz -> -3.92 dBFS RMS
test_synth_pipeline: 18 passed, 0 failed
test_synth_pipeline: PASS
```

## Track B3 plugin suite — run 52955590907

GCC 15.2.0. `track-b3-prompt.clap` and its three test binaries built in every lane.

| Job | Lane | `ctest` |
| :--- | :--- | :--- |
| `build-and-host-test` | Release | 3/3 passed |
| `plugin-test-suite` | Release | 3/3 passed |
| `plugin-test-suite` | ASan + UBSan | 3/3 passed, with `sanitizer tests pinned with '/usr/bin/setarch -R' (ASLR off)` |

CI logs do not print the check counts, so both lanes were repeated locally (Debian 12, GCC 12.2.0, CMake
3.25.1) on the same `plugins/track-b3` tree, `3f9be12`:

```sh
cmake -S plugins/track-b3 -B build/b3 -DCMAKE_BUILD_TYPE=Release
cmake --build build/b3 --parallel && ctest --test-dir build/b3 -V
cmake -S plugins/track-b3 -B build/b3-asan -DCMAKE_BUILD_TYPE=Debug -DTRACK_B3_SANITIZERS=ON
cmake --build build/b3-asan --parallel && ctest --test-dir build/b3-asan -V
```

Each lane passed 3/3: `param_unit: 934 checks, 0 failed`, `track-b3 host smoke: ok`,
`b3-integration: PASS (1300 checks, 1 params, 64-frame blocks at 48000 Hz)`.

## Not covered

- CI skips Bitwig (not installed on the runner) and records Ardour as unsupported (no native CLAP plugin
  type). Live results for both are in the [host-load receipt](2026-12-31-clap-host-load.md).
- `Squeal CI share` failed on the #118 merge commit
  ([52955590941](https://github.com/joshuaswarren/omarchy-studio/actions/runs/52955590941)). It reported 339
  passed and 0 known failures, then hit its deadline with `tests/test_audio_mcp_eurorack.py` and
  `tests/test_ci_coreglass_specs.py` still running. The `main` run before #118
  ([52952557628](https://github.com/joshuaswarren/omarchy-studio/actions/runs/52952557628)) also hit its
  deadline with 2 files pending. Neither file is part of the prompt-to-CLAP build. The timeout is still open.

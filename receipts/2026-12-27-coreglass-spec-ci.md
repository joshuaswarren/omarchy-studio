# Receipt — Coreglass spec v1 CI gate

- Date: 2026-12-27
- Scope: `.github/workflows/coreglass-specs.yml`, `tools/ci_coreglass_specs.py`, `tests/test_ci_coreglass_specs.py`

## Why

Omarchy Studio CI did not run the Coreglass spec v1 bundle. The new workflow
pins one full `joshuaswarren/coreglass` commit, fetches that commit anonymously,
and runs the `coreglass check-specs` runner contained in the same checkout.
The wrapper refuses vacuous passes: the checkout must be exactly the pin, the
imported runner must come from that checkout, the bundle must be schema
`coreglass/spec-pack/v1`, the report must describe the bundle actually read,
and the numerics and anti-hang packs must be present.

## Verified here

Command, using the same pin as the workflow
(`f3ad0682c30bca126c8e54e566862dbc8bf805f9`):

```sh
python3 tools/ci_coreglass_specs.py \
  --coreglass /tmp/omarchy-studio-coreglass-pin \
  --pin f3ad0682c30bca126c8e54e566862dbc8bf805f9 \
  --report /tmp/coreglass-spec-report.json
```

Result: exit 0. The run checked 4 spec files and 64 invariants:

- `numerics.json`: 8 kernel-numerics invariants ok.
- `ane-safety.json`: 9 anti-hang invariants ok.
- `gpu-registers.json`: 7 GPU-register invariants ok.
- `ane-hardware.json`: 40 hardware-address invariants ok.

The same run planted 11 violations and required the real runner to reject each
one. These included the kernel/numerics failures this gate exists to catch:

- an fp16 rounding vector that is not nearest-even: rejected as `pack`
  `RND-F16-NEAREST-EVEN`;
- a top-k KL ceiling drifting from the enforcing code: rejected as `drift`
  `NUM-KL-TOP-K`;
- an fp16 output 2 ULP from its reference: rejected as `evidence`
  `NUM-ULP-ACCURACY`;
- one spilled AMD vector register: rejected as `evidence` `GPU-SPILL-AMD`;
- 48 registers on `sm_120`, leaving only 42 of 48 warps resident: rejected as
  `evidence` `GPU-OCC-NVIDIA`;
- one byte over the 48 KiB shared-memory ceiling: rejected as `evidence`
  `GPU-SMEM-BUDGET`.

Final output:

```text
coreglass spec gate: PASS (64 invariants hold at f3ad0682c30b; 11 planted violations rejected)
```

Hermetic gate tests plus the opt-in real-runner test:

```sh
COREGLASS_CHECKOUT=/tmp/omarchy-studio-coreglass-pin \
  python3 -m pytest -q tests/test_ci_coreglass_specs.py
```

Result: `24 passed in 8.05s`.

Negative control against the real pinned runner: copying the checkout and
changing one `RND-F16-NEAREST-EVEN` vector from `0x3c00` to `0x3c01` makes the
wrapper exit 1. Its output includes:

```text
kernel numerics       numerics.json          7 invariants  1 VIOLATED
[pack] RND-F16-NEAREST-EVEN (numerics.json: invariants[4]): vectors[0]: 0x1.002p+0 is stored as 0x3c00, not 0x3c01
coreglass spec gate: FAIL: check-specs rejected the bundle (exit 1): 1 violation
```

## GitHub CI verification

GitHub Actions run `52069086372` on pull request #83 completed `success` for
`Coreglass spec v1` at the branch head. Its log ends:

```text
coreglass spec gate: PASS (64 invariants hold at f3ad0682c30b; 11 planted violations rejected)
```

Run: <https://github.com/joshuaswarren/omarchy-studio/actions/runs/52069086372>

## Studio kernel evidence

The original check passed even with a tracked `mix.cu` and no measurements.
The workflow now passes `--studio .` to check the entire tracked tree. Each
standalone kernel recognized by `GPU_TARGETS` needs a tracked sibling such as
`mix.cu.coreglass.json`: `coreglass/spec-evidence/v1` with `source_sha256`
(the lowercase SHA-256 of the file bytes), `NUM-ULP-ACCURACY`, `GPU-SMEM-BUDGET`,
and matching `GPU-SPILL-*` and `GPU-OCC-*` observations. See `cuda_evidence`
in the tests for the shape, **not** for actual measurements. CI validates
submitted evidence; it does not execute GPU code or attest measurement origin.

With the same pin as above and `--studio` pointing at a temporary Git tree
containing `mix.cu` without a receipt, the command now exits 1:

```text
coreglass spec gate: FAIL: unverified kernel mix.cu: missing tracked mix.cu.coreglass.json
```

With `--studio .` on the current tree (no tracked GPU kernels):

```text
  Studio kernel observations: 0
coreglass spec gate: PASS (64 invariants hold at f3ad0682c30b; 11 planted violations rejected)
```

Using `COREGLASS_CHECKOUT` at the pin, `python3 -m pytest -q tests/test_ci_coreglass_specs.py`
exercised the real runner with a synthetic CUDA receipt: 40 registers on
`sm_120` passed, 48 failed as `evidence`, and `sm_999` failed as `unjudged`.

```text
34 passed in 26.81s
```

# Receipt — Coreglass kernel proof-receipt CI gate (G14)

- Date: 2027-01-01
- Scope: `.github/workflows/coreglass-kernel-proof-receipts.yml`, `tools/ci_coreglass_kernel_proofs.py`,
  `coreglass-kernels.json`, `tests/test_ci_coreglass_kernel_proofs.py`

## Why

Goal G14: a CI job named `coreglass-kernel-proof-receipts` that runs on every pull request and fails
when a registered kernel lacks a fresh Lean 4 proof receipt, or when that receipt is stale.

`coreglass-kernels.json` is the registry. Each row binds one GPU/ANE kernel source, one Lean 4 proof
file, and one receipt path. A receipt is the spec evidence written by Coreglass
`tools/lean_proof_bench.py`, plus binding fields: `kernel`, `proof`, `source_sha256` and
`proof_sha256`. Freshness is cryptographic, not wall-clock expiry: both digests must match the bytes
in the pull request, so a kernel or proof change without a regenerated receipt is stale. The gate
refuses untracked or symlinked kernel/proof/receipt files, reused receipts, duplicate kernels, and
registry rows with unknown fields, bad suffixes or escaping paths.

The workflow pins one full `joshuaswarren/coreglass` commit that carries
`specs/proof-coding.json` and the matching `coreglass check-specs` runner, fetches it anonymously,
and refuses anything that is not exactly that pin. Every run also sends a passing and a failing
Lean-proof control observation to the pinned runner; the passing control must be accepted and the
failing one rejected, so an empty registry cannot make the job vacuous. When receipts exist, the
runner must verify every one of them as `PROOF-LEAN4-KERNEL-PASS`.

## Verified here

Real pinned runner (`63f5841e1237315157c3b46d60898704decca6dc`, the workflow pin), against a
temporary Git tree carrying this branch's files:

Empty registry — non-vacuous pass:

```text
coreglass kernel proof receipts: joshuaswarren/coreglass at 63f5841e1237315157c3b46d60898704decca6dc, the pinned commit, runner coreglass
  spec pack: proof-coding.json (PROOF-LEAN4-KERNEL-PASS)
  registry: coreglass-kernels.json, 0 registered kernels
  control: valid Lean 4 proof evidence accepted
  control: failed Lean 4 proof evidence rejected
coreglass kernel proof receipts: PASS (0 registered kernels; controls non-vacuous)
```

One registered kernel (`kernels/mix.cu` <- `proofs/lean/mix_kernel.lean`) with a fresh receipt —
exit 0, and `--report` wrote the audit:

```json
{
  "schema": "omarchy-studio/coreglass-kernel-proof-receipts/v1",
  "coreglass": {"commit": "63f5841e1237315157c3b46d60898704decca6dc", "pinned": true},
  "registry": "coreglass-kernels.json",
  "registered_kernels": 1,
  "kernels": [{"kernel": "kernels/mix.cu", "proof": "proofs/lean/mix_kernel.lean",
               "receipt": "receipts/coreglass-proofs/mix.json", "proof_cases": 4,
               "lean_version": "Lean (version 4.5.0, linux)"}],
  "controls": {"valid_proof_evidence": "accepted", "failed_proof_evidence": "rejected"}
}
```

Each tampered tree exits 1 and names the reason:

```text
coreglass kernel proof receipts: FAIL: receipts/coreglass-proofs/mix.json: stale Lean 4 proof receipt for kernels/mix.cu: source_sha256 does not match the kernel bytes
coreglass kernel proof receipts: FAIL: receipts/coreglass-proofs/mix.json: stale Lean 4 proof receipt for kernels/mix.cu: proof_sha256 does not match the proof bytes
coreglass kernel proof receipts: FAIL: proof receipt receipts/coreglass-proofs/mix.json: missing tracked file
```

Hermetic suites (no Coreglass checkout needed) and the combined run with the existing spec-gate
tests:

```sh
python3 -m pytest -q tests/test_ci_coreglass_kernel_proofs.py
python3 -m pytest -q tests/test_ci_coreglass_kernel_proofs.py tests/test_ci_coreglass_specs.py
```

Results: `62 passed, 1 skipped` and `114 passed, 4 skipped` (the skips are the opt-in
`COREGLASS_PROOF_CHECKOUT` / `COREGLASS_CHECKOUT` real-runner tests). The suites cover the registry
contract, every receipt refusal above, vacuous or broken runners, and the workflow wiring.

## Limits

CI validates committed receipts; it does not execute Lean or attest that a receipt was produced by
a real Lean run. Authenticity rests on the Coreglass runner judging the receipt contents and on
review of the receipt diff. The registry covers GPU/ANE kernel suffixes (`KERNEL_TARGETS`) that
Coreglass spec evidence also covers; kernels are registered explicitly, not inferred by scanning.

## GitHub CI verification

Pull request [#162](https://github.com/joshuaswarren/omarchy-studio/pull/162) carries this branch
merged onto `main` (`f68c15b`). GitHub Actions run
[53190366147](https://github.com/joshuaswarren/omarchy-studio/actions/runs/53190366147), job
`coreglass-kernel-proof-receipts` (`pull_request` event), completed `success`; every step green,
including "registered kernel Lean 4 proof receipts are present, fresh, and judged by Coreglass".
The same pull-request head ran the other lanes green: `coreglass-spec-gate`, `docs-lint-and-links`,
`screen-to-action`, `smoke`, `pipeline` (with `ardour-host-load`, `ardour-saved-recall`,
`clap-host-matrix`), and CodeQL.

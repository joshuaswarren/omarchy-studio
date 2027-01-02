#!/usr/bin/env python3
"""Fail a pull request when a registered kernel has no fresh Lean 4 proof receipt.

`coreglass-kernels.json` is the registry. Each row binds one GPU/ANE kernel source, one Lean 4
proof file, and one receipt:

    {
      "schema": "omarchy-studio/coreglass-kernel-registry/v1",
      "kernels": [
        {"kernel": "kernels/mix.cu", "proof": "proofs/mix.lean",
         "receipt": "receipts/coreglass-proofs/mix.json"}
      ]
    }

A receipt is the spec-evidence JSON written by Coreglass `tools/lean_proof_bench.py`, plus the
binding fields `kernel`, `proof`, `source_sha256` and `proof_sha256`. Freshness is cryptographic,
not wall-clock expiry: the digests must match the kernel and proof bytes in the pull request. A
receipt is stale when either file changes without regenerating the receipt.

The pinned Coreglass checkout supplies both the `proof-coding` spec pack and the `coreglass
check-specs` runner. Every run also sends a passing and a failing control observation to that
runner; the passing control must be accepted and the failing one rejected, so an empty registry
cannot make this gate vacuous.

    python3 tools/ci_coreglass_kernel_proofs.py --coreglass DIR [--studio DIR] [--pin SHA]
        [--report FILE]
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import posixpath
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path, PurePosixPath

REPOSITORY = "joshuaswarren/coreglass"
REGISTRY_FILE = "coreglass-kernels.json"
REGISTRY_SCHEMA = "omarchy-studio/coreglass-kernel-registry/v1"
REPORT_SCHEMA = "omarchy-studio/coreglass-kernel-proof-receipts/v1"
EVIDENCE_SCHEMA = "coreglass/spec-evidence/v1"
SPEC_SCHEMA = "coreglass/spec-pack/v1"
SPEC_REPORT_SCHEMA = "coreglass/spec-check/v1"
PROOF_PACK = "proof-coding"
PROOF_INVARIANT = "PROOF-LEAN4-KERNEL-PASS"
RUNNER_TOOL = "tools/lean_proof_bench.py"
RUNNER_BENCHMARK = "lean4-kernel-proof-coding"

# The same kernel families that the Coreglass spec-evidence gate covers. Portable suffixes are
# registered explicitly; this gate does not infer registrations by scanning the tree.
KERNEL_SUFFIXES = {
    ".cu", ".cuh", ".ptx", ".cubin", ".metal", ".metallib", ".hip", ".hsaco",
    ".cl", ".comp", ".wgsl", ".spv", ".glsl", ".hlsl", ".sycl",
    ".mil", ".ane", ".hwx", ".anec", ".anep",
}

PASSING_CONTROL = {
    "invariant": PROOF_INVARIANT,
    "values": {
        "proofs_total": 3,
        "proofs_passed": 3,
        "proofs_failed": 0,
        "proof_shortcuts": 0,
        "pass_rate": 1.0,
    },
}


class GateError(Exception):
    """The gate cannot vouch for the proof receipts it was asked to check."""


def sha256_file(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def tracked_files(studio):
    """Tracked paths in `studio`, or GateError when even the inventory is unknown."""
    proc = subprocess.run(["git", "-C", str(studio), "ls-files", "-z"], capture_output=True, check=False)
    if proc.returncode:
        detail = proc.stderr.decode(errors="replace").strip()
        raise GateError(f"cannot enumerate Studio files: {detail or 'git ls-files failed'}")
    return set(proc.stdout.decode(errors="surrogateescape").split("\0")) - {""}


def relpath(value, field, row):
    """One canonical, repository-relative POSIX path from the registry."""
    where = f"kernel registry row {row}"
    if not isinstance(value, str) or not value:
        raise GateError(f"{where}: {field} must be a non-empty path")
    if "\0" in value or "\\" in value or PurePosixPath(value).is_absolute():
        raise GateError(f"{where}: {field} must be a repository-relative POSIX path: {value!r}")
    if posixpath.normpath(value) != value or value in (".", "..") or value.startswith("../"):
        raise GateError(f"{where}: {field} must be a clean relative path: {value!r}")
    if any(part == ".." for part in PurePosixPath(value).parts):
        raise GateError(f"{where}: {field} cannot leave the repository: {value!r}")
    return value


def regular_tracked_file(studio, tracked, name, kind):
    if name not in tracked:
        raise GateError(f"{kind} {name}: missing tracked file")
    path = studio / name
    if path.is_symlink() or not path.is_file():
        raise GateError(f"{kind} {name}: must be a regular file, not a symlink or directory")
    return path


def read_registry(studio, tracked):
    """Validated registry rows. Rows are dictionaries with kernel/proof/receipt paths."""
    registry = studio / REGISTRY_FILE
    if REGISTRY_FILE not in tracked:
        raise GateError(f"missing tracked {REGISTRY_FILE}: the kernel registry cannot be removed silently")
    try:
        doc = json.loads(registry.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise GateError(f"{REGISTRY_FILE}: cannot read the kernel registry: {exc}") from exc
    rows = doc.get("kernels") if isinstance(doc, dict) else None
    if not isinstance(doc, dict) or doc.get("schema") != REGISTRY_SCHEMA or not isinstance(rows, list):
        raise GateError(f"{REGISTRY_FILE}: expected schema {REGISTRY_SCHEMA} and a kernels list")

    entries, kernels, receipts = [], set(), set()
    for index, raw in enumerate(rows, 1):
        if not isinstance(raw, dict):
            raise GateError(f"kernel registry row {index}: expected an object")
        required = {"kernel", "proof", "receipt"}
        missing = sorted(required - set(raw))
        unknown = sorted(set(raw) - required)
        if missing or unknown:
            detail = []
            if missing:
                detail.append("missing " + ", ".join(missing))
            if unknown:
                detail.append("unknown " + ", ".join(unknown))
            raise GateError(f"kernel registry row {index}: {'; '.join(detail)}")
        entry = {field: relpath(raw[field], field, index) for field in sorted(required)}
        suffix = PurePosixPath(entry["kernel"]).suffix.lower()
        if suffix not in KERNEL_SUFFIXES:
            raise GateError(f"kernel registry row {index}: {entry['kernel']} is not a GPU/ANE kernel source")
        if PurePosixPath(entry["proof"]).suffix.lower() != ".lean":
            raise GateError(f"kernel registry row {index}: proof {entry['proof']} is not a Lean 4 file")
        if PurePosixPath(entry["receipt"]).suffix.lower() != ".json":
            raise GateError(f"kernel registry row {index}: receipt {entry['receipt']} is not JSON")
        if entry["kernel"] in kernels:
            raise GateError(f"kernel registry row {index}: duplicate kernel {entry['kernel']}")
        if entry["receipt"] in receipts:
            raise GateError(f"kernel registry row {index}: receipt {entry['receipt']} is reused")
        kernels.add(entry["kernel"])
        receipts.add(entry["receipt"])
        entry["row"] = index
        entry["kernel_path"] = regular_tracked_file(studio, tracked, entry["kernel"], "kernel")
        entry["proof_path"] = regular_tracked_file(studio, tracked, entry["proof"], "Lean 4 proof")
        entry["receipt_path"] = regular_tracked_file(studio, tracked, entry["receipt"], "proof receipt")
        entries.append(entry)
    return entries


def parse_time(value):
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value[:-1] + "+00:00" if value.endswith("Z") else value)
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else None


def receipt_document(entry):
    try:
        doc = json.loads(entry["receipt_path"].read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise GateError(f"{entry['receipt']}: cannot read the Lean 4 proof receipt: {exc}") from exc
    if not isinstance(doc, dict):
        raise GateError(f"{entry['receipt']}: expected a JSON object")
    return doc


def require_binding(doc, entry, kernel_digest, proof_digest):
    receipt = entry["receipt"]
    if doc.get("schema") != EVIDENCE_SCHEMA:
        raise GateError(f"{receipt}: expected schema {EVIDENCE_SCHEMA}")
    if doc.get("kernel") != entry["kernel"] or doc.get("proof") != entry["proof"]:
        raise GateError(f"{receipt}: missing or wrong kernel/proof binding for {entry['kernel']}")
    if doc.get("source_sha256") != kernel_digest:
        raise GateError(f"{receipt}: stale Lean 4 proof receipt for {entry['kernel']}: "
                        "source_sha256 does not match the kernel bytes")
    if doc.get("proof_sha256") != proof_digest:
        raise GateError(f"{receipt}: stale Lean 4 proof receipt for {entry['kernel']}: "
                        "proof_sha256 does not match the proof bytes")


def require_runner_metadata(doc, entry):
    receipt = entry["receipt"]
    runner = doc.get("runner")
    if not isinstance(runner, dict) or runner.get("tool") != RUNNER_TOOL or runner.get("benchmark") != RUNNER_BENCHMARK:
        raise GateError(f"{receipt}: not a Coreglass {RUNNER_BENCHMARK} receipt")
    lean = doc.get("lean")
    version = lean.get("version") if isinstance(lean, dict) else None
    if not isinstance(version, str) or "version 4." not in version:
        raise GateError(f"{receipt}: missing Lean 4 version metadata")
    if parse_time(doc.get("generated_at")) is None:
        raise GateError(f"{receipt}: missing or invalid generated_at timestamp")
    if doc.get("prov") != "measured":
        raise GateError(f"{receipt}: prov must be measured")


def case_rows(doc, entry, proof_digest):
    receipt = entry["receipt"]
    cases = doc.get("cases")
    if not isinstance(cases, list) or not cases or not all(isinstance(case, dict) for case in cases):
        raise GateError(f"{receipt}: missing Lean proof case rows")
    for index, case in enumerate(cases):
        where = f"{receipt} case {index + 1}"
        if not isinstance(case.get("file"), str) or not case["file"] or not isinstance(case.get("sha256"), str):
            raise GateError(f"{where}: missing proof file or sha256")
        if case.get("exit_code") != 0 or case.get("timed_out"):
            raise GateError(f"{where}: the Lean run did not exit cleanly")
        if case.get("ok") is not True or case.get("failures") not in ([], None):
            raise GateError(f"{where}: Lean proof did not pass cleanly")
        if case.get("shortcut_count") != 0 or case.get("forbidden_tokens") not in ([], None):
            raise GateError(f"{where}: proof shortcut count must be zero")
        report = case.get("axiom_report")
        if not isinstance(report, list) or not report or not all(isinstance(line, str) for line in report):
            raise GateError(f"{where}: missing the Lean kernel axiom report")
        if any("sorryAx" in line for line in report):
            raise GateError(f"{where}: the Lean kernel axiom report contains sorryAx")
    if not any(case.get("sha256") == proof_digest for case in cases):
        raise GateError(f"{receipt}: stale Lean 4 proof receipt for {entry['kernel']}: "
                        "no passing case matches the proof bytes")
    return cases


def consistent_observation(doc, entry, cases):
    receipt = entry["receipt"]
    observations = doc.get("observations")
    if not isinstance(observations, list) or len(observations) != 1 or not isinstance(observations[0], dict):
        raise GateError(f"{receipt}: expected exactly one {PROOF_INVARIANT} observation")
    observation = observations[0]
    if observation.get("invariant") != PROOF_INVARIANT or set(observation) - {"invariant", "values", "note"}:
        raise GateError(f"{receipt}: expected exactly one {PROOF_INVARIANT} observation")
    values = observation.get("values")
    if not isinstance(values, dict):
        raise GateError(f"{receipt}: missing proof-count values")
    total = len(cases)
    passed = sum(1 for case in cases if case["ok"] is True)
    shortcuts = sum(case.get("shortcut_count", 0) for case in cases)
    expected = {
        "proofs_total": total,
        "proofs_passed": passed,
        "proofs_failed": total - passed,
        "proof_shortcuts": shortcuts,
    }
    for field, want in expected.items():
        if values.get(field) != want:
            raise GateError(f"{receipt}: inconsistent {field}: receipt says {values.get(field)!r}, cases say {want}")
    rate = values.get("pass_rate")
    if not isinstance(rate, (int, float)) or abs(rate - (passed / total)) > 1e-12:
        raise GateError(f"{receipt}: inconsistent pass_rate")
    if doc.get("ok") is not True or passed != total or shortcuts:
        raise GateError(f"{receipt}: Lean 4 proof run did not pass")
    return {"invariant": PROOF_INVARIANT, "values": copy.deepcopy(values)}


def validate_receipt(entry):
    """One validated receipt, its evidence observation, and audit metadata for the report."""
    kernel_digest = sha256_file(entry["kernel_path"])
    proof_digest = sha256_file(entry["proof_path"])
    doc = receipt_document(entry)
    require_binding(doc, entry, kernel_digest, proof_digest)
    require_runner_metadata(doc, entry)
    cases = case_rows(doc, entry, proof_digest)
    observation = consistent_observation(doc, entry, cases)
    entry["observation"] = observation
    entry["audit"] = {
        "kernel": entry["kernel"],
        "proof": entry["proof"],
        "receipt": entry["receipt"],
        "source_sha256": kernel_digest,
        "proof_sha256": proof_digest,
        "generated_at": doc["generated_at"],
        "lean_version": doc["lean"]["version"],
        "proof_cases": len(cases),
    }
    return entry


def commit_of(checkout, pin):
    head = subprocess.run(["git", "-C", str(checkout), "rev-parse", "HEAD"], capture_output=True, text=True,
                          check=False)
    commit = head.stdout.strip() if head.returncode == 0 else None
    if pin and commit != pin:
        raise GateError(f"{checkout.name} is at {commit or 'no commit'}, not at the pinned {pin}")
    return commit


def runner_file(python, checkout):
    probe = subprocess.run([python, "-c", "import coreglass; print(coreglass.__file__ or '')"],
                           cwd=checkout, capture_output=True, text=True, check=False)
    if probe.returncode != 0 or not probe.stdout.strip():
        why = (probe.stderr or probe.stdout).strip().splitlines()[-1:] or ["it does not import"]
        raise GateError(f"{checkout} has no coreglass to run: {why[0]}")
    origin = Path(probe.stdout.strip()).resolve()
    if not origin.is_relative_to(checkout.resolve()):
        raise GateError(f"the coreglass that would run is {origin}, not the one in {checkout}")
    return origin


def proof_pack(specs):
    path = specs / "proof-coding.json"
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise GateError(f"the pinned Coreglass checkout has no readable proof-coding spec: {exc}") from exc
    rows = doc.get("invariants") if isinstance(doc, dict) else []
    ids = [row.get("id") for row in rows if isinstance(row, dict)]
    if (not isinstance(doc, dict) or doc.get("schema") != SPEC_SCHEMA or doc.get("pack") != PROOF_PACK
            or PROOF_INVARIANT not in ids):
        raise GateError("the pinned Coreglass checkout lacks the proof-coding Lean 4 invariant")
    return path


def run_runner(python, checkout, specs, evidence):
    command = [python, "-m", "coreglass", "check-specs", str(evidence), "--specs", str(specs), "--json"]
    proc = subprocess.run(command, cwd=checkout, capture_output=True, text=True, check=False)
    try:
        report = json.loads(proc.stdout)
    except ValueError:
        report = None
    return proc.returncode, report, proc.stderr.strip()


def valid_report(report):
    return (isinstance(report, dict) and report.get("schema") == SPEC_REPORT_SCHEMA
            and isinstance(report.get("ok"), bool) and isinstance(report.get("observations"), list)
            and isinstance(report.get("violations"), list))


def write_evidence(path, observations):
    path.write_text(json.dumps({"schema": EVIDENCE_SCHEMA, "observations": observations}, indent=2) + "\n",
                    encoding="utf-8")
    return path


def require_controls(python, checkout, specs, tmp, say):
    """Prove the pinned runner accepts valid proof evidence and rejects failed proof evidence."""
    passing = copy.deepcopy(PASSING_CONTROL)
    accepted = write_evidence(tmp / "control-pass.json", [passing])
    code, report, err = run_runner(python, checkout, specs, accepted)
    if code != 0 or not valid_report(report) or not report["ok"]:
        detail = err[-300:] if err else json.dumps(report)[:300] if report else "no spec-check report"
        raise GateError(f"the pinned runner rejected valid Lean proof evidence, so the gate is broken: {detail}")
    say("  control: valid Lean 4 proof evidence accepted")

    failing = copy.deepcopy(PASSING_CONTROL)
    failing["values"].update({"proofs_passed": 2, "proofs_failed": 1, "pass_rate": 2 / 3})
    rejected = write_evidence(tmp / "control-fail.json", [failing])
    code, report, err = run_runner(python, checkout, specs, rejected)
    found = isinstance(report, dict) and any(
        row.get("invariant") == PROOF_INVARIANT for row in report.get("violations", []) if isinstance(row, dict))
    if code != 1 or not valid_report(report) or report.get("ok") or not found:
        detail = err[-300:] if err else json.dumps(report)[:300] if report else "no spec-check report"
        raise GateError("the pinned runner did not reject a failed Lean proof control, so the gate is vacuous: "
                        + detail)
    say("  control: failed Lean 4 proof evidence rejected")


def require_receipts_accepted(python, checkout, specs, entries, tmp):
    observations = [entry["observation"] for entry in entries]
    if not observations:
        return None
    evidence = write_evidence(tmp / "registered-kernel-proofs.json", observations)
    code, report, err = run_runner(python, checkout, specs, evidence)
    if not valid_report(report):
        raise GateError(f"the pinned runner printed no {SPEC_REPORT_SCHEMA} report for kernel proof receipts")
    expected = [{"observation": index, "invariant": PROOF_INVARIANT, "ok": True}
                for index in range(len(observations))]
    if code != 0 or not report["ok"] or report.get("observations") != expected:
        detail = json.dumps(report.get("violations", []))[:500] if report else err[-500:]
        raise GateError(f"the pinned Coreglass runner rejected a registered kernel proof receipt: {detail}")
    return report


def gate(checkout, pin=None, report_file=None, python=sys.executable, out=sys.stdout, studio=Path(".")):
    """Validate every registered kernel proof receipt; return 0 only when the gate is non-vacuous."""

    def say(text=""):
        print(text, file=out, flush=True)

    checkout = Path(checkout)
    studio = Path(studio)
    commit = commit_of(checkout, pin)
    origin = runner_file(python, checkout)
    specs = checkout / "specs"
    pack = proof_pack(specs)
    say(f"coreglass kernel proof receipts: {REPOSITORY} at {commit or 'an unversioned tree'}"
        f"{', the pinned commit' if pin else ''}, runner {origin.parent.relative_to(checkout.resolve())}")
    say(f"  spec pack: {pack.name} ({PROOF_INVARIANT})")

    tracked = tracked_files(studio)
    rows = read_registry(studio, tracked)
    entries = [validate_receipt(row) for row in rows]
    say(f"  registry: {REGISTRY_FILE}, {len(entries)} registered kernel"
        f"{'s' if len(entries) != 1 else ''}")

    with tempfile.TemporaryDirectory(prefix="coreglass-kernel-proofs-") as folder:
        tmp = Path(folder)
        require_controls(python, checkout, specs, tmp, say)
        require_receipts_accepted(python, checkout, specs, entries, tmp)

    for entry in entries:
        say(f"  fresh: {entry['kernel']} <- {entry['proof']} ({entry['receipt']})")
    if report_file:
        report = {
            "schema": REPORT_SCHEMA,
            "coreglass": {"repository": REPOSITORY, "commit": commit, "pinned": bool(pin)},
            "registry": REGISTRY_FILE,
            "registered_kernels": len(entries),
            "kernels": [entry["audit"] for entry in entries],
            "controls": {"valid_proof_evidence": "accepted", "failed_proof_evidence": "rejected"},
        }
        Path(report_file).write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    say(f"coreglass kernel proof receipts: PASS ({len(entries)} registered kernel"
        f"{'s' if len(entries) != 1 else ''}; controls non-vacuous)")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0],
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--coreglass", type=Path, required=True,
                        help=f"a checkout of {REPOSITORY}: its specs/ folder and its runner")
    parser.add_argument("--studio", type=Path, default=Path("."), help="Studio git checkout (default: cwd)")
    parser.add_argument("--pin", metavar="SHA", help="the commit the Coreglass checkout must be at")
    parser.add_argument("--report", type=Path, metavar="FILE", help="write the gate receipt JSON here")
    args = parser.parse_args(argv)
    try:
        return gate(args.coreglass, args.pin, args.report, studio=args.studio)
    except GateError as exc:
        print(f"coreglass kernel proof receipts: FAIL: {exc}", flush=True)
        return 1


if __name__ == "__main__":
    sys.exit(main())

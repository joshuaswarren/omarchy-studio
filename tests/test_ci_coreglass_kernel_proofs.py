#!/usr/bin/env python3
"""The Lean 4 kernel proof-receipt gate (tools/ci_coreglass_kernel_proofs.py): what it accepts, and every way it must refuse.

Hermetic. A stand-in for `coreglass check-specs` keeps the command contract (a JSON report of schema
coreglass/spec-check/v1, exit 1 on a violation) over the proof-coding pack, so these tests cover the
gate, not Coreglass. The real runner runs in .github/workflows/coreglass-kernel-proof-receipts.yml
on the pinned Coreglass commit; to run it here, point COREGLASS_PROOF_CHECKOUT at a checkout.
"""

import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import ci_coreglass_kernel_proofs as gate

WORKFLOW = ROOT / ".github" / "workflows" / "coreglass-kernel-proof-receipts.yml"

PROOF_SPEC = {
    "schema": "coreglass/spec-pack/v1", "pack": "proof-coding",
    "title": "stand-in Lean 4 kernel proof-coding pack",
    "invariants": [{
        "id": gate.PROOF_INVARIANT, "kind": "limits",
        "statement": "the Lean 4 kernel proof-coding benchmark passes",
        "prov": "policy", "source": "stand-in",
        "metrics": {"proofs_total": {"min": 1}, "proofs_passed": {"min": 1},
                    "proofs_failed": {"min": 0, "max": 0}, "proof_shortcuts": {"min": 0, "max": 0},
                    "pass_rate": {"min": 1, "max": 1}},
    }],
}

# A stand-in coreglass checkout keeps the check-specs contract over the proof-coding pack only.
STAND_IN = '''
import json, sys

argv = sys.argv[1:]
evidence, specs = argv[1], argv[3]
doc = json.loads(open(evidence, encoding="utf-8").read())
report = {"schema": "coreglass/spec-check/v1", "specs": specs,
          "packs": [{"pack": "proof-coding", "file": "proof-coding.json", "invariants": 1}],
          "invariants": 1, "observations": [], "violations": [], "ok": True}
for i, obs in enumerate(doc.get("observations", [])):
    values = obs.get("values", {}) if isinstance(obs, dict) else {}
    problems = []
    if obs.get("invariant") != "PROOF-LEAN4-KERNEL-PASS":
        problems.append("it names no invariant of the pack")
    else:
        if values.get("proofs_total", 0) < 1:
            problems.append("too few proof files")
        if values.get("proofs_passed", 0) < 1:
            problems.append("no passing proof")
        if values.get("proofs_failed", 1) != 0:
            problems.append("a proof failed")
        if values.get("proof_shortcuts", 1) != 0:
            problems.append("a proof shortcut")
        if values.get("pass_rate") != 1:
            problems.append("the pass rate is below one")
    report["observations"].append({"observation": i, "invariant": obs.get("invariant"), "ok": not problems})
    if problems:
        report["violations"].append({"kind": "evidence", "invariant": obs.get("invariant"),
                                     "where": f"observations[{i}]", "detail": "; ".join(problems)})
report["ok"] = not report["violations"]
print(json.dumps(report))
sys.exit(0 if report["ok"] else 1)
'''


@pytest.fixture(autouse=True)
def runner_without_harness_hooks(monkeypatch):
    """Start the stand-in runner without the PYTHONPATH of whatever runs this suite.

    Squeal puts a start-up hook there that records each project file a child process imports. In a
    plain clone its pytest tmp dir is under .git/, so inside the project: the stand-in package was
    recorded under a path that is new on every run, and Squeal stored no result for this file.
    """
    monkeypatch.delenv("PYTHONPATH", raising=False)


def write_spec(checkout, name, doc):
    (checkout / "specs" / name).write_text(json.dumps(doc, indent=2) + "\n")


@pytest.fixture
def checkout():
    """A stand-in coreglass checkout: a git commit that carries the proof-coding pack and the runner.

    Outside the worktree, not in pytest's randomized tmp_path: gate.gate()
    spawns `python -c "import coreglass"` with cwd in this checkout, and on a
    runner where the worktree is a real .git directory squeal's input tracker
    records those imports as project inputs. Paths under tmp_path then change
    every run, no result can ever be recorded for this file ("3 runs in a row
    read paths no earlier run had read"), and CI's full-suite publish lane
    fails with this file "unknown" while all its tests pass. A directory
    outside the worktree is never a project input.
    """
    with tempfile.TemporaryDirectory(prefix="coreglass-stand-in.") as td:
        root = Path(td) / "coreglass"
        pkg = root / "coreglass"
        pkg.mkdir(parents=True)
        (root / "specs").mkdir()
        (pkg / "__init__.py").write_text("")
        (pkg / "__main__.py").write_text(STAND_IN)
        write_spec(root, "proof-coding.json", PROOF_SPEC)
        git(root, "init", "-q")
        git(root, "add", ".")
        git(root, "-c", "user.name=stand-in", "-c", "user.email=stand-in@example.org", "commit", "-qm", "stand-in")
        yield root


def git(studio, *args):
    return subprocess.run(["git", "-C", str(studio), *args], check=True, capture_output=True, text=True).stdout.strip()


def commit_all(studio):
    git(studio, "add", "-A")
    git(studio, "-c", "user.name=studio", "-c", "user.email=studio@example.org", "commit", "-qm", "studio")


@pytest.fixture
def studio(tmp_path):
    """A Studio checkout with the empty kernel registry committed."""
    root = tmp_path / "studio"
    git(tmp_path, "init", "-q", "studio")
    (root / gate.REGISTRY_FILE).write_text(
        json.dumps({"schema": gate.REGISTRY_SCHEMA, "kernels": []}, indent=2) + "\n")
    commit_all(root)
    return root


def attempt(checkout, studio, pin=None, **kwargs):
    """(exit code or None, the log) of one run of the gate, whether it passes or raises."""
    out = io.StringIO()
    try:
        return gate.gate(checkout, pin, out=out, studio=studio, **kwargs), out.getvalue()
    except gate.GateError as exc:
        return None, out.getvalue() + f"\nFAIL: {exc}"


PROOF_FILES = {
    "01_kernel_arithmetic.lean": "theorem proof_one : True := True.intro\n#print axioms proof_one\n",
    "02_bit_lanes.lean": "theorem proof_two : True := True.intro\n#print axioms proof_two\n",
    "03_memory_bounds.lean": "theorem proof_three : True := True.intro\n#print axioms proof_three\n",
    "mix_kernel.lean": "theorem mix_kernel : True := True.intro\n#print axioms mix_kernel\n",
}
KERNEL_TEXT = "__global__ void mix() {}\n"


def case_row(name, text):
    return {"file": name, "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(), "ok": True,
            "exit_code": 0, "timed_out": False, "elapsed_ms": 1,
            "axiom_report": [f"'{name.removesuffix('.lean')}' does not depend on any axioms"],
            "forbidden_tokens": [], "shortcut_count": 0, "failures": []}


def receipt_doc(kernel, proof, proof_text):
    cases = [case_row(name, text) for name, text in sorted(PROOF_FILES.items())]
    return {
        "schema": gate.EVIDENCE_SCHEMA, "generated_at": "2027-01-01T00:00:00Z", "prov": "measured",
        "runner": {"tool": gate.RUNNER_TOOL, "benchmark": gate.RUNNER_BENCHMARK},
        "lean": {"binary": "lean", "version": "Lean (version 4.5.0, linux)"},
        "kernel": kernel, "proof": proof,
        "source_sha256": hashlib.sha256(KERNEL_TEXT.encode("utf-8")).hexdigest(),
        "proof_sha256": hashlib.sha256(proof_text.encode("utf-8")).hexdigest(),
        "ok": True, "cases": cases,
        "observations": [{"invariant": gate.PROOF_INVARIANT, "values": {
            "proofs_total": len(cases), "proofs_passed": len(cases), "proofs_failed": 0,
            "proof_shortcuts": 0, "pass_rate": 1.0,
        }}],
    }


def register(studio, kernel="kernels/mix.cu", proof="proofs/lean/mix_kernel.lean",
             receipt="receipts/coreglass-proofs/mix.json", commit=True):
    """Add one registered kernel with a fresh receipt to `studio`."""
    proof_text = PROOF_FILES["mix_kernel.lean"]
    (studio / kernel).parent.mkdir(parents=True, exist_ok=True)
    (studio / kernel).write_text(KERNEL_TEXT)
    (studio / proof).parent.mkdir(parents=True, exist_ok=True)
    (studio / proof).write_text(proof_text)
    registry = json.loads((studio / gate.REGISTRY_FILE).read_text(encoding="utf-8"))
    registry["kernels"].append({"kernel": kernel, "proof": proof, "receipt": receipt})
    (studio / gate.REGISTRY_FILE).write_text(json.dumps(registry, indent=2) + "\n")
    doc = receipt_doc(kernel, proof, proof_text)
    (studio / receipt).parent.mkdir(parents=True, exist_ok=True)
    (studio / receipt).write_text(json.dumps(doc, indent=2) + "\n")
    if commit:
        commit_all(studio)
    return doc


def registered_receipt(studio, receipt="receipts/coreglass-proofs/mix.json"):
    return studio / receipt


# ---------------------------------------------------------------- the happy paths

def test_an_empty_registry_passes_through_non_vacuous_controls(checkout, studio, tmp_path):
    report = tmp_path / "report.json"
    code, log = attempt(checkout, studio, report_file=report)
    assert code == 0, log
    assert "control: valid Lean 4 proof evidence accepted" in log
    assert "control: failed Lean 4 proof evidence rejected" in log
    assert "0 registered kernels" in log
    doc = json.loads(report.read_text(encoding="utf-8"))
    assert doc["schema"] == gate.REPORT_SCHEMA and doc["registered_kernels"] == 0
    assert doc["controls"] == {"valid_proof_evidence": "accepted", "failed_proof_evidence": "rejected"}


def test_a_registered_kernel_with_a_fresh_receipt_passes_and_the_runner_judges_it(checkout, studio):
    register(studio)
    code, log = attempt(checkout, studio)
    assert code == 0, log
    assert "1 registered kernel;" in log
    assert "fresh: kernels/mix.cu <- proofs/lean/mix_kernel.lean (receipts/coreglass-proofs/mix.json)" in log


def test_two_registered_kernels_pass_when_both_receipts_are_fresh(checkout, studio):
    register(studio)
    register(studio, kernel="kernels/filter.metal", proof="proofs/lean/filter_kernel.lean",
             receipt="receipts/coreglass-proofs/filter.json")
    code, log = attempt(checkout, studio)
    assert code == 0 and "2 registered kernels" in log, log


def test_the_report_carries_the_receipt_audit(checkout, studio, tmp_path):
    register(studio)
    report = tmp_path / "report.json"
    assert attempt(checkout, studio, report_file=report)[0] == 0
    doc = json.loads(report.read_text(encoding="utf-8"))
    kernel = doc["kernels"][0]
    assert kernel["kernel"] == "kernels/mix.cu" and kernel["proof"] == "proofs/lean/mix_kernel.lean"
    assert kernel["source_sha256"] == hashlib.sha256(KERNEL_TEXT.encode()).hexdigest()
    assert kernel["proof_sha256"] == hashlib.sha256(PROOF_FILES["mix_kernel.lean"].encode()).hexdigest()
    assert kernel["lean_version"].startswith("Lean (version 4.5.0")


def test_the_pinned_commit_is_refused_when_it_is_not_the_pin(checkout, studio):
    code, log = attempt(checkout, studio, pin="0" * 40)
    assert code is None and "not at the pinned" in log


def test_main_gives_ci_the_exit_code(capsys, checkout, studio):
    assert gate.main(["--coreglass", str(checkout), "--studio", str(studio)]) == 0
    register(studio)
    (studio / "kernels/mix.cu").write_text("__global__ void mix(int n) {}\n")
    commit_all(studio)
    assert gate.main(["--coreglass", str(checkout), "--studio", str(studio)]) == 1
    assert gate.main(["--coreglass", str(checkout), "--studio", str(studio.parent / "gone")]) == 1
    assert capsys.readouterr().out.count("coreglass kernel proof receipts: FAIL") == 2


# ---------------------------------------------------------------- the registry

def test_a_missing_registry_fails_the_gate(checkout, studio):
    git(studio, "rm", "-f", gate.REGISTRY_FILE)
    commit_all(studio)
    code, log = attempt(checkout, studio)
    assert code is None and "missing tracked coreglass-kernels.json" in log


def test_a_broken_registry_fails_the_gate(checkout, studio):
    (studio / gate.REGISTRY_FILE).write_text("{")
    commit_all(studio)
    code, log = attempt(checkout, studio)
    assert code is None and "cannot read the kernel registry" in log


@pytest.mark.parametrize("change", [
    ("schema", lambda doc: doc.__setitem__("schema", "v2")),
    ("rows not objects", lambda doc: doc["kernels"].append(3)),
    ("missing field", lambda doc: doc["kernels"][0].pop("proof")),
    ("unknown field", lambda doc: doc["kernels"][0].__setitem__("note", "why")),
    ("duplicate kernel", lambda doc: doc["kernels"].append(dict(doc["kernels"][0], receipt="other.json"))),
    ("reused receipt", lambda doc: doc["kernels"].append(dict(doc["kernels"][0], kernel="kernels/again.cu"))),
    ("kernel suffix", lambda doc: doc["kernels"][0].__setitem__("kernel", "kernels/mix.c")),
    ("proof suffix", lambda doc: doc["kernels"][0].__setitem__("proof", "proofs/lean/mix_kernel.py")),
    ("receipt suffix", lambda doc: doc["kernels"][0].__setitem__("receipt", "receipts/mix.json.bak")),
    ("absolute path", lambda doc: doc["kernels"][0].__setitem__("kernel", "/etc/passwd")),
    ("escaping path", lambda doc: doc["kernels"][0].__setitem__("proof", "../proofs/lean/mix_kernel.lean")),
    ("backslash path", lambda doc: doc["kernels"][0].__setitem__("kernel", "kernels\\mix.cu")),
    ("unclean path", lambda doc: doc["kernels"][0].__setitem__("receipt", "./receipts/mix.json")),
])
def test_an_invalid_registry_row_fails_the_gate(checkout, studio, change):
    field, mutate = change
    register(studio)
    mutate_registry(studio, mutate)
    code, log = attempt(checkout, studio)
    assert code is None, f"{field} passed: {log}"
    assert "FAIL:" in log


def test_an_absent_registered_file_is_refused(checkout, studio):
    register(studio)
    (studio / "kernels/mix.cu").unlink()
    commit_all(studio)
    code, log = attempt(checkout, studio)
    assert code is None and "kernel kernels/mix.cu: missing tracked file" in log


def test_an_absent_proof_file_is_refused(checkout, studio):
    register(studio, commit=False)
    (studio / "proofs/lean/mix_kernel.lean").unlink()
    commit_all(studio)
    code, log = attempt(checkout, studio)
    assert code is None and "Lean 4 proof proofs/lean/mix_kernel.lean: missing tracked file" in log


def test_an_untracked_receipt_cannot_pass(checkout, studio):
    register(studio, commit=False)
    code, log = attempt(checkout, studio)
    assert code is None and "missing tracked file" in log and "kernels/mix.cu" in log


def test_a_symlinked_receipt_cannot_pass(checkout, studio):
    register(studio)
    receipt = registered_receipt(studio)
    receipt.unlink()
    receipt.symlink_to(studio / "proofs/lean/mix_kernel.lean")
    commit_all(studio)
    code, log = attempt(checkout, studio)
    assert code is None and "must be a regular file" in log


# ---------------------------------------------------------------- freshness

def test_a_stale_kernel_source_fails_the_gate(checkout, studio):
    register(studio)
    (studio / "kernels/mix.cu").write_text("__global__ void mix(int n) {}\n")
    commit_all(studio)
    code, log = attempt(checkout, studio)
    assert code is None
    assert "stale Lean 4 proof receipt for kernels/mix.cu" in log
    assert "source_sha256 does not match the kernel bytes" in log


def test_a_stale_proof_file_fails_the_gate(checkout, studio):
    register(studio)
    (studio / "proofs/lean/mix_kernel.lean").write_text(PROOF_FILES["mix_kernel.lean"] + "\n")
    commit_all(studio)
    code, log = attempt(checkout, studio)
    assert code is None
    assert "stale Lean 4 proof receipt for kernels/mix.cu" in log
    assert "proof_sha256 does not match the proof bytes" in log


def test_a_deleted_kernel_leaves_a_stale_registration(checkout, studio):
    register(studio)
    git(studio, "rm", "-f", "kernels/mix.cu")
    commit_all(studio)
    code, log = attempt(checkout, studio)
    assert code is None and "kernel kernels/mix.cu: missing tracked file" in log


def test_a_misbound_receipt_fails_the_gate(checkout, studio):
    doc = register(studio, commit=False)
    doc["kernel"] = "kernels/other.cu"
    registered_receipt(studio).write_text(json.dumps(doc, indent=2) + "\n")
    commit_all(studio)
    code, log = attempt(checkout, studio)
    assert code is None and "missing or wrong kernel/proof binding" in log


def test_a_misbound_proof_path_fails_the_gate(checkout, studio):
    doc = register(studio, commit=False)
    doc["proof"] = "proofs/lean/other_kernel.lean"
    registered_receipt(studio).write_text(json.dumps(doc, indent=2) + "\n")
    commit_all(studio)
    code, log = attempt(checkout, studio)
    assert code is None and "missing or wrong kernel/proof binding" in log


# ---------------------------------------------------------------- the receipt document

MUTATIONS = [
    ("schema", lambda d: d.__setitem__("schema", "coreglass/spec-evidence/v2")),
    ("not the proof benchmark", lambda d: d["runner"].__setitem__("tool", "tools/other.py")),
    ("no benchmark name", lambda d: d["runner"].pop("benchmark")),
    ("lean 3", lambda d: d["lean"].__setitem__("version", "Lean (version 3.5.0, linux)")),
    ("no lean version", lambda d: d["lean"].pop("version")),
    ("no timestamp", lambda d: d.pop("generated_at")),
    ("bad timestamp", lambda d: d.__setitem__("generated_at", "yesterday")),
    ("naive timestamp", lambda d: d.__setitem__("generated_at", "2027-01-01T00:00:00")),
    ("not measured", lambda d: d.__setitem__("prov", "synthetic")),
    ("no cases", lambda d: d.__setitem__("cases", [])),
    ("a failing case", lambda d: d["cases"][0].__setitem__("ok", False)),
    ("a case failure list", lambda d: d["cases"][0].__setitem__("failures", ["lean exited 1"])),
    ("a timed out case", lambda d: d["cases"][0].__setitem__("timed_out", True)),
    ("a nonzero exit", lambda d: d["cases"][0].__setitem__("exit_code", 1)),
    ("a shortcut", lambda d: d["cases"][0].__setitem__("shortcut_count", 1)),
    ("forbidden tokens", lambda d: d["cases"][0].__setitem__("forbidden_tokens", [{"token": "sorry", "line": 1}])),
    ("no axiom report", lambda d: d["cases"][0].__setitem__("axiom_report", [])),
    ("sorryAx", lambda d: d["cases"][0].__setitem__("axiom_report", ["'proof_one' depends on axioms: [sorryAx]"])),
    ("case drift", lambda d: d["cases"][-1].__setitem__("sha256", "0" * 64)),
    ("two observations", lambda d: d.__setitem__("observations", d["observations"] * 2)),
    ("wrong invariant", lambda d: d["observations"][0].__setitem__("invariant", "PROOF-OTHER")),
    ("values drift", lambda d: d["observations"][0]["values"].__setitem__("proofs_passed", 2)),
    ("pass_rate drift", lambda d: d["observations"][0]["values"].__setitem__("pass_rate", 0.5)),
    ("not ok", lambda d: d.__setitem__("ok", False)),
]


def mutate_receipt(studio, mutate):
    doc = json.loads(registered_receipt(studio).read_text(encoding="utf-8"))
    mutate(doc)
    registered_receipt(studio).write_text(json.dumps(doc, indent=2) + "\n")
    commit_all(studio)


def mutate_registry(studio, mutate):
    doc = json.loads((studio / gate.REGISTRY_FILE).read_text(encoding="utf-8"))
    mutate(doc)
    (studio / gate.REGISTRY_FILE).write_text(json.dumps(doc, indent=2) + "\n")
    commit_all(studio)


@pytest.mark.parametrize("change", MUTATIONS)
def test_a_broken_receipt_fails_the_gate(checkout, studio, change):
    field, mutate = change
    register(studio)
    mutate_receipt(studio, mutate)
    code, log = attempt(checkout, studio)
    assert code is None, f"{field} passed: {log}"
    assert "FAIL:" in log
    assert "receipts/coreglass-proofs/mix.json" in log


def test_an_unreadable_receipt_fails_the_gate(checkout, studio):
    register(studio)
    registered_receipt(studio).write_text("{")
    commit_all(studio)
    code, log = attempt(checkout, studio)
    assert code is None and "cannot read the Lean 4 proof receipt" in log


# ---------------------------------------------------------------- the pinned runner

def test_the_runner_must_be_the_one_in_the_checkout(checkout):
    # Out of the worktree, like the checkout fixture: the probe imports the
    # package through the symlink, and that import must not be a project input.
    with tempfile.TemporaryDirectory(prefix="coreglass-foreign.") as td:
        foreign = Path(td) / "elsewhere" / "coreglass"
        foreign.parent.mkdir()
        shutil.move(checkout / "coreglass", foreign)
        (checkout / "coreglass").symlink_to(foreign, target_is_directory=True)
        code, log = attempt(checkout, studio=Path(td) / "studio")
        assert code is None and "not the one in" in log and str(foreign) in log


def test_a_broken_runner_breaks_the_gate(checkout, studio, monkeypatch):
    register(studio)

    def broken(python, checkout_path, specs, evidence):
        return 2, None, "the runner is broken"

    monkeypatch.setattr(gate, "run_runner", broken)
    code, log = attempt(checkout, studio)
    assert code is None and "gate is broken" in log


def test_a_vacuous_runner_cannot_pass_the_gate(checkout, studio, monkeypatch):
    register(studio)

    def always_ok(python, checkout_path, specs, evidence):
        doc = json.loads(Path(evidence).read_text(encoding="utf-8"))
        report = {"schema": gate.SPEC_REPORT_SCHEMA, "specs": str(specs), "packs": [],
                  "invariants": 1, "violations": [], "ok": True,
                  "observations": [{"observation": i, "invariant": row.get("invariant"), "ok": True}
                                   for i, row in enumerate(doc.get("observations", []))]}
        return 0, report, ""

    monkeypatch.setattr(gate, "run_runner", always_ok)
    code, log = attempt(checkout, studio)
    assert code is None and "gate is vacuous" in log


def test_a_runner_that_drops_observations_cannot_pass(checkout, studio, monkeypatch):
    register(studio)

    def drops_rows(python, checkout_path, specs, evidence):
        doc = json.loads(Path(evidence).read_text(encoding="utf-8"))
        report = {"schema": gate.SPEC_REPORT_SCHEMA, "specs": str(specs), "packs": [],
                  "invariants": 1, "violations": [], "ok": True, "observations": []}
        assert doc["observations"]  # the gate really sent the receipts
        return 0, report, ""

    monkeypatch.setattr(gate, "run_runner", drops_rows)
    code, log = attempt(checkout, studio)
    assert code is None, log
    assert "gate is vacuous" in log


def test_a_checkout_without_the_proof_pack_is_refused(tmp_path):
    specs = tmp_path / "specs"
    specs.mkdir()
    with pytest.raises(gate.GateError, match="no readable proof-coding spec"):
        gate.proof_pack(specs)
    write_spec(tmp_path, "proof-coding.json", {"schema": "coreglass/spec-pack/v1", "pack": "other",
                                               "invariants": [{"id": "OTHER", "kind": "limits"}]})
    with pytest.raises(gate.GateError, match="proof-coding"):
        gate.proof_pack(tmp_path / "specs")


# ---------------------------------------------------------------- the workflow

def test_the_workflow_runs_the_gate_on_the_commit_it_pins():
    text = WORKFLOW.read_text(encoding="utf-8")
    pin = re.search(r"^\s+COREGLASS_PROOF_PIN_SHA: ([0-9a-f]{40})$", text, re.MULTILINE)
    assert pin, "the workflow must pin coreglass by one full commit"
    assert text.count(pin[1]) == 1, "the pin is named once and used by reference"
    assert 'coreglass.git "$COREGLASS_PROOF_PIN_SHA"' in text
    assert re.search(r"^jobs:\n  coreglass-kernel-proof-receipts:\n", text, re.MULTILINE), \
        "the CI job must be named coreglass-kernel-proof-receipts"
    gate_step = text.split("- name: registered kernel", 1)[1].split("\n      - uses:", 1)[0]
    assert "tools/ci_coreglass_kernel_proofs.py" in gate_step and '--pin "$COREGLASS_PROOF_PIN_SHA"' in gate_step
    assert "--studio ." in gate_step
    assert "continue-on-error" not in gate_step, "a missing or stale receipt must fail the check"
    assert re.search(r"^on:\n  push:\n    branches: \[main\]\n  pull_request:\n  workflow_dispatch:", text, re.MULTILINE), \
        "the gate must run on every pull request, not only on paths"


def test_the_repository_carries_the_registry():
    doc = json.loads((ROOT / gate.REGISTRY_FILE).read_text(encoding="utf-8"))
    assert doc["schema"] == gate.REGISTRY_SCHEMA and doc["kernels"] == []


# ---------------------------------------------------------------- the real runner

@pytest.fixture
def real():
    checkout = os.environ.get("COREGLASS_PROOF_CHECKOUT")
    if not checkout:
        pytest.skip("set COREGLASS_PROOF_CHECKOUT to run the real spec runner")
    return checkout


def test_the_real_runner_judges_fresh_registered_kernel_receipts(checkout, studio, real):
    register(studio)
    code, log = attempt(real, studio)
    assert code == 0 and "1 registered kernel" in log, log

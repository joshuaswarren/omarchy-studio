#!/usr/bin/env python3
"""The Coreglass spec gate (tools/ci_coreglass_specs.py): what it accepts, and every way it must refuse.

Hermetic. A stand-in for `coreglass check-specs` keeps the command contract (a JSON report of schema
coreglass/spec-check/v1, exit 1 on a violation) over a small bundle of the v1 schema, so these tests
cover the gate, not Coreglass. The real runner runs on the real bundle in
.github/workflows/coreglass-specs.yml; to run it here, point COREGLASS_CHECKOUT at a checkout.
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
import ci_coreglass_specs as gate

WORKFLOW = ROOT / ".github" / "workflows" / "coreglass-specs.yml"
SCHEMA = "coreglass/spec-pack/v1"

NUMERICS = {
    "schema": SCHEMA, "pack": "numerics", "title": "Bit parity, ULP tolerances and rounding contracts",
    "invariants": [
        {"id": "NUM-KL-TOP-K", "kind": "limits", "statement": "top-k KL ceiling", "prov": "policy", "source": "stand-in",
         "metrics": {"kl_nats": {"min": 0, "max": 0.01}, "top_k": {"min": 20, "max": 20}},
         "code": {"coreglass.gate:DEFAULT_KL_MAX": "@metrics.kl_nats.max",
                  "coreglass.gate:DEFAULT_KL_TOP_K": "@metrics.top_k.max"}},
        {"id": "NUM-ULP-ACCURACY", "kind": "ulp", "statement": "1 ULP of the reference", "prov": "policy",
         "source": "stand-in", "dtypes": ["f32", "f16", "bf16"], "max_ulp": 1},
        {"id": "RND-F16-NEAREST-EVEN", "kind": "rounding", "statement": "fp16 nearest, ties to even",
         "prov": "documented", "source": "stand-in", "format": "f16", "mode": "nearest-even",
         "vectors": [{"input": "0x1.002p+0", "bits": "0x3c00"}, {"input": "0x1.0020000000001p+0", "bits": "0x3c01"}]},
    ],
}
ANE_SAFETY = {
    "schema": SCHEMA, "pack": "ane-safety", "title": "Neural Engine safety and anti-hang bounds",
    "invariants": [
        {"id": "ANE-TM-TIMEOUT-RANGE", "kind": "limits", "statement": "tm_timeout_ms range", "prov": "documented",
         "source": "stand-in", "metrics": {"tm_timeout_ms": {"min": 100, "max": 10000}}},
        {"id": "ANE-TM-ABORT-LATENCY", "kind": "limits", "statement": "abort in under 2 s, not wedged",
         "prov": "documented", "source": "stand-in",
         "metrics": {"abort_ms": {"min": 0, "below": 2000}, "wedged": {"min": 0, "max": 0}}},
        {"id": "ANE-TM-RECOVERY", "kind": "sequence", "statement": "the log of a recovery, in order",
         "prov": "documented", "source": "stand-in",
         "in_order": ["tm completion failed: -110", "tm recovered: idle"], "forbid": ["recovery deferred"]},
        {"id": "ANE-WDT-TIMEOUT-RANGE", "kind": "limits", "statement": "watchdog range", "prov": "documented",
         "source": "stand-in", "metrics": {"wdt_timeout_sec": {"min": 5, "max": 120}}},
        {"id": "ANE-WDT-PET-INTERVAL", "kind": "relation", "statement": "petted twice per timeout",
         "prov": "documented", "source": "stand-in",
         "left": "ping_interval_sec", "right": "wdt_timeout_sec", "max_ratio": 0.5},
    ],
}
GPU_REGISTERS = {
    "schema": SCHEMA, "pack": "gpu-registers", "title": "GPU register ceilings",
    "invariants": [
        {"id": "GPU-SPILL-AMD", "kind": "limits", "statement": "no RADV register or scratch spill",
         "prov": "policy", "source": "stand-in",
         "metrics": {"spilled_vgprs": {"min": 0, "max": 0}, "spilled_sgprs": {"min": 0, "max": 0},
                    "scratch_bytes": {"min": 0, "max": 0}}},
        {"id": "GPU-OCC-NVIDIA", "kind": "occupancy", "statement": "every resident warp left resident",
         "prov": "documented", "source": "stand-in", "class_pattern": "sm_(\\d+)[a-z]*",
         "register_file": 65536, "grain": 8, "threads_per_unit": 32,
         "caps": {"120": 48}, "full_occupancy_registers": {"120": 40}},
        {"id": "GPU-SMEM-BUDGET", "kind": "limits", "statement": "48 KiB of shared memory", "prov": "policy",
         "source": "stand-in", "metrics": {"smem_bytes": {"min": 0, "max": 49152}},
         "code": {"coreglass.gate:DEFAULT_SMEM_BUDGET": "@metrics.smem_bytes.max"}},
    ],
}
ANE_HARDWARE = {
    "schema": SCHEMA, "pack": "ane-hardware",
    "invariants": [{"id": "ANE-BASE", "kind": "limits", "metrics": {"base": {"min": 1, "max": 1}}}],
}
STAND_IN_FILES = {"numerics.json": NUMERICS, "ane-safety.json": ANE_SAFETY,
                  "gpu-registers.json": GPU_REGISTERS, "ane-hardware.json": ANE_HARDWARE}
INVARIANTS = sum(len(pack["invariants"]) for pack in STAND_IN_FILES.values())



# The command contract of `coreglass check-specs`, with five of its kinds. Marker files beside the
# stand-in bend it the way a broken or lying runner would bend it:
#   BLIND                passes everything, planted or not
#   NO_REPORT            prints no report
#   EVIDENCE_CRASHES     refuses an evidence file with a usage error (exit 2)
#   WRONG_KIND           reports an evidence violation under another kind
#   EXIT0_WITH_VIOLATION lists the violation and still exits 0
#   LIES_ABOUT_BUNDLE    reports one pack of the bundle
#   LIES_IN_PLANTED      lies about the bundle only in a planted-violation run
#   MISCOUNTS            reports too few valid invariants
STAND_IN = '''
"""A stand-in for coreglass check-specs: the same command and report, five of its kinds."""
import argparse
import importlib
import json
import re
import struct
import sys
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent
FORMS = {"f16": (">e", ">H"), "f32": (">f", ">I")}


def stored(value, fmt):
    pack, unpack = FORMS[fmt]
    return struct.unpack(unpack, struct.pack(pack, value))[0]


def against_itself(inv):
    if inv["kind"] == "rounding":
        return [f"vectors[{i}]: {v['input']} is stored as {stored(float.fromhex(v['input']), inv['format']):#x}, "
                f"not {v['bits']}"
                for i, v in enumerate(inv["vectors"])
                if stored(float.fromhex(v["input"]), inv["format"]) != int(v["bits"], 16)]
    if inv["kind"] == "limits":
        return [f"metrics.{name}: no number is within these bounds"
                for name, bounds in inv["metrics"].items()
                if "min" in bounds and "max" in bounds and bounds["min"] > bounds["max"]]
    return []


def against_the_code(inv):
    out = []
    for target, field in inv.get("code", {}).items():
        module, name = target.split(":")
        want = inv
        for part in field[1:].split("."):
            want = want[part]
        have = getattr(importlib.import_module(module), name)
        if have != want:
            out.append(f"{target} is {have!r} in the code and {want!r} in the spec")
    return out


def against_evidence(inv, obs):
    if inv["kind"] == "limits":
        out = [f"{name}: not measured" for name in inv["metrics"] if name not in obs["values"]]
        for name, bounds in inv["metrics"].items():
            value = obs["values"].get(name)
            out += [f"{name} is {value}; {side} {bounds[side]}" for side in ("min", "max")
                    if value is not None and side in bounds
                    and (value < bounds[side] if side == "min" else value > bounds[side])]
        return out
    if inv["kind"] == "relation":
        values = obs["values"]
        if values[inv["left"]] > inv["max_ratio"] * values[inv["right"]]:
            return [f"{inv['left']} is {values[inv['left']]}, more than {inv['max_ratio']} x {inv['right']}"]
        return []
    if inv["kind"] == "sequence":
        at, out = 0, []
        for wanted in inv["in_order"]:
            found = next((i for i in range(at, len(obs["lines"])) if wanted in obs["lines"][i]), None)
            if found is None:
                out.append(f"no line with {wanted!r} after the lines before it")
                break
            at = found + 1
        return out
    if inv["kind"] == "occupancy":
        match = re.fullmatch(inv["class_pattern"], obs["class"])
        if match is None or match.group(1) not in inv["caps"]:
            return [f"no occupancy table for {obs['class']}"]
        key = match.group(1)
        registers = obs["registers"]
        full = inv["full_occupancy_registers"][key]
        if registers <= full:
            return []
        resident = min(inv["caps"][key], inv["register_file"] // (registers * inv["threads_per_unit"]))
        return [f"{registers} registers leave {resident} of {inv['caps'][key]} resident; up to {full} leave all"]
    if inv["kind"] == "ulp":
        pack, unpack = FORMS[obs["dtype"]]
        bits = [struct.unpack(unpack, struct.pack(pack, x))[0] for x in (obs["candidate"][0], obs["reference"][0])]
        return [] if abs(bits[0] - bits[1]) <= inv["max_ulp"] else [
            f"[0]: {obs['candidate'][0]!r} and {obs['reference'][0]!r} are {abs(bits[0] - bits[1])} ULP apart in "
            f"{obs['dtype']}; at most {inv['max_ulp']}"]
    return ["unknown kind"]


def main():
    parser = argparse.ArgumentParser(prog="coreglass")
    parser.add_argument("command")
    parser.add_argument("evidence", nargs="?")
    parser.add_argument("--specs", required=True)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    if args.command != "check-specs":
        sys.exit("usage: coreglass: unknown command " + args.command)
    blind = (PACKAGE / "BLIND").exists()
    if (PACKAGE / "NO_REPORT").exists():
        print("nothing to report")
        sys.exit(0)
    if args.evidence and (PACKAGE / "EVIDENCE_CRASHES").exists():
        print("usage: coreglass check-specs: cannot read this evidence file", file=sys.stderr)
        sys.exit(2)
    evidence_kind = "unjudged" if (PACKAGE / "WRONG_KIND").exists() else "evidence"
    invariants, violations, packs = {}, [], []
    for path in sorted(Path(args.specs).glob("*.json")):
        doc = json.loads(path.read_text())
        packs.append({"file": path.name, "pack": doc["pack"], "invariants": 0})
        for i, inv in enumerate(doc["invariants"]):
            where = f"{path.name}: invariants[{i}]"
            problems = [] if blind else against_itself(inv)
            violations += [{"kind": "pack", "invariant": inv["id"], "where": where, "detail": p} for p in problems]
            violations += [{"kind": "drift", "invariant": inv["id"], "where": where, "detail": d}
                           for d in against_the_code(inv)] if not problems else []
            if not problems:
                invariants[inv["id"]] = inv
                packs[-1]["invariants"] += 1
    if args.evidence and not blind:
        for i, obs in enumerate(json.loads(Path(args.evidence).read_text())["observations"]):
            inv = invariants.get(obs.get("invariant"))
            problems = ["it names no invariant of the pack"] if inv is None else against_evidence(inv, obs)
            violations += [{"kind": evidence_kind, "invariant": obs.get("invariant"), "where": f"observations[{i}]",
                            "detail": p} for p in problems]
    if (PACKAGE / "LIES_ABOUT_BUNDLE").exists():
        packs = packs[:1]
    planted_run = args.evidence is not None or Path(args.specs) != PACKAGE.parent / "specs"
    if (PACKAGE / "LIES_IN_PLANTED").exists() and planted_run:
        packs = packs[:1]
    report = {"schema": "coreglass/spec-check/v1", "specs": args.specs, "packs": packs,
              "invariants": 1 if (PACKAGE / "MISCOUNTS").exists() else len(invariants),
              "evidence": args.evidence, "observations": [], "violations": violations, "ok": not violations}
    print(json.dumps(report))
    sys.exit(0 if report["ok"] or (PACKAGE / "EXIT0_WITH_VIOLATION").exists() else 1)


if __name__ == "__main__":
    main()
'''


def write_spec(checkout, name, doc):
    (checkout / "specs" / name).write_text(json.dumps(doc, indent=2) + "\n")


@pytest.fixture
def scratch():
    # In CI Squeal puts pytest's tmp_path inside .git/squeal. Executing a
    # generated package there makes each random fixture directory look like
    # a new repository input. Keep the generated stand-ins in system temp.
    with tempfile.TemporaryDirectory(prefix="omarchy-coreglass-") as directory:
        yield Path(directory)


@pytest.fixture
def checkout(scratch, monkeypatch):
    """A stand-in coreglass checkout: a git commit that holds a small v1 bundle and the stand-in runner."""
    root = scratch / "coreglass"
    pkg = root / "coreglass"
    pkg.mkdir(parents=True)
    (root / "specs").mkdir()
    (pkg / "__init__.py").write_text("")
    (pkg / "__main__.py").write_text(STAND_IN)
    (pkg / "spec_check.py").write_text("# the runner module of the pinned commit\n")
    (pkg / "gate.py").write_text("DEFAULT_KL_MAX = 0.01\nDEFAULT_KL_TOP_K = 20\nDEFAULT_SMEM_BUDGET = 49152\n")
    for name, doc in STAND_IN_FILES.items():
        write_spec(root, name, doc)
    git(root, "init", "-q")
    git(root, "add", ".")
    git(root, "-c", "user.name=stand-in", "-c", "user.email=stand-in@example.org", "commit", "-qm", "stand-in")
    with monkeypatch.context() as patch:
        # Keep the stand-in independent of real kernels in the caller's checkout.
        patch.chdir(root)
        yield root


def git(checkout, *args):
    return subprocess.run(["git", "-C", str(checkout), *args], check=True, capture_output=True, text=True).stdout.strip()


def attempt(checkout, pin=None, **kwargs):
    """(exit code or None, the log) of one run of the gate, whether it passes or raises."""
    out = io.StringIO()
    try:
        return gate.gate(checkout, pin, out=out, **kwargs), out.getvalue()
    except gate.GateError as exc:
        return None, out.getvalue() + f"\nFAIL: {exc}"


def test_a_bundle_that_holds_passes_and_the_log_names_what_ran(checkout):
    code, log = attempt(checkout)
    assert code == 0
    assert "kernel numerics       numerics.json          3 invariants  ok" in log
    assert "anti-hang             ane-safety.json        5 invariants  ok" in log
    assert "GPU register ceilings gpu-registers.json     3 invariants  ok" in log
    assert "NUM-KL-TOP-K NUM-ULP-ACCURACY RND-F16-NEAREST-EVEN" in log
    assert f"planted violations, each of which must fail the pipeline: {len(gate.PLANTED)}" in log
    for control in gate.PLANTED:
        assert f"rejected  {gate.ROLES[control.pack]:<22}{control.kind:<9}{control.invariant}" in log
    short = git(checkout, "rev-parse", "HEAD")[:12]
    assert f"PASS ({INVARIANTS} invariants hold at {short}; {len(gate.PLANTED)} planted violations rejected)" in log
    assert "FAIL" not in log


def test_the_checkout_must_be_at_the_pin(checkout):
    head = git(checkout, "rev-parse", "HEAD")
    code, log = attempt(checkout, head)
    assert code == 0 and f"at {head}, the pinned commit" in log
    code, log = attempt(checkout, "0" * 40)
    assert code is None and f"is at {head}, not at the pinned {'0' * 40}" in log


def test_a_violated_bundle_fails_the_gate_and_the_log_says_which_invariant(checkout):
    numerics = json.loads(json.dumps(NUMERICS))
    numerics["invariants"][2]["vectors"][0]["bits"] = "0x3c01"
    write_spec(checkout, "numerics.json", numerics)
    code, log = attempt(checkout)
    assert code is None and "check-specs rejected the bundle (exit 1): 1 violation" in log
    assert "kernel numerics       numerics.json          2 invariants  1 VIOLATED" in log
    assert "[pack] RND-F16-NEAREST-EVEN (numerics.json: invariants[2]): vectors[0]" in log
    assert "planted violations" not in log  # a bundle that fails is not planted on


@pytest.mark.parametrize("marker, how", [
    ("BLIND", "it exited 0"),
    ("EVIDENCE_CRASHES", "it exited 2: usage: coreglass check-specs"),
    ("WRONG_KIND", "it failed for another reason"),
    ("EXIT0_WITH_VIOLATION", "it exited 0"),
])
def test_a_runner_that_passes_or_dodges_a_planted_violation_is_a_vacuous_gate(checkout, marker, how):
    (checkout / "coreglass" / marker).touch()
    code, log = attempt(checkout)
    assert code is None and "the gate is vacuous" in log and how in log


def test_a_planted_violation_counts_as_rejected_only_when_the_runner_says_so():
    """The verdict of a planted run is read as strictly as the bundle's: exit 1, a readable report
    that is not ok, and this violation of this kind. Anything else is not a rejection."""
    control = next(c for c in gate.PLANTED if c.invariant == "NUM-ULP-ACCURACY")
    hit = {"kind": "evidence", "invariant": "NUM-ULP-ACCURACY", "where": "observations[0]", "detail": "2 ULP apart"}
    report = {"schema": "coreglass/spec-check/v1", "packs": [], "invariants": 0, "evidence": "e.json",
              "observations": [], "violations": [hit], "ok": False}
    assert gate.rejected(control, 1, report, "") == hit
    for code, other, why in [
        (0, report, "it exited 0"),                                    # listed, but the job would pass
        (1, {**report, "violations": [{**hit, "kind": "unjudged"}]}, "another reason"),
        (1, {**report, "violations": [{**hit, "invariant": "NUM-KL-TOP-K"}]}, "another reason"),
        (1, {**report, "ok": True}, "ok does not follow"),              # a report that contradicts itself
        (1, {"violations": [hit], "ok": False}, "printed no coreglass/spec-check/v1 report"),
        (1, {**report, "invariants": "9"}, "printed no coreglass/spec-check/v1 report"),
        (1, {**report, "violations": ["2 ULP apart"]}, "not an object"),  # not a traceback either
        (1, None, "printed no coreglass/spec-check/v1 report"),
        (2, None, "it exited 2: usage: coreglass check-specs"),
    ]:
        with pytest.raises(gate.GateError, match="vacuous") as refused:
            gate.rejected(control, code, other, "usage: coreglass check-specs")
        assert why in str(refused.value), (code, why, str(refused.value))


def test_a_report_with_something_that_is_not_a_violation_in_its_list_is_refused():
    """No traceback on a lying runner: the bundle's own report is read with the same care."""
    report = {"schema": "coreglass/spec-check/v1", "packs": [], "invariants": 0, "evidence": None,
              "observations": [], "violations": ["x"], "ok": False}
    with pytest.raises(gate.GateError, match="not an object"):
        gate.read_report(report)
    with pytest.raises(gate.GateError, match="not an object"):
        gate.read_report({**report, "violations": [], "ok": True, "packs": ["numerics"]})
    clean = {**report, "violations": [], "ok": True}
    assert gate.read_report(clean) is clean
    for field, invalid in (("schema", "v2"), ("ok", 1), ("invariants", -1), ("invariants", True),
                           ("packs", {}), ("violations", {})):
        with pytest.raises(gate.GateError, match="printed no coreglass/spec-check/v1 report"):
            gate.read_report({**clean, field: invalid})


@pytest.mark.parametrize("marker, how", [
    ("LIES_ABOUT_BUNDLE", "it names ane-hardware (ane-hardware.json); the bundle is ane-hardware (ane-hardware.json), "
                          "ane-safety (ane-safety.json), gpu-registers (gpu-registers.json), numerics (numerics.json)"),
    ("MISCOUNTS", f"says ok with 1 valid invariants; the bundle has {INVARIANTS} rows"),
    ("NO_REPORT", "printed no coreglass/spec-check/v1 report"),
    ("LIES_IN_PLANTED", "the report is not about the bundle that was read"),
])
def test_a_report_that_is_not_about_the_bundle_that_was_read_cannot_pass(checkout, marker, how):
    (checkout / "coreglass" / marker).touch()
    code, log = attempt(checkout)
    assert code is None and how in log and "PASS" not in log


@pytest.mark.parametrize("name, pack, reason", [
    ("again.json", GPU_REGISTERS, "gpu-registers.json claims the pack gpu-registers that again.json also claims"),
    ("numerics.json", {**NUMERICS, "schema": "coreglass/spec-pack/v2"}, "numerics.json is not a coreglass/spec-pack/v1 file"),
    ("ane-hardware.json", {**ANE_HARDWARE, "invariants": []}, "ane-hardware.json is not a coreglass/spec-pack/v1 file"),
])
def test_duplicate_wrong_version_or_empty_pack_fails(checkout, name, pack, reason):
    write_spec(checkout, name, pack)
    code, log = attempt(checkout)
    assert code is None and reason in log


@pytest.mark.parametrize("pack", ["numerics", "gpu-registers", "ane-safety", "ane-hardware"])
def test_the_bundle_must_carry_the_checks_the_gate_exists_for(checkout, pack):
    (checkout / "specs" / f"{pack}.json").unlink()
    code, log = attempt(checkout)
    assert code is None and f"the bundle has no {pack} pack" in log
    assert "PASS" not in log


def test_malformed_or_absent_bundle_fails(checkout):
    (checkout / "specs" / "ane-hardware.json").write_text("{")
    with pytest.raises(gate.GateError, match="ane-hardware.json is not JSON"):
        gate.bundle(checkout / "specs")
    with pytest.raises(gate.GateError, match="no spec files"):
        gate.bundle(checkout / "absent")


def test_a_planted_violation_the_new_bundle_cannot_hold_stops_the_gate(checkout):
    """A pin bump that renames an invariant: the control is rewritten on purpose, not skipped."""
    write_spec(checkout, "numerics.json", {**NUMERICS, "invariants": NUMERICS["invariants"][:2]})
    code, log = attempt(checkout)
    assert code is None and "cannot plant a violation: numerics.json has no RND-F16-NEAREST-EVEN" in log
    assert "rewrite this control for the new pin" in log


def test_the_runner_must_be_the_one_in_the_checkout(scratch, checkout):
    foreign = scratch / "elsewhere" / "coreglass"
    foreign.parent.mkdir()
    shutil.move(checkout / "coreglass", foreign)
    (checkout / "coreglass").symlink_to(foreign, target_is_directory=True)
    code, log = attempt(checkout)
    assert code is None and "not the one in" in log and str(foreign) in log


def test_a_checkout_from_before_the_runner_is_refused(checkout):
    (checkout / "coreglass" / "spec_check.py").unlink()
    code, log = attempt(checkout)
    assert code is None and "predates the spec runner" in log


def test_the_report_file_holds_the_runners_report_of_the_bundle(checkout, scratch):
    report = scratch / "report.json"
    assert attempt(checkout, report_file=report)[0] == 0
    doc = json.loads(report.read_text())
    assert doc["schema"] == "coreglass/spec-check/v1" and doc["ok"] is True
    assert doc["invariants"] == INVARIANTS
    assert [p["pack"] for p in doc["packs"]] == ["ane-hardware", "ane-safety", "gpu-registers", "numerics"]


def test_main_gives_ci_the_exit_code(capsys, checkout):
    assert gate.main(["--coreglass", str(checkout)]) == 0
    assert gate.main(["--coreglass", str(checkout), "--pin", "0" * 40]) == 1
    assert gate.main(["--coreglass", str(checkout.parent / "elsewhere")]) == 1
    assert capsys.readouterr().out.count("coreglass spec gate: FAIL") == 2


def test_the_workflow_runs_the_gate_on_the_commit_it_pins():
    text = WORKFLOW.read_text()
    pin = re.search(r"^\s+COREGLASS_PIN_SHA: ([0-9a-f]{40})$", text, re.M)
    assert pin, "the workflow must pin coreglass by one full commit"
    assert text.count(pin[1]) == 1, "the pin is named once and used by reference"
    assert 'coreglass.git "$COREGLASS_PIN_SHA"' in text
    gate_step = text.split("- name: Coreglass spec runner", 1)[1].split("\n      - uses:", 1)[0]
    assert "tools/ci_coreglass_specs.py" in gate_step and '--pin "$COREGLASS_PIN_SHA"' in gate_step
    assert "continue-on-error" not in gate_step, "a spec violation must fail the check"
    assert "--studio ." in gate_step
    assert re.search(r"^on:\n  push:\n    branches: \[main\]\n  pull_request:\n  workflow_dispatch:", text, re.M)
    assert re.search(r"^jobs:\n  coreglass-spec-gate:\n", text, re.M)


@pytest.fixture
def studio(scratch):
    root = scratch / "studio"
    git(scratch, "init", "-q", "studio")
    kernel = root / "mix.cu"
    kernel.write_text("__global__ void mix() {}\n")
    git(root, "add", kernel.name)
    return root


@pytest.mark.parametrize("ext", ["cu", "cubin", "hsaco", "metallib", "sycl", "mil", "ANE", "hwx", "anec", "anep"])
def test_unverified_studio_kernel_fails_even_if_bundle_holds(checkout, studio, capsys, ext):
    git(studio, "mv", "mix.cu", f"pass two.{ext}")
    assert gate.main(["--coreglass", str(checkout), "--studio", str(studio)]) == 1
    assert f"missing tracked pass two.{ext}.coreglass.json" in capsys.readouterr().out


def test_untracked_or_unreadable_receipt_cannot_pass(studio):
    receipt = studio / "mix.cu.coreglass.json"
    receipt.write_text(json.dumps(cuda_evidence(studio / "mix.cu")))
    with pytest.raises(gate.GateError, match="missing tracked"):
        gate.kernel_observations(studio)
    git(studio, "add", receipt.name)
    receipt.write_text("{")
    with pytest.raises(gate.GateError, match="cannot verify"):
        gate.kernel_observations(studio)


def test_unknown_inventory_is_not_an_empty_inventory(scratch, monkeypatch):
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(scratch.parent))
    with pytest.raises(gate.GateError, match="cannot enumerate Studio kernels"):
        gate.kernel_observations(scratch)


def test_deleted_kernel_cannot_leave_a_stale_receipt(studio, ane):
    kernel, _, _ = ane
    git(studio, "rm", "-f", kernel.name)
    with pytest.raises(gate.GateError, match="stale.*mix.mil"):
        gate.kernel_observations(studio)


def test_kernel_evidence_must_match_the_source_and_cover_the_target(studio):
    kernel = studio / "mix.cu"
    receipt = studio / "mix.cu.coreglass.json"
    doc = cuda_evidence(kernel)
    receipt.write_text(json.dumps(doc))
    git(studio, "add", receipt.name)
    assert gate.kernel_observations(studio) == doc["observations"]
    doc["observations"].pop()
    receipt.write_text(json.dumps(doc))
    with pytest.raises(gate.GateError, match="GPU-OCC-NVIDIA"):
        gate.kernel_observations(studio)
    kernel.write_text("// changed\n")
    with pytest.raises(gate.GateError, match="stale"):
        gate.kernel_observations(studio)


@pytest.mark.parametrize("field, value", [
    ("schema", "v2"), ("observations", None), ("observations", [None]),
    ("observations", [{"invariant": []}]), ("observations", []),
])
def test_invalid_kernel_receipt_fails(studio, field, value):
    receipt = studio / "mix.cu.coreglass.json"
    doc = cuda_evidence(studio / "mix.cu")
    doc[field] = value
    receipt.write_text(json.dumps(doc))
    git(studio, "add", receipt.name)
    with pytest.raises(gate.GateError, match=receipt.name):
        gate.kernel_observations(studio)


def test_each_kernel_needs_its_own_measurements(studio):
    receipt = studio / "mix.cu.coreglass.json"
    receipt.write_text(json.dumps(cuda_evidence(studio / "mix.cu")))
    other = studio / "second pass.METAL"
    other.write_bytes((studio / "mix.cu").read_bytes())
    sibling = studio / "second pass.METAL.coreglass.json"
    sibling.symlink_to(receipt)
    git(studio, "add", ".")
    with pytest.raises(gate.GateError, match="regular files"):
        gate.kernel_observations(studio)
    sibling.unlink()
    sibling.write_bytes(receipt.read_bytes())
    with pytest.raises(gate.GateError, match="GPU-SPILL-APPLE"):
        gate.kernel_observations(studio)


def test_runner_cannot_silently_skip_evidence(checkout, studio):
    receipt = studio / "mix.cu.coreglass.json"
    receipt.write_text(json.dumps(cuda_evidence(studio / "mix.cu")))
    git(studio, "add", receipt.name)
    (checkout / "coreglass" / "BLIND").touch()
    code, log = attempt(checkout, studio=studio)
    assert code is None and "did not verify every Studio kernel observation" in log


def kernel_evidence(kernel, measurements):
    accuracy = {"invariant": "NUM-ULP-ACCURACY", "dtype": "f32", "candidate": [1.0], "reference": [1.0]}
    return {"schema": gate.EVIDENCE_SCHEMA, "source_sha256": hashlib.sha256(kernel.read_bytes()).hexdigest(),
            "observations": [accuracy, *measurements]}


def cuda_evidence(kernel):
    return kernel_evidence(kernel, [
        {"invariant": "GPU-SMEM-BUDGET", "values": {"smem_bytes": 0}},
        {"invariant": "GPU-SPILL-NVIDIA", "values": {"spill_loads_bytes": 0, "spill_stores_bytes": 0}},
        {"invariant": "GPU-OCC-NVIDIA", "class": "sm_120", "registers": 40},
    ])


@pytest.fixture
def ane(studio):
    kernel = studio / "mix.mil"
    git(studio, "mv", "mix.cu", kernel.name)
    kernel.write_text("program(1.0)\n")
    receipt = studio / "mix.mil.coreglass.json"
    doc = kernel_evidence(kernel, [
        {"invariant": "ANE-TM-TIMEOUT-RANGE", "values": {"tm_timeout_ms": 100}},
        {"invariant": "ANE-TM-HEADROOM", "values": {"tm_timeout_ms": 100, "elapsed_us": 75000}},
    ])
    receipt.write_text(json.dumps(doc))
    git(studio, "add", ".")
    return kernel, receipt, doc


def test_ane_evidence_is_bound_to_source(studio, ane):
    kernel, _, doc = ane
    assert gate.kernel_observations(studio) == doc["observations"]
    kernel.write_text("program(1.1)\n")
    with pytest.raises(gate.GateError, match="stale.*mix.mil"):
        gate.kernel_observations(studio)


@pytest.mark.parametrize("index", [0, 1, 2])
def test_ane_requires_accuracy_and_safety(studio, ane, index):
    _, receipt, doc = ane
    missing = doc["observations"].pop(index)
    receipt.write_text(json.dumps(doc))
    with pytest.raises(gate.GateError, match=missing["invariant"]):
        gate.kernel_observations(studio)


@pytest.fixture
def real():
    checkout = os.environ.get("COREGLASS_CHECKOUT")
    if not checkout:
        pytest.skip("set COREGLASS_CHECKOUT to run the real spec runner")
    return checkout


def test_real_runner_judges_ane_alongside_gpu(studio, ane, real):
    _, receipt, doc = ane
    gpu = studio / "filter.cu"
    gpu.write_text("__global__ void filter() {}\n")
    (studio / "filter.cu.coreglass.json").write_text(json.dumps(cuda_evidence(gpu)))
    git(studio, "add", ".")
    code, log = attempt(real, studio=studio)
    assert code == 0 and "Studio kernel observations: 7" in log, log
    doc["observations"][-1]["values"]["elapsed_us"] += 1
    receipt.write_text(json.dumps(doc))
    code, log = attempt(real, studio=studio)
    assert code is None and "[evidence] ANE-TM-HEADROOM" in log, log


def test_real_runner_judges_studio_kernel_evidence(studio, scratch, real):
    receipt = studio / "mix.cu.coreglass.json"
    doc = cuda_evidence(studio / "mix.cu")
    receipt.write_text(json.dumps(doc))
    git(studio, "add", receipt.name)
    report = scratch / "report.json"
    code, log = attempt(real, studio=studio, report_file=report)
    assert code == 0, log
    assert len(json.loads(report.read_text())["observations"]) == 4
    for changes, kind in [({"registers": 48}, "evidence"), ({"class": "sm_999"}, "unjudged")]:
        doc["observations"][-1].update(changes)
        receipt.write_text(json.dumps(doc))
        code, log = attempt(real, studio=studio)
        assert code is None and f"[{kind}] GPU-OCC-NVIDIA" in log, log


def test_the_real_runner_rejects_what_the_gate_plants(real):
    out = io.StringIO()
    assert gate.gate(real, out=out) == 0
    assert "kernel numerics" in out.getvalue() and "anti-hang" in out.getvalue()

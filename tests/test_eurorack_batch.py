"""Headless tests for benchmarks/eurorack_batch.py: the sample-patch batch
conformance run over eurorack-omarchy's `eurorack-conformance` CLI.

The tool records every sample patch twice and verifies the first record
byte-exact, then judges the manifests. These tests drive it against a fake
`eurorack-conformance` whose manifests follow the real schema (taken from a
real 60-patch run), so every judging rule is exercised without eurorack, Qt or
PipeWire. The last test runs the real binary when EURORACK_CONFORMANCE (and
EURORACK_SAMPLES) name one, and skips otherwise.

Run: python3 tests/test_eurorack_batch.py
"""
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "benchmarks"))
import eurorack_batch as eb

FAKE = '''#!/usr/bin/env python3
import json, os, sys
scn = json.load(open(os.environ["FAKE_SCENARIO"]))
state = scn["state"]
n = int(open(state).read()) if os.path.exists(state) else 0
argv = sys.argv[1:]
with open(scn["argv_log"], "a") as f:
    f.write(json.dumps(argv) + "\\n")
if argv[0] == "record":
    leg = scn["record"][n]
    open(state, "w").write(str(n + 1))
    out = argv[argv.index("--out") + 1]
    json.dump(leg["manifest"], open(out, "w"))
    print("fake record", n)
    sys.exit(leg.get("rc", 0))
if argv[0] == "verify":
    print(scn["verify"].get("text", "fake verify"))
    sys.exit(scn["verify"].get("rc", 0))
sys.exit(9)
'''


def rack(rid, sha=None, ok=True, nonfinite=0, sub=0, p99=500.0, over=0, blocks=2999, deadline=2666.67, error=None):
    r = {"id": rid, "name": rid, "ok": ok, "sourceType": "file"}
    if not ok:
        r["error"] = error or "boom"
        return r
    r.update({"float32Sha256": sha or f"{abs(hash(rid)):064x}", "nonFiniteSamples": nonfinite,
              "subnormalSamples": sub,
              "timing": {"p99Us": p99, "overDeadlineBlocks": over, "blocksMeasured": blocks, "deadlineUs": deadline}})
    return r


def manifest(racks, block=128, rate=48000):
    return {"blockSize": block, "sampleRate": rate, "racks": racks, "rackCount": len(racks),
            "failureCount": sum(not r["ok"] for r in racks), "schemaVersion": 1}


class Batch(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.dir = Path(self.td.name)
        self.samples = self.dir / "samples"
        self.samples.mkdir()
        for i in range(3):
            (self.samples / f"p{i}.json").write_text("{}")
        (self.samples / "ANTHOLOGY.md").write_text("not a patch")
        self.ids = ["p0", "p1", "p2"]
        self.binary = self.dir / "eurorack-conformance"
        self.binary.write_text(FAKE)
        self.binary.chmod(self.binary.stat().st_mode | stat.S_IXUSR)
        self.argv_log = self.dir / "argv.log"

    def tearDown(self):
        self.td.cleanup()

    def good(self, **kw):
        return manifest([rack(i, **kw) for i in self.ids])

    def run_batch(self, a=None, b=None, verify=None, **kw):
        scn = {"state": str(self.dir / "state"), "argv_log": str(self.argv_log),
               "record": [{"manifest": a or self.good()}, {"manifest": b or self.good()}],
               "verify": verify or {"rc": 0}}
        (self.dir / "scn.json").write_text(json.dumps(scn))
        os.environ["FAKE_SCENARIO"] = str(self.dir / "scn.json")
        return eb.run_batch(str(self.binary), str(self.samples), outdir=str(self.dir / "out"), **kw)

    def test_clean_batch_has_no_problems_and_reports_the_run(self):
        problems, summary = self.run_batch()
        self.assertEqual(problems, [])
        self.assertEqual(summary["racks"], 3)
        self.assertEqual(summary["byte_exact_between_records"], 3)
        self.assertEqual(summary["deadline_us"], 2666.67)

    def test_sha_drift_between_the_two_records_names_the_rack(self):
        b = self.good()
        b["racks"][1]["float32Sha256"] = "f" * 64
        problems, _ = self.run_batch(b=b)
        self.assertEqual(len(problems), 1)
        self.assertIn("p1", problems[0])
        self.assertIn("not deterministic", problems[0])

    def test_a_rack_that_failed_to_render_is_a_problem_with_its_error(self):
        bad = manifest([rack("p0"), rack("p1", ok=False, error='Missing required plugin "orchestra"'), rack("p2")])
        problems, _ = self.run_batch(a=bad, b=bad)
        self.assertTrue(any("p1" in p and "orchestra" in p for p in problems), problems)

    def test_non_finite_and_subnormal_samples_each_fail(self):
        a = self.good()
        a["racks"][0]["nonFiniteSamples"] = 2
        a["racks"][2]["subnormalSamples"] = 5
        problems, _ = self.run_batch(a=a, b=a)
        self.assertTrue(any("p0" in p and "non-finite" in p for p in problems), problems)
        self.assertTrue(any("p2" in p and "subnormal" in p for p in problems), problems)

    def test_a_silently_skipped_patch_is_a_problem(self):
        short = manifest([rack("p0"), rack("p1")])
        problems, _ = self.run_batch(a=short, b=short)
        self.assertTrue(any("2 racks" in p and "3" in p for p in problems), problems)

    def test_default_expected_count_follows_the_sample_dir_including_js_patches(self):
        (self.samples / "p3.js").write_text("// patch script")
        problems, _ = self.run_batch()
        self.assertTrue(any("3 racks" in p and "4 sample patches" in p for p in problems), problems)

    def test_expect_overrides_the_sample_dir_count(self):
        short = manifest([rack("p0"), rack("p1")])
        problems, _ = self.run_batch(a=short, b=short, expect=2)
        self.assertEqual(problems, [])

    def test_rack_sets_that_differ_between_records_fail(self):
        b = manifest([rack("p0"), rack("p1"), rack("zz")])
        problems, _ = self.run_batch(b=b)
        self.assertTrue(any("p2" in p and "zz" in p for p in problems), problems)

    def test_strict_verify_failure_is_reported_with_its_output(self):
        problems, _ = self.run_batch(verify={"rc": 1, "text": "FAIL: p1 sha mismatch"})
        self.assertTrue(any("verify" in p and "sha mismatch" in p for p in problems), problems)

    def test_a_manifest_recorded_at_another_block_cannot_back_a_live_claim(self):
        wrong = self.good()
        wrong["blockSize"] = 1024
        problems, _ = self.run_batch(a=wrong, b=wrong)
        self.assertTrue(any("block" in p and "1024" in p for p in problems), problems)

    def test_deadline_that_does_not_match_the_block_is_a_problem(self):
        problems, _ = self.run_batch(a=self.good(deadline=21333.33), b=self.good(deadline=21333.33))
        self.assertTrue(any("deadline" in p for p in problems), problems)

    def test_timing_is_report_only_unless_a_budget_is_given(self):
        slow = self.good(p99=9000.0, over=300)
        problems, summary = self.run_batch(a=slow, b=slow)
        self.assertEqual(problems, [])
        self.assertAlmostEqual(summary["over_deadline_pct"], 100 * 900 / 8997, places=3)
        self.assertEqual(summary["racks_p99_over_deadline"], 3)

    def test_timing_budget_fails_when_over_deadline_share_exceeds_it(self):
        slow = self.good(over=300)
        problems, _ = self.run_batch(a=slow, b=slow, max_over_deadline_pct=1.0)
        self.assertTrue(any("over the deadline" in p for p in problems), problems)

    def test_timing_budget_passes_when_within_it(self):
        ok = self.good(over=3)
        problems, _ = self.run_batch(a=ok, b=ok, max_over_deadline_pct=1.0)
        self.assertEqual(problems, [])

    def test_record_arguments_carry_dir_plugin_block_rate_duration(self):
        self.run_batch(plugins=["/p/liborch.so"], block=128, rate=48000, duration=8)
        calls = [json.loads(line) for line in self.argv_log.read_text().splitlines()]
        rec = calls[0]
        self.assertEqual(rec[0], "record")
        for flag, val in (("--dir", str(self.samples)), ("--plugin", "/p/liborch.so"), ("--block", "128"),
                          ("--rate", "48000"), ("--duration", "8")):
            self.assertEqual(rec[rec.index(flag) + 1], val, flag)
        ver = calls[2]
        self.assertEqual(ver[0], "verify")
        self.assertIn("--strict", ver)
        self.assertEqual(ver[ver.index("--plugin") + 1], "/p/liborch.so")

    def test_record_nonzero_exit_is_a_problem(self):
        scn = {"state": str(self.dir / "state"), "argv_log": str(self.argv_log),
               "record": [{"manifest": self.good(), "rc": 1}, {"manifest": self.good()}], "verify": {"rc": 0}}
        (self.dir / "scn.json").write_text(json.dumps(scn))
        os.environ["FAKE_SCENARIO"] = str(self.dir / "scn.json")
        problems, _ = eb.run_batch(str(self.binary), str(self.samples), outdir=str(self.dir / "out"))
        self.assertTrue(any("record" in p and "exit 1" in p for p in problems), problems)

    def test_cli_exits_nonzero_and_prints_each_problem(self):
        b = self.good()
        b["racks"][0]["float32Sha256"] = "e" * 64
        scn = {"state": str(self.dir / "state"), "argv_log": str(self.argv_log),
               "record": [{"manifest": self.good()}, {"manifest": b}], "verify": {"rc": 0}}
        (self.dir / "scn.json").write_text(json.dumps(scn))
        env = dict(os.environ, FAKE_SCENARIO=str(self.dir / "scn.json"))
        r = subprocess.run([sys.executable, str(ROOT / "benchmarks" / "eurorack_batch.py"), "--bin", str(self.binary),
                            "--samples", str(self.samples), "--out", str(self.dir / "out")],
                           capture_output=True, text=True, env=env, check=False)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("FAIL", r.stdout)
        self.assertIn("p0", r.stdout)

    def test_cli_clean_run_exits_zero_with_a_pass_line(self):
        scn = {"state": str(self.dir / "state"), "argv_log": str(self.argv_log),
               "record": [{"manifest": self.good()}, {"manifest": self.good()}], "verify": {"rc": 0}}
        (self.dir / "scn.json").write_text(json.dumps(scn))
        env = dict(os.environ, FAKE_SCENARIO=str(self.dir / "scn.json"))
        r = subprocess.run([sys.executable, str(ROOT / "benchmarks" / "eurorack_batch.py"), "--bin", str(self.binary),
                            "--samples", str(self.samples), "--out", str(self.dir / "out")],
                           capture_output=True, text=True, env=env, check=False)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("PASS", r.stdout)

    def test_missing_binary_is_a_clear_error_not_a_traceback(self):
        r = subprocess.run([sys.executable, str(ROOT / "benchmarks" / "eurorack_batch.py"), "--bin",
                            str(self.dir / "nope"), "--samples", str(self.samples), "--out", str(self.dir / "out")],
                           capture_output=True, text=True, check=False)
        self.assertEqual(r.returncode, 2)
        self.assertIn("not found", r.stderr)
        self.assertNotIn("Traceback", r.stderr)


@unittest.skipUnless(os.environ.get("EURORACK_CONFORMANCE") and os.environ.get("EURORACK_SAMPLES"),
                     "set EURORACK_CONFORMANCE and EURORACK_SAMPLES to run against a real eurorack build")
class RealBinary(unittest.TestCase):
    def test_every_sample_patch_is_byte_exact_and_deterministic(self):
        plugins = [p for p in os.environ.get("EURORACK_PLUGINS", "").split(os.pathsep) if p]
        with tempfile.TemporaryDirectory() as td:
            problems, summary = eb.run_batch(os.environ["EURORACK_CONFORMANCE"], os.environ["EURORACK_SAMPLES"],
                                             plugins=plugins, outdir=td)
        self.assertEqual(problems, [], summary)


if __name__ == "__main__":
    unittest.main()

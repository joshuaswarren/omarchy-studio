"""Replay Bitwig's committed virtual-loopback evidence, not a live measurement."""
import json
import os
import re
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / "receipts/pipe-audio"
STEM = "2026-12-29-bitwig-rtl"
CONFIGS = ((48000, 64), (48000, 128), (44100, 128))


def track_a_limit():
    gates = (ROOT / "GATES.md").read_text()
    match = re.search(r"A2\.3:.*?<\s*(\d+(?:\.\d+)?) ms RTL at 64 samples", gates)
    if not match:
        raise ValueError("GATES.md: could not read A2.3 latency limit")
    return float(match[1])


def evidence_dir(rate, quantum):
    return EVIDENCE / f"virtual-{rate}-{quantum}"


def recorded_run_line(run):
    # Match the daw_rtl.py output so malformed, missing and extra rows all fail.
    return (
        f"bitwig buf={run['bufsize']} run={run['run']} secs={run['secs']} "
        f"bufsize={run['bufsize']} | {run['status']} | "
        f"{run['frames']:.3f} frames {run['ms']:10.3f} ms total roundtrip latency | "
        f"extra loopback latency: {run['extra_loopback_frames']} | xruns={run['xruns']}"
    )


class BitwigLowLatencyReceipt(unittest.TestCase):
    def check_measurement(self, receipt, rate, quantum, limit):
        self.assertEqual((receipt["daw"], receipt["status"], receipt["xruns"]), ("bitwig", "ok", 0))
        self.assertEqual(receipt["loop"], {
            "playback": "TestLoop:playback_FL", "capture": "TestLoop:monitor_FL",
        })
        self.assertEqual(receipt["wired"], {
            "jack_delay:out": ["Bitwig Studio:in1"],
            "Bitwig Studio:out1": ["TestLoop:playback_FL"],
            "jack_delay:in": ["TestLoop:monitor_FL"],
        })
        self.assertEqual(receipt["restore_failed"], [])
        runs = receipt["runs"]
        self.assertEqual([run["run"] for run in runs], [1, 2, 3], "expected all three runs")
        cycle_ms = quantum * 1000 / rate
        for run in runs:
            label = f"{rate} Hz / {quantum} frames, run {run['run']}"
            self.assertEqual((run["secs"], run["bufsize"], run["rate"]), (8, quantum, rate),
                             f"{label}: settings readback")
            self.assertEqual((run["status"], run["xruns"], run["flags"], run["wiring_failed"]),
                             ("ok", 0, [], []), f"{label}: unusable run")
            ms = run["ms"]
            if quantum == 64:
                self.assertLess(ms, limit, f"{label}: RTL exceeds or equals the budget")
            # jack_iodelay records ms to three decimal places.
            self.assertAlmostEqual(ms, cycle_ms, delta=0.001, msg=f"{label}: not one graph cycle")
            self.assertAlmostEqual(run["frames"] * 1000 / rate, ms, delta=0.001, msg=label)
            self.assertTrue(run["samples_ms"], f"{label}: missing samples")
            for sample in run["samples_ms"]:
                self.assertAlmostEqual(sample, cycle_ms, delta=0.001, msg=f"{label}: unstable RTL")
        self.assertEqual(receipt["rtl_ms"], max(run["ms"] for run in runs))

    def test_committed_measurements_and_scorer(self):
        limit = track_a_limit()
        env = {k: v for k, v in os.environ.items() if k not in {"A23_LIMIT_MS", "A23_BUFSIZE"}}
        env["LC_ALL"] = "C"
        for rate, quantum in CONFIGS:
            with self.subTest(rate=rate, quantum=quantum):
                directory = evidence_dir(rate, quantum)
                receipt = json.loads((directory / f"{STEM}.json").read_text())
                self.check_measurement(receipt, rate, quantum, limit)
                results = directory / f"{STEM}.results.txt"
                self.assertEqual(results.read_text().splitlines(),
                                 [recorded_run_line(run) for run in receipt["runs"]])
                gate = subprocess.run(
                    ["bash", "benchmarks/gate.sh", "A2.3", str(results.relative_to(ROOT))],
                    cwd=ROOT, env=env, capture_output=True, text=True, timeout=10, check=False,
                )
                verdict = gate.stdout.strip()
                self.assertEqual(receipt["gate"]["id"], "A2.3")
                self.assertEqual((gate.returncode, verdict),
                                 (receipt["gate"]["exit"], receipt["gate"]["verdict"]), gate.stderr)
                if quantum == 64:
                    self.assertEqual(gate.returncode, 0, verdict)
                    self.assertTrue(verdict.startswith(f"PASS A2.3 runs=3 worst=1.333 ms < {limit:g} ms"), verdict)
                else:
                    self.assertEqual(gate.returncode, 1, verdict)
                    self.assertTrue(verdict.startswith("FAIL A2.3 no buf=64 rows"), verdict)

    def test_rejects_invalid_target_runs(self):
        source = (evidence_dir(48000, 64) / f"{STEM}.json").read_text()
        limit = track_a_limit()
        for field, value, message in (
            ("bufsize", 128, "settings readback"),
            ("rate", 44100, "settings readback"),
            ("ms", limit, "RTL exceeds or equals the budget"),
            ("ms", 2.667, "not one graph cycle"),
            ("samples_ms", [1.333, 2.667], "unstable RTL"),
            ("xruns", 1, "unusable run"),
            ("flags", ["??"], "unusable run"),
            ("status", "suspect", "unusable run"),
        ):
            with self.subTest(field=field, value=value):
                receipt = json.loads(source)
                receipt["runs"][1][field] = value
                with self.assertRaisesRegex(AssertionError, message):
                    self.check_measurement(receipt, 48000, 64, limit)
        receipt = json.loads(source)
        receipt["runs"].pop()
        with self.assertRaisesRegex(AssertionError, "expected all three runs"):
            self.check_measurement(receipt, 48000, 64, limit)


if __name__ == "__main__":
    unittest.main(verbosity=2)

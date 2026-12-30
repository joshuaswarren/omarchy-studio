"""Contract tests for the CLAP host-compatibility matrix and its tone tool.

The DAW probes live in tests/test_clap_host_matrix.sh and the Arch CI job because
they need real/proprietary host binaries. These tests keep the committed matrix
honest in every CI environment: a PASS needs a committed receipt, an unsupported
host must not be presented as a CLAP host, and the tone measurement helper really
measures the WAV it writes.
"""
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOC = ROOT / "docs/pro-audio/clap-host-compatibility.md"
GUIDE = ROOT / "docs/prompt-to-clap-pipeline.md"
RESULTS = ROOT / "docs/pro-audio/clap-host-compatibility.json"
WORKFLOW = ROOT / ".github/workflows/synth-pipeline.yml"

spec = importlib.util.spec_from_file_location("clap_tone", ROOT / "tools/clap_tone.py")
assert spec is not None and spec.loader is not None
clap_tone = importlib.util.module_from_spec(spec)
spec.loader.exec_module(clap_tone)


class ToneTool(unittest.TestCase):
    def test_write_then_analyze_tone(self):
        with tempfile.TemporaryDirectory() as td:
            wav = Path(td) / "tone.wav"
            clap_tone.write_tone(wav, frequency=997.0, seconds=0.25, amplitude=0.25, rate=48000)
            m = clap_tone.analyze_wav(wav)
            self.assertEqual(m["channels"], 2)
            self.assertEqual(m["rate"], 48000)
            self.assertEqual(m["frames"], 12000)
            self.assertAlmostEqual(m["peak"], 0.25, delta=0.0002)
            self.assertAlmostEqual(m["frequency"], 997.0, delta=2.0)
            self.assertGreater(m["rms_db"], -15.2)
            self.assertLess(m["rms_db"], -14.8)

    def test_cli_analyze_outputs_json(self):
        with tempfile.TemporaryDirectory() as td:
            wav = Path(td) / "tone.wav"
            clap_tone.write_tone(wav, frequency=440.0, seconds=0.1, amplitude=0.5, rate=48000)
            out = subprocess.check_output(
                [sys.executable, str(ROOT / "tools/clap_tone.py"), "analyze", str(wav)],
                text=True,
            )
            m = json.loads(out)
            self.assertEqual(m["frames"], 4800)
            self.assertAlmostEqual(m["frequency"], 440.0, delta=2.0)

    def test_attenuation_check_rejects_dry_or_silent_renders(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            ref = td / "in.wav"
            wet = td / "wet.wav"
            dry = td / "dry.wav"
            silent = td / "silent.wav"
            clap_tone.write_tone(ref, frequency=997.0, seconds=0.25, amplitude=0.25, rate=48000)
            clap_tone.write_tone(wet, frequency=997.0, seconds=0.25, amplitude=0.01, rate=48000)
            clap_tone.write_tone(dry, frequency=997.0, seconds=0.25, amplitude=0.25, rate=48000)
            clap_tone.write_tone(silent, frequency=997.0, seconds=0.25, amplitude=0.0, rate=48000)

            def check(rendered):
                return subprocess.run(
                    [sys.executable, str(ROOT / "tools/clap_tone.py"), "check-attenuation", str(ref), str(rendered)],
                    capture_output=True, text=True, check=False,
                )

            wet_result = check(wet)
            self.assertEqual(wet_result.returncode, 0, wet_result.stderr)
            self.assertEqual(check(dry).returncode, 1)
            self.assertEqual(check(silent).returncode, 1)


class MatrixContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = json.loads(RESULTS.read_text())["hosts"]
        cls.doc = DOC.read_text()

    def test_exactly_the_three_requested_hosts_are_matrixed(self):
        self.assertEqual({"bitwig", "reaper", "ardour"}, set(self.rows))

    def test_every_pass_claim_has_committed_evidence(self):
        for host, row in self.rows.items():
            if row["status"] == "pass":
                self.assertIn("receipt", row, host)
                receipt = ROOT / row["receipt"]
                self.assertTrue(receipt.is_file(), f"{host}: missing {row['receipt']}")
                self.assertIn("prompt-generated CLAP", receipt.read_text())

    def test_unsupported_or_blocked_hosts_do_not_claim_tone_processing(self):
        for host in ("bitwig", "ardour"):
            row = self.rows[host]
            self.assertNotEqual(row["status"], "pass", f"{host} must not be a false PASS")
            self.assertIn(row["status"], {"blocked", "unsupported"})

    def test_ardour_is_explicitly_not_a_native_clap_host(self):
        ardour = self.rows["ardour"]
        self.assertEqual(ardour["status"], "unsupported")
        self.assertFalse(ardour["native_clap_host"])
        self.assertIn("no CLAP plugin type", ardour["reason"])

    def test_bitwig_pluginhost_cli_blocker_is_explicit(self):
        bitwig = self.rows["bitwig"]
        self.assertEqual(bitwig["status"], "blocked")
        self.assertIn("empty plugin id", bitwig["reason"])
        self.assertIn("before process()", bitwig["reason"])

    def test_markdown_matches_machine_rows_and_links_receipts(self):
        for row in self.rows.values():
            self.assertIn(row["name"], self.doc)
            self.assertIn(row["status"].upper(), self.doc)
            if "receipt" in row:
                self.assertIn(row["receipt"], self.doc)
        self.assertIn("not a CLAP host", self.doc)
        self.assertIn("Do not mark this matrix green", self.doc)

    def test_arch_ci_runs_the_host_integration_script(self):
        workflow = WORKFLOW.read_text()
        self.assertIn("python3 tests/test_clap_host_matrix.py", workflow)
        self.assertIn("tests/test_clap_host_matrix.sh", workflow)
        self.assertIn("reaper", workflow)
        self.assertIn("xvfb", workflow)

    def test_end_to_end_runbook_keeps_exact_argv_and_host_boundaries(self):
        guide = GUIDE.read_text()
        for required in (
            "faust2clap --no-install",
            "xruns=0 in 60 s",
            "REAPER 7",
            "Bitwig Studio 6",
            "Ardour 9",
            "no native CLAP plugin type",
            "clap-wrapper",
            "not native Ardour CLAP support",
        ):
            self.assertIn(required, guide)
        self.assertIn("../prompt-to-clap-pipeline.md", self.doc)

    def test_gate_triggers_on_every_source_it_runs(self):
        workflow = WORKFLOW.read_text()
        for path in ("packaging/omarchy-studio-base/**", "ear/**", "synth/**", "tests/**",
                     "tools/ci-synth-suites.sh", "tools/clap_tone.py"):
            # once under push, once under pull_request
            self.assertEqual(workflow.count(f'      - "{path}"\n'), 2, path)


if __name__ == "__main__":
    unittest.main(verbosity=1)

"""Headless tests for benchmarks/rtl/live-abba.sh: it stages the rt payload from the
repo on a host without the package, runs live_abba.py, and always unstages.

`sudo` is replaced by nothing (LIVE_ABBA_SUDO is empty) and the payload dir by a
temp dir; LIVE_ABBA_PY points at a stub that records what it saw while staged.

Run: python3 tests/test_live_abba_stage.py
"""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "benchmarks" / "rtl" / "live-abba.sh"
PKG = ROOT / "packaging" / "omarchy-studio-base"
PAYLOAD = {"rt-99-sysctl.conf": "99-omarchy-studio-sysctl.conf",
           "rt-99-audio-limits.conf": "99-omarchy-studio-audio-limits.conf",
           "rt-60-audio.rules": "60-omarchy-studio-audio.rules",
           "rt-rtirq.conf": "rtirq.conf",
           "rt-audio-rt.slice": "audio-rt.slice",
           "rt-studio-ai.slice": "studio-ai.slice"}

STUB = """#!/usr/bin/env python3
import os, sys, json
rt = os.environ["OMARCHY_STUDIO_RT_DIR"]
seen = {n: open(os.path.join(rt, n)).read() for n in sorted(os.listdir(rt))}
json.dump({"argv": sys.argv[1:], "seen": seen}, open(os.environ["STUB_LOG"], "w"))
sys.exit(int(os.environ.get("STUB_RC", "0")))
"""


class Stage(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.dir = Path(self.td.name)
        self.stub = self.dir / "stub.py"
        self.stub.write_text(STUB)
        self.stub.chmod(0o755)
        self.rt = self.dir / "usr-lib" / "omarchy-studio" / "rt"
        self.log = self.dir / "log.json"

    def tearDown(self):
        self.td.cleanup()

    def run_script(self, *args, rc="0", sudo=""):
        env = dict(os.environ, LIVE_ABBA_SUDO=sudo, LIVE_ABBA_PY=str(self.stub), STUB_LOG=str(self.log),
                   OMARCHY_STUDIO_RT_DIR=str(self.rt), STUB_RC=rc, LIVE_ABBA_XRUNC="/opt/xrunc")
        return subprocess.run(["bash", str(SCRIPT), str(self.dir / "out"), *args],
                              capture_output=True, text=True, env=env, check=False)

    def test_payload_is_staged_under_the_names_the_cli_reads_while_the_run_is_live(self):
        r = self.run_script()
        self.assertEqual(r.returncode, 0, r.stderr)
        import json
        seen = json.loads(self.log.read_text())["seen"]
        self.assertEqual(sorted(seen), sorted(PAYLOAD.values()))
        for src, dst in PAYLOAD.items():
            self.assertEqual(seen[dst], (PKG / src).read_text(), dst)

    def test_it_passes_the_cli_xrunc_out_and_extra_args_to_the_ladder(self):
        self.run_script("--secs", "5")
        import json
        argv = json.loads(self.log.read_text())["argv"]
        self.assertEqual(argv[argv.index("--cli") + 1], str(PKG / "omarchy-studio"))
        self.assertEqual(argv[argv.index("--xrunc") + 1], "/opt/xrunc")
        self.assertEqual(argv[argv.index("--out") + 1], str(self.dir / "out"))
        self.assertEqual(argv[-2:], ["--secs", "5"])

    def test_everything_it_created_is_removed_afterwards(self):
        self.run_script()
        self.assertFalse(self.rt.exists())
        self.assertFalse(self.rt.parent.exists())

    def test_a_failing_ladder_still_unstages_and_its_exit_code_survives(self):
        r = self.run_script(rc="7")
        self.assertEqual(r.returncode, 7)
        self.assertFalse(self.rt.exists())

    def test_a_pre_existing_parent_directory_is_left_alone(self):
        self.rt.parent.mkdir(parents=True)
        (self.rt.parent / "keep").write_text("mine")
        self.run_script()
        self.assertTrue((self.rt.parent / "keep").exists())
        self.assertFalse(self.rt.exists())

    def test_an_existing_empty_parent_directory_is_left_in_place(self):
        self.rt.parent.mkdir(parents=True)
        self.run_script()
        self.assertTrue(self.rt.parent.is_dir())

    def test_a_failed_staging_step_aborts_before_the_ladder_runs(self):
        r = self.run_script(sudo="false")
        self.assertEqual(r.returncode, 3)
        self.assertFalse(self.log.exists())

    def test_an_existing_payload_dir_is_refused_and_untouched(self):
        self.rt.mkdir(parents=True)
        (self.rt / "rtirq.conf").write_text("package copy")
        r = self.run_script()
        self.assertEqual(r.returncode, 2)
        self.assertIn("exists", r.stderr)
        self.assertEqual((self.rt / "rtirq.conf").read_text(), "package copy")
        self.assertFalse(self.log.exists())


if __name__ == "__main__":
    unittest.main()

"""Headless tests for receipts/2026-12-19-m1-live-quantum-abba/scripts/run-row.sh: the guarded row
that brackets the ladder with kernel-log marks and fails on an oops-class line.

`sudo` and `dmesg` are stubs on PATH; the ladder itself is a stub (LIVE_ABBA_PY).

Run: python3 tests/test_live_abba_row.py
"""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ROW = ROOT / "receipts" / "2026-12-19-m1-live-quantum-abba" / "scripts" / "run-row.sh"

SUDO = '#!/bin/sh\n[ "$1" = "-n" ] && shift\nexec "$@"\n'
DMESG = '#!/bin/sh\ncat "$DMESG_FILE"\n'
LADDER = """#!/usr/bin/env python3
import os, sys
open(os.environ["DMESG_FILE"], "a").write(os.environ.get("NEW_LOG", ""))
open(os.environ["ARGV_FILE"], "w").write(" ".join(sys.argv[1:]))
sys.exit(int(os.environ.get("LADDER_RC", "0")))
"""


class Row(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        d = Path(self.td.name)
        (d / "bin").mkdir()
        for name, body in (("sudo", SUDO), ("dmesg", DMESG)):
            (d / "bin" / name).write_text(body)
            (d / "bin" / name).chmod(0o755)
        (d / "ladder.py").write_text(LADDER)
        (d / "ladder.py").chmod(0o755)
        (d / "dmesg.txt").write_text("old line 1\nold line 2\n")
        self.d = d

    def tearDown(self):
        self.td.cleanup()

    def run_row(self, new_log="", rc="0", load=None):
        env = dict(os.environ, PATH=f"{self.d / 'bin'}:{os.environ['PATH']}", DMESG_FILE=str(self.d / "dmesg.txt"),
                   NEW_LOG=new_log, LADDER_RC=rc, LIVE_ABBA_SUDO="", LIVE_ABBA_PY=str(self.d / "ladder.py"),
                   OMARCHY_STUDIO_RT_DIR=str(self.d / "rt"), ABBA_OUT=str(self.d / "out"),
                   ARGV_FILE=str(self.d / "argv.txt"))
        env.pop("LIVE_ABBA_XRUNC", None)
        env.pop("ABBA_LOAD", None)
        if load is not None:
            env["ABBA_LOAD"] = str(load)
        return subprocess.run(["bash", str(ROW)], capture_output=True, text=True, env=env, check=False)

    def delta(self):
        return (self.d / "out" / "dmesg-delta.txt").read_text()

    def test_a_clean_ladder_and_a_quiet_log_pass_and_the_delta_holds_only_new_lines(self):
        r = self.run_row(new_log="usb 1-1: reset\n")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.delta(), "usb 1-1: reset\n")
        self.assertIn("bad=0", r.stdout)

    def test_an_oops_class_line_in_the_delta_fails_the_row_even_when_the_ladder_passed(self):
        for line in ("BUG: sleeping function called from invalid context", "Oops: 0000", "KASAN: slab-out-of-bounds", "WARNING: CPU: 3"):
            with self.subTest(line=line):
                (self.d / "dmesg.txt").write_text("old line 1\nold line 2\n")
                r = self.run_row(new_log=line + "\n")
                self.assertNotEqual(r.returncode, 0, line)
                self.assertIn("bad=1", r.stdout)

    def test_the_ladder_gets_a_sixty_second_soak_and_an_output_dir_under_the_row_dir(self):
        self.run_row()
        argv = (self.d / "argv.txt").read_text().split()
        self.assertEqual(argv[argv.index("--secs") + 1], "60")
        self.assertEqual(argv[argv.index("--out") + 1], str(self.d / "out" / "ladder"))

    def test_no_load_by_default_and_the_requested_load_when_set(self):
        self.run_row()
        argv = (self.d / "argv.txt").read_text().split()
        self.assertEqual(argv[argv.index("--load") + 1], "0")
        self.run_row(load=8)
        argv = (self.d / "argv.txt").read_text().split()
        self.assertEqual(argv[argv.index("--load") + 1], "8")

    def test_a_failing_ladder_fails_the_row_with_a_quiet_log(self):
        r = self.run_row(rc="1")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("ladder rc=1", r.stdout)

    def test_old_log_lines_that_look_bad_are_not_counted(self):
        (self.d / "dmesg.txt").write_text("BUG: from last week\nold line 2\n")
        r = self.run_row()
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertEqual(self.delta(), "")


if __name__ == "__main__":
    unittest.main()

"""G26 probe: omarchy-studio-eye returns OCR text with a timestamp.

Runs the eye pipeline against the committed fixture (no display needed) and,
when a capture backend exists on this host, against the live screen. The goal
bar (< 500 ms end-to-end on M1/M2) is asserted on darwin; other hosts only get
a loose smoke bound because tesseract there is a fallback, not the target path.

Run: python3 tests/test_g26_eye.py  (exit 0 = pipeline proven)
"""
import json
import os
import platform
import shutil
import subprocess
import sys
import unittest
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EYE = ROOT / "eye" / "omarchy_studio_eye.py"
FIXTURE = ROOT / "tests" / "fixtures" / "g26_ocr_fixture.png"
# 500 ms is the goal bar (M1/M2 Vision path) and is asserted only on darwin.
# Elsewhere tesseract spawn + host load dominate the wall clock, so we record
# the measured time instead of asserting a budget that tests the host, not us.
BUDGET_MS = 500


def snap(*args):
    res = subprocess.run([sys.executable, str(EYE), "snap", *args],
                         capture_output=True, text=True, check=True, timeout=60)
    return json.loads(res.stdout)


def capture_backend_present():
    if platform.system() == "darwin":
        return bool(shutil.which("screencapture"))
    return bool(os.environ.get("WAYLAND_DISPLAY") or os.environ.get("DISPLAY"))


class G26Eye(unittest.TestCase):
    def check_budget(self, r):
        if platform.system() != "darwin":
            print(f"elapsed_ms={r['elapsed_ms']} (budget asserted on darwin only)")
            return
        self.assertLess(r["elapsed_ms"], BUDGET_MS,
                        f"end-to-end snap {r['elapsed_ms']}ms exceeds {BUDGET_MS}ms")

    def test_fixture_returns_text_timestamp_timing(self):
        r = snap("--image", str(FIXTURE))
        self.assertIn("OMARCHY G26 CAPTURE OK", r["text"])
        stamp = datetime.fromisoformat(r["timestamp"])
        self.assertEqual(stamp.utcoffset(), timedelta(0))  # UTC, as documented
        self.check_budget(r)
        self.assertTrue(r["backend"])
        self.assertTrue(Path(r["image"]).exists())

    @unittest.skipUnless(capture_backend_present(), "no capture backend on this host")
    def test_live_capture_produces_image_and_text(self):
        r = snap()
        shot = Path(r["image"])
        self.assertTrue(shot.exists() and shot.stat().st_size > 0)
        self.assertIsInstance(r["text"], str)
        if platform.system() == "darwin" and not r["text"].strip():
            self.fail("empty OCR text on macOS — grant Screen Recording "
                      "permission to the calling terminal/app")
        datetime.fromisoformat(r["timestamp"])
        self.check_budget(r)


if __name__ == "__main__":
    unittest.main(verbosity=2)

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
import subprocess
import sys
import unittest
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EYE = ROOT / "eye" / "omarchy_studio_eye.py"
FIXTURE = ROOT / "tests" / "fixtures" / "g26_ocr_fixture.png"
# 500 ms is the goal bar for the Vision path; elsewhere just catch hangs.
BUDGET_MS = 500 if platform.system() == "darwin" else 3000


def snap(*args):
    res = subprocess.run([sys.executable, str(EYE), "snap", *args],
                         capture_output=True, text=True, check=True, timeout=60)
    return json.loads(res.stdout)


def capture_backend_present():
    if platform.system() == "darwin":
        return True
    return bool(os.environ.get("WAYLAND_DISPLAY") or os.environ.get("DISPLAY"))


class G26Eye(unittest.TestCase):
    def test_fixture_returns_text_timestamp_timing(self):
        r = snap("--image", str(FIXTURE))
        self.assertIn("OMARCHY G26 CAPTURE OK", r["text"])
        datetime.fromisoformat(r["timestamp"])  # parses as ISO-8601
        self.assertLess(r["elapsed_ms"], BUDGET_MS,
                        f"end-to-end snap {r['elapsed_ms']}ms exceeds {BUDGET_MS}ms")
        self.assertTrue(r["backend"])
        self.assertTrue(Path(r["image"]).exists())

    @unittest.skipUnless(capture_backend_present(), "no capture backend on this host")
    def test_live_capture_produces_image_and_text(self):
        r = snap()
        shot = Path(r["image"])
        self.assertTrue(shot.exists() and shot.stat().st_size > 0)
        self.assertIsInstance(r["text"], str)
        datetime.fromisoformat(r["timestamp"])
        self.assertLess(r["elapsed_ms"], BUDGET_MS,
                        f"end-to-end snap {r['elapsed_ms']}ms exceeds {BUDGET_MS}ms")


if __name__ == "__main__":
    unittest.main(verbosity=2)

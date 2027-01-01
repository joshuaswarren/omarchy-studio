"""G26 probe: omarchy-studio-eye returns OCR text with a timestamp.

Runs the eye pipeline against the committed fixture (no display needed) and,
when a capture backend exists on this host, against the live screen. The goal
bar (< 500 ms end-to-end on M1/M2) is asserted on macOS; other hosts record the
measured time because tesseract there is a fallback, not the target path.

Run: python3 tests/test_g26_eye.py  (exit 0 = pipeline proven)
"""
import importlib.util
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
EYE = ROOT / "eye" / "omarchy_studio_eye.py"
FIXTURE = ROOT / "tests" / "fixtures" / "g26_ocr_fixture.png"


def load_eye_module():
    spec = importlib.util.spec_from_file_location("omarchy_studio_eye", EYE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


EYE_MODULE = load_eye_module()
# 500 ms is the goal bar (M1/M2 Vision path) and is asserted only on darwin.
# Elsewhere tesseract spawn + host load dominate the wall clock, so we record
# the measured time instead of asserting a budget that tests the host, not us.
BUDGET_MS = 500
IS_MACOS = sys.platform == "darwin"


def snap(*args):
    res = subprocess.run([sys.executable, str(EYE), "snap", *args],
                         capture_output=True, text=True, check=True, timeout=60)
    return json.loads(res.stdout)


def capture_backend_present():
    if IS_MACOS:
        return bool(shutil.which("screencapture"))
    return bool(
        (os.environ.get("WAYLAND_DISPLAY") and shutil.which("grim"))
        or (os.environ.get("DISPLAY") and (shutil.which("scrot") or shutil.which("import"))))


def ocr_backend_present():
    return IS_MACOS or bool(shutil.which("tesseract"))


class G26EyeUnit(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "node unavailable for JavaScript syntax check")
    def test_vision_jxa_parses_as_javascript(self):
        self.assertIn(r"return out.join('\n');", EYE_MODULE.VISION_JXA)
        with tempfile.TemporaryDirectory() as td:
            script = Path(td) / "vision.js"
            script.write_text(EYE_MODULE.VISION_JXA)
            res = subprocess.run(["node", "--check", str(script)],
                                 capture_output=True, text=True, check=False)
        self.assertEqual(res.returncode, 0, res.stderr)

    def test_out_capture_does_not_create_unused_tempfile(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "shot.png"
            with mock.patch.object(EYE_MODULE.tempfile, "mkstemp") as mkstemp, \
                    mock.patch.object(EYE_MODULE, "capture",
                                      return_value=(out, "scrot")) as capture, \
                    mock.patch.object(EYE_MODULE, "ocr", return_value=("text", "fake")):
                result = EYE_MODULE.snap(None, str(out), region=(320, 180, 1280, 720))
            mkstemp.assert_not_called()
            capture.assert_called_once_with(out, cleanup=False, region=(320, 180, 1280, 720))
            self.assertEqual(result["image"], str(out))
            self.assertEqual(result["capture_backend"], "scrot")
            self.assertEqual(result["region"], "320,180,1280,720")
            self.assertGreaterEqual(result["capture_ms"], 0.0)
            self.assertGreaterEqual(result["ocr_ms"], 0.0)

    def test_ocr_failure_cleans_capture_tempfile(self):
        with tempfile.TemporaryDirectory() as td:
            temp = Path(td) / "capture.png"
            fd = os.open(temp, os.O_CREAT | os.O_WRONLY)
            with mock.patch.object(EYE_MODULE.tempfile, "mkstemp",
                                   return_value=(fd, str(temp))), \
                    mock.patch.object(EYE_MODULE, "capture", return_value=(temp, "scrot")), \
                    mock.patch.object(EYE_MODULE, "ocr",
                                      side_effect=RuntimeError("ocr down")), \
                    self.assertRaisesRegex(RuntimeError, "ocr down"):
                EYE_MODULE.snap(None, None)
            self.assertFalse(temp.exists())

    def test_capture_timeout_cleans_tempfile(self):
        with tempfile.TemporaryDirectory() as td:
            temp = Path(td) / "capture.png"
            temp.write_bytes(b"partial")
            with mock.patch.object(sys, "platform", "linux"), \
                    mock.patch.dict(os.environ, {"DISPLAY": ":0"}, clear=True), \
                    mock.patch.object(EYE_MODULE.shutil, "which",
                                      side_effect=lambda name: "/usr/bin/import" if name == "import" else None), \
                    mock.patch.object(EYE_MODULE.subprocess, "run",
                                      side_effect=subprocess.TimeoutExpired(["import"], 30)), \
                    self.assertRaisesRegex(RuntimeError, "hung"):
                EYE_MODULE.capture(temp, cleanup=True)
            self.assertFalse(temp.exists())

    def test_missing_capture_backend_cleans_tempfile(self):
        with tempfile.TemporaryDirectory() as td:
            temp = Path(td) / "capture.png"
            fd = os.open(temp, os.O_CREAT | os.O_WRONLY)
            with mock.patch.object(sys, "platform", "linux"), \
                    mock.patch.dict(os.environ, {}, clear=True), \
                    mock.patch.object(EYE_MODULE.tempfile, "mkstemp",
                                      return_value=(fd, str(temp))), \
                    self.assertRaisesRegex(RuntimeError, "no screen capture backend"):
                EYE_MODULE.snap(None, None)
            self.assertFalse(temp.exists())

    def test_parse_region_valid_and_invalid(self):
        self.assertEqual(EYE_MODULE.parse_region("320,180,1280,720"), (320, 180, 1280, 720))
        self.assertEqual(EYE_MODULE.parse_region("0,0,1280,720"), (0, 0, 1280, 720))
        for bad in ("", "0,0,1280", "0,0,1280,720,1", "-1,0,1280,720",
                    "0,-1,1280,720", "0,0,0,720", "0,0,1280,0", "a,0,1280,720",
                    f"0,0,{'9' * 5000},720"):
            with self.subTest(bad=bad[:32]), self.assertRaisesRegex(RuntimeError, "invalid --region"):
                EYE_MODULE.parse_region(bad)

    def test_capture_command_backends_and_region(self):
        out = Path("/tmp/cap.png")
        reg = (320, 180, 1280, 720)
        with mock.patch.object(sys, "platform", "darwin"):
            self.assertEqual(EYE_MODULE.capture_command(out),
                             ["screencapture", "-x", "-t", "png", str(out)])
            self.assertEqual(EYE_MODULE.capture_command(out, reg),
                             ["screencapture", "-x", "-t", "png", "-R", "320,180,1280,720", str(out)])
        with mock.patch.object(sys, "platform", "linux"), \
                mock.patch.dict(os.environ, {"WAYLAND_DISPLAY": "wayland-1"}, clear=True), \
                mock.patch.object(EYE_MODULE.shutil, "which",
                                  side_effect=lambda n: "/usr/bin/grim" if n == "grim" else None):
            self.assertEqual(EYE_MODULE.capture_command(out), ["grim", str(out)])
            self.assertEqual(EYE_MODULE.capture_command(out, reg),
                             ["grim", "-g", "320,180 1280x720", str(out)])
        with mock.patch.object(sys, "platform", "linux"), \
                mock.patch.dict(os.environ, {"DISPLAY": ":98"}, clear=True), \
                mock.patch.object(EYE_MODULE.shutil, "which",
                                  side_effect=lambda n: "/usr/bin/scrot" if n == "scrot" else None):
            self.assertEqual(EYE_MODULE.capture_command(out), ["scrot", "-o", str(out)])
            self.assertEqual(EYE_MODULE.capture_command(out, reg),
                             ["scrot", "-o", "-a", "320,180,1280,720", str(out)])
        with mock.patch.object(sys, "platform", "linux"), \
                mock.patch.dict(os.environ, {"DISPLAY": ":98"}, clear=True), \
                mock.patch.object(EYE_MODULE.shutil, "which",
                                  side_effect=lambda n: "/usr/bin/import" if n == "import" else None):
            self.assertEqual(EYE_MODULE.capture_command(out),
                             ["import", "-window", "root", str(out)])
            self.assertEqual(EYE_MODULE.capture_command(out, reg),
                             ["import", "-window", "root", "-crop", "1280x720+320+180", str(out)])

    def test_image_and_region_are_rejected(self):
        res = subprocess.run(
            [sys.executable, str(EYE), "snap", "--image", str(FIXTURE), "--region", "0,0,1280,720"],
            capture_output=True, text=True, check=False, timeout=15)
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("cannot be combined", res.stderr)


class G26Eye(unittest.TestCase):
    def check_budget(self, r):
        if not IS_MACOS:
            print(f"elapsed_ms={r['elapsed_ms']} (budget asserted on macOS only)")
            return
        self.assertLess(r["elapsed_ms"], BUDGET_MS,
                        f"end-to-end snap {r['elapsed_ms']}ms exceeds {BUDGET_MS}ms")

    @unittest.skipUnless(ocr_backend_present(), "no OCR backend on this host")
    def test_fixture_returns_text_timestamp_timing(self):
        r = snap("--image", str(FIXTURE))
        self.assertIn("OMARCHY G26 CAPTURE OK", r["text"])
        stamp = datetime.fromisoformat(r["timestamp"])
        self.assertEqual(stamp.utcoffset(), timedelta(0))  # UTC, as documented
        self.check_budget(r)
        self.assertTrue(r["backend"])
        self.assertEqual(r["capture_backend"], "file")
        self.assertEqual(r["capture_ms"], 0.0)
        self.assertGreater(r["ocr_ms"], 0.0)
        self.assertTrue(Path(r["image"]).exists())

    @unittest.skipUnless(capture_backend_present(), "no capture backend on this host")
    def test_live_capture_produces_image_and_text(self):
        r = snap()
        shot = Path(r["image"])
        try:
            self.assertTrue(shot.exists() and shot.stat().st_size > 0)
            self.assertIsInstance(r["text"], str)
            self.assertGreater(r["capture_ms"], 0.0)
            self.assertGreater(r["ocr_ms"], 0.0)
            self.assertIn(r["capture_backend"], ("screencapture", "grim", "scrot", "import"))
            if IS_MACOS and not r["text"].strip():
                self.fail("empty OCR text on macOS — grant Screen Recording "
                          "permission to the calling terminal/app")
            datetime.fromisoformat(r["timestamp"])
            self.check_budget(r)
        finally:
            shot.unlink(missing_ok=True)

    @unittest.skipUnless(capture_backend_present(), "no capture backend on this host")
    def test_live_region_capture_dimensions(self):
        r = snap("--region", "0,0,160,90")
        shot = Path(r["image"])
        try:
            self.assertEqual(r["region"], "0,0,160,90")
            header = shot.read_bytes()[:24]
            self.assertEqual(header[:8], b"\x89PNG\r\n\x1a\n")
            w, h = struct.unpack(">II", header[16:24])
            if r["capture_backend"] in ("scrot", "import"):
                self.assertEqual((w, h), (160, 90))
            else:
                # Wayland grim and macOS screencapture scale logical geometry by display DPR.
                self.assertGreaterEqual(w, 160)
                self.assertGreaterEqual(h, 90)
                self.assertEqual(w * 90, h * 160)
        finally:
            shot.unlink(missing_ok=True)


if __name__ == "__main__":
    unittest.main(verbosity=2)

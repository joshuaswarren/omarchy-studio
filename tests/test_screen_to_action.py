"""G26: run with python3 tests/test_screen_to_action.py on Linux."""
import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "benchmarks"))
import screen_to_action as bench


class Receipt(unittest.TestCase):
    @unittest.skipUnless(shutil.which("strace") and shutil.which("tesseract")
                         and importlib.util.find_spec("PIL"), "needs strace, Tesseract and Pillow")
    def test_recording(self):
        raw = subprocess.check_output([sys.executable, bench.__file__], timeout=90)
        receipt = json.loads(raw)
        self.assertEqual(receipt["network_calls"], 0)
        self.assertEqual((receipt["width"], receipt["height"]), (1920, 1080))
        frames = receipt["frames"]
        self.assertEqual([(f["frame"], f["profile"], f["quantum"]) for f in frames],
                         [("01.png", "live", 128), ("02.png", "studio", 256)])
        timings = ("capture_ms", "ocr_ms", "dispatch_ms", "total_ms")
        for key in timings:
            self.assertAlmostEqual(receipt[key], sum(f[key] for f in frames), places=6)
        for frame in frames:
            phases = [frame[key] for key in timings[:3]]
            for duration in phases:
                self.assertGreater(duration, 0)
            self.assertAlmostEqual(frame["total_ms"], sum(phases), delta=0.002)

    @unittest.skipUnless(shutil.which("strace"), "needs strace")
    def test_network_attempt(self):
        # A successful child that swallowed a failed socket call must still fail the run.
        probe = """import socket
try:
    socket.socket()
except PermissionError:
    pass
else:
    raise SystemExit("socket was not blocked")
"""
        with self.assertRaisesRegex(RuntimeError, r"socket\(AF_INET"):
            bench.offline(["sh", "-c", '"$1" -c "$2"; exit $?', "sh", sys.executable, probe])

    def test_no_fallback_to_an_earlier_command(self):
        command = "$ omarchy-studio quantum profile live"
        for text in ("", command + "\n$ clear", command + "; echo unexpected"):
            with self.assertRaises(ValueError):
                bench.dispatch(text)

    @unittest.skipUnless(importlib.util.find_spec("PIL"), "needs Pillow")
    def test_wrong_resolution(self):
        from PIL import Image

        with tempfile.TemporaryDirectory() as tmp:
            frame = Path(tmp) / "small.png"
            Image.new("L", (1920, 720)).save(frame)
            with self.assertRaisesRegex(ValueError, "1920x1080"):
                bench.measure(frame)

    def test_wrong_metadata_write(self):
        with (
            mock.patch.object(subprocess, "check_output", return_value="0 clock.force-quantum 256\n"),
            self.assertRaisesRegex(RuntimeError, "metadata dispatch"),
        ):
            bench.dispatch("$ omarchy-studio quantum profile live")


if __name__ == "__main__":
    unittest.main()

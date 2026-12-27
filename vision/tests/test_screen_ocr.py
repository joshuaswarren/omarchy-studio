"""Behavior tests for the screen-capture OCR pipeline.

Run: python3 vision/tests/test_screen_ocr.py

The capture stage is exercised with a fake capture command (`cp fixture out`)
so the suite passes on headless CI hosts; tesseract-backed tests skip when the
binary is absent. Tests assert the user-visible contract: OCR text comes back
with a capture/ocr/total latency breakdown.
"""
import os
import shutil
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))

from omarchy_studio_vision.cli import main as cli_main
from omarchy_studio_vision.screen_ocr import capture_and_ocr

FIXTURE = os.path.join(HERE, "fixtures", "frame.png")
SENTINEL = "SENTINEL 4242"


def fake_capture_cmd():
    # cp fixture <out>: the pipeline appends the output path as the last arg.
    return ["cp", FIXTURE]


class PipelineTest(unittest.TestCase):
    def test_latency_shape_present_even_on_capture_failure(self):
        result = capture_and_ocr(capture_cmd=["definitely-missing-tool-xyz"])
        self.assertFalse(result["ok"])
        self.assertIn("capture tool not found", result["error"])
        for key in ("capture", "ocr", "total"):
            self.assertIn(key, result["latency_ms"])
            self.assertIsInstance(result["latency_ms"][key], float)

    @unittest.skipUnless(shutil.which("tesseract"), "tesseract not installed")
    def test_pipeline_returns_ocr_text_with_latency(self):
        result = capture_and_ocr(capture_cmd=fake_capture_cmd(), engine="tesseract")
        self.assertTrue(result["ok"], result["error"])
        self.assertEqual(result["engine"], "tesseract")
        self.assertIn(SENTINEL, result["text"].replace("  ", " "))
        self.assertGreater(result["image_bytes"], 0)
        latency = result["latency_ms"]
        self.assertGreater(latency["capture"], 0)
        self.assertGreater(latency["ocr"], 0)
        self.assertGreaterEqual(latency["total"], latency["capture"])
        self.assertGreaterEqual(latency["total"], latency["ocr"])

    @unittest.skipUnless(shutil.which("tesseract"), "tesseract not installed")
    def test_image_mode_skips_capture(self):
        result = capture_and_ocr(image=FIXTURE, engine="tesseract")
        self.assertTrue(result["ok"], result["error"])
        self.assertEqual(result["latency_ms"]["capture"], 0.0)
        self.assertIn(SENTINEL, result["text"].replace("  ", " "))

    @unittest.skipUnless(shutil.which("tesseract"), "tesseract not installed")
    def test_cli_prints_json_result(self):
        import io
        import json
        from contextlib import redirect_stdout

        out = io.StringIO()
        with redirect_stdout(out):
            code = cli_main(["--image", FIXTURE, "--engine", "tesseract"])
        self.assertEqual(code, 0)
        payload = json.loads(out.getvalue())
        self.assertTrue(payload["ok"])
        self.assertIn("latency_ms", payload)


if __name__ == "__main__":
    unittest.main()

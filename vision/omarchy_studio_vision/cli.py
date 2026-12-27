"""omarchy-studio-ocr: capture one screen frame, OCR it locally, print JSON.

The JSON result carries the OCR text and a latency_ms breakdown (capture,
ocr, total) — the evidence format for the G26 <150 ms gate receipt.
"""
from __future__ import annotations

import argparse
import json
import shlex
import sys

from .screen_ocr import capture_and_ocr


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="omarchy-studio-ocr",
        description="Capture a screen frame and OCR it locally with latency tracking.",
    )
    parser.add_argument(
        "--capture-cmd",
        default=None,
        help="capture command receiving the output PNG path as its last argument "
        "(default: grim)",
    )
    parser.add_argument(
        "--image",
        default=None,
        help="OCR an existing image instead of capturing the screen "
        "(capture stage skipped, capture latency 0)",
    )
    parser.add_argument(
        "--engine",
        default="auto",
        choices=["auto", "rapidocr", "tesseract"],
        help="OCR engine (default: auto — rapidocr if importable, else tesseract)",
    )
    parser.add_argument(
        "--keep-image",
        default=None,
        metavar="PATH",
        help="also copy the captured frame to PATH",
    )
    args = parser.parse_args(argv)

    capture_cmd = shlex.split(args.capture_cmd) if args.capture_cmd else None
    result = capture_and_ocr(
        capture_cmd=capture_cmd,
        engine=args.engine,
        image=args.image,
        keep_image=args.keep_image,
    )
    print(json.dumps(result, indent=2))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())

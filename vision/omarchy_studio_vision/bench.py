"""Measure cold and warm end-to-end OCR pipeline latency (G26 evidence).

Run in a live graphical session:

    python3 -m omarchy_studio_vision.bench                 # capture + OCR, cold then warm
    python3 -m omarchy_studio_vision.bench --image frame.png --runs 5

Prints one JSON object: every run's full pipeline result (OCR text plus the
capture/ocr/total latency breakdown) and the warm-run total in milliseconds.
The warm run is the steady-state number — model/engine load happens once.
"""
from __future__ import annotations

import argparse
import json
import shlex
import sys

from .screen_ocr import capture_and_ocr


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python3 -m omarchy_studio_vision.bench",
        description="Measure cold/warm capture+OCR pipeline latency.",
    )
    parser.add_argument("--image", default=None, help="OCR an existing frame instead of capturing")
    parser.add_argument("--capture-cmd", default=None, help="capture command (default: grim)")
    parser.add_argument("--engine", default="auto", choices=["auto", "rapidocr", "tesseract"])
    parser.add_argument("--runs", type=int, default=2, help="pipeline repetitions (default: 2)")
    args = parser.parse_args(argv)

    capture_cmd = shlex.split(args.capture_cmd) if args.capture_cmd else None
    runs = [
        capture_and_ocr(capture_cmd=capture_cmd, engine=args.engine, image=args.image)
        for _ in range(max(1, args.runs))
    ]
    ok_runs = [r for r in runs if r["ok"]]
    print(json.dumps({
        "runs": runs,
        "cold_total_ms": runs[0]["latency_ms"]["total"] if ok_runs else None,
        "warm_total_ms": runs[-1]["latency_ms"]["total"] if len(ok_runs) > 1 else None,
        "engine": runs[-1]["engine"],
    }, indent=2))
    return 0 if all(r["ok"] for r in runs) else 1


if __name__ == "__main__":
    sys.exit(main())

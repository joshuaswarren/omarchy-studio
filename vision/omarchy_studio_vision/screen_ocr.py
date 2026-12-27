"""Capture a screen frame and OCR it locally, tracking per-stage latency.

Pipeline: capture command (grim on wlroots/Hyprland) writes a PNG frame, then
a local OCR engine reads it. RapidOCR (onnxruntime, in-process) is the fast
path; the tesseract CLI is the zero-install fallback. `capture_and_ocr` returns
the extracted text plus a `latency_ms` breakdown so results can be measured
against the G26 150 ms budget.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import time

DEFAULT_CAPTURE_CMD = ["grim"]
# LSTM-only, uniform-text-block mode, no dictionary loading: measured fastest
# tesseract configuration that still reads a desktop frame. Inversion stays
# enabled — dark-mode screens are light-on-dark and OCR garbage without it.
TESSERACT_ARGS = [
    "--oem", "1", "--psm", "6",
    "-c", "load_system_dawg=0",
    "-c", "load_freq_dawg=0",
]
SUBPROCESS_TIMEOUT = 30

_rapidocr_engine = None


class ScreenOcrError(RuntimeError):
    pass


def capture_frame(output_path: str, capture_cmd: list[str] | None = None) -> int:
    """Run the capture command so it writes a PNG frame to output_path.

    The output path is appended as the final argument (grim's contract).
    Returns the frame size in bytes.
    """
    cmd = list(capture_cmd or DEFAULT_CAPTURE_CMD)
    if shutil.which(cmd[0]) is None:
        raise ScreenOcrError(f"capture tool not found: {cmd[0]}")
    proc = subprocess.run(
        cmd + [output_path], capture_output=True, text=True, timeout=SUBPROCESS_TIMEOUT, check=False
    )
    if proc.returncode != 0:
        raise ScreenOcrError(f"capture failed ({cmd[0]}): {proc.stderr.strip()[:200]}")
    size = os.path.getsize(output_path) if os.path.exists(output_path) else 0
    if size == 0:
        raise ScreenOcrError(f"capture produced no frame ({cmd[0]})")
    return size


def _ocr_tesseract(image_path: str) -> str:
    if shutil.which("tesseract") is None:
        raise ScreenOcrError("no OCR engine: install rapidocr-onnxruntime or tesseract")
    proc = subprocess.run(
        ["tesseract", image_path, "stdout"] + TESSERACT_ARGS,
        capture_output=True, text=True, timeout=SUBPROCESS_TIMEOUT, check=False,
    )
    if proc.returncode != 0:
        raise ScreenOcrError(f"tesseract failed: {proc.stderr.strip()[:200]}")
    return proc.stdout.strip()


def _ocr_rapidocr(image_path: str) -> str:
    global _rapidocr_engine
    try:
        from rapidocr_onnxruntime import RapidOCR
    except ImportError as exc:
        raise ScreenOcrError("rapidocr-onnxruntime is not installed") from exc
    if _rapidocr_engine is None:
        _rapidocr_engine = RapidOCR()
    result, _ = _rapidocr_engine(image_path)
    if not result:
        return ""
    return "\n".join(line[1] for line in result).strip()


def resolve_engine(engine: str = "auto") -> str:
    if engine != "auto":
        return engine
    try:
        import rapidocr_onnxruntime  # noqa: F401
        return "rapidocr"
    except ImportError:
        return "tesseract"


def ocr_image(image_path: str, engine: str = "auto") -> tuple[str, str]:
    """OCR one image file. Returns (text, engine_used)."""
    used = resolve_engine(engine)
    if used == "rapidocr":
        return _ocr_rapidocr(image_path), used
    if used == "tesseract":
        return _ocr_tesseract(image_path), used
    raise ScreenOcrError(f"unknown OCR engine: {engine}")


def capture_and_ocr(
    capture_cmd: list[str] | None = None,
    engine: str = "auto",
    image: str | None = None,
    keep_image: str | None = None,
) -> dict:
    """Capture one screen frame (or read `image`) and OCR it.

    Returns a dict with the OCR text and a latency_ms breakdown:
    capture, ocr and total end-to-end time inside the pipeline. When `image`
    is given the capture stage is skipped and its latency is 0.
    """
    started = time.perf_counter()
    result = {
        "ok": False,
        "text": "",
        "engine": None,
        "image_bytes": 0,
        "latency_ms": {"capture": 0.0, "ocr": 0.0, "total": 0.0},
        "error": None,
    }
    try:
        with tempfile.TemporaryDirectory(prefix="studio-ocr-") as tmp:
            if image is not None:
                frame = image
                result["image_bytes"] = os.path.getsize(frame)
            else:
                frame = os.path.join(tmp, "frame.png")
                t_capture = time.perf_counter()
                result["image_bytes"] = capture_frame(frame, capture_cmd)
                result["latency_ms"]["capture"] = round(
                    (time.perf_counter() - t_capture) * 1000, 1
                )
            if keep_image:
                shutil.copyfile(frame, keep_image)
            t_ocr = time.perf_counter()
            text, used = ocr_image(frame, engine)
            result["latency_ms"]["ocr"] = round((time.perf_counter() - t_ocr) * 1000, 1)
            result["text"] = text
            result["engine"] = used
            result["ok"] = True
    except (ScreenOcrError, subprocess.TimeoutExpired, OSError) as exc:
        result["error"] = str(exc)
    result["latency_ms"]["total"] = round((time.perf_counter() - started) * 1000, 1)
    return result

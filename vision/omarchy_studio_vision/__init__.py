"""Screen-frame capture + local OCR pipeline with latency tracking."""

from .screen_ocr import capture_and_ocr, capture_frame, ocr_image

__all__ = ["capture_and_ocr", "capture_frame", "ocr_image"]
__version__ = "0.1.0"

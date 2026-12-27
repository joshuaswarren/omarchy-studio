# omarchy-studio-eye (G26)

Local screen capture + OCR -> recognized text with a timestamp, zero new
dependencies. Goal bar: end-to-end snap under 500 ms on a standard M1/M2
MacBook.

```sh
python3 eye/omarchy_studio_eye.py snap                # capture + OCR, JSON out
python3 eye/omarchy_studio_eye.py snap --image f.png  # OCR an existing image
python3 eye/omarchy_studio_eye.py snap --out shot.png # keep the screenshot
```

JSON output: `text`, `timestamp` (UTC ISO-8601, ms), `elapsed_ms` (end-to-end),
`backend`, `image`, `platform`.

Backends, auto-detected:

| stage   | order                                                        |
| ------- | ------------------------------------------------------------ |
| capture | macOS `screencapture` → Wayland `grim` → X11 `import`        |
| ocr     | macOS Vision (osascript/JXA, fast path) → `tesseract`        |

Notes:
- Vision is the fast OCR path (~tens of ms); tesseract on a full retina
  screenshot can exceed the 500 ms bar, so it is a fallback, not the target
  path.
- macOS screen capture needs Screen Recording permission for the calling
  terminal/app; without it `screencapture` writes a desktop-wallpaper-only
  image (text will be missing, no error).
- Test: `python3 tests/test_g26_eye.py` (fixture OCR runs anywhere; the live
  capture leg runs only where a capture backend exists).

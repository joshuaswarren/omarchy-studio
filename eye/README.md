# omarchy-studio-eye (G26)

Local screen capture + OCR -> recognized text with a timestamp, zero new
dependencies. Goal bar: end-to-end snap under 500 ms on a standard M1/M2
MacBook.

```sh
python3 eye/omarchy_studio_eye.py snap                             # capture + OCR, JSON out
python3 eye/omarchy_studio_eye.py snap --region 320,180,1280,720   # capture a 720p region
python3 eye/omarchy_studio_eye.py snap --image f.png               # OCR an existing image
python3 eye/omarchy_studio_eye.py snap --out shot.png              # write the screenshot there
```

JSON output: `text`, `timestamp` (UTC ISO-8601, ms), `elapsed_ms` (end-to-end),
`capture_ms`, `ocr_ms`, `backend`, `capture_backend`, `image`, `platform`, and
`region` (when `--region` is passed).

Backends, auto-detected:

| stage   | order                                                                 |
| ------- | --------------------------------------------------------------------- |
| capture | macOS `screencapture` → Wayland `grim` → X11 `scrot` → X11 `import`   |
| ocr     | macOS Vision (osascript/JXA, intended fast path) → `tesseract`        |

Notes:

- Vision is the intended fast OCR path; tesseract on a full retina screenshot
  can exceed the 500 ms bar, so it is a fallback, not the target path. The
  Vision timing claim still needs an M1/M2 hardware measurement.
- macOS screen capture needs Screen Recording permission for the calling
  terminal/app; without it `screencapture` writes a desktop-wallpaper-only
  image (text will be missing, no error).
- Without `--out`, a successful capture remains at the temporary `image` path
  in the JSON; the caller owns deleting it. Failed captures/OCR clean up their
  own temporary file. `--out` and `--image` are mutually exclusive, and
  `--region` cannot be combined with `--image`.
- Test: `python3 tests/test_g26_eye.py` (fixture OCR runs where an OCR backend
  exists; the live capture leg runs only where a capture backend exists).

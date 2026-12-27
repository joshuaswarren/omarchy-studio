# omarchy-studio-vision

Screen-frame capture + local OCR pipeline with per-stage latency tracking —
the evidence path for gate **G26** (OCR text for a captured screen frame with
measured time under 150 ms on the M1 Air).

## Pipeline

```
grim (screen frame PNG) -> local OCR engine -> { text, latency_ms: { capture, ocr, total } }
```

- **Capture**: `grim` writes one PNG frame of the wlroots/Hyprland screen.
  Any command that accepts the output PNG path as its last argument can be
  substituted with `--capture-cmd`.
- **OCR**: local only, no network. RapidOCR (onnxruntime, in-process) when
  `rapidocr-onnxruntime` is installed; otherwise the `tesseract` CLI
  (`pacman -S tesseract tesseract-data-eng`). Force one with `--engine`.
- **Latency tracking**: every result carries `latency_ms.capture`,
  `latency_ms.ocr` and `latency_ms.total` measured with `perf_counter` inside
  the pipeline — no shell timing noise.

## Usage

```bash
omarchy-studio-ocr                        # capture the screen, OCR it, print JSON
omarchy-studio-ocr --keep-image frame.png # also keep the captured frame
omarchy-studio-ocr --image frame.png      # OCR an existing frame (no capture)
python3 -m omarchy_studio_vision.bench    # cold + warm latency measurement for receipts
```

Example result:

```json
{
  "ok": true,
  "text": "MIX SESSION - master bus\nDrums   -6.2 dB   pan C",
  "engine": "tesseract",
  "image_bytes": 183204,
  "latency_ms": { "capture": 42.0, "ocr": 96.5, "total": 141.7 },
  "error": null
}
```

## Tests

```bash
python3 vision/tests/test_screen_ocr.py
```

Headless-safe: the capture stage is exercised with a fixture image, real
capture requires a live Wayland session.

## Latency notes

`tesseract` pays ~130-200 ms of CLI/model startup per invocation and scales
with frame pixels and text density; RapidOCR keeps its models warm in-process,
so warm runs are far cheaper. The bench harness reports cold and warm runs
separately — quote both in `receipts/` with exact commands, hardware model,
kernel and screen resolution per `AGENTS.md`.

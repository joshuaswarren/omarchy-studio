# Receipt: Screen-Capture OCR Pipeline with Latency Tracking (G26)

**Date:** 2026-12-27
**Gate:** `G26` in `GATES.md` — OCR text for a captured screen frame, measured
capture+OCR time under 150 ms on the M1 Air.
**Status:** pipeline landed and measured; **G26 remains OPEN** — the M1 Air
hardware measurement is still outstanding. Exact closing commands are at the
bottom of this receipt.

## What landed

- `vision/omarchy_studio_vision/screen_ocr.py` — pipeline: capture command
  (default `grim`, output PNG path appended as last argument) → local OCR →
  JSON result with `text` and `latency_ms.{capture,ocr,total}` measured with
  `perf_counter` inside the pipeline. Engines: `rapidocr` (in-process
  onnxruntime, warm models) if installed, otherwise the `tesseract` CLI
  fallback; `--engine` forces one. `--image` OCRs a saved frame without
  capturing.
- `vision/omarchy_studio_vision/cli.py` — `omarchy-studio-ocr` prints the JSON result.
- `vision/omarchy_studio_vision/bench.py` — cold/warm latency measurement harness
  (`python3 -m omarchy_studio_vision.bench`).
- `vision/tests/test_screen_ocr.py` — 4 behavior tests, headless-safe
  (fixture-based fake capture; real capture needs a live Wayland session):
  `Ran 4 tests ... OK`.

## Measurement host (NOT the M1 Air)

```
Linux 7.0.14-36-pve #1 SMP PREEMPT_DYNAMIC PMX 7.0.14-36 (2026-12-19T08:37Z) x86_64 GNU/Linux
model name: AMD EPYC 7443P 24-Core Processor (16 vCPU, Proxmox VM)
tesseract 5.3.0 / leptonica-1.82.0, Python 3.11.2
rapidocr-onnxruntime (pip, onnxruntime CPU)
no Wayland session on this host — capture stage unmeasurable here; OCR stage measured on frames.
```

## Raw measurements on this host

### tesseract 5.3.0, 1920×1080 dense-text frame (221 words)

```
calib_full.png  (default psm3)        6124.8 ms  words=200
calib_full.png  --psm 6               2586.4 ms  words=221
calib_full.png  --oem 1 --psm 6       4647.1 ms  words=221
```

### tesseract, 1920×1080 sparse desktop-like frame (~35-41 words)

```
psm11                              1112.6 ms words=35
psm11 no-dawgs (fast flags)         871.9 ms words=41
psm6                               1162.6 ms words=36
```

### tesseract floor (200×60 blank image — startup + model load only)

```
default psm3   135.9 ms
psm6           134.0 ms
```

### pipeline bench, 800×300 fixture, tesseract engine

`python3 -m omarchy_studio_vision.bench --image tests/fixtures/frame.png --engine tesseract --runs 3`

```
cold_total_ms: 773.2   warm_total_ms: 277.7   (ocr stage alone: cold 709.4, warm 276-284 ms)
text: 'OMARCHY STUDIOOCR FIXTURE\ncapture >ocr-> latency _ms\nSENTINEL 4242 measured locally'
```

Note: tesseract CLI re-pays process + model startup on every invocation —
"warm" only reflects the OS page cache. `--psm 6` + `tessedit_do_invert` left
**enabled**: disabling inversion misreads dark-mode (light-on-dark) frames as
garbage (`'Cea tee rans\nree mS\nemery'` vs correct output), a correctness
regression not worth ~30 ms.

### rapidocr-onnxruntime, same 800×300 fixture (this VM)

```
default threads:  cold 24416.5 ms  warm 2271-2494 ms   (text correct)
intra_op_num_threads=1:  warm 1317-1445 ms
intra_op_num_threads=2:  warm 723-762 ms
```

onnxruntime spammed `pthread_setaffinity_np failed ... error code: 22` in this
cgroup-restricted VM; its thread pool thrashes here, so these numbers are a VM
artifact floor, not an M1 prediction. Even so, on **this** host neither engine
comes near 150 ms, and tesseract's floor (~134 ms startup alone, before a
single pixel is recognized) shows full-frame OCR inside 150 ms needs the
in-process warm engine (rapidocr), not a per-invocation CLI.

## Why the gate stays open

`G26` is defined on **M1 Air** hardware. This host is an x86_64 VM with no
Wayland session; no number measured here can close it. Everything needed to
close it is committed.

## Exact closing procedure on the M1 Air

In a live Hyprland session on the M1 Air (Omarchy), with the target screen content visible:

```bash
cd <repo>/vision
python3 -m venv ~/.venvs/studio-vision
~/.venvs/studio-vision/bin/pip install -e . rapidocr-onnxruntime
export PATH="$HOME/.venvs/studio-vision/bin:$PATH"
~/.venvs/studio-vision/bin/python -m omarchy_studio_vision.bench --runs 5
omarchy-studio-ocr --keep-image /tmp/g26-frame.png   # single-shot JSON evidence
```

Record in a new receipt: exact commands, raw JSON output (including
`latency_ms.capture/.ocr/.total` per run), kernel (`uname -srvmo`), grim
version, python version, screen resolution (`hyprctl monitors`), and whether
`warm_total_ms` is under 150 ms. If warm is under 150 ms, check off `G26` in
`GATES.md` citing that receipt. If it misses, the knob with the most headroom
is capture scale (`grim -s 0.5` — capture cost and OCR pixels both shrink) or
region-limited OCR; full-frame dense text at 1080p+ is the worst case and a
sparse typical desktop is the representative case.

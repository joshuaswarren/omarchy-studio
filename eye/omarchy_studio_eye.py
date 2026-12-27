#!/usr/bin/env python3
"""omarchy-studio-eye — local screen capture + OCR -> text + timestamp (G26).

Single command, JSON on stdout:

    python3 eye/omarchy_studio_eye.py snap                  # capture the screen
    python3 eye/omarchy_studio_eye.py snap --image F.png    # OCR an existing image
    python3 eye/omarchy_studio_eye.py snap --out F.png      # keep the capture

Backends (auto-detected, first available):
  capture: macOS `screencapture` | Wayland `grim` | X11 `import`
  ocr:     macOS Vision via osascript/JXA (zero deps, fast path) | `tesseract`

Output: {"text", "timestamp", "elapsed_ms", "backend", "image", "platform"}
The elapsed_ms is the end-to-end snap time; the goal bar is < 500 ms on M1/M2.
"""
import argparse
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

# Vision text recognition via the ObjC bridge macOS already ships: no deps,
# ~tens of ms per frame. recognitionLevel 0 = VNRequestTextRecognitionLevelFast.
VISION_JXA = """
ObjC.import('Vision');
function run(argv) {
  const url = $.NSURL.fileURLWithPath(argv[0]);
  const handler = $.VNImageRequestHandler.alloc.initWithURLOptions(url, $.NSDictionary.dictionary);
  const request = $.VNRecognizeTextRequest.alloc.init;
  request.recognitionLevel = 0;
  request.usesLanguageCorrection = false;
  let err = Ref();
  if (!handler.performRequestsError($.NSArray.arrayWithObject(request), err))
    throw new Error(err[0] ? String(err[0].localizedDescription.js) : 'Vision request failed');
  const out = [];
  const results = request.results;
  for (let i = 0; i < results.count; i++) {
    const cand = results.objectAtIndex(i).topCandidates(1);
    if (cand.count > 0) out.push(cand.objectAtIndex(0).string.js);
  }
  return out.join('\\n');
}
"""


def capture(out: Path, cleanup: bool) -> Path:
    if platform.system() == "darwin":
        cmd = ["screencapture", "-x", "-t", "png", str(out)]
    elif os.environ.get("WAYLAND_DISPLAY"):
        cmd = ["grim", str(out)]
    elif os.environ.get("DISPLAY"):
        cmd = ["import", "-window", "root", str(out)]
    else:
        raise RuntimeError(
            "no screen capture backend: need macOS, WAYLAND_DISPLAY, or DISPLAY "
            "(use --image to OCR an existing file)")
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, check=False,
                             timeout=30)
    except OSError as exc:
        if cleanup:
            out.unlink(missing_ok=True)
        raise RuntimeError(f"capture backend {cmd[0]!r} is not runnable: {exc}") from None
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"capture backend {cmd[0]} hung (30s limit)") from None
    if res.returncode != 0 or not out.exists() or out.stat().st_size == 0:
        if cleanup:
            out.unlink(missing_ok=True)
        raise RuntimeError(
            f"capture failed ({cmd[0]}): "
            f"{res.stderr.strip() if res else 'no output file'}")
    return out


def ocr(image: Path) -> tuple[str, str]:
    if platform.system() == "darwin":
        try:
            res = subprocess.run(
                ["osascript", "-l", "JavaScript", "-e", VISION_JXA, str(image)],
                capture_output=True, text=True, timeout=10, check=False)
            if res.returncode == 0:
                return res.stdout.strip(), "vision"
            print(f"eye: Vision backend failed, falling back to tesseract: "
                  f"{res.stderr.strip()}", file=sys.stderr)
        except (OSError, subprocess.TimeoutExpired) as exc:
            print(f"eye: Vision backend unavailable, falling back to tesseract: {exc}",
                  file=sys.stderr)
    if shutil.which("tesseract"):
        try:
            res = subprocess.run(["tesseract", str(image), "stdout"], check=False,
                                 capture_output=True, text=True, timeout=120)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise RuntimeError(f"tesseract failed: {exc}") from None
        if res.returncode != 0:
            raise RuntimeError(f"tesseract failed: {res.stderr.strip()}")
        return res.stdout.strip(), "tesseract"
    raise RuntimeError("no OCR backend: Vision unavailable and tesseract not found")


def snap(image: str | None, out: str | None) -> dict:
    start = time.perf_counter()
    if image:
        path = Path(image)
        if not path.exists():
            raise RuntimeError(f"image not found: {path}")
    else:
        fd, tmp = tempfile.mkstemp(prefix="omarchy-studio-eye-", suffix=".png")
        os.close(fd)
        # unlink our own temp file on failure; never a user-supplied --out file
        path = capture(Path(out) if out else Path(tmp), cleanup=out is None)
    text, backend = ocr(path)
    return {
        "text": text,
        "timestamp": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
        "elapsed_ms": round((time.perf_counter() - start) * 1000, 1),
        "backend": backend,
        "image": str(path),
        "platform": platform.platform(),
    }


def main() -> int:
    parser = argparse.ArgumentParser(prog="omarchy-studio-eye", description=__doc__)
    parser.add_argument("command", nargs="?", default="snap", choices=["snap"])
    parser.add_argument("--image", help="OCR this image instead of capturing the screen")
    parser.add_argument("--out", help="keep the captured screenshot at this path")
    args = parser.parse_args()
    try:
        print(json.dumps(snap(args.image, args.out), indent=2))
        return 0
    except RuntimeError as exc:
        print(f"eye: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())

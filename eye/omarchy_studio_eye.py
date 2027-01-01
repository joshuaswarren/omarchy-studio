#!/usr/bin/env python3
"""omarchy-studio-eye — local screen capture + OCR -> text + timestamp (G26).

Single command, JSON on stdout:

    python3 eye/omarchy_studio_eye.py snap                            # capture the screen
    python3 eye/omarchy_studio_eye.py snap --region 320,180,1280,720  # capture a 720p region
    python3 eye/omarchy_studio_eye.py snap --image F.png              # OCR an existing image
    python3 eye/omarchy_studio_eye.py snap --out F.png                # keep the capture

Backends (auto-detected, first available):
  capture: macOS `screencapture` | Wayland `grim` | X11 `scrot` | X11 `import`
  ocr:     macOS Vision via osascript/JXA (zero deps, fast path) | `tesseract`

Output: {"text", "timestamp", "elapsed_ms", "capture_ms", "ocr_ms",
         "backend", "capture_backend", "image", "platform", ["region"]}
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
# ~tens of ms per frame. recognitionLevel 1 = VNRequestTextRecognitionLevelFast.
VISION_JXA = """
ObjC.import('Foundation');
ObjC.import('Vision');
function run(argv) {
  const url = $.NSURL.fileURLWithPath(argv[0]);
  const handler = $.VNImageRequestHandler.alloc.initWithURLOptions(url, $({}));
  const request = $.VNRecognizeTextRequest.alloc.init;
  request.recognitionLevel = 1;
  request.usesLanguageCorrection = false;
  const err = Ref();
  if (!handler.performRequestsError($([request]), err)) {
    const visionErr = err[0];
    const message = visionErr && !visionErr.isNil()
      ? ObjC.unwrap(visionErr.localizedDescription)
      : 'Vision request failed';
    throw new Error(message);
  }
  const out = [];
  const results = request.results;
  for (let i = 0; i < results.count; i++) {
    const cand = results.objectAtIndex(i).topCandidates(1);
    if (cand.count > 0) out.push(ObjC.unwrap(cand.objectAtIndex(0).string));
  }
  return out.join('\\n');
}
"""


def parse_region(spec: str) -> tuple[int, int, int, int]:
    parts = spec.split(",")
    if len(parts) != 4 or not all(p.isascii() and p.isdigit() for p in parts):
        raise RuntimeError(
            f"invalid --region {spec!r}: expected X,Y,W,H with X,Y >= 0 and W,H > 0")
    try:
        x, y, w, h = (int(p) for p in parts)
    except ValueError:
        raise RuntimeError(
            f"invalid --region {spec!r}: expected X,Y,W,H with X,Y >= 0 and W,H > 0") from None
    if w <= 0 or h <= 0:
        raise RuntimeError(
            f"invalid --region {spec!r}: expected X,Y,W,H with X,Y >= 0 and W,H > 0")
    return x, y, w, h


def capture_command(out: Path, region: tuple[int, int, int, int] | None = None) -> list[str]:
    if sys.platform == "darwin":
        cmd = ["screencapture", "-x", "-t", "png"]
        if region is not None:
            x, y, w, h = region
            cmd += ["-R", f"{x},{y},{w},{h}"]
        return [*cmd, str(out)]
    if os.environ.get("WAYLAND_DISPLAY") and shutil.which("grim"):
        cmd = ["grim"]
        if region is not None:
            x, y, w, h = region
            cmd += ["-g", f"{x},{y} {w}x{h}"]
        return [*cmd, str(out)]
    if os.environ.get("DISPLAY") and shutil.which("scrot"):
        cmd = ["scrot", "-o"]
        if region is not None:
            x, y, w, h = region
            cmd += ["-a", f"{x},{y},{w},{h}"]
        return [*cmd, str(out)]
    if os.environ.get("DISPLAY") and shutil.which("import"):
        cmd = ["import", "-window", "root"]
        if region is not None:
            x, y, w, h = region
            cmd += ["-crop", f"{w}x{h}+{x}+{y}"]
        return [*cmd, str(out)]
    raise RuntimeError(
        "no screen capture backend: need macOS screencapture, Wayland with "
        "grim, or X11 with scrot or ImageMagick import (use --image to OCR an existing file)")


def capture(out: Path, cleanup: bool,
            region: tuple[int, int, int, int] | None = None) -> tuple[Path, str]:
    try:
        cmd = capture_command(out, region)
    except RuntimeError:
        if cleanup:
            out.unlink(missing_ok=True)
        raise
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, check=False,
                             timeout=30)
    except OSError as exc:
        if cleanup:
            out.unlink(missing_ok=True)
        raise RuntimeError(f"capture backend {cmd[0]!r} is not runnable: {exc}") from None
    except subprocess.TimeoutExpired:
        if cleanup:
            out.unlink(missing_ok=True)
        raise RuntimeError(f"capture backend {cmd[0]} hung (30s limit)") from None
    if res.returncode != 0 or not out.exists() or out.stat().st_size == 0:
        if cleanup:
            out.unlink(missing_ok=True)
        detail = res.stderr.strip() or "no output file"
        raise RuntimeError(f"capture failed ({cmd[0]}): {detail}")
    return out, cmd[0]


def ocr(image: Path) -> tuple[str, str]:
    if sys.platform == "darwin":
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


def snap(image: str | None, out: str | None,
         region: tuple[int, int, int, int] | None = None) -> dict:
    if image and region is not None:
        raise RuntimeError("--region cannot be combined with --image")
    start = time.perf_counter()
    temp_path: Path | None = None
    try:
        if image:
            path = Path(image)
            if not path.exists():
                raise RuntimeError(f"image not found: {path}")
            capture_backend = "file"
            capture_ms = 0.0
        else:
            if out:
                capture_path = Path(out)
            else:
                fd, tmp = tempfile.mkstemp(prefix="omarchy-studio-eye-", suffix=".png")
                os.close(fd)
                temp_path = Path(tmp)
                capture_path = temp_path
            t_cap = time.perf_counter()
            # unlink our own temp file on failure; never a user-supplied --out file
            path, capture_backend = capture(
                capture_path, cleanup=temp_path is not None, region=region)
            capture_ms = round((time.perf_counter() - t_cap) * 1000, 1)
        t_ocr = time.perf_counter()
        text, backend = ocr(path)
        ocr_ms = round((time.perf_counter() - t_ocr) * 1000, 1)
    except Exception:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)
        raise
    result = {
        "text": text,
        # Keep timezone.utc: datetime.UTC needs Python 3.11+, while macOS system
        # Python versions in the field may be older (the CLI already needs 3.10).
        "timestamp": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),  # noqa: UP017
        "elapsed_ms": round((time.perf_counter() - start) * 1000, 1),
        "capture_ms": capture_ms,
        "ocr_ms": ocr_ms,
        "backend": backend,
        "capture_backend": capture_backend,
        "image": str(path),
        "platform": platform.platform(),
    }
    if region is not None:
        x, y, w, h = region
        result["region"] = f"{x},{y},{w},{h}"
    return result


def main() -> int:
    parser = argparse.ArgumentParser(prog="omarchy-studio-eye", description=__doc__)
    parser.add_argument("command", nargs="?", default="snap", choices=["snap"])
    paths = parser.add_mutually_exclusive_group()
    paths.add_argument("--image", help="OCR this image instead of capturing the screen")
    paths.add_argument("--out", help="write the captured screenshot to this path")
    parser.add_argument("--region", help="capture only X,Y,W,H desktop region")
    args = parser.parse_args()
    try:
        region = parse_region(args.region) if args.region is not None else None
        print(json.dumps(snap(args.image, args.out, region=region), indent=2))
        return 0
    except RuntimeError as exc:
        print(f"eye: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())

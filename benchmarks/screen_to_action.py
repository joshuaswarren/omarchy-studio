#!/usr/bin/env python3
"""G26: replay a recorded desktop through local OCR and the Studio quantum CLI.

    python3 benchmarks/screen_to_action.py > screen-to-action.json

The PNGs are successive full Xvfb desktop grabs of a Zutty session, just
before Return on the live and studio commands. Capture is frame read/decode,
not compositor latency. The CLI's metadata write goes to echo, not PipeWire.
Top-level times sum the two loops, excluding time between frames.
Requires Linux, strace, Pillow and Tesseract with local English data.
"""
import io
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from time import perf_counter_ns

ROOT = Path(__file__).resolve().parents[1]
RECORDING = ROOT / "tests/fixtures/g26"
STUDIO = ROOT / "packaging/omarchy-studio-base/omarchy-studio"
SIZE = (1920, 1080)


def dispatch(text):
    # Terminal scrollback also contains valid commands. Never evaluate OCR as shell input.
    prompt = text.strip().rpartition("\n")[2]
    match = re.fullmatch(r"\$ omarchy-studio quantum profile (live|studio)", prompt)
    if not match:
        raise ValueError(f"unexpected OCR prompt: {prompt!r}")
    profile = match[1]
    result = subprocess.check_output(
        [STUDIO, "quantum", "profile", profile], text=True, timeout=5,
        env={"PATH": "/usr/bin:/bin", "HOME": "/nonexistent", "PW_METADATA": "/bin/echo"},
    )
    quantum = {"live": 128, "studio": 256}[profile]
    if not result.startswith(f"0 clock.force-quantum {quantum}\n"):
        raise RuntimeError(f"wrong metadata dispatch: {result!r}")
    return profile, quantum


def measure(path):
    from PIL import Image

    start = perf_counter_ns()
    pixels = io.BytesIO()
    with Image.open(path) as image:
        if image.size != SIZE:
            raise ValueError(f"{path.name}: expected 1920x1080, got {image.size}")
        image.convert("L").save(pixels, format="PPM")
    captured = perf_counter_ns()
    text = subprocess.check_output(
        ["tesseract", "stdin", "stdout", "-l", "eng", "--psm", "6"],
        input=pixels.getvalue(), timeout=30, env={**os.environ, "OMP_THREAD_LIMIT": "1"},
    ).decode()
    recognized = perf_counter_ns()
    profile, quantum = dispatch(text)
    end = perf_counter_ns()
    return {
        "frame": path.name, "profile": profile, "quantum": quantum,
        "capture_ms": (captured - start) / 1_000_000,
        "ocr_ms": (recognized - captured) / 1_000_000,
        "dispatch_ms": (end - recognized) / 1_000_000,
        "total_ms": (end - start) / 1_000_000,
    }


def replay():
    frames = [measure(RECORDING / name) for name in ("01.png", "02.png")]
    if [f["profile"] for f in frames] != ["live", "studio"]:
        raise RuntimeError("expected the recorded live → studio transition")
    return frames


def offline(command):
    """Deny socket calls throughout the process tree, even if the caller ignores EPERM."""
    with tempfile.NamedTemporaryFile(mode="r") as trace:
        raw = subprocess.check_output([
            "strace", "-f", "-qq", "--seccomp-bpf", "-e", "signal=none",
            "-e", "trace=%network", "-e", "inject=%network:error=EPERM",
            "-o", trace.name, "--", *command,
        ], timeout=80)
        # libc probes the local nscd socket at startup. Even that IPC is denied.
        calls = [line for line in trace if " socket(AF_UNIX," not in line]
    if calls:
        raise RuntimeError(f"network syscall during replay: {calls[0].strip()}")
    return raw, len(calls)


def receipt():
    raw, calls = offline([sys.executable, __file__, "--replay"])
    frames = json.loads(raw)
    return {
        "workflow": "quantum-profile", "width": SIZE[0], "height": SIZE[1],
        "capture": "recorded-png", "ocr": "tesseract",
        "dispatch": "omarchy-studio quantum profile (PW_METADATA=/bin/echo)",
        "network_calls": calls, "frames": frames,
        **{key: round(sum(frame[key] for frame in frames), 6)
           for key in ("capture_ms", "ocr_ms", "dispatch_ms", "total_ms")},
    }


if __name__ == "__main__":
    if sys.argv[1:] == ["--replay"]:
        print(json.dumps(replay()))
    else:
        print(json.dumps(receipt(), indent=2))

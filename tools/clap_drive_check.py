#!/usr/bin/env python3
"""Score a drive-effect host render against its dry control.

The offline host probe renders the same known input twice through a real DAW:
once with the drive-effect CLAP as the track's only FX (wet) and once with an
empty FX chain (dry). This tool measures both WAVs and decides whether the wet
render is evidence that the plugin actually processed audio:

  - finite      every sample decodes to a finite number. Float WAVs can carry
                NaN/Inf straight out of a broken plugin; integer WAVs clamp
                them to a rail, which the clip check catches.
  - non-silent  the wet render has energy above --min-rms-db (a muted or
                bypassed render fails here; -inf dB is not "perfect").
  - not clipped the wet render never saturates at --max-peak.
  - differs     wet differs from dry by at least --min-diff-db. A dry render is
                exactly what a missing plugin produces (hosts exit 0 for that),
                so exit codes are never trusted, only the measured audio.
  - dc offset   |mean| of the wet render below --max-dc. This is what rejects
                the deliberately broken sibling fixture
                (tests/fixtures/prompts/drive-effect-broken.dsp, +0.05 bias).
  - frames      wet and dry cover the same material.

Used with --expect-broken as a negative control: the tool exits 0 only when the
WAV parses, is measurable, and violates at least one check — a wrong path, a
corrupt render or a scorer crash fails instead of passing vacuously.

Reads integer PCM (8/16/24/32-bit) and IEEE float WAVs (32/64-bit, plain or
WAVE_FORMAT_EXTENSIBLE). PCM only, stdlib only.
"""
import argparse
import json
import math
import struct
import sys
from pathlib import Path

WAVE_FORMAT_EXTENSIBLE = 0xFFFE
_GUID_FORMATS = {0x0001: 1, 0x0003: 3}  # first 2 bytes of KSDATAFORMAT sub-guid


def _iter_chunks(raw):
    """Yield (chunk-id, payload) for the chunks of a RIFF/WAVE body."""
    if len(raw) < 12 or raw[0:4] != b"RIFF" or raw[8:12] != b"WAVE":
        raise ValueError("not a RIFF/WAVE file")
    pos = 12
    while pos + 8 <= len(raw):
        cid, size = raw[pos:pos + 4], struct.unpack("<I", raw[pos + 4:pos + 8])[0]
        yield cid, raw[pos + 8:pos + 8 + size]
        pos += 8 + size + (size & 1)  # chunks are word-aligned


def read_wav(path):
    """Return {rate, channels, frames, format, samples} for a WAV file.

    samples is a flat list of normalized floats (interleaved channels). Raises
    ValueError on anything the checks below would silently misread.
    """
    raw = Path(path).read_bytes()
    fmt = {}
    data = None
    for cid, payload in _iter_chunks(raw):
        if cid == b"fmt " and len(payload) >= 16:
            audio_format, channels, rate = struct.unpack("<HHI", payload[0:8])
            bits = struct.unpack("<H", payload[14:16])[0]
            if audio_format == WAVE_FORMAT_EXTENSIBLE and len(payload) >= 40:
                audio_format = struct.unpack("<H", payload[24:26])[0]
            fmt = {"format": audio_format, "channels": channels, "rate": rate, "bits": bits}
        elif cid == b"data":
            data = payload
    if not fmt or data is None:
        raise ValueError(f"{path}: missing fmt or data chunk")
    channels, bits, audio_format = fmt["channels"], fmt["bits"], fmt["format"]
    if channels < 1 or bits % 8 or bits not in (8, 16, 24, 32, 64):
        raise ValueError(f"{path}: unsupported layout ({channels} ch, {bits} bit)")
    bytes_per = bits // 8
    if len(data) % bytes_per:
        # One guard for every encoding: a trailing partial sample means the
        # render was cut off, and silently dropping it would let a truncated
        # render measure as a slightly shorter-but-clean one.
        raise ValueError(f"{path}: truncated sample data")
    if audio_format == 1:
        if bits == 8:
            samples = [b / 128.0 - 1.0 for b in data]
        elif bits == 16:
            samples = [v / 32768.0 for v in struct.unpack(f"<{len(data) // 2}h", data)]
        elif bits == 24:
            samples = []
            for i in range(0, len(data), 3):
                b = data[i:i + 3]
                v = int.from_bytes(b + (b"\xff" if b[2] & 0x80 else b"\x00"), "little", signed=True)
                samples.append(v / 8388608.0)
        else:
            samples = [v / 2147483648.0 for v in struct.unpack(f"<{len(data) // 4}i", data)]
    elif audio_format == 3 and bits in (32, 64):
        kind = "f" if bits == 32 else "d"
        samples = list(struct.unpack(f"<{len(data) // (bits // 8)}{kind}", data))
    else:
        raise ValueError(f"{path}: unsupported WAV format tag {audio_format} at {bits} bit")
    return {
        "path": str(path),
        "format": ("int" if audio_format == 1 else "float") + str(bits),
        "rate": fmt["rate"],
        "channels": channels,
        "frames": len(samples) // channels,
        "samples": samples,
    }


def measure(read):
    """Peak, RMS in dBFS and DC offset (mean) of one interleaved WAV read."""
    samples = read["samples"]
    if not samples:
        raise ValueError(f"{read['path']}: no samples")
    finite = [x for x in samples if math.isfinite(x)]
    nonfinite = len(samples) - len(finite)
    if not finite:
        finite = [0.0]  # keep the arithmetic defined; the finiteness check fails anyway
    peak = max(abs(x) for x in samples if math.isfinite(x))
    rms = math.sqrt(sum(x * x for x in finite) / len(finite))
    dc = sum(finite) / len(finite)
    return {
        "path": read["path"],
        "format": read["format"],
        "rate": read["rate"],
        "channels": read["channels"],
        "frames": read["frames"],
        "peak": peak,
        "peak_db": 20.0 * math.log10(peak) if peak > 0 else float("-inf"),
        "rms_db": 20.0 * math.log10(rms) if rms > 0 else float("-inf"),
        "dc": dc,
        "dc_db": 20.0 * math.log10(abs(dc)) if dc else float("-inf"),
        "nonfinite": nonfinite,
    }


def score(dry, wet, *, min_diff_db=0.3, min_rms_db=-60.0, max_dc=0.01,
          max_peak=0.999, max_frames_delta=2):
    """All drive-effect contract checks at once. `dry`/`wet` are read_wav dicts."""
    dm, wm = measure(dry), measure(wet)
    rms_delta_db = wm["rms_db"] - dm["rms_db"]
    checks = {
        "finite": wm["nonfinite"] == 0 and dm["nonfinite"] == 0,
        "non_silent": wm["rms_db"] > min_rms_db,
        "not_clipped": wm["peak"] <= max_peak,
        "differs_from_dry": math.isfinite(rms_delta_db) and abs(rms_delta_db) >= min_diff_db,
        "dc_offset": abs(wm["dc"]) <= max_dc,
        "frames_match": abs(wm["frames"] - dm["frames"]) <= max_frames_delta,
        "same_material": wm["rate"] == dm["rate"] and wm["channels"] == dm["channels"],
    }
    violations = []
    if not checks["finite"]:
        violations.append(f"non-finite samples in render ({wm['nonfinite']} in wet, {dm['nonfinite']} in dry)")
    if not checks["non_silent"]:
        violations.append(f"wet render is silent ({wm['rms_db']:.1f} dBFS)")
    if not checks["not_clipped"]:
        violations.append(f"wet render clips or rails ({wm['peak_db']:.1f} dBFS peak)")
    if not checks["differs_from_dry"]:
        violations.append(
            f"wet render matches the dry control within {min_diff_db} dB "
            f"(delta {rms_delta_db:.3f} dB) — that is what a missing plugin renders"
        )
    if not checks["dc_offset"]:
        violations.append(f"DC offset {wm['dc']:.4f} ({wm['dc_db']:.1f} dBFS) above {max_dc}")
    if not checks["frames_match"]:
        violations.append(f"frame count changed between dry ({dm['frames']}) and wet ({wm['frames']})")
    if not checks["same_material"]:
        violations.append(f"dry and wet renders are not the same material ({dm['rate']} ch{dm['channels']} vs {wm['rate']} ch{wm['channels']})")
    return {
        "dry": dm,
        "wet": wm,
        "rms_delta_db": rms_delta_db,
        "checks": checks,
        "violations": violations,
        "passed": not violations,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dry", help="render of the same project with no plugin (or a broken render for --expect-broken)")
    parser.add_argument("wet", help="render through the drive-effect CLAP")
    parser.add_argument("--min-diff-db", type=float, default=0.3)
    parser.add_argument("--min-rms-db", type=float, default=-60.0)
    parser.add_argument("--max-dc", type=float, default=0.01)
    parser.add_argument("--max-peak", type=float, default=0.999)
    parser.add_argument("--max-frames-delta", type=int, default=2)
    parser.add_argument("--expect-broken", action="store_true",
                        help="exit 0 only when the wet render is measurable AND rejected by the checks")
    args = parser.parse_args(argv)
    try:
        result = score(
            read_wav(args.dry), read_wav(args.wet),
            min_diff_db=args.min_diff_db, min_rms_db=args.min_rms_db,
            max_dc=args.max_dc, max_peak=args.max_peak,
            max_frames_delta=args.max_frames_delta,
        )
    except (OSError, ValueError) as exc:
        print(f"clap_drive_check: {exc}", file=sys.stderr)
        return 1
    if args.expect_broken:
        result["expect_broken"] = "rejected" if result["violations"] else "accepted"
        print(json.dumps(result, sort_keys=True))
        return 0 if result["violations"] else 1
    print(json.dumps(result, sort_keys=True))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())

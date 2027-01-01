#!/usr/bin/env python3
"""Score a reverb-effect host render against a synthetic impulse.

The offline host probe renders the same synthetic impulse (a one-sample click
at 48 kHz) through a real DAW twice: once with the reverb CLAP as the track's
only FX (wet) and once with that FX chain bypassed or absent. This tool writes
the impulse, measures both WAVs and decides whether the wet render is evidence
that the reverb actually processed audio:

  - finite      every sample is finite, the peak stays below --max-peak and the
                render is not silent. This is what a crashed plugin or a
                zeroed buffer fails.
  - tail        after the impulse onset the wet render must still carry energy:
                the RMS over the tail band (onset+--tail-delay-ms .. +--tail-band-ms
                later) must stay above --min-tail-db. A bypassed or dry render
                is a click and then digital silence — no tail — and fails here.
  - decay       the late tail must be quieter than the early tail: RMS over the
                last half of the analysis window at least --min-decay-db below
                the first half. A non-decaying or growing tail fails here.
  - frames      wet and dry cover the same material length.

Used with --expect-broken as a negative control: the tool exits 0 only when the
WAV parses, is measurable and violates at least one check — a wrong path, a
corrupt render or a scorer crash fails instead of passing vacuously.

Reads integer PCM (8/16/24/32-bit) and IEEE float WAVs (32/64-bit, plain or
WAVE_FORMAT_EXTENSIBLE). PCM only, stdlib only.
"""
import argparse
import json
import math
import struct
import sys
import wave
from pathlib import Path

WAVE_FORMAT_EXTENSIBLE = 0xFFFE
_GUID_FORMATS = {0x0001: 1, 0x0003: 3}  # first 2 bytes of KSDATAFORMAT sub-guid


def write_impulse(path, rate=48000, seconds=1.0, amplitude=0.5, click_frames=1):
    """Write a stereo click: <click_frames> samples of amplitude, then silence."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    frames = round(seconds * rate)
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(2)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        rows = bytearray()
        for i in range(frames):
            sample = round(amplitude * 32767.0) if i < click_frames else 0
            rows += struct.pack("<hh", sample, sample)
        wav.writeframes(bytes(rows))


def _iter_chunks(raw):
    """Yield (chunk-id, payload) for the chunks of a RIFF/WAVE body."""
    if len(raw) < 12 or raw[0:4] != b"RIFF" or raw[8:12] != b"WAVE":
        raise ValueError("not a RIFF/WAVE file")
    pos = 12
    while pos + 8 <= len(raw):
        cid = raw[pos:pos + 4]
        size = int.from_bytes(raw[pos + 4:pos + 8], "little")
        yield cid, raw[pos + 8:pos + 8 + size]
        pos += 8 + size + (size & 1)


def read_wav(path):
    """Return {rate, channels, frames, format, samples} for a WAV file.

    samples is a flat list of normalized floats, frames interleaved.
    """
    raw = Path(path).read_bytes()
    rate = channels = frames = fmt = None
    body = b""
    for cid, payload in _iter_chunks(raw):
        if cid == b"fmt ":
            if len(payload) < 16:
                raise ValueError("fmt chunk too short")
            fmt, channels, rate = struct.unpack_from("<H", payload, 0)[0], \
                struct.unpack_from("<H", payload, 2)[0], \
                struct.unpack_from("<I", payload, 4)[0]
            if fmt == WAVE_FORMAT_EXTENSIBLE:
                if len(payload) < 40:
                    raise ValueError("extensible fmt chunk too short")
                sub = struct.unpack_from("<H", payload, 24)[0]
                if sub not in _GUID_FORMATS:
                    raise ValueError(f"unsupported extensible format {sub:#x}")
                fmt = _GUID_FORMATS[sub]
            if fmt not in (1, 3):
                raise ValueError(f"unsupported WAV format {fmt} (need PCM or float)")
            width = struct.unpack_from("<H", payload, 14)[0]
        elif cid == b"data":
            body = payload
    if rate is None or channels is None or not body:
        raise ValueError(f"{path}: missing fmt or data chunk")
    width = width // 8 if width else None
    if width == 3:
        samples = []
        for i in range(0, len(body), 3):
            b = body[i:i + 3]
            v = int.from_bytes(b + (b"\xff" if b[2] & 0x80 else b"\x00"), "little", signed=True)
            samples.append(v / 8388608.0)
    elif width == 2:
        n = len(body) // 2
        samples = [v / 32768.0 for v in struct.unpack_from(f"<{n}h", body)]
    elif width == 1:
        samples = [(b - 128) / 128.0 for b in body]
    elif width == 4:
        if fmt == 3:
            n = len(body) // 4
            samples = list(struct.unpack_from(f"<{n}f", body))
        else:
            n = len(body) // 4
            samples = [v / 2147483648.0 for v in struct.unpack_from(f"<{n}i", body)]
    elif width == 8:
        if fmt != 3:
            raise ValueError("8-bit integer PCM is not a supported width")
        n = len(body) // 8
        samples = list(struct.unpack_from(f"<{n}d", body))
    else:
        raise ValueError(f"unsupported sample width {width}")
    frames = len(samples) // channels
    return {"rate": rate, "channels": channels, "frames": frames,
            "format": fmt, "samples": samples}


def _db(x):
    return 20.0 * math.log10(max(x, 1e-12))


def _mono(read):
    """Downmix interleaved samples to one mono signal."""
    ch = read["channels"]
    return [sum(read["samples"][i:i + ch]) / ch for i in range(0, len(read["samples"]), ch)]


def _onset(sig, frac=0.1):
    """Index of the first sample above frac of the peak, or None."""
    peak = max(abs(x) for x in sig)
    if peak <= 0.0:
        return None
    threshold = peak * frac
    for i, x in enumerate(sig):
        if abs(x) >= threshold:
            return i
    return None


def _rms_db(sig, start, end):
    """RMS in dBFS over [start, end), clamped to the signal."""
    start, end = max(0, start), min(len(sig), end)
    if end <= start:
        return None
    acc = 0.0
    for x in sig[start:end]:
        acc += x * x
    return _db(math.sqrt(acc / (end - start)))


def measure(read):
    """Peak, RMS in dBFS and DC offset of one interleaved WAV read."""
    s = read["samples"]
    peak = max(abs(x) for x in s) if s else 0.0
    rms = math.sqrt(sum(x * x for x in s) / len(s)) if s else 0.0
    dc = sum(s) / len(s) if s else 0.0
    return {"peak": peak, "rms_db": _db(rms), "dc": dc}


def score(impulse, wet, *, tail_delay_ms=100, tail_band_ms=250, min_tail_db=-90.0,
          min_decay_db=3.0, min_rms_db=-80.0, max_peak=0.999, max_frames_delta=8):
    """Verdict dict for the wet reverb render against its impulse input."""
    violations = []
    result = {
        "input": {k: impulse[k] for k in ("rate", "channels", "frames")},
        "wet": measure(wet),
        "checks": {},
    }
    if wet["rate"] != impulse["rate"] or wet["channels"] != impulse["channels"]:
        violations.append("shape: rate/channels differ from the impulse input")
        result["checks"]["shape"] = "fail"
    else:
        result["checks"]["shape"] = "pass"

    samples = wet["samples"]
    finite = all(math.isfinite(x) for x in samples)
    result["checks"]["finite"] = "pass" if finite else "fail"
    if not finite:
        violations.append("finite: non-finite sample in the wet render")
    if result["wet"]["peak"] > max_peak:
        violations.append(f"peak: {result['wet']['peak']:.4f} above {max_peak}")
        result["checks"]["peak"] = "fail"
    else:
        result["checks"]["peak"] = "pass"
    if result["wet"]["rms_db"] < min_rms_db:
        violations.append(f"silence: wet render RMS {result['wet']['rms_db']:.2f} dBFS")
        result["checks"]["silence"] = "fail"
    else:
        result["checks"]["silence"] = "pass"

    mono = _mono(wet)
    rate = wet["rate"]
    onset = _onset(mono)
    result["onset_frame"] = onset
    band = round(tail_band_ms * rate / 1000.0)
    early_start = (onset if onset is not None else 0) + round(tail_delay_ms * rate / 1000.0)
    early_end = early_start + band
    late_start = early_end
    late_end = min(len(mono), early_end + band)
    early_db = _rms_db(mono, early_start, early_end)
    late_db = _rms_db(mono, late_start, late_end)
    result["tail"] = {"early_db": early_db, "late_db": late_db,
                      "early_frames": [early_start, early_end],
                      "late_frames": [late_start, late_end]}
    if onset is None:
        violations.append("onset: wet render has no impulse onset to measure a tail from")
        result["checks"]["tail"] = "fail"
        result["checks"]["decay"] = "fail"
    elif early_db is None or late_db is None or late_end <= late_start:
        violations.append("tail: render too short for the tail band "
                          f"({wet['frames']} frames, need {late_end})")
        result["checks"]["tail"] = "fail"
        result["checks"]["decay"] = "fail"
    else:
        if early_db < min_tail_db:
            violations.append(
                f"tail: RMS {early_db:.2f} dBFS over frames {early_start}-{early_end} "
                f"is below {min_tail_db} — no measurable tail (bypassed/dry render?)")
            result["checks"]["tail"] = "fail"
        else:
            result["checks"]["tail"] = "pass"
        if late_db > early_db - min_decay_db:
            violations.append(
                f"decay: late tail {late_db:.2f} dBFS is not below the early tail "
                f"{early_db:.2f} dBFS by {min_decay_db} dB")
            result["checks"]["decay"] = "fail"
        else:
            result["checks"]["decay"] = "pass"

    if abs(wet["frames"] - impulse["frames"]) > max_frames_delta:
        violations.append(f"frames: wet {wet['frames']} vs impulse {impulse['frames']}")
    result["violations"] = violations
    result["passed"] = not violations
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    w = sub.add_parser("write", help="write the synthetic impulse WAV")
    w.add_argument("path")
    w.add_argument("--rate", type=int, default=48000)
    w.add_argument("--seconds", type=float, default=1.0)
    w.add_argument("--amplitude", type=float, default=0.5)
    w.add_argument("--click-frames", type=int, default=1)

    c = sub.add_parser("check", help="score a wet reverb render against the impulse")
    c.add_argument("impulse", help="render of the same project with no plugin")
    c.add_argument("wet", help="render through the reverb CLAP")
    c.add_argument("--tail-delay-ms", type=float, default=100.0)
    c.add_argument("--tail-band-ms", type=float, default=250.0)
    c.add_argument("--min-tail-db", type=float, default=-90.0)
    c.add_argument("--min-decay-db", type=float, default=3.0)
    c.add_argument("--min-rms-db", type=float, default=-80.0)
    c.add_argument("--max-peak", type=float, default=0.999)
    c.add_argument("--expect-broken", action="store_true",
                   help="exit 0 only when the wet render is measurable AND rejected by the checks")
    args = parser.parse_args(argv)

    if args.command == "write":
        write_impulse(args.path, rate=args.rate, seconds=args.seconds,
                      amplitude=args.amplitude, click_frames=args.click_frames)
        print(json.dumps({"written": args.path, "rate": args.rate,
                          "seconds": args.seconds, "amplitude": args.amplitude,
                          "click_frames": args.click_frames}, sort_keys=True))
        return 0

    try:
        result = score(
            read_wav(args.impulse), read_wav(args.wet),
            tail_delay_ms=args.tail_delay_ms, tail_band_ms=args.tail_band_ms,
            min_tail_db=args.min_tail_db, min_decay_db=args.min_decay_db,
            min_rms_db=args.min_rms_db, max_peak=args.max_peak,
        )
    except (OSError, ValueError) as exc:
        print(f"clap_reverb_check: {exc}", file=sys.stderr)
        return 1
    if args.expect_broken:
        result["expect_broken"] = "rejected" if result["violations"] else "accepted"
        print(json.dumps(result, sort_keys=True))
        return 0 if result["violations"] else 1
    print(json.dumps(result, sort_keys=True))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())

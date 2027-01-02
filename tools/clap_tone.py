#!/usr/bin/env python3
"""Write and measure the deterministic stereo tone used by CLAP host probes.

PCM only, stdlib only. Host probes need a measurement of the rendered WAV, not
just an exit code, because at least REAPER can exit 0 after rendering a track
whose missing plugin stayed dry.
"""
import argparse
import json
import math
import struct
import sys
import wave
from pathlib import Path


def write_tone(path, frequency=997.0, seconds=1.0, amplitude=0.25, rate=48000):
    """Write a stereo 16-bit PCM sine. Both channels carry the same tone."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    frames = round(seconds * rate)
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(2)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        rows = bytearray()
        for i in range(frames):
            sample = round(amplitude * math.sin(2.0 * math.pi * frequency * i / rate) * 32767.0)
            rows += struct.pack("<hh", sample, sample)
        wav.writeframes(bytes(rows))


def _pcm_samples(raw, width):
    """Yield signed normalized PCM samples from little-endian integer PCM."""
    if width == 1:
        for b in raw:
            yield (b - 128) / 128.0
    elif width == 2:
        for i in range(0, len(raw), 2):
            yield int.from_bytes(raw[i:i + 2], "little", signed=True) / 32768.0
    elif width == 3:
        for i in range(0, len(raw), 3):
            b = raw[i:i + 3]
            v = int.from_bytes(b + (b"\xff" if b[2] & 0x80 else b"\x00"), "little", signed=True)
            yield v / 8388608.0
    elif width == 4:
        for i in range(0, len(raw), 4):
            yield int.from_bytes(raw[i:i + 4], "little", signed=True) / 2147483648.0
    else:
        raise ValueError(f"unsupported PCM sample width: {width}")


def _frequency(samples, rate):
    """Estimate a single sine's frequency from interpolated positive zero crossings."""
    crossings = []
    for i in range(1, len(samples)):
        a, b = samples[i - 1], samples[i]
        if a <= 0.0 < b:
            frac = -a / (b - a) if b != a else 0.0
            crossings.append((i - 1 + frac) / rate)
    if len(crossings) < 2:
        return None
    return (len(crossings) - 1) / (crossings[-1] - crossings[0])


def analyze_wav(path):
    """Return format, peak/RMS and estimated tone frequency for an integer PCM WAV."""
    with wave.open(str(path), "rb") as wav:
        channels = wav.getnchannels()
        width = wav.getsampwidth()
        rate = wav.getframerate()
        frames = wav.getnframes()
        raw = wav.readframes(frames)
    samples = list(_pcm_samples(raw, width))
    if not samples:
        raise ValueError(f"{path} has no samples")
    peak = max(abs(x) for x in samples)
    rms = math.sqrt(sum(x * x for x in samples) / len(samples))
    first_channel = samples[::channels]
    frequency = _frequency(first_channel, rate)
    return {
        "path": str(path),
        "channels": channels,
        "sample_width": width,
        "rate": rate,
        "frames": frames,
        "seconds": frames / rate,
        "peak": peak,
        "peak_db": 20.0 * math.log10(peak) if peak else float("-inf"),
        "rms": rms,
        "rms_db": 20.0 * math.log10(rms) if rms else float("-inf"),
        "frequency": frequency,
    }


def compare(reference, rendered):
    """Measure rendered-minus-reference RMS in dB; negative means attenuation."""
    ref = analyze_wav(reference)
    out = analyze_wav(rendered)
    return {
        "reference": ref,
        "rendered": out,
        "rms_delta_db": out["rms_db"] - ref["rms_db"],
        "peak_delta_db": out["peak_db"] - ref["peak_db"],
    }


def _read_pcm(path):
    with wave.open(str(path), "rb") as wav:
        channels = wav.getnchannels()
        width = wav.getsampwidth()
        rate = wav.getframerate()
        frames = wav.getnframes()
        raw = wav.readframes(frames)
    return channels, width, rate, frames, list(_pcm_samples(raw, width))


def sample_match(reference, rendered, max_abs_diff):
    """Compare two PCM renders sample by sample against a stated tolerance."""
    ref_channels, ref_width, ref_rate, ref_frames, ref_samples = _read_pcm(reference)
    out_channels, out_width, out_rate, out_frames, out_samples = _read_pcm(rendered)
    result = {
        "reference": str(reference),
        "rendered": str(rendered),
        "tolerance_max_abs_diff": max_abs_diff,
        "format_match": (
            ref_channels == out_channels
            and ref_width == out_width
            and ref_rate == out_rate
            and ref_frames == out_frames
        ),
    }
    if not result["format_match"]:
        result.update({
            "passed": False,
            "reason": "PCM format or frame count differs",
            "reference_format": [ref_channels, ref_width, ref_rate, ref_frames],
            "rendered_format": [out_channels, out_width, out_rate, out_frames],
        })
        return result
    if ref_frames <= 0:
        result.update({"passed": False, "reason": "render has no frames"})
        return result
    diffs = [abs(a - b) for a, b in zip(ref_samples, out_samples)]
    max_diff = max(diffs, default=0.0)
    rms_diff = math.sqrt(sum(d * d for d in diffs) / len(diffs)) if diffs else 0.0
    result.update({
        "max_abs_diff": max_diff,
        "rms_diff": rms_diff,
        "rms_diff_dbfs": 20.0 * math.log10(rms_diff) if rms_diff else float("-inf"),
        "passed": max_diff <= max_abs_diff,
    })
    return result


def attenuated_tone_passes(reference, rendered, min_attenuation_db=6.0, tolerance_hz=5.0):
    """True only when the same measured tone survives, attenuated as expected.

    A dry render fails on the delta; a silent or noise-only render fails because
    no tone near the reference frequency is present. This keeps a muted plugin
    from passing through -inf dB as "infinite attenuation".
    """
    ref_frequency = reference.get("frequency")
    out_frequency = rendered.get("frequency")
    return bool(
        rendered["rms"] > 0.0
        and ref_frequency is not None
        and out_frequency is not None
        and abs(out_frequency - ref_frequency) <= tolerance_hz
        and rendered["rms_db"] - reference["rms_db"] <= -min_attenuation_db
    )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    write = sub.add_parser("write")
    write.add_argument("wav")
    write.add_argument("--frequency", type=float, default=997.0)
    write.add_argument("--seconds", type=float, default=1.0)
    write.add_argument("--amplitude", type=float, default=0.25)
    write.add_argument("--rate", type=int, default=48000)
    analyze = sub.add_parser("analyze")
    analyze.add_argument("wav")
    comp = sub.add_parser("compare")
    comp.add_argument("reference")
    comp.add_argument("rendered")
    match = sub.add_parser("check-match")
    match.add_argument("reference")
    match.add_argument("rendered")
    match.add_argument("--max-abs-diff", type=float, default=1e-6)
    check = sub.add_parser("check-attenuation")
    check.add_argument("reference")
    check.add_argument("rendered")
    check.add_argument("--min-db", type=float, default=6.0)
    check.add_argument("--tolerance-hz", type=float, default=5.0)
    args = parser.parse_args(argv)

    if args.cmd == "write":
        write_tone(args.wav, args.frequency, args.seconds, args.amplitude, args.rate)
        print(json.dumps(analyze_wav(args.wav), sort_keys=True))
    elif args.cmd == "analyze":
        print(json.dumps(analyze_wav(args.wav), sort_keys=True))
    elif args.cmd == "compare":
        print(json.dumps(compare(args.reference, args.rendered), sort_keys=True))
    elif args.cmd == "check-match":
        result = sample_match(args.reference, args.rendered, args.max_abs_diff)
        print(json.dumps(result, sort_keys=True))
        return 0 if result["passed"] else 1
    else:
        result = compare(args.reference, args.rendered)
        result["passed"] = attenuated_tone_passes(
            result["reference"], result["rendered"], args.min_db, args.tolerance_hz
        )
        print(json.dumps(result, sort_keys=True))
        return 0 if result["passed"] else 1
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, wave.Error, ValueError) as exc:
        print(f"clap_tone: {exc}", file=sys.stderr)
        sys.exit(1)

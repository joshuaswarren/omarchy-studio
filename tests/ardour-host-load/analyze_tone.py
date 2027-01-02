#!/usr/bin/env python3
"""analyze_tone.py — tone evidence for tests/test_clap_ardour_host_load.sh.

Reads the wet and dry exports that headless Ardour rendered through the loaded
drive plugin (tests/ardour-host-load/render.lua) and decides, with fixed
thresholds, that the 997 Hz tone actually went through the drive DSP:

  * the dry leg is a clean 997 Hz sine at SinGen's -18 dB gain,
  * the wet leg differs decisively (RMS delta, peak, harmonics),
  * the odd-harmonic signature of the cubic waveshaper is present while the
    fundamental stays put.

Prints KEY=VALUE measurement lines plus one TONE <name> line per gate and a
final TONE_VERDICT pass|fail. Exit 0 only on pass. Stdlib only (no numpy) so
it runs in every environment.
"""

import math
import struct
import sys

# Gates, fixed so the expectations cannot drift toward whatever a run produced.
# Measured on Ardour 7.3/Debian 2026-12-31: dry -21.0 dBFS RMS, wet -5.5 dBFS,
# wet-dry RMS +15.6 dB, third harmonic +117 dB over dry (see the session receipt).
DRY_RMS_DB = (-27.0, -15.0)  # SinGen default gain is -18 dBFS -> ~-21 dBFS RMS
DRY_PEAK_MAX_DB = -12.0
WET_PEAK_MAX_DB = -0.5       # shaped but never clipping over
DELTA_RMS_MIN_DB = 3.0       # wet must differ audibly, not be silence/dry
ZC_HZ = (897.0, 1097.0)      # zero crossings/s ~ 2 * 997 Hz, +-10%
H3_RISE_MIN_DB = 20.0        # cubic shaper: 3rd harmonic rises far over dry
H3_H2_4_MARGIN_DB = 10.0     # and odd symmetry keeps H2/H4 far below H3
F0 = 997.0


def read_wav(path):
    """Returns (rate, channels, samples-in-the-first-channel as floats)."""
    with open(path, "rb") as f:
        data = f.read()
    if data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        raise ValueError(f"{path}: not a RIFF/WAVE file")
    i, fmt, raw = 12, None, None
    while i + 8 <= len(data):
        cid = data[i:i + 4]
        size = struct.unpack("<I", data[i + 4:i + 8])[0]
        body = data[i + 8:i + 8 + size]
        if cid == b"fmt ":
            fmt = body
        elif cid == b"data":
            raw = body
        i += 8 + size + (size & 1)
    if fmt is None or raw is None:
        raise ValueError(f"{path}: missing fmt/data chunk")
    tag, ch, rate, _, _, bits = struct.unpack("<HHIIHH", fmt[:16])
    if tag == 1 and bits == 16:
        n = len(raw) // 2 // ch
        s = struct.unpack("<%dh" % (n * ch), raw)
        x = [s[ch * k] / 32768.0 for k in range(n)]
    elif tag == 3 and bits == 32:
        n = len(raw) // 4 // ch
        s = struct.unpack("<%df" % (n * ch), raw)
        x = [s[ch * k] for k in range(n)]
    else:
        raise ValueError(f"{path}: unsupported format tag={tag} bits={bits}")
    return rate, ch, x


def goertzel(x, rate, freq):
    """One DFT bin magnitude over the whole buffer (exact, no windowing)."""
    w = 2.0 * math.pi * freq / rate
    coeff = 2.0 * math.cos(w)
    s1 = s2 = 0.0
    for v in x:
        s0 = v + coeff * s1 - s2
        s1, s2 = s0, s1
    return 2.0 * math.sqrt(max(s1 * s1 + s2 * s2 - coeff * s1 * s2, 0.0)) / len(x)


def db(a):
    return 20.0 * math.log10(max(a, 1e-9))


def main():
    if len(sys.argv) != 3:
        print(f"usage: {sys.argv[0]} <wet.wav> <dry.wav>", file=sys.stderr)
        return 2
    wrate, _, wet = read_wav(sys.argv[1])
    drate, _, dry = read_wav(sys.argv[2])
    if wrate != drate:
        print(f"TONE samplerate want=same got={wrate}/{drate}")
        print("TONE_VERDICT fail")
        return 1

    rms = lambda x: math.sqrt(sum(v * v for v in x) / len(x))
    wrms, drms = rms(wet), rms(dry)
    wpeak, dpeak = max(abs(v) for v in wet), max(abs(v) for v in dry)
    wzc = sum(1 for i in range(1, len(wet)) if (wet[i - 1] < 0) != (wet[i] < 0)) * wrate / len(wet)
    dzc = sum(1 for i in range(1, len(dry)) if (dry[i - 1] < 0) != (dry[i] < 0)) * drate / len(dry)

    h = {f: (goertzel(wet, wrate, f), goertzel(dry, wrate, f))
         for f in (F0, 2 * F0, 3 * F0, 4 * F0)}

    print(f"MEAS rate={wrate} frames={len(wet)}")
    print(f"MEAS dry_rms_db={db(drms):.2f} dry_peak_db={db(dpeak):.2f} dry_zc_hz={dzc / 2:.0f}")
    print(f"MEAS wet_rms_db={db(wrms):.2f} wet_peak_db={db(wpeak):.2f} wet_zc_hz={wzc / 2:.0f}")
    print(f"MEAS delta_rms_db={db(wrms) - db(drms):.2f}")
    for f in sorted(h):
        print(f"MEAS h{f:.0f}_wet_db={db(h[f][0]):.1f} h{f:.0f}_dry_db={db(h[f][1]):.1f}")

    gates = [
        ("dry_rms", DRY_RMS_DB[0] <= db(drms) <= DRY_RMS_DB[1], f"want {DRY_RMS_DB} got {db(drms):.1f}"),
        ("dry_peak", db(dpeak) <= DRY_PEAK_MAX_DB, f"want <= {DRY_PEAK_MAX_DB} got {db(dpeak):.1f}"),
        ("dry_tone", ZC_HZ[0] <= dzc / 2 <= ZC_HZ[1], f"want ~{F0:.0f} Hz got {dzc / 2:.0f} Hz"),
        ("wet_changes", db(wrms) - db(drms) >= DELTA_RMS_MIN_DB,
         f"want >= {DELTA_RMS_MIN_DB} got {db(wrms) - db(drms):.2f}"),
        ("wet_not_clipping", db(wpeak) <= WET_PEAK_MAX_DB, f"want <= {WET_PEAK_MAX_DB} got {db(wpeak):.1f}"),
        ("wet_tone", abs(wzc - dzc) <= 0.1 * dzc, f"want zc within 10% of {dzc / 2:.0f} got {wzc / 2:.0f}"),
        ("h3_rise", db(h[3 * F0][0]) - db(h[3 * F0][1]) >= H3_RISE_MIN_DB,
         f"want >= {H3_RISE_MIN_DB} got {db(h[3 * F0][0]) - db(h[3 * F0][1]):.1f}"),
        ("h3_dominant", db(h[3 * F0][0]) >= db(h[2 * F0][0]) + H3_H2_4_MARGIN_DB
         and db(h[3 * F0][0]) >= db(h[4 * F0][0]) + H3_H2_4_MARGIN_DB,
         f"h3={db(h[3 * F0][0]):.1f} h2={db(h[2 * F0][0]):.1f} h4={db(h[4 * F0][0]):.1f}"),
    ]
    rc = 0
    for name, ok, detail in gates:
        print(f"TONE {name} {'pass' if ok else 'FAIL'} ({detail})")
        rc |= 0 if ok else 1
    print("TONE_VERDICT " + ("pass" if rc == 0 else "fail"))
    return rc


if __name__ == "__main__":
    sys.exit(main())

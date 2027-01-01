#!/usr/bin/env python3
"""analyze_recall.py — phase-invariant audio evidence for the saved-session recall leg.

The reopen pass renders pre-save.wav in one headless Ardour process and
post-save.wav in a second one. Both go through the stock Lua SinGen (997 Hz),
whose phase is not reset at an export start, so the two files cannot be
compared sample by sample. The tone's harmonic signature is phase-invariant:
the drive effect's cubic shaper sets the ratio of the third harmonic to the
fundamental (h3 - h1), and that ratio is what the recalled `drive` value
controls.

Gates:
  * post-save.wav is the same tone as pre-save.wav: fundamental level, RMS and
    h3 - h1 ratio agree inside the stated tolerances (a recall that dropped the
    parameters would not agree: on the drive-effect fixture the defaults sit
    ~15 dB away in h3 - h1);
  * when defaults.wav (a second render after the reopen process puts the
    parameters back to their declared init values) is given, post-save.wav
    must be distinguishable from it — the agreement above is not vacuous.

usage: analyze_recall.py <pre-save.wav> <post-save.wav> [defaults.wav]
Prints MEAS lines and a final RECALL_AUDIO_VERDICT pass|fail. Exit 0 on pass.
Stdlib only, reusing the host-load tone analyzer's WAV reader and DFT bin.
"""
import math
import sys

from analyze_tone import db, goertzel, read_wav

F0 = 997.0
# Agreement between the two processes' renders of the same parameter state.
H1_TOL_DB = 0.5
RMS_TOL_DB = 0.5
H3_RATIO_TOL_DB = 1.0
# Minimum h3 - h1 separation from the defaults render for the check to mean
# something. Measured on Ardour 7.3/Debian: recalled -45.6 dB, defaults -30.9 dB.
DEFAULTS_SEPARATION_MIN_DB = 3.0
ZC_HZ = (897.0, 1097.0)


def measure(path):
    rate, _ch, x = read_wav(path)
    zero_crossings = sum(1 for i in range(1, len(x)) if (x[i - 1] < 0) != (x[i] < 0))
    return {
        "path": path,
        "rate": rate,
        "frames": len(x),
        "rms_db": db(math.sqrt(sum(v * v for v in x) / max(len(x), 1))),
        "h1_db": db(goertzel(x, rate, F0)),
        "h3_db": db(goertzel(x, rate, 3 * F0)),
        "zc_hz": zero_crossings / 2.0 / (len(x) / rate),
    }


def main(argv):
    if len(argv) < 3 or len(argv) > 4:
        print("usage: analyze_recall.py <pre-save.wav> <post-save.wav> [defaults.wav]",
              file=sys.stderr)
        return 2
    pre = measure(argv[1])
    post = measure(argv[2])
    defaults = measure(argv[3]) if len(argv) == 4 else None

    pre_h3 = pre["h3_db"] - pre["h1_db"]
    post_h3 = post["h3_db"] - post["h1_db"]
    gates = [
        ("rate", pre["rate"] == post["rate"], f"{pre['rate']} vs {post['rate']}"),
        ("frames", pre["frames"] == post["frames"], f"{pre['frames']} vs {post['frames']}"),
        ("pre_tone", ZC_HZ[0] <= pre["zc_hz"] <= ZC_HZ[1], f"pre {pre['zc_hz']:.0f} Hz"),
        ("tone", ZC_HZ[0] <= post["zc_hz"] <= ZC_HZ[1], f"post {post['zc_hz']:.0f} Hz"),
        ("h1_agrees", abs(pre["h1_db"] - post["h1_db"]) <= H1_TOL_DB,
         f"pre {pre['h1_db']:.2f} post {post['h1_db']:.2f} tol {H1_TOL_DB}"),
        ("rms_agrees", abs(pre["rms_db"] - post["rms_db"]) <= RMS_TOL_DB,
         f"pre {pre['rms_db']:.2f} post {post['rms_db']:.2f} tol {RMS_TOL_DB}"),
        ("h3_ratio_agrees", abs(pre_h3 - post_h3) <= H3_RATIO_TOL_DB,
         f"pre {pre_h3:.2f} post {post_h3:.2f} tol {H3_RATIO_TOL_DB}"),
    ]
    if defaults is not None:
        def_h3 = defaults["h3_db"] - defaults["h1_db"]
        gates.append((
            "distinct_from_defaults",
            abs(post_h3 - def_h3) >= DEFAULTS_SEPARATION_MIN_DB,
            f"post {post_h3:.2f} defaults {def_h3:.2f} min {DEFAULTS_SEPARATION_MIN_DB}"))

    for label, m in (("pre", pre), ("post", post), ("defaults", defaults)):
        if m is None:
            continue
        print(f"MEAS {label}_rms_db={m['rms_db']:.2f} {label}_h1_db={m['h1_db']:.2f} "
              f"{label}_h3_db={m['h3_db']:.2f} {label}_h3_ratio_db={m['h3_db'] - m['h1_db']:.2f} "
              f"{label}_zc_hz={m['zc_hz']:.0f}")
    rc = 0
    for name, ok, detail in gates:
        print(f"RECALL_AUDIO {name} {'pass' if ok else 'FAIL'} ({detail})")
        rc |= 0 if ok else 1
    print("RECALL_AUDIO_VERDICT " + ("pass" if rc == 0 else "fail"))
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv))

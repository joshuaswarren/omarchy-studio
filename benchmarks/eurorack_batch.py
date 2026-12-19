#!/usr/bin/env python3
"""Sample-patch batch conformance over eurorack-omarchy's `eurorack-conformance`.

Records every sample patch twice (same binary, same flags), verifies the first
record byte-exact with `verify --strict`, then judges the manifests:

  * every patch rendered (no `ok: false`), and none was silently skipped
  * zero non-finite and zero subnormal Float32 samples
  * the two records agree SHA-256 for SHA-256, rack for rack (determinism)
  * the manifest was recorded at the block/rate asked for, and its deadline is
    that block's period (128 frames @ 48 kHz = 2666.67 us, the Live quantum)

Timing is reported, not gated, unless --max-over-deadline-pct is given: per-block
p99 on a loaded host measures the scheduler, not the DSP. Gate it only on a quiet,
pinned host (see receipts/).

SHA-256 baselines differ per CPU architecture and compiler, so the batch compares
two records made on one machine; it never compares against a committed hash.

    benchmarks/eurorack_batch.py --bin eurorack-conformance --samples <dir> \
        [--plugin libeurorack_orchestra.so] [--out DIR]
"""
import argparse
import json
import os
import shutil
import statistics
import subprocess
import sys
from pathlib import Path

DEADLINE_TOL_US = 0.5  # the manifest rounds the period to 2 decimals


def _load(path):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError) as e:
        return {"_error": str(e)}


def _run(cmd, log):
    r = subprocess.run(cmd, capture_output=True, text=True, check=False)
    Path(log).write_text(r.stdout + r.stderr)
    return r.returncode, (r.stdout + r.stderr).strip().splitlines()[-5:]


def _judge_manifests(a, b, block, rate, expect, problems):
    if "_error" in a or "_error" in b:
        return None
    for tag, m in (("record a", a), ("record b", b)):
        if m.get("blockSize") != block or m.get("sampleRate") != rate:
            problems.append(f"{tag}: manifest is block {m.get('blockSize')} @ {m.get('sampleRate')} Hz, "
                            f"not the requested block {block} @ {rate} Hz")
        if len(m["racks"]) != expect:
            problems.append(f"{tag}: {len(m['racks'])} racks for {expect} sample patches (a patch was skipped)")
    ra = {r["id"]: r for r in a["racks"]}
    rb = {r["id"]: r for r in b["racks"]}
    if set(ra) != set(rb):
        problems.append(f"racks differ between records: only in a: {sorted(set(ra) - set(rb))}; "
                        f"only in b: {sorted(set(rb) - set(ra))}")
    return ra, rb


def _judge_racks(ra, rb, block, rate, problems):
    period = 1e6 * block / rate
    exact = 0
    bad_deadline = []
    for rid, r in sorted(ra.items()):
        if not r.get("ok"):
            problems.append(f"{rid}: did not render: {r.get('error', 'no error given')}")
            continue
        if r.get("nonFiniteSamples"):
            problems.append(f"{rid}: {r['nonFiniteSamples']} non-finite samples")
        if r.get("subnormalSamples"):
            problems.append(f"{rid}: {r['subnormalSamples']} subnormal samples")
        if abs(r["timing"]["deadlineUs"] - period) > DEADLINE_TOL_US:
            bad_deadline.append(rid)
        other = rb.get(rid)
        if other is None or not other.get("ok"):
            continue
        if other["float32Sha256"] == r["float32Sha256"]:
            exact += 1
        else:
            problems.append(f"{rid}: not deterministic (record a {r['float32Sha256'][:12]} "
                            f"!= record b {other['float32Sha256'][:12]})")
    if bad_deadline:
        problems.append(f"deadline does not match block {block} at {rate} Hz ({period:.2f} us) "
                        f"in {len(bad_deadline)} racks, first {bad_deadline[0]}")
    return exact, period


def _timing(ra, rb):
    ok_a = [r for r in ra.values() if r.get("ok")]
    legs = [r["timing"] for rr in (ra, rb) for r in rr.values() if r.get("ok")]
    over = sum(t["overDeadlineBlocks"] for t in legs)
    blocks = sum(t["blocksMeasured"] for t in legs)
    p99s = [t["p99Us"] for t in legs]
    slow = 0
    for r in ok_a:
        o = rb.get(r["id"])
        worst = max(r["timing"]["p99Us"], o["timing"]["p99Us"] if o and o.get("ok") else 0)
        slow += worst > r["timing"]["deadlineUs"]
    return {"over_deadline_pct": 100.0 * over / blocks if blocks else 0.0,
            "racks_p99_over_deadline": slow,
            "worst_p99_us": max(p99s, default=0.0),
            "median_p99_us": statistics.median(p99s) if p99s else 0.0}


def run_batch(binary, samples, plugins=(), block=128, rate=48000, duration=8, outdir=".", expect=None,
              max_over_deadline_pct=None):
    """Run record x2 + verify --strict; return (problems, summary)."""
    if shutil.which(binary) is None and not Path(binary).is_file():
        raise FileNotFoundError(f"eurorack-conformance not found: {binary}")
    out = Path(outdir)
    out.mkdir(parents=True, exist_ok=True)
    if expect is None:
        expect = len([p for p in Path(samples).iterdir() if p.suffix in (".json", ".js")])
    plug = [x for p in plugins for x in ("--plugin", p)]
    problems = []
    for leg in ("a", "b"):
        cmd = [binary, "record", "--dir", str(samples), *plug, "--duration", str(duration),
               "--rate", str(rate), "--block", str(block), "--out", str(out / f"baseline-{leg}.json")]
        rc, tail = _run(cmd, out / f"record-{leg}.txt")
        if rc != 0:
            problems.append(f"record {leg}: exit {rc}: {' | '.join(tail)}")
    rc, tail = _run([binary, "verify", str(out / "baseline-a.json"), "--strict", *plug], out / "verify-a.txt")
    if rc != 0:
        problems.append(f"verify --strict: exit {rc}: {' | '.join(tail)}")
    a, b = _load(out / "baseline-a.json"), _load(out / "baseline-b.json")
    for tag, m in (("a", a), ("b", b)):
        if "_error" in m:
            problems.append(f"record {tag}: no readable manifest ({m['_error']})")
    judged = _judge_manifests(a, b, block, rate, expect, problems)
    summary: dict = {"block": block, "rate": rate, "racks": 0, "byte_exact_between_records": 0}
    if judged:
        ra, rb = judged
        exact, period = _judge_racks(ra, rb, block, rate, problems)
        summary.update(racks=len(ra), byte_exact_between_records=exact, deadline_us=next(
            (r["timing"]["deadlineUs"] for r in ra.values() if r.get("ok")), period), **_timing(ra, rb))
        budget = max_over_deadline_pct
        if budget is not None and summary["over_deadline_pct"] > budget:
            problems.append(f"{summary['over_deadline_pct']:.3f}% of blocks over the deadline "
                            f"(budget {budget}%)")
    return problems, summary


def main(argv=None):
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    ap.add_argument("--bin", default=os.environ.get("EURORACK_CONFORMANCE", "eurorack-conformance"))
    ap.add_argument("--samples", required=True)
    ap.add_argument("--plugin", action="append", default=[])
    ap.add_argument("--block", type=int, default=128)
    ap.add_argument("--rate", type=int, default=48000)
    ap.add_argument("--duration", type=int, default=8)
    ap.add_argument("--out", default="eurorack-batch-out")
    ap.add_argument("--expect", type=int)
    ap.add_argument("--max-over-deadline-pct", type=float)
    args = ap.parse_args(argv)
    try:
        problems, s = run_batch(args.bin, args.samples, args.plugin, args.block, args.rate, args.duration,
                                args.out, args.expect, args.max_over_deadline_pct)
    except FileNotFoundError as e:
        print(e, file=sys.stderr)
        return 2
    for p in problems:
        print(f"FAIL: {p}")
    if "deadline_us" in s:
        print(f"timing (report only unless a budget is set): deadline {s['deadline_us']} us, "
              f"{s['over_deadline_pct']:.3f}% of blocks over, {s['racks_p99_over_deadline']} racks with p99 "
              f"over, median p99 {s['median_p99_us']:.0f} us, worst p99 {s['worst_p99_us']:.0f} us")
    if problems:
        print(f"FAIL: {len(problems)} problem(s) across {s['racks']} racks")
        return 1
    print(f"PASS: {s['racks']} racks byte-exact between two records and under verify --strict "
          f"(block {s['block']} @ {s['rate']} Hz)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""G20 summarizer: harness result lines + per-node QUANT/ERR from the normalized sampler.

usage: g20-summarize.py <logs-dir> <tag> [<tag> ...]
Reads <tag>-results.txt and <tag>-pwtop-samples.txt (lines N|STATE|ID|QUANT|RATE|ERR|NAME).
"""
import re
import sys
from collections import OrderedDict


def results(path):
    out = []
    with open(path) as f:
        for line in f:
            m = re.match(
                r"(?P<tag>\S+) buf=(?P<buf>\d+) run=(?P<run>\S+) secs=(?P<secs>\d+) bufsize=(?P<bs>\d+) \| (?P<status>\S+) \| "
                r"(?P<frames>[\d.]+) frames\s+(?P<ms>[\d.]+) ms total roundtrip latency \| extra loopback latency: (?P<extra>-?\d+) \| "
                r"n=(?P<n>\d+) distinct=\[(?P<distinct>[^\]]*)\] \| xruns=(?P<xruns>\d+) pw_err_end-start=(?P<err>\S+)",
                line,
            )
            if m:
                out.append(m.groupdict())
            else:
                out.append({"raw": line.rstrip()})
    return out


def samples(path):
    nodes = OrderedDict()  # id -> dict(name, quants, rates, errs[], states)
    loads = []
    fqs = set()
    with open(path) as f:
        for line in f:
            line = line.rstrip("\n")
            if line.startswith("###"):
                m = re.search(r"load=(\S+ \S+ \S+) force-quantum=(\S*)", line)
                if m:
                    loads.append(m.group(1).split()[0])
                    fqs.add(m.group(2))
                continue
            if not line.startswith("N|"):
                continue
            parts = line.split("|")
            if len(parts) < 7:
                continue
            _, state, nid, quant, rate, err, name = parts[:7]
            n = nodes.setdefault(nid, {"name": name, "quant": set(), "rate": set(), "errs": [], "states": set()})
            n["name"] = name
            if quant not in ("---", ""):
                n["quant"].add(quant)
            if rate not in ("---", ""):
                n["rate"].add(rate)
            if err.isdigit():
                n["errs"].append(int(err))
            n["states"].add(state)
    return nodes, loads, fqs


def main():
    d = sys.argv[1]
    for tag in sys.argv[2:]:
        print(f"=== {tag} ===")
        try:
            for r in results(f"{d}/{tag}-results.txt"):
                if "raw" in r:
                    print("  RAW", r["raw"])
                    continue
                print(
                    f"  buf={r['buf']} run={r['run']:<3} secs={r['secs']:<2} status={r['status']} "
                    f"latency={r['frames']} frames ({r['ms']} ms) extra={r['extra']} xruns={r['xruns']} "
                    f"pw_err(end-start)={r['err']} distinct=[{r['distinct']}]"
                )
        except FileNotFoundError:
            print("  (no results file)")
        try:
            nodes, loads, fqs = samples(f"{d}/{tag}-pwtop-samples.txt")
        except FileNotFoundError:
            print("  (no sample file)")
            continue
        if loads:
            print(f"  samples={len(loads)} loadavg first/min/max/last={loads[0]}/{min(loads)}/{max(loads)}/{loads[-1]} force-quantum={sorted(fqs)}")
        for nid, n in nodes.items():
            if not n["errs"]:
                continue
            e = n["errs"]
            delta = e[-1] - e[0]
            if delta == 0 and not (n["quant"] - {"0"}):
                continue
            print(
                f"  node {nid:>4} quant={sorted(n['quant'])} rate={sorted(n['rate'])} "
                f"ERR first={e[0]} max={max(e)} last={e[-1]} delta={delta} states={sorted(n['states'])} {n['name']}"
            )


if __name__ == "__main__":
    main()

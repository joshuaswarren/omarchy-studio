#!/usr/bin/env python3
"""Score one run.sh configuration directory; prints the JSON row, exit 1 unless PASS.

Two separate questions, two separate fields:
  clap_load     did this DAW load the .clap and pass audio through it? Median 100 ms
                window, wet minus dry, against the plugin's own response. The mapping
                check is tied to the DAW: run.sh records the process tree it started
                and a mapping from outside that tree does not count.
  dropout_free  was the audio also free of gaps? Every window clean and no xruns in
                the probe. That measures the machine as much as the DAW, so it is
                reported beside the verdict and does not decide it.
"""
import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

TOLERANCE_DB = 1.0

# maps.txt starts with run.sh's declaration of the DAW process tree it started, then
# one "# <stamp> pid=N comm=NAME" row per tree process that had g20host.clap mapped.
TREE_ROW = re.compile(r"^# \S+ host=(\S+) daw_pid=(\d+) tree=([\d,]+)$", re.MULTILINE)
MAPPED_ROW = re.compile(r"^# \S+ pid=(\d+) comm=(\S+)", re.MULTILINE)
# run.sh writes host= on that line unconditionally, so a line like this that TREE_ROW cannot
# read is a broken declaration, never the older format; it must not be scored as that
TREE_DECLARED = re.compile(r"^# \S+ host=", re.MULTILINE)


def daw_tree(maps):
    """The (host, {pids}) run.sh recorded, or None for the 2026-12-31 runs made before
    run.sh started recording it: their maps.txt has no tree line and is scored as
    mapped-by-any-process, the older whole-/proc format. A tree line that is present but
    unreadable also gives None here; score() tells that apart with TREE_DECLARED and
    refuses it instead of falling back on the older format."""
    m = TREE_ROW.search(maps)
    if not m:
        return None
    return m.group(1), {int(m.group(2)), *(int(p) for p in m.group(3).split(","))}


def mapped_by(maps):
    """pid -> comm for every process the run recorded with g20host.clap mapped."""
    out = {}
    for line in maps.splitlines():
        m = MAPPED_ROW.match(line)
        if m:
            out[int(m.group(1))] = m.group(2)
    return out


def score(dry, wet, maps, expect_db, rate, quantum):
    """Every reason this run is not a verified CLAP load; empty means PASS."""
    why = []
    tree = daw_tree(maps)
    if tree is None and TREE_DECLARED.search(maps):
        why.append("maps.txt declares a DAW process tree that cannot be read")
    inside = mapped_by(maps) if tree is None else {p: c for p, c in mapped_by(maps).items() if p in tree[1]}
    if ".clap/g20host.clap" not in maps:
        why.append("g20host.clap was not mapped by any process")
    elif tree is not None and not inside:
        why.append(f"g20host.clap was mapped, but only outside the {tree[0]} process tree")
    for name, tone in (("dry", dry), ("wet", wet)):
        if (tone["rate"], tone["quantum"]) != (rate, quantum):
            why.append(f"the {name} pass ran at {tone['rate']}/{tone['quantum']}, not {rate}/{quantum}")
        if tone["tone_rms_db"] < -90:
            why.append(f"the {name} pass returned no tone")
        if tone["dirty_windows"] * 2 > tone["windows"]:
            why.append(f"most of the {name} pass was dirty, so its median means nothing")
    delta = wet["tone_rms_db"] - dry["tone_rms_db"]
    if abs(delta - expect_db) > TOLERANCE_DB:
        why.append(f"wet - dry is {delta:.2f} dB, the plugin alone does {expect_db:.2f} dB")
    return why


def dropout_free(*tones):
    return not any(t["dirty_windows"] or t["probe_xruns"] for t in tones)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--host", required=True)
    ap.add_argument("--version", default="")
    ap.add_argument("--dir", type=Path, required=True)
    ap.add_argument("--started", required=True)
    ap.add_argument("--rate", type=int, required=True)
    ap.add_argument("--quantum", type=int, required=True)
    ap.add_argument("--expect-db", type=float, required=True)
    ap.add_argument("--clap", type=Path, required=True)
    a = ap.parse_args(argv)
    dry, wet = (json.loads((a.dir / f"{n}.json").read_text()) for n in ("dry", "wet"))
    maps = (a.dir / "maps.txt").read_text()
    why = score(dry, wet, maps, a.expect_db, a.rate, a.quantum)
    if not a.version:  # REAPER and Bitwig report theirs on the first log line: time, name, version
        a.version = ((a.dir / "host.log").read_text().split("\n")[0].split("\t") + ["", "", ""])[2]
    rtl_files = sorted((a.dir / "rtl").glob(f"*-{a.host}-rtl.json"))
    rtl = json.loads(rtl_files[-1].read_text()) if rtl_files else {}
    print(json.dumps({
        "host": a.host,
        "version": a.version,
        "started": a.started,
        "rate": wet["rate"],
        "quantum": wet["quantum"],
        "clap_sha256": hashlib.sha256(a.clap.read_bytes()).hexdigest(),
        # every mapping row; not the tree declaration, which also starts with "# "
        "clap_mapped_by": [line[2:] for line in maps.splitlines()
                           if line.startswith("# ") and "daw_pid=" not in line],
        "dry_db": dry["tone_rms_db"],
        "wet_db": wet["tone_rms_db"],
        "wet_minus_dry_db": round(wet["tone_rms_db"] - dry["tone_rms_db"], 2),
        "plugin_alone_db": a.expect_db,
        "wet_started": wet["started"],
        "wet_seconds": wet["seconds"],
        "dirty_windows_dry": f"{dry['dirty_windows']}/{dry['windows']}",
        "dirty_windows_wet": f"{wet['dirty_windows']}/{wet['windows']}",
        "probe_xruns": dry["probe_xruns"] + wet["probe_xruns"],
        "dropout_free": dropout_free(dry, wet),
        "rtl_started": rtl.get("started"),
        "rtl_status": rtl.get("status"),
        "rtl_frames": rtl.get("rtl_frames"),
        "rtl_ms": rtl.get("rtl_ms"),
        "rtl_passes_ms": [r.get("ms") for r in rtl.get("runs", [])],
        "rtl_xruns": rtl.get("xruns"),
        "clap_load": "FAIL" if why else "PASS",
        "why": why,
    }, indent=1))
    return 1 if why else 0


if __name__ == "__main__":
    sys.exit(main())

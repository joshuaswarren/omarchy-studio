#!/usr/bin/env python3
"""Round-trip latency (RTL) of each DAW's input-monitoring path on PipeWire-JACK.

Measures with jack_iodelay through the DAW, the way benchmarks/rtl/loopback.sh
measures the bare engine, and writes one JSON receipt per DAW. Loop per DAW
(physical cable: interface output 1 -> input 1):

  jack_delay:out -> DAW input 1 -> [a DAW track monitoring that input, dry, unity
  gain, routed to output 1] -> DAW output 1 -> playback -> cable -> capture -> jack_delay:in

The DAW must already be running with that monitoring session open: this tool
never launches or edits a DAW. It rewires JACK, measures, puts back the links it
removed from the DAW's input and takes down the DAW-output link it added; the
jack_delay:* links go with the jack_iodelay it starts (it refuses to run when
one is already up). The session manager may link the new client while it is
being wired: a failed link change counts only if the graph still disagrees, and
the loop is swept once more before the reading. A link that lands after that
sweep stays; jack_iodelay usually flags the poorer fit with `??`, reported here
as `suspect`.

Usage: daw_rtl.py [--out DIR] [--runs N] [--secs S] [--port-in P] [--port-out P] [DAW ...]
  DAW: reaper, ardour, bitwig (default all three; one that is not running is
  reported as such). Needs PipeWire with pw-jack and jack-example-tools
  (jack_lsp, jack_connect, jack_iodelay), benchmarks/env.sh, and the cable.
  XRUNC=<built benchmarks/rtl/xrunc> names the xrun counter (built with cc on
  demand otherwise). Exit 0 only when every selected DAW reads `ok`.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DAWS = ("reaper", "ardour", "bitwig")  # matched, case-insensitively, in the JACK client name
AUDIO = "32 bit float mono audio"  # jack_lsp -t: the audio port type
IODELAY = ("jack_delay:out", "jack_delay:in")  # jack_iodelay's own ports
READING = re.compile(r"^\s*([\d.]+) frames\s+([\d.]+) ms total roundtrip latency")
EXTRA = re.compile(r"extra loopback latency: (\d+) frames")
# jack2 tests/iodelay.cpp ends each reading with " ??" when the fit is poor and " Inv" on inverted polarity.
FLAGS = re.compile(r"backend arguments -I and -O(.*)$")


def bail(msg):
    """No server or no tools: nothing measurable, so nothing is written."""
    print(f"daw_rtl: {msg}", file=sys.stderr)
    sys.exit(2)


def jack(*args, timeout=10):
    """One JACK client through pw-jack, as loopback.sh runs them."""
    try:
        return subprocess.run(["pw-jack", *args], capture_output=True, text=True, timeout=timeout, check=False)
    except FileNotFoundError:
        bail("pw-jack not found (install pipewire-jack and jack-example-tools)")


def graph():
    """The JACK graph as {port: dir, type, total latency in frames, physical, links}."""
    r = jack("jack_lsp", "-cptL")
    if r.returncode:
        bail(f"jack_lsp failed ({r.stderr.strip() or r.returncode}): is PipeWire running?")
    return parse_lsp(r.stdout)


def parse_lsp(text):
    """`jack_lsp -cptL` output as jack-example-tools tools/lsp.c prints it: a port name at column 0, then
    connections as "   <port>" and details tab-indented (`total latency`, `properties:`, the port type)."""
    g, port = {}, None
    for line in text.splitlines():
        if line.startswith("\ttotal latency = "):
            g[port]["total"] = int(line.split()[3])
        elif line.startswith("\tproperties: "):
            g[port]["dir"] = "input" if "input," in line else "output"
            g[port]["physical"] = "physical," in line
        elif line.startswith("\t"):
            g[port]["type"] = line[1:]
        elif line[:1].isspace():
            g[port]["links"].append(line.strip())
        else:
            port = line
            g[port] = {"dir": None, "type": None, "total": None, "physical": False, "links": []}
    return g


def links(g):
    return {(src, dst) for src, p in g.items() if p["dir"] == "output" for dst in p["links"]}


def first_port(g, direction, ok):
    """The first audio port of that direction, plain-sorted, that `ok(name, port)` accepts; None when there is none."""
    return min((n for n, p in g.items() if p["dir"] == direction and p["type"] == AUDIO and ok(n, p)), default=None)


def daw_ports(g, daw):
    """The DAW's first audio input and output.
    shortcut: channel 1 only, add per-DAW port options when a DAW's monitored track is not on 1."""
    is_daw = lambda n, p: daw in n.split(":", 1)[0].lower()
    return first_port(g, "input", is_daw), first_port(g, "output", is_daw)


def start_iodelay(log):
    """jack_iodelay line-buffered into `log`; returns once its ports are up or 5 s pass, so one that
    dies leaves no reading rather than a hang."""
    p = subprocess.Popen(["pw-jack", "stdbuf", "-oL", "jack_iodelay"], stdout=log, stderr=subprocess.STDOUT)
    for _ in range(50):
        if p.poll() is not None or set(IODELAY) <= graph().keys():
            break
        time.sleep(0.1)
    return p


def xrunc_path():
    """XRUNC when set, else benchmarks/rtl/xrunc, built on demand; None when there is no counter."""
    x = os.environ.get("XRUNC")
    if x:
        return x if os.access(x, os.X_OK) else None
    x = ROOT / "benchmarks/rtl/xrunc"
    if not os.access(x, os.X_OK):
        try:
            subprocess.run(["cc", "-O2", "-o", str(x), str(ROOT / "benchmarks/rtl/xrunc.c"), "-ljack", "-lm"],
                           check=True, capture_output=True)
        except (OSError, subprocess.CalledProcessError):
            return None
    return str(x)


def env_block():
    """benchmarks/env.sh: kernel, PipeWire and WirePlumber versions, interfaces, quantum, rate."""
    r = subprocess.run(["bash", str(ROOT / "benchmarks/env.sh")], capture_output=True, text=True, check=False)
    kv = {}
    for line in r.stdout.splitlines():
        m = re.match(r"(\S+):\s+(.*)", line)
        if m:
            kv[m[1]] = m[2]
    return kv


def gate(daw, runs, out, date):
    """A2.3 on this DAW's rows, scored by benchmarks/gate.sh in loopback.sh's results format."""
    path = out / f"{date}-{daw}-rtl.results.txt"
    rows = []
    for r in runs:
        lat = f"{r['frames']:.3f} frames {r['ms']:10.3f} ms total roundtrip latency" if r["ms"] is not None else "no reading"
        xruns = r["xruns"] if r["xruns"] is not None else "none"
        rows.append(f"{daw} buf={r['bufsize']} run={r['run']} secs={r['secs']} bufsize={r['bufsize']} | {r['status']}"
                    f" | {lat} | extra loopback latency: {r['extra_loopback_frames']} | xruns={xruns}\n")
    path.write_text("".join(rows))
    v = subprocess.run(["bash", str(ROOT / "benchmarks/gate.sh"), "A2.3", str(path)], capture_output=True, text=True, check=False)
    return {"id": "A2.3", "command": ["benchmarks/gate.sh", "A2.3", path.name], "verdict": v.stdout.strip(), "exit": v.returncode}


def readings(text):
    """jack_iodelay's readings, each with its extra-loopback line and the quality flags after it."""
    out = []
    for line in text.splitlines():
        m = READING.match(line)
        if m:
            out.append({"frames": float(m[1]), "ms": float(m[2]), "extra": None, "flags": []})
        elif out and (e := EXTRA.search(line)):
            out[-1]["extra"] = int(e[1])
        elif out and (f := FLAGS.search(line)):
            out[-1]["flags"] = f[1].split()
    return out


def run_record(n, args, text, x, failed):
    """One pass: the last reading wins, as in loopback.sh; every reading is kept."""
    rs = readings(text)
    last = rs[-1] if rs else None
    head = re.search(r"bufsize=(\d+) rate=(\d+)", x.stdout) if x else None
    count = re.search(r"xruns=(\d+) in", x.stdout) if x and x.returncode == 0 else None
    status = ("wiring_failed" if failed else "no_reading" if not last else "suspect" if last["flags"]
              else "no_xruns" if not count else "ok")
    return {"run": n, "status": status, "secs": args.secs,
            "bufsize": int(head[1]) if head else None, "rate": int(head[2]) if head else None,
            "frames": last["frames"] if last else None, "ms": last["ms"] if last else None,
            "flags": last["flags"] if last else [],
            "extra_loopback_frames": last["extra"] if last else None,
            "samples_ms": [r["ms"] for r in rs],
            "xruns": int(count[1]) if count else None,
            "wiring_failed": [list(l) for l in sorted(failed)],
            **({"iodelay_output": text} if status != "ok" else {})}  # raw text only where it explains a failure


def strays(ls, in_port, port_in):
    """Links that would corrupt the loop: into the DAW's input (its own delayed output comes back), out of
    jack_delay:out anywhere but the DAW (a shortcut past it), into jack_delay:in from anywhere but the cable."""
    return {l for l in ls if l[1] == in_port or (l[0] == IODELAY[0] and l[1] != in_port)
            or (l[1] == IODELAY[1] and l[0] != port_in)}


def settled(tool, link):
    """True once the link change is in place: the tool made it, or the session manager got there first.
    For a connect, a link the session manager adds between the failed call and this look passes as a
    clean change (a disconnect whose link is back is a failure); the sweep before the reading and
    jack_iodelay's `??` flag are what usually catch such a link."""
    if jack(tool, *link).returncode == 0:
        return True
    return (link in links(graph())) == (tool == "jack_connect")


def measure(daw, args, xrunc, date):
    g = graph()
    in_port, out_port = daw_ports(g, daw)
    rec = {"daw": daw, "status": "daw_not_running", "in_port": in_port, "out_port": out_port,
           "loop": {"capture": args.port_in, "playback": args.port_out}, "runs": []}
    if not (in_port and out_port):  # not running, or a client with the name but audio ports in one direction only
        rec["status"] = "daw_not_running" if not (in_port or out_port) else "daw_ports_incomplete"
        return dict(rec, rtl_frames=None, rtl_ms=None, xruns=None, gate=None)
    # Links that existed before us (put back) / ours that outlive a pass (take down). jack_delay:* links are
    # not booked: they belong to the jack_iodelay started here and go with it (main() refuses a foreign one).
    restore, undo = set(), set()
    try:
        for n in range(1, args.runs + 1):
            with tempfile.TemporaryFile("w+") as log:
                iodelay = start_iodelay(log)
                try:
                    before = links(graph())
                    stray = strays(before, in_port, args.port_in)
                    want = {(IODELAY[0], in_port), (out_port, args.port_out), (args.port_in, IODELAY[1])}
                    restore |= {l for l in stray if l[1] == in_port}
                    undo |= {l for l in want - before if not any(p in l for p in IODELAY)}
                    failed = {l for l in sorted(stray) if not settled("jack_disconnect", l)}
                    failed |= {l for l in sorted(want - before) if not settled("jack_connect", l)}
                    # The session manager links a new client asynchronously: sweep again before reading.
                    late = strays(links(graph()), in_port, args.port_in) - want
                    restore |= {l for l in late if l[1] == in_port}
                    failed |= {l for l in sorted(late) if not settled("jack_disconnect", l)}
                    if xrunc:  # the xrun counter is also the measurement window
                        x = jack(xrunc, str(args.secs), timeout=args.secs + 30)
                    else:
                        time.sleep(args.secs)
                        x = None
                    g = graph()  # what the reading actually ran through
                finally:
                    if iodelay.poll() is None:
                        iodelay.terminate()
                    iodelay.wait()
                log.seek(0)
                rec["runs"].append(run_record(n, args, log.read(), x, failed))
    finally:
        rec["restored"], rec["undone"] = [list(l) for l in sorted(restore)], [list(l) for l in sorted(undo)]
        rec["restore_failed"] = [list(l) for l in sorted(restore) if not settled("jack_connect", l)] + \
                               [list(l) for l in sorted(undo) if not settled("jack_disconnect", l)]
    rec["wired"] = {p: g[p]["links"] for p in (IODELAY[0], out_port, IODELAY[1]) if p in g}
    i, o = g[in_port]["total"], g[out_port]["total"]  # JACK's capture / playback latency at the DAW's ports
    rec["reported"] = {"in_port_frames": i, "out_port_frames": o, "sum_frames": i + o if i is not None and o is not None else None}
    rate = rec["runs"][-1]["rate"]
    rec["reported"]["sum_ms"] = rec["reported"]["sum_frames"] * 1000 / rate if rec["reported"]["sum_frames"] is not None and rate else None
    ok = all(r["status"] == "ok" for r in rec["runs"])
    worst = max(rec["runs"], key=lambda r: r["ms"] or 0)
    rec["status"] = "ok" if ok else next(r["status"] for r in rec["runs"] if r["status"] != "ok")
    rec.update(rtl_frames=worst["frames"] if ok else None, rtl_ms=worst["ms"] if ok else None,
               xruns=sum(r["xruns"] for r in rec["runs"]) if ok else None)
    rec["gate"] = gate(daw, rec["runs"], args.out, date)
    return rec


def main(argv=None):
    ap = argparse.ArgumentParser(prog="daw_rtl.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("daw", nargs="*", metavar="DAW", help="reaper, ardour or bitwig (default: all three)")
    ap.add_argument("--out", type=Path, default=ROOT / "receipts/pipe-audio", help="receipt directory (default: %(default)s)")
    ap.add_argument("--runs", type=int, default=3, help="passes per DAW (default: %(default)s)")
    ap.add_argument("--secs", type=int, default=8, help="seconds per pass, 5 or more (default: %(default)s)")
    ap.add_argument("--port-in", help="JACK capture port the cable feeds (default: system:capture_1, else the first physical audio capture port)")
    ap.add_argument("--port-out", help="JACK playback port the cable leaves (default: system:playback_1, else the first physical audio playback port)")
    args = ap.parse_args(argv)
    if args.runs < 1 or args.secs < 5:
        ap.error("--runs must be 1 or more and --secs 5 or more (a jack_iodelay reading takes about 3 s to settle)")
    args.daw = [d.lower() for d in args.daw]
    if [d for d in args.daw if d not in DAWS]:  # choices= on a nargs="*" positional rejects the empty list
        ap.error(f"unknown DAW {args.daw[0]!r}: choose from {', '.join(DAWS)}")
    g = graph()  # no server or no pw-jack: exit 2 before anything is written
    if set(IODELAY) & g.keys():  # rewiring a foreign jack_iodelay could not be undone: its links would stay changed
        bail(f"{IODELAY[0]} already exists: another jack_iodelay is running, close it first")
    for opt, default, direction in (("port_in", "system:capture_1", "output"), ("port_out", "system:playback_1", "input")):
        chosen = getattr(args, opt)
        if chosen and chosen not in g:
            bail(f"{chosen} is not a JACK port (see jack_lsp)")
        if not chosen and default not in g:  # pw-jack names hardware ports after the node: no system: alias
            chosen = first_port(g, direction, lambda n, p: p["physical"]) or default
            print(f"daw_rtl: no {default} in the graph, looping through {chosen}", file=sys.stderr)
        setattr(args, opt, chosen or default)
    xrunc, env = xrunc_path(), env_block()
    commit = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "HEAD"], capture_output=True, text=True, check=False).stdout.strip() or "unknown"
    started = datetime.now(timezone.utc).isoformat(timespec="seconds")
    date, failed = datetime.now().astimezone().strftime("%Y-%m-%d"), 0  # receipts are named by the local day
    args.out.mkdir(parents=True, exist_ok=True)
    for daw in args.daw or DAWS:
        rec = measure(daw, args, xrunc, date)
        (args.out / f"{date}-{daw}-rtl.json").write_text(json.dumps({
            "schema": 1, "tool": "tools/pipe-audio/daw_rtl.py", "commit": commit,
            "started": started,
            "command": [Path(sys.argv[0]).name, *(argv if argv is not None else sys.argv[1:])],
            "env": env, **rec}, indent=1) + "\n")
        detail = f" rtl={rec['rtl_ms']:.3f} ms ({rec['rtl_frames']:.3f} frames) xruns={rec['xruns']}" if rec["status"] == "ok" else ""
        print(f"{daw}: {rec['status']}{detail} | {rec['gate']['verdict'] if rec['gate'] else 'no measurement'}")
        failed += rec["status"] != "ok"
    return 1 if failed else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)

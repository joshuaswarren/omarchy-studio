#!/usr/bin/env python3
"""ABBA xrun ladder for `omarchy-studio on` and `live on` at one quantum.

Three rungs, measured with the same JACK xrun counter (benchmarks/rtl/xrunc.c)
and the same ALSA ERR counter (benchmarks/soak/soak.sh's A3.2 rule):

  L0  no studio state          (the baseline)
  L1  `omarchy-studio on`      (cpuset pin of audio-rt.slice and PipeWire)
  L2  `omarchy-studio live on` (+ P-core governor, audio IRQs, sibling slices on E-cores)

Plan: L0, then two balanced ABBA blocks of L1/L2 (L1 L2 L2 L1, L2 L1 L1 L2), then L0.

The sequencer never trusts the CLI. Before and after every soak it reads the real
knobs and marks the leg INVALID when they are not what the rung claims; an invalid
leg is never counted. Two CLI facts it has to work around, both documented in
`omarchy-studio live off` / `off`: the governor and IRQ affinity keep their live
values until reboot, and `off` removes the sysctl.d file but not the loaded values.
It therefore resets those knobs itself between rungs, and it restores the exact
state it found (governors, IRQs, sysctls, the studio files under /etc) on exit,
whether the run finished or raised.

    live_abba.py --cli /path/to/omarchy-studio --xrunc /path/to/xrunc --out DIR
"""
import argparse
import json
import os
import re
import signal
import subprocess
import sys
import time
from collections import namedtuple
from pathlib import Path

QUANTUM = 128
RATE = 48000
SIBLINGS = ("app.slice", "app-graphical.slice", "background.slice", "session.slice", "init.scope")
STUDIO_SYSCTL = {"vm.swappiness": "10", "fs.inotify.max_user_watches": "524288"}
Topology = namedtuple("Topology", "p e all")


# ---- pure logic ---------------------------------------------------------

def plan():
    return ["L0"] + ["L1", "L2", "L2", "L1", "L2", "L1", "L1", "L2"] + ["L0"]


def expand(cpulist):
    out = set()
    for part in filter(None, cpulist.split(",")):
        lo, _, hi = part.partition("-")
        out.update(range(int(lo), int(hi or lo) + 1))
    return out


def detect_topology(cpu_dir):
    """P cores are the max cpu_capacity CPUs, as `omarchy-studio` decides it."""
    caps = {}
    for d in Path(cpu_dir).glob("cpu[0-9]*"):
        f = d / "cpu_capacity"
        if f.is_file():
            caps[int(d.name[3:])] = int(f.read_text())
    top = max(caps.values(), default=0)
    p = sorted(c for c, v in caps.items() if v >= top)
    e = sorted(c for c in caps if c not in p)
    if not p or not e:
        raise ValueError("uniform topology: no P/E split to isolate")

    def fmt(cpus):
        runs = []
        for c in cpus:
            if runs and c == runs[-1][1] + 1:
                runs[-1][1] = c
            else:
                runs.append([c, c])
        return ",".join(f"{a}-{b}" if a != b else str(a) for a, b in runs)
    return Topology(fmt(p), fmt(e), fmt(sorted(caps)))


def check_state(rung, o, topo, found=None):
    """Mismatches between the observed knobs and what the rung claims; [] when it holds."""
    bad = []

    def want(name, got, expected):
        if got != expected:
            bad.append(f"{name} is {got!r}, want {expected!r}")
    p, e = expand(topo.p), expand(topo.e)
    pinned = rung in ("L1", "L2")
    want("rt cpuset.cpus", o["rt"], topo.p if pinned else "")
    want("pipewire Cpus_allowed_list", o["pw"], topo.p if pinned else topo.all)
    for s in SIBLINGS:   # effective cpuset: a slice nested under a confined one is confined too
        want(f"{s} cpuset.cpus.effective", o["sib"].get(s), topo.e if rung == "L2" else topo.all)
    for i, allowed in enumerate(o.get("load") or []):   # the CPU load is where the rung says user work runs
        want(f"load process {i} Cpus_allowed_list", allowed, topo.e if rung == "L2" else topo.all)
    for c, g in sorted(o["gov"].items()):
        want(f"cpu{c} governor", g, "performance" if rung == "L2" and c in p else "schedutil")
    for irq, aff in sorted(o["irq"].items()):
        want(f"irq {irq} affinity", aff, topo.p if rung == "L2" else topo.all)
    if pinned:
        for k, v in STUDIO_SYSCTL.items():
            want(f"sysctl {k}", o["sysctl"].get(k), v)
    elif found is not None:
        for k, v in found["sysctl"].items():
            want(f"sysctl {k}", o["sysctl"].get(k), v)
    assert e   # topology has both sets by construction
    return bad


def rung_of(o, topo, found=None):
    for rung in ("L0", "L1", "L2"):
        if not check_state(rung, o, topo, found):
            return rung
    return "?"


def parse_xrunc(text):
    m = re.search(r"bufsize=(\d+) rate=(\d+)", text)
    r = re.search(r"xruns=(\d+) in \d+ s", text)
    if not m or not r:
        raise ValueError(f"xrunc printed no result: {text.strip()[-200:]!r}")
    return int(m.group(1)), int(m.group(2)), int(r.group(1))


def alsa_err_total(text):
    """(ERR summed over the last row of each ALSA node, nodes seen): soak.sh's rule."""
    last = {}
    for line in text.splitlines():
        f = line.split()
        if len(f) >= 10 and f[1].isdigit() and re.search(r"alsa_(input|output)", line):
            last[f[1]] = int(f[8])
    return sum(last.values()), len(last)


def diff_files(before, after):
    """(paths to restore, paths to remove) to turn `after` back into `before`."""
    restore = sorted(p for p, v in before.items() if after.get(p) != v)
    remove = sorted(p for p in after if p not in before)
    return restore, remove


def goto(host, cur, target, found, topo):
    # G resets governor + IRQ affinity (`live off` leaves them); S resets the sysctls (`off` leaves
    # them). L1 keeps the studio sysctls, so S runs only on the way to L0. L1 -> L0 happens only when a
    # run aborts inside an L1 leg, and restore() resets the sysctls there, so it needs no S.
    steps = {("?", "L0"): ["G", "S"], ("L0", "L1"): ["on"], ("L1", "L2"): ["live on"],
             ("L2", "L1"): ["live off", "G"], ("L1", "L0"): ["off", "G"],
             ("L2", "L0"): ["live off", "off", "G", "S"]}
    if cur == target:
        return cur
    for step in steps[(cur, target)]:
        if step == "G":
            host.write_governors("schedutil")
            host.write_irqs(topo.all)
        elif step == "S":
            host.write_sysctl(found["sysctl"])
        else:
            host.cli(*step.split())
    return target


def run_ladder(host, secs=60, settle=5, emit=None, load=0):
    """Run the plan; returns (legs, problems). Always restores what it found.

    load > 0 runs that many CPU spinners in app.slice during every soak, and each leg's check also
    reads where the spinners are allowed to run."""
    emit = emit or (lambda line: None)
    topo = host.topo
    if host.studio_active():
        return [], ["refusing to run: a studio session is already on (on/live marker present)"]
    found = host.snapshot()
    legs, problems, cur = [], [], "?"
    try:
        for n, rung in enumerate(plan(), 1):
            cur = goto(host, cur, rung, found, topo)
            time.sleep(settle)
            try:
                if load:
                    host.start_load(load)
                bad = [f"before: {m}" for m in check_state(rung, host.observe(), topo, found)]
                m = host.measure(secs)
                bad += [f"after: {x}" for x in check_state(rung, host.observe(), topo, found)]
            finally:
                if load:
                    host.stop_load()
            if m["bufsize"] != QUANTUM or m["rate"] != RATE:
                bad.append(f"bufsize {m['bufsize']} @ {m['rate']} Hz, want {QUANTUM} @ {RATE}")
            if m["alsa_err_delta"] < 0:   # soak.sh's rule: a counter that went backwards was reset mid-run
                bad.append(f"ALSA ERR went backwards ({m['alsa_err_delta']}): a node was recreated during the soak")
            leg = {"n": n, "rung": rung, "valid": not bad, "mismatches": bad, "xruns": m["xruns"],
                   "alsa_err_delta": m["alsa_err_delta"], "bufsize": m["bufsize"], "rate": m["rate"]}
            legs.append(leg)
            emit(f"LEG {n:02d} {rung} valid={int(leg['valid'])} xruns={leg['xruns']} "
                 f"alsa_err={leg['alsa_err_delta']} bufsize={leg['bufsize']} rate={leg['rate']}"
                 + "".join(f"\n  MISMATCH {x}" for x in bad))
            if bad:
                problems.append(f"leg {n} ({rung}) invalid: {bad[0]}" + (f" (+{len(bad) - 1} more)" if len(bad) > 1 else ""))
    finally:
        try:
            if load:
                host.stop_load()
            goto(host, cur, "L0", found, topo)
        finally:
            host.restore(found)
    after = host.observe()
    for k in ("gov", "irq", "sysctl"):
        if after[k] != found[k]:
            problems.append(f"restore: {k} is {after[k]} but was {found[k]} when found")
    return legs, problems


def install_term_handler():
    """A guard cap kills the job's whole cgroup with SIGTERM; Python's default would skip `finally`,
    stranding the host with live on. Turn it into a clean exit so run_ladder restores what it found."""
    def handler(signum, frame):
        raise SystemExit(128 + signum)
    for sig in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, handler)


def summarize(legs):
    out = {}
    for rung in ("L0", "L1", "L2"):
        v = [leg for leg in legs if leg["rung"] == rung and leg["valid"]]
        out[rung] = {"legs": sum(leg["rung"] == rung for leg in legs), "valid": len(v),
                     "xruns": [leg["xruns"] for leg in v], "alsa_err": [leg["alsa_err_delta"] for leg in v],
                     "all_zero": bool(v) and all(leg["xruns"] == 0 and leg["alsa_err_delta"] == 0 for leg in v)}
    return out


# ---- the real host ------------------------------------------------------

class RealHost:
    """Reads the real knobs unprivileged; writes through `sudo -n`. Thin on purpose: the logic is above."""

    WATCH = ("-path", "*omarchy-studio*", "-o", "-path", "*audio-rt*", "-o", "-path", "*studio-ai*",
             "-o", "-name", "rtirq.conf*")

    def __init__(self, cli, xrunc, user, sys_cpu="/sys/devices/system/cpu", proc="/proc", cg="/sys/fs/cgroup",
                 state_dir="/var/lib/omarchy-studio", run=subprocess.run, sleep=time.sleep):
        self.cli_path, self.xrunc, self.user = cli, xrunc, user
        self.sys_cpu, self.proc, self.cg, self.state_dir = sys_cpu, proc, cg, state_dir
        self._run, self._sleep = run, sleep
        self._load = []
        self.uid = int(run(["id", "-u", user], capture_output=True, text=True, check=True).stdout)
        self.topo = detect_topology(sys_cpu)
        self.env = dict(os.environ, XDG_RUNTIME_DIR=f"/run/user/{self.uid}")

    def sh(self, *cmd, sudo=False, **kw):
        c = (["sudo", "-n"] if sudo else []) + list(cmd)
        return self._run(c, capture_output=True, text=True, check=kw.pop("check", True), env=self.env, **kw)

    def sudo_write(self, path, value):
        self._run(["sudo", "-n", "tee", path], input=f"{value}\n", capture_output=True, text=True, check=True)

    def _unit(self):
        return f"{self.cg}/user.slice/user-{self.uid}.slice/user@{self.uid}.service"

    def _read(self, path):
        try:
            return Path(path).read_text().strip()
        except OSError:
            return ""

    def irqs(self):
        out = []
        for line in Path(self.proc, "interrupts").read_text().splitlines():
            head = line.split(":")[0].strip()
            if head.isdigit() and re.search(r"snd|usb|xhci", line):
                out.append(head)
        return out

    def observe(self):
        u = self._unit()
        pid = self.sh("pgrep", "-u", str(self.uid), "-x", "pipewire", check=False).stdout.split()
        pw = ""
        if pid:
            m = re.search(r"Cpus_allowed_list:\s*(\S+)", self._read(f"{self.proc}/{pid[0]}/status"))
            pw = m.group(1) if m else ""
        return {"gov": {c: self._read(f"{self.sys_cpu}/cpu{c}/cpufreq/scaling_governor")
                        for c in sorted(expand(self.topo.all))},
                "irq": {i: self._read(f"{self.proc}/irq/{i}/smp_affinity_list") for i in self.irqs()},
                "rt": self._read(f"{u}/audio.slice/audio-rt.slice/cpuset.cpus"),
                "sib": {s: self._sibling(u, s) for s in SIBLINGS}, "pw": pw,
                "load": [self._allowed(unit) for unit in self._load] if self._load else None,
                "sysctl": {k: self._read(f"{self.proc}/sys/{k.replace('.', '/')}") for k in STUDIO_SYSCTL}}

    def _sibling(self, u, name):
        """Effective cpuset of a user slice. app-graphical.slice sits under app.slice, not under the user
        manager, so look in both; a cgroup that does not exist reads as '' (never as unconfined)."""
        for d in (f"{u}/{name}", f"{u}/app.slice/{name}"):
            if Path(d).is_dir():
                return self._read(f"{d}/cpuset.cpus.effective")
        return ""

    def _allowed(self, unit):
        pid = self.sh("systemctl", "--user", "show", "-p", "MainPID", "--value", unit, check=False).stdout.strip()
        m = re.search(r"Cpus_allowed_list:\s*(\S+)", self._read(f"{self.proc}/{pid}/status")) if pid.isdigit() else None
        return m.group(1) if m else ""

    def start_load(self, n):
        """n CPU spinners in app.slice, where a recording session's other work runs."""
        self._load = [f"abba-load-{i}" for i in range(n)]
        for unit in self._load:
            self.sh("systemd-run", "--user", "--collect", "--quiet", f"--unit={unit}", "--slice=app.slice",
                    "-p", "StandardOutput=null", "yes")

    def stop_load(self):
        if self._load:
            self.sh("systemctl", "--user", "stop", *self._load, check=False)
        self._load = []

    def studio_active(self):
        return any(Path(self.state_dir, f).exists() for f in ("enabled", "live"))

    def _files(self):
        names = self.sh("find", "/etc", "-xdev", "-type", "f", "(", *self.WATCH, ")", "-print0", sudo=True).stdout
        out = {}
        for path in filter(None, names.split("\0")):
            mode = self.sh("stat", "-c", "%a", path, sudo=True).stdout.strip()
            out[path] = (mode, self.sh("cat", path, sudo=True).stdout)
        return out

    def snapshot(self):
        snap = self.observe()
        snap["files"] = self._files()
        snap["force_quantum"] = self.sh("pw-metadata", "-n", "settings", "0", "clock.force-quantum",
                                        check=False).stdout
        return snap

    def cli(self, *args):
        self.sh("env", f"STUDIO_USER={self.user}", self.cli_path, *args, sudo=True)

    def write_governors(self, value):
        for c in sorted(expand(self.topo.all)):
            self.sudo_write(f"{self.sys_cpu}/cpu{c}/cpufreq/scaling_governor", value)

    def write_irqs(self, value):
        for i in self.irqs():
            self.sudo_write(f"{self.proc}/irq/{i}/smp_affinity_list", value)

    def write_sysctl(self, values):
        for k, v in values.items():
            self.sh("sysctl", "-w", f"{k}={v}", sudo=True)

    def restore(self, found):
        self.stop_load()
        for c, g in found["gov"].items():
            self.sudo_write(f"{self.sys_cpu}/cpu{c}/cpufreq/scaling_governor", g)
        for i, a in found["irq"].items():
            self.sudo_write(f"{self.proc}/irq/{i}/smp_affinity_list", a)
        self.write_sysctl(found["sysctl"])
        restore, remove = diff_files(found["files"], self._files())
        for path in remove:
            self.sh("rm", "-f", path, sudo=True)
        for path in restore:
            mode, content = found["files"][path]
            self._run(["sudo", "-n", "tee", path], input=content, capture_output=True, text=True, check=True)
            self.sh("chmod", mode, path, sudo=True)
        self.sh("systemctl", "daemon-reload", sudo=True)
        self.sh("systemctl", "--user", "daemon-reload", check=False)
        fq = found["force_quantum"]
        m = re.search(r"value:'?(\d+)'?", fq)
        self.sh("pw-metadata", "-n", "settings", "0", "clock.force-quantum", m.group(1) if m else "0",
                check=False)

    def measure(self, secs):
        self.sh("pw-metadata", "-n", "settings", "0", "clock.force-quantum", str(QUANTUM))
        self._sleep(1)
        before = alsa_err_total(self.sh("pw-top", "-b", "-n", "2").stdout)
        out = self.sh("pw-jack", self.xrunc, str(secs)).stdout
        after = alsa_err_total(self.sh("pw-top", "-b", "-n", "2").stdout)
        bufsize, rate, xruns = parse_xrunc(out)
        if before[1] == 0 or after[1] == 0:
            raise RuntimeError("no ALSA nodes observed in pw-top: the interface is not in the graph")
        return {"xruns": xruns, "alsa_err_delta": after[0] - before[0], "bufsize": bufsize, "rate": rate}


def main(argv=None):
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    ap.add_argument("--cli", required=True)
    ap.add_argument("--xrunc", required=True)
    ap.add_argument("--user", default=os.environ.get("USER", "root"))
    ap.add_argument("--secs", type=int, default=60)
    ap.add_argument("--settle", type=int, default=5, help="seconds to let a rung settle before it is checked")
    ap.add_argument("--load", type=int, default=0, help="CPU spinners to run in app.slice during every soak")
    ap.add_argument("--out", required=True)
    args = ap.parse_args(argv)
    install_term_handler()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    host = RealHost(args.cli, args.xrunc, args.user)
    log = (out / "legs.txt").open("a")

    def emit(line):
        print(line, flush=True)
        log.write(line + "\n")
        log.flush()
    legs, problems = run_ladder(host, secs=args.secs, settle=args.settle, emit=emit, load=args.load)
    summary = summarize(legs)
    (out / "legs.json").write_text(json.dumps({"legs": legs, "summary": summary, "problems": problems}, indent=1))
    for rung, s in summary.items():
        print(f"{rung}: {s['valid']}/{s['legs']} valid legs, xruns {s['xruns']}, alsa_err {s['alsa_err']}, "
              f"all_zero={s['all_zero']}")
    for p in problems:
        print(f"PROBLEM: {p}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())

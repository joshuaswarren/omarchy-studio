"""Headless tests for benchmarks/rtl/live_abba.py: the ABBA xrun ladder that
measures `omarchy-studio on` and `live on` against a no-studio baseline at one
quantum.

The sequencer never trusts the CLI: before and after every soak it reads the
real knobs (cgroup cpusets, PipeWire affinity, governors, IRQ affinity) and
marks a leg INVALID when they are not what its rung claims. That is the check
that would have caught the old silent-no-op cpuset pin. These tests drive it
against a fake host that models the CLI's real behaviour, including the two
facts the sequencer has to work around: `live off` leaves the governor and IRQ
affinity in place, and `on` alone touches neither.

Run: python3 tests/test_live_abba.py
"""
import io
import json
import os
import signal
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "benchmarks" / "rtl"))
import live_abba as la

TOPO = la.Topology(p="4-7", e="0-3", all="0-7")
SIBS = la.SIBLINGS
IRQS = ("143", "181")


def found_state():
    """The 13-inch M1 host as found: governors/IRQs left over from an earlier live session, no cpuset."""
    return {"gov": {c: ("performance" if c >= 4 else "schedutil") for c in range(8)},
            "irq": {i: "4-7" for i in IRQS}, "rt": "", "sib": {s: "0-7" for s in SIBS}, "pw": "0-7",
            "sysctl": {"vm.swappiness": "60", "fs.inotify.max_user_watches": "65536"},
            "on": False, "live": False}


class FakeHost:
    """Models the CLI: on pins rt+pipewire; live on adds governor/IRQ/siblings; live off keeps gov/IRQ."""

    def __init__(self, xruns=None, on_bug=False, drift_after=None, fail_at=None, bugs=()):
        self.s = found_state()
        self.topo = TOPO
        self.log = []
        self.xruns = xruns or {}
        self.on_bug = on_bug          # `on` forgets to write cpuset.cpus (the old silent no-op)
        self.drift_after = drift_after  # measure number after which the state silently changes
        self.fail_at = fail_at
        self.bugs = set(bugs)   # on_no_pw, on_no_sysctl, live_no_sib, sysctl_stuck, heal, load_free, err_back
        self.load_n = 0
        self.load_calls = []
        self.n = 0
        self.snap0 = None

    def snapshot(self):
        import copy
        return copy.deepcopy(self.s)

    def observe(self):
        import copy
        o = copy.deepcopy(self.s)
        if self.load_n:   # a CPU spinner in app.slice runs wherever app.slice's cpuset lets it
            confined = o["sib"]["app.slice"] == "0-3" and "load_free" not in self.bugs
            o["load"] = ["0-3" if confined else "0-7"] * self.load_n
        else:
            o["load"] = None
        return o

    def start_load(self, n):
        self.load_calls.append(("start", n))
        self.load_n = n

    def stop_load(self):
        self.load_calls.append(("stop", self.load_n))
        self.load_n = 0

    def cli(self, *args):
        self.log.append("cli " + " ".join(args))
        s = self.s
        if args == ("on",):
            s["on"] = True
            s["sysctl"].update(la.STUDIO_SYSCTL)   # `off` never reverts these
            if not self.on_bug and not ("heal" in self.bugs and self.n == 1):
                s["rt"] = "4-7"
            if "on_no_pw" not in self.bugs:
                s["pw"] = "4-7"
            if "on_no_sysctl" in self.bugs:
                s["sysctl"].update(found_state()["sysctl"])
        elif args == ("live", "on"):
            s["live"] = True
            s["rt_prelive"] = s["rt"]   # the CLI saves the prior value per knob
            for c in range(4, 8):
                s["gov"][c] = "performance"
            for i in s["irq"]:
                s["irq"][i] = "4-7"
            s["rt"] = "4-7"
            if "live_no_sib" not in self.bugs:
                s["sib"] = {k: "0-3" for k in SIBS}
        elif args == ("live", "off"):
            s["live"] = False
            s["rt"] = s.pop("rt_prelive", s["rt"])
            s["sib"] = {k: "0-7" for k in SIBS}   # governor and IRQ affinity are NOT restored
        elif args == ("off",):
            s["on"] = False
            s["rt"] = ""
            s["pw"] = "0-7"

    def write_governors(self, value):
        self.log.append(f"gov {value}")
        if "gov_stuck" in self.bugs:
            return
        for c in self.s["gov"]:
            self.s["gov"][c] = value

    def write_sysctl(self, values):
        self.log.append("sysctl " + ",".join(f"{k}={v}" for k, v in sorted(values.items())))
        if "sysctl_stuck" not in self.bugs:
            self.s["sysctl"].update(values)

    def studio_active(self):
        return self.s["on"] or self.s["live"]

    def write_irqs(self, value):
        self.log.append(f"irq {value}")
        if "irq_stuck" in self.bugs:
            return
        for i in self.s["irq"]:
            self.s["irq"][i] = value

    def restore(self, snap):
        self.log.append("restore")
        for c, v in snap["gov"].items():
            self.s["gov"][c] = v
        for i, v in snap["irq"].items():
            self.s["irq"][i] = v
        self.s["sysctl"].update(snap["sysctl"])

    def measure(self, secs):
        self.n += 1
        if self.fail_at == self.n:
            raise RuntimeError("jack server gone")
        if self.drift_after == self.n:
            self.s["rt"] = ""
        if "heal" in self.bugs and self.n == 2:
            self.s["rt"] = "4-7"   # the state was wrong when the soak started, right by the end
        rung = la.rung_of(self.s, TOPO)
        err = -4 if "err_back" in self.bugs and self.n == 2 else 0
        return {"xruns": self.xruns.get(rung, 0), "alsa_err_delta": err, "bufsize": 128, "rate": 48000}


def run(host, secs=60, load=0):
    return la.run_ladder(host, secs=secs, settle=0, load=load)


class Plan(unittest.TestCase):
    def test_plan_is_baseline_then_two_balanced_abba_blocks_then_baseline(self):
        p = la.plan()
        self.assertEqual(p, ["L0", "L1", "L2", "L2", "L1", "L2", "L1", "L1", "L2", "L0"])
        self.assertEqual((p.count("L0"), p.count("L1"), p.count("L2")), (2, 4, 4))


class Ladder(unittest.TestCase):
    def test_clean_run_has_ten_valid_legs_and_restores_the_found_state_exactly(self):
        host = FakeHost()
        found = host.snapshot()
        legs, problems = run(host)
        self.assertEqual(problems, [])
        self.assertEqual(len(legs), 10)
        self.assertTrue(all(leg["valid"] for leg in legs), [leg for leg in legs if not leg["valid"]])
        self.assertEqual(host.observe()["gov"], found["gov"])
        self.assertEqual(host.observe()["irq"], found["irq"])
        self.assertEqual((host.s["rt"], host.s["on"], host.s["live"]), ("", False, False))

    def test_l1_legs_after_live_off_are_pure_because_the_harness_resets_governor_and_irq(self):
        host = FakeHost()
        legs, _ = run(host)
        l1 = [leg for leg in legs if leg["rung"] == "L1"]
        self.assertEqual(len(l1), 4)
        self.assertTrue(all(leg["valid"] for leg in l1))
        self.assertTrue(any("gov schedutil" in x for x in host.log))

    def test_a_cli_that_does_not_write_the_cpuset_makes_every_pinned_leg_invalid(self):
        host = FakeHost(on_bug=True)
        legs, problems = run(host)
        l1 = [leg for leg in legs if leg["rung"] == "L1"]
        self.assertTrue(all(not leg["valid"] for leg in l1))
        self.assertTrue(any("cpuset" in m for leg in l1 for m in leg["mismatches"]), l1[0]["mismatches"])
        self.assertTrue(problems)

    def test_state_that_drifts_during_the_soak_invalidates_the_leg(self):
        host = FakeHost(drift_after=2)   # second soak (first L1 leg): rt cpuset vanishes mid-leg
        legs, _ = run(host)
        leg = legs[2 - 1]
        self.assertFalse(leg["valid"])
        self.assertTrue(any("after" in m for m in leg["mismatches"]), leg["mismatches"])

    def test_invalid_legs_do_not_count_in_the_summary(self):
        host = FakeHost(on_bug=True, xruns={"L1": 99})
        legs, _ = run(host)
        s = la.summarize(legs)
        self.assertEqual(s["L1"]["valid"], 0)
        self.assertEqual(s["L1"]["xruns"], [])

    def test_restore_runs_when_a_soak_raises_and_the_error_propagates(self):
        host = FakeHost(fail_at=4)
        found = host.snapshot()
        with self.assertRaises(RuntimeError):
            run(host)
        self.assertEqual(host.s["gov"], found["gov"])
        self.assertEqual(host.s["irq"], found["irq"])
        self.assertEqual((host.s["rt"], host.s["live"]), ("", False))

    def test_an_abort_inside_an_l1_leg_still_tears_the_pin_down(self):
        host = FakeHost(fail_at=2)   # the first L1 soak
        found = host.snapshot()
        with self.assertRaises(RuntimeError):
            run(host)
        self.assertEqual((host.s["rt"], host.s["on"], host.s["pw"]), ("", False, "0-7"))
        self.assertEqual(host.s["sysctl"], found["sysctl"])

    def test_an_alsa_err_counter_that_goes_backwards_invalidates_the_leg(self):
        legs, _ = run(FakeHost(bugs=["err_back"]))
        self.assertFalse(legs[1]["valid"])
        self.assertTrue(any("backwards" in m for m in legs[1]["mismatches"]), legs[1]["mismatches"])
        self.assertEqual(sum(not leg["valid"] for leg in legs), 1)

    def test_a_load_is_started_for_every_leg_and_stopped_after_it(self):
        host = FakeHost()
        legs, problems = run(host, load=8)
        self.assertEqual(problems, [])
        self.assertTrue(all(leg["valid"] for leg in legs))
        starts = [c for c in host.load_calls if c[0] == "start"]
        stops = [c for c in host.load_calls if c[0] == "stop"]
        self.assertEqual((len(starts), len(stops)), (10, 11))   # one per leg + the final cleanup
        self.assertTrue(all(c[1] == 8 for c in starts))
        self.assertEqual(host.load_n, 0)

    def test_no_load_flag_means_no_load_calls(self):
        host = FakeHost()
        run(host)
        self.assertEqual([c for c in host.load_calls if c[0] == "start"], [])

    def test_the_load_must_sit_where_the_rung_says_it_does(self):
        legs, _ = run(FakeHost(bugs=["load_free"]), load=8)
        l2 = [leg for leg in legs if leg["rung"] == "L2"]
        self.assertTrue(l2 and all(not leg["valid"] for leg in l2))
        self.assertTrue(any("load" in m for leg in l2 for m in leg["mismatches"]))
        self.assertTrue(all(leg["valid"] for leg in legs if leg["rung"] != "L2"))

    def test_the_load_is_stopped_when_a_soak_raises(self):
        host = FakeHost(fail_at=3)
        with self.assertRaises(RuntimeError):
            run(host, load=8)
        self.assertEqual(host.load_n, 0)

    def test_wrong_quantum_invalidates_the_leg(self):
        class Wrong(FakeHost):
            def measure(self, secs):
                m = super().measure(secs)
                m["bufsize"] = 1024
                return m
        legs, problems = run(Wrong())
        self.assertTrue(all(not leg["valid"] for leg in legs))
        self.assertTrue(any("bufsize" in m for leg in legs for m in leg["mismatches"]))
        self.assertTrue(problems)

    def test_restore_failure_is_a_problem(self):
        class Stuck(FakeHost):
            def restore(self, snap):
                pass   # leaves the harness's changes in place
        _, problems = run(Stuck())
        self.assertTrue(any("restore" in p for p in problems), problems)


    def test_the_baseline_leg_after_off_is_pure_because_the_harness_resets_the_sysctls(self):
        host = FakeHost()
        legs, problems = run(host)
        self.assertEqual(problems, [])
        self.assertTrue(legs[-1]["valid"] and legs[-1]["rung"] == "L0")
        self.assertEqual(host.s["sysctl"], found_state()["sysctl"])

    def test_a_studio_session_that_is_already_active_is_refused_untouched(self):
        host = FakeHost()
        host.s["live"] = True
        before = host.snapshot()
        legs, problems = run(host)
        self.assertEqual(legs, [])
        self.assertTrue(any("already" in p for p in problems), problems)
        self.assertEqual(host.log, [])
        self.assertEqual(host.s, before)

    def test_each_leg_is_emitted_as_it_finishes(self):
        seen = []
        la.run_ladder(FakeHost(), secs=60, settle=0, emit=seen.append)
        self.assertEqual(len(seen), 10)
        self.assertTrue(seen[0].startswith("LEG 01 L0 valid=1 xruns=0"), seen[0])


    def test_missing_pipewire_affinity_invalidates_the_pinned_legs(self):
        legs, _ = run(FakeHost(bugs=["on_no_pw"]))
        self.assertTrue(all(not leg["valid"] for leg in legs if leg["rung"] in ("L1", "L2")))
        self.assertTrue(any("Cpus_allowed_list" in m for leg in legs for m in leg["mismatches"]))

    def test_live_that_does_not_confine_the_siblings_invalidates_the_l2_legs(self):
        legs, _ = run(FakeHost(bugs=["live_no_sib"]))
        l2 = [leg for leg in legs if leg["rung"] == "L2"]
        self.assertTrue(l2 and all(not leg["valid"] for leg in l2))
        self.assertTrue(any("session.slice" in m for leg in l2 for m in leg["mismatches"]))

    def test_on_that_does_not_stage_the_sysctls_invalidates_the_pinned_legs(self):
        legs, _ = run(FakeHost(bugs=["on_no_sysctl"]))
        self.assertTrue(any("vm.swappiness" in m for leg in legs if leg["rung"] == "L1" for m in leg["mismatches"]))

    def test_a_host_that_cannot_reset_the_sysctls_makes_the_final_baseline_invalid(self):
        legs, problems = run(FakeHost(bugs=["sysctl_stuck"]))
        self.assertFalse(legs[-1]["valid"])
        self.assertTrue(any("vm.swappiness" in m for m in legs[-1]["mismatches"]))
        self.assertTrue(any(p.startswith("leg 10 (L0) invalid") for p in problems), problems)

    def test_a_state_that_is_wrong_only_when_the_soak_starts_is_still_invalid(self):
        legs, _ = run(FakeHost(bugs=["heal"]))
        leg = legs[1]
        self.assertFalse(leg["valid"])
        self.assertTrue(all(m.startswith("before:") for m in leg["mismatches"]), leg["mismatches"])

    def test_wrong_sample_rate_invalidates_the_leg(self):
        class Rate(FakeHost):
            def measure(self, secs):
                m = super().measure(secs)
                m["rate"] = 44100
                return m
        legs, _ = run(Rate())
        self.assertTrue(all(not leg["valid"] for leg in legs))
        self.assertTrue(any("44100" in m for leg in legs for m in leg["mismatches"]))


    def test_a_governor_that_stays_on_performance_after_live_off_invalidates_the_l1_legs(self):
        legs, _ = run(FakeHost(bugs=["gov_stuck"]))
        bad = [leg for leg in legs if not leg["valid"]]
        self.assertTrue(bad)
        self.assertTrue(any("governor" in m for leg in bad for m in leg["mismatches"]))
        self.assertFalse(any("irq" in m for leg in bad for m in leg["mismatches"]))

    def test_an_irq_affinity_that_stays_pinned_after_live_off_invalidates_the_l1_legs(self):
        legs, _ = run(FakeHost(bugs=["irq_stuck"]))
        bad = [leg for leg in legs if not leg["valid"]]
        self.assertTrue(any("irq 143" in m for leg in bad for m in leg["mismatches"]))
        self.assertFalse(any("governor" in m for leg in bad for m in leg["mismatches"]))

    def test_a_rung_with_no_valid_legs_is_never_reported_as_all_zero(self):
        legs, _ = run(FakeHost(bugs=["live_no_sib"]))   # every L2 leg invalid, every L2 xrun count is 0
        s = la.summarize(legs)["L2"]
        self.assertEqual((s["valid"], s["xruns"]), (0, []))
        self.assertFalse(s["all_zero"])


class Summary(unittest.TestCase):
    def test_per_rung_xruns_and_the_zero_verdict(self):
        host = FakeHost(xruns={"L0": 30, "L1": 20, "L2": 0})
        legs, _ = run(host)
        s = la.summarize(legs)
        self.assertEqual(s["L0"]["xruns"], [30, 30])
        self.assertEqual(s["L1"]["xruns"], [20, 20, 20, 20])
        self.assertEqual(s["L2"]["xruns"], [0, 0, 0, 0])
        self.assertTrue(s["L2"]["all_zero"])
        self.assertFalse(s["L1"]["all_zero"])

    def test_one_xrun_or_one_alsa_error_breaks_all_zero(self):
        host = FakeHost(xruns={"L2": 0})
        legs, _ = run(host)
        legs[2]["xruns"] = 1
        self.assertFalse(la.summarize(legs)["L2"]["all_zero"])
        legs[2]["xruns"] = 0
        legs[2]["alsa_err_delta"] = 3
        self.assertFalse(la.summarize(legs)["L2"]["all_zero"])


class Parsing(unittest.TestCase):
    def test_xrunc_output(self):
        self.assertEqual(la.parse_xrunc("bufsize=128 rate=48000\nxruns=3 in 60 s\n"), (128, 48000, 3))

    def test_xrunc_output_without_a_result_line_is_an_error(self):
        with self.assertRaises(ValueError):
            la.parse_xrunc("bufsize=128 rate=48000\n")
        with self.assertRaises(ValueError):
            la.parse_xrunc("no jack server\n")

    PWTOP = ("S   ID  QUANT   RATE    WAIT    BUSY   W/Q   B/Q  ERR FORMAT NAME\n"
             "R   45    128  48000  10.1us   5.0us  0.00  0.00    2 S16LE alsa_output.usb-X.analog-stereo\n"
             "R   46    128  48000  10.1us   5.0us  0.00  0.00    0 S16LE alsa_input.usb-X.mono-fallback\n"
             "R   99    128  48000  10.1us   5.0us  0.00  0.00    7 S16LE xrunc\n"
             "S   ID  QUANT   RATE    WAIT    BUSY   W/Q   B/Q  ERR FORMAT NAME\n"
             "R   45    128  48000  10.1us   5.0us  0.00  0.00    5 S16LE alsa_output.usb-X.analog-stereo\n"
             "R   46    128  48000  10.1us   5.0us  0.00  0.00    1 S16LE alsa_input.usb-X.mono-fallback\n")

    def test_alsa_err_total_uses_the_last_row_of_each_alsa_node_only(self):
        self.assertEqual(la.alsa_err_total(self.PWTOP), (6, 2))   # (sum of ERR, nodes seen)

    def test_no_alsa_nodes_means_no_evidence(self):
        self.assertEqual(la.alsa_err_total("R 1 128 48000 1us 1us 0 0 0 S16LE other\n")[1], 0)


class Topology(unittest.TestCase):
    def test_p_cores_are_the_max_capacity_cpus(self):
        with tempfile.TemporaryDirectory() as td:
            for c, cap in enumerate([485, 485, 485, 485, 1024, 1024, 1024, 1024]):
                d = Path(td) / f"cpu{c}"
                d.mkdir()
                (d / "cpu_capacity").write_text(f"{cap}\n")
            t = la.detect_topology(td)
        self.assertEqual((t.p, t.e, t.all), ("4-7", "0-3", "0-7"))

    def test_uniform_topology_is_refused(self):
        with tempfile.TemporaryDirectory() as td:
            for c in range(4):
                d = Path(td) / f"cpu{c}"
                d.mkdir()
                (d / "cpu_capacity").write_text("1024\n")
            with self.assertRaises(ValueError):
                la.detect_topology(td)


class FileRestore(unittest.TestCase):
    def test_removed_and_changed_files_are_restored_and_new_ones_removed(self):
        before = {"/etc/a": ("644", "x"), "/etc/b": ("644", "y"), "/etc/c": ("600", "z")}
        after = {"/etc/b": ("644", "CHANGED"), "/etc/c": ("600", "z"), "/etc/new": ("644", "n")}
        restore, remove = la.diff_files(before, after)
        self.assertEqual(sorted(restore), ["/etc/a", "/etc/b"])
        self.assertEqual(remove, ["/etc/new"])

    def test_a_mode_change_alone_is_restored(self):
        restore, remove = la.diff_files({"/etc/a": ("644", "x")}, {"/etc/a": ("600", "x")})
        self.assertEqual((restore, remove), (["/etc/a"], []))

    def test_identical_trees_need_nothing(self):
        t = {"/etc/a": ("644", "x")}
        self.assertEqual(la.diff_files(t, dict(t)), ([], []))


class FakeRun:
    """Stands in for subprocess.run: records every command, answers from a table."""

    def __init__(self, files=None, pwtop=None, xrunc="bufsize=128 rate=48000\nxruns=2 in 60 s\n"):
        self.calls, self.files, self.xrunc = [], files or {}, xrunc
        self.pwtop = list(pwtop or [])

    def __call__(self, cmd, **kw):
        from types import SimpleNamespace
        self.calls.append((cmd, kw))
        out = ""
        c = [x for x in cmd if x not in ("sudo", "-n")]
        if c[:2] == ["id", "-u"]:
            out = "1000\n"
        elif c[0] == "pgrep":
            out = "4242\n"
        elif c[:3] == ["systemctl", "--user", "show"]:   # abba-load-N -> pid 4242+N, anything else -> 4242
            unit = c[-1]
            out = f"{4242 + int(unit.rsplit('-', 1)[1]) if unit.startswith('abba-load-') else 4242}\n"
        elif c[0] == "pw-top":
            out = self.pwtop.pop(0)
        elif c[0] == "pw-jack":
            out = self.xrunc
        elif c[0] == "find":
            out = "\0".join(self.files) + "\0" if self.files else ""
        elif c[0] == "stat":
            out = self.files[c[-1]][0] + "\n"
        elif c[0] == "cat":
            out = self.files[c[-1]][1]
        return SimpleNamespace(stdout=out, returncode=0)

    def cmds(self):
        return [c for c, _ in self.calls]


def mk_tree(td):
    root = Path(td)
    for c, cap in enumerate([485] * 4 + [1024] * 4):
        d = root / "cpu" / f"cpu{c}"
        (d / "cpufreq").mkdir(parents=True)
        (d / "cpu_capacity").write_text(f"{cap}\n")
        (d / "cpufreq" / "scaling_governor").write_text("schedutil\n")
    (root / "proc").mkdir()
    (root / "proc" / "interrupts").write_text(
        "           CPU0\n 143:  1 xhci-hcd:usb7\n 181: 2 snd_usb\n 190: 3 nvme0q1\n  FIQ: x\n")
    for i, a in (("143", "4-7"), ("181", "4-7"), ("190", "0-7")):
        (root / "proc" / "irq" / i).mkdir(parents=True)
        (root / "proc" / "irq" / i / "smp_affinity_list").write_text(a + "\n")
    (root / "proc" / "sys" / "vm").mkdir(parents=True)
    (root / "proc" / "sys" / "vm" / "swappiness").write_text("60\n")
    (root / "proc" / "sys" / "fs" / "inotify").mkdir(parents=True)
    (root / "proc" / "sys" / "fs" / "inotify" / "max_user_watches").write_text("65536\n")
    for pid, cpus in ((4242, "4-7"), (4243, "0-3")):
        (root / "proc" / str(pid)).mkdir()
        (root / "proc" / str(pid) / "status").write_text(f"Name:\tx\nCpus_allowed_list:\t{cpus}\n")
    u = root / "cg" / "user.slice" / "user-1000.slice" / "user@1000.service"
    (u / "audio.slice" / "audio-rt.slice").mkdir(parents=True)
    (u / "audio.slice" / "audio-rt.slice" / "cpuset.cpus").write_text("4-7\n")
    for sib in SIBS:
        d = u / "app.slice" / sib if sib == "app-graphical.slice" else u / sib
        d.mkdir(parents=True, exist_ok=True)
        (d / "cpuset.cpus").write_text("\n")
        (d / "cpuset.cpus.effective").write_text("0-7\n")
    return root


def real_host(root, run, state_dir=None):
    return la.RealHost("/opt/omarchy-studio", "/opt/xrunc", "josh", sys_cpu=str(root / "cpu"),
                       proc=str(root / "proc"), cg=str(root / "cg"),
                       state_dir=str(state_dir or root / "state"), run=run, sleep=lambda s: None)


class RealHostTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.root = mk_tree(self.td.name)

    def tearDown(self):
        self.td.cleanup()

    def test_observe_reads_every_knob_from_the_tree(self):
        o = real_host(self.root, FakeRun()).observe()
        self.assertEqual(o["gov"], {c: "schedutil" for c in range(8)})
        self.assertEqual(o["irq"], {"143": "4-7", "181": "4-7"})   # the nvme IRQ is not an audio IRQ
        self.assertEqual((o["rt"], o["pw"]), ("4-7", "4-7"))
        self.assertEqual(o["sib"], {s: "0-7" for s in SIBS})
        self.assertEqual(o["sysctl"], {"vm.swappiness": "60", "fs.inotify.max_user_watches": "65536"})

    def test_a_sibling_nested_under_app_slice_is_found_by_its_effective_cpuset(self):
        eff = self.root / "cg" / "user.slice" / "user-1000.slice" / "user@1000.service" / "app.slice" / "app-graphical.slice"
        (eff / "cpuset.cpus.effective").write_text("0-3\n")
        o = real_host(self.root, FakeRun()).observe()
        self.assertEqual(o["sib"]["app-graphical.slice"], "0-3")
        self.assertEqual(o["sib"]["session.slice"], "0-7")

    def test_a_sibling_cgroup_that_does_not_exist_reads_as_empty_not_as_unconfined(self):
        import shutil
        u = self.root / "cg" / "user.slice" / "user-1000.slice" / "user@1000.service"
        shutil.rmtree(u / "background.slice")
        self.assertEqual(real_host(self.root, FakeRun()).observe()["sib"]["background.slice"], "")

    def test_the_load_is_started_in_app_slice_one_unit_per_spinner_and_stopped_by_name(self):
        run = FakeRun()
        host = real_host(self.root, run)
        host.start_load(3)
        host.stop_load()
        c = run.cmds()
        starts = [x for x in c if x[:1] == ["systemd-run"]]
        self.assertEqual(len(starts), 3)
        for i, cmd in enumerate(starts):
            self.assertIn("--user", cmd)
            self.assertIn(f"--unit=abba-load-{i}", cmd)
            self.assertIn("--slice=app.slice", cmd)
            self.assertEqual(cmd[-1], "yes")
        stop = [x for x in c if x[:3] == ["systemctl", "--user", "stop"]][-1]
        self.assertEqual(stop[3:], ["abba-load-0", "abba-load-1", "abba-load-2"])

    def test_observe_reports_each_spinners_allowed_cpus_while_the_load_runs(self):
        run = FakeRun()
        host = real_host(self.root, run)
        self.assertIsNone(host.observe()["load"])
        host.start_load(2)
        o = host.observe()
        self.assertEqual(o["load"], ["4-7", "0-3"])   # each unit is read through its own MainPID
        host.stop_load()
        self.assertIsNone(host.observe()["load"])

    def test_topology_comes_from_cpu_capacity(self):
        self.assertEqual(real_host(self.root, FakeRun()).topo, la.Topology("4-7", "0-3", "0-7"))

    def test_cli_runs_as_root_but_names_the_desktop_user_for_the_user_manager(self):
        run = FakeRun()
        real_host(self.root, run).cli("live", "on")
        self.assertEqual(run.cmds()[-1], ["sudo", "-n", "env", "STUDIO_USER=josh", "/opt/omarchy-studio", "live", "on"])

    def test_studio_active_looks_at_the_enabled_and_live_markers(self):
        state = self.root / "state"
        host = real_host(self.root, FakeRun())
        self.assertFalse(host.studio_active())
        state.mkdir()
        (state / "live").write_text("x")
        self.assertTrue(real_host(self.root, FakeRun()).studio_active())

    def test_writes_go_through_sudo_tee_and_sysctl_w(self):
        run = FakeRun()
        host = real_host(self.root, run)
        host.write_governors("schedutil")
        host.write_irqs("0-7")
        host.write_sysctl({"vm.swappiness": "60"})
        tees = [c for c in run.cmds() if c[:3] == ["sudo", "-n", "tee"]]
        self.assertEqual(len(tees), 8 + 2)   # 8 governors + 2 audio IRQs
        self.assertTrue(any(c[-1].endswith("irq/143/smp_affinity_list") for c in tees))
        self.assertIn(["sudo", "-n", "sysctl", "-w", "vm.swappiness=60"], run.cmds())

    def test_measure_forces_the_quantum_and_returns_xruns_and_the_alsa_err_delta(self):
        top = ("S ID Q R W B WQ BQ ERR F NAME\nR 45 128 48000 1us 1us 0 0 {} S16LE alsa_output.usb-X\n")
        run = FakeRun(pwtop=[top.format(2), top.format(5)])
        m = real_host(self.root, run).measure(60)
        self.assertEqual(m, {"xruns": 2, "alsa_err_delta": 3, "bufsize": 128, "rate": 48000})
        c = run.cmds()
        self.assertIn(["pw-metadata", "-n", "settings", "0", "clock.force-quantum", "128"], c)
        self.assertIn(["pw-jack", "/opt/xrunc", "60"], c)
        names = [x[0] for x in c if x[0] in ("pw-metadata", "pw-top", "pw-jack")]
        self.assertEqual(names, ["pw-metadata", "pw-top", "pw-jack", "pw-top"])

    def test_measure_without_alsa_nodes_raises_instead_of_claiming_zero(self):
        top = "R 1 128 48000 1us 1us 0 0 0 S16LE other\n"
        with self.assertRaises(RuntimeError):
            real_host(self.root, FakeRun(pwtop=[top, top])).measure(60)

    def test_restore_stops_a_load_that_is_still_running(self):
        run = FakeRun()
        host = real_host(self.root, run)
        found = host.observe()
        found.update(files={}, force_quantum="")
        host.start_load(2)
        host.restore(found)
        stops = [c for c in run.cmds() if c[:3] == ["systemctl", "--user", "stop"]]
        self.assertEqual(stops[-1][3:], ["abba-load-0", "abba-load-1"])
        self.assertIsNone(host.observe()["load"])

    def test_restore_puts_back_a_deleted_file_and_removes_an_added_one(self):
        before = {"/etc/systemd/user/pipewire.service.d/10-omarchy-studio-rt.conf": ("644", "[Service]\nSlice=audio-rt.slice\n")}
        run = FakeRun(files={"/etc/new-omarchy-studio.conf": ("644", "x")})
        host = real_host(self.root, run)
        found = host.observe()
        found.update(files=before, force_quantum="")
        host.restore(found)
        c = run.cmds()
        tee = [x for x in c if x[:3] == ["sudo", "-n", "tee"] and x[-1].endswith("10-omarchy-studio-rt.conf")]
        self.assertEqual(len(tee), 1)
        self.assertIn(["sudo", "-n", "rm", "-f", "/etc/new-omarchy-studio.conf"], c)
        wrote = [kw["input"] for cmd, kw in run.calls if cmd[:3] == ["sudo", "-n", "tee"] and cmd[-1].endswith("rt.conf")]
        self.assertEqual(wrote, ["[Service]\nSlice=audio-rt.slice\n"])
        self.assertIn(["sudo", "-n", "chmod", "644", "/etc/systemd/user/pipewire.service.d/10-omarchy-studio-rt.conf"], c)


class Termination(unittest.TestCase):
    def test_sigterm_during_a_soak_still_tears_down_and_restores(self):
        class Killed(FakeHost):
            def measure(self, secs):
                if self.n == 3:   # a guard cap kill lands while the live tier is on
                    os.kill(os.getpid(), signal.SIGTERM)
                return super().measure(secs)
        host = Killed()
        found = host.snapshot()
        old = {s: signal.getsignal(s) for s in (signal.SIGTERM, signal.SIGHUP)}
        la.install_term_handler()
        try:
            with self.assertRaises(SystemExit) as cm:
                run(host)
        finally:
            for s, h in old.items():
                signal.signal(s, h)
        self.assertEqual(cm.exception.code, 128 + signal.SIGTERM)
        self.assertEqual((host.s["rt"], host.s["live"], host.s["on"]), ("", False, False))
        self.assertEqual(host.s["gov"], found["gov"])
        self.assertEqual(host.s["irq"], found["irq"])

    def test_sighup_is_handled_the_same_way(self):
        old = signal.getsignal(signal.SIGHUP)
        la.install_term_handler()
        try:
            with self.assertRaises(SystemExit) as cm:
                os.kill(os.getpid(), signal.SIGHUP)
        finally:
            signal.signal(signal.SIGHUP, old)
            signal.signal(signal.SIGTERM, signal.SIG_DFL)
        self.assertEqual(cm.exception.code, 128 + signal.SIGHUP)


class Entry(unittest.TestCase):
    def go(self, host):
        buf = io.StringIO()
        old = signal.getsignal(signal.SIGTERM)
        with tempfile.TemporaryDirectory() as td, mock.patch.object(la, "RealHost", lambda cli, xrunc, user: host):
            try:
                with redirect_stdout(buf):
                    rc = la.main(["--cli", "c", "--xrunc", "x", "--user", "u", "--out", td, "--settle", "0", "--load", "8"])
                installed = signal.getsignal(signal.SIGTERM) is not signal.SIG_DFL
                files = {n: (Path(td) / n).read_text() for n in os.listdir(td)}
            finally:
                signal.signal(signal.SIGTERM, old)
        return rc, buf.getvalue(), files, installed

    def test_a_clean_run_exits_zero_writes_the_legs_and_prints_each_rung(self):
        host = FakeHost()
        rc, out, files, installed = self.go(host)
        self.assertEqual(rc, 0, out)
        self.assertTrue(installed)
        self.assertIn("L2: 4/4 valid legs, xruns [0, 0, 0, 0], alsa_err [0, 0, 0, 0], all_zero=True", out)
        self.assertEqual(len(json.loads(files["legs.json"])["legs"]), 10)
        self.assertEqual(next(c for c in host.load_calls if c[0] == "start"), ("start", 8))
        self.assertEqual(files["legs.txt"].count("LEG "), 10)

    def test_a_problem_exits_one_and_is_printed(self):
        rc, out, _, _ = self.go(FakeHost(on_bug=True))
        self.assertEqual(rc, 1)
        self.assertIn("PROBLEM: leg 2 (L1) invalid", out)


if __name__ == "__main__":
    unittest.main()

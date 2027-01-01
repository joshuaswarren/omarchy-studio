"""Headless tests for tools/pipe-audio/daw_rtl.py: per-DAW loopback round-trip latency.

The tool patches jack_iodelay through a running DAW's input-monitoring path, reads
the round-trip latency, and writes a JSON receipt per DAW. These tests drive it
against a scripted fake of pw-jack, jack_lsp, jack_connect/jack_disconnect,
jack_iodelay and xrunc whose output follows the real tools' printf formats
(jack-example-tools tools/lsp.c, jack2 tests/iodelay.cpp), so the wiring, the
parsing, the link restore and the fail-closed paths all run without PipeWire, a
DAW, or a cable. The Ardour receipt test checks recorded measurements; it does
not measure live audio.

Run: python3 -m pytest -q tests/test_daw_rtl.py
"""
import importlib.util
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOL = ROOT / "tools" / "pipe-audio" / "daw_rtl.py"
_spec = importlib.util.spec_from_file_location("daw_rtl", TOOL)
daw_rtl = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(daw_rtl)
AUDIO = "32 bit float mono audio"

FAKE = r'''#!/usr/bin/env python3
# Scripted fake of the JACK tools daw_rtl.py drives. Graph state: $FAKE_DIR/links.json
# ([[src, dst], ...]); every jack_connect / jack_disconnect call is logged to calls.log.
import json, os, signal, sys, time

name = os.path.basename(sys.argv[0])
argv = sys.argv[1:]
D = os.environ["FAKE_DIR"]
AUDIO, MIDI = "32 bit float mono audio", "8 bit raw midi"
DAWS = [d for d in os.environ.get("FAKE_DAWS", "REAPER,Bitwig Studio,ardour").split(",") if d]
CAPTURE, PLAYBACK = os.environ.get("FAKE_HW", "system:capture_1,system:playback_1").split(",")

def load():
    try:
        with open(D + "/links.json") as f:
            return [tuple(l) for l in json.load(f)]
    except FileNotFoundError:
        return []

def save(links):  # atomic: the iodelay fake polls this file while the tools rewrite it
    tmp = D + "/links.%d.tmp" % os.getpid()
    with open(tmp, "w") as f:
        json.dump([list(l) for l in links], f)
    os.replace(tmp, D + "/links.json")

def ports():
    p = {CAPTURE: ("output", AUDIO, 48), PLAYBACK: ("input", AUDIO, 32)}
    if os.environ.get("FAKE_NOISE"):  # a second source the session manager also linked to the new client
        p["alsa_input.usb-Webcam.analog-stereo:capture_1"] = ("output", AUDIO, 0)
    for daw in DAWS:
        p[daw + ":MIDI-input"] = ("input", MIDI, 0)  # sorts before input_1: only the type filter keeps it out
        p[daw + ":input_1"] = ("input", AUDIO, 48)
        if daw != os.environ.get("FAKE_NO_OUTPUT"):
            p[daw + ":output_1"] = ("output", AUDIO, 32)
    if os.path.exists(D + "/iodelay.running") or os.environ.get("FAKE_IODELAY_UP"):
        p["jack_delay:out"] = ("output", AUDIO, 0)
        p["jack_delay:in"] = ("input", AUDIO, 0)
    return p

if name == "pw-jack":
    os.execvp(argv[0], argv)

if name == "jack_lsp":
    if os.environ.get("FAKE_NO_SERVER"):
        sys.exit("Error: cannot connect to JACK, server is not running.")
    flags = "".join(a[1:] for a in argv if a.startswith("-"))
    filters = [a for a in argv if not a.startswith("-")]
    p, links = ports(), load()
    for port in sorted(p):
        if not all(s in port for s in filters):
            continue
        print(port)
        if "c" in flags:
            for a, b in links:
                if a == port: print("   " + b)
                elif b == port: print("   " + a)
        if "L" in flags:
            print("\ttotal latency = %d frames" % p[port][2])
        if "p" in flags:
            props = [p[port][0]] + (["physical", "terminal"] if port in (CAPTURE, PLAYBACK) else [])
            print("\tproperties: " + "".join(x + "," for x in props))  # lsp.c: printf ("\tproperties: ")
        if "t" in flags:
            print("\t" + p[port][1])
    if os.environ.get("FAKE_LATE_AUTOLINK") and "jack_delay:out" in p:
        n = int(open(D + "/late.count").read()) if os.path.exists(D + "/late.count") else 0
        with open(D + "/late.count", "w") as f:
            f.write(str(n + 1))
        if n == 1:  # the tool's snapshot is its second listing: the session manager's links land right after it
            save(load() + [("jack_delay:out", PLAYBACK), (CAPTURE, "jack_delay:in"), (CAPTURE, DAWS[0] + ":input_1")])
    sys.exit(0)

if name in ("jack_connect", "jack_disconnect"):
    p, a, b = ports(), argv[-2], argv[-1]
    with open(D + "/calls.log", "a") as f:
        f.write(name + " " + a + " " + b + "\n")
    if a not in p or b not in p:
        sys.exit("ERROR %s not a valid port" % (a if a not in p else b))
    if p[a][0] == p[b][0] or p[a][1] != p[b][1]:
        sys.exit("arguments must include 1 input port and 1 output port")
    src, dst = (a, b) if p[a][0] == "output" else (b, a)
    if name == "jack_connect" and dst == "jack_delay:in" and os.environ.get("FAKE_SLOW_CONNECT"):
        time.sleep(1.5)  # a tool call that takes a while: where an interrupt lands in the tests
    links = load()
    if name == "jack_connect":
        if (src, dst) in links:
            sys.exit("cannot connect client, already connected?")
        save(links + [(src, dst)])
    else:
        if os.environ.get("FAKE_REFUSE_DISCONNECT") in (src, dst) or (src, dst) not in links:
            sys.exit("cannot disconnect client, already disconnected?")
        save([l for l in links if l != (src, dst)])
    sys.exit(0)

if name == "jack_iodelay":
    def purge():  # a client's links go with its ports
        if os.path.exists(D + "/iodelay.running"):
            os.remove(D + "/iodelay.running")
            save([l for l in load() if l[0] != "jack_delay:out" and l[1] != "jack_delay:in"])
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    if os.path.exists(D + "/late.count"):
        os.remove(D + "/late.count")
    if os.environ.get("FAKE_AUTOLINK", "1") == "1" and not os.environ.get("FAKE_LATE_AUTOLINK"):
        save(load() + [("jack_delay:out", PLAYBACK)])  # WirePlumber links a new client's output to the default sink
    if os.environ.get("FAKE_NOISE"):
        save(load() + [("alsa_input.usb-Webcam.analog-stereo:capture_1", "jack_delay:in")])
    time.sleep(float(os.environ.get("FAKE_IODELAY_DELAY", "0")))  # a slow client registers its ports late
    open(D + "/iodelay.running", "w").close()  # ports up, their session-manager links already in place
    rtl = [float(v) for v in os.environ.get("FAKE_RTL", "136.327,213.500,187.250").split(",")]
    passing = [d for d in DAWS if d in os.environ.get("FAKE_PASS", ",".join(DAWS)).split(",")]
    suspect = os.environ.get("FAKE_SUSPECT", "").split(",")
    n = 0  # FAKE_RUN_STEP moves each later pass' reading, as a second pass on a warm DAW would
    if os.path.exists(D + "/starts"):
        n = int(open(D + "/starts").read())
    open(D + "/starts", "w").write(str(n + 1))
    t0 = time.time()
    try:
        while True:
            links = load()
            outs = [b for a, b in links if a == "jack_delay:out"]
            feeds = [b for b in outs if b.endswith(":input_1")]
            frames = None
            for dst in feeds:
                if (dst.split(":")[0] + ":output_1", PLAYBACK) in links and (CAPTURE, "jack_delay:in") in links \
                        and dst.split(":")[0] in passing and time.time() - t0 > 0.6:  # the real tool needs seconds to lock
                    frames = rtl[DAWS.index(dst.split(":")[0])] + float(os.environ.get("FAKE_RUN_STEP", "0")) * n
            if frames is None:
                print("Signal below threshold...", flush=True)
            else:
                # tests/iodelay.cpp: reading, extra loopback, the -I/-O hint, then " ??" when the fit is poor:
                # a shortcut past the DAW, or a second feed into its input (the DAW's own delayed output).
                line = "%10.3f frames %10.3f ms total roundtrip latency\n\textra loopback latency: %u frames" \
                       "\n\tuse %u for the backend arguments -I and -O" % (frames, frames * 1000 / 48000, 17, 17)
                ins = [a for a, b in links if b == "jack_delay:in"]
                if len(outs) > len(feeds) or len(ins) > 1 or any(b == feeds[0] and a != "jack_delay:out" for a, b in links) \
                        or feeds[0].split(":")[0] in suspect:
                    line += " ??"
                print(line, flush=True)
            time.sleep(0.05)
    finally:
        purge()

if name == "xrunc":
    print("bufsize=%s rate=%s" % (os.environ.get("FAKE_BUFSIZE", "64"), os.environ.get("FAKE_RATE", "48000")), flush=True)
    time.sleep(int(argv[0]))
    print("xruns=%s in %s s" % (os.environ.get("FAKE_XRUNS", "0"), argv[0]))
    sys.exit(int(os.environ.get("FAKE_XRUNC_RC", "0")))

if name == "pw-metadata":
    for k, v in (("clock.force-quantum", "0"), ("clock.quantum", os.environ.get("FAKE_QUANTUM", "64")), ("clock.rate", "48000")):
        print("update: id:0 key:'%s' value:'%s' type:''" % (k, v))
    sys.exit(0)

if name in ("pipewire", "wireplumber"):
    print(name)
    print("Compiled with lib%s 1.2.7" % name)
    print("Linked with lib%s 1.2.7" % name)
    sys.exit(0)

sys.exit("fake: unexpected tool " + name)
'''

TOOLS = ("pw-jack", "jack_lsp", "jack_connect", "jack_disconnect", "jack_iodelay", "xrunc",
         "pw-metadata", "pipewire", "wireplumber")
# tools/lsp.c, `jack_lsp -cptL`, written out once by hand so the parser is pinned to the source and not to the
# fake's generator: the properties line is tab-indented, the connections are three-space-indented.
LISTING = (
    "system:capture_1\n"
    "   REAPER:input_1\n"
    "\ttotal latency = 0 frames\n"
    "\tproperties: output,physical,terminal,\n"
    "\t32 bit float mono audio\n"
    "REAPER:input_1\n"
    "   system:capture_1\n"
    "\ttotal latency = 48 frames\n"
    "\tproperties: input,\n"
    "\t32 bit float mono audio\n"
    "REAPER:MIDI-input\n"
    "\ttotal latency = 0 frames\n"
    "\tproperties: input,\n"
    "\t8 bit raw midi\n"
)
PARSED = {
    "system:capture_1": {"dir": "output", "type": AUDIO, "total": 0, "physical": True, "links": ["REAPER:input_1"]},
    "REAPER:input_1": {"dir": "input", "type": AUDIO, "total": 48, "physical": False, "links": ["system:capture_1"]},
    "REAPER:MIDI-input": {"dir": "input", "type": "8 bit raw midi", "total": 0, "physical": False, "links": []},
}
CAPTURE, PLAYBACK = "system:capture_1", "system:playback_1"


def loop(client):
    """The wired loop for a DAW as `jack_lsp -c` lists it: each key port and what it is linked to."""
    return {"jack_delay:out": [f"{client}:input_1"], f"{client}:output_1": [PLAYBACK], "jack_delay:in": [CAPTURE]}


class DawRtl(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.dir = Path(self.td.name)
        self.bin, self.state, self.out = self.dir / "bin", self.dir / "state", self.dir / "out"
        for d in (self.bin, self.state):
            d.mkdir()
        fake = self.bin / "fake.py"
        fake.write_text(FAKE)
        fake.chmod(0o755)
        for n in TOOLS:
            (self.bin / n).symlink_to("fake.py")
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("FAKE_")}
        self.env.update(FAKE_DIR=str(self.state), PATH=f"{self.bin}:{os.environ['PATH']}", XRUNC=str(self.bin / "xrunc"))

    def tearDown(self):
        self.td.cleanup()

    def run_tool(self, *args, **extra_env):
        """The tool with the fake bin first on PATH; extra_env names FAKE_* knobs of the fake."""
        env = dict(self.env, **extra_env)
        return subprocess.run([sys.executable, str(TOOL), "--out", str(self.out), "--secs", "5", "--runs", "1", *args],
                              capture_output=True, text=True, env=env, timeout=90, check=False)

    def link(self, *links):
        (self.state / "links.json").write_text(json.dumps([list(l) for l in links]))

    def links(self):
        f = self.state / "links.json"
        return sorted(json.loads(f.read_text())) if f.exists() else []

    def calls(self):
        f = self.state / "calls.log"
        return [l.split() for l in f.read_text().splitlines()] if f.exists() else []

    def receipt(self, daw):
        files = list(self.out.glob(f"*-{daw}-rtl.json"))
        self.assertEqual(len(files), 1, f"exactly one receipt for {daw}, got {[f.name for f in files]}")
        return json.loads(files[0].read_text())

    def test_the_parser_is_pinned_to_jack_lsp_source_not_to_the_fake(self):
        g = daw_rtl.parse_lsp(LISTING)
        self.assertEqual(g, PARSED)
        self.assertEqual(daw_rtl.links(g), {("system:capture_1", "REAPER:input_1")})
        self.assertEqual(daw_rtl.daw_ports(g, "reaper"), ("REAPER:input_1", None), "MIDI and one-directional clients do not count")

    def test_a_daw_with_inputs_but_no_outputs_is_reported_not_crashed(self):
        r = self.run_tool("ardour", FAKE_NO_OUTPUT="ardour")
        self.assertEqual(r.returncode, 1, r.stderr + r.stdout)
        rec = self.receipt("ardour")
        self.assertEqual((rec["status"], rec["in_port"], rec["out_port"], rec["runs"], rec["rtl_ms"], rec["gate"]),
                         ("daw_ports_incomplete", "ardour:input_1", None, [], None, None))

    def test_a_foreign_jack_iodelay_is_refused_and_left_alone(self):
        self.link(("jack_delay:out", PLAYBACK))
        r = self.run_tool("reaper", FAKE_IODELAY_UP="1")
        self.assertEqual(r.returncode, 2)
        self.assertIn("another jack_iodelay is running", r.stderr)
        self.assertEqual(self.links(), [["jack_delay:out", PLAYBACK]])
        self.assertFalse(self.out.exists() and list(self.out.iterdir()))

    def test_measures_each_running_daw_through_its_own_monitoring_path(self):
        r = self.run_tool(FAKE_RTL="136.327,213.500,187.250")
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        want = {"reaper": ("REAPER", 136.327, 2.84), "bitwig": ("Bitwig Studio", 213.5, 4.448),
                "ardour": ("ardour", 187.25, 3.901)}
        for daw, (client, frames, ms) in want.items():
            rec = self.receipt(daw)
            self.assertEqual(rec["status"], "ok", daw)
            self.assertEqual((rec["in_port"], rec["out_port"]), (f"{client}:input_1", f"{client}:output_1"))
            self.assertEqual((rec["rtl_frames"], rec["rtl_ms"]), (frames, ms))
            self.assertEqual((rec["xruns"], rec["runs"][0]["bufsize"], rec["runs"][0]["rate"]), (0, 64, 48000))
            self.assertEqual(rec["runs"][0]["extra_loopback_frames"], 17)
            # JACK's own accounting of the path, next to the measured loop: capture 48 + playback 32 frames.
            self.assertEqual(rec["reported"], {"in_port_frames": 48, "out_port_frames": 32, "sum_frames": 80, "sum_ms": 80 * 1000 / 48000})
            self.assertEqual(rec["wired"], loop(client))
            self.assertEqual(rec["loop"], {"capture": CAPTURE, "playback": PLAYBACK})
            self.assertNotIn("iodelay_output", rec["runs"][0], "a clean pass needs no raw text")
            self.assertGreater(len(rec["runs"][0]["samples_ms"]), 5, "every reading of the pass is kept")
            self.assertTrue(rec["gate"]["verdict"].startswith("PASS A2.3 runs=1 worst="), rec["gate"])
            self.assertEqual((rec["env"]["quantum"], rec["env"]["pipewire"], rec["env"]["wireplumber"]), ("64", "1.2.7", "1.2.7"))
            self.assertTrue(rec["commit"] == "unknown" or len(rec["commit"]) == 40, rec["commit"])
            self.assertEqual(rec["command"][:2], ["daw_rtl.py", "--out"])
        self.assertEqual(self.links(), [], "nothing it wired is left behind")

    def test_a_session_manager_link_that_lands_after_the_snapshot_does_not_fail_the_pass(self):
        # The links land after the tool's snapshot of the graph (its first listing once the ports are up): the
        # cable feed is then "already connected" when the tool connects it, and the default-sink shortcut and
        # a new monitor feed are swept after the wiring, before the reading. The monitor feed is put back
        # afterwards like any link the tool removed.
        r = self.run_tool("reaper", FAKE_LATE_AUTOLINK="1")
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        rec = self.receipt("reaper")
        self.assertEqual((rec["status"], rec["runs"][0]["wiring_failed"], rec["rtl_ms"]), ("ok", [], 2.84))
        self.assertEqual(rec["wired"], {"jack_delay:out": ["REAPER:input_1"], "REAPER:output_1": [PLAYBACK],
                                        "jack_delay:in": [CAPTURE]})
        self.assertEqual((rec["restored"], rec["undone"]), ([["system:capture_1", "REAPER:input_1"]],
                                                            [["REAPER:output_1", PLAYBACK]]))
        self.assertEqual(self.links(), [[CAPTURE, "REAPER:input_1"]])
        calls = self.calls()
        wired_at = calls.index(["jack_connect", "jack_delay:out", "REAPER:input_1"])
        for late_link in (("jack_delay:out", PLAYBACK), (CAPTURE, "REAPER:input_1")):
            self.assertGreater(calls.index(["jack_disconnect", *late_link]), wired_at, f"{late_link} is swept after the wiring")

    def test_breaks_the_feedback_shortcut_and_noise_links_then_restores_the_graph(self):
        # WirePlumber's live-monitor link: left in place it feeds the DAW its own delayed output.
        self.link((CAPTURE, "REAPER:input_1"))
        noise = "alsa_input.usb-Webcam.analog-stereo:capture_1"
        r = self.run_tool("reaper", FAKE_NOISE="1")
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        rec = self.receipt("reaper")
        self.assertEqual(rec["status"], "ok", "a leftover shortcut, feedback or noise link flags the reading")
        self.assertIn(["jack_disconnect", noise, "jack_delay:in"], self.calls())
        self.assertEqual(rec["restored"], [[CAPTURE, "REAPER:input_1"]])
        self.assertEqual(rec["undone"], [["REAPER:output_1", PLAYBACK]])
        self.assertEqual(self.links(), [[CAPTURE, "REAPER:input_1"]])
        connects = [c for c in self.calls() if c[0] == "jack_connect"]
        for link in (("jack_delay:out", "REAPER:input_1"), ("REAPER:output_1", PLAYBACK), (CAPTURE, "jack_delay:in")):
            self.assertIn(["jack_connect", *link], connects, link)
        self.assertIn(["jack_disconnect", "jack_delay:out", PLAYBACK], self.calls())

    def test_under_pw_jack_it_waits_for_the_ports_and_loops_through_the_first_physical_ones(self):
        # pw-jack names hardware ports after the node; there is no system: alias (loopback.sh hit the same).
        # A new client registers its ports a moment after it starts: the tool has to wait for them.
        hw = {"capture": "alsa_input.usb-Focusrite_Test.analog-stereo:capture_1",
              "playback": "alsa_output.usb-Focusrite_Test.analog-stereo:playback_1"}
        r = self.run_tool("reaper", FAKE_HW=hw["capture"] + "," + hw["playback"], FAKE_IODELAY_DELAY="0.4")
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        rec = self.receipt("reaper")
        self.assertEqual((rec["status"], rec["loop"]), ("ok", hw))
        self.assertEqual(rec["wired"], {"jack_delay:out": ["REAPER:input_1"], "REAPER:output_1": [hw["playback"]],
                                        "jack_delay:in": [hw["capture"]]})
        self.assertIn(f"no system:capture_1 in the graph, looping through {hw['capture']}", r.stderr)

    def test_a_named_port_that_is_not_in_the_graph_is_refused(self):
        r = self.run_tool("reaper", "--port-in", "system:capture_9")
        self.assertEqual(r.returncode, 2)
        self.assertIn("system:capture_9 is not a JACK port", r.stderr)
        self.assertFalse(self.out.exists() and list(self.out.iterdir()))

    def test_a_daw_that_does_not_pass_audio_is_reported_not_invented(self):
        r = self.run_tool("ardour", FAKE_PASS="REAPER")
        self.assertEqual(r.returncode, 1)
        rec = self.receipt("ardour")
        self.assertEqual((rec["status"], rec["rtl_ms"], rec["rtl_frames"], rec["xruns"]), ("no_reading", None, None, None))
        self.assertEqual((rec["runs"][0]["samples_ms"], rec["runs"][0]["iodelay_output"].splitlines()[0]),
                         ([], "Signal below threshold..."))
        self.assertIn("violations: run=1 status=no_reading", rec["gate"]["verdict"])

    def test_a_daw_that_is_not_running_is_reported_with_nulls(self):
        r = self.run_tool("Bitwig", FAKE_DAWS="REAPER")  # the key is matched without case, as the client name is
        self.assertEqual(r.returncode, 1)
        rec = self.receipt("bitwig")
        self.assertEqual((rec["status"], rec["in_port"], rec["out_port"], rec["runs"], rec["rtl_ms"], rec["xruns"], rec["gate"]),
                         ("daw_not_running", None, None, [], None, None, None))
        self.assertFalse(list(self.out.glob("*.results.txt")), "no rows, so no gate to score")

    def test_a_reading_the_tool_flags_is_suspect(self):
        r = self.run_tool("ardour", FAKE_SUSPECT="ardour")
        self.assertEqual(r.returncode, 1)
        rec = self.receipt("ardour")
        self.assertEqual((rec["status"], rec["rtl_ms"]), ("suspect", None))
        self.assertEqual((rec["runs"][0]["flags"], rec["runs"][0]["ms"]), (["??"], 3.901))

    def test_without_a_finished_xrun_count_nothing_passes(self):
        # No counter at all, and a counter that dies before printing its count: both leave xruns unknown.
        for knobs in ({"XRUNC": str(self.dir / "missing-xrunc")}, {"FAKE_XRUNC_RC": "1"}):
            with self.subTest(knobs):
                self.link()
                r = self.run_tool("reaper", **knobs)
                self.assertEqual(r.returncode, 1)
                rec = self.receipt("reaper")
                self.assertEqual((rec["status"], rec["xruns"], rec["runs"][0]["ms"]), ("no_xruns", None, 2.84))
                self.assertIn("no buf=64 rows in" if "XRUNC" in knobs else "status=no_xruns", rec["gate"]["verdict"])
                self.assertEqual(rec["runs"][0]["bufsize"], None if "XRUNC" in knobs else 64)

    def test_the_receipt_summarises_the_worst_pass_and_keeps_every_pass(self):
        r = self.run_tool("reaper", "--runs", "2", FAKE_RUN_STEP="10", FAKE_XRUNS="3")
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        rec = self.receipt("reaper")
        self.assertEqual([run["frames"] for run in rec["runs"]], [136.327, 146.327])
        self.assertEqual((rec["rtl_frames"], rec["rtl_ms"], rec["xruns"], rec["status"]), (146.327, 3.048, 6, "ok"))
        self.assertIn("FAIL A2.3 runs=2 violations: run=1 xruns=3 run=2 xruns=3", rec["gate"]["verdict"])
        self.assertEqual(rec["gate"]["exit"], 1)

    def test_the_gate_is_scored_by_gate_sh_not_copied(self):
        r = self.run_tool("reaper", FAKE_BUFSIZE="256")
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        rec = self.receipt("reaper")
        self.assertEqual(rec["status"], "ok")
        self.assertIn("no buf=64 rows in", rec["gate"]["verdict"])
        self.assertEqual(rec["gate"]["exit"], 1)
        rows = next(self.out.glob("*-reaper-rtl.results.txt"))
        self.assertEqual(rows.read_text(),
                         "reaper buf=256 run=1 secs=5 bufsize=256 | ok | 136.327 frames      2.840 ms total roundtrip latency"
                         " | extra loopback latency: 17 | xruns=0\n")
        # The same rows against a reachable bar and a lower one: the verdict is gate.sh's, not a constant.
        again = subprocess.run(["bash", str(ROOT / "benchmarks/gate.sh"), "A2.3", str(rows)],
                               capture_output=True, text=True, env=dict(os.environ, A23_BUFSIZE="256"), check=False)
        self.assertIn("PASS A2.3 runs=1 worst=2.840 ms < 6.5 ms, xruns=0", again.stdout)
        lower = subprocess.run(["bash", str(ROOT / "benchmarks/gate.sh"), "A2.3", str(rows)],
                               capture_output=True, text=True, env=dict(os.environ, A23_BUFSIZE="256", A23_LIMIT_MS="1"), check=False)
        self.assertIn("FAIL A2.3 runs=1 violations: run=1 rtl=2.840", lower.stdout)

    def test_a_link_it_cannot_remove_fails_the_run(self):
        self.link((CAPTURE, "REAPER:input_1"))
        r = self.run_tool("reaper", FAKE_REFUSE_DISCONNECT=CAPTURE)
        self.assertEqual(r.returncode, 1)
        rec = self.receipt("reaper")
        self.assertEqual((rec["status"], rec["rtl_ms"]), ("wiring_failed", None))
        self.assertEqual(rec["runs"][0]["wiring_failed"], [[CAPTURE, "REAPER:input_1"]])
        self.assertEqual(self.links(), [[CAPTURE, "REAPER:input_1"]], "the link it could not remove is left as it was")

    def test_no_jack_server_writes_no_receipt(self):
        r = self.run_tool(FAKE_NO_SERVER="1")
        self.assertEqual(r.returncode, 2)
        self.assertIn("server", r.stderr)
        self.assertFalse(self.out.exists() and list(self.out.iterdir()))

    def test_usage_errors_write_nothing(self):
        for args in (["--secs", "4"], ["--runs", "0"], ["ableton"], ["--port-in"]):
            r = self.run_tool(*args)
            self.assertEqual(r.returncode, 2, args)
            self.assertIn("usage:", r.stderr, args)
        self.assertFalse(self.out.exists() and list(self.out.iterdir()))

    def test_an_interrupted_run_still_restores_the_graph(self):
        self.link((CAPTURE, "REAPER:input_1"))
        # The cable feed's connect takes a while, so the interrupt lands between a connect and the end of the
        # wiring every time, not only when the scheduler happens to deliver it there.
        p = subprocess.Popen([sys.executable, str(TOOL), "--out", str(self.out), "--secs", "5", "--runs", "1", "reaper"],
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                             env=dict(self.env, FAKE_SLOW_CONNECT="1"))
        target = ["jack_connect", "jack_delay:out", "REAPER:input_1"]
        deadline = time.time() + 10
        while time.time() < deadline and target not in self.calls():
            time.sleep(0.05)
        self.assertLess(time.time(), deadline, "the tool never wired the loop")
        p.send_signal(signal.SIGINT)
        p.communicate(timeout=10)
        self.assertNotEqual(p.returncode, 0)
        self.assertEqual(self.links(), [[CAPTURE, "REAPER:input_1"]], "the monitor link it removed is put back")
        self.assertFalse((self.state / "iodelay.running").exists(), "jack_iodelay is not left running")
        self.assertEqual(list(self.out.glob("*.json")), [], "no half-measured receipt is written")


class ArdourLowLatencyReceipt(unittest.TestCase):
    def test_measured_software_loopback_passes_at_48khz_64_frames(self):
        prefix = ROOT / "receipts/pipe-audio/virtual-48000-64/2026-12-27-ardour-rtl"
        receipt = json.loads(prefix.with_suffix(".json").read_text())
        self.assertEqual((receipt["daw"], receipt["status"]), ("ardour", "ok"))
        self.assertEqual(receipt["loop"], {
            "capture": "TestLoop:monitor_FL", "playback": "TestLoop:playback_FL",
        })
        runs = receipt["runs"]
        self.assertEqual([run["run"] for run in runs], [1, 2, 3])
        results = prefix.with_suffix(".results.txt")
        rows = results.read_text().splitlines()
        self.assertEqual(len(rows), len(runs))
        for run, row in zip(runs, rows):
            with self.subTest(run=run["run"]):
                # The counter reports the live JACK rate/buffer, unlike env metadata defaults.
                self.assertEqual((run["rate"], run["bufsize"], run["secs"]), (48000, 64, 8))
                self.assertEqual((run["status"], run["flags"], run["xruns"]), ("ok", [], 0))
                self.assertGreater(run["ms"], 0)
                self.assertLess(run["ms"], 6.5)
                # Match each original scorer row to its JSON run, ignoring column padding.
                expected = (
                    f"ardour buf=64 run={run['run']} secs=8 bufsize=64 | ok | "
                    f"{run['frames']:.3f} frames {run['ms']:.3f} ms total roundtrip latency | "
                    f"extra loopback latency: {run['extra_loopback_frames']} | xruns=0"
                )
                self.assertEqual(" ".join(row.split()), expected)

        # Replay the numeric scorer on the original output. This verifies a
        # software-only pass, not compliance with the physical A2.3 gate.
        verdict = subprocess.run(
            ["bash", str(ROOT / "benchmarks/gate.sh"), "A2.3", str(results)],
            env=dict(os.environ, A23_BUFSIZE="64", A23_LIMIT_MS="6.5"),
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(verdict.returncode, 0, verdict.stdout + verdict.stderr)
        worst = max(run["ms"] for run in runs)
        self.assertEqual(verdict.stdout.strip(), f"PASS A2.3 runs=3 worst={worst:.3f} ms < 6.5 ms, xruns=0")


if __name__ == "__main__":
    unittest.main()

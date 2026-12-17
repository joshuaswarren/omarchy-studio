"""Headless tests for the local PipeWire and ALSA tools of omarchy-audio-mcp.

The mcp package is not a test dependency: FastMCP is only a decorator
container here, so a stub registers the tool functions. The command runner
is replaced by a recorder, so each test checks the exact argv the tool would
send to pw-metadata, wpctl, pw-cli, pw-link, pw-top, or amixer, and which
inputs are refused before any command runs. No PipeWire or ALSA is touched.

Run: python3 tests/test_audio_mcp_tools.py
"""
import os
import sys
import types
import unittest
from unittest import mock


class _FakeMCP:
    def __init__(self, *a, **k):
        self.tools = {}

    def tool(self, *a, **k):
        def deco(fn):
            self.tools[fn.__name__] = fn
            return fn
        return deco


for name in ("mcp", "mcp.server", "mcp.server.fastmcp"):
    sys.modules.setdefault(name, types.ModuleType(name))
sys.modules["mcp.server.fastmcp"].FastMCP = _FakeMCP

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "audio-mcp"))
from omarchy_audio_mcp import mixer, pipewire  # noqa: E402


class Runner:
    """Records argv and answers from a {first-two-argv-words: output} table."""

    def __init__(self, answers=None):
        self.calls = []
        self.answers = answers or {}

    def __call__(self, *argv, timeout=8):
        self.calls.append(list(argv))
        return self.answers.get(argv[0], "")


def node(serial, node_id, name, media_class="Audio/Sink", factory=None):
    props = {"object.serial": serial, "node.name": name, "media.class": media_class}
    if factory:
        props["factory.name"] = factory
    return {"id": node_id, "type": "PipeWire:Interface:Node", "info": {"props": props}}


class PipewireTools(unittest.TestCase):
    def setUp(self):
        self.pw = _FakeMCP()
        pipewire.register(self.pw)
        self.t = self.pw.tools

    def use(self, **answers):
        r = Runner(answers)
        patcher = mock.patch.object(pipewire, "run", r)
        patcher.start()
        self.addCleanup(patcher.stop)
        return r

    # -- graph -------------------------------------------------------------
    def test_graph_keeps_only_device_node_port_link(self):
        import json
        dump = [{"type": f"PipeWire:Interface:{k}"} for k in
                ("Core", "Client", "Device", "Node", "Port", "Link", "Metadata", "Module")]
        self.use(**{"pw-dump": json.dumps(dump)})
        kept = [e["type"].rsplit(":", 1)[-1] for e in self.t["pipewire_graph"]()]
        self.assertEqual(kept, ["Device", "Node", "Port", "Link"])

    # -- clock -------------------------------------------------------------
    def test_set_clock_sends_force_key_then_reads_settings_back(self):
        r = self.use(**{"pw-metadata": "settings readback"})
        out = self.t["pipewire_set_clock"]("quantum", 64)
        self.assertEqual(r.calls[0], ["pw-metadata", "-n", "settings", "0", "clock.force-quantum", "64"])
        self.assertEqual(r.calls[1], ["pw-metadata", "-n", "settings"])
        self.assertEqual(out, "settings readback")

    def test_set_clock_zero_clears_the_override(self):
        r = self.use()
        self.t["pipewire_set_clock"]("rate", 0)
        self.assertEqual(r.calls[0][-2:], ["clock.force-rate", "0"])

    def test_set_clock_bounds_are_inclusive_and_checked_before_any_command(self):
        r = self.use()
        for setting, ok_low, ok_high in (("quantum", 16, 8192), ("rate", 8000, 384000)):
            self.t["pipewire_set_clock"](setting, ok_low)
            self.t["pipewire_set_clock"](setting, ok_high)
        sent = len(r.calls)
        for setting, bad in (("quantum", 15), ("quantum", 8193), ("quantum", -1),
                             ("rate", 7999), ("rate", 384001)):
            with self.assertRaises(ValueError, msg=f"{setting}={bad}"):
                self.t["pipewire_set_clock"](setting, bad)
        with self.assertRaises(ValueError):
            self.t["pipewire_set_clock"]("clock.quantum; rm", 64)
        self.assertEqual(len(r.calls), sent)

    # -- profile and wiring ---------------------------------------------------
    def test_set_profile_validates_ids_then_reads_params_back(self):
        r = self.use()
        self.t["pipewire_set_profile"](52, 0)
        self.assertEqual(r.calls[0], ["wpctl", "set-profile", "52", "0"])
        self.assertEqual(r.calls[1], ["pw-cli", "enum-params", "52", "Profile"])
        n = len(r.calls)
        for dev, prof in ((0, 1), (-3, 1), (52, -1)):
            with self.assertRaises(ValueError):
                self.t["pipewire_set_profile"](dev, prof)
        self.assertEqual(len(r.calls), n)

    def test_wire_ports_connect_and_disconnect_argv(self):
        r = self.use()
        self.assertEqual(self.t["pipewire_wire_ports"](10, 20), "Connected")
        self.assertEqual(self.t["pipewire_wire_ports"](10, 20, connect=False), "Disconnected")
        self.assertEqual(r.calls, [["pw-link", "10", "20"], ["pw-link", "-d", "10", "20"]])
        for out_p, in_p in ((0, 5), (5, 0), (-1, 5)):
            with self.assertRaises(ValueError):
                self.t["pipewire_wire_ports"](out_p, in_p)
        self.assertEqual(len(r.calls), 2)

    # -- virtual buses -----------------------------------------------------------
    def graph_answer(self, nodes):
        import json
        return {"pw-dump": json.dumps(nodes)}

    def test_create_bus_refuses_names_that_could_inject_properties(self):
        r = self.use(**self.graph_answer([]))
        for bad in ("", "Browser", "1bus", "a b", "a } media.class = Audio/Source {", "a" * 49,
                    "bus-name", "bus\nx"):
            with self.assertRaises(ValueError, msg=repr(bad)):
                self.t["pipewire_create_bus"](bad)
        self.assertFalse([c for c in r.calls if c[0] == "pw-cli"])

    def test_create_bus_sends_one_null_sink_and_returns_the_graph(self):
        r = self.use(**self.graph_answer([]))
        self.t["pipewire_create_bus"]("a" + "b" * 47)  # 48 chars is the limit
        create = [c for c in r.calls if c[0] == "pw-cli"]
        self.assertEqual(len(create), 1)
        self.assertEqual(create[0][:3], ["pw-cli", "create-node", "adapter"])
        self.assertIn("support.null-audio-sink", create[0][3])
        self.assertIn("node.name = omarchy_studio_bus_" + "a" + "b" * 47, create[0][3])
        self.assertIn("object.linger = true", create[0][3])

    def test_create_bus_refuses_a_duplicate_name(self):
        r = self.use(**self.graph_answer([node("9", 40, "omarchy_studio_bus_browser")]))
        with self.assertRaisesRegex(ValueError, "already exists"):
            self.t["pipewire_create_bus"]("browser")
        self.assertFalse([c for c in r.calls if c[0] == "pw-cli"])

    def test_remove_bus_destroys_only_a_studio_null_sink_by_serial(self):
        studio = node("77", 61, "omarchy_studio_bus_browser", factory="support.null-audio-sink")
        r = self.use(**self.graph_answer([studio]))
        self.assertEqual(self.t["pipewire_remove_bus"](77), "Removed")
        self.assertEqual(r.calls[-1], ["pw-cli", "destroy", "61"])

    def test_remove_bus_refuses_everything_that_is_not_a_studio_bus(self):
        nodes = [
            node("5", 31, "alsa_output.usb-Focusrite", factory="api.alsa.pcm.sink"),
            node("6", 32, "omarchy_studio_bus_x", factory="adapter"),  # wrong factory
            node("7", 33, "other_null", factory="support.null-audio-sink"),  # not ours
            {"id": 34, "type": "PipeWire:Interface:Port",
             "info": {"props": {"object.serial": "8", "node.name": "omarchy_studio_bus_x",
                                "factory.name": "support.null-audio-sink"}}},  # a port
        ]
        r = self.use(**self.graph_answer(nodes))
        for serial in (5, 6, 7, 8, 999):
            with self.assertRaises(ValueError, msg=f"serial {serial}"):
                self.t["pipewire_remove_bus"](serial)
        self.assertFalse([c for c in r.calls if c[0] == "pw-cli"])

    # -- xrun counters --------------------------------------------------------------
    # Synthetic pw-top -b -n 2 output (two snapshots); the header spacing and
    # column order follow the parser, which counts ERR as the 9th column.
    PWTOP = (
        "S   ID  QUANT   RATE    WAIT    BUSY   W/Q   B/Q  ERR FORMAT           NAME\n"
        "R   41     64  48000   1.0us   2.0us  0.00  0.00    9 S32LE 2 48000    alsa_output.usb\n"
        "S   ID  QUANT   RATE    WAIT    BUSY   W/Q   B/Q  ERR FORMAT           NAME\n"
        "R   41     64  48000   1.0us   2.0us  0.00  0.00   12 S32LE 2 48000    alsa_output.usb\n"
        "R   42     64  48000   1.0us   2.0us  0.00  0.00    0 S32LE 2 48000    alsa_input.usb\n"
        "S   43      0      0    0.0ns   0.0ns  ???   ???    x                  not-a-number\n"
        "short row\n"
    )

    def test_xrun_counters_read_only_the_last_snapshot_and_skip_bad_rows(self):
        self.use(**{"pw-top": self.PWTOP})
        counters = self.t["pipewire_xrun_counters"]()
        self.assertEqual([(c["id"], c["errors"]) for c in counters], [(41, 12), (42, 0)])
        self.assertTrue(counters[0]["format_and_name"].endswith("alsa_output.usb"))

    def test_xrun_counters_empty_output_is_an_empty_list(self):
        self.use(**{"pw-top": ""})
        self.assertEqual(self.t["pipewire_xrun_counters"](), [])

    # -- measure: refusals before any capture ----------------------------------------
    def test_measure_refuses_bad_inputs_before_recording(self):
        graph = self.graph_answer([node("31", 70, "mix", "Audio/Sink"),
                                   node("32", 71, "cam", "Video/Source")])
        r = self.use(**graph)
        with mock.patch.object(pipewire.subprocess, "run") as sub:
            for serial, secs in ((0, 4), (-2, 4), (31, 1), (31, 16)):
                with self.assertRaises(ValueError, msg=f"{serial},{secs}"):
                    self.t["pipewire_measure"](serial, secs)
            with self.assertRaises(ValueError):  # unknown serial
                self.t["pipewire_measure"](999, 4)
            with self.assertRaises(ValueError):  # not an audio node
                self.t["pipewire_measure"](32, 4)
            sub.assert_not_called()
        self.assertFalse([c for c in r.calls if c[0] in ("ffprobe", "ffmpeg")])


class MixerTools(unittest.TestCase):
    def setUp(self):
        self.mx = _FakeMCP()
        mixer.register(self.mx)
        self.r = Runner({"amixer": "readback"})
        patcher = mock.patch.object(mixer, "run", self.r)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_controls_lists_one_card(self):
        self.assertEqual(self.mx.tools["alsa_mixer_controls"]("USB"), "readback")
        self.assertEqual(self.r.calls, [["amixer", "-c", "USB", "contents"]])

    def test_set_writes_by_numid_then_reads_that_control_back(self):
        out = self.mx.tools["alsa_mixer_set"]("USB", 7, "on")
        self.assertEqual(self.r.calls, [["amixer", "-c", "USB", "cset", "numid=7", "on"],
                                        ["amixer", "-c", "USB", "cget", "numid=7"]])
        self.assertEqual(out, "readback")

    def test_set_refuses_bad_numid_or_value_before_any_write(self):
        for numid, value in ((0, "on"), (-4, "on"), (7, ""), (7, "-r"), (7, "--help")):
            with self.assertRaises(ValueError, msg=f"{numid},{value!r}"):
                self.mx.tools["alsa_mixer_set"]("USB", numid, value)
        self.assertEqual(self.r.calls, [])


if __name__ == "__main__":
    unittest.main(verbosity=1)

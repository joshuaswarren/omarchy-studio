"""Headless tests for the REAPER half of omarchy-audio-mcp (reaper_backend.py).

total-reaper-mcp (`server.*`) and FastMCP are replaced by fakes, so the tests
run the real `change()` protocol that talks to reaper_edit.lua: the hex-encoded
request, the register / run / read / clean-up sequence, one edit at a time, and
the refusals that happen before REAPER is contacted. No REAPER, no Lua, and no
bridge directory are used, apart from a temp dir for the single-owner lock.

Run: python3 tests/test_audio_mcp_reaper.py
"""
import asyncio
import os
import sys
import tempfile
import types
import typing
import unittest
from pathlib import Path
from unittest import mock

import pydantic

REAPER_FNS = {
    "tracks": ["get_track_count", "get_track_volume"],
    "fx": ["track_fx_get_count", "track_fx_get_name", "track_fx_get_param",
           "track_fx_get_param_count", "track_fx_get_param_name"],
    "transport": ["get_play_state", "get_cursor_position", "play", "pause", "stop",
                  "set_edit_cursor_position"],
}


class FakeMCP:
    instances = []

    def __init__(self, name=None, *a, **k):
        self.name = name
        self.tools = {}
        self.ran = None
        FakeMCP.instances.append(self)

    def tool(self, *a, **k):
        def deco(fn):
            self.tools[fn.__name__] = fn
            return fn
        return deco

    def add_tool(self, fn, name=None, **k):
        self.tools[name or fn.__name__] = fn

    def run(self, transport=None):
        self.ran = transport

    async def call_tool(self, name, args):
        return None, {"result": "T1\nT2"}


class Bridge:
    """Records every REAPER call and answers like a healthy bridge."""

    def __init__(self):
        self.log = []
        self.result = "ok:"
        self.command_id = 42
        self.fail_on = None
        self.request = None

    async def call_lua(self, function, args):
        await asyncio.sleep(0)  # let a second caller run if the lock is missing
        self.log.append((function, *args))
        if function == self.fail_on:
            raise RuntimeError(f"bridge broke on {function}")
        if function == "AddRemoveReaScript":
            return {"ok": True, "ret": self.command_id if args[0] else True}
        if function == "SetExtState":
            self.request = args[2]
        if function == "GetExtState":
            return {"ok": True, "ret": self.result}
        return {"ok": True, "ret": None}


bridge = Bridge()
for name in ("mcp", "mcp.server", "mcp.server.fastmcp", "server", "server.dsl",
             "server.dsl.tools", "server.tools", "server.tools.fx", "server.tools.tracks",
             "server.tools.transport", "server.bridge"):
    sys.modules[name] = types.ModuleType(name)
sys.modules["mcp.server.fastmcp"].FastMCP = FakeMCP
sys.modules["server.bridge"].bridge = bridge
sys.modules["server.dsl.tools"].register_dsl_tools = lambda dsl: None
for mod, fns in REAPER_FNS.items():
    for fn in fns:
        stub = types.FunctionType((lambda: None).__code__, {}, fn)
        setattr(sys.modules[f"server.tools.{mod}"], fn, stub)
    setattr(sys.modules["server.tools"], mod, sys.modules[f"server.tools.{mod}"])

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "audio-mcp"))
from omarchy_audio_mcp import reaper_backend  # noqa: E402


def decode_request(request):
    """Python port of the decoder at the top of reaper_edit.lua."""
    fields = []
    for hex_field in (request + ":").split(":")[:-1]:
        fields.append(bytes.fromhex(hex_field).decode())
    return fields


def build():
    FakeMCP.instances.clear()
    bridge.__init__()
    reaper_backend.run_reaper_server()
    mcp, _dsl = FakeMCP.instances
    return mcp


class ChangeProtocol(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.mcp = build()
        self.t = self.mcp.tools

    async def test_request_is_hex_fields_operation_label_then_arguments(self):
        out = await self.t["reaper_set_track_gain"](2, -6.5)
        op, label, *args = decode_request(bridge.request)
        self.assertEqual((op, args), ("set_track_gain", ["2", "-6.5"]))
        self.assertRegex(label, r"^Studio: set track gain \[[0-9a-f]{12}\]$")
        self.assertEqual(out["undo_label"], label)

    async def test_text_with_separators_and_unicode_survives_the_encoding(self):
        await self.t["reaper_add_effect"](0, "ReaEQ: 3-band é\n")
        self.assertEqual(decode_request(bridge.request)[2:], ["0", "ReaEQ: 3-band é\n"])
        await self.t["reaper_add_effect"](0, "")
        self.assertEqual(decode_request(bridge.request)[2:], ["0", ""])

    async def test_labels_are_unique_per_edit(self):
        a = await self.t["reaper_insert_track"](0)
        b = await self.t["reaper_insert_track"](0)
        self.assertNotEqual(a["undo_label"], b["undo_label"])

    async def test_exact_register_run_read_cleanup_sequence(self):
        script = os.path.join(os.path.dirname(reaper_backend.__file__), "reaper_edit.lua")
        await self.t["reaper_insert_track"](1)
        names = [c[0] for c in bridge.log]
        self.assertEqual(names, [
            "AddRemoveReaScript", "DeleteExtState", "SetExtState", "Main_OnCommand",
            "GetExtState", "DeleteExtState", "DeleteExtState", "AddRemoveReaScript"])
        self.assertEqual(bridge.log[0], ("AddRemoveReaScript", True, 0, script, False))
        self.assertEqual(bridge.log[3], ("Main_OnCommand", 42, 0))
        self.assertEqual(bridge.log[-1], ("AddRemoveReaScript", False, 0, script, False))
        self.assertEqual([c[2] for c in bridge.log if c[0] == "DeleteExtState"],
                         ["result", "request", "result"])

    async def test_ok_response_returns_result_and_label(self):
        bridge.result = "ok:3"
        out = await self.t["reaper_add_effect"](0, "ReaEQ")
        self.assertEqual(out["result"], "3")

    async def test_reaper_error_raises_with_its_message_and_still_cleans_up(self):
        bridge.result = "error:Track index does not exist"
        with self.assertRaisesRegex(RuntimeError, "Track index does not exist"):
            await self.t["reaper_set_track_gain"](99, 0)
        self.assertEqual(bridge.log[-1][:2], ("AddRemoveReaScript", False))

    async def test_missing_result_raises(self):
        bridge.result = ""
        with self.assertRaisesRegex(RuntimeError, "did not return a result"):
            await self.t["reaper_insert_track"](0)

    async def test_bridge_failure_mid_edit_still_unregisters_and_clears_request(self):
        bridge.fail_on = "Main_OnCommand"
        with self.assertRaisesRegex(RuntimeError, "bridge broke"):
            await self.t["reaper_insert_track"](0)
        tail = [(c[0], c[1:3] if c[0] == "DeleteExtState" else c[1:2]) for c in bridge.log[-3:]]
        self.assertEqual(tail, [("DeleteExtState", ("OmarchyStudioMCP", "request")),
                                ("DeleteExtState", ("OmarchyStudioMCP", "result")),
                                ("AddRemoveReaScript", (False,))])

    async def test_failed_registration_sends_no_request(self):
        for bad in (0, -1, None, "7"):
            bridge.__init__()
            bridge.command_id = bad
            with self.assertRaisesRegex(RuntimeError, "could not register"):
                await self.t["reaper_insert_track"](0)
            self.assertEqual([c[0] for c in bridge.log], ["AddRemoveReaScript"], repr(bad))

    async def test_undo_reuses_the_supplied_label_and_reports_it(self):
        out = await self.t["reaper_undo_studio_edit"]("Studio: set track gain [abc123def456]")
        self.assertEqual(out, {"undid": "Studio: set track gain [abc123def456]"})
        op, label, *rest = decode_request(bridge.request)
        self.assertEqual((op, label, rest), ("undo", "Studio: set track gain [abc123def456]", []))

    async def test_undo_refuses_a_label_that_is_not_a_studio_label_before_reaper(self):
        for bad in ("", "Add track", "studio: lower", " Studio: x"):
            with self.assertRaises(ValueError, msg=repr(bad)):
                await self.t["reaper_undo_studio_edit"](bad)
        self.assertEqual(bridge.log, [])

    async def test_midi_note_end_must_follow_start_before_reaper(self):
        for start, end in ((1.0, 1.0), (2.0, 1.0)):
            with self.assertRaises(ValueError):
                await self.t["reaper_insert_midi_note"](0, start, end, 60, 100)
        self.assertEqual(bridge.log, [])
        await self.t["reaper_insert_midi_note"](0, 1.0, 1.5, 60, 100)
        self.assertEqual(decode_request(bridge.request)[2:], ["0", "1.0", "1.5", "60", "100"])

    async def test_import_media_encodes_track_path_and_position(self):
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as fh:
            fh.write(b"RIFF")
            wav = fh.name
        try:
            bridge.result = "ok:0"
            out = await self.t["reaper_import_media"](2, wav, 1.25)
            op, label, *args = decode_request(bridge.request)
            self.assertEqual(op, "import_media")
            self.assertEqual(args, ["2", str(Path(wav).resolve()), "1.25"])
            self.assertIn("undo_label", out)
            self.assertRegex(label, r"^Studio: import media")
        finally:
            os.unlink(wav)

    async def test_import_media_refuses_missing_or_non_wav(self):
        with self.assertRaises(ValueError):
            await self.t["reaper_import_media"](0, "/no/such/file.wav", 0)
        with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as fh:
            fh.write(b"x")
            path = fh.name
        try:
            with self.assertRaises(ValueError):
                await self.t["reaper_import_media"](0, path, 0)
        finally:
            os.unlink(path)
        self.assertEqual(bridge.log, [])

    async def test_concurrent_edits_never_interleave_their_reaper_calls(self):
        await asyncio.gather(*(self.t["reaper_insert_track"](i) for i in range(4)))
        depth = 0
        for call in bridge.log:
            if call[0] == "AddRemoveReaScript":
                depth += 1 if call[1] is True else -1
                self.assertIn(depth, (0, 1), "two edits were registered at once")
        self.assertEqual(depth, 0)
        self.assertEqual(len([c for c in bridge.log if c[0] == "Main_OnCommand"]), 4)


class ToolSurface(unittest.TestCase):
    def setUp(self):
        self.mcp = build()

    def bounds(self, tool, param):
        hint = typing.get_type_hints(self.mcp.tools[tool], include_extras=True)[param]
        return pydantic.TypeAdapter(hint)

    def test_gain_range_is_minus_150_to_24_db_on_both_tools(self):
        for tool, param in (("reaper_set_track_gain", "gain_db"),
                            ("reaper_set_level_automation", "gain_db")):
            ta = self.bounds(tool, param)
            for ok in (-150, 24, 0):
                ta.validate_python(ok)
            for bad in (-150.1, 24.1):
                with self.assertRaises(pydantic.ValidationError, msg=f"{tool} {bad}"):
                    ta.validate_python(bad)

    def test_parameter_value_is_normalized_zero_to_one(self):
        ta = self.bounds("reaper_set_effect_parameter", "value")
        ta.validate_python(0)
        ta.validate_python(1)
        for bad in (-0.001, 1.001):
            with self.assertRaises(pydantic.ValidationError):
                ta.validate_python(bad)

    def test_midi_pitch_and_velocity_ranges(self):
        pitch = self.bounds("reaper_insert_midi_note", "pitch")
        vel = self.bounds("reaper_insert_midi_note", "velocity")
        for ok in (0, 127):
            pitch.validate_python(ok)
        for ok in (1, 127):
            vel.validate_python(ok)
        for ta, bad in ((pitch, -1), (pitch, 128), (vel, 0), (vel, 128)):
            with self.assertRaises(pydantic.ValidationError):
                ta.validate_python(bad)

    def test_indices_are_non_negative_and_times_stop_at_one_day(self):
        self.bounds("reaper_insert_track", "index").validate_python(0)
        with self.assertRaises(pydantic.ValidationError):
            self.bounds("reaper_insert_track", "index").validate_python(-1)
        ta = self.bounds("reaper_set_level_automation", "time")
        ta.validate_python(86400)
        for bad in (-0.1, 86400.1):
            with self.assertRaises(pydantic.ValidationError):
                ta.validate_python(bad)

    def test_exposed_tools_are_exactly_the_reviewed_set(self):
        own = {"reaper_list_tracks", "reaper_insert_track", "reaper_set_track_gain",
               "reaper_add_effect", "reaper_set_effect_parameter", "reaper_insert_midi_note",
               "reaper_set_level_automation", "reaper_import_media", "reaper_undo_studio_edit"}
        passthrough = {f"reaper_{fn}" for fns in REAPER_FNS.values() for fn in fns}
        self.assertEqual(set(self.mcp.tools), own | passthrough)
        self.assertEqual(self.mcp.ran, "stdio")

    def test_list_tracks_returns_the_dsl_listing_text(self):
        self.assertEqual(asyncio.run(self.mcp.tools["reaper_list_tracks"]()), "T1\nT2")


class SingleOwnerLock(unittest.TestCase):
    def test_second_server_on_the_same_bridge_dir_exits_with_a_message(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"REAPER_MCP_BRIDGE_DIR": d}):
            with mock.patch.object(reaper_backend, "run_reaper_server") as run_server:
                reaper_backend.main()
                run_server.assert_called_once()
                # main() returned and closed its lock file, so the dir is free again.
                reaper_backend.main()
                self.assertEqual(run_server.call_count, 2)
            holder = open(os.path.join(d, ".omarchy-audio-mcp.lock"), "a")
            import fcntl
            fcntl.flock(holder, fcntl.LOCK_EX | fcntl.LOCK_NB)
            try:
                with mock.patch.object(reaper_backend, "run_reaper_server") as run_server:
                    with self.assertRaisesRegex(SystemExit, "already owns this REAPER bridge"):
                        reaper_backend.main()
                    run_server.assert_not_called()
            finally:
                holder.close()

    def test_a_shared_lock_holder_also_blocks_the_server(self):
        import fcntl
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"REAPER_MCP_BRIDGE_DIR": d}):
            with open(os.path.join(d, ".omarchy-audio-mcp.lock"), "a") as holder:
                fcntl.flock(holder, fcntl.LOCK_SH | fcntl.LOCK_NB)
                with mock.patch.object(reaper_backend, "run_reaper_server") as run_server:
                    with self.assertRaisesRegex(SystemExit, "already owns"):
                        reaper_backend.main()
                    run_server.assert_not_called()

    def test_main_creates_a_missing_bridge_dir(self):
        with tempfile.TemporaryDirectory() as d:
            target = os.path.join(d, "a", "b")
            with mock.patch.dict(os.environ, {"REAPER_MCP_BRIDGE_DIR": target}), \
                    mock.patch.object(reaper_backend, "run_reaper_server"):
                reaper_backend.main()
            self.assertTrue(os.path.isdir(target))


if __name__ == "__main__":
    unittest.main(verbosity=1)

"""Headless tests for the combined stdio server of omarchy-audio-mcp (server.py).

The mcp package is replaced by small fakes, so the real routing, locking, cancellation, and
start-up code runs: which tools are offered, where a call goes, that REAPER edits are one at a
time, that a cancelled edit still finishes, how the REAPER worker process is launched, and how
the command line picks its paths. No MCP transport, REAPER, or PipeWire is involved.

Run: python3 tests/test_audio_mcp_server.py
"""
import ast
import asyncio
import os
import sys
import tempfile
import types
import unittest
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest import mock


class FakeFastMCP:
    def __init__(self, name=None, *a, **k):
        self.name = name
        self.tools = {}
        self.calls = []

    def tool(self, *a, **k):
        def deco(fn):
            self.tools[fn.__name__] = fn
            return fn
        return deco

    async def list_tools(self):
        return [SimpleNamespace(name=n) for n in self.tools]

    async def call_tool(self, name, arguments):
        self.calls.append((name, arguments))
        return ("local", name, arguments)


class FakeServer:
    """Captures the two handlers server.py registers; run() hands control to the scenario."""

    scenario = None
    instances = []

    def __init__(self, name):
        self.name = name
        self.handlers = {}
        self.ran_with = None
        FakeServer.instances.append(self)

    def list_tools(self):
        return self._register("list_tools")

    def call_tool(self):
        return self._register("call_tool")

    def _register(self, key):
        def deco(fn):
            self.handlers[key] = fn
            return fn
        return deco

    def create_initialization_options(self):
        return "init-options"

    async def run(self, reader, writer, options):
        self.ran_with = (reader, writer, options)
        if FakeServer.scenario:
            await FakeServer.scenario(self)


class FakeStdio:
    async def __aenter__(self):
        return ("stdin-reader", "stdout-writer")

    async def __aexit__(self, *exc):
        return False


mcp = types.ModuleType("mcp")
mcp_server = types.ModuleType("mcp.server")
fast = types.ModuleType("mcp.server.fastmcp")
low = types.ModuleType("mcp.server.lowlevel")
stdio = types.ModuleType("mcp.server.stdio")
mcp.types = SimpleNamespace(Tool=SimpleNamespace)
mcp.ClientSession = object
mcp.StdioServerParameters = lambda **kw: SimpleNamespace(**kw)
mcp.stdio_client = None
mcp.server = mcp_server
fast.FastMCP = FakeFastMCP
low.Server = FakeServer
stdio.stdio_server = lambda: FakeStdio()
for name, mod in (("mcp", mcp), ("mcp.server", mcp_server), ("mcp.server.fastmcp", fast),
                  ("mcp.server.lowlevel", low), ("mcp.server.stdio", stdio)):
    sys.modules[name] = mod

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "audio-mcp"))
from omarchy_audio_mcp import server  # noqa: E402


class FakeReaper:
    """The REAPER worker session: records overlap, and can be held open per call."""

    def __init__(self, names=("reaper_insert_track", "reaper_set_track_gain")):
        self.names = names
        self.active = 0
        self.max_active = 0
        self.log = []
        self.release = {}
        self.fail = set()
        self.finished = []

    async def list_tools(self):
        return SimpleNamespace(tools=[SimpleNamespace(name=n) for n in self.names])

    async def call_tool(self, name, arguments):
        self.log.append(("start", name, arguments))
        self.active += 1
        self.max_active = max(self.max_active, self.active)
        try:
            gate = self.release.get(name)
            if gate is not None:
                await gate.wait()
            else:
                await asyncio.sleep(0)
            if name in self.fail:
                raise RuntimeError(f"{name} failed")
            self.finished.append(name)
            return ("reaper", name, arguments)
        finally:
            self.active -= 1
            self.log.append(("end", name, arguments))


async def serve_with(reaper, scenario):
    """Run server.serve(reaper) and give `scenario` the handlers it registered."""
    FakeServer.instances.clear()
    FakeServer.scenario = None

    async def inner(srv):
        await scenario(srv.handlers["list_tools"], srv.handlers["call_tool"], srv)

    FakeServer.scenario = inner
    await server.serve(reaper)
    return FakeServer.instances[0]


class Routing(unittest.IsolatedAsyncioTestCase):
    async def test_the_server_runs_on_stdio_with_its_init_options(self):
        srv = await serve_with(FakeReaper(), lambda *a: asyncio.sleep(0))
        self.assertEqual(srv.name, "omarchy-audio-mcp")
        self.assertEqual(srv.ran_with, ("stdin-reader", "stdout-writer", "init-options"))

    async def test_list_tools_offers_local_tools_then_reaper_tools_once_each(self):
        seen = {}

        async def scenario(list_tools, call_tool, srv):
            seen["names"] = [t.name for t in await list_tools()]

        await serve_with(FakeReaper(), scenario)
        names = seen["names"]
        self.assertEqual(len(names), len(set(names)), "no tool is listed twice")
        self.assertIn("pipewire_graph", names)
        self.assertIn("alsa_mixer_set", names)
        self.assertEqual(names[-2:], ["reaper_insert_track", "reaper_set_track_gain"])
        first_reaper = next(i for i, n in enumerate(names) if n.startswith("reaper_"))
        self.assertTrue(all(not n.startswith("reaper_") for n in names[:first_reaper]))

    async def test_a_local_tool_goes_to_the_local_server_and_never_touches_reaper(self):
        reaper = FakeReaper()
        out = {}

        async def scenario(list_tools, call_tool, srv):
            out["result"] = await call_tool("pipewire_graph", {"x": 1})

        await serve_with(reaper, scenario)
        self.assertEqual(out["result"], ("local", "pipewire_graph", {"x": 1}))
        self.assertEqual(reaper.log, [])

    async def test_a_reaper_tool_is_forwarded_with_its_name_and_arguments(self):
        reaper = FakeReaper()
        out = {}

        async def scenario(list_tools, call_tool, srv):
            out["result"] = await call_tool("reaper_insert_track", {"index": 2})

        await serve_with(reaper, scenario)
        self.assertEqual(out["result"], ("reaper", "reaper_insert_track", {"index": 2}))
        self.assertEqual(reaper.log[0], ("start", "reaper_insert_track", {"index": 2}))

    async def test_an_unknown_tool_is_refused_and_reaches_no_backend(self):
        reaper = FakeReaper()

        async def scenario(list_tools, call_tool, srv):
            for name in ("nope", "", "reaper_format_disk", "pipewire_graph "):
                with self.assertRaisesRegex(ValueError, "^Unknown tool: " + name + "$"):
                    await call_tool(name, {})

        await serve_with(reaper, scenario)
        self.assertEqual(reaper.log, [])

    async def test_local_calls_are_not_held_up_by_a_reaper_edit_in_flight(self):
        reaper = FakeReaper()
        reaper.release["reaper_insert_track"] = asyncio.Event()
        out = {}

        async def scenario(list_tools, call_tool, srv):
            slow = asyncio.create_task(call_tool("reaper_insert_track", {}))
            await asyncio.sleep(0.01)
            out["local"] = await asyncio.wait_for(call_tool("pipewire_graph", {}), 1)
            reaper.release["reaper_insert_track"].set()
            await slow

        await serve_with(reaper, scenario)
        self.assertEqual(out["local"][0], "local")


class Serialization(unittest.IsolatedAsyncioTestCase):
    async def test_reaper_calls_never_overlap_and_run_in_arrival_order(self):
        reaper = FakeReaper()

        async def scenario(list_tools, call_tool, srv):
            await asyncio.gather(*(call_tool("reaper_insert_track", {"n": i}) for i in range(5)))

        await serve_with(reaper, scenario)
        self.assertEqual(reaper.max_active, 1)
        self.assertEqual([a["n"] for kind, _, a in reaper.log if kind == "start"], [0, 1, 2, 3, 4])

    async def test_a_failing_reaper_call_raises_and_frees_the_lock_for_the_next(self):
        reaper = FakeReaper()
        reaper.fail.add("reaper_insert_track")
        out = {}

        async def scenario(list_tools, call_tool, srv):
            with self.assertRaisesRegex(RuntimeError, "reaper_insert_track failed"):
                await call_tool("reaper_insert_track", {})
            out["next"] = await asyncio.wait_for(call_tool("reaper_set_track_gain", {}), 1)

        await serve_with(reaper, scenario)
        self.assertEqual(out["next"][1], "reaper_set_track_gain")

    async def test_a_cancelled_edit_still_finishes_before_the_cancellation_propagates(self):
        reaper = FakeReaper()
        gate = reaper.release["reaper_insert_track"] = asyncio.Event()
        out = {}

        async def scenario(list_tools, call_tool, srv):
            task = asyncio.create_task(call_tool("reaper_insert_track", {}))
            await asyncio.sleep(0.01)
            task.cancel()
            await asyncio.sleep(0.01)
            out["still_running"] = reaper.active == 1 and not task.done()
            gate.set()
            with self.assertRaises(asyncio.CancelledError):
                await task
            out["finished"] = list(reaper.finished)

        await serve_with(reaper, scenario)
        self.assertTrue(out["still_running"], "cancelling the caller must not abort the REAPER edit")
        self.assertEqual(out["finished"], ["reaper_insert_track"])

    async def test_the_next_edit_waits_for_a_cancelled_one_to_finish(self):
        reaper = FakeReaper()
        gate = reaper.release["reaper_insert_track"] = asyncio.Event()

        async def scenario(list_tools, call_tool, srv):
            first = asyncio.create_task(call_tool("reaper_insert_track", {}))
            await asyncio.sleep(0.01)
            second = asyncio.create_task(call_tool("reaper_set_track_gain", {}))
            await asyncio.sleep(0.01)
            first.cancel()
            await asyncio.sleep(0.02)
            self.assertFalse(any(k == "start" and n == "reaper_set_track_gain" for k, n, _ in reaper.log),
                             "the second edit started while the first was still running")
            gate.set()
            with self.assertRaises(asyncio.CancelledError):
                await first
            await second

        await serve_with(reaper, scenario)
        self.assertEqual(reaper.max_active, 1)
        self.assertEqual(reaper.finished, ["reaper_insert_track", "reaper_set_track_gain"])


class ToolNames(unittest.TestCase):
    def test_no_local_tool_name_can_collide_with_a_reaper_tool_name(self):
        local = FakeFastMCP()
        server.pipewire.register(local)
        server.mixer.register(local)
        source = Path(server.__file__).with_name("reaper_backend.py").read_text()
        tree = ast.parse(source)
        reaper_own = {n.name for n in ast.walk(tree)
                      if isinstance(n, ast.AsyncFunctionDef) and n.name.startswith("reaper_")}
        self.assertIn('name=f"reaper_{tool.__name__}"', source, "pass-through tools are prefixed")
        self.assertTrue(reaper_own)
        self.assertEqual(set(local.tools) & reaper_own, set())
        self.assertTrue(all(not n.startswith("reaper_") for n in local.tools))


class WorkerLaunch(unittest.IsolatedAsyncioTestCase):
    async def test_the_reaper_worker_is_started_isolated_with_the_bridge_dir_and_initialized_first(self):
        steps = []
        captured = {}

        class Client:
            def __init__(self, params):
                captured["params"] = params

            async def __aenter__(self):
                steps.append("client")
                return ("r", "w")

            async def __aexit__(self, *exc):
                steps.append("client-closed")
                return False

        class Session:
            def __init__(self, reader, writer, read_timeout_seconds=None):
                captured["session"] = (reader, writer, read_timeout_seconds)

            async def __aenter__(self):
                return self

            async def __aexit__(self, *exc):
                steps.append("session-closed")
                return False

            async def initialize(self):
                steps.append("initialize")

        async def fake_serve(reaper, eurorack=None):
            steps.append("serve")
            captured["served"] = reaper
            captured["eurorack"] = eurorack

        async def fake_connect():
            steps.append("eurorack-connect")
            return "eurorack-session"

        with mock.patch.object(server, "stdio_client", lambda params: Client(params)), \
                mock.patch.object(server, "ClientSession", Session), \
                mock.patch.object(server, "serve", fake_serve), \
                mock.patch.object(server.eurorack_backend, "connect", fake_connect), \
                mock.patch.dict(os.environ, {"KEEP_ME": "1"}):
            await server.run(Path("/venv/bin/python"), Path("/bridge"))
        params = captured["params"]
        self.assertEqual(params.command, "/venv/bin/python")
        self.assertEqual(params.args[0], "-I", "isolated mode: no user site, no PYTHON* env")
        self.assertEqual(Path(params.args[1]), Path(server.__file__).with_name("reaper_backend.py"))
        self.assertTrue(Path(params.args[1]).is_file())
        self.assertEqual(params.env["REAPER_MCP_BRIDGE_DIR"], "/bridge")
        self.assertEqual(params.env["KEEP_ME"], "1", "the worker keeps the caller's environment")
        self.assertEqual(captured["session"], ("r", "w", timedelta(seconds=120)))
        self.assertEqual(steps, ["client", "initialize", "eurorack-connect", "serve",
                                 "session-closed", "client-closed"])
        self.assertIs(captured["served"].__class__, Session)
        self.assertEqual(captured["eurorack"], "eurorack-session")


class CommandLine(unittest.TestCase):
    def run_main(self, argv, env=None, home=None):
        captured = {}

        async def fake_run(python, bridge):
            captured["python"], captured["bridge"] = python, bridge

        base = {k: v for k, v in os.environ.items()
                if k not in ("REAPER_MCP_BRIDGE_DIR", "XDG_CONFIG_HOME")}
        base.update(env or {})
        if home:
            base["HOME"] = home
        with mock.patch.object(sys, "argv", ["omarchy-audio-mcp", *argv]), \
                mock.patch.dict(os.environ, base, clear=True), \
                mock.patch.object(server, "run", fake_run):
            server.main()
        return captured

    def test_the_reaper_python_is_required(self):
        with self.assertRaises(SystemExit) as e, mock.patch("sys.stderr"):
            self.run_main([])
        self.assertEqual(e.exception.code, 2)

    def test_the_virtualenv_python_path_is_kept_not_resolved(self):
        with tempfile.TemporaryDirectory() as d:
            real = Path(d) / "system-python"
            real.write_text("#!/bin/sh\n")
            link = Path(d) / "venv" / "bin" / "python"
            link.parent.mkdir(parents=True)
            link.symlink_to(real)
            got = self.run_main(["--reaper-python", str(link), "--bridge-dir", d])
            self.assertEqual(got["python"], link)
            self.assertNotEqual(got["python"], real)

    def test_a_relative_python_path_becomes_absolute_and_home_is_expanded(self):
        got = self.run_main(["--reaper-python", "venv/bin/python", "--bridge-dir", "/tmp"])
        self.assertTrue(got["python"].is_absolute())
        self.assertEqual(got["python"], Path.cwd() / "venv/bin/python")
        with tempfile.TemporaryDirectory() as home:
            got = self.run_main(["--reaper-python", "~/venv/bin/python", "--bridge-dir", "/tmp"], home=home)
            self.assertEqual(got["python"], Path(home) / "venv/bin/python")

    def test_the_bridge_dir_argument_wins_and_is_resolved(self):
        with tempfile.TemporaryDirectory() as d:
            real = Path(d) / "real"
            real.mkdir()
            (Path(d) / "alias").symlink_to(real)
            got = self.run_main(["--reaper-python", "/p", "--bridge-dir", str(Path(d) / "alias")],
                                env={"REAPER_MCP_BRIDGE_DIR": "/from/env"})
            self.assertEqual(got["bridge"], real.resolve())

    def test_a_home_relative_bridge_dir_is_expanded(self):
        with tempfile.TemporaryDirectory() as home:
            got = self.run_main(["--reaper-python", "/p", "--bridge-dir", "~/bridge"], home=home)
            self.assertEqual(got["bridge"], Path(home).resolve() / "bridge")

    def test_the_bridge_dir_falls_back_to_the_environment_variable(self):
        got = self.run_main(["--reaper-python", "/p"], env={"REAPER_MCP_BRIDGE_DIR": "/srv/bridge"})
        self.assertEqual(got["bridge"], Path("/srv/bridge"))

    def test_the_default_bridge_dir_is_under_the_config_home(self):
        with tempfile.TemporaryDirectory() as home:
            got = self.run_main(["--reaper-python", "/p"], home=home)
            self.assertEqual(got["bridge"], Path(home).resolve() / ".config/REAPER/Scripts/mcp_bridge_data")
            got = self.run_main(["--reaper-python", "/p"], env={"XDG_CONFIG_HOME": home + "/xdg"}, home=home)
            self.assertEqual(got["bridge"], Path(home).resolve() / "xdg/REAPER/Scripts/mcp_bridge_data")

    def test_empty_variables_count_as_unset_not_as_the_current_directory(self):
        with tempfile.TemporaryDirectory() as home:
            cwd = Path.cwd()
            for env in ({"REAPER_MCP_BRIDGE_DIR": ""}, {"XDG_CONFIG_HOME": ""},
                        {"REAPER_MCP_BRIDGE_DIR": "", "XDG_CONFIG_HOME": ""}):
                got = self.run_main(["--reaper-python", "/p"], env=env, home=home)
                self.assertEqual(got["bridge"], Path(home).resolve() / ".config/REAPER/Scripts/mcp_bridge_data",
                                 f"{env} must behave like unset")
                self.assertNotEqual(got["bridge"], cwd)

    def test_main_runs_the_async_entry_point_once(self):
        calls = []

        async def fake_run(python, bridge):
            calls.append((python, bridge))

        with mock.patch.object(sys, "argv", ["x", "--reaper-python", "/p", "--bridge-dir", "/tmp"]), \
                mock.patch.object(server, "run", fake_run):
            server.main()
        self.assertEqual(calls, [(Path("/p"), Path("/tmp").resolve())])


if __name__ == "__main__":
    unittest.main(verbosity=1)

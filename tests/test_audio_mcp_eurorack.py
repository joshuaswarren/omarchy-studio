"""Headless tests for the eurorack-omarchy MCP client (eurorack_backend.py) and
its merge into the combined stdio server (server.py).

eurorack-omarchy serves MCP as JSON-RPC 2.0, one compact JSON object per line,
on $XDG_RUNTIME_DIR/eurorack.sock. These tests run a real Unix-socket fake of
that server so the framing, handshake, and result shapes are exercised end to
end, plus a fake session object for serve() merge/dispatch. The mcp package is
replaced by small fakes, so the real code paths run with no MCP transport,
eurorack, REAPER, or PipeWire involved.

Run: python3 tests/test_audio_mcp_eurorack.py
"""
import asyncio
import io
import json
import os
import socket
import sys
import tempfile
import types as pytypes
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from types import SimpleNamespace
from unittest import mock


class FakeFastMCP:
    def __init__(self, name=None, *a, **k):
        self.name = name
        self.tools = {}

    def tool(self, *a, **k):
        def deco(fn):
            self.tools[fn.__name__] = fn
            return fn
        return deco

    async def list_tools(self):
        return [SimpleNamespace(name=n) for n in self.tools]

    async def call_tool(self, name, arguments):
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


mcp = pytypes.ModuleType("mcp")
mcp_server = pytypes.ModuleType("mcp.server")
fast = pytypes.ModuleType("mcp.server.fastmcp")
low = pytypes.ModuleType("mcp.server.lowlevel")
stdio = pytypes.ModuleType("mcp.server.stdio")
mcp.types = SimpleNamespace(
    Tool=lambda **kw: SimpleNamespace(**kw),
    TextContent=lambda **kw: SimpleNamespace(**kw),
    CallToolResult=lambda **kw: SimpleNamespace(**kw),
)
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
from omarchy_audio_mcp import eurorack_backend, server  # noqa: E402


# ---- a real-socket fake eurorack ---------------------------------------------

FAKE_TOOLS = [
    {"name": "get_rack", "description": "Rack topology JSON.",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "apply_draft", "description": "Apply a patch draft.",
     "inputSchema": {"type": "object", "properties": {"draft": {"type": "string"}},
                     "required": ["draft"]}},
    # green head 65f26b1 adds these two; the merge must carry both through.
    {"name": "set_audio_config",
     "description": "Switch sampleRate and PipeWire latencyProfile "
                    "(balanced 21.3ms / studio 5.3ms / live 2.7ms).",
     "inputSchema": {"type": "object",
                     "properties": {"sampleRate": {"type": "integer",
                                                   "enum": [48000, 96000]},
                                    "latencyProfile": {"type": "string",
                                                       "enum": ["balanced", "studio", "live"]}}}},
    {"name": "render_wav",
     "description": "Deterministic offline render to a 24-bit stereo WAV.",
     "inputSchema": {"type": "object",
                     "properties": {"filePath": {"type": "string"},
                                    "durationSeconds": {"type": "number"}},
                     "required": ["filePath"]}},
]


async def start_fake_eurorack(directory, list_error=None, big_payload=False, hang_call=False):
    """Serve the eurorack line protocol on a real socket; returns (path, server, log)."""
    path = Path(directory) / "eurorack.sock"
    log = {"requests": [], "notifications": []}

    async def handle(reader, writer):
        try:
            await handle_requests(reader, writer)
        finally:
            writer.close()
            await writer.wait_closed()

    async def handle_requests(reader, writer):
        buf = b""
        while True:
            data = await reader.read(65536)
            if not data:
                return
            buf += data
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                if not line.strip():
                    continue
                req = json.loads(line)
                if "id" not in req or req["method"].startswith("notifications/"):
                    log["notifications"].append(req)
                    continue
                log["requests"].append(req)
                method = req["method"]
                if method == "initialize":
                    result = {"protocolVersion": "2024-11-05",
                              "serverInfo": {"name": "eurorack", "version": "0.1.0"},
                              "capabilities": {"tools": {}}}
                elif method == "tools/list":
                    if list_error is not None:
                        resp = {"jsonrpc": "2.0", "id": req["id"],
                                "error": {"code": -32000, "message": list_error}}
                        writer.write(json.dumps(resp).encode() + b"\n")
                        await writer.drain()
                        continue
                    result = {"tools": FAKE_TOOLS}
                elif method == "tools/call":
                    if hang_call:
                        # Don't reply. Let the client time out, then exit on disconnect.
                        await reader.read()
                        return
                    name = req["params"]["name"]
                    if name == "unknown_tool":
                        resp = {"jsonrpc": "2.0", "id": req["id"],
                                "error": {"code": -32601, "message": "no such tool"}}
                        writer.write(json.dumps(resp).encode() + b"\n")
                        await writer.drain()
                        continue
                    payload = {"ok": True, "name": name,
                               "arguments": req["params"].get("arguments")}
                    if big_payload:
                        payload["blob"] = "x" * 200_000  # past asyncio's 64 KiB readline limit
                    result = {"content": [{"type": "text", "text": json.dumps(payload)}],
                              "structuredContent": payload}
                    if name == "fails":
                        result["isError"] = True
                else:
                    resp = {"jsonrpc": "2.0", "id": req["id"],
                            "error": {"code": -32601, "message": "Method not found"}}
                    writer.write(json.dumps(resp).encode() + b"\n")
                    await writer.drain()
                    continue
                resp = {"jsonrpc": "2.0", "id": req["id"], "result": result}
                writer.write(json.dumps(resp).encode() + b"\n")
                await writer.drain()

    srv = await asyncio.start_unix_server(handle, path=str(path))
    return path, srv, log


class FakeReaper:
    def __init__(self, names=("reaper_insert_track", "reaper_set_track_gain")):
        self.names = names
        self.log = []

    async def list_tools(self):
        return SimpleNamespace(tools=[SimpleNamespace(name=n) for n in self.names])

    async def call_tool(self, name, arguments):
        self.log.append(name)
        return ("reaper", name, arguments)


class FakeEurorack:
    """A session-like fake for serve(): records overlap and can hold calls open."""

    def __init__(self, names=("get_rack", "apply_draft"), list_error=None):
        self.names = names
        self.list_error = list_error
        self.active = 0
        self.max_active = 0
        self.log = []
        self.release = {}

    async def list_tools(self):
        if self.list_error is not None:
            raise RuntimeError(self.list_error)
        return SimpleNamespace(tools=[SimpleNamespace(name=n) for n in self.names])

    async def call_tool(self, name, arguments):
        self.active += 1
        self.max_active = max(self.max_active, self.active)
        try:
            gate = self.release.get(name)
            if gate is not None:
                await gate.wait()
            else:
                await asyncio.sleep(0)
            self.log.append((name, arguments))
            return ("eurorack", name, arguments)
        finally:
            self.active -= 1


async def serve_with(reaper, eurorack, scenario):
    FakeServer.instances.clear()
    FakeServer.scenario = None

    async def inner(srv):
        await scenario(srv.handlers["list_tools"], srv.handlers["call_tool"], srv)

    FakeServer.scenario = inner
    await server.serve(reaper, eurorack)
    return FakeServer.instances[0]


class SocketPath(unittest.TestCase):
    def test_explicit_env_wins_over_xdg(self):
        env = {"EURORACK_MCP_SOCKET": "/tmp/custom.sock", "XDG_RUNTIME_DIR": "/run/user/1"}
        with mock.patch.dict(os.environ, env, clear=True):
            self.assertEqual(eurorack_backend.socket_path(), Path("/tmp/custom.sock"))

    def test_empty_env_disables_discovery(self):
        env = {"EURORACK_MCP_SOCKET": "", "XDG_RUNTIME_DIR": "/run/user/1"}
        with mock.patch.dict(os.environ, env, clear=True):
            self.assertIsNone(eurorack_backend.socket_path())

    def test_xdg_runtime_dir_default(self):
        with mock.patch.dict(os.environ, {"XDG_RUNTIME_DIR": "/run/user/1000"}, clear=True):
            self.assertEqual(eurorack_backend.socket_path(), Path("/run/user/1000/eurorack.sock"))

    def test_no_xdg_no_socket(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertIsNone(eurorack_backend.socket_path())


class Connect(unittest.IsolatedAsyncioTestCase):
    async def test_missing_socket_means_no_session_and_no_noise(self):
        with tempfile.TemporaryDirectory() as d:
            err = io.StringIO()
            with redirect_stderr(err):
                session = await eurorack_backend.connect(Path(d) / "eurorack.sock")
            self.assertIsNone(session)
            self.assertEqual(err.getvalue(), "")

    async def test_a_regular_file_is_not_a_socket(self):
        with tempfile.TemporaryDirectory() as d:
            stray = Path(d) / "eurorack.sock"
            stray.write_text("stale")
            self.assertIsNone(await eurorack_backend.connect(stray))

    async def test_a_refused_socket_falls_back_with_a_stderr_note(self):
        with tempfile.TemporaryDirectory() as d:
            stale = Path(d) / "eurorack.sock"
            listener = socket.socket(socket.AF_UNIX)
            listener.bind(str(stale))
            listener.close()  # socket file remains, nothing accepts
            err = io.StringIO()
            with redirect_stderr(err):
                session = await eurorack_backend.connect(stale)
            self.assertIsNone(session)
            self.assertIn("refused", err.getvalue())
            self.assertIn("serving without its tools", err.getvalue())

    async def test_connect_speaks_the_eurorack_handshake(self):
        with tempfile.TemporaryDirectory() as d:
            path, srv, log = await start_fake_eurorack(d)
            try:
                session = await eurorack_backend.connect(path)
                self.assertIsNotNone(session)
                try:
                    # Read one reply so the server has processed the initialized notification.
                    await session.list_tools()
                finally:
                    await session.aclose()
            finally:
                # Python 3.12+ waits for active connections as well as the listener.
                srv.close()
                await srv.wait_closed()
            self.assertEqual(session.server_info, {"name": "eurorack", "version": "0.1.0"})
            init = log["requests"][0]
            self.assertEqual(init["method"], "initialize")
            self.assertEqual(init["params"]["protocolVersion"], "2024-11-05")
            self.assertEqual(init["params"]["clientInfo"]["name"], "omarchy-audio-mcp")
            names = [n["method"] for n in log["notifications"]]
            self.assertEqual(names, ["notifications/initialized"])

    async def test_list_tools_returns_the_server_schema(self):
        with tempfile.TemporaryDirectory() as d:
            path, srv, _ = await start_fake_eurorack(d)
            session = await eurorack_backend.connect(path)
            try:
                tools = (await session.list_tools()).tools
            finally:
                await session.aclose()
                srv.close()
                await srv.wait_closed()
            self.assertEqual([t.name for t in tools],
                             ["get_rack", "apply_draft", "set_audio_config",
                              "render_wav"])
            self.assertEqual(tools[1].inputSchema["required"], ["draft"])

    async def test_call_tool_maps_content_structured_and_is_error(self):
        with tempfile.TemporaryDirectory() as d:
            path, srv, _ = await start_fake_eurorack(d)
            session = await eurorack_backend.connect(path)
            try:
                ok = await session.call_tool("get_rack", {"rows": True})
                bad = await session.call_tool("fails", {})
            finally:
                await session.aclose()
                srv.close()
                await srv.wait_closed()
            self.assertFalse(ok.isError)
            self.assertEqual(ok.structuredContent["name"], "get_rack")
            self.assertEqual(ok.structuredContent["arguments"], {"rows": True})
            self.assertEqual(json.loads(ok.content[0].text)["ok"], True)
            self.assertEqual(ok.content[0].type, "text")
            self.assertTrue(bad.isError)

    async def test_green_head_audio_config_and_render_passthrough(self):
        """eurorack 65f26b1 adds set_audio_config (latency profiles) and
        render_wav (deterministic WAV); the merge is generic, so both pass
        through unchanged and Studio can drive the named profiles."""
        with tempfile.TemporaryDirectory() as d:
            path, srv, log = await start_fake_eurorack(d)
            session = await eurorack_backend.connect(path)
            try:
                cfg = await session.call_tool(
                    "set_audio_config",
                    {"sampleRate": 48000, "latencyProfile": "studio"})
                wav = await session.call_tool(
                    "render_wav", {"filePath": "/tmp/a.wav",
                                   "durationSeconds": 2})
            finally:
                await session.aclose()
                srv.close()
                await srv.wait_closed()
            calls = [r["params"] for r in log["requests"]
                     if r["method"] == "tools/call"]
            self.assertEqual(calls[0]["name"], "set_audio_config")
            self.assertEqual(calls[0]["arguments"],
                             {"sampleRate": 48000, "latencyProfile": "studio"})
            self.assertEqual(cfg.structuredContent["arguments"]["latencyProfile"],
                             "studio")
            self.assertEqual(wav.structuredContent["name"], "render_wav")

    async def test_a_jsonrpc_error_raises(self):
        with tempfile.TemporaryDirectory() as d:
            path, srv, _ = await start_fake_eurorack(d)
            session = await eurorack_backend.connect(path)
            try:
                with self.assertRaisesRegex(RuntimeError, "no such tool"):
                    await session.call_tool("unknown_tool", {})
            finally:
                await session.aclose()
                srv.close()
                await srv.wait_closed()

    async def test_sequential_calls_pair_by_id(self):
        with tempfile.TemporaryDirectory() as d:
            path, srv, log = await start_fake_eurorack(d)
            session = await eurorack_backend.connect(path)
            try:
                first = await session.call_tool("get_rack", {"n": 1})
                second = await session.call_tool("apply_draft", {"n": 2})
            finally:
                await session.aclose()
                srv.close()
                await srv.wait_closed()
            calls = [r for r in log["requests"] if r["method"] == "tools/call"]
            self.assertEqual([r["id"] for r in calls], [2, 3])  # initialize was id 1
            self.assertEqual(first.structuredContent["name"], "get_rack")
            self.assertEqual(second.structuredContent["name"], "apply_draft")


    async def test_a_result_line_past_64kib_still_reads(self):
        with tempfile.TemporaryDirectory() as d:
            path, srv, _ = await start_fake_eurorack(d, big_payload=True)
            session = await eurorack_backend.connect(path)
            try:
                result = await session.call_tool("get_rack", {})
            finally:
                await session.aclose()
                srv.close()
                await srv.wait_closed()
            self.assertFalse(result.isError)
            self.assertEqual(len(result.structuredContent["blob"]), 200_000)

    async def test_a_hung_tool_call_times_out(self):
        with tempfile.TemporaryDirectory() as d:
            path, srv, _ = await start_fake_eurorack(d, hang_call=True)
            session = await eurorack_backend.connect(path)
            try:
                with mock.patch.object(eurorack_backend, "CALL_TIMEOUT_SECONDS", 0.05):
                    with self.assertRaises(asyncio.TimeoutError):
                        await session.call_tool("get_rack", {})
            finally:
                await session.aclose()
                srv.close()
                await srv.wait_closed()


class ServeMerge(unittest.IsolatedAsyncioTestCase):
    async def test_eurorack_tools_follow_local_then_reaper(self):
        seen = {}

        async def scenario(list_tools, call_tool, srv):
            seen["names"] = [t.name for t in await list_tools()]

        await serve_with(FakeReaper(), FakeEurorack(), scenario)
        names = seen["names"]
        self.assertEqual(names[-4:], ["reaper_insert_track", "reaper_set_track_gain",
                                      "get_rack", "apply_draft"])
        self.assertEqual(len(names), len(set(names)))

    async def test_a_eurorack_tool_is_forwarded_with_its_name_and_arguments(self):
        eurorack = FakeEurorack()
        out = {}

        async def scenario(list_tools, call_tool, srv):
            out["result"] = await call_tool("get_rack", {"rows": 2})

        await serve_with(FakeReaper(), eurorack, scenario)
        self.assertEqual(out["result"], ("eurorack", "get_rack", {"rows": 2}))
        self.assertEqual(eurorack.log, [("get_rack", {"rows": 2})])

    async def test_eurorack_calls_never_overlap(self):
        eurorack = FakeEurorack()
        eurorack.release["get_rack"] = asyncio.Event()
        release = eurorack.release["get_rack"]

        async def scenario(list_tools, call_tool, srv):
            slow = asyncio.create_task(call_tool("get_rack", {}))
            await asyncio.sleep(0.01)
            other = asyncio.create_task(call_tool("apply_draft", {}))
            await asyncio.sleep(0.01)
            release.set()
            await asyncio.gather(slow, other)

        await serve_with(FakeReaper(), eurorack, scenario)
        self.assertEqual(eurorack.max_active, 1)

    async def test_local_and_reaper_calls_skip_eurorack(self):
        eurorack = FakeEurorack()

        async def scenario(list_tools, call_tool, srv):
            await call_tool("pipewire_graph", {})
            await call_tool("reaper_insert_track", {})

        await serve_with(FakeReaper(), eurorack, scenario)
        self.assertEqual(eurorack.log, [])

    async def test_unknown_tools_stay_refused_with_eurorack_present(self):
        async def scenario(list_tools, call_tool, srv):
            for name in ("nope", "get_rack ", " reaper_insert_track"):
                with self.assertRaisesRegex(ValueError, "^Unknown tool: "):
                    await call_tool(name, {})

        await serve_with(FakeReaper(), FakeEurorack(), scenario)

    async def test_a_eurorack_list_failure_serves_without_its_tools(self):
        eurorack = FakeEurorack(list_error="backend not ready")
        err = io.StringIO()
        names = {}
        with redirect_stderr(err):
            async def scenario(list_tools, call_tool, srv):
                names["names"] = [t.name for t in await list_tools()]
                with self.assertRaisesRegex(ValueError, "^Unknown tool: get_rack$"):
                    await call_tool("get_rack", {})

            await serve_with(FakeReaper(), eurorack, scenario)
        self.assertNotIn("get_rack", names["names"])
        self.assertIn("serving without its tools", err.getvalue())

    async def test_no_eurorack_is_unchanged(self):
        reaper = FakeReaper()
        out = {}

        async def scenario(list_tools, call_tool, srv):
            names = [t.name for t in await list_tools()]
            out["tail"] = names[-2:]
            out["result"] = await call_tool("reaper_insert_track", {})
            with self.assertRaisesRegex(ValueError, "^Unknown tool: get_rack$"):
                await call_tool("get_rack", {})

        await serve_with(reaper, None, scenario)
        self.assertEqual(out["tail"], ["reaper_insert_track", "reaper_set_track_gain"])
        self.assertEqual(out["result"][0], "reaper")


if __name__ == "__main__":
    unittest.main()

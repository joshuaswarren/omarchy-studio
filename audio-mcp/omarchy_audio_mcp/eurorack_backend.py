"""Eurorack MCP client over the app's XDG-runtime Unix socket.

eurorack-omarchy serves MCP as JSON-RPC 2.0, one compact JSON object per
line, on ``$XDG_RUNTIME_DIR/eurorack.sock`` (protocol ``2024-11-05``). It
serializes one request per connection, so this client keeps calls ordered
behind a lock in server.py the same way REAPER calls are.

``EURORACK_MCP_SOCKET`` overrides the socket path; an empty value disables
discovery. When the app is not running or the socket refuses, ``connect``
returns None and the Studio server serves its local and REAPER tools
unchanged.
"""
import asyncio
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

from mcp import types

PROTOCOL_VERSION = "2024-11-05"
CLIENT_INFO = {"name": "omarchy-audio-mcp", "version": "0.1.0"}
CONNECT_TIMEOUT_SECONDS = 5
CALL_TIMEOUT_SECONDS = 120
# asyncio's default 64 KiB stream limit would raise on a long JSON-RPC line;
# eurorack answers whole tool results on one line.
STREAM_LIMIT_BYTES = 8 * 1024 * 1024


def socket_path() -> Path | None:
    explicit = os.getenv("EURORACK_MCP_SOCKET")
    if explicit is not None:
        return Path(explicit) if explicit else None
    runtime = os.getenv("XDG_RUNTIME_DIR")
    if not runtime:
        return None
    return Path(runtime) / "eurorack.sock"


class EurorackSession:
    """One JSON-RPC conversation on the eurorack socket; newline framing."""

    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        self._reader = reader
        self._writer = writer
        self._next_id = 0
        self.server_info: dict = {}

    async def _rpc(self, method: str, params: dict | None = None) -> dict:
        self._next_id += 1
        request = {"jsonrpc": "2.0", "id": self._next_id, "method": method}
        if params is not None:
            request["params"] = params
        self._writer.write(json.dumps(request, separators=(",", ":")).encode() + b"\n")
        await self._writer.drain()
        while True:
            line = await self._reader.readline()
            if not line:
                raise ConnectionError("eurorack closed its MCP socket")
            response = json.loads(line)
            if response.get("id") != self._next_id:
                continue
            if "error" in response:
                error = response["error"]
                raise RuntimeError(f"eurorack {method}: {error.get('message', error)}")
            return response.get("result") or {}

    async def initialize(self) -> None:
        result = await self._rpc("initialize", {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {},
            "clientInfo": CLIENT_INFO,
        })
        self.server_info = result.get("serverInfo") or {}
        self._writer.write(b'{"jsonrpc":"2.0","method":"notifications/initialized"}\n')
        await self._writer.drain()

    async def list_tools(self):
        result = await self._rpc("tools/list")
        tools = [
            types.Tool(
                name=tool["name"],
                description=tool.get("description") or "",
                inputSchema=tool.get("inputSchema") or {},
            )
            for tool in result.get("tools") or []
        ]
        return SimpleNamespace(tools=tools)

    async def call_tool(self, name: str, arguments: dict):
        # A hung eurorack tool must not hold the session (and its lock) forever.
        result = await asyncio.wait_for(
            self._rpc("tools/call", {"name": name, "arguments": arguments or {}}),
            CALL_TIMEOUT_SECONDS,
        )
        return call_result(result)

    async def aclose(self) -> None:
        self._writer.close()


def call_result(result: dict):
    """Re-shape eurorack's tools/call result into the SDK's CallToolResult."""
    content = [
        types.TextContent(type="text", text=block.get("text", ""))
        for block in result.get("content") or []
        if block.get("type") == "text"
    ]
    return types.CallToolResult(
        content=content,
        structuredContent=result.get("structuredContent"),
        isError=bool(result.get("isError")),
    )


async def connect(path: Path | None = None) -> EurorackSession | None:
    """Attach to a running eurorack; return None so callers can serve without it."""
    path = socket_path() if path is None else path
    if path is None or not path.is_socket():
        return None
    try:
        reader, writer = await asyncio.wait_for(
            asyncio.open_unix_connection(str(path), limit=STREAM_LIMIT_BYTES),
            CONNECT_TIMEOUT_SECONDS,
        )
        session = EurorackSession(reader, writer)
        await asyncio.wait_for(session.initialize(), CONNECT_TIMEOUT_SECONDS)
    except (OSError, asyncio.TimeoutError, ValueError, ConnectionError, RuntimeError) as e:
        print(f"omarchy-audio-mcp: eurorack socket {path} refused ({e}); serving without its tools",
              file=sys.stderr)
        return None
    return session

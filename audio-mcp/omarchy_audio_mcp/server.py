import argparse
import asyncio
import os
import sys
from datetime import timedelta
from pathlib import Path

from mcp import ClientSession, StdioServerParameters, stdio_client, types
from mcp.server.fastmcp import FastMCP
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server

from . import eurorack_backend, mixer, pipewire, sketch_tools


# /////////////////////////////////////////////////////////////////////////////
# Local MCP server
#
# Offer PipeWire, ALSA, and REAPER through one stdio connection. The REAPER
# worker uses the already-installed total-reaper-mcp environment. Serialize
# calls to that worker because its bridge uses one numbered file per request.
# A running eurorack-omarchy adds its rack tools on the same connection; its
# XDG-socket server serializes one request per client, so eurorack calls sit
# behind a lock too. Without eurorack everything else serves unchanged.
# /////////////////////////////////////////////////////////////////////////////

async def serve(reaper: ClientSession, eurorack=None) -> None:
    local = FastMCP("omarchy-audio-mcp")
    pipewire.register(local)
    mixer.register(local)
    reaper_lock = asyncio.Lock()
    sketch_tools.register(local, reaper, reaper_lock)
    local_tools = {tool.name: tool for tool in await local.list_tools()}
    reaper_tools = {tool.name: tool for tool in (await reaper.list_tools()).tools}
    eurorack_tools = {}
    if eurorack is not None:
        try:
            eurorack_tools = {tool.name: tool for tool in (await eurorack.list_tools()).tools}
        except Exception as e:
            print(f"omarchy-audio-mcp: eurorack tools/list failed ({e}); serving without its tools",
                  file=sys.stderr)
    server = Server("omarchy-audio-mcp")
    eurorack_lock = asyncio.Lock()

    @server.list_tools()
    async def list_tools() -> list[types.Tool]:
        return list(local_tools.values()) + list(reaper_tools.values()) + list(eurorack_tools.values())

    @server.call_tool()
    async def call_tool(name: str, arguments: dict):
        if name in local_tools:
            return await local.call_tool(name, arguments)
        if name in reaper_tools:
            async with reaper_lock:
                # Let an in-flight edit finish cleaning up even if the client
                # cancels this call. Its REAPER action may already have run.
                task = asyncio.create_task(reaper.call_tool(name, arguments))
                try:
                    return await asyncio.shield(task)
                except asyncio.CancelledError:
                    await task
                    raise
        if name in eurorack_tools:
            async with eurorack_lock:
                return await eurorack.call_tool(name, arguments)
        raise ValueError(f"Unknown tool: {name}")

    async with stdio_server() as (reader, writer):
        await server.run(reader, writer, server.create_initialization_options())


async def run(reaper_python: Path, bridge_dir: Path) -> None:
    backend = Path(__file__).with_name("reaper_backend.py")
    env = {**os.environ, "REAPER_MCP_BRIDGE_DIR": str(bridge_dir)}
    params = StdioServerParameters(command=str(reaper_python), args=["-I", str(backend)], env=env)
    async with stdio_client(params) as (reader, writer):
        async with ClientSession(reader, writer, read_timeout_seconds=timedelta(seconds=120)) as reaper:
            await reaper.initialize()
            await serve(reaper, await eurorack_backend.connect())


def main() -> None:
    parser = argparse.ArgumentParser(description="Local PipeWire, ALSA, and REAPER MCP server")
    parser.add_argument("--reaper-python", type=Path, required=True, help="Python from the total-reaper-mcp environment")
    # An empty variable means unset (XDG Base Directory spec); Path("") would be the cwd.
    config_dir = Path(os.getenv("XDG_CONFIG_HOME") or Path.home() / ".config")
    default_dir = config_dir / "REAPER/Scripts/mcp_bridge_data"
    parser.add_argument("--bridge-dir", type=Path, default=os.getenv("REAPER_MCP_BRIDGE_DIR") or default_dir)
    args = parser.parse_args()
    # Keep the virtualenv path. Resolving its Python symlink can select the
    # system interpreter and lose the installed REAPER bridge.
    asyncio.run(run(args.reaper_python.expanduser().absolute(), args.bridge_dir.expanduser().resolve()))


if __name__ == "__main__":
    main()

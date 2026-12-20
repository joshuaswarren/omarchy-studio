import asyncio
import fcntl
import os
from pathlib import Path
from typing import Annotated
from uuid import uuid4

from mcp.server.fastmcp import FastMCP
from pydantic import Field


# /////////////////////////////////////////////////////////////////////////////
# REAPER tools
#
# Run in total-reaper-mcp's Python environment so Studio can reuse the installed
# bridge and read tools. Project mutations invoke the bundled ReaScript so each
# edit, including the Undo check, runs as one action in the active project.
# /////////////////////////////////////////////////////////////////////////////

Index = Annotated[int, Field(ge=0)]
Seconds = Annotated[float, Field(ge=0, le=86400)]
Gain = Annotated[float, Field(ge=-150, le=24)]
SECTION = "OmarchyStudioMCP"


def run_reaper_server() -> None:
    from server.bridge import bridge
    from server.dsl.tools import register_dsl_tools
    from server.tools import fx, tracks, transport

    mcp = FastMCP("omarchy-audio-mcp-reaper")
    lock = asyncio.Lock()
    script = str(Path(__file__).with_name("reaper_edit.lua"))

    # Expose only the DSL track listing, using the same resolver and context as
    # total-reaper-mcp. Keep the other DSL tools out of the Studio tool list.
    dsl = FastMCP("total-reaper-dsl")
    register_dsl_tools(dsl)

    async def call(function: str, *args):
        result = await bridge.call_lua(function, list(args))
        if not result.get("ok"):
            raise RuntimeError(result.get("error", f"REAPER {function} failed"))
        return result.get("ret")

    async def change(operation: str, *args, undo_label: str | None = None) -> dict[str, str]:
        label = undo_label or f"Studio: {operation.replace('_', ' ')} [{uuid4().hex[:12]}]"
        request = ":".join(str(field).encode().hex() for field in (operation, label, *args))
        async with lock:
            command = await call("AddRemoveReaScript", True, 0, script, False)
            if not isinstance(command, int) or command <= 0:
                raise RuntimeError("REAPER could not register the Studio edit action")
            try:
                await call("DeleteExtState", SECTION, "result", False)
                await call("SetExtState", SECTION, "request", request, False)
                await call("Main_OnCommand", command, 0)
                response = await call("GetExtState", SECTION, "result")
            finally:
                await call("DeleteExtState", SECTION, "request", False)
                await call("DeleteExtState", SECTION, "result", False)
                await call("AddRemoveReaScript", False, 0, script, False)
        status, _, result = (response or "").partition(":")
        if status != "ok":
            raise RuntimeError(result or "Studio edit did not return a result from REAPER")
        return {"undid": label} if operation == "undo" else {"undo_label": label, "result": result}

    @mcp.tool()
    async def reaper_list_tracks() -> str:
        """List tracks in the current REAPER project, including media and FX counts."""
        _, result = await dsl.call_tool("dsl_list_tracks", {})
        return result["result"]

    @mcp.tool()
    async def reaper_insert_track(index: Index) -> dict[str, str]:
        """Insert a track at a zero-based position and return its native Undo label."""
        return await change("insert_track", index)

    @mcp.tool()
    async def reaper_set_track_gain(track_index: Index, gain_db: Gain) -> dict[str, str]:
        """Set a track fader in dB and return its native Undo label."""
        return await change("set_track_gain", track_index, gain_db)

    @mcp.tool()
    async def reaper_add_effect(track_index: Index, effect_name: str) -> dict[str, str]:
        """Add an installed FX and return its zero-based index and native Undo label."""
        return await change("add_effect", track_index, effect_name)

    @mcp.tool()
    async def reaper_set_effect_parameter(
        track_index: Index, fx_index: Index, parameter_index: Index,
        value: Annotated[float, Field(ge=0, le=1)],
    ) -> dict[str, str]:
        """Set a normalized FX parameter from 0 to 1 and return its native Undo label."""
        return await change("set_effect_parameter", track_index, fx_index, parameter_index, value)

    @mcp.tool()
    async def reaper_insert_midi_note(
        track_index: Index, start: Seconds, end: Seconds,
        pitch: Annotated[int, Field(ge=0, le=127)],
        velocity: Annotated[int, Field(ge=1, le=127)],
    ) -> dict[str, str]:
        """Create a MIDI item with one note and return its native Undo label."""
        if end <= start:
            raise ValueError("End must follow start")
        return await change("insert_midi_note", track_index, start, end, pitch, velocity)

    @mcp.tool()
    async def reaper_set_level_automation(track_index: Index, time: Seconds, gain_db: Gain) -> dict[str, str]:
        """Set a point on an existing track Volume envelope and return its native Undo label."""
        return await change("set_level_automation", track_index, time, gain_db)

    @mcp.tool()
    async def reaper_import_media(
        track_index: Index,
        wav_path: Annotated[str, Field(min_length=1)],
        position_sec: Seconds,
    ) -> dict[str, str]:
        """Import a WAV onto a track at position_sec and return its native Undo label."""
        path = Path(wav_path).expanduser()
        try:
            path = path.resolve(strict=True)
        except FileNotFoundError as e:
            raise ValueError(f"WAV not found: {wav_path}") from e
        if path.suffix.lower() != ".wav":
            raise ValueError("wav_path must end with .wav")
        return await change("import_media", track_index, str(path), position_sec)

    @mcp.tool()
    async def reaper_undo_studio_edit(label: str) -> dict[str, str]:
        """Undo the supplied Studio edit if its label still tops the active project's Undo history."""
        if not label.startswith("Studio: "):
            raise ValueError("Use the undo_label returned by a Studio edit")
        return await change("undo", undo_label=label)

    for tool in (
        tracks.get_track_count, tracks.get_track_volume, fx.track_fx_get_count,
        fx.track_fx_get_name, fx.track_fx_get_param, fx.track_fx_get_param_count,
        fx.track_fx_get_param_name, transport.get_play_state, transport.get_cursor_position,
        transport.play, transport.pause, transport.stop, transport.set_edit_cursor_position,
    ):
        mcp.add_tool(tool, name=f"reaper_{tool.__name__}")

    mcp.run(transport="stdio")


def main() -> None:
    bridge_dir = Path(os.environ["REAPER_MCP_BRIDGE_DIR"])
    bridge_dir.mkdir(parents=True, exist_ok=True)
    with (bridge_dir / ".omarchy-audio-mcp.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit("A Studio MCP server already owns this REAPER bridge directory") from None
        run_reaper_server()


if __name__ == "__main__":
    main()

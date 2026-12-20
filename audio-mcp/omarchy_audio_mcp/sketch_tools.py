"""Opt-in Walzer sketch helpers for omarchy-audio-mcp (issue #21 follow-up).

Enabled when OMARCHY_STUDIO_SKETCH_MCP is set (any value other than 0/false/empty).
Requires WALZER_DIR or WALZER_RENDER (same contract as `omarchy-studio sketch`).
"""

from __future__ import annotations

import asyncio
import json
import os
import tempfile
from pathlib import Path
from typing import Annotated

from mcp.server.fastmcp import FastMCP
from pydantic import Field

Index = Annotated[int, Field(ge=0)]
Seconds = Annotated[float, Field(ge=0, le=86400)]


def enabled() -> bool:
    return os.environ.get("OMARCHY_STUDIO_SKETCH_MCP", "").strip().lower() not in (
        "",
        "0",
        "false",
        "no",
    )


def _studio_cli() -> str:
    return os.environ.get("OMARCHY_STUDIO", "omarchy-studio")


async def _run(argv: list[str]) -> str:
    proc = await asyncio.create_subprocess_exec(
        *argv,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
        env=os.environ.copy(),
    )
    out, _ = await proc.communicate()
    text = (out or b"").decode(errors="replace")
    if proc.returncode != 0:
        raise RuntimeError(text.strip() or f"{' '.join(argv)} failed")
    return text


def register(local: FastMCP, reaper, reaper_lock: asyncio.Lock) -> None:
    if not enabled():
        return

    @local.tool()
    async def studio_sketch_render(
        score_path: Annotated[str, Field(min_length=1)],
        track_index: Index = 0,
        position_sec: Seconds = 0,
        verify: bool = True,
        fetch_samples: bool = False,
    ) -> str:
        """Render a Walzer .music.js via omarchy-studio sketch, verify determinism, import WAV to REAPER."""
        score = Path(score_path).expanduser()
        if not score.is_file():
            raise ValueError(f"score not found: {score_path}")
        score = score.resolve()
        if not score.name.endswith(".music.js"):
            raise ValueError("score_path must be a .music.js file")

        cli = _studio_cli()
        with tempfile.TemporaryDirectory(prefix="studio-sketch-mcp.") as td:
            wav = Path(td) / f"{score.stem}.wav"
            render_cmd = [cli, "sketch", "render"]
            if fetch_samples:
                render_cmd.append("--fetch-samples")
            render_cmd.extend([str(score), str(wav)])
            render_out = await _run(render_cmd)
            verify_out = ""
            if verify:
                verify_cmd = [cli, "sketch", "verify"]
                if fetch_samples:
                    verify_cmd.append("--fetch-samples")
                verify_cmd.append(str(score))
                verify_out = await _run(verify_cmd)
            async with reaper_lock:
                imp = await reaper.call_tool(
                    "reaper_import_media",
                    {
                        "track_index": track_index,
                        "wav_path": str(wav),
                        "position_sec": position_sec,
                    },
                )
            undo = {}
            if getattr(imp, "structuredContent", None):
                undo = imp.structuredContent
            elif getattr(imp, "content", None):
                for block in imp.content:
                    if getattr(block, "type", None) == "text" and block.text:
                        try:
                            undo = json.loads(block.text)
                        except json.JSONDecodeError:
                            undo = {"result": block.text}
            return json.dumps(
                {
                    "score": str(score),
                    "track_index": track_index,
                    "position_sec": position_sec,
                    "render_log": render_out.strip(),
                    "verify_log": verify_out.strip(),
                    "reaper": undo,
                },
                indent=2,
            )

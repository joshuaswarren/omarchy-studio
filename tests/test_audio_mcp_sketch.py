"""Headless tests for the opt-in studio_sketch_render MCP tool (sketch_tools.py)."""

import asyncio
import json
import os
import sys
import types
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "audio-mcp"))

for name in ("mcp", "mcp.server", "mcp.server.fastmcp"):
    sys.modules.setdefault(name, types.ModuleType(name))


class FakeFastMCP:
    def __init__(self):
        self.tools = {}

    def tool(self):
        def deco(fn):
            self.tools[fn.__name__] = fn
            return fn
        return deco


class FakeReaper:
    def __init__(self):
        self.calls = []

    async def call_tool(self, name, arguments):
        self.calls.append((name, arguments))
        return types.SimpleNamespace(
            structuredContent={"undo_label": "Studio: import media [deadbeef]", "result": "0"},
        )


class SketchToolTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        import tempfile
        import shutil

        self._tmpdir = tempfile.mkdtemp(prefix="sketch-mcp-test.")
        self._rmtree = shutil.rmtree

    def tearDown(self):
        self._rmtree(self._tmpdir, ignore_errors=True)

    def _wrote_score(self):
        score = Path(self._tmpdir) / "idea.music.js"
        score.write_text("song()\n", encoding="utf-8")
        return score

    def _load_sketch_tools(self):
        sys.modules["mcp.server.fastmcp"].FastMCP = FakeFastMCP
        sys.modules.pop("omarchy_audio_mcp.sketch_tools", None)
        from omarchy_audio_mcp import sketch_tools

        return sketch_tools

    async def test_disabled_without_env(self):
        sketch_tools = self._load_sketch_tools()
        os.environ.pop("OMARCHY_STUDIO_SKETCH_MCP", None)
        local = FakeFastMCP()
        sketch_tools.register(local, FakeReaper(), asyncio.Lock())
        self.assertNotIn("studio_sketch_render", local.tools)

    async def test_render_verify_and_import(self):
        sketch_tools = self._load_sketch_tools()
        score = self._wrote_score()
        fake_cli = Path(self._tmpdir) / "fake-omarchy-studio"
        fake_cli.write_text(
            """#!/usr/bin/env bash
set -euo pipefail
cmd=$1; sub=$2; shift 2
if [ "$cmd" = sketch ] && [ "$sub" = render ]; then
  while [ "${1:-}" = --fetch-samples ]; do shift; done
  src=$1; out=$2
  printf 'pcm' > "$out"
  echo render-ok
elif [ "$cmd" = sketch ] && [ "$sub" = verify ]; then
  echo verify-ok
else
  echo "bad: $cmd $sub $*" >&2; exit 1
fi
""",
            encoding="utf-8",
        )
        fake_cli.chmod(0o755)
        os.environ["OMARCHY_STUDIO_SKETCH_MCP"] = "1"
        os.environ["OMARCHY_STUDIO"] = str(fake_cli)
        try:
            local = FakeFastMCP()
            reaper = FakeReaper()
            sketch_tools.register(local, reaper, asyncio.Lock())
            fn = local.tools["studio_sketch_render"]
            body = json.loads(await fn(str(score), 1, 2.5, True, False))
            self.assertEqual(body["track_index"], 1)
            self.assertIn("render-ok", body["render_log"])
            self.assertIn("verify-ok", body["verify_log"])
            self.assertEqual(reaper.calls[0][0], "reaper_import_media")
            self.assertEqual(reaper.calls[0][1]["position_sec"], 2.5)
        finally:
            os.environ.pop("OMARCHY_STUDIO_SKETCH_MCP", None)
            os.environ.pop("OMARCHY_STUDIO", None)


if __name__ == "__main__":
    unittest.main()

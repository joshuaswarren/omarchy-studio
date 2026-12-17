"""Run against a disposable REAPER project and isolated PipeWire graph."""

import argparse
import asyncio
import json
import os
import sys

from mcp import ClientSession, StdioServerParameters, stdio_client


# /////////////////////////////////////////////////////////////////////////////
# Scratch mix verification
#
# Link the test mix, measure a real Volume envelope change, and confirm REAPER
# Undo restores the measured loudness. Remove the temporary links on exit.
# /////////////////////////////////////////////////////////////////////////////

async def demo(args):
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "omarchy_audio_mcp.server", "--reaper-python", args.reaper_python,
              "--bridge-dir", args.bridge_dir],
        env=dict(os.environ),
    )
    async with stdio_client(params) as (reader, writer):
        async with ClientSession(reader, writer) as session:
            await session.initialize()

            async def call(tool, **arguments):
                response = await session.call_tool(tool, arguments)
                if response.isError:
                    raise RuntimeError(f"{tool}: {response.content}")
                return response.structuredContent or [block.text for block in response.content]

            graph = (await call("pipewire_graph"))["result"]
            ports = {
                obj["info"]["props"]["port.alias"]: obj["id"]
                for obj in graph if obj["type"].endswith(":Port")
            }
            linked = []
            try:
                for output, destination in zip(args.output, args.destination, strict=True):
                    pair = {"output_port": ports[output], "input_port": ports[destination]}
                    await call("pipewire_wire_ports", **pair)
                    linked.append(pair)

                async def measure():
                    await call("reaper_set_edit_cursor_position", time=0)
                    await call("reaper_play")
                    try:
                        return await call("pipewire_measure", target_serial=args.sink_serial, seconds=3)
                    finally:
                        await call("reaper_stop")

                before = await measure()
                print(f"Before: {json.dumps(before)}", flush=True)
                change = await call(
                    "reaper_set_level_automation", track_index=0, time=0, gain_db=-9,
                )
                print(f"Edit: {json.dumps(change)}", flush=True)
                try:
                    after = await measure()
                    print(f"After: {json.dumps(after)}", flush=True)
                finally:
                    await call("reaper_undo_studio_edit", label=change["undo_label"])
                restored = await measure()
                print(f"Undo: {json.dumps(restored)}", flush=True)
                assert after["integrated_lufs"] < before["integrated_lufs"] - 3
                assert abs(restored["integrated_lufs"] - before["integrated_lufs"]) <= 0.2
                if "masking_pairs" in before:
                    # B2.2: the level automation must move the masking story the
                    # same way it moves loudness, and Undo must restore it.
                    # depth_db is a float from a second live capture, so compare
                    # the pair set exactly and depth within tolerance.
                    def _pair_set(rows):
                        return {(r["masker_hz"], r["masked_hz"]) for r in rows}

                    def _depth_map(rows):
                        return {(p["masker_hz"], p["masked_hz"]): p["depth_db"]
                                for p in rows}

                    def _depth_ok():
                        b = _depth_map(before["masking_pairs"])
                        r = _depth_map(restored["masking_pairs"])
                        return b.keys() == r.keys() and all(
                            abs(b[k] - r[k]) <= 0.5 for k in b)

                    # The level edit "moves" masking if the audible pair set
                    # changes OR a pair's depth moves beyond capture noise.
                    b = _depth_map(before["masking_pairs"])
                    a = _depth_map(after["masking_pairs"])
                    moved = _pair_set(before["masking_pairs"]) != _pair_set(
                        after["masking_pairs"]) or any(
                            k not in a or abs(b[k] - a[k]) > 0.5 for k in b)
                    assert moved
                    assert _pair_set(restored["masking_pairs"]) == _pair_set(
                        before["masking_pairs"])
                    assert _depth_ok()
                    print("B2.2 masking: moved by the edit, restored by Undo", flush=True)
                else:
                    print(
                        "B2.2 masking skipped: pipewire_measure returned no ear "
                        "telemetry (set OMARCHY_STUDIO_EAR_BIN to a built ear)",
                        flush=True,
                    )
            finally:
                for pair in reversed(linked):
                    await call("pipewire_wire_ports", **pair, connect=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reaper-python", required=True)
    parser.add_argument("--bridge-dir", required=True)
    parser.add_argument("--sink-serial", required=True, type=int)
    parser.add_argument("--output", nargs=2, required=True)
    parser.add_argument("--destination", nargs=2, required=True)
    asyncio.run(demo(parser.parse_args()))


if __name__ == "__main__":
    main()

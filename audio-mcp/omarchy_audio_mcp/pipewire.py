import json
import os
import re
import shutil
import subprocess
import subprocess as _stdlib_subprocess
import tempfile
from pathlib import Path

from mcp.server.fastmcp import FastMCP

from .system_command import run


# /////////////////////////////////////////////////////////////////////////////
# PipeWire commands
#
# Read the graph through PipeWire and use its settings and link tools for
# changes. Run one-shot commands with a timeout so a missing daemon fails
# the tool call promptly.
# /////////////////////////////////////////////////////////////////////////////

def register(mcp: FastMCP) -> None:
    @mcp.tool()
    def pipewire_graph() -> list[dict]:
        """List PipeWire devices, nodes, ports, and links with IDs and port names."""
        graph = json.loads(run("pw-dump"))
        return [
            entry for entry in graph
            if entry["type"].rsplit(":", 1)[-1] in {"Device", "Node", "Port", "Link"}
        ]

    @mcp.tool()
    def pipewire_settings() -> str:
        """Read the current PipeWire graph clock settings and forced overrides."""
        return run("pw-metadata", "-n", "settings")

    @mcp.tool()
    def pipewire_set_clock(setting: str, value: int) -> str:
        """Force graph 'quantum' in frames or 'rate' in Hz. Pass 0 to clear that override."""
        limits = {"quantum": (16, 8192), "rate": (8000, 384000)}
        if setting not in limits:
            raise ValueError("setting must be quantum or rate")
        minimum, maximum = limits[setting]
        if value != 0 and not minimum <= value <= maximum:
            raise ValueError(f"value must be 0 or between {minimum} and {maximum}")
        run("pw-metadata", "-n", "settings", "0", f"clock.force-{setting}", str(value))
        return pipewire_settings()

    @mcp.tool()
    def pipewire_set_profile(device_id: int, profile_index: int) -> str:
        """Switch a device to a profile index from the Device's EnumProfile list."""
        if device_id <= 0 or profile_index < 0:
            raise ValueError("Use a positive device ID and a nonnegative profile index")
        run("wpctl", "set-profile", str(device_id), str(profile_index))
        return run("pw-cli", "enum-params", str(device_id), "Profile")

    @mcp.tool()
    def pipewire_create_bus(name: str) -> list[dict]:
        """Create a stereo virtual sink with monitor ports for loopback or combining devices."""
        if not re.fullmatch(r"[a-z][a-z0-9_]{0,47}", name):
            raise ValueError("Use a short lowercase name with letters, digits, or underscores")
        node_name = f"omarchy_studio_bus_{name}"
        if any(node.get("info", {}).get("props", {}).get("node.name") == node_name
               for node in pipewire_graph()):
            raise ValueError("A Studio bus with that name already exists")
        properties = (
            "{ factory.name = support.null-audio-sink "
            f"node.name = {node_name} media.class = Audio/Sink "
            "object.linger = true audio.position = [ FL FR ] }"
        )
        run("pw-cli", "create-node", "adapter", properties)
        # Return the graph so callers can use the bus's new node and port IDs.
        return pipewire_graph()

    @mcp.tool()
    def pipewire_remove_bus(serial: int) -> str:
        """Remove a Studio virtual bus by its PipeWire object.serial."""
        for entry in pipewire_graph():
            props = entry.get("info", {}).get("props", {})
            if (entry["type"].endswith(":Node")
                    and str(props.get("object.serial")) == str(serial)
                    and props.get("node.name", "").startswith("omarchy_studio_bus_")
                    and props.get("factory.name") == "support.null-audio-sink"):
                run("pw-cli", "destroy", str(entry["id"]))
                return "Removed"
        raise ValueError("Object serial does not identify a Studio virtual bus")

    @mcp.tool()
    def pipewire_wire_ports(output_port: int, input_port: int, connect: bool = True) -> str:
        """Link or unlink two graph port IDs for loopback or multi-device routing."""
        if output_port <= 0 or input_port <= 0:
            raise ValueError("Use positive PipeWire port IDs")
        operation = () if connect else ("-d",)
        run("pw-link", *operation, str(output_port), str(input_port))
        return "Connected" if connect else "Disconnected"

    @mcp.tool()
    def pipewire_xrun_counters() -> list[dict]:
        """Read pw-top's ERR counters, which include xruns and other errors."""
        rows = run("pw-top", "-b", "-n", "2").rsplit("S   ID", 1)[-1].splitlines()
        counters = []
        for row in rows:
            columns = row.split(maxsplit=9)
            if len(columns) == 10 and columns[1].isdigit() and columns[8].isdigit():
                counters.append({
                    "id": int(columns[1]), "errors": int(columns[8]), "format_and_name": columns[9],
                })
        return counters

    @mcp.tool()
    def pipewire_measure(target_serial: int, seconds: int = 4) -> dict[str, float | None]:
        """Measure integrated LUFS and true peak on an explicitly selected stereo source or sink monitor."""
        if target_serial <= 0 or not 2 <= seconds <= 15:
            raise ValueError("Provide a positive node serial and a duration from 2 to 15 seconds")
        nodes = pipewire_graph()
        matching = [
            node.get("info", {}).get("props", {}) for node in nodes
            if node["type"].endswith(":Node")
        ]
        target = next((node for node in matching if str(node.get("object.serial")) == str(target_serial)), None)
        if target is None or target.get("media.class") not in {"Audio/Sink", "Audio/Source"}:
            raise ValueError("Choose the object.serial of an Audio/Sink or Audio/Source")
        with tempfile.TemporaryDirectory(prefix="studio-measure-") as directory:
            wav = str(Path(directory) / "capture.wav")
            properties = {"node.dont-fallback": True, "node.dont-reconnect": True}
            if target["media.class"] == "Audio/Sink":
                properties["stream.capture.sink"] = True
            frames = seconds * 48000
            capture = subprocess.run(
                ["pw-record", "--target", str(target_serial), "--properties", json.dumps(properties),
                 "--rate", "48000", "--channels", "2", "--format", "f32",
                 "--sample-count", str(frames), wav],
                capture_output=True, text=True, timeout=seconds + 6,
            )
            # PipeWire 1.6.12 can return 1 when --sample-count completes. Verify
            # the WAV frame count before accepting that exit status.
            if capture.returncode not in (0, 1) or not Path(wav).is_file():
                raise RuntimeError(capture.stderr.strip() or f"pw-record exited with {capture.returncode}")
            captured_frames = run(
                "ffprobe", "-v", "error", "-select_streams", "a:0",
                "-show_entries", "stream=duration_ts", "-of", "csv=p=0", wav,
            ).strip()
            if captured_frames != str(frames):
                raise RuntimeError(f"PipeWire capture returned {captured_frames} frames; expected {frames}")
            result = subprocess.run(
                ["ffmpeg", "-nostdin", "-hide_banner", "-i", wav,
                 "-af", "ebur128=peak=true", "-f", "null", "-"],
                capture_output=True, text=True, timeout=15, check=True,
            )
            summary = result.stderr.rsplit("Summary:", 1)[-1]
            loudness = re.search(r"\bI:\s+(-?[\d.]+) LUFS", summary)
            peak = re.search(r"Peak:\s+(-?[\d.]+|-inf) dBFS", summary)
            if loudness is None or peak is None:
                raise RuntimeError("FFmpeg did not report integrated loudness and true peak")
            measurement = {
                "integrated_lufs": float(loudness[1]),
                "true_peak_dbtp": float(peak[1]) if peak[1] != "-inf" else None,
            }
            ear_bin = os.environ.get("OMARCHY_STUDIO_EAR_BIN") or shutil.which("omarchy-studio-ear")
            if ear_bin:
                # B2.2: full deterministic meter set from ear (spectrum, masking
                # pairs, correlation, crest); ffmpeg ebur128 stays the core, so
                # only keys the core does not already carry get merged.
                try:
                    ear = subprocess.run(
                        [ear_bin, wav], capture_output=True, text=True, timeout=15,
                    )
                except (OSError, _stdlib_subprocess.TimeoutExpired):
                    ear = None  # missing binary or hung meter: keep ebur128 core
                if ear is not None and ear.returncode == 0 and ear.stdout.strip():
                    try:
                        ear_json = json.loads(ear.stdout.strip().splitlines()[-1])
                    except (json.JSONDecodeError, IndexError):
                        ear_json = None  # keep the ebur128 core on any ear surprise
                    if isinstance(ear_json, dict):
                        for k, v in ear_json.items():
                            measurement.setdefault(k, v)
            return measurement

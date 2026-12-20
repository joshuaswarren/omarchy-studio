# Omarchy Audio MCP

One local MCP server for PipeWire, ALSA hardware controls, and REAPER 7. It uses
the Lua bridge and Python environment from an existing Linux installation of
total-reaper-mcp.

## Run it

Install this package in an isolated environment. Keep the Python executable
from the total-reaper-mcp environment available.

```sh
cd audio-mcp
uv venv
uv pip install .
```

Point your MCP client at the installed `omarchy-audio-mcp` executable with
`--reaper-python /path/to/total-reaper-mcp/.venv/bin/python`. If REAPER uses a
separate resource directory, also pass
`--bridge-dir /path/to/REAPER/Scripts/mcp_bridge_data`. Start REAPER with the
total-reaper-mcp Lua bridge loaded. Run one MCP worker per bridge directory.
If an existing client launches standalone total-reaper-mcp for that directory,
stop that server before starting Omarchy Audio MCP. The bridge uses numbered
request files shared by both servers.

Audio tools use PipeWire, WirePlumber, and ALSA utilities on `PATH`.
`pipewire_measure` also uses `ffmpeg` and `ffprobe`.

## Tools

- Use `pipewire_graph` to find devices and ports. The clock tool forces a
  quantum or sample rate. Pass zero to clear an override. The profile tool
  uses the index from the device's `EnumProfile` list.
- Use `pipewire_create_bus` to make a stereo virtual sink with monitor ports.
  Link ports for loopback or to combine channels from multiple devices. Use
  `pipewire_remove_bus` with its `object.serial` to clean up the bus. The
  xrun tool reports PipeWire's `ERR` counters, which include other errors.
- Use `alsa_cards` and `alsa_mixer_controls` to find hardware controls.
  `alsa_mixer_set` takes a card ID, control number, and ALSA value. Hardware
  switches can affect monitoring, gain, and phantom power immediately.
- REAPER tools address zero-based tracks and FX in the active project.
  Track, MIDI, FX, level automation, and `reaper_import_media` edits return a
  native Undo label. Undo from REAPER itself or pass that label to
  `reaper_undo_studio_edit`.
  The tool checks the top Undo entry before changing the project. The level
  automation tool edits an existing track Volume envelope.
- `pipewire_measure` captures two to fifteen seconds from the specified source
  or sink monitor and reports integrated LUFS and true peak. This uses an
  ordinary PipeWire capture stream and FFmpeg. Studio Ear's masking analysis
  and the B2.2 release gate are tracked separately.

## eurorack-omarchy

When `eurorack-omarchy` is running, its rack tools join this server
automatically. The server probes `$XDG_RUNTIME_DIR/eurorack.sock` at startup
(`EURORACK_MCP_SOCKET` overrides the path; an empty value disables it) and
merges the app's 21 tools — `get_rack`, `apply_draft`, `perform_controls`,
`measure_audio`, `inspect_modules`, and the rest — after the local and
REAPER tools. Without eurorack, or if the socket refuses, the server logs
one stderr line and serves unchanged. See
[docs/eurorack-interop.md](../docs/eurorack-interop.md) for the wire contract.

The [scratch-project receipt](../receipts/2026-12-06-audio-mcp-reaper.md) lists the
fixture, exact MCP calls, and observed results.

### Walzer sketch (opt-in)

Set `OMARCHY_STUDIO_SKETCH_MCP=1` to expose `studio_sketch_render`, which runs
`omarchy-studio sketch render` and `sketch verify` on a `.music.js` score (requires
`WALZER_DIR` or `WALZER_RENDER` like the CLI), then imports the WAV with
`reaper_import_media`. Point `OMARCHY_STUDIO` at a non-installed CLI path when testing.

# Audio MCP scratch mix with REAPER 7

Test host was an Intel NUC NUC10i5FNK, Linux `7.3.6-11-omarchy`, PipeWire
`1.6.12`, WirePlumber `0.5.19`, REAPER `7.86/linux-x86_64` and
total-reaper-mcp at `5e87d523aebda41682242f69fa2ca487289d72e3`. REAPER ran
in a disposable configuration inside headless Sway. PipeWire and WirePlumber
ran on a separate socket with hardware discovery disabled. The mix played at
48 kHz with the test graph's 256-frame quantum into a virtual stereo sink.
The audio capture used that sink's monitor.

## Mix exercise

Generate a stereo 220 Hz lead and a quieter 225 Hz bed.

```sh
ffmpeg -v error -f lavfi -i 'sine=frequency=220:sample_rate=48000:duration=90' -ac 2 lead.wav
ffmpeg -v error -f lavfi -i 'sine=frequency=225:sample_rate=48000:duration=90' -af volume=0.5 -ac 2 bed.wav
```

In a disposable REAPER session, put the lead and bed on their own tracks at
time zero, in that order. Enable the lead's Volume envelope and load REAPER's
JACK device through PipeWire. Use an unlinked virtual stereo sink. Set
`PIPEWIRE_RUNTIME_DIR` to the directory for the test socket and substitute
the corresponding port names, sink serial, and local executable paths.

```sh
python audio-mcp/tests/reaper_mix_demo.py \
  --reaper-python /path/to/total-reaper-mcp/.venv/bin/python \
  --bridge-dir /path/to/test/REAPER/Scripts/mcp_bridge_data \
  --sink-serial 31 \
  --output REAPER:out1 REAPER:out2 \
  --destination 'Studio test sink:playback_FL' 'Studio test sink:playback_FR'
```

The mix request was to bring the lead down so it sits closer to the bed.
The demo links REAPER's two outputs, plays from time zero, and measures
three seconds of the mix. It applies a −9 dB Volume envelope point to track 0
at time zero via `reaper_set_level_automation`, measures the mix again,
calls `reaper_undo_studio_edit` using the label returned by REAPER, and measures
the restored mix. It unlinks the test ports at the end.

```text
Before: {"integrated_lufs": -21.0, "true_peak_dbtp": -17.6}
Edit: {"undo_label": "Studio: set level automation [a4ec27652d89]", "result": ""}
After: {"integrated_lufs": -26.2, "true_peak_dbtp": -22.4}
Undo: {"integrated_lufs": -21.0, "true_peak_dbtp": -17.6}
```

## Other control checks

- `pipewire_set_clock` set `quantum=64` and `rate=48000` on the isolated graph.
  Metadata readback showed both values. Passing `value=0` cleared each override.
  The MCP xrun tool returned graph counters. The mix measurement above ran
  at the graph's default quantum.
- `pipewire_create_bus` created a stereo sink. `pipewire_remove_bus` accepted
  the sink's object serial and removed it. The mix exercise linked and unlinked
  REAPER's two output ports through MCP.
- On the Scarlett 2i2 3rd Gen, `alsa_mixer_controls(card="USB")` identified
  Direct Monitor as control 12. `alsa_mixer_set(card="USB", control_id=12,
  value="0")` read back `values=0` (Off), matching the starting value.
- Separate REAPER calls inserted a track, inserted a MIDI item containing one
  note, added ReaEQ, and changed its first parameter. Native Undo restored
  the original FX parameter and removed the additions. An attempt to undo the
  earlier track insertion while the MIDI edit topped Undo returned an error.
- The track fader changed from 0.00 to −6.00 dB. The native Undo tool restored
  it to 0.00 dB. REAPER reported playback state 1 after the play call and
  accepted stop.

A second isolated PipeWire and WirePlumber instance exposed the NUC's built-in
audio card with no streams attached. `pipewire_set_profile` on device 42 switched
it to profile 0, then restored profile 21. The tool read back both profiles.

```text
Built-in Audio profile 0: off
Built-in Audio profile 21: input:analog-stereo
```

B2.2 remains open for the Studio Ear integration and a masking delta.

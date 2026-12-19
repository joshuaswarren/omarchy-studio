# eurorack-omarchy interop notes

Verified against `orderandchaos-mkII/eurorack-omarchy` (December 2026).

## MCP socket contract

- eurorack serves MCP as JSON-RPC 2.0 over `QLocalServer` at
  `$XDG_RUNTIME_DIR/eurorack.sock`. Framing is one compact JSON object per
  line in both directions; messages without `id` are notifications and get
  no reply.
- Protocol version `2024-11-05`. `initialize` answers `protocolVersion`,
  `serverInfo: {name: "eurorack", version: "0.1.0"}`, `capabilities:
  {tools:{}}`; it accepts any `clientInfo` — we send ours
  (`omarchy-audio-mcp`). Clients must then send `notifications/initialized`.
- `tools/list` returns 21 tools (`get_rack`, `describe_modules`,
  `validate_script`, `apply_draft`, `map_midi_cc`, `perform_controls`,
  `debug_rack`, `measure_audio`, `inspect_modules`, `new_rack`,
  `set_playback`, `add_module`, `remove_module`, `connect_cable`,
  `disconnect_cable`, `present_step`, `edit_gate_velocity`, `edit_spacer`,
  `probe_socket`, `save_patch`, `load_patch`).
- `tools/call` results carry `content` (one `{"type":"text"}` block holding
  the JSON payload), the same payload again as `structuredContent`, and
  `isError` only on failure. A JSON-RPC `error` object means the method or
  transport failed; `isError` means the tool ran and refused.
- The server serializes one request per connection (busy flag), so our
  client serializes calls behind a lock instead of pipelining.

## What omarchy-audio-mcp does with it

`omarchy_audio_mcp.eurorack_backend.connect()` probes the socket (or
`EURORACK_MCP_SOCKET` when set — empty disables) and merges eurorack's tools
onto the combined stdio server after the local and REAPER tools. When
eurorack is absent, refuses, or errors on `tools/list`, the server logs one
stderr line and serves unchanged.

Limits of the first version: the session does not reconnect — if the
eurorack app restarts, its calls raise `ConnectionError` until the Studio
server restarts, while `tools/list` still advertises the rack tools.
`tools/call` is bounded at 120 s; a single JSON-RPC line may carry up to
8 MiB (asyncio's 64 KiB default is raised).

## DSP render-parity pattern adopted

eurorack's tests render the engine offline (`renderOfflineFrames`, seeded
`Pcg32` inputs), record to 24-bit WAV through libsndfile, and assert the
artifact matches the in-memory buffer to `< 1e-6`. `tests/test_clap_render.sh`
section 2b does the same for `synth render`: it recomputes the seeded
xorshift32 stimulus in Python and asserts `noise.wav`, `stress6db.wav`,
`silence.wav`, and `impulse.wav` payloads match bit-exact — an independent
reference, not the renderer compared to itself.

## PipeWire low-quantum profile option adopted

eurorack honors `PIPEWIRE_LATENCY` (`frames/rate`, e.g. `64/48000`) on its
own stream and retunes quantum live via `pw_stream_update_properties` with
xrun-driven escalation tiers (1024/2048/4096 @ 48 kHz, doubled at 96 kHz).
`omarchy-studio-ear tap --latency 64/48000` now sets `PIPEWIRE_LATENCY` on
its `pw-record` child the same way; malformed values are refused before the
recorder spawns. The graph-level quantum still belongs to
`omarchy-studio quantum set` — the flag pins the tap's own stream only.

## Packaging facts: why eurorack's CI 404s on omacom/omarchy-pkgs

- eurorack's CI fetches
  `https://raw.githubusercontent.com/omacom/omarchy-pkgs/master/pkgbuilds/<repo>/PKGBUILD`.
- `omacom/omarchy-pkgs` holds 426 `pkgbuilds/` directories and **none named
  `eurorack` or `eurorack-omarchy`** — both paths 404. The package was never
  added; it is not an auth, branch, or path-shape problem.
- Fix (when wanted): add `pkgbuilds/eurorack-omarchy/PKGBUILD` to
  `omacom/omarchy-pkgs`, matching this repo's own promotion plan
  (`Install > Audio > Omarchy Studio` once `GATES.md` passes).
- Scope: `omacom/omarchy-mac-installer` is off-limits per standing rules;
  nothing here touches it.

## Green-head alignment (2026-12-18, upstream `65f26b1`)

- `tools/list` now returns **23 tools**: the 21 above plus
  `set_audio_config` (switch `sampleRate` 48000/96000 and PipeWire
  `latencyProfile`) and `render_wav` (deterministic 0.25–60 s offline
  render to a 24-bit stereo WAV, `float32Sha256` + mastering report in
  the payload). The merge is generic, so both are served without client
  changes; `tests/test_audio_mcp_eurorack.py` pins them.
- `get_rack` is Patch Schema v3 and carries `playbackHealth`
  (`sampleRate`, `latencyProfile`, `quantumFrames`, `nominalLatencyMs`,
  `explicitLatencyEnv`, `renderLoadPercent`, `xrunCount`) and `routing`
  (`mcpSocketPath`, `pipewireNodeName`, MIDI port state) alongside the
  rack JSON.
- `initialize` negotiates `2024-11-05` / `2025-03-26` / `2025-06-18`; our
  client stays on `2024-11-05` and the server answers in kind. JSON-RPC
  notifications (our `notifications/initialized`) are forwarded
  non-blockingly upstream — the 60 s stdio-bridge handshake stall is
  fixed on their side; the direct socket path never waited on them.
- Latency profiles, as upstream defines and reports them:
  `balanced` 1024 frames @ 48 kHz (~21.3 ms, default; adapts to
  2048/4096 on wireless sinks or xruns), `studio` 256 (~5.3 ms), `live`
  128 (~2.7 ms); frames double at 96 kHz; a `PIPEWIRE_LATENCY` env
  override always wins.
- Studio side alignment: `omarchy-studio quantum profile
  balanced|studio|live` (bare `quantum studio` works too) forces the
  graph quantum to the same 1024/256/128 frames, so `clock.force-quantum`
  and eurorack's stream quantum agree by default. The two stay
  independent: the graph quantum is Studio's call (as before), the
  app's stream profile is eurorack's own `set_audio_config` merged tool.

## Sample-patch batch conformance (2026-12-19)

Upstream's `eurorack-conformance` (`docs/conformance.md` upstream) is a headless C++17 CLI linked
against `eurorack_core`; it needs no display, PipeWire daemon or audio hardware, but building it
needs the Qt 6, libpipewire, ALSA and libsndfile development packages. `benchmarks/eurorack_batch.py`
drives its `record`/`verify` over the 60 patches in upstream `samples/` at block 128 / 48 kHz and
checks render success, finite output, run-to-run SHA-256 determinism and the Live-quantum deadline
in the manifest. Measured on upstream `65f26b11`: 60/60 byte-exact between two records and under
`verify --strict`, 0 non-finite and 0 subnormal samples. See
`receipts/2026-12-19-eurorack-sample-batch-conformance.md`; timing from that run is a loaded-host
report, not a deadline claim.

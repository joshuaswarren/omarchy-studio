# Receipts

Dated hardware benchmark and gate-verification receipts live here as `YYYY-MM-DD-<slug>.md`.

Each receipt must include:

- Hardware model (no private hostnames or IPs) and audio interface model
- Kernel, PipeWire, DAW, and commit SHA
- Exact commands executed
- Raw measurements (before/after where applicable) and pass/fail against [`../GATES.md`](../GATES.md)

Consolidated DAW latency receipt (all three DAWs in one document, measured values, cycle-count
reading, gate status): [2026-12-30-pipewire-daw-latency.md](2026-12-30-pipewire-daw-latency.md)

CLAP host load and latency, all three DAWs on one machine: [Bitwig, REAPER, Ardour](2026-12-31-clap-host-load.md)

Latest prompt-to-CLAP build and test results: [after #118](2026-12-31-g20-prompt-to-clap-post-118.md)

Per-DAW latency receipt templates:

- REAPER PipeWire-JACK: [setup and cable procedure](../docs/reaper-pipewire-latency.md) · [workflow guide](../docs/reaper-pro-audio-workflow.md) · [setup checks](2026-12-30-reaper-setup-verification.md) · [receipt template](2026-12-26-reaper-pipewire-latency-template.md) · [measured virtual loopback](2026-12-26-reaper-pipewire-latency.md)
  - virtual-loop replication on a second host (AMD EPYC 7443P LXC, PipeWire 1.4.2, 2026-12-31): [receipt](2026-12-31-reaper-pipewire-virtual-loopback-rtl.md)
  - [Omarchy Pro Audio measurement](2027-01-01-reaper-omarchy-proaudio-rtl.md): 1.333 ms at 64 frames and 2.667 ms at 128 frames, both at 48 kHz, software return only.
- Ardour PipeWire-JACK: [setup and cable procedure](../docs/ardour-pipewire-latency.md) · [workflow guide](../docs/ardour-pro-audio-workflow.md) · [receipt template](2026-12-26-ardour-pipewire-latency-template.md) · [measured virtual loopback](2026-12-27-ardour-pipewire-latency.md)
  - hardware-clocked graph with a pass-through control client (MacBook Pro M1 Max, Ardour 9.10, PipeWire 1.6.12): [receipt](../docs/pro-audio/ardour-pipewire-receipt.md) · [summary and raw](2026-12-27-ardour-pipewire-64.md)
  - 48 kHz / 32-sample in-graph round trip on a hardware-clocked graph, with qpwgraph screenshot (MacBook Pro M1 Max, Ardour 9.10, PipeWire 1.6.12): [receipt](ardour-pipewire-latency.md)
- [Bitwig Studio PipeWire latency receipt template](2026-12-26-bitwig-pipewire-latency-template.md)
- Bitwig Studio PipeWire-JACK: [setup and cable procedure](../docs/bitwig-pipewire-latency.md) · [receipt template](2026-12-26-bitwig-pipewire-latency-template.md) · [measured virtual loopback](2026-12-29-bitwig-pipewire-latency.md) (Bitwig 6.0.11, PipeWire 1.4.2, container lab) · [condensed receipt](../docs/pro-audio/bitwig-pipewire-receipt.md), guarded in CI by `tests/test_bitwig_low_latency.py`
- Bitwig Studio Track B3 instrument verification: [drum-plate CLAP load, note-on/off, xruns; recall blocked in demo mode](2027-01-02-bitwig-track-b3-instrument.md)

Workflow verification (not a latency receipt):

- Music/podcast record → mix → export on PipeWire: [guide](../docs/music-podcast-workflow.md) · [receipt](2026-12-30-music-podcast-pipewire-workflow.md) (REAPER 7.86, PipeWire 0.3.65, container lab, 48 kHz / 128 frames; raw in [pipe-audio/workflow-48000-128/](pipe-audio/workflow-48000-128/))

Screen capture and local OCR (G26):

- Offline M1 8 GiB VM 720p desktop region capture-to-OCR (`eye/omarchy_studio_eye.py`, `scrot` + local `tesseract 5.5.6`, `unshare -n` + `strace` zero non-UNIX network syscalls, 200.0–462.1 ms / median 310.4 ms across 10 runs): [receipt](2027-01-01-g26-m1-8g-vm-720p-ocr.md) · [earlier fixture receipt](2026-12-27-g26-eye-ocr.md) · [1080p replay JSON](2026-12-29-screen-to-action.json)

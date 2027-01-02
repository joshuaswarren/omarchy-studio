# Receipts

Dated hardware benchmark and gate-verification receipts live here as `YYYY-MM-DD-<slug>.md`.

Each receipt must include:
- Hardware model (no private hostnames or IPs) and audio interface model
- Kernel, PipeWire, DAW, and commit SHA
- Exact commands executed
- Raw measurements (before/after where applicable) and pass/fail against [`../GATES.md`](../GATES.md)

Per-DAW latency receipt templates:
- REAPER PipeWire-JACK: [setup and cable procedure](../docs/reaper-pipewire-latency.md) · [receipt template](2026-12-26-reaper-pipewire-latency-template.md) · [measured virtual loopback](2026-12-26-reaper-pipewire-latency.md)
- Ardour PipeWire-JACK: [setup and cable procedure](../docs/ardour-pipewire-latency.md) · [receipt template](2026-12-26-ardour-pipewire-latency-template.md) · [measured virtual loopback](2026-12-27-ardour-pipewire-latency.md)
  - hardware-clocked graph with a pass-through control client (MacBook Pro M1 Max, Ardour 9.10, PipeWire 1.6.12): [receipt](../docs/pro-audio/ardour-pipewire-receipt.md) · [summary and raw](2026-12-27-ardour-pipewire-64.md)
- [Bitwig Studio PipeWire latency receipt template](2026-12-26-bitwig-pipewire-latency-template.md)
- Bitwig Studio PipeWire-JACK: [receipt template](2026-12-26-bitwig-pipewire-latency-template.md) · [measured virtual loopback](2026-12-29-bitwig-pipewire-latency.md) (Bitwig 6.0.11, PipeWire 1.4.2, container lab)
- Bitwig Studio Track B3 instrument verification: [drum-plate CLAP load, note-on/off, xruns; recall blocked in demo mode](2027-01-02-bitwig-track-b3-instrument.md)

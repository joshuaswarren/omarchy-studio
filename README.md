# Omarchy Studio

Pro audio, low-latency studio tuning, and an open, on-device agentic music production layer for **Omarchy** across `x86_64` and Apple Silicon (`aarch64`).

> **Status:** Early active development (`v0.1` — OS Benchmarks + Agentic Studio Prototype). Built standalone under `joshuaswarren/omarchy-studio` until the benchmarks and agent loop pass their gates, then promoted as an opt-in meta-package into `omacom/omarchy-pkgs` (`Install > Audio > Omarchy Studio`).

---

## Why Omarchy Studio

macOS CoreAudio breaks studio setups every annual OS release, and Windows ASIO suffers from DPC latency roulette across arbitrary drivers. Stock Linux has the right building blocks (PipeWire Pro Audio, mainline `PREEMPT_RT`, CLAP, DAWproject), but leaves every producer maintaining fragile configs by hand.

Omarchy Studio combines three layers into one opinionated, opt-in stack:

1. **OS Layer:** Measured-first real-time tuning — a stock-Omarchy baseline receipt before anything is touched, then `rtcqs` cleanup, P-core/E-core `cpuset` isolation (`audio-rt.slice` vs. `studio-ai.slice`), and `PREEMPT_RT` only where the baseline misses — plus zero-config PipeWire Pro Audio profiles, live Waybar quantum/xrun HUD, Hyprland floating-plugin rules, and **Limine + Btrfs "Studio Freeze"** snapshots for instant mid-album rollback.
2. **Software Layer:** Curated native DAWs (REAPER 7 Wayland, Ardour 9, Bitwig 6, Studio One 7) and a **day-one native plugin bundle** — a broad free/open-source CLAP/LV2/Linux VST3 suite plus a short list of inexpensive native picks — with hardware mixers (`alsa-scarlett-gui`, `oscmix`) and studio controls (Simple + Studio views, software loopback). No Windows bridge: migration works by project transfer and printed stems.
3. **Agentic Layer:** Closed-loop studio intelligence that actually *hears* the mix — `omarchy-studio-ear` (zero-copy PipeWire bus tap -> deterministic Rust DSP meters), `omarchy-audio-mcp` (unified PipeWire + DAW + MIDI 2.0 + hardware mixer control), and prompt-to-native-CLAP live DSP synthesis (Cmajor / Faust) behind an automated crash/level/dropout safety harness.

---

## Repository Layout

- [`AGENTS.md`](AGENTS.md) — Fixed product contract, engineering rules, and cold-start guide for agent sessions.
- [`GATES.md`](GATES.md) — Binary pass/fail gates for `v0.1` OS benchmarks and the Agentic Studio prototype.
- [`STATUS.md`](STATUS.md) — Living session handoff: current milestone, active work, exact next step.
- [`docs/ROADMAP.md`](docs/ROADMAP.md) — Full late-2026 state-of-the-art survey and phased four-stage roadmap.
- [`benchmarks/`](benchmarks/) — Reproducible round-trip latency (RTL), `cyclictest`, and concurrent AI-under-load xrun soak harnesses.
- [`packaging/`](packaging/) — Arch/Omarchy `PKGBUILD` and `.omarchy` metadata ready for upstreaming into `omacom/omarchy-pkgs`.
- [`receipts/`](receipts/) — Dated raw benchmark and verification receipts.

---

## License

MIT — see [`LICENSE`](LICENSE).

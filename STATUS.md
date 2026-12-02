# Project Status & Session Handoff

**Last updated:** 2026-11-27  
**Current Milestone:** `v0.1 — OS Benchmarks + Agentic Studio Splash`  
**Repo:** https://github.com/joshuaswarren/omarchy-studio  
**Distribution state:** Standalone under `joshuaswarren/` (not yet promoted to `omacom/omarchy-pkgs`).

---

## Completed
- 2026-11-27: Completed late-2026 state-of-the-art survey and three-layer architecture roadmap (`docs/ROADMAP.md`).
- 2026-11-27: Locked v1 scope and product decisions (`AGENTS.md`, `GATES.md`).
- 2026-11-27: Bootstrapped public repo, `packaging/omarchy-studio/` template, benchmark harness plan, and Milestone `v0.1` GitHub issues.

## Active Tracks

| Track | Scope | Status | Next Issue / Action |
| :--- | :--- | :--- | :--- |
| **Track A — OS & Benchmarks** | `omarchy-studio` RT tuning, `audio-rt.slice` / `studio-ai.slice`, Waybar HUD, Limine freeze, loopback RTL + `cyclictest` harness | Ready to start | Issue #1 (`omarchy-studio` CLI + RT/PipeWire tuning) & Issue #2 (Benchmark harness) |
| **Track B — Agentic Studio** | `omarchy-studio-ear` PipeWire tap + DSP meters + Music Flamingo, `omarchy-audio-mcp`, Cmajor/Faust prompt-to-CLAP | Ready to start | Issue #5 (`omarchy-studio-ear` tap + Rust DSP telemetry) & Issue #6 (`omarchy-audio-mcp`) |
| **Track C — Software & Bridges** | Isolated `omarchy-wine-audio` (`x86_64`), native `aarch64` CLAP packages, AudioGridder recipes | Queued after v0.1 core | Issue #8 (`omarchy-wine-audio` isolated prefix) |
| **Post-v1 R&D** | AI-assisted native `aarch64` Windows VST bridging | Parked for post-v1 | Tracked in backlog issue; do not block v0.1 |

## In Progress (w7T, 2026-12-02)
- `akai-fire/` + `packaging/omarchy-akai-fire/`: open Linux support for the Akai
  Fire controller (RGB pads, button LEDs, 128x64 OLED, touch encoders) over
  ALSA rawmidi, zero third-party deps. PR #16 `akai-fire-support`; 31 unit
  tests pass. Live-hardware proof pending device enumeration on the lab host.

## Exact Next Step for the Next Session
1. Pick **Issue #1** (OS foundation script + `audio-rt.slice`/`studio-ai.slice` + `rtcqs` automation) and **Issue #2** (reproducible RTL/`cyclictest`/soak benchmark harness) in parallel with **Issue #5** (`omarchy-studio-ear` PipeWire tap + Rust LUFS/spectral/masking engine).
2. Run initial baseline measurements before applying RT tuning so every receipt has a clean matched before/after pair.
3. Update this file and link receipt paths in `receipts/` before ending the session.

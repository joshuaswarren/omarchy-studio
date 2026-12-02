# Project Status & Session Handoff

**Last updated:** 2026-12-02  
**Current Milestone:** `v0.1 — Day-One Studio + Benchmarks + Trimmed Agentic Track`  
**Repo:** https://github.com/joshuaswarren/omarchy-studio  
**Distribution state:** Standalone under `joshuaswarren/` (not yet promoted to `omacom/omarchy-pkgs`).

---

## Completed
- 2026-12-02: Fixed USB ALSA buffer (`receipts/2026-12-02-volt276-usb-buffer.md`): PipeWire opened USB interfaces with a 32768-frame buffer, so snd-usb-audio held ~8 ms in URBs. The Pro Audio drop-in now sets 4 x 32 frames with `disable-batch` and a 64-sample latency cap: 9.15 ms over 60 s at 64 samples with desktop audio open (was 16.6 ms), 8.2 ms at 32. On this host 32 samples needs periods of at least 32 frames and a buffer of at least 128 frames; with that it locks on raw ALSA (7.3 to 8.3 ms) and PipeWire.
- 2026-12-02: First physical loopback RTL receipt (`receipts/2026-12-02-volt276-loopback-rtl.md`), Volt 276 on an Apple Silicon Mac mini: raw ALSA 8.54 ms at 64 samples with 0 xruns; PipeWire-JACK at the shipped 1024 quantum 77.6 ms, fixed to 16.6 ms at 64 samples by the new `jack.conf.d` drop-in. 32 samples did not lock with 2 or 3 periods. Harness: `benchmarks/rtl/loopback.sh`.
- 2026-12-01: `omarchy-studio-base` 0.1.0-1 landed (PR #11 merged) and verified installed on hardware — a 16-inch Apple Silicon Omarchy laptop: `makepkg -si` from a fresh clone, the WirePlumber Pro Audio drop-in active, the first-run seeder wrote REAPER (`linux_audio_mode=2`, 48 kHz, 64 samples) and Ardour (`audio-backend=JACK`) configs, the Hyprland float rules sourced, and the full day-one plugin bundle present from the official repos on `aarch64`.
- 2026-11-27: Completed late-2026 state-of-the-art survey and three-layer architecture roadmap (`docs/ROADMAP.md`).
- 2026-11-27: Locked v1 scope and product decisions (`AGENTS.md`, `GATES.md`).
- 2026-11-27: Bootstrapped public repo, `packaging/omarchy-studio/` template, benchmark harness plan, and Milestone `v0.1` GitHub issues.
- 2026-11-29: Roadmap rewritten after external review — Wine and all Windows VST bridging out of scope (issue #9 closed), the model list out of `v0.1`, `PREEMPT_RT` out of gate A1 (stock baseline measured first), and the day-one native plugin bundle in (issue #8 rewritten as Track C).

## Active Tracks

| Track | Scope | Status | Next Issue / Action |
| :--- | :--- | :--- | :--- |
| **Track A — Day-One Studio & Benchmarks** | `omarchy-studio-base` (PipeWire-JACK, WirePlumber Pro Audio drop-in, REAPER/Ardour JACK defaults, Hyprland plugin-window rules, plugin bundle), `omarchy-studio-bench` on stock first, `audio-rt.slice`/`studio-ai.slice`, Waybar HUD, Limine freeze | Ready to start | Issue #1 (CLI + tuning) & Issue #2 (benchmark harness) |
| **Track B — Agentic Studio** | `omarchy-studio-ear` PipeWire tap + deterministic Rust DSP meters, `omarchy-audio-mcp`, Cmajor/Faust prompt-to-CLAP | Ready to start | Issue #5 (`omarchy-studio-ear` tap + Rust DSP telemetry) & Issue #6 (`omarchy-audio-mcp`) |
| **Track C — Native Plugin Bundle & Outreach** | Day-one bundle of free/open-source plugins as hard dependencies, short list of inexpensive native picks, plugin-maker and The Audio Programmer community outreach | Ready to start | Issue #8 (native plugin bundle + plugin-maker outreach) |

## Exact Next Step for the Next Session
1. Land `omarchy-studio-base` (bundle + drop-ins + Hyprland rules) and `omarchy-studio-bench` (RTL/`cyclictest`/soak harness) — check which conditional bundle plugins build on `aarch64` before promoting them from `optdepends` to `depends`.
2. Repeat the Volt loopback on macOS with the same cable for gate A2.2, and re-test the USB buffer rule on a second interface and an `x86_64` host. Gate A2.3 (< 6.5 ms at 64) is not reachable on this host: ~3.3 to 4.9 ms sits outside the buffers even on raw ALSA.
3. Update this file and link receipt paths in `receipts/` before ending the session.

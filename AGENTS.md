# Agent Instructions — `omarchy-studio`

## Start Here (Every Session)

Read these files in order before changing code or opening PRs:

1. `STATUS.md` — current state, active branches/PRs, and exact next step.
2. `GATES.md` — binary pass/fail gates for `v0.1`.
3. `docs/ROADMAP.md` — full three-layer architecture and locked decisions.
4. Open GitHub issues in Milestone `v0.1 — OS Benchmarks + Agentic Studio Splash` (`gh issue list --milestone "v0.1 — OS Benchmarks + Agentic Studio Splash"`).

At the end of every meaningful session, update `STATUS.md` with what landed, verified command/test output, and the exact next step.

---

## Fixed Product Contract (Locked Decisions — 2026-11-29)

1. **v0.1 Showcase Target (Both Tracks Together):**
   - **Track A (Day-One Studio & Benchmarks):** `omarchy-studio-base` — PipeWire-JACK, Pro Audio WirePlumber profile, REAPER/Ardour JACK drop-ins, Hyprland floating-plugin rules, and the day-one native plugin bundle — plus `audio-rt.slice` / `studio-ai.slice` core isolation, Waybar HUD, Limine/Btrfs Studio Freeze, and matched RTL/xrun/`cyclictest` benchmarks against macOS CoreAudio and Windows ASIO, measured on stock Omarchy first.
   - **Track B (Agentic Studio Prototype):** `omarchy-studio-ear` (PipeWire tap -> deterministic Rust DSP telemetry), `omarchy-audio-mcp` (PipeWire + REAPER/Ardour/Bitwig + hardware mixer controls), and prompt-to-native-CLAP live DSP synthesis (Cmajor / Faust) passing automated audio safety gates.
2. **Native Plugins Only — No Windows Bridge:**
   - CLAP, LV2, and native Linux VST3 on both `x86_64` and `aarch64`. No Wine runtime, no VST bridge, on either architecture; VST2 is out of scope.
   - The day-one bundle ships free and open-source plugins as hard dependencies plus a short list of inexpensive native picks; plugin-maker and The Audio Programmer community outreach grows native coverage over time.
   - Migration from Windows/macOS studios works by project transfer (`.dawproject`, native builds where vendors ship them) and printed stems. AudioGridder remains an option for studios keeping a Windows or Mac box on the network — a stopgap, not a deliverable of this repo.
3. **Distribution & Packaging:**
   - Build and prove everything inside `joshuaswarren/omarchy-studio` first.
   - Keep `packaging/omarchy-studio-base/PKGBUILD` and `.omarchy/package.json` aligned with `omacom/omarchy-pkgs` conventions (mirroring `omarchy-mac-ml`) so promoting `Install > Audio > Omarchy Studio` is a thin meta-package PR once `GATES.md` passes.
   - Opt-in only: never bloat base Omarchy default images.

---

## Hard Boundaries

- **Never open PRs, issues, or comments in `AsahiLinux` repos** and never depend on `asahi-installer`. All Apple Silicon kernel/platform integration targets `aurora-silicon/linux` (`integration/aurora`), `omacom/omarchy-mac`, `joshuaswarren/omarchy-mlx`, `joshuaswarren/omarchy-ane`, and `omarchy-cluster`.
- **Naming:** Do not call the Apple Silicon ML stack "Local AI" (that name belongs to another Omarchy project). Name concrete components (`omarchy-mlx`, `omarchy-ane-dkms`, on-device ML).
- **Real-Time Audio Isolation:** Audio DSP threads run on Performance cores (`audio-rt.slice`, `SCHED_FIFO`). On-device ML inference and background agents run on Efficiency cores + GPU/ANE (`studio-ai.slice`) or offloaded via `omarchy-cluster`. Any feature that induces xruns at 64 samples @ 48 kHz fails its gate.
- **Public Repo Hygiene:** Never commit private hostnames, private LAN/Tailscale IPs, credentials, internal lane names, or private personal notes. Cite hardware by model name (e.g., `MacBook Pro M2 Max`, `Focusrite Scarlett 4th Gen`, `RME Babyface Pro FS`).

---

## Benchmarks & Evidence Bar

- Every latency, jitter, or DSP claim requires **matched before/after measurements** with the exact command, kernel version, PipeWire version, interface model, sample rate, quantum/buffer size, and raw output committed in `receipts/YYYY-MM-DD-<slug>.md`.
- Never compare mismatched hardware or hide software buffer latency vs. physical loopback Round-Trip Latency (RTL). Always report **measured loopback RTL** alongside buffer math.

---

## PR Review & Merge Rule

- Use feature branches and pull requests for non-trivial changes.
- Merge when: (1) tests and relevant gates in `GATES.md` pass on the current head, (2) a **model distinct from the implementing model** reviews and passes the exact head commit, and (3) there are no latency, xrun, or audio-safety regressions.
- Never wait for human PR review/merge approval on routine code/doc PRs once those three conditions hold.

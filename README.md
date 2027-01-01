# Omarchy Studio

Pro audio, low-latency studio tuning, and an open, on-device agentic music production layer for **Omarchy** across `x86_64` and Apple Silicon (`aarch64`).

> **Status:** Early active development (`v0.1` — OS Benchmarks + Agentic Studio Prototype). Built standalone under `joshuaswarren/omarchy-studio` until the benchmarks and agent loop pass their gates, then promoted as an opt-in meta-package into `omacom/omarchy-pkgs` (`Install > Audio > Omarchy Studio`).

---

## Why Omarchy Studio

macOS CoreAudio breaks studio setups every annual OS release, and Windows ASIO suffers from DPC latency roulette across arbitrary drivers. Stock Linux has the right building blocks (PipeWire Pro Audio, mainline `PREEMPT_RT`, CLAP, DAWproject), but leaves every producer maintaining fragile configs by hand.

Omarchy Studio combines three layers into one opinionated, opt-in stack:

1. **OS Layer:** Measured-first real-time tuning — a stock-Omarchy baseline receipt before anything is touched, then `rtcqs` cleanup, P-core/E-core `cpuset` isolation (`audio-rt.slice` vs. `studio-ai.slice`), and `PREEMPT_RT` only where the baseline misses — plus zero-config PipeWire Pro Audio profiles, live Waybar quantum/xrun HUD, Hyprland floating-plugin rules, and **Limine + Btrfs "Studio Freeze"** snapshots for instant mid-album rollback.
2. **Software Layer:** Curated native DAWs — REAPER 7 Wayland and Ardour 9 are installed by `omarchy-studio-base`; Bitwig 6 and Studio One Pro 7 are curated picks you install yourself — plus a **day-one native plugin bundle** — a broad free/open-source CLAP/LV2/Linux VST3 suite plus a short list of inexpensive native picks — with hardware mixers (`alsa-scarlett-gui`, `oscmix`) and studio controls (Simple + Studio views, software loopback). No Windows bridge: migration works by project transfer and printed stems.

   **Coming from Ableton Live** (no Linux build): Bitwig Studio imports Live `.als` projects directly — clips, devices, and routing convert approximately; plan to re-touch automation curves and rack devices. For cross-DAW interchange, Bitwig Studio and Studio One support [`.dawproject`](https://github.com/bitwig/dawproject) (REAPER via a converter); Live does not, so a Live hand-off is one-way — export stems and MIDI, or move the project to Bitwig first. See the [Ableton Live 11 migration guide](docs/ableton-live-migration.md) for the Bitwig/REAPER/Ardour feature map, PipeWire setup, verified latency receipts, automation handoff, and the Track B3 CLAP pipeline. For Bitwig itself, the [Bitwig Studio on PipeWire workflow guide](docs/bitwig-pipewire-latency.md) walks the setup and cites the measured input-monitor round trip (1.333 ms at 48 kHz / 64 frames, [receipt](receipts/2026-12-29-bitwig-pipewire-latency.md)).
3. **Agentic Layer:** Closed-loop studio intelligence that actually *hears* the mix — `omarchy-studio-ear` (zero-copy PipeWire bus tap -> deterministic Rust DSP meters), `omarchy-audio-mcp` (unified PipeWire + DAW + MIDI 2.0 + hardware mixer control), and prompt-to-native-CLAP live DSP synthesis (Cmajor / Faust) behind an automated crash/level/dropout safety harness.

---

## Repository Layout

- [`AGENTS.md`](AGENTS.md) — Fixed product contract, engineering rules, and cold-start guide for agent sessions.
- [`GATES.md`](GATES.md) — Binary pass/fail gates for `v0.1` OS benchmarks and the Agentic Studio prototype.
- [`STATUS.md`](STATUS.md) — Living session handoff: current milestone, active work, exact next step.
- [`docs/ROADMAP.md`](docs/ROADMAP.md) — Full late-2026 state-of-the-art survey and phased four-stage roadmap.
- [`docs/music-podcast-workflow.md`](docs/music-podcast-workflow.md) — The music/podcast loop on PipeWire: graph check, recording in the DAW and quick `pw-record` captures, routing without feedback traps, measured mixing, and export to measured WAV/FLAC/MP3 — every step verified in the [workflow receipt](receipts/2026-12-30-music-podcast-pipewire-workflow.md). Also covers the OBS PulseAudio-vs-PipeWire capture trade-off (issue #74): the PulseAudio fallback artifact risk and the recommended PipeWire capture path.
- [`docs/ableton-live-migration.md`](docs/ableton-live-migration.md) — Ableton Live 11 feature mapping to Bitwig/REAPER/Ardour, PipeWire setup, verified latency receipts, automation export, and the Track B3 prompt-to-CLAP workflow.
- [`docs/pro-audio/verification-matrix.md`](docs/pro-audio/verification-matrix.md) — Single verification matrix linking the measured REAPER, Ardour, and Bitwig receipts (PRs #87, #86, #94) with exact pass/fail scope.
- [`docs/pro-audio/pipewire-foundation-assessment.md`](docs/pro-audio/pipewire-foundation-assessment.md) — Decision assessment for issue #13: PipeWire is the pro-audio foundation, grounded in the merged REAPER/Ardour/Bitwig receipts, with the physical RTL, first-run UX, Bluetooth coexistence, and hardware-control gaps called out.
- [`docs/reaper-pro-audio-workflow.md`](docs/reaper-pro-audio-workflow.md) — REAPER 7 on PipeWire day-to-day workflow: JACK setup, buffer sizes, tracking, and overdub alignment, citing the measured 2.667 ms software-path receipt at 48 kHz / 64 frames.
- [`docs/ardour-pro-audio-workflow.md`](docs/ardour-pro-audio-workflow.md) — Ardour 9.10 on PipeWire-JACK day-to-day workflow: verified backend setup steps, session/monitoring practice, and the measured 2.000 ms in-graph / xrun baseline from the hardware-clocked receipt (PR #86).
- [`docs/prompt-to-clap-pipeline.md`](docs/prompt-to-clap-pipeline.md) — End-to-end prompt-to-native-CLAP runbook: exact `faust2clap --no-install` pipeline, safety-gate checks, and REAPER/Bitwig/Ardour host-load verification boundaries.
- [`docs/default-boot-verification.md`](docs/default-boot-verification.md) — Studio host default-boot verification runbook: 5K Apple Studio Display, Wi-Fi, and wired Ethernet bring-up on a plain boot, with pinned boot-set hashes, exact read-only checks, and pass criteria.
- [`docs/pro-audio/clap-host-compatibility.md`](docs/pro-audio/clap-host-compatibility.md) — Evidence-backed prompt-to-CLAP host matrix for REAPER, Bitwig, and Ardour, including the Bitwig CLI and Ardour blockers. Live load and latency in all three: [`receipts/2026-12-31-clap-host-load.md`](receipts/2026-12-31-clap-host-load.md).
- [`benchmarks/`](benchmarks/) — Reproducible round-trip latency (RTL), `cyclictest`, and concurrent AI-under-load xrun soak harnesses.
- [`motion/`](motion/) — Local-only motion templates: an on-disk component/motion registry, an editable template contract with deterministic paused timelines, a procedural Web Audio SFX/bed fallback with loudness, true-peak and 1-frame-post-cut alignment checks, and a two-pass visual component QA gate (no cloud, no telemetry).
- [`studio-ai/`](studio-ai/) — Vendor-independent eGPU inference-batch scheduler that weighted-waterfills divisible work across discovered healthy external GPUs while enforcing the default 85%-of-rated-capacity ceiling.
- [`packaging/`](packaging/) — Arch/Omarchy `PKGBUILD` and `.omarchy` metadata ready for upstreaming into `omacom/omarchy-pkgs`.
- [`receipts/`](receipts/) — Dated raw benchmark and verification receipts.

---

## Try it today

`omarchy-studio-base` installs the day-one studio setup from this repo's `packaging/omarchy-studio-base/`. On an installed Omarchy machine (x86_64 or Apple Silicon), as your normal user:

```sh
git clone https://github.com/joshuaswarren/omarchy-studio
cd omarchy-studio/packaging/omarchy-studio-base
makepkg -si
```

When pacman offers to replace `jack2` with `pipewire-jack`, answer yes — the JACK API stays, served by PipeWire.

What the package sets up:

- **PipeWire-JACK at 64 samples** (`pipewire-jack`, `pipewire-alsa`, `wireplumber`, `rtirq`, `realtime-privileges`, `qpwgraph`): JACK clients run on PipeWire, and a `jack.conf.d` drop-in has every JACK client ask for a 64-sample quantum at 48 kHz. A DAW in JACK mode follows the server's buffer size, so without it the graph stays at PipeWire's stock 1024 samples (77.6 ms measured round trip on a Volt 276, against 16.6 ms with the drop-in; see `receipts/2026-12-02-volt276-loopback-rtl.md`).
- **Pro Audio on USB interfaces**: a WirePlumber drop-in (`51-omarchy-studio-proaudio.conf`) selects the Pro Audio profile on USB class-compliant interfaces, so a DAW sees raw channels instead of the stereo map. It also gives USB audio devices a fixed 128-frame ALSA buffer (4 x 32) and caps their graph at 64 samples: PipeWire otherwise opens them with a 32768-frame buffer, and the USB driver then holds about 8 ms of playback in flight. Measured on a Volt 276: 9.2 ms round trip at 64 samples (from 16.6 ms) and 8.2 ms at 32; see `receipts/2026-12-02-volt276-usb-buffer.md`, including how to raise the buffer if you need a quantum above 64.
- **DAW defaults**: a first-run user service on `graphical-session.target` seeds `~/.config/REAPER/reaper.ini` and a fresh Ardour config with `audio-backend=JACK`. Existing configs are not overwritten. Verify REAPER's device manually: the seed opened Dummy Audio on Linux x86_64 with REAPER 7.86. See [REAPER on PipeWire: configuration, loopback and measured latency](docs/reaper-pipewire-latency.md).
- **Hyprland float rules**: plugin and editor windows float (REAPER and Ardour child windows, plus Carla, Cardinal, Guitarix, ZynAddSubFX, Surge).
- **Day-one plugin bundle**: LSP (CLAP+LV2), x42, Surge XT, Cardinal, Sfizz, ZynAddSubFX, Calf, Guitarix, plus REAPER 7 and Ardour 9 — REAPER and Ardour from the omacom repos an Omarchy machine ships with, the plugins from the official Arch repos; all on both `x86_64` and Apple Silicon. `zam-plugins` and `dragonfly-reverb` are x86_64-only in Arch today; `neural-amp-modeler-lv2`, `airwindows-lv2` and `zl-equalizer` are optional AUR extras.

Still open before v0.1 promotion: the physical benchmark, soak, rollback, and live-hardware receipts in [`GATES.md`](GATES.md), plus the closed-loop agentic passes that need a studio host. The prompt-to-CLAP prototype is implemented and documented in the [pipeline runbook](docs/prompt-to-clap-pipeline.md). The package is also not yet promoted into `omacom/omarchy-pkgs`, so `pacman -S omarchy-studio-base` from a repository does not work until that lands.

Verified on hardware: installed from this exact tree on a 16-inch Apple Silicon Omarchy laptop — package installs, the Pro Audio drop-in lands, the seeder writes REAPER and Ardour configs, and the bundle plugins are present. (See `receipts/` for the dated result.)

## License

MIT — see [`LICENSE`](LICENSE).

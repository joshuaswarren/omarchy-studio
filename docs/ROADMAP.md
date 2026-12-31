# Omarchy Studio — Architecture & Phased Roadmap

**Date:** 2026-11-27  
**Scope:** State-of-the-art survey and full-stack blueprint across the **OS**, **Software**, and **Agentic** layers for making Omarchy the clear best OS for pro audio and music production on `x86_64`, Apple Silicon (`aarch64`), and future Omarchy targets.

---

## 1. The Thesis: Why the Throne Is Open

macOS has owned pro audio for twenty years on two pillars: zero-config CoreAudio and Apple Silicon silence. Windows holds the rest on raw ASIO speed and VST coverage. Both incumbents have accumulated structural rot:

| Dimension | macOS (Tahoe 26.x / CoreAudio) | Windows 11 (ASIO / WASAPI) | Stock Linux (DIY Arch/Ubuntu) | **Omarchy Studio (Target)** |
| :--- | :--- | :--- | :--- | :--- |
| **OS Update Safety** | Annual plugin/AU breakage (Tahoe 26.x broke Native Access, UAD PolyMax state, Logic bounces); pros stay 1 OS behind | Forced updates, telemetry, driver churn | Rolling updates break hand-assembled plugin stacks | **Limine + Btrfs "Studio Freeze"** — atomic pre-update snapshots & 1-reboot rollback with `/home` intact |
| **Latency & Jitter** | 3.8–5.0 ms RTL (32 smp) / 4.8–6.5 ms (64 smp) @ 48 kHz; E-core migration bugs | 3.5–4.5 ms RTL (RME ASIO), ruined by **>1000 µs DPC spikes** (`nvlddmkm.sys`, Realtek NIC, `ACPI.sys`) | 4.8–7.0 ms (32 smp) / 6.5–9.5 ms (64 smp); requires manual `rtcqs` / WirePlumber / kernel tuning | **Measure stock first, tune only what fails** — `rtcqs` cleanup + RTKit baseline, `PREEMPT_RT`/P-core cpuset pinning pulled only where the baseline misses the bar |
| **Routing & Multi-Client** | CoreAudio Aggregate Devices; needs paid Loopback/BlackHole for app routing | ASIO locks device to 1 app; clunky virtual cables | PipeWire can do everything, hidden behind CLI/config files | **Zero-config PipeWire Pro Audio** + 1-click Aggregate Devices, virtual loopbacks, AES67/PTP, Waybar quantum/xrun HUD |
| **Plugin Ecosystem** | Gold standard (AU/VST3/CLAP), but Apple breaks kexts/DriverKit | Gold standard (VST3/AAX/CLAP) | Native CLAP/LV2 + Linux VST3 only; VST2 out of scope | **Day-one native CLAP/LV2/Linux VST3 bundle** — a broad free suite plus a short list of inexpensive native picks + live agent-compiled CLAP |
| **AI & Agentic Studio** | Cloud-gated Apple Intelligence; sandboxed DAWs; no OS-level audio graph API | Copilot bloat stealing CPU/DPC; no native DAW bus | Scattered Python scripts; "blind" MCP servers | **First-class closed-loop Agentic Studio** — PipeWire audio tap + deterministic DSP meters + unified MCP + prompt-to-CLAP DSP |

**Strategic Reality:** Omarchy will not beat macOS by merely chasing legacy iLok/UAD plugin parity. It wins by achieving **boring, bulletproof parity at the OS layer**, **honest zero-drama curation at the Software layer**, and an **unfair leapfrog at the Agentic layer** that Apple's sandbox and Microsoft's DPC-ridden stack cannot replicate.

---

## 2. Locked Product Decisions (2026-11-27)

1. **Native Plugins Only — No Windows Bridge:** CLAP, LV2, and native Linux VST3 on both `x86_64` and `aarch64`. No Wine runtime, no VST bridge, on either architecture — a Windows bridge covers only the Windows side and nobody has a path for Mac-only plugins, so it buys half a bridge. VST2 is out of scope. Musicians moving from Windows or macOS migrate by project transfer (`.dawproject`, native Linux builds where vendors ship them) and printed stems for plugins with no Linux build. AudioGridder remains an option for studios that keep a Windows or Mac box on the network — a stopgap, not a deliverable of this repo.
2. **v0.1 Showcase Target:** One package — `omarchy-studio-base` — that gives a musician a working REAPER/Ardour setup on day one: PipeWire-JACK, the interface preselected, floating plugin windows, and the day-one native plugin bundle, proven by a benchmark receipt on stock Omarchy. The trimmed agentic track (deterministic DSP meters, `omarchy-audio-mcp`, prompt-to-CLAP with the safety harness) ships alongside.
3. **Distribution Model:** Prove everything under `joshuaswarren/omarchy-studio` first, then submit a thin opt-in meta-package + menu entry to `omacom/omarchy-pkgs` (`Install > Audio > Omarchy Studio`), mirroring `omarchy-mac-ml`.
4. **PipeWire Is the Audio Foundation:** Build the studio stack on PipeWire + WirePlumber, with `pipewire-jack` for DAWs; do not build a replacement audio server or redesign ALSA. The evidence and remaining hardware/UX gates are in the [PipeWire foundation assessment](pro-audio/pipewire-foundation-assessment.md) (issue #13).

---

## 3. State of the Art Summary (Late 2026)

### OS & Kernel

- **Mainline `CONFIG_PREEMPT_RT` (Linux 6.12–6.18+):** Upstream on both `x86_64` and `ARM64`, holding worst-case `cyclictest` bounds under **100 µs** (vs. 15–30 ms spikes on generic desktop kernels).
- **`PREEMPT_RT` vs. `sched_ext` (`scx_lavd`):** `PREEMPT_RT` + `SCHED_FIFO` (`rt.prio = 88`) wins deterministic 32–64 sample studio tracking; `scx_lavd` wins hybrid desktop/gaming workloads at 128–256 samples.
- **PipeWire Pro Audio + AES67/PTP + MIDI 2.0:** `pipewire-jack` handles ~95% of studio workloads, PipeWire ships native AES67 synchronized via `linuxptp`, and modern kernels support MIDI 2.0 UMP natively.
- **Hardware Panels:** `alsa-scarlett-gui` (Focusrite Control parity) and `oscmix` (RME TotalMix replacement over USB MIDI/SysEx/OSC) unlock class-compliant pro hardware; UAD Apollo SHARC DSP remains a proprietary wall with no native path.

### DAWs & Formats

- **Native Linux DAWs:** REAPER 7 (native Wayland rollout via WDL/SWELL, `x86_64` + `aarch64`, full CLAP), Bitwig Studio 6 (first-class CLAP/PipeWire, `x86_64` AVX2), Ardour 9 (Piano Roll, Clip/Cue recording, Region FX, Perceptual Analyzer, `x86_64` + `aarch64`), Studio One Pro 7 Linux (native Wayland, ARA, Atmos).
- **Open Standards:** **CLAP** (MIT, thread-pool, polyphonic modulation) and **`.dawproject`** (Bitwig, Studio One, Cubase 14+, REAPER via Moss ProjectConverter).
- **Native Plugin Coverage:** `lsp-plugins`, `x42`, `zam`, Dragonfly Reverb, Surge XT, Cardinal, `sfizz`, ZynAddSubFX, Calf, and Guitarix cover a complete studio signal chain today; u-he, Vital, TAL, and Valhalla ship native Linux builds at low cost with simple licensing.

### Agentic & On-Device Audio

- **DAW MCP Servers (`Reaper-MCP`, `ardour-mcp`, `daw-mcp`)** all suffer from the **Blind Agent Problem**: they control session metadata without hearing the rendered audio.
- **Deterministic DSP telemetry** (LUFS, true peak, spectrum, stereo correlation, masking pairs) gives agents ears without shipping a model zoo; heavier on-device audio-perception and generative models are a later, opt-in track — the studio is for creators who want direct control, not prompt-and-publish generation.
- **Agent-Authored DSP:** **Cmajor** (LLVM JIT `.cmajorpatch` -> CLAP), **Faust (`faust2clap`)**, and **Rust `nih-plug`** allow agents to synthesize, test, compile, and hot-load native real-time CLAP plugins on both `x86_64` and `aarch64`.

---

## 4. Architecture

```mermaid
flowchart TB
    subgraph L3["Layer 3: Agentic Studio Layer (E-Cores + GPU / omarchy-mlx / ANE / omarchy-cluster)"]
        Agent["Studio Copilot Agent (Voice / Text / TUI)"]
        Ear["omarchy-studio-ear (Deterministic DSP Meters)"]
        MCP["omarchy-audio-mcp (PipeWire + DAW + MIDI 2.0 + Hardware Mixers)"]
        DSPGen["Live CLAP Synthesizer (Cmajor / Faust / nih-plug)"]
        MLSvc["On-Device ML Services (opt-in, post-v0.1)"]
    end

    subgraph L2["Layer 2: Software Layer (Opinionated Native Stack)"]
        DAW["Native DAWs (REAPER 7 Wayland, Bitwig 6, Ardour 9, Studio One 7)"]
        NativePlug["Day-One Bundle: Native CLAP / LV2 / Linux VST3 + Hot-Loaded Cmajor Plugins"]
        Controls["omarchy-studio-controls (Simple + Studio Views, Software Loopback)"]
        HwCtl["Hardware Control Hub (alsa-scarlett-gui, oscmix, qpwgraph, omarchy-audio-tuner)"]
    end

    subgraph L1["Layer 1: OS Layer (Measured-First Real-Time)"]
        PW["PipeWire Pro Audio + WirePlumber Rules + AES67/PTP + MIDI 2.0"]
        RT["Stock-kernel baseline first; PREEMPT_RT / cpuset Core Isolation only where the numbers miss"]
        Snap["Limine + Btrfs Studio Freeze Snapshots + Hyprland Studio Rules"]
    end

    Agent <--> MCP
    Ear --> Agent
    Agent --> DSPGen
    Agent <--> MLSvc
    DSPGen --> NativePlug
    MCP <--> DAW
    MCP <--> PW
    MCP <--> HwCtl
    Controls <--> PW
    Controls --> DAW
    DAW <--> NativePlug
    DAW <--> PW
    PW -- "Zero-copy tap" --> Ear
    PW <--> RT
    RT --- Snap
```

---

## 5. Phased Execution Plan

### Phase 1 — `v0.1`: Day-One Studio + Benchmarks + Trimmed Agentic Track

- `omarchy-studio-base`: `pipewire-jack` + `realtime-privileges`, a WirePlumber drop-in selecting the Pro Audio profile for USB class-compliant interfaces, REAPER and Ardour config drop-ins that preselect the JACK backend so the user never sees the backend choice, Hyprland floating-plugin window rules, and the **day-one plugin bundle** as hard dependencies: `lsp-plugins`, `x42-plugins`, `zam-plugins`, `dragonfly-reverb`, `surge-xt`, `cardinal`, `sfizz`, `zynaddsubfx`, `calf`, `guitarix` — plus `neural-amp-modeler`, `airwindows-consolidated`, and `zl-equalizer` once they build on both `x86_64` and `aarch64`. A short list of inexpensive native picks (u-he, Vital, TAL, Valhalla) is recommended alongside.
- `omarchy-studio-bench`: reproducible loopback RTL, `cyclictest` under `stress-ng`, and 10-min PipeWire dropout soak suite (`benchmarks/` + `receipts/`) — run on **stock Omarchy first**; tune only what the baseline misses.
- Trimmed agentic: `omarchy-studio-ear` (PipeWire zero-copy tap + deterministic Rust DSP meters), `omarchy-audio-mcp` (PipeWire + REAPER 7 + hardware mixer), prompt-to-CLAP Cmajor/Faust synthesis with the safety harness, plus `audio-rt.slice`/`studio-ai.slice` partitioning, Waybar HUD, and Limine Btrfs freeze.

### Phase 2 — `v0.2` Studio Controls & Ecosystem Depth

- `omarchy-studio-controls`: Omarchy audio menu — Simple view (speaker, mic, Bluetooth) and Studio view (interface, sample rate, buffer size, routing) — live changes with a pause warning, and a named software loopback ("Browser") recordable in the DAW while still audible on headphones. Shares one script with the PipeWire half of `omarchy-audio-mcp`.
- Remaining native `aarch64` CLAP/LV2 builds for the conditional bundle plugins where upstream permits.
- `.dawproject` conversion tooling and AutoEq/REW monitor-bus calibration in `omarchy-audio-tuner`.
- Perceptual mix feedback on top of `omarchy-studio-ear` telemetry (moved out of `v0.1`).
- Thin meta-package PR to `omacom/omarchy-pkgs` (`Install > Audio > Omarchy Studio`).

### Phase 3 — `v0.3` Full On-Device Studio Services

- `omarchy-audio-doctor` (autonomous xrun/IRQ root-cause agent with Btrfs pre-snapshots).
- `omarchy-cluster` studio offload (silent fanless Apple Silicon tracking laptop offloading heavy ML to studio LAN nodes).

### Phase 4 — Post-v1 R&D

- Opt-in private generative sketchpad for creators who want one.
- AAF/OMF interchange with Pro Tools and a competitive video-editing handoff — each its own product if pursued.

### Later, If Users Ask

- `omarchy-sample-index` (semantic sample search wired into launcher + MCP).
- `omarchy-stems` (stem separation + audio-to-MIDI straight into DAW tracks).

### Deliberately Out of Scope

- Windows VST bridging of any kind — Wine, yabridge, FEX/ARM64EC, or a custom IPC bridge (closes #9).
- VST2.
- Ableton Live and Pro Tools have no Linux builds; supporting them is a vendor conversation, not engineering work in this repo. See the [Ableton Live 11 migration guide](ableton-live-migration.md) for the verified Bitwig/REAPER/Ardour feature map, PipeWire setup, latency evidence, automation export, and Track B3 CLAP workflow.

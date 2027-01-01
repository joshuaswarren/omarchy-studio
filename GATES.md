# Release Gates (`GATES.md`)

Nothing ships as a claimed capability until its gate is green with raw command evidence committed under `receipts/`.

---

## Track A: Day-One Studio & Benchmarks (`v0.1`)

### A1. Real-Time Readiness (`rtcqs` & `cyclictest`)

- [ ] A1.1: `rtcqs` reports **100% pass** (0 warnings on audio group/limits, governor, swappiness, inotify, timer frequency, preemptive kernel) on a fresh Omarchy install after enabling `omarchy-studio`.
- [ ] A1.2: `cyclictest` under synthetic CPU + disk load holds **p99.9 < 100 µs** on the kernel the stock install ships (`x86_64`) and documents exact baseline numbers on Apple Silicon (`linux-aurora`). If the stock numbers already meet the bar, `PREEMPT_RT` kernel work is cancelled — RT is a lever pulled only where the baseline misses.

### A2. Measured Loopback Round-Trip Latency (RTL)

- [ ] A2.1: Physical cable loopback RTL measured with `jack_iodelay` (or equivalent sample-accurate impulse tool) at **48 kHz**, **32 samples** and **64 samples** on at least one class-compliant USB interface.
- [ ] A2.2: Matched comparison table published on the same interface against **macOS CoreAudio** and/or **Windows ASIO** (including Windows LatencyMon DPC trace if tested on dual-boot `x86_64`).
- [ ] A2.3: Target: **< 6.5 ms RTL at 64 samples** with **0 xruns**.

### A3. Core Isolation Under AI Load (`audio-rt.slice` vs. `studio-ai.slice`)

- [ ] A3.1: 10-minute continuous multi-track DAW playback + live monitoring soak at **64 samples @ 48 kHz** while `studio-ai.slice` runs a concurrent on-device ML workload (e.g., stem separation or LLM inference).
- [ ] A3.2: Pass bar: **0 PipeWire xruns** throughout the 10-minute soak.

### A4. Studio Freeze & Rollback

- [ ] A4.1: `omarchy-studio freeze <label>` creates a Limine-bootable Btrfs snapshot and pins audio runtime packages.
- [ ] A4.2: Verified end-to-end rollback: intentionally break a PipeWire config, reboot into snapshot, confirm audio stack restored with `/home` session files untouched.

### A5. Day-One Studio Package (`omarchy-studio-base`)

- [ ] A5.1: On a fresh Omarchy install, one `pacman -S` from our hosted repo installs the package; opening Ardour and REAPER shows the interface already selected on PipeWire-JACK — the user never sees the ALSA/JACK/Pulse choice.
- [ ] A5.2: Record and monitor a live input at **64 samples @ 48 kHz** with **0 dropouts for 10 minutes**; open a plugin window and have it float. Same test passes on an `x86_64` box and an Apple Silicon Mac. Receipt in `receipts/` with versions and the interface model.

---

## Track B: Agentic Studio Prototype (`v0.1`)

### B1. `omarchy-studio-ear` (Closed-Loop Audio Perception)

- [ ] B1.1: Zero-copy PipeWire tap captures live DAW master or bus audio without introducing xruns (< 1% CPU on DSP telemetry path).
- [ ] B1.2: Deterministic Rust/C++ telemetry outputs valid JSON: Integrated/Short-term/Momentary LUFS, True Peak (dBTP), 31-band spectrum, stereo correlation, crest factor, and frequency-masking pairs.

### B2. `omarchy-audio-mcp` (Unified Control Plane)

- [x] B2.1: Single local MCP server exposes the controls verified in the [REAPER audio MCP receipt](receipts/2026-12-06-audio-mcp-reaper.md).
  - PipeWire controls (quantum, sample rate, profile switch, loopback/aggregate wiring, xrun counter).
  - At least one native DAW backend (**REAPER 7** first, then **Ardour 9** / **Bitwig 6**) with full native Undo support.
  - At least one hardware mixer backend (`alsa-scarlett-gui` ALSA controls or `oscmix`).
- [ ] B2.2: End-to-end closed-loop demo: natural-language mix critique -> `omarchy-studio-ear` reads actual mix -> agent applies real EQ/level automation via MCP -> re-measures LUFS/masking delta -> cleanly undoable in the DAW.

### B3. Prompt-to-Native-CLAP Live DSP Synthesis

- [x] B3.1: Agent generates a `.cmajorpatch` or Faust `.dsp` effect from a text prompt, compiles it to a native `.clap` binary for the host architecture (`x86_64` or `aarch64`), and hot-loads it into the DAW.
  EVIDENCE: [REAPER 7.86 live insertion](receipts/2026-12-29-prompt-clap-reaper.md): x86_64 Faust lowpass, measured software RTL 8192 → 8196 → 8192 frames with host bypass, 9/9 returns. [Live load in Bitwig, REAPER and (VST3 shim) Ardour](receipts/2026-12-31-clap-host-load.md). Per-host status and the Bitwig CLI/Ardour blockers: [CLAP host-compatibility matrix](docs/pro-audio/clap-host-compatibility.md).
- [x] B3.2: Mandatory automated safety harness passes **before** loading into the live audio graph:
  EVIDENCE: [Pre-install dspgate and matching loaded binary](receipts/2026-12-29-prompt-clap-reaper.md): zero invalid samples, DC −93.62 dBFS, sweep step 0.07, mean CPU 0.45% at 64/48 kHz. Separate Faust bypass waiver recorded.
  - 0 NaN / Inf / denormal outputs on impulse, silence, white noise, and +6 dBFS stress inputs.
  - DC offset < -60 dBFS.
  - Parameter sweep produces no digital clicks/zipper spikes above threshold.
  - Single-instance DSP CPU budget < 2% at 64 samples @ 48 kHz.

---

## Track C: Later Gates (`v0.2+`)

- [ ] C1: Perceptual mix feedback: an on-device audio-perception model running via `omarchy-mlx`, CUDA/ROCm, or `omarchy-cluster` evaluates a real 30–120s multitrack clip through `omarchy-studio-ear` and returns structured mix feedback.
- [ ] C2: `omarchy-studio-controls`: change buffer size 256 -> 64 while REAPER is open and keep playing after reconnect; record a browser tab in REAPER while hearing it; switch to a Bluetooth headset from the Simple view and back.
- [x] G26: `omarchy-studio-eye` local screen capture + OCR returns recognized text with a timestamp within 500 ms end-to-end on a standard M1/M2 MacBook (`tests/test_g26_eye.py`; receipt under `receipts/`).
  EVIDENCE: [Offline M1 8 GiB VM 720p capture-to-OCR receipt](receipts/2027-01-01-g26-m1-8g-vm-720p-ocr.md): 10/10 live 1280×720 Xvfb region captures (`scrot` + local `tesseract 5.5.6`) inside `unshare -n` (`lo DOWN`, 0 non-UNIX `strace` network syscalls in [net.strace](receipts/2027-01-01-g26-m1-8g-vm-720p-ocr/net.strace)) extracted all 9 tokens verbatim in 200.0–462.1 ms (median 310.4 ms, nearest-rank p95 462.1 ms, linear-interpolated p95 452.2 ms, all < 500 ms); `tests/test_g26_eye.py` ran 9 passed / 1 skipped (`node` absent) live on the guest. macOS Vision JXA remains unmeasured on Darwin.

---

## Packaging Promotion Gate (Before PR to `omacom/omarchy-pkgs`)

- [ ] P1: Track A (A1–A5) and Track B (B1–B3) all green with committed receipts.
- [ ] P2: Clean `makepkg` build of `packaging/omarchy-studio-base/PKGBUILD` on `x86_64` and `aarch64`.
- [ ] P3: Clean install & uninstall test on stock Omarchy leaving zero stray configs when uninstalled.

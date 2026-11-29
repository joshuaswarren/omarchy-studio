# Benchmarks

Every performance claim in `omarchy-studio` must be backed by a reproducible run committed under [`../receipts/`](../receipts/).

## Required Measurements

1. **Kernel Scheduling Jitter (`cyclictest`)**
   - Unloaded baseline vs. synthetic CPU + NVMe I/O stress (`stress-ng`).
   - Report min, avg, p99, p99.9, and max latency in microseconds (µs).
   - Gate: `p99.9 < 100 µs` on the kernel the stock install ships (run stock first; `PREEMPT_RT` numbers only where the baseline misses).

2. **Physical Loopback Round-Trip Latency (RTL)**
   - Measured with a physical TRS cable from Output 1 -> Input 1 using `jack_iodelay` (or equivalent sample-accurate impulse measurement).
   - Required matrix: **48 kHz** at **32**, **64**, and **128** samples.
   - Always record: OS/kernel version, PipeWire/WirePlumber version, audio interface model, reported buffer latency vs. **actual measured loopback RTL (ms)**, and xrun count.
   - Matched comparisons against macOS CoreAudio and/or Windows ASIO must use the **same physical audio interface** and same cable.

3. **Concurrent Audio + On-Device AI Soak (10 Minutes)**
   - Run a multi-track DAW session + live input monitoring at **64 samples @ 48 kHz** pinned to `audio-rt.slice` (P-cores).
   - Simultaneously saturate `studio-ai.slice` (E-cores + GPU/ANE) with a real concurrent on-device ML workload (e.g., stem separation or LLM inference).
   - Gate: **0 PipeWire xruns** across the full 10-minute window.

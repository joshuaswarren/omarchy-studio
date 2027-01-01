# Pro Audio Verification Matrix — DAWs on PipeWire-JACK

One page that answers: which DAWs have measured, reproducible round-trip evidence in this
repository, what the measurement was, and where the raw proof lives. These measurements show
that the DAWs run on PipeWire-JACK. A software-path timing result and an xrun-free result are
separate claims.

**Scope caution that applies to every row:** these are **software-path** measurements
(virtual loopback or in-graph round trip). No cable, converter, USB interface or speaker was in
any of these paths, so none of them closes the physical gates **A2.1/A2.3** or the live-studio
gate **A5.2** in [`GATES.md`](../../GATES.md). The virtual setup needs no cable;
Bitwig still needs an interactive session. The harnesses can also target a cabled interface.

## Matrix

| DAW | Version | Host / arch | PipeWire | Software-path RTL @ 48 kHz / 64 frames | Xruns | Verdict | Evidence PR | Receipt |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **REAPER** | 7.86 (rev `f6d046`) | x86_64 LXC: Debian 12 (6 vCPU) and Debian 13 trixie (2 vCPU, 2027-01-01), headless (no X) | 1.4.2 | **1.333 ms** — exactly one quantum, `min == max` in every reading of all 48-run passes on both hosts; REAPER adds zero buffering of its own | 3 in 60 s (Debian 12, loadavg 74–139) and 30 in 60 s (Debian 13, loadavg 120–165, 2 vCPU) on loaded non-RT containers | **PASS** — software path within the 6.5 ms budget at every quantum 32–1024; buffer/quantum settings recorded | [#87](https://github.com/joshuaswarren/omarchy-studio/pull/87) | [`receipts/2026-12-27-reaper-pipewire-virtual-loopback-rtl.md`](../../receipts/2026-12-27-reaper-pipewire-virtual-loopback-rtl.md) · [2027-01-01 re-verification](../../receipts/2027-01-01-reaper-pipewire-low-latency.md) · [condensed receipt](reaper-pipewire-receipt.md) |
| **REAPER (Omarchy Pro Audio)** | 7.86 | MacBook Pro M1 Max (`aarch64`), Omarchy, Apple J316 codec | 1.6.12 | **1.333 ms** — 64 measured frames, identical to the plain JACK control; 2.667 ms at 128 frames | 21 in 60 s at 64 frames; 1 in 60 s at 128 frames | Measured in-graph; not xrun-free | [#157](https://github.com/joshuaswarren/omarchy-studio/pull/157) | [Omarchy Pro Audio receipt](../../receipts/2027-01-01-reaper-omarchy-proaudio-rtl.md) |
| **Ardour** | 9.10-1 | MacBook Pro M1 Max (`aarch64`), `linux-aurora` 7.3.0, Apple J316 codec | 1.6.12 | **2.000 ms** — quantum + 32-sample constant over the control; quantum negotiation on the drop-in alone: PASS | 13–15 per 60 s at 64 samples (strict 0-xrun bars **FAIL**; the codec's playback period is 128 frames, so a fair 64-sample test needs a class-compliant USB interface) | **PASS** on software-path threshold (≤ 2.667 ms in-graph at 64); xrun bars open | [#86](https://github.com/joshuaswarren/omarchy-studio/pull/86) | [`receipts/2026-12-27-ardour-pipewire-64.md`](../../receipts/2026-12-27-ardour-pipewire-64.md) · [condensed receipt](ardour-pipewire-receipt.md) |
| **Bitwig Studio** | 6.0.11 (rev `160070`) | x86_64, Debian 12 container under Xvfb | 1.4.2 | **1.333 ms** — exactly one graph cycle, worst run 64.002 frames; also 2.667 ms @ 128/48k and 2.902 ms @ 128/44.1k | **0** in every pass | **PASS** — software path within the 6.5 ms budget; buffer/quantum settings recorded as per-run readbacks (`auto` block size tracks the graph) | [#94](https://github.com/joshuaswarren/omarchy-studio/pull/94) | [`receipts/2026-12-29-bitwig-pipewire-latency.md`](../../receipts/2026-12-29-bitwig-pipewire-latency.md) · [condensed receipt](bitwig-pipewire-receipt.md) |

## Cross-DAW observations

- **REAPER and Bitwig cost exactly one quantum** through the same kind of loop; a standalone
  JACK client through the same loop reads identically — neither engine adds buffering.
- **Ardour adds a constant +32 samples** on both machines measured so far (9.10/`aarch64` and
  7.3/`x86_64`, where the virtual loop read 3.333 ms at 64 frames — see
  [`receipts/2026-12-27-ardour-pipewire-latency.md`](../../receipts/2026-12-27-ardour-pipewire-latency.md)).
- The software paths are all far below the **6.5 ms** A2.3 target; the physical interface
  (converters + USB queues) is where the budget is spent — the 2026-12-02 Volt 276 receipt
  measured **16.5 ms at 64 samples** through a real interface
  ([`receipts/2026-12-02-volt276-loopback-rtl.md`](../../receipts/2026-12-02-volt276-loopback-rtl.md)).

## Reproduce

- REAPER: `benchmarks/rtl/reaper_rtl.sh` (headless, no display server needed) — procedure in the
  receipt and in [`docs/reaper-pipewire-latency.md`](../reaper-pipewire-latency.md); day-to-day
  setup, tracking and overdub alignment in
  [`docs/reaper-pro-audio-workflow.md`](../reaper-pro-audio-workflow.md).
- Ardour: `tools/pipe-audio/daw_rtl.py` with `jack_iodelay` and `benchmarks/rtl/xrunc.c`,
  per the linked receipt; cable procedure in [`docs/ardour-pipewire-latency.md`](../ardour-pipewire-latency.md);
  Ardour day-to-day setup and session workflow against the measured baseline in
  [`docs/ardour-pro-audio-workflow.md`](../ardour-pro-audio-workflow.md).
- Bitwig: setup, the verified virtual-loopback run and the cable procedure in
  [`docs/bitwig-pipewire-latency.md`](../bitwig-pipewire-latency.md), same tool and xrun counter.
- End-to-end music and podcast workflow (recording, routing without feedback, measured mixing,
  verified low-latency settings, and WAV/FLAC/MP3 export):
  [`docs/music-podcast-workflow.md`](../music-podcast-workflow.md), backed by the
  [2026-12-30 REAPER workflow receipt](../../receipts/2026-12-30-music-podcast-pipewire-workflow.md)
  (`tools/pipe-audio/workflow_e2e.sh`, 48 kHz / 128 frames, 0 xruns in the 11 s recording window) and the
  [2026-12-31 multitrack](../../receipts/2026-12-31-podcast-multitrack-virtual.md) and
  [mixdown loudness](../../receipts/2026-12-31-podcast-mixdown-loudness.md) receipts
  (`tools/pipe-audio/podcast_multitrack_test.py`).

## What is still open (not claimed anywhere above)

- Physical cable loopback RTL (A2.1, A2.3) for all three DAWs.
- 10-minute 0-xrun live-input soak on the studio host with `audio-rt.slice` (A3, A5.2).
- Ardour xrun reduction at 64 samples on a class-compliant USB interface.

# PipeWire as the Pro Audio foundation — assessment

**Date:** 2026-12-31

**Answers:** [issue #13 — Can PipeWire be the foundation for professional audio on Omarchy?](https://github.com/joshuaswarren/omarchy-studio/issues/13)

## Decision

**Build Omarchy Studio on PipeWire.** Do not start a replacement audio server and do not redesign ALSA. The merged REAPER, Bitwig, and Ardour receipts show that PipeWire-JACK can carry all three target DAWs at or very near the graph latency floor; the largest measured latency and stability problems are in physical-interface configuration, real-time host tuning, first-run UX, and vendor-specific hardware control — not in PipeWire's core architecture.

This is a foundation decision, not a release claim. PipeWire is **selected**; it is not yet **gate-complete** for the physical [A2/A5 requirements](../../GATES.md).

## Evidence from the merged DAW receipts

The consolidated receipt is [`receipts/2026-12-30-pipewire-daw-latency.md`](../../receipts/2026-12-30-pipewire-daw-latency.md), with the per-DAW matrix in [`verification-matrix.md`](verification-matrix.md). Every number here is a software-path or in-graph measurement; none is a cabled physical-interface round trip.

| DAW receipt | Measured result | What it establishes | Important caveat |
| :--- | :--- | :--- | :--- |
| **REAPER 7.86** — [condensed receipt](reaper-pipewire-receipt.md), [workflow](../reaper-pro-audio-workflow.md), evidence PR [#87](https://github.com/joshuaswarren/omarchy-studio/pull/87) | Exactly **one quantum** in the client-to-client loop at every tested size from 32–1024 frames, `min == max` in all 48 runs. In the separate monitored-track loop with an additional sink hop, 2.667 ms at 48 kHz / 64 frames and 0 xruns in three 8 s passes. | REAPER adds no buffering of its own on PipeWire-JACK; the monitored path cost is explained by graph hops. | The clean numbers are virtual. Later container runs had xruns under non-real-time load, and REAPER has not yet been measured through a cable and interface. |
| **Bitwig Studio 6.0.11** — [latency guide](../bitwig-pipewire-latency.md), evidence PR [#94](https://github.com/joshuaswarren/omarchy-studio/pull/94) | Exactly **one graph cycle**: 1.333 ms at 48 kHz / 64 frames, 2.667 ms at 48 kHz / 128, and 2.902 ms at 44.1 kHz / 128; 0 xruns across nine 8 s passes. | Bitwig tracks the PipeWire quantum and adds no buffering of its own. | Virtual loop only. Bitwig must be relaunched after changing the clock because its `auto` block size resolves at startup. |
| **Ardour 7.3 / 9.10** — [condensed receipt](ardour-pipewire-receipt.md), [workflow](../ardour-pro-audio-workflow.md), evidence PR [#86](https://github.com/joshuaswarren/omarchy-studio/pull/86) | Ardour consistently costs **one quantum + 32 samples**. On the hardware-clocked Ardour 9.10 graph that was 2.000 ms at 48 kHz / 64; the software-path threshold passed. | Ardour's extra latency is small, constant, and reproducible across versions and architectures. It is not evidence of a PipeWire design failure. | The same Mac built-in codec run failed strict xrun bars: 13–15 xruns per 60 s at 64 and 72 in a 600 s soak. Its playback period is 128 frames, so the fair 64-sample retest needs a class-compliant USB interface. |

Two cross-cutting measurements matter more than the small differences above:

1. **REAPER and Bitwig sit at the PipeWire graph floor; Ardour is only 0.667 ms above it at 48 kHz.** Replacing the audio server cannot meaningfully improve that software overhead.
2. **The physical interface dominates the user-visible budget.** On a Universal Audio Volt 276, the stock 1024-frame path measured 77.6 ms round trip, the 64-frame JACK drop-in reduced that to about 16.6 ms, and the USB buffer rule reduced it further to a 7.34 ms 60 s mean with 0 xruns — still above the 6.5 ms A2.3 target and measured **without a DAW**. See [`receipts/2026-12-02-volt276-usb-buffer.md`](../../receipts/2026-12-02-volt276-usb-buffer.md). The remaining work is interface buffering, USB/host real-time behavior, and measurement with each DAW in the loop.

## Answer to the three proposed paths

### Path 1 — prove PipeWire is viable: **accepted, with open gates**

PipeWire is already the unified server the issue asks for: native PipeWire clients, PulseAudio compatibility through `pipewire-pulse`, JACK applications through `pipewire-jack`, desktop routing, and Bluetooth all share one graph. The [music/podcast workflow](../music-podcast-workflow.md) demonstrates capture through a PipeWire bus, DAW recording over `pipewire-jack`, routing, mixing, rendering, and export with zero counted xruns in the lab. That lab had no hardware or Bluetooth device, so it does not close the hardware coexistence question.

The correct user model is:

1. PipeWire owns all audio; users never start `jackd` or PulseAudio themselves.
2. Studio interfaces use the WirePlumber **Pro Audio** profile and the packaged quantum/USB rules.
3. DAWs use their JACK backend as PipeWire clients.
4. Everyday playback, browser capture, voice, and Bluetooth remain on the same PipeWire graph.
5. Omarchy Studio presents one control surface for interface, rate, quantum, routing, and monitoring. Until `omarchy-studio-controls` exists, `wpctl`, `pw-top`, and `qpwgraph` are the exposed tools.

What Omarchy can deliver without application changes: install `pipewire-jack`, select Pro Audio profiles, seed DAW backend configuration, set the graph rate/quantum, route and meter the graph, ship control panels, and document one path.

What is application territory: REAPER and Ardour attach to JACK as server clients, so their JACK device dialogs do not necessarily enumerate interfaces the way their ALSA dialogs do. If the requirement is hardware selection *inside REAPER's JACK device picker*, that is a Cockos UI/feature change; PipeWire cannot rewrite that dialog. The same boundary applies to Ardour's backend UI. REAPER also reported 0 device latency in the overdub test, so uncorrected overdubs landed late until a manual input offset was entered; whether automatic correction should come from better JACK latency reporting, REAPER's use of it, or both still needs tracing.

### Path 2 — build a unified server from scratch: **rejected**

A new server would not avoid the compatibility problem; it would recreate it. Existing unmodified applications speak ALSA, JACK, PulseAudio, and increasingly PipeWire-native APIs. Meeting the proposed requirements would mean implementing compatibility for those interfaces, session/policy management, graph routing, sample-rate conversion, Bluetooth, security/session integration, and a native API — in effect, rebuilding PipeWire plus WirePlumber with less application adoption and no upstream ecosystem.

The measured evidence removes the performance motivation: two target DAWs already measure exactly one graph cycle, and Ardour is one cycle plus 32 samples. The remaining latency is dominated by USB/converter buffering and host scheduling, which a new user-space server would still inherit because it would still use ALSA drivers. Building a competing server would fragment effort and delay the hardware receipts that actually determine success.

### Path 3 — redesign the full stack including ALSA: **rejected as a systemic redesign**

The Volt 276 trace is the concrete counterexample. Its worst latency came from configuration visible to and controlled by the existing stack: graph quantum, PipeWire's ALSA batching behavior, period size/count, and USB buffering. WirePlumber properties changed the measured round trip from about 16.6 ms to a 7.34 ms mean at 64 frames. No new driver architecture was required for that improvement.

ALSA remains the correct hardware-driver layer to build on. Device-specific gaps should be traced and fixed individually: class-compliant capture/playback, ALSA mixer controls, USB control protocols, firmware behavior, or vendor cooperation. `omarchy-studio-base` already lists `alsa-scarlett-gui` and `oscmix` as optional hardware-control paths, but those are not yet verified support claims. Universal Audio Apollo SHARC DSP and similarly proprietary onboard processing remain vendor/firmware boundaries; replacing ALSA or PipeWire would not create those proprietary features.

## Remaining gaps before PipeWire can be called proven in the studio

| Gap | Evidence required | Current state |
| :--- | :--- | :--- |
| Physical DAW round trips | Cable loopback through a class-compliant USB interface at 48 kHz / 64 frames for REAPER, Bitwig, and Ardour; target < 6.5 ms with 0 xruns (A2.1/A2.3). | Open for every DAW. The Volt 276 baseline without a DAW is already a 7.34 ms 60 s mean, so this is not yet proven. |
| Live tracking soak | Ten minutes of recording/input monitoring at 64 frames with 0 dropouts while desktop/AI load runs (A3/A5.2), on both x86_64 and Apple Silicon. | Open. Ardour failed xrun bars on the built-in Apple codec; container xruns are not valid studio-host evidence. |
| First-run backend seeding | A fresh install opens REAPER and Ardour on PipeWire-JACK with no ALSA/JACK/Pulse choice (A5.1). | **Broken/unfinished.** The measured REAPER 7.86 mode for JACK is `linux_audio_mode=0`; the seeder writes `2`, which opens Dummy Audio. Ardour's `audio-backend=JACK` option is inert unless the `<Extra><AudioMIDISetup>` state names `JACK/Pipewire` and first-run/nag state is seeded. |
| One user-facing interface picker | A simple Omarchy control that selects the interface/profile/quantum, shows xruns, switches devices, and exposes a named browser/desktop loopback without requiring users to know JACK or PulseAudio. | Planned for v0.2; not implemented. Interface switching while a DAW remains open is unverified. |
| Desktop and Bluetooth coexistence | Recording/monitoring in a DAW while desktop playback and a Bluetooth headset/headphone route are active, then switching back to the studio interface. | Unmeasured. PipeWire is architecturally designed for this, but no receipt exists. |
| Hardware capability matrix | Per-interface verification of capture/playback, direct monitoring, loopback, hardware mixer/DSP control, firmware limitations, and Linux tools. Start with the interfaces users actually own. | Only partial evidence exists. Focusrite/RME community control tools are optional packages, not validated; UAD-style proprietary DSP remains unsupported without vendor cooperation. |
| Ardour buffering and xruns | Reproduce and either fix or upstream the constant +32 samples; retest xruns at 64 frames on a class-compliant USB interface. | +32 samples reproduced across Ardour 7.3/9.10 and two architectures. Built-in-codec xruns are documented but not representative of the target USB interface. |
| Automatic overdub compensation | Trace whether PipeWire's JACK latency reporting or DAW-side compensation should remove the manual input offset. | REAPER required a manual offset in the virtual-loop test; real-interface behavior is unmeasured. |

## Questions to answer before v1

1. Can a fresh Omarchy Studio install put REAPER and Ardour onto PipeWire-JACK with no backend choice and no manual XML/`reaper.ini` repair?
2. Can each target DAW meet physical A2.3 (< 6.5 ms RTL at 64 frames, 0 xruns) and the ten-minute A5.2 live-input soak on at least one class-compliant USB interface?
3. Can a user record through that interface while browser/desktop audio and Bluetooth coexist, then switch outputs without learning the words JACK, PulseAudio, or PipeWire?
4. Which interface features are driver/control-panel gaps rather than audio-server gaps, and which require vendor firmware or cooperation?
5. Does real-time host tuning (`rtcqs` fixes, IRQ placement, `audio-rt.slice`) close the remaining xrun margin on stock Omarchy, or is a stronger kernel/scheduling lever required?

## Reassessment trigger

Reopen the foundation decision only if these hardware gates fail **after** the interface rules and real-time host tuning are correct, and the failure is traceable to PipeWire architecture rather than USB/driver/firmware behavior or application UI. Current measurements point the other way: PipeWire's software path is already at the graph floor for two DAWs and within 0.667 ms of it for the third. The engineering priority is therefore to finish the physical receipts and UX integration, not to build a replacement audio stack.

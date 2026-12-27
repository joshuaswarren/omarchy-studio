# 2026-12-27: Ardour 9.10 on PipeWire-JACK at 64 samples — quantum, in-graph round trip, xruns

Full receipt: [`docs/pro-audio/ardour-pipewire-receipt.md`](../docs/pro-audio/ardour-pipewire-receipt.md).
Raw artifacts: [`2026-12-27-ardour-pipewire-64/`](2026-12-27-ardour-pipewire-64/) (`SHA256SUMS`).

MacBook Pro (16-inch, M1 Max, 2021), built-in Apple J316 codec, PipeWire 1.6.12, WirePlumber 0.5.19,
Ardour 9.10-1, `linux-aurora` 7.3.0.aurora6-1, stock tuning, loadavg 2.0-4.0.

| leg | client in the loop | quantum | in-graph round trip | xruns per 60 s |
| :--- | :--- | :--- | :--- | :--- |
| control | pass-through JACK client | 64 | 64.000 samples = 1.333 ms | 1 (twice) |
| Ardour | master bus | 64, drop-in only | 96.000 samples = 2.000 ms | 13 |
| Ardour | master bus | 64, forced | 96.000 samples = 2.000 ms | 15 |
| Ardour | live mic through master, 600 s | 64, drop-in only | - | 72 |
| Ardour | master bus | 128 | 160.000 samples = 3.333 ms | 3 |

- K1 quantum negotiation (drop-in alone): **PASS**. K2 in-graph round trip within 1 sample of the
  control: **FAIL** (Ardour adds a constant 32 samples). K3 0 xruns at 64: **FAIL**.
  K4 0 xruns over 600 s: **FAIL**. K5 physical RTL (GATES A2.3): **NOT EVALUATED** — no loopback cable.
  S1 software-path threshold (<= 2.667 ms in-graph at 64, added after the run to match the sibling
  REAPER receipt): **PASS** at 2.000 ms.
- Cross-check: the [virtual-loop Ardour receipt](2026-12-27-ardour-pipewire-latency.md) reads
  2 x quantum + 32 on Ardour 7.3 / PipeWire 0.3.65 / x86_64; the same constant +32 appears here.
- The built-in codec's playback period is 128 frames (`hw:AppleJ316,1p: follower avail:192 … target:64`,
  749 suppressed resyncs logged by PipeWire); a 64-sample gate needs a class-compliant USB interface.
- Day-one package (A5.1): `audio-backend=JACK` is inert in Ardour 9.10; it opens on JACK only with an
  `<Extra><AudioMIDISetup>` state naming backend `JACK/Pipewire`, plus `.a9` and the memory nag
  handled. Config that worked: `2026-12-27-ardour-pipewire-64/ardour-config-as-seeded/`.
- Host restored to its captured state; every delete through a guarded, dry-run-first script.

# 2026-12-30 — PipeWire Pro Audio latency, consolidated: Bitwig Studio, REAPER, Ardour

One document holding every measured PipeWire Pro Audio latency number this repository has for the
three target DAWs — **Bitwig Studio 6.0.11**, **REAPER 7.86**, and **Ardour 7.3 / 9.10** — with the
matching environments, commands, raw evidence, and the honest reading of what each number does and
does not prove. It consolidates (does not replace) the per-DAW receipts it links; those carry the
full per-run logs.

**All numbers below are software-path round trips on virtual loops.** No cable, converter, USB
interface or speaker was in any measured path, so none of them closes the physical gates
[A2.1/A2.3](../GATES.md) or the live-studio gate A5.2. They exist so anyone can re-run the same
numbers without a display or a cable, and the harnesses run unchanged on a cabled interface.

## 1. Matched comparison — one harness, all three DAWs

All rows below come from the same harness family: `tools/pipe-audio/daw_rtl.py` (impulse fit
against `jack_iodelay`) with `benchmarks/rtl/xrunc.c` counting xruns, through a virtual
`TestLoop` loopback, three 8-second passes per configuration, armed mono input with software
monitoring, no FX, transport stopped in all three runs. Gain: unity for REAPER and Ardour;
Bitwig's demo-project track fader stayed at −10.0 dB, which does not shift the latency fit.
Route in every case:
`jack_delay:out → DAW:in1 → monitored dry track → DAW:out1 → TestLoop:playback_FL →
TestLoop:monitor_FL → jack_delay:in`.

| DAW (version) | Rate / buffer | Final RTL per pass (ms) | Worst RTL (frames) | Xruns | Raw evidence |
| :--- | :--- | :--- | ---: | ---: | :--- |
| REAPER 7.86 (rev `f6d046`) | 48 kHz / 64 | 2.667 / 2.667 / 2.667 | 128.001 | 0 | [JSON](pipe-audio/virtual-48000-64/2026-12-26-reaper-rtl.json) · [results](pipe-audio/virtual-48000-64/2026-12-26-reaper-rtl.results.txt) |
| REAPER 7.86 | 48 kHz / 128 | 5.333 / 5.333 / 5.333 | 256.000 | 0 | [JSON](pipe-audio/virtual-48000-128/2026-12-26-reaper-rtl.json) · [results](pipe-audio/virtual-48000-128/2026-12-26-reaper-rtl.results.txt) |
| REAPER 7.86 | 44.1 kHz / 128 | 5.805 / 5.805 / 5.805 | 256.000 | 0 | [JSON](pipe-audio/virtual-44100-128/2026-12-26-reaper-rtl.json) · [results](pipe-audio/virtual-44100-128/2026-12-26-reaper-rtl.results.txt) |
| Ardour 7.3.0 (headless Lua) | 48 kHz / 64 | 3.333 / 3.333 / 3.333 | 160.004 | 0 | [JSON](pipe-audio/virtual-48000-64/2026-12-27-ardour-rtl.json) · [results](pipe-audio/virtual-48000-64/2026-12-27-ardour-rtl.results.txt) |
| Ardour 7.3.0 | 48 kHz / 128 | 6.000 / 6.000 / 6.000 | 288.000 | 0 | [JSON](pipe-audio/virtual-48000-128/2026-12-27-ardour-rtl.json) · [results](pipe-audio/virtual-48000-128/2026-12-27-ardour-rtl.results.txt) |
| Ardour 7.3.0 | 44.1 kHz / 128 | 6.531 / 6.531 / 6.531 | 288.000 | 0 | [JSON](pipe-audio/virtual-44100-128/2026-12-27-ardour-rtl.json) · [results](pipe-audio/virtual-44100-128/2026-12-27-ardour-rtl.results.txt) |
| Bitwig Studio 6.0.11 (rev `160070`) | 48 kHz / 64 | 1.333 / 1.333 / 1.333 | 64.002 | 0 | [JSON](pipe-audio/virtual-48000-64/2026-12-29-bitwig-rtl.json) · [results](pipe-audio/virtual-48000-64/2026-12-29-bitwig-rtl.results.txt) |
| Bitwig Studio 6.0.11 | 48 kHz / 128 | 2.667 / 2.667 / 2.667 | 128.000 | 0 | [JSON](pipe-audio/virtual-48000-128/2026-12-29-bitwig-rtl.json) · [results](pipe-audio/virtual-48000-128/2026-12-29-bitwig-rtl.results.txt) |
| Bitwig Studio 6.0.11 | 44.1 kHz / 128 | 2.902 / 2.903 / 2.902 | 128.000 | 0 | [JSON](pipe-audio/virtual-44100-128/2026-12-29-bitwig-rtl.json) · [results](pipe-audio/virtual-44100-128/2026-12-29-bitwig-rtl.results.txt) |

Nine configurations, twenty-seven passes, every pass `ok`, zero xruns anywhere. REAPER and Ardour
ran on the **same host, same PipeWire build (0.3.65), identical route**, so their columns are
directly comparable: **Ardour = REAPER + exactly 32 samples** in every configuration (+0.667 ms at
48 kHz, +0.726 ms at 44.1 kHz). Bitwig's series ran on PipeWire 1.4.2 with a different virtual
return and reads **one graph cycle fewer** — see §2 before comparing it against the 0.3.65 rows.

## 2. How to read these numbers (cycle counting)

One PipeWire graph cycle is one quantum: 1.333 ms at 48 kHz / 64 frames, 2.667 ms at 48 kHz / 128,
2.902 ms at 44.1 kHz / 128. A client cannot read what it wrote in the same cycle, so one quantum is
the floor for this loop, and readings above it come in whole cycles — each extra client-to-client
hop adds one — plus any DAW-side buffering of its own (none found for REAPER and Bitwig, a
constant +32 samples for Ardour):

- **REAPER adds nothing.** The 2026-12-26 series above reads 2 quanta because its route contains
  two client-to-client hops (`jack_iodelay` and the sink-monitor return). The [2026-12-27 headless
  probe](2026-12-27-reaper-pipewire-virtual-loopback-rtl.md) put REAPER alone in the loop on
  PipeWire 1.4.2 and read **exactly one quantum at every size 32–1024**, `min == max` in all 48
  runs, identical to a plain JACK control client. Both measurements agree: each hop costs one
  cycle, REAPER's engine adds none of its own.
- **Bitwig adds nothing.** One full graph cycle in every configuration; `jack_iodelay`'s
  `extra loopback latency` line reports the same quantum back (127–128 at 128 frames, 63–64 at 64),
  which is the cycle break of the virtual return, not Bitwig buffering. On PipeWire 1.4.2 the
  one-cycle return is what the REAPER probe independently confirms for a DAW-free loop, so the
  1.333 ms at 48 kHz / 64 is the graph floor itself.
- **Ardour adds a constant +32 samples.** It appears twice, on different Ardour versions
  (7.3 vs 9.10), PipeWire versions (0.3.65 vs 1.6.12) and architectures (x86_64 container vs
  aarch64 Mac): 2 × quantum + 32 in the container virtual loop, quantum + 32 over the control
  client on the hardware-clocked Mac graph (§4). The same-style REAPER loop shows no such
  constant, so the 32 samples are Ardour-side, not platform- or version-specific.
- **Do not compare across harness rows as DAW-only latencies.** The cycle break of the virtual
  return is a property of the PipeWire build and route, not of the DAW (the Bitwig receipt states
  this for its own series). Within §1, only REAPER vs Ardour shares a route; across §1 and §3,
  compare each DAW against its own control or its own one-cycle floor.

## 3. Environments of every measurement

| | REAPER series (2026-12-26) | Ardour series (2026-12-27) | Bitwig series (2026-12-29) |
| :--- | :--- | :--- | :--- |
| Host | UM250, AMD Ryzen 5 PRO 2500U, x86_64, Debian 12 container under Xvfb, no `/dev/snd` | same | same (kernel `-36` below) |
| Kernel | `7.0.14-35-pve` | `7.0.14-35-pve` | `7.0.14-36-pve` |
| PipeWire / PipeWire-JACK | `0.3.65-3+deb12u1` (Debian) | `0.3.65-3+deb12u1` | `1.4.2-1~bpo12+1` (bookworm-backports, private prefix) |
| WirePlumber | not run (private daemon) | package `0.4.13-1` present, **not run** | package `0.4.13-1` present, **not run** |
| RT scheduling | none (no rtkit, `SCHED_OTHER`) | none | none; CPU governor `performance` |
| DAW | REAPER `7.86/linux-x86_64` rev `f6d046`, disposable config | Ardour `7.3.0~ds0` (`1:7.3.0+ds0-1`) headless via `ardour7-lua` | Bitwig `6.0.11` rev `160070`, build `f2730b10e641…`, demo mode (6.1.x needs glibc 2.38) |
| Audio interface | none — virtual `TestLoop` (`support.null-audio-sink`) | none — virtual `TestLoop` | none — virtual `TestLoop` (JACK pass-through client presented as `Audio/Sink`; the 1.4.2 adapter needs a session manager for monitor ports) |
| `jack_iodelay` | jackd2 `1.9.21~dfsg-3` | jackd2 `1.9.21~dfsg-3` | jackd2 `1.9.21~dfsg-3` |
| Measurement-tool commit | `2a50d41f958f72d57f3c78b9e1935f0ff148b2d7` | `2ae5213171d6520fe1121a8437917379cf64670d` | `12d4e67a06abaf9c3b8d810d351750252773e710` |
| Receipt | [2026-12-26-reaper-pipewire-latency.md](2026-12-26-reaper-pipewire-latency.md) | [2026-12-27-ardour-pipewire-latency.md](2026-12-27-ardour-pipewire-latency.md) | [2026-12-29-bitwig-pipewire-latency.md](2026-12-29-bitwig-pipewire-latency.md) |

## 4. Deeper measurements beyond the matched series

### REAPER — quantum sweep 32–1024, headless, no display server ([receipt](2026-12-27-reaper-pipewire-virtual-loopback-rtl.md))

x86_64 LXC container (6 vCPU, 14 GB), Debian 12, kernel `7.0.14-36-pve`, PipeWire
`1.4.2-1~bpo12+1` + WirePlumber `0.5.8-1~bpo12+1` as a private instance, REAPER 7.86 headless
(stock tarball `c2f9d861…03bedb`, repo-patched `libSwell.so` `1eaf48d6…f12b35` pressing only the
first-run dialogs). The JSFX probe on a record-armed, monitored track times the onset of a
16-sample burst on its own sample counter; the control client `vloop` runs the same algorithm as a
plain JACK client.

| Client | Quantum | RTL short runs (samples) | RTL 60 s (samples / ms) | Status |
| :--- | ---: | :--- | :--- | :--- |
| vloop | 32 | 32 / 32 / 32 | 32 / 0.67 | MISSES x1 |
| REAPER | 32 | 32 / 32 / 32 | 32 / 0.67 | MISSES x2 |
| vloop | 64 | 64 / 64 / 64 | 64 / 1.33 | ok |
| REAPER | 64 | 64 / 64 / 64 | 64 / 1.33 | ok |
| vloop | 128 | 128 / 128 / 128 | 128 / 2.67 | ok |
| REAPER | 128 | 128 / 128 / 128 | 128 / 2.67 | MISSES x1 |
| vloop | 256 | 256 / 256 / 256 | 256 / 5.33 | ok |
| REAPER | 256 | 256 / 256 / 256 | 256 / 5.33 | ok |
| vloop | 512 | 512 / 512 / 512 | 512 / 10.67 | ok |
| REAPER | 512 | 512 / 512 / 512 | 512 / 10.67 | ok |
| vloop | 1024 | 1024 / 1024 / 1024 | 1024 / 21.33 | ok |
| REAPER | 1024 | 1024 / 1024 / 1024 | 1024 / 21.33 | ok |

One quantum at every size for both clients, `min == max` in all 48 runs. "MISSES" = a burst lost
with a cycle in an xrun on this deliberately non-RT host (`SCHED_OTHER`, loadavg 74–139 on 6
vCPUs): `xrunc` counted 40 xruns beside REAPER in 60 s at 32, 3 at 64, 2 at 128, and 0 at 256/512/
1024. These xrun counts describe the loaded container, not the studio host. Two operational
findings carry forward: PipeWire 1.4.2's JACK shim **locks the graph quantum**, so the repo's
`node.latency` drop-in did not lower it there (`clock.force-quantum`, or the `omarchy-studio
quantum profile` that uses it, is what moved the quantum); and REAPER reports device latency
0/0 samples at every quantum, so material recorded against this graph lands one quantum late on
the timeline in REAPER 7.86 / PipeWire 1.4.2 unless the device latency is set by hand.

### Bitwig — the same one-cycle reading at every configuration ([receipt](2026-12-29-bitwig-pipewire-latency.md))

No separate sweep was needed: all three configurations in §1 returned exactly one graph cycle
(worst deviation 0.002 frames), and Bitwig's engine resolves `auto` block size once at startup, so
each configuration required a fresh launch with `clock.force-rate` / `clock.force-quantum` set
first — a mid-session quantum change leaves the engine on the old size with a silent loop.

### Ardour — hardware-clocked graph on the studio Mac ([receipt](2026-12-27-ardour-pipewire-64.md), [condensed](../docs/pro-audio/ardour-pipewire-receipt.md))

MacBook Pro (16-inch, M1 Max, 2021), built-in Apple J316 codec, PipeWire `1.6.12`, WirePlumber
`0.5.19`, Ardour `9.10-1`, kernel `linux-aurora` `7.3.0.aurora6-1`, stock tuning, loadavg 2.0–4.0:

| leg | client in the loop | quantum | in-graph round trip | xruns per 60 s |
| :--- | :--- | :--- | :--- | :--- |
| control | pass-through JACK client | 64 | 64.000 samples = 1.333 ms | 1 (twice) |
| Ardour | master bus | 64, drop-in only | 96.000 samples = 2.000 ms | 13 |
| Ardour | master bus | 64, forced | 96.000 samples = 2.000 ms | 15 |
| Ardour | live mic through master, 600 s | 64, drop-in only | - | 72 |
| Ardour | master bus | 128 | 160.000 samples = 3.333 ms | 3 |

Quantum negotiation via the drop-in alone: PASS. In-graph round trip within 1 sample of the
control: FAIL (the constant +32). 0-xrun bars: FAIL — the built-in codec's playback period is
128 frames, so a fair 64-sample xrun test needs a class-compliant USB interface. Physical RTL
(A2.3): NOT EVALUATED — no loopback cable. Software-path threshold (≤ 2.667 ms in-graph at 64):
PASS at 2.000 ms.

## 5. The physical-interface budget (why these numbers are not the RTL a user hears)

The [2026-12-02 Volt 276 receipt](2026-12-02-volt276-loopback-rtl.md) measured a physical cable
loopback on a Universal Audio Volt 276 over USB on an Apple Silicon Mac mini (kernel
`linux-aurora` 7.1.12, PipeWire 1.6.12): **16.48 / 16.68 / 16.43 ms at 64 samples** (60 s run
15.60 ms, 0 xruns), against 8.70 ms raw ALSA and ~1.33 ms of software graph cycle. The ~15 ms
between the software cycle and the physical number is the interface's converters and USB
isochronous queues — it is where the [6.5 ms A2.3 budget](../GATES.md) is won or lost, and none of
the DAW receipts above measured hardware. The Volt cable runs did not include any of the three
DAWs and must not be averaged into this table.

## 6. Gate status

- **A2.1 / A2.3** (physical cable loopback RTL < 6.5 ms at 64 samples, 0 xruns): **not evaluated**
  by any DAW measurement here — virtual loops only.
- **A5.2** (live input, 64 samples, 0 dropouts for 10 minutes): **not met in the measured
  environments** (non-RT container xruns for REAPER; Ardour codec-period xruns on the M1); unmeasured
  on the studio host with `audio-rt.slice`.
- `daw_rtl.py`'s numerical A2.3 scorer prints `PASS` for the 64-frame files and `FAIL` (no 64-frame
  rows) for the 128-frame files in §1; it does not validate the route, so §1's tables, not the
  scorer, are the evidence.
- What the receipts do establish: all three DAW engines run on PipeWire-JACK with their
  software-path round trip at the graph floor — **REAPER and Bitwig exactly one quantum, Ardour
  one quantum + 32 samples** — with 0 xruns in every matched pass, and reproducible harnesses
  ready for the cabled A2 run.

## 7. Reproduce

Per-DAW procedures, including the exact GUI/`reaper.ini`/Lua session setup, are in the three
receipts of §3. The shared core (private PipeWire daemon, force the clock, run the harness):

```sh
pw-cli create-node adapter '{ factory.name=support.null-audio-sink node.name=TestLoop … }'  # per receipt
pw-metadata -n settings 0 clock.force-rate 48000
pw-metadata -n settings 0 clock.force-quantum 64
tools/pipe-audio/daw_rtl.py --out receipts/pipe-audio/virtual-48000-64 \
  --port-out TestLoop:playback_FL --port-in TestLoop:monitor_FL \
  --runs 3 --secs 8 reaper   # or: ardour / bitwig
pw-metadata -n settings 0 clock.force-quantum 0
pw-metadata -n settings 0 clock.force-rate 0
```

REAPER additionally has the display-free harness
(`benchmarks/rtl/reaper_rtl.sh final`, quantum sweep and 60 s runs built in) and Ardour the
hardware-clocked harness (`benchmarks/rtl/loopback.sh`) used for §4.

## 8. Raw evidence index

- [pipe-audio/virtual-48000-64/](pipe-audio/virtual-48000-64/) — `2026-12-26-reaper-rtl.{json,results.txt}`, `2026-12-27-ardour-rtl.{json,results.txt}`, `2026-12-29-bitwig-rtl.{json,results.txt}`
- [pipe-audio/virtual-48000-128/](pipe-audio/virtual-48000-128/) — same three stems at 128 frames / 48 kHz
- [pipe-audio/virtual-44100-128/](pipe-audio/virtual-44100-128/) — same three stems at 128 frames / 44.1 kHz
- [2026-12-27-reaper-pipewire-virtual-loopback-rtl/](2026-12-27-reaper-pipewire-virtual-loopback-rtl/) — 48-run pass 1 + final pass, `pw-top` samples, scheduling, variants, `inputs.txt`/`env.txt`
- [2026-12-27-ardour-pipewire-64/](2026-12-27-ardour-pipewire-64/) — M1 Max hardware-clocked artifacts (`SHA256SUMS`)
- [2026-12-02-volt276-loopback-rtl/](2026-12-02-volt276-loopback-rtl/) — every Volt 276 `jack_iodelay` reading, `pw-top` samples, level check

Per-DAW receipts consolidated here: [REAPER](2026-12-26-reaper-pipewire-latency.md) ·
[REAPER headless sweep](2026-12-27-reaper-pipewire-virtual-loopback-rtl.md) ·
[Ardour](2026-12-27-ardour-pipewire-latency.md) · [Ardour 64 on M1](2026-12-27-ardour-pipewire-64.md) ·
[Bitwig](2026-12-29-bitwig-pipewire-latency.md) · cross-DAW matrix:
[docs/pro-audio/verification-matrix.md](../docs/pro-audio/verification-matrix.md).

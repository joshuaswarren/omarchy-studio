# Ardour on PipeWire-JACK at low latency: measurement receipt (2026-12-27)

**Host:** MacBook Pro (16-inch, M1 Max, 2021), built-in Apple J316 codec. **Stack:** PipeWire 1.6.12,
WirePlumber 0.5.19, Ardour 9.10 (JACK backend), `linux-aurora` 7.3.0.aurora6-1.

**Verdict.** With only the `jack.conf.d/51-omarchy-studio-jack-latency.conf` drop-in staged,
Ardour 9.10 negotiates a **64-sample graph at 48 kHz** (no `clock.force-quantum`), costs
**quantum + 32 samples (2.000 ms at 64)** for one round trip through its master bus, and at 64
samples **xruns about 13 times more than a plain JACK client** on the same graph (13-15 per 60 s,
72 in a 10-minute soak). Against the criteria fixed before the run: quantum negotiation passes; the
software-path latency threshold (<= 2.667 ms in-graph at 64) passes at 2.000 ms; the
"indistinguishable from a plain JACK client" criterion and the 0-xrun criterion at 64 fail;
**physical RTL (gate A2.3) is not evaluated**, because no electrical loopback exists on this host and
none can be attached remotely.

## 1. What this receipt does and does not measure

| Quantity | Definition | Measured here? |
| :--- | :--- | :--- |
| Quantum negotiation | Graph quantum with Ardour open and only the JACK drop-in staged | **Yes** (`pw-top`) |
| In-graph round trip | `jack_iodelay -> Ardour master bus -> jack_iodelay`, entirely inside PipeWire | **Yes** |
| Xruns | JACK xrun callbacks (`xrunc`) and per-node `ERR` counters (`pw-top`) | **Yes** |
| Physical round-trip latency (RTL) | Electrical cable, interface output -> input (GATES A2.1/A2.3) | **No**: no loopback cable |
| Record + monitor a live input | Track armed, monitoring, 10 min, 0 dropouts (GATES A5.2) | **Partly**: live mic through the master bus, no track |

The in-graph number is **not** RTL and must not be compared with the 6.5 ms bar: it excludes the
converters, the ALSA/USB buffering and the analog path. Buffer math for a future cable run:
`RTL = in-graph round trip + playback node latency + capture node latency + converter delay`.

**Related receipts.** This run complements two others from the same day, which measured DAW software
paths on a virtual PipeWire sink with no hardware in the graph:

- [Ardour PipeWire monitoring latency, virtual loopback](../../receipts/2026-12-27-ardour-pipewire-latency.md)
  (Ardour 7.3.0 headless, PipeWire 0.3.65, x86_64 container, `tools/pipe-audio/daw_rtl.py`): a
  record-armed, input-monitored track through a null sink's monitor reads **2 x quantum + 32**:
  160 frames at 64, 288 at 128, zero xruns (nothing to xrun).
- [REAPER PipeWire low-latency measurement receipt](reaper-pipewire-receipt.md): 128 frames at 64
  (exactly 2 quanta) through the same style of virtual loop.

Cross-check: this receipt reads **quantum + 32** (96 at 64, 160 at 128) through Ardour's master bus
on a hardware-clocked graph. The constant **+32 samples** appears in both Ardour setups, on different
Ardour versions (7.3 vs 9.10), PipeWire versions (0.3.65 vs 1.6.12) and architectures (x86_64 vs
aarch64), through a track and through a bus, while the REAPER virtual path shows no such constant.
So the 32 samples are Ardour-side, not platform- or version-specific. What this run adds over the
virtual receipts is the part a null sink cannot show: quantum negotiation against real ALSA nodes,
the xrun behavior of a hardware-clocked graph, and the control client that isolates the DAW.
For a cable run on a real interface, `tools/pipe-audio/daw_rtl.py` is the per-DAW tool those
receipts used; this run used `benchmarks/rtl/loopback.sh` so that the control client and Ardour
go through the identical harness.

## 2. Hardware and software tested

| Item | Value |
| :--- | :--- |
| Computer | MacBook Pro (16-inch, M1 Max, 2021), 10 cores, governor `performance` on all cores |
| Audio interface | Built-in Apple J316 codec (`platform-sound`): sink `Built-in Audio Headphones`, source `Built-in Audio Headset Microphone`. No USB interface attached |
| Kernel | `linux-aurora 7.3.0.aurora6-1` (running `7.3.0-6-2-egpu-ARCH`) |
| PipeWire | `pipewire 1:1.6.12-1`, `pipewire-jack 1:1.6.12-1`, `pipewire-audio 1:1.6.12-1` |
| WirePlumber | `0.5.19-1` (with Omarchy's stock `asahi-jack-switch.lua` policy active) |
| Ardour | `ardour 9.10-1` (`/usr/bin/ardour9`), backend `JACK/Pipewire` |
| JACK tools | `jack-example-tools 4-2` (`jack_iodelay`, `jack_lsp`, `jack_connect`), `alsa-lib 1.2.16.1-1` |
| Package state | `omarchy-studio-base 0.1.0-1` installed (ships the WirePlumber drop-in only); the 64-sample JACK drop-in was staged by hand from this repo (sha256 `68d6ccea…`) |
| Tuning state | Stock: `omarchy-studio on` and the live tier **not** staged; user memlock 8 MB, rtprio 0; PipeWire data loop RT (`data-loop.0` RR rtprio 20 via rtkit) |
| Load | Other agent jobs resident throughout: loadavg 2.0-4.0 on 10 cores (recorded per leg) |

## 3. Methodology

**Control first, same boot, same tool.** A 2-channel pass-through JACK client (`thru.c`, 41 lines,
archived) sits in the loop instead of Ardour for the control legs, so both the latency difference
and the xrun difference between the two loops are the Ardour effect.

**Loop.** `jack_delay:out -> <client> input 1`, `<client> output 1 -> jack_delay:in`, measured with
`jack_iodelay` (the repo harness `benchmarks/rtl/loopback.sh pw`, sha256 `39af1afc…`, three 8 s runs
plus one 60 s run per size). The headset microphone feeds `<client> input 2` and `<client> output 2`
feeds the headphones playback, so both ALSA nodes are in the running graph and the device clock
drives it. The sink was muted for every leg and each leg refuses to start unless `wpctl get-volume`
reports `[MUTED]`; nothing audible was ever connected to the playback ports.

**Quantum.** Leg A reads the quantum the drop-in alone negotiates (`PW_FORCE=0`,
`clock.force-quantum = 0`). Leg B forces it (`PW_FORCE=1`) to show the two agree.

**Sampler.** `pw-top` every 5-10 s on every node (`QUANT`, `RATE`, `ERR`), plus loadavg and
`clock.force-quantum`, so each leg has a per-node ERR delta from its first running sample to its last.

**Ardour setup (needed to get a JACK session at all; see section 5).** `ardour9 -N g20probe -P -n -a`
on the live Hyprland session, user config seeded with the JACK engine state and the session parent
pointed at scratch. Ardour 9.10 has no headless mode; the GUI sat idle on an empty session.

**Legs (one boot, run window 12:59Z-13:54Z).**

| leg | client in the loop | quantum | runs |
| :--- | :--- | :--- | :--- |
| L0 | pass-through (control) | 64, forced | 3 x 8 s + 60 s |
| L1 | Ardour master bus | 64, drop-in only | 3 x 8 s + 60 s |
| L2 | Ardour master bus | 64, forced | 3 x 8 s + 60 s |
| L3 | Ardour, live mic -> master -> muted playback, no `jack_iodelay` | 64, drop-in only | 600 s soak |
| L4 | Ardour master bus | 128, forced | 1 x 8 s + 60 s |
| L0b | pass-through (control, Ardour closed) | 64, forced | 3 x 8 s + 60 s |

**Pass/fail, fixed before the runs (pre-registered).**

| id | criterion | bar |
| :--- | :--- | :--- |
| K1 | Quantum negotiation | every running node at QUANT=64 / RATE=48000 with `clock.force-quantum = 0` |
| K2 | In-graph round trip | every L1/L2 reading <= 129 samples **and** within 1 sample of the control |
| K3 | Xruns at 64 | L1 and L2 60 s legs: `xruns=0` and ERR delta 0 on every node |
| K4 | Soak | 0 xruns and ERR delta 0 on every node over 600 s |
| K5 | Physical RTL | GATES A2.3: < 6.5 ms at 64 samples, 0 xruns — **not evaluated** (no loopback) |
| S1 | Software-path threshold (in-graph only) | Ardour in-graph round trip at 48 kHz / 64 frames **<= 2.667 ms** (= 2 quanta, the value the REAPER virtual path reads in the sibling receipt). A software-path bar, not A2.3 |

K1-K5 were fixed before the run. S1 was added afterwards, when the sibling REAPER receipt landed with
that threshold, so that the two `docs/pro-audio` receipts judge their software paths by the same bar;
it is reported separately and changes none of the pre-registered verdicts.

## 4. Results

**Round trip and xruns (raw lines in `raw/L*-results.txt`, `raw/L*-xrunc.log`).**

| leg | client | quantum | in-graph round trip | xruns, 8 s runs | xruns, 60 s |
| :--- | :--- | :--- | :--- | :--- | :--- |
| L0 | pass-through | 64 forced | **64.000 samples = 1.333 ms** (4/4 runs) | 1 / 0 / 0 | 1 |
| L1 | Ardour | 64, drop-in only | **96.000 samples = 2.000 ms** (4/4 runs) | 2 / 2 / 1 | **13** |
| L2 | Ardour | 64 forced | **96.000 samples = 2.000 ms** (4/4 runs) | 0 / 1 / 2 | **15** |
| L3 | Ardour, 600 s soak | 64, drop-in only | - | - | **72** |
| L4 | Ardour | 128 forced | **160.000 samples = 3.333 ms** (2/2 runs) | 0 | 3 |
| L0b | pass-through, Ardour closed | 64 forced | **64.000 samples = 1.333 ms** (4/4 runs) | 0 / 1 / 0 | 1 |

Every reading is stable to the sample (`distinct=[96.000]`; the 60 s legs show one `96.001`).

**Per-node ERR deltas (first running sample to last; `raw/L*-pwtop-samples.txt`).**

| leg | ardour | headset capture | headphones playback | pass-through / `jack_delay` |
| :--- | :--- | :--- | :--- | :--- |
| L2, Ardour, 64, ~2 min | +13 | +22 | +22 | `jack_delay` +4 |
| L3, Ardour, 64, 10 min | +82 | +71 | +84 | - |
| L4, Ardour, 128, ~80 s | +2 | +3 | +2 | `jack_delay` +1 |
| L0b, pass-through, 64, ~2 min | - | +3 | +0 | +0 / +0 |

**Quantum negotiation (K1).** With Ardour open and `clock.force-quantum = 0`, `pw-top` shows
`ardour  QUANT=64  RATE=48000`, and `jack_iodelay` / `xrunc` report `bufsize=64`. The installed
`omarchy-studio-base` 0.1.0-1 does not ship the drop-in; staged from this repo, it works.

Reading the raw samples: for a JACK client, `pw-top`'s QUANT column is the quantum that client
*requested* (64, from the drop-in), not the graph quantum. In L4 (forced 128) the ALSA nodes show
128 while `ardour` and `jack_delay` still show 64, and the JACK clients report `bufsize=128`. The
effective quantum of each leg is therefore the `bufsize` in `raw/L*-results.txt`, confirmed by the
control loop reading exactly one quantum (64 in L0/L0b).

**Verdicts.**

| id | verdict | evidence |
| :--- | :--- | :--- |
| K1 quantum | **PASS** | QUANT=64 / 48000 on every running node, force-quantum 0 |
| K2 in-graph round trip | **FAIL** | Ardour = quantum + 32 samples: 96 at 64 (control 64), 160 at 128. The extra is a constant 32 samples (0.667 ms), not a multiple of the quantum. The <= 129 bound alone would pass; the control comparison does not |
| K3 xruns at 64 | **FAIL** | 13 and 15 per 60 s with Ardour against 1 and 1 for the pass-through control in the same boot |
| K4 soak | **FAIL** | 72 xruns in 600 s; every node in the chain +71 to +84 |
| K5 physical RTL (A2.3) | **NOT EVALUATED** | no electrical loopback on this host |
| S1 software-path threshold (post hoc) | **PASS** | 2.000 ms at 64 <= 2.667 ms (96 of the 128 samples allowed). Software path only |

**Why 64 samples xruns here (two independent causes, both measured).**

1. The built-in codec's playback period is 128 frames. PipeWire's own journal during the run:
   `spa.alsa: hw:AppleJ316,1p: follower avail:192 delay:192 target:64 thr:64, resync (749 suppressed)`
   - 70 logged plus 749 suppressed resyncs of the playback follower at quantum 64. At 128 the same
   leg drops to 3 xruns per 60 s and +2 to +3 ERR per node.
2. Ardour itself: at the same quantum with the same hardware path, the pass-through client's nodes
   log 0 ERR while Ardour's node logs +13 per 2 min and +82 per 10 min.

Also observed: Omarchy's `asahi-jack-switch.lua` WirePlumber policy logged 16 `table index is nil` /
`wp_properties_get: assertion` lines while JACK clients came and went, and the ALSA nodes were
re-created several times (node IDs changed; mute state carried, ERR counters reset). Whether that
churn contributes to the xruns is not isolated.

## 5. Findings for the day-one package (A5.1: "the user never sees the ALSA/JACK/Pulse choice")

Getting Ardour onto a JACK session took seven launches (13:03Z-13:26Z). Besides the obvious ones
(an X display for its VSTFX module, a well-formed config file), five behaviors of Ardour 9.10
decided which backend it opened; three launches silently opened the **ALSA** backend (Audio/MIDI
Setup dialog, device busy). All are in Ardour 9.10's own code (`gtk2_ardour/engine_dialog.cc`,
`new_user_wizard.cc`, `ardour_ui_startup.cc`, `libs/backends/jack/jack_api.cc`):

1. **`audio-backend=JACK` does not select the backend.** `EngineControl` restores the backend from
   the saved `<AudioMIDISetup>` state; with none it calls `set_default_state()`, which takes the
   first available backend - alphabetically **ALSA**. The first-run seeder's current write is inert.
2. **The state must sit inside `<Extra>`** (`Stateful::save_extra_xml` reads `node.child("Extra")`).
3. **The backend is registered as `JACK/Pipewire`** on Linux, not `JACK`; a state naming `JACK` is
   purged as unavailable and Ardour falls back to ALSA again.
4. **First-run wizard**: gated only on `~/.config/ardour9/.a9` existing.
5. **Locked-memory nag** (memlock 8 MB is the stock limit here): a modal dialog that blocks session
   creation until `instant.xml` contains `<no-memory-warning/>`.

The exact user config that produced the JACK session is committed as
`receipts/2026-12-27-ardour-pipewire-64/ardour-config-as-seeded/config` (plus `instant.xml`). The
seeder change itself is **not** part of this receipt.

## 6. Limits

- No physical RTL. The 6.5 ms gate stays open; it needs an electrical loopback on a class-compliant
  USB interface, and the built-in J316 (128-frame playback period) is the wrong device for a
  64-sample gate.
- The round trip goes through the master bus of an empty session, not through a record-armed track;
  the soak monitors a live mic through the master bus rather than a track.
- The source of Ardour's constant +32 samples (Ardour's JACK backend or PipeWire's client adapter)
  is not isolated; a plain JACK client with the same `node.latency` adds nothing.
- Background load was not controlled (other lanes' jobs resident, loadavg 2.0-4.0); this is the M1
  Max 16-inch, not the M1 13-inch of the 2026-12-18/19 receipts, so no cross-host comparison.
- Deviations from the pre-registered plan: the control client is `thru.c` (`jack_thru` is not
  shipped in `jack-example-tools 4-2`); the all-node sampler lost the L0 and L1 series (its output
  went to stdout), so those two legs carry only the harness's own per-run ALSA deltas and xruns,
  and the control was rerun as L0b with the fixed sampler; L4 is one 8 s run plus 60 s.

## 7. Raw artifacts

`receipts/2026-12-27-ardour-pipewire-64/` (159 files, `SHA256SUMS`):

- `raw/L*-results.txt` - harness result lines, one per run.
- `raw/L*-iod-*-x60.log`, `raw/L*-xr-*.log` - `jack_iodelay` and `xrunc` output per run.
- `raw/L*-pwtop-samples.txt`, `raw/L*-pwtop-*.txt` - per-node QUANT/ERR series and pre/post snapshots.
- `raw/L*-{pre,post}-sink.txt`, `raw/L*-connections*.txt` - mute checks and the wiring per leg.
- `raw/journal-pipewire.txt`, `raw/journal-wireplumber.txt` - the user-service journals for the window.
- `raw/versions.txt`, `raw/pre-*` - the captured pre-state.
- Not committed: the setup log `00-setup.log`, sha256
  `a3f73519715a51e6238e741bbfd97eda1b21a5b41b799a09c35f37cebaa94c68`. It is the source for governor
  `performance`, `ulimit -r 0`, `ulimit -l 8192` and `jack-example-tools 4-2` after install, so no
  committed raw file records those four checks
  ([#131](https://github.com/joshuaswarren/omarchy-studio/issues/131)). No latency or xrun number
  depends on it.
- `raw/pipewire-thread-priorities.txt` - the daemon's threads while the graph runs (`data-loop.0`
  RR rtprio 20), captured after the run under the same daemon instance (PID 1491, started
  2026-12-23 15:28:34) with a 3 s unconnected `jack_iodelay` client; the data-loop thread only
  exists while the graph is active.
- `scripts/` - the leg runner, sampler, soak, setup, Ardour launch/config seeding and cleanup
  scripts; `raw/thru.c` - the pass-through control client.
- `ardour-config-as-seeded/` - the config, `instant.xml` and the empty session file.

Redaction: the private hostname in `wpctl` and journal output is replaced with `studio-host`, and
trailing whitespace is trimmed from the raw text (tool output carries it; `git diff --check` flags
it). Checksums cover the files as committed. Desktop screenshots were not archived.

## 8. Reproduce

```sh
# on the host (per-user; no root except the tool package)
sudo pacman -S --needed jack-example-tools
install -Dm644 packaging/omarchy-studio-base/51-omarchy-studio-jack-latency.conf \
  ~/.config/pipewire/jack.conf.d/51-omarchy-studio-jack-latency.conf
cc -O2 -o xrunc benchmarks/rtl/xrunc.c -ljack -lm
cc -O2 -o thru receipts/2026-12-27-ardour-pipewire-64/raw/thru.c -ljack
wpctl set-mute <sink-id> 1 && wpctl get-volume <sink-id>      # must print [MUTED]

# control: pass-through client in the loop, forced 64
pw-jack ./thru g20thru 900 &
PORT_IN="g20thru:output_1" PORT_OUT="g20thru:input_1" PW_FORCE=1 SIZES=64 ./loopback.sh pw C64

# Ardour: seed the config from ardour-config-as-seeded/, then on the desktop session
ardour9 -N probe -P -n -a
pw-jack jack_connect "Built-in Audio Headset Microphone:capture_MONO" "ardour:Master/audio_in 2"
pw-jack jack_connect "ardour:Master/audio_out 2" "Built-in Audio Headphones:playback_FR"
PORT_IN="ardour:Master/audio_out 1" PORT_OUT="ardour:Master/audio_in 1" PW_FORCE=0 SIZES=64 ./loopback.sh pw A64n
pw-jack ./xrunc 600                                             # the soak
pw-top -b -n 2 | grep -E 'ardour|alsa_'                         # quantum and ERR per node
```

`scripts/g20-leg.sh` and `scripts/g20-soak.sh` do the wiring, the mute check, the sampling and the
harness invocation in one step; `scripts/g20-summarize.py` prints the tables above from the raw files.

## 9. Host changes and cleanup

Every change on the host was pre-registered and reverted, each delete through a local guarded
script (`scripts/g20-cleanup*.sh`) with a dry run first: Ardour stopped, sink unmuted at the
captured volume, drop-in removed, Ardour's config directory back to the single 104-byte `config`
it had before, Ardour's caches removed, scratch removed. `clock.force-quantum` was 0 before and
after. `jack-example-tools 4-2` was left installed.

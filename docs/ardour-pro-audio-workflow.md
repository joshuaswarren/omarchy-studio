# Ardour 9.10 on PipeWire-JACK: pro audio workflow

A day-to-day workflow for tracking and mixing in **Ardour 9.10** on the Omarchy PipeWire graph:
how to get Ardour onto the JACK backend for real (it is not the default and the obvious config
knob is inert), how to run a session once it is there, and what latency and xrun behavior to
expect — every number taken from the measured receipt, not from buffer math.

**The verified receipt this guide cites:**
[Ardour on PipeWire-JACK at low latency — measurement receipt (2026-12-27)](pro-audio/ardour-pipewire-receipt.md)
· [summary and raw artifacts](../receipts/2026-12-27-ardour-pipewire-64.md) (159 files,
`SHA256SUMS`) · evidence PR [#86](https://github.com/joshuaswarren/omarchy-studio/pull/86) ·
row in the [Pro Audio Verification Matrix](pro-audio/verification-matrix.md).

**Scope of the numbers:** they are **in-graph round trips** on a hardware-clocked PipeWire graph
(`jack_iodelay` through Ardour's master bus, entirely inside PipeWire). No cable, converters, USB
interface or speakers were in the path, so none of them are the physical RTL that gate
[A2.3](../GATES.md) requires (< 6.5 ms at 64 samples with 0 xruns), and none close the ten-minute
live-track soak [A5.2](../GATES.md). Keep that separation whenever you quote them.

Tested stack (receipt section 2, raw `versions.txt` in the artifacts directory):

| Item | Verified value |
| :--- | :--- |
| Computer | MacBook Pro (16-inch, M1 Max, 2021), 10 cores, `performance` governor |
| Interface | Built-in Apple J316 codec; **no USB interface attached** |
| Kernel | `linux-aurora` (aurora-silicon/linux), running `7.3.0-6-2-egpu-ARCH` |
| PipeWire | `pipewire` / `pipewire-jack` 1.6.12, WirePlumber 0.5.19 (stock `asahi-jack-switch.lua` policy active) |
| Ardour | `ardour 9.10-1` (`/usr/bin/ardour9`), backend `JACK/Pipewire` |
| Tuning | Stock Omarchy (memlock 8 MB, rtprio 0, `audio-rt.slice` **not** staged), loadavg 2.0–4.0 from resident agent jobs |

## Measured baseline: latency and xruns

One boot, five legs plus a rerun control (receipt section 4; raw `raw/L*-results.txt`,
`raw/L*-xrunc.log`):

| leg | client in the loop | quantum | in-graph round trip | xruns per 60 s |
| :--- | :--- | :--- | :--- | :--- |
| L0 | pass-through JACK client (control) | 64, forced | **64.000 samples = 1.333 ms** | 1 |
| L1 | Ardour master bus | 64, drop-in only | **96.000 samples = 2.000 ms** | **13** |
| L2 | Ardour master bus | 64, forced | **96.000 samples = 2.000 ms** | **15** |
| L3 | Ardour, live mic through master, 600 s soak | 64, drop-in only | — | **72** |
| L4 | Ardour master bus | 128, forced | **160.000 samples = 3.333 ms** | 3 |
| L0b | control rerun, Ardour closed | 64, forced | **64.000 samples = 1.333 ms** | 1 |

How to read this before you set session expectations:

- **Ardour adds a constant +32 samples (0.667 ms) over the control**, not a quantum multiple:
  96 vs 64 at a 64-sample graph, 160 vs 128 at 128. The same constant shows up on a different
  Ardour version, PipeWire and architecture in the [virtual-loop Ardour receipt
  (Ardour 7.3, `x86_64` container)](../receipts/2026-12-27-ardour-pipewire-latency.md), which read
  2 × quantum + 32 (3.333 ms at 64) through a monitored track. Plan around
  **quantum + 32 samples of software-path latency** until a receipt says otherwise.
- **At 64 samples on this built-in codec, xruns are the norm, not bad luck:** 13–15 per 60 s
  against 1 for a plain JACK client on the same boot, and 72 in a 600 s live-mic soak. Two
  measured causes: the codec's playback period is 128 frames (PipeWire logged 70 + 749 suppressed
  playback-follower resyncs), and Ardour's own node accumulates ERR deltas the control's nodes do
  not (+13 per 2 min, +82 per 10 min). **On this interface, run sessions at 128** — 3.333 ms
  in-graph with 3 xruns per 60 s — and treat 64 as a target that needs a class-compliant USB
  interface (Ardour xrun reduction at 64 on such an interface is an explicit open item in the
  [matrix](pro-audio/verification-matrix.md)).
- **Physical context from the same machine family:** on a Universal Audio Volt 276 with the repo's
  USB buffer rule, cabled round trip measured 6.8–9.7 ms per 8 s run and 7.34 ms over 60 s with
  0 xruns at 64 samples ([USB-buffer receipt](../receipts/2026-12-02-volt276-usb-buffer.md);
  15.5–16.6 ms before the rule, 77.6 ms at the stock 1024-frame quantum in the
  [original loopback receipt](../receipts/2026-12-02-volt276-loopback-rtl.md)). The interface and
  its USB buffering dominate the budget — the DAW software path is the small part.
- **What passed and what failed** against the pre-registered criteria: quantum negotiation
  (**K1 PASS** — the drop-in alone negotiates 64/48000 with Ardour open) and the software-path
  threshold (**S1 PASS** — 2.000 ms ≤ 2.667 ms at 64). The "indistinguishable from a plain JACK
  client" bar (**K2**) and both zero-xrun bars (**K3, K4**) **FAIL**; physical RTL (**K5/A2.3**)
  is **NOT EVALUATED** — no loopback cable exists for this host.

## Setup: get Ardour 9.10 onto PipeWire-JACK

Ardour 9.10 does **not** land on JACK because you asked it to. The receipt documents three
launches that silently opened **ALSA** before the working state was found; the differences are in
Ardour's own code (`gtk2_ardour/engine_dialog.cc`, `new_user_wizard.cc`,
`ardour_ui_startup.cc`, `libs/backends/jack/jack_api.cc`). Follow all five steps below and
**verify the engine after every launch** (step 5); "it opened" is not evidence of which backend.

1. **Install the stack.** Install [`omarchy-studio-base`](../README.md) (`makepkg -si` in
   `packaging/omarchy-studio-base/`; answer yes when pacman offers to replace `jack2` with
   `pipewire-jack`), plus `sudo pacman -S --needed jack-example-tools` for `jack_lsp`,
   `jack_connect` and `jack_iodelay`. Run as the desktop user in a normal session.
2. **Stage the 64-sample JACK drop-in.** The receipt ran against the staged file, not the
   packaged one (the installed `omarchy-studio-base` 0.1.0-1 did not ship it):

   ```sh
   install -Dm644 packaging/omarchy-studio-base/51-omarchy-studio-jack-latency.conf \
     ~/.config/pipewire/jack.conf.d/51-omarchy-studio-jack-latency.conf
   ```

   This is what makes every JACK client request 64 frames at 48 kHz without `clock.force-quantum`
   (that is exactly what **K1** verified).
3. **Seed the user config that selects the backend.** Copy the verified state from
   [`receipts/2026-12-27-ardour-pipewire-64/ardour-config-as-seeded/`](../receipts/2026-12-27-ardour-pipewire-64/):
   `config` → `~/.config/ardour9/config` and `instant.xml` → `~/.config/ardour9/instant.xml`
   (adapt or drop the `default-session-parent-dir` scratch path). Five facts make this file work,
   each traced to Ardour 9.10 source in the receipt (section 5):
   - `<Config><Option name="audio-backend" value="JACK"/>` is **inert**: with no saved
     `<AudioMIDISetup>` state, `EngineControl` takes the first available backend — ALSA.
   - The engine state must live inside `<Extra><AudioMIDISetup>` (`Stateful::save_extra_xml`
     reads `node.child("Extra")`), not in `<Config>`.
   - The backend is registered as **`JACK/Pipewire`** on Linux; a state naming plain `JACK` is
     purged as unavailable and Ardour falls back to ALSA again.
   - The first-run wizard is gated only on `~/.config/ardour9/.a9` existing — seed it too (create
     the file) or the wizard resets your state.
   - The locked-memory nag (stock memlock is 8 MB) is a **modal dialog that blocks session
     creation** until `instant.xml` carries `<no-memory-warning/>` — that is why the seeded
     `instant.xml` matters, not just `config`.
4. **Launch a scratch session the way the receipt did:** `ardour9 -N <name> -P -n -a`
   (new session by name, no port auto-connect, no splash, no announcements). For a normal
   desktop start, launch Ardour from your launcher as usual — the seeded config, not the flags,
   is what selects the backend.
5. **Verify the engine — always.** In a terminal:

   ```sh
   pw-top -b -n 2 | grep -E 'ardour|alsa_'          # QUANT=64 RATE=48000 while Ardour runs
   pw-jack jack_lsp -cptL | grep -i ardour          # ardour:Master/audio_in/out ports exist
   pw-metadata -n settings                           # clock.force-quantum untouched unless you forced it
   ```

   If `pw-top` shows no `ardour` row or `jack_lsp` shows no Ardour ports, Ardour opened on ALSA
   (it grabs the device and PipeWire loses it) — quit, recheck step 3, relaunch. Reading
   `pw-top`: for a JACK client the QUANT column is what that client *requested*, not the graph
   quantum; after a forced quantum change, trust the `bufsize` the JACK tools report.

## Session workflow

- **Monitoring.** In **Edit → Preferences → Monitoring**, set *Record monitoring handled by* to
  **Ardour** (software monitoring). With external monitoring, Ardour does not pass the monitored
  input to its outputs — the usual cause of "I arm a track and hear nothing".
- **Routing an input.** Create an audio track, set its input from the routing grid
  (`ardour:<track>/audio_in` follows the capture port you choose), arm it, enable record-monitor.
  Route the track and master at unity with no FX while verifying latency claims; extra sends or
  plugins change the path you are measuring.
- **Quantum changes.** `pw-metadata -n settings 0 clock.force-quantum 128` (or 64) retunes every
  client including Ardour; save the previous value and restore it with `clock.force-quantum 0`
  afterwards (restore `0`, not the nominal value — a leftover force silently overrides the
  drop-in for the whole graph). Re-check `pw-top` after the change; see the `pw-top` caveat above.
- **Watching for xruns while you work.** Keep `pw-top` open: the `ERR` column per node is the
  same evidence the receipt used. For a counted, logged soak, compile the counter once
  (`cc -O2 -o xrunc benchmarks/rtl/xrunc.c -ljack -lm`) and run `pw-jack ./xrunc 600` during a
  take or a rehearsal.
- **CLAP plugins.** Ardour 9.10 has no CLAP plugin type — for prompt-built plugins use the
  [host-compatibility matrix](pro-audio/clap-host-compatibility.md) and pick LV2/VST3 in Ardour;
  the boundaries are documented there and in the
  [migration guide](ableton-live-migration.md).

## Measure your own path

For a cabled, physical-interface measurement (the only kind that speaks to
[A2.1/A2.3](../GATES.md)), follow the [Ardour cable procedure](ardour-pipewire-latency.md)
end to end — mute checks, wiring checks, restore steps included. For the in-graph software path
this receipt measured, `benchmarks/rtl/loopback.sh pw` with `PORT_IN="ardour:Master/audio_out 1"`
and `PORT_OUT="ardour:Master/audio_in 1"` reproduces it (exact commands in
[receipt section 8](pro-audio/ardour-pipewire-receipt.md), one-step wrappers in
[`scripts/g20-leg.sh` / `g20-soak.sh`](../receipts/2026-12-27-ardour-pipewire-64/)). File results
as a dated receipt under [`receipts/`](../receipts/) per the
[evidence bar](../AGENTS.md) — raw output, versions, interface model, pass/fail against the gates.

## What this workflow does not give you (yet)

- Physical RTL at 64 samples (A2.1/A2.3): open for every DAW; needs a loopback cable on a
  class-compliant USB interface.
- Zero-xrun 64-sample Ardour sessions: open until re-measured on such an interface; on the
  built-in J316 codec, run at 128.
- The ten-minute record-and-monitor soak through an armed **track** (A5.2): the receipt's soak
  monitored a live mic through the master bus only.
- The first-run seeder still writes the inert `audio-backend=JACK` option (A5.1 gap); until the
  seeder writes the `<Extra><AudioMIDISetup>` state this guide seeds by hand, a fresh Ardour
  install opens on ALSA.

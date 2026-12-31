# 2026-12-30 — Music/podcast workflow on PipeWire: capture, DAW record/mix, export (virtual lab)

**Verdict: PASS as a workflow verification** — every step of
[`docs/music-podcast-workflow.md`](../docs/music-podcast-workflow.md) ran end to end on a real
REAPER 7.86 on PipeWire-JACK: bus capture measured back at unity, the DAW recorded two armed
tracks at 48 kHz / 128 frames with **0 counted xruns**, the mix's −3 dB/+3 dB pan split measured
in the render as −3.02/+2.99 dB, the offline render produced a 24-bit/48 kHz WAV, and the FLAC
deliverable decoded identical to the render. **This is a no-hardware container lab**: null sinks
stood in for microphones and speakers, so no A2/A5 hardware gate is claimed. Virtual runs never
qualify for physical RTL or live-input gates in this repo.

## Environment

| Component | Version / identity |
| :--- | :--- |
| Host | Debian 12 container (`worker-j16`), kernel `7.0.14-37-pve`, x86_64, **no `/dev/snd`** |
| PipeWire | `0.3.65-3+deb12u1` (same build as the [REAPER RTL receipt](2026-12-26-reaper-pipewire-latency.md)) |
| WirePlumber | `0.4.13-1`, running in a private graph with a private D-Bus session bus |
| JACK tools | jackd2 `1.9.21~dfsg-3` (`jack_lsp`, `jack_iodelay`) via `pw-jack`; xrun counter `benchmarks/rtl/xrunc.c` |
| REAPER | `7.86/linux-x86_64` (pinned tarball sha256, verified by `benchmarks/rtl/reaper/headless-setup.sh`), headless `libSwell.so` |
| Tool commit | `e0aa3f7a61b1179822d4eb7c7112d9dbf621f193` ([env.txt](pipe-audio/workflow-48000-128/env.txt)) |
| Measurement | `sox` `v14.4.2` (stats, rough frequency), `ffmpeg` `5.1.9` (`ebur128`, `ffprobe`) |
| Graph clock | forced `clock.force-rate 48000`, `clock.force-quantum 128` ([settings-forced.txt](pipe-audio/workflow-48000-128/settings-forced.txt)) |
| Tool | `tools/pipe-audio/workflow_e2e.sh` + `tools/pipe-audio/workflow_session.lua` at commit ([env.txt](pipe-audio/workflow-48000-128/env.txt)) |

Raw evidence directory: [`pipe-audio/workflow-48000-128/`](pipe-audio/workflow-48000-128/) — graph
snapshots, per-phase verdicts, measured stats, and the saved project (`podcast-session.RPP`). The
script's console output and the REAPER/`xrunc` session logs stayed in the lab tree; they are not
committed, so re-run the script to regenerate them. One command reproduces it:
`REAPER_DIR=... bash tools/pipe-audio/workflow_e2e.sh <dir>`.

## Method

1. **Private graph**: `pipewire` + `wireplumber` on `PIPEWIRE_RUNTIME_DIR=<lab>/rt` with a
   private `dbus-daemon` session bus (WirePlumber exits without one). Two null sinks:
   `MonitorBus` (created first, so WirePlumber makes it default — the "speakers") and
   `PodcastBus` (the "call"/interface playback). No monitor of `MonitorBus` is wired anywhere,
   so there is no feedback path.
2. **The call**: `sox` synthesizes 8 s of 440 Hz (left) + 880 Hz (right) at −12 dBFS peak —
   measured −15.01 dB RMS per channel ([tone-stats.txt](pipe-audio/workflow-48000-128/tone-stats.txt)).
3. **Capture**: `pw-play --target PodcastBus` plays the file; `pw-record` records. Measured:
   9.72 s, −15.12 dB RMS both channels, rough frequency 446/885 Hz — unity through the bus.
4. **REAPER session** (`workflow_session.lua`, launched by the e2e script under `pw-jack`):
   tracks Guest (mono in 1) and Host (mono in 2), armed + monitored; REAPER's device block
   read back exactly 48 kHz / 128 frames against the forced graph clock
   ([settings-forced.txt](pipe-audio/workflow-48000-128/settings-forced.txt)):
   `device BSIZE true 128` / `device SRATE true 48000`.
5. **Wiring + feedback guard**: the script disconnects any REAPER output WirePlumber auto-linked
   onto `PodcastBus` (the monitored-track-into-own-input trap), then wires
   `PodcastBus:monitor_FL/FR → REAPER:in1/in2` and `REAPER:out1/2 → MonitorBus:playback_FL/FR`,
   and verifies all four links from `jack_lsp -c` before the transport runs
   ([pw-links-recording.txt](pipe-audio/workflow-48000-128/pw-links-recording.txt)).
6. **Record + mix + save + render**: transport records while the call plays
   (`RECORDED wall=7.51 items=2`), mix applied (Guest hard left ×10^(−3/20), Host hard right
   ×10^(+3/20)), project saved, master mix rendered offline (RENDER_CFG `ZXZhdxgAAQ==`,
   24-bit WAV — the same block [CI renders](../tests/test_clap_host_matrix.sh)).
7. **Verification is measured, never assumed** (per-phase verdicts:
   `phase2-verdict.txt`, `phase4-verdict.txt`):
   - capture: duration ≥ 7 s, per-channel RMS within 0.75 dB of the tone, rough frequency within ±15 Hz;
   - routing: all four links present in `jack_lsp -c`;
   - xruns: `xrunc` over the window;
   - mix: render deltas −3.02/+2.99 dB vs the tone (±0.75 dB band), per-channel frequency separation;
   - deliverables: FLAC decode matches the WAV's RMS/Pk lines; MP3 at 192 kbit/s.

## Results

| Phase | Check | Measured | Verdict |
| :-- | :-- | :-- | :-- |
| Capture | `pw-record` off the bus monitor, level + frequency | −15.12 dB vs −15.01 dB tone; 446 / 885 Hz; 9.72 s | PASS |
| Capture | `--target` trustworthiness | capture stream auto-linked to the **default** sink's monitor, not the target | documented finding, wiring made explicit |
| Routing | four links verified in the graph | `PodcastBus:monitor_* → REAPER:in1/in2`, `REAPER:out1/2 → MonitorBus:playback_*` | PASS |
| Record | REAPER on PipeWire-JACK at 128/48000 | `device BSIZE true 128`, 2 items recorded | PASS |
| Stability | xruns during the record window | `xruns=0 in 11 s` — the phase-3 gate fails the script unless the counter reads 0; the raw `xrunc-record.log` stayed in the lab (see Raw evidence above), so this row is script-gated, not log-backed | PASS (script-gated) |
| Mix | render level math | −18.03 / −12.03 dB RMS = **−3.02 / +2.98 dB** vs tone; 447 / 886 Hz | PASS |
| Loudness | render integrated loudness | **−11.4 LUFS I** (sine mix, for reference; work to −16/−19 podcast, −14 music) | measured |
| Export | offline render | 24-bit WAV, 48000 Hz, 2 ch, 5.98 s, 1724082 bytes | PASS |
| Deliverable | FLAC | decode-identical RMS/Pk lines to the WAV | PASS |
| Deliverable | MP3 | `mp3,48000,192000` | PASS |

## Findings recorded along the way

- **`pw-record --target` does not win on WirePlumber 0.4**: the capture stream was auto-linked
  to the default sink's monitor even with `--target PodcastBus`
  ([capture-autolinks.txt](pipe-audio/workflow-48000-128/capture-autolinks.txt)). The guide's
  quick-capture recipe wires the exact monitor ports with `pw-link` and verifies with
  `pw-link -l` mid-capture. `pw-play --target` behaved correctly.
- **WirePlumber auto-links every new playback client to the default sink** — REAPER's outputs
  landed on the default sink the moment they existed. Harmless on `MonitorBus`; a feedback loop
  if it had landed on `PodcastBus`. The e2e script's guard disconnects such links; the guide
  makes the manual check a step.
- **A virtual `Audio/Source` adapter produces no ports** on PipeWire 0.3.65 even with
  WirePlumber running ([labmic-finding.txt](pipe-audio/workflow-48000-128/labmic-finding.txt)),
  so the lab's microphones are bus monitors. On hardware, `system:capture_N` needs none of this.
- **Headless REAPER blocks on the "Files recorded" prompt** after a transport stop: the prior
  autoclicker labels (OK/No/Yes) match none of its buttons, so the modal froze the script's
  deferred loop mid-stop. `benchmarks/rtl/reaper/headless-swell-autoclick.patch` now also
  presses **Save All** (that button exists only on this dialog, so earlier ranks still decide
  every other dialog); the click is in [swell-clicks-head.txt](pipe-audio/workflow-48000-128/swell-clicks-head.txt)
  and the rebuild is `headless-setup.sh`. No previous receipt used transport record, which is
  why this surfaced here first.

## Interpretation and limits

- The numbers demonstrate the **software workflow**: the graph, the DAW integration, and the
  export path do what the guide claims, with objective per-step measurements. Buffer-size
  arithmetic (e.g. "128 frames ≈ 2.67 ms per cycle") is not a latency claim and none is made.
- Everything hardware-dependent is explicitly out of scope: converter/USB round trip
  ([A2.3](../GATES.md) needs the cabled `jack_iodelay` procedure in the
  [REAPER latency guide](../docs/reaper-pipewire-latency.md)), the ten-minute live-input soak
  ([A5.2](../GATES.md)), mic gain, direct monitoring, and RT scheduling (the container has
  no RTKit; REAPER ran at normal priority without issue at 128 frames).
- The lab REAPER used a disposable portable configuration in the lab tree; no user config was
  touched. The saved project and media stayed in the lab; only text evidence is committed.
- Reproduce with `tools/pipe-audio/workflow_e2e.sh`; expect ~30 s on an idle host. Exit 0
  requires every phase's measured checks, not just "files appeared".

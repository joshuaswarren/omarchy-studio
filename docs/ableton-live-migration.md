# Migrate an Ableton Live 11 project to Omarchy Studio

Ableton Live 11 has no Linux build. To move a Set to Omarchy Studio, [choose a transfer route](#pick-a-transfer-route): import a copy into Bitwig Studio, rebuild scenes in Ardour, or move a performance to the REAPER or Ardour timeline. Keep the original Set; none of these routes round-trips it back to Live.

There is no one-for-one Linux replacement for Live. Bitwig Studio, REAPER and Ardour each cover a different part of the workflow, so choose the target before exporting anything. In this document **verified** means the DAW ran on PipeWire-JACK and its monitoring round trip was measured with committed receipts in this repository; it does not mean feature parity with Live or a passed physical-interface latency gate.

## Choose the target DAW

| If your Live 11 work depends on | Start with | Why |
| :--- | :--- | :--- |
| Session View, live clip launching, modular sound design | **Bitwig Studio** | Closest native Linux alternative: Clip Launcher scenes plus a linear Arranger, strong modulation/Grid devices, and approximate `.als` import. Commercial; Linux requirements are x86_64 with AVX2. |
| Linear recording, editing, mixing, routing, scripting, or low-cost evaluation | **REAPER** | General-purpose timeline DAW with deep routing, Track Lanes/Swipe Comping, JSFX/ReaScript, CLAP/LV2/VST3 support, and Intel/ARM Linux builds. Installed by `omarchy-studio-base`. |
| Open-source multitrack recording/mixing, video work, or an inspectable cue workflow | **Ardour** | GPLv2 native DAW with linear sessions, MIDI/audio editing, a Cue non-linear workflow, video timeline, and Linux/macOS/Windows builds. Installed by `omarchy-studio-base`. |
| Apple Silicon (`aarch64`) today | **REAPER or Ardour** | Both are packaged by Omarchy Studio for `aarch64`. Bitwig's published Linux CPU requirement is a 64-bit x86 CPU with AVX2, so do not plan a Bitwig migration on Apple Silicon unless upstream publishes a supported Linux ARM build. |

Each target has a merged workflow guide for day-to-day work on the Omarchy PipeWire graph, and every guide cites the same measured receipts instead of buffer math:

- **Bitwig Studio:** [Bitwig Studio on PipeWire](bitwig-pipewire-latency.md) — setup steps, startup clock order for the `auto` block size, and the verified 1.333 ms input-monitor round trip.
- **REAPER:** [REAPER pro audio workflow](reaper-pro-audio-workflow.md) — everyday setup, tracking, and overdub alignment on PipeWire-JACK.
- **Ardour:** [Ardour pro audio workflow](ardour-pro-audio-workflow.md) — getting Ardour onto the JACK backend for real, session workflow, and the hardware-clocked baseline.

## Live 11 feature map

Use this table to decide what can be rebuilt interactively and what should be printed to audio. Feature summaries reference the official manuals listed in [Feature references](#feature-references).

| Ableton Live 11 feature | Bitwig Studio equivalent | REAPER equivalent | Ardour equivalent | Migration decision |
| :--- | :--- | :--- | :--- | :--- |
| **Session View scenes and clip slots** | **Closest match.** The Clip Launcher is a nonlinear sequencer; clips are grouped into scenes and can be triggered independently of the Arranger. | No built-in scene-launching grid. Rebuild with timeline items, regions/markers, or track templates; third-party extensions are outside this guide. | The Cue window provides a non-linear clip workflow, but its triggering and arrangement model is not a Live clone. | Choose Bitwig when live launching is central. Test Ardour's Cue workflow before committing an open-source set; otherwise print stems and arrange linearly. |
| **Arrangement View** | Arranger Timeline. | Main timeline/edit view. | Editor timeline. | Direct conceptual transfer, but not direct project transfer except through approximate Bitwig `.als` import or exported stems/MIDI. |
| **Launcher/Session clip recording and playback** | Launcher clips can be recorded and their output captured on the Arranger. | Timeline recording only for the native workflow. | Cue recording can capture non-linear clips; mixing linear and non-linear workflows requires manual checking. | Rebuild performance-driven clips in Bitwig or Ardour Cue. Do not expect Live follow/quantization behavior to survive unchanged. |
| **Comping and takes** | Comping support in audio events/takes. | Track Lanes and Swipe Comping are the closest named workflow. | Takes/playlists and editing tools cover the job with a different workflow. | Print the chosen composite when the exact Live comp matters; rebuild editable comps only where the target workflow is already proven. |
| **Warping and time stretching** | The `.als` importer maps Live Warp Modes to the closest match. | Item time stretching with multiple algorithms and pitch/rate controls. | Audio time stretching is available, with a different editing model. | Check transients and loop boundaries against Live. Render warped clips to audio when the timing must be exact. |
| **Audio and MIDI clip editing** | Clip/event editors for audio and notes. | Full audio item and MIDI editor workflow. | Audio region and MIDI editing workflows. | Export MIDI clip data and audio files; rebuild fades, gains, loops and clip-level settings by hand. |
| **Instruments, effects and racks** | Strong native device system, nested devices, modulators and The Grid. | FX chains, hundreds of built-in effects, JSFX and native CLAP/LV2/VST3 plugins. | Plugin chains and bundled plugins; use LV2/VST3. Ardour 9 has no native CLAP plugin type. | Live devices and rack macros never transfer as-is. Bitwig import is approximate; otherwise rebuild chains with native plugins or Track B3 CLAPs. |
| **Max for Live devices** | No Max for Live equivalent. The Grid is the closest modular sound-design environment, but it does not run Max patches or the Live API. | No equivalent. JSFX and ReaScript are the practical porting targets. | No equivalent. Lua scripting covers some automation/extension work, not Max patches. | Treat Max for Live as a rewrite. Print its output if the sound only needs to be fixed; port the behavior only when it must remain editable. |
| **Push and Live-specific control surfaces** | Generic MIDI/controller integration; Push is not a Bitwig-native replacement. | Generic control surfaces, MIDI learn, OSC and scripting; Push is not a REAPER-native replacement. | MIDI learn/control surfaces and OSC; Push is not an Ardour-native replacement. | Keep Push with Live or use it only as a generic controller after verifying the exact mode. Budget time for a new controller mapping. |
| **Video scoring** | Not the strongest reason to choose Bitwig; verify current video workflow before relying on it. | Video playback/support in the timeline; suitable for basic scoring workflows. | Video Timeline, frame thumbnails and synchronized video monitor are documented parts of Ardour. | For picture-heavy work, prototype in Ardour or REAPER before migrating the whole session. |
| **Plugin format migration** | Native Linux CLAP/VST3 support; no way to host macOS AU or missing vendor plugins. | Native CLAP/LV2/VST3 plus JSFX; vendor Linux coverage still varies. | Official Ardour plugin formats are LV2, VST2/VST3, LADSPA and AU on macOS; CLAP is not documented as an Ardour format. | Replace plugins with native Linux builds in a format the chosen host actually loads. Do not use Wine/VST bridging: it is explicitly out of scope for Omarchy Studio. |
| **Project interchange** | Reads Ableton `.als` approximately and reads/writes `.dawproject`. | No direct Live Set import. Use stems + MIDI; `.dawproject` exchange is possible only through external conversion workflows. | No direct Live Set import. Use stems + MIDI. | `.dawproject` is not a Live export. For REAPER/Ardour, print stems and export MIDI; for Bitwig, import a copied `.als` and repair it manually. |

## Configure PipeWire before importing

Configure the audio graph first. In JACK mode the DAW follows PipeWire's graph quantum; a buffer-size field inside the DAW is not proof of the negotiated block size.

1. **Install Omarchy Studio.** When pacman offers to replace `jack2` with `pipewire-jack`, accept: JACK clients are then served by PipeWire rather than a separate `jackd`.

   ```sh
   git clone https://github.com/joshuaswarren/omarchy-studio
   cd omarchy-studio/packaging/omarchy-studio-base
   makepkg -si
   ```

2. **Enable the real-time studio tuning** and inspect the checklist:

   ```sh
   sudo omarchy-studio on
   systemctl --user restart pipewire pipewire-pulse wireplumber
   omarchy-studio status
   ```

   `on` stages the real-time limits, udev/sysctl rules, `rtirq`, and `audio-rt.slice` / `studio-ai.slice` CPU isolation. Restarting the user services drops the current audio graph and makes the WirePlumber/Slice configuration take effect in the desktop session. Resolve any `status` failures before measuring latency.

3. **Confirm the interface profile.** The package installs [`51-omarchy-studio-proaudio.conf`](../packaging/omarchy-studio-base/51-omarchy-studio-proaudio.conf), which selects the USB **Pro Audio** profile and fixes the tested USB buffer layout. Inspect the card and ports:

   ```sh
   wpctl status
   pactl list cards
   pw-jack jack_lsp -cptL
   ```

   If a USB interface did not select Pro Audio after a WirePlumber restart, find its card name in `pactl list cards` and use the exact `Name:` value to select the profile explicitly:

   ```sh
   pactl set-card-profile alsa_card.usb-YOUR-INTERFACE pro-audio
   ```

4. **Set the tracking clock explicitly.** Start at 48 kHz / 64 frames:

   ```sh
   pw-metadata -n settings 0 clock.force-rate 48000
   omarchy-studio quantum set 64
   omarchy-studio quantum show
   ```

   These are global graph overrides. The JACK drop-in [`51-omarchy-studio-jack-latency.conf`](../packaging/omarchy-studio-base/51-omarchy-studio-jack-latency.conf) requests `64/48000`, but the REAPER receipt shows that the request alone did not lower a PipeWire 1.4.2 graph; use the explicit force for a controlled tracking session. To return to graph-following behavior after testing:

   ```sh
   omarchy-studio quantum set 0
   pw-metadata -n settings 0 clock.force-rate 0
   ```

5. **Select the JACK backend in each DAW.** Fresh Omarchy Studio installs seed REAPER (`linux_audio_mode=2`, 48 kHz, 64 frames) and Ardour (`audio-backend=JACK`) without overwriting existing configuration. Existing installs still need a manual check:

   - **REAPER:** **Options → Preferences → Audio → Device → JACK**; for measurement leave `Auto-start jackd` and hardware auto-connect off. Everyday setup and tracking live in the [REAPER pro audio workflow](reaper-pro-audio-workflow.md).
   - **Ardour:** choose **JACK/PipeWire** in Audio/MIDI Setup and use Ardour software monitoring when measuring input monitoring. The full backend and session workflow is in the [Ardour pro audio workflow](ardour-pro-audio-workflow.md).
   - **Bitwig Studio:** **Settings → Audio → JACK**, choose the PipeWire device, and leave block size on `auto`. Set the graph clock before launching Bitwig; the measured 6.0.11 engine resolved `auto` at startup rather than following a mid-session quantum change. The full procedure is the [Bitwig Studio on PipeWire guide](bitwig-pipewire-latency.md).

6. **Smoke-test the native plugin paths** before rebuilding a project:

   ```sh
   omarchy-studio plugins discover
   pw-top
   ```

   Keep `pw-top` open while recording or measuring. Its negotiated quantum/rate and `ERR` counters are evidence; the DAW's nominal buffer preference is not.

## Latency Verification

The following receipts verify that the three alternative DAWs run through PipeWire-JACK and provide measured software-path monitoring latency. They intentionally use virtual or in-graph loops so they are reproducible; they do **not** include converters, USB queues, a cable, speakers or microphones and therefore do not close the physical gates in [`GATES.md`](../GATES.md). Read the canonical [Pro Audio Verification Matrix](pro-audio/verification-matrix.md) before comparing rows. Each row cites the merge PRs that landed its evidence as a CI-passing change; since the 2027-01-01 settings passes, the docs-lint CI lane also replays the committed REAPER and Bitwig evidence (`tests/test_reaper_low_latency.py`, `tests/test_bitwig_low_latency.py`) and fails if the recorded runs stop supporting the claims.

| DAW | Verified version / host | Measured round trip | Xrun result in the cited runs | Evidence PR | Receipt |
| :--- | :--- | ---: | :--- | :--- | :--- |
| **Bitwig Studio** | 6.0.11, x86_64 Debian 12 container, PipeWire 1.4.2 | **1.333 ms** software path at 48 kHz / 64 frames | 0 in all nine passes | [#114](https://github.com/joshuaswarren/omarchy-studio/pull/114), [#160](https://github.com/joshuaswarren/omarchy-studio/pull/160) | [Bitwig PipeWire latency receipt](../receipts/2026-12-29-bitwig-pipewire-latency.md); [consolidated matched-harness receipt](../receipts/2026-12-30-pipewire-daw-latency.md); [condensed receipt with the recorded buffer/quantum settings](pro-audio/bitwig-pipewire-receipt.md) |
| **REAPER** | 7.86, x86_64 Debian 12 and Debian 13 containers, PipeWire 1.4.2 | **1.333 ms** software path; exactly one quantum at 48 kHz / 64 frames on three hosts, including the 2026-12-31 second-host replication and the 2027-01-01 native-trixie re-verification with the buffer/quantum settings recorded as raw dumps | 3, 8 and 30 in the loaded non-RT 60 s container runs across the three hosts; not zero-xrun hardware passes | [#124](https://github.com/joshuaswarren/omarchy-studio/pull/124), [#158](https://github.com/joshuaswarren/omarchy-studio/pull/158) | [REAPER virtual-loopback RTL receipt](../receipts/2026-12-27-reaper-pipewire-virtual-loopback-rtl.md), [replicated on a second host 2026-12-31](../receipts/2026-12-31-reaper-pipewire-virtual-loopback-rtl.md), [re-verified on trixie with recorded settings 2027-01-01](../receipts/2027-01-01-reaper-pipewire-low-latency.md); [condensed receipt](pro-audio/reaper-pipewire-receipt.md) |
| **REAPER (Omarchy hardware)** | 7.86, MacBook Pro M1 Max (`aarch64`) running Omarchy, built-in codec in the Pro Audio profile, PipeWire 1.6.12 | **1.333 ms** in-graph at 48 kHz / 64 frames and **2.667 ms** at 128 frames — identical to the plain JACK control, so REAPER added no buffering of its own | 21 in 60 s at 64 frames and 1 in 60 s at 128 frames on the built-in codec; strict zero-xrun bars remain open | [#157](https://github.com/joshuaswarren/omarchy-studio/pull/157) | [REAPER Omarchy Pro Audio receipt](../receipts/2027-01-01-reaper-omarchy-proaudio-rtl.md) |
| **Ardour** | 9.10, MacBook Pro M1 Max (`aarch64`), PipeWire 1.6.12 | **2.000 ms** in-graph at 48 kHz / 64 frames (quantum + 32); **1.333 ms** in-graph at 48 kHz / 32 frames | 13–15 per 60 s at 64 samples and 13 / 6 / 42 in the three 8 s passes at 32 samples, all on the built-in codec, so strict zero-xrun bars remain open | [#126](https://github.com/joshuaswarren/omarchy-studio/pull/126) | [Ardour 64-sample PipeWire receipt](../receipts/2026-12-27-ardour-pipewire-64.md), [Ardour 32-sample receipt](../receipts/ardour-pipewire-latency.md); full analysis in the [Ardour PipeWire receipt](pro-audio/ardour-pipewire-receipt.md) |
| **Ardour** | 7.3, x86_64 Debian 12 container, PipeWire 0.3.65, virtual loopback | **3.333 ms** worst-case software path at 48 kHz / 64 frames | 0 in all nine 8 s passes; CI replays the committed evidence as a PASS against the strict 6.5 ms / zero-xrun budget | [#156](https://github.com/joshuaswarren/omarchy-studio/pull/156) | [Ardour virtual-loopback receipt](../receipts/2026-12-27-ardour-pipewire-latency.md) |

One migration-relevant REAPER finding: on PipeWire 1.4.2, REAPER 7.86 reports 0/0 input/output latency while the measured round trip is one quantum, so recordings land late on the timeline (usually one quantum in the virtual-loop tests — 64 samples in 3 of 3 takes at 64 frames, and 128 samples in 2 of 3 takes / 256 in the third at 128 frames) unless the input manual offset is measured and set by hand (**Options → Preferences → Audio → Recording** → **Input manual offset**, `adjrecmanlatin` in `reaper.ini`). The overdub alignment procedure is in the [REAPER pro audio workflow](reaper-pro-audio-workflow.md#line-up-your-overdubs).

The physical-interface context matters. On the tested Universal Audio Volt 276, the packaged USB buffer rule measured **9.13 / 9.13 / 9.01 ms** round trip at 48 kHz / 64 frames with 0 xruns in short runs; a separate 60 s DAW run, after a desktop stream had opened the device, measured **9.15 ms** with 0 xruns. Both are far below the 16.6 ms measured before the USB fix and the 77.6 ms stock 1024-frame quantum. That is real physical loopback evidence, but it is still above the strict **< 6.5 ms** A2.3 target. See the [Volt USB-buffer receipt](../receipts/2026-12-02-volt276-usb-buffer.md) and the [original Volt loopback receipt](../receipts/2026-12-02-volt276-loopback-rtl.md). Do not promise a migrating user 1.3 ms at the hardware: the DAW software path and interface path are separate measurements.

To reproduce or extend the measurements, follow [`docs/reaper-pipewire-latency.md`](reaper-pipewire-latency.md), [`docs/ardour-pipewire-latency.md`](ardour-pipewire-latency.md), and [`docs/bitwig-pipewire-latency.md`](bitwig-pipewire-latency.md); the completed Ardour virtual-loopback run is also committed as a [measured receipt](../receipts/2026-12-27-ardour-pipewire-latency.md), and the Ardour 32-sample procedure and raw evidence are in [that receipt](../receipts/ardour-pipewire-latency.md). The exact PipeWire clock levers and DAW buffer settings behind the REAPER and Bitwig numbers are recorded in the [REAPER condensed receipt](pro-audio/reaper-pipewire-receipt.md) and the [Bitwig condensed receipt](pro-audio/bitwig-pipewire-receipt.md). Use the cable procedure for any physical-interface claim.

## Feature references

Official feature references used for the matrix:

- Ableton: [Session View](https://www.ableton.com/en/manual/session-view/), [Arrangement View](https://www.ableton.com/en/manual/arrangement-view/), [Audio Clips, Tempo, and Warping](https://www.ableton.com/en/manual/audio-clips-tempo-and-warping/), and [Max for Live](https://www.ableton.com/en/manual/max-for-live/).
- Bitwig: [One DAW, Two Sequencers](https://www.bitwig.com/userguide/latest/one_daw_two_sequencers/), [Clip Launcher](https://www.bitwig.com/userguide/latest/the_clip_launcher/), [Working with Audio Events](https://www.bitwig.com/userguide/latest/working_with_audio_events/), [Live `.als` import notes](https://www.bitwig.com/support/technical_support/importing-ableton-live-sets-als-40/), and [downloads/system requirements](https://www.bitwig.com/download/).
- REAPER: [feature overview](https://www.reaper.fm/) and [Linux downloads](https://www.reaper.fm/download.php).
- Ardour: [Cue](https://manual.ardour.org/cue/), [Clips](https://manual.ardour.org/clips/), [Video](https://manual.ardour.org/video/), and [downloads](https://ardour.org/download.html).
- PipeWire: [project overview](https://pipewire.org/) and [`pw-jack` manual](https://pipewire.pages.freedesktop.org/pipewire/devel/page_man_pw-jack_1.html).

## What transfers, and what does not

- **Bitwig Studio** can import Ableton Live `.als` sets. Bitwig's importer documents Live 8.1-or-later sets from Bitwig 4.0 onward; Live 11 support is version-dependent, so test a copy first. Treat arrangement content and automation as approximate: verify clips, tempo, time signatures, cue markers, devices and routing manually. Native synths and racks are approximate, common effects are recreated with key parameters only, and track input routings are not imported. See [Bitwig's Live import notes](https://www.bitwig.com/support/technical_support/importing-ableton-live-sets-als-40/).
- **`.dawproject`** is supported by Bitwig Studio and Studio One; the current DAWproject list names Bitwig Studio 5.0.9 and Studio One 6.5. Ableton Live 11 does not read or write it, so `.dawproject` is not a direct Live export. See [DAWproject support](https://github.com/bitwig/dawproject).
- **MIDI export** from Live 11 is one clip at a time, in SMF0 format at 96 ppq. Select a MIDI clip and use **File → Export MIDI Clip** (or the clip context menu). To export a whole MIDI track, consolidate its clips first. MIDI export carries notes, velocities and timing; treat it as note data, not as an automation export. See [Ableton's MIDI export notes](https://help.ableton.com/hc/en-us/articles/209068169).
- **Freeze and flatten** render devices and arrangement automation into audio. Flatten removes the original devices and clips, so save a copy first. See [Ableton's CPU and freeze notes](https://help.ableton.com/hc/en-us/articles/12911009486108-Optimizing-CPU-Intensive-Devices).
- **CLAP** is not hosted by Live 11. Use REAPER or Bitwig for Track B3 CLAP plugins. For Ardour, choose [native LV2 or VST3 alternatives](https://manual.ardour.org/working-with-plugins/).

### Pick a transfer route

Work on a copy in Live and run **Collect All and Save**. For a Session View Set, decide whether you need to **launch scenes again** or **keep one performance**.

- **Bitwig Studio — import the grid.** Install Bitwig separately on `x86_64` with AVX2. Open the copied `.als` with its collected samples. Bitwig imports scenes and clips, but not track inputs. Reconnect inputs, replace empty Chain devices and test scene changes against Live before saving a native Bitwig project.
- **Ardour — rebuild the grid.** Render each loop to audio or export its MIDI clip. In [Cue](https://manual.ardour.org/cue/setting-up-cues/populating-the-cue-grid/), right-click a trigger slot on a matching audio or MIDI track and choose **Load**. Put clips from the same scene in one row. Set launch quantization and follow actions, then trigger two rows in sequence to check the transition.
- **REAPER or Ardour — keep a performance on the timeline.**
  1. In Live, turn on [Arrangement Record](https://www.ableton.com/en/live-manual/11/session-view/#recording-sessions-into-the-arrangement), launch the scenes, then stop. Click **Back to Arrangement** if lit and audition the take.
  2. Select the full range including effect tails. Use [File → Export Audio/Video](https://www.ableton.com/en/live-manual/11/managing-files-and-sets/#exporting-audio-and-video) → **All Individual Tracks** with WAV output. Export **Master** separately over the same range as a reference.
  3. Place the equal-length WAVs on separate tracks at the same start time. Use either a group mix or its child tracks, not both. Compare against the Master export without mixing it in.

`omarchy-studio-base` installs REAPER and Ardour on both `x86_64` and `aarch64`. For further interchange, export `.dawproject` from Bitwig after cleanup to a compatible DAW such as Studio One Pro 7 (also installed separately).

## Track mapping

Use this map as the migration worksheet. Name target tracks with the original Live track name and keep a copy of the Live Set open for reference.

| Ableton Live 11 item | Omarchy Studio target | What to do |
| :--- | :--- | :--- |
| Audio track and audio clips | Native DAW audio track | Use **Collect All and Save** to gather source samples, then freeze/flatten or render the track to audio for a fixed print. Import the audio into the target DAW. Re-check clip gain, fades, warp mode and loop boundaries. |
| MIDI track and MIDI clips | Native DAW MIDI track + CLAP or bundle instrument | Export each MIDI clip with **File → Export MIDI Clip**; consolidate first when one track should become one clip. Import the MIDI, then load a native instrument or Track B3 CLAP plugin. |
| Ableton device or rack | Native CLAP/LV2/VST3 chain | Recreate the chain in the target DAW. Bitwig import gives a rough starting point for many devices and racks, not parameter-exact copies. Map macros to target parameters or DAW automation lanes. |
| Return track and send effects | Return/bus track | Recreate sends and the effect chain. If the wet sound must be exact, print the return as audio; if it must remain editable, rebuild it with native plugins. |
| Group track | Group/folder track | Recreate the group and child routing. Check group gain and any group-level processing. |
| Master track | Master bus | Recreate master processing with native plugins or print the master and per-track stems. Do not expect the Live master chain or master automation to transfer. |
| Clip launcher and scenes | Bitwig Clip Launcher, Ardour Cue or timeline tracks | [Import, rebuild or record the performance](#pick-a-transfer-route). Compare launch timing, loops and scene changes with the original. |
| MIDI/Audio From routing and sidechains | Manual target-DAW routing | Reconnect inputs, sidechain sources and sends by hand. Bitwig's Live importer does not import track input routings. |
| Automation envelopes | Target DAW automation lane or CLAP parameter | Bitwig import can carry some arrangement automation approximately; verify every lane, and rebuild it for other targets. For a Track B3 CLAP replacement, map each Live device parameter to the CLAP parameter name and redraw the envelope against that parameter. |

## Automation export steps

Live 11 has no native automation-only export format. Do not try to preserve automation through MIDI export; use one of these routes instead.

1. **Work on a copy.** In Live 11, save a copy of the Set and run **Collect All and Save**. Record track names, device names, parameter ranges, automation breakpoint times and values, and any macro mappings in a handoff sheet.
2. **Choose editable or fixed audio.** For editable arrangement automation, use the Bitwig `.als` import route. For a fixed print, use freeze/flatten or render audio; automation is baked into the rendered audio and is no longer editable.
3. **Bitwig route (x86_64):** open the `.als` in Bitwig Studio and inspect clips, tempo, time signatures and automation. Recreate native synths, racks and effects whose parameters did not survive the approximate import. If another DAW needs `.dawproject`, save/export it from Bitwig after cleanup and confirm the receiving DAW supports the file.
4. **Stems route (REAPER or Ardour):** render each track to audio with the automation you want fixed, including dry stems where you need to rebuild effects later. Freeze captures arrangement automation; verify any Session-view clip behavior before relying on it. Keep the original Live Set for future edits.
5. **Rebuild editable automation in the target:** set the same tempo, time signature and sample rate, create automation lanes for the target device or CLAP parameters, and copy the breakpoint times/values from the handoff sheet. For Track B3 plugins, confirm the parameter names and ranges before drawing automation.
6. **Verify before deleting Live.** A/B the rendered stems and the new project, check polarity, gain, timing and plugin latency, and confirm that every automation that matters is either editable in the target or intentionally fixed in a stem.

For a quick recovery reference, `.als` files are gzip-compressed XML and can be inspected with `gzip -dc`/`zcat`; that is an unsupported last-resort inspection method, not an interchange format. Do not depend on the internal XML schema across Live versions.

## Track B3 prompt-to-CLAP pipeline

Track B3 builds a native `.clap` for the host architecture, runs the automated safety gate, and only installs a build whose render directory carries a matching `gate.ok`. The gate covers the B3.2 checks: finite output, no denormal/NaN/Inf, DC offset, parameter sweep/zipper behavior, and the 64-frame/48 kHz CPU budget. When `omarchy-studio-clap-validate` is present, `synth gate` also runs structural validation on the measured build. The linear recipe is the [prompt-to-CLAP pipeline runbook](prompt-to-clap-pipeline.md); the verified end-to-end toolchain evidence is in the [Track B3 prompt-to-CLAP pipeline receipt](../receipts/2026-12-29-prompt-to-clap-pipeline.md).

### Prerequisites

- `omarchy-studio-base` for the CLI, plugin bundle, `omarchy-studio-clap-render`, and `omarchy-studio-clap-validate`.
- `omarchy-studio-ear` for `dspgate`. It is not installed by `omarchy-studio-base`; build it from this checkout and either put it on `PATH` or point `DSPGATE` at it:

  ```sh
  (cd ear && cargo build --release)
  export DSPGATE="$PWD/ear/target/release/omarchy-studio-ear"
  ```

- For `.c` sources, CLAP headers (`clap` package on Arch, or set `CLAP_INCLUDE`).
- For `.dsp` sources, `faust2clap`; for `.cmajorpatch` sources, `cmaj`.
- A fresh render directory for each build. The gate binds its verdict to the build's SHA-256.

### Build, gate and install

For a prompt-generated `.dsp`, `.cmajorpatch` or `.c` source, the one-command path is:

```sh
omarchy-studio synth run path/to/effect.dsp /tmp/effect-render
```

`synth run` compiles the source, renders it, runs `omarchy-studio-ear dspgate`, and installs the `.clap` into `~/.clap` only when the gate passes. Use the staged commands when you want to inspect each step:

```sh
omarchy-studio synth compile path/to/effect.dsp
omarchy-studio synth render path/to/effect.dsp /tmp/effect-render
omarchy-studio synth gate /tmp/effect-render
omarchy-studio synth install path/to/effect.clap /tmp/effect-render
```

`synth install` refuses a build whose hash differs from the one recorded in `gate.ok`. Do not load a failed or ungated plugin into the audio graph.

For the C++ scaffold in this repository:

```sh
cmake -S plugins/track-b3 -B build/track-b3 -DCMAKE_BUILD_TYPE=Release
cmake --build build/track-b3 --parallel
ctest --test-dir build/track-b3 --output-on-failure
omarchy-studio synth render build/track-b3/track-b3-prompt.clap /tmp/track-b3-render
omarchy-studio synth gate /tmp/track-b3-render
omarchy-studio synth install build/track-b3/track-b3-prompt.clap /tmp/track-b3-render
```

The scaffold's `PluginInstance::processSample()` is the audio-thread insertion point for generated DSP. It must remain free of allocation, locking, I/O and unbounded work. Keep state resets in `reset()`.

### Load and map in the target DAW

1. Rescan plugins or restart the target DAW so it sees the new file in `~/.clap`.
2. Check what the host can see:

   ```sh
   omarchy-studio plugins discover
   ```

3. Place the CLAP plugin in the target track's chain where the Live device or rack was.
4. Map the Live device's automated parameters to the CLAP parameter names, then rebuild the envelope using the automation steps above. Track B3 installation is a file install; it is not a guarantee of live hot-load in every DAW.
5. Keep the `.clap` and its render directory together as evidence. If the plugin is rebuilt, its hash changes and the old gate verdict no longer applies: re-render and re-gate before installing the new build.

## Migration checklist

- [ ] Choose Bitwig, REAPER or Ardour from the feature map before exporting anything.
- [ ] Configure PipeWire, select the Pro Audio profile, force 48 kHz / 64 frames for tracking, and smoke-test plugin discovery.
- [ ] Read the latency receipt for the chosen DAW, apply its recorded PipeWire/DAW buffer settings, and do not treat software-path latency as physical-interface latency.
- [ ] Save a Live 11 copy and run **Collect All and Save**.
- [ ] Fill in the track map: track name, type, devices, routing, automation.
- [ ] Export MIDI clips (SMF0, one per clip) and render audio stems for fixed parts.
- [ ] Import `.als` into Bitwig only after testing a copy, or rebuild devices in REAPER/Ardour.
- [ ] Rebuild automation in the target DAW and verify it against the original.
- [ ] Build, gate and install Track B3 CLAP plugins before importing them into the live project.
- [ ] A/B stems and new mixes; keep the Live Set until the migration is verified.

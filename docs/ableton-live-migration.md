# Migrate an Ableton Live 11 project to Omarchy Studio

Ableton Live 11 has no Linux build, so Omarchy Studio cannot open a Live Set directly. Treat migration as a one-way move: carry over what Live can export, rebuild what it cannot, and finish in a native Linux DAW with the Omarchy Studio plugin bundle or a Track B3 prompt-to-CLAP plugin.

This guide covers the Track B3 workflow: replacing Live devices or racks with native CLAP effects built, safety-gated, and installed by `omarchy-studio`.

## What transfers, and what does not

- **Bitwig Studio** can import Ableton Live `.als` sets. Bitwig's importer documents Live 8.1-or-later sets from Bitwig 4.0 onward; Live 11 support is version-dependent, so test a copy first. Arrangement clips, tempo, time signatures, cue markers and automation import approximately. Native synths and racks are approximate, common effects are recreated with key parameters only, and track input routings are not imported. See [Bitwig's Live import notes](https://www.bitwig.com/support/technical_support/importing-ableton-live-sets-als-40/).
- **`.dawproject`** is read and written by Bitwig Studio and Studio One Pro 7. Ableton Live 11 does not read or write it, so `.dawproject` is not a direct Live export. See [DAWproject support](https://github.com/bitwig/dawproject).
- **MIDI export** from Live 11 is one clip at a time, in SMF0 format at 96 ppq. Select a MIDI clip and use **File → Export MIDI Clip** (or the clip context menu). To export a whole MIDI track, consolidate its clips first. MIDI export carries notes, velocities and timing; treat it as note data, not as an automation export. See [Ableton's MIDI export notes](https://help.ableton.com/hc/en-us/articles/209068169).
- **Freeze and flatten** render devices and arrangement automation into audio. Freeze captures arrangement automation; Session-view frozen clips snapshot parameter values at 1.1.1 and hold them. Flatten removes the original devices and clips, so save a copy first. See [Ableton's CPU and freeze notes](https://help.ableton.com/hc/en-us/articles/12911009486108-Optimizing-CPU-Intensive-Devices).
- **CLAP** is not hosted by Live 11. Track B3 CLAP plugins are built and installed on Omarchy Studio and loaded into a native Linux DAW such as REAPER, Ardour or Bitwig.

### Pick a transfer route

- **Bitwig Studio on `x86_64`:** best route when you want the arrangement and approximate automation editable. Import the `.als`, repair devices and routing, then save a native Bitwig project. If the final target reads `.dawproject`, save or export it from Bitwig after cleanup.
- **REAPER or Ardour, including Apple Silicon:** use rendered stems plus exported MIDI. REAPER and Ardour are installed by `omarchy-studio-base` on `x86_64` and `aarch64`. Rebuild device chains with native CLAP/LV2/VST3 plugins and redraw any automation that must remain editable.
- **Bitwig Studio and Studio One Pro 7** are curated picks, not installed by `omarchy-studio-base`; install one yourself if you want that path.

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
| Clip launcher and scenes | Clip launcher where the target supports it (Bitwig); otherwise arrangement tracks | Rebuild scenes/clip slots after import, or keep the launcher material as exported audio and MIDI and place it in the arrangement. |
| MIDI/Audio From routing and sidechains | Manual target-DAW routing | Reconnect inputs, sidechain sources and sends by hand. Bitwig's Live importer does not import track input routings. |
| Automation envelopes | Target DAW automation lane or CLAP parameter | Bitwig import preserves arrangement automation approximately; for other targets rebuild it. For a Track B3 CLAP replacement, map each Live device parameter to the CLAP parameter name and redraw the envelope against that parameter. |

## Automation export steps

Live 11 has no native automation-only export format. Do not try to preserve automation through MIDI export; use one of these routes instead.

1. **Work on a copy.** In Live 11, save a copy of the Set and run **Collect All and Save**. Record track names, device names, parameter ranges, automation breakpoint times and values, and any macro mappings in a handoff sheet.
2. **Choose editable or fixed audio.** For editable arrangement automation, use the Bitwig `.als` import route. For a fixed print, use freeze/flatten or render audio; automation is baked into the rendered audio and is no longer editable.
3. **Bitwig route (x86_64):** open the `.als` in Bitwig Studio and inspect clips, tempo, time signatures and automation. Recreate native synths, racks and effects whose parameters did not survive the approximate import. If another DAW needs `.dawproject`, save/export it from Bitwig after cleanup and confirm the receiving DAW supports the file.
4. **Stems route (REAPER or Ardour):** render each track to audio with the automation you want fixed, including dry stems where you need to rebuild effects later. Freeze captures arrangement automation; Session-view frozen clips hold the parameter value from the snapshot rather than an evolving envelope. Keep the original Live Set for future edits.
5. **Rebuild editable automation in the target:** set the same tempo, time signature and sample rate, create automation lanes for the target device or CLAP parameters, and copy the breakpoint times/values from the handoff sheet. For Track B3 plugins, confirm the parameter names and ranges before drawing automation.
6. **Verify before deleting Live.** A/B the rendered stems and the new project, check polarity, gain, timing and plugin latency, and confirm that every automation that matters is either editable in the target or intentionally fixed in a stem.

For a quick recovery reference, `.als` files are gzip-compressed XML and can be inspected with `gzip -dc`/`zcat`; that is an unsupported last-resort inspection method, not an interchange format. Do not depend on the internal XML schema across Live versions.

## Track B3 prompt-to-CLAP pipeline

Track B3 builds a native `.clap` for the host architecture, runs the automated safety gate, and only installs a build whose render directory carries a matching `gate.ok`. The gate covers the B3.2 checks: finite output, no denormal/NaN/Inf, DC offset, parameter sweep/zipper behavior, and the 64-frame/48 kHz CPU budget. When `omarchy-studio-clap-validate` is present, `synth gate` also runs structural validation on the measured build.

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

- [ ] Save a Live 11 copy and run **Collect All and Save**.
- [ ] Fill in the track map: track name, type, devices, routing, automation.
- [ ] Export MIDI clips (SMF0, one per clip) and render audio stems for fixed parts.
- [ ] Import `.als` into Bitwig only after testing a copy, or rebuild devices in REAPER/Ardour.
- [ ] Rebuild automation in the target DAW and verify it against the original.
- [ ] Build, gate and install Track B3 CLAP plugins before importing them into the live project.
- [ ] A/B stems and new mixes; keep the Live Set until the migration is verified.

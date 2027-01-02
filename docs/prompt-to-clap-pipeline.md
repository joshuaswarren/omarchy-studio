# Prompt-to-CLAP Pipeline Runbook

This is the end-to-end Track B3 recipe: start with a text prompt, generate Faust, run the real `faust2clap` build, pass the pre-install safety gate, install the same measured `.clap`, and verify host loading with audible output and zero xruns.

It is a **runbook, not a host-compatibility claim**. The committed evidence matrix remains [`docs/pro-audio/clap-host-compatibility.md`](pro-audio/clap-host-compatibility.md):

| Host | Native CLAP status today | What this runbook can verify |
| :--- | :--- | :--- |
| REAPER 7 | **PASS** — live hot-load and offline tone processing have committed receipts | native CLAP load, processing, audible output, xruns |
| Bitwig Studio 6 | **PASS** in the running application ([live tone receipt](../receipts/2026-12-31-clap-host-load.md)); the headless `BitwigPluginHost` CLI is **blocked** upstream before `process()` | interactive/native CLAP load, processing, audible output, xruns; do not use the broken CLI as proof |
| Ardour 9 | **no native CLAP plugin type** | the optional `clap-wrapper` route below can place the same `.clap` in an Ardour session through a native Linux VST3 shim; this does **not** make Ardour a native CLAP host |

Existing evidence: [toolchain receipt](../receipts/2026-12-29-prompt-to-clap-pipeline.md), [REAPER live-insertion receipt](../receipts/2026-12-29-prompt-clap-reaper.md), and [host-matrix receipt](../receipts/2026-12-30-clap-host-matrix.md). If you run the Bitwig or Ardour sections, write a new dated receipt; do not edit the matrix to PASS from this runbook alone.

## 1. Prerequisites

Use an Omarchy/Arch machine with PipeWire running as the desktop user. Install the toolchain and DAW packages:

```sh
sudo pacman -S --needed git base-devel cmake rust python faust clap \
  pipewire-jack jack-example-tools qpwgraph reaper ardour xorg-server-xvfb gtk3
cmake --version | head -1   # the optional Ardour shim needs CMake 3.27 or newer
```

Bitwig Studio is not in the Arch repositories; install Bitwig 6 separately if you are running that section.

From a checkout of this repository:

```sh
git clone https://github.com/joshuaswarren/omarchy-studio.git
cd omarchy-studio

# faust2clap needs the CLAP SDK and clap-helpers in the split layout it
# documents. Arch supplies the SDK; pin the same helpers commit CI uses.
sdk=$PWD/build/g20-sdk
mkdir -p "$sdk/clap-sdk/include"
ln -sfn /usr/include/clap "$sdk/clap-sdk/include/clap"
if [ ! -d "$sdk/clap-helpers/.git" ]; then
  git init -q "$sdk/clap-helpers"
  git -C "$sdk/clap-helpers" fetch -q --depth 1 \
    https://github.com/free-audio/clap-helpers \
    a380c978f429103e08afc1d17e9efbf3e3c96ee2
  git -C "$sdk/clap-helpers" checkout -q FETCH_HEAD
fi
export CLAP_SDK_DIR=$sdk
export CLAP_INCLUDE=/usr/include
test -f /usr/include/clap/clap.h
test -d "$sdk/clap-helpers/include/clap/helpers"
```

Build the local copies of the pipeline tools. Keeping them under `build/` avoids depending on an installed package version:

```sh
mkdir -p build/g20/bin
pkg=packaging/omarchy-studio-base
cc -O2 -Wall -Wextra -Werror -I"$CLAP_INCLUDE" \
  -o build/g20/bin/omarchy-studio-clap-render "$pkg/clap-render.c" -ldl -lm -lpthread
cc -O2 -Wall -Wextra -Werror -I"$CLAP_INCLUDE" \
  -o build/g20/bin/omarchy-studio-clap-validate "$pkg/clap-validate.c" -ldl -lm
cc -O2 -o build/g20/bin/xrunc benchmarks/rtl/xrunc.c -ljack -lm
install -m755 "$pkg/omarchy-studio" build/g20/bin/omarchy-studio
cargo build -q --release --manifest-path ear/Cargo.toml
export PATH="$PWD/build/g20/bin:$PATH"
export DSPGATE="$PWD/ear/target/release/omarchy-studio-ear"
xrunc=$PWD/build/g20/bin/xrunc
```

## 2. Prompt to gated `.clap`

Use a file name without spaces; it becomes the CLAP file name and the host-visible plugin name. This example matches the committed REAPER live-insertion receipt:

```sh
lab=$PWD/build/g20-lab
mkdir -p "$lab"
omarchy-studio synth prompt \
  'lowpass at 2.5 khz with resonance 0.8' \
  "$lab/g20low.dsp"
```

Inspect the generated Faust source if you want to see exactly what the prompt grammar emitted:

```sh
sed -n '1,120p' "$lab/g20low.dsp"
```

The grammar has five effect blocks — `lowpass`, `highpass`, `peak`, `drive` and `reverb` — plus a global `mix N%`, and a note-driven voice block (`saw`/`square`/`triangle` `voice`, with `attack`/`release` times in ms) that turns the prompt into a polyphonic CLAP instrument. The prompt fixtures used by the host and recall tests are `tests/fixtures/prompts/drive-effect.txt` (`warm tape drive 65%`), `tests/fixtures/prompts/reverb-effect.txt` (`cathedral reverb, mix 35%`; the reverb is a fixed decay/damping preset whose only exposed knob is `mix`), and `tests/fixtures/prompts/analog-voice.txt` (`analog saw voice, attack 5ms, release 400ms` — a note-driven instrument the track-b3 `prompt-effect` lane probes for pitch, release decay and silence without notes).

Run the pipeline:

```sh
omarchy-studio synth run "$lab/g20low.dsp" "$lab/render"
```

`synth run` performs four stages in order: compile, render, safety-gate, install. Its compile stage removes stale products and invokes the real Track B3 argv:

```sh
faust2clap --no-install "$lab/g20low.dsp"
```

`--no-install` is mandatory: upstream `faust2clap` otherwise copies the untested plugin into `~/.clap` before the safety harness has measured it. The pipeline then relocates `g20low-clap/build/g20low.clap` beside the `.dsp`, renders the required stimuli at 48 kHz in 64-frame blocks, runs `omarchy-studio-ear dspgate` plus the structural validator, and installs only the hash-matching binary into `~/.clap`.

Verify the gate and binary binding before opening any DAW:

```sh
grep -q '"pass":true' "$lab/render/gate.ok"
test "$(sed -n 's/^build_sha256=//p' "$lab/render/gate.ok")" = \
  "$(sha256sum "$lab/g20low.clap" | awk '{print $1}')"
test "$(sha256sum "$lab/g20low.clap" | awk '{print $1}')" = \
  "$(sha256sum "$HOME/.clap/g20low.clap" | awk '{print $1}')"
sha256sum "$lab/g20low.clap" "$HOME/.clap/g20low.clap"
cat "$lab/render/gate.ok"
```

A Faust build is expected to print a structural warning waiving only `plugin-requires-bypass`; the upstream Faust CLAP architecture exposes no host bypass parameter. That waiver must be visible as `clap_validate_waived=plugin-requires-bypass`. NaN/Inf/denormal, DC, click, stress, and CPU failures are not waived. Do not continue if `gate.ok` is absent or the hashes differ.

For a machine-independent check, the same chain is automated in:

```sh
bash tests/test_synth_pipeline.sh
```

That test skips when the real toolchain is absent; a `SKIPPED` result is not evidence.

## 3. Common live verification setup

The host test uses the `xrunc` JACK client as both workload and xrun counter. It emits a quiet 440 Hz stereo sine (about −46 dBFS). You will disconnect it from direct system playback, connect it to the DAW inputs, input-monitor it through the inserted plugin, and listen to the DAW master output. Hearing the tone proves the host output path is audible; moving `lowpass_cutoff` down toward 200 Hz and back proves the plugin is in that path.

Work at low monitor volume. Do not use speakers or headphones at high volume while rearranging audio connections.

Force the graph clock before launching the DAW. These settings are global, so record the current state first and use an idle session:

```sh
pw-metadata -n settings > "$lab/pipewire-settings-before.txt"
pw-metadata -n settings 0 clock.force-rate 48000
pw-metadata -n settings 0 clock.force-quantum 64
```

Launch or relaunch the DAW only after forcing the clock. Bitwig in particular resolves its automatic JACK block size at startup.

After all host tests, restore the values you saved. On a stock session that had no forced clock, that is:

```sh
pw-metadata -n settings 0 clock.force-quantum 0
pw-metadata -n settings 0 clock.force-rate 0
```

### 3.1 The xrun/audible probe

First inspect actual port names. The first input/output names used below (`REAPER:in1`, `Bitwig Studio:in1`, and the Ardour track input) appear in committed receipts, but a stereo second input depends on the device/session configuration. If your host uses different names, substitute them exactly as printed by `jack_lsp`:

```sh
pw-jack jack_lsp | grep -E '^(REAPER|Bitwig Studio|ardour|xrunc):' | sort
```

Paste this helper once in the shell where `$lab` and `$xrunc` are set. It runs for 60 seconds; keep the tone playing and do not touch other audio clients during the run. Before trusting it, use `qpwgraph` or `pw-jack jack_lsp -c` to confirm the DAW master outputs are connected to the playback ports you are listening to:

```sh
probe_host() {
  local host=$1 in1=$2 in2=$3 pid failed=0
  "$xrunc" 60 >"$lab/$host-xrunc.log" 2>&1 &
  pid=$!
  sleep 1
  pw-jack jack_disconnect xrunc:out_l system:playback_1 2>/dev/null || true
  pw-jack jack_disconnect xrunc:out_r system:playback_2 2>/dev/null || true
  pw-jack jack_connect xrunc:out_l "$in1" || failed=1
  pw-jack jack_connect xrunc:out_r "$in2" || failed=1
  if [ "$failed" -ne 0 ]; then
    kill "$pid" 2>/dev/null || true
    wait "$pid" 2>/dev/null || true
    echo "$host: FAIL — could not connect xrunc to $in1 / $in2; check jack_lsp"
    return 1
  fi
  echo "$host: listening for the 440 Hz tone through $host for 60 seconds"
  wait "$pid"
  cat "$lab/$host-xrunc.log"
  if grep -q '^bufsize=64 rate=48000$' "$lab/$host-xrunc.log" && \
     grep -q '^xruns=0 in 60 s$' "$lab/$host-xrunc.log"; then
    echo "$host: PASS — 64/48000, xruns=0 in 60 s"
  else
    echo "$host: FAIL — inspect $lab/$host-xrunc.log"
    return 1
  fi
}
```

The pass requires all four observations:

1. `bufsize=64 rate=48000` in the log.
2. `xruns=0 in 60 s` in the log.
3. A continuous 440 Hz tone is audible from the DAW master output without dropouts.
4. Lowering `lowpass_cutoff` audibly darkens or attenuates the tone and raising it restores it. The Faust plugin has no bypass parameter; remove/reinsert it only if you need a dry comparison.

The probe deliberately does not claim physical round-trip latency or a ten-minute soak. Those are separate `GATES.md` A2/A5 measurements.

## 4. REAPER 7 — native CLAP

1. Start REAPER after the PipeWire clock is forced. Use **Options → Preferences → Audio → Device** and select the **JACK** audio system if it is not already selected.
2. Open **Options → Preferences → Plug-ins → CLAP**. Ensure `$HOME/.clap` is in the CLAP search path and rescan. The scan cache alone is not proof; continue with the insert check.
3. Create one stereo audio track. Name it `AAAMeasure` for clarity. Set its input to stereo inputs 1/2, record-arm it, and enable input monitoring.
4. Insert `CLAP: g20low` on the track. Confirm the FX is enabled, the parameter list or generic UI shows `lowpass_cutoff`, `lowpass_q`, and `mix`, and `mix` is `1`.
5. Run the probe:

   ```sh
   probe_host reaper 'REAPER:in1' 'REAPER:in2'
   ```

6. While it runs, move `lowpass_cutoff` from 2500 toward 200 and back. The 440 Hz tone should remain continuous but audibly change. Silence, a dry/unchanging tone, or any nonzero xrun count is a failure.
7. For an automated offline processing check, run:

   ```sh
   CLAP="$lab/g20low.clap" bash tests/test_clap_host_matrix.sh
   ```

   Inspect `build/clap-host-results.json`; the REAPER row must be `pass` with a finite negative `rms_delta_db`. This offline render complements, but does not replace, the audible zero-xrun probe.
8. For the automated saved-project recall proof, run:

   ```sh
   bash tests/test_reaper_saved_recall.sh
   ```

   The harness builds the `drive-effect` and `reverb-effect` prompt fixtures (`tests/fixtures/prompts/*.txt`) with `omarchy-studio synth prompt` + the real `faust2clap`, sets every plugin parameter to a non-default value (REAPER's own `Bypass`/`Wet`/`Delta` wrapper controls are compared too but stay at their defaults), renders `pre-save.wav` inside the first REAPER process, saves the project, reopens it in a **new** REAPER process, compares every parameter within `PARAM_TOL` (default `1e-5`), renders `post-save.wav` and requires sample agreement within `AUDIO_TOL` (default `1e-6`). It then deletes the serialized CLAP `<STATE>` block from a copy of the project and requires that same recall check to fail on a parameter mismatch. Without a REAPER binary (or `xvfb-run`) the harness prints `SKIP`, never `PASS`.

## 5. Bitwig Studio 6 — interactive native CLAP

Bitwig is a native CLAP host, but its `BitwigPluginHost test-local` CLI passes an empty plugin id and crashes before `process()` on the probed versions. Do not use that CLI as a verification path. Use the interactive host:

1. Start Bitwig after the PipeWire clock is forced.
2. In audio settings choose the **JACK** driver and the PipeWire-backed device. Leave block size on automatic; the forced PipeWire quantum sets it to 64. If the engine stays silent (seen with Bitwig 6.0.11 on PipeWire 1.6.12), choose the **PipeWire** driver. That driver overwrites `clock.force-quantum` with its own block size, and "auto" means the default quantum, so run `pw-metadata -n settings 0 clock.quantum 64` before starting Bitwig. The ports are then named `Bitwig Studio's audio engine:in1`.
3. Open Bitwig's plug-in location/settings page, confirm `~/.clap` is scanned, and rescan plug-ins. Menu wording varies slightly by Bitwig version.
4. Create an audio track. Select the stereo JACK input pair, record-arm or input-monitor it (confirm with the input meters), and insert `g20low` from the plug-in browser. Prefer the CLAP entry if multiple formats are shown.
5. Confirm the device editor or generic controls expose `lowpass_cutoff`, `lowpass_q`, and `mix`; keep the device active and `mix` at `1`.
6. Run the probe:

   ```sh
   probe_host bitwig 'Bitwig Studio:in1' 'Bitwig Studio:in2'
   ```

   If `jack_lsp` shows only one input or different names, use the exact names printed there and a mono/stereo input selection that matches them.
7. Move `lowpass_cutoff` while listening. The tone must remain continuous and audibly respond. Record the Bitwig version, the exact port names, the xrun log, and whether the audible sweep passed in a new receipt.

The scripted version of this section is [`tools/clap-host-load/run.sh bitwig`](../tools/clap-host-load/run.sh), which inserts the plugin through Bitwig's controller API; its result is in [`receipts/2026-12-31-clap-host-load.md`](../receipts/2026-12-31-clap-host-load.md). The older dry Bitwig PipeWire latency receipt did not have this plugin in the path. Do not cite it as CLAP evidence.

## 6. Ardour 9 — optional `clap-wrapper` shim, not native CLAP

Ardour 9 has no native CLAP plugin type. The route documented here puts the same `.clap` into an Ardour session through a native Linux VST3 shim built with [free-audio `clap-wrapper`](https://github.com/free-audio/clap-wrapper). Ardour hosts the VST3; the wrapper dynamically loads `g20low.clap` from the standard CLAP search path. This is useful for users, but it is not native Ardour CLAP support and must never be represented that way in the compatibility matrix.

The wrapper is one build per plugin name. `CLAP_WRAPPER_OUTPUT_NAME` and the `.clap` file stem must both be `g20low`. Pin the release; its CMake build downloads pinned CLAP/VST3 SDK versions. Review the Steinberg VST3 SDK license; this recipe builds locally and does not redistribute the wrapper:

```sh
wrapper=$PWD/build/g20-clap-wrapper
if [ ! -d "$wrapper/src/.git" ]; then
  mkdir -p "$wrapper"
  git clone -q --depth 1 --branch v0.18.0 \
    https://github.com/free-audio/clap-wrapper.git "$wrapper/src"
fi
cmake -S "$wrapper/src" -B "$wrapper/build" \
  -DCMAKE_BUILD_TYPE=Release \
  -DCLAP_WRAPPER_DOWNLOAD_DEPENDENCIES=ON \
  -DCLAP_WRAPPER_OUTPUT_NAME=g20low
cmake --build "$wrapper/build" --config Release -j"$(nproc)"
test -f "$wrapper/build/Release/g20low.vst3/Contents/$(uname -m)-linux/g20low.so"
mkdir -p "$HOME/.vst3"
cp -a "$wrapper/build/Release/g20low.vst3" "$HOME/.vst3/"
test -f "$HOME/.vst3/g20low.vst3/Contents/$(uname -m)-linux/g20low.so"
test -f "$HOME/.clap/g20low.clap"   # the wrapper still loads this at runtime
```

The pinned build flags and Linux artifact path are compile-checked in
[`receipts/2026-12-30-clap-wrapper-build.md`](../receipts/2026-12-30-clap-wrapper-build.md).
That receipt does not load a plugin and is not Ardour evidence. The run that does is
[`receipts/2026-12-31-clap-host-load.md`](../receipts/2026-12-31-clap-host-load.md), and it needed one fix:
Ardour 9.11's VST3 scanner crashes on the unpatched v0.18.0 shim, so apply
[`clap-wrapper-ardour-scan.patch`](../tools/clap-host-load/clap-wrapper-ardour-scan.patch) before building:

```sh
git -C "$wrapper/src" apply "$PWD/tools/clap-host-load/clap-wrapper-ardour-scan.patch"
```

**Do not bypass or deactivate the plugin in Ardour.** Ardour 9.11 deactivates a VST3 from its
real-time thread, and the Faust plugin aborts the whole program for that. Save first; use `mix` at `0` for a dry signal.

Then verify in Ardour:

1. Start Ardour after the PipeWire clock is forced and select the **JACK** backend.
2. Open **Preferences → Plugins** and rescan VST3 plugins. Confirm `g20low` appears as a VST3. If it does not, the usual causes are a missing `$HOME/.vst3/g20low.vst3`, a name mismatch, or the original `$HOME/.clap/g20low.clap` being absent.
3. Create a blank session with one stereo audio track named exactly `AAAMeasure`. Connect its input to inputs 1/2, record-arm it, and enable input monitoring.
4. Insert the VST3 `g20low` in the track processor box. Confirm its controls expose `lowpass_cutoff`, `lowpass_q`, and `mix`; keep it enabled and `mix` at `1`.
5. Optional but strong load evidence: find Ardour's PID with `pgrep -af ardour`, then inspect `/proc/<pid>/maps` for `$HOME/.clap/g20low.clap`. Seeing the `.clap` mapped proves the wrapper loaded the gated binary; seeing only `g20low.so` proves only the shim loaded.
6. Run the probe:

   ```sh
   probe_host ardour 'ardour:AAAMeasure/audio_in 1' 'ardour:AAAMeasure/audio_in 2'
   ```

   If those ports do not exist, inspect `pw-jack jack_lsp` for the track's exact input-port names and substitute them.
7. Move `lowpass_cutoff` while listening. The tone must remain continuous and audibly respond. Record the Ardour and clap-wrapper versions, whether the `.clap` appeared in `maps`, the xrun log, and the audible result in a new receipt.

Do not use the simpler Faust-to-LV2 build as a substitute for this section when the requirement is the `.clap` binary. An LV2 build tests the same DSP source, not the same artifact.

### 6.1 Saved-session parameter recall (headless, automated)

Everything above proves the shim loads and processes audio. Whether parameter
values **survive a save/reopen round trip** is a separate failure mode, and it
is automated headlessly — no GUI needed:

```sh
bash tests/test_clap_ardour_saved_recall.sh   # writes build/ardour-saved-recall.json
```

The harness builds the drive-effect fixture (section 3), wraps it in the same
patched shim (this section), then in one headless `luasession` inserts the
plugin on a tone track, sets every parameter to a non-default target
(`drive=0.38;mix=0.47`; targets are keyed by the generated DSP's own hslider
names and refused if a target equals the declared default), renders
`pre-save.wav`, and saves the session. A second, independent process reopens
the saved session and must read every value back within `PARAM_TOL=1e-5`, and
`analyze_recall.py` must confirm the reopened render carries the recalled
state: level and third-harmonic ratio agree with `pre-save.wav`, and differ
from a `defaults.wav` render taken after putting the parameters back to the
DSP defaults. The negative control halves one value inside the saved CLAP
state and must make the reopen check fail. A second standing control
(`NEGATIVE_ARCH=1`, on in CI) rebuilds the same CLAP with the patch reversed
and requires the reopen check to reject that build too — if a future arch pin
ever makes the patch a semantic no-op, the gate goes red instead of silently
documenting a finding that stopped being true. Both controls run as the
`ardour-saved-recall` CI job on every PR that touches the pipeline.

One finding from this work matters beyond Ardour: the vendored Faust CLAP
architecture re-initializes every parameter zone in `activate()` **after** the
host's restored state lands, so without
[`clap-arch-param-preserve.patch`](../tests/ardour-host-load/clap-arch-param-preserve.patch)
a saved session reopens with the declared defaults on Ardour (measured: saved
state held `65.0, 1.0` after the host set `38, 47`, and the reopen check fails
with `got 0.65 expected 0.38`). The same unpatched arch keeps passing the
REAPER save/reopen recall in CI, so hosts differ in whether they re-deliver
parameter values after activation; Ardour does not. Apply the patch when
building any CLAP whose parameters must survive host save/reload. Evidence and
reproduced failure: [`receipts/2027-01-01-ardour-saved-recall.md`](../receipts/2027-01-01-ardour-saved-recall.md).

## 7. What to commit after a successful run

A host verification receipt should contain:

- exact prompt, source tree commit, host versions, kernel, PipeWire version, architecture, and audio device;
- the `faust2clap --no-install` invocation or the `synth run` output that includes it;
- `render/gate.ok`, the `.clap` sha256, and proof the installed file has the same hash;
- the exact GUI routing/plugin steps and JACK port names;
- the unedited `$host-xrunc.log` showing `bufsize=64 rate=48000` and `xruns=0 in 60 s`;
- the audible-output observation and cutoff-sweep result;
- for Ardour, explicit wording that the route was the VST3 `clap-wrapper` shim, plus the `maps` evidence that the `.clap` itself was loaded;
- every failure or skipped step. A dry tone, silence, missing plugin scan, absent `process()`, or inability to hear output is not a pass.

File it as `receipts/YYYY-MM-DD-prompt-clap-<host>.md` and only then update [`docs/pro-audio/clap-host-compatibility.md`](pro-audio/clap-host-compatibility.md). REAPER and Bitwig are already green; Ardour still needs upstream native CLAP support before it can ever be a native-host PASS.

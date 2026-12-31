# G20 — published prompt-generated CLAP binary with REAPER host-load proof

**PASS.** A text prompt was compiled to a native x86_64 CLAP binary, passed the pre-install dspgate, was installed only after the gate, and was then live-inserted by REAPER 7.86 while the transport kept running. REAPER processed a sine burst through the enabled plugin with **9/9 returns, 0 missed bursts, 0 xruns, 0 PipeWire node errors, no dialogs, and no REAPER/PipeWire stderr output**. The exact binary and raw logs are committed in [`2026-12-30-g20-clap-binary/`](2026-12-30-g20-clap-binary/).

This is new evidence, not a reinterpretation of the earlier receipts: the binary is committed here, and the host-load logs are separate files rather than excerpts embedded in a markdown receipt.

## Published artifact

- Binary: [`g20sine.clap`](2026-12-30-g20-clap-binary/g20sine.clap), 2,334,104 bytes, x86_64 ELF CLAP module
- Faust source emitted by the prompt: [`g20sine.dsp`](2026-12-30-g20-clap-binary/g20sine.dsp)
- Prompt: `lowpass at 2.5 khz with resonance 0.8`
- CLAP id/name: `org.faust.g20sine` / `g20sine (omarchy-studio synth prompt)`
- SHA-256: `16fbf227fb1349bb1378e8b9a03177c0877ecb1967660926cb2bdda1e9112c20`
- Artifact manifest: [`manifest.txt`](2026-12-30-g20-clap-binary/manifest.txt)
- Environment and versions: [`environment.txt`](2026-12-30-g20-clap-binary/environment.txt)

The binary is executable because CLAP modules are shared objects. No dependency outside the normal Linux C/C++ runtime is required by the artifact beyond what a CLAP host already supplies; it was produced by the pinned Faust/CLAP toolchain recorded in `environment.txt`.

## Compile and pre-install safety gate

Pipeline output: [`pipeline.txt`](2026-12-30-g20-clap-binary/pipeline.txt). Gate verdict: [`gate.ok`](2026-12-30-g20-clap-binary/gate.ok). The important measurements were:

- NaN/Inf/subnormal outputs: **0** in impulse, silence, noise, stress6db, sweep, tone, and choke renders
- DC offset: **−93.62 dBFS**
- parameter-sweep maximum step: **0.07**
- tone second-harmonic measurement: **−35.22 dBFS**
- stress peak: **1.46**, below the configured 4.0 peak limit
- DSP CPU: **0.19% mean** at 64 frames / 48 kHz; worst single block 17.08% (the gate bounds mean CPU, as documented in the harness)
- dspgate verdict: **`"pass":true`, `"failures":[]`**
- `build_sha256` in `gate.ok`: the same `16fbf227…e9112c20` as both the artifact and the file installed into the host scan directory

The structural validator still reports Faust's known missing host-bypass parameter. Only `plugin-requires-bypass` was waived, for the Faust toolchain alone, and that waiver is explicit as `clap_validate_waived=plugin-requires-bypass`. No NaN/Inf/denormal, DC, click, stress, or CPU check was waived. REAPER's host bypass was used in the live test.

`gate.ok` is the harness's own verdict file: line 1 is the dspgate JSON object, and the remaining lines are raw `key=value` or single-line JSON records (`build_sha256=…`, `clap_validate={…}`, `clap_validate_waived=…`). It is committed byte-for-byte as produced, so it is not one parseable JSON document.

## REAPER live host-load verification

Exact scratch driver: [`verify-host-scratch.sh`](2026-12-30-g20-clap-binary/verify-host-scratch.sh), with the insertion assertions in [`insert-sine.lua`](2026-12-30-g20-clap-binary/insert-sine.lua) (a fragment spliced into the RTL driver's once-per-second hook, as the file's header records). PipeWire ran its stock 1.4.2 config plus [`pipewire-headless.conf`](2026-12-30-g20-clap-binary/pipewire-headless.conf), which turns off the D-Bus, RTKit, portal and jackdbus modules that have no service to talk to in this container. REAPER scanned only the isolated `$HOME/.clap` directory recorded in [`reaper-scan-config.txt`](2026-12-30-g20-clap-binary/reaper-scan-config.txt). Its scan cache entry is in [`reaper-clap-scan-cache.ini`](2026-12-30-g20-clap-binary/reaper-clap-scan-cache.ini). [`installed-hashes.txt`](2026-12-30-g20-clap-binary/installed-hashes.txt) shows the installed file and committed artifact have the same SHA-256, which is also the hash bound into `gate.ok`.

The CLAP was not merely scanned: REAPER created the FX while audio was running. The raw ReaScript log contains:

```text
INSERT id=1 name=CLAP: g20sine (omarchy-studio synth prompt) ident=org.faust.g20sine enabled=true
param 0 lowpass_cutoff 2500
param 1 lowpass_q 0.8
param 2 mix 1
```

[`reaper-maps.txt`](2026-12-30-g20-clap-binary/reaper-maps.txt) and [`reaper441k-maps.txt`](2026-12-30-g20-clap-binary/reaper441k-maps.txt) show REAPER's process mapping the installed `.clap` file itself.

### 44.1 kHz host-rate run

The probe emitted a stereo 441 Hz sine burst (100 samples, amplitude 0.5) once per second at a **44,100 Hz** host rate and 8,192-frame quantum. Raw files:

- [`reaper-rtl.txt`](2026-12-30-g20-clap-binary/reaper-rtl.txt)
- [`reaper-xruns.txt`](2026-12-30-g20-clap-binary/reaper-xruns.txt)
- [`reaper-pw-top-summary.txt`](2026-12-30-g20-clap-binary/reaper-pw-top-summary.txt) and [`reaper-pw-top.txt`](2026-12-30-g20-clap-binary/reaper-pw-top.txt)
- empty [`reaper-daw-stderr.txt`](2026-12-30-g20-clap-binary/reaper-daw-stderr.txt) and [`pipewire-stderr.txt`](2026-12-30-g20-clap-binary/pipewire-stderr.txt)

Result line (`reaper-dialogs.txt` is the headless-dialog log and is empty, as in the 441 kHz run below):

```text
RESULT bsize=8192 srate=44100 last=8201 min=8201 max=8205 hits=9 miss=0 sent=9 inpeak=0.503
```

The dry return onset was 8,201 samples. With the CLAP enabled it moved to 8,205 samples for three consecutive bursts; after REAPER host bypass it returned to 8,201. This +4-frame change is the lowpass filter's effect on the sine-burst onset, while the transport and loop continued without a missed burst. The independent JACK xrun client reported:

```text
bufsize=8192 rate=44100
xruns=0 in 12 s
```

`pw-top` showed `max_ERR=0` for `xrunc`, `Loop`, and `REAPER`.

### Literal 441 kHz host-rate run

Because the goal text says “441kHz” without a decimal point, the same verification was also run with the PipeWire/REAPER device rate forced to **441,000 Hz**. The probe emitted a stereo 441 Hz sine burst (300 samples, amplitude 0.5) once per second at that host rate. Raw files use the `reaper441k-*` / `pipewire441k-*` prefixes in the artifact directory.

Result line (`reaper441k-dialogs.txt` is empty as well):

```text
RESULT bsize=8192 srate=441000 last=8276 min=8276 max=8291 hits=9 miss=0 sent=9 inpeak=0.501
```

One meter-only oddity, recorded rather than hidden: at 441 kHz the REAPER track/master peak columns read ≈0.001 both dry and wet, while the probe's own `inpeak` held 0.501 and the onset shifted in the same dry/wet/bypass pattern as at 44.1 kHz (+15 frames here, +4 there). `Track_GetPeakInfo` appears unreliable as a meter at this device rate in this headless build; nothing in the host-load claim depends on it — the processing evidence is the insertion, the onset shift with and without the plugin, the bypass toggle, `hits=9 miss=0 sent=9`, and the zero-xrun/error record.

Again the enabled CLAP changed the measured onset (8,276 dry → 8,291 wet for three consecutive bursts → 8,276 after host bypass), all nine bursts returned, no burst was missed, and the independent xrun client reported:

```text
bufsize=8192 rate=441000
xruns=0 in 12 s
```

`reaper441k-pw-top-summary.txt` shows zero PipeWire errors for REAPER and the loop. REAPER and PipeWire stderr were empty and the headless-dialog log was empty.

## Scope and limitations

- The whole chain was rebuilt and both host runs repeated under `/tmp/g20` before merge, because the first build had local workspace paths compiled into the plugin. The files here are all from that second pass. Both builds render to the same `render_hash` (`c773d964…4ef7b`), so the DSP output did not change.
- Setup attempts before the two recorded runs failed the harness and are not counted: REAPER's first-start portable-install dialog, missing GL/X11 libraries and D-Bus errors on stderr, and an insertion fragment that was missing and then had `#` comments Lua rejects. The committed `insert-sine.lua` and `verify-host-scratch.sh` carry the fix for the last one and are the exact files used for the recorded runs.
- The dialog logs are committed as empty files; the headless libSwell only creates that log when a dialog appears, and none did.
- This is a software-loop host-load/process verification, not a physical-interface or low-latency gate. The shared non-RT container used an intentionally wide 8,192-frame quantum. It does not change the open A2/A5 hardware gates.
- “441kHz sine burst” is ambiguous. The evidence covers both plausible host-rate readings: the standard 44.1 kHz rate and a literal 441 kHz device rate. It does not claim a 441 kHz sine-wave frequency; that frequency is not representable as a useful sinusoid at either host rate.
- REAPER was terminated by the harness after `DONE` because the Lua driver intentionally leaves the project dirty to avoid quit prompts. That planned termination is not a host crash; the evidence for no crash is completion of `DONE`, empty stderr, empty dialogs, continuing bursts after insertion, and zero xruns/errors.
- The binary is for x86_64 Linux only. It is not an aarch64 build.

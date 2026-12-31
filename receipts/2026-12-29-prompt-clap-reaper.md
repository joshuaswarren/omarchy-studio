# G20 — live insertion of a prompt-generated CLAP in REAPER 7.86

**Manual pass, [B3.1 and B3.2](../GATES.md).** Prompt: `lowpass at 2.5 khz with resonance 0.8`.
REAPER scanned the gated native `g20low.clap` at startup. With playback running,
ReaScript inserted `org.faust.g20low` after the burst probe, then bypassed it
without stopping transport. This tests live instantiation, not replacing the
binary of an existing instance. The [earlier bench test](2026-12-29-prompt-to-clap-pipeline.md)
alone did not test a DAW.

| Same track, one transport run | Measured return (frames) | RTL at 48 kHz |
| --- | --- | ---: |
| Probe alone | 8192 / 8192 / 8192 | 170.667 ms |
| CLAP enabled, cutoff 2500 Hz, Q 0.8, mix 1 | 8196 / 8196 / 8196 | **170.750 ms** |
| REAPER host bypass | 8192 / 8192 / 8192 | 170.667 ms |

Nine of nine bursts returned. No errors in the DAW run: empty REAPER and
PipeWire logs, no dialog, zero `xrunc` callbacks in 12 s and zero `pw-top` ERR
on all three running nodes. REAPER reported **zero** device latency; the table
uses the actual return, not that report or the calculated period (8192/48000 s).

**Software loop only.** An armed stereo track monitors inputs 1/2. The JSFX
measures the return, overwrites it with a 16-sample 0.5 burst once a second,
then sends through the track FX and master → REAPER out1/2 → PipeWire null
sink `Loop` playback → monitor → REAPER in1/2. It timestamps the first sample
above 0.25 on its own sample clock. The **+4 frames (0.083 ms)** are the
filter's threshold crossing, not four frames of plugin buffering. Convolving
the gated impulse response with that burst predicts offset 4 and peak 0.541541;
the measured peak rose from 0.500 to 0.542. `inpeak` holds the maximum so it
stays high after bypass; `last` returns to the dry value.

This was a functional check, **not low-latency qualification**. On this shared
non-RT host, preliminary 2048- and 4096-frame runs returned all nine bursts
but failed the error check (REAPER / `xrunc` node max ERR 0 / 4 and 4 / 2,
respectively, despite the separate JACK callback count of zero). Other setup
trials missed readings. The passing run used 8192 and `I_PERFFLAGS=3` (no
media buffering or anticipative FX on this track); it does not isolate the
cause. No physical interface, listening test, 64-frame DAW pass or A2/A5 claim.

## Build and safety before insertion

Tree `75ec77d4d0d25d540938b9748bf5eaafae38d526`, Debian 12 x86_64 container,
AMD EPYC 7443P, Linux `7.0.14-36-pve`, no `/dev/snd`, `ulimit -r` 0.
GCC 12.2.0, CMake 3.25.1, Arch `faust` 2.95.5-1 in a private sysroot,
CLAP SDK 1.2.11 and clap-helpers `a380c978f429103e08afc1d17e9efbf3e3c96ee2`.
Use the [pipeline toolchain](2026-12-29-prompt-to-clap-pipeline.md) with
`faust` and `faust2clap` on PATH and `CLAP_SDK_DIR` containing `clap-sdk/`
and `clap-helpers/`. Here only `faust` used the Arch loader
(`$prefix/lib/ld-linux-x86-64.so.2 --library-path "$prefix/lib" "$prefix/bin/faust" "$@"`,
`prefix` = extracted Arch `usr`, glibc 2.44, libstdc++ and libgcc 16.2.1,
`FAUST_LIB=$prefix/share/faust`); REAPER and the plugin used Debian libraries.

```bash
set -eu
export R=$PWD T=$(mktemp -d) PKG=$PWD/packaging/omarchy-studio-base
export CLAP_INCLUDE=$CLAP_SDK_DIR/clap-sdk/include
mkdir -p "$T"/{bin,home,run}; chmod 700 "$T/run"
cc -O2 -Wall -Wextra -Werror -I"$CLAP_INCLUDE" -o "$T/bin/omarchy-studio-clap-render" "$PKG/clap-render.c" -ldl -lm -lpthread
cc -O2 -Wall -Wextra -Werror -I"$CLAP_INCLUDE" -o "$T/bin/omarchy-studio-clap-validate" "$PKG/clap-validate.c" -ldl -lm
(cd ear && cargo build --release -q)
export PATH="$T/bin:$PATH" DSPGATE=$R/ear/target/release/omarchy-studio-ear
bash tests/test_synth_pipeline.sh  # 18 passed, 0 failed
cd "$T"
export HOME=$T/home CLI=$PKG/omarchy-studio
bash "$CLI" synth prompt 'lowpass at 2.5 khz with resonance 0.8' g20low.dsp
bash "$CLI" synth run "$T/g20low.dsp" "$T/render"
cat render/gate.ok
sha256sum g20low.clap home/.clap/g20low.clap
python3 - <<'PY'
from pathlib import Path
from struct import unpack
b = Path('render/impulse.wav').read_bytes()
x = unpack('<128f', b[44:44+512])[::2]  # renderer: stereo float32, left channel
signal = [.5*sum(x[max(0,i-15):i+1]) for i in range(len(x))]
print(next(i for i,v in enumerate(signal) if abs(v)>.25), max(map(abs,signal)))
PY
```

`dspgate` passed at 64 frames / 48 kHz before install (mean 0.45%; worst
block 420.35% — the gate bounds the mean, not every deadline). The separate
structural validator flagged Faust's missing plugin bypass parameter. The
existing Faust-only waiver is recorded below, **not** a clean structural
verdict. The live test uses REAPER's bypass. No safety checks were disabled.

Scratch paths below are abbreviated to `$T`. Build excerpts, `gate.ok`, hashes and predicted return:

```text
omarchy-studio: wrote g20low.dsp (1 block(s)) — next: omarchy-studio synth run g20low.dsp <render-dir>
faust2clap: built $T/g20low-clap/build/g20low.clap
omarchy-studio-clap-render: org.faust.g20low ($T/g20low.clap) -> $T/render
omarchy-studio: render complete in $T/render
omarchy-studio: structural warning — plugin-requires-bypass waived for a faust2clap build (its CLAP architecture exposes no host bypass parameter)
omarchy-studio: installed $T/home/.clap/g20low.clap — rescan plugins in the DAW (or via omarchy-audio-mcp)
{"render_dir":"$T/render","nan_inf_subnormal":{"impulse":0,"silence":0,"noise":0,"stress6db":0,"sweep":0,"tone":0,"choke":0},"frames":{"impulse":48000,"silence":48000,"noise":48000,"stress6db":48000,"sweep":48000,"tone":48000,"choke":48000},"dc_dbfs":-93.62,"sweep_max_step":0.07,"sweep_d2_dbfs":-40.45,"tone_d2_dbfs":-35.22,"tone_off_harmonic_db":-73.41,"choke_env_step_dbfs":-26.30,"stress_peak":1.46,"peak_limit":4.00,"cpu_mean_pct":0.45,"cpu_max_pct":420.35,"sweep_band_1000_db":-9.02,"sweep_crest_db":3.11,"voice_click_db":null,"voice_steal_gap_db":null,"voice_metallic_db":null,"render_hash":"c773d964dad689777cd0030fd6e778f5e673f419161c9e30f63b7c1db864ef7b","pass":true,"failures":[]}
build_sha256=0061b20ad93ced62d2011b44af2819745a1f2b53ea971ff2cf4d32c04b6c6b6d
clap_validate={"plugin":"org.faust.g20low","name":"g20low","params":3,"visible_non_bypass_params":3,"bypass_params":0,"rules":{"plugin-requires-bypass":"fail","bypass-param-shape":"pass","fender-studio-pro-generic-editor-single-knob":"pass","luna-vst3-param-id-must-match-index":"skipped"},"failures":["plugin-requires-bypass: no host bypass parameter is exposed"],"pass":false}
clap_validate_waived=plugin-requires-bypass
0061b20ad93ced62d2011b44af2819745a1f2b53ea971ff2cf4d32c04b6c6b6d  g20low.clap
0061b20ad93ced62d2011b44af2819745a1f2b53ea971ff2cf4d32c04b6c6b6d  home/.clap/g20low.clap
4 0.5415412883739918
```

## Raw manual test output

`/proc/<REAPER pid>/maps` confirms REAPER mapped the installed file, not
just a cached plugin name. The two hashes match `gate.ok` above. Negative
control during setup: requesting `CLAP: missing-g20low` after three dry
returns logged `INSERT id=-1 name= ident= enabled=false`, failed the insert
assertion and produced no `DONE` (runner exit 1).

```text
0061b20ad93ced62d2011b44af2819745a1f2b53ea971ff2cf4d32c04b6c6b6d  ../g20low.clap
0061b20ad93ced62d2011b44af2819745a1f2b53ea971ff2cf4d32c04b6c6b6d  $T/home/.clap/g20low.clap
Found "settings" metadata 29
set property: id:0 key:clock.force-quantum value:8192 type:(null)
Loop:monitor_FL
Loop:monitor_FR
Loop:playback_FL
Loop:playback_FR
READY
Loop:monitor_FL
  |-> REAPER:in1
Loop:monitor_FR
  |-> REAPER:in2
Loop:playback_FL
  |<- REAPER:out1
Loop:playback_FR
  |<- REAPER:out2
REAPER:out1
  |-> Loop:playback_FL
REAPER:out2
  |-> Loop:playback_FR
REAPER:in1
  |<- Loop:monitor_FL
REAPER:in2
  |<- Loop:monitor_FR
reaper 7.86/linux-x86_64
device MODE true JACK
device IDENT_IN true JackIn
device IDENT_OUT true JackOut
device BSIZE true 8192
device SRATE true 48000
device BPS true 16
project_srate 48000 use 1
perfflags 3 track_channels 2
READY
t=2.3 last=8192 min=8192 max=8192 hits=1 miss=0 sent=1 inpeak=0.500 playstate=1 track_peak=0.357 master_peak=0.244
t=3.3 last=8192 min=8192 max=8192 hits=2 miss=0 sent=2 inpeak=0.500 playstate=1 track_peak=0.378 master_peak=0.234
t=4.3 last=8192 min=8192 max=8192 hits=3 miss=0 sent=3 inpeak=0.500 playstate=1 track_peak=0.381 master_peak=0.246
INSERT id=1 name=CLAP: g20low (omarchy-studio synth prompt) ident=org.faust.g20low enabled=true
param 0 lowpass_cutoff 2500
param 1 lowpass_q 0.8
param 2 mix 1
t=5.3 last=8196 min=8192 max=8196 hits=4 miss=0 sent=4 inpeak=0.542 playstate=1 track_peak=0.433 master_peak=0.276
t=6.3 last=8196 min=8192 max=8196 hits=5 miss=0 sent=5 inpeak=0.542 playstate=1 track_peak=0.363 master_peak=0.233
t=7.3 last=8196 min=8192 max=8196 hits=6 miss=0 sent=6 inpeak=0.542 playstate=1 track_peak=0.370 master_peak=0.225
BYPASS id=1
t=8.3 last=8192 min=8192 max=8196 hits=7 miss=0 sent=7 inpeak=0.542 playstate=1 track_peak=0.358 master_peak=0.230
t=9.3 last=8192 min=8192 max=8196 hits=8 miss=0 sent=8 inpeak=0.542 playstate=1 track_peak=0.360 master_peak=0.235
t=10.3 last=8192 min=8192 max=8196 hits=9 miss=0 sent=9 inpeak=0.542 playstate=1 track_peak=0.380 master_peak=0.246
RESULT bsize=8192 srate=48000 last=8192 min=8192 max=8196 hits=9 miss=0 sent=9 inpeak=0.542
reported input_samples=0 output_samples=0 output_seconds=0.0 n=2
DONE
bufsize=8192 rate=48000
xruns=0 in 12 s
75b49e467000-75b49e536000 r--p 00000000 00:a9 40368354                   $T/home/.clap/g20low.clap
0 pw.log
0 daw.log
0 total
xrunc 12 max_ERR=0
Loop 12 max_ERR=0
REAPER 12 max_ERR=0
PASS
```

## Replay the DAW test

Continue in the same scratch directory. Use the [headless host setup](2026-12-27-reaper-pipewire-virtual-loopback-rtl.md)
(REAPER 7.86 tarball verified by the script, WDL `7e63ee35` with the repo's
headless dialog patch, JACK mode). Use a disposable portable profile with
system scans declined, the explicit CLAP path below and first-run prompts
completed before measurement. The passing run had no dialogs. The JSFX copy
shifts burst phase by 250 ms to avoid the transport-start fade; neither the
return detector nor the DSP was changed. PipeWire and pipewire-jack
`1.4.2-1~bpo12+1` were unpacked privately, no WirePlumber, RTKit or desktop
bus. The edits below apply only to these scratch copies.

```bash
bash "$R/benchmarks/rtl/reaper/headless-setup.sh" "$T/host"
export REAPER_DIR=$T/host/reaper_linux_x86_64/REAPER
sed -i -e '/^clap_path_linux-x86_64=/d' -e "/^\\[reaper\\]$/a clap_path_linux-x86_64=$HOME/.clap" "$REAPER_DIR/reaper.ini"
sed -i 's/phase = pos % interval;/phase = (pos + 0.75 * interval) % interval;/' "$REAPER_DIR/Effects/omarchy_rtl_probe"
mkdir pw14
apt-get -qq -t bookworm-backports download pipewire-bin libpipewire-0.3-0 libpipewire-0.3-common libpipewire-0.3-modules libspa-0.2-modules pipewire-jack pipewire
for f in *.deb; do dpkg-deb -x "$f" pw14; done
for cfg in pipewire client jack; do
  sed -i '/^    { name = libpipewire-module-\(rt\|portal\|jackdbus-detect\|x11-bell\)$/,/^    }$/d' "pw14/usr/share/pipewire/$cfg.conf"
done
sed -i 's/#default.clock.max-quantum   = 2048/default.clock.max-quantum   = 8192/' pw14/usr/share/pipewire/pipewire.conf
```

Save as `$T/insert.lua` (inserted at the once-per-second log point in
[`rtl.lua`](../benchmarks/rtl/reaper/rtl.lua)).

```lua
    do
      local last, _, _, hits, miss, sent, peak = counters()
      assert(reaper.GetPlayState() == 1 and hits == sent and miss == 0)
      assert(hits == math.floor(now - t0) - 1)
      local wet = hits > 3 and hits <= 6
      assert(last == tonumber(bsize) + (wet and 4 or 0))
      assert(math.abs(peak - (hits > 3 and 0.541541 or 0.5)) < 0.001)
      if hits == 3 then
        assert(reaper.TrackFX_GetCount(tr) == 1)
        local id = reaper.TrackFX_AddByName(tr, 'CLAP: g20low', false, -1)
        local _, name = reaper.TrackFX_GetFXName(tr, id)
        local _, ident = reaper.TrackFX_GetNamedConfigParm(tr, id, 'fx_ident')
        w('INSERT id=%d name=%s ident=%s enabled=%s',id,name,ident,tostring(reaper.TrackFX_GetEnabled(tr,id)))
        assert(id == 1 and ident == 'org.faust.g20low' and reaper.TrackFX_GetEnabled(tr,id))
        for i=0,2 do
          local _,k = reaper.TrackFX_GetParamName(tr,id,i)
          local _,v = reaper.TrackFX_GetFormattedParamValue(tr,id,i)
          w('param %d %s %s',i,k,v)
        end
      elseif hits == 6 then
        reaper.TrackFX_SetEnabled(tr,1,false)
        assert(not reaper.TrackFX_GetEnabled(tr,1))
        w('BYPASS id=1')
      end
    end
```

Save as `$T/live.sh`. From `$T`, run `RTL_PERFFLAGS=3 bash live.sh wide 8192`.
This starts a private graph and a new project, wires the loop after `READY`,
and checks the return sequence, mapped binary, diagnostics and counters.

```bash
#!/bin/bash
set -eu
cd "$T"
export HOME=$T/home XDG_RUNTIME_DIR=$T/run PIPEWIRE_RUNTIME_DIR=$T/run
p=$T/pw14/usr
lib=$p/lib/x86_64-linux-gnu
export PATH=$p/bin:$PATH LD_LIBRARY_PATH=$lib/pipewire-0.3/jack:$lib
export SPA_PLUGIN_DIR=$lib/spa-0.2 PIPEWIRE_MODULE_DIR=$lib/pipewire-0.3 PIPEWIRE_CONFIG_DIR=$p/share/pipewire
export RTL_SECS=10.25 RTL_LOG=$T/$1/rtl.log SWELL_HEADLESS_DEBUG=$T/$1/dialogs
mkdir "$1"; cd "$1"
sed -e 's/now - t0 >= 0.5/now - t0 >= 1.5/' -e 's/local next_line = t0$/local next_line = t0 + 2.25/' -e '/next_line = next_line + 1/r ../insert.lua' "$R/benchmarks/rtl/reaper/rtl.lua" > run.lua
sha256sum ../g20low.clap "$HOME/.clap/g20low.clap"
test "$(sha256sum "$HOME/.clap/g20low.clap" | cut -d' ' -f1)" = "$(sed -n 's/^build_sha256=//p' ../render/gate.ok)"
pipewire >pw.log 2>&1 & pw=$!
trap 'if [ -n "${daw:-}" ]; then kill "$daw" 2>/dev/null || :; wait "$daw" || :; fi; kill "$pw" 2>/dev/null || :; wait "$pw" || :' EXIT
for i in {1..100}; do [ -S "$T/run/pipewire-0" ] && break; sleep .05; done
pw-metadata -n settings 0 clock.force-quantum "$2"
LOOP_SINK=Loop bash "$R/benchmarks/rtl/reaper/graph.sh" sink
node=$(pw-dump | jq -e '.[] | select(.info.props["node.name"]=="Loop")|.id')
pw-cli set-param "$node" PortConfig '{ direction:"Input", mode:"dsp", monitor:true, format:{ mediaType:"audio",mediaSubtype:"raw",format:"F32",rate:48000,channels:2,position:["FL","FR"] }}' >ports.log
pw-link -io
"$REAPER_DIR/reaper" -nosplash -new "$PWD/run.lua" >daw.log 2>&1 & daw=$!
for i in {1..400}; do grep -qs '^READY' rtl.log && break; sleep .05; done
grep '^READY' rtl.log
pw-link REAPER:out1 Loop:playback_FL
pw-link REAPER:out2 Loop:playback_FR
pw-link Loop:monitor_FL REAPER:in1
pw-link Loop:monitor_FR REAPER:in2
pw-top -b -n 13 >top.log & top=$!
../host/xrunc 12 >xruns.log 2>&1 & xr=$!
wait "$xr"; wait "$top"
pw-link -l
cat rtl.log xruns.log pw.log daw.log
grep -Fm1 "$HOME/.clap/g20low.clap" /proc/"$daw"/maps
wc -c pw.log daw.log
test ! -s dialogs && test ! -s daw.log && test ! -s pw.log || exit 1
grep -q '^DONE' rtl.log
grep -q '^RESULT .*hits=9 miss=0 sent=9' rtl.log
grep -q '^xruns=0 ' xruns.log
awk '$1=="R" {n[$NF]++;if ($9 !~ /^[0-9]+$/ || $9!=0) bad=1; if ($9>e[$NF]) e[$NF]=$9}
  END {for (k in n) print k,n[k],"max_ERR=" e[k]+0
       exit (bad || n["Loop"]<9 || n["REAPER"]<9 || !n["xrunc"])}' top.log
echo PASS
```

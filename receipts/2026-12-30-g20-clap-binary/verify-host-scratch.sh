#!/usr/bin/env bash
# Live G20 verification: REAPER hosts the gated prompt-built CLAP while a
# sine-burst train loops through PipeWire. Defaults: 441 Hz at 44.1 kHz.
set -eu
R=$(cd "$(dirname "$0")/../.." && pwd)
T=$R/build/g20/live
RT=${G20_RUNTIME_DIR:-/tmp/g20-live-run}
TAG=${G20_TAG:-sine}
RATE=${G20_RATE:-44100}
FREQ=${G20_FREQ:-441}
WIDTH=${G20_WIDTH:-100}
export R FREQ WIDTH
cd "$T"
export HOME=$T/home XDG_RUNTIME_DIR=$RT PIPEWIRE_RUNTIME_DIR=$RT
p=$R/build/g20/pw14/usr
lib=$p/lib/x86_64-linux-gnu
export PATH=$p/bin:$PATH LD_LIBRARY_PATH=$lib/pipewire-0.3/jack:$lib
export SPA_PLUGIN_DIR=$lib/spa-0.2 PIPEWIRE_MODULE_DIR=$lib/pipewire-0.3 PIPEWIRE_CONFIG_DIR=$p/share/pipewire
export RTL_SECS=10.25 RTL_LOG=$T/$TAG/rtl.txt RTL_PERFFLAGS=3 SWELL_HEADLESS_DEBUG=$T/$TAG/dialogs.txt
mkdir -p "$TAG" "$RT" home/.clap
chmod 700 "$RT"
rm -f "$TAG"/dialogs.txt "$TAG"/rtl.txt "$TAG"/pw.txt "$TAG"/daw.txt "$TAG"/xruns.txt "$TAG"/top.txt "$TAG"/combined.txt "$TAG"/maps.txt "$TAG"/links.txt
# Prepare the scan path before startup. The install under home/.clap came from
# `synth run`, which only installs after gate.ok binds the same sha256.
REAPER_DIR=$R/build/g20/host/reaper_linux_x86_64/REAPER
sed -i -e '/^clap_path_linux-x86_64=/d' -e "/^\\[reaper\\]$/a clap_path_linux-x86_64=$HOME/.clap" "$REAPER_DIR/reaper.ini"
# Use a scratch copy of the probe as a sine-burst source. At the default
# 44.1 kHz / 441 Hz, 100 samples is exactly one cycle.
python3 - <<'PY'
import os
from pathlib import Path
freq = float(os.environ['FREQ'])
width = int(os.environ['WIDTH'])
p = Path(os.environ['R'] + '/build/g20/host/reaper_linux_x86_64/REAPER/Effects/omarchy_rtl_probe')
s = Path(os.environ['R'] + '/benchmarks/rtl/reaper/omarchy_rtl_probe').read_text()
s = s.replace('slider3:width=16<1,1024,1>', f'slider3:width={width}<1,1024,1>')
s = s.replace('  out = amp;', f'  out = amp * sin(6.283185307179586 * {freq:.1f} * phase / srate);')
s = s.replace('phase = pos % interval;', 'phase = (pos + 0.75 * interval) % interval;')
p.write_text(s)
PY
# The insert snippet runs once per second immediately after the normal status line.
sed -e 's/now - t0 >= 0.5/now - t0 >= 1.5/' \
    -e 's/local next_line = t0$/local next_line = t0 + 2.25/' \
    -e "/next_line = next_line + 1/r $R/receipts/2026-12-30-g20-clap-binary/insert-sine.lua" \
    "$R/benchmarks/rtl/reaper/rtl.lua" > "$TAG/run.lua"
grep -q 'TrackFX_AddByName(tr, .CLAP: g20sine' "$TAG/run.lua" # sed ignores a missing fragment
sha256sum "$R/receipts/2026-12-30-g20-clap-binary/g20sine.clap" "$HOME/.clap/g20sine.clap" > "$TAG/hashes.txt"
test "$(sha256sum "$HOME/.clap/g20sine.clap" | cut -d' ' -f1)" = \
     "$(sed -n 's/^build_sha256=//p' "$R/receipts/2026-12-30-g20-clap-binary/render/gate.ok")"
pipewire >"$TAG/pw.txt" 2>&1 & pw=$!
daw=
cleanup() {
  if [ -n "$daw" ]; then kill "$daw" 2>/dev/null || :; wait "$daw" 2>/dev/null || :; fi
  kill "$pw" 2>/dev/null || :; wait "$pw" 2>/dev/null || :
}
trap cleanup EXIT
for i in $(seq 1 100); do [ -S "$RT/pipewire-0" ] && break; sleep .05; done
[ -S "$RT/pipewire-0" ]
pw-metadata -n settings 0 clock.force-rate "$RATE" >"$TAG/force-rate.txt" 2>&1
pw-metadata -n settings 0 clock.force-quantum 8192 >"$TAG/force-quantum.txt" 2>&1
LOOP_SINK=Loop bash "$R/benchmarks/rtl/reaper/graph.sh" sink
node=$(pw-dump | jq -e '.[] | select(.info.props["node.name"]=="Loop")|.id')
pw-cli set-param "$node" PortConfig "{ direction:\"Input\", mode:\"dsp\", monitor:true, format:{ mediaType:\"audio\",mediaSubtype:\"raw\",format:\"F32\",rate:$RATE,channels:2,position:[\"FL\",\"FR\"] }}" >"$TAG/ports-config.txt" 2>&1
pw-link -io >"$TAG/ports-before.txt" 2>&1
"$REAPER_DIR/reaper" -nosplash -ignoreerrors -new "$T/$TAG/run.lua" >"$TAG/daw.txt" 2>&1 & daw=$!
for i in $(seq 1 400); do grep -qs '^READY' "$TAG/rtl.txt" && break; sleep .05; done
grep '^READY' "$TAG/rtl.txt"
pw-link REAPER:out1 Loop:playback_FL
pw-link REAPER:out2 Loop:playback_FR
pw-link Loop:monitor_FL REAPER:in1
pw-link Loop:monitor_FR REAPER:in2
pw-top -b -n 13 >"$TAG/top.txt" 2>&1 & top=$!
../host/xrunc 12 >"$TAG/xruns.txt" 2>&1 & xr=$!
wait "$xr"
wait "$top"
pw-link -l >"$TAG/links.txt" 2>&1
cat "$TAG/rtl.txt" "$TAG/xruns.txt" "$TAG/pw.txt" "$TAG/daw.txt" >"$TAG/combined.txt"
grep -Fm1 "$HOME/.clap/g20sine.clap" /proc/"$daw"/maps >"$TAG/maps.txt"
printf 'pw_bytes='; wc -c <"$TAG/pw.txt"
printf 'daw_bytes='; wc -c <"$TAG/daw.txt"
if [ -f "$TAG/dialogs.txt" ]; then printf 'dialogs_bytes='; wc -c <"$TAG/dialogs.txt"; else echo 'dialogs_bytes=0'; fi
test ! -s "$TAG/dialogs.txt"
test ! -s "$TAG/daw.txt"
test ! -s "$TAG/pw.txt"
grep -q '^DONE' "$TAG/rtl.txt"
grep -q "^RESULT bsize=8192 srate=$RATE .*hits=9 miss=0 sent=9" "$TAG/rtl.txt"
grep -q '^xruns=0 ' "$TAG/xruns.txt"
grep -q 'ident=org.faust.g20sine enabled=true' "$TAG/rtl.txt"
awk '$1=="R" {n[$NF]++;if ($9 !~ /^[0-9]+$/ || $9!=0) bad=1; if ($9>e[$NF]) e[$NF]=$9}
  END {for (k in n) print k,n[k],"max_ERR=" e[k]+0
       exit (bad || n["Loop"]<9 || n["REAPER"]<9 || !n["xrunc"])}' "$TAG/top.txt" | tee "$TAG/top-summary.txt"
kill "$daw" 2>/dev/null || :
wait "$daw" 2>/dev/null || :
daw=
echo PASS

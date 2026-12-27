#!/usr/bin/env bash
# G20 leg runner on studio-host: wraps the repo harness (benchmarks/rtl/loopback.sh pw)
# with the all-node sampler and the live-input / muted-playback side path.
# usage: g20-leg.sh <tag> <PW_FORCE 0|1> <SIZES> <PORT_IN> <PORT_OUT> [CH2_IN] [CH2_OUT]
#   PORT_IN : loop endpoint -> jack_delay:in   (the client's output, ch 1)
#   PORT_OUT: jack_delay:out -> loop endpoint  (the client's input, ch 1)
#   CH2_IN  : client input ch 2, fed by the headset microphone (live input)
#   CH2_OUT : client output ch 2, fed to the headphones playback (sink muted)
set -euo pipefail
tag=$1; force=$2; sizes=$3; p_in=$4; p_out=$5; ch2_in=${6:-}; ch2_out=${7:-}
S=/var/tmp/g20-ardour; H=$S/harness; L=$S/logs
# Hardware port names are resolved live: WirePlumber re-creates ALSA nodes (new IDs,
# sometimes new aliases) when the device re-opens at a new quantum.
MIC=$(pw-jack jack_lsp 2>/dev/null | grep "Headset Microphone:capture_MONO$" | sed -n 1p)
HP=$(pw-jack jack_lsp 2>/dev/null | grep -E "Headphones:playback_F[LR]$" | sed -n 1p)
cd "$H"
fq() { pw-metadata -n settings | sed -n "s/.*clock.force-quantum' value:'\([0-9]*\)'.*/\1/p"; }
echo "== $(date -u +%FT%TZ) leg $tag start: load=$(cut -d' ' -f1-3 /proc/loadavg) force-quantum=$(fq)"
echo "MIC=[$MIC] HP=[$HP]"
# Resolve the headphones sink ID live (stale IDs go mute-less), then assert mute and verify it.
SINK=$(wpctl status | awk '/Sinks:/{f=1;next} /Sources:/{f=0} f' | grep -oE '[0-9]+\.' | sed -n 1p | tr -d '.')
[ -n "$SINK" ] || { echo "REFUSE: headphones sink not found"; exit 3; }
wpctl set-mute "$SINK" 1
wpctl get-volume "$SINK" | tee "$L/$tag-pre-sink.txt"
grep -q MUTED "$L/$tag-pre-sink.txt" || { echo "REFUSE: headphones sink (id $SINK) is not muted ($tag)"; exit 3; }
[ -n "$ch2_in" ] && [ -n "$MIC" ] && { pw-jack jack_connect "$MIC" "$ch2_in" || true; }
[ -n "$ch2_out" ] && [ -n "$HP" ] && { pw-jack jack_connect "$ch2_out" "$HP" || true; }
sleep 1
pw-jack jack_lsp -c > "$L/$tag-lsp-connections-pre.txt" 2>&1 || true
timeout 6 pw-top -b -n 2 > "$L/$tag-pwtop-pre.txt" 2>&1 || true
"$H/errsample.sh" "$L/$tag-pwtop-samples.txt" 1800 5 &
sam=$!
set +e
PORT_IN="$p_in" PORT_OUT="$p_out" PW_FORCE="$force" SIZES="$sizes" X60=1 ./loopback.sh pw "$tag"
rc=$?
set -e
kill "$sam" 2>/dev/null || true; wait "$sam" 2>/dev/null || true
[ -n "$ch2_in" ] && [ -n "$MIC" ] && { pw-jack jack_disconnect "$MIC" "$ch2_in" || true; }
[ -n "$ch2_out" ] && [ -n "$HP" ] && { pw-jack jack_disconnect "$ch2_out" "$HP" || true; }
wpctl get-volume "$SINK" | tee "$L/$tag-post-sink.txt" || true
echo "== $(date -u +%FT%TZ) leg $tag done rc=$rc force-quantum=$(fq) load=$(cut -d' ' -f1-3 /proc/loadavg)"
echo "--- $tag-results.txt"; cat "$tag-results.txt"
exit "$rc"

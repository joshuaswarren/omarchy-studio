#!/usr/bin/env bash
# G20 L3: steady-state soak on studio-host. Ardour open, drop-in only (no force), live mic ->
# ardour:Master/audio_in 2 -> ardour:Master/audio_out 2 -> muted headphones playback,
# xrunc counting JACK xrun callbacks for <secs> (default 600), all-node sampler every 10 s.
# usage: g20-soak.sh [seconds] [tag]
set -euo pipefail
secs=${1:-600}; tag=${2:-L3-S-A64n}
S=/var/tmp/g20-ardour; H=$S/harness; L=$S/logs
P=$(cat "$S/ardour.pid")
echo "== $(date -u +%FT%TZ) soak $tag: ardour pid=$P alive=$(kill -0 "$P" 2>/dev/null && echo yes || echo no) load=$(cut -d' ' -f1-3 /proc/loadavg)"
cd "$H"
fq() { pw-metadata -n settings | sed -n "s/.*clock.force-quantum' value:'\([0-9]*\)'.*/\1/p"; }
echo "force-quantum=$(fq)"
MIC=$(pw-jack jack_lsp 2>/dev/null | grep "Headset Microphone:capture_MONO$" | sed -n 1p)
HP=$(pw-jack jack_lsp 2>/dev/null | grep -E "Headphones:playback_F[LR]$" | sed -n 1p)
SINK=$(wpctl status | awk '/Sinks:/{f=1;next} /Sources:/{f=0} f' | grep -oE '[0-9]+\.' | sed -n 1p | tr -d '.')
[ -n "$SINK" ] || { echo "REFUSE: headphones sink not found"; exit 3; }
wpctl set-mute "$SINK" 1
wpctl get-volume "$SINK" | tee "$L/$tag-pre-sink.txt"
grep -q MUTED "$L/$tag-pre-sink.txt" || { echo "REFUSE: sink not muted"; exit 3; }
[ -n "$MIC" ] && pw-jack jack_connect "$MIC" "ardour:Master/audio_in 2"
[ -n "$HP" ] && pw-jack jack_connect "ardour:Master/audio_out 2" "$HP"
sleep 3
pw-jack jack_lsp -c > "$L/$tag-connections.txt" 2>&1 || true
timeout 6 pw-top -b -n 2 > "$L/$tag-pwtop-pre.txt" 2>&1 || true
"$H/errsample.sh" "$L/$tag-pwtop-samples.txt" $((secs + 60)) 10 &
sam=$!
set +e
pw-jack ./xrunc "$secs" > "$L/$tag-xrunc.log" 2>&1
rc=$?
set -e
kill "$sam" 2>/dev/null || true; wait "$sam" 2>/dev/null || true
timeout 6 pw-top -b -n 2 > "$L/$tag-pwtop-post.txt" 2>&1 || true
[ -n "$MIC" ] && { pw-jack jack_disconnect "$MIC" "ardour:Master/audio_in 2" || true; }
[ -n "$HP" ] && { pw-jack jack_disconnect "ardour:Master/audio_out 2" "$HP" || true; }
wpctl get-volume "$SINK" | tee "$L/$tag-post-sink.txt" || true
echo "--- xrunc"; cat "$L/$tag-xrunc.log"
echo "== $(date -u +%FT%TZ) soak $tag done rc=$rc force-quantum=$(fq) load=$(cut -d' ' -f1-3 /proc/loadavg)"
exit "$rc"

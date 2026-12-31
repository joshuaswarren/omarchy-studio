#!/usr/bin/env bash
set -euo pipefail
S=/var/tmp/g20-ardour32
L="$S/logs"
A="$S/artifacts"
mkdir -p "$L" "$A"
LOG="$L/timestamped-log.txt"
getmeta() { pw-metadata -n settings 2>/dev/null | sed -n "s/.*key:'$1' value:'\([0-9][0-9]*\)'.*/\1/p" | tail -1; }
log() { echo "utc=$(date -u +%Y-%m-%dT%H:%M:%SZ) $*" | tee -a "$LOG"; }
export XDG_RUNTIME_DIR=/run/user/1000 WAYLAND_DISPLAY=wayland-1 DISPLAY=:0 GDK_BACKEND=wayland,x11 QT_QPA_PLATFORM=wayland
export HYPRLAND_INSTANCE_SIGNATURE=$(basename /run/user/1000/hypr/*)

cleanup() {
  rc=$?
  set +e
  pw-jack jack_disconnect 'ardour:Master/audio_out 1' jack_delay:in 2>/dev/null
  pw-jack jack_disconnect jack_delay:out 'ardour:Master/audio_in 1' 2>/dev/null
  [ -n "${ip:-}" ] && kill "$ip" 2>/dev/null
  if [ -n "${qpid:-}" ] && kill -0 "$qpid" 2>/dev/null; then
    kill -TERM "$qpid" 2>/dev/null
    for i in 1 2 3 4 5; do kill -0 "$qpid" 2>/dev/null || break; sleep 1; done
    kill -KILL "$qpid" 2>/dev/null
  fi
  hyprctl dispatch fullscreen 0 >/dev/null 2>&1
  if [ "${dpms_was_off:-0}" = 1 ]; then hyprctl dispatch dpms off >/dev/null 2>&1; fi
  pre_fq=$(cat "$S/pre-force-quantum" 2>/dev/null || echo 0)
  pre_fr=$(cat "$S/pre-force-rate" 2>/dev/null || echo 0)
  pw-metadata -n settings 0 clock.force-quantum "$pre_fq" >/dev/null 2>&1
  pw-metadata -n settings 0 clock.force-rate "$pre_fr" >/dev/null 2>&1
  log "event=screenshot-cleanup-complete rc=$rc force_quantum=$pre_fq force_rate=$pre_fr"
}
trap cleanup EXIT

log "event=screenshot-start force_quantum=$(getmeta clock.force-quantum) force_rate=$(getmeta clock.force-rate)"
if ! pw-jack jack_lsp 2>/dev/null | grep -Fxq 'ardour:Master/audio_in 1'; then
  log "event=screenshot-refuse reason=ardour-master-port-missing"; exit 4
fi

# safety: mute the only hardware playback sink while any Ardour output link exists
SINK=$(wpctl status | awk '/Sinks:/{f=1;next} /Sources:/{f=0} f' | grep -oE '[0-9]+\.' | sed -n 1p | tr -d '.')
[ -n "$SINK" ] || { log "event=screenshot-refuse reason=no-sink-found"; exit 3; }
wpctl set-mute "$SINK" 1
wpctl get-volume "$SINK" | tee "$L/screenshot-sink-volume.txt"
grep -q MUTED "$L/screenshot-sink-volume.txt" || { log "event=screenshot-refuse reason=sink-not-muted"; exit 3; }
log "event=sink-muted id=$SINK"

# live route, same as the measurement loop: jack_delay -> Master in -> master bus -> Master out -> jack_delay
pw-metadata -n settings 0 clock.force-rate 48000 >/dev/null
pw-metadata -n settings 0 clock.force-quantum 32 >/dev/null
log "event=clock-forced rate=48000 quantum=32 command='pw-metadata -n settings 0 clock.force-rate 48000; pw-metadata -n settings 0 clock.force-quantum 32'"

pw-jack stdbuf -oL jack_iodelay > "$L/screenshot-iodelay.log" 2>&1 &
ip=$!
sleep 2
pw-jack jack_connect 'ardour:Master/audio_out 1' jack_delay:in
log "event=route-made command='pw-jack jack_connect \"ardour:Master/audio_out 1\" jack_delay:in'"
pw-jack jack_connect jack_delay:out 'ardour:Master/audio_in 1'
log "event=route-made command='pw-jack jack_connect jack_delay:out \"ardour:Master/audio_in 1\"'"
sleep 1
pw-jack jack_lsp -cptL > "$L/screenshot-jack-lsp.txt" 2>&1 || true
pw-jack jack_lsp -c > "$L/screenshot-jack-connections.txt" 2>&1 || true
timeout 4 pw-top -b -n 1 > "$L/screenshot-pw-top.txt" 2>&1 || true

# qpwgraph on the live session, fullscreened for a legible capture
setsid nohup qpwgraph > "$L/qpwgraph-stderr.log" 2>&1 < /dev/null &
qpid=$!
echo "utc=$(date -u +%Y-%m-%dT%H:%M:%SZ) event=qpwgraph-launch pid=$qpid" | tee -a "$LOG"
seen=0
for i in $(seq 1 30); do
  if hyprctl clients -j 2>/dev/null | jq -e --argjson p "$qpid" '.[] | select(.pid == $p)' >/dev/null 2>&1; then seen=1; break; fi
  sleep 1
done
if [ "$seen" != 1 ]; then log "event=screenshot-fail reason=qpwgraph-window-not-found"; exit 6; fi
hyprctl dispatch focuswindow "pid:$qpid" >/dev/null 2>&1 || true
sleep 1
hyprctl dispatch fullscreen 1 >/dev/null 2>&1 || true
sleep 2
dpms_was_off=0
if hyprctl monitors -j 2>/dev/null | jq -e '.[0].dpmsStatus == false' >/dev/null 2>&1; then
  dpms_was_off=1
  hyprctl dispatch dpms on >/dev/null 2>&1
  sleep 2
fi
OUT="$A/qpwgraph-48000-32.png"
grim -o eDP-1 "$OUT"
log "event=screenshot-taken file=$OUT bytes=$(stat -c%s "$OUT") command='grim -o eDP-1'"
hyprctl dispatch fullscreen 0 >/dev/null 2>&1 || true
hyprctl dispatch dpms off >/dev/null 2>&1 || true
magick identify "$OUT" > "$L/screenshot-identify.txt" 2>&1 || true
log "event=screenshot-identified $(cat "$L/screenshot-identify.txt")"
log "event=screenshot-complete"

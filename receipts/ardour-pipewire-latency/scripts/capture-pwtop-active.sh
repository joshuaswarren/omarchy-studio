#!/usr/bin/env bash
set -euo pipefail
S=/var/tmp/g20-ardour32
L="$S/logs"
LOG="$L/timestamped-log.txt"
getmeta() { pw-metadata -n settings 2>/dev/null | sed -n "s/.*key:'$1' value:'\([0-9][0-9]*\)'.*/\1/p" | tail -1; }
log() { echo "utc=$(date -u +%Y-%m-%dT%H:%M:%SZ) $*" | tee -a "$LOG"; }
export XDG_RUNTIME_DIR=/run/user/1000

cleanup() {
  rc=$?
  set +e
  pw-jack jack_disconnect 'ardour:Master/audio_out 1' jack_delay:in 2>/dev/null
  pw-jack jack_disconnect jack_delay:out 'ardour:Master/audio_in 1' 2>/dev/null
  [ -n "${ip:-}" ] && kill "$ip" 2>/dev/null
  pre_fq=$(cat "$S/pre-force-quantum" 2>/dev/null || echo 0)
  pre_fr=$(cat "$S/pre-force-rate" 2>/dev/null || echo 0)
  pw-metadata -n settings 0 clock.force-quantum "$pre_fq" >/dev/null 2>&1
  pw-metadata -n settings 0 clock.force-rate "$pre_fr" >/dev/null 2>&1
  log "event=pwtop-evidence-cleanup-complete rc=$rc force_quantum=$pre_fq force_rate=$pre_fr"
}
trap cleanup EXIT

log "event=pwtop-evidence-start force_quantum=$(getmeta clock.force-quantum) force_rate=$(getmeta clock.force-rate)"
SINK=$(wpctl status | awk '/Sinks:/{f=1;next} /Sources:/{f=0} f' | grep -oE '[0-9]+\.' | sed -n 1p | tr -d '.')
wpctl set-mute "$SINK" 1
wpctl get-volume "$SINK" | tee "$L/pwtop-evidence-sink.txt"
grep -q MUTED "$L/pwtop-evidence-sink.txt" || { log "event=pwtop-evidence-refuse reason=sink-not-muted"; exit 3; }

pw-metadata -n settings 0 clock.force-rate 48000 >/dev/null
pw-metadata -n settings 0 clock.force-quantum 32 >/dev/null
pw-jack stdbuf -oL jack_iodelay > "$L/pwtop-evidence-iodelay.log" 2>&1 &
ip=$!
sleep 2
pw-jack jack_connect 'ardour:Master/audio_out 1' jack_delay:in
pw-jack jack_connect jack_delay:out 'ardour:Master/audio_in 1'
log "event=pwtop-evidence-route-active command='pw-jack jack_connect \"ardour:Master/audio_out 1\" jack_delay:in; pw-jack jack_connect jack_delay:out \"ardour:Master/audio_in 1\"'"
timeout 10 pw-top -b > "$L/pwtop-active-quantum32.txt" 2>&1 || true
log "event=pwtop-evidence-captured lines=$(wc -l < "$L/pwtop-active-quantum32.txt") command='timeout 10 pw-top -b'"

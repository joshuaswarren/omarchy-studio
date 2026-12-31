#!/usr/bin/env bash
set -euo pipefail
S=/var/tmp/g20-ardour32
L="$S/logs"
LOG="$L/timestamped-log.txt"
log() { echo "utc=$(date -u +%Y-%m-%dT%H:%M:%SZ) $*" | tee -a "$LOG"; }

log "event=cleanup-start"

# 1. stop my Ardour only (pid file + cmdline guard)
P=$(cat "$S/ardour.pid" 2>/dev/null || true)
if [ -n "$P" ] && kill -0 "$P" 2>/dev/null; then
  case "$(tr '\0' ' ' < /proc/$P/cmdline)" in
    *g20probe32*) kill -TERM "$P";
      for i in $(seq 1 20); do kill -0 "$P" 2>/dev/null || break; sleep 1; done
      kill -0 "$P" 2>/dev/null && { kill -KILL "$P"; sleep 1; } || true ;;
    *) echo "REFUSE: pid $P is not my g20probe32 Ardour"; exit 4 ;;
  esac
fi
sleep 2
log "event=ardour-stopped remaining=$(pgrep -c -x ardour-9.10.0 2>/dev/null || echo 0)"
pgrep -a -x ardour-9.10.0 || true
pgrep -a -x qpwgraph || true
pgrep -a -x jack_iodelay || true

# 2. restore the Ardour user config to its pre-experiment state (single 104-byte config)
CFG=~/.config/ardour9
if [ -f "$S/config-backup/config" ]; then
  install -m 644 "$S/config-backup/config" "$CFG/config"
  rm -f "$CFG/.a9" "$CFG/instant.xml" "$CFG/ui_config" "$CFG/sfdb"
  rm -rf "$CFG/plugin_metadata"
fi
log "event=ardour-config-restored sha256=$(sha256sum "$CFG/config" | cut -d' ' -f1)"
ls -la "$CFG"

# 3. clock overrides back to the recorded pre-run values, verified
pre_fq=$(cat "$S/pre-force-quantum"); pre_fr=$(cat "$S/pre-force-rate")
pw-metadata -n settings 0 clock.force-quantum "$pre_fq" >/dev/null
pw-metadata -n settings 0 clock.force-rate "$pre_fr" >/dev/null
now_fq=$(pw-metadata -n settings | sed -n "s/.*clock.force-quantum' value:'\([0-9]*\)'.*/\1/p")
now_fr=$(pw-metadata -n settings | sed -n "s/.*clock.force-rate' value:'\([0-9]*\)'.*/\1/p")
[ "$now_fq" = "$pre_fq" ] && [ "$now_fr" = "$pre_fr" ] || { log "event=cleanup-fail reason=clock-restore-mismatch fq=$now_fq fr=$now_fr"; exit 5; }
log "event=clock-verified force_quantum=$now_fq force_rate=$now_fr"

# 4. sink back to unmuted at the captured volume (no links remain; nothing audible routed)
SINK=$(wpctl status | awk '/Sinks:/{f=1;next} /Sources:/{f=0} f' | grep -oE '[0-9]+\.' | sed -n 1p | tr -d '.')
wpctl set-volume "$SINK" 0.40
wpctl set-mute "$SINK" 0
wpctl get-volume "$SINK" | tee "$L/post-cleanup-sink.txt"
log "event=sink-restored id=$SINK state=$(cat "$L/post-cleanup-sink.txt")"

# 5. no leftover JACK loop clients
pw-jack jack_lsp 2>/dev/null | grep -E '^(jack_delay|xrunc|thru)' || log "event=no-leftover-loop-clients"
log "event=cleanup-complete scratch-left-in-place=$S"

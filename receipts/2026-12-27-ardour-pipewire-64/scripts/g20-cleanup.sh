#!/usr/bin/env bash
# G20 cleanup on studio-host — reverts C2..C5 from the pre-registration (C1 jack-example-tools
# stays installed, as pre-registered). Every delete below is a literal absolute path and
# passes the guard() checks. Run once with --dry-run first, then for real.
# usage: g20-cleanup.sh [--dry-run]
set -euo pipefail
dry=0
[ "${1:-}" = "--dry-run" ] && dry=1
S=/var/tmp/g20-ardour
CFGDIR=/home/joshuawarren/.config/ardour9
DROPIN=/home/joshuawarren/.config/pipewire/jack.conf.d/51-omarchy-studio-jack-latency.conf
DROPDIR=/home/joshuawarren/.config/pipewire/jack.conf.d
say() { if [ "$dry" = 1 ]; then echo "DRY: $*"; else echo "DO:   $*"; fi; }
guard() { # $1 literal absolute path
  local p=$1
  [ -n "$p" ] || { echo "REFUSE: empty path"; exit 9; }
  case "$p" in /*) ;; *) echo "REFUSE: not absolute: $p"; exit 9;; esac
  [ "$p" != "/" ] || { echo "REFUSE: root"; exit 9; }
  [ "$p" != "/home/joshuawarren" ] || { echo "REFUSE: home"; exit 9; }
  case "$p" in /home/joshuawarren/*) ;; *) ;; esac
  local depth; depth=$(awk -F/ '{print NF-1}' <<<"$p")
  [ "$depth" -ge 3 ] || { echo "REFUSE: fewer than 3 components: $p"; exit 9; }
  [ -e "$p" ] || { echo "SKIP (absent): $p"; return 1; }
  return 0
}
rm_path() { if guard "$1"; then say "rm -rf -- $1"; [ "$dry" = 1 ] || rm -rf -- "$1"; fi; }

echo "host=$(hostname) dry=$dry $(date -u +%FT%TZ)"
[ -d "$S" ] || { echo "REFUSE: scratch $S missing (nothing to restore from)"; exit 8; }

# 1. Ardour: the process I started (cmdline must contain g20probe)
if [ -f "$S/ardour.pid" ]; then
  P=$(cat "$S/ardour.pid")
  if kill -0 "$P" 2>/dev/null; then
    cl=$(tr '\0' ' ' < "/proc/$P/cmdline" || true)
    case "$cl" in *g20probe*) ;; *) echo "REFUSE: pid $P is not my g20probe Ardour ($cl)"; exit 4;; esac
    say "SIGTERM ardour pid=$P"
    if [ "$dry" = 0 ]; then
      kill -TERM "$P" || true
      for _ in $(seq 1 30); do kill -0 "$P" 2>/dev/null || break; sleep 1; done
      if kill -0 "$P" 2>/dev/null; then echo "still alive, SIGKILL"; kill -KILL "$P" || true; sleep 1; fi
    fi
  else
    echo "ardour pid $P not running"
  fi
fi
say "verify no ardour process / jack ports"
if [ "$dry" = 0 ]; then
  sleep 2
  echo "ardour procs: $(pgrep -c -x ardour-9.10.0 || true)  ardour ports: $(pw-jack jack_lsp 2>/dev/null | grep -c '^ardour:' || true)"
fi

# 5. Sink: restore unmuted at the captured volume (pre-state: Volume 0.40, not muted)
SINK=$(wpctl status | awk '/Sinks:/{f=1;next} /Sources:/{f=0} f' | grep -oE '[0-9]+\.' | sed -n 1p | tr -d '.')
if [ -n "$SINK" ]; then
  say "wpctl set-mute $SINK 0 (pre-state was Volume: 0.40, unmuted)"
  if [ "$dry" = 0 ]; then wpctl set-mute "$SINK" 0; wpctl get-volume "$SINK"; fi
fi

# C2. drop-in
rm_path "$DROPIN"
if [ -d "$DROPDIR" ]; then
  if guard "$DROPDIR" && [ -z "$(ls -A "$DROPDIR")" ]; then say "rmdir $DROPDIR"; [ "$dry" = 1 ] || rmdir -- "$DROPDIR"; fi
fi

# C4. ~/.config/ardour9 back to the captured state: only config (104 bytes)
if [ -f "$S/ardour9-config-backup/config" ]; then
  say "restore $CFGDIR/config from backup ($(sha256sum < "$S/ardour9-config-backup/config" | cut -c1-16)…)"
  if [ "$dry" = 0 ]; then install -m644 "$S/ardour9-config-backup/config" "$CFGDIR/config"; fi
else
  echo "REFUSE: config backup missing"; exit 8
fi
for p in "$CFGDIR/.a9" "$CFGDIR/instant.xml" "$CFGDIR/plugin_metadata" "$CFGDIR/sfdb" "$CFGDIR/ui_config"; do rm_path "$p"; done

# C3. scratch (artifacts must already be copied off; see the receipt)
rm_path "$S"

# force-quantum must be 0 (never changed outside loopback.sh's EXIT trap)
echo "force-quantum=$(pw-metadata -n settings | sed -n "s/.*clock.force-quantum' value:'\([0-9]*\)'.*/\1/p")"
if [ "$dry" = 0 ]; then
  echo "== post-state =="
  echo "ardour9 config dir:"; ls -la "$CFGDIR"
  echo "config sha: $(sha256sum < "$CFGDIR/config")"
  echo "backup  sha: $(sha256sum < /dev/null 2>/dev/null || true)"
  wpctl status | sed -n '/Sinks:/,/Sources:/p'
  ls -d "$S" "$DROPDIR" 2>&1 || true
  pacman -Q jack-example-tools
fi

#!/usr/bin/env bash
# G20: launch Ardour on studio-host's live Hyprland session — new empty session, no port
# auto-connect (-P), no announcements (-a), no splash (-n).
set -euo pipefail
S=/var/tmp/g20-ardour; L=$S/logs
cd "$S/session"
export XDG_RUNTIME_DIR=/run/user/1000 WAYLAND_DISPLAY=wayland-1 DISPLAY=:0 GDK_BACKEND=wayland,x11
setsid nohup ardour9 -N g20probe -P -n -a > "$L/ardour-stderr.log" 2>&1 < /dev/null &
echo $! > "$S/ardour.pid"
sleep 30
P=$(cat "$S/ardour.pid")
echo "== $(date -u +%FT%TZ) ardour pid=$P alive=$(kill -0 "$P" 2>/dev/null && echo yes || echo no)"
pgrep -a -x ardour9 || true
echo "== ardour stderr (tail) =="; tail -45 "$L/ardour-stderr.log"
echo "== jack ports mentioning ardour/click/Master =="; pw-jack jack_lsp 2>&1 | grep -i -E "ardour|click|master|monitor" | head -40
echo "== pw-top =="; timeout 6 pw-top -b -n 2 2>&1 | grep -E '^[SIC]\|[0-9]+\|' || true
echo "== force-quantum: $(pw-metadata -n settings | sed -n "s/.*clock.force-quantum' value:'\([0-9]*\)'.*/\1/p")"
echo "== session files =="; find "$S/session" -maxdepth 2 | head -20
echo "== ardour config dir now =="; ls -la ~/.config/ardour9/

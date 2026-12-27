#!/usr/bin/env bash
# G20 cleanup part 2 on studio-host: files Ardour itself wrote during the run that were absent
# from the captured pre-state (literal absolute paths, same guard checks).
# usage: g20-cleanup2.sh [--dry-run]
set -euo pipefail
dry=0
[ "${1:-}" = "--dry-run" ] && dry=1
say() { if [ "$dry" = 1 ]; then echo "DRY: $*"; else echo "DO:   $*"; fi; }
guard() {
  local p=$1
  [ -n "$p" ] || { echo "REFUSE: empty path"; exit 9; }
  case "$p" in /*) ;; *) echo "REFUSE: not absolute: $p"; exit 9;; esac
  [ "$p" != "/" ] && [ "$p" != "/home/joshuawarren" ] || { echo "REFUSE: $p"; exit 9; }
  local depth; depth=$(awk -F/ '{print NF-1}' <<<"$p")
  [ "$depth" -ge 3 ] || { echo "REFUSE: fewer than 3 components: $p"; exit 9; }
  [ -e "$p" ] || { echo "SKIP (absent): $p"; return 1; }
  return 0
}
rm_path() { if guard "$1"; then say "rm -rf -- $1"; [ "$dry" = 1 ] || rm -rf -- "$1"; fi; }
echo "host=$(hostname) dry=$dry $(date -u +%FT%TZ)"
echo "== contents =="; ls -la /home/joshuawarren/.local/share/sounds /home/joshuawarren/.cache/ardour9 2>&1 | head -20
rm_path /home/joshuawarren/.config/ardour9/recent
rm_path /home/joshuawarren/.config/ardour9/session_port.rc
rm_path /home/joshuawarren/.config/ardour9/ui_scripts
rm_path /home/joshuawarren/.cache/ardour9
rm_path /home/joshuawarren/.local/share/sounds/clips
if [ -d /home/joshuawarren/.local/share/sounds ] && guard /home/joshuawarren/.local/share/sounds && [ -z "$(ls -A /home/joshuawarren/.local/share/sounds)" ]; then
  say "rmdir /home/joshuawarren/.local/share/sounds (empty)"; [ "$dry" = 1 ] || rmdir -- /home/joshuawarren/.local/share/sounds
else
  echo "keep /home/joshuawarren/.local/share/sounds (not empty or absent)"
fi
if [ "$dry" = 0 ]; then echo "== post =="; ls -la /home/joshuawarren/.config/ardour9/; ls -d /home/joshuawarren/.cache/ardour9 /home/joshuawarren/.local/share/sounds 2>&1 || true; fi

#!/usr/bin/env bash
# G20 leg L2: Ardour, PW_FORCE=1, SIZES=64 (forced 64). usage: g20-one.sh <tag> <force> <sizes>
set -euo pipefail
S=/var/tmp/g20-ardour; H=$S/harness
P=$(cat "$S/ardour.pid")
echo "== $(date -u +%FT%TZ) one-leg start: ardour pid=$P alive=$(kill -0 "$P" 2>/dev/null && echo yes || echo no) load=$(cut -d' ' -f1-3 /proc/loadavg)"
cd "$H"
rc=0
./g20-leg.sh "$1" "$2" "$3" "ardour:Master/audio_out 1" "ardour:Master/audio_in 1" "ardour:Master/audio_in 2" "ardour:Master/audio_out 2" || rc=$?
exit "$rc"

#!/usr/bin/env bash
# G20: engine-state snapshot, then leg L1 (Ardour, drop-in only, PW_FORCE=0, 64).
set -euo pipefail
S=/var/tmp/g20-ardour; H=$S/harness; L=$S/logs
echo "== $(date -u +%FT%TZ) engine state =="
echo "force-quantum=$(pw-metadata -n settings | sed -n "s/.*clock.force-quantum' value:'\([0-9]*\)'.*/\1/p") load=$(cut -d' ' -f1-3 /proc/loadavg)"
timeout 8 pw-top -b -n 3 > "$L/L1-engine-pwtop-pre.txt" 2>&1 || true
grep -E "^[SIRC][ |	]+[0-9]+" "$L/L1-engine-pwtop-pre.txt" | grep -E "ardour|Headset|Headphones|jack" | sort -u || true
pw-jack jack_lsp -c > "$L/L1-connections-pre.txt" 2>&1 || true
grep -A4 -E "^ardour:(Master|Click)" "$L/L1-connections-pre.txt" | grep -v "^--$" || true
grep -n -i -E "jack|buffer|sample rate|engine|latency" "$L/ardour-stderr.log" | grep -v -i -E "LV2|video" | tail -8 || true
echo "sink: $(wpctl get-volume "$(cat "$S/sink-id")")"
cd "$H"
rc=0
./g20-leg.sh L1-A64n 0 64 "ardour:Master/audio_out 1" "ardour:Master/audio_in 1" "ardour:Master/audio_in 2" "ardour:Master/audio_out 2" || rc=$?
exit "$rc"

#!/usr/bin/env bash
# G20 L0: control leg on studio-host (no Ardour): pass-through client in the loop, forced quantum 64.
# Mutes the headphones sink first (C5) and leaves it muted for the Ardour legs.
set -euo pipefail
S=/var/tmp/g20-ardour; H=$S/harness; L=$S/logs
SINK=$(cat "$S/sink-id")
cd "$H"
echo "== $(date -u +%FT%TZ) L0 start; sink $SINK before:"; wpctl get-volume "$SINK"
wpctl set-mute "$SINK" 1
echo "sink after mute:"; wpctl get-volume "$SINK"
pw-jack ./thru g20thru 900 > "$L/thru.log" 2>&1 &
TP=$!
sleep 2
cat "$L/thru.log"
rc=0
./g20-leg.sh L0-C64f 1 64 "g20thru:output_1" "g20thru:input_1" "g20thru:input_2" "g20thru:output_2" || rc=$?
kill "$TP" 2>/dev/null || true; wait "$TP" 2>/dev/null || true
echo "== $(date -u +%FT%TZ) L0 done rc=$rc; sink:"; wpctl get-volume "$SINK"
echo "thru ports left: $(pw-jack jack_lsp 2>/dev/null | grep -c g20thru || true)"
exit "$rc"

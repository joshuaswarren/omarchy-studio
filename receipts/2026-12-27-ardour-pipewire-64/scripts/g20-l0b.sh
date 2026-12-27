#!/usr/bin/env bash
# G20: stop Ardour (my pid), then run the L0b control (thru, forced 64, RUNS=1).
set -u
S=/var/tmp/g20-ardour; H=$S/harness
P=$(cat "$S/ardour.pid")
echo "stopping ardour pid=$P cmdline=$(tr '\0' ' ' < "/proc/$P/cmdline")"
case "$(tr '\0' ' ' < "/proc/$P/cmdline")" in *g20probe*) ;; *) echo "REFUSE: not my ardour"; exit 4;; esac
kill -TERM "$P"
for _ in $(seq 1 30); do kill -0 "$P" 2>/dev/null || break; sleep 1; done
if kill -0 "$P" 2>/dev/null; then kill -KILL "$P"; sleep 1; fi
echo "ardour procs left: $(pgrep -c -x ardour-9.10.0 || true); ardour ports: $(pw-jack jack_lsp 2>/dev/null | grep -c '^ardour:')"
L=/var/tmp/g20-ardour/logs
echo "== $(date -u +%FT%TZ) L0b: control (thru, forced 64, RUNS=1) =="
cd "$H"
SINK=$(wpctl status | awk '/Sinks:/{f=1;next} /Sources:/{f=0} f' | grep -oE '[0-9]+\.' | sed -n 1p | tr -d '.')
wpctl set-mute "$SINK" 1; wpctl get-volume "$SINK"
pw-jack ./thru g20thru 300 > "$L/thru-l0b.log" 2>&1 &
TP=$!
sleep 2
rc=0
./g20-leg.sh L0b-C64f 1 64 "g20thru:output_1" "g20thru:input_1" "g20thru:input_2" "g20thru:output_2" || rc=$?
kill "$TP" 2>/dev/null || true; wait "$TP" 2>/dev/null || true
exit "$rc"

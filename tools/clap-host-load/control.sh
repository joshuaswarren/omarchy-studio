#!/usr/bin/env bash
# control.sh LAB OUT — the tone probe through the bare PipeWire loop, no DAW.
#
# Dirty windows here are dropouts of the machine and its graph alone. Read a DAW's
# dirty windows against this row, taken on the same machine at the same quantum.
set -euo pipefail
LAB=${1:?usage: control.sh LAB OUT}
OUT=${2:?usage: control.sh LAB OUT}
default_quantum=$(pw-metadata -n settings | sed -n "s/.*key:'clock.quantum' value:'\([0-9]*\)'.*/\1/p" | tail -1)
restore() {
  pw-metadata -n settings 0 clock.force-quantum 0 >/dev/null || true
  pw-metadata -n settings 0 clock.force-rate 0 >/dev/null || true
  pw-metadata -n settings 0 clock.quantum "${default_quantum:-1024}" >/dev/null || true
}
trap restore EXIT
mkdir -p "$OUT/control"
for cfg in ${HL_CONFIGS:-48000:64 48000:128}; do
  rate=${cfg%:*} quantum=${cfg#*:}
  pw-metadata -n settings 0 clock.force-rate "$rate" >/dev/null
  pw-metadata -n settings 0 clock.force-quantum "$quantum" >/dev/null
  sleep 1
  "$LAB/bin/tone_probe" "${WET_SECS:-60}" 'Studio RTL loopback:playback_FL' 'Studio RTL loopback:monitor_FL' \
    | tee "$OUT/control/$rate-$quantum.json"
done

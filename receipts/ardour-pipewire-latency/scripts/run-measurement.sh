#!/usr/bin/env bash
set -euo pipefail
S=/var/tmp/g20-ardour32
H="$S/harness"
L="$S/logs"
mkdir -p "$L"
LOG="$L/timestamped-log.txt"

getmeta() {
  pw-metadata -n settings 2>/dev/null | sed -n "s/.*key:'$1' value:'\([0-9][0-9]*\)'.*/\1/p" | tail -1
}
log() {
  echo "utc=$(date -u +%Y-%m-%dT%H:%M:%SZ) $*" | tee -a "$LOG"
}

pre_fq=$(getmeta clock.force-quantum); pre_fq=${pre_fq:-0}
pre_fr=$(getmeta clock.force-rate); pre_fr=${pre_fr:-0}
echo "$pre_fq" > "$S/pre-force-quantum"
echo "$pre_fr" > "$S/pre-force-rate"

restore_clock() {
  pw-metadata -n settings 0 clock.force-quantum "$pre_fq" >/dev/null 2>&1 || true
  pw-metadata -n settings 0 clock.force-rate "$pre_fr" >/dev/null 2>&1 || true
}
trap restore_clock EXIT

log "event=measurement-start pre_force_quantum=$pre_fq pre_force_rate=$pre_fr"
if pgrep -x jackd >/dev/null 2>&1; then
  log "event=measurement-refuse reason=separate-jackd-running"
  exit 3
fi
if ! pw-jack jack_lsp 2>/dev/null | grep -Fxq 'ardour:Master/audio_in 1'; then
  log "event=measurement-refuse reason=ardour-master-port-missing"
  exit 4
fi

pw-metadata -n settings 0 clock.force-rate 48000 >/dev/null
log "event=clock-force rate=48000 quantum=32 command='pw-metadata -n settings 0 clock.force-rate 48000; harness forces quantum 32'"

(
  for i in $(seq 1 35); do
    echo "=== sample $i $(date -u +%Y-%m-%dT%H:%M:%SZ) ==="
    timeout 3 pw-top -b -n 1 2>&1 || true
    sleep 2
  done
) > "$L/pwtop-during-measurement.txt" 2>&1 &
sampler=$!

cd "$H"
rm -f ardour32-results.txt ardour32-iod-32-*.log ardour32-xr-32-*.log ardour32-pwtop*-32-*.txt ardour32-hw-32-*.txt
set +e
PORT_IN='ardour:Master/audio_out 1' \
PORT_OUT='ardour:Master/audio_in 1' \
PW_FORCE=1 SIZES=32 RUNS=3 X60=0 \
  ./loopback.sh pw ardour32 2>&1 | tee "$L/measurement-command-transcript.txt"
rc=${PIPESTATUS[0]}
set -e
kill "$sampler" 2>/dev/null || true
wait "$sampler" 2>/dev/null || true
cp ardour32-results.txt "$L/measurement-results.txt" 2>/dev/null || true
cp ardour32-iod-32-*.log ardour32-xr-32-*.log "$L/" 2>/dev/null || true

log "event=measurement-complete rc=$rc results=ardour32-results.txt"
log "event=clock-restored force_quantum=$pre_fq force_rate=$pre_fr"
exit "$rc"

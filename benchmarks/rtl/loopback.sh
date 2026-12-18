#!/usr/bin/env bash
# Physical loopback round-trip latency + xrun counts with jack_iodelay.
# Cable: interface output 1 -> input 1. Logs land in the current directory.
# Usage: loopback.sh raw|pw [tag]
#   raw: jackd (JACK2) ALSA backend on $DEV, $NPER periods (default 2). Needs
#        JACK2's jackd (it conflicts with pipewire-jack) and PipeWire off the device.
#   pw:  PipeWire through pw-jack; PW_FORCE=1 (default) forces each quantum
#        with clock.force-quantum, PW_FORCE=0 leaves the quantum to the config.
# SIZES="32 64 128 256" (default): three 8 s runs and one 60 s xrun run each (X60=0 skips it).
# PCM=/proc/asound/card0/pcm0 (default): the interface's PCM, for the per-run hw_params snapshot.
# PORT_IN/PORT_OUT (default system:capture_1 / system:playback_1): the JACK ports
#   jack_iodelay's loop runs through. pw mode with multi-card air loops needs the
#   real node names (pw-jack exposes no system: alias).
# Build the xrun counter first: cc -O2 -o xrunc xrunc.c -ljack -lm
set -u
mode=${1:-raw}
tag=${2:-$mode}
case "$mode" in raw | pw) ;; *) printf 'usage: loopback.sh raw|pw [tag]\n' >&2; exit 2;; esac
if [ "$mode" = pw ] && [ "${PW_FORCE:-1}" = 1 ]; then
  trap 'pw-metadata -n settings 0 clock.force-quantum 0 > /dev/null' EXIT
fi
here=$(cd "$(dirname "$0")" && pwd)
out=$tag-results.txt
: > "$out"

start_engine() { # $1 bufsize $2 run
  if [ "$mode" = raw ]; then
    jackd -v -R -P 80 -d alsa -d "${DEV:-hw:0}" -r 48000 -p "$1" -n "${NPER:-2}" > "$tag-jackd-$1-$2.log" 2>&1 &
    jp=$!
    sleep 2.5
  else
    if [ "${PW_FORCE:-1}" = 1 ]; then pw-metadata -n settings 0 clock.force-quantum "$1" >/dev/null; fi
    jp=
    sleep 1
  fi
}

stop_engine() {
  # pw: wait past the 5 s suspend timeout so each run reopens the device fresh.
  if [ -n "$jp" ]; then kill "$jp"; wait "$jp" 2>/dev/null; sleep 1; else sleep 6; fi
}

run_client() { # $@ command
  if [ "$mode" = raw ]; then "$@"; else pw-jack "$@"; fi
}

pw_err() { # ERR column of the interface's two ALSA nodes
  timeout 5 pw-top -b -n 2 | grep -E 'alsa_(input|output)' | tail -2 | awk '{print $9}'
}

failed=0
measure() { # $1 bufsize $2 run $3 seconds
  start_engine "$1" "$2"
  if [ "$mode" = raw ]; then
    stdbuf -oL jack_iodelay > "$tag-iod-$1-$2.log" 2>&1 &
  else
    pw-jack stdbuf -oL jack_iodelay > "$tag-iod-$1-$2.log" 2>&1 &
  fi
  ip=$!
  sleep 1
  status=
  run_client jack_connect "${PORT_IN:-system:capture_1}" jack_delay:in > /dev/null 2>&1 || status+=CONNECT_IN_FAILED,
  run_client jack_connect jack_delay:out "${PORT_OUT:-system:playback_1}" > /dev/null 2>&1 || status+=CONNECT_OUT_FAILED,
  # Real ALSA period/buffer the engine opened, and PipeWire's per-node ERR count at start and end.
  (sleep 3; grep -H . "${PCM:-/proc/asound/card0/pcm0}"[pc]/sub0/{hw_params,status}) > "$tag-hw-$1-$2.txt" 2>&1 &
  if [ "$mode" = pw ]; then (sleep 2; pw_err > "$tag-pwtop0-$1-$2.txt") & fi
  run_client "$here/xrunc" "$3" > "$tag-xr-$1-$2.log" 2>&1 || status+=XRUNC_FAILED,
  if [ "$mode" = pw ]; then pw_err > "$tag-pwtop-$1-$2.txt"; fi
  kill "$ip"
  sleep 0.3
  stop_engine
  f="$tag-iod-$1-$2.log"
  lat=$(grep 'total roundtrip' "$f" | tail -1 | sed 's/^ *//')
  extra=$(grep -o 'extra loopback latency: [0-9]*' "$f" | tail -1)
  n=$(grep -c 'total roundtrip' "$f")
  distinct=$(grep 'total roundtrip' "$f" | awk '!seen[$1]++ {print $1}' | tr '\n' ' ')
  xr=$(grep -o 'xruns=[0-9]*' "$tag-xr-$1-$2.log")
  bs=$(grep -o 'bufsize=[0-9]*' "$tag-xr-$1-$2.log")
  hw=$(grep -h -e period_size -e buffer_size "$tag-hw-$1-$2.txt" | awk '{print $2}' | tr '\n' '/')
  err=$(paste -d- "$tag-pwtop-$1-$2.txt" "$tag-pwtop0-$1-$2.txt" 2>/dev/null | tr '\n' '/')
  [ -n "$lat" ] || status+=NO_READING,
  if [ -n "$status" ]; then failed=1; else status=ok; fi
  echo "$tag buf=$1 run=$2 secs=$3 $bs | $status | $lat | $extra | n=$n distinct=[$distinct] | $xr" \
    "pw_err_end-start=$err alsa_p/b_play/capt=$hw" | tee -a "$out"
}

sizes=${SIZES:-"32 64 128 256"}
for b in $sizes; do
  for r in $(seq "${RUNS:-3}"); do measure "$b" "$r" 8; done
  if [ "${X60:-1}" = 1 ]; then measure "$b" x60 60; fi
done
exit "$failed"

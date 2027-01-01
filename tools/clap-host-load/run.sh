#!/usr/bin/env bash
# run.sh HOST LAB OUT — load the prompt-to-CLAP plugin in one live DAW and
# measure it: HOST is reaper, ardour or bitwig, LAB the directory build.sh filled.
#
# Per HL_CONFIGS entry (default "48000:64 48000:128") the DAW is started fresh on
# a forced PipeWire clock and OUT/HOST-RATE-QUANTUM/ gets:
#   dry.json    997 Hz tone through the monitored track, no plugin
#   rtl/        daw_rtl.py round trip of that same track, 3 passes of 8 s
#   maps.txt    the DAW's process tree plus /proc/PID/maps rows proving the
#               plugin mapped inside that tree
#   wet.json    the same tone after inserting the plugin, 60 s
#   host.log    timestamped log written by the DAW-side script
# and OUT/HOST-RATE-QUANTUM.json holds the verdict: PASS needs the .clap mapped inside the
# DAW's tree, the tone alive, and the median wet - dry within 1 dB of the plugin's response at 997 Hz
# (EXPECT_DB, measured by clap_response below without any DAW).
#
# Needs a running PipeWire session with the loop sink from
# benchmarks/rtl/reaper/graph.sh, and an X display. Close other audio clients.
set -euo pipefail
HOST=${1:?usage: run.sh HOST LAB OUT}
LAB=${2:?usage: run.sh HOST LAB OUT}
OUT=${3:?usage: run.sh HOST LAB OUT}
HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$HERE/../.." && pwd)
WET_SECS=${WET_SECS:-60}
clap=$HOME/.clap/g20host.clap
stamp() { date -u +%Y-%m-%dT%H:%M:%SZ; }
die() { echo "run.sh: $*" >&2; exit 1; }
[ -f "$clap" ] || die "no $clap (run build.sh first)"

work=$(mktemp -d "$LAB/run-$HOST.XXXXXX")
export HL_STATE=$work/state HL_LOG=$work/host.log HL_PROJECT=$work/session.rpp
daw='' extra=''
descendants() { # PID -> every process below it
  local p
  for p in $(pgrep -P "$1"); do echo "$p"; descendants "$p"; done
}
# Only ever signal processes this script started: the DAW, everything below it
# (Bitwig's launcher does not forward signals and its audio engine and plugin
# hosts outlive it for a while) and the helper device.
stop_daw() {
  if [ -n "$daw" ]; then
    local p pids
    pids="$(descendants "$daw") $daw"
    # shellcheck disable=SC2086
    kill $pids 2>/dev/null || true
    wait "$daw" 2>/dev/null || true
    for p in $pids; do   # Bitwig's audio engine needs several seconds to leave the graph
      for _ in $(seq 1 60); do kill -0 "$p" 2>/dev/null || break; sleep 0.5; done
    done
  fi
  if [ -n "$extra" ]; then
    kill "$extra" 2>/dev/null || true
    wait "$extra" 2>/dev/null || true
  fi
  daw='' extra=''
}
cleanup() {
  stop_daw
  pw-metadata -n settings 0 clock.force-quantum 0 >/dev/null || true
  pw-metadata -n settings 0 clock.force-rate 0 >/dev/null || true
  pw-metadata -n settings 0 clock.quantum "$default_quantum" >/dev/null || true
}
default_quantum=$(pw-metadata -n settings | sed -n "s/.*key:'clock.quantum' value:'\([0-9]*\)'.*/\1/p" | tail -1)
default_quantum=${default_quantum:-1024}
trap cleanup EXIT

wait_log() { # PATTERN SECONDS
  for _ in $(seq 1 $(($2 * 5))); do
    grep -q -- "$1" "$HL_LOG" 2>/dev/null && return 0
    [ -z "$daw" ] || kill -0 "$daw" 2>/dev/null || break
    sleep 0.2
  done
  tail -20 "$HL_LOG" "$work/stdout.log" >&2 || true
  die "$HOST never logged '$1'"
}

start_ardour() {
  # The GUI scans plugins at startup; ardour9-lua only reads the scan cache, and
  # accepts it only when it is at least a full second newer than the module.
  local d=/usr/lib/ardour9
  touch -d '2 seconds ago' "$HOME/.vst3/g20host.vst3/Contents/$(uname -m)-linux/g20host.so"
  LD_LIBRARY_PATH=$d ARDOUR_DATA_PATH=/usr/share/ardour9 ARDOUR_CONFIG_PATH=/etc/ardour9 ARDOUR_DLL_PATH=$d \
    "$d/ardour-vst3-scanner" -f "$HOME/.vst3/g20host.vst3" >"$work/vst3-scan.log" 2>&1 || die "VST3 scan failed"
  stdbuf -oL ardour9-lua "$HERE/ardour.lua" "$work/session-$rate-$quantum" "$HL_STATE" >"$HL_LOG" 2>&1 &
  daw=$!
  in_port='ardour:AAAMeasure/audio_in 1' out_port='ardour:AAAMeasure/audio_out 1'
}

start_reaper() {
  printf '[audioconfig]\nmode=0\n[reaper]\nlinux_audio_mode=0\nlinux_audio_nch_in=2\nlinux_audio_nch_out=2\n' >"$work/reaper.ini"
  reaper -cfgfile "$work/reaper.ini" -newinst -nosplash -new "$HERE/reaper.lua" >"$work/stdout.log" 2>&1 &
  daw=$!
  in_port=REAPER:in1 out_port=REAPER:out1
}

start_bitwig() { . "$HERE/bitwig.sh"; }

case $HOST in
  ardour) version=$(ardour9 --version 2>/dev/null | sed -n 's/ (built.*//p') ;;
  reaper) version='' ;;   # logged by REAPER itself
  bitwig) version='' ;;
  *) die "unknown host $HOST" ;;
esac

expect=${EXPECT_DB:-$("$LAB/bin/clap_response" "$clap" 997)}
rc=0
for cfg in ${HL_CONFIGS:-48000:64 48000:128}; do
  rate=${cfg%:*} quantum=${cfg#*:}
  dest=$OUT/$HOST-$rate-$quantum
  mkdir -p "$dest/rtl"
  pw-metadata -n settings 0 clock.force-rate "$rate" >/dev/null
  pw-metadata -n settings 0 clock.force-quantum "$quantum" >/dev/null
  # Bitwig's PipeWire driver rewrites clock.force-quantum with its own block size,
  # and its "auto" block size is the default quantum, so move the default as well.
  pw-metadata -n settings 0 clock.quantum "$quantum" >/dev/null
  started=$(stamp)
  : >"$HL_LOG"
  echo dry >"$HL_STATE"
  start_"$HOST"
  wait_log READY 180
  wait_log "STATE.*dry" 10
  sleep 2
  # Measure one direct path: the track must not also reach the loop via a master bus.
  for ch in 1 2; do
    jack_disconnect "ardour:AAAMeasure/audio_out $ch" "ardour:Master/audio_in $ch" >/dev/null 2>&1 || true
  done
  jack_lsp -c >"$dest/ports.txt"

  "$LAB/bin/tone_probe" 5 "$in_port" "$out_port" >"$dest/dry.json"
  XRUNC=$LAB/bin/xrunc python3 "$ROOT/tools/pipe-audio/daw_rtl.py" --out "$dest/rtl" \
    --port-out 'Studio RTL loopback:playback_FL' --port-in 'Studio RTL loopback:monitor_FL' \
    --runs 3 --secs 8 "$HOST" | tee "$dest/rtl.txt" || true

  echo wet >"$HL_STATE"
  wait_log "STATE.*wet" 30
  sleep 1
  # Proof the mapping belongs to this DAW: declare the tree run.sh started, then look
  # for g20host.clap only inside it. A leftover engine from an earlier run must not be
  # able to make this run look loaded.
  tree=$( { echo "$daw"; descendants "$daw"; } | sort -nu | paste -sd, -)
  echo "# $(stamp) host=$HOST daw_pid=$daw tree=$tree" >"$dest/maps.txt"
  for p in ${tree//,/ }; do
    if grep -q g20host "/proc/$p/maps" 2>/dev/null; then
      echo "# $(stamp) pid=$p comm=$(cat "/proc/$p/comm" 2>/dev/null || echo gone)"
      grep g20host "/proc/$p/maps"
    fi
  done >>"$dest/maps.txt"
  "$LAB/bin/tone_probe" "$WET_SECS" "$in_port" "$out_port" >"$dest/wet.json"

  echo quit >"$HL_STATE"
  for _ in $(seq 1 25); do kill -0 "$daw" 2>/dev/null || break; sleep 0.2; done
  stop_daw
  cp "$HL_LOG" "$dest/host.log"
  [ ! -f "$work/vst3-scan.log" ] || cp "$work/vst3-scan.log" "$dest/"

  python3 "$HERE/verdict.py" --host "$HOST" --version "$version" --dir "$dest" --started "$started" \
    --rate "$rate" --quantum "$quantum" \
    --expect-db "$expect" --clap "$clap" >"$OUT/$HOST-$rate-$quantum.json" || rc=1
  cat "$OUT/$HOST-$rate-$quantum.json"
done
exit "$rc"

#!/usr/bin/env bash
# REAPER round-trip latency + xrun counts through a PipeWire loop, with a standalone
# JACK client (vloop) as the reference for what the loop itself costs. REAPER runs
# headless (benchmarks/rtl/reaper/headless-setup.sh) and is driven by
# benchmarks/rtl/reaper/rtl.lua; its probe is benchmarks/rtl/reaper/omarchy_rtl_probe.
# Logs land in the current directory.
# Usage: reaper_rtl.sh [tag]
#   SIZES="32 64 128 256 512 1024" (default): per size, three 8 s runs and one 60 s
#     xrun run (X60=0 skips it) for vloop and then REAPER.
#   PW_FORCE=1 (default) forces each size with clock.force-quantum; PW_FORCE=0
#     leaves the quantum to the PipeWire config (default or a drop-in).
#   PIPEWIRE_RUNTIME_DIR (default: the user's instance) selects the PipeWire to use.
#   LOOP_SINK (default omarchy_studio_bus_rtl_loop): a null sink made by graph.sh whose
#     playback ports feed its own monitor; the loop is client out -> sink playback ->
#     sink monitor -> client in. For a physical cable set PORT_IN/PORT_IN2/PORT_OUT/
#     PORT_OUT2 to the interface's capture and playback ports instead.
#   REAPER_DIR (default $PWD/reaper-headless/reaper_linux_<arch>/REAPER): the directory
#     holding the reaper binary that headless-setup.sh prepared.
#   VLOOP, XRUNC (default $PWD/vloop, $PWD/xrunc): built by headless-setup.sh.
#   RUNS=3, SECS=8, X60SECS=60.
# With PW_FORCE=1 (the default) the harness forces each size on the instance
# PIPEWIRE_RUNTIME_DIR points at and, on exit, resets clock.force-quantum to 0 there,
# clearing any force that was set before it started; use a private instance (graph.sh up)
# unless that is what you want. A PW_FORCE=0 run installs no trap and resets nothing.
# Result line per run:
#   <client> buf=N run=R secs=S quantum=Q bsize=B srate=SR | status | rtl_last= rtl_min= rtl_max= hits= miss= | xruns= xrunc= pw_err= links=
#   quantum is what the graph was asked to run and bsize what the client got; xruns is
#   the client's own JACK xrun callback (REAPER exposes none), xrunc the count of the
#   separate xrunc client beside the 60 s run, pw_err the summed pw-top ERR increases
#   over the run. status is ok when a reading exists, min equals max, at most the one
#   burst sent before the loop was wired had no reading, and all four links held.
# Usage: reaper_rtl.sh summarize <tag-results.txt>   prints the table for the receipt.
set -u
if [ "${1:-}" = summarize ]; then
  exec awk -f "$(cd "$(dirname "$0")" && pwd)/reaper/summarize.awk" "${2:?results file}"
fi

tag=${1:-reaper}
here=$(cd "$(dirname "$0")" && pwd)
: "${PIPEWIRE_RUNTIME_DIR:=/run/user/$(id -u)}"
export PIPEWIRE_RUNTIME_DIR
sink=${LOOP_SINK:-omarchy_studio_bus_rtl_loop}
case $(uname -m) in aarch64 | arm64) reaper_arch=aarch64 ;; *) reaper_arch=x86_64 ;; esac
reaper_dir=${REAPER_DIR:-$PWD/reaper-headless/reaper_linux_$reaper_arch/REAPER}
vloop=${VLOOP:-$PWD/vloop}
xrunc=${XRUNC:-$PWD/xrunc}
port_in=${PORT_IN:-$sink:monitor_FL}
port_in2=${PORT_IN2:-$sink:monitor_FR}
port_out=${PORT_OUT:-$sink:playback_FL}
port_out2=${PORT_OUT2:-$sink:playback_FR}
out=$tag-results.txt
failed=0

if [ "${PW_FORCE:-1}" = 1 ]; then
  trap 'pw-metadata -n settings 0 clock.force-quantum 0 > /dev/null' EXIT
fi

# pw-top's ERR column is cumulative only since a node's last reconfiguration (a quantum
# change or a new client resets it), so the harness samples pw-top once a second for the
# whole run and sums the per-node increases: reset-proof, never negative.
pw_top_start() { # $1 seconds $2 file
  timeout $(( $1 + 8 )) pw-top -b -n $(( $1 + 2 )) > "$2" 2>&1 &
}
pw_err_sum() { # $1 file: the sample blocks after the first configuration block
  awk '/^S +ID/ {blk++; next} blk >= 2 && $9 ~ /^[0-9]+$/ && $10 !~ /Driver/ {
    name = $NF; if (name in prev && $9 > prev[name]) s += $9 - prev[name]; prev[name] = $9
  } END { print s + 0 }' "$1"
}

quantum_now() { # what the graph is asked to run: the forced quantum, else the configured one.
  # The client's bsize in the RESULT line is what it actually got.
  local forced
  forced=$(pw-metadata -n settings | sed -n "s/.*key:'clock\.force-quantum' value:'\([0-9]*\)'.*/\1/p" | tail -1)
  if [ -n "$forced" ] && [ "$forced" != 0 ]; then echo "$forced"; return; fi
  pw-metadata -n settings | sed -n "s/.*key:'clock\.quantum' value:'\([0-9]*\)'.*/\1/p" | tail -1
}

wait_for() { # $1 file $2 extended regex $3 polls; REAPER_RTL_POLL (0.25 s) shortens them in tests
  local i
  for i in $(seq 1 "$3"); do
    grep -q -E "$2" "$1" 2>/dev/null && return 0
    sleep "${REAPER_RTL_POLL:-0.25}"
  done
  return 1
}

jack_name() { case $1 in reaper) echo REAPER ;; *) echo "$1" ;; esac; } # REAPER's JACK client name

wire() { # $1 client: out1/out2 -> sink playback, sink monitor -> in1/in2
  local j; j=$(jack_name "$1")
  pw-link "$j:out1" "$port_out" > /dev/null 2>&1 && \
  pw-link "$j:out2" "$port_out2" > /dev/null 2>&1 && \
  pw-link "$port_in" "$j:in1" > /dev/null 2>&1 && \
  pw-link "$port_in2" "$j:in2" > /dev/null 2>&1
}

links() { # the client's ports that carry a link; pw-link -l lists each once at column 0
  local j; j=$(jack_name "$1")
  pw-link -l 2>/dev/null | grep -c -E "^$j:(out|in)[12]$"
}

measure() { # $1 client $2 bufsize $3 run $4 seconds
  local client=$1 b=$2 run=$3 secs=$4 log=$tag-$1-$2-$3.log status= q
  local l= mn= mx= h= ms= xr= xrc= err= lk= bsize= srate= pid= xrpid= pwtop= lk2=
  rm -f "$log"
  if [ "${PW_FORCE:-1}" = 1 ]; then pw-metadata -n settings 0 clock.force-quantum "$b" > /dev/null 2>&1; fi
  q=$(quantum_now)
  if [ "$client" = vloop ]; then
    pw-jack "$vloop" "$secs" > "$log" 2>&1 &
  else
    RTL_LOG="$PWD/$log" RTL_SECS="$secs" pw-jack "$reaper_dir/reaper" -nosplash -ignoreerrors -new \
      "$here/reaper/rtl.lua" > "$tag-reaper-stdout-$2-$3.log" 2>&1 &
  fi
  pid=$!
  wait_for "$log" '^READY' 120 || status+=NO_READY,
  wire "$client" || status+=WIRE_FAILED,
  sleep 0.5
  lk=$(links "$client") # 4 links while the client is alive; vloop exits by itself
  pwtop=$tag-pwtop-$client-$2-$3.txt
  pw_top_start "$secs" "$pwtop"
  if [ "$run" = x60 ]; then pw-jack "$xrunc" "$secs" > "$tag-xrunc-$client-$2.log" 2>&1 & xrpid=$!; fi
  wait_for "$log" '^(DONE|RESULT)' $((secs * 4 + 40))
  if [ "$client" = reaper ]; then # still running after DONE: links must have survived the run
    lk2=$(links "$client"); [ "$lk2" -lt "$lk" ] && lk=$lk2
  fi
  kill "$pid" 2>/dev/null; wait "$pid" 2>/dev/null
  if [ -n "$xrpid" ]; then wait "$xrpid" 2>/dev/null; fi # xrunc starts after the client, so it ends after DONE
  wait 2>/dev/null # and the pw-top sampler ends with its own timeout
  err=$(pw_err_sum "$pwtop")
  if [ "$client" = vloop ]; then
    read -r l mn mx h ms < <(sed -n 's/^RESULT .*last=\([0-9]*\) min=\([0-9]*\) max=\([0-9]*\) hits=\([0-9]*\) miss=\([0-9]*\).*/\1 \2 \3 \4 \5/p' "$log" | tail -1)
    bsize=$(sed -n 's/^RESULT .*bufsize=\([0-9]*\).*/\1/p' "$log" | tail -1)
    srate=$(sed -n 's/^RESULT srate=\([0-9]*\).*/\1/p' "$log" | tail -1)
    xr=$(sed -n 's/^RESULT .*xruns=\([0-9]*\).*/\1/p' "$log" | tail -1)
  else
    read -r bsize srate l mn mx h ms < <(sed -n 's/^RESULT bsize=\([0-9]*\) srate=\([0-9]*\) last=\([0-9]*\) min=\([0-9]*\) max=\([0-9]*\) hits=\([0-9]*\) miss=\([0-9]*\).*/\1 \2 \3 \4 \5 \6 \7/p' "$log" | tail -1)
  fi
  if [ -n "$xrpid" ]; then xrc=$(sed -n 's/^xruns=\([0-9]*\) in .*/\1/p' "$tag-xrunc-$client-$2.log" | tail -1); fi
  [ -n "$l" ] && [ "$l" != 0 ] || status+=NO_READING,
  [ -n "$mn" ] && [ "$mn" = "$mx" ] || status+=UNSTABLE,
  [ -n "$ms" ] && [ "$ms" -le 1 ] || status+=MISSES,
  [ "$lk" = 4 ] || status+=LINKS,
  if [ "$run" = x60 ] && [ -z "$xrc" ]; then status+=XRUNC_FAILED,; fi
  if [ -n "$status" ]; then failed=1; else status=ok; fi
  echo "$client buf=$b run=$run secs=$secs quantum=${q:-NA} bsize=${bsize:-NA} srate=${srate:-NA} | $status | rtl_last=${l:-NA} rtl_min=${mn:-NA} rtl_max=${mx:-NA} hits=${h:-NA} miss=${ms:-NA} | xruns=${xr:-NA} xrunc=${xrc:-NA} pw_err=$err links=$lk" | tee -a "$out"
}

: > "$out"
for b in ${SIZES:-"32 64 128 256 512 1024"}; do
  for client in vloop reaper; do
    for r in $(seq "${RUNS:-3}"); do measure "$client" "$b" "$r" "${SECS:-8}"; done
    if [ "${X60:-1}" = 1 ]; then measure "$client" "$b" x60 "${X60SECS:-60}"; fi
  done
done
exit "$failed"

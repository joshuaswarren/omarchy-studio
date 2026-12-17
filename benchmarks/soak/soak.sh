#!/usr/bin/env bash
# 10-minute audio + on-device-AI soak harness (issue #2 / gate A3).
#
#   soak.sh run [seconds] [tag]
#     Captures the ALSA nodes' pw-top ERR totals, starts an AI-side load
#     under studio-ai.slice and an audio stream under audio-rt.slice,
#     re-samples ERR at the end, and prints the deltas. Gate A3.2 passes
#     only when the JACK xrun callback count AND the ERR delta are zero.
#   soak.sh check START_FILE END_FILE
#     ERR delta between two pw-top snapshots; PASS/FAIL line.
#
# Run options (env):
#   AUDIO_LOAD_CMD  default: $here/../rtl/xrunc <secs> under pw-jack inside
#                  audio-rt.slice when systemd-run exists; builds xrunc on
#                  demand (cc -O2 -ljack -lm).
#   AI_LOAD_CMD     default: stress-ng --cpu <n> under studio-ai.slice.
#   PW_TOP          default: pw-top -b -n 2.
#   OMARCHY_STUDIO_NOEXEC=1 prints the load commands instead of running
#   them (used by the headless tests and dry runs).
set -u

die() { printf 'soak.sh: %s\n' "$*" >&2; exit 1; }
here=$(cd "$(dirname "$0")" && pwd)
NOEXEC=${OMARCHY_STUDIO_NOEXEC:-}
PW_TOP=${PW_TOP:-pw-top -b -n 2}

# err_total <file>: cumulative ERR summed over the LAST snapshot row per
# numeric node ID — the same rule as the Waybar status script: pw-top -b -n 2
# emits two snapshots, so each ID's last row is the current total.
err_total() {
  awk 'NF >= 10 && $2 ~ /^[0-9]+$/ { last[$2] = $9 } END {
    for (id in last) total += last[id]; print total + 0 }' "$1"
}

# alsa_err <file>: ERR totals for the interface's ALSA nodes only.
alsa_err() {
  awk '/alsa_(input|output)/ && $2 ~ /^[0-9]+$/ { last[$2] = $9 } END {
    for (id in last) total += last[id]; print total + 0 }' "$1"
}

# alsa_nodes <file>: how many ALSA node rows were observed.
alsa_nodes() {
  awk '/alsa_(input|output)/ && $2 ~ /^[0-9]+$/ { last[$2] = 1 } END {
    print length(last) + 0 }' "$1"
}

cmd_check() {
  [ -f "${1:-}" ] && [ -f "${2:-}" ] || die "check needs two pw-top snapshot files"
  # A delta over zero observed ALSA nodes proves nothing — the interface
  # may never have come up. Require nodes on both snapshots.
  na=$(alsa_nodes "$1"); nb=$(alsa_nodes "$2")
  if [ "$na" -eq 0 ] || [ "$nb" -eq 0 ]; then
    printf 'FAIL alsa_nodes start=%s end=%s (no interface nodes observed)\n' "$na" "$nb"
    exit 1
  fi
  a=$(alsa_err "$1"); b=$(alsa_err "$2")
  delta=$((b - a))
  if [ "$delta" -lt 0 ]; then
    printf 'FAIL err_start=%s err_end=%s delta=%s (counters reset mid-run)\n' "$a" "$b" "$delta"
    exit 1
  fi
  if [ "$delta" -gt 0 ]; then
    printf 'FAIL err_start=%s err_end=%s delta=%s\n' "$a" "$b" "$delta"
    exit 1
  fi
  printf 'PASS err_start=%s err_end=%s delta=0\n' "$a" "$b"
}

snapshot() { # $1=outfile
  if [ -n "$NOEXEC" ]; then
    printf '[noexec] %s > %s\n' "$PW_TOP" "$1" >&2
    : > "$1"
  else
    timeout 10 $PW_TOP > "$1" 2>/dev/null || die "pw-top failed — PipeWire unreachable"
  fi
}

cmd_run() {
  secs=${1:-600}
  tag=${2:-soak}
  start=$tag-pwtop-start.txt
  end=$tag-pwtop-end.txt

  snapshot "$start"

  audio_cmd=${AUDIO_LOAD_CMD:-}
  if [ -z "$audio_cmd" ]; then
    xrunc=$here/../rtl/xrunc
    if [ ! -x "$xrunc" ] && [ -z "$NOEXEC" ]; then
      cc -O2 -o "$xrunc" "$here/../rtl/xrunc.c" -ljack -lm || die "cannot build xrunc"
    fi
    if command -v systemd-run > /dev/null; then
      audio_cmd="systemd-run --slice=audio-rt.slice --unit=studio-audio-soak --scope pw-jack $xrunc $secs"
    else
      audio_cmd="pw-jack $xrunc $secs"
    fi
  fi
  ai_cmd=${AI_LOAD_CMD:-}
  if [ -z "$ai_cmd" ]; then
    if command -v systemd-run > /dev/null; then
      ai_cmd="systemd-run --slice=studio-ai.slice --unit=studio-ai-soak stress-ng --cpu 0 --timeout ${secs}s"
    else
      ai_cmd="stress-ng --cpu 0 --timeout ${secs}s"
    fi
  fi

  printf 'soak: %ss audio_load=[%s] ai_load=[%s]\n' "$secs" "$audio_cmd" "$ai_cmd"
  if [ -n "$NOEXEC" ]; then
    printf '[noexec] %s\n' "$audio_cmd" >&2
    printf '[noexec] %s\n' "$ai_cmd" >&2
  else
    $ai_cmd > "$tag-ai.log" 2>&1 &
    ai_pid=$!
    sleep 2
    $audio_cmd > "$tag-audio.log" 2>&1
    audio_rc=$?
    wait "$ai_pid" 2>/dev/null; ai_rc=$?
  fi

  snapshot "$end"
  if [ -n "$NOEXEC" ]; then
    printf 'noexec: gate not evaluated (dry run, no live pw-top data)\n'
    return 0
  fi
  (cmd_check "$start" "$end") # a subshell: cmd_check exits, and the summary below must still print
  check_rc=$?

  xr=$(grep -o 'xruns=[0-9]*' "$tag-audio.log" | tail -1 || true)
  ok=1
  [ "$check_rc" -eq 0 ] || { printf 'FAIL ERR delta non-zero\n' >&2; ok=0; }
  [ "${audio_rc:-0}" -eq 0 ] || { printf 'FAIL audio load exited %s\n' "$audio_rc" >&2; ok=0; }
  [ "${ai_rc:-0}" -eq 0 ] || { printf 'FAIL AI load exited %s\n' "$ai_rc" >&2; ok=0; }
  if [ -z "$xr" ]; then
    printf 'FAIL no xruns= line in %s — the audio measurement never ran\n' "$tag-audio.log" >&2
    ok=0
  elif [ "$xr" != "xruns=0" ]; then
    printf 'FAIL %s\n' "$xr" >&2
    ok=0
  fi
  printf 'soak %ss: %s audio_rc=%s ai_rc=%s\n' "$secs" "${xr:-none}" "${audio_rc:-0}" "${ai_rc:-0}"
  [ "$ok" -eq 1 ] && printf 'PASS\n' || printf 'FAIL\n'
  [ "$ok" -eq 1 ]
}

case "${1:-}" in
  run) shift; cmd_run "$@";;
  check) shift; cmd_check "$@";;
  *) printf 'usage: soak.sh run [seconds] [tag] | check START_FILE END_FILE\n' >&2; exit 2;;
esac

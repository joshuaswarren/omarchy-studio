#!/usr/bin/env bash
# vloop (benchmarks/rtl/reaper/vloop.c) is the standalone JACK client that measures a loop's
# round-trip latency next to REAPER. It is built here against a scripted fake JACK
# (tests/fixtures/jack), so what it does is checked without a JACK server: the calls it
# makes, the lines it prints, its exit codes, its arguments, and the latency it reports
# for loops of known length. VLOOP_SRC=<file> builds another copy of the source.
set -u
cd "$(dirname "$0")/.." || exit 1
SRC=${VLOOP_SRC:-$PWD/benchmarks/rtl/reaper/vloop.c}
FIX=$PWD/tests/fixtures/jack

if ! command -v cc > /dev/null; then
  echo "test_vloop: SKIPPED (needs cc)"
  exit 0
fi

TD=$(mktemp -d "${TMPDIR:-/tmp}/vloop-test.XXXXXX")
trap 'rm -rf "$TD"' EXIT
pass=0
fail=0

eq() { # name want got
  if [ "$2" = "$3" ]; then pass=$((pass + 1)); else
    fail=$((fail + 1)); printf 'FAIL %s\n  want: %s\n  got:  %s\n' "$1" "$2" "$3" >&2; fi
}
has() { # name substring text
  if printf '%s' "$3" | grep -qF -- "$2"; then pass=$((pass + 1)); else
    fail=$((fail + 1)); printf 'FAIL %s\n  wanted substring: %s\n  got: %s\n' "$1" "$2" "$3" >&2; fi
}
lacks() { # name substring text
  if printf '%s' "$3" | grep -qF -- "$2"; then
    fail=$((fail + 1)); printf 'FAIL %s\n  forbidden substring: %s\n  got: %s\n' "$1" "$2" "$3" >&2
  else pass=$((pass + 1)); fi
}
result() { printf '%s\n' "$1" | grep '^RESULT' | tail -1; }

if ! cc -O2 -Wall -Wextra -Werror -I"$FIX" -o "$TD/vloop" "$SRC" "$FIX/fakejack.c" -lm 2> "$TD/cc.err"; then
  printf 'FAIL vloop builds warning-free against the fake JACK\n%s\n' "$(cat "$TD/cc.err")" >&2
  exit 1
fi
pass=$((pass + 1))

LOG=$TD/jack.log
DUMP=$TD/dump.txt
export FAKE_JACK_LOG=$LOG FAKE_JACK_DUMP=$DUMP

run() { # args for vloop; sets out, err, rc, calls; env FAKE_* comes from the caller
  : > "$LOG"
  out=$(timeout "${TMO:-8}" "$TD/vloop" "$@" 2> "$TD/err")
  rc=$?
  err=$(cat "$TD/err")
  calls=$(cat "$LOG")
}

# ---- a normal run -----------------------------------------------------------------------
run 1
eq "run: exits 0" 0 "$rc"
eq "run: READY with the server's rate and period comes first, then one line a second, then RESULT" \
"READY srate=48000 bufsize=64
t=0.0 last=0 min=65536 max=0 hits=0 miss=0 xruns=0 bufsize=64 inpeak=0.000
RESULT srate=48000 bufsize=64 last=0 min=65536 max=0 hits=0 miss=0 xruns=0 inpeak=0.000" "$out"
eq "run: prints nothing on stderr" "" "$err"
eq "run: the call order (ports first, so the harness can wire them, then callbacks)" "open vloop options=0
port out1 type=[32 bit float mono audio] flags=2 buffer_size=0
port out2 type=[32 bit float mono audio] flags=2 buffer_size=0
port in1 type=[32 bit float mono audio] flags=1 buffer_size=0
port in2 type=[32 bit float mono audio] flags=1 buffer_size=0
set_process_callback
set_xrun_callback
activate
deactivate
close" "$calls"
eq "run: without a loop the first burst is sent (16 frames) and nothing comes back (inpeak 0.000 above)" "16" "$(awk '$1 != 0 || $2 != 0' "$DUMP" | wc -l)"

# ---- the latency of a known loop --------------------------------------------------------
FAKE_JACK_CYCLES=1500 FAKE_JACK_LOOP_DELAY=128 run 0.2
eq "loop 128 frames (two periods): reported exactly, every burst" \
  "RESULT srate=48000 bufsize=64 last=128 min=128 max=128 hits=2 miss=0 xruns=0 inpeak=0.500" "$(result "$out")"
FAKE_JACK_CYCLES=1500 FAKE_JACK_LOOP_DELAY=1023 run 0.2
eq "loop 1023 frames (not period aligned): reported exactly" \
  "RESULT srate=48000 bufsize=64 last=1023 min=1023 max=1023 hits=2 miss=0 xruns=0 inpeak=0.500" "$(result "$out")"
FAKE_JACK_CYCLES=600 FAKE_JACK_BUFSIZE=128 FAKE_JACK_LOOP_DELAY=1024 run 0.2
has "loop 1024 frames at a 128 period: bufsize follows the server" "RESULT srate=48000 bufsize=128 last=1024 min=1024 max=1024" "$(result "$out")"
FAKE_JACK_CYCLES=345 FAKE_JACK_BUFSIZE=128 FAKE_JACK_RATE=44100 FAKE_JACK_LOOP_DELAY=256 run 0.2
has "loop 256 frames at 44.1 kHz: the burst interval follows the server rate" "RESULT srate=44100 bufsize=128 last=256 min=256 max=256 hits=1 miss=0" "$(result "$out")"
FAKE_JACK_CYCLES=1500 FAKE_JACK_LOOP_DELAY=128 run 0.2 0.01
has "argument: a 10 ms burst interval gives 200 returns in 96000 frames" "last=128 min=128 max=128 hits=200 miss=0" "$(result "$out")"
FAKE_JACK_CYCLES=48001 FAKE_JACK_BUFSIZE=1 FAKE_JACK_LOOP_DELAY=5 run 0.2
has "a return 5 frames later is under the 16-frame floor: ignored, the burst counts as missed" \
  "last=0 min=65536 max=0 hits=0 miss=1" "$(result "$out")"
FAKE_JACK_CYCLES=48001 FAKE_JACK_BUFSIZE=1 FAKE_JACK_LOOP_DELAY=16 run 0.2
has "a return exactly 16 frames later is the first accepted" "last=16 min=16 max=16 hits=1 miss=0" "$(result "$out")"
FAKE_JACK_CYCLES=48001 FAKE_JACK_BUFSIZE=1 FAKE_JACK_LOOP_DELAY=8 run 0.2
has "a loop faster than one period is delivered; 8 frames is still under the floor" \
  "last=0 min=65536 max=0 hits=0 miss=1" "$(result "$out")"

# ---- the burst in the ports: 16 samples of 0.5, both channels, no feedback -----------------
FAKE_JACK_CYCLES=1500 FAKE_JACK_LOOP_DELAY=128 run 0.2
eq "burst: the first 16 frames are 0.5 (no bad frames) and the 17th is 0" "0 0 0" "$(awk 'NR <= 16 && ($1 != 0.5 || $2 != 0.5) {bad16++} NR == 17 {print $1 + 0, $2 + 0} END {print bad16 + 0}' "$DUMP" | tr '\n' ' ' | sed 's/ $//')"
eq "burst: a return never becomes a new burst (two bursts of 16 frames in 96000)" "32 0" \
  "$(awk '{ if ($1 != 0 || $2 != 0) nz++; if ($1 != $2) asym++ } END { print nz + 0, asym + 0 }' "$DUMP")"
eq "burst: every other frame is digital zero" "95968" "$(awk '$1 == 0 && $2 == 0' "$DUMP" | wc -l)"

# ---- xruns ---------------------------------------------------------------------------------
FAKE_JACK_XRUNS=3 FAKE_JACK_CYCLES=4 run 0.2
has "xruns: the count is in the RESULT line" "xruns=3" "$(result "$out")"
eq "xruns: counting does not fail the run" 0 "$rc"

# ---- arguments ----------------------------------------------------------------------------
for bad in 0 -5 abc 1x "" 99999999999; do
  run "$bad"
  eq "seconds '$bad': exits 2" 2 "$rc"
  has "seconds '$bad': prints the usage" "usage:" "$err"
  eq "seconds '$bad': opens no JACK client" "" "$calls"
  eq "seconds '$bad': prints nothing on stdout" "" "$out"
done
for bad in 0 -2 x; do
  run 0.2 "$bad"
  eq "interval '$bad': exits 2" 2 "$rc"
  has "interval '$bad': prints the usage" "usage:" "$err"
  eq "interval '$bad': opens no JACK client" "" "$calls"
done
FAKE_JACK_CYCLES=1500 run 0.2
has "interval: omitted means one second: a burst with no return times out after 48000 frames" \
  "last=0 min=65536 max=0 hits=0 miss=1" "$(result "$out")"

# ---- failures -----------------------------------------------------------------------------
FAKE_JACK_OPEN_FAIL=1 run 0.2
eq "no server: exits 1" 1 "$rc"
has "no server: says so" "jack_client_open failed" "$err"
eq "no server: prints nothing on stdout" "" "$out"
eq "no server: stops after the open" "open vloop options=0" "$calls"
has "no server: JACK is never asked to start a server" "options=0" "$calls"

for n in 1 2 3 4; do
  FAKE_JACK_REG_FAIL=$n run 0.2
  eq "port $n fails to register: exits 1" 1 "$rc"
  has "port $n fails to register: says so" "port registration failed" "$err"
  lacks "port $n fails to register: never activates" "activate" "$calls"
  eq "port $n fails to register: prints no RESULT" "" "$(result "$out")"
done

FAKE_JACK_ACTIVATE_FAIL=1 run 0.2
eq "activate fails: exits 1" 1 "$rc"
has "activate fails: says so" "jack_activate failed" "$err"
lacks "activate fails: no deactivate" "deactivate" "$calls"
eq "activate fails: prints no RESULT" "" "$(result "$out")"

printf 'test_vloop: %s passed, %s failed\n' "$pass" "$fail"
[ "$fail" -eq 0 ]

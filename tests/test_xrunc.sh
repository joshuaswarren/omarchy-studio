#!/usr/bin/env bash
# xrunc (benchmarks/rtl/xrunc.c) is the JACK client that counts xruns for gates A2.3 and A3.2.
# It is built here against a scripted fake JACK (tests/fixtures/jack), so what it does is checked
# without a JACK server: the calls it makes, the lines it prints, its exit codes, how it treats its
# argument, and the sine it writes into its ports.
# XRUNC_SRC=<file> builds another copy of the source (the mutation run uses it).
set -u
cd "$(dirname "$0")/.." || exit 1
SRC=${XRUNC_SRC:-$PWD/benchmarks/rtl/xrunc.c}
FIX=$PWD/tests/fixtures/jack

if ! command -v cc > /dev/null; then
  echo "test_xrunc: SKIPPED (needs cc)"
  exit 0
fi

TD=$(mktemp -d "${TMPDIR:-/tmp}/xrunc-test.XXXXXX")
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

if ! cc -O2 -Wall -Wextra -Werror -I"$FIX" -o "$TD/xrunc" "$SRC" "$FIX/fakejack.c" -lm 2> "$TD/cc.err"; then
  printf 'FAIL xrunc builds warning-free against the fake JACK\n%s\n' "$(cat "$TD/cc.err")" >&2
  exit 1
fi
pass=$((pass + 1))

LOG=$TD/jack.log
DUMP=$TD/dump.txt
export FAKE_JACK_LOG=$LOG FAKE_JACK_DUMP=$DUMP

run() { # args for xrunc; sets out, err, rc; env FAKE_* comes from the caller
  : > "$LOG"
  out=$(timeout "${TMO:-8}" "$TD/xrunc" "$@" 2> "$TD/err")
  rc=$?
  err=$(cat "$TD/err")
  calls=$(cat "$LOG")
}

# ---- a normal run ---------------------------------------------------------------------
start=$(date +%s.%N)
run 2
end=$(date +%s.%N)
eq "run: exits 0" 0 "$rc"
eq "run: prints the period and rate, then the count" "bufsize=64 rate=48000
xruns=0 in 2 s" "$out"
eq "run: prints nothing on stderr" "" "$err"
eq "run: the measurement lasts the requested time" 1 "$(awk -v a="$start" -v b="$end" 'BEGIN { d = b - a; print (d >= 1.95 && d < 3.5) }')"
eq "run: the call order" "open xrunc options=1
set_xrun_callback
set_process_callback
port out_l type=[32 bit float mono audio] flags=2 buffer_size=0
port out_r type=[32 bit float mono audio] flags=2 buffer_size=0
activate
connect xrunc:out_l system:playback_1
connect xrunc:out_r system:playback_2
close" "$calls"

# ---- counting ---------------------------------------------------------------------------
FAKE_JACK_XRUNS=3 run 1
eq "xruns: the count is printed" "xruns=3 in 1 s" "$(printf '%s\n' "$out" | tail -1)"
eq "xruns: counting does not fail the run" 0 "$rc"
FAKE_JACK_XRUNS=250 run 1
eq "xruns: a large count is exact" "xruns=250 in 1 s" "$(printf '%s\n' "$out" | tail -1)"

# ---- the server's period and rate -------------------------------------------------------
FAKE_JACK_BUFSIZE=128 FAKE_JACK_RATE=44100 run 1
eq "server: the header carries the period and rate in use" "bufsize=128 rate=44100" "$(printf '%s\n' "$out" | head -1)"

# ---- argument ---------------------------------------------------------------------------
run 2
eq "arg: the requested seconds are printed" "xruns=0 in 2 s" "$(printf '%s\n' "$out" | tail -1)"
TMO=8 run
eq "arg: no argument means 60 s: still running after the timeout" 124 "$rc"
lacks "arg: and no summary was printed" "xruns=" "$out"
has "arg: the header was printed before the wait" "bufsize=64 rate=48000" "$out"
for bad in 0 -5 abc 1x "" 99999999999; do
  run "$bad"
  eq "arg '$bad': exits 2" 2 "$rc"
  has "arg '$bad': prints the usage" "usage: xrunc [seconds]" "$err"
  eq "arg '$bad': opens no JACK client" "" "$calls"
  eq "arg '$bad': prints no count on stdout" "" "$out"
done

# ---- failures ---------------------------------------------------------------------------
FAKE_JACK_OPEN_FAIL=1 run 1
eq "no server: exits 1" 1 "$rc"
has "no server: says so" "no jack server" "$err"
eq "no server: prints nothing on stdout" "" "$out"
eq "no server: stops after the open" "open xrunc options=1" "$calls"
has "no server: JACK is never asked to start a server" "options=1" "$calls"

FAKE_JACK_REG_FAIL=1 run 1
eq "port 1 fails: exits 1" 1 "$rc"
has "port 1 fails: says so" "port registration failed" "$err"
lacks "port 1 fails: never activates" "activate" "$calls"
eq "port 1 fails: prints no count" "" "$out"
FAKE_JACK_REG_FAIL=2 run 1
eq "port 2 fails: exits 1" 1 "$rc"
has "port 2 fails: says so" "port registration failed" "$err"
lacks "port 2 fails: never activates" "activate" "$calls"

FAKE_JACK_ACTIVATE_FAIL=1 run 1
eq "activate fails: exits 1" 1 "$rc"
has "activate fails: says so" "jack_activate failed" "$err"
lacks "activate fails: no connect" "connect" "$calls"
eq "activate fails: prints no count" "" "$out"

FAKE_JACK_CONNECT_RC=1 run 1
eq "connect fails (no playback ports): the run still counts" "xruns=0 in 1 s" "$(printf '%s\n' "$out" | tail -1)"
eq "connect fails: and exits 0" 0 "$rc"
FAKE_JACK_CONNECT_RC=1 run 1
has "connect fails: both connects were still tried" "connect xrunc:out_r system:playback_2" "$calls"

# ---- the sine in the ports --------------------------------------------------------------
cat > "$TD/sine.awk" << 'EOF'
BEGIN { pi = 3.14159265358979323846; n = 0; bad = 0; asym = 0; pk = 0 }
{
  l = $1; r = $2
  if (l != r) asym++
  e = l - 0.005 * sin(2 * pi * 440 * n / rate)
  if (e < 0) e = -e
  if (e > 1e-7) bad++
  a = l < 0 ? -l : l
  if (a > pk) pk = a
  n++
}
END { printf "frames=%d off_reference=%d channels_differ=%d peak_ok=%d\n", n, bad, asym, (pk > 0.00499 && pk <= 0.0050001) }
EOF
FAKE_JACK_CYCLES=750 run 1
eq "sine 48k/64: every frame is 0.005*sin(2*pi*440*n/rate), phase kept across cycles" \
  "frames=48000 off_reference=0 channels_differ=0 peak_ok=1" "$(awk -v rate=48000 -f "$TD/sine.awk" "$DUMP")"
FAKE_JACK_CYCLES=345 FAKE_JACK_BUFSIZE=128 FAKE_JACK_RATE=44100 run 1
eq "sine 44.1k/128: the step follows the server rate" \
  "frames=44160 off_reference=0 channels_differ=0 peak_ok=1" "$(awk -v rate=44100 -f "$TD/sine.awk" "$DUMP")"
FAKE_JACK_CYCLES=1 FAKE_JACK_BUFSIZE=1 FAKE_JACK_RATE=48000 run 1
eq "sine: a one-frame period starts at phase zero" "0 0" "$(head -1 "$DUMP")"
FAKE_JACK_CYCLES=5000 FAKE_JACK_BUFSIZE=64 run 1
eq "sine: after 320000 frames the phase has not drifted" \
  "frames=320000 off_reference=0 channels_differ=0 peak_ok=1" "$(awk -v rate=48000 -f "$TD/sine.awk" "$DUMP")"

printf 'test_xrunc: %s passed, %s failed\n' "$pass" "$fail"
[ "$fail" -eq 0 ]

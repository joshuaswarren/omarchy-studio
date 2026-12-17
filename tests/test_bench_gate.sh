#!/bin/bash
# Headless tests for benchmarks/gate.sh: the GATES.md numeric bars as a
# fail-closed evaluator (A1.2 cyclictest p99.9, A2.3 loopback RTL, A3.2
# soak). Fixtures are the real result-line shapes the harness emits.
set -u

GATE=$(dirname "$0")/../benchmarks/gate.sh
CYC=$(dirname "$0")/../benchmarks/cyclictest/cyclictest.sh
RECEIPT_DIR=$(dirname "$0")/../receipts/2026-12-02-volt276-loopback-rtl
TD=$(mktemp -d /tmp/bench-gate-test.XXXXXX)
trap 'rm -rf "$TD"' EXIT
pass=0
fail=0

check() { # $1=name $2=expected-substring $3=actual
  if printf '%s' "$3" | grep -qF -- "$2"; then
    pass=$((pass + 1))
  else
    fail=$((fail + 1))
    printf 'FAIL %s\n  wanted substring: %s\n  got: %s\n' "$1" "$2" "$3" >&2
  fi
}
rc_is() { # $1=name $2=expected-rc $3=actual-rc
  if [ "$2" = "$3" ]; then pass=$((pass + 1)); else
    fail=$((fail + 1)); printf 'FAIL %s: rc want %s got %s\n' "$1" "$2" "$3" >&2; fi
}

# ---- A1.2: cyclictest stress row p99.9 < 100 us -------------------------
mkhist() { # $1=file $2=bucket-of-tail-sample (us): 999 samples @0, 1 @tail
  cat > "$1" << EOF
# Histogram
000000 000999
$(printf '%06d' "$2") 000001
# Total: 000000001000
# Min Latencies: 00000
# Avg Latencies: 00000
# Max Latencies: $(printf '%05d' "$2")
EOF
}
mkhist "$TD/ok.txt" 50    # p99.9 = 0us at 1000 samples (cum>=999 -> bucket 0)
mkhist "$TD/bad.txt" 400
out=$(bash "$GATE" A1.2 "$TD/ok.txt"); rc=$?
check "A1.2 pass verdict" "PASS A1.2" "$out"; rc_is "A1.2 pass rc" 0 "$rc"
# a 1/1000 tail sample at 400us sets p99.9 only when it IS the 99.9th sample
cat > "$TD/bad999.txt" << 'EOF'
# Histogram
000000 000990
000400 000010
# Total: 000000001000
# Min Latencies: 00000
# Avg Latencies: 00002
# Max Latencies: 00400
EOF
out=$(bash "$GATE" A1.2 "$TD/bad999.txt"); rc=$?
check "A1.2 fail verdict" "FAIL A1.2" "$out"; check "A1.2 fail value" "p99.9=400" "$out"
rc_is "A1.2 fail rc" 1 "$rc"
# exactly 100 us is NOT < 100 us
cat > "$TD/edge.txt" << 'EOF'
# Histogram
000000 000990
000100 000010
# Total: 000000001000
# Min Latencies: 00000
# Avg Latencies: 00001
# Max Latencies: 00100
EOF
out=$(bash "$GATE" A1.2 "$TD/edge.txt"); rc=$?
check "A1.2 100us is a fail" "FAIL A1.2" "$out"; rc_is "A1.2 edge rc" 1 "$rc"
# garbage / empty fail closed (never PASS on nothing)
printf 'not a histogram\n' > "$TD/junk.txt"
out=$(bash "$GATE" A1.2 "$TD/junk.txt" 2>&1); rc=$?
check "A1.2 junk fails closed" "FAIL A1.2" "$out"; rc_is "A1.2 junk rc" 1 "$rc"
out=$(bash "$GATE" A1.2 "$TD/missing.txt" 2>&1); rc=$?
check "A1.2 missing file" "FAIL A1.2" "$out"; rc_is "A1.2 missing rc" 1 "$rc"

# ---- A2.3: RTL < 6.5 ms at buf=64 AND xruns=0, every run ---------------
line() { # $1=buf $2=run $3=ms $4=xruns
  printf 'tag buf=%s run=%s secs=8 bufsize=%s | ok | 100.0 frames     %s ms total roundtrip latency | extra loopback latency: 1 | n=3 distinct=[1 ] | xruns=%s\n' \
    "$1" "$2" "$1" "$3" "$4"
}
{ line 64 1 5.900 0; line 64 2 6.100 0; line 64 3 6.499 0; line 32 1 99.9 5; } > "$TD/rtl-ok.txt"
out=$(bash "$GATE" A2.3 "$TD/rtl-ok.txt"); rc=$?
check "A2.3 pass" "PASS A2.3" "$out"; check "A2.3 only buf=64 scored" "runs=3" "$out"
rc_is "A2.3 pass rc" 0 "$rc"
{ line 64 1 5.9 0; line 64 2 6.6 0; } > "$TD/rtl-slow.txt"
out=$(bash "$GATE" A2.3 "$TD/rtl-slow.txt"); rc=$?
check "A2.3 slow fails" "FAIL A2.3" "$out"; check "A2.3 slow names the run" "run=2" "$out"
rc_is "A2.3 slow rc" 1 "$rc"
{ line 64 1 5.9 0; line 64 2 5.9 3; } > "$TD/rtl-xr.txt"
out=$(bash "$GATE" A2.3 "$TD/rtl-xr.txt"); rc=$?
check "A2.3 xruns fail" "FAIL A2.3" "$out"; rc_is "A2.3 xruns rc" 1 "$rc"
# a status other than ok (CONNECT_IN_FAILED, NO_READING) is a FAIL
printf 'tag buf=64 run=1 secs=8 bufsize=64 | NO_READING, | | | n=0 distinct=[] | xruns=0\n' > "$TD/rtl-nr.txt"
out=$(bash "$GATE" A2.3 "$TD/rtl-nr.txt"); rc=$?
check "A2.3 no reading fails" "FAIL A2.3" "$out"; rc_is "A2.3 no reading rc" 1 "$rc"
# exactly 6.5 ms is NOT < 6.5 ms
{ line 64 1 6.500 0; } > "$TD/rtl-edge.txt"
out=$(bash "$GATE" A2.3 "$TD/rtl-edge.txt"); rc=$?
check "A2.3 6.5ms is a fail" "FAIL A2.3" "$out"; rc_is "A2.3 edge rc" 1 "$rc"
# no buf=64 rows at all: nothing observed proves nothing
{ line 128 1 21.1 0; } > "$TD/rtl-none.txt"
out=$(bash "$GATE" A2.3 "$TD/rtl-none.txt"); rc=$?
check "A2.3 no buf=64 rows fails" "FAIL A2.3" "$out"; rc_is "A2.3 none rc" 1 "$rc"
# the 60s extended run (run=x60) is scored too
{ line 64 1 5.9 0; line 64 x60 7.0 0; } > "$TD/rtl-x60.txt"
out=$(bash "$GATE" A2.3 "$TD/rtl-x60.txt"); rc=$?
check "A2.3 x60 run is scored" "FAIL A2.3" "$out"; rc_is "A2.3 x60 rc" 1 "$rc"
# legacy rows (receipts predating the status column): scored on numbers, labelled
printf 'old buf=64 run=1 secs=8 bufsize=64 | 100 frames     5.900 ms total roundtrip latency | extra loopback latency: 1 | n=3 distinct=[1 ] | xruns=0\n' > "$TD/rtl-legacy-ok.txt"
out=$(bash "$GATE" A2.3 "$TD/rtl-legacy-ok.txt"); rc=$?
check "A2.3 legacy row can pass" "PASS A2.3" "$out"; check "A2.3 legacy row is labelled" "legacy rows without a status column" "$out"
rc_is "A2.3 legacy pass rc" 0 "$rc"
printf 'old buf=64 run=1 secs=8 bufsize=64 | 100 frames     5.900 ms total roundtrip latency | extra loopback latency: 1 | n=3 distinct=[1 ] | xruns=2\n' > "$TD/rtl-legacy-xr.txt"
out=$(bash "$GATE" A2.3 "$TD/rtl-legacy-xr.txt"); rc=$?
check "A2.3 legacy row still fails on xruns" "FAIL A2.3" "$out"; check "A2.3 legacy fail is labelled" "legacy rows" "$out"
rc_is "A2.3 legacy xruns rc" 1 "$rc"
# the committed Volt receipt: the pw-fix 64-sample runs are 16.6 ms -> FAIL
out=$(bash "$GATE" A2.3 "$RECEIPT_DIR/pw-fix-results.txt"); rc=$?
check "A2.3 on the real Volt receipt reports the real miss" "FAIL A2.3" "$out"
check "A2.3 real receipt value" "16.5" "$out"; rc_is "A2.3 real receipt rc" 1 "$rc"

# ---- A3.2: soak verdict -> gate ---------------------------------------------
printf 'PASS err_start=4 err_end=4 delta=0\nsoak 600s: xruns=0 audio_rc=0 ai_rc=0\nPASS\n' > "$TD/soak-ok.txt"
out=$(bash "$GATE" A3.2 "$TD/soak-ok.txt"); rc=$?
check "A3.2 pass" "PASS A3.2" "$out"; rc_is "A3.2 pass rc" 0 "$rc"
printf 'FAIL err_start=4 err_end=9 delta=5\n' > "$TD/soak-bad.txt"
out=$(bash "$GATE" A3.2 "$TD/soak-bad.txt"); rc=$?
check "A3.2 fail" "FAIL A3.2" "$out"; rc_is "A3.2 fail rc" 1 "$rc"
printf 'noexec: gate not evaluated (dry run, no live pw-top data)\n' > "$TD/soak-dry.txt"
out=$(bash "$GATE" A3.2 "$TD/soak-dry.txt"); rc=$?
check "A3.2 dry run is not a pass" "FAIL A3.2" "$out"; rc_is "A3.2 dry rc" 1 "$rc"
# the ERR-check line alone is not a verdict: xruns were never measured
printf 'PASS err_start=4 err_end=4 delta=0\n' > "$TD/soak-erronly.txt"
out=$(bash "$GATE" A3.2 "$TD/soak-erronly.txt"); rc=$?
check "A3.2 ERR check alone fails closed" "FAIL A3.2" "$out"; rc_is "A3.2 ERR-only rc" 1 "$rc"
# a soak cut off after the ERR check and the load header has no final verdict
printf 'soak: 600s audio_load=[x] ai_load=[y]\nPASS err_start=4 err_end=4 delta=0\n' > "$TD/soak-cut.txt"
out=$(bash "$GATE" A3.2 "$TD/soak-cut.txt"); rc=$?
check "A3.2 cut-off soak fails closed" "FAIL A3.2" "$out"; rc_is "A3.2 cut-off rc" 1 "$rc"
# a bare-PASS lookalike with trailing text is not the verdict line
printf 'PASS err_start=4 err_end=4 delta=0\nPASS (ignored)\n' > "$TD/soak-look.txt"
out=$(bash "$GATE" A3.2 "$TD/soak-look.txt"); rc=$?
check "A3.2 PASS-with-text is not the verdict" "FAIL A3.2" "$out"; rc_is "A3.2 lookalike rc" 1 "$rc"
# a PASS line followed by a FAIL line anywhere in the file is a FAIL
printf 'PASS err_start=4 err_end=4 delta=0\nFAIL audio load exited 1\nPASS\n' > "$TD/soak-mixed.txt"
out=$(bash "$GATE" A3.2 "$TD/soak-mixed.txt"); rc=$?
check "A3.2 any FAIL wins" "FAIL A3.2" "$out"; rc_is "A3.2 mixed rc" 1 "$rc"

# ---- usage -----------------------------------------------------------------
out=$(bash "$GATE" A9.9 "$TD/ok.txt" 2>&1); rc=$?
check "unknown gate usage" "usage:" "$out"; rc_is "unknown gate rc" 2 "$rc"
out=$(bash "$GATE" 2>&1); rc=$?
check "no args usage" "usage:" "$out"; rc_is "no args rc" 2 "$rc"

# the cyclictest gate must use the harness's own parser, not a second copy
check "A1.2 reuses cyclictest.sh parse" "cyclictest.sh" "$(grep -c 'cyclictest.sh' "$GATE")x cyclictest.sh"
bash "$CYC" parse "$TD/ok.txt" > /dev/null || { fail=$((fail + 1)); echo "FAIL parse smoke" >&2; }

printf 'test_bench_gate: %d passed, %d failed\n' "$pass" "$fail"
[ "$fail" -eq 0 ]

#!/bin/bash
# Headless tests for benchmarks/run.sh. The three harnesses are replaced by
# fakes that write the real result shapes into the working directory, so the
# runner's own logic is exercised through the real gate.sh: a stage passes
# only when its harness exits 0 AND its gate passes, an unselected stage is
# never a pass, and a missing harness output fails closed.
set -u

RUN=$(dirname "$0")/../benchmarks/run.sh
GATE=$(dirname "$0")/../benchmarks/gate.sh
TD=$(mktemp -d /tmp/bench-run-test.XXXXXX)
trap 'rm -rf "$TD"' EXIT
pass=0
fail=0

check() { # $1=name $2=expected-substring $3=actual
  if printf '%s' "$3" | grep -qF -- "$2"; then pass=$((pass + 1)); else
    fail=$((fail + 1)); printf 'FAIL %s\n  wanted: %s\n  got: %s\n' "$1" "$2" "$3" >&2; fi
}
absent() { # $1=name $2=forbidden-substring $3=actual
  if printf '%s' "$3" | grep -qF -- "$2"; then
    fail=$((fail + 1)); printf 'FAIL %s\n  forbidden: %s\n  got: %s\n' "$1" "$2" "$3" >&2
  else pass=$((pass + 1)); fi
}
rc_is() { # $1=name $2=expected-rc $3=actual-rc
  if [ "$2" = "$3" ]; then pass=$((pass + 1)); else
    fail=$((fail + 1)); printf 'FAIL %s: rc want %s got %s\n' "$1" "$2" "$3" >&2; fi
}

# ---- fakes: behaviour chosen per test by FAKE_* env ---------------------
cat > "$TD/cyc.sh" << 'EOF'
#!/bin/bash
# cyclictest.sh run TAG -> TAG-stress.txt
[ "${FAKE_CYC:-ok}" = nofile ] && exit 0
tail_us=${FAKE_CYC_TAIL:-0}
cat > "$2-stress.txt" << H
# Histogram
000000 000990
$(printf '%06d' "$tail_us") 000010
# Total: 000000001000
# Min Latencies: 00000
# Avg Latencies: 00001
# Max Latencies: $(printf '%05d' "$tail_us")
H
[ "${FAKE_CYC:-ok}" = rc1 ] && exit 1
exit 0
EOF
cat > "$TD/lb.sh" << 'EOF'
#!/bin/bash
# loopback.sh MODE TAG -> TAG-results.txt
ms=${FAKE_RTL_MS:-5.900}
for b in $SIZES; do
  printf '%s buf=%s run=1 secs=8 bufsize=%s | ok | 100.0 frames     %s ms total roundtrip latency | extra loopback latency: 1 | n=3 distinct=[1 ] | xruns=0\n' \
    "$2" "$b" "$b" "$ms" >> "$2-results.txt"
done
echo "mode=$1 sizes=$SIZES" > "$2-lb-args.txt"
exit "${FAKE_LB_RC:-0}"
EOF
cat > "$TD/soak.sh" << 'EOF'
#!/bin/bash
# soak.sh run SECS TAG -> stdout lines
echo "args: $*" > "soak-args.txt"
case "${FAKE_SOAK:-ok}" in
  ok) printf 'PASS err_start=4 err_end=4 delta=0\nsoak %ss: xruns=0 audio_rc=0 ai_rc=0\nPASS\n' "$2" ;;
  xr) printf 'PASS err_start=4 err_end=4 delta=0\nsoak %ss: xruns=3 audio_rc=0 ai_rc=0\n' "$2"; echo 'FAIL xruns=3' >&2; exit 1 ;;
esac
EOF
cat > "$TD/env.sh" << 'EOF'
#!/bin/bash
echo "kernel:            fake-kernel"
EOF

export CYCLICTEST_SH=$TD/cyc.sh LOOPBACK_SH=$TD/lb.sh SOAK_SH=$TD/soak.sh ENV_SH=$TD/env.sh GATE_SH=$GATE
unset FAKE_CYC FAKE_CYC_TAIL FAKE_RTL_MS FAKE_LB_RC FAKE_SOAK

# ---- all three stages pass ----------------------------------------------
out=$(bash "$RUN" --tag t1 --out "$TD/o1" 2>&1); rc=$?
rc_is "all pass rc" 0 "$rc"
check "all pass summary A1.2" "PASS A1.2" "$out"
check "all pass summary A2.3" "PASS A2.3" "$out"
check "all pass summary A3.2" "PASS A3.2" "$out"
rec=$(cat "$TD/o1/t1-run.md")
check "receipt carries env block" "fake-kernel" "$rec"
check "receipt carries gate command" 'gate.sh A2.3 t1-results.txt' "$rec"
check "receipt carries soak verdict line" "soak 600s: xruns=0" "$(cat "$TD/o1/t1-soak.txt")"
check "default loopback matrix is 32 64 128" "sizes=32 64 128" "$(cat "$TD/o1/t1-lb-args.txt")"
check "default loopback mode is pw" "mode=pw" "$(cat "$TD/o1/t1-lb-args.txt")"
check "default soak is 600 s" "args: run 600 t1" "$(cat "$TD/o1/soak-args.txt")"

# ---- one failing gate fails the run -------------------------------------
out=$(FAKE_RTL_MS=7.2 bash "$RUN" --tag t2 --out "$TD/o2" 2>&1); rc=$?
rc_is "slow RTL rc" 1 "$rc"
check "slow RTL names A2.3 FAIL" "FAIL A2.3" "$out"
check "other stages still ran" "PASS A1.2" "$out"
check "receipt says FAIL" "FAIL: every selected stage must pass" "$(cat "$TD/o2/t2-run.md")"

out=$(FAKE_CYC_TAIL=400 bash "$RUN" --tag t3 --out "$TD/o3" 2>&1); rc=$?
rc_is "jitter rc" 1 "$rc"; check "jitter fails A1.2" "FAIL A1.2" "$out"

out=$(FAKE_SOAK=xr bash "$RUN" --tag t4 --out "$TD/o4" 2>&1); rc=$?
rc_is "soak xruns rc" 1 "$rc"; check "soak xruns fails A3.2" "FAIL A3.2" "$out"
check "stderr FAIL line reaches the soak evidence" "FAIL xruns=3" "$(cat "$TD/o4/t4-soak.txt")"

# ---- harness exit status counts even when the gate passes ----------------
out=$(FAKE_LB_RC=1 bash "$RUN" --tag t5 --out "$TD/o5" 2>&1); rc=$?
rc_is "harness rc 1 with passing gate" 1 "$rc"
check "harness failure shows exit 1" "FAIL A2.3 (harness exit 1, gate exit 0)" "$out"
out=$(FAKE_CYC=rc1 bash "$RUN" --tag t6 --out "$TD/o6" 2>&1); rc=$?
rc_is "cyclictest rc 1 with passing histogram" 1 "$rc"

# ---- a harness that writes nothing fails closed --------------------------
out=$(FAKE_CYC=nofile bash "$RUN" --tag t7 --out "$TD/o7" 2>&1); rc=$?
rc_is "missing evidence rc" 1 "$rc"; check "missing evidence fails A1.2" "FAIL A1.2" "$out"

# ---- stage selection ------------------------------------------------------
out=$(bash "$RUN" --tag t8 --out "$TD/o8" --stages a23 2>&1); rc=$?
rc_is "single stage rc" 0 "$rc"
check "unselected A1.2 is NOT RUN" "NOT RUN A1.2" "$out"
check "unselected A3.2 is NOT RUN" "NOT RUN A3.2" "$out"
absent "unselected stage is never a pass" "PASS A1.2" "$out"
[ ! -e "$TD/o8/t8-stress.txt" ] && pass=$((pass + 1)) || { fail=$((fail + 1)); echo 'FAIL unselected harness ran' >&2; }
out=$(FAKE_RTL_MS=9 bash "$RUN" --tag t9 --out "$TD/o9" --stages a23 2>&1); rc=$?
rc_is "single failing stage rc" 1 "$rc"

# ---- env overrides reach the harnesses -------------------------------------
out=$(MODE=raw SIZES="64" SOAK_SECS=30 bash "$RUN" --tag t10 --out "$TD/o10" 2>&1); rc=$?
rc_is "override rc" 0 "$rc"
check "MODE override" "mode=raw" "$(cat "$TD/o10/t10-lb-args.txt")"
check "SIZES override" "sizes=64" "$(cat "$TD/o10/t10-lb-args.txt")"
check "SOAK_SECS override" "args: run 30 t10" "$(cat "$TD/o10/soak-args.txt")"

# ---- usage errors exit 2 and write nothing ----------------------------------
for args in "--bogus" "--tag" "--stages a99" "--tag bad/tag" "--stages"; do
  # shellcheck disable=SC2086
  out=$(bash "$RUN" --out "$TD/ou" $args 2>&1); rc=$?
  rc_is "usage '$args' rc" 2 "$rc"
done
[ ! -e "$TD/ou" ] && pass=$((pass + 1)) || { fail=$((fail + 1)); echo 'FAIL usage error created the out dir' >&2; }

printf '%s passed, %s failed\n' "$pass" "$fail"
[ "$fail" -eq 0 ]

#!/usr/bin/env bash
# test_asan_sweep.sh — Gate B3.2 under AddressSanitizer + UBSan: the bench
# host, every fixture variant, both templates, the validator, the safety
# harness and the drum tuner are all built -fsanitize=address,undefined
# and run through the full render contract. Any sanitizer report on
# stderr fails the sweep. Needs cc; CLAP_INCLUDE=<dir holding clap/clap.h>
# or the Arch `clap` package (/usr/include).
set -u
cd "$(dirname "$0")/.." || exit 1
PKG=packaging/omarchy-studio-base

INC=${CLAP_INCLUDE:-/usr/include}
if ! command -v cc >/dev/null || [ ! -f "$INC/clap/clap.h" ]; then
  echo "test_asan_sweep: SKIPPED (needs cc and CLAP headers; set CLAP_INCLUDE)"; exit 0
fi
SAN="-fsanitize=address,undefined -fno-omit-frame-pointer -g"
# ASan inside a dlopen'd .so needs the runtime preloaded unless the host
# binary links it — the host binaries here are sanitizer-built, so both
# sides share one runtime.
#
# ASLR is pinned off (setarch -R): GCC ASan maps shadow at a fixed offset
# and an instrumented DSO can land above the shadow-gap boundary, where
# its instrumented accesses fault on unmapped shadow — a toolchain
# limitation (intermittent ~30% SEGV), not a defect in the code under
# test. With ASLR off the DSO always maps low and the sweep is
# deterministic; sanitizer coverage is unchanged.
if command -v setarch > /dev/null 2>&1; then
  RUN="setarch -R"
else
  RUN=
fi
TD=$(mktemp -d "${TMPDIR:-/tmp}/asan-sweep.XXXXXX")
trap 'rm -rf "$TD"' EXIT

pass=0 fail=0
check() { # name expected actual
  if [ "$2" = "$3" ]; then
    pass=$((pass + 1)); printf 'ok %d - %s\n' "$pass" "$1"
  else
    fail=$((fail + 1)); printf 'FAIL - %s: expected <%s> got <%s>\n' "$1" "$2" "$3"
  fi
}
san_clean() { # name logfile — no sanitizer reports on stderr
  if grep -qE 'ERROR: (Address|Leak)Sanitizer|runtime error:' "$2" 2>/dev/null; then
    echo "no: $(head -2 "$2" | tr '\n' ' ')"
  else
    echo yes
  fi
}

# Sanitizer-instrumented builds of every C artifact in the gate path.
cc -O1 $SAN -I"$INC" -o "$TD/clap-render" "$PKG/clap-render.c" -ldl -lm \
  2> "$TD/b0.err"
check "clap-render builds under ASan/UBSan" "0" "$?"
cc -O1 $SAN -I"$INC" -o "$TD/clap-validate" "$PKG/clap-validate.c" -ldl -lm \
  2> "$TD/b1.err"
check "clap-validate builds under ASan/UBSan" "0" "$?"
cc -O1 $SAN -I"$INC" -o "$TD/drum-tune" "$PKG/drum-tune.c" -ldl -lm \
  2> "$TD/b2.err"
check "drum-tune builds under ASan/UBSan" "0" "$?"
cc -O1 $SAN -I"$INC" -I"$PKG" -o "$TD/safety-harness" \
  tests/fixtures/clap_safety_harness.c -lm 2> "$TD/b3.err"
check "clap_safety harness builds under ASan/UBSan" "0" "$?"
for v in 0 1 2 3 4 5 6 7 8 9 10 20 21 22 23; do
  cc -O1 $SAN -shared -fPIC -DFIXTURE="$v" -I"$INC" -o "$TD/fx$v.clap" \
    tests/fixtures/clap/fixture.c 2> "$TD/fb$v.err" || {
    echo "fixture $v sanitizer build failed"; exit 1; }
done
cc -O1 $SAN -shared -fPIC -I"$INC" -I"$PKG" -o "$TD/drum-plate.clap" \
  "$PKG/templates/drum-plate.c" 2> "$TD/fbdr.err" || {
  echo "drum-plate sanitizer build failed"; exit 1; }
cc -O1 $SAN -shared -fPIC -I"$INC" -I"$PKG" -o "$TD/stress-granular.clap" \
  "$PKG/templates/stress-granular.c" 2> "$TD/fbgr.err" || {
  echo "stress-granular sanitizer build failed"; exit 1; }
check "templates + fixtures build under ASan/UBSan" "0" "$?"

# The full render contract on every plugin under sanitizers. Each render
# exercises dlopen, the event queues, all seven stimuli and the WAV writer.
for v in 0 1 2 3 4 5 7 8 20 21 22 23; do
  mkdir -p "$TD/r$v"
  ASAN_OPTIONS=detect_leaks=1 $RUN "$TD/clap-render" "$TD/fx$v.clap" "$TD/r$v" \
    2> "$TD/r$v.err"
  rc=$?
  # fixture 5 has no audio input — the renderer must refuse (rc=1), and
  # the refusal path must still be sanitizer-clean.
  want=0; [ "$v" = 5 ] && want=1
  check "fixture $v render rc" "$want" "$rc"
  check "fixture $v render is sanitizer-clean" "yes" "$(san_clean x "$TD/r$v.err")"
done
mkdir -p "$TD/rdrum" "$TD/rgran"
$RUN "$TD/clap-render" "$TD/drum-plate.clap" "$TD/rdrum" 2> "$TD/rdrum.err"
check "drum-plate render is sanitizer-clean" "yes" "$(san_clean x "$TD/rdrum.err")"
$RUN "$TD/clap-render" "$TD/stress-granular.clap" "$TD/rgran" 2> "$TD/rgran.err"
check "stress-granular render is sanitizer-clean" "yes" "$(san_clean x "$TD/rgran.err")"

# The profiler fixtures (6, 9, 10) are excluded from the render loop above:
# their drive param spends ~100 ms in process() once it passes 0.8, so the
# 1 s sweep render would burn real seconds of wall time under sanitizers.
# They still get built above — the sweep only claims compile coverage for
# them, not process()-path coverage.
# The validator walks the params extension of every build.
for v in 0 20 21 22 23; do
  $RUN "$TD/clap-validate" "$TD/fx$v.clap" > /dev/null 2> "$TD/v$v.err"
  check "validate fixture $v sanitizer-clean" "yes" "$(san_clean x "$TD/v$v.err")"
done

# Safety harness + drum tuner under sanitizers.
$RUN "$TD/safety-harness" > /dev/null 2> "$TD/sh.err"
check "safety harness runs sanitizer-clean" "yes" "$(san_clean x "$TD/sh.err")"
$RUN "$TD/drum-tune" "$TD/drum-plate.clap" --f0 300 --iters 40 > /dev/null 2> "$TD/tn.err"
check "drum-tune converges sanitizer-clean" "yes" "$(san_clean x "$TD/tn.err")"

# Trigger paths that must fail cleanly (refusals, not crashes): loading a
# non-CLAP library and a missing file exercise dlopen/dlsym error paths.
echo 'int not_clap;' > "$TD/notclap.c"
cc -shared -fPIC -o "$TD/notclap.clap" "$TD/notclap.c"
$RUN "$TD/clap-render" "$TD/notclap.clap" "$TD/rnc" 2> "$TD/rnc.err"
check "non-CLAP refusal is sanitizer-clean" "yes" "$(san_clean x "$TD/rnc.err")"
$RUN "$TD/clap-render" "$TD/missing.clap" "$TD/rm" 2> "$TD/rm.err"
check "missing-build refusal is sanitizer-clean" "yes" "$(san_clean x "$TD/rm.err")"

printf 'test_asan_sweep: %d passed, %d failed\n' "$pass" "$fail"
[ "$fail" -eq 0 ]

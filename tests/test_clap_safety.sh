#!/usr/bin/env bash
# test_clap_safety.sh — the clap_safety.h output wrapper end to end:
# DC guard, 5 ms lookahead gain-match, 2x oversampled soft clip, NaN
# firewall. Needs cc and libm only.
set -u
cd "$(dirname "$0")/.." || exit 1
PKG=packaging/omarchy-studio-base

if ! command -v cc >/dev/null; then
  echo "test_clap_safety: SKIPPED (needs cc)"; exit 0
fi

TD=$(mktemp -d "${TMPDIR:-/tmp}/clap-safety-test.XXXXXX")
trap 'rm -rf "$TD"' EXIT

pass=0 fail=0
check() { # name expected actual
  if [ "$2" = "$3" ]; then
    pass=$((pass + 1)); printf 'ok %d - %s\n' "$pass" "$1"
  else
    fail=$((fail + 1)); printf 'FAIL - %s: expected <%s> got <%s>\n' "$1" "$2" "$3"
  fi
}
kv() { grep "^$1=" "$TD/out" | cut -d= -f2; }
num_le() { awk "BEGIN{exit !($1 <= $2)}"; }
num_ge() { awk "BEGIN{exit !($1 >= $2)}"; }

cc -O2 -Wall -Wextra -Werror -I"$PKG" -o "$TD/harness" \
  tests/fixtures/clap_safety_harness.c -lm
check "safety harness builds with -Werror" "0" "$?"

# 5 ms lookahead at 48 kHz is exactly 240 samples of reported latency.
"$TD/harness" sine > "$TD/out"
check "latency is the 5 ms lookahead" "240" "$(kv latency)"
check "quiet sine stays at unity gain" "yes" \
  "$(num_le "$(kv gain)" 1.0 && echo yes)"
check "quiet sine passes through ~unattenuated" "yes" \
  "$(v=$(kv peak); num_ge "$v" 0.48 && num_le "$v" 0.52 && echo yes)"

# A 2x-overdrive burst: bounded at the ceiling, and the gain is already
# down when the burst exits the delay line (the lookahead working).
"$TD/harness" burst > "$TD/out"
check "burst output never exceeds full scale" "yes" \
  "$(num_le "$(kv peak)" 1.0 && echo yes)"
check "burst bounded at the -1 dBFS ceiling" "yes" \
  "$(v=$(kv peak); num_le "$v" 0.95 && echo yes)"
check "gain already reduced at burst onset" "yes" \
  "$(v=$(kv onset_peak); num_le "$v" 1.0 && echo yes)"

# DC guard: a constant 0.5 decays to ~0.
"$TD/harness" dc > "$TD/out"
check "DC blocked to under -40 dBFS" "yes" \
  "$(v=$(kv tail_mean); v=${v#-}; num_le "$v" 0.01 && echo yes)"

# 2x oversampled soft clip: ±3.0 square (intersample overs every edge)
# can never exceed full scale.
"$TD/harness" square > "$TD/out"
check "square-wave output bounded at full scale" "yes" \
  "$(num_le "$(kv peak)" 1.0001 && echo yes)"

# NaN/Inf firewall: non-finite input never reaches the bus.
"$TD/harness" nan > "$TD/out"
check "NaN/Inf replaced with silence" "1" "$(kv finite)"
check "post-NaN output stays bounded" "yes" \
  "$(num_le "$(kv peak)" 1.0 && echo yes)"

echo "test_clap_safety: $pass passed, $fail failed"
[ "$fail" -eq 0 ]

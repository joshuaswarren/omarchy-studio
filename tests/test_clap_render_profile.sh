#!/usr/bin/env bash
# test_clap_render_profile.sh — `omarchy-studio-clap-render --profile`: the paced
# worst-block deadline profiler, against fixture CLAP plugins that each carry one
# known defect (tests/fixtures/clap/fixture.c, FIXTURE 0..10). Needs cc and the
# CLAP headers (Arch: `clap`, or CLAP_INCLUDE=<dir holding clap/clap.h>).
# Every profile run is paced at the real block period, so this takes ~30 s.
set -u
cd "$(dirname "$0")/.." || exit 1
PKG=packaging/omarchy-studio-base

INC=${CLAP_INCLUDE:-/usr/include}
[ -f "$INC/clap/clap.h" ] || INC=$PWD/third_party/clap/include  # vendored fallback
if ! command -v cc >/dev/null || [ ! -f "$INC/clap/clap.h" ]; then
  echo "test_clap_render_profile: SKIPPED (needs cc and CLAP headers; set CLAP_INCLUDE)"; exit 0
fi

TD=$(mktemp -d "${TMPDIR:-/tmp}/clap-profile-test.XXXXXX")
trap 'rm -rf "$TD"' EXIT

pass=0 fail=0
LAST=
check() { # name expected actual
  if [ "$2" = "$3" ]; then
    pass=$((pass + 1)); printf 'ok %d - %s\n' "$pass" "$1"
  else
    fail=$((fail + 1)); printf 'FAIL - %s: expected <%s> got <%s>\n' "$1" "$2" "$3"
    [ -n "$LAST" ] && grep -h '^fail=' "$TD/$LAST/profile.txt" 2> /dev/null | sed 's/^/     last run: /'
  fi
}
has() { case "$2" in *"$1"*) echo yes;; *) echo "no: $2";; esac; }
# kv <dir> <key> -> the value of the first key=value line in <dir>/profile.txt
kv() { sed -n "s/^$2=//p" "$1/profile.txt" | head -1; }

cc -O2 -Wall -Wextra -Werror -I"$INC" -o "$TD/render" "$PKG/clap-render.c" -ldl -lm -lpthread
check "renderer builds with -Werror" "0" "$?"
R=$TD/render
cc -O2 -Wall -Wextra -Werror -I"$PKG" -I"$INC" -o "$TD/unit" tests/fixtures/clap/profile_unit.c -ldl -lm -lpthread
check "unit checks build with -Werror" "0" "$?"
check "unit checks of the block kind, p99 and non-finite count pass" "profile_unit: 19 checks, 0 failed" \
  "$("$TD/unit" | tail -1)"
for v in 0 1 6 7 8 9 10; do
  cc -O2 -Wall -Wextra -Werror -shared -fPIC -DFIXTURE="$v" -I"$INC" \
    -o "$TD/fx$v.clap" tests/fixtures/clap/fixture.c || { echo "fixture $v build failed"; exit 1; }
done

CPU=$(sed -n 's/^Cpus_allowed_list:[[:space:]]*\([0-9][0-9]*\).*/\1/p' /proc/self/status | head -1)
CPU=${CPU:-0}

prof() { # name plugin [options...] -> rc; run dir $TD/<name>, stdout+stderr in $TD/<name>.out
  local name=$1 plugin=$2; shift 2
  LAST=$name
  mkdir -p "$TD/$name"
  "$R" --profile "$@" "$plugin" "$TD/$name" > "$TD/$name.out" 2>&1
}
# A shared host can stall any block for longer than any budget, so the checks
# that are not about timing switch the deadline gate off (misses still count).
LAX=(--no-deadline-gate)

# 1. A clean plugin passes, is paced in real time, and reports the contract keys.
t0=$(date +%s%N)
prof clean "$TD/fx0.clap" "${LAX[@]}"; rc=$?
t1=$(date +%s%N)
check "clean plugin profiles rc" "0" "$rc"
check "verdict pass" "pass" "$(kv "$TD/clean" verdict)"
check "misses are reported as a count" "yes" "$(case "$(kv "$TD/clean" misses)" in ""|*[!0-9]*) echo bad;; *) echo yes;; esac)"
check "period is 64 frames at 48 kHz" "1333333" "$(kv "$TD/clean" period_ns)"
check "a clean plugin recovers from NaN/Inf on the first clean block" "0" "$(kv "$TD/clean" nan_recovery_blocks)"
check "a clean plugin emits no non-finite output on clean input" "0" "$(kv "$TD/clean" nonfinite_outputs)"
check "the run is paced (>= 1.5 s of wall clock for ~1700 blocks)" "yes" \
  "$(awk -v ns="$((t1 - t0))" 'BEGIN { print (ns >= 1.5e9) ? "yes" : ns }')"
check "profile.txt records the paced span" "yes" \
  "$(awk -v w="$(kv "$TD/clean" wall_ms)" 'BEGIN { print (w >= 1500) ? "yes" : w }')"
check "profile mode writes only profile.txt" "profile.txt" "$(cd "$TD/clean" && echo *)"
check "phases are named" "yes" \
  "$(has 'phase=noise ' "$(cat "$TD/clean/profile.txt")")"
check "sweep is attributed per param" "yes" \
  "$(has 'phase=sweep:gain ' "$(cat "$TD/clean/profile.txt")")"
check "the NaN/Inf phase is timed too" "yes" \
  "$(has 'phase=nan_recovery ' "$(cat "$TD/clean/profile.txt")")"
check "the summary reaches stdout" "yes" "$(has 'verdict=pass' "$(cat "$TD/clean.out")")"

# 2. A defect that overruns the period is caught and attributed to its knob.
# Two views, and only one of them is deterministic on a shared host. worst_* is
# the block that finished latest against its deadline: a loaded host can stall
# any block for longer than the defect, so the test only checks it is coherent.
# hot_* and each phase's max_cpu_ns are the on-CPU time a block used, which a
# descheduled thread does not accumulate: they must name the knob.
phase_field() { # dir phase field -> value from the "phase=<phase> ..." line
  sed -n "s/^phase=$2 .*$3=\([0-9]*\).*/\1/p" "$1/profile.txt" | head -1
}
prof spike "$TD/fx6.clap"; rc=$?
check "overrun fixture fails rc 2" "2" "$rc"
check "overrun fixture verdict" "fail" "$(kv "$TD/spike" verdict)"
check "overrun named as a deadline failure" "yes" "$(has 'fail=deadline' "$(cat "$TD/spike/profile.txt")")"
check "CPU hot spot is the drive knob" "drive" "$(kv "$TD/spike" hot_param)"
check "CPU hot spot is drive's sweep" "sweep:drive" "$(kv "$TD/spike" hot_phase)"
check "drive was above 0.8 at its hot block" "yes" \
  "$(awk -v v="$(kv "$TD/spike" hot_param_value)" 'BEGIN { print (v > 0.8 && v <= 1.0) ? "yes" : v }')"
check "the hot block burned at least the fixture's 100 ms of CPU" "yes" \
  "$(awk -v c="$(kv "$TD/spike" hot_cpu_ns)" 'BEGIN { print (c >= 100000000) ? "yes" : c }')"
check "drive's sweep max_cpu_ns agrees" "yes" \
  "$(awk -v c="$(phase_field "$TD/spike" sweep:drive max_cpu_ns)" 'BEGIN { print (c >= 100000000) ? "yes" : c }')"
check "gain's sweep stays cheap (under 20 ms of CPU in any block)" "yes" \
  "$(awk -v c="$(phase_field "$TD/spike" sweep:gain max_cpu_ns)" 'BEGIN { print (c > 0 && c < 20000000) ? "yes" : c }')"
check "the noise phase stays cheap" "yes" \
  "$(awk -v c="$(phase_field "$TD/spike" noise max_cpu_ns)" 'BEGIN { print (c > 0 && c < 20000000) ? "yes" : c }')"
check "drive's sweep has a block as slow as the burn" "yes" \
  "$(awk -v m="$(phase_field "$TD/spike" sweep:drive max_ns)" 'BEGIN { print (m >= 100000000) ? "yes" : m }')"
check "drive's sweep misses on several blocks" "yes" \
  "$(awk -v m="$(phase_field "$TD/spike" sweep:drive misses)" 'BEGIN { print (m >= 5) ? "yes" : m }')"
check "drive's p99 is a slow block (13 of 64 burn)" "yes" \
  "$(awk -v p="$(phase_field "$TD/spike" sweep:drive p99_ns)" 'BEGIN { print (p >= 100000000) ? "yes" : p }')"
check "no p99 exceeds its phase max" "0" \
  "$(awk '/^phase=/ { for (i = 1; i <= NF; i++) { split($i, kv, "="); v[kv[1]] = kv[2] } if (v["p99_ns"] + 0 > v["max_ns"] + 0) bad++ } END { print bad + 0 }' "$TD/spike/profile.txt")"
check "one 100 ms block is one miss, not a backlog (drive sweep: 12 burning blocks of 64)" "yes" \
  "$(awk -v m="$(phase_field "$TD/spike" sweep:drive misses)" 'BEGIN { print (m <= 30) ? "yes" : m }')"
check "the total miss count covers drive's" "yes" \
  "$(awk -v t="$(kv "$TD/spike" misses)" -v d="$(phase_field "$TD/spike" sweep:drive misses)" 'BEGIN { print (t >= d) ? "yes" : t " < " d }')"
check "worst block names a reported phase" "yes" \
  "$(has "phase=$(kv "$TD/spike" worst_phase) " "$(cat "$TD/spike/profile.txt")")"
check "worst block: wall covers CPU" "yes" \
  "$(awk -v w="$(kv "$TD/spike" worst_wall_ns)" -v c="$(kv "$TD/spike" worst_cpu_ns)" 'BEGIN { print (w >= c) ? "yes" : "cpu=" c " wall=" w }')"
check "worst block kind is one of cpu|preempted|late" "yes" \
  "$(case "$(kv "$TD/spike" worst_kind)" in cpu|preempted|late) echo yes;; *) kv "$TD/spike" worst_kind;; esac)"

# A block that sleeps is slow on the wall clock and idle on the CPU: the two
# views must disagree, which is how a descheduled block is told from slow code.
prof sleeper "$TD/fx9.clap"; rc=$?
check "a sleeping overrun also fails rc 2" "2" "$rc"
check "the sleeping sweep is slow on the wall clock" "yes" \
  "$(awk -v m="$(phase_field "$TD/sleeper" sweep:drive max_ns)" 'BEGIN { print (m >= 100000000) ? "yes" : m }')"
check "the sleeping sweep misses on several blocks" "yes" \
  "$(awk -v m="$(phase_field "$TD/sleeper" sweep:drive misses)" 'BEGIN { print (m >= 5) ? "yes" : m }')"
check "the sleeping sweep used almost no CPU in any block" "yes" \
  "$(awk -v c="$(phase_field "$TD/sleeper" sweep:drive max_cpu_ns)" 'BEGIN { print (c < 20000000) ? "yes" : c }')"

# 3. The deadline gate and the budget. A budget is a share of the block period.
# Tolerance is a positive claim, so one clean pass in three attempts proves it;
# a host stall over the whole 1.3 s budget can spoil an attempt, never the claim.
tolerated=no
for _ in 1 2 3; do
  prof spike_lax "$TD/fx6.clap" --budget-pct 100000 && { tolerated=yes; break; }
done
check "a 100000% budget (1.3 s) tolerates 100 ms blocks (within 3 attempts)" "yes" "$tolerated"
check "budget is echoed" "100000" "$(kv "$TD/spike_lax" budget_pct)"
check "the deadline gate is on by default" "on" "$(kv "$TD/spike" deadline_gate)"
prof spike_off "$TD/fx6.clap" --no-deadline-gate; rc=$?
check "the same overrun passes with the deadline gate off" "0" "$rc"
check "gate off is recorded" "off" "$(kv "$TD/spike_off" deadline_gate)"
check "gate off still counts the misses" "yes" \
  "$(awk -v m="$(kv "$TD/spike_off" misses)" 'BEGIN { print (m >= 5) ? "yes" : m }')"
check "gate off still names no deadline failure" "0" "$(grep -c '^fail=deadline' "$TD/spike_off/profile.txt")"
prof latch_off "$TD/fx7.clap" --no-deadline-gate; rc=$?
check "gate off does not excuse a NaN that never clears" "2" "$rc"

# 4. NaN/Inf recovery: a latched state never clears; a flushing delay line does.
prof latch "$TD/fx7.clap" "${LAX[@]}"; rc=$?
check "latching fixture fails rc 2" "2" "$rc"
check "latching fixture named" "yes" "$(has 'fail=nan_recovery' "$(cat "$TD/latch/profile.txt")")"
check "never recovered is -1" "-1" "$(kv "$TD/latch" nan_recovery_blocks)"
prof flush "$TD/fx8.clap" "${LAX[@]}"; rc=$?
check "a 250 ms delay line recovers inside the default 500 ms" "0" "$rc"
check "recovery waited for the delay line to flush" "yes" \
  "$(awk -v b="$(kv "$TD/flush" nan_recovery_blocks)" 'BEGIN { print (b >= 150 && b <= 250) ? "yes" : b }')"
check "recovery time is reported in ms (188 blocks of 1.333 ms)" "250.67" "$(kv "$TD/flush" nan_recovery_ms)"
# A limit of L ms allows floor(L * 48000 / (64 * 1000)) blocks. Find the smallest
# limit that allows the recovery the plugin actually took, then test it and the
# limit one ms below it, which allows exactly one block fewer.
b=$(kv "$TD/flush" nan_recovery_blocks)
# Absolute, so a miscount in the report cannot move the limits derived from it: fixture 8 returns
# the input 12000 frames late; the burst is 12 blocks (frames 0-767), so the last non-finite output
# frame is 12767, in clean-input block 199 - 12 = 187 (counting from 0): 188 blocks until finite.
check "a 12000-frame delay line takes 188 blocks to flush" "188" "$b"
hi=$(awk -v b="$b" 'BEGIN { for (ms = 1; int(ms * 48000 / 64000) < b; ms++); print ms }')
lo=$((hi - 1))
check "the boundary limits straddle the recovery ($lo ms allows $(awk -v m="$lo" 'BEGIN { print int(m * 48000 / 64000) }') blocks, $hi ms allows $(awk -v m="$hi" 'BEGIN { print int(m * 48000 / 64000) }'), took $b)" "yes" \
  "$(awk -v m="$lo" -v b="$b" 'BEGIN { print (int(m * 48000 / 64000) == b - 1) ? "yes" : "no" }')"
prof flush_tight "$TD/fx8.clap" "${LAX[@]}" --recover-ms "$lo"; rc=$?
check "a limit allowing one block fewer than the recovery fails" "2" "$rc"
check "recovery limit named" "yes" "$(has 'fail=nan_recovery' "$(cat "$TD/flush_tight/profile.txt")")"
prof flush_edge "$TD/fx8.clap" "${LAX[@]}" --recover-ms "$hi"; rc=$?
check "a limit allowing exactly the recovery passes" "0" "$rc"
check "a 100 ms limit also fails" "2" "$(prof flush_100 "$TD/fx8.clap" "${LAX[@]}" --recover-ms 100; echo $?)"

# 5. Non-finite output on clean input is a failure on its own (fixture 1: NaN at frame 1000).
prof nan1 "$TD/fx1.clap" "${LAX[@]}"; rc=$?
check "NaN on clean input fails rc 2" "2" "$rc"
check "non-finite output named" "yes" "$(has 'fail=nonfinite' "$(cat "$TD/nan1/profile.txt")")"
check "non-finite samples counted per scored phase (2 channels x noise, 2 x the gain sweep, 2 x the tone sweep)" "6" \
  "$(kv "$TD/nan1" nonfinite_outputs)"

# 6. --load stress really runs competing work on the profiled core.
prof load "$TD/fx0.clap" "${LAX[@]}" --load stress --load-threads 2 --cpu "$CPU"; rc=$?
check "profile under stress load rc" "0" "$rc"
check "load recorded" "stress" "$(kv "$TD/load" load)"
check "load threads recorded" "2" "$(kv "$TD/load" load_threads)"
check "load threads actually spun" "yes" \
  "$(awk -v n="$(kv "$TD/load" load_spins)" 'BEGIN { print (n > 100000) ? "yes" : n }')"
check "cpu pin recorded" "$CPU" "$(kv "$TD/load" cpu_pin)"
check "no load by default" "none" "$(kv "$TD/clean" load)"
check "no load means no spins" "0" "$(kv "$TD/clean" load_spins)"

# The host sends every param's declared default at the start of each phase: fixture
# 10 burns 3 ms a block while `drive` sits at the 0.9 its reset leaves, and stops
# when the host sets the declared default of 0.
prof defaults "$TD/fx10.clap" "${LAX[@]}"; rc=$?
check "defaults run rc" "0" "$rc"
check "the noise phase never burned: the host sent drive's default" "yes" \
  "$(awk -v c="$(phase_field "$TD/defaults" noise max_cpu_ns)" 'BEGIN { print (c > 0 && c < 2000000) ? "yes" : c }')"
check "gain's sweep never burned either" "yes" \
  "$(awk -v c="$(phase_field "$TD/defaults" sweep:gain max_cpu_ns)" 'BEGIN { print (c > 0 && c < 2000000) ? "yes" : c }')"
check "drive's own sweep does burn above 0.8" "yes" \
  "$(awk -v c="$(phase_field "$TD/defaults" sweep:drive max_cpu_ns)" 'BEGIN { print (c >= 3000000) ? "yes" : c }')"

# A cpu that does not exist cannot be pinned to.
refused_cpu=$("$R" --profile --cpu 1023 "$TD/fx0.clap" "$TD" 2>&1); rc=$?
check "pinning to a cpu that does not exist is refused rc" "1" "$rc"
check "pin refusal names the cpu" "yes" "$(has 'cannot pin to cpu 1023' "$refused_cpu")"

# 7. A realtime policy that cannot be had is refused, never silently skipped.
prof rt "$TD/fx0.clap" "${LAX[@]}" --rt 1; rc=$?
case $rc in
  0) check "SCHED_FIFO granted is recorded" "fifo:1" "$(kv "$TD/rt" sched)" ;;
  *) check "SCHED_FIFO refused exits 1" "1" "$rc"
     check "SCHED_FIFO refusal says so" "yes" "$(has 'SCHED_FIFO' "$(cat "$TD/rt.out")")" ;;
esac
check "default scheduling is recorded as other" "other" "$(kv "$TD/clean" sched)"

# 8. Option errors are usage errors (rc 1) with a specific message, and the
#    profile-only options need --profile.
refused() { # name expected-text args... -> rc 1 and the text on stderr
  local name=$1 want=$2; shift 2
  "$R" "$@" > "$TD/$name.out" 2>&1; local rc=$?
  check "$name refused rc" "1" "$rc"
  check "$name says why" "yes" "$(has "$want" "$(cat "$TD/$name.out")")"
}
refused load_no_profile "needs --profile" --load stress "$TD/fx0.clap" "$TD"
refused load_kind "unknown --load kind" --profile --load noise "$TD/fx0.clap" "$TD"
refused budget_zero "--budget-pct must be" --profile --budget-pct 0 "$TD/fx0.clap" "$TD"
refused bogus "unknown option --bogus" --profile --bogus "$TD/fx0.clap" "$TD"
refused gate_no_profile "needs --profile" --no-deadline-gate "$TD/fx0.clap" "$TD"
refused threads_nan "--load-threads must be" --profile --load-threads x "$TD/fx0.clap" "$TD"
refused threads_no_load "needs --load stress" --profile --load-threads 2 "$TD/fx0.clap" "$TD"
refused rt_range "--rt must be" --profile --rt 100 "$TD/fx0.clap" "$TD"
refused value_missing "needs a value" --profile --cpu
refused recover_nan "--recover-ms must be" --profile --recover-ms 0 "$TD/fx0.clap" "$TD"
refused cpu_nan "--cpu must be" --profile --cpu -3 "$TD/fx0.clap" "$TD"
refused no_dir "usage:" --profile "$TD/fx0.clap"
check "usage lists --profile" "yes" "$(has '--profile' "$(cat "$TD/no_dir.out")")"

printf 'test_clap_render_profile: %d passed, %d failed\n' "$pass" "$fail"
[ "$fail" -eq 0 ]

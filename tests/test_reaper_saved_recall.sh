#!/usr/bin/env bash
# test_reaper_saved_recall.sh — prove that prompt-built CLAP parameter state
# survives a REAPER project save and reopen in a new REAPER process.
#
# For the drive-effect and reverb-effect prompt fixtures
# (tests/fixtures/prompts/*.txt) this harness:
#   1. generates Faust with `omarchy-studio synth prompt` and compiles the CLAP;
#   2. starts REAPER, sets every plugin parameter to a non-default value;
#   3. renders pre-save.wav inside that first process, then saves the project;
#   4. reopens the project in a new REAPER process and compares every exposed
#      parameter against the pre-save TSV within PARAM_TOL;
#   5. renders post-save.wav and requires sample agreement within AUDIO_TOL;
#   6. removes the serialized CLAP <STATE> block from a copy and requires the
#      same recall check to fail (the negative control).
#
# A missing REAPER binary is always SKIP, never PASS. Other host/toolchain
# prerequisites also skip rather than inventing evidence; the Arch CI job has
# them all. REAPER_DIR accepts either the tarball's REAPER directory or its
# parent. Set REAPER_DIRECT=1 to run a headless-libSwell REAPER without Xvfb.
set -u
cd "$(dirname "$0")/.." || exit 1

LABEL=test_reaper_saved_recall
PARAM_TOL=${PARAM_TOL:-1e-5}
AUDIO_TOL=${AUDIO_TOL:-1e-6}
TD=$(mktemp -d /tmp/reaper-saved-recall.XXXXXX)
trap 'rm -rf "$TD"' EXIT

log() { printf '%s: %s\n' "$LABEL" "$*"; }
skip() { printf '%s: SKIP - %s\n' "$LABEL" "$*"; exit 0; }
fail() { printf '%s: FAIL - %s\n' "$LABEL" "$*"; exit 1; }

# ---- required host and toolchain ---------------------------------------------------
reaper_bin=${REAPER:-}
if [ -z "$reaper_bin" ] && [ -n "${REAPER_DIR:-}" ]; then
  for cand in "$REAPER_DIR/reaper" "$REAPER_DIR/REAPER/reaper"; do
    [ -x "$cand" ] && { reaper_bin=$cand; break; }
  done
fi
if [ -z "$reaper_bin" ]; then reaper_bin=$(command -v reaper || true); fi
if [ -z "$reaper_bin" ] || ! [ -x "$reaper_bin" ]; then
  skip "REAPER binary missing"
fi

runner=()
if command -v xvfb-run >/dev/null; then
  runner=(xvfb-run -a)
elif [ "${REAPER_DIRECT:-0}" = 1 ]; then
  runner=()
else
  skip "xvfb-run missing (set REAPER_DIRECT=1 only for a headless-libSwell REAPER)"
fi

faust2clap=${FAUST2CLAP:-faust2clap}
command -v faust >/dev/null || skip "faust missing"
if [ -x "$faust2clap" ]; then
  :
elif command -v "$faust2clap" >/dev/null; then
  faust2clap=$(command -v "$faust2clap")
else
  skip "faust2clap missing"
fi
command -v cmake >/dev/null || skip "cmake missing"
command -v cc >/dev/null || skip "cc missing"
command -v python3 >/dev/null || skip "python3 missing"
CLAP_INCLUDE=${CLAP_INCLUDE:-/usr/include}
[ -f "$CLAP_INCLUDE/clap/clap.h" ] || skip "CLAP headers missing"
[ -n "${CLAP_SDK_DIR:-}" ] || skip "CLAP_SDK_DIR missing (faust2clap needs the CLAP SDK + clap-helpers headers)"

mkdir -p "$TD/bin" "$TD/cfg" "$TD/home" "$TD/plugins" "$TD/root"
cc -O2 -Wall -Wextra -Werror -I"$CLAP_INCLUDE" -o "$TD/bin/clap-validate" \
  packaging/omarchy-studio-base/clap-validate.c -ldl -lm || fail "clap-validate did not build"
python3 tools/clap_tone.py write "$TD/input.wav" --frequency 997 --seconds 1 --amplitude 0.25 --rate 48000 >/dev/null \
  || fail "could not write probe tone"

# linux_audio_mode=2 is REAPER's dummy audio device on Linux. The audio thread
# matters here: CLAP parameter changes are flushed through it before saving.
cat > "$TD/cfg/reaper.ini" <<'EOF'
[reaper]
linux_audio_mode=2
audiocfgopen=0
linux_audio_srate=48000
linux_audio_bsize=128
EOF
: > "$TD/cfg/reaper-clap-linux-x86_64.ini"

json_field() { # JSON on stdin, field name $1
  python3 -c 'import json,sys; print(json.load(sys.stdin)[sys.argv[1]])' "$1" 2>/dev/null
}

build_fixture() { # fixture
  local fixture=$1 prompt_file=tests/fixtures/prompts/$1.txt prompt
  local src=$TD/$fixture.dsp clap=$TD/$fixture.clap packaged=$TD/plugins/$fixture.clap meta id name
  prompt=$(cat "$prompt_file") || fail "cannot read $prompt_file"
  [ -n "$prompt" ] || fail "empty prompt fixture $prompt_file"
  log "PROMPT fixture=$fixture file=$prompt_file text=$prompt"
  OMARCHY_STUDIO_ROOT="$TD/root" bash packaging/omarchy-studio-base/omarchy-studio \
    synth prompt "$prompt" "$src" >"$TD/$fixture.prompt.log" 2>&1 || {
      cat "$TD/$fixture.prompt.log"; fail "prompt generation failed for $fixture"; }
  FAUST2CLAP=$faust2clap bash packaging/omarchy-studio-base/omarchy-studio \
    synth compile "$src" >"$TD/$fixture.compile.log" 2>&1 || {
      cat "$TD/$fixture.compile.log"; fail "faust2clap failed for $fixture"; }
  [ -f "$clap" ] || fail "compile did not produce $clap"
  cp "$clap" "$packaged"
  meta=$("$TD/bin/clap-validate" "$packaged" 2>/dev/null || true)
  id=$(printf '%s' "$meta" | json_field plugin)
  name=$(printf '%s' "$meta" | json_field name)
  [ -n "$id" ] && [ -n "$name" ] || fail "could not inspect $packaged"
  printf '[%s.clap]\n%s=0|%s (omarchy-studio synth prompt)\n' "$fixture" "$id" "$name" \
    >> "$TD/cfg/reaper-clap-linux-x86_64.ini"
  log "BUILT fixture=$fixture plugin=$id name=$name"
}

build_fixture drive-effect
build_fixture reverb-effect

run_create() { # fixture fxname targets
  local fixture=$1 fxname=$2 targets=$3 dir=$TD/$1 status=$TD/$1/create.status rc
  mkdir -p "$dir/render"
  timeout 90 env \
    HOME="$TD/home" CLAP_PATH="$TD/plugins" \
    STATUS="$status" FXNAME="$fxname" SET_PARAMS="$targets" \
    INPUT_WAV="$TD/input.wav" SAVE_RPP="$dir/saved.rpp" RENDER_DIR="$dir/render" \
    EXPECTED_TSV="$dir/expected.tsv" PARAM_TOL="$PARAM_TOL" \
    "${runner[@]}" "$reaper_bin" -newinst -nosplash -ignoreerrors \
    -cfgfile "$TD/cfg/reaper.ini" -new "$PWD/tests/fixtures/reaper/saved_recall_create.lua" \
    >"$dir/reaper-create.log" 2>&1
  rc=$?
  cat "$status" 2>/dev/null || true
  if grep -q '^CREATE_DONE' "$status" 2>/dev/null; then return 0; fi
  log "create exit=$rc fixture=$fixture"
  tail -20 "$dir/reaper-create.log" 2>/dev/null || true
  return 1
}

run_verify() { # fixture project status-name; returns 0 only on VERIFY_DONE
  local fixture=$1 project=$2 tag=$3 dir=$TD/$1 status rc
  status=$TD/$fixture/$tag.status
  timeout 90 env \
    HOME="$TD/home" CLAP_PATH="$TD/plugins" \
    STATUS="$status" EXPECTED_TSV="$dir/expected.tsv" RENDER_DIR="$dir/render" \
    PARAM_TOL="$PARAM_TOL" \
    "${runner[@]}" "$reaper_bin" -newinst -nosplash -ignoreerrors \
    -cfgfile "$TD/cfg/reaper.ini" "$project" "$PWD/tests/fixtures/reaper/saved_recall_verify.lua" \
    >"$dir/reaper-$tag.log" 2>&1
  rc=$?
  cat "$status" 2>/dev/null || true
  if grep -q '^VERIFY_DONE' "$status" 2>/dev/null; then return 0; fi
  log "verify exit=$rc fixture=$fixture tag=$tag"
  tail -20 "$dir/reaper-$tag.log" 2>/dev/null || true
  return 1
}

drop_state() { # saved.rpp negative.rpp
  python3 - "$1" "$2" <<'PY'
import sys

src, dst = sys.argv[1:]
lines = open(src, encoding="utf-8", errors="replace").read().splitlines(keepends=True)
out = []
removed = False
i = 0
while i < len(lines):
    line = lines[i]
    stripped = line.lstrip(" \t")
    indent = len(line) - len(stripped)
    if stripped.startswith("<STATE"):
        # An RPP chunk ends at the matching '>' at the same indent; nested
        # chunks inside it are indented deeper, so depth-aware removal never
        # leaves half of a state block behind.
        j = i + 1
        while j < len(lines):
            inner = lines[j].lstrip(" \t")
            inner_indent = len(lines[j]) - len(inner)
            if inner_indent == indent and inner.startswith(">"):
                break
            j += 1
        if j >= len(lines):
            raise SystemExit("unterminated CLAP <STATE> block in " + src)
        removed = True
        i = j + 1
        continue
    out.append(line)
    i += 1
if not removed:
    raise SystemExit("no serialized CLAP <STATE> block found in " + src)
open(dst, "w", encoding="utf-8").write("".join(out))
PY
}

check_fixture() { # fixture targets
  local fixture=$1 targets=$2 dir=$TD/$1 match negative_log fxname
  fxname="CLAP: $fixture"
  run_create "$fixture" "$fxname" "$targets" || fail "create/render/save failed for $fixture"
  [ -s "$dir/render/pre-save.wav" ] || fail "missing pre-save render for $fixture"
  grep -q '<STATE' "$dir/saved.rpp" || fail "saved project has no serialized CLAP state for $fixture"

  if ! run_verify "$fixture" "$dir/saved.rpp" positive; then
    fail "positive reopen verification failed for $fixture"
  fi
  [ -s "$dir/render/post-save.wav" ] || fail "missing post-save render for $fixture"
  match=$(python3 tools/clap_tone.py check-match "$dir/render/pre-save.wav" "$dir/render/post-save.wav" \
    --max-abs-diff "$AUDIO_TOL" 2>&1)
  local match_rc=$?
  log "AUDIO_COMPARE fixture=$fixture tolerance=$AUDIO_TOL $match"
  [ "$match_rc" -eq 0 ] || fail "post-save audio differs for $fixture"

  drop_state "$dir/saved.rpp" "$dir/negative.rpp" || fail "could not drop CLAP state for $fixture"
  if run_verify "$fixture" "$dir/negative.rpp" negative; then
    fail "negative control unexpectedly PASSED for $fixture after dropping plugin state"
  fi
  # The negative control is only evidence if the reopened project still loaded
  # the plugin and failed on a parameter mismatch, not on a broken file.
  if ! grep -q '^VERIFY_FAIL.*parameter [0-9][0-9]* .* differs after reopen' "$dir/negative.status" 2>/dev/null; then
    fail "negative control for $fixture did not fail on a recalled parameter"
  fi
  negative_log=$(grep '^VERIFY_FAIL' "$dir/negative.status" | head -1)
  log "NEGATIVE_CONTROL_EXPECTED_FAIL fixture=$fixture $negative_log"
  log "PASS fixture=$fixture param_tol=$PARAM_TOL audio_tol=$AUDIO_TOL"
}

# Prompt defaults: drive-effect "warm tape drive 65%" -> drive=65, mix=1;
# reverb-effect "cathedral reverb, mix 35%" -> mix=0.35.
check_fixture drive-effect 'drive=38;mix=0.47'
check_fixture reverb-effect 'mix=0.72'

# CI keeps the status logs and the rendered WAVs for debugging and receipts;
# local runs clean the scratch directory up. Only the fixture work (status logs,
# projects, renders) is kept — never REAPER's portable config tree.
if [ -n "${RECALL_ARTIFACT_DIR:-}" ]; then
  mkdir -p "$RECALL_ARTIFACT_DIR"
  cp -r "$TD"/drive-effect "$TD"/reverb-effect "$RECALL_ARTIFACT_DIR"/
  mkdir -p "$RECALL_ARTIFACT_DIR/cfg"
  cp "$TD"/cfg/reaper.ini "$TD"/cfg/reaper-clap-linux-x86_64.ini "$RECALL_ARTIFACT_DIR/cfg/"
  cp "$TD"/input.wav "$RECALL_ARTIFACT_DIR/"
fi

log "PASS all fixtures recalled saved parameters and renders; negative controls failed as required"

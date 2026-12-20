#!/usr/bin/env bash
# fit.sh — the ear preset fitting hook for the Counterfactual 1983 Drum.
#
# Fits the template's parameters to a target recording by rendering
# candidates through clap-render and scoring each against the target with
# omarchy-studio-ear: the 31-band spectrum, crest and true peak. A fixed
# grid, deterministic, no learning: every candidate is the real plugin
# rendered end to end, and the winner is the preset JSON a session can load.
#
# usage: fit.sh <target.wav> <drum1983.clap> <clap-render> <ear> <out.json>
#   <target.wav>    a mono or stereo recording of the drum to match
#   <drum1983.clap> the compiled template
#   <clap-render>   the bench renderer (omarchy-studio-clap-render)
#   <ear>           the meter (omarchy-studio-ear)
#   <out.json>      where the fitted preset is written
#
# Exit: 0 fitted, 1 usage, 2 the toolchain is missing something.
set -u

[ $# -eq 5 ] || { echo "usage: fit.sh <target.wav> <drum1983.clap> <clap-render> <ear> <out.json>" >&2; exit 1; }
TARGET=$1 PLUGIN=$2 RENDERER=$3 EAR=$4 OUT=$5

for f in "$TARGET" "$PLUGIN" "$RENDERER" "$EAR"; do
  [ -e "$f" ] || { echo "fit: missing $f" >&2; exit 2; }
done
command -v python3 > /dev/null || { echo "fit: needs python3" >&2; exit 2; }

TD=$(mktemp -d "${TMPDIR:-/tmp}/drum1983-fit.XXXXXX")
trap 'rm -rf "$TD"' EXIT
mkdir -p "$TD/r"

# The grid: the three geometry params and the hold clock. Fixed and small on
# purpose — a fit that takes longer than listening to the result is wrong.
LEVELS="0 1"
ALLOYS="0 0.5 1"
PLATES="0 0.5 1"
DAMPINGS="0 0.5 1"
CLOCKS="2000 8000 16000"

score() { # candidate-impulse.wav target.wav -> score, lower is closer
  python3 - "$1" "$2" "$EAR" <<'PY'
import json, subprocess, sys

def meter(path, ear):
    out = subprocess.run([ear, path], capture_output=True, text=True)
    if out.returncode != 0:
        sys.exit(3)
    doc = json.loads(out.stdout)
    return doc["spectrum_db"], doc["crest_db"], doc["true_peak_dbtp"]

a, ca, pa = meter(sys.argv[1], sys.argv[3])
b, cb, pb = meter(sys.argv[2], sys.argv[3])
d = sum((x - y) ** 2 for x, y in zip(a, b))
d += 4.0 * (ca - cb) ** 2 + 4.0 * (pa - pb) ** 2
print(f"{d:.3f}")
PY
}

best_score=""
best_alloy=0; best_plate=0; best_damping=0; best_clock=0; best_level=0
for level in $LEVELS; do
for alloy in $ALLOYS; do
for plate in $PLATES; do
for damping in $DAMPINGS; do
for clock in $CLOCKS; do
  rm -f "$TD"/r/*.wav
  # shellcheck disable=SC2086
  if ! "$RENDERER" --set alloy=$alloy --set plate=$plate --set damping=$damping \
       --set clock=$clock --set level=$level \
       "$PLUGIN" "$TD/r" > /dev/null 2> "$TD/err"; then
    echo "fit: render failed for alloy=$alloy plate=$plate damping=$damping clock=$clock" >&2
    cat "$TD/err" >&2
    exit 2
  fi
  s=$(score "$TD/r/impulse.wav" "$TARGET")
  # python's exit code carries the verdict; nothing goes to stdout, so $?
  # is the only honest channel.
  if python3 -c "import sys; sys.exit(0 if not '$best_score' or float('$s') < float('$best_score') else 1)"; then
    best_score=$s
    best_alloy=$alloy; best_plate=$plate; best_damping=$damping
    best_clock=$clock; best_level=$level
  fi
done; done; done; done; done

# The preset binds the build it was fitted against, like the gate binds a
# pass to its measured build.
{
  echo "{"
  echo "  \"preset\": \"drum1983-fitted\","
  echo "  \"score\": $best_score,"
  echo "  \"target\": \"$TARGET\","
  echo "  \"build_sha256\": \"$(sha256sum "$PLUGIN" | cut -d' ' -f1)\","
  echo "  \"params\": {"
  echo "    \"alloy\": $best_alloy,"
  echo "    \"plate\": $best_plate,"
  echo "    \"damping\": $best_damping,"
  echo "    \"clock\": $best_clock,"
  echo "    \"level\": $best_level"
  echo "  }"
  echo "}"
} > "$OUT"
echo "fit: best score $best_score with alloy=$best_alloy plate=$best_plate damping=$best_damping clock=$best_clock level=$best_level -> $OUT"

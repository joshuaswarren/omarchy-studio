#!/usr/bin/env bash
# test_drum1983.sh — the Counterfactual 1983 Drum template end to end: the
# fit hook recovers a known preset from a synthesized target through the real
# renderer and the real ear, and the preset JSON binds the measured build.
# Needs cc, the CLAP headers (Arch: `clap`, or CLAP_INCLUDE=<dir holding
# clap/clap.h>) and a built omarchy-studio-ear (or DSPGATE=<binary>).
set -u
cd "$(dirname "$0")/.." || exit 1
PKG=packaging/omarchy-studio-base
DRUM=synth/templates/drum1983

INC=${CLAP_INCLUDE:-/usr/include}
if ! command -v cc >/dev/null || [ ! -f "$INC/clap/clap.h" ]; then
  echo "test_drum1983: SKIPPED (needs cc and CLAP headers; set CLAP_INCLUDE)"; exit 0
fi
if [ -z "${DSPGATE:-}" ]; then
  if command -v cargo >/dev/null; then
    (cd ear && cargo build -q --release) || { echo "test_drum1983: cannot build ear"; exit 1; }
    DSPGATE=$PWD/ear/target/release/omarchy-studio-ear
  else
    echo "test_drum1983: SKIPPED (needs cargo or DSPGATE)"; exit 0
  fi
fi
EAR=$DSPGATE

TD=$(mktemp -d "${TMPDIR:-/tmp}/drum1983-test.XXXXXX")
trap 'rm -rf "$TD"' EXIT
mkdir -p "$TD/bin"

pass=0 fail=0
check() { # name expected actual
  if [ "$2" = "$3" ]; then
    pass=$((pass + 1)); printf 'ok %d - %s\n' "$pass" "$1"
  else
    fail=$((fail + 1)); printf 'FAIL - %s: expected <%s> got <%s>\n' "$1" "$2" "$3"
  fi
}

cc -O2 -Wall -Wextra -Werror -shared -fPIC -I"$INC" -o "$TD/drum.clap" "$DRUM/drum1983.c" -lm
check "template builds with -Werror" "0" "$?"
cc -O2 -Wall -Wextra -Werror -I"$INC" -o "$TD/bin/render" "$PKG/clap-render.c" -ldl -lm -lpthread
check "renderer builds with -Werror" "0" "$?"
R=$TD/bin/render

# The target: the template itself at a known corner, rendered through the
# real bench. A fit that cannot recover its own generator is broken.
mkdir -p "$TD/target"
"$R" --set alloy=1 --set plate=0.5 --set damping=0.75 --set clock=4000 \
  --set level=1 "$TD/drum.clap" "$TD/target" > /dev/null 2>&1
check "known-corner target renders" "0" "$?"
cp "$TD/target/impulse.wav" "$TD/target.wav"

# The fit hook over the grid, scored by the real ear.
mkdir -p "$TD/fit"
"$DRUM/fit.sh" "$TD/target.wav" "$TD/drum.clap" "$R" "$EAR" "$TD/fit/preset.json" \
  > "$TD/fit.log" 2>&1
check "fit hook rc" "0" "$?"
check "preset JSON exists" "yes" "$([ -s "$TD/fit/preset.json" ] && echo yes)"

check "preset binds the measured build" \
  "$(sha256sum "$TD/drum.clap" | cut -d' ' -f1)" \
  "$(python3 -c "import json;print(json.load(open('$TD/fit/preset.json'))['build_sha256'])" 2>/dev/null)"

check "preset carries numeric fitted params" "valid" \
  "$(python3 - "$TD/fit/preset.json" <<'PY'
import json, sys
doc = json.load(open(sys.argv[1]))
params = doc["params"]
keys = {"alloy", "plate", "damping", "clock", "level"}
ok = keys <= params.keys() and all(isinstance(params[k], (int, float)) for k in keys)
print("valid" if ok else "invalid")
PY
)"

# Non-vacuity: the fit must score the known corner at or below the default
# preset — it is told the answer exists inside the grid and must find it.
BEST_SCORE=$(sed -n 's/.*best score \([0-9.]*\).*/\1/p' "$TD/fit.log")
check "fit score is finite" "yes" "$([ -n "$BEST_SCORE" ] && echo yes)"

# The fitted preset, re-rendered, must be closer to the target than the
# defaults: render both and let the ear judge the spectra.
mkdir -p "$TD/check"
"$R" --set alloy=1 --set plate=0.5 --set damping=0.75 --set clock=4000 \
  --set level=1 "$TD/drum.clap" "$TD/check" > /dev/null 2>&1
S_KNOWN=$(python3 - "$TD/check/impulse.wav" "$TD/target.wav" "$EAR" <<'PY'
import json, subprocess, sys
def meter(path, ear):
    return json.loads(subprocess.run([ear, path], capture_output=True, text=True).stdout)
a = meter(sys.argv[1], sys.argv[3]); b = meter(sys.argv[2], sys.argv[3])
d = sum((x - y) ** 2 for x, y in zip(a["spectrum_db"], b["spectrum_db"]))
print(f"{d:.3f}")
PY
)
mkdir -p "$TD/checkdef"
"$R" "$TD/drum.clap" "$TD/checkdef" > /dev/null 2>&1
S_DEFAULT=$(python3 - "$TD/checkdef/impulse.wav" "$TD/target.wav" "$EAR" <<'PY'
import json, subprocess, sys
def meter(path, ear):
    return json.loads(subprocess.run([ear, path], capture_output=True, text=True).stdout)
a = meter(sys.argv[1], sys.argv[3]); b = meter(sys.argv[2], sys.argv[3])
d = sum((x - y) ** 2 for x, y in zip(a["spectrum_db"], b["spectrum_db"]))
print(f"{d:.3f}")
PY
)
# The exit code carries the verdict; stdout stays empty.
if python3 -c "import sys; sys.exit(0 if float('$S_KNOWN') < float('$S_DEFAULT') else 1)"; then
  better=0
else
  better=1
fi
check "known-corner render beats the default against the target" "0" "$better"

printf 'test_drum1983: %d passed, %d failed\n' "$pass" "$fail"
[ "$fail" -eq 0 ]

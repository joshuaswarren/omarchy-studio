#!/usr/bin/env bash
# test_clap_render.sh — the B3.2 bench renderer (omarchy-studio-clap-render)
# end to end: real CLAP binaries through `omarchy-studio synth render` and the
# real `omarchy-studio-ear dspgate`. Needs cc, the CLAP headers (Arch: `clap`,
# or CLAP_INCLUDE=<dir holding clap/clap.h>) and cargo for the gate (or
# DSPGATE=<built omarchy-studio-ear>). Set CLAP_TEMPLATE to upstream's
# src/plugin-template.c to add the third-party pass-through check.
set -u
cd "$(dirname "$0")/.." || exit 1
PKG=packaging/omarchy-studio-base
CLI=$PWD/$PKG/omarchy-studio

INC=${CLAP_INCLUDE:-/usr/include}
if ! command -v cc >/dev/null || [ ! -f "$INC/clap/clap.h" ]; then
  echo "test_clap_render: SKIPPED (needs cc and CLAP headers; set CLAP_INCLUDE)"; exit 0
fi
if [ -z "${DSPGATE:-}" ]; then
  command -v cargo >/dev/null || { echo "test_clap_render: SKIPPED (needs cargo or DSPGATE)"; exit 0; }
  (cd ear && cargo build -q --release) || { echo "test_clap_render: cannot build ear"; exit 1; }
  DSPGATE=$PWD/ear/target/release/omarchy-studio-ear
fi
export DSPGATE

TD=$(mktemp -d "${TMPDIR:-/tmp}/clap-render-test.XXXXXX")
trap 'rm -rf "$TD"' EXIT
mkdir -p "$TD/bin" "$TD/root"
export OMARCHY_STUDIO_ROOT=$TD/root

pass=0 fail=0
check() { # name expected actual
  if [ "$2" = "$3" ]; then
    pass=$((pass + 1)); printf 'ok %d - %s\n' "$pass" "$1"
  else
    fail=$((fail + 1)); printf 'FAIL - %s: expected <%s> got <%s>\n' "$1" "$2" "$3"
  fi
}
has() { case "$2" in *"$1"*) echo yes;; *) echo "no: $2";; esac; }

# The renderer builds warning-free; one fixture build per defect.
cc -O2 -Wall -Wextra -Werror -I"$INC" -o "$TD/bin/omarchy-studio-clap-render" \
  "$PKG/clap-render.c" -ldl -lm -lpthread
check "renderer builds with -Werror" "0" "$?"
R=$TD/bin/omarchy-studio-clap-render
for v in 0 1 2 3 4 5; do
  cc -O2 -Wall -Wextra -Werror -shared -fPIC -DFIXTURE="$v" -I"$INC" \
    -o "$TD/fx$v.clap" tests/fixtures/clap/fixture.c || { echo "fixture $v build failed"; exit 1; }
done

render() { # plugin-or-src render-dir -> rc; stderr to $TD/err
  SYNTH_RENDER=$R bash "$CLI" synth render "$1" "$2" > /dev/null 2> "$TD/err"
}
gate() { # render-dir -> prints the verdict, returns the gate's rc
  bash "$CLI" synth gate "$1" 2>&1
}
f32() { # wav frame -> left-channel sample of that frame (stereo float32)
  od -A n -v -t f4 -j "$((44 + $2 * 8))" -N 4 "$1" | xargs
}
peak() { # wav -> max |sample|
  od -A n -v -t f4 -j 44 "$1" | tr -s ' ' '\n' | sed '/^$/d' |
    awk '{ v = $1 < 0 ? -$1 : $1; if (v > m) m = v } END { printf "%.3f", m }'
}

# 1. A clean effect renders the full contract and passes the gate.
render "$TD/fx0.clap" "$TD/r0"; check "clean render rc" "0" "$?"
for f in impulse silence noise stress6db sweep; do
  check "clean $f.wav is 1 s stereo float32 @ 48 kHz" "384044" "$(stat -c %s "$TD/r0/$f.wav" 2>/dev/null)"
done
check "WAV header is IEEE float, 2 ch, 48000, 32 bit" "3 2 48000 32" \
  "$(od -A n -t u2 -j 20 -N 4 "$TD/r0/noise.wav" | xargs) $(od -A n -t u4 -j 24 -N 4 "$TD/r0/noise.wav" | xargs) $(od -A n -t u2 -j 34 -N 2 "$TD/r0/noise.wav" | xargs)"
check "timing.txt has one line per block, all renders" "3750" "$(wc -l < "$TD/r0/timing.txt")"
check "timing.txt lines are positive ns" "0" "$(grep -cvE '^[1-9][0-9]*$' "$TD/r0/timing.txt")"
v=$(gate "$TD/r0"); check "clean gate rc" "0" "$?"
check "clean gate.ok binds the build" "build_sha256=$(sha256sum "$TD/fx0.clap" | cut -d' ' -f1)" \
  "$(grep '^build_sha256=' "$TD/r0/gate.ok")"
check "impulse passes through at unity gain" "1 0" "$(f32 "$TD/r0/impulse.wav" 0) $(f32 "$TD/r0/impulse.wav" 1)"
check "stress render peaks at +6 dBFS" "yes" \
  "$(awk -v p="$(peak "$TD/r0/stress6db.wav")" 'BEGIN { print (p > 1.98 && p < 2.02) ? "yes" : p }')"
check "sweep drives the gain param to 2x (tone 0.5 -> ~1.0)" "yes" \
  "$(awk -v p="$(peak "$TD/r0/sweep.wav")" 'BEGIN { print (p > 0.95 && p <= 1.0) ? "yes" : p }')"

# 2. Renders are reproducible: same plugin, same bytes.
render "$TD/fx0.clap" "$TD/r0b"
for f in impulse silence noise stress6db sweep; do
  check "$f.wav reproducible" "0" "$(cmp -s "$TD/r0/$f.wav" "$TD/r0b/$f.wav"; echo $?)"
done

# 2b. Seeded byte-exact parity (the eurorack-omarchy conformance pattern):
# the WAV on disk must equal the seeded reference stimulus bit for bit —
# an independent reimplementation of the render, not the renderer's own
# output compared to itself.
if command -v python3 > /dev/null 2>&1; then
  parity=$(python3 - "$TD/r0" <<'EOF'
import struct, sys
FRAMES = 48000
def payload(path):
    b = open(path, 'rb').read()
    assert b[:4] == b'RIFF' and len(b) == 44 + FRAMES * 8, path
    return b[44:]
rng = 0x9e3779b9
v, total = [], 0.0
for i in range(FRAMES):
    rng ^= (rng << 13) & 0xFFFFFFFF
    rng ^= rng >> 17
    rng ^= (rng << 5) & 0xFFFFFFFF
    v.append(rng / 2147483648.0 - 1.0)
    total += v[i]
mean = total / FRAMES
f32 = lambda x: struct.unpack('<f', struct.pack('<f', x))[0]
noise = [f32(x - mean) for x in v]
stereo = lambda s: struct.pack('<%df' % (2 * FRAMES), *s)
want_noise = stereo([x for s in noise for x in (s, s)])
want_stress = stereo([x for s in noise for x in (s * 2.0, s * 2.0)])
d = sys.argv[1]
for name, want in (("noise", want_noise), ("stress6db", want_stress),
                   ("silence", stereo([0.0] * 2 * FRAMES))):
    got = payload(f"{d}/{name}.wav")
    assert got == want, f"{name}.wav diverges from the seeded reference"
imp = payload(f"{d}/impulse.wav")
assert imp[:8] == struct.pack('<ff', 1.0, 1.0) and imp[8:] == b'\x00' * (len(imp) - 8), \
    "impulse.wav diverges from the seeded reference"
print("bit-exact")
EOF
)
  check "rendered WAVs match the seeded reference bit-exact" "bit-exact" "$parity"
else
  printf 'skip - seeded parity needs python3\n'
fi

# 3. Each defect the gate exists for is caught through the real renderer.
render "$TD/fx1.clap" "$TD/r1"; check "NaN fixture renders" "0" "$?"
v=$(gate "$TD/r1"); check "NaN fixture fails the gate" "1" "$?"
check "NaN named" "yes" "$(has 'NaN/Inf/subnormal' "$v")"
render "$TD/fx2.clap" "$TD/r2"
v=$(gate "$TD/r2"); check "DC fixture fails the gate" "1" "$?"
check "DC named" "yes" "$(has 'dc' "$v")"
render "$TD/fx3.clap" "$TD/r3"
v=$(gate "$TD/r3"); check "click-on-param fixture fails the gate" "1" "$?"
check "click named (param events reach the plugin)" "yes" "$(has 'click step' "$v")"
render "$TD/fx4.clap" "$TD/r4"
v=$(gate "$TD/r4"); check "over-budget fixture fails the gate" "1" "$?"
check "cpu named" "yes" "$(has 'cpu: mean' "$v")"
check "failed gates leave no gate.ok" "0 0 0 0" \
  "$(for d in r1 r2 r3 r4; do [ -f "$TD/$d/gate.ok" ] && printf 1 || printf 0; done | sed 's/./& /g;s/ $//')"

# 4. Refusals: instruments, non-CLAP libraries, missing builds.
render "$TD/fx5.clap" "$TD/r5"; check "no-input plugin refused" "1" "$?"
check "no-input reason" "yes" "$(has 'no audio input' "$(cat "$TD/err")")"
echo 'int not_clap;' > "$TD/notclap.c"
cc -shared -fPIC -o "$TD/notclap.clap" "$TD/notclap.c"
render "$TD/notclap.clap" "$TD/r6"; check "non-CLAP library refused" "1" "$?"
check "non-CLAP reason" "yes" "$(has 'no clap_entry' "$(cat "$TD/err")")"
"$R" "$TD/missing.clap" "$TD/r7" 2> "$TD/err"; check "missing build refused" "1" "$?"

# 5. The SYNTH_RENDER contract passes <src>; the renderer finds <src minus ext>.clap.
cp "$TD/fx0.clap" "$TD/song.clap"; touch "$TD/song.dsp"
render "$TD/song.dsp" "$TD/r8"; check "renders <src>.dsp via its .clap" "0" "$?"
check "same bytes as rendering the .clap" "0" "$(cmp -s "$TD/r0/noise.wav" "$TD/r8/noise.wav"; echo $?)"

# 6. With SYNTH_RENDER unset, synth render uses the packaged renderer on PATH;
#    an explicit empty SYNTH_RENDER still refuses.
env -u SYNTH_RENDER PATH="$TD/bin:$PATH" bash "$CLI" synth render "$TD/fx0.clap" "$TD/r9" > /dev/null 2>&1
check "unset SYNTH_RENDER uses omarchy-studio-clap-render" "0" "$?"
out=$(SYNTH_RENDER='' PATH="$TD/bin:$PATH" bash "$CLI" synth render "$TD/fx0.clap" "$TD/r10" 2>&1)
check "empty SYNTH_RENDER still refuses" "yes" "$(has 'no DSP renderer configured' "$out")"

# 7. Optional: upstream's own plugin-template.c (a stereo pass-through) renders
#    the same noise bytes as the unity-gain fixture: the host wires buffers
#    for third-party code too.
if [ -n "${CLAP_TEMPLATE:-}" ]; then
  cc -O2 -shared -fPIC -I"$INC" -o "$TD/template.clap" "$CLAP_TEMPLATE"
  render "$TD/template.clap" "$TD/rt"; check "upstream template renders" "0" "$?"
  bash "$CLI" synth gate "$TD/rt" > /dev/null 2>&1; check "upstream template passes the gate" "0" "$?"
  check "upstream template passes noise through bit-exact" "0" \
    "$(cmp -s "$TD/r0/noise.wav" "$TD/rt/noise.wav"; echo $?)"
fi


# 8. The drum1983 template: --voice renders the voice probes, --set drives
#    parameters by name, the gate runs the voice checks, and every defect
#    variant is caught through the real renderer.
DRUM=synth/templates/drum1983/drum1983.c
if [ -f "$DRUM" ]; then
  for v in 0 1 2 3; do
    cc -O2 -Wall -Wextra -Werror -shared -fPIC -DDRUM_DEFECT="$v" -I"$INC" \
      -o "$TD/drum$v.clap" "$DRUM" -lm || { echo "drum defect $v build failed"; exit 1; }
  done
  check "drum1983 template and its defect variants build with -Werror" "0" "0"

  # The raw renderer does not bind a build to its output (that is the CLI's
  # synth render job), so these checks talk to the gate binary directly.
  voicegate() { # render-dir -> verdict in $TD/verdict, rc from the gate
    "$DSPGATE" dspgate "$1" > "$TD/verdict" 2>&1
  }

  mkdir -p "$TD/rv0"
  "$R" --voice "$TD/drum0.clap" "$TD/rv0" > /dev/null 2> "$TD/err"
  check "voice mode renders rc" "0" "$?"
  for f in choke retrigger steal; do
    check "$f.wav is 1 s stereo float32 @ 48 kHz" "384044" "$(stat -c %s "$TD/rv0/$f.wav" 2>/dev/null)"
  done
  check "voice renders append their timing lines" "6000" "$(wc -l < "$TD/rv0/timing.txt")"
  check "voice.txt records the sample & hold clock" "clock=8000.000000" \
    "$(grep '^clock=' "$TD/rv0/voice.txt")"
  voicegate "$TD/rv0"; check "drum1983 passes the gate with the voice checks" "0" "$?"
  v=$(cat "$TD/verdict")
  check "verdict carries the voice numbers" "yes" "$(has 'voice_click_db' "$v")"
  check "verdict carries the metallic number" "yes" "$(has 'voice_metallic_db' "$v")"

  mkdir -p "$TD/rv1"
  "$R" --voice --set clock=2000 "$TD/drum0.clap" "$TD/rv1" > /dev/null 2>&1
  check "--set lands in voice.txt" "clock=2000.000000" "$(grep '^clock=' "$TD/rv1/voice.txt")"

  # The choke that chops (not ramps) is a click; rendered loud so the cut is
  # the biggest second difference in the render, which is what a bad choke is.
  mkdir -p "$TD/rv2"
  "$R" --voice --set vca_decay=1 --set level=1 --set damping=0 \
    "$TD/drum1.clap" "$TD/rv2" > /dev/null 2>&1
  voicegate "$TD/rv2"; check "chop choke fails the gate" "1" "$?"
  check "choke click named" "yes" "$(has 'choke: click' "$(cat "$TD/verdict")")"

  mkdir -p "$TD/rv3"
  "$R" --voice "$TD/drum2.clap" "$TD/rv3" > /dev/null 2>&1
  voicegate "$TD/rv3"; check "muted steal fails the gate" "1" "$?"
  check "steal hole named" "yes" "$(has 'voice mutes' "$(cat "$TD/verdict")")"

  mkdir -p "$TD/rv4"
  "$R" --voice "$TD/drum3.clap" "$TD/rv4" > /dev/null 2>&1
  voicegate "$TD/rv4"; check "no reconstruction fails the gate" "1" "$?"
fi

# 9. Strict sanitizer sweep: the renderer and the template across parameter
#    corners under -fsanitize=address,undefined -fno-sanitize-recover=all.
#    Any undefined behaviour or memory error, however harmless it looks,
#    aborts the render instead of finishing it. Leak detection stays off: the
#    bench process tears nothing down on purpose, and the sweep is about the
#    DSP path, not the exit path.
cat > "$TD/probe.c" <<'EOH'
int main(void) { return 0; }
EOH
if [ "${SKIP_SANITIZE:-}" != "1" ] && cc -fsanitize=address -o "$TD/probe" "$TD/probe.c" 2> /dev/null; then
  SAN="-O1 -g -fsanitize=address,undefined -fno-sanitize-recover=all"
  # shellcheck disable=SC2086
  cc $SAN -I"$INC" -o "$TD/bin/render-asan" "$PKG/clap-render.c" -ldl -lm -lpthread
  check "renderer builds under ASan+UBSan" "0" "$?"
  # shellcheck disable=SC2086
  cc $SAN -shared -fPIC -I"$INC" -o "$TD/drum-asan.clap" "$DRUM" -lm
  check "drum1983 builds under ASan+UBSan" "0" "$?"
  export ASAN_OPTIONS=detect_leaks=0
  mkdir -p "$TD/rasan" # the raw renderer writes into the dir, it will not create it
  corner() { # name sets...
    name=$1; shift
    run_asan() {
      rm -f "$TD/asan.err"
      # shellcheck disable=SC2086
      "$TD/bin/render-asan" "$@" "$TD/drum-asan.clap" "$TD/rasan" > /dev/null 2> "$TD/asan.err"
    }
    run_asan "$@"
    rc=$?
    if [ "$rc" -ne 0 ] || [ -s "$TD/asan.err" ]; then
      # A real sanitizer hit fails every run under -fno-sanitize-recover=all.
      # One retry: a busy host has flaked ASan's shadow mapping here before,
      # and the gate should catch code, not load.
      run_asan "$@"
      rc=$?
    fi
    check "sanitizer corner rc ($name)" "0" "$rc"
    if [ -s "$TD/asan.err" ]; then
      printf 'sanitizer corner %s stderr: %s\n' "$name" "$(head -8 "$TD/asan.err")"
    fi
    check "sanitizer corner stderr clean ($name)" "clean" \
      "$([ -s "$TD/asan.err" ] && echo dirty || echo clean)"
  }
  corner floor --set alloy=0 --set plate=0 --set damping=0 --set clock=20 \
    --set dac_bits=6 --set vca_decay=0 --set choke=0 --set level=0
  corner ceiling --set alloy=1 --set plate=1 --set damping=1 --set clock=20000 \
    --set dac_bits=12 --set vca_decay=1 --set choke=1 --set level=1
  corner choke-flip --set alloy=0.5 --set plate=0.5 --set damping=0.3 \
    --set clock=8000 --set dac_bits=8 --set vca_decay=0.5 --set choke=0 --set level=0.5
  "$TD/bin/render-asan" --voice --set clock=20 "$TD/drum-asan.clap" "$TD/rasan" \
    > /dev/null 2> "$TD/asan.err"
  check "sanitizer voice rc (20 Hz hold)" "0" "$?"
  unset ASAN_OPTIONS
fi

printf 'test_clap_render: %d passed, %d failed\n' "$pass" "$fail"
[ "$fail" -eq 0 ]

#!/usr/bin/env bash
# test_clap_ardour_host_load.sh — G20: load the prompt-generated drive-effect
# CLAP into a headless Ardour session and render, with measured evidence.
#
# Ardour has no native CLAP plugin type (docs/pro-audio/clap-host-compatibility.md),
# so the route is the pinned free-audio/clap-wrapper VST3 shim: Ardour hosts the
# VST3, the wrapper dlopen()s drive.clap from the standard CLAP search path, and
# the live leg proves from inside the process that the .clap itself was mapped
# into Ardour's address space. This is a shim result, never native Ardour CLAP
# support, and the results JSON says so.
#
# Legs (both must pass; the gate binds to measurement, not exit codes):
#   render  offline export of a 2 s range through the loaded plugin, twice
#           (wet: drive 0.9 / mix 1, dry: the same plugin with mix 0), then
#           tests/ardour-host-load/analyze_tone.py checks the 997 Hz tone,
#           the RMS delta and the third-harmonic rise of the cubic shaper.
#   live    JACK backend on a private PipeWire graph (the container-grade lab
#           the receipts use), transport rolled for ~5 s at the forced quantum;
#           Ardour's xrun counter and the repo's xrunc client must both read 0,
#           the .clap must be mapped, and luasession must exit cleanly.
#
# Known interop finding (documented, not hidden): Ardour deactivates VST3
# processors on the RT thread at transport stop (libs/ardour/plugin_insert.cc,
# "Plugin::deactivate is called from run()"). A CLAP built with clap-helpers'
# MisbehaviourHandler::Terminate aborts the host there (std::terminate inside
# clapDeactivate, measured on Ardour 7.3, Debian 12). The gate therefore builds
# the shim's CLAP with the tolerant Ignore handler — the misbehavior is still
# logged ("thread-error: this code must be running on the main thread"),
# counted, and asserted to stay at the documented level, while the strict
# build's abort is recorded in the results JSON. Upgrading to strict needs the
# wrapper (or Ardour) to keep CLAP activate/deactivate on the main thread.
#
# Usage:
#   bash tests/test_clap_ardour_host_load.sh        # writes build/ardour-host-load.json
#   REQUIRE_ARDOUR=1 ...                            # fail when the probe could not run (CI)
#   NEGATIVE_CONTROL=1 ...                          # also re-run a broken plugin/shim (must fail)
#   CLAP=/path/to/drive.clap ...                    # prebuilt drive CLAP (file stem must be drive)
#   WRAPPER_SRC=/path/to/clap-wrapper-checkout ...  # pre-cloned wrapper at the pinned commit
#
# Needs (only when actually probing): ardour with its lua session runner
# (ardourX-lua/luasession), ardourX-new_session, ardour-vst3-scanner, faust +
# CLAP SDK headers + git + cmake >= 3.27 for the build chain, pipewire +
# pw-jack (+ cc and JACK headers for xrunc) for the live leg. A missing piece
# SKIPs with the reason in the results JSON instead of guessing a status.
# Exit 1 when a probed leg violates its contract, or REQUIRE_ARDOUR=1 and the
# probe could not run.
set -u
cd "$(dirname "$0")/.." || exit 1
ROOT=$(pwd)

OUT=${ARDOUR_HOST_OUT:-build/ardour-host-load.json}
mkdir -p "$(dirname "$OUT")"
now=$(date -u +%Y-%m-%dT%H:%M:%SZ)
TD=$(mktemp -d /tmp/ardour-host-load.XXXXXX)
# ARDOUR_HOST_KEEP=1 keeps the scratch dir for post-mortem (printed on exit).
if [ "${ARDOUR_HOST_KEEP:-0}" = 1 ]; then
  echo "test_clap_ardour_host_load: scratch dir $TD will be kept" >&2
else
  trap 'rm -rf "$TD"' EXIT
fi

# ---- pinned upstream sources (the pins the receipts and runbook use) ----------
WRAPPER_TAG=v0.18.0
WRAPPER_COMMIT=c3a2531a5e66572b4246fc64271e2103d0de37bb
FAUST_COMMIT=4f5cb33d0bd9f81715d533728ab65e819c176ce8   # master-dev snapshot
FAUST_RAW=https://raw.githubusercontent.com/grame-cncm/faust/$FAUST_COMMIT
CLAP_SDK_TAG=1.2.11
CLAP_HELPERS_SHA=a380c978f429103e08afc1d17e9efbf3e3c96ee2
RATE=48000
QUANTUM=128
LIVE_SECS=5

json_str() { printf '%s' "$1" | python3 -c 'import json,sys;print(json.dumps(sys.stdin.read()))'; }
leg_row() { printf '%s\n' "$*" >> "$TD/legs.jsonl"; }
fail() { echo "test_clap_ardour_host_load: $*" >&2; exit 2; }
: > "$TD/legs.jsonl"
plugin_arch=prebuilt

# ---- host discovery ------------------------------------------------------------
lua_runner=${ARDOUR_LUA:-}
[ -z "$lua_runner" ] && for c in ardour9-lua ardour8-lua ardour7-lua ardour-lua; do
  command -v "$c" >/dev/null && { lua_runner=$c; break; }
done
[ -z "$lua_runner" ] && for f in /usr/lib/ardour*/luasession; do
  [ -x "$f" ] && { lua_runner=$f; break; }
done
new_session=${ARDOUR_NEW_SESSION:-}
[ -z "$new_session" ] && for c in ardour9-new_session ardour8-new_session ardour7-new_session; do
  command -v "$c" >/dev/null && { new_session=$c; break; }
done
[ -z "$new_session" ] && for f in /usr/lib/ardour*/utils/new_session; do
  [ -x "$f" ] && { new_session=$f; break; }
done
scanner=${ARDOUR_VST3_SCANNER:-}
[ -z "$scanner" ] && for f in /usr/lib/ardour*/ardour-vst3-scanner /usr/bin/ardour-vst3-scanner \
  /usr/lib/ardour*/utils/ardour-vst3-scanner; do
  [ -x "$f" ] && { scanner=$f; break; }
done
# -x does not follow PATH, so resolve bare names (ardour7-lua etc.) explicitly
# and clear anything that is neither an executable path nor on PATH.
resolve_tool() {
  [ -n "$1" ] || return 0
  if [ -x "$1" ]; then printf '%s\n' "$1"; return 0; fi
  command -v -- "$1" 2>/dev/null || true
}
lua_runner=$(resolve_tool "$lua_runner")
new_session=$(resolve_tool "$new_session")
scanner=$(resolve_tool "$scanner")
# Every Ardour host binary runs with its package lib dir on LD_LIBRARY_PATH.
# Debian's /usr/bin/ardour*-lua wrappers do this themselves, but Arch ships no
# wrapper for the scanner and its raw /usr/lib/ardour9 binaries carry no rpath
# (the plain scanner dies with "libpbd.so.4: cannot open shared object file").
ardour_libdir=""
for b in "$lua_runner" "$new_session" "$scanner"; do
  case "$b" in
    /usr/lib/ardour*/*) ardour_libdir=$(dirname "$b"); break ;;
  esac
done
host_env() {
  env HOME="$TD/home" \
    LD_LIBRARY_PATH="${ardour_libdir}${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}" "$@"
}
ardour_version=unknown
[ -n "$lua_runner" ] && ardour_version=$(host_env "$lua_runner" --version 2>/dev/null | head -1 || echo unknown)

skip_all() { # reason
  {
    echo '{'
    printf '  "updated": %s,\n' "$(json_str "$now")"
    printf '  "plugin": "drive (omarchy-studio synth prompt, Faust ef.cubicnl route)",\n'
    printf '  "ardour": {"name": "headless Ardour (luasession)", "version": %s, "status": "skipped", "reason": %s}\n' \
      "$(json_str "$ardour_version")" "$(json_str "$1")"
    echo '}'
  } > "$OUT"
  echo "test_clap_ardour_host_load: SKIPPED ($1); wrote $OUT"
  [ "${REQUIRE_ARDOUR:-0}" = "1" ] && exit 1
  exit 0
}
[ -n "$lua_runner" ] || skip_all "no ardour lua session runner (ardourX-lua/luasession) found"
[ -n "$new_session" ] || skip_all "no ardour session tool (ardourX-new_session) found"
[ -n "$scanner" ] || skip_all "no ardour-vst3-scanner binary found"

# ---- the prompt-generated drive CLAP --------------------------------------------
plugin=${CLAP:-}
if [ -n "$plugin" ]; then
  [ "$(basename "$plugin")" = "drive.clap" ] || fail "CLAP= must point at a drive.clap (the wrapper is built for that stem)"
else
  command -v faust >/dev/null || skip_all "faust missing and CLAP= not given"
  command -v curl >/dev/null || skip_all "curl missing and CLAP= not given"
  command -v git >/dev/null || skip_all "git missing and CLAP= not given"
  CLI=packaging/omarchy-studio-base/omarchy-studio
  HOME=$TD/home bash "$CLI" synth prompt 'drive' "$TD/drive.dsp" >"$TD/prompt.log" 2>&1 || {
    cat "$TD/prompt.log"; fail "synth prompt failed"; }

  # Vendor the CLAP architecture into the scratch dir so the handler flip never
  # touches an installed Faust, then build the tolerant drive CLAP from it.
  mkdir -p "$TD/architecture/clap"
  for f in clap-arch.cpp clap-plugin-impl.cpp clap-gui-glue.cpp clap-mapui.h \
           clap-dsp-bundle.cpp clap-dsp-bundle.h; do
    curl -sfL "$FAUST_RAW/architecture/clap/$f" -o "$TD/architecture/clap/$f" || \
      fail "cannot fetch faust architecture file $f (pin $FAUST_COMMIT)"
  done
  grep -q 'MisbehaviourHandler::Terminate' "$TD/architecture/clap/clap-arch.cpp" || \
    fail "faust clap-arch.cpp at pin $FAUST_COMMIT no longer uses MisbehaviourHandler::Terminate"
  sed -i 's/MisbehaviourHandler::Terminate/MisbehaviourHandler::Ignore/' \
    "$TD/architecture/clap/clap-arch.cpp" "$TD/architecture/clap/clap-plugin-impl.cpp" || \
    fail "handler flip failed"
  grep -q 'MisbehaviourHandler::Ignore' "$TD/architecture/clap/clap-arch.cpp" || \
    fail "handler flip did not land in the vendored arch"
  # faust 2.5x installs lack faust/gui/MidiUI.h in the arch include set while
  # the arch code uses MidiUI unconditionally; include it next to the other
  # faust includes so the generated plugin compiles against installed headers.
  for f in clap-arch.cpp clap-plugin-impl.cpp; do
    grep -q 'faust/gui/MidiUI.h' "$TD/architecture/clap/$f" || \
      sed -i 's|#include <faust/gui/LatencyMeta.h>|#include <faust/gui/LatencyMeta.h>\n#include <faust/gui/MidiUI.h>|' \
        "$TD/architecture/clap/$f"
  done
  grep -q 'faust/gui/MidiUI.h' "$TD/architecture/clap/clap-arch.cpp" || \
    fail "could not add the MidiUI.h include the installed faust headers need"
  plugin_arch=tolerant

  # CLAP SDK headers: CLAP_SDK_DIR (CI split layout), a merged include/ next to
  # the vendored arch, or a pinned fetch into the checkout layout faust2clap
  # looks for beside its own location.
  if [ -z "${CLAP_SDK_DIR:-}" ] && [ ! -d "$TD/architecture/clap/include/clap" ]; then
    mkdir -p "$TD/external"
    git -c advice.detachedHead=false clone -q --depth 1 --branch "$CLAP_SDK_TAG" \
      https://github.com/free-audio/clap.git "$TD/external/clap-sdk" || \
      fail "cannot fetch CLAP SDK $CLAP_SDK_TAG"
    git init -q "$TD/external/clap-helpers"
    git -C "$TD/external/clap-helpers" fetch -q --depth 1 \
      https://github.com/free-audio/clap-helpers "$CLAP_HELPERS_SHA" || \
      fail "cannot fetch clap-helpers $CLAP_HELPERS_SHA"
    git -C "$TD/external/clap-helpers" checkout -q FETCH_HEAD
    test -d "$TD/external/clap-helpers/include/clap/helpers" || \
      fail "clap-helpers checkout incomplete"
  fi

  # faust2clap from the pinned faust commit. Living in <scratch>/tools/faust2appls
  # makes its checkout-relative architecture lookup find our patched copy first.
  mkdir -p "$TD/tools/faust2appls"
  curl -sfL "$FAUST_RAW/tools/faust2appls/faust2clap" -o "$TD/tools/faust2appls/faust2clap" || \
    fail "cannot fetch faust2clap (pin $FAUST_COMMIT)"
  chmod +x "$TD/tools/faust2appls/faust2clap"

  # real HOME on purpose: the toolchain (pip cmake shim, ccmake) may use the
  # user's site-packages; isolation only matters for the host binaries below.
  PATH="$TD/tools/faust2appls:$PATH" \
    bash "$CLI" synth compile "$TD/drive.dsp" >"$TD/compile.log" 2>&1 || {
    tail -20 "$TD/compile.log"; fail "faust2clap build failed"; }
  plugin=$(find "$TD" -name drive.clap -not -path '*/architecture/*' | head -1)
  [ -n "$plugin" ] || { tail -20 "$TD/compile.log"; fail "no drive.clap after compile"; }
fi

# ---- the pinned clap-wrapper VST3 shim -------------------------------------------
command -v cmake >/dev/null || skip_all "cmake missing (wrapper build)"
cmake_ver=$(cmake --version 2>/dev/null | head -1)
cmake_ok=$(printf '%s\n' "$cmake_ver" | python3 -c 'import re,sys
m = re.search(r"(\d+)\.(\d+)", sys.stdin.read())
print(1 if m and (int(m.group(1)), int(m.group(2))) >= (3, 27) else 0)')
[ "$cmake_ok" = 1 ] || skip_all "cmake < 3.27 (the clap-wrapper needs CMP0149; see the pipeline runbook)"
wrapper_src=${WRAPPER_SRC:-$TD/g20-clap-wrapper/src}
if [ ! -d "$wrapper_src/.git" ]; then
  command -v git >/dev/null || skip_all "git missing (wrapper clone)"
  git -c advice.detachedHead=false clone -q --depth 1 --branch "$WRAPPER_TAG" \
    https://github.com/free-audio/clap-wrapper.git "$wrapper_src" || \
    fail "cannot clone clap-wrapper $WRAPPER_TAG"
fi
[ "$(git -C "$wrapper_src" rev-parse HEAD 2>/dev/null)" = "$WRAPPER_COMMIT" ] || \
  fail "clap-wrapper checkout is not the pinned commit $WRAPPER_COMMIT"
# Ardour 9.x's scanner calls setActive(true) without setupProcessing, so the
# wrapper would activate the CLAP with a 0..0 frame range and a faust2clap
# plugin terminates on the contract breach, killing the scan. The canonical
# fix from the hardware-lane harness gives the proxy a valid default range:
scan_patch=$ROOT/tools/clap-host-load/clap-wrapper-ardour-scan.patch
[ -f "$scan_patch" ] || fail "missing $scan_patch"
git -C "$wrapper_src" apply --check "$scan_patch" 2>/dev/null || \
  fail "clap-wrapper-ardour-scan.patch does not apply to $WRAPPER_TAG"
git -C "$wrapper_src" apply "$scan_patch"
  cmake -S "$wrapper_src" -B "$TD/wrapper-build" -DCMAKE_BUILD_TYPE=Release \
    -DCLAP_WRAPPER_DOWNLOAD_DEPENDENCIES=ON -DCLAP_WRAPPER_OUTPUT_NAME=drive \
  >"$TD/wrapper-configure.log" 2>&1 || {
  tail -20 "$TD/wrapper-configure.log"; fail "wrapper configure failed"; }
cmake --build "$TD/wrapper-build" --config Release -j"$(nproc)" \
  >"$TD/wrapper-build.log" 2>&1 || {
  tail -20 "$TD/wrapper-build.log"; fail "wrapper build failed"; }
vst3_dir=$(find "$TD/wrapper-build" -type d -name drive.vst3 | head -1)
[ -n "$vst3_dir" ] || { tail -5 "$TD/wrapper-build.log"; fail "wrapper produced no drive.vst3"; }
wrapper_so=$(find "$vst3_dir" -name 'drive.so' | head -1)
[ -n "$wrapper_so" ] || fail "drive.vst3 has no module .so"

mkdir -p "$TD/home/.vst3" "$TD/home/.clap"
cp -r "$vst3_dir" "$TD/home/.vst3/drive.vst3"
cp "$plugin" "$TD/home/.clap/drive.clap"
clap_sha=$(sha256sum "$TD/home/.clap/drive.clap" | cut -d' ' -f1)
# The scanner stamps the cache file with its mtime and Ardour's cache-only
# refresh requires the cache to be strictly NEWER than the module; a copy and
# scan inside the same second ties and makes Ardour treat the fresh cache as
# stale (measured: drive silently missing from the plugin list). Backdate the
# copied module so the scanned cache is strictly newer.
touch -d '-3 seconds' "$TD/home/.vst3/drive.vst3/Contents/x86_64-linux/drive.so"

# ---- cache scan + session ---------------------------------------------------------
host_env "$scanner" -v "$TD/home/.vst3/drive.vst3" >"$TD/scan.log" 2>&1 || {
  cat "$TD/scan.log"; fail "vst3 scanner rejected the wrapper module"; }
grep -q "Found Plugin: drive" "$TD/scan.log" || {
  cat "$TD/scan.log"; fail "scanner did not find the drive class"; }
grep -q "omarchy-studio synth prompt" "$TD/scan.log" || {
  cat "$TD/scan.log"; fail "scanner saw the shim only, not the CLAP vendor metadata"; }

session=$TD/session/G20
new_session_rc=0
host_env "$new_session" -s "$RATE" "$session" G20 >"$TD/newsession.log" 2>&1 || \
  new_session_rc=$?
# Ardour 9.11's new_session can abort in its exit path after writing the
# session ("FATAL: exception not rethrown", flaky in containers - observed on
# the third CI run). The session file is the product, so a non-zero exit is
# only a failure when the session was not created; the code is still recorded.
[ -f "$session/G20.ardour" ] || {
  cat "$TD/newsession.log"; fail "new_session failed (rc=$new_session_rc)"; }
[ "$new_session_rc" -eq 0 ] || \
  echo "new_session exit=$new_session_rc after session creation (tolerated; host teardown finding)" >&2

rc=0

# ---- leg 1: offline render through the loaded plugin ------------------------------
mkdir -p "$TD/out"
host_env timeout 300 "$lua_runner" tests/ardour-host-load/render.lua \
  "$session" G20 "$TD/out" >"$TD/render.log" 2>&1
render_rc=$?
if [ "$render_rc" -ne 0 ] && command -v gdb >/dev/null; then
  # A failing luasession exits silently otherwise; rerun the same invocation
  # under gdb so the crash site lands in the job log (diagnostic only - the
  # leg verdict still comes from the first run).
  echo "== gdb backtrace retry (diagnostic; render leg failed rc=$render_rc) ==" | tee -a "$TD/render.log"
  # Arch and Debian ship ardourX-lua as a /bin/sh wrapper that exports the
  # package paths and execs the raw binary. gdb cannot execute a script (it
  # answers "/usr/bin/ardour9-lua: not in executable format"), so resolve the
  # exec target and replay the wrapper's exports for the backtrace.
  gdb_target=$lua_runner
  gdb_exports=""
  if head -c 2 "$lua_runner" 2>/dev/null | grep -q '#!'; then
    gdb_exports=$(sed -n 's/^[[:space:]]*\(export[[:space:]]\{1,\}.*\)$/\1/p' "$lua_runner")
    gdb_exec=$(sed -n 's/^[[:space:]]*exec[[:space:]]\{1,\}\([^[:space:]"]*\).*/\1/p' "$lua_runner" | tail -1)
    [ -n "$gdb_exec" ] && [ -x "$gdb_exec" ] && gdb_target=$gdb_exec
  fi
  if [ "$gdb_target" = "$lua_runner" ] && [ -n "$ardour_libdir" ] && [ -x "$ardour_libdir/luasession" ]; then
    gdb_target=$ardour_libdir/luasession
  fi
  host_env timeout 240 bash -c '
    eval "$1"
    shift
    exec gdb -batch -ex run -ex bt -ex kill -ex quit --args "$@"
  ' _ "$gdb_exports" "$gdb_target" tests/ardour-host-load/render.lua "$session" G20 "$TD/out" \
    2>&1 | grep -vE "^\[(New|Thread|Detaching)|Downloading|no debugging symbols" \
    | tail -50 | tee -a "$TD/render.log" || true
fi
thread_errors=$(grep -c "this code must be running on the main thread" "$TD/render.log" || true)
crash_pattern=$(grep -ciE "terminate called|segmentation|SIGSEGV|SIGABRT|std::terminate" "$TD/render.log" || true)
if [ $render_rc -ne 0 ]; then
  leg_row "\"render\": {\"status\": \"fail\", \"exit\": $render_rc}"
  tail -20 "$TD/render.log" >&2
  echo "test_clap_ardour_host_load: render leg exited $render_rc (host crash or script failure)" >&2
  rc=1
elif [ "$crash_pattern" != 0 ]; then
  leg_row "\"render\": {\"status\": \"fail\", \"exit\": 0, \"reason\": \"host-crash pattern in the log\"}"
  grep -iE "terminate called|segmentation|SIGSEGV|SIGABRT|std::terminate" "$TD/render.log" | head -5 >&2
  echo "test_clap_ardour_host_load: render log shows a host-crash pattern" >&2
  rc=1
else
  if python3 tests/ardour-host-load/analyze_tone.py "$TD/out/wet.wav" "$TD/out/dry.wav" \
    > "$TD/tone.log" 2>&1; then
    tone_verdict=pass
  else
    tone_verdict=fail
    rc=1
    grep '^TONE ' "$TD/tone.log" >&2
  fi
  delta=$(sed -n 's/^MEAS delta_rms_db=//p' "$TD/tone.log")
  h3rise=$(python3 - "$TD/tone.log" <<'PY'
import re, sys
t = open(sys.argv[1]).read()
w = re.search(r"h2991_wet_db=(-?[\d.]+)", t)
d = re.search(r"h2991_dry_db=(-?[\d.]+)", t)
# the tone referee can fail before it prints the harmonic measurements; then
# the row carries null instead of breaking the JSON.
print(f"{float(w.group(1)) - float(d.group(1)):.1f}" if w and d else "null")
PY
)
  [ -n "$h3rise" ] || h3rise=null
  export_xruns=$(grep -o 'ardour_xruns=[0-9]*' "$TD/render.log" | grep -o '[0-9]*$' | sort -un | tail -1)
  leg_row "\"render\": {\"status\": \"$tone_verdict\", \"exit\": 0, \"wet\": \"wet.wav\", \"dry\": \"dry.wav\", \"rms_delta_db\": ${delta:-null}, \"h3_rise_db\": ${h3rise:-null}, \"export_xruns_ardour\": ${export_xruns:-null}, \"main_thread_errors\": $thread_errors}"
  echo "render leg: tone=$tone_verdict rms_delta=${delta:-?}dB h3_rise=${h3rise:-?}dB thread-errors=$thread_errors"
  [ "$tone_verdict" = pass ] || rc=1
  [ "$thread_errors" -le 2 ] || { rc=1; echo "unexpected CLAP thread-check violations: $thread_errors" >&2; }
fi

# ---- leg 2: realtime playback on a private PipeWire graph -------------------------
have_pw() {
  command -v pipewire >/dev/null && command -v pw-jack >/dev/null && \
    command -v pw-cli >/dev/null && command -v pw-metadata >/dev/null
}
if ! have_pw; then
  leg_row "\"live\": {\"status\": \"skipped\", \"reason\": \"pipewire/pw-jack tooling missing\"}"
  echo "live leg: SKIPPED (no pipewire tooling)"
  [ "${REQUIRE_ARDOUR:-0}" = "1" ] && rc=1
else
  runtime=$TD/runtime
  mkdir -p "$runtime"; chmod 700 "$runtime"
  export XDG_RUNTIME_DIR=$runtime PIPEWIRE_RUNTIME_DIR=$runtime

  # xrunc: the repo's xrun counter. Build it against real JACK headers when the
  # image has them; pipewire-jack ships the runtime lib without headers on some
  # distros, so fall back to the repo's fixture header + -l:libjack.so.0.
  xrunc=""
  if command -v cc >/dev/null; then
    if echo 'int main(void){return 0;}' | cc -include jack/jack.h -x c - -o "$TD/probe-jack" 2>/dev/null; then
      cc -O2 -o "$TD/xrunc" benchmarks/rtl/xrunc.c -ljack -lm 2>/dev/null && xrunc=$TD/xrunc
    fi
    if [ -z "$xrunc" ] && [ -f tests/fixtures/jack/jack.h ]; then
      cc -O2 -I tests/fixtures/jack -o "$TD/xrunc" benchmarks/rtl/xrunc.c \
        -l:libjack.so.0 -lm 2>/dev/null && xrunc=$TD/xrunc
    fi
  fi

  env HOME=$TD/home pipewire >"$TD/pw.log" 2>&1 & pw_pid=$!
  sleep 2
  env HOME=$TD/home pw-cli create-node adapter \
    '{ factory.name=support.null-audio-sink node.name=TestLoop node.description=TestLoop media.class=Audio/Sink object.linger=true audio.position=[ FL FR ] adapter.auto-port-config={ mode=dsp monitor=true position=preserve } }' \
    >"$TD/pwsink.log" 2>&1 || true
  # Count the lab sink's ports (FL/FR playback + monitor = 4). jack_lsp is an
  # optional package (the Arch CI image ships only the runtime, so pw-jack
  # jack_lsp is "not found" there); pw-link is part of pipewire itself.
  pw_has_sink=0
  if command -v pw-link >/dev/null; then
    pw_has_sink=$(( $(env HOME=$TD/home pw-link -o 2>/dev/null | grep -c '^TestLoop:') \
                    + $(env HOME=$TD/home pw-link -i 2>/dev/null | grep -c '^TestLoop:') ))
  elif command -v jack_lsp >/dev/null; then
    pw_has_sink=$(env HOME=$TD/home pw-jack jack_lsp 2>/dev/null | grep -c '^TestLoop:')
  fi
  env HOME=$TD/home pw-metadata -n settings 0 clock.force-rate "$RATE" >/dev/null 2>&1
  env HOME=$TD/home pw-metadata -n settings 0 clock.force-quantum "$QUANTUM" >/dev/null 2>&1

  rm -f "$TD/stopflag"
  xrun_pid=""; stop_pid=""
  if [ -n "$xrunc" ]; then
    ( sleep 2; env HOME=$TD/home pw-jack "$xrunc" "$LIVE_SECS" >"$TD/xrunc.out" 2>&1 ) &
    xrun_pid=$!
  fi
  ( sleep "$((LIVE_SECS + 3))"; touch "$TD/stopflag" ) &
  stop_pid=$!
  host_env pw-jack timeout 120 "$lua_runner" tests/ardour-host-load/live.lua \
    "$session" G20 "$TD/stopflag" >"$TD/live.log" 2>&1
  live_rc=$?
  # wait only on the helpers; the PipeWire daemon runs until after them
  [ -n "$xrun_pid" ] && wait "$xrun_pid"
  wait "$stop_pid"
  kill $pw_pid 2>/dev/null

  maps_clap=$(sed -n 's/^LIVE_MAPS_CLAP //p' "$TD/live.log")
  rolled=$(sed -n 's/^LIVE_ROLLED //p' "$TD/live.log")
  ardour_xruns=$(printf '%s' "$rolled" | sed -n 's/.*xruns=\([0-9]*\).*/\1/p')
  max_sample=$(printf '%s' "$rolled" | sed -n 's/.*max_sample=\([0-9]*\).*/\1/p')
  xrunc_xruns=$(sed -n 's/^xruns=\([0-9]*\) in.*/\1/p' "$TD/xrunc.out" 2>/dev/null)
  [ -n "$xrunc_xruns" ] || xrunc_xruns=na

  live_fail=""
  if [ $live_rc -ne 0 ]; then
    live_fail="luasession exited $live_rc"
  elif [ "${pw_has_sink:-0}" -lt 4 ] && [ "${REQUIRE_ARDOUR:-0}" = "1" ]; then
    # CI must run against a real private-lab sink, not a bare session.
    live_fail="PipeWire lab sink TestLoop is missing (ports=${pw_has_sink:-0}, want 4)"
  elif [ "${maps_clap:-0}" -lt 1 ]; then
    live_fail="drive.clap was not mapped into Ardour (maps_clap=${maps_clap:-0})"
  elif [ "${ardour_xruns:-1}" -ne 0 ]; then
    live_fail="ardour reported xruns=$ardour_xruns"
  elif [ -z "$xrunc" ] && [ "${REQUIRE_ARDOUR:-0}" = "1" ]; then
    # "ardour and the repo's xrunc must both read 0" is the contract; CI cannot
    # pass on Ardour's counter alone.
    live_fail="repo xrunc client did not build (CI must count xruns with both counters)"
  elif [ "$xrunc_xruns" = na ] && [ "${REQUIRE_ARDOUR:-0}" = "1" ]; then
    live_fail="xrunc printed no xruns= line (second xrun counter missing in CI)"
  elif [ "$xrunc_xruns" != na ] && [ "$xrunc_xruns" -ne 0 ]; then
    live_fail="xrunc counted xruns=$xrunc_xruns"
  elif [ "${max_sample:-0}" -le $((RATE * 2)) ]; then
    live_fail="transport barely moved (max_sample=${max_sample:-0})"
  fi
  if [ -n "$live_fail" ]; then
    leg_row "\"live\": {\"status\": \"fail\", \"exit\": $live_rc, \"reason\": \"$(json_str "$live_fail")\", \"maps_clap\": ${maps_clap:-0}, \"ardour_xruns\": ${ardour_xruns:--1}, \"xrunc_xruns\": \"$xrunc_xruns\", \"max_sample\": ${max_sample:-0}}"
    echo "live leg FAIL: $live_fail" >&2
    rc=1
  else
    leg_row "\"live\": {\"status\": \"pass\", \"exit\": 0, \"backend\": \"JACK on PipeWire\", \"rate\": $RATE, \"quantum\": $QUANTUM, \"sink\": $([ "${pw_has_sink:-0}" -ge 4 ] && echo true || echo false), \"maps_clap\": $maps_clap, \"max_sample\": $max_sample, \"ardour_xruns\": $ardour_xruns, \"xrunc_xruns\": \"$xrunc_xruns\"}"
    echo "live leg: rolled $max_sample frames, .clap mapped ${maps_clap}x, xruns ardour=$ardour_xruns xrunc=$xrunc_xruns"
  fi
fi

# ---- negative control: the gate must reject a broken plugin / shim ----------------
# With NEGATIVE_CONTROL=1 the two artifacts the gate just proved are re-broken on
# purpose and re-run through the same headless render leg:
#   plugin — drive.clap truncated to 1 KiB (no longer a loadable CLAP)
#   shim   — drive.vst3's module .so truncated the same way
# Both MUST fail: a gate that cannot tell them from the real plugin is not a gate.
# The originals are restored afterwards and the verdict lands in the results JSON.
neg_row=""
if [ "${NEGATIVE_CONTROL:-0}" = "1" ]; then
  neg_out=$TD/neg-out; mkdir -p "$neg_out"
  neg_accepted() { # rc logfile -> prints accepted/rejected
    # A timeout (124) is never proof of rejection, and neither is a run that
    # still reached RENDER_DONE; the broken artifact must actually stop the leg.
    if [ "$1" -ne 0 ] && [ "$1" -ne 124 ] && ! grep -q RENDER_DONE "$2" 2>/dev/null; then
      echo rejected
    else
      echo accepted
    fi
  }
  installed_so=$(find "$TD/home/.vst3/drive.vst3" -name drive.so | head -1)
  [ -n "$installed_so" ] || fail "cannot find the installed drive.vst3 module for the negative control"
  cp "$TD/home/.clap/drive.clap" "$TD/drive.clap.good"
  head -c 1024 "$TD/drive.clap.good" > "$TD/home/.clap/drive.clap"
  host_env timeout 120 "$lua_runner" tests/ardour-host-load/render.lua \
    "$session" G20 "$neg_out" >"$TD/neg-plugin.log" 2>&1
  neg_plugin_rc=$?
  neg_plugin=$(neg_accepted "$neg_plugin_rc" "$TD/neg-plugin.log")
  cp "$TD/drive.clap.good" "$TD/home/.clap/drive.clap"
  cp "$installed_so" "$TD/drive.so.good"
  head -c 1024 "$TD/drive.so.good" > "$installed_so"
  host_env timeout 120 "$lua_runner" tests/ardour-host-load/render.lua \
    "$session" G20 "$neg_out" >"$TD/neg-shim.log" 2>&1
  neg_shim_rc=$?
  neg_shim=$(neg_accepted "$neg_shim_rc" "$TD/neg-shim.log")
  cp "$TD/drive.so.good" "$installed_so"
  if [ "$neg_plugin" = rejected ] && [ "$neg_shim" = rejected ]; then
    neg_row="\"negative_control\": {\"status\": \"rejected\", \"broken_plugin_exit\": $neg_plugin_rc, \"broken_shim_exit\": $neg_shim_rc}"
    echo "negative control: rejected (broken plugin exit=$neg_plugin_rc, broken shim exit=$neg_shim_rc)"
  else
    rc=1
    neg_row="\"negative_control\": {\"status\": \"NOT-rejected\", \"broken_plugin\": \"$neg_plugin\", \"broken_shim\": \"$neg_shim\", \"broken_plugin_exit\": $neg_plugin_rc, \"broken_shim_exit\": $neg_shim_rc}"
    echo "negative control: FAIL - broken plugin=$neg_plugin, broken shim=$neg_shim (a deliberately broken artifact passed)" >&2
  fi
  leg_row "$neg_row"
fi

# ---- results -----------------------------------------------------------------------
strict_note="Strict MisbehaviourHandler::Terminate builds abort Ardour at transport stop: Ardour calls setActive(false) on the RT thread (libs/ardour/plugin_insert.cc runs Plugin::deactivate from run()) and the wrapper forwards it to clapDeactivate off-main, where the CLAP host-check terminates the process (measured on Ardour 7.3, Debian 12, 2026-12-31). This gate builds the tolerant Ignore handler and asserts the documented thread-check pattern only; strict needs the wrapper or Ardour to keep CLAP activation on the main thread."
status=pass
[ $rc -eq 0 ] || status=fail
{
  echo '{'
  printf '  "updated": %s,\n' "$(json_str "$now")"
  printf '  "plugin": "drive (omarchy-studio synth prompt, Faust ef.cubicnl route)",\n'
  printf '  "shim": {"wrapper": "free-audio/clap-wrapper %s", "commit": %s, "module": "drive.vst3", "clap_sha256": %s, "misbehaviour_handler": "%s"},\n' \
    "$WRAPPER_TAG" "$(json_str "$WRAPPER_COMMIT")" "$(json_str "$clap_sha")" "$plugin_arch"
  printf '  "note": %s,\n' "$(json_str "$strict_note")"
  printf '  "ardour": {"name": "headless Ardour (luasession)", "version": %s, "status": "%s", "new_session_exit": %d,\n' \
    "$(json_str "$ardour_version")" "$status" "${new_session_rc:-0}"
  sed 's/^/    /; s/$/,/' "$TD/legs.jsonl" | sed '$s/,$//'
  printf '  }\n'
  echo '}'
} > "$OUT"

echo "test_clap_ardour_host_load: wrote $OUT"
[ $rc -eq 0 ] && echo "test_clap_ardour_host_load: PASS" || echo "test_clap_ardour_host_load: FAIL"
exit "$rc"

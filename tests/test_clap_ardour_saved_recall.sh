#!/usr/bin/env bash
# test_clap_ardour_saved_recall.sh — G20: saved-session parameter recall for the
# prompt-built drive-effect CLAP in headless Ardour.
#
# The host-load gate (tests/test_clap_ardour_host_load.sh) proves headless
# Ardour loads and processes the shimmed CLAP. This harness proves the session
# side of the same plugin: a non-default parameter value set in one headless
# process survives the save and is restored when a second, fresh process reopens
# the session.
#
# Ardour has no native CLAP plugin type, so the route is the same pinned
# free-audio/clap-wrapper VST3 shim the gate builds (drive.clap hosted through
# drive.vst3). Steps:
#   1. generate the drive-effect prompt fixture
#      (tests/fixtures/prompts/drive-effect.txt) and build drive.clap from the
#      vendored CLAP architecture at the pinned faust commit;
#   2. build the pinned clap-wrapper VST3 shim, install drive.vst3 + drive.clap
#      into the scratch HOME and scan the cache;
#   3. create leg (luasession process 1): SinGen (997 Hz) -> drive track, set
#      every parameter to a non-default target, render pre-save.wav through
#      the loaded plugin, capture every value into expected.tsv, save the
#      session's own snapshot;
#   4. verify leg (luasession process 2, a NEW process): reopen the saved
#      session, compare every parameter against the pre-save TSV within
#      PARAM_TOL, and check the reopened render against the pre-save render by
#      phase-invariant spectral measures (analyze_recall.py: h1 and RMS level
#      within 0.5 dB, h3-h1 ratio within 1.0 dB, tone frequency in band for
#      BOTH renders, >= 3 dB from a defaults render);
#   5. negative control: halve one saved parameter value (in the serialized
#      CLAP state and in the <Port> value) inside a copy of the session and
#      require the same reopen check to fail on a parameter mismatch (not on a
#      broken file);
#   6. NEGATIVE_ARCH=1 (CI): rebuild the same CLAP WITHOUT the parameter-
#      preserve patch and require the reopen check to reject it, so the patch
#      being load-bearing is re-proved on every run.
#
# INTEROP FINDING (documented, not hidden): the CLAP architecture at the pinned
# faust commit calls fDSP->init() in activate(), which re-runs the generated
# instanceResetUserInterface and puts every parameter zone back to its declared
# init value. While the plugin is not processing, the wrapper delivers the
# host's parameter edits through params flush() (wrapasvst3.cpp onIdle), so
# the values land BEFORE activation — and an unpatched build drops them on
# that activate: the session's serialized CLAP state comes back with the
# declared defaults and the reopened session restores defaults. Measured on
# Ardour 7.3: after drive/mix were set to 38/47 (normalized 0.38/0.47), the
# saved chunk held (65.0, 1.0) and the reopen check failed with got 0.65
# expected 0.38. The harness patches the vendored arch to carry the host-set
# zones across activate() (tests/ardour-host-load/clap-arch-param-preserve.patch,
# the same vendored-and-patched pattern the host-load gate uses for the
# MisbehaviourHandler flip) and the results JSON records that the patch landed.
#
# Usage:
#   bash tests/test_clap_ardour_saved_recall.sh      # writes build/ardour-saved-recall.json
#   REQUIRE_RECALL=1 ...                             # fail when the probe could not run (CI)
#   SET_PARAMS_SPEC='drive=0.38;mix=0.47' ...        # normalized targets by DSP parameter name
#   CLAP=/path/to/drive.clap ...                     # prebuilt drive CLAP (file stem must be drive)
#   WRAPPER_SRC=/path/to/clap-wrapper-checkout ...   # pre-cloned wrapper at the pinned commit
#   ARDOUR_RECALL_KEEP=1 ...                         # keep the scratch dir for post-mortem
#
# Needs (only when actually probing): ardour with its lua session runner
# (ardourX-lua/luasession), ardourX-new_session, ardour-vst3-scanner, faust +
# CLAP SDK headers + git + curl + cmake >= 3.27 for the build chain. A missing
# piece SKIPs with the reason in the results JSON instead of guessing a
# status. Exit 1 when a probed leg violates its contract, or REQUIRE_RECALL=1
# and the probe could not run.
set -u
cd "$(dirname "$0")/.." || exit 1
ROOT=$(pwd)

OUT=${ARDOUR_RECALL_OUT:-build/ardour-saved-recall.json}
mkdir -p "$(dirname "$OUT")"
now=$(date -u +%Y-%m-%dT%H:%M:%SZ)
PARAM_TOL=${PARAM_TOL:-1e-5}
SET_PARAMS_SPEC=${SET_PARAMS_SPEC:-'drive=0.38;mix=0.47'}
PROMPT_FIXTURE=tests/fixtures/prompts/drive-effect.txt
TD=$(mktemp -d /tmp/ardour-saved-recall.XXXXXX)
if [ "${ARDOUR_RECALL_KEEP:-0}" = 1 ]; then
  echo "test_clap_ardour_saved_recall: scratch dir $TD will be kept" >&2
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
RATE=48000   # the Lua legs export 2 * 48000 frames and analyze at 997 Hz; keep in sync
SESSION=G20

json_str() { printf '%s' "$1" | python3 -c 'import json,sys;print(json.dumps(sys.stdin.read()))'; }
fail() { echo "test_clap_ardour_saved_recall: $*" >&2; exit 2; }
plugin_arch=prebuilt
param_patch=unknown-prebuilt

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
resolve_tool() {
  [ -n "$1" ] || return 0
  if [ -x "$1" ]; then printf '%s\n' "$1"; return 0; fi
  command -v -- "$1" 2>/dev/null || true
}
lua_runner=$(resolve_tool "$lua_runner")
new_session=$(resolve_tool "$new_session")
scanner=$(resolve_tool "$scanner")
# Every Ardour host binary runs with its package lib dir on LD_LIBRARY_PATH
# (Arch ships raw /usr/lib/ardour9 binaries with no rpath and no wrapper for
# the scanner; Debian's wrappers add it themselves).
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
if [ -n "$lua_runner" ]; then
  ardour_version=$(host_env "$lua_runner" --version 2>/dev/null | head -1)
  [ -n "$ardour_version" ] || ardour_version=unknown
fi

skip_all() { # reason
  {
    echo '{'
    printf '  "updated": %s,\n' "$(json_str "$now")"
    printf '  "plugin": "drive-effect (omarchy-studio synth prompt, Faust ef.cubicnl route)",\n'
    printf '  "ardour": {"name": "headless Ardour (luasession)", "version": %s, "status": "skipped", "reason": %s,\n' \
      "$(json_str "$ardour_version")" "$(json_str "$1")"
    # the same leg schema as a full run, with null exits: a skip must be
    # distinguishable from a leg that ran and exited 0
    printf '    "saved_state": {"status": "not-run"}, "negative_control": {"status": "not-run", "exit": null}, "negative_arch_control": {"status": "not-run", "exit": null}}\n'
    echo '}'
  } > "$OUT"
  echo "test_clap_ardour_saved_recall: SKIPPED ($1); wrote $OUT"
  [ "${REQUIRE_RECALL:-0}" = "1" ] && exit 1
  exit 0
}
[ -n "$lua_runner" ] || skip_all "no ardour lua session runner (ardourX-lua/luasession) found"
[ -n "$new_session" ] || skip_all "no ardour session tool (ardourX-new_session) found"
[ -n "$scanner" ] || skip_all "no ardour-vst3-scanner binary found"

# ---- the prompt-generated drive-effect CLAP --------------------------------------
plugin=${CLAP:-}
if [ -n "$plugin" ]; then
  [ "$(basename "$plugin")" = "drive.clap" ] || fail "CLAP= must point at a drive.clap (the wrapper is built for that stem)"
  dsp=${CLAP_DSP:-}
  if [ -n "$dsp" ]; then
    cp "$dsp" "$TD/drive.dsp" || fail "cannot read CLAP_DSP=$dsp"
  else
    cat > "$TD/drive.dsp" <<'EOF'
drive = hslider("drive", 65, 0, 100, 1);
mix = hslider("mix", 1, 0, 1, 0.01);
EOF
  fi
else
  command -v faust >/dev/null || skip_all "faust missing and CLAP= not given"
  command -v curl >/dev/null || skip_all "curl missing and CLAP= not given"
  command -v git >/dev/null || skip_all "git missing and CLAP= not given"
  [ -f "$PROMPT_FIXTURE" ] || fail "missing prompt fixture $PROMPT_FIXTURE"
  CLI=packaging/omarchy-studio-base/omarchy-studio
  HOME=$TD/home bash "$CLI" synth prompt "$(cat "$PROMPT_FIXTURE")" "$TD/drive.dsp" >"$TD/prompt.log" 2>&1 || {
    cat "$TD/prompt.log"; fail "synth prompt failed"; }

  # Vendor the CLAP architecture into the scratch dir so the patches never
  # touch an installed Faust, then build the drive CLAP from it.
  mkdir -p "$TD/architecture/clap"
  for f in clap-arch.cpp clap-plugin-impl.cpp clap-gui-glue.cpp clap-mapui.h \
           clap-dsp-bundle.cpp clap-dsp-bundle.h; do
    curl -sfL "$FAUST_RAW/architecture/clap/$f" -o "$TD/architecture/clap/$f" || \
      fail "cannot fetch faust architecture file $f (pin $FAUST_COMMIT)"
  done
  # The host-load gate's handler flip: Ardour deactivates the VST3 processor on
  # the RT thread at transport stop, where a strict CLAP handler aborts the
  # host. Built with the tolerant handler so the plugin can run in Ardour at
  # all; the gate asserts the documented thread-check count for it.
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

  # The saved-session recall patch: carry host-owned parameter values across
  # activate() (fDSP->init() resets every zone to its declared init value).
  param_patch_src=$ROOT/tests/ardour-host-load/clap-arch-param-preserve.patch
  [ -f "$param_patch_src" ] || fail "missing $param_patch_src"
  command -v patch >/dev/null || skip_all "patch(1) missing (arch parameter-preserve patch)"
  patch -p1 -d "$TD/architecture" --quiet --batch < "$param_patch_src" || \
    fail "clap-arch-param-preserve.patch does not apply to the vendored arch at $FAUST_COMMIT"
  grep -q 'fParamStateHeld' "$TD/architecture/clap/clap-arch.cpp" || \
    fail "parameter-preserve patch did not land in the vendored arch"
  param_patch=applied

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

# ---- parameter names, defaults and non-default targets from the DSP source --------
# The generated .dsp declares one hslider per plugin parameter, in the order the
# host exposes them: hslider("name", init, min, max, step). Deriving the targets
# from the source that was compiled keeps the name <-> index mapping honest.
python3 - "$TD/drive.dsp" "$SET_PARAMS_SPEC" "$TD" "$PARAM_TOL" <<'PY' > "$TD/params.log" || {
import json
import re
import sys

dsp, spec, td, tol = sys.argv[1], sys.argv[2], sys.argv[3], float(sys.argv[4])
text = open(dsp, encoding="utf-8").read()
params = re.findall(r'hslider\(\s*"([^"]+)"\s*,\s*([-\d.]+)\s*,\s*([-\d.]+)\s*,\s*([-\d.]+)', text)
if not params:
    raise SystemExit("no hslider declarations in " + dsp)
targets = {}
for pair in spec.split(";"):
    if not pair.strip():
        continue
    name, value = pair.split("=", 1)
    targets[name.strip()] = float(value)

rows = []
set_params = []
for index, (name, init, lo, hi) in enumerate(params):
    init, lo, hi = float(init), float(lo), float(hi)
    span = hi - lo
    default_norm = (init - lo) / span if span else 0.0
    if name not in targets:
        raise SystemExit("no non-default target supplied for parameter %r" % name)
    target = targets[name]
    if not (0.0 <= target <= 1.0):
        raise SystemExit("target for %s is outside the normalized 0..1 range: %s" % (name, target))
    if abs(target - default_norm) <= tol:
        raise SystemExit("target for %s is not non-default: default %.12g target %.12g"
                         % (name, default_norm, target))
    plain = lo + target * span
    rows.append((index, name, target, default_norm, plain))
    set_params.append("%d=%s" % (index, repr(target)))
unused = set(targets) - {p[0] for p in params}
if unused:
    raise SystemExit("SET_PARAMS_SPEC names unknown parameters: %s" % ", ".join(sorted(unused)))
with open(td + "/index_targets.tsv", "w", encoding="utf-8") as fh:
    for index, name, target, default_norm, plain in rows:
        fh.write("%d\t%s\t%.17g\t%.17g\t%.17g\n" % (index, name, target, default_norm, plain))
with open(td + "/plain.tsv", "w", encoding="utf-8") as fh:
    for index, _name, _target, _default, plain in rows:
        fh.write("%d\t%.17g\n" % (index, plain))
with open(td + "/set_params.env", "w", encoding="utf-8") as fh:
    fh.write("SET_PARAMS_INDEX=%s\n" % ";".join(set_params))
    fh.write("DEFAULTS=%s\n" % ";".join("%d=%r" % (r[0], r[3]) for r in rows))
print("PARAMS count=%d targets=%s" % (len(rows), json.dumps(spec)))
PY
  cat "$TD/params.log"
}
SET_PARAMS_INDEX=$(sed -n 's/^SET_PARAMS_INDEX=//p' "$TD/set_params.env")
DEFAULTS_SPEC=$(sed -n 's/^DEFAULTS=//p' "$TD/set_params.env")
param_count=$(wc -l < "$TD/index_targets.tsv" | tr -d ' ')
[ -n "$SET_PARAMS_INDEX" ] || fail "could not derive the parameter targets"
grep -q '^PARAMS ' "$TD/params.log" || fail "parameter derivation did not complete"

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
# Ardour's scanner calls setActive(true) without setupProcessing, so the wrapper
# would activate the CLAP with a 0..0 frame range and a faust2clap plugin
# terminates on the contract breach, killing the scan. Same canonical fix the
# host-load gate applies:
scan_patch=$ROOT/tools/clap-host-load/clap-wrapper-ardour-scan.patch
[ -f "$scan_patch" ] || fail "missing $scan_patch"
if ! git -C "$wrapper_src" apply --reverse --check "$scan_patch" 2>/dev/null; then
  git -C "$wrapper_src" apply --check "$scan_patch" 2>/dev/null || \
    fail "clap-wrapper-ardour-scan.patch does not apply to $WRAPPER_TAG"
  git -C "$wrapper_src" apply "$scan_patch"
fi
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

mkdir -p "$TD/home/.vst3" "$TD/home/.clap" "$TD/out"
cp -r "$vst3_dir" "$TD/home/.vst3/drive.vst3"
cp "$plugin" "$TD/home/.clap/drive.clap"
clap_sha=$(sha256sum "$TD/home/.clap/drive.clap" | cut -d' ' -f1)
# The scanner stamps the cache file with its mtime and Ardour's cache-only
# refresh requires the cache to be strictly NEWER than the module; backdate
# the copied module so the scanned cache is strictly newer.
touch -d '-3 seconds' "$TD/home/.vst3/drive.vst3/Contents/x86_64-linux/drive.so"

# ---- cache scan + session ---------------------------------------------------------
host_env "$scanner" -v "$TD/home/.vst3/drive.vst3" >"$TD/scan.log" 2>&1 || {
  cat "$TD/scan.log"; fail "vst3 scanner rejected the wrapper module"; }
grep -q "Found Plugin: drive" "$TD/scan.log" || {
  cat "$TD/scan.log"; fail "scanner did not find the drive class"; }
grep -q "omarchy-studio synth prompt" "$TD/scan.log" || {
  cat "$TD/scan.log"; fail "scanner saw the shim only, not the CLAP vendor metadata"; }

session=$TD/session/$SESSION
new_session_rc=0
host_env "$new_session" -s "$RATE" "$session" "$SESSION" >"$TD/newsession.log" 2>&1 || \
  new_session_rc=$?
[ -f "$session/$SESSION.ardour" ] || {
  cat "$TD/newsession.log"; fail "new_session failed (rc=$new_session_rc)"; }
[ "$new_session_rc" -eq 0 ] || \
  echo "new_session exit=$new_session_rc after session creation (tolerated; host teardown finding)" >&2

rc=0
expected_tsv=$TD/expected.tsv
status=pass
create_status=pass; create_exit=0
verify_status=pass; verify_exit=0
neg_status=not-run; neg_exit=""; neg_failure=""; neg_before=""; neg_after=""
negarch_status=not-run; negarch_exit=""; negarch_failure=""
saved_state_status=not-run
audio_compare=""
thread_errors=0

crash_pattern() { grep -ciE "terminate called|segmentation|SIGSEGV|SIGABRT|std::terminate" "$1" || true; }

# ---- create leg: set non-default values, render, save -----------------------------
env HOME="$TD/home" SET_PARAMS="$SET_PARAMS_INDEX" DSP_DEFAULTS="$DEFAULTS_SPEC" \
  EXPECTED_TSV="$expected_tsv" PARAM_TOL="$PARAM_TOL" \
  LD_LIBRARY_PATH="${ardour_libdir}${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}" \
  timeout 300 "$lua_runner" tests/ardour-host-load/recall_create.lua \
  "$session" "$SESSION" "$TD/out" >"$TD/create.log" 2>&1
create_exit=$?
thread_errors=$(grep -c "this code must be running on the main thread" "$TD/create.log" || true)
create_fail=""
if [ "$create_exit" -ne 0 ]; then
  create_fail="create luasession exited $create_exit"
elif [ "$(crash_pattern "$TD/create.log")" != 0 ]; then
  create_fail="host-crash pattern in the create log"
elif ! grep -q '^CREATE_DONE' "$TD/create.log"; then
  create_fail="create log has no CREATE_DONE"
elif [ ! -s "$expected_tsv" ]; then
  create_fail="no expected.tsv after the create leg"
elif [ ! -s "$TD/out/pre-save.wav" ]; then
  create_fail="no pre-save.wav after the create leg"
elif ! grep -q '^SAVED ' "$TD/create.log"; then
  create_fail="create leg did not report SAVED"
fi
if [ -n "$create_fail" ]; then
  create_status=fail
  rc=1
  tail -20 "$TD/create.log" >&2
  echo "test_clap_ardour_saved_recall: create leg FAIL: $create_fail" >&2
else
  echo "create leg: $(sed -n 's/^PARAM /PARAM /p' "$TD/create.log" | tr '\n' ' ')saved $(basename "$session").ardour"
fi

# ---- the saved session carries the values: ports, state chunk, names --------------
saved_state_ok=0
if [ "$rc" -eq 0 ]; then
  if python3 - "$session/$SESSION.ardour" "$expected_tsv" "$TD/index_targets.tsv" "$PARAM_TOL" \
      >"$TD/saved_state.log" 2>&1 <<'PY'
import re
import sys

session, expected_tsv, targets_tsv, tol = sys.argv[1], sys.argv[2], sys.argv[3], float(sys.argv[4])
text = open(session, encoding="utf-8").read()
# Scope everything to the vst3 Processor element: the Lua tone generator in
# the same session also has <Controllable ... parameter="0/1"> entries and its
# own <Port id> values, so a file-wide search would mix the two processors
# (and Ardour 9.x also enumerates the shim's MIDI pseudo-parameters, which is
# why only the expected indices are printed).
procs = re.findall(r'<Processor\b[^>]*type="vst3"[^>]*>(.*?)</Processor>', text, re.DOTALL)
if len(procs) != 1:
    raise SystemExit(f"expected one vst3 Processor in the saved session, found {len(procs)}")
proc = procs[0]
vst3 = re.search(r"<vst3\b[^>]*>(.*?)</vst3>", proc, re.DOTALL)
if not vst3:
    raise SystemExit("saved vst3 processor has no <vst3> state")
body = vst3.group(1)
if "<chunk>" not in body:
    raise SystemExit("saved session has no serialized CLAP <chunk>")
ports = {int(i): float(v) for i, v in re.findall(r'<Port id="(\d+)" value="([^"]+)"', body)}
if not ports:
    raise SystemExit("saved session has no <Port> values")
names = {}
for lin in re.findall(r"<Controllable\b[^>]*>", proc):
    m = re.search(r'name="([^"]+)"', lin)
    p = re.search(r'parameter="(\d+)"', lin)
    if m and p:
        names[int(p.group(1))] = m.group(1)
want = {}
for line in open(expected_tsv, encoding="utf-8"):
    if line.strip():
        idx, value = line.rstrip("\n").split("\t")
        want[int(idx)] = float(value)
dsp_names = {}
for line in open(targets_tsv, encoding="utf-8"):
    idx, name = line.rstrip("\n").split("\t")[:2]
    dsp_names[int(idx)] = name
for idx, value in want.items():
    if idx not in ports:
        raise SystemExit(f"port for parameter {idx} missing from the saved state")
    if abs(ports[idx] - value) > tol:
        raise SystemExit(f"saved port {idx} is {ports[idx]}, expected {value}")
    if names.get(idx) != dsp_names[idx]:
        raise SystemExit(
            f"saved controllable name for parameter {idx} is {names.get(idx)!r}, "
            f"DSP declares {dsp_names[idx]!r}")
print("SAVED_STATE ports=%s names=%s chunk=present" % (
    ",".join(f"{i}={ports[i]:.12g}" for i in sorted(want)),
    ",".join(f"{i}={names[i]}" for i in sorted(want))))
PY
  then
    cat "$TD/saved_state.log"
    saved_state_ok=1
    saved_state_status=pass
  else
    rc=1
    saved_state_status=fail
    tail -5 "$TD/saved_state.log" >&2
    echo "test_clap_ardour_saved_recall: saved session does not carry the targets" >&2
  fi
fi

# ---- verify leg: reopen in a NEW process, compare parameters, render --------------
verify_log=$TD/verify.log
if [ "$rc" -eq 0 ]; then
  env HOME="$TD/home" EXPECTED_TSV="$expected_tsv" PARAM_TOL="$PARAM_TOL" \
    RENDER=1 RENDER_DIR="$TD/out" DEFAULTS="$DEFAULTS_SPEC" \
    LD_LIBRARY_PATH="${ardour_libdir}${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}" \
    timeout 300 "$lua_runner" tests/ardour-host-load/recall_verify.lua \
    "$session" "$SESSION" "$TD/out" >"$verify_log" 2>&1
  verify_exit=$?
  verify_fail=""
  if [ "$verify_exit" -ne 0 ]; then
    verify_fail="verify luasession exited $verify_exit"
  elif [ "$(crash_pattern "$verify_log")" != 0 ]; then
    verify_fail="host-crash pattern in the verify log"
  elif ! grep -q '^PARAMETERS_MATCH' "$verify_log"; then
    verify_fail="verify log has no PARAMETERS_MATCH"
  elif ! grep -q '^VERIFY_DONE' "$verify_log"; then
    verify_fail="verify log has no VERIFY_DONE"
  elif [ ! -s "$TD/out/post-save.wav" ]; then
    verify_fail="no post-save.wav after the verify leg"
  fi
  if [ -n "$verify_fail" ]; then
    verify_status=fail
    rc=1
    tail -20 "$verify_log" >&2
    echo "test_clap_ardour_saved_recall: verify leg FAIL: $verify_fail" >&2
  else
    echo "verify leg: $(grep '^PARAMETERS_MATCH' "$verify_log")"
    if [ ! -s "$TD/out/defaults.wav" ]; then
      verify_status=fail
      rc=1
      echo "test_clap_ardour_saved_recall: verify leg left no defaults.wav reference" >&2
    elif audio_out=$(python3 tests/ardour-host-load/analyze_recall.py \
        "$TD/out/pre-save.wav" "$TD/out/post-save.wav" "$TD/out/defaults.wav" 2>&1); then
      echo "$audio_out" | grep -E '^MEAS |^RECALL_AUDIO_VERDICT'
      audio_compare=$(printf '%s\n' "$audio_out" | tr '\n' ' ')
    else
      verify_status=fail
      rc=1
      echo "test_clap_ardour_saved_recall: the reopened render does not carry the recalled parameter state" >&2
      echo "$audio_out" >&2
    fi
  fi
fi

# ---- negative control: an altered saved value must fail the same check ------------
if [ "$rc" -eq 0 ]; then
  mkdir -p "$TD/negative"
  cp -a "$session" "$TD/negative/$SESSION"
  if ! alter_line=$(python3 tests/ardour-host-load/alter_saved_recall.py \
      "$TD/negative/$SESSION/$SESSION.ardour" "$TD/negative/$SESSION/altered.ardour" \
      "$TD/plain.tsv" 0 2>&1); then
    rc=1
    neg_status=error
    echo "test_clap_ardour_saved_recall: negative control could not alter the saved state" >&2
    echo "$alter_line" >&2
  else
    echo "negative control: $alter_line" | head -2
    neg_before=$(printf '%s\n' "$alter_line" | sed -n 's/^ALTERED index=0 before=\([^ ]*\).*/\1/p')
    neg_after=$(printf '%s\n' "$alter_line" | sed -n 's/^ALTERED index=0 before=[^ ]* after=\([^ ]*\).*/\1/p')
    mv -f "$TD/negative/$SESSION/altered.ardour" "$TD/negative/$SESSION/$SESSION.ardour"
    env HOME="$TD/home" EXPECTED_TSV="$expected_tsv" PARAM_TOL="$PARAM_TOL" RENDER=0 \
      LD_LIBRARY_PATH="${ardour_libdir}${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}" \
      timeout 300 "$lua_runner" tests/ardour-host-load/recall_verify.lua \
      "$TD/negative/$SESSION" "$SESSION" >"$TD/negative.log" 2>&1
    neg_exit=$?
    neg_failure=$(sed -n 's/^\(VERIFY_FAIL .*\)$/\1/p' "$TD/negative.log" | head -1)
    if [ "$neg_exit" -eq 0 ]; then
      neg_status=NOT-rejected
      rc=1
      echo "test_clap_ardour_saved_recall: negative control PASSED (an altered saved value was accepted)" >&2
    elif ! grep -q '^VERIFY_FAIL parameter 0 differs after reopen' "$TD/negative.log"; then
      neg_status=wrong-failure
      rc=1
      echo "test_clap_ardour_saved_recall: negative control failed for the wrong reason" >&2
      tail -10 "$TD/negative.log" >&2
    else
      neg_status=rejected
      echo "negative control: rejected ($neg_failure)"
    fi
  fi
fi

# ---- negative arch control: the preserve patch must be load-bearing ---------------
# Rebuild the same CLAP from the same vendored arch with the parameter-preserve
# patch reversed and require the reopen check to reject it. Without this, a
# future arch pin could make the patch a semantic no-op (applies cleanly, grep
# passes, the reset bug moved) and the gate would stay green while the finding
# it documents quietly stopped being true.
if [ "$rc" -eq 0 ] && [ "${NEGATIVE_ARCH:-0}" = 1 ]; then
  if [ -n "${CLAP:-}" ]; then
    negarch_status=not-run
    echo "negative arch control: not run (CLAP= given; the arch was not built here)"
  else
    mkdir -p "$TD/unpatched"
    cp -a "$TD/tools" "$TD/unpatched/tools"
    if [ -d "$TD/external" ]; then
      cp -a "$TD/external" "$TD/unpatched/external"
    fi
    cp -a "$TD/architecture" "$TD/unpatched/architecture"
    cp "$TD/drive.dsp" "$TD/unpatched/drive.dsp"
    if ! patch -p1 -R -d "$TD/unpatched/architecture" --quiet --batch \
        < "$param_patch_src" >"$TD/unpatched/reverse.log" 2>&1; then
      rc=1
      negarch_status=error
      echo "test_clap_ardour_saved_recall: could not reverse the preserve patch" >&2
      cat "$TD/unpatched/reverse.log" >&2
    elif grep -q 'fParamStateHeld' "$TD/unpatched/architecture/clap/clap-arch.cpp"; then
      rc=1
      negarch_status=error
      echo "test_clap_ardour_saved_recall: reversed arch still carries fParamStateHeld" >&2
    elif ! PATH="$TD/unpatched/tools/faust2appls:$PATH" \
        bash "$CLI" synth compile "$TD/unpatched/drive.dsp" \
        >"$TD/unpatched/compile.log" 2>&1; then
      rc=1
      negarch_status=error
      echo "test_clap_ardour_saved_recall: unpatched arch build failed" >&2
      tail -10 "$TD/unpatched/compile.log" >&2
    else
      unpatched_clap=$(find "$TD/unpatched" -maxdepth 1 -name drive.clap | head -1)
      [ -n "$unpatched_clap" ] || { rc=1; negarch_status=error; \
        echo "test_clap_ardour_saved_recall: unpatched arch produced no drive.clap" >&2; }
    fi
    if [ "$rc" -eq 0 ]; then
      # Swap the unpatched .clap into the scratch HOME for this control only:
      # the wrapper still loads drive.clap from the CLAP search path at runtime.
      cp "$TD/home/.clap/drive.clap" "$TD/patched-drive.clap"
      cp "$unpatched_clap" "$TD/home/.clap/drive.clap"
      negarch_dir=$TD/negarch
      mkdir -p "$negarch_dir/out"
      host_env "$new_session" -s "$RATE" "$negarch_dir/session/$SESSION" "$SESSION" \
        >"$negarch_dir/newsession.log" 2>&1 || true
      env HOME="$TD/home" SET_PARAMS="$SET_PARAMS_INDEX" DSP_DEFAULTS="$DEFAULTS_SPEC" \
        EXPECTED_TSV="$negarch_dir/expected.tsv" PARAM_TOL="$PARAM_TOL" \
        LD_LIBRARY_PATH="${ardour_libdir}${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}" \
        timeout 300 "$lua_runner" tests/ardour-host-load/recall_create.lua \
        "$negarch_dir/session/$SESSION" "$SESSION" "$negarch_dir/out" \
        >"$negarch_dir/create.log" 2>&1
      negarch_create=$?
      env HOME="$TD/home" EXPECTED_TSV="$negarch_dir/expected.tsv" \
        PARAM_TOL="$PARAM_TOL" RENDER=0 \
        LD_LIBRARY_PATH="${ardour_libdir}${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}" \
        timeout 300 "$lua_runner" tests/ardour-host-load/recall_verify.lua \
        "$negarch_dir/session/$SESSION" "$SESSION" >"$negarch_dir/verify.log" 2>&1
      negarch_exit=$?
      negarch_failure=$(sed -n 's/^\(VERIFY_FAIL .*\)$/\1/p' "$negarch_dir/verify.log" | head -1)
      cp "$TD/patched-drive.clap" "$TD/home/.clap/drive.clap"
      if [ "$negarch_create" -ne 0 ] || ! grep -q '^SAVED ' "$negarch_dir/create.log"; then
        rc=1
        negarch_status=error
        echo "test_clap_ardour_saved_recall: unpatched arch create leg failed (cannot test the finding)" >&2
        tail -10 "$negarch_dir/create.log" >&2
      elif [ "$negarch_exit" -eq 0 ]; then
        rc=1
        negarch_status=NOT-rejected
        echo "test_clap_ardour_saved_recall: negative arch control PASSED (unpatched arch recalled its values; the preserve patch is no longer load-bearing)" >&2
      elif ! grep -q '^VERIFY_FAIL parameter 0 differs after reopen' "$negarch_dir/verify.log"; then
        rc=1
        negarch_status=wrong-failure
        echo "test_clap_ardour_saved_recall: negative arch control failed for the wrong reason" >&2
        tail -10 "$negarch_dir/verify.log" >&2
      else
        negarch_status=rejected
        echo "negative arch control: rejected ($negarch_failure)"
      fi
    fi
  fi
fi

[ $rc -eq 0 ] || status=fail

# ---- artifacts for CI and receipts ------------------------------------------------
# Created before the copy step so the CI upload's required paths exist even
# when a leg failed early.
if [ -n "${RECALL_ARTIFACT_DIR:-}" ]; then
  mkdir -p "$RECALL_ARTIFACT_DIR"
  cp "$expected_tsv" "$TD/index_targets.tsv" "$RECALL_ARTIFACT_DIR/" 2>/dev/null || true
  cp "$TD"/out/pre-save.wav "$TD"/out/post-save.wav "$TD"/out/defaults.wav \
    "$RECALL_ARTIFACT_DIR/" 2>/dev/null || true
  cp "$TD/create.log" "$TD/verify.log" "$RECALL_ARTIFACT_DIR/" 2>/dev/null || true
  cp "$TD/negative.log" "$TD/negarch/create.log" "$TD/negarch/verify.log" \
    "$RECALL_ARTIFACT_DIR/" 2>/dev/null || true
  cp "$session/$SESSION.ardour" "$RECALL_ARTIFACT_DIR/saved.ardour" 2>/dev/null || true
  cp "$TD/negative/$SESSION/$SESSION.ardour" "$RECALL_ARTIFACT_DIR/altered.ardour" 2>/dev/null || true
fi

# ---- results ---------------------------------------------------------------------
interop_note="Faust CLAP architecture at pin $FAUST_COMMIT resets every parameter zone to its declared init value in activate() (fDSP->init() re-runs instanceResetUserInterface). The wrapper delivers host parameter edits through params flush() while the plugin is inactive, i.e. before activation (measured on Ardour 7.3: after setting drive=38/mix=47 plain, the unpatched build's saved CLAP chunk held the defaults (65.0, 1.0) and the reopen check failed with got 0.65 expected 0.38), so an unpatched build cannot recall host-set values. This harness builds the vendored arch with tests/ardour-host-load/clap-arch-param-preserve.patch applied (the host-load gate's tolerant handler flip is applied too) and records that the patch landed; the negative arch control re-proves on every run that a build without the patch is rejected."
[ -n "${CLAP:-}" ] && interop_note="$interop_note PROVENANCE CAVEAT: this run loaded a caller-supplied CLAP (CLAP=$CLAP); whether that binary carries the parameter-preserve patch was not verified here (param_preserve_patch is unknown-prebuilt), and the negative arch control is skipped for it."
{
  echo '{'
  printf '  "updated": %s,\n' "$(json_str "$now")"
  printf '  "plugin": "drive-effect (omarchy-studio synth prompt, Faust ef.cubicnl route)",\n'
  printf '  "prompt_fixture": %s,\n' "$(json_str "$PROMPT_FIXTURE")"
  printf '  "shim": {"wrapper": "free-audio/clap-wrapper %s", "commit": %s, "module": "drive.vst3", "clap_sha256": %s, "misbehaviour_handler": "%s", "param_preserve_patch": "%s", "param_preserve_patch_file": "tests/ardour-host-load/clap-arch-param-preserve.patch"},\n' \
    "$WRAPPER_TAG" "$(json_str "$WRAPPER_COMMIT")" "$(json_str "$clap_sha")" "$plugin_arch" "$param_patch"
  printf '  "note": %s,\n' "$(json_str "$interop_note")"
  printf '  "ardour": {"name": "headless Ardour (luasession)", "version": %s, "status": "%s", "new_session_exit": %d,\n' \
    "$(json_str "$ardour_version")" "$status" "${new_session_rc:-0}"
  printf '    "param_tolerance": %s, "audio_gates": "tests/ardour-host-load/analyze_recall.py (h1/rms within 0.5 dB, h3-h1 ratio within 1.0 dB, >= 3 dB from the defaults render)",\n' "$PARAM_TOL"
  printf '    "create": {"status": "%s", "exit": %d, "parameters": %s, "pre_save": "pre-save.wav", "main_thread_errors": %d},\n' \
    "$create_status" "$create_exit" "${param_count:-0}" "$thread_errors"
  printf '    "saved_state": {"status": "%s"},\n' "$saved_state_status"
  printf '    "verify": {"status": "%s", "exit": %d, "parameters": %s, "post_save": "post-save.wav", "defaults_reference": "defaults.wav", "audio_compare": %s},\n' \
    "$verify_status" "$verify_exit" "${param_count:-0}" "$(json_str "$audio_compare")"
  printf '    "negative_control": {"status": "%s", "altered_parameter": 0, "plain_before": %s, "plain_after": %s, "exit": %s, "failure": %s},\n' \
    "$neg_status" "${neg_before:-null}" "${neg_after:-null}" "${neg_exit:-null}" "$(json_str "$neg_failure")"
  printf '    "negative_arch_control": {"status": "%s", "exit": %s, "failure": %s}\n' \
    "$negarch_status" "${negarch_exit:-null}" "$(json_str "$negarch_failure")"
  printf '  }\n'
  echo '}'
} > "$OUT"

echo "test_clap_ardour_saved_recall: wrote $OUT"
[ $rc -eq 0 ] && echo "test_clap_ardour_saved_recall: PASS" || echo "test_clap_ardour_saved_recall: FAIL"
exit "$rc"

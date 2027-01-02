#!/usr/bin/env bash
# build.sh LAB — build everything the host-load runs need, below LAB.
#
#   prompt 'lowpass at 200 hz' -> Faust -> faust2clap -> B3.2 gate -> ~/.clap/g20host.clap
#   clap-wrapper v0.18.0       -> ~/.vst3/g20host.vst3 (a shim that dlopens the .clap; for Ardour)
#   tone_probe, xrunc          -> LAB/bin
#
# Run it with HOME pointing at a throwaway directory: the plugin is installed
# there. Needs faust, clap, cmake >= 3.27, a C/C++ compiler, git, JACK headers,
# and DSPGATE set to a built omarchy-studio-ear (cargo build --release in ear/).
set -euo pipefail
LAB=${1:?usage: build.sh LAB}
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
PKG=$ROOT/packaging/omarchy-studio-base
: "${DSPGATE:?set DSPGATE to the omarchy-studio-ear binary}"
export DSPGATE
export CLAP_INCLUDE=${CLAP_INCLUDE:-/usr/include}
mkdir -p "$LAB/bin" "$LAB/plugin"

cc -O2 -Wall -Wextra -Werror -o "$LAB/bin/tone_probe" "$ROOT/tools/clap-host-load/tone_probe.c" -ljack -lm
cc -O2 -Wall -Wextra -Werror -I"$CLAP_INCLUDE" -o "$LAB/bin/clap_response" "$ROOT/tools/clap-host-load/clap_response.c" -ldl -lm
cc -O2 -Wall -Wextra -Werror -o "$LAB/bin/jack_dev" "$ROOT/tools/clap-host-load/jack_dev.c" -ljack
cc -O2 -o "$LAB/bin/xrunc" "$ROOT/benchmarks/rtl/xrunc.c" -ljack -lm
cc -O2 -I"$CLAP_INCLUDE" -o "$LAB/bin/omarchy-studio-clap-render" "$PKG/clap-render.c" -ldl -lm -lpthread
cc -O2 -I"$CLAP_INCLUDE" -o "$LAB/bin/omarchy-studio-clap-validate" "$PKG/clap-validate.c" -ldl -lm
install -m755 "$PKG/omarchy-studio" "$LAB/bin/omarchy-studio"
export PATH="$LAB/bin:$PATH"

# The same clap-helpers commit .github/workflows/synth-pipeline.yml pins.
sdk=$LAB/sdk
mkdir -p "$sdk/clap-sdk/include"
ln -sfn "$CLAP_INCLUDE/clap" "$sdk/clap-sdk/include/clap"
if [ ! -d "$sdk/clap-helpers/.git" ]; then
  git init -q "$sdk/clap-helpers"
  git -C "$sdk/clap-helpers" fetch -q --depth 1 https://github.com/free-audio/clap-helpers \
    a380c978f429103e08afc1d17e9efbf3e3c96ee2
  git -C "$sdk/clap-helpers" checkout -q FETCH_HEAD
fi
export CLAP_SDK_DIR=$sdk

cd "$LAB/plugin"
omarchy-studio synth prompt 'lowpass at 200 hz' g20host.dsp
omarchy-studio synth run g20host.dsp render
grep -q '"pass":true' render/gate.ok
test "$(sha256sum <g20host.clap)" = "$(sha256sum <"$HOME/.clap/g20host.clap")"
sha256sum g20host.clap "$HOME/.clap/g20host.clap"
omarchy-studio-clap-validate g20host.clap || true   # structural report; the bypass waiver is known

if [ ! -d "$LAB/wrapper/src/.git" ]; then
  git clone -q --depth 1 --branch v0.18.0 https://github.com/free-audio/clap-wrapper.git "$LAB/wrapper/src"
fi
if ! grep -q 'maxFrames = 8192' "$LAB/wrapper/src/src/clap_proxy.h"; then
  git -C "$LAB/wrapper/src" apply "$ROOT/tools/clap-host-load/clap-wrapper-ardour-scan.patch"
fi
cmake -S "$LAB/wrapper/src" -B "$LAB/wrapper/build" -DCMAKE_BUILD_TYPE=Release \
  -DCLAP_WRAPPER_DOWNLOAD_DEPENDENCIES=ON -DCLAP_WRAPPER_OUTPUT_NAME=g20host >"$LAB/wrapper/configure.log"
cmake --build "$LAB/wrapper/build" --config Release -j"$(nproc)" >"$LAB/wrapper/build.log"
mkdir -p "$HOME/.vst3"
cp -a "$LAB/wrapper/build/Release/g20host.vst3" "$HOME/.vst3/"
sha256sum "$HOME/.vst3/g20host.vst3/Contents/$(uname -m)-linux/g20host.so"

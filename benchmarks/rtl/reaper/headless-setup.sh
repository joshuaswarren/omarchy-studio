#!/usr/bin/env bash
# Build a headless REAPER for reaper_rtl.sh without a display server:
#   - download REAPER for linux x86_64 or aarch64 and check its sha256;
#   - clone WDL at the commit the patch was made against, apply
#     headless-swell-autoclick.patch, build libSwell.so with NOGDK=1 and put it
#     beside the REAPER binary (REAPER's own readme describes this swap);
#   - install the RTL probe into Effects/ and select the JACK device in reaper.ini;
#   - build vloop and xrunc against the JACK library in use.
# Usage: headless-setup.sh <dir>
#   REAPER_VERSION (7.86), REAPER_ARCH (x86_64 or aarch64; default: uname -m) and
#   REAPER_SHA256 pin the tarball. The version is read back from REAPER at run time,
#   so a different build needs its own sha256 and its own verification, not just a
#   new number.
# Needs cc, make, git, curl, tar, xz, and JACK headers plus a JACK library: Arch's
# pipewire-jack ships both; Debian needs libjack-jackd2-dev for the headers and
# links against pipewire-jack's shim. JACK_CFLAGS/JACK_LIBS override the lookup.
set -eu
dir=${1:?directory to build in}
version=${REAPER_VERSION:-7.86}
case ${REAPER_ARCH:-$(uname -m)} in
  x86_64 | amd64)
    reaper_arch=x86_64
    default_sha256=c2f9d8616bd1dc6175993b82451e1c6e352c6761e7ae6d72400a3f3dfb03bedb
    ;;
  aarch64 | arm64)
    reaper_arch=aarch64
    default_sha256=5b33b51db5dac1f74172b449eb765b9778df4dbdcb164d930a947d8cb3476656
    ;;
  *)
    echo "unsupported REAPER_ARCH: ${REAPER_ARCH:-$(uname -m)} (want x86_64 or aarch64)" >&2
    exit 2
    ;;
esac
: "${REAPER_SHA256:=$default_sha256}"
reaper_tree=reaper_linux_$reaper_arch
wdl_commit=7e63ee35806a28d44cf02e7236a5c20ab34a5b2e
here=$(cd "$(dirname "$0")" && pwd)
mkdir -p "$dir"
cd "$dir"

if [ ! -x "$reaper_tree/REAPER/reaper" ]; then
  curl -fsSL -o reaper.tar.xz "https://www.reaper.fm/files/7.x/reaper${version/./}_linux_$reaper_arch.tar.xz"
  echo "$REAPER_SHA256  reaper.tar.xz" | sha256sum -c -
  tar -xJf reaper.tar.xz
fi

if [ ! -f WDL/WDL/swell/libSwell.so ]; then
  rm -rf WDL
  git init -q WDL
  git -C WDL fetch -q --depth 1 https://github.com/justinfrankel/WDL.git "$wdl_commit"
  git -C WDL checkout -q FETCH_HEAD
  git -C WDL apply "$here/headless-swell-autoclick.patch"
  make -C WDL/WDL/swell NOGDK=1 -j"$(nproc)" > libswell-build.log 2>&1
fi
cp WDL/WDL/swell/libSwell.so "$reaper_tree/REAPER/libSwell.so"
mkdir -p "$reaper_tree/REAPER/Effects" # a pristine tree has none; REAPER makes it on first run
cp "$here/omarchy_rtl_probe" "$reaper_tree/REAPER/Effects/"
# Select the JACK device in a fresh tree; an existing reaper.ini is left alone (REAPER
# keeps linux_audio_mode when it rewrites the file, and <dir> may be reused).
if ! [ -f "$reaper_tree/REAPER/reaper.ini" ]; then
  printf '[reaper]\nlinux_audio_mode=0\n' > "$reaper_tree/REAPER/reaper.ini"
fi

# JACK headers and library: pkg-config when it knows jack, else the common places.
if [ -z "${JACK_CFLAGS:-}" ] || [ -z "${JACK_LIBS:-}" ]; then
  if pc=$(pkg-config --silence-errors --cflags --libs jack 2> /dev/null) && [ -n "$pc" ]; then
    JACK_CFLAGS=$(pkg-config --cflags jack); JACK_LIBS=$(pkg-config --libs jack)
  else
    JACK_CFLAGS=""
    for d in /usr/include/pipewire-0.3/jack /usr/include/jack; do
      [ -f "$d/jack.h" ] && { JACK_CFLAGS="-I$(dirname "$d")"; break; }
    done
    JACK_LIB_DIR=""
    for d in /usr/lib/pipewire-0.3/jack "/usr/lib/$(cc -dumpmachine)/pipewire-0.3/jack"; do
      [ -d "$d" ] && JACK_LIB_DIR=$d && break
    done
    JACK_LIBS="-ljack"
    [ -n "$JACK_LIB_DIR" ] && JACK_LIBS="-L$JACK_LIB_DIR $JACK_LIBS"
  fi
fi
export JACK_CFLAGS JACK_LIBS
cc -O2 -Wall -Wextra ${JACK_CFLAGS} -o vloop "$here/vloop.c" ${JACK_LIBS} -lm
cc -O2 -Wall -Wextra ${JACK_CFLAGS} -o xrunc "$(dirname "$here")/xrunc.c" ${JACK_LIBS} -lm
echo "headless REAPER: $dir/$reaper_tree/REAPER (linux/$reaper_arch, JACK mode, headless libSwell.so)"
echo "clients: $dir/vloop $dir/xrunc"

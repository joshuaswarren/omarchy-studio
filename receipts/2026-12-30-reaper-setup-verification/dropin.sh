#!/bin/bash
R=$1; LAB=/tmp/reaper-guide-lab
D=$R/packaging/omarchy-studio-base/51-omarchy-studio-jack-latency.conf
mkdir -p $LAB/out; cd $LAB/out
for v in none pipewire.conf.d jack.conf.d; do
  X=$LAB/xdg-$v; mkdir -p $X/pipewire
  [ $v = none ] || install -Dm644 "$D" "$X/pipewire/$v/51-omarchy-studio-jack-latency.conf"
  export XDG_CONFIG_HOME=$X PIPEWIRE_RUNTIME_DIR=/tmp/rgl-$v XDG_RUNTIME_DIR=/tmp/rgl-$v
  mkdir -p $PIPEWIRE_RUNTIME_DIR
  echo "## $v: $(cd $X && find . -type f | tr '\n' ' ')"
  bash $R/benchmarks/rtl/reaper/graph.sh up $PIPEWIRE_RUNTIME_DIR $X
  PW_FORCE=0 SIZES=64 REAPER_DIR=$LAB/hl/reaper_linux_x86_64/REAPER VLOOP=$LAB/hl/vloop XRUNC=$LAB/hl/xrunc     bash $R/benchmarks/rtl/reaper_rtl.sh dropin-$v
  pw-metadata -n settings > dropin-$v-settings.txt
  bash $R/benchmarks/rtl/reaper/graph.sh down $PIPEWIRE_RUNTIME_DIR
done

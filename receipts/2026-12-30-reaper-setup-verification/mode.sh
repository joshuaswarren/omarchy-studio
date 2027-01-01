#!/bin/bash
# Which reaper.ini linux_audio_mode opens JACK? Usage: mode.sh <repo>
# The ini is the first-run seeder's block; only linux_audio_mode varies.
R=$1
LAB=/tmp/reaper-guide-lab
RT=/tmp/rgl-mode
export XDG_CONFIG_HOME=$LAB/xdg-jack.conf.d PIPEWIRE_RUNTIME_DIR=$RT XDG_RUNTIME_DIR=$RT
mkdir -p "$RT" "$LAB/out"
cd "$LAB/out" || exit 1
bash "$R/benchmarks/rtl/reaper/graph.sh" up "$RT" "$XDG_CONFIG_HOME"
for m in 0 1 2 3; do
  T=$LAB/mode$m
  cp -a "$LAB/hl/reaper_linux_x86_64/REAPER" "$T"
  printf '[reaper]\nlinux_audio_mode=%s\nlinux_audio_srate=48000\nlinux_audio_bsize=64\nautoclosetrackwnds=0\n' "$m" > "$T/reaper.ini"
  MODE_LOG=$LAB/out/mode$m.log pw-jack "$T/reaper" -newinst -nosplash -ignoreerrors "$LAB/mode.lua" > "mode$m.stdout" 2>&1 &
  p=$!
  for i in $(seq 1 160); do
    grep -q DONE "mode$m.log" 2>/dev/null && break
    sleep 0.25
  done
  echo "== seeded linux_audio_mode=$m"
  cat "mode$m.log" 2>/dev/null || echo "no log after 40 s"
  echo "REAPER JACK ports: $(pw-link -io | grep '^REAPER:' | tr '\n' ' ')"
  kill "$p"
  wait "$p" 2>/dev/null
  echo "ini after exit: $(grep linux_audio_mode "$T/reaper.ini")"
done
bash "$R/benchmarks/rtl/reaper/graph.sh" down "$RT"

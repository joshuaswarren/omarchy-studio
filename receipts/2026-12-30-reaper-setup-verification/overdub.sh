#!/bin/bash
# Where does REAPER place an overdub on PipeWire-JACK? Usage: overdub.sh <repo>
# Legs: "<forced quantum> <reaper.ini line or ->"
R=$1
LAB=/tmp/reaper-guide-lab
RT=/tmp/rgl-overdub
export XDG_CONFIG_HOME=$LAB/xdg-none PIPEWIRE_RUNTIME_DIR=$RT XDG_RUNTIME_DIR=$RT
SINK=omarchy_studio_bus_rtl_loop
mkdir -p "$RT" "$LAB/out"
cd "$LAB/out" || exit 1
python3 - "$LAB/click.wav" <<'PY'
import struct, sys, wave
n = 48000 * 3
s = [0] * n
for i in range(48000, 48000 + 480):   # 10 ms burst at exactly 1.000 s
    s[i] = 16384
w = wave.open(sys.argv[1], "wb")
w.setnchannels(1); w.setsampwidth(2); w.setframerate(48000)
w.writeframes(struct.pack("<%dh" % n, *s)); w.close()
PY
bash "$R/benchmarks/rtl/reaper/graph.sh" up "$RT" "$XDG_CONFIG_HOME"
leg() { # name quantum ini-line
  local T=$LAB/od-$1 log=$LAB/out/overdub-$1.log p i
  cp -a "$LAB/hl/reaper_linux_x86_64/REAPER" "$T"
  mkdir -p "$T/media"
  printf '[reaper]\nlinux_audio_mode=0\n%s\n' "$3" > "$T/reaper.ini"
  pw-metadata -n settings 0 clock.force-quantum "$2" > /dev/null
  OD_LOG=$log OD_WAV=$LAB/click.wav OD_GO=$T/go OD_MEDIA=$T/media \
    pw-jack "$T/reaper" -newinst -nosplash -ignoreerrors "$LAB/overdub.lua" > "overdub-$1.stdout" 2>&1 &
  p=$!
  for i in $(seq 1 160); do grep -q READY "$log" 2>/dev/null && break; sleep 0.25; done
  pw-link REAPER:out1 $SINK:playback_FL 2>/dev/null
  pw-link $SINK:monitor_FL REAPER:in1 2>/dev/null
  touch "$T/go"
  for i in $(seq 1 160); do grep -q DONE "$log" 2>/dev/null && break; sleep 0.25; done
  echo "== $1 quantum=$2 ini='$3'"
  cat "$log"
  kill "$p"; wait "$p" 2>/dev/null
}
for n in 1 2 3; do
  leg "q64-default-$n" 64 ""
  leg "q128-default-$n" 128 ""
  leg "q64-in64-$n" 64 "adjrecmanlatin=64"
  leg "q128-in128-$n" 128 "adjrecmanlatin=128"
done
pw-metadata -n settings 0 clock.force-quantum 0 > /dev/null
bash "$R/benchmarks/rtl/reaper/graph.sh" down "$RT"

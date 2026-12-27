#!/usr/bin/env bash
# A private PipeWire graph for reaper_rtl.sh, with the virtual loop sink.
#   graph.sh up <runtime-dir> [config-dir]   start pipewire and wireplumber on their
#                                           own socket, then create the loop sink; the
#                                           pids go to <runtime-dir>/*.pid. config-dir
#                                           (optional) is an XDG config root holding
#                                           pipewire/pipewire.conf.d/ drop-ins, so
#                                           this repo's 51-omarchy-studio-jack-latency.conf
#                                           can be measured without touching ~/.config.
#   graph.sh sink [name]                    (re)create the loop sink on the running graph
#   graph.sh down <runtime-dir>             stop exactly the processes started by up
# The loop sink is a null sink whose playback ports feed its own monitor: the loop is
# client out -> sink playback -> sink monitor -> client in, with no converters, so the
# numbers are the software path only.
set -eu
here=$(cd "$(dirname "$0")" && pwd)

create_sink() {
  local name=${1:-omarchy_studio_bus_rtl_loop}
  pw-cli create-node adapter "{ factory.name = support.null-audio-sink node.name = $name node.description = \"Studio RTL loopback\" media.class = Audio/Sink object.linger = true audio.position = [ FL FR ] monitor.channel-names = [ FL FR ] audio.rate = 48000 }" > /dev/null
}

case "${1:-}" in
  up)
    rt=${2:?runtime dir}; cfg=${3:-}
    mkdir -p "$rt"
    export PIPEWIRE_RUNTIME_DIR=$rt
    if [ -n "$cfg" ]; then export XDG_CONFIG_HOME=$cfg; fi
    setsid nohup pipewire > "$rt/pipewire.log" 2>&1 &
    echo $! > "$rt/pipewire.pid"
    for i in $(seq 1 40); do pw-metadata -n settings > /dev/null 2>&1 && break; sleep 0.25; done
    pw-metadata -n settings > /dev/null
    setsid nohup wireplumber > "$rt/wireplumber.log" 2>&1 &
    echo $! > "$rt/wireplumber.pid"
    for i in $(seq 1 40); do pw-dump 2>/dev/null | grep -q '"WirePlumber"' && break; sleep 0.25; done
    create_sink
    echo "pipewire $(cat "$rt/pipewire.pid") wireplumber $(cat "$rt/wireplumber.pid") on $rt; sink ${LOOP_SINK:-omarchy_studio_bus_rtl_loop}"
    ;;
  sink)
    : "${PIPEWIRE_RUNTIME_DIR:=/run/user/$(id -u)}"; export PIPEWIRE_RUNTIME_DIR
    create_sink "${LOOP_SINK:-omarchy_studio_bus_rtl_loop}"
    ;;
  down)
    rt=${2:?runtime dir}
    for n in wireplumber pipewire; do
      [ -f "$rt/$n.pid" ] || continue
      pid=$(cat "$rt/$n.pid")
      if ps -p "$pid" -o args= 2>/dev/null | grep -qx "$n"; then kill "$pid"; rm -f "$rt/$n.pid"; fi
    done
    ;;
  *)
    sed -n '2,13p' "$0" | sed 's/^# \{0,1\}//' >&2
    exit 2
    ;;
esac

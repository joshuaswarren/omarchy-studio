#!/usr/bin/env bash
# 32-frame periods with a 128-frame buffer: raw JACK2 and PipeWire.
set -u
cd ~/rtl-work || exit 1
(while sleep 2; do sync; done) &
syncer=$!
P="api.alsa.disable-batch = true api.alsa.period-size = 32 api.alsa.period-num = 4"
./exp.sh n1-fixed32x4-q32 32 "$P"
./exp.sh n2-fixed32x4-q64 64 "$P"
root=$PWD/jack2root/usr
systemctl --user stop pipewire.socket pipewire-pulse.socket pipewire pipewire-pulse wireplumber
sleep 2
(
  export PATH=$root/bin:$PATH LD_LIBRARY_PATH=$root/lib JACK_DRIVER_DIR=$root/lib/jack DEV=hw:V276
  X60=0 NPER=4 SIZES=32 ./loopback.sh raw "n3-raw32n4-$(date -u +%H%M%S)" > /dev/null
  X60=0 NPER=5 SIZES=32 ./loopback.sh raw "n4-raw32n5-$(date -u +%H%M%S)" > /dev/null
)
systemctl --user start pipewire.socket pipewire-pulse.socket pipewire pipewire-pulse wireplumber
kill $syncer
echo BATCH9-END

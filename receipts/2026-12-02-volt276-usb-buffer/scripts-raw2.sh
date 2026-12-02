#!/usr/bin/env bash
# Raw ALSA (JACK2 from a private prefix) at 32 and 48 frames; PipeWire stopped for the duration.
set -u
cd ~/rtl-work || exit 1
root=$PWD/jack2root/usr
export PATH=$root/bin:$PATH LD_LIBRARY_PATH=$root/lib JACK_DRIVER_DIR=$root/lib/jack DEV=hw:V276
systemctl --user stop pipewire.socket pipewire-pulse.socket pipewire pipewire-pulse wireplumber
trap 'systemctl --user start pipewire.socket pipewire-pulse.socket pipewire pipewire-pulse wireplumber' EXIT
sleep 2
X60=0 NPER=2 SIZES=64 ./loopback.sh raw g0-raw64n2 > /dev/null
X60=0 NPER=2 SIZES=48 ./loopback.sh raw g1-raw48n2 > /dev/null
X60=0 NPER=3 SIZES=48 ./loopback.sh raw g2-raw48n3 > /dev/null
X60=0 NPER=3 SIZES=32 taskset -c 7-11 ./loopback.sh raw g3-raw32n3-pcore > /dev/null
X60=0 NPER=2 SIZES=48 taskset -c 7-11 ./loopback.sh raw g4-raw48n2-pcore > /dev/null
for f in g*-results.txt; do sed 's/distinct=\[\([^]]\{0,80\}\)[^]]*\]/distinct=[\1]/' "$f"; done
echo RAW2-END

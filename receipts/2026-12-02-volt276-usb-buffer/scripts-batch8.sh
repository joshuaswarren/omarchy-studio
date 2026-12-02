#!/usr/bin/env bash
# Does the fixed 64x2 USB buffer cap larger quanta? Force 128 and 256.
set -u
cd ~/rtl-work || exit 1
(while sleep 2; do sync; done) &
syncer=$!
trap 'kill $syncer' EXIT
P="api.alsa.disable-batch = true api.alsa.period-size = 64 api.alsa.period-num = 2"
RUNS=2 ./exp.sh m1-fixed64x2-q256 256 "$P"
RUNS=2 ./exp.sh m2-fixed64x2-q128 128 "$P"
echo BATCH8-END

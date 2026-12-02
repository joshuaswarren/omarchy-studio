#!/usr/bin/env bash
# Fixed 64x4 USB buffer (256 frames): latency at 64, and does forced 128 still play?
set -u
cd ~/rtl-work || exit 1
(while sleep 2; do sync; done) &
syncer=$!
trap 'kill $syncer' EXIT
P='api.alsa.disable-batch = true api.alsa.period-size = 64 api.alsa.period-num = 4'
./exp.sh q1-fixed64x4-q64 64 "$P"
RUNS=2 ./exp.sh q2-fixed64x4-q128 128 "$P"
echo BATCH11-END

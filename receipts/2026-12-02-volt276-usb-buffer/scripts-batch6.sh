#!/usr/bin/env bash
# 60 s runs first; sync every 2 s so a host crash keeps the logs.
set -u
cd ~/rtl-work || exit 1
(while sleep 2; do sync; done) &
syncer=$!
trap 'kill $syncer' EXIT
RUNS=0 X60=1 ./exp.sh k1-n4-60s 64 "api.alsa.period-num = 4"
RUNS=0 X60=1 ./exp.sh k2-nobatch-ps64-n2-60s 64 "api.alsa.disable-batch = true api.alsa.period-size = 64 api.alsa.period-num = 2"
./exp.sh k3-n3 64 "api.alsa.period-num = 3"
./exp.sh k4-q32-n4 32 "api.alsa.period-num = 4"
./exp.sh k5-q32-n8 32 "api.alsa.period-num = 8"
echo BATCH6-END

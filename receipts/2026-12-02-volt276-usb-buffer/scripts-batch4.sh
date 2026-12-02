#!/usr/bin/env bash
set -u
cd ~/rtl-work || exit 1
X60=1 SKIP3=1 ./exp.sh i1-n4 64 "api.alsa.period-num = 4"
./exp.sh i3-n3 64 "api.alsa.period-num = 3"
./exp.sh i4-q32-n4 32 "api.alsa.period-num = 4"
./exp.sh i5-q32-n8 32 "api.alsa.period-num = 8"
echo BATCH4-END

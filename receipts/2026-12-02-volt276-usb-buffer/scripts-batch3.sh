#!/usr/bin/env bash
set -u
cd ~/rtl-work || exit 1
X60=1 ./exp.sh h2-nobatch-ps64-n2 64 "api.alsa.disable-batch = true api.alsa.period-size = 64 api.alsa.period-num = 2"
X60=1 ./exp.sh h1-n4 64 "api.alsa.period-num = 4"
./exp.sh h5-nobatch-ps64-n3 64 "api.alsa.disable-batch = true api.alsa.period-size = 64 api.alsa.period-num = 3"
./exp.sh h4-n4-irq 64 "api.alsa.period-num = 4 api.alsa.disable-tsched = true"
echo BATCH3-END

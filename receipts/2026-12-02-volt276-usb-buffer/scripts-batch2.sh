#!/usr/bin/env bash
# Second experiment batch: shrink the ALSA buffer so snd-usb-audio queues fewer URBs.
set -u
cd ~/rtl-work || exit 1
./exp.sh f1-n4 64 "api.alsa.period-num = 4"
./exp.sh f2-nobatch-ps64-n2 64 "api.alsa.disable-batch = true api.alsa.period-size = 64 api.alsa.period-num = 2"
./exp.sh f3-n3 64 "api.alsa.period-num = 3"
./exp.sh f4-n4-irq 64 "api.alsa.period-num = 4 api.alsa.disable-tsched = true"
./exp.sh f5-nobatch-ps64-n3 64 "api.alsa.disable-batch = true api.alsa.period-size = 64 api.alsa.period-num = 3"
echo BATCH2-END

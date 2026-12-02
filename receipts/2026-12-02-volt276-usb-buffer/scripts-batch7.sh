#!/usr/bin/env bash
# Skips experiments that already have a full result file.
set -u
cd ~/rtl-work || exit 1
(while sleep 2; do sync; done) &
syncer=$!
trap 'kill $syncer' EXIT
run() { # name quantum props
  if grep -qs "run=3" "$1"-[0-9]*-results.txt; then return; fi
  ./exp.sh "$@"
}
run k4-q32-n4 32 "api.alsa.period-num = 4"
run k5-q32-n8 32 "api.alsa.period-num = 8"
run k3-n3 64 "api.alsa.period-num = 3"
echo BATCH7-END

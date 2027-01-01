#!/bin/bash
# run a script with the unpacked packages overlaid on /usr, private to this mount ns
set -e
mount -t overlay overlay -o lowerdir=/tmp/reaper-guide-lab/pw/usr:/usr /usr
exec "$@"

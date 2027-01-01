#!/usr/bin/env bash
# Post-run artifact capture for the 2027-01-01 REAPER low-latency receipt.
# Run from the repo root AFTER reaper_rtl.sh finished, while the private graph
# (graph.sh up /tmp/pw-rt) is still up. Writes into a target artifact dir.
set -eu
repo=$(cd "$(dirname "$0")/../../.." && pwd)
art=$(readlink -m "${1:?artifact dir}")
rt=${2:-/tmp/pw-rt}
hl=$(readlink -m "${3:-/tmp/hl}")
run=$(readlink -m "${4:-/tmp/rtl-final}")
mkdir -p "$art"
cd "$run"

# 1. env + quantum settings after the pass (the harness trap reset force-quantum on exit)
"$repo/benchmarks/env.sh" > "$art/env.txt"
export PIPEWIRE_RUNTIME_DIR=$rt
pw-metadata -n settings > "$art/quantum-settings-after.txt"

sched_snapshot() { # $1 file  every audio-thread tid with chrt's policy and priority
  {
    echo "### $(date -u +%H:%M:%SZ) scheduling classes of the audio processes (chrt -p per tid)"
    echo "    PID     TID POLICY     RTPRIO COMMAND"
    for p in $(ps -eo pid=,comm= | awk '$2 ~ /^(pipewire|wireplumber|reaper|vloop|pw-vloop)$/ {print $1}'); do
      comm=$(ps -p "$p" -o comm= 2>/dev/null) || continue
      for t in /proc/"$p"/task/[0-9]*; do
        t=${t##*/}
        pol=$(chrt -p "$t" 2>/dev/null | sed -n 's/.*current scheduling policy: //p') || continue
        rpr=$(chrt -p "$t" 2>/dev/null | sed -n 's/.*current scheduling priority: //p')
        printf '%7d %7d %-10s %6s %s\n' "$p" "$t" "${pol:-?}" "${rpr:-?}" "$comm"
      done
    done | sort -n -u
  } > "$1"
}

# 2. scheduling after the pass (pipewire + wireplumber remain; the clients are gone)
sched_snapshot "$art/scheduling.txt"
{
  echo "### limits of this shell"
  echo "ulimit -r (RT priority) = $(ulimit -r)"
  echo "ulimit -e (scheduling priority) = $(ulimit -e)"
  echo "### load average at capture time"
  uptime
} >> "$art/scheduling.txt"

# 3. a dedicated forced-64 leg with the settings dump and the scheduling snapshot
#    captured mid-leg, when vloop/REAPER are alive
mkdir -p /tmp/rtl-settings && cd /tmp/rtl-settings
env PIPEWIRE_RUNTIME_DIR=$rt REAPER_DIR=$hl/reaper_linux_x86_64/REAPER \
  VLOOP=$hl/vloop XRUNC=$hl/xrunc SIZES=64 RUNS=1 X60=0 SECS=8 \
  "$repo/benchmarks/rtl/reaper_rtl.sh" settingsdemo > /dev/null 2>&1 &
leg=$!
sleep 5
PIPEWIRE_RUNTIME_DIR=$rt pw-metadata -n settings > "$art/quantum-settings-forced-64.txt"
sched_snapshot "$art/scheduling-during-64.txt"          # the vloop leg
sleep 8
sched_snapshot "$art/scheduling-during-64.reaper"        # the REAPER leg (alive ~11-21 s in)
cat "$art/scheduling-during-64.reaper" >> "$art/scheduling-during-64.txt"
rm "$art/scheduling-during-64.reaper"
wait $leg || true
cp /tmp/rtl-settings/settingsdemo-results.txt "$art/" 2>/dev/null || true

# 4. reported-latency lines of every headless REAPER run in the pass
cd "$run"
{
  echo "# 'reported' lines of every headless REAPER run in the final pass (GetInputOutputLatency /"
  echo "# GetOutputLatency read back at run time). One line per run, from final-reaper-<size>-<run>.log."
  for f in final-reaper-*-*.log; do
    echo "## $f"
    grep -E '^(device BSIZE|RESULT|reported) ' "$f" || true
  done
} > "$art/reported-latency.txt"

# 5. REAPER's ini as the runs left it (device mode + buffer recording)
cp "$hl/reaper_linux_x86_64/REAPER/reaper.ini" "$art/reaper.ini"

# 6. daemon logs, pw-top samples at the gate quanta, 60 s logs, xrunc log
cp "$rt/pipewire.log" "$art/pipewire-daemon.txt"
cp "$rt/wireplumber.log" "$art/wireplumber-daemon.txt"
cp final-pwtop-reaper-32-x60.txt "$art/pwtop-reaper-32-x60.txt"
cp final-pwtop-reaper-64-x60.txt "$art/pwtop-reaper-64-x60.txt"
cp final-reaper-64-x60.log "$art/reaper-64-x60-log.txt"
cp final-vloop-64-x60.log "$art/vloop-64-x60-log.txt"
cp final-xrunc-reaper-64.log "$art/xrunc-reaper-64-log.txt" 2>/dev/null || true
cp final-reaper-32-x60.log "$art/reaper-32-x60-log.txt"

# 7. inputs: sha256 of every input, package versions, container, WDL build log
{
  echo "# inputs, sha256"
  sha256sum "$hl/reaper.tar.xz" "$hl/reaper_linux_x86_64/REAPER/reaper" \
    "$hl/reaper_linux_x86_64/REAPER/libSwell.so" "$hl/vloop" "$hl/xrunc" \
    "$hl/WDL/WDL/swell/swell-generic-headless.cpp" \
    "$repo/benchmarks/rtl/reaper/headless-swell-autoclick.patch" \
    "$repo/benchmarks/rtl/reaper/omarchy_rtl_probe" \
    "$repo/benchmarks/rtl/reaper/rtl.lua" \
    "$repo/benchmarks/rtl/reaper/vloop.c" \
    "$repo/benchmarks/rtl/reaper_rtl.sh" \
    "$repo/benchmarks/rtl/reaper/summarize.awk" \
    "$repo/benchmarks/rtl/reaper/graph.sh" \
    "$repo/benchmarks/rtl/reaper/headless-setup.sh" | sed "s|$hl/|hl/|; s|$repo/|repo: |"
  echo "# repo HEAD: $(git -C "$repo" rev-parse HEAD)"
  echo "# WDL commit: 7e63ee35806a28d44cf02e7236a5c20ab34a5b2e"
  echo "# REAPER: version read back from the run logs ($(head -1 final-reaper-64-x60.log); tarball sha256 pinned by headless-setup.sh; libSwell rebuilt here with trixie's gcc, so its sha256 differs from the bookworm-gcc builds in the 2026-12-27/31 receipts)"
  dpkg-query -W -f='${Package}:amd64=${Version}\n' 2>/dev/null \
    | grep -E 'pipewire|wireplumber|libjack-jackd2|libasound2' || true
  echo "# compiler: $(cc --version | head -1)"
  echo "# container: $(grep PRETTY_NAME /etc/os-release | cut -d'"' -f2), kernel $(uname -r), $(nproc) vCPU, no /dev/snd: $(test -e /dev/snd && echo present || echo absent)"
} > "$art/inputs.txt"
cp "$hl/libswell-build.log" "$art/libswell-build.txt" 2>/dev/null || true

# 8. console.txt: start line + the pass output (tee'd verbatim into results.txt) + exit marker;
#    quantum-settings-before.txt is the dump taken before the pass started.
cp /tmp/rtl-quantum-settings-before.txt "$art/quantum-settings-before.txt"
{
  started=$(date -u -d @"$(stat -c %Y final-vloop-32-1.log)" +%Y-%m-%dT%H:%M:%SZ)
  echo "start $started (mtime of final-vloop-32-1.log) host_kernel=$(uname -r) pipewire=$(pipewire --version | awk '/^Linked with/ {print $NF}') wireplumber=$(wireplumber --version 2>/dev/null | awk '/^Linked with/ {print $NF}') reaper_dir=$hl/reaper_linux_x86_64/REAPER settings: $(grep -o "key:'clock\.[a-z-]*' value:'[^']*'" "$art/quantum-settings-before.txt" | tr '\n' ' ')"
  cat final-results.txt
  echo "harness exit: $(cat /tmp/rtl-harness-exit 2>/dev/null || echo 'see receipt')"
} > "$art/console.txt"
cp final-results.txt "$art/results.txt"
echo "artifacts in $art:"; ls "$art"

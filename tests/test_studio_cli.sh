#!/bin/bash
# Headless tests for the omarchy-studio on|off|status CLI (issue #1).
# A stub filesystem root carries the payload dir, /etc, /proc/sys and a fake
# /sys/devices/system/cpu topology, so no real host state is touched and
# the sysctl/udevadm/systemctl calls run under OMARCHY_STUDIO_NOEXEC.
set -u

SCRIPT=$(dirname "$0")/../packaging/omarchy-studio-base/omarchy-studio
PKGDIR=$(dirname "$0")/../packaging/omarchy-studio-base
TD=$(mktemp -d /tmp/studio-cli-test.XXXXXX)
trap 'rm -rf "$TD"' EXIT
pass=0
fail=0

check() { # $1=name $2=expected-substring-or-file $3=actual-or-mode
  local name=$1 want=$2 have=$3
  if [ "$3" = "--file" ]; then
    [ -f "$want" ] && have=present || have=missing
    want=present
  elif [ "$3" = "--nofile" ]; then
    [ -f "$want" ] && have=present || have=missing
    want=missing
  fi
  if printf '%s' "$have" | grep -qF -- "$want"; then
    pass=$((pass + 1))
  else
    fail=$((fail + 1))
    printf 'FAIL %s\n  wanted: %s\n  got: %s\n' "$name" "$want" "$have" >&2
  fi
}

# make_root <dir> <intel-hybrid|arm-biglittle|uniform>: builds a stub root
# with the payload and a fake CPU topology. The fixtures model the real
# sysfs interfaces: Intel hybrid publishes /sys/devices/cpu_core/cpus and
# cpu_atom/cpus list files; ARM big.LITTLE publishes per-CPU cpu_capacity.
make_root() {
  local root=$1 mode=$2 i
  mkdir -p "$root/usr/lib/omarchy-studio/rt" "$root/etc" "$root/proc/sys" "$root/sys/devices/system/cpu"
  cp "$PKGDIR/rt-99-sysctl.conf" "$root/usr/lib/omarchy-studio/rt/99-omarchy-studio-sysctl.conf"
  cp "$PKGDIR/rt-99-audio-limits.conf" "$root/usr/lib/omarchy-studio/rt/99-omarchy-studio-audio-limits.conf"
  cp "$PKGDIR/rt-60-audio.rules" "$root/usr/lib/omarchy-studio/rt/60-omarchy-studio-audio.rules"
  cp "$PKGDIR/rt-rtirq.conf" "$root/usr/lib/omarchy-studio/rt/rtirq.conf"
  cp "$PKGDIR/rt-audio-rt.slice" "$root/usr/lib/omarchy-studio/rt/audio-rt.slice"
  cp "$PKGDIR/rt-studio-ai.slice" "$root/usr/lib/omarchy-studio/rt/studio-ai.slice"
  # WirePlumber payload path the status check reads.
  mkdir -p "$root/usr/share/wireplumber/wireplumber.conf.d"
  cp "$PKGDIR/51-omarchy-studio-proaudio.conf" \
    "$root/usr/share/wireplumber/wireplumber.conf.d/"
  for i in 0 1 2 3 4 5 6 7; do
    mkdir -p "$root/sys/devices/system/cpu/cpu$i/topology" "$root/sys/devices/system/cpu/cpu$i/cpufreq"
    if [ "$mode" = arm-biglittle ]; then
      if [ "$i" -lt 4 ]; then printf '512\n'; else printf '1024\n'; fi \
        > "$root/sys/devices/system/cpu/cpu$i/cpu_capacity"
    fi
    printf 'performance\n' > "$root/sys/devices/system/cpu/cpu$i/cpufreq/scaling_governor"
  done
  if [ "$mode" = intel-hybrid ]; then
    mkdir -p "$root/sys/devices/cpu_core" "$root/sys/devices/cpu_atom"
    printf '4-7\n' > "$root/sys/devices/cpu_core/cpus"
    printf '0-3\n' > "$root/sys/devices/cpu_atom/cpus"
  fi
  # Stub /proc/sys values matching the tuned state.
  mkdir -p "$root/proc/sys/vm" "$root/proc/sys/fs/inotify" "$root/proc/sys/dev/hpet"
  printf '10\n' > "$root/proc/sys/vm/swappiness"
  printf '524288\n' > "$root/proc/sys/fs/inotify/max_user_watches"
  printf '2048\n' > "$root/proc/sys/dev/hpet/max-user-freq"
  printf 'Linux version 6.10.10-arch1-1 (x86_64) preempt dynamic\n' > "$root/proc/version"
  # Stub group with the test user in audio.
  printf 'audio:x:995:studio\nrealtime:x:996:studio\n' > "$root/etc/group"
}

run_cli() { # $1=root $2=command
  OMARCHY_STUDIO_ROOT=$1 \
  OMARCHY_STUDIO_SYS=$1/sys/devices/system/cpu \
  OMARCHY_STUDIO_PROC=$1/proc \
  OMARCHY_STUDIO_NOEXEC=1 \
  USER=studio \
  bash "$SCRIPT" "$2" 2>/dev/null
}

# ---- hybrid topology: on stages files and isolates P/E cores -----------
ROOT1=$TD/hybrid
make_root "$ROOT1" intel-hybrid
# A foreign rtirq.conf must be backed up, not clobbered.
printf 'RTIRQ_NAME_LIST="rtc"\n' > "$ROOT1/etc/rtirq.conf"

out=$(run_cli "$ROOT1" on)
check "on prints cpusets" "audio-rt=4-7, studio-ai=0-3" "$out"
check "sysctl staged" "$ROOT1/etc/sysctl.d/99-omarchy-studio.conf" --file
check "limits staged" "$ROOT1/etc/security/limits.d/99-omarchy-studio-audio.conf" --file
check "udev staged" "$ROOT1/etc/udev/rules.d/60-omarchy-studio-audio.rules" --file
check "rtirq staged" "snd usb" "$(cat "$ROOT1/etc/rtirq.conf")"
check "rtirq backup kept" "rtc" "$(cat "$ROOT1/etc/rtirq.conf.pre-omarchy-studio")"
check "audio-rt unit staged" "$ROOT1/etc/systemd/system/audio-rt.slice" --file
check "studio-ai unit staged" "$ROOT1/etc/systemd/system/studio-ai.slice" --file
check "audio-rt cpuset" "AllowedCPUs=4-7" "$(cat "$ROOT1/etc/systemd/system/audio-rt.slice.d/cpuset.conf")"
check "studio-ai cpuset" "AllowedCPUs=0-3" "$(cat "$ROOT1/etc/systemd/system/studio-ai.slice.d/cpuset.conf")"
check "state marker" "$ROOT1/var/lib/omarchy-studio/enabled" --file

# ---- status against the tuned stub root --------------------------------
out=$(run_cli "$ROOT1" status)
check "status audio group" "ok    audio group" "$out"
check "status rt limits" "ok    rt limits" "$out"
check "status governor" "ok    governor" "$out"
check "status swappiness" "ok    swappiness" "$out"
check "status inotify" "ok    inotify watches" "$out"
check "status hpet" "ok    hpet user-freq" "$out"
check "status preempt" "ok    kernel preemption" "$out"
check "status isolation" "audio-rt=4-7 studio-ai=0-3" "$out"
check "status profile" "ok    pro-audio profile" "$out"
check "status enabled" "ok    enabled" "$out"
check "status summary" "0 warnings, 0 failures" "$out"

# ---- off removes staged files and restores the foreign rtirq.conf ------
out=$(run_cli "$ROOT1" off)
check "off output" "omarchy-studio: off" "$out"
check "sysctl removed" "$ROOT1/etc/sysctl.d/99-omarchy-studio.conf" --nofile
check "limits removed" "$ROOT1/etc/security/limits.d/99-omarchy-studio-audio.conf" --nofile
check "udev removed" "$ROOT1/etc/udev/rules.d/60-omarchy-studio-audio.rules" --nofile
check "slices removed" "$ROOT1/etc/systemd/system/audio-rt.slice" --nofile
check "cpuset dir removed" "$ROOT1/etc/systemd/system/audio-rt.slice.d/cpuset.conf" --nofile
check "rtirq restored" "rtc" "$(cat "$ROOT1/etc/rtirq.conf")"
check "backup consumed" "$ROOT1/etc/rtirq.conf.pre-omarchy-studio" --nofile
check "marker removed" "$ROOT1/var/lib/omarchy-studio/enabled" --nofile

# ---- uniform topology: no isolation, status warns honestly -------------
ROOT2=$TD/uniform
make_root "$ROOT2" uniform
out=$(run_cli "$ROOT2" on)
check "uniform on reports" "uniform topology: no core isolation" "$out"
check "uniform audio-rt" "AllowedCPUs=0-7" "$(cat "$ROOT2/etc/systemd/system/audio-rt.slice.d/cpuset.conf")"
out=$(run_cli "$ROOT2" status)
check "uniform warns" "warn  core isolation" "$out"

# ---- ARM big.LITTLE: cpu_capacity drives the same split ----------------
ROOT4=$TD/arm
make_root "$ROOT4" arm-biglittle
out=$(run_cli "$ROOT4" on)
check "arm on prints cpusets" "audio-rt=4-7, studio-ai=0-3" "$out"
check "arm audio-rt cpuset" "AllowedCPUs=4-7" "$(cat "$ROOT4/etc/systemd/system/audio-rt.slice.d/cpuset.conf")"
check "arm studio-ai cpuset" "AllowedCPUs=0-3" "$(cat "$ROOT4/etc/systemd/system/studio-ai.slice.d/cpuset.conf")"

# ---- a user-edited rtirq.conf survives off ------------------------------
printf 'RTIRQ_NAME_LIST="snd usb i8042 custom"\n' > "$ROOT4/etc/rtirq.conf"
out=$(run_cli "$ROOT4" off)
check "edited rtirq kept" "custom" "$(cat "$ROOT4/etc/rtirq.conf.omarchy-studio-bak")"
check "edited rtirq not deleted" "$ROOT4/etc/rtirq.conf" --nofile

# ---- fresh host: status fails instead of pretending --------------------
ROOT3=$TD/fresh
make_root "$ROOT3" intel-hybrid
out=$(run_cli "$ROOT3" status); rc=$?
check "fresh status fails rc" "1" "$rc"
check "fresh status failure" "fail  rt limits" "$out"
check "fresh status enabled warn" "warn  enabled" "$out"

printf 'test_studio_cli: %d passed, %d failed\n' "$pass" "$fail"
[ "$fail" -eq 0 ]

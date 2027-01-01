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

check_eq() { # $1=name $2=expected-exact $3=actual
  if [ "$2" = "$3" ]; then
    pass=$((pass + 1))
  else
    fail=$((fail + 1))
    printf 'FAIL %s\n  wanted exactly: %s\n  got: %s\n' "$1" "$2" "$3" >&2
  fi
}

cpus_of() { # $1=cpuset.cpus file — exact mask, or EMPTY when cleared/absent
  local v
  v=$(tr -d '\n' < "$1" 2>/dev/null)
  [ -n "$v" ] && printf '%s' "$v" || printf EMPTY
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

run_cli() { # $1=root $2+=command
  local root=$1; shift
  OMARCHY_STUDIO_ROOT=$root \
  OMARCHY_STUDIO_SYS=$root/sys/devices/system/cpu \
  OMARCHY_STUDIO_PROC=$root/proc \
  OMARCHY_STUDIO_NOEXEC=1 \
  USER=studio \
  bash "$SCRIPT" "$@" 2>/dev/null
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

# user-manager copies: the user manager cannot see /etc/systemd/system
# units, so the slice and its cpuset are also staged under /etc/systemd/user.
check "user audio-rt staged" "$ROOT1/etc/systemd/user/audio-rt.slice" --file
check "user audio-rt cpuset" "AllowedCPUs=4-7" "$(cat "$ROOT1/etc/systemd/user/audio-rt.slice.d/cpuset.conf")"
check "user studio-ai cpuset" "AllowedCPUs=0-3" "$(cat "$ROOT1/etc/systemd/user/studio-ai.slice.d/cpuset.conf")"
for u_svc in pipewire pipewire-pulse wireplumber; do
  check "user $u_svc slice drop-in" \
    "[Service]
Slice=audio-rt.slice
CPUAffinity=4-7" \
    "$(cat "$ROOT1/etc/systemd/user/$u_svc.service.d/omarchy-studio-slice.conf")"
done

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
check "user slices removed" "$ROOT1/etc/systemd/user/audio-rt.slice" --nofile
check "user cpuset removed" "$ROOT1/etc/systemd/user/audio-rt.slice.d/cpuset.conf" --nofile
for u_svc in pipewire pipewire-pulse wireplumber; do
  check "user $u_svc drop-in removed" \
    "$ROOT1/etc/systemd/user/$u_svc.service.d/omarchy-studio-slice.conf" --nofile
done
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

# ---- quantum switcher (issue #3) ---------------------------------------
# A fake pw-metadata records write invocations in $TD/meta-log and answers
# reads from the fixture file named by $TD/meta-fixture.
cat > "$TD/fake-meta" << EOF
#!/bin/bash
echo "\$@" >> "$TD/meta-log"
if [ "\$#" -ge 3 ]; then exit 0; fi
cat "\$(cat "$TD/meta-fixture")"
EOF
chmod +x "$TD/fake-meta"

cat > "$TD/meta-update-fmt" << 'EOF'
update: id:0 key:'clock.force-quantum' value:'512' type:''
update: id:0 key:'clock.quantum' value:'1024' type:''
EOF
cat > "$TD/meta-kv-fmt" << 'EOF'
Object: 0
  clock.force-quantum = 0
  clock.quantum = 256
  clock.rate = 48000
EOF
printf '%s' "$TD/meta-update-fmt" > "$TD/meta-fixture"

run_q() { # args passed straight through; no NOEXEC — writes must reach the fake
  OMARCHY_STUDIO_ROOT="$TD/qroot" \
    PW_METADATA="$TD/fake-meta" bash "$SCRIPT" quantum "$@" 2>&1
}

# 1. show parses the real monitor-stream format.
out=$(run_q show)
check "quantum show update-fmt" "512" "$out"

# 2. show parses the key = value format and falls back to clock.quantum
#    when force-quantum is 0.
printf '%s' "$TD/meta-kv-fmt" > "$TD/meta-fixture"
out=$(run_q show)
check "quantum show kv-fmt" "256" "$out"

# 3. set writes clock.force-quantum through pw-metadata.
printf '%s' "$TD/meta-update-fmt" > "$TD/meta-fixture"
: > "$TD/meta-log"
out=$(run_q 64)
check "quantum set prints" "omarchy-studio: quantum 64" "$out"
check "quantum set writes" "0 clock.force-quantum 64" "$(tail -1 "$TD/meta-log")"

# 4. cycle advances to the next allowed value.
: > "$TD/meta-log"
out=$(run_q cycle)
check "quantum cycle 512->1024" "clock.force-quantum 1024" "$(tail -1 "$TD/meta-log")"

# 5. cycle wraps 1024 back to 32.
cat > "$TD/meta-1024" << 'EOF'
update: id:0 key:'clock.force-quantum' value:'1024' type:''
EOF
printf '%s' "$TD/meta-1024" > "$TD/meta-fixture"
: > "$TD/meta-log"
out=$(run_q cycle)
check "quantum cycle wraps to 32" "clock.force-quantum 32" "$(tail -1 "$TD/meta-log")"

# 6. a value outside the allowed set is refused without writing.
: > "$TD/meta-log"
out=$(run_q 999); rc=$?
check "quantum rejects 999" "0" "$([ "$rc" -ne 0 ] && echo 0 || echo 1)"
check "quantum no write on reject" "meta-log empty" "$([ ! -s "$TD/meta-log" ] && echo 'meta-log empty')"

# 7. set 0 clears the force so the hardware quantum applies again.
: > "$TD/meta-log"
out=$(run_q set 0)
check "quantum clear prints" "omarchy-studio: quantum force cleared (following hardware)" "$out"
check "quantum clear writes 0" "0 clock.force-quantum 0" "$(tail -1 "$TD/meta-log")"

# 8. named latency profiles aligned with eurorack-omarchy's PipeWire
#    profiles (green head 65f26b1): balanced=1024, studio=256, live=128
#    frames @ 48 kHz.
: > "$TD/meta-log"
out=$(run_q profile balanced)
check "quantum profile balanced prints" "omarchy-studio: quantum 1024 (balanced profile, ~21.3 ms @ 48 kHz)" "$out"
check "quantum profile balanced writes" "0 clock.force-quantum 1024" "$(tail -1 "$TD/meta-log")"
: > "$TD/meta-log"
out=$(run_q profile studio)
check "quantum profile studio writes" "0 clock.force-quantum 256" "$(tail -1 "$TD/meta-log")"
: > "$TD/meta-log"
out=$(run_q profile live)
check "quantum profile live writes" "0 clock.force-quantum 128" "$(tail -1 "$TD/meta-log")"

# 9. the bare profile names work too (same dispatch style as set values).
: > "$TD/meta-log"
out=$(run_q studio)
check "quantum bare studio prints" "omarchy-studio: quantum 256 (studio profile, ~5.3 ms @ 48 kHz)" "$out"
check "quantum bare studio writes" "0 clock.force-quantum 256" "$(tail -1 "$TD/meta-log")"

# 10. an unknown profile is refused without writing.
: > "$TD/meta-log"
out=$(run_q profile turbo); rc=$?
check "quantum profile rejects turbo" "0" "$([ "$rc" -ne 0 ] && echo 0 || echo 1)"
check "quantum profile no write on reject" "meta-log empty" "$([ ! -s "$TD/meta-log" ] && echo 'meta-log empty')"

# ---- freeze (issue #4) ---------------------------------------------------
# Fakes model the REAL upstream surface: omarchy-snapshot knows
# create|restore (restore takes no snapshot arg on Limine — it runs
# interactive limine-snapper-restore); `snapper -c root list` owns the
# snapshot table and `modify` the metadata. snap-n is the shared counter
# fake-snapshot's create bumps and fake-snapper's list prints. No NOEXEC —
# the fakes are the boundary.

cat > "$TD/fake-snapshot" << EOF
#!/usr/bin/env bash
case "\$1" in
  create)
    n=\$(( \$(cat "$TD/snap-n" 2>/dev/null || echo 0) + 1 ))
    echo "\$n" > "$TD/snap-n"
    echo "create" >> "$TD/snap-log";;
  restore) echo "restore \$2" >> "$TD/snap-log";;
  *) echo "fake-snapshot: unknown '\$1'" >&2; exit 1;;
esac
EOF
chmod +x "$TD/fake-snapshot"

cat > "$TD/fake-snapper" << EOF
#!/usr/bin/env bash
# snapper -c root list | -c root modify ...
[ "\$1" = -c ] && [ "\$2" = root ] || exit 1
case "\$3" in
  list)
    i=1
    while [ \$i -le \$(cat "$TD/snap-n" 2>/dev/null || echo 0) ]; do
      printf '%s | single   | | 2026-12-09 | desc\n' "\$i"
      i=\$((i + 1))
    done;;
  modify) echo "modify \$*" >> "$TD/snapper-log";;
  *) exit 1;;
esac
EOF
chmod +x "$TD/fake-snapper"

cat > "$TD/fake-pacman" << EOF
#!/usr/bin/env bash
[ "\$1" = -Q ] || exit 1
awk -v n="\$2" '\$1 == n { print \$1, \$2; f = 1 } END { exit !f }' "$TD/pkg-db"
EOF
chmod +x "$TD/fake-pacman"

cat > "$TD/pkg-db" << 'EOF'
linux 6.12.1-1
pipewire 1.4.9-1
wireplumber 0.5.12-1
jack2 1.9.22-1
EOF

mkdir -p "$TD/root/etc/sysctl.d"
printf 'vm.swappiness=10\n' > "$TD/root/etc/sysctl.d/99-omarchy-studio.conf"

run_f() {
  OMARCHY_STUDIO_ROOT="$TD/root" \
    OMARCHY_SNAPSHOT="$TD/fake-snapshot" \
    SNAPPER="$TD/fake-snapper" \
    PACMAN="$TD/fake-pacman" \
    bash "$SCRIPT" freeze "$@" 2>&1
}

# 1. freeze creates a snapshot, labels + protects it via snapper modify,
#    and writes a manifest pinning the installed audio packages and config
#    hashes. Manifests live on the boot partition, not the root subvol —
#    they must survive the rollback they verify.
: > "$TD/snap-log"; : > "$TD/snapper-log"
out=$(run_f baseline)
check "freeze prints" "omarchy-studio: froze baseline as snapshot 1 (4 pinned pkgs, /home untouched)" "$out"
check "freeze snapper label" "modify --description omarchy-studio freeze: baseline" "$(tail -1 "$TD/snapper-log")"
check "freeze snapper no-cleanup" "--cleanup-algorithm" "$(tail -1 "$TD/snapper-log")"
check "freeze snapper important" "--userdata important=yes" "$(tail -1 "$TD/snapper-log")"
M="$TD/root/boot/omarchy-studio/freeze/baseline.manifest"
check "freeze manifest snapshot" "snapshot=1" "$(sed -n 's/^\(snapshot=.*\)/\1/p' "$M")"
check "freeze manifest pins pipewire" "pkg pipewire 1.4.9-1" "$(grep '^pkg pipewire' "$M")"
check "freeze manifest hashes cfg" "cfg etc/sysctl.d/99-omarchy-studio.conf $(sha256sum "$TD/root/etc/sysctl.d/99-omarchy-studio.conf" | awk '{print $1}')" "$(grep '^cfg etc/sysctl' "$M")"

# 2. a second freeze gets the next snapshot number.
out=$(run_f second)
check "freeze second number" "snapshot=2" "$(grep '^snapshot=' "$TD/root/boot/omarchy-studio/freeze/second.manifest")"

# 3. bad labels are refused before touching snapper.
: > "$TD/snap-log"
out=$(run_f 'bad label'); rc=$?
check "freeze rejects bad label" "0" "$([ "$rc" -ne 0 ] && echo 0 || echo 1)"
check "freeze no snapshot on reject" "snap-log empty" "$([ ! -s "$TD/snap-log" ] && echo 'snap-log empty')"

# 4. list shows both freezes.
out=$(run_f list)
check "freeze list count" "2" "$(printf '%s\n' "$out" | grep -c 'snapshot')"
check "freeze list labels" "1" "$(printf '%s\n' "$out" | grep -c '^baseline')"

# 5. verify passes against an unchanged system.
out=$(run_f verify baseline); rc=$?
check "freeze verify clean rc" "0" "$rc"
check "freeze verify clean tail" "omarchy-studio: freeze baseline verified — audio stack matches the snapshot" "$(printf '%s\n' "$out" | tail -1)"

# 6. a package version change drifts the manifest.
sed -i 's/^pipewire .*/pipewire 1.4.10-1/' "$TD/pkg-db"
out=$(run_f verify baseline); rc=$?
check "freeze verify pkg drift rc" "1" "$rc"
check "freeze verify pkg drift line" "1" "$(printf '%s\n' "$out" | grep -c 'DRIFT pkg pipewire')"
sed -i 's/^pipewire .*/pipewire 1.4.9-1/' "$TD/pkg-db"

# 7. an edited staged config drifts too.
printf 'vm.swappiness=20\n' > "$TD/root/etc/sysctl.d/99-omarchy-studio.conf"
out=$(run_f verify baseline); rc=$?
check "freeze verify cfg drift rc" "1" "$rc"
check "freeze verify cfg drift line" "1" "$(printf '%s\n' "$out" | grep -c 'DRIFT cfg etc/sysctl')"
printf 'vm.swappiness=10\n' > "$TD/root/etc/sysctl.d/99-omarchy-studio.conf"

# 8. rollback on Limine calls bare `restore` (upstream takes no snapshot
#    arg — limine-snapper-restore prompts) and names the number to pick.
: > "$TD/snap-log"
out=$(run_f rollback baseline)
check "freeze rollback limine call" "restore " "$(tail -1 "$TD/snap-log")"
check "freeze rollback limine names N" "pick snapshot 1" "$out"

# 9. rollback by bare number resolves the manifest the same way.
run_f rollback 2 >/dev/null
check "freeze rollback by number" "restore " "$(tail -1 "$TD/snap-log")"

# 10. unknown labels fail without a restore call.
: > "$TD/snap-log"
out=$(run_f rollback ghost); rc=$?
check "freeze rollback unknown rc" "0" "$([ "$rc" -ne 0 ] && echo 0 || echo 1)"
check "freeze rollback unknown no call" "snap-log empty" "$([ ! -s "$TD/snap-log" ] && echo 'snap-log empty')"

# ---- synth (issue #7) ---------------------------------------------------
# Toolchain fakes log argv; the renderer writes the gate's file contract.
# CLAP_DIR redirects the install into the stub root — real ~/.clap is
# never touched.

cat > "$TD/fake-faust2clap" << EOF
#!/usr/bin/env bash
# Mirrors faust2clap (Faust 2.95): the plugin lands in <name>-clap/build/,
# not next to the .dsp, and without --no-install it is copied into the user
# CLAP dir at once — before any gate has seen it.
: "\${FAKE_LOG:=/dev/null}" "\${FAKE_HOME_CLAP:=\${TMPDIR:-/tmp}/studio-cli-fake-clap.\$\$}"
echo "faust2clap \$*" >> "\$FAKE_LOG"
[ "\${FAUST2CLAP_FAIL:-}" = 1 ] && exit 1
[ "\${FAUST2CLAP_EMPTY:-}" = 1 ] && exit 0
for a in "\$@"; do case "\$a" in *.dsp) src=\$a;; esac; done
base=\${src%.*}; name=\$(basename "\$base")
mkdir -p "\$base-clap/build"
echo "built by faust2clap" > "\$base-clap/build/\$name.clap"
case " \$* " in
  *" --no-install "*) ;;
  *) mkdir -p "\$FAKE_HOME_CLAP"; cp "\$base-clap/build/\$name.clap" "\$FAKE_HOME_CLAP/";;
esac
EOF
cat > "$TD/fake-cmaj" << EOF
#!/usr/bin/env bash
echo "cmaj \$*" >> "$TD/synth-log"
touch "\${2%.*}.clap"
EOF
cat > "$TD/fake-render" << EOF
#!/usr/bin/env bash
echo "render \$*" >> "$TD/synth-log"
for f in impulse silence noise stress6db sweep tone choke; do : > "\$2/\$f.wav"; done
printf '8000\n9000\n' > "\$2/timing.txt"
EOF
cat > "$TD/fake-render-empty" << EOF
#!/usr/bin/env bash
echo "render-empty \$*" >> "$TD/synth-log"
EOF
cat > "$TD/fake-dspgate" << EOF
#!/usr/bin/env bash
echo "dspgate \$*" >> "$TD/synth-log"
echo '{"pass":true}'
EOF
cat > "$TD/fake-dspgate-fail" << EOF
#!/usr/bin/env bash
echo "dspgate \$*" >> "$TD/synth-log"
echo '{"pass":false,"failures":["dc: -40.00 dBFS > -60"]}'
exit 1
EOF
chmod +x "$TD/fake-faust2clap" "$TD/fake-cmaj" "$TD/fake-render" \
  "$TD/fake-render-empty" "$TD/fake-dspgate" "$TD/fake-dspgate-fail"
touch "$TD/fx.dsp" "$TD/fx.cmajorpatch"

run_s() {
  OMARCHY_STUDIO_ROOT="$TD/root" \
    FAKE_LOG="$TD/synth-log" \
    FAKE_HOME_CLAP="$TD/home-clap" \
    CLAP_VALIDATE="${CLAP_VALIDATE_OVERRIDE-}" \
    FAUST2CLAP="$TD/fake-faust2clap" \
    CMAJOR="$TD/fake-cmaj" \
    SYNTH_RENDER="$TD/fake-render" \
    DSPGATE="$TD/fake-dspgate" \
    CLAP_DIR="$TD/claps" \
    bash "$SCRIPT" synth "$@" 2>&1
}

# 1. compile dispatches on extension. The .dsp path runs faust2clap with
#    --no-install (nothing reaches the user CLAP dir before the gate) and
#    relocates <name>-clap/build/<name>.clap to <name>.clap, where render
#    and install expect the measured build.
: > "$TD/synth-log"
run_s compile "$TD/fx.dsp" >/dev/null
check "synth compile dsp argv" "faust2clap --no-install $TD/fx.dsp" "$(cat "$TD/synth-log")"
check "synth compile dsp produces" "$TD/fx.clap" "--file"
check "synth compile dsp content" "built by faust2clap" "$(cat "$TD/fx.clap")"
check "synth compile dsp no ungated install" "$TD/home-clap/fx.clap" "--nofile"

# 1b. faust2clap failing or producing nothing is an error, never a stale
#     .clap from an earlier build.
rm -f "$TD/fx.clap"
out=$(FAUST2CLAP_FAIL=1 run_s compile "$TD/fx.dsp" 2>&1); rc=$?
check "synth compile dsp fail rc" "0" "$([ "$rc" -ne 0 ] && echo 0 || echo 1)"
check "synth compile dsp fail msg" "faust2clap failed" "$out"
check "synth compile dsp fail no file" "$TD/fx.clap" "--nofile"
out=$(FAUST2CLAP_EMPTY=1 run_s compile "$TD/fx.dsp" 2>&1); rc=$?
check "synth compile dsp empty rc" "0" "$([ "$rc" -ne 0 ] && echo 0 || echo 1)"
check "synth compile dsp empty msg" "compiler did not produce" "$out"
run_s compile "$TD/fx.dsp" >/dev/null

: > "$TD/synth-log"
run_s compile "$TD/fx.cmajorpatch" >/dev/null
check "synth compile cmaj argv" "cmaj compile $TD/fx.cmajorpatch" "$(cat "$TD/synth-log")"

# 1c. no argument prints the usage, not an unbound-variable abort (set -u).
out=$(run_s compile 2>&1); rc=$?
check "synth compile no args rc" "0" "$([ "$rc" -ne 0 ] && echo 0 || echo 1)"
check "synth compile no args usage" "usage: omarchy-studio synth compile" "$out"

# 2. unknown extensions are refused before any tool runs.
: > "$TD/synth-log"
touch "$TD/fx.txt"
out=$(run_s compile "$TD/fx.txt"); rc=$?
check "synth compile rejects .txt rc" "0" "$([ "$rc" -ne 0 ] && echo 0 || echo 1)"
check "synth compile rejects .txt msg" "expected .dsp, .cmajorpatch or .c" "$out"
check "synth no tool on reject" "synth-log empty" "$([ ! -s "$TD/synth-log" ] && echo 'synth-log empty')"

# 3. render with no configured renderer fails closed.
out=$(SYNTH_RENDER= OMARCHY_STUDIO_ROOT="$TD/root" \
  bash "$SCRIPT" synth render "$TD/fx.dsp" "$TD/r0" 2>&1); rc=$?
check "synth render no toolchain rc" "0" "$([ "$rc" -ne 0 ] && echo 0 || echo 1)"
check "synth render no toolchain msg" "no DSP renderer configured" "$out"

# 4. a renderer that leaves nothing fails the file contract.
out=$(SYNTH_RENDER="$TD/fake-render-empty" OMARCHY_STUDIO_ROOT="$TD/root" \
  bash "$SCRIPT" synth render "$TD/fx.dsp" "$TD/r1" 2>&1); rc=$?
check "synth render empty rc" "0" "$([ "$rc" -ne 0 ] && echo 0 || echo 1)"
check "synth render empty msg" "left no impulse.wav" "$out"

# 5. a good render completes with the contract enforced and records the
#    measured build's sha256 for the gate/install binding.
out=$(run_s render "$TD/fx.dsp" "$TD/r2")
check "synth render ok" "omarchy-studio: render complete in $TD/r2" "$out"
check "synth render records build sha" "$(sha256sum "$TD/fx.clap" | awk '{print $1}')" "$(cat "$TD/r2/build.sha256")"

# 5b. render refuses without a compiled build (the gate must bind a PASS
#     to the file that was actually measured).
touch "$TD/nob.dsp"
out=$(run_s render "$TD/nob.dsp" "$TD/rnb" 2>&1); rc=$?
check "synth render no build rc" "0" "$([ "$rc" -ne 0 ] && echo 0 || echo 1)"
check "synth render no build msg" "no compiled build" "$out"
check "synth render no build no dir" "$TD/rnb/build.sha256" "--nofile"

# 5c. a render dir with no build.sha256 was never produced by synth render —
#     the gate refuses it.
mkdir -p "$TD/rnohash"
for f in impulse silence noise stress6db sweep; do : > "$TD/rnohash/$f.wav"; done
printf '8000\n' > "$TD/rnohash/timing.txt"
out=$(run_s gate "$TD/rnohash" 2>&1); rc=$?
check "synth gate no build.sha256 rc" "0" "$([ "$rc" -ne 0 ] && echo 0 || echo 1)"
check "synth gate no build.sha256 msg" "no build.sha256" "$out"
check "synth gate no build.sha256 no mark" "$TD/rnohash/gate.ok" "--nofile"

# 6. gate delegates to the ear dspgate binary and marks the dir on PASS,
#    binding the verdict to the measured build.
: > "$TD/synth-log"
out=$(run_s gate "$TD/r2")
check "synth gate argv" "dspgate $TD/r2" "$(cat "$TD/synth-log")"
check "synth gate passes json" '"pass":true' "$out"
check "synth gate marks dir" "$TD/r2/gate.ok" "--file"
check "synth gate binds build" "build_sha256=$(cat "$TD/r2/build.sha256")" "$(tail -1 "$TD/r2/gate.ok")"

# 6b. extra gate args pass through to dspgate (e.g. --peak-limit).
: > "$TD/synth-log"
run_s gate "$TD/r2" --peak-limit 6.0 >/dev/null
check "synth gate passthrough" "dspgate $TD/r2 --peak-limit 6.0" "$(cat "$TD/synth-log")"

# 7. install is gated: no render-dir arg or no gate.ok -> refused.
out=$(run_s install "$TD/fx.clap" 2>&1); rc=$?
check "synth install needs dir rc" "0" "$([ "$rc" -ne 0 ] && echo 0 || echo 1)"
check "synth install needs dir msg" "install requires" "$out"
mkdir -p "$TD/rungated"
out=$(run_s install "$TD/fx.clap" "$TD/rungated" 2>&1); rc=$?
check "synth install ungated rc" "0" "$([ "$rc" -ne 0 ] && echo 0 || echo 1)"
check "synth install ungated msg" "no gate.ok" "$out"
check "synth install ungated no file" "$TD/claps/fx.clap" "--nofile"

# 7b. a gated PASS does not float: install refuses a .clap that is not the
#     build the render dir measured (gate.ok binds build_sha256).
echo 'different bytes' > "$TD/other.clap"
out=$(run_s install "$TD/other.clap" "$TD/r2" 2>&1); rc=$?
check "synth install wrong build rc" "0" "$([ "$rc" -ne 0 ] && echo 0 || echo 1)"
check "synth install wrong build msg" "not the gated build" "$out"
check "synth install wrong build no file" "$TD/claps/other.clap" "--nofile"
out=$(run_s install "$TD/fx.clap" "$TD/r2" 2>&1); rc=$?
check "synth install gated build rc" "0" "$([ "$rc" -eq 0 ] && echo 0 || echo 1)"
check "synth install gated build lands" "$TD/claps/fx.clap" "--file"
rm -f "$TD/claps/fx.clap"

# 8. a re-render clears stale outputs + old gate.ok first, so a no-op
#    renderer cannot pass on leftovers.
mkdir -p "$TD/r5"
for f in impulse silence noise stress6db sweep; do : > "$TD/r5/$f.wav"; done
printf '8000\n' > "$TD/r5/timing.txt"; echo '{"pass":true}' > "$TD/r5/gate.ok"
echo stalehash > "$TD/r5/build.sha256"
out=$(SYNTH_RENDER="$TD/fake-render-empty" OMARCHY_STUDIO_ROOT="$TD/root" \
  bash "$SCRIPT" synth render "$TD/fx.dsp" "$TD/r5" 2>&1); rc=$?
check "synth render stale rc" "0" "$([ "$rc" -ne 0 ] && echo 0 || echo 1)"
check "synth render stale msg" "left no impulse.wav" "$out"
check "synth render stale gate.ok gone" "$TD/r5/gate.ok" "--nofile"
check "synth render stale build.sha256 gone" "$TD/r5/build.sha256" "--nofile"

# 9. run chains compile -> render -> gate -> install; install lands the
#    .clap only after a PASS.
rm -rf "$TD/claps"
out=$(run_s run "$TD/fx.dsp" "$TD/r3")
check "synth run installs" "$TD/claps/fx.clap" "--file"
check "synth run installs msg" "omarchy-studio: installed $TD/claps/fx.clap" "$out"

# 10. a gate FAIL aborts before install.
rm -rf "$TD/claps" "$TD/r4" "$TD/fx.clap"
out=$(DSPGATE="$TD/fake-dspgate-fail" OMARCHY_STUDIO_ROOT="$TD/root" \
  FAUST2CLAP="$TD/fake-faust2clap" SYNTH_RENDER="$TD/fake-render" \
  CLAP_DIR="$TD/claps" bash "$SCRIPT" synth run "$TD/fx.dsp" "$TD/r4" 2>&1); rc=$?
check "synth run gate-fail rc" "0" "$([ "$rc" -ne 0 ] && echo 0 || echo 1)"
check "synth run gate-fail msg" "safety gate FAILED" "$out"
check "synth run gate-fail no install" "$TD/claps/fx.clap" "--nofile"
# 10a. `synth render` records the toolchain that built the .clap so the
#      gate knows which structural rules the build can satisfy.
: > "$TD/synth-log"
run_s render "$TD/fx.dsp" "$TD/rtc" >/dev/null
check_eq "synth render records faust toolchain" "faust" "$(cat "$TD/rtc/build.toolchain")"
touch "$TD/fx2.c" "$TD/fx2.clap"
run_s render "$TD/fx2.c" "$TD/rtc2" >/dev/null
check_eq "synth render records c toolchain" "c" "$(cat "$TD/rtc2/build.toolchain")"

# 10b. structural half of the gate: a validator failure fails closed —
#      except plugin-requires-bypass on a faust2clap build, whose CLAP
#      architecture exposes no host bypass parameter at all. That one rule
#      is waived for .dsp builds and recorded in gate.ok; it is never
#      waived for a .c build, and a second failing rule still fails.
cat > "$TD/fake-validate-nobypass" << EOF
#!/usr/bin/env bash
echo '{"plugin":"fx","rules":{"plugin-requires-bypass":"fail","bypass-param-shape":"pass","fender-studio-pro-generic-editor-single-knob":"pass"},"failures":["plugin-requires-bypass: no host bypass parameter is exposed"],"pass":false}'
exit 1
EOF
cat > "$TD/fake-validate-two" << EOF
#!/usr/bin/env bash
echo '{"plugin":"fx","rules":{"plugin-requires-bypass":"fail","bypass-param-shape":"pass","fender-studio-pro-generic-editor-single-knob":"fail"},"failures":["plugin-requires-bypass: no host bypass parameter is exposed","fender-studio-pro-generic-editor-single-knob: exactly one visible non-bypass parameter"],"pass":false}'
exit 1
EOF
cat > "$TD/fake-validate-ok" << EOF
#!/usr/bin/env bash
echo '{"plugin":"fx","rules":{"plugin-requires-bypass":"pass","bypass-param-shape":"pass","fender-studio-pro-generic-editor-single-knob":"pass"},"failures":[],"pass":true}'
EOF
chmod +x "$TD/fake-validate-nobypass" "$TD/fake-validate-two" "$TD/fake-validate-ok"
out=$(CLAP_VALIDATE_OVERRIDE="$TD/fake-validate-nobypass" run_s gate "$TD/rtc"); rc=$?
check "synth gate faust bypass waiver rc" "0" "$([ "$rc" -eq 0 ] && echo 0 || echo 1)"
check "synth gate faust bypass waiver msg" "plugin-requires-bypass waived for a faust2clap build" "$out"
check "synth gate faust bypass waiver recorded" "clap_validate_waived=plugin-requires-bypass" "$(cat "$TD/rtc/gate.ok")"
out=$(CLAP_VALIDATE_OVERRIDE="$TD/fake-validate-two" run_s gate "$TD/rtc" 2>&1); rc=$?
check "synth gate faust second rule fails rc" "0" "$([ "$rc" -ne 0 ] && echo 0 || echo 1)"
check "synth gate faust second rule fails msg" "structural validation FAILED" "$out"
check "synth gate faust second rule no mark" "$TD/rtc/gate.ok" "--nofile"
out=$(CLAP_VALIDATE_OVERRIDE="$TD/fake-validate-nobypass" run_s gate "$TD/rtc2" 2>&1); rc=$?
check "synth gate c build bypass fails rc" "0" "$([ "$rc" -ne 0 ] && echo 0 || echo 1)"
check "synth gate c build bypass fails msg" "structural validation FAILED" "$out"
check "synth gate c build bypass no mark" "$TD/rtc2/gate.ok" "--nofile"
out=$(CLAP_VALIDATE_OVERRIDE="$TD/fake-validate-ok" run_s gate "$TD/rtc"); rc=$?
check "synth gate structural pass rc" "0" "$([ "$rc" -eq 0 ] && echo 0 || echo 1)"
check "synth gate structural pass recorded" 'clap_validate={"plugin":"fx","rules":{"plugin-requires-bypass":"pass"' "$(cat "$TD/rtc/gate.ok")"

# 11. synth prompt: a text prompt compiles deterministically to Faust.
run_pr() { OMARCHY_STUDIO_ROOT="$TD/root" bash "$SCRIPT" synth prompt "$@" 2>&1; }
P='warm lowpass at 2.5 khz with resonance 0.8, drive 25%, mix 30%'
run_pr "$P" "$TD/gen.dsp" >/dev/null; rc=$?
check "synth prompt rc" "0" "$rc"
run_pr "$P" "$TD/gen2.dsp" >/dev/null
check "synth prompt deterministic" "$(cat "$TD/gen.dsp")" "$(cat "$TD/gen2.dsp")"
dsp=$(cat "$TD/gen.dsp")
check "synth prompt imports stdfaust" 'import("stdfaust.lib");' "$dsp"
check "synth prompt name" 'declare name "gen";' "$dsp"
check "synth prompt description" "declare description \"$P\";" "$dsp"
check "synth prompt cutoff" 'lowpass_cutoff = hslider("lowpass_cutoff", 2500, 20, 20000, 1);' "$dsp"
check "synth prompt q" 'lowpass_q = hslider("lowpass_q", 0.8, 0.5, 10, 0.01);' "$dsp"
check "synth prompt drive" 'drive = hslider("drive", 25, 0, 100, 1);' "$dsp"
check "synth prompt mix" 'mix = hslider("mix", 0.3, 0, 1, 0.01);' "$dsp"
check "synth prompt chain" 'chain = _ : ef.cubicnl(drive / 200, 0) : fi.resonlp(lowpass_cutoff, lowpass_q, 1);' "$dsp"
check "synth prompt guard" 'guard(x) = select2(abs(x) < 1e-15, x, 0);' "$dsp"
check "synth prompt drywet" 'drywet = _ <: *(1 - mix), (chain : guard : *(mix)) : +;' "$dsp"
check "synth prompt stereo" 'process = drywet, drywet;' "$dsp"

# 11b. every other block, in prompt order, with dB boost/cut and defaults.
run_pr "HP 80hz then peak cut 3dB at 1kHz, full wet, lowpass" "$TD/blocks.dsp" >/dev/null; rc=$?
check "synth prompt blocks rc" "0" "$rc"
dsp=$(cat "$TD/blocks.dsp")
check "synth prompt highpass" 'highpass_cutoff = hslider("highpass_cutoff", 80, 20, 20000, 1);' "$dsp"
check "synth prompt highpass default q" 'highpass_q = hslider("highpass_q", 0.7, 0.5, 10, 0.01);' "$dsp"
check "synth prompt peak" 'peak_gain = hslider("peak_gain", -3, -12, 12, 0.1);' "$dsp"
check "synth prompt peak chain" 'fi.peak_eq_cq(ba.db2linear(peak_gain), peak_freq, peak_q)' "$dsp"
check "synth prompt order" "resonhp peak_eq_cq resonlp " "$(sed -n 's/^chain = _ : //p' "$TD/blocks.dsp" | grep -o 'fi\.[a-z_]*' | sed 's/fi\.//' | tr '\n' ' ')"
check "synth prompt full wet" 'mix = hslider("mix", 1, 0, 1, 0.01);' "$dsp"
check "synth prompt lowpass default" 'lowpass_cutoff = hslider("lowpass_cutoff", 1000, 20, 20000, 1);' "$dsp"
run_pr "highpass, saturation 40%" "$TD/sat.dsp" >/dev/null
check "synth prompt saturation is drive" 'drive = hslider("drive", 40, 0, 100, 1);' "$(cat "$TD/sat.dsp")"
check "synth prompt at least two knobs" "0" "$([ "$(grep -c hslider "$TD/blocks.dsp")" -ge 2 ] && echo 0 || echo 1)"

# 11c. The committed reverb prompt generates the wet chain and its mix knob.
prompt=$(cat "$(dirname "$0")/fixtures/prompts/reverb-effect.txt")
out=$(run_pr "$prompt" "$TD/rv.dsp"); rc=$?
check "synth prompt reverb rc" "0" "$rc"
dsp=$(cat "$TD/rv.dsp")
check "synth prompt reverb mix" 'mix = hslider("mix", 0.35, 0, 1, 0.01);' "$dsp"
check "synth prompt reverb chain" 'chain = _ : *(0.1) : re.mono_freeverb(0.84, 0.5, 0.25, 0);' "$dsp"
run_pr "highpass at 80hz then reverberation" "$TD/hprv.dsp" >/dev/null
check "synth prompt reverberation after highpass" 'fi.resonhp(highpass_cutoff, highpass_q, 1) : *(0.1) : re.mono_freeverb' "$(cat "$TD/hprv.dsp")"

# 11c-bis. A voice block turns the prompt into a note-driven instrument: the
# committed analog-voice fixture, and the rules that keep the generated .dsp
# inside the polyphonic convention faust2clap drives from CLAP note events
# (declare nvoices + freq/gain/gate controls, no dry/wet mixer).
prompt=$(cat "$(dirname "$0")/fixtures/prompts/analog-voice.txt")
out=$(run_pr "$prompt" "$TD/voice.dsp"); rc=$?
check "synth prompt voice rc" "0" "$rc"
dsp=$(cat "$TD/voice.dsp")
check "synth prompt voice polyphonic" 'declare nvoices "8";' "$dsp"
check "synth prompt voice freq control" 'voice_freq = nentry("freq", 440, 20, 20000, 1);' "$dsp"
check "synth prompt voice gain control" 'voice_gain = nentry("gain", 1, 0, 1, 0.01);' "$dsp"
check "synth prompt voice gate control" 'voice_gate = nentry("gate", 0, 0, 1, 1);' "$dsp"
check "synth prompt voice attack from prompt" 'voice_attack = hslider("attack", 0.005, 0.001, 0.5, 0.001);' "$dsp"
check "synth prompt voice release from prompt" 'voice_release = hslider("release", 0.4, 0.02, 4, 0.01);' "$dsp"
check "synth prompt voice sawtooth" 'voice_osc = os.sawtooth(voice_freq);' "$dsp"
check "synth prompt voice envelope on the gate" 'voice = voice_osc : *(en.asr(voice_attack, 1, voice_release, voice_gate)) : *(voice_gain) : chain : guard;' "$dsp"
check "synth prompt voice stereo out" 'process = voice, voice;' "$dsp"
check "synth prompt voice has no drywet mixer" "0" "$([ "$(grep -c 'drywet' "$TD/voice.dsp")" -eq 0 ] && echo 0 || echo 1)"
run_pr "$prompt" "$TD/voice2.dsp" >/dev/null
check "synth prompt voice deterministic" "$dsp" "$(cat "$TD/voice2.dsp")"
run_pr "square voice then lowpass 2khz" "$TD/voicefx.dsp" >/dev/null; rc=$?
check "synth prompt square voice rc" "0" "$rc"
dsp=$(cat "$TD/voicefx.dsp")
check "synth prompt square voice osc" 'voice_osc = os.square(voice_freq);' "$dsp"
check "synth prompt voice chains effects" 'chain = _ : fi.resonlp(lowpass_cutoff, lowpass_q, 1);' "$dsp"
check "synth prompt triangle voice" 'voice_osc = os.triangle(voice_freq);' "$(run_pr "triangle synth" "$TD/tri.dsp" >/dev/null; cat "$TD/tri.dsp")"
check "synth prompt bare voice is saw" 'voice_osc = os.sawtooth(voice_freq);' "$(run_pr "voice" "$TD/plain.dsp" >/dev/null; cat "$TD/plain.dsp")"
check "synth prompt release in seconds" 'voice_release = hslider("release", 0.2, 0.02, 4, 0.01);' "$(run_pr "saw voice, release 0.2s" "$TD/rel.dsp" >/dev/null; cat "$TD/rel.dsp")"
check "synth prompt release clamps" 'voice_release = hslider("release", 4, 0.02, 4, 0.01);' "$(run_pr "saw voice, release 99s" "$TD/relmax.dsp" >/dev/null; cat "$TD/relmax.dsp")"
out=$(run_pr "release 200ms" "$TD/release-only.dsp"); rc=$?
check "synth prompt envelope without block rc" "0" "$([ "$rc" -ne 0 ] && echo 0 || echo 1)"
check "synth prompt envelope without block msg" "no effect block in the prompt" "$out"
check "synth prompt envelope without block no file" "$TD/release-only.dsp" "--nofile"

# Prompts the grammar cannot build fail closed and write nothing.
out=$(run_pr "a chorus that sounds like an ensemble" "$TD/chorus.dsp"); rc=$?
check "synth prompt unknown block rc" "0" "$([ "$rc" -ne 0 ] && echo 0 || echo 1)"
check "synth prompt unknown block msg" "no effect block" "$out"
check "synth prompt unknown block lists blocks" "lowpass, highpass, peak, drive, reverb" "$out"
check "synth prompt unknown block no file" "$TD/chorus.dsp" "--nofile"
out=$(run_pr "" "$TD/e.dsp"); rc=$?
check "synth prompt empty rc" "0" "$([ "$rc" -ne 0 ] && echo 0 || echo 1)"
out=$(run_pr "lowpass highpass 80hz" "$TD/two.dsp"); rc=$?
check "synth prompt two blocks one segment rc" "0" "$([ "$rc" -ne 0 ] && echo 0 || echo 1)"
check "synth prompt two blocks one segment msg" "one effect block per segment ('lowpass highpass 80hz' names lowpass and highpass) — write 'lowpass then highpass'" "$out"
check "synth prompt two blocks one segment no file" "$TD/two.dsp" "--nofile"
# a repeated kind is one block, retuned by the later mention
run_pr "warm lowpass 2.5khz, drive 40%" "$TD/merge.dsp" >/dev/null; rc=$?
check "synth prompt repeated kind rc" "0" "$rc"
check "synth prompt repeated kind one drive" "1" "$(grep -c 'hslider("drive"' "$TD/merge.dsp")"
check "synth prompt repeated kind retuned" 'hslider("drive", 40, 0, 100, 1)' "$(cat "$TD/merge.dsp")"
check "synth prompt warm precedes" "cubicnl resonlp " "$(sed -n 's/^chain = _ : //p' "$TD/merge.dsp" | grep -o 'fi\.[a-z_]*\|ef\.[a-z_]*' | sed 's/^[a-z]*\.//' | tr '\n' ' ')"
out=$(run_pr "resonance 0.9" "$TD/rq.dsp"); rc=$?
check "synth prompt param without block rc" "0" "$([ "$rc" -ne 0 ] && echo 0 || echo 1)"
check "synth prompt param without block msg" "no effect block in 'resonance 0.9'" "$out"
out=$(run_pr "lowpass" "$TD/out.txt"); rc=$?
check "synth prompt non-dsp out rc" "0" "$([ "$rc" -ne 0 ] && echo 0 || echo 1)"
check "synth prompt non-dsp out msg" "must be a .dsp file" "$out"
out=$(run_pr "lowpass"); rc=$?
check "synth prompt usage rc" "0" "$([ "$rc" -ne 0 ] && echo 0 || echo 1)"
check "synth prompt usage msg" 'usage: omarchy-studio synth prompt' "$out"

# 11d. the usage line mentions it.
out=$(run_s 2>&1)
check "synth usage lists prompt" 'prompt "<text>" <out.dsp>' "$out"

# ---- plugins (issue #8) -------------------------------------------------
# The fake pacman answers -Q/-Qkk/-Ql/-Qi from fixture dirs under
# $TD/pacdb: a package dir existing = installed, a FAILQKK marker =
# tampered files, files.list = the -Ql output, pkg.info = the -Qi
# output. The manifest under test lives in the stub root so the real
# /usr/share path is never read.

mkdir -p "$TD/pacdb" "$TD/root/usr/share/omarchy-studio"
cat > "$TD/root/usr/share/omarchy-studio/plugin-bundle.txt" <<'EOF'
# name|pkg|formats|license|arches|tier
Fixture EQ|fx-eq|clap,lv2|MIT|x86_64,aarch64|bundle
Fixture Comp|fx-comp|lv2|GPL-3.0-or-later|x86_64,aarch64|bundle
Foreign Arch|fx-armonly|lv2|MIT|riscv64|bundle
Pending Opt|fx-opt|lv2|MIT|x86_64,aarch64|opt
Pricey Pick|pick-x|clap,vst3|proprietary|x86_64,aarch64|pick
EOF

cat > "$TD/fake-pacman" << EOF
#!/usr/bin/env bash
pkg=\${!#}
case "\$1" in
  -Q) [ -d "$TD/pacdb/\$pkg" ];;
  -Qkk) [ -d "$TD/pacdb/\$pkg" ] && [ ! -f "$TD/pacdb/\$pkg/FAILQKK" ];;
  -Ql) cat "$TD/pacdb/\$pkg/files.list" 2>/dev/null;;
  # Models a localized pacman: without LC_ALL=C the field name is German,
  # so a verify that forgets the locale pin fails every package here.
  -Qi) if [ "\${LC_ALL:-}" = C ]; then
         cat "$TD/pacdb/\$pkg/pkg.info" 2>/dev/null
       else
         sed 's/Licenses/Lizenzen/' "$TD/pacdb/\$pkg/pkg.info" 2>/dev/null
       fi;;
  *) exit 1;;
esac
EOF
chmod +x "$TD/fake-pacman"

# fixtures: fx-eq clean, fx-comp will be mutated per-test
mkdir -p "$TD/pacdb/fx-eq"
printf '%s\n' "fx-eq /usr/lib/clap/fx-eq.clap" "fx-eq /usr/lib/lv2/fx-eq.lv2/" \
  > "$TD/pacdb/fx-eq/files.list"
printf 'Licenses       : MIT\n' > "$TD/pacdb/fx-eq/pkg.info"
mkdir -p "$TD/pacdb/fx-comp"
printf '%s\n' "fx-comp /usr/lib/lv2/fx-comp.lv2/" > "$TD/pacdb/fx-comp/files.list"
printf 'Licenses       : GPL3\n' > "$TD/pacdb/fx-comp/pkg.info"

run_p() {
  OMARCHY_STUDIO_ROOT="$TD/root" PACMAN="$TD/fake-pacman" \
    bash "$SCRIPT" plugins "$@" 2>&1
}

# 1. list prints manifest rows with their tier.
out=$(run_p list)
check "plugins list has bundle row" "Fixture EQ" "$out"
check "plugins list has pick row" "Pricey Pick" "$out"
check "plugins list shows formats" "clap,lv2" "$out"

# 2. verify all-green: two bundle rows pass, riscv64 row skips, missing
#    opt skips, pick is informational.
out=$(run_p verify); rc=$?
check "plugins verify clean rc" "0" "$rc"
check "plugins verify ok line" "OK   Fixture EQ" "$out"
check "plugins verify reports license" "license:MIT" "$out"
check "plugins verify skip arch" "SKIP Foreign Arch" "$out"
check "plugins verify opt absent" "OPT  Pending Opt" "$out"
check "plugins verify pick info" "PICK Pricey Pick" "$out"

# 3. a removed bundle package fails closed.
rm -rf "$TD/pacdb/fx-comp"
out=$(run_p verify); rc=$?
check "plugins verify missing rc" "0" "$([ "$rc" -ne 0 ] && echo 0 || echo 1)"
check "plugins verify missing msg" "FAIL Fixture Comp" "$out"
check "plugins verify missing why" "not installed" "$out"
mkdir -p "$TD/pacdb/fx-comp"
printf '%s\n' "fx-comp /usr/lib/lv2/fx-comp.lv2/" > "$TD/pacdb/fx-comp/files.list"
printf 'Licenses       : GPL3\n' > "$TD/pacdb/fx-comp/pkg.info"

# 4. tampered installed files (pacman -Qkk nonzero) fail.
: > "$TD/pacdb/fx-comp/FAILQKK"
out=$(run_p verify); rc=$?
check "plugins verify qkk rc" "0" "$([ "$rc" -ne 0 ] && echo 0 || echo 1)"
check "plugins verify qkk msg" "differ from package checksums" "$out"
rm -f "$TD/pacdb/fx-comp/FAILQKK"

# 5. a package declaring no license fails — Arch installs no
#    /usr/share/licenses dir for most of these, so the check reads
#    `pacman -Qi` Licenses, not the filesystem; an empty license list
#    prints 'None', which is no license.
rm -f "$TD/pacdb/fx-comp/pkg.info"
out=$(run_p verify); rc=$?
check "plugins verify license rc" "0" "$([ "$rc" -ne 0 ] && echo 0 || echo 1)"
check "plugins verify license msg" "declares no license" "$out"
printf 'Licenses       : None\n' > "$TD/pacdb/fx-comp/pkg.info"
out=$(run_p verify); rc=$?
check "plugins verify license-none rc" "0" "$([ "$rc" -ne 0 ] && echo 0 || echo 1)"
check "plugins verify license-none msg" "declares no license" "$out"
printf 'Licenses       : GPL3\n' > "$TD/pacdb/fx-comp/pkg.info"

# 6. a package that ships no plugin artifact fails.
printf '%s\n' "fx-comp /usr/share/doc/fx-comp/README" > "$TD/pacdb/fx-comp/files.list"
out=$(run_p verify); rc=$?
check "plugins verify no artifacts rc" "0" "$([ "$rc" -ne 0 ] && echo 0 || echo 1)"
check "plugins verify no artifacts msg" "no clap/lv2/vst3 artifacts" "$out"
printf '%s\n' "fx-comp /usr/lib/lv2/fx-comp.lv2/" > "$TD/pacdb/fx-comp/files.list"

# 7. an installed opt is verified too — make it broken.
mkdir -p "$TD/pacdb/fx-opt"
printf '%s\n' "fx-opt /usr/lib/lv2/fx-opt.lv2/" > "$TD/pacdb/fx-opt/files.list"
printf 'Licenses       : MIT\n' > "$TD/pacdb/fx-opt/pkg.info"
: > "$TD/pacdb/fx-opt/FAILQKK"
out=$(run_p verify); rc=$?
check "plugins verify broken opt rc" "0" "$([ "$rc" -ne 0 ] && echo 0 || echo 1)"
check "plugins verify broken opt msg" "FAIL Pending Opt" "$out"
rm -f "$TD/pacdb/fx-opt/FAILQKK"

# 8. discover scans system + user plugin dirs in the stub root.
mkdir -p "$TD/root/usr/lib/clap" "$TD/root/usr/lib/lv2" \
  "$TD/root/usr/lib/vst3" "$TD/root$HOME/.clap"
touch "$TD/root/usr/lib/clap/a.clap" "$TD/root/usr/lib/clap/b.clap" \
  "$TD/root$HOME/.clap/c.clap"
mkdir -p "$TD/root/usr/lib/lv2/fx.lv2" "$TD/root/usr/lib/vst3/eq.vst3"
out=$(run_p discover); rc=$?
check "plugins discover rc" "0" "$rc"
check "plugins discover clap count" "clap: 3 plugin(s)" "$out"
check "plugins discover lv2 count" "lv2: 1 plugin(s)" "$out"
check "plugins discover vst3 count" "vst3: 1 plugin(s)" "$out"
check "plugins discover lists path" "$TD/root/usr/lib/clap/a.clap" "$out"

# 9. discover fails closed on an empty host.
rm -rf "$TD/root/usr/lib/clap" "$TD/root/usr/lib/lv2" \
  "$TD/root/usr/lib/vst3" "$TD/root$HOME/.clap"
out=$(run_p discover); rc=$?
check "plugins discover empty rc" "0" "$([ "$rc" -ne 0 ] && echo 0 || echo 1)"
check "plugins discover empty msg" "no clap/lv2/vst3 artifacts" "$out"

# ---- sketch (issue #21) --------------------------------------------------
# WALZER_RENDER fakes a score->wav wrapper; a fake walzer checkout plus a
# fake `npm` on PATH exercise the WALZER_DIR path, whose renderer leaves
# artifacts/<stem>-wasm.wav the way walzer's `npm run render -- --wasm`
# does.

cat > "$TD/fake-sketch-render" << EOF
#!/usr/bin/env bash
echo "sketch-render \$*" >> "$TD/sketch-log"
printf 'PCM-data\n' > "\$2"
EOF
cat > "$TD/fake-sketch-render-vary" << EOF
#!/usr/bin/env bash
echo "sketch-render-vary \$*" >> "$TD/sketch-log"
printf 'PCM-%s\n' "\$(date +%s%N)" > "\$2"
EOF
cat > "$TD/fake-sketch-render-empty" << EOF
#!/usr/bin/env bash
echo "sketch-render-empty \$*" >> "$TD/sketch-log"
EOF
mkdir -p "$TD/fakebin"
cat > "$TD/fakebin/npm" << EOF
#!/usr/bin/env bash
mkdir -p artifacts
wasm=0
for a in "\$@"; do [ "\$a" = --wasm ] && wasm=1; done
for a in "\$@"; do
  case "\$a" in --wasm|--fetch-samples|run|render|--);;
  *.js)
    stem=\$(basename "\$a"); stem=\${stem%.music.js}; stem=\${stem%.js}
    if [ "\$wasm" = 1 ]; then
      printf 'WASM-PCM\n' > "artifacts/\$stem-wasm.wav"
    else
      printf 'NATIVE-PCM\n' > "artifacts/\$stem.wav"
    fi;;
  esac
done
echo "fake-npm \$*" >> "$TD/sketch-log"
EOF
chmod +x "$TD/fake-sketch-render" "$TD/fake-sketch-render-vary" \
  "$TD/fake-sketch-render-empty" "$TD/fakebin/npm"
mkdir -p "$TD/walzer-native/target/release"
printf '#!/bin/sh\nexit 0\n' > "$TD/walzer-native/target/release/music-render"
chmod +x "$TD/walzer-native/target/release/music-render"

printf 'song({ seed: 7 })\n' > "$TD/idea.music.js"

run_k() {
  OMARCHY_STUDIO_ROOT="$TD/root" \
    WALZER_DIR='' \
    WALZER_RENDER="$TD/fake-sketch-render" \
    SKETCH_DIR="$TD/sketches" \
    bash "$SCRIPT" sketch "$@" 2>&1
}

# 1. no configured render path fails closed — walzer is opt-in.
out=$(OMARCHY_STUDIO_ROOT="$TD/root" WALZER_DIR='' WALZER_RENDER='' \
  bash "$SCRIPT" sketch render "$TD/idea.music.js" 2>&1); rc=$?
check "sketch render opt-in rc" "0" "$([ "$rc" -ne 0 ] && echo 0 || echo 1)"
check "sketch render opt-in msg" "sketch is opt-in" "$out"

# 2. render via WALZER_RENDER writes the wav and its hash sidecar.
: > "$TD/sketch-log"
out=$(run_k render "$TD/idea.music.js")
check "sketch render ok" "sha256" "$out"
check "sketch render wav" "$TD/sketches/idea.wav" "--file"
check "sketch render sidecar" "$TD/sketches/idea.wav.sha256" "--file"
check "sketch render sidecar song" "song=$TD/idea.music.js" "$(cat "$TD/sketches/idea.wav.sha256")"
check "sketch render argv" "sketch-render $TD/idea.music.js" "$(cat "$TD/sketch-log")"

# 3. a missing song is refused before any render runs.
: > "$TD/sketch-log"
out=$(run_k render "$TD/nope.music.js" 2>&1); rc=$?
check "sketch render missing rc" "0" "$([ "$rc" -ne 0 ] && echo 0 || echo 1)"
check "sketch render missing msg" "no such song" "$out"
check "sketch missing no render" "sketch-log empty" "$([ ! -s "$TD/sketch-log" ] && echo 'sketch-log empty')"

# 4. a renderer that leaves nothing fails closed.
out=$(WALZER_RENDER="$TD/fake-sketch-render-empty" OMARCHY_STUDIO_ROOT="$TD/root" \
  bash "$SCRIPT" sketch render "$TD/idea.music.js" "$TD/sk-nothing.wav" 2>&1); rc=$?
check "sketch render empty rc" "0" "$([ "$rc" -ne 0 ] && echo 0 || echo 1)"
check "sketch render empty msg" "left no $TD/sk-nothing.wav" "$out"

# 5. verify PASSes on a deterministic renderer.
out=$(run_k verify "$TD/idea.music.js"); rc=$?
check "sketch verify pass rc" "0" "$rc"
check "sketch verify pass msg" "bit-identical" "$out"

# 6. verify FAILs on a renderer whose output varies.
out=$(WALZER_RENDER="$TD/fake-sketch-render-vary" OMARCHY_STUDIO_ROOT="$TD/root" \
  bash "$SCRIPT" sketch verify "$TD/idea.music.js" 2>&1); rc=$?
check "sketch verify fail rc" "0" "$([ "$rc" -ne 0 ] && echo 0 || echo 1)"
check "sketch verify fail msg" "renders differ" "$out"

# 7. WALZER_DIR path: the fake checkout + fake npm land the wav and pin
#    the checkout's sha in the sidecar.
mkdir -p "$TD/walzer/.git"
: > "$TD/sketch-log"
out=$(OMARCHY_STUDIO_ROOT="$TD/root" WALZER_DIR="$TD/walzer" WALZER_RENDER='' \
  SKETCH_DIR="$TD/sketches2" PATH="$TD/fakebin:$PATH" \
  bash "$SCRIPT" sketch render "$TD/idea.music.js" 2>&1); rc=$?
check "sketch render walzer rc" "0" "$rc"
check "sketch render walzer wav" "$TD/sketches2/idea.wav" "--file"
check "sketch render walzer wasm flag" "--wasm" "$(cat "$TD/sketch-log")"
check "sketch render walzer pins sha" "walzer=" "$(cat "$TD/sketches2/idea.wav.sha256")"

# 7b. a relative song path names the caller's file, not one in the walzer
#     checkout: npm runs inside WALZER_DIR, so the CLI must hand it an
#     absolute path (a same-named song in the checkout rendered silently).
: > "$TD/sketch-log"
abs_script=$(realpath "$SCRIPT")  # SCRIPT is relative to the caller's cwd; these runs cd away
out=$(cd "$TD" && OMARCHY_STUDIO_ROOT="$TD/root" WALZER_DIR="$TD/walzer" WALZER_RENDER='' \
  SKETCH_DIR="$TD/sketches3" PATH="$TD/fakebin:$PATH" \
  bash "$abs_script" sketch render idea.music.js 2>&1); rc=$?
check "sketch render relative rc" "0" "$rc"
check "sketch render relative npm gets abs path" "fake-npm run render -- $TD/idea.music.js --wasm" "$(cat "$TD/sketch-log")"
check "sketch render relative sidecar abs song" "song=$TD/idea.music.js" "$(cat "$TD/sketches3/idea.wav.sha256" 2>/dev/null)"
: > "$TD/sketch-log"
out=$(cd "$TD" && OMARCHY_STUDIO_ROOT="$TD/root" WALZER_DIR="$TD/walzer" WALZER_RENDER='' \
  PATH="$TD/fakebin:$PATH" bash "$abs_script" sketch verify idea.music.js 2>&1); rc=$?
check "sketch verify relative rc" "0" "$rc"
check "sketch verify relative npm gets abs path" "fake-npm run render -- $TD/idea.music.js --wasm" "$(head -1 "$TD/sketch-log")"

# 8. WALZER_DIR pointing at a non-directory is refused.
out=$(OMARCHY_STUDIO_ROOT="$TD/root" WALZER_DIR="$TD/no-such-dir" WALZER_RENDER='' \
  bash "$SCRIPT" sketch render "$TD/idea.music.js" 2>&1); rc=$?
check "sketch walzer bad dir rc" "0" "$([ "$rc" -ne 0 ] && echo 0 || echo 1)"
check "sketch walzer bad dir msg" "is not a directory" "$out"

# 9. bad sketch subcommands are refused with usage.
out=$(run_k bogus 2>&1); rc=$?
check "sketch bogus rc" "0" "$([ "$rc" -ne 0 ] && echo 0 || echo 1)"
check "sketch bogus msg" "usage: omarchy-studio sketch" "$out"

# 10. WALZER_DIR + native music-render uses npm without --wasm.
: > "$TD/sketch-log"
out=$(OMARCHY_STUDIO_ROOT="$TD/root" WALZER_DIR="$TD/walzer-native" WALZER_RENDER='' \
  SKETCH_DIR="$TD/sketches-native" PATH="$TD/fakebin:$PATH" \
  bash "$SCRIPT" sketch render "$TD/idea.music.js" 2>&1); rc=$?
check "sketch render native rc" "0" "$rc"
check "sketch render native log" "fake-npm run render -- $TD/idea.music.js" "$(cat "$TD/sketch-log")"
check "sketch render native sidecar" "renderer=native" "$(cat "$TD/sketches-native/idea.wav.sha256")"
grep -qv -- '--wasm' "$TD/sketch-log" && native_no_wasm=pass || native_no_wasm=fail
check "sketch render native no wasm flag" "pass" "$native_no_wasm"

# 11. --fetch-samples is passed through to npm.
: > "$TD/sketch-log"
out=$(OMARCHY_STUDIO_ROOT="$TD/root" WALZER_DIR="$TD/walzer" WALZER_RENDER='' \
  SKETCH_DIR="$TD/sketches-fetch" PATH="$TD/fakebin:$PATH" \
  bash "$SCRIPT" sketch render --fetch-samples "$TD/idea.music.js" 2>&1); rc=$?
check "sketch fetch rc" "0" "$rc"
check "sketch fetch argv" "--fetch-samples" "$(cat "$TD/sketch-log")"

# 12. sketch setup help mentions the walzer pin.
out=$(OMARCHY_STUDIO_ROOT="$TD/root" bash "$SCRIPT" sketch setup --help 2>&1); rc=$?
check "sketch setup help rc" "0" "$rc"
check "sketch setup help pin" "45fb9de2" "$out"

# ---- live tier: per-session P-core isolation -----------------------------
# A fake cgroup tree models user.slice -> user-1000.slice -> user@1000.service
# -> audio.slice/audio-rt.slice plus siblings; stub knob files stand in for
# cpuset.cpus / cgroup.subtree_control, and a fake /proc/interrupts feeds the
# IRQ affinity pass. The tree exists before `on` so the durable pin is real;
# app.slice carries a pre-existing "0-1" mask the studio did not write, to
# prove `live off` restores masks instead of clearing them.
ROOT5=$TD/live
make_root "$ROOT5" intel-hybrid

CGT=$ROOT5/sys/fs/cgroup
mkdir -p "$CGT/user.slice/user-1000.slice/user@1000.service/audio.slice/audio-rt.slice" \
         "$CGT/user.slice/user-1000.slice/user@1000.service/session.slice" \
         "$CGT/user.slice/user-1000.slice/user@1000.service/app.slice"
for d in "$CGT/user.slice" "$CGT/user.slice/user-1000.slice" \
         "$CGT/user.slice/user-1000.slice/user@1000.service" \
         "$CGT/user.slice/user-1000.slice/user@1000.service/audio.slice"; do
  printf 'cpu memory pids\n' > "$d/cgroup.subtree_control"
done
touch "$CGT/user.slice/user-1000.slice/user@1000.service/audio.slice/audio-rt.slice/cpuset.cpus" \
      "$CGT/user.slice/user-1000.slice/user@1000.service/session.slice/cpuset.cpus"
printf '0-1\n' > "$CGT/user.slice/user-1000.slice/user@1000.service/app.slice/cpuset.cpus"
printf ' 143: 99 0 0 0 0 0 0 0 AIC Level xhci-hcd:usb7\n' > "$ROOT5/proc/interrupts"
mkdir -p "$ROOT5/proc/irq/143" && printf '0-7\n' > "$ROOT5/proc/irq/143/smp_affinity_list"
printf 'schedutil\n' > "$ROOT5/sys/devices/system/cpu/cpu0/cpufreq/scaling_governor"

RTKNOB=$CGT/user.slice/user-1000.slice/user@1000.service/audio.slice/audio-rt.slice/cpuset.cpus
SESKNOB=$CGT/user.slice/user-1000.slice/user@1000.service/session.slice/cpuset.cpus
APPKNOB=$CGT/user.slice/user-1000.slice/user@1000.service/app.slice/cpuset.cpus

out=$(run_cli "$ROOT5" on)
check_eq "on writes durable rt pin" "4-7" "$(cpus_of "$RTKNOB")"
check_eq "on leaves foreign mask alone" "0-1" "$(cpus_of "$APPKNOB")"

out=$(run_cli "$ROOT5" live on)
check "live on reports" "live on (audio=4-7, other user work=0-3)" "$out"
check_eq "live audio-rt pinned" "4-7" "$(cpus_of "$RTKNOB")"
check_eq "live session confined" "0-3" "$(cpus_of "$SESKNOB")"
check_eq "live app confined" "0-3" "$(cpus_of "$APPKNOB")"
check "live governor" "performance" "$(cat "$ROOT5/sys/devices/system/cpu/cpu4/cpufreq/scaling_governor")"
check "live e-core governor kept" "schedutil" "$(cat "$ROOT5/sys/devices/system/cpu/cpu0/cpufreq/scaling_governor")"
check "live irq pinned" "4-7" "$(cat "$ROOT5/proc/irq/143/smp_affinity_list")"
check "live marker" "$ROOT5/var/lib/omarchy-studio/live" --file
out=$(run_cli "$ROOT5" live status)
check "live status on" "live tier: on" "$out"

out=$(run_cli "$ROOT5" live off)
check "live off reports" "omarchy-studio: live off" "$out"
check_eq "live off keeps the on pin" "4-7" "$(cpus_of "$RTKNOB")"
check_eq "live off restores empty sibling" "EMPTY" "$(cpus_of "$SESKNOB")"
check_eq "live off restores foreign mask" "0-1" "$(cpus_of "$APPKNOB")"
check "live marker removed" "$ROOT5/var/lib/omarchy-studio/live" --nofile
out=$(run_cli "$ROOT5" live status)
check "live status off" "live tier: off" "$out"

# A knob whose prior value cannot be saved is never overwritten: a
# directory where the save file belongs makes the save write fail, and
# `live on` skips that knob while pinning the rest.
APP_SAVE=$ROOT5/var/lib/omarchy-studio/live-save/user.slice%user-1000.slice%user@1000.service%app.slice
mkdir -p "$APP_SAVE"
out=$(run_cli "$ROOT5" live on)
check_eq "unsavable knob left alone" "0-1" "$(cpus_of "$APPKNOB")"
check_eq "live still pins rt" "4-7" "$(cpus_of "$RTKNOB")"
out=$(run_cli "$ROOT5" live off)
check "live off after unsavable reports" "omarchy-studio: live off" "$out"

# A knob that cannot be read at save time leaves no snapshot at all: the
# write is skipped and `live off` never treats a zero-byte leftover as an
# empty saved mask.
chmod a-r "$APPKNOB"
out=$(run_cli "$ROOT5" live on)
chmod a+r "$APPKNOB"
check_eq "unreadable knob not overwritten" "0-1" "$(cpus_of "$APPKNOB")"
check "no snapshot for unreadable knob" "$APP_SAVE" --nofile
out=$(run_cli "$ROOT5" live off)
check "live off after unreadable reports" "omarchy-studio: live off" "$out"
check_eq "unreadable knob survives live off" "0-1" "$(cpus_of "$APPKNOB")"

# A blocked restore keeps the marker and the unwritten save entry so a
# retry finishes: with the app knob unwritable `live off` fails nonzero,
# the live mask and the saved 0-1 survive, and a retry after chmod
# restores it.
out=$(run_cli "$ROOT5" live on)
chmod a-w "$APPKNOB"
out=$(run_cli "$ROOT5" live off 2>&1); rc=$?
check "live off blocked write fails" "0" "$([ "$rc" -ne 0 ] && echo 0 || echo 1)"
check "live marker kept on blocked" "$ROOT5/var/lib/omarchy-studio/live" --file
check "blocked save entry kept" "$APP_SAVE" --file
check_eq "blocked knob keeps live mask" "0-3" "$(cpus_of "$APPKNOB")"
chmod a+w "$APPKNOB"
out=$(run_cli "$ROOT5" live off)
check "live off retry reports" "omarchy-studio: live off" "$out"
check_eq "retry restores foreign mask" "0-1" "$(cpus_of "$APPKNOB")"
check "retry drops save entry" "$APP_SAVE" --nofile
check "retry drops marker" "$ROOT5/var/lib/omarchy-studio/live" --nofile

# An unreadable save entry is not an empty save: `live off` leaves the
# knob untouched, keeps the entry and the marker, and the retry reads it.
out=$(run_cli "$ROOT5" live on)
chmod a-r "$APP_SAVE"
out=$(run_cli "$ROOT5" live off 2>&1); rc=$?
check "live off unreadable save fails" "0" "$([ "$rc" -ne 0 ] && echo 0 || echo 1)"
check_eq "unreadable save leaves knob" "0-3" "$(cpus_of "$APPKNOB")"
check "unreadable save entry kept" "$APP_SAVE" --file
check "unreadable save keeps marker" "$ROOT5/var/lib/omarchy-studio/live" --file
chmod a+r "$APP_SAVE"
out=$(run_cli "$ROOT5" live off)
check "live off reread reports" "omarchy-studio: live off" "$out"
check_eq "reread restores mask" "0-1" "$(cpus_of "$APPKNOB")"
check "reread drops marker" "$ROOT5/var/lib/omarchy-studio/live" --nofile

# An inactive `live off` is a no-op: no marker, no mask touched.
out=$(run_cli "$ROOT5" live off)
check "live off inactive reports" "not active" "$out"
check_eq "inactive live off touches nothing" "0-1" "$(cpus_of "$APPKNOB")"
check_eq "inactive live off keeps pin" "4-7" "$(cpus_of "$RTKNOB")"

# A blocked `off` aborts before teardown: with the saved audio-rt knob
# unwritable the sysctl drop-in, the state file and the save entry all
# stay, and a retry finishes the restore plus the teardown.
RT_SAVE=$ROOT5/var/lib/omarchy-studio/on-save/user.slice%user-1000.slice%user@1000.service%audio.slice%audio-rt.slice
chmod a-w "$RTKNOB"
out=$(run_cli "$ROOT5" off 2>&1); rc=$?
check "off blocked write fails" "0" "$([ "$rc" -ne 0 ] && echo 0 || echo 1)"
check "off blocked skips sysctl teardown" "$ROOT5/etc/sysctl.d/99-omarchy-studio.conf" --file
check "off blocked keeps state file" "$ROOT5/var/lib/omarchy-studio/enabled" --file
check "off blocked keeps save entry" "$RT_SAVE" --file
check_eq "off blocked keeps pin" "4-7" "$(cpus_of "$RTKNOB")"
chmod a+w "$RTKNOB"
out=$(run_cli "$ROOT5" off)
check "off retry reports" "omarchy-studio: off" "$out"
check_eq "off restores pre-on rt knob" "EMPTY" "$(cpus_of "$RTKNOB")"
check_eq "off keeps foreign mask" "0-1" "$(cpus_of "$APPKNOB")"
check "off retry tears down sysctl" "$ROOT5/etc/sysctl.d/99-omarchy-studio.conf" --nofile
check "off retry drops state file" "$ROOT5/var/lib/omarchy-studio/enabled" --nofile

# The same failed source read through `off`: a pre-existing rt mask that
# `on` cannot read is never snapshotted, so `off` exits clean and leaves
# the mask exactly as it was.
printf '0-1\n' > "$RTKNOB"
chmod a-r "$RTKNOB"
out=$(run_cli "$ROOT5" on)
chmod a+r "$RTKNOB"
check_eq "on skips pin on unreadable rt" "0-1" "$(cpus_of "$RTKNOB")"
check "on leaves no rt snapshot" "$RT_SAVE" --nofile
out=$(run_cli "$ROOT5" off)
check "off reports after unreadable save" "omarchy-studio: off" "$out"
check_eq "off leaves never-saved rt mask" "0-1" "$(cpus_of "$RTKNOB")"

out=$(run_cli "$ROOT5" live bogus 2>&1); rc=$?
check "live bogus fails" "0" "$([ "$rc" -ne 0 ] && echo 0 || echo 1)"

printf 'test_studio_cli: %d passed, %d failed\n' "$pass" "$fail"
[ "$fail" -eq 0 ]

#!/bin/bash
# Headless tests for packaging/omarchy-studio-base/omarchy-studio-first-run, the
# user service that seeds REAPER and Ardour defaults and wires the Hyprland
# window rules on a user's first login. Every case runs the real script in a
# throwaway HOME against a fake package share directory
# (OMARCHY_STUDIO_SHARE), so nothing outside the temp dir is read or written.
set -u

FR=${FIRST_RUN:-$(dirname "$0")/../packaging/omarchy-studio-base/omarchy-studio-first-run}
TD=$(mktemp -d /tmp/first-run-test.XXXXXX)
trap 'chmod -R u+rwx "$TD" 2>/dev/null; rm -rf "$TD"' EXIT
pass=0
fail=0

ok() { # $1=name, rest=command that must succeed
  local name=$1
  shift
  if "$@" > /dev/null 2>&1; then pass=$((pass + 1)); else
    fail=$((fail + 1)); printf 'FAIL %s\n' "$name" >&2; fi
}
no() { # $1=name, rest=command that must fail
  local name=$1
  shift
  if "$@" > /dev/null 2>&1; then
    fail=$((fail + 1)); printf 'FAIL %s (expected the check to fail)\n' "$name" >&2
  else pass=$((pass + 1)); fi
}
eq() { # $1=name $2=want $3=got
  if [ "$2" = "$3" ]; then pass=$((pass + 1)); else
    fail=$((fail + 1)); printf 'FAIL %s\n  want: %s\n  got:  %s\n' "$1" "$2" "$3" >&2; fi
}

# new <case>: fresh HOME ($H) and a package share with both hypr files ($S)
new() {
  H=$TD/$1/home
  S=$TD/$1/share
  XDG=
  mkdir -p "$H/.config" "$S/hypr"
  printf -- '-- rules\n' > "$S/hypr/plugin-floats.lua"
  printf 'windowrule = float, class:^(REAPER)$\n' > "$S/hypr/plugin-floats.conf"
}
# fr: run the script; XDG=<dir> sets XDG_CONFIG_HOME for the run
fr() {
  (
    export HOME=$H OMARCHY_STUDIO_SHARE=$S
    unset XDG_CONFIG_HOME
    [ -n "$XDG" ] && export XDG_CONFIG_HOME=$XDG
    bash "$FR"
  ) > "$TD/last.out" 2>&1
}
count() { grep -c -- "$1" "$2" 2> /dev/null; }

# ---- A: a fresh user with no Hyprland config ------------------------------
new a
fr; rc=$?
eq "A: exits 0" 0 "$rc"
eq "A: reaper.ini seeds JACK at 48 kHz / 64" \
  "[reaper]|linux_audio_mode=2|linux_audio_srate=48000|linux_audio_bsize=64|autoclosetrackwnds=0" \
  "$(paste -sd'|' "$H/.config/REAPER/reaper.ini")"
ok "A: Ardour defaults to the JACK backend" grep -Fq 'name="audio-backend" value="JACK"' "$H/.config/ardour9/config"
ok "A: marker is written" test -f "$H/.config/omarchy-studio/.seeded"
no "A: no Hyprland files are invented" test -e "$H/.config/hypr"

# ---- B: existing user preferences are never overwritten --------------------
new b
mkdir -p "$H/.config/REAPER" "$H/.config/ardour9"
printf '[reaper]\nlinux_audio_mode=1\nmine=yes\n' > "$H/.config/REAPER/reaper.ini"
printf '<Ardour><Option name="audio-backend" value="ALSA"/></Ardour>\n' > "$H/.config/ardour9/config"
cp "$H/.config/REAPER/reaper.ini" "$TD/b-reaper.keep"
cp "$H/.config/ardour9/config" "$TD/b-ardour.keep"
fr
ok "B: existing reaper.ini is byte-identical" cmp -s "$H/.config/REAPER/reaper.ini" "$TD/b-reaper.keep"
ok "B: existing Ardour config is byte-identical" cmp -s "$H/.config/ardour9/config" "$TD/b-ardour.keep"
ok "B: marker is still written" test -f "$H/.config/omarchy-studio/.seeded"

# ---- C: an Ardour config dir that already exists is used ---------------------
new c
mkdir -p "$H/.config/ardour8"
fr
ok "C: config goes into the existing ardour8 dir" grep -Fq 'value="JACK"' "$H/.config/ardour8/config"
no "C: no second ardour9 dir is created" test -e "$H/.config/ardour9"

# ---- D: a marker from an earlier release: no reseed, but the Lua include is added
new d
mkdir -p "$H/.config/omarchy-studio" "$H/.config/hypr"
: > "$H/.config/omarchy-studio/.seeded"
printf 'hl.monitor({})\n' > "$H/.config/hypr/hyprland.lua"
fr; rc=$?
eq "D: exits 0" 0 "$rc"
no "D: REAPER is not reseeded" test -e "$H/.config/REAPER"
no "D: Ardour is not reseeded" test -e "$H/.config/ardour9"
eq "D: the Lua include is added once" 1 "$(count 'Omarchy Studio window rules' "$H/.config/hypr/hyprland.lua")"

# ---- E: the Lua include -----------------------------------------------------------
new e
mkdir -p "$H/.config/hypr"
printf 'hl.monitor({})\n-- user line\n' > "$H/.config/hypr/hyprland.lua"
cp "$H/.config/hypr/hyprland.lua" "$TD/e-orig"
fr
lua=$H/.config/hypr/hyprland.lua
eq "E: the user's own lines stay first and unchanged" "$(cat "$TD/e-orig")" "$(head -n 2 "$lua")"
ok "E: the include names the package rules file" grep -Fq "local path = \"$S/hypr/plugin-floats.lua\"" "$lua"
ok "E: the include loads the rules only when the file exists" grep -Fq 'if file then' "$lua"
ok "E: the include calls dofile" grep -Fq 'dofile(path)' "$lua"
eq "E: do/end blocks balance" "$(grep -c '^do$' "$lua")" "$(grep -c '^end$' "$lua")"
rm -f "$H/.config/omarchy-studio/.seeded"
fr
fr
eq "E: running again adds nothing" 1 "$(count 'Omarchy Studio window rules' "$lua")"
new e2
mkdir -p "$H/.config/hypr"
printf 'dofile("%s/hypr/plugin-floats.lua")\n' "$S" > "$H/.config/hypr/hyprland.lua"
cp "$H/.config/hypr/hyprland.lua" "$TD/e2-keep"
fr
ok "E: a file that already loads the rules is untouched" cmp -s "$H/.config/hypr/hyprland.lua" "$TD/e2-keep"

# ---- F: with hyprland.lua present the legacy conf path stays unused ---------------------
new f
mkdir -p "$H/.config/hypr"
printf 'hl.monitor({})\n' > "$H/.config/hypr/hyprland.lua"
printf 'monitor=,preferred,auto,1\n' > "$H/.config/hypr/hyprland.conf"
cp "$H/.config/hypr/hyprland.conf" "$TD/f-conf.keep"
fr
no "F: omarchy-studio.conf is not installed" test -e "$H/.config/hypr/omarchy-studio.conf"
ok "F: hyprland.conf is untouched" cmp -s "$H/.config/hypr/hyprland.conf" "$TD/f-conf.keep"

# ---- G: the legacy hyprland.conf path ---------------------------------------------------
new g
mkdir -p "$H/.config/hypr"
printf 'monitor=,preferred,auto,1\n' > "$H/.config/hypr/hyprland.conf"
cp "$H/.config/hypr/hyprland.conf" "$TD/g-orig"
fr; rc=$?
conf=$H/.config/hypr/hyprland.conf
eq "G: exits 0" 0 "$rc"
ok "G: the package conf is copied in" cmp -s "$S/hypr/plugin-floats.conf" "$H/.config/hypr/omarchy-studio.conf"
eq "G: the copy is mode 644" 644 "$(stat -c %a "$H/.config/hypr/omarchy-studio.conf")"
eq "G: the user's line stays first" "monitor=,preferred,auto,1" "$(head -n 1 "$conf")"
eq "G: one source line points at the copy" "source = $H/.config/hypr/omarchy-studio.conf" "$(grep '^source' "$conf")"
rm -f "$H/.config/omarchy-studio/.seeded"
fr
eq "G: running again adds no second source line" 1 "$(count '^source' "$conf")"

# ---- H: the package conf is missing: no dangling source line ---------------------------
new h
mkdir -p "$H/.config/hypr"
printf 'monitor=,preferred,auto,1\n' > "$H/.config/hypr/hyprland.conf"
cp "$H/.config/hypr/hyprland.conf" "$TD/h-keep"
rm -f "$S/hypr/plugin-floats.conf"
fr; rc=$?
eq "H: exits 0" 0 "$rc"
no "H: no omarchy-studio.conf appears" test -e "$H/.config/hypr/omarchy-studio.conf"
ok "H: hyprland.conf has no source line for a file that is not there" cmp -s "$H/.config/hypr/hyprland.conf" "$TD/h-keep"

# ---- I: a hyprland.conf that already mentions omarchy-studio --------------------------
new i
mkdir -p "$H/.config/hypr"
printf 'source = ~/.config/hypr/omarchy-studio.conf\n' > "$H/.config/hypr/hyprland.conf"
cp "$H/.config/hypr/hyprland.conf" "$TD/i-keep"
fr
ok "I: an existing mention is not duplicated" cmp -s "$H/.config/hypr/hyprland.conf" "$TD/i-keep"

# ---- J: a hypr dir with no hyprland.conf --------------------------------------------
new j
mkdir -p "$H/.config/hypr"
fr
no "J: hyprland.conf is not created" test -e "$H/.config/hypr/hyprland.conf"

# ---- K: XDG_CONFIG_HOME moves every path ---------------------------------------------
new k
XDG=$TD/k/xdg
mkdir -p "$XDG/hypr"
printf 'hl.monitor({})\n' > "$XDG/hypr/hyprland.lua"
fr; rc=$?
eq "K: exits 0" 0 "$rc"
ok "K: reaper.ini is under XDG_CONFIG_HOME" test -f "$XDG/REAPER/reaper.ini"
ok "K: the Ardour config is under XDG_CONFIG_HOME" test -f "$XDG/ardour9/config"
ok "K: the marker is under XDG_CONFIG_HOME" test -f "$XDG/omarchy-studio/.seeded"
ok "K: the Lua include goes into the XDG hyprland.lua" grep -Fq 'Omarchy Studio window rules' "$XDG/hypr/hyprland.lua"
no "K: nothing is written under HOME/.config" test -e "$H/.config/REAPER"
no "K: no marker under HOME/.config" test -e "$H/.config/omarchy-studio"

# an Ardour dir under XDG_CONFIG_HOME is found; one under HOME/.config is not looked at
new k2
XDG=$TD/k2/xdg
mkdir -p "$XDG/ardour8" "$H/.config/ardour7"
fr
ok "K: an existing Ardour dir under XDG_CONFIG_HOME gets the config" grep -Fq 'value="JACK"' "$XDG/ardour8/config"
no "K: an Ardour dir under HOME/.config is ignored" test -e "$H/.config/ardour7/config"

# ---- L: a failed step leaves no marker, so the next login retries ---------------------------
if [ "$(id -u)" -ne 0 ]; then
  new l
  chmod 555 "$H/.config"
  fr; rc=$?
  chmod 755 "$H/.config"
  no "L: a write failure is a non-zero exit" test "$rc" -eq 0
  no "L: no marker after a failure" test -e "$H/.config/omarchy-studio/.seeded"
fi

# ---- M: a failure in the middle stops the run before the marker ---------------------------
new m
printf 'not a directory\n' > "$H/.config/REAPER"
fr; rc=$?
no "M: a blocked REAPER dir is a non-zero exit" test "$rc" -eq 0
no "M: later steps do not run after the failure" test -e "$H/.config/ardour9"
no "M: no marker after the failure" test -e "$H/.config/omarchy-studio/.seeded"

printf '%s passed, %s failed\n' "$pass" "$fail"
[ "$fail" -eq 0 ]

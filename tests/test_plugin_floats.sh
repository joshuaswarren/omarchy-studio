#!/usr/bin/env bash
# test_plugin_floats.sh — static checks on the Hyprland floating-plugin
# rules (issue #3). Hyprland >= 0.46 uses RE2 for rule regexes: negative
# lookahead `(?!...)` is unsupported, negation goes through the
# `negative:` prefix. These checks keep the .conf on the supported form
# and keep the lua rules in parity.
set -u
cd "$(dirname "$0")/.."
PKG=packaging/omarchy-studio-base

pass=0 fail=0
check() { # name expected actual
  if [ "$2" = "$3" ]; then
    pass=$((pass + 1)); printf 'ok %d - %s\n' "$pass" "$1"
  else
    fail=$((fail + 1)); printf 'FAIL - %s: expected <%s> got <%s>\n' "$1" "$2" "$3"
  fi
}

# No negative lookahead anywhere in the .conf (RE2 rejects it; the rule
# would silently match nothing on Hyprland >= 0.46).
check "conf has no (?!) lookahead" "0" "$(grep -c '^windowrulev2.*?!' "$PKG/plugin-floats.conf" || true)"

# Every DAW editor class floats and does not take initial focus, via
# title:negative: so the main session window stays tiled.
for daw in reaper ardour bitwig 'studio.*one'; do
  check "conf float $daw" "1" \
    "$(grep -cE "windowrulev2 = float, class:.*$daw" "$PKG/plugin-floats.conf")"
  check "conf noinitialfocus $daw" "1" \
    "$(grep -cE "windowrulev2 = noinitialfocus, class:.*$daw" "$PKG/plugin-floats.conf")"
done
check "conf uses negative: titles" "8" "$(grep -c 'title:negative:' "$PKG/plugin-floats.conf")"

# Lua side carries the same four editor rules with no_initial_focus.
check "lua editor rules" "4" "$(grep -c 'name = "studio-.*-editors"' "$PKG/plugin-floats.lua")"
check "lua no_initial_focus on editors" "5" "$(grep -c 'no_initial_focus = true' "$PKG/plugin-floats.lua")"

printf 'test_plugin_floats: %d passed, %d failed\n' "$pass" "$fail"
[ "$fail" -eq 0 ]

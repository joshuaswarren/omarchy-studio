# Receipt — HUD follow-up: quantum clear + RE2-safe float rules

- Date: 2026-12-09
- Author: devin/swe-2-high
- Scope: `packaging/omarchy-studio-base/omarchy-studio`, `packaging/omarchy-studio-base/plugin-floats.conf`, `tests/test_studio_cli.sh`, `tests/test_plugin_floats.sh`, `packaging/omarchy-studio-base/PKGBUILD`

## Environment (this container — dev container, not a studio host)

    kernel:            Linux 7.0.14-32-pve x86_64 GNU/Linux
    pipewire:          n/a
    wireplumber:       n/a
    interfaces:        n/a
    governor:          performance
    quantum:           n/a
    rate:              n/a

## What landed

Two review notes from the #32 cycle, both verified before changing:

- `omarchy-studio quantum set 0` (and bare `quantum 0`) clears
  `clock.force-quantum` so the hardware quantum applies again; `show`
  already falls back to `clock.quantum` when the force is 0.
- `plugin-floats.conf` title negation moved from the `(?!...)` lookahead
  to the `negative:` prefix. Hyprland >= 0.46 parses rule regexes with
  RE2, which dropped negative lookahead entirely
  (hyprwm/Hyprland#8799) — the old form did not just read old, it
  silently matched nothing on a current install. The lua rules already
  used `negative:`; the .conf now matches.

## Verified (headless)

- `tests/test_plugin_floats.sh` (new): **12/12** — no lookahead on rule
  lines, all four DAW classes carry float + noinitialfocus with
  `title:negative:`, lua parity (4 editor rules, 5 no_initial_focus).
- `tests/test_studio_cli.sh`: **52/52** — +2 checks: `set 0` writes
  `clock.force-quantum 0` and prints the cleared message.
- `tests/test_studio_status.sh`: 22/22 unchanged.
- `makepkg --nodeps -f`: 0.1.0-5 clean.

## NOT CHECKED

`negative:` matching against real plugin windows on the studio host —
same standing on-host gate as #32.

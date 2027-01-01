# Receipt — Studio host default boot: 5K Studio Display + Wi-Fi + wired Ethernet (G04)

**Date:** 2027-01-01, ~13:53–13:57 CST
**Host:** M5 Max studio host (`m5max`), reached read-only over SSH from the studio container
(`BatchMode`, `env -u BASH_ENV -u ENV bash --noprofile --norc`; no writes, no reboots, no
service changes, no cable moves).
**Result: PASS on all three subsystems, same boot.**

## Boot provenance (Step 0)

| Check | Measured |
|---|---|
| `boot_id` | `c1a8b724-eaa4-4b04-ba38-28a79e377a8a` |
| `uname -r` | `7.3.0-k114c-ARCH-m5-3in1r2` (the pinned default line) |
| uptime at read | 1 h 28 m (unattended plain boot) |
| `sha256sum /boot/m1n1/boot.bin` | `d23d2342ba4f6b694980f71f196b451c182fc73d73a76c2baf2c483f567c8ed7` — the recorded default since 2026-11-18 |
| `sha256sum /boot/m1n1/k1152.dtb` | `e55f1adac0bc2c538d2b6038a368e94190f9735e7553305ee390117b4cef7d2e` — the pin promoted 2026-12-15 (4/4 hardware gate) and pinned 2026-12-18 |

## 1. 5K Apple Studio Display — PASS

- `/sys/class/drm/card2-DP-7/status` → `connected` (all other DP connectors `disconnected`;
  `eDP-1` internal panel `connected`, 3024x1986).
- `/sys/class/drm/card2-DP-7/modes` → `5120x2880, 3840x2160, 2560x1440, 1920x1080`.
- `hyprctl -i 0 -j monitors` → monitor `DP-7`: "Apple Computer Inc StudioDisplay", width 5120,
  height 2880, refreshRate 60.00, scale 2, `dpmsStatus: true`, `disabled: false`. Internal
  `eDP-1` 3024x1986@120 also active.
- Thunderbolt: `/sys/bus/thunderbolt/devices/1-701/device_name` → `Studio Display` (domain 1).
- USB: `/sys/bus/usb/devices/5-1.4/product` → `Studio Display` (display hub/camera present).

## 2. Wi-Fi — PASS

- `nmcli device status` → `wlan0` type wifi, state `connected`, active profile up.
- `ip -br addr show wlan0` → `UP`, DHCP IPv4 on the Wi-Fi /23 (lease values may drift;
  presence + routability is the criterion).
- `iw dev wlan0 link` → connected, signal −41 dBm, rx 458.8 MBit/s, tx 275.2 MBit/s
  (40 MHz HE-MCS 5, Wi-Fi 6).
- Gateway reachability bound to `wlan0`: 1/1 packets, 0% loss, RTT 9.575 ms.

## 3. Wired Ethernet — PASS

- Interface: `enP1p7s0`, PCI `0001:07:00.0` (Thunderbolt 10G Ethernet adapter; the earlier
  RTL8156 USB-C adapter `enu1` from the 2026-11-12 inventory is no longer the wired path).
- `cat /sys/class/net/enP1p7s0/{operstate,speed,duplex,carrier}` → `up`, `10000`, `full`, `1`.
- `ip -br addr show enP1p7s0` → `UP`, DHCP IPv4 on the wired /24; holds the default route
  (metric 101, Wi-Fi at 600).
- Gateway reachability bound to `enP1p7s0`: 1/1 packets, 0% loss, RTT 0.128 ms.
- Non-issue recorded: `thunderbolt0` carries only a 169.254.x.x link-local address — that is
  the Studio Display's Thunderbolt bridge, expected without a gateway.

## Method

Two read-only SSH passes; transcripts captured verbatim, then hashed:

- `transcript-20270101T2000Z-full.txt` — identity, DRM status/modes, Hyprland monitors JSON,
  nmcli devices/active connections, addresses, routes, Wi-Fi link detail, per-interface
  gateway pings, ESP listing.
- `transcript-20270101T2003Z-pass2.txt` — wired PCI identity + speed/duplex/carrier, wired
  gateway ping, Wi-Fi carrier recheck, Thunderbolt device names, `sudo -n sha256sum` of the
  ESP boot set, USB Studio Display product string.

Raw transcripts and SHA256SUMS are archived in the private lab notebook under
`artifacts/squawk-cdbec37e/m5-g04-defaultboot-verify/` (this repo carries the measured values;
the notebook keeps the bytes).

## Chain of custody for the default set

- 2026-12-14 (`w7C`): three-port Studio Display device tree proven on a one-shot boot
  (`2c38f732`) and then on the default-set plain reboot (`37eaecad`): StudioDisplay
  5120x2880@60, session restored, display mic/speakers/camera up.
- 2026-12-15: ISP successor tree `e55f1ada` promoted only after a 4/4 hardware gate.
- 2026-12-18: `k1152.dtb` default pin updated to `e55f1ada` (kernel PR work same day,
  authorized in advance).
- 2026-12-20: live read on `c14e959a` (same default kernel): `card2-DP-7` 5120x2880.
- 2027-01-01 (this receipt): same default chain on a fresh unattended boot — all three
  subsystems PASS.

## Scope / not claimed

Sleep/resume with the display attached; Studio Display on the right and left-front USB-C ports
(routes register, display not attached in any proof); HDR; display audio routing. Runbook:
[`docs/default-boot-verification.md`](../docs/default-boot-verification.md).

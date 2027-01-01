# Studio Host Default-Boot Verification Runbook

**Goal (G04):** prove, on the studio host's *default boot* — power on, no picker, no manual
steps — that (1) the Apple Studio Display comes up at 5K (5120x2880@60), (2) Wi-Fi connects,
and (3) wired Ethernet links and routes. This is the day-one usability gate for the studio
machine: display, Wi-Fi and wired networking must not need intervention after a plain boot.

- **Studio host:** M5 Max (K114c/T6050), hostname `m5max`, Omarchy M+ on the `linux-aurora`
  kernel line.
- **Latest receipt:** [`receipts/2027-01-01-m5-default-boot-verification.md`](../receipts/2027-01-01-m5-default-boot-verification.md)
  — PASS on all three subsystems on boot `c1a8b724` (2027-01-01).

## What "default boot" means on this host

The ESP (`/boot/m1n1`) carries one pinned boot set; `boot.bin` (m1n1) names the kernel, device
tree and initramfs it loads. There is no menu interaction: power on and the machine lands in
the desktop with the display up. The pinned set as of this runbook:

| File | sha256 (first 16) | Since |
|---|---|---|
| `boot.bin` | `d23d2342ba4f6b69` | 2026-11-18 |
| `k1152-Image.gz` (kernel `7.3.0-k114c-ARCH-m5-3in1r2`) | `5f79b47429d6ea51` | 2026-12-10 |
| `k1152.dtb` | `e55f1adac0bc2c53` | 2026-12-15 (4/4 hardware gate) |

`k1152.dtb` is the three-port Studio Display device tree (plus built-in ISP). Before it,
external display only worked on some USB-C ports; the tree history and proof live in the
private lab receipts (`w7C/m5-3port-asd-20261214`): the 2026-12-14 default-set plain reboot
brought the Studio Display up at 5120x2880@60 with the session restored, and the 2026-12-15
ISP successor passed a 4/4 hardware gate before being pinned.

## Ground rules

- Read-only. Every command below only reads sysfs/nmcli/Hyprland state. No config edits, no
  reboots, no service changes on the studio host from this runbook.
- Liveness is SSH (`uptime`), never ping. One failed route is not a dead machine; try the
  documented addresses before concluding anything.
- Verify on a *plain* boot: if the host was just rebooted for a test kernel, do not count it.
  `uname -r` must match the pinned kernel line above.

## Step 0 — Confirm you are on the default boot

```sh
cat /proc/sys/kernel/random/boot_id        # record it; all reads below must be this boot
uname -r                                   # expect: 7.3.0-k114c-ARCH-m5-3in1r2
sudo -n sha256sum /boot/m1n1/boot.bin /boot/m1n1/k1152.dtb
# expect: d23d2342ba4f6b69... and e55f1adac0bc2c53...
```

If the hashes differ, the default set moved: find the change receipt before trusting older
expected values below.

## Step 1 — 5K Apple Studio Display

```sh
grep -H . /sys/class/drm/card*-DP-*/status      # expect exactly one connector: connected
cat /sys/class/drm/card2-DP-7/modes             # expect 5120x2880 first
hyprctl -i 0 -j monitors                        # expect DP-7 StudioDisplay 5120x2880 @60
cat /sys/bus/thunderbolt/devices/*/device_name  # expect a "Studio Display" entry
```

Expected (2027-01-01 measured): `card2-DP-7` connected; modes `5120x2880, 3840x2160,
2560x1440, 1920x1080`; Hyprland monitor `DP-7` = "Apple Computer Inc StudioDisplay",
5120x2880 @ 60.00 Hz, scale 2, `dpmsStatus: true`; Thunderbolt device `1-701` = "Studio
Display"; USB `5-1.4` product "Studio Display" (the display's hub and camera ride the same
cable).

The internal panel (`eDP-1`, 3024x1986) is also up; both monitors active is the normal state.

## Step 2 — Wi-Fi

```sh
nmcli -t -f DEVICE,TYPE,STATE,CONNECTION device status   # expect wlan0:wifi:connected:<profile>
ip -br addr show wlan0                                   # expect UP + DHCP address on the Wi-Fi subnet
iw dev wlan0 link                                        # expect SSID, signal, TX/RX bitrate
ip route show default                                    # Wi-Fi default route present
ping -c1 -W2 -I wlan0 <wi-fi gateway>                    # expect 0% packet loss
```

Expected (2027-01-01 measured): `wlan0` up (carrier 1), connected profile, DHCP address on the
Wi-Fi /23, signal −41 dBm, TX 275 MBit/s (Wi-Fi 6, 40 MHz), gateway reachable (9.6 ms RTT).
Addresses and gateways are DHCP leases; key on *having* a routable address and a reachable
gateway, not on a remembered IP.

## Step 3 — Wired Ethernet

```sh
ip -br addr show            # find the wired interface with an address on the wired subnet
cat /sys/class/net/<if>/{operstate,speed,duplex,carrier}   # expect up / link speed / full / 1
ip route show default       # wired route present (typically the lower metric)
ping -c1 -W2 -I <if> <wired gateway>    # expect 0% packet loss
```

Expected (2027-01-01 measured): `enP1p7s0` (PCIe `0001:07:00.0`, the Thunderbolt 10G Ethernet
adapter) up, 10000 Mbit/s full duplex, carrier 1, DHCP address on the wired /24, default route,
gateway reachable (0.13 ms RTT).

Two things that look wrong but are not:

- The wired interface **name moves when the adapter moves** (an earlier RTL8156 USB-C adapter
  was `enu1`; the current Thunderbolt NIC is `enP1p7s0`). Match on the wired subnet address,
  never on one remembered name.
- `thunderbolt0` holds only a 169.254.x.x link-local address. That is the Studio Display's
  Thunderbolt bridge, not a broken NIC. No gateway there is expected.

## Step 4 — Record the run

Write a dated receipt in [`receipts/`](../receipts/) with: boot id, kernel, the two ESP hashes,
connector + active mode, Wi-Fi profile/addr/gateway RTT, wired interface/addr/speed/gateway
RTT, and PASS/FAIL per subsystem. Link it here and in `STATUS.md`. If any subsystem fails,
record the failure as-is — do not tune the machine mid-verification; coordinate on the owner
lane (the host is the daily driver).

## Pass criteria (all four, same boot id)

1. `uname -r` matches the pinned default kernel line.
2. Exactly one external DP connector `connected`, Hyprland shows StudioDisplay 5120x2880@60
   active, Thunderbolt device tree names "Studio Display".
3. Wi-Fi connected with a routable DHCP address and reachable gateway.
4. Wired link up (carrier 1) with a routable DHCP address, a default route, and a reachable
   gateway.

## Scope

This runbook verifies default-boot bring-up only. It does not claim: sleep/resume with the
display attached, the Studio Display on the other two USB-C ports (right and left-front routes
register but were not proven with the display attached — see the 2026-12-14 receipt), HDR
mode, or audio routing through the display. Those are separate receipts.

## History

| Date | Boot | Result |
|---|---|---|
| 2026-12-14 | `37eaecad` (first default-set plain reboot) | StudioDisplay 5120x2880@60 up with session restored |
| 2026-12-15 | trial | `e55f1ada` tree (adds built-in ISP) passed 4/4 hardware gate, then pinned |
| 2026-12-20 | `c14e959a` | live read: `card2-DP-7` 5120x2880 |
| 2027-01-01 | `c1a8b724` | all three subsystems PASS — [`receipts/2027-01-01-m5-default-boot-verification.md`](../receipts/2027-01-01-m5-default-boot-verification.md) |

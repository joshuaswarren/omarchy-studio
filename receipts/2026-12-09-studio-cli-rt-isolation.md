# Receipt — omarchy-studio CLI, RT tuning, slice isolation (2026-12-09)

Issue #1 / gate A1 tooling. WirePlumber auto-Pro-Audio matching was already
shipped in `51-omarchy-studio-proaudio.conf`; this change adds the missing
CLI, RT tuning payload and CPU slice isolation.

## What landed

- `omarchy-studio on` stages the RT payload from
  `/usr/lib/omarchy-studio/rt/` into `/etc`: sysctl drop-in (swappiness 10,
  inotify watches 524288, HPET user-freq 2048), `@audio` rtprio/memlock/nice
  limits, HPET/RTC udev group rules, an rtirq profile (snd/usb IRQs at
  RT priority), and the `audio-rt.slice` / `studio-ai.slice` units. It then
  detects hybrid topology and writes `AllowedCPUs=` drop-ins — performance cores to
  `audio-rt`, efficiency cores to `studio-ai` — Intel hybrid is read from
  the real `/sys/devices/cpu_core/cpus` and `/sys/devices/cpu_atom/cpus`
  list files, ARM big.LITTLE from per-CPU `cpu_capacity`. On uniform CPUs it
  warns and gives both slices the full set instead of pretending isolation.
- `omarchy-studio off` removes every staged file and restores a foreign
  `rtirq.conf` from `rtirq.conf.pre-omarchy-studio`; a user-edited staged
  `rtirq.conf` is kept as `rtirq.conf.omarchy-studio-bak` instead of being
  deleted. The HPET sysctl carries the `-` prefix so the file still loads
  on arm64. A `pre_remove` hook runs `off` so `pacman -R` leaves zero
  staged configs (gate P3).
- `omarchy-studio status` prints an rtcqs-style checklist (audio group,
  limits, governor, swappiness, inotify, HPET, preemption, core isolation,
  Pro-Audio drop-in, enabled marker) and exits non-zero on failures.
- All filesystem paths run under `OMARCHY_STUDIO_ROOT` and privileged
  commands under `OMARCHY_STUDIO_NOEXEC=1`, so the same code path executes
  headlessly against a stub root.

## Evidence

- `bash tests/test_studio_cli.sh` → `42 passed, 0 failed`. Covers: `on`
  staging on an Intel-hybrid stub (`cpu_core/cpus=4-7`, `cpu_atom/cpus=0-3`),
  an ARM big.LITTLE stub (`cpu_capacity` 1024/512 → `audio-rt=4-7`,
  `studio-ai=0-3`), foreign `rtirq.conf` backup + restore, preservation of a
  user-edited `rtirq.conf` on `off`, `status` checklist output on the tuned
  stub, `off` removal, uniform-topology fallback warning, and a fresh host
  returning exit 1 with `fail` rows.
- `bash tests/test_studio_status.sh` → `16 passed, 0 failed` (unchanged
  Waybar script still passes).
- `makepkg --nodeps -f` → `omarchy-studio-base-0.1.0-5-x86_64.pkg.tar.gz`
  builds clean; archive listing confirms `usr/bin/omarchy-studio` and all
  six `usr/lib/omarchy-studio/rt/` payloads.

## Not verified (hardware gates remain open)

- Gate A1.1 (rtcqs 100% on a fresh install) and A1.2 (`cyclictest` p99.9
  under load) still need a real Omarchy host. The CLI's `status` mirrors
  the rtcqs categories so the check runs the same on hardware.
- P-core/E-core split was exercised only against stub topology files; the
  Intel `cpu_core`/`cpu_atom` and ARM `cpu_capacity` paths need on-host
  confirmation.

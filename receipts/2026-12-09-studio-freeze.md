# Receipt — Studio Freeze: freeze / list / rollback / verify (issue #4)

- Date: 2026-12-09
- Author: devin/swe-2-high
- Scope: `packaging/omarchy-studio-base/omarchy-studio` (freeze subcommand), `tests/test_studio_cli.sh`, `packaging/omarchy-studio-base/PKGBUILD`

## Environment (this container — dev container, not a studio host)

    kernel:            Linux 7.0.14-32-pve x86_64 GNU/Linux
    pipewire:          n/a
    wireplumber:       n/a
    interfaces:        n/a
    governor:          performance
    quantum:           n/a
    rate:              n/a

## What landed

Gate A4.1: `omarchy-studio freeze <label>` wraps `omarchy-snapshot
create` — which on Limine Omarchy makes a snapper snapshot over every
configured subvol (root selectable in the Limine menu, `/home` on its own
config and therefore untouched) — and writes a pin manifest to
`/var/lib/omarchy-studio/freeze/<label>.manifest`:

- snapshot number (parsed from `omarchy-snapshot list` after create,
  matching both the snapper table and the systemd-boot entries formats)
- kernel release + boot backend
- `pkg <name> <version>` rows for the pinned set: kernel(s), linux-firmware,
  pipewire + pipewire-{jack,alsa,audio,pulse}, wireplumber, alsa-*,
  jack2, realtime-privileges, rtirq, omarchy-studio-base
- `cfg <path> <sha256>` rows for every config the audio stack depends on:
  the files `on` stages plus the WirePlumber/JACK package drop-ins;
  absent files record `missing`

The label is also stamped into the snapper description (best-effort) so
the boot menu and `snapper list` name the freeze.

- `freeze list` — labels, snapshot numbers, timestamps.
- `freeze rollback <label|N>` — resolves the manifest and calls
  `omarchy-snapshot restore <N>` (Limine: `limine-snapper-restore`;
  systemd-boot: `omarchy-boot-sync restore-stage`).
- `freeze verify [label]` — re-checks every `pkg` version and `cfg`
  hash against the live system; exit 0 when all match, exit 1 with
  `DRIFT` lines otherwise. This is the pass/fail readout for A4.2's
  break-config → boot snapshot → confirm-restored cycle.

Stub-testable by design: `OMARCHY_SNAPSHOT` / `SNAPPER` / `PACMAN` env
overrides + `OMARCHY_STUDIO_ROOT` prefix; `create`/`restore` go through
`run` so `OMARCHY_STUDIO_NOEXEC=1` covers the privileged edge.

## Verified (headless)

- `tests/test_studio_cli.sh`: **72/72** — +20 freeze checks over faked
  `omarchy-snapshot`/`pacman`/`snapper`: create + label + manifest
  contents (number, pkg rows, real sha256 of a staged cfg), sequential
  numbers, label validation refused before snapper, list, clean verify,
  pkg-drift verify, cfg-drift verify, rollback by label and by number,
  unknown target refused without a restore call.
- `tests/test_studio_status.sh` 22/22, `tests/test_plugin_floats.sh`
  12/12 unchanged; `makepkg --nodeps -f` clean.

## NOT CHECKED (needs the studio host — A4.2)

The end-to-end gate itself: freeze → deliberately break a PipeWire
config → reboot → pick the snapshot in Limine → `verify` green with
`/home` untouched. The command paths and manifest/verify logic are
stub-tested; the physical boot-cycle receipt is still owed.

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
create` — which snapshots every configured snapper subvol and keeps the
boot-entry plumbing upstream owns — then records a pin manifest under
`/boot/omarchy-studio/freeze/<label>.manifest`:

- snapshot number, read from `snapper -c root list` (backend-agnostic —
  `omarchy-snapshot list` does not exist on all upstream branches)
- kernel release + boot backend
- `pkg <name> <version>` rows for the pinned set: kernel(s),
  linux-firmware, pipewire + pipewire-{jack,alsa,audio,pulse},
  wireplumber, alsa-*, jack2, realtime-privileges, rtirq,
  omarchy-studio-base
- `cfg <path> <sha256>` rows for every config the audio stack depends
  on (the files `on` stages plus the WirePlumber/JACK package drop-ins);
  absent files record `missing`

Three constraints from a review pass against the real upstream
`bin/omarchy-snapshot`, all verified in its source before fixing:

- **Cleanup protection.** Upstream `create` runs `snapper cleanup
  number` on every call (every omarchy-update creates a snapshot), and
  Omarchy's default root config prunes past NUMBER_LIMIT *and*
  NUMBER_LIMIT_IMPORTANT — even `important=yes` ages out. The freeze is
  stamped with `snapper -c root modify --description "omarchy-studio
  freeze: <label>" --cleanup-algorithm "" --userdata important=yes`:
  empty cleanup-algorithm disables pruning outright — a freeze is
  user-managed and never auto-deleted.
- **Manifests live on the ESP, not /var/lib.** A manifest on the root
  subvol is written *after* the snapshot, so it would be missing exactly
  when `verify` needs it — after rolling back. `/boot` is FAT and never
  snapshotted. `OMARCHY_STUDIO_BOOT_DIR` overrides the location.
- **Honest rollback semantics.** Upstream `restore` takes no snapshot
  argument — it's `sudo limine-snapper-restore`, interactive. `freeze
  rollback` resolves the label to N, runs it, and prints "pick snapshot
  N" rather than claiming N was armed.

- `freeze list` — labels, snapshot numbers, timestamps from manifests.
- `freeze verify [label]` — re-checks every `pkg` version and `cfg`
  hash against the live system; exit 0 clean, exit 1 with `DRIFT` lines
  otherwise. The pass/fail readout for A4.2's break-config → boot
  snapshot → confirm-restored cycle.

Stub-testable by design: `OMARCHY_SNAPSHOT` / `SNAPPER` / `PACMAN` /
`OMARCHY_BOOT_BACKEND` env overrides + `OMARCHY_STUDIO_ROOT` prefix;
`create`/`restore`/`modify` go through `run` so `OMARCHY_STUDIO_NOEXEC=1`
covers the privileged edge.

## Verified (headless)

- `tests/test_studio_cli.sh`: **75/75** — freeze checks over fakes that
  model the real upstream surface (snapper owns `list`/`modify`;
  `restore` is arg-less, interactive): create + snapper label/protect
  (description + empty cleanup-algorithm + important=yes) + manifest
  contents on the ESP path, sequential numbers, label validation, list,
  clean verify, pkg-drift and cfg-drift verify, rollback by label and
  by number (bare restore + pick-N message), unknown target refused
  without a restore call.
- `tests/test_studio_status.sh` 22/22, `tests/test_plugin_floats.sh`
  12/12 unchanged; `makepkg --nodeps -f` clean.

## NOT CHECKED (needs the studio host — A4.2)

The end-to-end gate itself: freeze → deliberately break a PipeWire
config → reboot → pick the snapshot in Limine → `verify` green with
`/home` untouched. Command paths and manifest/verify logic are
stub-tested; the physical boot-cycle receipt is still owed. Also not
checked: whether `omarchy-snapshot list` exists on the host's upstream
version — irrelevant now, the number comes from `snapper -c root list`.

# Receipt — issue #8: plugin bundle manifest + verify/discover + outreach drafts

## What landed

- `packaging/omarchy-studio-base/plugin-bundle.txt` — the day-one bundle
  manifest: `name|pkg|formats|license|arches|tier`. Tiers: `bundle` (hard
  deps incl. the x86_64-only zam/dragonfly set, arch column filters),
  `opt` (optdepends pending aarch64: NAM, Airwindows, ZL Equalizer),
  `pick` (u-he/Vital/TAL/Valhalla, informational — never installed by us).
  Installed to `/usr/share/omarchy-studio/plugin-bundle.txt` (PKGBUILD
  source + package()).
- `omarchy-studio plugins list` — the manifest table; the gate A5
  receipt can name every bundled plugin + format from it.
- `omarchy-studio plugins verify` — the A5 bundle check. Per active
  row: `pacman -Q` installed, `/usr/share/licenses/<pkg>` present,
  `pacman -Qkk` (installed files match package checksums), and the
  package's file list ships a clap/lv2/vst3/ladspa/dssi/vst artifact.
  Prints detected formats per OK line; SKIP on foreign-arch rows,
  OPT/PICK informational, FAIL + exit 1 on any failed check.
- `omarchy-studio plugins discover` — the smoke check: scans
  /usr/lib + /usr/local/lib + ~/ CLAP/LV2/VST3 search paths (all
  ROOT-stubbed), lists artifacts, counts per format; exits 1 on an
  empty host.
- `docs/outreach/plugin-maker-pitch.md` + `docs/outreach/community-post.md`
  — DRAFT templates, banner-marked; nothing is sent or posted by agents.

## Verified

- `test_studio_cli.sh` 143/143 (+26 plugins: manifest list, clean
  verify, arch skip, opt-absent skip, pick informational, missing pkg /
  tampered checksums / missing license / no-artifact each FAIL + rc 1,
  installed-broken opt fails, discover counts across system + user
  dirs, empty-host fail-closed). Fake pacman serves -Q/-Qkk/-Ql from
  fixture dirs; manifest read from the stub root.
- `test_studio_status.sh` 22/22, `test_plugin_floats.sh` 12/12,
  ear `cargo test` 47/47; `makepkg --nodeps -f` clean.

## NOT CHECKED (needs host)

- The real per-package -Ql artifact paths and -Qkk cleanliness on a
  live install (manifest format claims are conservative; a wrong claim
  shows as a WARN-free OK — verify fails only on zero artifacts).
- The A5 physical pass: fresh `pacman -S omarchy-studio-base`, DAW
  scan seeing the bundle, on x86_64 and aarch64.

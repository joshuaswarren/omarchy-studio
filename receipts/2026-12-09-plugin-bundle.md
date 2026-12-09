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
  row: `pacman -Q` installed, the package declares a license
  (`pacman -Qi` Licenses — most bundle packages install no
  /usr/share/licenses dir, so the package metadata is the honest
  source; the reported license prints on each OK line. LC_ALL=C pins
  the field name — a localized 'Lizenzen' would never parse — and an
  empty license list prints 'None', which counts as no license), `pacman -Qkk`
  (installed files match package checksums), and the package's file
  list ships a clap/lv2/vst3/ladspa/dssi/vst artifact. SKIP on
  foreign-arch rows, OPT/PICK informational, FAIL + exit 1 on any
  failed check.
- `omarchy-studio plugins discover` — the smoke check: scans
  /usr/lib + /usr/local/lib + ~/ CLAP/LV2/VST3 search paths (all
  ROOT-stubbed), lists artifacts, counts per format; exits 1 on an
  empty host.
- Outreach drafts (plugin-maker pitch + community post) live in the
  private notes repo (omarchy-mplus-private docs/outreach/), NOT here —
  this repo is public. Banner-marked DRAFT; agents never send.

## Verified

- `test_studio_cli.sh` 146/146 (+29 plugins: manifest list, clean
  verify, arch skip, opt-absent skip, pick informational, missing pkg /
  tampered checksums / missing license / no-artifact each FAIL + rc 1,
  installed-broken opt fails, package declaring no license OR a 'None'
  license fails, discover counts across system + user dirs, empty-host fail-closed).
  Fake pacman serves -Q/-Qkk/-Ql/-Qi from fixture dirs and localizes
  its -Qi output when LC_ALL is not C, pinning the locale fix; manifest
  read from the stub root.
- `test_studio_status.sh` 22/22, `test_plugin_floats.sh` 12/12,
  ear `cargo test` 47/47; `makepkg --nodeps -f` clean.

## NOT CHECKED (needs host)

- The real per-package -Ql artifact paths, -Qkk cleanliness and -Qi
  license strings on a live install (manifest format claims are
  conservative; verify fails only on zero artifacts, no license
  declaration, or -Qkk drift).
- The A5 physical pass: fresh `pacman -S omarchy-studio-base`, DAW
  scan seeing the bundle, on x86_64 and aarch64.

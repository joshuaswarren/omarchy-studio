# Receipt — PKGBUILD and install-contract tests, and a stale checksum they found

- Date: 2026-12-17
- Scope: `tests/test_pkgbuild.py`, `packaging/omarchy-studio-base/PKGBUILD`, `STATUS.md`

## Why

`omarchy-studio-base` is the package a user installs. Nothing checked that its PKGBUILD matches the
files it packages, or that the CLI, the user service, the Waybar module, the first-run script, the
uninstall hook, and the plugin manifest find on an installed system what they expect. `makepkg`
needs an Arch host, so these mistakes only showed up at package build or install time.

## Bug found and fixed

`sha256sums` held a stale checksum for `omarchy-studio-first-run`. PR #47 changed that script and I
did not update the checksum, so `makepkg` on `main` would have failed with a checksum mismatch.
The file hashes to `7df0284faff6...`; the PKGBUILD said `07a183a88289...`. The test found it on the
first run against `main` (the only failure besides a regex mistake in my own test). The checksum is
corrected, and `pkgrel` goes from 7 to 8 because a packaged file changed, as in the earlier packaging
changes (#38 and #39 each bumped it).

## What the tests pin (23 tests)

- `sources` and `sha256sums` pair up; every source exists; every checksum matches its file.
- Every source is installed or compiled; every installed file is a source or the built renderer;
  no two files share a destination; shebang files install at mode 755 and data files at 644.
- `PKGBUILD`, the install hook, the first-run script, the CLI, and the status script pass `bash -n`;
  the named install hook exists; `clap-render.c` includes the CLAP header and `clap` is a makedepend.
- CLI contract: the payload names the CLI stages into `/etc` equal the files the package ships under
  `/usr/lib/omarchy-studio/rt/` (both directions); the CLI reads that directory; its default manifest
  path and the `omarchy-studio-clap-render` command are installed.
- Uninstall: the hook reads the same state file the CLI writes and calls `omarchy-studio off`.
- Service and HUD: `ExecStart` is an installed path; the graphical-session symlink exists; every
  `$share/hypr/...` file the first-run script reads is installed; the Waybar `exec` and `on-click`
  commands are installed in `/usr/bin`.
- Plugin manifest: `bundle` rows are hard dependencies in the right arch array (x86_64-only rows in
  `depends_x86_64`); `opt` rows are optdepends and not hard ones; `pick` rows are never installed;
  every plugin dependency has a manifest row.

## Verified here (dev container, no Arch host)

- `python3 tests/test_pkgbuild.py` after the last edit: 23 tests, OK.
- Mutation check on copies of the package directory: 28 mutants, 28 fail the suite. They flip a
  checksum digit, edit a source or the script, drop a checksum or a source, rename a payload file on
  either side, change the CLI's payload dir, change file modes both ways, duplicate a destination,
  repoint the service, drop the symlink or the renderer install, drop `clap`, remove or misplace
  bundle and optional dependencies, install a pick, add a plugin dependency with no manifest row,
  narrow a manifest arch, change the uninstall hook's state file or command, point Waybar at a missing
  command, read a package file that does not exist, break the install hook name, add a PKGBUILD
  syntax error, and move the CLI's manifest path.
- Neighbors: `test_first_run.sh`, `test_studio_cli.sh`, `test_plugin_floats.sh`, and `test_studio_status.sh` pass.

## Not checked

- `makepkg` did not run, so the build and the package payload are not built here. The tests read the
  PKGBUILD as text.
- The test covers `omarchy-studio-base` only. It does not cover the Akai Fire or live-mode packages.

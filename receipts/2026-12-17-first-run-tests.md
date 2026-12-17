# Receipt — tests for the first-run service script, and two bugs they found

- Date: 2026-12-17
- Scope: `tests/test_first_run.sh`, `packaging/omarchy-studio-base/omarchy-studio-first-run`, `STATUS.md`

## Why

`omarchy-studio-first-run` runs as a user service on a user's first login. It seeds REAPER and
Ardour with the JACK backend and wires the Hyprland window rules into their config, so it edits
files the user owns. It had no test.

## Bugs found and fixed

1. **A dangling `source` line.** On the legacy `hyprland.conf` path, the script copied the
   package's `plugin-floats.conf` with `install ... || true` and then appended
   `source = .../omarchy-studio.conf` whether or not the copy worked. When the package file was
   missing, Hyprland was left with a `source` line for a file that does not exist, which it
   reports on every start. The script now appends the line only when the copy exists. I ran the
   original script in a throwaway HOME with no package files: it appended the line and created
   no `omarchy-studio.conf`.
2. **Mixed config roots.** The Hyprland files followed `XDG_CONFIG_HOME`, but the REAPER and Ardour
   files and the `.seeded` marker were hard-coded to `$HOME/.config`. With `XDG_CONFIG_HOME` set,
   the Hyprland include went to one tree and the audio defaults to another. In the same
   throwaway-HOME run, REAPER, Ardour, and the marker all landed under `$HOME/.config` while the
   Hyprland dir was under `XDG_CONFIG_HOME`. Every path now uses one `cfg` root.

One testability change: `OMARCHY_STUDIO_SHARE` (default `/usr/share/omarchy-studio`) replaces the
hard-coded package path, and the Lua include is written from the same variable, so the idempotency
check and the written text cannot disagree. The default output is the same text as before.
A user with a non-default `XDG_CONFIG_HOME` gets a new marker location, so the script runs once
more for them. Every seeding step skips a file that already exists, so that run changes nothing.

## What the tests pin (48 checks, 13 cases)

- A fresh user: `reaper.ini` has `linux_audio_mode=2`, 48000, 64, and `autoclosetrackwnds=0`;
  Ardour defaults to JACK; the marker is written; no Hyprland files are invented.
- Existing REAPER and Ardour files stay byte-identical; an existing `ardour8` dir is used and no
  `ardour9` dir appears.
- A marker from an earlier release skips the audio seeding but still adds the Lua include.
- The Lua include is appended once, after the user's own lines, names the package rules file,
  loads it only if it exists, has balanced `do`/`end`, and is not added again. A file that already
  loads the rules is untouched.
- The legacy path: runs only when there is no `hyprland.lua`; copies the conf (mode 644); adds one
  `source` line once; adds none when the package file is missing or the file already mentions
  `omarchy-studio`; never creates `hyprland.conf`.
- `XDG_CONFIG_HOME` moves every path, including the search for an existing Ardour dir.
- A write failure, and a failure in the middle of the run, give a non-zero exit, skip the later
  steps, and leave no marker, so the next login retries.

## Verified here (dev container, no Hyprland, REAPER, or Ardour)

- `bash tests/test_first_run.sh`: 48 passed, 0 failed. Every case runs the real script in a
  throwaway HOME against a fake package share.
- The same suite against the original script from `main`: 12 failures. Four come from the missing
  `OMARCHY_STUDIO_SHARE` override (two E checks, two G checks). The other eight are the two bugs
  above: one for the dangling `source` line and seven for the XDG roots.
- Mutation check on temp copies: 21 mutants, 21 fail the suite (XDG roots, marker, REAPER and
  Ardour paths, the dangling-source guard, Lua idempotency, overwrite guards, marker check and
  write, legacy-path condition, file mode, duplicate source, each seeded value, the Ardour
  backend and default dir, the `file` check in the Lua snippet, and `set -e`). The first pass
  left two survivors (Ardour glob root, `set -e`); the K2 and M cases kill them.
- Neighbors after the last edit: `test_plugin_floats.sh` 12/12, `test_studio_cli.sh` 175/175,
  `test_studio_status.sh` 22/22. `shellcheck -S warning` on the script and the test: no output.

## Not checked

- The Lua include was not loaded by a Lua interpreter or by Hyprland. The test checks its text.
- The service was not run by systemd, and no package was built.

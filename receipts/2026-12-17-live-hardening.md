# Receipt — failure-path and CLI tests for omarchy-studio-live, and five bugs they found

- Date: 2026-12-17
- Scope: `live/tests/test_live_hardening.py`, `live/omarchy_studio_live/live.py`, `STATUS.md`

## Why

`omarchy-studio-live` pins the PipeWire quantum and sets the CPU governor, which means it writes
sysfs, sometimes as root through `sudo -n tee`. Its 13 existing tests cover the happy path against
a fake sysfs and a fake `pw-metadata`. Nothing covered what a real machine does that fakes do not:
a missing or hung `pw-metadata` or `sudo`, a damaged state file, a write that fails half way, or the
output and exit codes of the command.

## Bugs found and fixed (each failed a new test before the fix)

1. A missing `pw-metadata` (no PipeWire on the box) or a hung one (10 s timeout) crashed every
   command with a `FileNotFoundError` or `TimeoutExpired` traceback. `status`, `on`, and `off` now
   fail with one `omarchy-studio-live: ...` line and exit 1, and `on` changes nothing first.
2. A missing or hung `sudo` crashed the governor write the same way. It now counts as a failed
   write, so the existing "permission denied and 'sudo -n' failed" error and the partial-restore
   report apply.
3. A damaged or empty state file made `on` and `off` crash with a `JSONDecodeError`,
   `AttributeError`, or `TypeError`, and left the user with no command that could recover. Both
   now raise `LiveError` naming the file and saying to inspect and delete it. The file is left in
   place.
4. The state file decides what `off` writes into sysfs, as root through `sudo -n tee`, and it was
   read back without any check. A cpu key such as `../x` was joined onto the sysfs base path, and a
   governor value was written as given. The file is now accepted only in the shape this tool writes:
   a quantum that is digits or null, cpu names that match `cpu<N>`, governor names of letters,
   digits, `_` and `-`. Anything else is a `LiveError` and writes nothing.
5. The state file was written in place, so a crash or a full disk during a rewrite left it empty and
   triggered bug 3. It is now written to a temp file and moved over the old one, the old file
   survives a failed write, and the temp file is cleaned up. An unusable state directory is a
   `LiveError` before anything is changed. A previous quantum that is not a frame count (for example
   `weird`) is saved as "unforced" instead of as a value that could not be loaded back.

Before the fixes, 29 of the 50 new tests failed. Two of those were mistakes in my own test setup and
are fixed in the test.

## What the tests pin (50 new, 63 total)

- `pw-metadata` and `sudo` as real processes: missing, hung, failing with stderr, called with a
  timeout and the exact argv; `sudo -n tee <path>` with the value on stdin.
- The sudo fallback for governor writes and restores, including one CPU that still fails.
- 17 damaged or hand-edited state shapes for both `on` and `off`; a path escape that writes nothing
  outside sysfs; the shapes the tool itself writes still load.
- The atomic write, an unusable state directory, and the default state path under `XDG_RUNTIME_DIR`.
- The command: exact output for `on`, `on --quantum`, `off`, `off` when inactive, `status`, one stderr
  line and exit 1 for a `LiveError`, and exit 2 for usage errors.

## Verified here (dev container, no PipeWire, no cpufreq, no sudo rights used)

- `python3 -m pytest live/tests` after the last edit: 63 passed.
- Mutation check on copies: 27 mutants, 27 fail the suite (each error handler, each state check and
  regex, the atomic write and its clean-up, the snapshot-before-mutate order, the error wrapper on
  both read paths, and five command outputs and exit codes).
- All tests use a temp sysfs tree and a fake runner. No real sysfs, PipeWire, or sudo was touched.

## Not checked

- No real machine: governors on real cpufreq, a real `pw-metadata`, and a real `sudo` rule were not
  exercised.
- A state file left by an older version of the tool is accepted only if it matches the shapes above.
  The tool has only ever written those shapes.

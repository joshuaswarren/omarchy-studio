# Receipt — rawmidi I/O, MIDI parser, and keepalive tests, and six bugs they found

- Date: 2026-12-17
- Scope: `akai-fire/tests/test_rawmidi_io.py`, `test_photo_keepalive.py`, `test_cli.py`; fixes in `akai-fire/omarchy_akai_fire/{rawmidi,device,cli}.py`; `STATUS.md`

## Why

The earlier Akai Fire tests covered the protocol bytes, the device wrapper, the OLED, and the CLI
against fakes. The layer between them and `/dev/snd` had only eight parser tests: opening a
device, writing, reading, the MIDI stream parser's edge cases, finding the controller, and the
keepalive loop. A FIFO opened read-write stands in for the device, so the real `os.open`,
`os.write`, `select`, and `os.read` paths run, including partial writes and a full device.

## Bugs found and fixed (each failed a new test before the fix)

1. **Real-time bytes broke the parser.** Only `0xF8` (clock) was ignored. `0xF9` to `0xFF`, including
   active sensing (`0xFE`), which many USB MIDI devices send every 300 ms, cleared running status.
   In a stream of running-status notes, every note after the first one was lost, and a real-time
   byte inside a message lost the message. Real-time bytes now never change parser state.
2. **A truncated SysEx swallowed all later input.** The parser skipped until `0xF7` and ignored any
   status byte inside a SysEx, so a SysEx cut off by a cable pull or a corrupt byte hid every later
   pad press until an `0xF7` happened to arrive. Any status byte now ends the SysEx.
3. **`Port.close()` twice closed an unrelated file.** The descriptor number stayed set after the
   first close, and the kernel reuses the lowest free number. `AkaiFire.close()` followed by the
   context manager's exit is enough to trigger it. In the unfixed run the stray close also broke other
   tests in the same process. `close()` now clears the descriptor, and using a closed port raises an
   `EBADF` `OSError` that says it is closed.
4. **A stuck device hung every writer.** `write()` waited forever on a full device while the shared
   write lock was held. It now raises `TimeoutError` after 5 s (a `timeout` argument).
5. **Wrong card picked.** Ports were sorted as text, so card 10 came before card 2 and
   `find_port("fire")` could return the wrong card. They are now ordered by card, then device.
6. **Tracebacks on first use.** A missing or unreadable `/dev/snd/midiC*D*` (the normal case for a
   user outside the `audio` group) crashed with a Python traceback. It is now
   `cannot open <path>: Permission denied -- add your user to the audio group`. A device error in the
   middle of a run (cable pulled, write timeout) is a one-line error and exit 1 in the CLI.

Also: the `/proc/asound/cards` file handle was never closed, and `_card_subdevices` was defined and
never called. Both are fixed or deleted.

Before the fixes, 24 of the new rawmidi tests failed (14 of them are the real-time cases).

## What the tests pin (82 new, 214 total in `akai-fire/`)

- Parser: every real-time byte at every position; SysEx end, restart, truncation, and a SysEx that
  cancels running status; unused channel messages consumed without desync; system common messages
  and their data; a half message discarded by a new status byte; messages split across reads.
- I/O through a real descriptor: write, read back, `send` framing and masking, `send_sysex`,
  a 150 KB write completed while a reader drains, a write that gives up on a full device, `drain`,
  `poll_events`, `iter_events` including end of input and a closed port.
- Opening and closing: non-blocking flags, a missing device, idempotent `close`, the context manager.
- Discovery against a faked `/proc/asound/cards` and `/dev/snd`: numeric order, long names, case-
  insensitive match, no cards file, the file handle closed.
- `photo.apply` and `photo.keepalive` on a fake clock: what is pushed, the refresh interval, polling
  between refreshes, stopping, nothing cleared on exit, an interrupt.

## Verified here (dev container, no Akai Fire, no `/dev/snd`)

- `python3 -m pytest akai-fire/tests` after the last edit: 214 passed.
- Mutation check on copies: 35 mutants, 35 fail the suite (31 by a failing test, 4 by hanging until
  the 30 s limit, which a hang counts as a kill). They cover each parser rule, close, the closed-port
  checks, the write timeout, port order, the file handle, the open flags, message masking, drain,
  end of input, partial writes, the open-error wrapper, the CLI's `OSError` catch, and the keepalive
  loop. A first pass left three survivors: a dead assignment (deleted) and two closed-port checks
  (tests added).
- Repo scan for hostnames, lane-ID shapes, private addresses, and home paths: no matches.

## Not checked

- No real Akai Fire or ALSA rawmidi device. A FIFO behaves like the device for blocking and partial
  writes, but not for `ENODEV` on unplug or the exact ALSA buffer size.
- The 5 s write timeout is a chosen bound, not measured against the real device.

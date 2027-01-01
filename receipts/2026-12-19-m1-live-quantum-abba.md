# Receipt — verified ABBA xrun ladder at quantum 128 (2.67 ms): round 1, and why round 2 has not run

- Date: 2026-12-19
- Scope: `benchmarks/rtl/live_abba.py`, `benchmarks/rtl/live-abba.sh`, `tests/test_live_abba*.py`,
  `scripts/run-row.sh` here; raw data in `2026-12-19-m1-live-quantum-abba/round1/`
- Host: MacBook Pro M1 (J293), 4P+4E (P-cores 4-7, E-cores 0-3), 16 GB, Linux `7.3.0-6-1-ARCH`,
  PipeWire 1.6.12 (user manager). Interface: StarTech USB audio, card profile
  `output:analog-stereo+input:mono-fallback`; the default sink is the desktop convolver filter chain.
- Tree under test: `omarchy-studio` CLI from `7b7aefb` (main after #65); the harness at `cde9219c`
  (`live_abba.py` sha256 prefix `5505bdbd`). **The committed harness has since changed** (see "What round 1 showed").

## Result in one paragraph

Round 1 did **not** show what it was meant to show, and it cannot be used to claim "0 xruns with isolation"
or "N xruns without it". With every leftover knob on the host reset, the no-studio baseline (L0) was **1 and 0
xruns per 60 s**, not the 34 (earlier receipt) or 141 (an earlier graph) the ask started from, so no rung can be
told from another at that noise floor. The harness also marked all four L2 legs invalid because of a wrong check
of its own (below). Nothing is claimed about `audio-rt.slice` or the `live` tier from this run. What is solid:
the verification harness, its tests, and a restore that left the host exactly as found.

## What was run

`live_abba.py` plan: L0 (no studio state), L1 (`omarchy-studio on`), L2 (`omarchy-studio live on`), in the order
`L0 (L1 L2 L2 L1)(L2 L1 L1 L2) L0`, one 60 s `pw-jack xrunc` soak per leg at `clock.force-quantum 128`, plus the
`pw-top` ALSA ERR delta. Before and after each soak it reads the real knobs (RT-slice cpuset, PipeWire affinity,
governors, audio IRQ affinity, sibling slice cpusets, sysctls) and drops any leg whose state is not what its rung claims.
Command (one guarded row, host alone, 690 s):

```
ABBA_OUT=<out> bash receipts/2026-12-19-m1-live-quantum-abba/scripts/run-row.sh
  -> live-abba.sh <out>/ladder --secs 60   (stages nothing: the six rt payload files already on the host
                                            were byte-identical to main's and were used in place)
```

### The 10 legs (`round1/legs.txt`, `round1/legs.json`)

| leg | rung | xruns / 60 s | ALSA ERR delta | harness verdict |
| --- | --- | --- | --- | --- |
| 1 | L0 | 1 | 0 | valid |
| 2 | L1 | 0 | 0 | valid |
| 3 | L2 | 0 | 0 | flagged invalid |
| 4 | L2 | 1 | 0 | flagged invalid |
| 5 | L1 | 1 | 1 | valid |
| 6 | L2 | 0 | 0 | flagged invalid |
| 7 | L1 | 1 | 4 | valid |
| 8 | L1 | 1 | **-4** | valid by the round-1 harness (see below) |
| 9 | L2 | 0 | 0 | flagged invalid |
| 10 | L0 | 0 | 0 | valid |

Kernel log: 0 lines added during the row (`round1/dmesg-delta.txt` is empty). Medians of the legs the harness
accepted: L0 0.5 (1, 0), L1 1 (0, 1, 1, 1). The four flagged L2 legs read 0, 1, 0, 0 and are shown for information only.

## Predictions, scored

Filed in the row's label before it ran, from the earlier M1 ladder (34 / 22 / 0):

| Prediction | Outcome |
| --- | --- |
| at least 3 of 4 L2 legs valid with 0 xruns and 0 ALSA ERR, none above 1 | **missed**: 0 of 4 valid (the raw counts 0, 1, 0, 0 would have met the count part) |
| L1 median xruns above the L2 median | not assessable: no valid L2 leg |
| L0 median xruns at least 10 | **missed**: 0.5 |

Falsifiers that fired: "L0 median under 5 (the baseline is too quiet to show an effect)" and "any invalid L2 leg".
The row therefore failed its own gate, and this receipt is a falsification result for the premise, not a pass.

## What round 1 showed

1. **A wrong check in the harness, not a CLI fault.** The only mismatch in all four L2 legs was
   `app-graphical.slice cpuset.cpus is '', want '0-3'`. That slice is not a child of the user manager; it sits
   under `app.slice`, so the CLI's write to `…/user@N.service/app-graphical.slice` finds no such cgroup and is a
   no-op, and the slice inherits `app.slice`'s E-core mask. Every other L2 check held in every leg (RT-slice pin,
   PipeWire affinity, P-core governors, audio IRQs, the four sibling slices that do exist, sysctls). The harness
   now reads `cpuset.cpus.effective`, looks at both levels, and treats a missing cgroup as empty, never as
   unconfined. (The CLI's `app-graphical.slice` entry is harmless but dead; left alone here.)
2. **A counter that goes backwards.** Leg 8's ALSA ERR delta of -4 means a node was recreated during the soak.
   `soak.sh` fails that; the round-1 harness counted it. It now invalidates the leg. Under the current rule L1 has
   three valid legs from this run, not four.
3. **The baseline is quiet.** An idle desktop gives the live tier nothing to isolate from. The earlier ladders'
   baselines (34, 141) came from different desktop load and, for 141, a different graph; on this machine today,
   with the governors and IRQ pins reset, 0 to 1 xruns per 60 s is the floor at quantum 128. "141 to 0" is not a
   reproducible pair here.
4. **"L0" is the baseline of this host as found, not a stock kernel.** This lab host carries leftovers from
   earlier sessions: the P-core governors on `performance`, four audio IRQs pinned to cores 4-7, the studio
   sysctl values (`vm.swappiness 10`, `fs.inotify.max_user_watches 524288`) still loaded because `off` does not
   revert them, `clock.force-quantum` 128, one studio drop-in under `/etc/systemd/user`, and an unowned
   hand-staged `/usr/lib/omarchy-studio/rt`. The harness resets governors and IRQs for L0 and L1, resets the
   sysctls to their found values for L0 (which here are the studio's own, so L0 and L1 share them), and restores
   everything it changed at the end.
5. **Restore verified.** After the row the host matched its pre-run snapshot: governors, IRQ affinities, sysctls,
   force-quantum, the one `/etc` drop-in (320 bytes, restored), no studio state markers, the 17 payload files
   untouched, PipeWire back in `audio-rt.slice`.

## What has not been run

**Round 2** (fixed checks, plus a CPU-load arm: 8 spinners in `app.slice` during every soak, with each spinner's
`Cpus_allowed_list` verified per rung: all CPUs at L0/L1, E-cores at L2) is implemented and tested but **has not
run on hardware**. Both of its rows were filed with predictions and falsifiers; the load arm's were:
L0 median at least 3, L2 median at most 1 and below L0; falsified by L2 not below L0, or L0 under 2.

It could not start: the queue system's host-quiet settle needs runnable load under 0.5, and the desktop's own
agent processes (a display agent and its `ffmpeg`) hold it at about 0.75 to 0.8 (round 1 got through on a
quieter moment). The row was tried four times over about seven minutes; the three attempts I inspected ended in
a settle timeout (the last at `runnable=0.7544`), and the row then left the queue. I did not bypass the gate:
the load arm saturates every core, and a non-quiet row could run beside other users' timed rows. The load arm's
real-host primitives were smoke-tested on the machine (two spinners for 1.5 s: started in `app.slice`, allowed
CPUs read, stopped, no units left).

Needs: a window in which those desktop agents are paused (or the settle threshold is relaxed for this row), then
the two rows in `scripts/run-row.sh` (`ABBA_LOAD=8` and `ABBA_LOAD=0`).

## Limits

One host, one interface, one boot, 60 s legs, 2 to 4 valid legs per rung: round 1 is a sanity run of the
harness, not an estimate of any rate. The M5 has not been measured at all.

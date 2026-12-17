# Receipt — full benchmark pass runner (`benchmarks/run.sh`)

- Date: 2026-12-16
- Scope: `benchmarks/run.sh`, `tests/test_bench_run.sh`, `benchmarks/README.md`, `STATUS.md`

## Why

The Track A physical passes need three harnesses, then `gate.sh` on each output, then a receipt
written by hand. `run.sh` does the whole pass as one command on a studio host and writes the
receipt with the commands, exit codes, and gate lines in it.

## Rules the runner enforces

- A stage passes only when its harness exits 0 and its gate prints `PASS`. `loopback.sh` exits
  1 when any run failed, so a passing gate on partial rows still fails the stage.
- A stage left out by `--stages` is `NOT RUN`. It never counts as a pass.
- A harness that writes no evidence file fails closed through `gate.sh`.
- The soak stage folds stderr into its evidence file, so a `FAIL` line reaches `gate.sh`.

## Verified here (dev container, no sound hardware)

- `tests/test_bench_run.sh`: 40/40. The three harnesses are fakes that write the real result
  shapes; `gate.sh` is the real script.
- Mutation check, run on a copy: dropping the harness exit status from the stage verdict fails 3
  checks. Reporting an unselected stage as `PASS` fails 3 checks.
- `shellcheck -S warning` on `run.sh` and the test: no output.

## Not checked

- No real run. `cyclictest`, `jack_iodelay`, `pw-top`, `stress-ng`, and `systemd-run` were never
  invoked by this change. The A1.2, A2.3, and A3.2 verdicts stay open until `run.sh` runs on a
  studio host with the cable fitted.
- The receipt layout under `receipts/<tag>/` was exercised only against fakes.

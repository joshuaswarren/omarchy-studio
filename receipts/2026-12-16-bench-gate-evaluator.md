# Receipt — bench gate evaluator (`benchmarks/gate.sh`)

- Date: 2026-12-16
- Scope: `benchmarks/gate.sh`, `tests/test_bench_gate.sh`, `benchmarks/README.md`

## Why

Gates A1.2, A2.3, and A3.2 were "a one-line comparison" done by hand against the
harness output (`receipts/2026-12-09-bench-harness.md`). `gate.sh` makes each a
command with an exit code, so the physical passes still pending on a studio host
produce a machine-checked verdict.

## Verified here (dev container, no sound hardware)

- `tests/test_bench_gate.sh`: 55/55. Fixtures use the real result-line shapes the
  harness emits.
- Mutation check: flipping A1.2 `<` to `<=`, dropping the A2.3 xruns check,
  accepting a dry run on A3.2, relaxing A2.3 `>=` to `>`, and removing the
  legacy-row branch each fail the suite. The `>=` mutant first survived. It
  exposed a missing boundary test (RTL of exactly 6.5 ms), which is now covered.
- Real receipt, no edits: `gate.sh A2.3 receipts/2026-12-02-volt276-loopback-rtl/pw-fix-results.txt`
  reports `FAIL A2.3` with the real 15.6 to 16.7 ms values (4 legacy rows, labelled
  in the output), matching the existing note that gate A2.3 is not reachable on
  that Apple Silicon host.
- Neighbors unchanged: `test_bench_harness.sh` 30/30, `test_studio_cli.sh` 175/175.
  `shellcheck` is clean on both new files.

## Found in review

Review found that A3.2 failed open. `soak.sh` prints `PASS err_start=… delta=0`
from `cmd_check` before xruns are measured, and the gate accepted any `^PASS`
line. A file holding only that line, or a soak cut off after the ERR check,
passed. The gate now requires the final bare `PASS` line (`grep -qx`). My first
fixture had the same mistake as the gate: it used the ERR-check line alone as the
passing input. Three tests cover it (ERR line alone, cut-off soak, a `PASS (text)`
lookalike), and a mixed file now ends in a bare `PASS` so the test proves a FAIL
line still wins. With the old `^PASS` logic put back, exactly those cases fail.

## Found by running on the real receipt

The synthetic fixtures all carried a `| ok |` status column. The committed Volt
receipt predates that column (`#31`), so the first real run read a latency as a
status and reported four spurious violations. Rows without a status column are
now scored on the numbers alone, and the verdict line says how many were legacy.
Tests cover a passing and a failing legacy row.

## NOT CHECKED

No gate verdict here comes from live hardware. A1.2 needs a stock-kernel
cyclictest pass, A2.3 a physical loopback at 64 samples, A3.2 a 10-minute soak.
This change adds the evaluator, not the evidence.

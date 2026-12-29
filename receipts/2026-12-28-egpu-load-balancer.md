# Cross-device eGPU load-balancing scheduler receipt

**Date:** 2026-12-28

**Scope:** scheduler logic and mock-device integration evidence only. No physical eGPU, vendor telemetry poller, inference worker, or `omarchy-cluster` service was used.

## What landed

- `studio-ai/omarchy_studio_ai/egpu_scheduler.py` — deterministic weighted-waterfill scheduler core.
- `studio-ai/omarchy_studio_ai/cli.py` — `omarchy-egpu-scheduler` JSON CLI.
- `studio-ai/README.md` — normalized capacity contract and example.
- `tests/test_egpu_scheduler.py` — CLI integration tests using mock discovery stats plus scheduler edge tests.
- `README.md` repository-layout entry and this receipt.

## Scheduling contract verified here

The scheduler consumes normalized `DeviceStats` (`rated_capacity`, `current_load`, `external`, `healthy`) and divisible `InferenceBatch` work units. With two or more healthy external GPUs:

1. internal and unhealthy devices are excluded;
2. new work is distributed by weighted waterfilling, so devices receiving work finish at level utilization when enough work exists;
3. the default per-device ceiling is 85% of rated capacity;
4. total oversubscription or a device already over the ceiling fails closed with `CapacityError` rather than returning a partial schedule.

The mock integration case starts both eGPUs at 10% utilization with rated capacities 100 and 200 units, queues 180 units of inference work, and finishes both devices at 70% utilization with 60 and 120 units newly assigned. The internal mock GPU receives nothing. The `beta` batch is split across both eGPUs, demonstrating divisible batch distribution.

## Raw validation output

```text
$ python3 tests/test_egpu_scheduler.py
........
----------------------------------------------------------------------
Ran 8 tests in 0.503s

OK

$ python3 -m py_compile studio-ai/omarchy_studio_ai/*.py tests/test_egpu_scheduler.py receipts/2026-12-28-egpu-load-balancer/random_invariant.py
(no output)

$ PYTHONPATH=studio-ai python3 receipts/2026-12-28-egpu-load-balancer/random_invariant.py
random invariant check: 1000/1000 schedules within cap; all work placed

$ git diff --check
(no output)
```

The package also built as a wheel with the system setuptools in no-isolation mode:

```text
$ python3 -m pip wheel --no-deps --no-build-isolation --wheel-dir <temporary-directory> ./studio-ai
Successfully built omarchy-studio-ai
```

The seeded randomized invariant check is committed at
[`2026-12-28-egpu-load-balancer/random_invariant.py`](2026-12-28-egpu-load-balancer/random_invariant.py).
It ran over 1000 generated inventories and queues and checked that all work was
placed and every final device utilization was at or below the default cap.

## Limitations

- This receipt does not claim hardware discovery: vendor/cluster inventory adapters still need to produce the normalized `DeviceStats` contract.
- This receipt does not execute inference; it verifies the placement calculation and CLI integration only.
- Divisible work units are a scheduling-contract requirement. A worker that cannot split a batch must present each independently schedulable request/sequence as its own batch or implement atomic placement separately.

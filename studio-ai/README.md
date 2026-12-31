# Omarchy Studio AI scheduler

`omarchy-studio-ai` contains the deterministic scheduler core for distributing
inference work across multiple external GPUs. It is intentionally independent
of vendor telemetry: an inventory adapter (for example an `omarchy-cluster`
poller) discovers devices and normalizes each device's throughput into work
units per scheduling window. The scheduler consumes that snapshot and returns a
placement plan; it does not submit inference work itself.

## Capacity contract

Each discovered device supplies:

- `device_id` — stable inventory identifier;
- `rated_capacity` — normalized work units the device can complete in one
  scheduling window at 100% utilization;
- `current_load` — already queued work in the same units;
- `external` — `true` for an eGPU, `false` for an internal accelerator;
- `healthy` — `false` removes a discovered device from placement.

The default cap is **85% of rated capacity**. A batch is a divisible set of
independent inference work units, so it may be split at request/sequence
boundaries. If total queued work cannot fit below the cap, the scheduler fails
closed with `CapacityError` instead of returning a partial or over-cap plan.

## CLI

```sh
omarchy-egpu-scheduler --devices devices.json --batches batches.json
```

Example discovery snapshot:

```json
{
  "devices": [
    {"device_id": "egpu-a", "rated_capacity": 100, "current_load": 10},
    {"device_id": "egpu-b", "rated_capacity": 200, "current_load": 20}
  ]
}
```

Example inference queue:

```json
{
  "batches": [
    {"batch_id": "alpha", "work_units": 50},
    {"batch_id": "beta", "work_units": 70},
    {"batch_id": "gamma", "work_units": 60}
  ]
}
```

The output contains per-batch allocations and per-device `final_utilization`
values. In this example both eGPUs finish at 70% utilization, below the 85%
cap, with the 200-unit device receiving twice as much new work as the 100-unit
device.

For development without installing the package:

```sh
PYTHONPATH=studio-ai python3 -m omarchy_studio_ai.cli \
  --devices devices.json --batches batches.json
```

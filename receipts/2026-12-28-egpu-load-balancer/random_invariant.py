#!/usr/bin/env python3
"""Seeded randomized invariant check for the eGPU scheduler receipt.

Run from the repository root:

    PYTHONPATH=studio-ai python3 receipts/2026-12-28-egpu-load-balancer/random_invariant.py
"""

import random

from omarchy_studio_ai.egpu_scheduler import (
    CapacityError,
    DeviceStats,
    EgpuLoadBalancer,
    InferenceBatch,
)

random.seed(1)

for case in range(1000):
    device_count = random.randint(2, 6)
    devices = []
    for index in range(device_count):
        capacity = random.uniform(20, 300)
        current = random.uniform(0, capacity * 0.85)
        devices.append(DeviceStats(f"d{index}", capacity, current))

    free = sum(device.rated_capacity * 0.85 - device.current_load for device in devices)
    total = random.uniform(0, free)
    cuts = sorted(random.uniform(0, total) for _ in range(random.randint(0, 8)))
    values = []
    previous = 0.0
    for cut in [*cuts, total]:
        if cut - previous > 1e-6:
            values.append(cut - previous)
        previous = cut
    batches = [InferenceBatch(f"b{index}", value) for index, value in enumerate(values)]

    try:
        schedule = EgpuLoadBalancer().schedule(devices, batches)
    except CapacityError as exc:
        raise SystemExit(f"unexpected capacity failure case={case}: {exc}") from exc

    for device in schedule.devices:
        if device.final_utilization > 0.85 + 1e-8:
            raise SystemExit(f"cap violation case={case}: {device}")
    placed = sum(allocation.work_units for allocation in schedule.allocations)
    if abs(placed - total) > 1e-5:
        raise SystemExit(f"sum mismatch case={case}: {placed} != {total}")

print("random invariant check: 1000/1000 schedules within cap; all work placed")

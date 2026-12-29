"""Cross-device eGPU inference-batch load balancing.

The scheduler works in normalized *work units per scheduling window*.  A device
adapter (for example an omarchy-cluster inventory poller) is responsible for
turning vendor telemetry into that normalized unit.  Once the inventory and the
queued inference batches use the same unit, this module makes the placement
decision without vendor-specific assumptions.

Batches are treated as divisible collections of independent inference work:
they may be split at request/sequence boundaries.  Splitting is what lets the
scheduler enforce two invariants at once:

* no healthy external GPU is scheduled above ``utilization_cap`` of its rated
  capacity (0.85 by default), and
* devices receiving work finish the window at the same utilization whenever
  enough work exists to level them.

The calculation is deterministic and side-effect free.  It returns a schedule;
it does not submit work to a device.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

DEFAULT_UTILIZATION_CAP = 0.85
_EPS = 1e-9


class SchedulerError(ValueError):
    """Base class for invalid scheduler input or impossible placement."""


class DiscoveryError(SchedulerError):
    """Raised when fewer than two usable external GPUs are present."""


class CapacityError(SchedulerError):
    """Raised when the queued work cannot fit inside the configured cap."""


def _finite_nonnegative(value: float, name: str) -> float:
    if isinstance(value, bool):
        raise SchedulerError(f"{name} must be a number, not a boolean")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise SchedulerError(f"{name} must be a number") from exc
    if not math.isfinite(number) or number < 0:
        raise SchedulerError(f"{name} must be finite and non-negative")
    return number


@dataclass(frozen=True)
class DeviceStats:
    """Normalized capacity state for one discovered GPU.

    ``rated_capacity`` and ``current_load`` must use the same normalized work
    unit.  ``external`` distinguishes eGPUs from internal accelerators, and
    ``healthy`` lets a discovery adapter remove a device that is present but
    offline, wedged, or otherwise ineligible for new inference work.
    """

    device_id: str
    rated_capacity: float
    current_load: float = 0.0
    external: bool = True
    healthy: bool = True

    def __post_init__(self) -> None:
        if not isinstance(self.device_id, str) or not self.device_id.strip():
            raise SchedulerError("device_id must be a non-empty string")
        object.__setattr__(self, "device_id", self.device_id.strip())
        object.__setattr__(self, "rated_capacity", _finite_nonnegative(self.rated_capacity, "rated_capacity"))
        object.__setattr__(self, "current_load", _finite_nonnegative(self.current_load, "current_load"))
        if self.rated_capacity <= 0:
            raise SchedulerError(f"{self.device_id}: rated_capacity must be greater than zero")
        if not isinstance(self.external, bool):
            raise SchedulerError(f"{self.device_id}: external must be a boolean")
        if not isinstance(self.healthy, bool):
            raise SchedulerError(f"{self.device_id}: healthy must be a boolean")

    def capacity_limit(self, utilization_cap: float = DEFAULT_UTILIZATION_CAP) -> float:
        return self.rated_capacity * utilization_cap

    @property
    def utilization(self) -> float:
        return self.current_load / self.rated_capacity


@dataclass(frozen=True)
class InferenceBatch:
    """A divisible inference batch expressed in normalized work units."""

    batch_id: str
    work_units: float

    def __post_init__(self) -> None:
        if not isinstance(self.batch_id, str) or not self.batch_id.strip():
            raise SchedulerError("batch_id must be a non-empty string")
        object.__setattr__(self, "batch_id", self.batch_id.strip())
        object.__setattr__(self, "work_units", _finite_nonnegative(self.work_units, "work_units"))
        if self.work_units <= 0:
            raise SchedulerError(f"{self.batch_id}: work_units must be greater than zero")


@dataclass(frozen=True)
class BatchAllocation:
    batch_id: str
    device_id: str
    work_units: float
    final_device_utilization: float

    def as_dict(self) -> dict[str, Any]:
        return {
            "batch_id": self.batch_id,
            "device_id": self.device_id,
            "work_units": self.work_units,
            "final_device_utilization": self.final_device_utilization,
        }


@dataclass(frozen=True)
class DeviceSchedule:
    device_id: str
    rated_capacity: float
    current_load: float
    assigned_load: float
    final_load: float
    capacity_limit: float

    @property
    def final_utilization(self) -> float:
        return self.final_load / self.rated_capacity

    def as_dict(self) -> dict[str, Any]:
        return {
            "device_id": self.device_id,
            "rated_capacity": self.rated_capacity,
            "current_load": self.current_load,
            "assigned_load": self.assigned_load,
            "final_load": self.final_load,
            "capacity_limit": self.capacity_limit,
            "final_utilization": self.final_utilization,
        }


@dataclass(frozen=True)
class Schedule:
    utilization_cap: float
    allocations: tuple[BatchAllocation, ...]
    devices: tuple[DeviceSchedule, ...]

    def as_dict(self) -> dict[str, Any]:
        return {
            "utilization_cap": self.utilization_cap,
            "allocations": [allocation.as_dict() for allocation in self.allocations],
            "devices": {device.device_id: device.as_dict() for device in self.devices},
        }


def _require_unique(ids: Iterable[str], noun: str) -> None:
    seen: set[str] = set()
    duplicates: set[str] = set()
    for item_id in ids:
        if item_id in seen:
            duplicates.add(item_id)
        seen.add(item_id)
    if duplicates:
        names = ", ".join(sorted(duplicates))
        raise SchedulerError(f"duplicate {noun} id(s): {names}")


def discover_devices(inventory: Iterable[DeviceStats]) -> tuple[DeviceStats, ...]:
    """Return the healthy external GPUs from a normalized inventory snapshot."""

    devices = tuple(inventory)
    _require_unique((device.device_id for device in devices), "device")
    return tuple(device for device in devices if device.external and device.healthy)


class EgpuLoadBalancer:
    """Deterministic weighted-waterfilling scheduler for discovered eGPUs."""

    def __init__(self, utilization_cap: float = DEFAULT_UTILIZATION_CAP) -> None:
        cap = _finite_nonnegative(utilization_cap, "utilization_cap")
        if cap <= 0 or cap > 1:
            raise SchedulerError("utilization_cap must be greater than zero and at most one")
        self.utilization_cap = cap

    def schedule(
        self,
        devices: Iterable[DeviceStats],
        batches: Iterable[InferenceBatch],
    ) -> Schedule:
        """Return a capacity-capped, utilization-balanced schedule.

        The method raises ``CapacityError`` rather than returning a partial
        schedule when the queued work cannot fit.  A device already above the
        cap is rejected because the scheduler cannot truthfully report a final
        state inside the cap.
        """

        eligible = discover_devices(devices)
        batch_list = tuple(batches)
        _require_unique((batch.batch_id for batch in batch_list), "batch")

        if len(eligible) < 2:
            raise DiscoveryError("cross-device eGPU scheduling requires at least two healthy external devices")

        overloaded = [
            device.device_id
            for device in eligible
            if device.current_load > device.capacity_limit(self.utilization_cap) + _EPS
        ]
        if overloaded:
            names = ", ".join(sorted(overloaded))
            raise CapacityError(
                f"device(s) already exceed the {self.utilization_cap:.0%} capacity cap before scheduling: {names}"
            )

        total_work = sum(batch.work_units for batch in batch_list)
        total_free = sum(
            device.capacity_limit(self.utilization_cap) - device.current_load
            for device in eligible
        )
        if total_work > total_free + _EPS:
            raise CapacityError(
                f"queued inference work ({total_work:g} units) exceeds free capped capacity "
                f"({total_free:g} units) across {len(eligible)} eGPUs"
            )

        additions = {device.device_id: 0.0 for device in eligible}
        if total_work > 0:
            additions = self._waterfill(eligible, total_work)

        summaries = tuple(
            DeviceSchedule(
                device_id=device.device_id,
                rated_capacity=device.rated_capacity,
                current_load=device.current_load,
                assigned_load=additions[device.device_id],
                final_load=device.current_load + additions[device.device_id],
                capacity_limit=device.capacity_limit(self.utilization_cap),
            )
            for device in sorted(eligible, key=lambda item: item.device_id)
        )
        final_utilization = {device.device_id: device.final_utilization for device in summaries}
        allocations = self._allocate_batches(batch_list, additions, final_utilization)
        return Schedule(self.utilization_cap, allocations, summaries)

    def _waterfill(self, devices: tuple[DeviceStats, ...], total_work: float) -> dict[str, float]:
        """Divide ``total_work`` so recipients finish at level utilization.

        Devices start at potentially different utilization.  The lowest-loaded
        devices receive work until they catch up with the next device, after
        which the widened group is raised together.  Capacity is weighted by
        each device's rated capacity, so a larger eGPU receives a proportionally
        larger share at the same utilization.
        """

        states = [
            {
                "device": device,
                "added": 0.0,
                "free": device.capacity_limit(self.utilization_cap) - device.current_load,
            }
            for device in devices
        ]

        def utilization(state: dict[str, Any]) -> float:
            device = state["device"]
            return (device.current_load + state["added"]) / device.rated_capacity

        remaining = float(total_work)
        while remaining > _EPS:
            available = [state for state in states if state["added"] < state["free"] - _EPS]
            if not available:
                raise CapacityError("internal waterfill error: no capped capacity remains")

            lowest = min(utilization(state) for state in available)
            group = [state for state in available if utilization(state) <= lowest + _EPS]
            higher = [utilization(state) for state in available if utilization(state) > lowest + _EPS]
            next_level = min([self.utilization_cap, *higher])
            group_weight = sum(state["device"].rated_capacity for state in group)
            needed = max(0.0, next_level - lowest) * group_weight

            if needed <= _EPS or remaining <= needed + _EPS:
                delta_utilization = remaining / group_weight
                for state in group:
                    state["added"] += state["device"].rated_capacity * delta_utilization
                remaining = 0.0
            else:
                for state in group:
                    state["added"] += state["device"].rated_capacity * (next_level - lowest)
                remaining -= needed

        return {state["device"].device_id: state["added"] for state in states}

    @staticmethod
    def _allocate_batches(
        batches: tuple[InferenceBatch, ...],
        additions: Mapping[str, float],
        final_utilization: Mapping[str, float],
    ) -> tuple[BatchAllocation, ...]:
        """Attribute the divisible waterfilled load to input batch IDs."""

        allocations: list[BatchAllocation] = []
        batch_remaining = [batch.work_units for batch in batches]
        batch_index = 0

        for device_id in sorted(additions):
            device_remaining = additions[device_id]
            while device_remaining > _EPS and batch_index < len(batches):
                take = min(batch_remaining[batch_index], device_remaining)
                if take > _EPS:
                    allocations.append(
                        BatchAllocation(
                            batch_id=batches[batch_index].batch_id,
                            device_id=device_id,
                            work_units=take,
                            final_device_utilization=final_utilization[device_id],
                        )
                    )
                    device_remaining -= take
                    batch_remaining[batch_index] -= take
                if batch_remaining[batch_index] <= _EPS:
                    batch_index += 1
                elif take <= _EPS:
                    break

        unallocated = sum(batch_remaining[batch_index:]) if batch_index < len(batches) else 0.0
        if unallocated > 1e-7:
            raise CapacityError(f"internal allocation error: {unallocated:g} work units were not placed")
        return tuple(allocations)


def device_from_mapping(raw: Mapping[str, Any]) -> DeviceStats:
    """Build ``DeviceStats`` from a discovery JSON object."""

    if not isinstance(raw, Mapping):
        raise SchedulerError("each device entry must be an object")
    try:
        return DeviceStats(
            device_id=raw["device_id"],
            rated_capacity=raw["rated_capacity"],
            current_load=raw.get("current_load", 0.0),
            external=raw.get("external", True),
            healthy=raw.get("healthy", True),
        )
    except KeyError as exc:
        raise SchedulerError(f"device entry is missing required field {exc.args[0]!r}") from exc


def batch_from_mapping(raw: Mapping[str, Any]) -> InferenceBatch:
    """Build ``InferenceBatch`` from a queue JSON object."""

    if not isinstance(raw, Mapping):
        raise SchedulerError("each batch entry must be an object")
    try:
        return InferenceBatch(batch_id=raw["batch_id"], work_units=raw["work_units"])
    except KeyError as exc:
        raise SchedulerError(f"batch entry is missing required field {exc.args[0]!r}") from exc


def parse_device_payload(payload: Any) -> tuple[DeviceStats, ...]:
    """Parse either a device array or an object with a ``devices`` array."""

    entries = payload.get("devices") if isinstance(payload, Mapping) else payload
    if not isinstance(entries, list):
        raise SchedulerError("device payload must be an array or an object containing a devices array")
    return tuple(device_from_mapping(entry) for entry in entries)


def parse_batch_payload(payload: Any) -> tuple[InferenceBatch, ...]:
    """Parse either a batch array or an object with a ``batches`` array."""

    entries = payload.get("batches") if isinstance(payload, Mapping) else payload
    if not isinstance(entries, list):
        raise SchedulerError("batch payload must be an array or an object containing a batches array")
    return tuple(batch_from_mapping(entry) for entry in entries)

"""JSON command-line interface for the cross-device eGPU scheduler."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from .egpu_scheduler import (
    DEFAULT_UTILIZATION_CAP,
    EgpuLoadBalancer,
    SchedulerError,
    parse_batch_payload,
    parse_device_payload,
)


def _read_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="omarchy-egpu-scheduler",
        description=(
            "Balance divisible inference batches across two or more healthy eGPUs "
            "without scheduling any device above the utilization cap."
        ),
    )
    parser.add_argument(
        "--devices",
        required=True,
        type=Path,
        metavar="JSON",
        help="discovery snapshot: array of device objects or {'devices': [...]}"
    )
    parser.add_argument(
        "--batches",
        required=True,
        type=Path,
        metavar="JSON",
        help="inference queue: array of batch objects or {'batches': [...]}"
    )
    parser.add_argument(
        "--cap",
        type=float,
        default=DEFAULT_UTILIZATION_CAP,
        metavar="FRACTION",
        help="per-device utilization cap (default %(default)s)",
    )
    args = parser.parse_args(argv)

    try:
        devices = parse_device_payload(_read_json(args.devices))
        batches = parse_batch_payload(_read_json(args.batches))
        schedule = EgpuLoadBalancer(utilization_cap=args.cap).schedule(devices, batches)
    except (OSError, json.JSONDecodeError, SchedulerError) as exc:
        print(f"omarchy-egpu-scheduler: {exc}", file=sys.stderr)
        return 1

    json.dump(schedule.as_dict(), sys.stdout, indent=2, sort_keys=True)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())

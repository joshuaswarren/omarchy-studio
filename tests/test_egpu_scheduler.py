"""Integration tests for the cross-device eGPU inference scheduler.

The primary test exercises the installed-module CLI path end to end with mock
device discovery stats.  It verifies both halves of the scheduling contract:
two discovered eGPUs share the inference queue in balanced utilization order,
and neither device is scheduled beyond 85% of its rated capacity.

Run: python3 tests/test_egpu_scheduler.py
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGE_ROOT = ROOT / "studio-ai"
sys.path.insert(0, str(PACKAGE_ROOT))

from omarchy_studio_ai.egpu_scheduler import (
    CapacityError,
    DeviceStats,
    EgpuLoadBalancer,
    InferenceBatch,
)


class EgpuSchedulerCliIntegrationTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.workdir = Path(self.tmp.name)

    def write_json(self, name: str, payload: object) -> Path:
        path = self.workdir / name
        path.write_text(json.dumps(payload), encoding="utf-8")
        return path

    def run_cli(self, devices: object, batches: object) -> subprocess.CompletedProcess[str]:
        devices_path = self.write_json("devices.json", devices)
        batches_path = self.write_json("batches.json", batches)
        env = os.environ.copy()
        env["PYTHONPATH"] = str(PACKAGE_ROOT) + os.pathsep + env.get("PYTHONPATH", "")
        return subprocess.run(
            [
                sys.executable,
                "-m",
                "omarchy_studio_ai.cli",
                "--devices",
                str(devices_path),
                "--batches",
                str(batches_path),
            ],
            text=True,
            capture_output=True,
            env=env,
            check=False,
        )

    @staticmethod
    def mock_discovery_snapshot() -> dict[str, object]:
        return {
            "devices": [
                {
                    "device_id": "egpu-a",
                    "rated_capacity": 100,
                    "current_load": 10,
                    "external": True,
                    "healthy": True,
                },
                {
                    "device_id": "egpu-b",
                    "rated_capacity": 200,
                    "current_load": 20,
                    "external": True,
                    "healthy": True,
                },
                {
                    "device_id": "internal-gpu",
                    "rated_capacity": 500,
                    "current_load": 0,
                    "external": False,
                    "healthy": True,
                },
            ]
        }

    @staticmethod
    def mock_inference_queue() -> dict[str, object]:
        return {
            "batches": [
                {"batch_id": "alpha", "work_units": 50},
                {"batch_id": "beta", "work_units": 70},
                {"batch_id": "gamma", "work_units": 60},
            ]
        }

    def test_mock_two_egpu_inventory_is_balanced_below_85_percent_cap(self) -> None:
        result = self.run_cli(self.mock_discovery_snapshot(), self.mock_inference_queue())
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)

        self.assertEqual(report["utilization_cap"], 0.85)
        self.assertEqual(set(report["devices"]), {"egpu-a", "egpu-b"})
        self.assertNotIn("internal-gpu", report["devices"])

        egpu_a = report["devices"]["egpu-a"]
        egpu_b = report["devices"]["egpu-b"]
        for device in (egpu_a, egpu_b):
            self.assertLessEqual(device["final_load"], device["capacity_limit"] + 1e-9)
            self.assertLessEqual(device["final_utilization"], 0.85 + 1e-9)

        # Both devices start at 10% utilization.  The 180 units of new work
        # level them at 70%; the 200-unit eGPU carries twice the new load of
        # the 100-unit eGPU.
        self.assertAlmostEqual(egpu_a["final_utilization"], 0.70, places=9)
        self.assertAlmostEqual(egpu_b["final_utilization"], 0.70, places=9)
        self.assertAlmostEqual(egpu_a["assigned_load"], 60.0, places=9)
        self.assertAlmostEqual(egpu_b["assigned_load"], 120.0, places=9)

        used_devices = {allocation["device_id"] for allocation in report["allocations"]}
        self.assertEqual(used_devices, {"egpu-a", "egpu-b"})
        beta_devices = {
            allocation["device_id"]
            for allocation in report["allocations"]
            if allocation["batch_id"] == "beta"
        }
        self.assertEqual(beta_devices, {"egpu-a", "egpu-b"})

    def test_cli_fails_closed_when_mock_work_exceeds_the_85_percent_cap(self) -> None:
        batches = {"batches": [{"batch_id": "too-large", "work_units": 226}]}
        result = self.run_cli(self.mock_discovery_snapshot(), batches)
        self.assertEqual(result.returncode, 1)
        self.assertIn("exceeds free capped capacity", result.stderr)
        self.assertEqual(result.stdout, "")

    def test_cli_requires_two_healthy_external_devices(self) -> None:
        discovery = self.mock_discovery_snapshot()
        discovery["devices"] = discovery["devices"][:1]
        result = self.run_cli(discovery, self.mock_inference_queue())
        self.assertEqual(result.returncode, 1)
        self.assertIn("requires at least two healthy external devices", result.stderr)

    def test_cli_rejects_string_boolean_device_flags(self) -> None:
        discovery = self.mock_discovery_snapshot()
        discovery["devices"][0]["external"] = "false"
        result = self.run_cli(discovery, self.mock_inference_queue())
        self.assertEqual(result.returncode, 1)
        self.assertIn("external must be a boolean", result.stderr)

    def test_unhealthy_devices_are_not_scheduled(self) -> None:
        discovery = self.mock_discovery_snapshot()
        discovery["devices"][1]["healthy"] = False
        discovery["devices"].append(
            {
                "device_id": "egpu-c",
                "rated_capacity": 200,
                "current_load": 0,
                "external": True,
                "healthy": True,
            }
        )
        result = self.run_cli(discovery, self.mock_inference_queue())
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(set(report["devices"]), {"egpu-a", "egpu-c"})
        self.assertNotIn("egpu-b", report["devices"])


class EgpuLoadBalancerTest(unittest.TestCase):
    def test_lower_loaded_device_catches_up_before_both_devices_rise_together(self) -> None:
        devices = [
            DeviceStats("egpu-a", rated_capacity=100, current_load=0),
            DeviceStats("egpu-b", rated_capacity=100, current_load=40),
        ]
        schedule = EgpuLoadBalancer().schedule(devices, [InferenceBatch("catch-up", 40)])
        summary = {device.device_id: device for device in schedule.devices}
        self.assertAlmostEqual(summary["egpu-a"].assigned_load, 40.0, places=9)
        self.assertAlmostEqual(summary["egpu-b"].assigned_load, 0.0, places=9)
        self.assertAlmostEqual(summary["egpu-a"].final_utilization, 0.4, places=9)
        self.assertAlmostEqual(summary["egpu-b"].final_utilization, 0.4, places=9)

    def test_preexisting_over_cap_load_is_rejected(self) -> None:
        devices = [
            DeviceStats("egpu-a", rated_capacity=100, current_load=90),
            DeviceStats("egpu-b", rated_capacity=100, current_load=0),
        ]
        with self.assertRaisesRegex(CapacityError, "already exceed"):
            EgpuLoadBalancer().schedule(devices, [InferenceBatch("batch", 1)])

    def test_exactly_full_capped_capacity_is_accepted_without_crossing_the_cap(self) -> None:
        devices = [
            DeviceStats("egpu-a", rated_capacity=100, current_load=0),
            DeviceStats("egpu-b", rated_capacity=100, current_load=0),
        ]
        schedule = EgpuLoadBalancer().schedule(devices, [InferenceBatch("full", 170)])
        for device in schedule.devices:
            self.assertAlmostEqual(device.final_load, 85.0, places=9)
            self.assertLessEqual(device.final_utilization, 0.85 + 1e-9)


if __name__ == "__main__":
    unittest.main()

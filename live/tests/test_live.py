"""Tests for omarchy_studio_live -- fake sysfs + fake pw-metadata runner.

Run with pytest (`python -m pytest`) or directly (`python tests/test_live.py`).
"""

import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from omarchy_studio_live.live import (  # noqa: E402
    LiveError,
    LiveMode,
    State,
    read_settings,
)


def make_runner(values, calls):
    def run(argv):
        calls.append(list(argv))
        if argv == ["-n", "settings"]:
            lines = ['Found "settings" metadata 32']
            for k, v in values.items():
                lines.append(f"update: id:0 key:'{k}' value:'{v}' type:''")
            return "\n".join(lines)
        if argv[:2] == ["-n", "settings"] and len(argv) == 5:
            values[argv[3]] = argv[4]
            return ""
        raise AssertionError(f"unexpected argv: {argv}")

    return run


def make_sysfs(root, cpus=("cpu0", "cpu1"), governor="schedutil"):
    base = os.path.join(root, "sys/devices/system/cpu")
    for cpu in cpus:
        d = os.path.join(base, cpu, "cpufreq")
        os.makedirs(d)
        with open(os.path.join(d, "scaling_governor"), "w") as f:
            f.write(governor + "\n")
    return os.path.join(base, "cpu[0-9]*/cpufreq/scaling_governor")


def read_governors(root):
    import glob

    out = {}
    for p in glob.glob(
        os.path.join(root, "sys/devices/system/cpu/cpu*/cpufreq/scaling_governor")
    ):
        cpu = p.split("/")[-3]
        with open(p) as f:
            out[cpu] = f.read().strip()
    return out


def make_mode(root, values=None, calls=None):
    values = values if values is not None else {"clock.force-quantum": "0"}
    calls = calls if calls is not None else []
    return (
        LiveMode(
            state_path=os.path.join(root, "state.json"),
            cpu_glob=make_sysfs(root),
            run=make_runner(values, calls),
        ),
        values,
        calls,
    )


def assert_raises(exc_type, fn, *args, **kwargs):
    try:
        fn(*args, **kwargs)
    except exc_type:
        return
    raise AssertionError(f"{fn} did not raise {exc_type.__name__}")


def test_read_settings_parses_values():
    calls = []
    values = {"clock.force-quantum": "0", "clock.rate": "48000"}
    got = read_settings(make_runner(values, calls))
    assert got["clock.force-quantum"] == "0"
    assert got["clock.rate"] == "48000"
    assert calls == [["-n", "settings"]]


def test_on_applies_quantum_and_governor():
    with tempfile.TemporaryDirectory() as root:
        mode, values, _ = make_mode(root)
        saved = mode.on()
        assert values["clock.force-quantum"] == "64"
        assert read_governors(root) == {"cpu0": "performance", "cpu1": "performance"}
        assert saved.quantum == "0"
        assert saved.governors == {"cpu0": "schedutil", "cpu1": "schedutil"}
        assert mode.active


def test_off_restores_previous_state():
    with tempfile.TemporaryDirectory() as root:
        mode, values, _ = make_mode(root)
        mode.on()
        mode.off()
        assert values["clock.force-quantum"] == "0"
        assert read_governors(root) == {"cpu0": "schedutil", "cpu1": "schedutil"}
        assert not mode.active


def test_off_restores_prior_custom_quantum():
    with tempfile.TemporaryDirectory() as root:
        mode, values, _ = make_mode(root, values={"clock.force-quantum": "128"})
        mode.on()
        mode.off()
        assert values["clock.force-quantum"] == "128"


def test_on_twice_keeps_original_saved_state():
    with tempfile.TemporaryDirectory() as root:
        mode, values, _ = make_mode(root)
        mode.on()
        mode.on(quantum=32)
        assert values["clock.force-quantum"] == "32"
        mode.off()
        assert values["clock.force-quantum"] == "0"
        assert read_governors(root)["cpu0"] == "schedutil"


def test_off_without_state_returns_none():
    with tempfile.TemporaryDirectory() as root:
        mode, _, _ = make_mode(root)
        assert mode.off() is None


def test_on_rejects_nonpositive_quantum():
    with tempfile.TemporaryDirectory() as root:
        mode, _, _ = make_mode(root)
        assert_raises(LiveError, mode.on, quantum=0)
        assert_raises(LiveError, mode.on, quantum=-1)


def test_no_cpufreq_skips_governor():
    with tempfile.TemporaryDirectory() as root:
        calls = []
        values = {"clock.force-quantum": "0"}
        mode = LiveMode(
            state_path=os.path.join(root, "state.json"),
            cpu_glob=os.path.join(root, "nope/cpu*/cpufreq/scaling_governor"),
            run=make_runner(values, calls),
        )
        saved = mode.on()
        assert values["clock.force-quantum"] == "64"
        assert saved.governors == {}


def test_on_failure_keeps_snapshot_for_restore():
    # pw-metadata write fails after governors were already flipped —
    # the snapshot must still exist so off() can undo the partial apply.
    with tempfile.TemporaryDirectory() as root:
        calls = []
        values = {"clock.force-quantum": "0"}

        def flaky_run(argv):
            calls.append(list(argv))
            if argv == ["-n", "settings"]:
                return make_runner(values, calls)(argv)
            raise LiveError("pw-metadata write failed")

        mode = LiveMode(
            state_path=os.path.join(root, "state.json"),
            cpu_glob=make_sysfs(root),
            run=flaky_run,
        )
        assert_raises(LiveError, mode.on)
        assert mode.active  # snapshot kept
        assert read_governors(root)["cpu0"] == "performance"  # partial apply happened
        saved = State.from_json(open(os.path.join(root, "state.json")).read())
        assert saved.quantum == "0"
        assert saved.governors["cpu0"] == "schedutil"
        # off() with a healthy runner restores everything
        mode.run = make_runner(values, calls)
        mode.off()
        assert read_governors(root)["cpu0"] == "schedutil"
        assert not mode.active


def test_off_partial_failure_keeps_state_file():
    # A governor restore fails (cpu vanished); the snapshot must survive
    # so a later off() can retry instead of losing the pre-live state.
    with tempfile.TemporaryDirectory() as root:
        mode, values, _ = make_mode(root)
        mode.on()
        # Corrupt the snapshot to reference a cpu that does not exist.
        state_file = os.path.join(root, "state.json")
        saved = State.from_json(open(state_file).read())
        saved.governors["cpu99"] = "powersave"
        open(state_file, "w").write(saved.to_json())
        assert_raises(LiveError, mode.off)
        assert mode.active  # snapshot kept for retry
        assert values["clock.force-quantum"] == "0"  # quantum leg still restored
        assert read_governors(root)["cpu0"] == "schedutil"
        # Remove the bad entry and off() completes.
        saved.governors.pop("cpu99")
        open(state_file, "w").write(saved.to_json())
        mode.off()
        assert not mode.active


def test_state_json_roundtrip():
    s = State(quantum="96", governors={"cpu0": "powersave"})
    s2 = State.from_json(s.to_json())
    assert s2.quantum == "96"
    assert s2.governors == {"cpu0": "powersave"}


def test_current_reports_settings():
    with tempfile.TemporaryDirectory() as root:
        mode, values, _ = make_mode(root, values={"clock.force-quantum": "64"})
        cur = mode.current()
        assert cur["force_quantum"] == "64"
        assert cur["governors"] == {"cpu0": "schedutil", "cpu1": "schedutil"}
        assert cur["active"] is False


def test_cli_rejects_bad_quantum():
    import subprocess

    r = subprocess.run(
        [sys.executable, "-m", "omarchy_studio_live.cli", "on", "--quantum", "0"],
        cwd=os.path.join(os.path.dirname(__file__), ".."),
        capture_output=True,
        text=True,
    )
    assert r.returncode != 0 and "quantum" in r.stderr.lower()


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("PASS", name)

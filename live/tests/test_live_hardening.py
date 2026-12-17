"""Failure paths and the command line of omarchy_studio_live.

test_live.py covers the happy path against a fake sysfs and a fake pw-metadata.
These tests cover what a real machine does that the fakes do not: pw-metadata or
sudo missing or hung, a state file that is damaged or hand-edited (it decides what
`off` writes, as root through `sudo tee`), a write that fails half way, and the
output and exit codes of the `omarchy-studio-live` command. Nothing touches real
sysfs, PipeWire, or sudo.
"""
import json
import os
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from omarchy_studio_live import cli, live  # noqa: E402
from omarchy_studio_live.live import LiveError, LiveMode, State  # noqa: E402


def runner(values, calls=None):
    calls = calls if calls is not None else []

    def run(argv):
        calls.append(list(argv))
        if argv == ["-n", "settings"]:
            lines = ['Found "settings" metadata 32']
            lines += [f"update: id:0 key:'{k}' value:'{v}' type:''" for k, v in values.items()]
            return "\n".join(lines)
        values[argv[3]] = argv[4]
        return ""

    return run


def sysfs(tmp_path, cpus=("cpu0", "cpu1"), governor="schedutil"):
    base = tmp_path / "sys/devices/system/cpu"
    for cpu in cpus:
        (base / cpu / "cpufreq").mkdir(parents=True)
        (base / cpu / "cpufreq" / "scaling_governor").write_text(governor + "\n")
    return str(base / "cpu[0-9]*/cpufreq/scaling_governor")


def governors(tmp_path):
    base = tmp_path / "sys/devices/system/cpu"
    return {p.parent.parent.name: p.read_text().strip()
            for p in sorted(base.glob("cpu*/cpufreq/scaling_governor"))}


def make(tmp_path, values=None, calls=None):
    values = values if values is not None else {"clock.force-quantum": "0"}
    mode = LiveMode(state_path=tmp_path / "run" / "state.json", cpu_glob=sysfs(tmp_path),
                    run=runner(values, calls))
    return mode, values


# -- pw-metadata and sudo as real processes --------------------------------------- #

def test_a_missing_pw_metadata_is_a_live_error_not_a_crash(monkeypatch):
    def gone(*a, **k):
        raise FileNotFoundError(2, "No such file or directory", "pw-metadata")

    monkeypatch.setattr(live.subprocess, "run", gone)
    with pytest.raises(LiveError, match="pw-metadata"):
        live.read_settings()


def test_a_hung_pw_metadata_is_a_live_error(monkeypatch):
    def hung(argv, **k):
        raise subprocess.TimeoutExpired(argv, k.get("timeout", 10))

    monkeypatch.setattr(live.subprocess, "run", hung)
    with pytest.raises(LiveError, match="timed out"):
        live.read_settings()


def test_a_failing_pw_metadata_reports_its_stderr(monkeypatch):
    monkeypatch.setattr(live.subprocess, "run", lambda argv, **k: subprocess.CompletedProcess(
        argv, 1, "", "Can't connect to PipeWire\n"))
    with pytest.raises(LiveError, match="Can't connect to PipeWire"):
        live.set_force_quantum(64)


def test_pw_metadata_is_called_with_a_timeout_and_the_settings_argv(monkeypatch):
    seen = {}

    def fake(argv, **k):
        seen.update(argv=argv, timeout=k.get("timeout"))
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(live.subprocess, "run", fake)
    live.set_force_quantum(32)
    assert seen["argv"] == ["pw-metadata", "-n", "settings", "0", "clock.force-quantum", "32"]
    assert seen["timeout"]


@pytest.mark.parametrize("failure", [FileNotFoundError("sudo"),
                                     subprocess.TimeoutExpired(["sudo"], 10)])
def test_sudo_that_is_missing_or_hung_counts_as_a_failed_write(monkeypatch, failure):
    def broken(*a, **k):
        raise failure

    monkeypatch.setattr(live.subprocess, "run", broken)
    assert live._sudo_tee(live.Path("/sys/x"), "performance") != 0


# -- the sudo fallback for governor writes -------------------------------------------- #

class Denied:
    """Make writes to scaling_governor fail with PermissionError, like a normal user."""

    def __init__(self, monkeypatch):
        real = live.Path.write_text

        def write_text(path, data, *a, **k):
            if path.name == "scaling_governor":
                raise PermissionError(13, "denied", str(path))
            return real(path, data, *a, **k)

        monkeypatch.setattr(live.Path, "write_text", write_text)


def test_a_denied_governor_write_goes_through_sudo_tee(monkeypatch, tmp_path):
    paths = live.governor_paths(sysfs(tmp_path))
    Denied(monkeypatch)
    sent = []
    monkeypatch.setattr(live, "_sudo_tee", lambda path, value: sent.append((path.parent.parent.name, value)) or 0)
    written = live.write_governors("performance", paths)
    assert sent == [("cpu0", "performance"), ("cpu1", "performance")]
    assert written == ["cpu0", "cpu1"]


def test_a_failed_sudo_write_is_a_live_error_that_names_the_file(monkeypatch, tmp_path):
    paths = live.governor_paths(sysfs(tmp_path))
    Denied(monkeypatch)
    monkeypatch.setattr(live, "_sudo_tee", lambda path, value: 1)
    with pytest.raises(LiveError, match="cpu0.*sudo -n"):
        live.write_governors("performance", paths)


def test_sudo_tee_runs_non_interactively_with_the_value_on_stdin(monkeypatch):
    seen = {}

    def fake(argv, **k):
        seen.update(argv=argv, input=k.get("input"))
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(live.subprocess, "run", fake)
    assert live._sudo_tee(live.Path("/sys/devices/system/cpu/cpu0/cpufreq/scaling_governor"), "powersave") == 0
    assert seen["argv"] == ["sudo", "-n", "tee", "/sys/devices/system/cpu/cpu0/cpufreq/scaling_governor"]
    assert seen["input"] == "powersave"


def test_off_restores_through_sudo_and_reports_a_cpu_that_still_fails(monkeypatch, tmp_path):
    mode, _ = make(tmp_path)
    mode.on()
    Denied(monkeypatch)
    results = iter([0, 1])
    monkeypatch.setattr(live, "_sudo_tee", lambda path, value: next(results))
    with pytest.raises(LiveError, match="cpu1: permission denied"):
        mode.off()
    assert mode.state_path.exists(), "a partial restore keeps the snapshot for a retry"


# -- a damaged or edited state file --------------------------------------------------------- #

BAD_STATES = [
    "", "{", "not json", "[]", "null", "42", '"text"',
    '{"quantum": 64, "governors": {}}',                       # quantum must be text or null
    '{"quantum": "abc", "governors": {}}',
    '{"quantum": null, "governors": []}',
    '{"quantum": null, "governors": {"cpu0": 5}}',
    '{"quantum": null, "governors": {"../x": "performance"}}',  # path escape
    '{"quantum": null, "governors": {"cpu0/../../x": "performance"}}',
    '{"quantum": null, "governors": {"policy0": "performance"}}',
    '{"quantum": null, "governors": {"cpu0": "performance\\nx"}}',
    '{"quantum": null, "governors": {"cpu0": ""}}',
    '{"quantum": null, "governors": {"cpu0": "a b"}}',
]


@pytest.mark.parametrize("text", BAD_STATES)
def test_a_damaged_state_file_is_a_live_error_for_on_and_off(tmp_path, text):
    mode, values = make(tmp_path)
    mode.state_path.parent.mkdir(parents=True)
    mode.state_path.write_text(text)
    with pytest.raises(LiveError, match="state") as err:
        mode.off()
    assert str(mode.state_path) in str(err.value)
    with pytest.raises(LiveError, match="state"):
        mode.on()
    assert governors(tmp_path) == {"cpu0": "schedutil", "cpu1": "schedutil"}
    assert values == {"clock.force-quantum": "0"}
    assert mode.state_path.read_text() == text, "the damaged file is left for the user to inspect"


def test_a_state_file_with_a_path_escape_writes_nothing_outside_sysfs(tmp_path):
    mode, _ = make(tmp_path)
    victim = tmp_path / "sys/devices/system/evil/cpufreq"
    victim.mkdir(parents=True)
    (victim / "scaling_governor").write_text("untouched\n")
    mode.state_path.parent.mkdir(parents=True)
    mode.state_path.write_text(json.dumps({"quantum": None, "governors": {"../evil": "performance"}}))
    with pytest.raises(LiveError):
        mode.off()
    assert (victim / "scaling_governor").read_text() == "untouched\n"


@pytest.mark.parametrize("good", [
    {"quantum": None, "governors": {}},
    {"quantum": "0", "governors": {"cpu0": "schedutil"}},
    {"quantum": "128", "governors": {"cpu0": "powersave", "cpu12": "conservative", "cpu3": "amd-pstate"}},
    {"quantum": "64", "governors": {"cpu0": "ondemand_x"}},
])
def test_a_state_file_the_tool_itself_writes_loads(good):
    s = State.from_json(json.dumps(good))
    assert s.quantum == good["quantum"] and s.governors == good["governors"]


def test_state_without_optional_keys_loads_with_defaults():
    s = State.from_json("{}")
    assert s.quantum is None and s.governors == {}


def test_an_odd_previous_quantum_is_not_saved_as_state_that_cannot_load_back(tmp_path):
    values = {"clock.force-quantum": "weird"}
    mode, _ = make(tmp_path, values)
    saved = mode.on()
    assert saved.quantum is None
    assert mode.off().quantum is None
    assert values["clock.force-quantum"] == "0"


# -- writing the state file --------------------------------------------------------------------- #

def test_the_state_file_is_replaced_atomically_and_cleaned_up_on_failure(monkeypatch, tmp_path):
    mode, _ = make(tmp_path)
    mode.on()
    before = mode.state_path.read_text()

    def explode(src, dst):
        raise OSError("disk went away")

    monkeypatch.setattr(live.os, "replace", explode)
    with pytest.raises(LiveError, match="cannot save"):
        mode.on(quantum=32)
    assert mode.state_path.read_text() == before, "the old snapshot survives a failed write"
    assert sorted(p.name for p in mode.state_path.parent.iterdir()) == ["state.json"]


def test_an_unwritable_state_directory_is_a_live_error_before_anything_changes(tmp_path):
    values = {"clock.force-quantum": "0"}
    blocked = tmp_path / "blocked"
    blocked.write_text("a file where the runtime dir should be")
    mode = LiveMode(state_path=blocked / "state.json", cpu_glob=sysfs(tmp_path), run=runner(values))
    with pytest.raises(LiveError, match="cannot save"):
        mode.on()
    assert governors(tmp_path) == {"cpu0": "schedutil", "cpu1": "schedutil"}
    assert values["clock.force-quantum"] == "0"


def test_default_state_path_follows_xdg_runtime_dir(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    assert live.default_state_path() == tmp_path / "omarchy-studio-live.json"
    monkeypatch.delenv("XDG_RUNTIME_DIR")
    assert live.default_state_path().as_posix() == f"/run/user/{os.getuid()}/omarchy-studio-live.json"


# -- the command line ---------------------------------------------------------------------------- #

@pytest.fixture
def tool(monkeypatch, tmp_path):
    values = {"clock.force-quantum": "0"}
    mode, _ = make(tmp_path, values)
    monkeypatch.setattr(cli, "LiveMode", lambda: mode)
    return mode, values, tmp_path


def test_on_prints_what_it_applied(tool, capsys):
    mode, values, tmp = tool
    assert cli.main(["on"]) == 0
    assert capsys.readouterr().out == (
        "live mode ON: clock.force-quantum=64, governor=performance (2 cpus saved)\n")
    assert values["clock.force-quantum"] == "64" and governors(tmp)["cpu1"] == "performance"


def test_on_takes_a_quantum(tool, capsys):
    _, values, _ = tool
    assert cli.main(["on", "--quantum", "32"]) == 0
    assert "clock.force-quantum=32" in capsys.readouterr().out
    assert values["clock.force-quantum"] == "32"


def test_off_restores_and_says_so(tool, capsys):
    _, values, tmp = tool
    cli.main(["on"])
    capsys.readouterr()
    assert cli.main(["off"]) == 0
    assert capsys.readouterr().out == "live mode OFF: previous settings restored\n"
    assert values["clock.force-quantum"] == "0" and governors(tmp)["cpu0"] == "schedutil"


def test_off_when_not_active_is_not_an_error(tool, capsys):
    assert cli.main(["off"]) == 0
    assert "not active" in capsys.readouterr().out


def test_status_lists_the_quantum_and_each_cpu_in_order(tool, capsys):
    cli.main(["on"])
    capsys.readouterr()
    assert cli.main(["status"]) == 0
    assert capsys.readouterr().out.splitlines() == [
        "live mode: ON", "  clock.force-quantum: 64", "  cpu0: performance", "  cpu1: performance"]


def test_status_when_off(tool, capsys):
    cli.main(["status"])
    assert capsys.readouterr().out.splitlines()[0] == "live mode: off"


def test_a_live_error_is_one_stderr_line_and_exit_1(tool, capsys):
    assert cli.main(["on", "--quantum", "-5"]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err.startswith("omarchy-studio-live: quantum must be a positive")


def test_a_missing_pw_metadata_is_a_clean_cli_error(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(live.subprocess, "run", lambda *a, **k: (_ for _ in ()).throw(FileNotFoundError("pw-metadata")))
    glob = sysfs(tmp_path)
    monkeypatch.setattr(cli, "LiveMode", lambda: LiveMode(state_path=tmp_path / "s.json", cpu_glob=glob))
    for argv in (["status"], ["on"]):
        assert cli.main(argv) == 1
        assert capsys.readouterr().err.startswith("omarchy-studio-live: ")
    assert governors(tmp_path) == {"cpu0": "schedutil", "cpu1": "schedutil"}


def test_a_damaged_state_file_is_a_clean_cli_error(tool, capsys):
    mode, _, _ = tool
    mode.state_path.parent.mkdir(parents=True)
    mode.state_path.write_text("{")
    assert cli.main(["off"]) == 1
    err = capsys.readouterr().err
    assert err.startswith("omarchy-studio-live: ") and str(mode.state_path) in err


@pytest.mark.parametrize("argv", [[], ["fly"], ["on", "--quantum", "fast"], ["on", "--quantum"]])
def test_usage_errors_exit_2(argv):
    with pytest.raises(SystemExit) as e:
        cli.main(argv)
    assert e.value.code == 2

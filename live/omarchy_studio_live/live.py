"""Live low-latency audio mode for Omarchy Studio.

Two controls, applied together:

- PipeWire ``clock.force-quantum`` via ``pw-metadata -n settings`` — pins the
  graph quantum (default 64 frames) for every node, so JACK/pw clients do not
  have to negotiate their own buffer size.
- CPU ``scaling_governor`` via cpufreq sysfs — removes frequency-ramp jitter
  from the audio driver's wakeup path.

``on`` snapshots the previous values to a state file in
``$XDG_RUNTIME_DIR`` (tmpfs — a reboot can never leave a stale saved state
that wrongly "restores"); ``off`` writes them back and removes the file.

The PipeWire leg must run as the session user (the metadata lives in that
user's PipeWire instance). The governor leg needs write access to sysfs —
direct when root or already permitted, otherwise via ``sudo -n``.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

SETTINGS_NAME = "settings"
QUANTUM_KEY = "clock.force-quantum"
DEFAULT_QUANTUM = 64
PERFORMANCE_GOVERNOR = "performance"

_META_LINE = re.compile(r"key:'(?P<key>[^']*)' value:'(?P<value>[^']*)'")


class LiveError(RuntimeError):
    """Raised when live mode cannot be applied or restored cleanly."""


@dataclass
class State:
    """Snapshot of the system before live mode was applied."""

    quantum: str | None = None  # previous clock.force-quantum, None = key absent
    governors: dict[str, str] = field(default_factory=dict)

    def to_json(self) -> str:
        return json.dumps({"quantum": self.quantum, "governors": self.governors})

    @classmethod
    def from_json(cls, text: str) -> "State":
        data = json.loads(text)
        return cls(quantum=data.get("quantum"), governors=dict(data.get("governors", {})))


def default_state_path() -> Path:
    runtime = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    return Path(runtime) / "omarchy-studio-live.json"


def default_cpu_glob() -> str:
    return "/sys/devices/system/cpu/cpu[0-9]*/cpufreq/scaling_governor"


def _run_metadata(argv: list[str]) -> str:
    proc = subprocess.run(
        ["pw-metadata", *argv],
        capture_output=True,
        text=True,
        timeout=10,
    )
    if proc.returncode != 0:
        raise LiveError(f"pw-metadata {' '.join(argv)} failed: {proc.stderr.strip()}")
    return proc.stdout


def read_settings(run=_run_metadata) -> dict[str, str]:
    """Return id:0 settings metadata as {key: value} (values unquoted)."""
    out = run(["-n", SETTINGS_NAME])
    values: dict[str, str] = {}
    for line in out.splitlines():
        m = _META_LINE.search(line)
        if m:
            values[m.group("key")] = m.group("value")
    return values


def set_force_quantum(value: int | str, run=_run_metadata) -> None:
    """Set clock.force-quantum; 0 restores PipeWire's unforced behaviour."""
    run(["-n", SETTINGS_NAME, "0", QUANTUM_KEY, str(value)])


def governor_paths(cpu_glob: str = default_cpu_glob()) -> list[Path]:
    import glob

    return sorted(Path(p) for p in glob.glob(cpu_glob))


def _sudo_tee(path: Path, value: str) -> int:
    return subprocess.run(
        ["sudo", "-n", "tee", str(path)],
        input=value,
        capture_output=True,
        text=True,
        timeout=10,
    ).returncode


def write_governors(governor: str, paths: list[Path]) -> list[str]:
    """Write a governor to every cpufreq policy. Returns names written."""
    written = []
    for p in paths:
        try:
            p.write_text(governor + "\n")
        except PermissionError:
            if _sudo_tee(p, governor) != 0:
                raise LiveError(
                    f"cannot write {p}: permission denied and 'sudo -n' failed "
                    "(run as root, or grant passwordless sudo)"
                )
        written.append(p.parent.parent.name)
    return written


class LiveMode:
    """Apply / inspect / restore the live low-latency mode."""

    def __init__(
        self,
        state_path: Path | None = None,
        cpu_glob: str | None = None,
        run=_run_metadata,
    ):
        self.state_path = Path(state_path) if state_path else default_state_path()
        self.cpu_glob = cpu_glob or default_cpu_glob()
        self.run = run

    @property
    def active(self) -> bool:
        return self.state_path.exists()

    def current(self) -> dict:
        settings = read_settings(self.run)
        governors = {}
        for p in governor_paths(self.cpu_glob):
            try:
                governors[p.parent.parent.name] = p.read_text().strip()
            except OSError:
                pass
        return {
            "active": self.active,
            "force_quantum": settings.get(QUANTUM_KEY),
            "governors": governors,
        }

    def on(self, quantum: int = DEFAULT_QUANTUM, governor: str = PERFORMANCE_GOVERNOR) -> State:
        if quantum <= 0:
            raise LiveError(f"quantum must be a positive frame count, got {quantum}")
        state = self._saved_or_capture()
        # Snapshot BEFORE mutating: if a governor or quantum write fails
        # partway through apply, off() still has the pre-live state to
        # restore instead of leaving the system half-tuned with no record.
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        self.state_path.write_text(state.to_json())
        write_governors(governor, governor_paths(self.cpu_glob))
        set_force_quantum(quantum, self.run)
        return state

    def off(self) -> State | None:
        if not self.state_path.exists():
            return None
        state = State.from_json(self.state_path.read_text())
        # <base>/cpu<N>/cpufreq/scaling_governor — base is the component
        # three levels above the governor glob.
        base = Path(self.cpu_glob).parent.parent.parent
        errors = []
        for cpu, gov in state.governors.items():
            path = base / cpu / "cpufreq" / "scaling_governor"
            try:
                path.write_text(gov + "\n")
            except PermissionError:
                if _sudo_tee(path, gov) != 0:
                    errors.append(f"{cpu}: permission denied")
            except OSError as e:
                errors.append(f"{cpu}: {e}")
        try:
            set_force_quantum(state.quantum if state.quantum is not None else 0, self.run)
        except LiveError as e:
            errors.append(str(e))
        if errors:
            # Keep the snapshot so a later off() can retry the failed writes.
            raise LiveError("partial restore: " + "; ".join(errors))
        self.state_path.unlink(missing_ok=True)
        return state

    def _saved_or_capture(self) -> State:
        """Existing saved state wins — re-running 'on' must not snapshot the
        live-mode values as if they were the user's previous settings."""
        if self.state_path.exists():
            return State.from_json(self.state_path.read_text())
        settings = read_settings(self.run)
        governors = {}
        for p in governor_paths(self.cpu_glob):
            try:
                governors[p.parent.parent.name] = p.read_text().strip()
            except OSError:
                pass
        return State(quantum=settings.get(QUANTUM_KEY), governors=governors)

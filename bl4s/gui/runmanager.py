"""Run one simulation in a background process with progress and cancel (no Streamlit imports)."""
from __future__ import annotations

import datetime
import os
import re
import signal
import subprocess
from dataclasses import dataclass
from pathlib import Path

import yaml

from bl4s.config import REPO, Config, ConfigError
from bl4s.runner import prepare

_EVENT = re.compile(r"--> Event (\d+) starts")


@dataclass
class RunStatus:
    state: str  # idle | running | done | failed | cancelled
    done: int = 0
    total: int = 0
    run_dir: Path | None = None
    message: str = ""

    @property
    def fraction(self) -> float:
        return min(1.0, self.done / self.total) if self.total else 0.0


class RunManager:
    def __init__(self):
        self.proc: subprocess.Popen | None = None
        self.run_dir: Path | None = None
        self.total = 0
        self._step = 1
        self._cancelled = False
        self._log = None

    def start(self, cfg: Config, name: str = "gui", out_root: Path | None = None) -> Path:
        """Write the config, prepare the run directory and launch bl4s_sim. Raises ConfigError/RuntimeError."""
        if self.proc is not None and self.proc.poll() is None:
            raise RuntimeError("a run is already in progress")
        out_root = Path(out_root or REPO / "out")
        stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        cfg_dir = out_root / "_gui_configs"
        cfg_dir.mkdir(parents=True, exist_ok=True)
        cfg_path = cfg_dir / f"{name}_{stamp}.yaml"
        cfg_path.write_text(yaml.safe_dump(cfg.model_dump(mode="json", exclude_none=True), sort_keys=False))
        out, args = prepare(cfg_path, out_root=out_root, out_dir=out_root / f"{name}_{stamp}")
        self._log = open(out / "sim.log", "w")
        self.proc = subprocess.Popen(args, cwd=out, stdout=self._log, stderr=subprocess.STDOUT, start_new_session=True)
        self.run_dir, self.total, self._cancelled = out, cfg.run.events, False
        self._step = max(1, cfg.run.events // 100)
        return out

    def _progress(self) -> int:
        try:
            ids = [int(m) for m in _EVENT.findall((self.run_dir / "sim.log").read_text(errors="replace"))]
        except OSError:
            return 0
        return min(self.total, max(ids) + self._step) if ids else 0

    def status(self) -> RunStatus:
        if self.proc is None:
            return RunStatus("idle")
        rc = self.proc.poll()
        if rc is None:
            return RunStatus("running", self._progress(), self.total, self.run_dir)
        if self._log:
            self._log.close()
            self._log = None
        if self._cancelled:
            return RunStatus("cancelled", self._progress(), self.total, self.run_dir, "cancelled by user")
        if rc != 0:
            tail = "\n".join((self.run_dir / "sim.log").read_text(errors="replace").splitlines()[-12:])
            return RunStatus("failed", self._progress(), self.total, self.run_dir,
                             f"bl4s_sim exited with code {rc}; see {self.run_dir / 'sim.log'}\n{tail}")
        return RunStatus("done", self.total, self.total, self.run_dir)

    def cancel(self) -> None:
        if self.proc is not None and self.proc.poll() is None:
            self._cancelled = True
            os.killpg(self.proc.pid, signal.SIGTERM)
            try:
                self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                os.killpg(self.proc.pid, signal.SIGKILL)
                self.proc.wait()

    def wait(self, timeout: float | None = None) -> RunStatus:
        if self.proc is not None:
            self.proc.wait(timeout=timeout)
        return self.status()


def check_ready() -> str | None:
    """Message if a run cannot be started (no Geant4 build), else None."""
    from bl4s.runner import BIN

    if not BIN.is_file():
        return f"{BIN} not found: build it with  cmake -S sim -B build -DCMAKE_BUILD_TYPE=Release && cmake --build build -j"
    return None


class RunQueue:
    """Runs several configs one after another (used for A/B: run A, then B)."""

    def __init__(self):
        self.mgr = RunManager()
        self.pending: list[tuple[str, Config]] = []
        self.finished: list[tuple[str, Path]] = []
        self.current: str | None = None
        self.error: str = ""

    def submit(self, jobs: list[tuple[str, Config]], out_root: Path | None = None) -> None:
        self.pending, self.finished, self.error, self.out_root = list(jobs), [], "", out_root
        self._next()

    def _next(self) -> None:
        if not self.pending:
            self.current = None
            return
        label, cfg = self.pending.pop(0)
        self.current = label
        try:
            self.mgr.start(cfg, name=label, out_root=self.out_root)
        except (ConfigError, RuntimeError, OSError, ValueError) as e:
            self.error, self.pending, self.current = f"{label}: {e}", [], None

    def tick(self) -> RunStatus:
        st = self.mgr.status()
        if self.current and st.state == "done":
            self.finished.append((self.current, st.run_dir))
            self._next()
        elif self.current and st.state in ("failed", "cancelled"):
            self.error, self.pending, self.current = f"{self.current}: {st.message}", [], None
        return st

    @property
    def busy(self) -> bool:
        return self.current is not None

    def cancel(self) -> None:
        self.pending = []
        self.mgr.cancel()
        self.current = None


class SweepManager:
    """`python -m bl4s sweep <file>` in the background; progress = 'point k:' lines in the log."""

    def __init__(self):
        self.proc = None
        self.total = 0
        self.log: Path | None = None
        self._cancelled = False

    def start(self, spec_path: Path, total_points: int, log_dir: Path | None = None) -> None:
        import sys

        if self.proc is not None and self.proc.poll() is None:
            raise RuntimeError("a sweep is already in progress")
        if check_ready():
            raise RuntimeError(check_ready())
        spec_path = Path(spec_path)
        self.log, self.total, self._cancelled = spec_path.with_suffix(".log"), total_points, False
        f = open(self.log, "w")
        self.proc = subprocess.Popen([sys.executable, "-m", "bl4s", "sweep", str(spec_path), "--no-plots"], cwd=REPO,
                                     stdout=f, stderr=subprocess.STDOUT, start_new_session=True)
        f.close()

    def status(self) -> RunStatus:
        if self.proc is None:
            return RunStatus("idle")
        text = self.log.read_text(errors="replace") if self.log and self.log.is_file() else ""
        done = len(re.findall(r"^point \d+:", text, flags=re.M))
        rc = self.proc.poll()
        if rc is None:
            return RunStatus("running", done, self.total)
        if self._cancelled:
            return RunStatus("cancelled", done, self.total, message="cancelled by user")
        lines = [ln for ln in text.splitlines() if ln.strip()]
        if rc != 0:
            return RunStatus("failed", done, self.total, message="\n".join(lines[-8:]))
        return RunStatus("done", self.total, self.total, run_dir=Path(lines[-1]))

    def cancel(self) -> None:
        if self.proc is not None and self.proc.poll() is None:
            self._cancelled = True
            os.killpg(self.proc.pid, signal.SIGTERM)
            self.proc.wait(timeout=10)

"""Validate a config, write the run directory and call the C++ app."""
from __future__ import annotations

import datetime
import json
import shutil
import subprocess
from pathlib import Path

from bl4s.config import REPO, Config, ConfigError, load_config
from bl4s.geometry import write_geometry
from bl4s.sources import source_spec

BIN = REPO / "build" / "bl4s_sim"


def _git(*args) -> str:
    r = subprocess.run(["git", "-C", str(REPO), *args], capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {r.stderr.strip()}")
    return r.stdout.strip()


def write_macro(cfg: Config, path: Path, geometry_only: bool) -> None:
    lines = [f"/run/numberOfThreads {cfg.run.threads}", f"/random/setSeeds {cfg.run.seed} {cfg.run.seed + 1}"]
    if not cfg.run.optical:
        lines += [f"/process/optical/processActivation {p} false"
                  for p in ("Cerenkov", "Scintillation", "OpAbsorption", "OpRayleigh", "OpBoundary")]
    lines += ["/run/initialize", f"/run/printProgress {max(1, cfg.run.events // 100)}"]
    if not geometry_only:
        lines += [f"/run/beamOn {cfg.run.events}"]
    path.write_text("\n".join(lines) + "\n")


def prepare(config_path, geometry_only: bool = False, out_root: Path | None = None, out_dir: Path | None = None):
    """Validate, create the run directory and write every input file. Returns (run_dir, argv for bl4s_sim)."""
    config_path = Path(config_path)
    cfg = load_config(config_path)
    if not BIN.is_file():
        raise RuntimeError(f"{BIN} not found: build first (cmake --build build -j)")
    if out_dir is None:
        stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        out_dir = (out_root or REPO / "out") / f"{config_path.stem}_{stamp}"
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=False)
    shutil.copy(config_path, out / "config.yaml")
    write_geometry(cfg, out / "geometry.json")
    write_macro(cfg, out / "run.mac", geometry_only)
    args = [str(BIN), "geometry.json", "run.mac"]
    if not geometry_only:
        (out / "source.json").write_text(json.dumps(source_spec(cfg.source), indent=1))
        args.append("source.json")
        if cfg.pictures.events:
            if max(cfg.pictures.events) >= cfg.run.events:
                raise ConfigError(f"pictures.events {cfg.pictures.events}: event ids must be < run.events ({cfg.run.events})")
            (out / "pictures.json").write_text(json.dumps(cfg.pictures.model_dump(), indent=1))
            args.append("pictures.json")
    (out / "provenance.json").write_text(
        json.dumps(
            {
                "git_commit": _git("rev-parse", "HEAD"),
                "git_dirty": bool(_git("status", "--porcelain")),
                "seed": cfg.run.seed,
                "geometry_only": geometry_only,
            },
            indent=1,
        )
    )
    return out, args


def run(config_path, geometry_only: bool = False, out_root: Path | None = None, out_dir: Path | None = None) -> Path:
    """Run one config. The run directory is out_dir if given, else <out_root or out/>/<config stem>_<timestamp>."""
    out, args = prepare(config_path, geometry_only, out_root, out_dir)
    r = subprocess.run(args, cwd=out, capture_output=True, text=True)
    (out / "sim.log").write_text(r.stdout + r.stderr)
    if r.returncode != 0:
        tail = "\n".join((r.stdout + r.stderr).splitlines()[-15:])
        raise RuntimeError(f"bl4s_sim failed (exit {r.returncode}); see {out / 'sim.log'}\n{tail}")
    return out

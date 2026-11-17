"""Parameter sweeps: one run + analysis per point, a summary table and crosstalk-vs-parameter plots.

Sweep YAML (configs/sweeps/<name>.yaml):
  name: barrier_preset
  base: configs/seg2x1.yaml            # config to modify (path relative to the repo)
  mode: grid                           # grid (all combinations) or zip (parameters advance together)
  parameters:
    - {path: surfaces.barrier, values: [ptfe, esr, bare]}   # dotted path into the config; list items by index
  events: 100                          # optional: overrides run.events for every point
  analysis_seed: 1                     # seed of the SiPM response model
Every point stores its own config.yaml, geometry.json, source.json, provenance.json (commit, seed) and sim.root,
so a sweep rerun with the same inputs is bit-identical (same seeds in every point).
"""
from __future__ import annotations

import copy
import datetime
import itertools
import json
import time
from pathlib import Path
from typing import Any, List

import pandas as pd
import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from bl4s.analysis import analyse
from bl4s.config import REPO, ConfigError, parse_config
from bl4s.runner import run


class Parameter(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str = Field(min_length=1)
    values: List[Any] = Field(min_length=1)


class SweepSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, pattern=r"^[A-Za-z0-9_.-]+$")
    base: str
    mode: str = "grid"
    parameters: List[Parameter] = Field(min_length=1)
    events: int | None = Field(None, ge=1)
    analysis_seed: int = 1

    @model_validator(mode="after")
    def _check(self):
        if self.mode not in ("grid", "zip"):
            raise ValueError(f"mode: expected grid or zip, got '{self.mode}'")
        if self.mode == "zip" and len({len(p.values) for p in self.parameters}) != 1:
            raise ValueError("mode zip: all parameters need the same number of values")
        if len({p.path for p in self.parameters}) != len(self.parameters):
            raise ValueError("parameters: duplicate path")
        return self


def load_sweep(path) -> SweepSpec:
    path = Path(path)
    if not path.is_file():
        raise ConfigError(f"sweep file not found: {path}")
    try:
        spec = SweepSpec.model_validate(yaml.safe_load(path.read_text()))
    except ValidationError as e:
        raise ConfigError(f"{path}: " + "; ".join(f"{'.'.join(str(x) for x in err['loc'])}: {err['msg']}" for err in e.errors())) from None
    base = (REPO / spec.base) if not Path(spec.base).is_absolute() else Path(spec.base)
    if not base.is_file():
        raise ConfigError(f"{path}: base config {base} not found")
    return spec


def set_path(d: dict, path: str, value) -> None:
    """Set a dotted path in a nested dict/list structure; the parent must already exist (no silent creation)."""
    keys = path.split(".")
    cur = d
    for k in keys[:-1]:
        if isinstance(cur, list):
            cur = cur[int(k)]
        elif k in cur:
            cur = cur[k]
        else:
            raise ConfigError(f"parameter path '{path}': '{k}' not in the base config")
    last = keys[-1]
    if isinstance(cur, list):
        cur[int(last)] = value
    else:
        cur[last] = value


def points(spec: SweepSpec) -> List[dict]:
    """List of {path: value} dicts, one per sweep point, in run order."""
    paths = [p.path for p in spec.parameters]
    if spec.mode == "zip":
        combos = zip(*(p.values for p in spec.parameters))
    else:
        combos = itertools.product(*(p.values for p in spec.parameters))
    return [dict(zip(paths, c)) for c in combos]


def point_config(spec: SweepSpec, point: dict) -> dict:
    base = (REPO / spec.base) if not Path(spec.base).is_absolute() else Path(spec.base)
    d = copy.deepcopy(yaml.safe_load(base.read_text()))
    for path, value in point.items():
        set_path(d, path, value)
    if spec.events is not None:
        d.setdefault("run", {})["events"] = spec.events
    parse_config(d)  # fail loudly before any run starts
    return d


def run_sweep(sweep_path, out_root: Path | None = None, out_dir: Path | None = None, make_plots: bool = True) -> Path:
    spec = load_sweep(sweep_path)
    pts = points(spec)
    configs = [point_config(spec, p) for p in pts]  # validate every point first
    if out_dir is None:
        stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        out_dir = (out_root or REPO / "out") / f"sweep_{spec.name}_{stamp}"
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=False)
    (out / "sweep.yaml").write_text(Path(sweep_path).read_text())
    rows = []
    for k, (pt, d) in enumerate(zip(pts, configs)):
        pdir = out / f"point_{k:03d}"
        pdir.mkdir()
        cfg_path = pdir / "point_config.yaml"
        cfg_path.write_text(yaml.safe_dump(d, sort_keys=False))
        t0 = time.perf_counter()
        run_dir = run(cfg_path, out_dir=pdir / "run")
        t_run = time.perf_counter() - t0
        res = analyse(run_dir, seed=spec.analysis_seed, make_plots=False)
        row = {"point": k, **{f"param:{p}": v for p, v in pt.items()}, "run_seconds": round(t_run, 2)}
        s = res["summary"]
        row.update({kk: v for kk, v in s.items() if kk not in ("run", "sipm_params", "sipm_segments", "trigger_fraction")})
        row["trigger_fraction"] = json.dumps(s["trigger_fraction"])
        rows.append(row)
        print(f"point {k}: {pt}  run {t_run:.1f} s  pe/MeV {s['pe_per_MeV']:.1f}", flush=True)
    df = pd.DataFrame(rows)
    df.to_csv(out / "sweep.csv", index=False)
    if make_plots:
        from bl4s.plots import plot_sweep

        plot_sweep(df, spec, out / "sweep_crosstalk.png")
    return out

"""YAML config schema and validation. Units: mm, ns, MeV, nm. Invalid input stops the run."""
from __future__ import annotations

from pathlib import Path
from typing import Annotated, List

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

REPO = Path(__file__).resolve().parents[1]
DATA_DIR = REPO / "data"

Pos = Annotated[float, Field(gt=0)]


class ConfigError(Exception):
    """Raised for any invalid config; the message says which field and why."""


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid")


def material_path(name: str) -> Path:
    return DATA_DIR / "materials" / f"{name}.yaml"


def surface_path(name: str) -> Path:
    return DATA_DIR / "surfaces" / f"{name}.yaml"


class Slab(_M):
    size: List[Pos] = Field(min_length=3, max_length=3)  # x, y, z in mm
    material: str = "polystyrene_ppo_popop"


class Segmentation(_M):
    nx: int = Field(1, ge=1)
    ny: int = Field(1, ge=1)
    barrier_thickness: float = Field(0.5, ge=0)
    gap: float = Field(0.0, ge=0)  # air gap on each side of a barrier
    barrier_material: str = "ptfe"


class Pad(_M):
    size: List[Pos] = Field(min_length=3, max_length=3)
    material: str = "silicone"


class SiPM(_M):
    size: List[Pos] = Field(min_length=3, max_length=3)
    positions: List[List[float]] = Field(min_length=1)  # [x, y] of SiPM centre in the pad frame
    material: str = "silicon"


class Coupling(_M):
    """Thin layer between the pad and each SiPM (thickness 0 = absent). Optics used from checkpoint 3."""
    thickness: float = Field(0.0, ge=0)
    index: float = Field(1.46, ge=1.0)
    absorption_length: float = Field(1000.0, gt=0)
    material: str = "silicone"


class Surfaces(_M):
    slab: str = "bare"
    barrier: str = "ptfe"


class Source(_M):
    particle: str = "mu-"
    energy_MeV: float = Field(1000.0, gt=0)
    position: List[float] = Field([0.0, 0.0, 50.0], min_length=3, max_length=3)
    direction: List[float] = Field([0.0, 0.0, -1.0], min_length=3, max_length=3)


class Run(_M):
    events: int = Field(100, ge=1)
    threads: int = Field(4, ge=1)
    seed: int = Field(12345, ge=0)


class Config(_M):
    slab: Slab
    segmentation: Segmentation = Segmentation()
    pad: Pad
    sipm: SiPM
    coupling: Coupling = Coupling()
    surfaces: Surfaces = Surfaces()
    source: Source = Source()
    run: Run = Run()

    @model_validator(mode="after")
    def _cross_checks(self):
        errs = []
        for field, name in [
            ("slab.material", self.slab.material),
            ("pad.material", self.pad.material),
            ("sipm.material", self.sipm.material),
            ("coupling.material", self.coupling.material),
            ("segmentation.barrier_material", self.segmentation.barrier_material),
        ]:
            if not material_path(name).is_file():
                errs.append(f"{field}: no material file {material_path(name)} for '{name}'")
        for field, name in [("surfaces.slab", self.surfaces.slab), ("surfaces.barrier", self.surfaces.barrier)]:
            if not surface_path(name).is_file():
                known = sorted(p.stem for p in (DATA_DIR / "surfaces").glob("*.yaml"))
                errs.append(f"{field}: unknown surface preset '{name}' (known: {', '.join(known)})")
        s = self.segmentation
        lx, ly = self.slab.size[0], self.slab.size[1]
        gaps_x = (s.nx - 1) * (s.barrier_thickness + 2 * s.gap)
        gaps_y = (s.ny - 1) * (s.barrier_thickness + 2 * s.gap)
        if lx - gaps_x <= 0:
            errs.append(f"segmentation: nx={s.nx} with barriers/gaps ({gaps_x} mm) leaves no room in slab.size[0]={lx}")
        if ly - gaps_y <= 0:
            errs.append(f"segmentation: ny={s.ny} with barriers/gaps ({gaps_y} mm) leaves no room in slab.size[1]={ly}")
        px, py = self.pad.size[0], self.pad.size[1]
        if px > lx or py > ly:
            errs.append(f"pad.size {self.pad.size[:2]} does not fit on slab.size {self.slab.size[:2]}")
        for i, p in enumerate(self.sipm.positions):
            if len(p) != 2:
                errs.append(f"sipm.positions[{i}]={p}: expected [x, y]")
                continue
            hx, hy = self.sipm.size[0] / 2, self.sipm.size[1] / 2
            if abs(p[0]) + hx > px / 2 + 1e-9 or abs(p[1]) + hy > py / 2 + 1e-9:
                errs.append(
                    f"sipm.positions[{i}]={p}: SiPM {self.sipm.size[:2]} sticks out of the pad {self.pad.size[:2]}"
                )
        d = self.source.direction
        if sum(c * c for c in d) == 0:
            errs.append("source.direction: must be non-zero")
        if errs:
            raise ValueError("; ".join(errs))
        return self


def _format(e: ValidationError) -> str:
    lines = []
    for err in e.errors():
        loc = ".".join(str(x) for x in err["loc"]) or "config"
        msg = err["msg"].removeprefix("Value error, ")
        lines.append(f"{loc}: {msg}" if not msg.startswith(loc) else msg)
    return "\n".join(lines)


def parse_config(data: dict) -> Config:
    try:
        cfg = Config.model_validate(data)
    except ValidationError as e:
        raise ConfigError(_format(e)) from None
    from bl4s.geometry import build_geometry, find_overlaps

    overlaps = find_overlaps(build_geometry(cfg)["volumes"])
    if overlaps:
        raise ConfigError("overlapping parts: " + "; ".join(f"{a} and {b}" for a, b in overlaps))
    return cfg


def load_config(path) -> Config:
    path = Path(path)
    if not path.is_file():
        raise ConfigError(f"config file not found: {path}")
    try:
        data = yaml.safe_load(path.read_text())
    except yaml.YAMLError as e:
        raise ConfigError(f"{path}: invalid YAML: {e}") from None
    if not isinstance(data, dict):
        raise ConfigError(f"{path}: top level must be a mapping")
    return parse_config(data)

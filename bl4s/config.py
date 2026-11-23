"""YAML config schema and validation. Units: mm, ns, MeV, nm. Invalid input stops the run."""
from __future__ import annotations

from pathlib import Path
import math
from typing import Annotated, List, Literal, Union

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


def spectrum_path(name: str) -> Path:
    return DATA_DIR / "sources" / name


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
    # false: one pad of `size` under all SiPMs. true: a separate pad under each SiPM, with the SiPM footprint and
    # the thickness size[2] (size[0:2] is then unused), so no pad connects the segments.
    per_sipm: bool = False


SIPM_RESPONSE_KEYS = {"pde_scale", "fill_factor", "gain_spread", "dark_count_rate_MHz", "internal_crosstalk_prob",
                      "afterpulse_prob", "afterpulse_tau_ns", "integration_window_ns", "threshold_pe"}


def sipm_model_path(name: str) -> Path:
    return DATA_DIR / "sipm" / f"{name}.yaml"


class SiPM(_M):
    size: List[Pos] = Field(min_length=3, max_length=3)
    positions: List[List[float]] = Field(min_length=1)  # [x, y] of SiPM centre in the pad frame
    material: str = "silicon"
    model: str = "onsemi_6mm"  # response model in data/sipm/<model>.yaml (used by the analysis, not by Geant4)
    overrides: dict = Field(default_factory=dict)  # response parameters to override, e.g. {internal_crosstalk_prob: 0}

    @model_validator(mode="after")
    def _check_model(self):
        if not sipm_model_path(self.model).is_file():
            raise ValueError(f"sipm.model: no response file {sipm_model_path(self.model)} for '{self.model}'")
        bad = set(self.overrides) - SIPM_RESPONSE_KEYS
        if bad:
            raise ValueError(f"sipm.overrides: unknown keys {sorted(bad)} (known: {sorted(SIPM_RESPONSE_KEYS)})")
        for k, v in self.overrides.items():
            if not isinstance(v, (int, float)) or isinstance(v, bool) or v < 0:
                raise ValueError(f"sipm.overrides.{k}: must be a number >= 0, got {v!r}")
        return self


class Coupling(_M):
    """Thin layer between the pad and each SiPM (thickness 0 = absent). Optics used from checkpoint 3."""
    thickness: float = Field(0.0, ge=0)
    index: float = Field(1.46, ge=1.0)
    absorption_length: float = Field(1000.0, gt=0)
    material: str = "silicone"


class Surfaces(_M):
    slab: str = "bare"
    barrier: str = "ptfe"


class _SourceBase(_M):
    particle: str = "mu-"

    def extent_points(self) -> List[List[float]]:
        """Points (mm) the world volume must contain."""
        raise NotImplementedError


class BeamSource(_SourceBase):
    """Pencil/Gaussian beam aimed at a point on the tile top (z = 0)."""
    type: Literal["beam"] = "beam"
    momentum_MeV: float | None = Field(None, gt=0)  # exactly one of momentum_MeV / energy_MeV (kinetic)
    energy_MeV: float | None = Field(None, gt=0)
    hit: List[float] = Field([0.0, 0.0], min_length=2, max_length=2)  # where the beam axis crosses z = 0
    direction: List[float] = Field([0.0, 0.0, -1.0], min_length=3, max_length=3)  # must point downwards
    start_z: float = Field(50.0, gt=0)  # the beam starts on the plane z = start_z (above the tile)
    spot_sigma: List[float] = Field([0.0, 0.0], min_length=2, max_length=2)  # Gaussian sigma x, y (mm) in the beam frame
    divergence_mrad: float = Field(0.0, ge=0)  # Gaussian sigma of each transverse angle (x' and y') about the axis

    @model_validator(mode="after")
    def _check(self):
        if (self.momentum_MeV is None) == (self.energy_MeV is None):
            raise ValueError("beam: give exactly one of momentum_MeV or energy_MeV")
        if self.direction[2] >= 0 or sum(c * c for c in self.direction) == 0:
            raise ValueError(f"beam: direction {self.direction} must point downwards (z component < 0)")
        if any(s < 0 for s in self.spot_sigma):
            raise ValueError("beam: spot_sigma must be >= 0")
        if self.momentum_MeV is not None:
            masses = yaml.safe_load((DATA_DIR / "particles.yaml").read_text())["masses_MeV"]
            if self.particle not in masses:
                raise ValueError(
                    f"beam: no mass for '{self.particle}' in data/particles.yaml (needed to convert momentum); "
                    "give energy_MeV instead or add the particle")
        return self

    def kinetic_energy_MeV(self) -> float:
        if self.energy_MeV is not None:
            return self.energy_MeV
        m = yaml.safe_load((DATA_DIR / "particles.yaml").read_text())["masses_MeV"][self.particle]
        return math.sqrt(self.momentum_MeV ** 2 + m * m) - m

    def unit_direction(self) -> List[float]:
        n = math.sqrt(sum(c * c for c in self.direction))
        return [c / n for c in self.direction]

    def start_position(self) -> List[float]:
        d = self.unit_direction()
        t = self.start_z / -d[2]
        return [self.hit[0] - d[0] * t, self.hit[1] - d[1] * t, self.start_z]

    def extent_points(self):
        p = self.start_position()
        w = 3 * max(self.spot_sigma) + 1.0
        return [[p[0] + sx, p[1] + sy, p[2]] for sx in (-w, w) for sy in (-w, w)]


class CosmicSource(_SourceBase):
    """Cosmic muons from a horizontal plane above the tile: cos^2 zenith angle, sea-level energy spectrum."""
    type: Literal["cosmic"]
    particle: str = "mu-"
    plane_z: float = Field(50.0, gt=0)
    plane_half_size: List[Pos] = Field([40.0, 40.0], min_length=2, max_length=2)
    max_zenith_deg: float = Field(90.0, gt=0, le=90.0)
    spectrum_file: str = "cosmic_muon_spectrum.csv"  # in data/sources
    energy_min_MeV: float = Field(100.0, gt=0)
    energy_max_MeV: float = Field(100000.0, gt=0)

    @model_validator(mode="after")
    def _check(self):
        if self.energy_max_MeV <= self.energy_min_MeV:
            raise ValueError("cosmic: energy_max_MeV must be > energy_min_MeV")
        if not spectrum_path(self.spectrum_file).is_file():
            raise ValueError(f"cosmic: spectrum file {spectrum_path(self.spectrum_file)} not found")
        return self

    def extent_points(self):
        hx, hy = self.plane_half_size
        return [[sx * hx, sy * hy, self.plane_z] for sx in (-1, 1) for sy in (-1, 1)]


class Sr90Source(_SourceBase):
    """Sr-90/Y-90 beta source behind a cylindrical collimator (point source, isotropic within the cone)."""
    type: Literal["sr90"]
    particle: Literal["e-"] = "e-"
    position: List[float] = Field([0.0, 0.0, 20.0], min_length=3, max_length=3)
    direction: List[float] = Field([0.0, 0.0, -1.0], min_length=3, max_length=3)  # collimator axis
    collimator_radius: Pos = 1.0
    collimator_length: Pos = 10.0
    spectrum_file: str = "sr90_y90_beta.csv"

    @model_validator(mode="after")
    def _check(self):
        if sum(c * c for c in self.direction) == 0:
            raise ValueError("sr90: direction must be non-zero")
        if not spectrum_path(self.spectrum_file).is_file():
            raise ValueError(f"sr90: spectrum file {spectrum_path(self.spectrum_file)} not found")
        return self

    def unit_direction(self) -> List[float]:
        n = math.sqrt(sum(c * c for c in self.direction))
        return [c / n for c in self.direction]

    def cone_half_angle_deg(self) -> float:
        return math.degrees(math.atan2(self.collimator_radius, self.collimator_length))

    def extent_points(self):
        return [self.position]


Source = Annotated[Union[BeamSource, CosmicSource, Sr90Source], Field(discriminator="type")]


MESH_KINDS = {"segment", "barrier", "pad", "coupling", "sipm", "other"}
REPLACEABLE = {"slab", "barriers", "pad", "coupling", "sipm"}


class MeshPart(_M):
    """One STL part. kind decides its role: segment (scintillator, needs segment_index), barrier, pad, coupling,
    sipm (needs sipm_index) or other (passive). The file is in file units x scale = mm, then shifted by offset (mm)."""
    name: str = Field(min_length=1, pattern=r"^[A-Za-z0-9_.-]+$")
    file: str
    kind: str
    material: str
    scale: float = Field(1.0, gt=0)
    offset: List[float] = Field([0.0, 0.0, 0.0], min_length=3, max_length=3)
    segment_index: int | None = Field(None, ge=0)
    sipm_index: int | None = Field(None, ge=0)

    @model_validator(mode="after")
    def _check(self):
        if self.kind not in MESH_KINDS:
            raise ValueError(f"meshes: part '{self.name}': kind '{self.kind}' not in {sorted(MESH_KINDS)}")
        if (self.kind == "segment") != (self.segment_index is not None):
            raise ValueError(f"meshes: part '{self.name}': segment_index is required for (and only for) kind segment")
        if (self.kind == "sipm") != (self.sipm_index is not None):
            raise ValueError(f"meshes: part '{self.name}': sipm_index is required for (and only for) kind sipm")
        if not material_path(self.material).is_file():
            raise ValueError(f"meshes: part '{self.name}': no material file for '{self.material}'")
        if not self.path().is_file():
            raise ValueError(f"meshes: part '{self.name}': mesh file not found: {self.path()}")
        return self

    def path(self) -> Path:
        p = Path(self.file)
        return p if p.is_absolute() else REPO / p


class Meshes(_M):
    """Optional STL parts (checkpoint 8). replace lists the parametric parts they stand in for."""
    parts: List[MeshPart] = Field(default_factory=list)
    replace: List[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _check(self):
        bad = set(self.replace) - REPLACEABLE
        if bad:
            raise ValueError(f"meshes.replace: unknown parts {sorted(bad)} (known: {sorted(REPLACEABLE)})")
        names = [p.name for p in self.parts]
        if len(set(names)) != len(names):
            raise ValueError("meshes.parts: duplicate part names")
        for kind, key, flag in (("segment", "segment_index", "slab"), ("sipm", "sipm_index", "sipm")):
            idx = sorted(getattr(p, key) for p in self.parts if p.kind == kind)
            if idx and idx != list(range(len(idx))):
                raise ValueError(f"meshes: {key} values must be 0..n-1 without gaps, got {idx}")
            if flag in self.replace and not idx:
                raise ValueError(f"meshes.replace includes '{flag}' but no part of kind '{kind}' is given")
        return self


class Pictures(_M):
    """Trajectory recording for event pictures (checkpoint 7)."""
    events: List[int] = Field(default_factory=list)  # event ids whose trajectories are stored in the 'tracks' ntuple
    photon_sample: int = Field(300, ge=0)  # optical photons recorded per selected event (the first N created)

    @model_validator(mode="after")
    def _check(self):
        if any(e < 0 for e in self.events):
            raise ValueError("pictures.events: event ids must be >= 0")
        return self


class Run(_M):
    events: int = Field(100, ge=1)
    threads: int = Field(4, ge=1)
    seed: int = Field(12345, ge=0)
    optical: bool = True  # false: no optical photons (fast runs for energy deposit or generator checks)


class Config(_M):
    slab: Slab
    segmentation: Segmentation = Segmentation()
    pad: Pad
    sipm: SiPM
    coupling: Coupling = Coupling()
    surfaces: Surfaces = Surfaces()
    source: Source = BeamSource(energy_MeV=1000.0)
    run: Run = Run()
    pictures: Pictures = Pictures()
    meshes: Meshes = Meshes()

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
        if self.pad.per_sipm and "sipm" not in self.meshes.replace and "slab" not in self.meshes.replace:
            hx, hy = self.sipm.size[0] / 2, self.sipm.size[1] / 2
            for i, p in enumerate(self.sipm.positions):
                if len(p) != 2:
                    errs.append(f"sipm.positions[{i}]={p}: expected [x, y]")
                elif abs(p[0]) + hx > lx / 2 + 1e-9 or abs(p[1]) + hy > ly / 2 + 1e-9:
                    errs.append(f"sipm.positions[{i}]={p}: SiPM sticks out of the slab {self.slab.size[:2]}")
        elif "pad" not in self.meshes.replace and "slab" not in self.meshes.replace and (px > lx or py > ly):
            errs.append(f"pad.size {self.pad.size[:2]} does not fit on slab.size {self.slab.size[:2]}")
        for i, p in enumerate(self.sipm.positions):
            if "sipm" in self.meshes.replace or "pad" in self.meshes.replace or self.pad.per_sipm:
                break
            if len(p) != 2:
                errs.append(f"sipm.positions[{i}]={p}: expected [x, y]")
                continue
            hx, hy = self.sipm.size[0] / 2, self.sipm.size[1] / 2
            if abs(p[0]) + hx > px / 2 + 1e-9 or abs(p[1]) + hy > py / 2 + 1e-9:
                errs.append(
                    f"sipm.positions[{i}]={p}: SiPM {self.sipm.size[:2]} sticks out of the pad {self.pad.size[:2]}"
                )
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

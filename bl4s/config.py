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


# Tile faces: name -> (normal axis, outward sign). Positions on a face are the other two global axes, in x, y, z order:
# top/bottom [x, y], x-/x+ [y, z], y-/y+ [x, z].
FACES = {"top": (2, 1), "bottom": (2, -1), "x-": (0, -1), "x+": (0, 1), "y-": (1, -1), "y+": (1, 1)}
Face = Literal["top", "bottom", "x-", "x+", "y-", "y+"]


def face_axes(face: str) -> tuple:
    """The two in-plane axes of a face."""
    return tuple(a for a in range(3) if a != FACES[face][0])


class Tile(_M):
    """One separate scintillator body (checkpoint 19). `position` is the centre [x, y, z] in mm."""
    size: List[Pos] = Field(min_length=3, max_length=3)
    position: List[float] = Field(min_length=3, max_length=3)
    material: str = "polystyrene_ppo_popop"


class Barrier(_M):
    """An independent barrier box of any size and position (centre [x, y, z]); it may extend past the tiles.
    Its optics are the `surfaces.barrier` preset."""
    size: List[Pos] = Field(min_length=3, max_length=3)
    position: List[float] = Field(min_length=3, max_length=3)
    material: str = "ptfe"


class Mount(_M):
    """Where one SiPM sits: which tile (index into `tiles`, 0 for a `slab`) and which face of it."""
    tile: int = Field(0, ge=0)
    face: Face = "top"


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


class PadItem(_M):
    """One coupling pad on a tile face. Centre either given as `position` (in-face coordinates, [x, y] on top and
    bottom) or taken from SiPM number `at_sipm` (then it follows `sipm.positions`, and that SiPM's tile and face).
    `size` is [u, v, thickness]: the pad grows outwards from the face by size[2] (on the top face of a slab: z 0..size[2])."""
    size: List[Pos] = Field(min_length=3, max_length=3)
    position: List[float] | None = None
    at_sipm: int | None = Field(None, ge=0)
    material: str = "silicone"
    tile: int | None = Field(None, ge=0)  # default 0 (or the SiPM's, with at_sipm)
    face: Face | None = None  # default top (or the SiPM's, with at_sipm)

    @model_validator(mode="after")
    def _where(self):
        if (self.position is None) == (self.at_sipm is None):
            raise ValueError("pads: give exactly one of position [x, y] or at_sipm")
        if self.position is not None and len(self.position) != 2:
            raise ValueError(f"pads: position {self.position} must be [x, y]")
        return self


DIVIDER_TYPES = ("air", "reflective", "opaque")
DIVIDER_DEFAULT_SURFACE = {"reflective": "ptfe", "opaque": "absorber"}


class Divider(_M):
    """Separation between two pads (indices into `pads`). The pads must be side by side with a gap.
    air: nothing in the gap. reflective / opaque: a wall filling the gap (or `thickness` of it, centred), as tall as
    the pad + SiPM stack; photons reaching a reflective wall are reflected with the surface reflectivity, at an
    opaque wall they are absorbed. `surface` is a preset in data/surfaces/ (default ptfe / absorber)."""
    between: List[int] = Field(min_length=2, max_length=2)
    type: Literal["air", "reflective", "opaque"] = "air"
    thickness: Pos | None = None
    # How far the wall reaches along its length: "pads" = the extent of the two pads, "slab" = across the whole slab.
    # A wall only as long as the pads lets light fly round its end (slab top -> air -> SiPM side).
    span: Literal["pads", "slab"] = "pads"
    material: str = "ptfe"
    surface: str | None = None

    def surface_name(self) -> str | None:
        return None if self.type == "air" else (self.surface or DIVIDER_DEFAULT_SURFACE[self.type])


SIPM_RESPONSE_KEYS = {"pde_scale", "fill_factor", "gain_spread", "dark_count_rate_MHz", "internal_crosstalk_prob",
                      "afterpulse_prob", "afterpulse_tau_ns", "integration_window_ns", "threshold_pe"}


def sipm_model_path(name: str) -> Path:
    return DATA_DIR / "sipm" / f"{name}.yaml"


class SiPM(_M):
    size: List[Pos] = Field(min_length=3, max_length=3)
    positions: List[List[float]] = Field(min_length=1)  # SiPM centre on its face: [x, y] on top/bottom (see FACES)
    mounts: List[Mount] | None = None  # tile and face of each SiPM; default: the top of tile 0
    # Optional: centre-to-centre distance along x. If `positions` is missing it is made from `count` SiPMs
    # centred on x = 0 with this spacing; if both are given they must agree.
    spacing: Pos | None = None
    count: int = Field(2, ge=1)
    material: str = "silicon"
    model: str = "onsemi_6mm"  # response model in data/sipm/<model>.yaml (used by the analysis, not by Geant4)
    overrides: dict = Field(default_factory=dict)  # response parameters to override, e.g. {internal_crosstalk_prob: 0}

    @model_validator(mode="before")
    @classmethod
    def _spacing(cls, d):
        if isinstance(d, dict) and d.get("spacing") is not None:
            n = d.get("count", 2)
            if not isinstance(n, int) or isinstance(n, bool) or n < 1:
                return d
            try:
                s = float(d["spacing"])
            except (TypeError, ValueError):
                return d
            if s <= 0:
                return d  # the field validator reports it
            made = [[(k - (n - 1) / 2) * s, 0.0] for k in range(n)]
            if d.get("positions") is None:
                d = {**d, "positions": made}
            else:
                pos = d["positions"]
                ok = (isinstance(pos, list) and len(pos) == n and
                      all(isinstance(a, (list, tuple)) and len(a) == 2 and abs(a[0] - b[0]) < 1e-9 and abs(a[1] - b[1]) < 1e-9
                          for a, b in zip(pos, made)))
                if not ok:
                    raise ValueError(f"sipm: spacing={s} (count={n}) gives positions {made}, which differ from "
                                     f"positions={pos}; give one of them")
        return d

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


def divider_gap(a, b):
    """Gap (mm) between two pad rectangles (x0, x1, y0, y1) that sit side by side along x or along y."""
    gx = max(a[0] - b[1], b[0] - a[1])
    gy = max(a[2] - b[3], b[2] - a[3])
    if gx > 1e-9 and gy < -1e-9:
        return gx
    if gy > 1e-9 and gx < -1e-9:
        return gy
    raise ValueError("the pads are not side by side with a gap (they touch, overlap or sit diagonally)")


class Config(_M):
    slab: Slab | None = None  # one slab (optionally segmented), top at z = 0; or `tiles`
    tiles: List[Tile] | None = None  # several separate scintillator bodies, each with its own position
    barriers: List[Barrier] = Field(default_factory=list)
    segmentation: Segmentation = Segmentation()
    pad: Pad | None = None  # one shared pad (older configs); use `pads` for several
    pads: List[PadItem] | None = None
    dividers: List[Divider] = Field(default_factory=list)
    sipm: SiPM
    coupling: Coupling = Coupling()
    surfaces: Surfaces = Surfaces()
    source: Source = BeamSource(energy_MeV=1000.0)
    run: Run = Run()
    pictures: Pictures = Pictures()
    meshes: Meshes = Meshes()

    @property
    def n_segments(self) -> int:
        return len(self.tiles) if self.tiles is not None else self.segmentation.nx * self.segmentation.ny

    def tile_boxes(self) -> list:
        """(lo, hi) of every scintillator body: the tiles, or the whole slab."""
        if self.tiles is None:
            sx, sy, sz = self.slab.size
            return [((-sx / 2, -sy / 2, -sz), (sx / 2, sy / 2, 0.0))]
        return [(tuple(c - s / 2 for c, s in zip(t.position, t.size)), tuple(c + s / 2 for c, s in zip(t.position, t.size)))
                for t in self.tiles]

    def bounds(self) -> tuple:
        """(lo, hi) around all scintillator bodies."""
        boxes = self.tile_boxes()
        return (tuple(min(b[0][a] for b in boxes) for a in range(3)), tuple(max(b[1][a] for b in boxes) for a in range(3)))

    def mounts(self) -> list:
        """(tile, face) of each SiPM."""
        if self.sipm.mounts is None:
            return [(0, "top")] * len(self.sipm.positions)
        return [(m.tile, m.face) for m in self.sipm.mounts]

    def on_slab_top(self) -> bool:
        """True for the original layout: one slab with every pad and SiPM on its top face."""
        return (self.tiles is None and len(self.mounts()) == len(self.sipm.positions)
                and all(m == (0, "top") for m in self.mounts())
                and all(q.tile in (None, 0) and q.face in (None, "top") for q in self.pads or []))

    def resolved_pads(self) -> list:
        """Pads as dicts {name, size, center (in-face), material, tile, face}. A legacy shared pad is one pad centred on x = y = 0;
        legacy `per_sipm` gives one pad per SiPM with the SiPM footprint and thickness pad.size[2]."""
        pos = [list(q) for q in self.sipm.positions]
        if self.pads is None:
            pz = self.pad.size[2]
            if self.pad.per_sipm:
                return [{"name": f"Pad_{k}", "size": [self.sipm.size[0], self.sipm.size[1], pz], "center": q,
                         "material": self.pad.material, "tile": 0, "face": "top"} for k, q in enumerate(pos)]
            return [{"name": "Pad", "size": list(self.pad.size), "center": [0.0, 0.0], "material": self.pad.material,
                     "tile": 0, "face": "top"}]
        out = []
        for i, q in enumerate(self.pads):
            tile, face = q.tile, q.face
            if q.position is not None:
                c = list(q.position)
            elif q.at_sipm < len(pos):
                c = pos[q.at_sipm]
                mt, mf = self.mounts()[q.at_sipm]
                tile, face = mt if tile is None else tile, mf if face is None else face
            else:
                c = None
            out.append({"name": f"Pad_{i}", "size": list(q.size), "center": c, "material": q.material,
                        "tile": 0 if tile is None else tile, "face": face or "top"})
        return out

    def _face_checks(self) -> list:
        """Pads and SiPMs on arbitrary tile faces: each pad fits its face, each SiPM sits on one pad of its own face."""
        errs = []
        if self.pads is None:
            return ["config: with `tiles` or SiPMs off the slab top, give `pads` (a list), not the shared `pad`"]
        if self.dividers:
            errs.append("dividers: only for pads on the top of a slab; use `barriers` instead")
        for i, q in enumerate(self.sipm.positions):
            if len(q) != 2:
                errs.append(f"sipm.positions[{i}]={q}: expected two in-face coordinates")
        if self.sipm.mounts is not None and len(self.sipm.mounts) != len(self.sipm.positions):
            errs.append(f"sipm.mounts: {len(self.sipm.mounts)} entries for {len(self.sipm.positions)} SiPM(s)")
        elif self.tiles is not None and self.sipm.mounts is None:
            errs.append("sipm.mounts: required with `tiles` (one {tile, face} per SiPM)")
        if errs:
            return errs
        boxes = self.tile_boxes()
        for i, (t, _) in enumerate(self.mounts()):
            if t >= len(boxes):
                errs.append(f"sipm.mounts[{i}].tile={t}: there are {len(boxes)} tile(s)")
        if errs:
            return errs
        pads = self.resolved_pads()
        for i, q in enumerate(pads):
            if q["center"] is None:
                errs.append(f"pads[{i}].at_sipm={self.pads[i].at_sipm}: only {len(self.sipm.positions)} SiPM(s)")
                continue
            if q["tile"] >= len(boxes):
                errs.append(f"pads[{i}].tile={q['tile']}: there are {len(boxes)} tile(s)")
                continue
            src = self.pads[i]
            if src.at_sipm is not None and (q["tile"], q["face"]) != self.mounts()[src.at_sipm]:
                errs.append(f"pads[{i}]: tile/face differ from those of SiPM {src.at_sipm} it follows")
            lo, hi = boxes[q["tile"]]
            axes = face_axes(q["face"])
            if any(q["center"][k] - q["size"][k] / 2 < lo[a] - 1e-6 or q["center"][k] + q["size"][k] / 2 > hi[a] + 1e-6
                   for k, a in enumerate(axes)):
                errs.append(f"pads[{i}] {q['size'][:2]} at {q['center']} does not fit on the {q['face']} face of tile {q['tile']}")
        if errs:
            return errs
        for i, (p, m) in enumerate(zip(self.sipm.positions, self.mounts())):
            hosts = [q for q in pads if (q["tile"], q["face"]) == m and all(
                abs(p[k] - q["center"][k]) + self.sipm.size[k] / 2 <= q["size"][k] / 2 + 1e-6 for k in (0, 1))]
            if len(hosts) != 1:
                errs.append(f"sipm.positions[{i}]={p}: SiPM {self.sipm.size[:2]} is not fully on a single pad on the "
                            f"{m[1]} face of tile {m[0]}")
        return errs

    def _pad_checks(self, lx: float, ly: float) -> list:
        errs = []
        rep = set(self.meshes.replace)
        if rep & {"pad", "sipm", "slab"}:
            return errs  # mesh parts: Geant4 does the overlap check
        for i, q in enumerate(self.sipm.positions):
            if len(q) != 2:
                errs.append(f"sipm.positions[{i}]={q}: expected [x, y]")
        if errs:
            return errs
        hx, hy = self.sipm.size[0] / 2, self.sipm.size[1] / 2
        if self.pads is None and self.pad.per_sipm:
            for i, q in enumerate(self.sipm.positions):
                if abs(q[0]) + hx > lx / 2 + 1e-9 or abs(q[1]) + hy > ly / 2 + 1e-9:
                    errs.append(f"sipm.positions[{i}]={q}: SiPM sticks out of the slab {[lx, ly]}")
            return errs
        rp = self.resolved_pads()
        for i, q in enumerate(rp):
            if q["center"] is None:
                errs.append(f"pads[{i}].at_sipm={self.pads[i].at_sipm}: only {len(self.sipm.positions)} SiPM(s)")
        if errs:
            return errs
        rect = lambda q: (q["center"][0] - q["size"][0] / 2, q["center"][0] + q["size"][0] / 2,
                          q["center"][1] - q["size"][1] / 2, q["center"][1] + q["size"][1] / 2)
        for i, q in enumerate(rp):
            x0, x1, y0, y1 = rect(q)
            if x0 < -lx / 2 - 1e-9 or x1 > lx / 2 + 1e-9 or y0 < -ly / 2 - 1e-9 or y1 > ly / 2 + 1e-9:
                what = "pad.size" if self.pads is None else f"pads[{i}]"
                errs.append(f"{what} {q['size'][:2]} at {q['center']} does not fit on slab.size {[lx, ly]}")
        for i, q in enumerate(self.sipm.positions):
            if not any(r[0] - 1e-9 <= q[0] - hx and q[0] + hx <= r[1] + 1e-9 and r[2] - 1e-9 <= q[1] - hy and
                       q[1] + hy <= r[3] + 1e-9 for r in map(rect, rp)):
                if self.pads is None:
                    errs.append(f"sipm.positions[{i}]={q}: SiPM {self.sipm.size[:2]} sticks out of the pad {self.pad.size[:2]}")
                else:
                    errs.append(f"sipm.positions[{i}]={q}: SiPM {self.sipm.size[:2]} is not fully on a single pad")
        for i in range(len(rp)):
            for j in range(i + 1, len(rp)):
                a, b = rect(rp[i]), rect(rp[j])
                if a[0] < b[1] - 1e-9 and b[0] < a[1] - 1e-9 and a[2] < b[3] - 1e-9 and b[2] < a[3] - 1e-9:
                    errs.append(f"pads[{i}] and pads[{j}] overlap")
        for i, d in enumerate(self.dividers):
            i0, i1 = d.between
            if not (0 <= i0 < len(rp) and 0 <= i1 < len(rp)) or i0 == i1:
                errs.append(f"dividers[{i}].between={d.between}: needs two different pad indices below {len(rp)}")
                continue
            try:
                gap = divider_gap(rect(rp[i0]), rect(rp[i1]))
            except ValueError as e:
                errs.append(f"dividers[{i}] (pads {i0}, {i1}): {e}")
                continue
            if d.thickness is not None and d.thickness > gap + 1e-9:
                errs.append(f"dividers[{i}].thickness={d.thickness} is larger than the gap {gap:g} between pads {i0} and {i1}")
        return errs

    @model_validator(mode="after")
    def _cross_checks(self):
        errs = []
        if (self.slab is None) == (self.tiles is None):
            raise ValueError("config: give exactly one of `slab` (one slab) or `tiles` (separate scintillator bodies)")
        if self.tiles is not None:
            if not self.tiles:
                raise ValueError("tiles: at least one tile is needed")
            if self.segmentation != Segmentation():
                raise ValueError("segmentation: only for a `slab`; with `tiles`, list the tiles and `barriers`")
            if "slab" in self.meshes.replace or "barriers" in self.meshes.replace:
                raise ValueError("meshes.replace: 'slab' and 'barriers' cannot be replaced with `tiles`")
        scint = [("slab.material", self.slab.material)] if self.slab else [
            (f"tiles[{i}].material", t.material) for i, t in enumerate(self.tiles)]
        scint += [(f"barriers[{i}].material", b.material) for i, b in enumerate(self.barriers)]
        for field, name in scint + [
            ("sipm.material", self.sipm.material),
            ("coupling.material", self.coupling.material),
            ("segmentation.barrier_material", self.segmentation.barrier_material),
        ]:
            if not material_path(name).is_file():
                errs.append(f"{field}: no material file {material_path(name)} for '{name}'")
        if (self.pad is None) == (self.pads is None):
            raise ValueError("config: give exactly one of `pad` (one shared pad) or `pads` (a list of pads)")
        pad_mats = [("pad.material", self.pad.material)] if self.pad else [
            (f"pads[{i}].material", q.material) for i, q in enumerate(self.pads)]
        div_mats = [(f"dividers[{i}].material", d.material) for i, d in enumerate(self.dividers) if d.type != "air"]
        for field, name in pad_mats + div_mats:
            if not material_path(name).is_file():
                errs.append(f"{field}: no material file {material_path(name)} for '{name}'")
        for i, d in enumerate(self.dividers):
            sn = d.surface_name()
            if sn and not surface_path(sn).is_file():
                errs.append(f"dividers[{i}].surface: unknown surface preset '{sn}'")
        for field, name in [("surfaces.slab", self.surfaces.slab), ("surfaces.barrier", self.surfaces.barrier)]:
            if not surface_path(name).is_file():
                known = sorted(p.stem for p in (DATA_DIR / "surfaces").glob("*.yaml"))
                errs.append(f"{field}: unknown surface preset '{name}' (known: {', '.join(known)})")
        if not self.on_slab_top():
            errs += self._face_checks()
        if self.tiles is not None:
            if errs:
                raise ValueError("; ".join(errs))
            return self
        s = self.segmentation
        lx, ly = self.slab.size[0], self.slab.size[1]
        gaps_x = (s.nx - 1) * (s.barrier_thickness + 2 * s.gap)
        gaps_y = (s.ny - 1) * (s.barrier_thickness + 2 * s.gap)
        if lx - gaps_x <= 0:
            errs.append(f"segmentation: nx={s.nx} with barriers/gaps ({gaps_x} mm) leaves no room in slab.size[0]={lx}")
        if ly - gaps_y <= 0:
            errs.append(f"segmentation: ny={s.ny} with barriers/gaps ({gaps_y} mm) leaves no room in slab.size[1]={ly}")
        if self.on_slab_top():
            errs += self._pad_checks(lx, ly)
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

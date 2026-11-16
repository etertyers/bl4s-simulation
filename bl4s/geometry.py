"""Turn a validated Config into a flat list of placed boxes (mm) plus resolved materials."""
from __future__ import annotations

import json
import re
from pathlib import Path

import yaml

from bl4s.config import DATA_DIR, Config, ConfigError, material_path

_FORMULA = re.compile(r"([A-Z][a-z]?)(\d*)")
EPS = 1e-6
WORLD_MARGIN = 10.0


def _elements() -> dict:
    return yaml.safe_load((DATA_DIR / "elements.yaml").read_text())


def resolve_material(name: str) -> dict:
    """Return {'name', 'nist'} or {'name', 'density_g_cm3', 'elements': [{symbol, Z, mass_fraction}]}."""
    p = material_path(name)
    if not p.is_file():
        raise ConfigError(f"missing material file {p}")
    d = yaml.safe_load(p.read_text())
    if "nist" in d:
        return {"name": name, "nist": d["nist"], "scintillator": bool(d.get("scintillator", False))}
    table = _elements()
    frac: dict = {}
    for comp in d["components"]:
        counts = {el: int(n or 1) for el, n in _FORMULA.findall(comp["formula"])}
        for el in counts:
            if el not in table:
                raise ConfigError(f"{p}: element '{el}' not in data/elements.yaml")
        mass = sum(table[el]["A"] * n for el, n in counts.items())
        for el, n in counts.items():
            frac[el] = frac.get(el, 0.0) + comp["mass_fraction"] * table[el]["A"] * n / mass
    total = sum(frac.values())
    if abs(total - 1.0) > 1e-3:
        raise ConfigError(f"{p}: mass fractions sum to {total:.4f}, expected 1")
    return {
        "name": name,
        "density_g_cm3": d["density_g_cm3"],
        "scintillator": bool(d.get("scintillator", False)),
        "elements": [{"symbol": el, "Z": table[el]["Z"], "mass_fraction": f / total} for el, f in frac.items()],
    }


def _box(name, kind, material, lo, hi, scint=False):
    return {
        "name": name,
        "kind": kind,
        "material": material,
        "center": [(a + b) / 2 for a, b in zip(lo, hi)],
        "half": [(b - a) / 2 for a, b in zip(lo, hi)],
        "scintillator": scint,
    }


def build_geometry(cfg: Config) -> dict:
    sx, sy, sz = cfg.slab.size
    seg = cfg.segmentation
    vols = []
    pitch = seg.barrier_thickness + 2 * seg.gap
    wx = (sx - (seg.nx - 1) * pitch) / seg.nx
    wy = (sy - (seg.ny - 1) * pitch) / seg.ny
    nseg = seg.nx * seg.ny
    for i in range(seg.nx):
        for j in range(seg.ny):
            x0 = -sx / 2 + i * (wx + pitch)
            y0 = -sy / 2 + j * (wy + pitch)
            name = "Slab" if nseg == 1 else f"Seg_{i}_{j}"
            vols.append(_box(name, "segment", cfg.slab.material, (x0, y0, -sz), (x0 + wx, y0 + wy, 0.0), True))
    if seg.barrier_thickness > 0:
        for i in range(seg.nx - 1):
            xb = -sx / 2 + (i + 1) * wx + i * pitch + seg.gap
            vols.append(_box(f"Barrier_x{i}", "barrier", seg.barrier_material,
                             (xb, -sy / 2, -sz), (xb + seg.barrier_thickness, sy / 2, 0.0)))
        for j in range(seg.ny - 1):
            yb = -sy / 2 + (j + 1) * wy + j * pitch + seg.gap
            vols.append(_box(f"Barrier_y{j}", "barrier", seg.barrier_material,
                             (-sx / 2, yb, -sz), (sx / 2, yb + seg.barrier_thickness, 0.0)))
    px, py, pz = cfg.pad.size
    vols.append(_box("Pad", "pad", cfg.pad.material, (-px / 2, -py / 2, 0.0), (px / 2, py / 2, pz)))
    hx, hy, hz = (v / 2 for v in cfg.sipm.size)
    ct = cfg.coupling.thickness
    for k, (x, y) in enumerate(cfg.sipm.positions):
        z0 = pz
        if ct > 0:
            vols.append(_box(f"Coupling_{k}", "coupling", cfg.coupling.material,
                             (x - hx, y - hy, z0), (x + hx, y + hy, z0 + ct)))
            z0 += ct
        vols.append(_box(f"SiPM_{k}", "sipm", cfg.sipm.material,
                         (x - hx, y - hy, z0), (x + hx, y + hy, z0 + 2 * hz)))
    ext = [0.0, 0.0, 0.0]
    for v in vols:
        for a in range(3):
            ext[a] = max(ext[a], abs(v["center"][a]) + v["half"][a])
    for a in range(3):
        ext[a] = max(ext[a], abs(cfg.source.position[a]))
    world_half = [e + WORLD_MARGIN for e in ext]
    names = {"air"} | {v["material"] for v in vols}
    return {
        "world": {"material": "air", "half": world_half},
        "materials": {n: resolve_material(n) for n in sorted(names)},
        "surfaces": {"slab": cfg.surfaces.slab, "barrier": cfg.surfaces.barrier},
        "coupling": cfg.coupling.model_dump(),
        "volumes": vols,
    }


def find_overlaps(volumes: list) -> list:
    """Pairs of boxes that share volume (touching faces are fine)."""
    out = []
    for i, a in enumerate(volumes):
        for b in volumes[i + 1:]:
            if all(
                abs(a["center"][k] - b["center"][k]) < a["half"][k] + b["half"][k] - EPS for k in range(3)
            ):
                out.append((a["name"], b["name"]))
    return out


def write_geometry(cfg: Config, path) -> dict:
    geo = build_geometry(cfg)
    Path(path).write_text(json.dumps(geo, indent=1))
    return geo

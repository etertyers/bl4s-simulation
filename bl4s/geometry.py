"""Turn a validated Config into a flat list of placed boxes (mm) plus resolved materials."""
from __future__ import annotations

import copy
import json
import re
from pathlib import Path

import yaml

from bl4s.config import (DATA_DIR, FACES, Config, ConfigError, divider_gap, face_axes, material_path, surface_path)
from bl4s.optics import parse_material_optics, parse_surface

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
        return {"name": name, "nist": d["nist"], "scintillator": bool(d.get("scintillator", False)),
                "optics": parse_material_optics(p, d.get("optics"))}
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
        "optics": parse_material_optics(p, d.get("optics")),
        "elements": [{"symbol": el, "Z": table[el]["Z"], "mass_fraction": f / total} for el, f in frac.items()],
    }


def resolve_surface(name: str) -> dict:
    p = surface_path(name)
    if not p.is_file():
        raise ConfigError(f"missing surface file {p}")
    return parse_surface(p, yaml.safe_load(p.read_text()))


def _box(name, kind, material, lo, hi, scint=False):
    return {
        "name": name,
        "kind": kind,
        "material": material,
        "center": [(a + b) / 2 for a, b in zip(lo, hi)],
        "half": [(b - a) / 2 for a, b in zip(lo, hi)],
        "scintillator": scint,
    }


def face_box(face: str, w0: float, u: float, v: float, hu: float, hv: float, t: float):
    """(lo, hi) of a box of in-plane half sizes hu, hv centred on (u, v), growing outwards by t from the plane at w0."""
    n, sign = FACES[face]
    a, b = face_axes(face)
    lo, hi = [0.0] * 3, [0.0] * 3
    lo[a], hi[a] = u - hu, u + hu
    lo[b], hi[b] = v - hv, v + hv
    lo[n], hi[n] = (w0, w0 + t) if sign > 0 else (w0 - t, w0)
    return tuple(lo), tuple(hi)


def _slab_volumes(cfg: Config, replace: set) -> list:
    """Segments and the barriers between them for the single (optionally segmented) slab."""
    sx, sy, sz = cfg.slab.size
    seg = cfg.segmentation
    vols = []
    pitch = seg.barrier_thickness + 2 * seg.gap
    wx = (sx - (seg.nx - 1) * pitch) / seg.nx
    wy = (sy - (seg.ny - 1) * pitch) / seg.ny
    nseg = seg.nx * seg.ny
    if nseg > 64:
        raise ConfigError(f"segmentation: {nseg} segments, at most 64 are supported (origin tracking uses a 64-bit mask)")
    for i in range(seg.nx if "slab" not in replace else 0):
        for j in range(seg.ny):
            x0 = -sx / 2 + i * (wx + pitch)
            y0 = -sy / 2 + j * (wy + pitch)
            name = "Slab" if nseg == 1 else f"Seg_{i}_{j}"
            vols.append(_box(name, "segment", cfg.slab.material, (x0, y0, -sz), (x0 + wx, y0 + wy, 0.0), True))
            vols[-1]["segment_index"] = i * seg.ny + j
    if seg.barrier_thickness > 0 and not replace & {"slab", "barriers"}:
        for i in range(seg.nx - 1):
            xb = -sx / 2 + (i + 1) * wx + i * pitch + seg.gap
            vols.append(_box(f"Barrier_x{i}", "barrier", seg.barrier_material,
                             (xb, -sy / 2, -sz), (xb + seg.barrier_thickness, sy / 2, 0.0)))
        for j in range(seg.ny - 1):
            yb = -sy / 2 + (j + 1) * wy + j * pitch + seg.gap
            vols.append(_box(f"Barrier_y{j}", "barrier", seg.barrier_material,
                             (-sx / 2, yb, -sz), (sx / 2, yb + seg.barrier_thickness, 0.0)))
    return vols


def build_geometry(cfg: Config) -> dict:
    replace = set(cfg.meshes.replace)
    if cfg.tiles is None:
        vols = _slab_volumes(cfg, replace)
    else:
        if len(cfg.tiles) > 64:
            raise ConfigError(f"tiles: {len(cfg.tiles)} tiles, at most 64 are supported (origin tracking uses a 64-bit mask)")
        vols = []
        for i, (lo, hi) in enumerate(cfg.tile_boxes()):
            vols.append(_box(f"Tile_{i}", "segment", cfg.tiles[i].material, lo, hi, True))
            vols[-1]["segment_index"] = i
    for i, b in enumerate(cfg.barriers):
        lo = [c - s / 2 for c, s in zip(b.position, b.size)]
        hi = [c + s / 2 for c, s in zip(b.position, b.size)]
        vols.append(_box(f"Barrier_{i}", "barrier", b.material, lo, hi))
        vols[-1]["all_faces"] = True  # an independent box: pads and SiPMs get the barrier surface towards it too
    hx, hy, hz = (v / 2 for v in cfg.sipm.size)
    pads = cfg.resolved_pads()
    boxes = cfg.tile_boxes()

    def face_plane(tile, face):
        n, sign = FACES[face]
        return boxes[tile][1 if sign > 0 else 0][n]

    if "pad" not in replace:
        for q in pads:
            (cu, cv), (qu, qv, qt) = q["center"], q["size"]
            vols.append(_box(q["name"], "pad", q["material"], *face_box(
                q["face"], face_plane(q["tile"], q["face"]), cu, cv, qu / 2, qv / 2, qt)))
    ct = cfg.coupling.thickness
    mounts = cfg.mounts()

    def pad_top(k):
        """Thickness of the pad under SiPM k: the SiPM stack starts there."""
        u, v = cfg.sipm.positions[k]
        for q in pads:
            if (q["tile"], q["face"]) == mounts[k] and abs(u - q["center"][0]) <= q["size"][0] / 2 + 1e-9 \
                    and abs(v - q["center"][1]) <= q["size"][1] / 2 + 1e-9:
                return q["size"][2]
        return pads[0]["size"][2]

    stack_top = {}
    for k, (u, v) in enumerate(cfg.sipm.positions):
        tile, face = mounts[k]
        sign = FACES[face][1]
        w = face_plane(tile, face) + sign * pad_top(k)
        d = pad_top(k)  # distance from the face
        if ct > 0 and "coupling" not in replace:
            vols.append(_box(f"Coupling_{k}", "coupling", "coupling_layer", *face_box(face, w, u, v, hx, hy, ct)))
            w += sign * ct
            d += ct
        if "sipm" not in replace:
            vols.append(_box(f"SiPM_{k}", "sipm", cfg.sipm.material, *face_box(face, w, u, v, hx, hy, 2 * hz)))
            vols[-1]["sipm_index"] = k
            if cfg.tiles is not None:
                vols[-1]["host_segment"] = tile
        stack_top[k] = d + 2 * hz
    div_surfaces = {}
    if not replace & {"pad", "sipm", "slab"}:
        for i, d in enumerate(cfg.dividers):
            if d.type == "air":
                continue
            qa, qb = (pads[j] for j in d.between)
            ra = (qa["center"][0] - qa["size"][0] / 2, qa["center"][0] + qa["size"][0] / 2,
                  qa["center"][1] - qa["size"][1] / 2, qa["center"][1] + qa["size"][1] / 2)
            rb = (qb["center"][0] - qb["size"][0] / 2, qb["center"][0] + qb["size"][0] / 2,
                  qb["center"][1] - qb["size"][1] / 2, qb["center"][1] + qb["size"][1] / 2)
            gap = divider_gap(ra, rb)
            t = d.thickness if d.thickness is not None else gap
            # height: the tallest of the two pads' stacks (pad top, or SiPM top where a SiPM sits on it)
            top = max(qa["size"][2], qb["size"][2])
            for k, (x, y) in enumerate(cfg.sipm.positions):
                if pad_top(k) in (qa["size"][2], qb["size"][2]) and any(
                        abs(x - q["center"][0]) <= q["size"][0] / 2 + 1e-9 and abs(y - q["center"][1]) <= q["size"][1] / 2 + 1e-9
                        for q in (qa, qb)):
                    top = max(top, stack_top[k])
            if max(ra[0] - rb[1], rb[0] - ra[1]) > 1e-9:  # separated along x: the wall is a plate normal to x
                x_mid = (min(ra[1], rb[1]) + max(ra[0], rb[0])) / 2
                y0, y1 = (-cfg.slab.size[1] / 2, cfg.slab.size[1] / 2) if d.span == "slab" else (min(ra[2], rb[2]), max(ra[3], rb[3]))
                lo = (x_mid - t / 2, y0, 0.0)
                hi = (x_mid + t / 2, y1, top)
            else:  # separated along y
                y_mid = (min(ra[3], rb[3]) + max(ra[2], rb[2])) / 2
                x0, x1 = (-cfg.slab.size[0] / 2, cfg.slab.size[0] / 2) if d.span == "slab" else (min(ra[0], rb[0]), max(ra[1], rb[1]))
                lo = (x0, y_mid - t / 2, 0.0)
                hi = (x1, y_mid + t / 2, top)
            sname = d.surface_name()
            vols.append(_box(f"Divider_{i}", "divider", d.material, lo, hi))
            vols[-1]["surface"] = sname
            div_surfaces[sname] = resolve_surface(sname)
    # Mesh parts (STL). Their bounding box feeds the world size; the real overlap check is Geant4's.
    from bl4s.mesh import bounding_box, read_stl

    used = {v["name"] for v in vols}
    for part in cfg.meshes.parts:
        if part.name in used:
            raise ConfigError(f"meshes: part name '{part.name}' clashes with a parametric volume")
        lo, hi = bounding_box(read_stl(part.path()), part.scale, part.offset)
        v = _box(part.name, part.kind, part.material, lo, hi, part.kind == "segment")
        v.update({"mesh": str(part.path()), "scale": part.scale, "offset": list(part.offset)})
        if part.kind == "barrier" and cfg.tiles is not None:
            v["all_faces"] = True
        if part.kind == "segment":
            v["segment_index"] = part.segment_index
        if part.kind == "sipm":
            v["sipm_index"] = part.sipm_index
        vols.append(v)
    if not any(v["kind"] == "segment" for v in vols):
        raise ConfigError("geometry has no scintillator segment")
    if not any(v["kind"] == "sipm" for v in vols):
        raise ConfigError("geometry has no SiPM")
    ext = [0.0, 0.0, 0.0]
    for v in vols:
        for a in range(3):
            ext[a] = max(ext[a], abs(v["center"][a]) + v["half"][a])
    for pt in cfg.source.extent_points():
        for a in range(3):
            ext[a] = max(ext[a], abs(pt[a]))
    world_half = [e + WORLD_MARGIN for e in ext]
    names = ({"air"} | {v["material"] for v in vols}) - {"coupling_layer"}
    materials = {n: resolve_material(n) for n in sorted(names)}
    if cfg.coupling.thickness > 0:
        # Generic coupling layer: the chosen base material, but with the index and absorption length from the config.
        c = cfg.coupling
        layer = copy.deepcopy(resolve_material(c.material))
        layer["name"] = "coupling_layer"
        layer["optics"] = {
            "rindex": [[250.0, c.index], [800.0, c.index]],
            "abs_length_mm": [[250.0, c.absorption_length], [800.0, c.absorption_length]],
        }
        materials["coupling_layer"] = layer
    _check_optics(cfg, materials)
    return {
        "world": {"material": "air", "half": world_half},
        "materials": materials,
        "surfaces": {"slab": resolve_surface(cfg.surfaces.slab), "barrier": resolve_surface(cfg.surfaces.barrier)},
        "divider_surfaces": div_surfaces,
        "coupling": cfg.coupling.model_dump(),
        "volumes": vols,
    }


def _check_optics(cfg: Config, materials: dict) -> None:
    errs = []
    if cfg.tiles is not None:
        scint = [(f"tiles[{i}].material", t.material) for i, t in enumerate(cfg.tiles)]
    else:
        scint = [("slab.material", cfg.slab.material)] if "slab" not in cfg.meshes.replace else []
    scint += [(f"meshes part '{p.name}' material", p.material) for p in cfg.meshes.parts if p.kind == "segment"]
    for field, name in scint:
        m = materials[name]
        if not m["scintillator"] or not (m["optics"] or {}).get("scintillation"):
            errs.append(f"{field} '{name}' has no scintillation properties (data/materials/{name}.yaml)")
    optical = [(f"pad {q['name']} material", q["material"]) for q in cfg.resolved_pads()]
    optical += [("sipm.material", cfg.sipm.material), ("air (world)", "air")]
    optical += [(f"meshes part '{p.name}' material", p.material) for p in cfg.meshes.parts if p.kind in ("pad", "coupling", "sipm")]
    for field, name in optical:
        if not materials[name]["optics"]:
            errs.append(f"{field} '{name}' has no optics block (refractive index) in data/materials/{name}.yaml")
    if errs:
        raise ConfigError("; ".join(errs))


def find_overlaps(volumes: list) -> list:
    """Pairs of boxes that share volume (touching faces are fine)."""
    out = []
    for i, a in enumerate(volumes):
        for b in volumes[i + 1:]:
            if "mesh" in a or "mesh" in b:
                continue  # mesh parts are checked by Geant4 (CheckOverlaps) when the geometry is built
            if all(
                abs(a["center"][k] - b["center"][k]) < a["half"][k] + b["half"][k] - EPS for k in range(3)
            ):
                out.append((a["name"], b["name"]))
    return out


def write_geometry(cfg: Config, path) -> dict:
    geo = build_geometry(cfg)
    Path(path).write_text(json.dumps(geo, indent=1))
    return geo

"""STEP <-> config round trip with Onshape (checkpoint 15), using gmsh's OpenCASCADE reader (conda-forge `python-gmsh`).

import: read every solid of a STEP file (units converted to mm by OpenCASCADE from the units the file declares: Onshape
files are in metres; assembly instance transforms are applied by the reader), give each part a role by name, and build
a config from the part boxes. Parts must be boxes (checked by volume): curved parts go through the STL route
(docs/onshape_export.md). Electronics, wires and the casing are skipped (role `ignore`).

Two layouts come out: one `slab` (optionally segmented) with everything on its top face, or (checkpoint 19) separate
`tiles` with independent `barriers` and pads/SiPMs on any tile face.
export: write a config's boxes as one STEP file, one named part each, for importing into Onshape.
"""
from __future__ import annotations

import contextlib
import ctypes
import os
import re
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

import yaml

from bl4s.config import (DATA_DIR, FACES, REPO, ConfigError, divider_gap, face_axes, material_path, parse_config,
                         surface_path)

ROLES = ("scintillator", "pad", "sipm", "barrier", "reflector", "coupling", "ignore")
# First match wins (case-insensitive search in the part name). Anything else needs an entry in the mapping YAML.
# The first rule skips the readout electronics, wiring and casing of a full assembly.
CASE_PARTS = ("walls", "bottom")  # casing parts that --include-case brings in as passive PLA meshes
DEFAULT_RULES = [
    (r"\b(esp32|pcb|wroom|wires?|cable|header|usb|uart|cp2102|regulator|button|led|connector|casing|case|enclosure|lid|"
     r"screw)\b|^(walls|bottom)( #\d+)?$", "ignore"),
    (r"sipm|mppc|photodiode|pmt|photomultiplier", "sipm"),
    (r"coupl|grease|glue|adhesive|cement", "coupling"),
    (r"reflector|reflective|wrap|foil|tyvek|ptfe|esr|mirror", "reflector"),
    (r"barrier|divider|separator|septum|wall", "barrier"),
    (r"pad|cookie|interface", "pad"),
    (r"scintillator|slab|tile|segment|plastic|\bej-?\d|\bbc-?\d", "scintillator"),
]
EPS = 1e-4  # mm
DEFAULT_MATERIAL = {"scintillator": "polystyrene_ppo_popop", "pad": "silicone", "sipm": "silicon", "coupling": "silicone"}


@dataclass
class Part:
    name: str  # unique within the file: duplicates get " #1", " #2", ...
    lo: tuple
    hi: tuple
    volume: float
    base: str = ""  # the name in the file
    tag: int = -1  # gmsh volume tag (stable for one file), used to mesh the part again

    @property
    def size(self):
        return tuple(h - l for l, h in zip(self.lo, self.hi))

    @property
    def centre(self):
        return tuple((h + l) / 2 for l, h in zip(self.lo, self.hi))

    def is_box(self) -> bool:
        s = self.size
        return abs(s[0] * s[1] * s[2] - self.volume) <= 1e-4 * self.volume


@contextlib.contextmanager
def _quiet():
    """Silence OpenCASCADE's progress text, which it writes straight to the C-level stdout/stderr."""
    sys.stdout.flush()
    sys.stderr.flush()
    saved = [os.dup(1), os.dup(2)]
    null = os.open(os.devnull, os.O_WRONLY)
    try:
        os.dup2(null, 1)
        os.dup2(null, 2)
        yield
    finally:
        ctypes.CDLL(None).fflush(None)  # push buffered C/C++ output into /dev/null before the fds are restored
        os.dup2(saved[0], 1)
        os.dup2(saved[1], 2)
        for fd in (*saved, null):
            os.close(fd)


def _gmsh():
    try:
        import gmsh
    except ImportError:
        raise ConfigError("STEP import needs gmsh: `micromamba install -c conda-forge python-gmsh` "
                          "(it is listed in environment.yml)") from None
    return gmsh


@contextlib.contextmanager
def _model(path: Path):
    """gmsh with the STEP file loaded, in mm."""
    gmsh = _gmsh()
    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.option.setString("Geometry.OCCTargetUnit", "MM")  # convert from whatever length unit the file declares
        gmsh.option.setNumber("Geometry.OCCImportLabels", 1)
        try:
            with _quiet():
                gmsh.model.occ.importShapes(str(path))
                gmsh.model.occ.synchronize()
        except Exception as e:
            raise ConfigError(f"{path}: cannot read STEP file ({e})") from None
        yield gmsh
    finally:
        gmsh.finalize()


def unique_names(names: list) -> list:
    """Duplicate names become "name #1", "name #2", ... in order; unique names stay."""
    count = {n: names.count(n) for n in names}
    seen: dict = {}
    out = []
    for n in names:
        if count[n] == 1:
            out.append(n)
            continue
        seen[n] = seen.get(n, 0) + 1
        out.append(f"{n} #{seen[n]}")
    if len(set(out)) != len(out):
        raise ConfigError(f"part names clash after numbering duplicates: {sorted(out)}; rename the parts in the CAD file")
    return out


def read_step(path) -> list:
    """Solids of a STEP file as Parts in mm, in file order. Names are the STEP product names (of an assembly: the
    instance's part, with its placement applied); duplicates are numbered."""
    path = Path(path)
    if not path.is_file():
        raise ConfigError(f"STEP file not found: {path}")
    with _model(path) as gmsh:
        parts = []
        for dim, tag in gmsh.model.getEntities(3):
            name = gmsh.model.getEntityName(dim, tag).split("/")[-1].strip() or f"part_{tag}"
            b = gmsh.model.getBoundingBox(dim, tag)
            parts.append(Part(name, tuple(b[:3]), tuple(b[3:]), gmsh.model.occ.getMass(dim, tag), name, tag))
    if not parts:
        raise ConfigError(f"{path}: no solid bodies found")
    # gmsh grows bounding boxes by its tolerance (~1e-7 mm); round to 1 nm
    names = unique_names([p.name for p in parts])
    return [Part(n, tuple(round(v, 6) for v in p.lo), tuple(round(v, 6) for v in p.hi), p.volume, p.base, p.tag)
            for n, p in zip(names, parts)]


# ---- roles -----------------------------------------------------------------------------------------------------

def load_mapping(path) -> dict:
    """Mapping YAML: `parts: {"Part name": role | {role, material, surface}}`. A key starting with `re:` is a regex."""
    path = Path(path)
    if not path.is_file():
        raise ConfigError(f"mapping file not found: {path}")
    d = yaml.safe_load(path.read_text()) or {}
    if not isinstance(d, dict) or set(d) - {"parts"} or not isinstance(d.get("parts", {}), dict):
        raise ConfigError(f"{path}: expected a mapping with a single key `parts`")
    out = {}
    for key, v in d.get("parts", {}).items():
        v = {"role": v} if isinstance(v, str) else dict(v or {})
        if v.get("role") not in ROLES:
            raise ConfigError(f"{path}: part '{key}': role {v.get('role')!r} not in {list(ROLES)}")
        extra = set(v) - {"role", "material", "surface"}
        if extra:
            raise ConfigError(f"{path}: part '{key}': unknown keys {sorted(extra)}")
        if "material" in v and not material_path(v["material"]).is_file():
            raise ConfigError(f"{path}: part '{key}': no material file for '{v['material']}'")
        if "surface" in v and not surface_path(v["surface"]).is_file():
            raise ConfigError(f"{path}: part '{key}': unknown surface preset '{v['surface']}'")
        out[str(key)] = v
    return out


def assign_roles(parts: list, mapping: dict | None = None) -> list:
    """[(Part, {role, material?, surface?})]. Mapping entries (exact name, numbered or not, then `re:` patterns) beat
    the default name rules. A part with no match is an error that lists the names to map."""
    mapping = mapping or {}
    out, unknown = [], []
    for p in parts:
        spec = mapping.get(p.name) or mapping.get(p.base)
        if spec is None:
            spec = next((v for k, v in mapping.items() if k.startswith("re:") and re.search(k[3:], p.name, re.I)), None)
        if spec is None:
            role = next((r for pat, r in DEFAULT_RULES if re.search(pat, p.name, re.I)), None)
            if role is None:
                unknown.append(p.name)
                continue
            spec = {"role": role}
        out.append((p, spec))
    if unknown:
        raise ConfigError(f"no role for part(s) {unknown}: name them after their role (scintillator, pad, sipm, barrier, "
                          f"reflector) or list them in a mapping YAML (`parts: {{\"{unknown[0]}\": scintillator}}`, "
                          f"roles {list(ROLES)})")
    return out


# ---- STEP -> config --------------------------------------------------------------------------------------------

def _uniform(vals, what):
    if max(vals) - min(vals) > EPS:
        raise ConfigError(f"{what} differ ({sorted(set(round(v, 4) for v in vals))}); the config has one value for all")
    return vals[0]


def _grid(intervals):
    """Distinct (lo, hi) intervals sorted by lo."""
    out = []
    for lo, hi in sorted(intervals):
        if not out or abs(out[-1][0] - lo) > EPS or abs(out[-1][1] - hi) > EPS:
            out.append((lo, hi))
    return out


def _require_boxes(by: dict, source_name: str, roles=None) -> None:
    for role, items in by.items():
        for p, _ in items:
            if (roles is None or role in roles) and not p.is_box():
                raise ConfigError(f"{source_name}: part '{p.name}' ({role}) is not a box (volume {p.volume:.4g} mm3, "
                                  f"bounding box {p.size[0] * p.size[1] * p.size[2]:.4g} mm3). Only boxes are imported "
                                  f"into a parametric config; export curved parts as STL (docs/onshape_export.md)")


def _is_slab_layout(by: dict) -> bool:
    """One slab (grid of segments) with every pad and SiPM on top and barriers filling it: the original config form.
    Anything else (bottom or side pads, barriers reaching past the scintillator) is imported as separate tiles."""
    scint = [p for p, _ in by["scintillator"]]
    lo = [min(p.lo[a] for p in scint) for a in range(3)]
    hi = [max(p.hi[a] for p in scint) for a in range(3)]
    if any(p.lo[2] < hi[2] - EPS for p, _ in by["pad"] + by["sipm"]):
        return False
    for p, _ in by.get("barrier", []) + by.get("reflector", []):
        if p.hi[2] > hi[2] + EPS:
            if p.lo[2] < hi[2] - EPS:  # starts inside the slab and sticks out: not a divider
                return False
            continue
        full = [abs(p.lo[a] - lo[a]) < EPS and abs(p.hi[a] - hi[a]) < EPS for a in range(3)]
        if not (full[2] and (full[0] or full[1])):
            return False
    return True


def parts_to_config(assigned: list, source_name: str = "STEP") -> tuple[dict, dict]:
    """(config dict, report). The frame is shifted so the scintillator is centred in x, y with its top at z = 0."""
    by = {}
    for p, spec in assigned:
        if spec["role"] != "ignore":
            by.setdefault(spec["role"], []).append((p, spec))
    for role in ("scintillator", "pad", "sipm"):
        if not by.get(role):
            raise ConfigError(f"{source_name}: no part with role '{role}' (found roles: {sorted(by)})")
    names = [p.base or p.name for p, _ in assigned]
    warnings = [f"{names.count(n)} parts are named '{n}': numbered '{n} #1' .. '{n} #{names.count(n)}'"
                for n in dict.fromkeys(names) if names.count(n) > 1]
    ignored = [p.name for p, spec in assigned if spec["role"] == "ignore"]
    layout = _slab_config if _is_slab_layout(by) else _tiles_config
    cfg, shift = layout(by, source_name, warnings)
    cfg["source"] = {"type": "beam", "particle": "mu-", "momentum_MeV": 1000, "hit": [0.0, 0.0],
                     "direction": [0, 0, -1], "start_z": 50}
    cfg["run"] = {"events": 100, "threads": 4, "seed": 12345}
    report = {"shift_mm": [round(v, 6) + 0.0 for v in shift], "parts": {p.name: spec["role"] for p, spec in assigned},
              "ignored": ignored, "warnings": warnings}
    return cfg, report


def _slab_config(by: dict, source_name: str, warnings: list) -> tuple[dict, tuple]:
    _require_boxes(by, source_name)
    scint = [p for p, _ in by["scintillator"]]
    lo = [min(p.lo[a] for p in scint) for a in range(3)]
    hi = [max(p.hi[a] for p in scint) for a in range(3)]
    shift = ((lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, hi[2])
    sh = lambda p: ([p.lo[a] - shift[a] for a in range(3)], [p.hi[a] - shift[a] for a in range(3)])
    r = lambda v: round(v, 6)
    cfg: dict = {}
    seg_barrier = {"surface": "ptfe", "material": "ptfe"}
    # --- slab and segments
    xs = _grid([(sh(p)[0][0], sh(p)[1][0]) for p in scint])
    ys = _grid([(sh(p)[0][1], sh(p)[1][1]) for p in scint])
    if len(xs) * len(ys) != len(scint):
        raise ConfigError(f"{source_name}: the {len(scint)} scintillator parts do not form a regular nx x ny grid")
    width_x = _uniform([h - l for l, h in xs], "segment widths in x")
    width_y = _uniform([h - l for l, h in ys], "segment widths in y")
    pitch_x = _uniform([xs[i + 1][0] - xs[i][1] for i in range(len(xs) - 1)] or [0.0], "segment gaps in x")
    pitch_y = _uniform([ys[j + 1][0] - ys[j][1] for j in range(len(ys) - 1)] or [0.0], "segment gaps in y")
    if len(xs) > 1 and len(ys) > 1 and abs(pitch_x - pitch_y) > EPS:
        raise ConfigError(f"{source_name}: segment gaps differ between x ({pitch_x}) and y ({pitch_y})")
    gap_total = pitch_x if len(xs) > 1 else pitch_y
    sx, sy, sz = (r(hi[a] - lo[a]) for a in range(3))
    cfg["slab"] = {"size": [sx, sy, sz], "material": by["scintillator"][0][1].get("material", DEFAULT_MATERIAL["scintillator"])}
    slab_lo_z = -sz
    # --- barriers between segments (below the slab top) and dividers (above it)
    seg_bars, dividers = [], []
    for p, spec in by.get("barrier", []) + by.get("reflector", []):
        (l, h) = sh(p)
        (seg_bars if h[2] <= EPS else dividers).append((p, spec, l, h))
    thick = 0.0
    if seg_bars:
        horiz = [(l[0], h[0]) for _, _, l, h in seg_bars]
        thick = _uniform([b - a for a, b in horiz], "barrier thicknesses") if len(xs) > 1 else \
            _uniform([h[1] - l[1] for _, _, l, h in seg_bars], "barrier thicknesses")
        for _, spec, _, _ in seg_bars:
            seg_barrier.update({k: v for k, v in spec.items() if k in ("surface", "material")})
        expected = (len(xs) - 1) + (len(ys) - 1)
        if len(seg_bars) != expected:
            raise ConfigError(f"{source_name}: {len(seg_bars)} barrier part(s) between segments, expected {expected} "
                              f"for a {len(xs)} x {len(ys)} grid")
    elif len(xs) * len(ys) > 1:
        thick = 0.0
    if len(xs) * len(ys) > 1:
        gap = (gap_total - thick) / 2
        if gap < -EPS:
            raise ConfigError(f"{source_name}: barrier thickness {thick} is larger than the gap {gap_total} between segments")
        cfg["segmentation"] = {"nx": len(xs), "ny": len(ys), "barrier_thickness": r(thick), "gap": r(max(gap, 0.0)),
                               "barrier_material": seg_barrier["material"]}
        cfg["surfaces"] = {"slab": "bare", "barrier": seg_barrier["surface"]}
    # --- pads
    pads = []
    for p, spec in by["pad"]:
        l, h = sh(p)
        if abs(l[2]) > EPS:
            raise ConfigError(f"{source_name}: pad '{p.name}' starts at z = {l[2]:.4g} mm, not on the scintillator top")
        pads.append({"size": [r(h[a] - l[a]) for a in range(3)], "centre": [(l[0] + h[0]) / 2, (l[1] + h[1]) / 2],
                     "material": spec.get("material", DEFAULT_MATERIAL["pad"])})
    pads.sort(key=lambda q: (q["centre"][0], q["centre"][1]))
    # --- SiPMs and coupling
    sip = []
    for p, spec in by["sipm"]:
        l, h = sh(p)
        sip.append((l, h, spec.get("material", DEFAULT_MATERIAL["sipm"])))
    sip.sort(key=lambda s: ((s[0][0] + s[1][0]) / 2, (s[0][1] + s[1][1]) / 2))
    ssize = [_uniform([s[1][a] - s[0][a] for s in sip], f"SiPM sizes (axis {a})") for a in range(3)]
    pos = [[r((s[0][0] + s[1][0]) / 2), r((s[0][1] + s[1][1]) / 2)] for s in sip]
    pad_of = []
    for s in sip:
        host = [i for i, q in enumerate(pads)
                if all(abs(q["centre"][a] - (s[0][a] + s[1][a]) / 2) + (s[1][a] - s[0][a]) / 2 <= q["size"][a] / 2 + EPS for a in (0, 1))]
        if len(host) != 1:
            raise ConfigError(f"{source_name}: SiPM at {[r((s[0][a] + s[1][a]) / 2) for a in (0, 1)]} is not fully on exactly one pad")
        pad_of.append(host[0])
    gaps = [s[0][2] - pads[pad_of[k]]["size"][2] for k, s in enumerate(sip)]
    ct = _uniform(gaps, "gaps between pad top and SiPM bottom")
    if ct < -EPS:
        raise ConfigError(f"{source_name}: a SiPM starts below the pad top")
    ct = max(ct, 0.0)
    coup = by.get("coupling", [])
    if coup:
        ctp = _uniform([sh(p)[1][2] - sh(p)[0][2] for p, _ in coup], "coupling part thicknesses")
        if abs(ctp - ct) > EPS:
            raise ConfigError(f"{source_name}: coupling parts are {ctp} mm thick but the SiPMs sit {ct} mm above the pads")
    elif ct > EPS:
        raise ConfigError(f"{source_name}: SiPMs float {ct:.4g} mm above the pads: add a part with role 'coupling' or move them")
    cfg["sipm"] = {"size": [r(v) for v in ssize], "positions": pos, "material": sip[0][2]}
    cfg["coupling"] = {"thickness": r(ct), "index": 1.46, "absorption_length": 1000.0}
    if coup:
        cfg["coupling"]["material"] = coup[0][1].get("material", DEFAULT_MATERIAL["coupling"])
    if len(pads) == 1 and all(abs(c) < EPS for c in pads[0]["centre"]):
        cfg["pad"] = {"size": pads[0]["size"], "material": pads[0]["material"]}
    else:
        cfg["pads"] = [{"size": q["size"], "position": [r(q["centre"][0]), r(q["centre"][1])], "material": q["material"]}
                       for q in pads]
    # dividers: walls above the slab between two pads
    divs = []
    for p, spec, l, h in dividers:
        def rect(q):
            return (q["centre"][0] - q["size"][0] / 2, q["centre"][0] + q["size"][0] / 2,
                    q["centre"][1] - q["size"][1] / 2, q["centre"][1] + q["size"][1] / 2)
        found = None
        for i in range(len(pads)):
            for j in range(len(pads)):
                if i >= j:
                    continue
                ra, rb = rect(pads[i]), rect(pads[j])
                try:
                    divider_gap(ra, rb)
                except ValueError:
                    continue
                if max(ra[0] - rb[1], rb[0] - ra[1]) > 0:  # separated along x
                    ok = min(ra[1], rb[1]) - EPS <= l[0] and h[0] <= max(ra[0], rb[0]) + EPS
                    length, ext = (l[1], h[1]), (min(ra[2], rb[2]), max(ra[3], rb[3]))
                    slab_ext = (-sy / 2, sy / 2)
                else:
                    ok = min(ra[3], rb[3]) - EPS <= l[1] and h[1] <= max(ra[2], rb[2]) + EPS
                    length, ext = (l[0], h[0]), (min(ra[0], rb[0]), max(ra[1], rb[1]))
                    slab_ext = (-sx / 2, sx / 2)
                if ok:
                    span = "pads" if all(abs(a - b) < EPS for a, b in zip(length, ext)) else \
                        "slab" if all(abs(a - b) < EPS for a, b in zip(length, slab_ext)) else None
                    if span is None:
                        raise ConfigError(f"{source_name}: divider '{p.name}' reaches {length} along its length; it must "
                                          f"match the pads {ext} or the slab {slab_ext}")
                    found = (i, j, span)
        if not found:
            raise ConfigError(f"{source_name}: part '{p.name}' (above the slab) does not sit between two pads")
        d = {"between": [found[0], found[1]], "type": "reflective" if spec["role"] == "reflector" else "opaque",
             "thickness": r(min(h[a] - l[a] for a in (0, 1))), "span": found[2]}
        d.update({k: v for k, v in spec.items() if k in ("material", "surface")})
        divs.append(d)
    if divs:
        if "pads" not in cfg:  # dividers index into a pads list
            cfg["pads"] = [{"size": cfg["pad"]["size"], "position": [0.0, 0.0], "material": cfg["pad"]["material"]}]
            del cfg["pad"]
        cfg["dividers"] = divs
    cfg.setdefault("surfaces", {"slab": "bare", "barrier": "ptfe"})
    return cfg, shift


BARRIER_MIN_FILL = 0.95  # a barrier filling at least this share of its bounding box (rounded ends) is imported as that box


def _inside(inner_lo, inner_hi, outer_lo, outer_hi, axes) -> bool:
    return all(outer_lo[a] - EPS <= inner_lo[a] and inner_hi[a] <= outer_hi[a] + EPS for a in axes)


def _faces_under(p_lo, p_hi, b_lo, b_hi) -> list:
    """[(face, gap)] for every face of box b that box p stands on (p within the face, at or beyond its plane)."""
    out = []
    for face, (n, sign) in FACES.items():
        gap = p_lo[n] - b_hi[n] if sign > 0 else b_lo[n] - p_hi[n]
        if gap >= -EPS and _inside(p_lo, p_hi, b_lo, b_hi, face_axes(face)):
            out.append((face, gap))
    return out


def _tiles_config(by: dict, source_name: str, warnings: list) -> tuple[dict, tuple]:
    """Separate tiles, independent barrier boxes, pads and SiPMs on any tile face."""
    _require_boxes(by, source_name, ("scintillator", "pad", "sipm", "coupling"))
    r = lambda v: round(v, 4) + 0.0  # 0.1 um: drops the CAD kernel's noise; no -0.0 in the YAML
    scint = sorted((p for p, _ in by["scintillator"]), key=lambda p: p.centre)
    spec_of = {p.name: spec for items in by.values() for p, spec in items}
    lo = [min(p.lo[a] for p in scint) for a in range(3)]
    hi = [max(p.hi[a] for p in scint) for a in range(3)]
    shift = ((lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, hi[2])
    move = lambda p: Part(p.name, tuple(r(p.lo[a] - shift[a]) for a in range(3)),
                          tuple(r(p.hi[a] - shift[a]) for a in range(3)), p.volume, p.base, p.tag)
    # centres of snapped boxes can end in half a unit of the grid, so they keep one digit more
    box = lambda p: {"size": [r(v) for v in p.size], "position": [round(v, 5) + 0.0 for v in p.centre]}
    tiles = [move(p) for p in scint]
    cfg: dict = {"tiles": [{**box(t), "material": spec_of[t.name].get("material", DEFAULT_MATERIAL["scintillator"])}
                           for t in tiles]}
    # --- barriers (any size, anywhere)
    bars, surfaces = [], []
    for p, spec in sorted(by.get("barrier", []) + by.get("reflector", []), key=lambda s: s[0].centre):
        if not p.is_box():
            fill = p.volume / (p.size[0] * p.size[1] * p.size[2])
            if fill < BARRIER_MIN_FILL:
                raise ConfigError(f"{source_name}: barrier '{p.name}' fills only {fill:.1%} of its bounding box; boxes "
                                  f"only (export curved parts as STL, docs/onshape_export.md)")
            warnings.append(f"barrier '{p.name}' is not a box (fills {fill:.2%} of its bounding box, e.g. rounded edges): "
                            f"imported as the full {' x '.join(f'{v:g}' for v in p.size)} mm box")
        bars.append({**box(move(p)), "material": spec.get("material", "ptfe")})
        surfaces.append(spec.get("surface", "ptfe"))
    if bars:
        cfg["barriers"] = bars
    if len(set(surfaces)) > 1:
        raise ConfigError(f"{source_name}: barriers ask for different surface presets {sorted(set(surfaces))}; "
                          f"the config has one (surfaces.barrier)")
    # --- pads: each touches one tile face
    pads = []
    for p, spec in sorted(by["pad"], key=lambda s: s[0].centre):
        q = move(p)
        found = [(i, f) for i, t in enumerate(tiles) for f, gap in _faces_under(q.lo, q.hi, t.lo, t.hi) if abs(gap) <= EPS]
        if len(found) != 1:
            raise ConfigError(f"{source_name}: pad '{p.name}' does not lie on exactly one scintillator face "
                              f"(it must touch the face and fit within it; found {len(found)})")
        pads.append((q, found[0][0], found[0][1], spec.get("material", DEFAULT_MATERIAL["pad"])))
    # --- SiPMs: each stands on one pad, on the pad's outer side
    sips = []
    for p, spec in sorted(by["sipm"], key=lambda s: s[0].centre):
        q = move(p)
        hosts = []
        for pad, tile, face, _ in pads:
            n, sign = FACES[face]
            gap = q.lo[n] - pad.hi[n] if sign > 0 else pad.lo[n] - q.hi[n]
            if gap >= -EPS and _inside(q.lo, q.hi, pad.lo, pad.hi, face_axes(face)):
                hosts.append((gap, tile, face))
        if len(hosts) != 1:
            raise ConfigError(f"{source_name}: SiPM '{p.name}' is not fully on exactly one pad")
        gap, tile, face = hosts[0]
        sips.append((q, tile, face, max(gap, 0.0), spec.get("material", DEFAULT_MATERIAL["sipm"])))
    in_face = lambda vals, face: [vals[a] for a in face_axes(face)]
    thick = lambda q, face: q.size[FACES[face][0]]
    ssize = [_uniform([in_face(s[0].size, s[2])[k] for s in sips], f"SiPM sizes (in-face axis {k})") for k in (0, 1)]
    ssize.append(_uniform([thick(s[0], s[2]) for s in sips], "SiPM thicknesses"))
    ct = _uniform([s[3] for s in sips], "gaps between pad and SiPM")
    coup = by.get("coupling", [])
    if coup:
        for p, _ in coup:
            if not any(abs(p.size[FACES[s[2]][0]] - ct) <= EPS and
                       _inside(move(p).lo, move(p).hi, s[0].lo, s[0].hi, face_axes(s[2])) for s in sips):
                raise ConfigError(f"{source_name}: coupling part '{p.name}' does not fill the {ct:g} mm gap under a SiPM")
    elif ct > EPS:
        raise ConfigError(f"{source_name}: SiPMs float {ct:.4g} mm off the pads: add a part with role 'coupling' or move them")
    cfg["pads"] = [{"size": [r(v) for v in in_face(q.size, face)] + [r(thick(q, face))],
                    "position": [r(v) for v in in_face(q.centre, face)], "tile": tile, "face": face, "material": mat}
                   for q, tile, face, mat in pads]
    cfg["sipm"] = {"size": [r(v) for v in ssize], "positions": [[r(v) for v in in_face(s[0].centre, s[2])] for s in sips],
                   "mounts": [{"tile": s[1], "face": s[2]} for s in sips], "material": sips[0][4]}
    cfg["coupling"] = {"thickness": r(ct), "index": 1.46, "absorption_length": 1000.0}
    if coup:
        cfg["coupling"]["material"] = coup[0][1].get("material", DEFAULT_MATERIAL["coupling"])
    cfg["surfaces"] = {"slab": "bare", "barrier": surfaces[0] if surfaces else "ptfe"}
    return cfg, shift


# ---- casing as passive meshes ------------------------------------------------------------------------------------

STL_MAX_EDGE_MM = 2.0  # longest triangle edge of the casing meshes


def _write_part_stl(step_path: Path, tag: int, out: Path) -> None:
    """Tessellate one solid of the STEP file (mm, file frame) into a binary STL."""
    with _model(step_path) as gmsh, _quiet():
        others = [e for e in gmsh.model.getEntities(3) if e[1] != tag]
        gmsh.model.occ.remove(others, recursive=True)
        gmsh.model.occ.synchronize()
        # a size limit only: gmsh's curvature-based sizing does not finish on the rounded edges of the casing walls
        gmsh.option.setNumber("Mesh.MeshSizeMax", STL_MAX_EDGE_MM)
        gmsh.option.setNumber("Mesh.Binary", 1)
        gmsh.model.mesh.generate(2)
        gmsh.write(str(out))


def _include_case(cfg: dict, report: dict, assigned: list, step_path: Path, stl_dir: Path) -> None:
    """Walls and Bottom become passive PLA mesh parts. Barriers that are not true boxes become meshes too, so that
    their real shape fits the slots in the walls."""
    case = [p for p, spec in assigned if spec["role"] == "ignore" and (p.base or p.name).lower() in CASE_PARTS]
    if not case:
        raise ConfigError(f"--include-case: no part named {' or '.join(c.title() for c in CASE_PARTS)} in {step_path.name}")
    offset = [-v + 0.0 for v in report["shift_mm"]]
    stl_dir.mkdir(parents=True, exist_ok=True)
    resolved = stl_dir.resolve()
    meshes = []

    def add(p, kind, material):
        safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", p.name).strip("_")
        f = resolved / f"{safe}.stl"
        _write_part_stl(step_path, p.tag, f)
        rel = f.relative_to(REPO) if f.is_relative_to(REPO) else f
        meshes.append({"name": safe, "file": str(rel), "kind": kind, "material": material, "offset": offset})

    for p in case:
        add(p, "other", "pla")
        report["ignored"].remove(p.name)
        report["parts"][p.name] = "case (passive PLA mesh)"
    curved = sorted(((p, s) for p, s in assigned if s["role"] in ("barrier", "reflector") and not p.is_box()),
                    key=lambda s: s[0].centre)
    if curved and "barriers" in cfg:
        boxes = {tuple(round(p.centre[a] - report["shift_mm"][a], 4) for a in range(3)): (p, s) for p, s in curved}
        keep = []
        for b in cfg["barriers"]:
            hit = boxes.get(tuple(round(v, 4) + 0.0 for v in b["position"]))
            if hit:
                add(hit[0], "barrier", b["material"])
                report["warnings"] = [w for w in report["warnings"] if not w.startswith(f"barrier '{hit[0].name}'")]
                report["warnings"].append(f"barrier '{hit[0].name}' keeps its real shape as a mesh (it fits into the casing)")
            else:
                keep.append(b)
        cfg["barriers"] = keep
        if not keep:
            del cfg["barriers"]
    cfg["meshes"] = {"parts": meshes}
    report["warnings"].append("casing parts are passive PLA without optical properties: light that reaches them is absorbed")


def import_step(step_path, mapping_path=None, include_case: bool = False, stl_dir=None) -> tuple[dict, dict]:
    """STEP file -> (config dict, report). The config is validated before it is returned. include_case also writes the
    casing STL files into `stl_dir` (default cad/stl/<step name>/)."""
    step_path = Path(step_path)
    mapping = load_mapping(mapping_path) if mapping_path else None
    parts = read_step(step_path)
    assigned = assign_roles(parts, mapping)
    cfg, report = parts_to_config(assigned, step_path.name)
    if include_case:
        _include_case(cfg, report, assigned, step_path,
                      Path(stl_dir) if stl_dir else REPO / "cad" / "stl" / step_path.stem)
    parse_config(cfg)  # fail loudly here, not at the first run
    return cfg, report


def write_config_yaml(cfg: dict, path, header: str = "") -> None:
    Path(path).write_text(header + yaml.safe_dump(cfg, sort_keys=False, default_flow_style=None))


# ---- config -> STEP --------------------------------------------------------------------------------------------

# Part colours (RGB 0-1) by role, shared by the STEP export and the FeatureScript export.
ROLE_COLOURS = {
    "segment": (0.30, 0.55, 0.95),
    "barrier": (0.25, 0.25, 0.28),
    "pad": (0.95, 0.75, 0.20),
    "coupling": (0.60, 0.90, 0.90),
    "sipm": (0.10, 0.55, 0.25),
    "divider": (0.08, 0.08, 0.08),
    "reflective_divider": (0.95, 0.95, 0.95),
}


def part_labels(volumes: list) -> list:
    """[(volume, part name, colour key)] in volume order. Every part is named by role and a 1-based index per role
    (Scintillator segment 1, Barrier 1, Pad 1, Coupling 1, SiPM 1, Divider 1). A reflective divider is named
    'Reflective divider n' so that `import-step` can tell it from an absorbing one without a mapping YAML."""
    count: dict = {}
    out = []
    for v in volumes:
        k = v["kind"]
        if k == "divider":
            refl = v.get("surface") not in (None, "absorber")
            label, key = ("Reflective divider", "reflective_divider") if refl else ("Divider", "divider")
            ck = "divider"
        else:
            label = {"segment": "Scintillator segment", "pad": "Pad", "sipm": "SiPM", "coupling": "Coupling",
                     "barrier": "Barrier"}.get(k)
            if label is None:
                raise ConfigError(f"cannot name a part of kind '{k}'")
            key, ck = k, k
        count[ck] = count.get(ck, 0) + 1
        out.append((v, f"{label} {count[ck]}", key))
    return out


def export_step(cfg, path) -> Path:
    """Write the boxes of a config (parametric parts only) as a STEP file in mm: one product per part, named by role and
    index, each with its role colour."""
    from bl4s.geometry import build_geometry

    vols = build_geometry(cfg)["volumes"]
    if any("mesh" in v for v in vols):
        raise ConfigError("export-step: configs with mesh parts are not exported (the meshes are already CAD files)")
    labels = part_labels(vols)
    gmsh = _gmsh()
    path = Path(path)
    texts = []
    with tempfile.TemporaryDirectory() as td, _quiet():
        for i, (v, name, key) in enumerate(labels):
            gmsh.initialize()
            try:
                gmsh.option.setNumber("General.Terminal", 0)
                lo = [c - h for c, h in zip(v["center"], v["half"])]
                gmsh.model.occ.addBox(*lo, *(2 * h for h in v["half"]))
                gmsh.model.occ.synchronize()
                f = Path(td) / f"p{i}.step"
                gmsh.write(str(f))
            finally:
                gmsh.finalize()
            texts.append((name, f.read_text(), ROLE_COLOURS[key]))
    path.write_text(_merge_step(texts, path.name))
    return path


def _colour_entities(top: int, brep: int, rgb) -> str:
    """STEP presentation entities (AP214 STYLED_ITEM chain) that colour one solid; ids start after `top`."""
    n = top
    ids = [n + k for k in range(1, 9)]
    c, fc, fa, sf, ss, su, pa, si = ids
    r, g, b = (f"{v:.4f}" for v in rgb)
    return (f"#{c} = COLOUR_RGB('',{r},{g},{b});\n#{fc} = FILL_AREA_STYLE_COLOUR('',#{c});\n"
            f"#{fa} = FILL_AREA_STYLE('',(#{fc}));\n#{sf} = SURFACE_STYLE_FILL_AREA(#{fa});\n"
            f"#{ss} = SURFACE_SIDE_STYLE('',(#{sf}));\n#{su} = SURFACE_STYLE_USAGE(.BOTH.,#{ss});\n"
            f"#{pa} = PRESENTATION_STYLE_ASSIGNMENT((#{su}));\n#{si} = STYLED_ITEM('',(#{pa}),#{brep});\n"), n + 8


def _merge_step(parts: list, filename: str) -> str:
    """Join single-part STEP files (gmsh/OpenCASCADE output) into one file: entity numbers are offset per part, the
    PRODUCT names replaced (every part is its own product) and a colour attached to each solid. All parts declare mm.
    `parts` is [(name, text, rgb)]."""
    head = parts[0][1]
    header = head[:head.index("DATA;") + len("DATA;")]
    header = re.sub(r"FILE_NAME\(\s*'[^']*'", f"FILE_NAME('{filename}'", header, count=1)
    body, offset = [], 0
    for name, text, rgb in parts:
        data = text[text.index("DATA;") + len("DATA;"):text.index("ENDSEC;", text.index("DATA;"))]
        top = max(int(m) for m in re.findall(r"#(\d+)\s*=", data))
        brep = int(re.search(r"#(\d+)\s*=\s*MANIFOLD_SOLID_BREP", data).group(1))
        colour, new_top = _colour_entities(top, brep, rgb)
        data = data.rstrip("\n") + "\n" + colour
        data = re.sub(r"#(\d+)", lambda m: f"#{int(m.group(1)) + offset}", data)
        safe = name.replace("'", "")
        data = re.sub(r"PRODUCT\(\s*'[^']*',\s*'[^']*'", f"PRODUCT('{safe}','{safe}'", data, count=1)
        body.append(data)
        offset += new_top
    return header + "".join(body) + "ENDSEC;\nEND-ISO-10303-21;\n"

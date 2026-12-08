"""Config -> Onshape FeatureScript (checkpoint 17).

`export-featurescript configs/<name>.yaml` writes `cad/<name>.fs`: one Feature Studio feature in the style of
`cad/Features.txt` (named, coloured bodies via setProperty). Every dimension is a feature parameter whose default is the
config value; part corners are plain arithmetic on those parameters, so editing a parameter in Onshape moves the parts.
Everything in the generated file (names, colours) comes from `bl4s.step`, so the STEP and the feature agree.
"""
from __future__ import annotations

import re
from pathlib import Path

from bl4s.config import ConfigError
from bl4s.step import ROLE_COLOURS, part_labels

FS_VERSION = "3083"
COLOUR_VAR = {"segment": "SCINT", "barrier": "BARRIER", "pad": "PAD", "coupling": "COUPLING", "sipm": "SIPM",
              "divider": "DIVIDER", "reflective_divider": "REFLECTIVE"}


def _n(v: float) -> str:
    s = f"{v:.10g}"
    if "e" in s:
        s = f"{v:.10f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


class _Params:
    """Length parameters (name, label, default, kind) in declaration order. kind: 'size' (> 0) or 'pos' (any sign) or 'gap' (>= 0)."""

    def __init__(self):
        self.items: list = []

    def add(self, name: str, label: str, default: float, kind: str = "size") -> str:
        self.items.append((name, label, float(default), kind))
        return name


def _bounds(default: float, kind: str) -> str:
    big = max(1000.0, 20 * abs(default))
    lo = {"size": 0.001, "gap": 0.0, "pos": -big}[kind]
    return f"[{_n(lo)}, {_n(default)}, {_n(big)}]"


def feature_name(config_name: str) -> str:
    """A valid FeatureScript identifier."""
    ident = re.sub(r"[^0-9A-Za-z]+", " ", config_name).title().replace(" ", "")
    return "bl4s" + (ident or "Tile")


def build_featurescript(cfg, config_name: str) -> str:
    from bl4s.geometry import build_geometry

    vols = build_geometry(cfg)["volumes"]
    if any("mesh" in v for v in vols):
        raise ConfigError("export-featurescript: configs with mesh parts are not exported (the meshes are already CAD files)")
    if cfg.tiles is not None or cfg.barriers or not cfg.on_slab_top():
        raise ConfigError("export-featurescript: only for one slab with pads and SiPMs on top; configs with tiles, "
                          "independent barriers or other faces can be exported with export-step")
    labels = part_labels(vols)
    P = _Params()
    consts: list = []  # derived (name, expression), evaluated in order after the parameter consts
    boxes: list = []  # (name, colour key, lo exprs, hi exprs)

    sx, sy, sz = cfg.slab.size
    seg = cfg.segmentation
    nseg = seg.nx * seg.ny
    P.add("slabX", "Slab size X", sx)
    P.add("slabY", "Slab size Y", sy)
    P.add("slabZ", "Slab thickness Z", sz)
    has_barriers = any(v["kind"] == "barrier" for v in vols)
    if nseg > 1:
        if has_barriers:
            P.add("barrierT", "Barrier thickness", seg.barrier_thickness)
        P.add("segGap", "Gap between segment and barrier", seg.gap, "gap")
        consts.append(("segPitch", ("barrierT" if has_barriers else "0") + " + 2 * segGap"))
    else:
        consts.append(("segPitch", "0"))
    consts += [("segNx", str(seg.nx)), ("segNy", str(seg.ny)),
               ("segW", "(slabX - (segNx - 1) * segPitch) / segNx"),
               ("segH", "(slabY - (segNy - 1) * segPitch) / segNy")]
    consts += [("segStepX", "segW + segPitch"), ("segStepY", "segH + segPitch")]

    pads = cfg.resolved_pads()
    for k, q in enumerate(pads, 1):
        P.add(f"pad{k}X", f"Pad {k} size X", q["size"][0])
        P.add(f"pad{k}Y", f"Pad {k} size Y", q["size"][1])
        P.add(f"pad{k}Z", f"Pad {k} thickness Z", q["size"][2])
        P.add(f"pad{k}PosX", f"Pad {k} centre X", q["center"][0], "pos")
        P.add(f"pad{k}PosY", f"Pad {k} centre Y", q["center"][1], "pos")
    P.add("sipmX", "SiPM size X", cfg.sipm.size[0])
    P.add("sipmY", "SiPM size Y", cfg.sipm.size[1])
    P.add("sipmZ", "SiPM size Z", cfg.sipm.size[2])
    ct = cfg.coupling.thickness
    if ct > 0:
        P.add("couplingT", "Coupling layer thickness", ct)
    for k, (x, y) in enumerate(cfg.sipm.positions, 1):
        P.add(f"sipm{k}PosX", f"SiPM {k} centre X", x, "pos")
        P.add(f"sipm{k}PosY", f"SiPM {k} centre Y", y, "pos")

    def host_pad(x, y):  # same rule as bl4s.geometry.build_geometry
        for k, q in enumerate(pads, 1):
            if abs(x - q["center"][0]) <= q["size"][0] / 2 + 1e-9 and abs(y - q["center"][1]) <= q["size"][1] / 2 + 1e-9:
                return k
        return 1

    n_div = 0
    for v, name, key in labels:
        kind = v["kind"]
        if kind == "segment":
            i, j = divmod(v["segment_index"], seg.ny)
            x0 = f"-slabX / 2 + {i} * segStepX"
            y0 = f"-slabY / 2 + {j} * segStepY"
            boxes.append((name, key, [x0, y0, "-slabZ"], [x0 + " + segW", y0 + " + segH", "0"]))
        elif kind == "barrier":
            if v["name"].startswith("Barrier_x"):
                i = int(v["name"].removeprefix("Barrier_x"))
                x0 = f"-slabX / 2 + {i + 1} * segW + {i} * segPitch + segGap"
                boxes.append((name, key, [x0, "-slabY / 2", "-slabZ"], [x0 + " + barrierT", "slabY / 2", "0"]))
            else:
                j = int(v["name"].removeprefix("Barrier_y"))
                y0 = f"-slabY / 2 + {j + 1} * segH + {j} * segPitch + segGap"
                boxes.append((name, key, ["-slabX / 2", y0, "-slabZ"], ["slabX / 2", y0 + " + barrierT", "0"]))
        elif kind == "pad":
            k = int(name.rsplit(" ", 1)[1])
            boxes.append((name, key, [f"pad{k}PosX - pad{k}X / 2", f"pad{k}PosY - pad{k}Y / 2", "0"],
                          [f"pad{k}PosX + pad{k}X / 2", f"pad{k}PosY + pad{k}Y / 2", f"pad{k}Z"]))
        elif kind in ("coupling", "sipm"):
            k = int(name.rsplit(" ", 1)[1])
            idx = v["sipm_index"] + 1 if kind == "sipm" else int(v["name"].removeprefix("Coupling_")) + 1
            h = host_pad(*cfg.sipm.positions[idx - 1])
            z0 = f"pad{h}Z"
            cx, cy = f"sipm{idx}PosX", f"sipm{idx}PosY"
            if kind == "coupling":
                z1 = f"{z0} + couplingT"
                zlo, zhi = z0, z1
            else:
                zlo = f"{z0} + couplingT" if ct > 0 else z0
                zhi = f"{zlo} + sipmZ"
            boxes.append((name, key, [f"{cx} - sipmX / 2", f"{cy} - sipmY / 2", zlo],
                          [f"{cx} + sipmX / 2", f"{cy} + sipmY / 2", zhi]))
        elif kind == "divider":
            n_div += 1
            d = f"div{n_div}"
            centre, ext = v["center"], [2 * h for h in v["half"]]
            normal = 0 if ext[0] <= ext[1] else 1
            along = 1 - normal
            P.add(f"{d}Thickness", f"{name} thickness", ext[normal])
            P.add(f"{d}Centre", f"{name} centre ({'XY'[normal]})", centre[normal], "pos")
            P.add(f"{d}AlongCentre", f"{name} centre ({'XY'[along]})", centre[along], "pos")
            P.add(f"{d}Length", f"{name} length ({'XY'[along]})", ext[along])
            P.add(f"{d}Height", f"{name} height Z", ext[2])
            nlo, nhi = f"{d}Centre - {d}Thickness / 2", f"{d}Centre + {d}Thickness / 2"
            alo, ahi = f"{d}AlongCentre - {d}Length / 2", f"{d}AlongCentre + {d}Length / 2"
            blo = [None, None, "0"]
            bhi = [None, None, f"{d}Height"]
            blo[normal], bhi[normal], blo[along], bhi[along] = nlo, nhi, alo, ahi
            boxes.append((name, key, blo, bhi))
        else:
            raise ConfigError(f"export-featurescript: cannot export a part of kind '{kind}'")

    fname = feature_name(config_name)
    used_colours = sorted({k for _, k, _, _ in boxes}, key=lambda k: COLOUR_VAR[k])
    out = [f"FeatureScript {FS_VERSION};",
           f'import(path : "onshape/std/common.fs", version : "{FS_VERSION}.0");', "",
           f"// Scintillator tile generated from configs/{config_name}.yaml by `python -m bl4s export-featurescript`.",
           "// Do not edit by hand: change the YAML and export again. Units: mm. Origin: slab centred in X/Y, slab top at Z = 0,",
           "// optical pads, coupling layers and SiPMs above it (Z > 0), barriers and segments below.",
           "// Every length is a feature parameter whose default is the config value.", "",
           "function nameAndColor(context is Context, bodies is Query, name is string, col is Color)", "{",
           '    setProperty(context, { "entities" : bodies, "propertyType" : PropertyType.NAME, "value" : name });',
           '    setProperty(context, { "entities" : bodies, "propertyType" : PropertyType.APPEARANCE, "value" : col });', "}", "",
           "function makeBox(context is Context, id is Id, name is string, c1 is Vector, c2 is Vector, col is Color)", "{",
           '    fCuboid(context, id, { "corner1" : c1 * millimeter, "corner2" : c2 * millimeter });',
           "    nameAndColor(context, qCreatedBy(id, EntityType.BODY), name, col);", "}", "",
           f'annotation {{ "Feature Type Name" : "BL4S tile {config_name}", "Feature Type Description" : '
           f'"Scintillator tile, optical pads and SiPMs from configs/{config_name}.yaml, one named and coloured body per part" }}',
           f"export const {fname} = defineFeature(function(context is Context, id is Id, definition is map)",
           "    precondition", "    {"]
    for name, label, default, kind in P.items:
        out.append(f'        annotation {{ "Name" : "{label}" }}')
        out.append(f"        isLength(definition.{name}, {{ (millimeter) : {_bounds(default, kind)} }} as LengthBoundSpec);")
    out += ["    }", "    {"]
    for name, label, default, kind in P.items:
        out.append(f"        const {name} = definition.{name} / millimeter;")
    for name, expr in consts:
        out.append(f"        const {name} = {expr};")
    out.append("")
    for key in used_colours:
        r, g, b = ROLE_COLOURS[key]
        out.append(f"        const {COLOUR_VAR[key]} = color({_n(r)}, {_n(g)}, {_n(b)});")
    out.append("")
    for n, (name, key, lo, hi) in enumerate(boxes):
        out.append(f'        makeBox(context, id + "part{n + 1}", "{name}", vector({", ".join(lo)}), '
                   f'vector({", ".join(hi)}), {COLOUR_VAR[key]});')
    out += ["    });", ""]
    return "\n".join(out)


def export_featurescript(cfg, config_name: str, path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(build_featurescript(cfg, config_name))
    return path

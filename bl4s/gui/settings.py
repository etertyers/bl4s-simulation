"""Settings logic for the GUI, free of Streamlit so it can be tested headless.

A *state* is a flat dict of control values. `state_from_config` reads it from a Config and `build_config_dict`
applies it onto a base config dict, so every field without a control (meshes, pictures, ...) is preserved.
"""
from __future__ import annotations

import copy
import re
from pathlib import Path

import yaml

from bl4s.config import DATA_DIR, Config, ConfigError, parse_config

REPO = Path(__file__).resolve().parents[2]
CONFIG_DIR = REPO / "configs"
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")


def coupling_media() -> dict:
    return yaml.safe_load((DATA_DIR / "coupling_media.yaml").read_text())


def _stems(sub: str) -> list[str]:
    return sorted(p.stem for p in (DATA_DIR / sub).glob("*.yaml"))


def options() -> dict:
    """Choices for the dropdowns, read from the data library."""
    scint = []
    for n in _stems("materials"):
        d = yaml.safe_load((DATA_DIR / "materials" / f"{n}.yaml").read_text())
        if d.get("scintillator"):
            scint.append(n)
    return {
        "slab_material": scint,
        "barrier_preset": _stems("surfaces"),
        "coupling_medium": list(coupling_media()) + ["custom"],
        "sipm_model": _stems("sipm"),
        "particle": sorted(yaml.safe_load((DATA_DIR / "particles.yaml").read_text())["masses_MeV"]),
        "source_type": ["beam", "cosmic", "sr90"],
    }


def _medium_of(coupling: dict) -> str:
    for name, m in coupling_media().items():
        if abs(m["index"] - coupling["index"]) < 1e-9 and abs(m["thickness"] - coupling["thickness"]) < 1e-9:
            return name
    return "custom"


def _spacing_of(sipm: dict):
    """Centre-to-centre x distance of two SiPMs on one row (None for any other layout: no control then)."""
    p = sipm["positions"]
    if len(p) == 2 and abs(p[0][1] - p[1][1]) < 1e-9 and abs(p[0][0] + p[1][0]) < 1e-9:
        return round(p[1][0] - p[0][0], 6)
    return None


def state_from_config(cfg: Config) -> dict:
    d = cfg.model_dump(mode="json")
    src = d["source"]
    slab = {} if d["slab"] is None else {  # separate tiles have no slab or segmentation controls
        "slab_x": d["slab"]["size"][0], "slab_y": d["slab"]["size"][1], "slab_z": d["slab"]["size"][2],
        "slab_material": d["slab"]["material"],
        "nx": d["segmentation"]["nx"], "ny": d["segmentation"]["ny"],
        "barrier_thickness": d["segmentation"]["barrier_thickness"], "gap": d["segmentation"]["gap"],
    }
    st = {
        **slab,
        "barrier_preset": d["surfaces"]["barrier"],
        "coupling_medium": _medium_of(d["coupling"]),
        "coupling_index": d["coupling"]["index"], "coupling_thickness": d["coupling"]["thickness"],
        "sipm_model": d["sipm"]["model"],
        "source_type": src["type"], "particle": src["particle"],
        "events": d["run"]["events"], "pic_events": len(d["pictures"]["events"]), "photon_sample": d["pictures"]["photon_sample"], "seed": d["run"]["seed"], "threads": d["run"]["threads"],
    }
    # the spacing control moves SiPMs along the top of a slab; other layouts have fixed pads under each SiPM
    st["sipm_spacing"] = _spacing_of(d["sipm"]) if d["slab"] is not None else None
    st["divider_type"] = d["dividers"][0]["type"] if d.get("dividers") else None
    if src["type"] == "beam":
        st["energy_kind"] = "momentum" if src["momentum_MeV"] is not None else "kinetic"
        st["energy_MeV"] = src["momentum_MeV"] if src["momentum_MeV"] is not None else src["energy_MeV"]
        st["hit_x"], st["hit_y"] = src["hit"]
        st["spot_sigma"] = src["spot_sigma"][0]
        st["divergence_mrad"] = src["divergence_mrad"]
    elif src["type"] == "cosmic":
        st["energy_min_MeV"], st["energy_max_MeV"] = src["energy_min_MeV"], src["energy_max_MeV"]
    else:
        st["sr90_x"], st["sr90_y"], st["sr90_z"] = src["position"]
        st["collimator_radius"] = src["collimator_radius"]
    return st


def build_config_dict(state: dict, base: dict) -> dict:
    """Apply a control state onto a base config dict (as from Config.model_dump(mode='json'))."""
    d = copy.deepcopy(base)
    seg = d["segmentation"]
    if d.get("slab") is not None:
        d["slab"]["size"] = [state["slab_x"], state["slab_y"], state["slab_z"]]
        d["slab"]["material"] = state["slab_material"]
        seg.update(nx=state["nx"], ny=state["ny"], barrier_thickness=state["barrier_thickness"], gap=state["gap"])
    if state["barrier_preset"] != d["surfaces"]["barrier"]:
        d["surfaces"]["barrier"] = state["barrier_preset"]
        if (DATA_DIR / "materials" / f"{state['barrier_preset']}.yaml").is_file():
            if d.get("slab") is not None:
                seg["barrier_material"] = state["barrier_preset"]
            for b in d.get("barriers") or []:
                b["material"] = state["barrier_preset"]
    if state["coupling_medium"] == "custom":
        d["coupling"].update(index=state["coupling_index"], thickness=state["coupling_thickness"])
    elif state["coupling_medium"] != _medium_of(d["coupling"]):  # a different preset than the base: apply it
        m = coupling_media()[state["coupling_medium"]]
        d["coupling"].update(index=m["index"], thickness=m["thickness"])
    d["sipm"]["model"] = state["sipm_model"]
    sp = state.get("sipm_spacing")
    if sp is not None and _spacing_of(d["sipm"]) is not None and abs(sp - _spacing_of(d["sipm"])) > 1e-9:
        d["sipm"]["positions"] = [[-sp / 2, d["sipm"]["positions"][0][1]], [sp / 2, d["sipm"]["positions"][1][1]]]
        if d["sipm"].get("spacing") is not None:
            d["sipm"]["spacing"] = sp
    dt = state.get("divider_type")
    if dt is not None and d.get("dividers") and dt != d["dividers"][0]["type"]:
        d["dividers"][0]["type"] = dt
        d["dividers"][0].pop("surface", None)
        if dt == "air":
            d["dividers"][0].pop("thickness", None)
    run = d["run"]
    run.update(events=state["events"], seed=state["seed"], threads=state["threads"])
    pics = d["pictures"]
    if state["pic_events"] != len(pics["events"]):
        pics["events"] = list(range(state["pic_events"]))
    pics["photon_sample"] = state["photon_sample"]
    stype = state["source_type"]
    src = d["source"]
    if src["type"] != stype:
        src = {"type": stype}
    src["particle"] = "e-" if stype == "sr90" else state["particle"]
    if stype == "beam":
        src.pop("momentum_MeV", None)
        src.pop("energy_MeV", None)
        src["momentum_MeV" if state.get("energy_kind", "kinetic") == "momentum" else "energy_MeV"] = state["energy_MeV"]
        src["hit"] = [state["hit_x"], state["hit_y"]]
        old = src.get("spot_sigma", [0.0, 0.0])
        src["spot_sigma"] = old if state["spot_sigma"] == old[0] else [state["spot_sigma"]] * 2
        src["divergence_mrad"] = state["divergence_mrad"]
    elif stype == "cosmic":
        src["energy_min_MeV"], src["energy_max_MeV"] = state["energy_min_MeV"], state["energy_max_MeV"]
    else:
        src["position"] = [state["sr90_x"], state["sr90_y"], state["sr90_z"]]
        src["collimator_radius"] = state["collimator_radius"]
    d["source"] = src
    return d


def validate(d: dict):
    """(Config, None) or (None, message)."""
    try:
        return parse_config(d), None
    except (ConfigError, ValueError) as e:
        return None, str(e)


# ---- hit-position picking on the tile -------------------------------------------------------------------------

def pick_grid(size_xy, step: float = 1.0):
    """Grid of candidate hit points (x list, y list) covering the tile top, for a clickable scatter."""
    sx, sy = size_xy
    nx, ny = int(sx // step), int(sy // step)
    xs = [-sx / 2 + step / 2 + i * step for i in range(nx + 1) if -sx / 2 + step / 2 + i * step <= sx / 2]
    ys = [-sy / 2 + step / 2 + j * step for j in range(ny + 1) if -sy / 2 + step / 2 + j * step <= sy / 2]
    return [x for y in ys for x in xs], [y for y in ys for x in xs]


def point_from_selection(selection: dict | None):
    """(x, y) of the first selected point of a Streamlit plotly selection event, or None."""
    pts = ((selection or {}).get("selection") or {}).get("points") or []
    if not pts:
        return None
    return float(pts[0]["x"]), float(pts[0]["y"])


# ---- presets ---------------------------------------------------------------------------------------------------

def safe_name(name: str) -> str:
    if not NAME_RE.match(name or ""):
        raise ValueError(f"preset name {name!r}: use 1-64 letters, digits, '-' or '_' (must start with a letter or digit)")
    return name


def save_preset(name: str, cfg: Config, directory: Path = CONFIG_DIR, overwrite: bool = False) -> Path:
    path = Path(directory) / f"{safe_name(name)}.yaml"
    if path.exists() and not overwrite:
        raise FileExistsError(f"{path.name} already exists; tick overwrite to replace it")
    path.write_text("# Saved from the GUI. Units: mm, ns, MeV, nm.\n" + yaml.safe_dump(cfg.model_dump(mode="json", exclude_none=True), sort_keys=False))
    return path


def list_presets(directory: Path = CONFIG_DIR) -> list[Path]:
    return [p for p in sorted(Path(directory).glob("*.yaml")) if p.name != "site.yaml"]  # site.yaml is the site grid, not a run config


DESIGN_DIR = CONFIG_DIR / "designs"


def list_designs(directory: Path = DESIGN_DIR) -> dict:
    """Preset designs A-F: {label: path}, e.g. 'A: shared pad' -> configs/designs/design_a_shared_pad.yaml."""
    from bl4s.design_study import design_files, design_title

    return {design_title(k, p): p for k, p in design_files(directory).items()}


def load_preset(path: Path):
    try:
        return validate(yaml.safe_load(Path(path).read_text()))
    except (OSError, yaml.YAMLError) as e:
        return None, str(e)

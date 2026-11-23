"""3D event display (Plotly) from a run's `tracks` ntuple and geometry.json."""
from __future__ import annotations

import json
from pathlib import Path

import plotly.graph_objects as go

from bl4s.config import ConfigError
from bl4s.gui.geometry_view import figure_from_geometry
from bl4s.pictures import load_tracks

CHARGED = {13: ("muon", "#0b0b0b"), -13: ("muon", "#0b0b0b"), 11: ("e-", "#2e9e6b"), -11: ("e+", "#2e9e6b"),
           22: ("gamma", "#d64a8a")}
# group key -> (label, colour). Fate codes: 1 detected, 2 bulk absorbed, 3 surface absorbed, 4 left world, 0 other
PHOTON_GROUPS = {"sipm0": ("Detected SiPM 1", "#2a78d6"), "sipm1": ("Detected SiPM 2", "#8a2be2"),
                 "sipmN": ("Detected other SiPM", "#5aa0e8"),
                 "absorbed": ("Absorbed", "#b5b3ad"), "escaped": ("Escaped", "#d6a52a"), "other": ("Other", "#8a7bd6")}
LAYERS = ["Geometry", "Charged tracks", *[v[0] for v in PHOTON_GROUPS.values()]]


def photon_group(fate: int, sipm: int) -> str:
    if fate == 1:
        return "sipm0" if sipm == 0 else "sipm1" if sipm == 1 else "sipmN"
    return {2: "absorbed", 3: "absorbed", 4: "escaped"}.get(fate, "other")


def stored_events(run_dir) -> list[int]:
    return sorted(set(int(e) for e in load_tracks(run_dir)["event_id"].tolist()))


def event_paths(run_dir, event_id: int, max_photons: int = 300) -> dict:
    """{'charged': [(pdg, x, y, z)], 'photons': {group: [(x, y, z)]}}; photons capped at max_photons in total."""
    t = load_tracks(run_dir)
    idx = [i for i in range(len(t["event_id"])) if t["event_id"][i] == event_id]
    if not idx:
        raise ConfigError(f"event {event_id} has no stored trajectories (stored: {stored_events(run_dir)})")
    out = {"charged": [], "photons": {k: [] for k in PHOTON_GROUPS}}
    n = 0
    for i in idx:
        x, y, z = t["x_mm"][i], t["y_mm"][i], t["z_mm"][i]
        if len(x) < 2:
            continue
        pdg = int(t["pdg"][i])
        if pdg == -22:
            if n >= max_photons:
                continue
            n += 1
            out["photons"][photon_group(int(t["fate"][i]), int(t["sipm"][i]))].append((x, y, z))
        else:
            out["charged"].append((pdg, x, y, z))
    return out


def _lines(paths):
    xs, ys, zs = [], [], []
    for x, y, z in paths:
        xs += [*x, None]
        ys += [*y, None]
        zs += [*z, None]
    return xs, ys, zs


def event_figure(run_dir, event_id: int, *, layers: set | None = None, max_photons: int = 300) -> go.Figure:
    layers = set(LAYERS) if layers is None else set(layers)
    geo = json.loads((Path(run_dir) / "geometry.json").read_text())
    fig = figure_from_geometry(geo, opacity=0.12, colour_by="kind", labels=False) if "Geometry" in layers else go.Figure()
    p = event_paths(run_dir, event_id, max_photons)
    if "Charged tracks" in layers:
        for pdg, x, y, z in p["charged"]:
            name, col = CHARGED.get(pdg, (str(pdg), "#8a7bd6"))
            fig.add_trace(go.Scatter3d(x=x, y=y, z=z, mode="lines", line=dict(color=col, width=6 if abs(pdg) == 13 else 3),
                                       name=name, legendgroup="charged", showlegend=False, meta={"layer": "charged", "pdg": pdg},
                                       hovertemplate=f"{name}<extra></extra>"))
        fig.add_trace(go.Scatter3d(x=[None], y=[None], z=[None], mode="lines", line=dict(color="#0b0b0b", width=5),
                                   name=f"Charged tracks ({len(p['charged'])})", showlegend=True))
    for key, (label, col) in PHOTON_GROUPS.items():
        paths = p["photons"][key]
        if label in layers and paths:
            x, y, z = _lines(paths)
            fig.add_trace(go.Scatter3d(x=x, y=y, z=z, mode="lines", line=dict(color=col, width=1.5), opacity=0.6,
                                       name=f"{label} ({len(paths)})", meta={"layer": key, "count": len(paths)}, hoverinfo="skip"))
    fig.update_layout(height=640)
    return fig

"""3D Plotly view of the detector, built from the same geometry the simulation uses."""
from __future__ import annotations

import plotly.graph_objects as go

from bl4s.config import Config
from bl4s.geometry import build_geometry

KIND_COLOURS = {"segment": "#4c9be8", "barrier": "#e8e8e8", "pad": "#f2b134", "coupling": "#2ca58d", "sipm": "#d1495b", "divider": "#444444"}
KIND_LABELS = {"segment": "Scintillator", "barrier": "Barrier", "pad": "Optical pad", "coupling": "Coupling layer", "sipm": "SiPM", "divider": "Pad divider"}
_PALETTE = ["#4c9be8", "#f2b134", "#d1495b", "#2ca58d", "#8e6bbf", "#8d99a6", "#e8854a", "#6aa84f"]
# 12 edges of a box as pairs of corner indices (corners ordered by bit pattern x,y,z)
_EDGES = [(0, 1), (2, 3), (4, 5), (6, 7), (0, 2), (1, 3), (4, 6), (5, 7), (0, 4), (1, 5), (2, 6), (3, 7)]
_TRIS = [(0, 1, 3), (0, 3, 2), (4, 5, 7), (4, 7, 6), (0, 1, 5), (0, 5, 4), (2, 3, 7), (2, 7, 6), (0, 2, 6), (0, 6, 4), (1, 3, 7), (1, 7, 5)]


def _corners(v):
    cx, cy, cz = v["center"]
    hx, hy, hz = v["half"]
    return [(cx + sx * hx, cy + sy * hy, cz + sz * hz) for sz in (-1, 1) for sy in (-1, 1) for sx in (-1, 1)]


def _colour_map(volumes, colour_by):
    if colour_by == "kind":
        return {v["name"]: KIND_COLOURS.get(v["kind"], "#888888") for v in volumes}
    mats = sorted({v["material"] for v in volumes})
    cm = {m: _PALETTE[i % len(_PALETTE)] for i, m in enumerate(mats)}
    return {v["name"]: cm[v["material"]] for v in volumes}


def figure_from_geometry(geo: dict, *, opacity: float = 0.35, colour_by: str = "material", labels: bool = True,
                         show: set | None = None) -> go.Figure:
    """One Mesh3d per volume plus an outline trace. `show` filters by kind (None = all)."""
    vols = [v for v in geo["volumes"] if show is None or v["kind"] in show]
    colours = _colour_map(vols, colour_by)
    fig = go.Figure()
    for v in vols:
        c = _corners(v)
        x, y, z = zip(*c)
        i, j, k = zip(*_TRIS)
        text = (f"{v['name']}<br>kind: {v['kind']}<br>material: {v['material']}<br>"
                f"size: {2 * v['half'][0]:.2f} x {2 * v['half'][1]:.2f} x {2 * v['half'][2]:.2f} mm<br>"
                f"centre: ({v['center'][0]:.2f}, {v['center'][1]:.2f}, {v['center'][2]:.2f})")
        fig.add_trace(go.Mesh3d(x=x, y=y, z=z, i=i, j=j, k=k, color=colours[v["name"]], opacity=opacity,
                                flatshading=True, name=v["name"], text=text, hoverinfo="text",
                                showlegend=False, meta={"volume": v["name"], "kind": v["kind"]}))
        ex, ey, ez = [], [], []
        for a, b in _EDGES:
            ex += [c[a][0], c[b][0], None]
            ey += [c[a][1], c[b][1], None]
            ez += [c[a][2], c[b][2], None]
        fig.add_trace(go.Scatter3d(x=ex, y=ey, z=ez, mode="lines", line=dict(color="#333333", width=2),
                                   hoverinfo="skip", showlegend=False, meta={"outline": v["name"]}))
    if labels and vols:
        fig.add_trace(go.Scatter3d(
            x=[v["center"][0] for v in vols], y=[v["center"][1] for v in vols],
            z=[v["center"][2] + v["half"][2] for v in vols], mode="text",
            text=[v["name"] for v in vols], textfont=dict(size=10), hoverinfo="skip", showlegend=False,
            meta={"labels": True}))
    # legend entries (one per colour class)
    seen = {}
    for v in vols:
        key = v["kind"] if colour_by == "kind" else v["material"]
        seen.setdefault(key, colours[v["name"]])
    for key, col in seen.items():
        label = KIND_LABELS.get(key, key) if colour_by == "kind" else key
        fig.add_trace(go.Scatter3d(x=[None], y=[None], z=[None], mode="markers", marker=dict(size=8, color=col, symbol="square"),
                                   name=label, showlegend=True, meta={"legend": key}))
    ext = [max(abs(v["center"][a]) + v["half"][a] for v in vols) if vols else 1.0 for a in range(3)]
    fig.update_layout(
        scene=dict(xaxis_title="x (mm)", yaxis_title="y (mm)", zaxis_title="z (mm)", aspectmode="data",
                   camera=dict(eye=dict(x=1.3, y=-1.6, z=0.9))),
        margin=dict(l=0, r=0, t=0, b=0), legend=dict(orientation="h", y=0.02), height=620,
    )
    fig.update_layout(meta={"extent_mm": ext})
    return fig


def geometry_figure(cfg: Config, **kw) -> go.Figure:
    return figure_from_geometry(build_geometry(cfg), **kw)

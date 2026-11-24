"""Static 3D event pictures from the 'tracks' ntuple: geometry outline, charged tracks, sampled photon paths
coloured by fate."""
from __future__ import annotations

import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.lines import Line2D

from bl4s.config import ConfigError

FATE = {1: ("detected at SiPM", "#2a78d6"), 2: ("absorbed in bulk", "#b5b3ad"), 3: ("absorbed at surface", "#eb6834"),
        4: ("left the world", "#d6a52a"), 0: ("other", "#8a7bd6")}
PDG_COLORS = {13: ("mu-", "#0b0b0b"), -13: ("mu+", "#0b0b0b"), 11: ("e-", "#2e9e6b"), -11: ("e+", "#2e9e6b"),
              22: ("gamma", "#d64a8a")}
KIND_COLORS = {"segment": "#9ecae1", "barrier": "#636363", "pad": "#fdae6b", "coupling": "#74c476", "sipm": "#d62728", "divider": "#333333"}


def load_tracks(run_dir):
    import uproot

    f = Path(run_dir) / "sim.root"
    if not f.is_file():
        raise ConfigError(f"{f} not found")
    with uproot.open(f) as r:
        if "tracks" not in r:
            raise ConfigError(f"{f}: no 'tracks' ntuple; rerun with the current build")
        t = r["tracks"].arrays(library="np")
    if len(t["event_id"]) == 0:
        raise ConfigError(f"{f}: no trajectories stored; set pictures.events in the config and rerun")
    return t


def _box_edges(center, half):
    c, h = np.asarray(center), np.asarray(half)
    corners = np.array([[sx, sy, sz] for sx in (-1, 1) for sy in (-1, 1) for sz in (-1, 1)]) * h + c
    edges = [(0, 1), (0, 2), (0, 4), (1, 3), (1, 5), (2, 3), (2, 6), (3, 7), (4, 5), (4, 6), (5, 7), (6, 7)]
    return [(corners[a], corners[b]) for a, b in edges]


def render_event(run_dir, event_id: int, out_png, max_photons: int = 300, elev: float = 22, azim: float = -55,
                 title: str | None = None) -> dict:
    """Draw one event. Returns counts of drawn charged tracks and photons by fate."""
    run_dir = Path(run_dir)
    geo = json.loads((run_dir / "geometry.json").read_text())
    t = load_tracks(run_dir)
    sel = t["event_id"] == event_id
    if not sel.any():
        stored = sorted(set(t["event_id"].tolist()))
        raise ConfigError(f"event {event_id} has no stored trajectories (stored: {stored})")
    fig = plt.figure(figsize=(9, 7), facecolor="#fcfcfb")
    ax = fig.add_subplot(111, projection="3d")
    ax.set_facecolor("#fcfcfb")
    for v in geo["volumes"]:
        for a, b in _box_edges(v["center"], v["half"]):
            ax.plot(*zip(a, b), color=KIND_COLORS.get(v["kind"], "#999"), lw=1.0 if v["kind"] != "segment" else 1.4, alpha=0.9)
    counts = {"charged": 0, **{k: 0 for k in FATE}}
    n_ph = 0
    for i in np.flatnonzero(sel):
        x, y, z = t["x_mm"][i], t["y_mm"][i], t["z_mm"][i]
        if len(x) < 2:
            continue
        pdg = int(t["pdg"][i])
        if pdg == -22:  # optical photon
            if n_ph >= max_photons:
                continue
            n_ph += 1
            fate = int(t["fate"][i])
            counts[fate] = counts.get(fate, 0) + 1
            ax.plot(x, y, z, color=FATE.get(fate, FATE[0])[1], lw=0.35, alpha=0.55)
        else:
            counts["charged"] += 1
            name, color = PDG_COLORS.get(pdg, (str(pdg), "#8a7bd6"))
            ax.plot(x, y, z, color=color, lw=2.2 if abs(pdg) == 13 else 1.2, alpha=0.95)
    ext = [max(abs(v["center"][k]) + v["half"][k] for v in geo["volumes"]) for k in range(3)]
    ax.set_xlim(-ext[0], ext[0])
    ax.set_ylim(-ext[1], ext[1])
    ax.set_zlim(-ext[2] * 1.05, max(ext[2], 12))
    ax.set_box_aspect((2 * ext[0], 2 * ext[1], ext[2] * 1.05 + max(ext[2], 12)))
    ax.set_xlabel("x [mm]")
    ax.set_ylabel("y [mm]")
    ax.set_zlabel("z [mm]")
    ax.view_init(elev=elev, azim=azim)
    handles = [Line2D([0], [0], color=PDG_COLORS[13][1], lw=2.2, label="muon"),
               Line2D([0], [0], color=PDG_COLORS[11][1], lw=1.2, label="e-/e+")]
    handles += [Line2D([0], [0], color=c, lw=1.5, label=f"photon: {lab} ({counts.get(k, 0)})") for k, (lab, c) in FATE.items()
                if counts.get(k, 0) > 0]
    ax.legend(handles=handles, loc="upper left", fontsize=8, frameon=False)
    ax.set_title(title or f"{run_dir.name}: event {event_id} ({n_ph} of the stored photons drawn)", fontsize=10, loc="left")
    fig.tight_layout()
    fig.savefig(out_png, dpi=150, facecolor="#fcfcfb")
    plt.close(fig)
    return counts

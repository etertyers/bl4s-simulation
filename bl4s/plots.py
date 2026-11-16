"""Static geometry pictures from geometry.json (top and side views)."""
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle

COLORS = {"segment": "#9ecae1", "barrier": "#636363", "pad": "#fdae6b", "coupling": "#74c476", "sipm": "#d62728"}


def plot_geometry(geometry_json, out_png, title="") -> None:
    geo = json.loads(Path(geometry_json).read_text())
    fig, axes = plt.subplots(1, 2, figsize=(11, 5))
    for ax, (a, b, lab) in zip(axes, [(0, 1, "top view (x-y)"), (0, 2, "side view (x-z)")]):
        for v in sorted(geo["volumes"], key=lambda v: v["center"][3 - a - b] + 0):
            c, h = v["center"], v["half"]
            ax.add_patch(Rectangle((c[a] - h[a], c[b] - h[b]), 2 * h[a], 2 * h[b], fc=COLORS[v["kind"]],
                                   ec="k", lw=0.5, alpha=0.8))
        ext = [max(abs(v["center"][k]) + v["half"][k] for v in geo["volumes"]) * 1.1 for k in range(3)]
        ax.set_xlim(-ext[a], ext[a])
        ax.set_ylim(-ext[b], ext[b]) if b == 1 else ax.set_ylim(-ext[2] * 1.4, ext[2] * 0.6)
        ax.set_aspect("equal")
        ax.set_xlabel("xyz"[a] + " [mm]")
        ax.set_ylabel("xyz"[b] + " [mm]")
        ax.set_title(lab)
    handles = [Rectangle((0, 0), 1, 1, fc=c, ec="k") for c in COLORS.values()]
    axes[1].legend(handles, COLORS.keys(), loc="upper right", fontsize=8)
    fig.suptitle(title)
    fig.tight_layout()
    fig.savefig(out_png, dpi=150)
    plt.close(fig)

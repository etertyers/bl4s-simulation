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


# --- checkpoint 3: photons reaching the SiPMs -------------------------------------------------------------
INK, INK2, SURFACE = "#0b0b0b", "#52514e", "#fcfcfb"
SIPM_COLORS = ["#2a78d6", "#eb6834"]  # categorical slots 1 and 2 (validated: data/../skill palette check)


def load_run(out_dir):
    """Return (events, photons) as dicts of numpy arrays from out/<run_id>/sim.root."""
    import uproot

    with uproot.open(Path(out_dir) / "sim.root") as f:
        return f["events"].arrays(library="np"), f["photons"].arrays(library="np")


def per_event_counts(events, photons, n_sipm=2):
    """Detected photons per event and SiPM: array [n_events, n_sipm], rows ordered by event_id."""
    import numpy as np

    ids = np.sort(events["event_id"])
    counts = np.zeros((len(ids), n_sipm), dtype=int)
    row = {e: i for i, e in enumerate(ids)}
    for e, s in zip(photons["event_id"], photons["sipm"]):
        counts[row[e], s] += 1
    return ids, counts


def plot_photon_split(out_dir, out_png, title="") -> dict:
    """Photons per event at SiPM 1 and SiPM 2, and the SiPM 1 share per event. Returns summary numbers."""
    import numpy as np

    events, photons = load_run(out_dir)
    ids, c = per_event_counts(events, photons)
    total = c.sum(axis=1)
    frac = c[:, 0] / np.maximum(total, 1)
    fig, (a, b) = plt.subplots(1, 2, figsize=(11, 4.2), facecolor=SURFACE)
    for ax in (a, b):
        ax.set_facecolor(SURFACE)
        ax.grid(color="#e4e3df", lw=0.6)
        ax.set_axisbelow(True)
        for sp in ("top", "right"):
            ax.spines[sp].set_visible(False)
        ax.tick_params(colors=INK2)
    w = 0.4
    for k in (0, 1):
        a.bar(ids + (k - 0.5) * w, c[:, k], width=w - 0.04, color=SIPM_COLORS[k], label=f"SiPM {k + 1}")
    a.set_xlabel("event", color=INK2)
    a.set_ylabel("photons detected per event", color=INK2)
    a.set_title("Photons per event at each SiPM", color=INK, loc="left", fontsize=11)
    a.legend(frameon=False, labelcolor=INK2)
    b.hist(frac, bins=np.linspace(0.45, 0.55, 21), color=SIPM_COLORS[0], ec=SURFACE, lw=1)
    b.axvline(0.5, color=INK2, ls="--", lw=1)
    b.set_xlabel("SiPM 1 share of detected photons", color=INK2)
    b.set_ylabel("events", color=INK2)
    b.set_title(f"Split: mean {frac.mean():.3f} (SiPM 1) / {1 - frac.mean():.3f} (SiPM 2)", color=INK, loc="left", fontsize=11)
    if title:
        fig.suptitle(title, color=INK, fontsize=11)
    fig.tight_layout()
    fig.savefig(out_png, dpi=150, facecolor=SURFACE)
    plt.close(fig)
    return {"mean_total": float(total.mean()), "mean_frac_sipm1": float(frac.mean()),
            "sem_frac_sipm1": float(frac.std(ddof=1) / np.sqrt(len(frac)))}

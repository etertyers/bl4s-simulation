"""Static geometry pictures from geometry.json (top and side views)."""
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle

COLORS = {"segment": "#9ecae1", "barrier": "#636363", "pad": "#fdae6b", "coupling": "#74c476", "sipm": "#d62728", "divider": "#333333"}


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


# --- checkpoint 4: generated primaries against their inputs -------------------------------------------------
def load_primaries(out_dir):
    import uproot

    with uproot.open(Path(out_dir) / "sim.root") as f:
        return f["primaries"].arrays(library="np")


def _style(ax):
    ax.set_facecolor(SURFACE)
    ax.grid(color="#e4e3df", lw=0.6)
    ax.set_axisbelow(True)
    for sp in ("top", "right"):
        ax.spines[sp].set_visible(False)
    ax.tick_params(colors=INK2)


def plot_sources(beam_dir, cosmic_dir, sr90_dir, out_png, cosmic_spectrum="cosmic_muon_spectrum.csv",
                 sr90_spectrum="sr90_y90_beta.csv") -> None:
    """2x3 panel: energy and angle of the generated primaries for beam, cosmic and Sr-90 runs, with the inputs."""
    import numpy as np

    from bl4s.sources import read_spectrum

    fig, axes = plt.subplots(2, 3, figsize=(13, 7), facecolor=SURFACE)
    for ax in axes.flat:
        _style(ax)
    # beam: spot and divergence
    b = load_primaries(beam_dir)
    axes[0, 0].scatter(b["x_mm"], b["y_mm"], s=6, color=SIPM_COLORS[0], alpha=0.6)
    axes[0, 0].set_xlabel("x at start plane [mm]", color=INK2)
    axes[0, 0].set_ylabel("y [mm]", color=INK2)
    axes[0, 0].set_title("Beam spot", color=INK, loc="left", fontsize=11)
    axes[0, 0].set_aspect("equal")
    ang = np.degrees(np.arccos(np.clip(-b["dz"], -1, 1)))
    axes[1, 0].hist(ang, bins=30, color=SIPM_COLORS[0], ec=SURFACE)
    axes[1, 0].set_xlabel("angle to vertical [deg]", color=INK2)
    axes[1, 0].set_title(f"Beam divergence (E = {b['energy_MeV'].mean():.1f} MeV)", color=INK, loc="left", fontsize=11)
    # cosmic: energy spectrum (log) and zenith
    c = load_primaries(cosmic_dir)
    T, f = read_spectrum(cosmic_spectrum)
    bins = np.logspace(np.log10(c["energy_MeV"].min()), np.log10(c["energy_MeV"].max()), 30)
    axes[0, 1].hist(c["energy_MeV"], bins=bins, density=True, color=SIPM_COLORS[0], ec=SURFACE, label="generated")
    m = (T >= bins[0]) & (T <= bins[-1])
    axes[0, 1].plot(T[m], f[m] / np.trapezoid(f[m], T[m]), color=INK, lw=1.2, label="input spectrum")
    axes[0, 1].set_xscale("log")
    axes[0, 1].set_yscale("log")
    axes[0, 1].set_xlabel("muon kinetic energy [MeV]", color=INK2)
    axes[0, 1].set_title("Cosmic muon energy", color=INK, loc="left", fontsize=11)
    axes[0, 1].legend(frameon=False, labelcolor=INK2)
    cz = -c["dz"]
    h, e = np.histogram(cz, bins=20, range=(0, 1), density=True)
    axes[1, 1].stairs(h, e, fill=True, color=SIPM_COLORS[0])
    x = np.linspace(0, 1, 200)
    axes[1, 1].plot(x, 3 * x ** 2, color=INK, lw=1.2, label="cos$^2$ per solid angle = 3 cos$^2$ dcos")
    axes[1, 1].set_xlabel("cos(zenith)", color=INK2)
    axes[1, 1].set_title("Cosmic zenith angle", color=INK, loc="left", fontsize=11)
    axes[1, 1].legend(frameon=False, labelcolor=INK2, fontsize=8)
    # sr90: energy spectrum and cone
    s = load_primaries(sr90_dir)
    T, f = read_spectrum(sr90_spectrum)
    axes[0, 2].hist(s["energy_MeV"], bins=np.linspace(0, 2.3, 47), density=True, color=SIPM_COLORS[1], ec=SURFACE,
                    label="generated")
    axes[0, 2].plot(T, f, color=INK, lw=1.2, label="input spectrum")
    axes[0, 2].set_xlabel("electron kinetic energy [MeV]", color=INK2)
    axes[0, 2].set_title("Sr-90/Y-90 beta energy", color=INK, loc="left", fontsize=11)
    axes[0, 2].legend(frameon=False, labelcolor=INK2)
    ang = np.degrees(np.arccos(np.clip(-s["dz"], -1, 1)))
    axes[1, 2].hist(ang, bins=30, color=SIPM_COLORS[1], ec=SURFACE)
    axes[1, 2].set_xlabel("angle to collimator axis [deg]", color=INK2)
    axes[1, 2].set_title("Sr-90 collimator cone", color=INK, loc="left", fontsize=11)
    fig.suptitle("Checkpoint 4: generated primaries vs. configured sources (optical physics off)", color=INK)
    fig.tight_layout()
    fig.savefig(out_png, dpi=150, facecolor=SURFACE)
    plt.close(fig)


# --- checkpoint 5: crosstalk matrix and pulse-height spectra -----------------------------------------------
COMPONENT_COLORS = {"direct": "#2a78d6", "optical": "#eb6834", "particle": "#2e9e6b", "sipm": "#8a7bd6"}


def plot_crosstalk_matrix(matrix, out_png, title="") -> None:
    """Stacked bars of X(i->j) components per SiPM pair, with the total and its error."""
    import numpy as np

    pairs = sorted({(int(a), int(b)) for a, b in zip(matrix["from_sipm"], matrix["to_sipm"])})
    fig, ax = plt.subplots(figsize=(max(6, 1.6 * len(pairs) + 2), 4.5), facecolor=SURFACE)
    _style(ax)
    x = np.arange(len(pairs))
    bottom = np.zeros(len(pairs))
    for comp, color in COMPONENT_COLORS.items():
        vals = np.array([float(matrix[(matrix.from_sipm == i) & (matrix.to_sipm == j) & (matrix.component == comp)]["value"].iloc[0])
                         for i, j in pairs])
        vals = np.nan_to_num(vals)
        ax.bar(x, vals, bottom=bottom, color=color, label=comp, width=0.6)
        bottom += vals
    tot = [matrix[(matrix.from_sipm == i) & (matrix.to_sipm == j) & (matrix.component == "total")].iloc[0] for i, j in pairs]
    ax.errorbar(x, [t.value for t in tot], yerr=[t.error for t in tot], fmt="none", ecolor=INK, capsize=4, lw=1.2)
    for k, t in enumerate(tot):
        ax.text(x[k], t.value + 0.02, f"{t.value:.3f}", ha="center", va="bottom", color=INK, fontsize=9)
    ax.set_xticks(x, [f"{i}→{j}" for i, j in pairs])
    ax.set_xlabel("SiPM pair (hit segment of i → signal in j)", color=INK2)
    ax.set_ylabel("photoelectrons in j per photoelectron in i", color=INK2)
    ax.set_title("Crosstalk matrix X(i→j) by component", color=INK, loc="left", fontsize=11)
    ax.legend(frameon=False, labelcolor=INK2, ncol=4, loc="upper right", fontsize=9)
    ax.set_ylim(0, max(1.15, ax.get_ylim()[1]))
    if title:
        fig.suptitle(title, color=INK2, fontsize=9)
    fig.tight_layout()
    fig.savefig(out_png, dpi=150, facecolor=SURFACE)
    plt.close(fig)


def plot_pulse_height(resp, model, out_png, title="") -> None:
    """Pulse-height spectrum (signal in pe units, gain spread included) per SiPM with the threshold."""
    import numpy as np

    n_sipm = resp["signal_pe"].shape[1]
    fig, axes = plt.subplots(1, n_sipm, figsize=(5.5 * n_sipm, 4.2), facecolor=SURFACE, squeeze=False)
    hi = max(float(np.percentile(resp["signal_pe"], 99.5)) * 1.1, model.threshold_pe * 2, 5)
    for j, ax in enumerate(axes[0]):
        _style(ax)
        s = resp["signal_pe"][:, j]
        ax.hist(s, bins=np.linspace(0, hi, 50), color=SIPM_COLORS[j % 2], ec=SURFACE)
        ax.axvline(model.threshold_pe, color=INK, ls="--", lw=1, label=f"threshold {model.threshold_pe} pe")
        ax.set_xlabel("signal [pe]", color=INK2)
        ax.set_ylabel("events", color=INK2)
        ax.set_title(f"SiPM {j}: mean {s.mean():.1f} pe, triggered {100 * resp['triggered'][:, j].mean():.0f}%",
                     color=INK, loc="left", fontsize=11)
        ax.legend(frameon=False, labelcolor=INK2, fontsize=9)
    if title:
        fig.suptitle(title, color=INK2, fontsize=9)
    fig.tight_layout()
    fig.savefig(out_png, dpi=150, facecolor=SURFACE)
    plt.close(fig)


# --- checkpoint 6: sweeps -------------------------------------------------------------------------------------
def plot_sweep(df, spec, out_png) -> None:
    """Crosstalk vs the swept parameter: total X(i->j) for every off-diagonal pair with errors (left) and the
    components of the first pair (right). Categorical parameters are placed at integer positions."""
    import numpy as np

    pcols = [c for c in df.columns if c.startswith("param:")]
    xcol = pcols[0]
    xs = df[xcol].tolist()
    numeric = all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in xs)
    xv = np.array(xs, dtype=float) if numeric else np.arange(len(xs))
    pairs = sorted({tuple(int(t) for t in c[2:].split("_")[0].split("to")) for c in df.columns
                    if c.startswith("X_") and c.endswith("_total")})
    pairs = [p for p in pairs if p[0] != p[1]] or pairs
    fig, (a, b) = plt.subplots(1, 2, figsize=(12, 4.5), facecolor=SURFACE)
    for ax in (a, b):
        _style(ax)
    palette = ["#2a78d6", "#eb6834", "#2e9e6b", "#8a7bd6", "#d6a52a", "#52514e"]
    for n, (i, j) in enumerate(pairs):
        y, e = df[f"X_{i}to{j}_total"].to_numpy(float), df[f"X_{i}to{j}_total_err"].to_numpy(float)
        a.errorbar(xv, y, yerr=e, marker="o", ms=4, lw=1.2, capsize=3, color=palette[n % len(palette)], label=f"{i}→{j}")
    a.set_ylabel("X(i→j) total [pe in j / pe in i]", color=INK2)
    a.set_title("Total crosstalk vs " + xcol[6:], color=INK, loc="left", fontsize=11)
    a.legend(frameon=False, labelcolor=INK2, fontsize=9)
    i, j = pairs[0]
    for comp, color in COMPONENT_COLORS.items():
        y, e = df[f"X_{i}to{j}_{comp}"].to_numpy(float), df[f"X_{i}to{j}_{comp}_err"].to_numpy(float)
        b.errorbar(xv, y, yerr=e, marker="o", ms=4, lw=1.2, capsize=3, color=color, label=comp)
    b.set_ylabel(f"X({i}→{j}) components", color=INK2)
    b.set_title(f"Components of X({i}→{j})", color=INK, loc="left", fontsize=11)
    b.legend(frameon=False, labelcolor=INK2, fontsize=9)
    for ax in (a, b):
        ax.set_xlabel(xcol[6:] + ("" if numeric else " (preset)"), color=INK2)
        if not numeric:
            ax.set_xticks(xv, [str(v) for v in xs])
        ax.set_ylim(bottom=0)
    fig.suptitle(f"Sweep '{spec.name}' on {spec.base}: {int(df['n_events'].iloc[0])} events per point", color=INK2, fontsize=9)
    fig.tight_layout()
    fig.savefig(out_png, dpi=150, facecolor=SURFACE)
    plt.close(fig)

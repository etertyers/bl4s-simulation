"""Design study (checkpoint 16; F added in 19): designs A-F under cosmic muons and a beam on a grid of hit positions.

Metric definitions (the same for every design, so unsegmented and segmented tiles can be compared):
- A hit belongs to a *side*: the SiPM channel it is meant for. Segmented tile: the segment that was hit (from the sim);
  unsegmented tile: the SiPM nearest to where the muon enters the slab.
- Crosstalk X = photoelectrons in the other SiPM per photoelectron in the hit side's SiPM, split into optical leakage
  (light made at the hit that reached the other SiPM), particle leakage (the charged particle crossed into the other
  segment), SiPM-internal (SiPM crosstalk, afterpulses, dark counts) and total. On an unsegmented tile all
  light made at the hit is the hit side's, so any light seen by the other SiPM is optical leakage by definition.
- Light yield: primary photoelectrons (both SiPMs, no SiPM-internal counts) per MeV deposited.
- Uniformity (beam grid): min / mean over the grid of the hit side's pe per MeV (1 = the channel sees the same light
  wherever the muon crosses).
"""
from __future__ import annotations

import copy
import json
import time
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

from bl4s.analysis import (_ratio_with_error, classify, load_ntuples, load_run_config, sipm_segments)
from bl4s.config import REPO, ConfigError, parse_config
from bl4s.sipm import CATEGORIES, load_model, respond

DESIGN_DIR = REPO / "configs" / "designs"
OUT_DIR = REPO / "docs" / "plots" / "designs"
WORK_DIR = REPO / "out" / "design_study"
GRID_X = [-20.0, -12.0, -6.0, -2.0, 2.0, 6.0, 12.0, 20.0]
GRID_Y = [0.0, 10.0, 20.0]
COMPONENTS = ["optical", "particle", "sipm", "total"]


def design_files(directory: Path = DESIGN_DIR) -> dict:
    """{'A': path, ...} from design_<letter>_*.yaml and <LETTER>.yaml in configs/designs/, in letter order."""
    out = {p.stem.split("_")[1].upper(): p for p in Path(directory).glob("design_*.yaml")}
    out.update({p.stem: p for p in Path(directory).glob("[A-Z].yaml")})
    out = dict(sorted(out.items()))
    if not out:
        raise ConfigError(f"no design presets in {DESIGN_DIR}")
    return out


def design_name(path: Path) -> str:
    """Short name: from the file name (design_a_shared_pad -> 'shared pad'), else from the first comment line of
    <LETTER>.yaml ('# Design F: two tiles, ...' -> 'two tiles')."""
    if path.stem.startswith("design_"):
        return " ".join(path.stem.split("_")[2:])
    first = path.read_text().splitlines()[0]
    if ": " not in first or not first.startswith("# Design "):
        raise ConfigError(f"{path}: the first line must be '# Design {path.stem}: short name, ...'")
    return first.split(": ", 1)[1].split(",")[0].split(".")[0].strip()


def design_title(letter: str, path: Path) -> str:
    return f"{letter}: {design_name(path)}"


def _entry_x_y(prim: dict, half: tuple, zlo: float) -> tuple:
    """Entry point (x, y) of each primary's straight line into the slab box [-hx,hx]x[-hy,hy]x[zlo,0]; NaN if it misses."""
    p = np.stack([prim["x_mm"], prim["y_mm"], prim["z_mm"]], axis=1)
    d = np.stack([prim["dx"], prim["dy"], prim["dz"]], axis=1)
    lo, hi = np.array([-half[0], -half[1], zlo]), np.array([half[0], half[1], 0.0])
    with np.errstate(divide="ignore", invalid="ignore"):
        t1, t2 = (lo - p) / d, (hi - p) / d
    tmin = np.nanmax(np.minimum(t1, t2), axis=1)
    tmax = np.nanmin(np.maximum(t1, t2), axis=1)
    hit = (tmax >= tmin) & (tmax > 0)
    pt = p + np.maximum(tmin, 0)[:, None] * d
    return np.where(hit, pt[:, 0], np.nan), np.where(hit, pt[:, 1], np.nan)


def hit_sides(cfg, geometry: dict, events: dict, prim: dict) -> dict:
    """event_id -> side (index of the SiPM the hit is meant for), for events that deposited energy in the slab."""
    sipm = sorted((v for v in geometry["volumes"] if v["kind"] == "sipm"), key=lambda v: v["sipm_index"])
    seg_of = sipm_segments(geometry)
    segmented = cfg.n_segments > 1
    ent = {}
    if not segmented:
        sx, sy, sz = (h - l for l, h in zip(*cfg.bounds()))
        ex, ey = _entry_x_y(prim, (sx / 2, sy / 2), -sz)
        ent = {int(e): (x, y) for e, x, y in zip(prim["event_id"], ex, ey)}
    out = {}
    for e, edep, seg in zip(events["event_id"], events["edep_MeV"], events["hit_segment"]):
        if edep <= 0:
            continue
        if segmented:
            if int(seg) in seg_of:
                out[int(e)] = seg_of.index(int(seg))
            continue
        x, y = ent.get(int(e), (np.nan, np.nan))
        if np.isnan(x):
            continue
        dist = [(x - v["center"][0]) ** 2 + (y - v["center"][1]) ** 2 for v in sipm]
        order = np.argsort(dist)
        if abs(dist[order[0]] - dist[order[1]]) < 1e-9:
            continue  # exactly between two SiPMs
        out[int(e)] = int(order[0])
    return out


def run_metrics(run_dir, seed: int = 1) -> list:
    """One dict per side that has events: crosstalk components with errors, pe per MeV."""
    run_dir = Path(run_dir)
    cfg = load_run_config(run_dir)
    geometry = json.loads((run_dir / "geometry.json").read_text())
    events, photons = load_ntuples(run_dir)
    n_sipm = len(sipm_segments(geometry))
    if n_sipm != 2:
        raise ConfigError(f"design study needs exactly 2 SiPMs, {run_dir.name} has {n_sipm}")
    import uproot

    with uproot.open(run_dir / "sim.root") as f:
        prim = f["primaries"].arrays(library="np")
    side = hit_sides(cfg, geometry, events, prim)
    ids = np.sort(events["event_id"])
    ev_side = np.array([side.get(int(e), -1) for e in ids])
    segmented = cfg.n_segments > 1
    ph = dict(photons)
    if segmented:
        seg_of = sipm_segments(geometry)
    else:  # one scintillator: everything made at the hit belongs to the hit side's channel
        seg_of = [0, 1]
        smap = dict(zip(ids.tolist(), ev_side.tolist()))
        ph["origin_segment"] = np.array([smap.get(int(e), 0) for e in ph["event_id"]])
        ph["particle_leak"] = np.zeros(len(ph["event_id"]), dtype=int)
    cat = classify(ph, seg_of)
    resp = respond(ph, ids, cat, n_sipm, load_model(cfg.sipm.model, cfg.sipm.overrides), seed=seed)
    order = {int(e): k for k, e in enumerate(events["event_id"])}
    edep = np.array([events["edep_MeV"][order[int(e)]] for e in ids])
    prim_pe = resp["direct"] + resp["optical"] + resp["particle"]
    rows = []
    for h in range(n_sipm):
        sel = ev_side == h
        if sel.sum() < 2:
            continue
        w = 1 - h
        den = resp["pe"][sel, h].astype(float)
        row = {"side": h, "n_events": int(sel.sum())}
        tot = np.zeros(sel.sum())
        for c in CATEGORIES:
            num = resp[c][sel, w].astype(float)
            tot += num
            if c in COMPONENTS:
                row[f"X_{c}"], row[f"X_{c}_err"] = _ratio_with_error(num, den)
        row["X_total"], row["X_total_err"] = _ratio_with_error(tot, den)
        y_right = prim_pe[sel, h] / edep[sel]
        y_all = prim_pe[sel].sum(axis=1) / edep[sel]
        n = sel.sum()
        row.update(pe_per_MeV_side=float(y_right.mean()), pe_per_MeV_side_err=float(y_right.std(ddof=1) / np.sqrt(n)),
                   pe_per_MeV=float(y_all.mean()), pe_per_MeV_err=float(y_all.std(ddof=1) / np.sqrt(n)))
        rows.append(row)
    return rows


# ---- running the study -----------------------------------------------------------------------------------------

def beam_grid(cfg, grid_x=GRID_X, grid_y=GRID_Y) -> list:
    """Hit positions of one design. GRID_X is written for one 50 mm slab (distance from the middle of 0..25 mm). On
    separate tiles the same relative positions are used across each half: x -> sign(x) (gap/2 + |x| width/25), where
    width is a tile's width in x and gap the space between the two tiles. y is unchanged."""
    if cfg.tiles is None:
        return [(x, y) for y in grid_y for x in grid_x]
    boxes = sorted(cfg.tile_boxes())
    if len(boxes) != 2 or abs(boxes[0][1][0] + boxes[1][0][0]) > 1e-3:
        raise ConfigError("design study: the beam grid for `tiles` expects two tiles mirrored about x = 0")
    half_gap, width = boxes[1][0][0], boxes[1][1][0] - boxes[1][0][0]
    return [(round(float(np.sign(x)) * (half_gap + abs(x) * width / 25.0), 3), y) for y in grid_y for x in grid_x]


def cosmic_source(cfg) -> dict:
    """Cosmic muons from a plane at z = 50 mm reaching at least 15 mm past the scintillator, never under 40 mm half size
    (40 x 40 mm for the 50 mm tile of designs A-E)."""
    lo, hi = cfg.bounds()
    half = [max(40.0, round(max(-lo[a], hi[a]) + 15.0, 1)) for a in (0, 1)]
    half = [int(h) if h == int(h) else h for h in half]  # keeps run keys of the site cache unchanged for A-E
    return {"type": "cosmic", "particle": "mu-", "plane_z": 50, "plane_half_size": half, "max_zenith_deg": 90,
            "energy_min_MeV": 100, "energy_max_MeV": 100000}


def _write_cfg(base: dict, path: Path, source: dict, events: int, seed: int) -> Path:
    d = copy.deepcopy(base)
    d["source"], d["run"] = source, {**d["run"], "events": events, "seed": seed}
    parse_config(d)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(d))
    return path


def run_study(beam_events: int = 100, cosmic_events: int = 1500, grid_x=GRID_X, grid_y=GRID_Y, work: Path = WORK_DIR,
              designs: dict | None = None, threads: int | None = None, log=print) -> pd.DataFrame:
    """Run every design on the beam grid and with cosmic muons; return the per-run metrics table (also saved as
    docs/plots/designs/runs.csv). Same seeds for every design (common random numbers)."""
    from bl4s.runner import run

    designs = designs or design_files()
    rows = []
    t0 = time.time()
    for letter, path in designs.items():
        base = yaml.safe_load(path.read_text())
        if threads:
            base["run"]["threads"] = threads
        parsed = parse_config(base)
        pts = [("beam", x, y) for x, y in beam_grid(parsed, grid_x, grid_y)] + [("cosmic", None, None)]
        for k, (kind, x, y) in enumerate(pts):
            if kind == "beam":
                src = copy.deepcopy(base["source"])
                src.update(type="beam", hit=[x, y])
                ev = beam_events
            else:
                src = cosmic_source(parsed)
                ev = cosmic_events
            name = f"{letter}_{kind}" + (f"_{x:+.0f}_{y:+.0f}" if kind == "beam" else "")
            cfgp = _write_cfg(base, work / "cfg" / f"{name}.yaml", src, ev, 1000 + k)
            out = run(cfgp, out_dir=work / "runs" / name)
            for r in run_metrics(out):
                rows.append({"design": letter, "source": kind, "x": x, "y": y, **r})
        log(f"design {letter} done ({time.time() - t0:.0f} s)")
    df = pd.DataFrame(rows)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    df.to_csv(OUT_DIR / "runs.csv", index=False)
    return df


# ---- ranking ---------------------------------------------------------------------------------------------------

def _mean_err(vals, errs):
    v, e = np.asarray(vals, float), np.asarray(errs, float)
    return float(np.nanmean(v)), float(np.sqrt(np.nansum(e ** 2)) / max(np.isfinite(v).sum(), 1))


def summarise(runs: pd.DataFrame) -> pd.DataFrame:
    """Ranked table, one row per design. Beam columns: mean over the grid points (each position counts once).
    Cosmic columns: mean over the two sides. Rank = by total crosstalk (beam grid), lowest first."""
    rows = []
    for letter, g in runs.groupby("design"):
        b, c = g[g.source == "beam"], g[g.source == "cosmic"]
        row = {"design": letter, "n_positions": len(b)}
        for comp in COMPONENTS:
            row[f"X_{comp}"], row[f"X_{comp}_err"] = _mean_err(b[f"X_{comp}"], b[f"X_{comp}_err"])
            row[f"cosmic_X_{comp}"], row[f"cosmic_X_{comp}_err"] = _mean_err(c[f"X_{comp}"], c[f"X_{comp}_err"])
        row["pe_per_MeV"], row["pe_per_MeV_err"] = _mean_err(b.pe_per_MeV, b.pe_per_MeV_err)
        row["cosmic_pe_per_MeV"], row["cosmic_pe_per_MeV_err"] = _mean_err(c.pe_per_MeV, c.pe_per_MeV_err)
        u = b.pe_per_MeV_side.to_numpy()
        row["uniformity"] = float(u.min() / u.mean())
        row["uniformity_cv"] = float(u.std(ddof=1) / u.mean())
        rows.append(row)
    t = pd.DataFrame(rows)
    t = t.sort_values(["X_total", "design"]).reset_index(drop=True)
    t.insert(0, "rank", np.arange(1, len(t) + 1))
    t["rank_yield"] = t.pe_per_MeV.rank(ascending=False).astype(int)
    t["rank_uniformity"] = t.uniformity.rank(ascending=False).astype(int)
    return t


def save_ranking(runs: pd.DataFrame, out: Path = OUT_DIR) -> pd.DataFrame:
    out.mkdir(parents=True, exist_ok=True)
    t = summarise(runs)
    t.to_csv(out / "ranking.csv", index=False)
    return t


# ---- plots -----------------------------------------------------------------------------------------------------
COMP_COLORS = {"optical": "#d95f02", "particle": "#7570b3", "sipm": "#1b9e77"}


def _cell_edges(c) -> np.ndarray:
    """Edges of the map cells around the grid coordinates c (midpoints; a single value gets a 4 mm cell)."""
    c = np.asarray(c, float)
    if len(c) == 1:
        return np.array([c[0] - 2.0, c[0] + 2.0])
    mid = (c[:-1] + c[1:]) / 2
    return np.concatenate([[c[0] - (mid[0] - c[0])], mid, [c[-1] + (c[-1] - mid[-1])]])


def make_plots(runs: pd.DataFrame, ranking: pd.DataFrame, out: Path = OUT_DIR, titles: dict | None = None) -> list:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    from bl4s.plots import INK, INK2, SURFACE, _style

    titles = titles or {d: d for d in ranking.design}
    out.mkdir(parents=True, exist_ok=True)
    order = list(ranking.design)
    paths = []

    def finish(fig, name):
        fig.tight_layout()
        p = out / name
        fig.savefig(p, dpi=150, facecolor=SURFACE)
        plt.close(fig)
        paths.append(p)

    # 1. crosstalk by component (beam grid mean, and cosmic)
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.4), facecolor=SURFACE, sharey=True)
    for ax, pre, ttl in ((axes[0], "", "Beam on a grid of hit positions"), (axes[1], "cosmic_", "Cosmic muons")):
        _style(ax)
        bottom = np.zeros(len(order))
        for comp, col in COMP_COLORS.items():
            vals = np.nan_to_num(np.array([ranking.set_index("design").loc[d, f"{pre}X_{comp}"] for d in order]))
            ax.bar(range(len(order)), vals, bottom=bottom, color=col, label=comp.replace("sipm", "SiPM-internal") + (" leakage" if comp != "sipm" else ""), width=0.6)
            bottom += vals
        tot = ranking.set_index("design").loc[order]
        ax.errorbar(range(len(order)), tot[f"{pre}X_total"], yerr=tot[f"{pre}X_total_err"], fmt="none", ecolor=INK, capsize=4)
        for k, v in enumerate(tot[f"{pre}X_total"]):
            ax.text(k, v + 0.02, f"{v:.3f}", ha="center", va="bottom", fontsize=8.5, color=INK)
        ax.set_xticks(range(len(order)), [f"{d}" for d in order])
        ax.set_title(ttl, loc="left", fontsize=10.5, color=INK)
        ax.set_xlabel("design (ranked by beam-grid total crosstalk)", color=INK2)
    axes[0].set_ylabel("pe in the other SiPM per pe in the hit side's SiPM", color=INK2)
    axes[0].legend(frameon=False, fontsize=8.5, labelcolor=INK2)
    axes[0].set_ylim(0, max(1.1, axes[0].get_ylim()[1]))
    finish(fig, "crosstalk_by_component.png")

    # 2. light yield and uniformity
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.2), facecolor=SURFACE)
    r = ranking.set_index("design").loc[order]
    for ax in axes:
        _style(ax)
    axes[0].bar(range(len(order)), r.pe_per_MeV, yerr=r.pe_per_MeV_err, color="#4c78a8", width=0.6, capsize=4, label="beam grid")
    axes[0].plot(range(len(order)), r.cosmic_pe_per_MeV, "o", color=INK, label="cosmic")
    axes[0].set_ylabel("primary pe per MeV (both SiPMs)", color=INK2)
    axes[0].legend(frameon=False, fontsize=8.5, labelcolor=INK2)
    axes[1].bar(range(len(order)), r.uniformity, color="#59a14f", width=0.6)
    for k, v in enumerate(r.uniformity):
        axes[1].text(k, v + 0.01, f"{v:.2f}", ha="center", fontsize=8.5, color=INK)
    axes[1].set_ylabel("uniformity: min / mean of hit side's pe per MeV", color=INK2)
    axes[1].set_ylim(0, 1.1)
    for ax in axes:
        ax.set_xticks(range(len(order)), order)
        ax.set_xlabel("design", color=INK2)
    axes[0].set_title("Light yield", loc="left", fontsize=10.5, color=INK)
    axes[1].set_title("Uniformity over the tile", loc="left", fontsize=10.5, color=INK)
    finish(fig, "light_yield_uniformity.png")

    # 3. crosstalk and light along the hit position (y = 0 row)
    b = runs[(runs.source == "beam") & (runs.y == 0)]
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.2), facecolor=SURFACE)
    for ax in axes:
        _style(ax)
    for k, d in enumerate(order):
        g = b[b.design == d].sort_values("x")
        axes[0].errorbar(g.x, g.X_total, yerr=g.X_total_err, marker="o", ms=4, lw=1.2, label=d, capsize=2)
        axes[1].plot(g.x, g.pe_per_MeV_side, marker="o", ms=4, lw=1.2, label=d)
    axes[0].set_ylabel("total crosstalk X", color=INK2)
    axes[1].set_ylabel("hit side's pe per MeV", color=INK2)
    for ax in axes:
        ax.set_xlabel("beam hit x (mm), y = 0", color=INK2)
    axes[0].legend(frameon=False, ncol=3, fontsize=8.5, labelcolor=INK2)
    axes[0].set_title("Crosstalk vs hit position", loc="left", fontsize=10.5, color=INK)
    axes[1].set_title("Light collection vs hit position", loc="left", fontsize=10.5, color=INK)
    finish(fig, "vs_hit_position.png")

    # 4. map of the hit side's pe/MeV on the grid, one panel per design
    bb = runs[runs.source == "beam"]
    ys = sorted(bb.y.unique())
    fig, axes = plt.subplots(1, len(order), figsize=(2.6 * len(order), 3.2), facecolor=SURFACE, sharey=True)
    vmax = bb.pe_per_MeV_side.max()
    for ax, d in zip(np.atleast_1d(axes), order):
        g = bb[bb.design == d]
        xs = sorted(g.x.unique())  # separate tiles use their own x positions
        z = np.full((len(ys), len(xs)), np.nan)
        for _, rr in g.iterrows():
            z[ys.index(rr.y), xs.index(rr.x)] = rr.pe_per_MeV_side
        im = ax.pcolormesh(_cell_edges(xs), _cell_edges(ys), z, vmin=0, vmax=vmax, cmap="viridis")
        ax.set_title(d, color=INK, fontsize=10)
        ax.set_xlabel("x (mm)", color=INK2)
    np.atleast_1d(axes)[0].set_ylabel("y (mm)", color=INK2)
    fig.colorbar(im, ax=list(np.atleast_1d(axes)), label="hit side's pe per MeV", shrink=0.85)
    p = out / "light_map.png"
    fig.savefig(p, dpi=150, facecolor=SURFACE, bbox_inches="tight")
    plt.close(fig)
    paths.append(p)
    return paths

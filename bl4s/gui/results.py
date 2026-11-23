"""Results, A/B comparison and sweep helpers for the GUI. Numbers come from `bl4s.analysis` unchanged."""
from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.graph_objects as go

from bl4s.analysis import analyse
from bl4s.config import REPO, ConfigError
from bl4s.sipm import CATEGORIES

COMPONENTS = CATEGORIES + ["total"]
SIPM_COLOURS = ["#2a78d6", "#d1495b", "#2ca58d", "#f2b134"]


def list_runs(out_root: Path | None = None) -> list[Path]:
    """Finished run directories (sim.root present), newest first. Sweep points and GUI scratch dirs are skipped."""
    root = Path(out_root or REPO / "out")
    if not root.is_dir():
        return []
    runs = [p for p in root.iterdir() if p.is_dir() and not p.name.startswith(("_", "sweep_")) and (p / "sim.root").is_file()
            and (p / "config.yaml").is_file()]
    return sorted(runs, key=lambda p: p.stat().st_mtime, reverse=True)


def load_results(run_dir, seed: int = 1) -> dict:
    """Analysis of a finished run (the same function the CLI uses). Raises ConfigError with a clear message."""
    run_dir = Path(run_dir)
    if not (run_dir / "sim.root").is_file():
        raise ConfigError(f"{run_dir}: no sim.root (run did not finish?)")
    try:
        return analyse(run_dir, seed=seed, make_plots=False)
    except ConfigError:
        raise
    except Exception as e:  # corrupt ntuple, missing data file, ...
        raise ConfigError(f"cannot analyse {run_dir.name}: {type(e).__name__}: {e}") from None


def matrix_table(matrix: pd.DataFrame) -> pd.DataFrame:
    """One row per ordered SiPM pair with 'value +- error' columns for every component."""
    rows = []
    for (i, j), g in matrix.groupby(["from_sipm", "to_sipm"]):
        r = {"from": f"SiPM {i + 1}", "to": f"SiPM {j + 1}", "events": int(g["n_events"].iloc[0])}
        for rec in g.itertuples():
            r[rec.component] = f"{rec.value:.4f} ± {rec.error:.4f}"
        rows.append(r)
    return pd.DataFrame(rows)


def matrix_figure(matrix: pd.DataFrame) -> go.Figure:
    """Heatmap of the total X(i->j) with the breakdown stacked in the hover text."""
    n = int(matrix["from_sipm"].max()) + 1
    z = np.full((n, n), np.nan)
    text = [["" for _ in range(n)] for _ in range(n)]
    for (i, j), g in matrix.groupby(["from_sipm", "to_sipm"]):
        v = {r.component: (r.value, r.error) for r in g.itertuples()}
        z[i, j] = v["total"][0]
        text[i][j] = "<br>".join(f"{c}: {v[c][0]:.4f} ± {v[c][1]:.4f}" for c in COMPONENTS)
    labels = [f"SiPM {k + 1}" for k in range(n)]
    fig = go.Figure(go.Heatmap(z=z, x=labels, y=labels, text=text, hovertemplate="%{y} → %{x}<br>%{text}<extra></extra>",
                               texttemplate="%{z:.3f}", colorscale="Blues", zmin=0, zmax=1, colorbar=dict(title="X total")))
    fig.update_layout(xaxis_title="signal appears in", yaxis_title="hit in segment of", yaxis_autorange="reversed",
                      height=380, margin=dict(l=0, r=0, t=10, b=0))
    return fig


def breakdown_figure(matrix: pd.DataFrame) -> go.Figure:
    """Stacked bars of the components of every off-diagonal pair, with the error of the total."""
    pairs = [(i, j) for (i, j) in sorted({(r.from_sipm, r.to_sipm) for r in matrix.itertuples()}) if i != j]
    colours = {"direct": "#8d99a6", "optical": "#2a78d6", "particle": "#eb6834", "sipm": "#8a7bd6"}
    fig = go.Figure()
    for c in CATEGORIES:
        ys, es = [], []
        for i, j in pairs:
            r = matrix[(matrix.from_sipm == i) & (matrix.to_sipm == j) & (matrix.component == c)].iloc[0]
            ys.append(r.value)
            es.append(r.error)
        fig.add_trace(go.Bar(x=[f"{i + 1}→{j + 1}" for i, j in pairs], y=ys, name=c, marker_color=colours[c],
                             error_y=dict(type="data", array=es, visible=True)))
    fig.update_layout(barmode="stack", yaxis_title="X(i→j) components", height=340, margin=dict(l=0, r=0, t=10, b=0))
    return fig


def pulse_height_figure(res: dict) -> go.Figure:
    sig = res["response"]["signal_pe"]
    thr = res["model"].threshold_pe
    hi = max(float(np.percentile(sig, 99.5)) * 1.1, thr * 2, 5)
    fig = go.Figure()
    for j in range(sig.shape[1]):
        fig.add_trace(go.Histogram(x=sig[:, j], xbins=dict(start=0, end=hi, size=hi / 50), name=f"SiPM {j + 1}",
                                   marker_color=SIPM_COLOURS[j % len(SIPM_COLOURS)], opacity=0.65))
    fig.add_vline(x=thr, line_dash="dash", annotation_text=f"threshold {thr} pe")
    fig.update_layout(barmode="overlay", xaxis_title="signal (pe)", yaxis_title="events", height=340,
                      margin=dict(l=0, r=0, t=10, b=0))
    return fig


def summary_numbers(res: dict) -> dict:
    s = res["summary"]
    return {"events": s["n_events"], "pe_per_MeV": s["pe_per_MeV"], "pe_per_MeV_error": s["pe_per_MeV_error"],
            "mean_edep_MeV": s["mean_edep_MeV"], "trigger_fraction": s["trigger_fraction"]}


# ---- A/B ---------------------------------------------------------------------------------------------------------

def compare_matrices(a: pd.DataFrame, b: pd.DataFrame) -> pd.DataFrame:
    """B - A per (from, to, component) with errors added in quadrature (independent runs)."""
    keys = ["from_sipm", "to_sipm", "component"]
    m = a.merge(b, on=keys, suffixes=("_a", "_b"))
    if len(m) == 0:
        raise ConfigError("the two runs have no common SiPM pairs to compare")
    m["diff"] = m["value_b"] - m["value_a"]
    m["diff_error"] = np.sqrt(m["error_a"] ** 2 + m["error_b"] ** 2)
    m["sigma"] = np.where(m["diff_error"] > 0, m["diff"] / m["diff_error"].where(m["diff_error"] > 0, np.nan), np.nan)
    return m[keys + ["value_a", "error_a", "value_b", "error_b", "diff", "diff_error", "sigma"]]


def compare_light_yield(sa: dict, sb: dict) -> dict:
    d = sb["pe_per_MeV"] - sa["pe_per_MeV"]
    e = math.hypot(sa["pe_per_MeV_error"], sb["pe_per_MeV_error"])
    return {"a": sa["pe_per_MeV"], "b": sb["pe_per_MeV"], "diff": d, "diff_error": e}


def compare_figure(cmp: pd.DataFrame, label_a: str, label_b: str) -> go.Figure:
    t = cmp[(cmp.component == "total") & (cmp.from_sipm != cmp.to_sipm)]
    x = [f"{r.from_sipm + 1}→{r.to_sipm + 1}" for r in t.itertuples()] or ["(single SiPM)"]
    fig = go.Figure()
    for lab, v, e, col in ((label_a, "value_a", "error_a", "#2a78d6"), (label_b, "value_b", "error_b", "#eb6834")):
        fig.add_trace(go.Bar(x=x, y=t[v], name=lab, marker_color=col, error_y=dict(type="data", array=t[e], visible=True)))
    fig.update_layout(barmode="group", yaxis_title="X total", height=340, margin=dict(l=0, r=0, t=10, b=0))
    return fig


# ---- sweep -------------------------------------------------------------------------------------------------------

SWEEP_PARAMS = {  # label -> (dotted path, example values)
    "Coupling index": ("coupling.index", [1.0, 1.2, 1.46]),
    "Coupling thickness (mm)": ("coupling.thickness", [0.05, 0.1, 0.5]),
    "Barrier preset": ("surfaces.barrier", ["ptfe", "esr", "absorber"]),
    "Barrier thickness (mm)": ("segmentation.barrier_thickness", [0.1, 0.5, 1.0]),
    "Hit x (mm)": ("source.hit.0", [-20, -10, 0, 10]),
    "Slab thickness (mm)": ("slab.size.2", [5, 10, 20]),
    "SiPM internal crosstalk": ("sipm.overrides.internal_crosstalk_prob", [0.0, 0.1, 0.3]),
}


def parse_values(text: str) -> list:
    """'1.0, 1.2, ptfe, [1, 2]' -> [1.0, 1.2, 'ptfe', [1, 2]] (YAML flow values). Refuses empty input."""
    import yaml

    try:
        vals = yaml.safe_load("[" + text + "]")
    except yaml.YAMLError as e:
        raise ValueError(f"cannot read the values {text!r}: {e}") from None
    vals = [v for v in vals if v is not None]
    if not vals:
        raise ValueError("give at least one value")
    return vals


def sweep_spec_dict(name: str, base_path, path: str, values: list, events: int) -> dict:
    """The same structure a hand-written configs/sweeps/*.yaml has."""
    return {"name": name, "base": str(base_path), "mode": "grid", "parameters": [{"path": path, "values": values}],
            "events": events}


def sweep_figure(df: pd.DataFrame, pair: tuple[int, int] | None = None) -> go.Figure:
    xcol = [c for c in df.columns if c.startswith("param:")][0]
    xs = df[xcol].tolist()
    numeric = all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in xs)
    x = xs if numeric else [str(v) for v in xs]
    pairs = sorted({tuple(int(t) for t in c[2:].split("_")[0].split("to")) for c in df.columns
                    if c.startswith("X_") and c.endswith("_total")})
    pairs = [p for p in pairs if p[0] != p[1]] or pairs
    pair = pair or pairs[0]
    i, j = pair
    colours = {"total": "#111111", "direct": "#8d99a6", "optical": "#2a78d6", "particle": "#eb6834", "sipm": "#8a7bd6"}
    fig = go.Figure()
    for c in COMPONENTS:
        fig.add_trace(go.Scatter(x=x, y=df[f"X_{i}to{j}_{c}"], mode="lines+markers", name=c, line=dict(color=colours[c]),
                                 error_y=dict(type="data", array=df[f"X_{i}to{j}_{c}_err"], visible=True)))
    fig.update_layout(xaxis_title=xcol[6:], yaxis_title=f"X({i + 1}→{j + 1})", height=380, margin=dict(l=0, r=0, t=10, b=0))
    return fig


def write_sweep_files(cfg, path: str, values: list, events: int, root: Path | None = None, name: str = "gui"):
    """Write the current settings and a one-parameter sweep spec; returns (spec_path, n_points).
    The spec is validated with the CLI's own loader and every point is validated before any run starts."""
    import datetime

    import yaml

    from bl4s.sweep import load_sweep, point_config, points

    root = Path(root or REPO / "out") / "_gui_sweeps"
    root.mkdir(parents=True, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    base = root / f"{name}_{stamp}_base.yaml"
    base.write_text(yaml.safe_dump(cfg.model_dump(mode="json", exclude_none=True), sort_keys=False))
    spec_path = root / f"{name}_{stamp}.yaml"
    spec_path.write_text(yaml.safe_dump(sweep_spec_dict(f"{name}_{path.replace('.', '_')}", base, path, values, events), sort_keys=False))
    spec = load_sweep(spec_path)
    pts = points(spec)
    for p in pts:
        point_config(spec, p)  # raises ConfigError for a bad path or value
    return spec_path, len(pts)

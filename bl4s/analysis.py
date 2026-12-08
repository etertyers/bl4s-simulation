"""Crosstalk analysis of one run directory: photons -> photoelectrons (sipm.py) -> crosstalk matrix, light yield and
pulse-height spectra. Outputs go to <run>/analysis/ (CSV) and <run>/plots/ (PNG)."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

from bl4s.config import Config, ConfigError, parse_config
from bl4s.sipm import CATEGORIES, DIRECT, OPTICAL, PARTICLE, SiPMModel, load_model, respond


def load_ntuples(run_dir) -> tuple[dict, dict]:
    import uproot

    f = Path(run_dir) / "sim.root"
    if not f.is_file():
        raise ConfigError(f"{f} not found: is {run_dir} a finished run directory?")
    with uproot.open(f) as r:
        events, photons = r["events"].arrays(library="np"), r["photons"].arrays(library="np")
    if "hit_segment" not in events:
        raise ConfigError(f"{f}: no 'hit_segment' column; rerun the simulation with the current build")
    return events, photons


def load_run_config(run_dir) -> Config:
    p = Path(run_dir) / "config.yaml"
    if not p.is_file():
        raise ConfigError(f"{p} not found")
    return parse_config(yaml.safe_load(p.read_text()))


def sipm_segments(geometry: dict) -> list[int]:
    """Segment each SiPM reads: the tile it is mounted on (`tiles` configs), else the segment under its centre (nearest
    segment centre if it sits over a barrier)."""
    segs = [v for v in geometry["volumes"] if v["kind"] == "segment"]
    sipms = sorted((v for v in geometry["volumes"] if v["kind"] == "sipm"), key=lambda v: v["sipm_index"])
    out = []
    for s in sipms:
        if "host_segment" in s:
            out.append(int(s["host_segment"]))
            continue
        x, y = s["center"][0], s["center"][1]
        inside = [g for g in segs if all(abs(s["center"][a] - g["center"][a]) <= g["half"][a] + 1e-9 for a in (0, 1))]
        g = inside[0] if inside else min(segs, key=lambda g: (g["center"][0] - x) ** 2 + (g["center"][1] - y) ** 2)
        out.append(int(g["segment_index"]))
    return out


def classify(photons: dict, seg_of_sipm: list[int]) -> np.ndarray:
    """Per photon: DIRECT (made in the segment of the SiPM it reached, by a particle that stayed in one segment),
    PARTICLE (made in that segment by a particle that had crossed from another segment), OPTICAL (made in another
    segment). Light made outside the slab (origin -1, e.g. Cerenkov in the pad) is not segment leakage: direct/particle."""
    own = np.asarray(seg_of_sipm)[photons["sipm"].astype(int)]
    cat = np.full(len(own), OPTICAL, dtype=int)
    same = (photons["origin_segment"] == own) | (photons["origin_segment"] < 0)
    cat[same & (photons["particle_leak"] == 0)] = DIRECT
    cat[same & (photons["particle_leak"] == 1)] = PARTICLE
    return cat


def _ratio_with_error(num: np.ndarray, den: np.ndarray) -> tuple[float, float]:
    """X = sum(num) / sum(den) over events, with the delta-method statistical error from the per-event spread."""
    n = len(num)
    A, B = num.sum(), den.sum()
    if B <= 0 or n < 2:
        return float("nan"), float("nan")
    x = A / B
    a, b = num / B * n, den / B * n  # scaled so that mean(b) = 1
    var = (np.var(a, ddof=1) + x * x * np.var(b, ddof=1) - 2 * x * np.cov(a, b, ddof=1)[0, 1]) / n
    return float(x), float(np.sqrt(max(var, 0.0)))


def crosstalk_matrix(resp: dict, hit_segment: np.ndarray, seg_of_sipm: list[int]) -> pd.DataFrame:
    """X(i->j) for each ordered SiPM pair: photoelectrons in SiPM j per photoelectron in SiPM i, for events whose
    primary hit the segment of SiPM i, split by how the signal got to j: direct light (same segment, no crossing),
    optical leakage, particle leakage and SiPM-internal (crosstalk + afterpulses + dark counts). total = sum.
    The diagonal total is 1 by construction."""
    n_sipm = resp["pe"].shape[1]
    rows = []
    for i in range(n_sipm):
        sel = hit_segment == seg_of_sipm[i]
        den = resp["pe"][sel, i].astype(float)
        for j in range(n_sipm):
            parts = {c: resp[c][sel, j].astype(float) for c in CATEGORIES}
            tot = sum(parts.values())
            for name, num in list(parts.items()) + [("total", tot)]:
                x, err = _ratio_with_error(num, den)
                rows.append({"from_sipm": i, "to_sipm": j, "component": name, "value": x, "error": err,
                             "n_events": int(sel.sum()), "pe_from": float(den.sum()), "pe_to": float(num.sum())})
    return pd.DataFrame(rows)


def light_yield(resp: dict, events: dict, ids: np.ndarray) -> dict:
    """Primary photoelectrons (all SiPMs, no SiPM-internal counts) per MeV deposited, mean over events with edep > 0."""
    order = {int(e): k for k, e in enumerate(events["event_id"])}
    edep = np.array([events["edep_MeV"][order[int(e)]] for e in ids])
    prim = (resp["direct"] + resp["optical"] + resp["particle"]).sum(axis=1)
    m = edep > 0
    y = prim[m] / edep[m]
    return {"pe_per_MeV": float(y.mean()), "pe_per_MeV_error": float(y.std(ddof=1) / np.sqrt(m.sum())) if m.sum() > 1 else float("nan"),
            "mean_edep_MeV": float(edep[m].mean()), "mean_primary_pe": float(prim[m].mean())}


def analyse(run_dir, seed: int = 1, make_plots: bool = True) -> dict:
    run_dir = Path(run_dir)
    cfg = load_run_config(run_dir)
    geometry = json.loads((run_dir / "geometry.json").read_text())
    model = load_model(cfg.sipm.model, cfg.sipm.overrides)
    events, photons = load_ntuples(run_dir)
    ids = np.sort(events["event_id"])
    seg_of_sipm = sipm_segments(geometry)
    n_sipm = len(seg_of_sipm)
    cat = classify(photons, seg_of_sipm)
    resp = respond(photons, ids, cat, n_sipm, model, seed=seed)
    order = {int(e): k for k, e in enumerate(events["event_id"])}
    hit = np.array([events["hit_segment"][order[int(e)]] for e in ids])
    matrix = crosstalk_matrix(resp, hit, seg_of_sipm)
    ly = light_yield(resp, events, ids)
    out = run_dir / "analysis"
    out.mkdir(exist_ok=True)
    matrix.to_csv(out / "crosstalk.csv", index=False)
    per_event = pd.DataFrame({"event_id": ids, "hit_segment": hit})
    for j in range(n_sipm):
        for c in CATEGORIES + ["pe", "signal_pe", "triggered"]:
            per_event[f"sipm{j}_{c}"] = resp[c][:, j]
    per_event.to_csv(out / "per_event.csv", index=False)
    summary = {"run": run_dir.name, "sipm_model": model.name, "n_events": int(len(ids)), "sipm_segments": seg_of_sipm,
               **ly, "trigger_fraction": [float(resp["triggered"][:, j].mean()) for j in range(n_sipm)],
               "sipm_params": model.as_dict()}
    for _, r in matrix.iterrows():
        summary[f"X_{r.from_sipm}to{r.to_sipm}_{r.component}"] = r.value
        summary[f"X_{r.from_sipm}to{r.to_sipm}_{r.component}_err"] = r.error
    pd.DataFrame([{k: (json.dumps(v) if isinstance(v, (list, dict)) else v) for k, v in summary.items()}]).to_csv(
        out / "summary.csv", index=False)
    if make_plots:
        from bl4s.plots import plot_crosstalk_matrix, plot_pulse_height

        pdir = run_dir / "plots"
        pdir.mkdir(exist_ok=True)
        plot_crosstalk_matrix(matrix, pdir / "crosstalk_matrix.png", title=run_dir.name)
        plot_pulse_height(resp, model, pdir / "pulse_height.png", title=run_dir.name)
    return {"matrix": matrix, "summary": summary, "response": resp, "model": model, "hit_segment": hit, "event_ids": ids}


def format_table(matrix: pd.DataFrame) -> str:
    comps = CATEGORIES + ["total"]
    lines = ["from -> to   " + "".join(f"{c:>20}" for c in comps)]
    for (i, j), g in matrix.groupby(["from_sipm", "to_sipm"]):
        vals = {r.component: (r.value, r.error) for r in g.itertuples()}
        lines.append(f"SiPM {i} -> {j}  " + "".join(f"{vals[c][0]:>11.4f} +- {vals[c][1]:<6.4f}" for c in comps))
    return "\n".join(lines)

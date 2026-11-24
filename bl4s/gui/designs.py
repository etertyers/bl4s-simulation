"""Designs tab: show the checkpoint 16 design study (ranked table and comparison plots) saved in docs/plots/designs/."""
from __future__ import annotations

from pathlib import Path

import pandas as pd

from bl4s import design_study as D

IMAGES = [("crosstalk_by_component.png", "Crosstalk by component"),
          ("light_yield_uniformity.png", "Light yield and uniformity"),
          ("vs_hit_position.png", "Along the tile (y = 0)"),
          ("light_map.png", "Light map over the hit grid")]


def study_dir() -> Path:
    return D.OUT_DIR


def load_study(directory: Path | None = None):
    """(ranking, runs, [(png path, caption)]) or None when the study has not been run."""
    d = Path(directory) if directory else study_dir()
    if not (d / "ranking.csv").is_file() or not (d / "runs.csv").is_file():
        return None
    return pd.read_csv(d / "ranking.csv"), pd.read_csv(d / "runs.csv"), [(d / f, c) for f, c in IMAGES if (d / f).is_file()]


def display_table(ranking: pd.DataFrame, titles: dict | None = None) -> pd.DataFrame:
    """Compact table with 'value +- error' strings, ranked by total crosstalk."""
    pm = lambda r, c, n=3: f"{r[c]:.{n}f} ± {r[c + '_err']:.{n}f}"
    rows = []
    for _, r in ranking.iterrows():
        rows.append({"Rank": int(r["rank"]), "Design": (titles or {}).get(r.design, r.design),
                     "Optical": pm(r, "X_optical"), "Particle": pm(r, "X_particle"), "SiPM internal": pm(r, "X_sipm"),
                     "Total": pm(r, "X_total"), "Cosmic total": pm(r, "cosmic_X_total"),
                     "Light yield (pe/MeV)": pm(r, "pe_per_MeV", 0), "Uniformity": f"{r.uniformity:.2f}"})
    return pd.DataFrame(rows)


def design_titles() -> dict:
    return {k: D.design_title(k, p) for k, p in D.design_files().items()}

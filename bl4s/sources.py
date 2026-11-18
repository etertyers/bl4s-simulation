"""Source specification for the C++ generator (source.json) and spectrum helpers. Units: mm, MeV, rad."""
from __future__ import annotations

import csv
import math
from typing import List

import numpy as np

from bl4s.config import BeamSource, CosmicSource, Sr90Source, spectrum_path


def read_spectrum(name: str):
    """Return (T_MeV, dN_dT) arrays from data/sources/<name> (CSV with '#' comments and a header)."""
    rows = [r for r in csv.reader(l for l in spectrum_path(name).read_text().splitlines() if not l.startswith("#"))]
    if rows[0] != ["T_MeV", "dN_dT"]:
        raise ValueError(f"{name}: expected columns T_MeV,dN_dT, got {rows[0]}")
    a = np.array([[float(x) for x in r] for r in rows[1:]])
    return a[:, 0], a[:, 1]


def spectrum_mean_MeV(name: str, lo: float = 0.0, hi: float = math.inf) -> float:
    T, f = read_spectrum(name)
    m = (T >= lo) & (T <= hi)
    return float(np.trapezoid(T[m] * f[m], T[m]) / np.trapezoid(f[m], T[m]))


def cos2_mean_cos_theta(max_deg: float) -> float:
    """<cos theta> for dN/dOmega ~ cos^2(theta) on [0, max]: used by tests as the reference value."""
    t = np.linspace(0.0, math.radians(max_deg), 2001)
    w = np.cos(t) ** 2 * np.sin(t)
    return float(np.trapezoid(np.cos(t) * w, t) / np.trapezoid(w, t))


def _table(name: str, lo: float, hi: float) -> dict:
    T, f = read_spectrum(name)
    m = (T >= lo) & (T <= hi)
    if m.sum() < 2:
        raise ValueError(f"{name}: fewer than 2 spectrum points in [{lo}, {hi}] MeV")
    return {"type": "table", "file": name, "T_MeV": T[m].tolist(), "pdf": f[m].tolist()}


def source_spec(src) -> dict:
    """The source.json content read by the C++ PrimaryGenerator (mm, MeV, rad)."""
    if isinstance(src, BeamSource):
        d = src.unit_direction()
        sx, sy = src.spot_sigma
        pos = {"type": "gauss" if sx > 0 or sy > 0 else "point", "centre": src.start_position(), "sigma": [sx, sy]}
        ang = ({"type": "gauss", "axis": d, "sigma_rad": src.divergence_mrad / 1000.0} if src.divergence_mrad > 0
               else {"type": "fixed", "axis": d})
        return {"particle": src.particle, "energy": {"type": "mono", "value_MeV": src.kinetic_energy_MeV()},
                "position": pos, "direction": ang}
    if isinstance(src, CosmicSource):
        return {"particle": src.particle,
                "energy": _table(src.spectrum_file, src.energy_min_MeV, src.energy_max_MeV),
                "position": {"type": "plane", "centre": [0.0, 0.0, src.plane_z], "half": list(src.plane_half_size)},
                "direction": {"type": "cos2", "axis": [0.0, 0.0, -1.0], "cos_min": math.cos(math.radians(src.max_zenith_deg))}}
    if isinstance(src, Sr90Source):
        return {"particle": src.particle, "energy": _table(src.spectrum_file, 0.0, math.inf),
                "position": {"type": "point", "centre": list(src.position)},
                "direction": {"type": "cone", "axis": src.unit_direction(),
                              "cos_min": math.cos(math.radians(src.cone_half_angle_deg()))}}
    raise TypeError(f"unknown source {type(src).__name__}")

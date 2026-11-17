"""Load and validate optical properties from data/materials/*.yaml and data/surfaces/*.yaml.

Wavelengths are nm, lengths mm, times ns. Anything missing or unphysical raises ConfigError naming the file and field.
"""
from __future__ import annotations

import math
from pathlib import Path

from bl4s.config import ConfigError

SURFACE_TYPES = {"dielectric_dielectric", "dielectric_metal"}
SURFACE_FINISHES = {"polished", "ground"}


def table(path, field, value, *, lo=None, hi=None, strictly_positive=False):
    """Validate a [[wavelength_nm, value], ...] table and return it as a list of [float, float]."""
    if not isinstance(value, list) or len(value) < 2:
        raise ConfigError(f"{path}: {field}: need a table [[wavelength_nm, value], ...] with at least 2 rows")
    out = []
    for row in value:
        if not (isinstance(row, (list, tuple)) and len(row) == 2 and all(isinstance(x, (int, float)) for x in row)):
            raise ConfigError(f"{path}: {field}: bad row {row!r}, expected [wavelength_nm, value]")
        out.append([float(row[0]), float(row[1])])
    wl = [r[0] for r in out]
    if any(w <= 0 for w in wl) or any(b <= a for a, b in zip(wl, wl[1:])):
        raise ConfigError(f"{path}: {field}: wavelengths must be positive and strictly increasing")
    for _, v in out:
        if not math.isfinite(v) or (strictly_positive and v <= 0) or (lo is not None and v < lo) or (hi is not None and v > hi):
            raise ConfigError(f"{path}: {field}: value {v} out of range")
    return out


def _num(path, field, d, key, *, gt=None, ge=None):
    if key not in d:
        raise ConfigError(f"{path}: {field}.{key} is missing")
    v = d[key]
    if not isinstance(v, (int, float)) or isinstance(v, bool) or (gt is not None and v <= gt) or (ge is not None and v < ge):
        raise ConfigError(f"{path}: {field}.{key}={v!r} is invalid")
    return float(v)


def parse_material_optics(path: Path, block) -> dict | None:
    """Return the validated optics dict for a material file, or None if the file has no optics block."""
    if block is None:
        return None
    if not isinstance(block, dict):
        raise ConfigError(f"{path}: optics must be a mapping")
    unknown = set(block) - {"rindex", "abs_length_mm", "rayleigh_length_mm", "scintillation"}
    if unknown:
        raise ConfigError(f"{path}: unknown optics keys {sorted(unknown)}")
    if "rindex" not in block:
        raise ConfigError(f"{path}: optics.rindex is required")
    out = {"rindex": table(path, "optics.rindex", block["rindex"], lo=1.0)}
    for key in ("abs_length_mm", "rayleigh_length_mm"):
        if key in block:
            out[key] = table(path, f"optics.{key}", block[key], strictly_positive=True)
    if "scintillation" in block:
        s = block["scintillation"]
        if not isinstance(s, dict):
            raise ConfigError(f"{path}: optics.scintillation must be a mapping")
        wl_lo, wl_hi = out["rindex"][0][0], out["rindex"][-1][0]
        spec = table(path, "optics.scintillation.spectrum", s.get("spectrum"), lo=0.0)
        if spec[0][0] < wl_lo or spec[-1][0] > wl_hi:
            raise ConfigError(f"{path}: scintillation spectrum {spec[0][0]}-{spec[-1][0]} nm is outside the rindex range {wl_lo}-{wl_hi} nm")
        if max(v for _, v in spec) <= 0:
            raise ConfigError(f"{path}: optics.scintillation.spectrum is all zero")
        out["scintillation"] = {
            "yield_per_MeV": _num(path, "optics.scintillation", s, "yield_per_MeV", gt=0),
            "spectrum": spec,
            "fast_time_ns": _num(path, "optics.scintillation", s, "fast_time_ns", gt=0),
            "rise_time_ns": _num(path, "optics.scintillation", s, "rise_time_ns", ge=0),
            "resolution_scale": _num(path, "optics.scintillation", s, "resolution_scale", ge=0),
            "birks_mm_per_MeV": _num(path, "optics.scintillation", s, "birks_mm_per_MeV", ge=0),
        }
    return out


def parse_surface(path: Path, d: dict) -> dict:
    """Return the validated UNIFIED surface preset."""
    if not isinstance(d, dict):
        raise ConfigError(f"{path}: surface file must be a mapping")
    typ, finish = d.get("type"), d.get("finish")
    if typ not in SURFACE_TYPES:
        raise ConfigError(f"{path}: type={typ!r}, expected one of {sorted(SURFACE_TYPES)}")
    if d.get("model") != "unified":
        raise ConfigError(f"{path}: model={d.get('model')!r}, only 'unified' is supported")
    if finish not in SURFACE_FINISHES:
        raise ConfigError(f"{path}: finish={finish!r}, expected one of {sorted(SURFACE_FINISHES)}")
    out = {"name": d.get("name"), "type": typ, "model": "unified", "finish": finish}
    if typ == "dielectric_metal":
        out["reflectivity"] = table(path, "reflectivity", d.get("reflectivity"), lo=0.0, hi=1.0)
        for k in ("specular_lobe", "specular_spike", "backscatter"):
            out[k] = _num(path, "surface", d, k, ge=0)
        if out["specular_lobe"] + out["specular_spike"] + out["backscatter"] > 1.0 + 1e-9:
            raise ConfigError(f"{path}: specular_lobe + specular_spike + backscatter must be <= 1")
    return out

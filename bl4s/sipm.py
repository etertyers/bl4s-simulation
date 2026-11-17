"""SiPM response: photons at a SiPM face -> photoelectrons, internal crosstalk, afterpulses, dark counts, gain
spread and a threshold. Parameters come from data/sipm/<model>.yaml (plus config overrides). Units: nm, ns, MeV."""
from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import yaml

from bl4s.config import DATA_DIR, SIPM_RESPONSE_KEYS, ConfigError, sipm_model_path

# Photon categories by origin, relative to the SiPM that detects them (see analysis.py):
DIRECT, OPTICAL, PARTICLE = 0, 1, 2
CATEGORIES = ["direct", "optical", "particle", "sipm"]


@dataclass
class SiPMModel:
    name: str
    wavelength_nm: np.ndarray
    pde: np.ndarray
    pde_scale: float
    fill_factor: float
    gain_spread: float
    dark_count_rate_MHz: float
    internal_crosstalk_prob: float
    afterpulse_prob: float
    afterpulse_tau_ns: float
    integration_window_ns: float
    threshold_pe: float

    def pde_at(self, wavelength_nm) -> np.ndarray:
        """PDE x scale x fill factor, linear interpolation, zero outside the table."""
        p = np.interp(wavelength_nm, self.wavelength_nm, self.pde, left=0.0, right=0.0)
        return p * self.pde_scale * self.fill_factor

    def as_dict(self) -> dict:
        return {k: getattr(self, k) for k in sorted(SIPM_RESPONSE_KEYS)}


def load_model(name: str, overrides: dict | None = None) -> SiPMModel:
    path = sipm_model_path(name)
    if not path.is_file():
        raise ConfigError(f"SiPM model file not found: {path}")
    d = yaml.safe_load(path.read_text())
    missing = SIPM_RESPONSE_KEYS - set(d)
    if missing or "pde_file" not in d:
        raise ConfigError(f"{path}: missing keys {sorted(missing | ({'pde_file'} - set(d)))}")
    d.update(overrides or {})
    pde_path = DATA_DIR / "sipm" / d["pde_file"]
    if not pde_path.is_file():
        raise ConfigError(f"{path}: pde_file {pde_path} not found")
    rows = [r for r in csv.reader(l for l in pde_path.read_text().splitlines() if l and not l.startswith("#"))]
    if rows[0] != ["wavelength_nm", "pde"]:
        raise ConfigError(f"{pde_path}: expected columns wavelength_nm,pde")
    a = np.array([[float(x) for x in r] for r in rows[1:]])
    if len(a) < 2 or np.any(np.diff(a[:, 0]) <= 0) or np.any(a[:, 1] < 0) or np.any(a[:, 1] > 1):
        raise ConfigError(f"{pde_path}: wavelengths must increase and 0 <= pde <= 1")
    return SiPMModel(name=d.get("name", name), wavelength_nm=a[:, 0], pde=a[:, 1],
                     **{k: float(d[k]) for k in SIPM_RESPONSE_KEYS})


def _borel_extra(n_primary: np.ndarray, p_xt: float, rng: np.random.Generator) -> np.ndarray:
    """Extra avalanches from internal crosstalk for each entry of n_primary (a branching process: every
    avalanche triggers Poisson(lambda) others, lambda = -ln(1 - p) so that P(at least one) = p)."""
    lam = -np.log1p(-p_xt) if p_xt > 0 else 0.0
    extra = np.zeros_like(n_primary)
    if lam <= 0:
        return extra
    gen = n_primary.copy()
    for _ in range(100):  # generations; lambda < 1 so this terminates fast
        if not gen.any():
            break
        gen = rng.poisson(lam * gen)
        extra += gen
    return extra


def respond(photons: dict, event_ids: np.ndarray, category: np.ndarray, n_sipm: int, model: SiPMModel,
            seed: int = 1) -> dict:
    """Apply the SiPM model to the photons of a run.

    photons: arrays from the 'photons' ntuple (event_id, sipm, time_ns, wavelength_nm, ...).
    category: per photon, DIRECT / OPTICAL / PARTICLE relative to the SiPM it reached (from analysis.classify).
    Returns arrays of shape [n_events, n_sipm] keyed by component ('direct', 'optical', 'particle', 'sipm') with
    the photoelectron counts, plus 'pe' (total), 'signal_pe' (with gain spread) and 'triggered'. Rows follow event_ids.
    """
    rng = np.random.default_rng(seed)
    # The ntuple row order depends on thread scheduling; sort so the random detection is reproducible.
    order = np.lexsort((photons["wavelength_nm"], photons["time_ns"], photons["sipm"], photons["event_id"]))
    photons = {k: v[order] for k, v in photons.items()}
    category = np.asarray(category)[order]
    row = {int(e): i for i, e in enumerate(event_ids)}
    n_ev = len(event_ids)
    counts = {c: np.zeros((n_ev, n_sipm), dtype=int) for c in CATEGORIES}
    # 1. detection: Bernoulli(PDE(lambda)) for photons inside the integration window
    t = photons["time_ns"]
    in_window = (t >= 0) & (t <= model.integration_window_ns)
    detected = in_window & (rng.random(len(t)) < model.pde_at(photons["wavelength_nm"]))
    ev = np.array([row[int(e)] for e in photons["event_id"][detected]], dtype=int)
    sp = photons["sipm"][detected].astype(int)
    cat = category[detected]
    for c_idx, c_name in enumerate(CATEGORIES[:3]):
        m = cat == c_idx
        np.add.at(counts[c_name], (ev[m], sp[m]), 1)
    primary = counts["direct"] + counts["optical"] + counts["particle"]
    # 2. SiPM-internal: optical crosstalk between microcells, afterpulses inside the window, dark counts
    xt = _borel_extra(primary, model.internal_crosstalk_prob, rng)
    n_ap_candidates = rng.binomial(primary + xt, model.afterpulse_prob)
    # an afterpulse at delay ~ Exp(tau) after a pe near the start of the window counts if it falls inside it
    p_in = 1.0 - np.exp(-model.integration_window_ns / model.afterpulse_tau_ns) if model.afterpulse_tau_ns > 0 else 1.0
    ap = rng.binomial(n_ap_candidates, p_in)
    dark = rng.poisson(model.dark_count_rate_MHz * 1e-3 * model.integration_window_ns, size=primary.shape)
    counts["sipm"] = xt + ap + dark
    pe = primary + counts["sipm"]
    # 3. gain spread: each avalanche has amplitude N(1, gain_spread); the signal is the sum, in pe units
    signal = pe + rng.normal(0.0, model.gain_spread, size=pe.shape) * np.sqrt(pe) if model.gain_spread > 0 else pe.astype(float)
    counts.update({"pe": pe, "xt": xt, "ap": ap, "dark": dark, "signal_pe": signal,
                   "triggered": signal >= model.threshold_pe})
    return counts

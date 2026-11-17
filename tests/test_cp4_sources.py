"""Checkpoint 4: beam, cosmic and Sr-90 sources. Runs use run.optical=false so a few hundred events take seconds."""
import math

import numpy as np
import pytest
import yaml

from bl4s.config import ConfigError, parse_config
from bl4s.plots import load_primaries, load_run, plot_sources
from bl4s.runner import run, write_macro
from bl4s.sources import cos2_mean_cos_theta, read_spectrum, spectrum_mean_MeV
from conftest import ROOT

PLOTS = ROOT / "docs" / "plots"


def _base(events=400):
    d = yaml.safe_load((ROOT / "configs" / "baseline.yaml").read_text())
    d["run"] = {"events": events, "threads": 4, "seed": 777, "optical": False}
    return d


def _run(d, tmp_path, name):
    p = tmp_path / f"{name}.yaml"
    p.write_text(yaml.safe_dump(d))
    return run(p, out_root=tmp_path / "out")


BEAM = {"type": "beam", "particle": "mu-", "momentum_MeV": 1000, "hit": [5.0, -3.0], "direction": [0.2, 0.1, -1.0],
        "start_z": 50.0, "spot_sigma": [2.0, 1.0], "divergence_mrad": 10.0}
COSMIC = {"type": "cosmic", "particle": "mu-", "plane_z": 50.0, "plane_half_size": [40.0, 40.0]}
SR90 = {"type": "sr90", "position": [0.0, 0.0, 20.0], "direction": [0.0, 0.0, -1.0], "collimator_radius": 1.0,
        "collimator_length": 10.0}


@pytest.fixture(scope="module")
def beam(tmp_path_factory):
    d = _base()
    d["source"] = BEAM
    return _run(d, tmp_path_factory.mktemp("beam"), "beam")


@pytest.fixture(scope="module")
def cosmic(tmp_path_factory):
    d = _base()
    d["source"] = COSMIC
    return _run(d, tmp_path_factory.mktemp("cosmic"), "cosmic")


@pytest.fixture(scope="module")
def sr90(tmp_path_factory):
    d = _base()
    d["source"] = SR90
    return _run(d, tmp_path_factory.mktemp("sr90"), "sr90")


def test_beam_matches_inputs(beam):
    p = load_primaries(beam)
    cfg = parse_config({**_base(), "source": BEAM})
    n = len(p["event_id"])
    assert n == 400 and set(np.unique(p["pdg"])) == {13}
    # momentum 1000 MeV/c -> kinetic energy sqrt(p^2 + m^2) - m
    m = 105.6583755
    assert p["energy_MeV"] == pytest.approx(math.sqrt(1000 ** 2 + m * m) - m, rel=1e-6)
    # direction: mean is the configured axis, spread is the divergence (1D sigma per transverse axis)
    d = cfg.source.unit_direction()
    mean_dir = np.array([p["dx"].mean(), p["dy"].mean(), p["dz"].mean()])
    assert np.allclose(mean_dir / np.linalg.norm(mean_dir), d, atol=0.003)
    ang = np.arccos(np.clip(p["dx"] * d[0] + p["dy"] * d[1] + p["dz"] * d[2], -1, 1))
    assert np.sqrt(np.mean(ang ** 2)) == pytest.approx(0.010 * math.sqrt(2), rel=0.15)  # polar rms = sqrt(2) x 1D sigma
    assert p["dx"].std() == pytest.approx(0.010 * abs(d[2]), rel=0.2)
    # position: Gaussian spot in the plane normal to the beam, centred on the start point above the hit
    assert p["z_mm"].mean() == pytest.approx(50.0, abs=0.2)
    start = cfg.source.start_position()
    assert p["x_mm"].mean() == pytest.approx(start[0], abs=0.35) and p["y_mm"].mean() == pytest.approx(start[1], abs=0.2)
    assert p["x_mm"].std() == pytest.approx(2.0, rel=0.15) and p["y_mm"].std() == pytest.approx(1.0, rel=0.15)
    # the beam axis really crosses z = 0 at the hit point
    t = 50.0 / -d[2]
    assert np.array(start[:2]) + np.array(d[:2]) * t == pytest.approx([5.0, -3.0], abs=1e-9)


def test_cosmic_cos2_zenith_and_spectrum(cosmic):
    p = load_primaries(cosmic)
    cz = -p["dz"]
    assert (cz > 0).all()  # all downward
    # <cos theta> for cos^2 per solid angle is 0.75; with 400 events sigma is about 0.01
    assert cz.mean() == pytest.approx(cos2_mean_cos_theta(90.0), abs=0.03)
    assert cz.mean() != pytest.approx(0.5, abs=0.03)  # i.e. not isotropic
    assert p["z_mm"] == pytest.approx(50.0, abs=1e-6)
    assert np.abs(p["x_mm"]).max() <= 40.0 and np.abs(p["y_mm"]).max() <= 40.0
    # energy: compare the median with the input spectrum's (the mean of a power law is tail-dominated)
    T, f = read_spectrum("cosmic_muon_spectrum.csv")
    m = (T >= 100.0) & (T <= 1e5)  # the configured window
    T, f = T[m], f[m]
    cdf = np.concatenate([[0], np.cumsum(0.5 * (f[1:] + f[:-1]) * np.diff(T))])
    median_in = np.interp(0.5 * cdf[-1], cdf, T)
    assert np.median(p["energy_MeV"]) == pytest.approx(median_in, rel=0.2)
    assert p["energy_MeV"].min() >= 100.0 and p["energy_MeV"].max() <= 1e5


def test_sr90_spectrum_and_cone(sr90):
    p = load_primaries(sr90)
    assert set(np.unique(p["pdg"])) == {11}
    assert p["energy_MeV"].mean() == pytest.approx(spectrum_mean_MeV("sr90_y90_beta.csv"), abs=0.06)  # sigma ~ 0.03
    assert p["energy_MeV"].max() < 2.3
    ang = np.degrees(np.arccos(np.clip(-p["dz"], -1, 1)))
    assert ang.max() <= math.degrees(math.atan2(1.0, 10.0)) + 1e-6
    assert ang.mean() > 2.0  # roughly uniform in solid angle within the cone, not all on axis
    assert (p["x_mm"] == 0).all() and p["z_mm"] == pytest.approx(20.0)
    # electrons deposit energy in the tile
    events, _ = load_run(sr90)
    assert events["edep_MeV"].mean() > 0.1


def test_optical_off_macro_and_no_photons(sr90):
    macro = (sr90 / "run.mac").read_text()
    assert (sr90 / "source.json").is_file()
    assert "/process/optical/processActivation Scintillation false" in macro
    assert macro.index("processActivation") < macro.index("/run/initialize")
    events, photons = load_run(sr90)
    assert events["n_scint_photons"].sum() == 0 and len(photons["sipm"]) == 0


@pytest.mark.parametrize("src, needle", [
    ({"type": "beam", "momentum_MeV": 1000, "energy_MeV": 1000}, "exactly one"),
    ({"type": "beam", "momentum_MeV": 1000, "direction": [0, 0, 1]}, "downwards"),
    ({"type": "beam", "particle": "alpha", "momentum_MeV": 1000}, "no mass"),
    ({"type": "laser"}, "type"),
    ({"type": "cosmic", "spectrum_file": "nope.csv"}, "not found"),
    ({"type": "cosmic", "energy_min_MeV": 10, "energy_max_MeV": 5}, "energy_max_MeV"),
    ({"type": "sr90", "collimator_radius": -1}, "collimator_radius"),
])
def test_invalid_sources_are_refused(src, needle):
    with pytest.raises(ConfigError, match=needle):
        parse_config({**_base(), "source": src})


def test_cp4_plot(beam, cosmic, sr90):
    PLOTS.mkdir(parents=True, exist_ok=True)
    plot_sources(beam, cosmic, sr90, PLOTS / "cp4_sources.png")
    assert (PLOTS / "cp4_sources.png").stat().st_size > 10_000


def test_rerun_with_same_seed_is_identical(tmp_path):
    d = _base(events=100)
    d["source"] = COSMIC
    a = load_primaries(_run(d, tmp_path, "a"))
    b = load_primaries(_run(d, tmp_path, "b"))
    for k in a:
        assert np.array_equal(np.sort(a[k]), np.sort(b[k])), k

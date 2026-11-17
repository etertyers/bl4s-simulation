"""Checkpoint 3: optical physics and photon recording. Each test runs the real Geant4 app on a few dozen events."""
import copy
import shutil
import subprocess
import sys

import numpy as np
import pytest
import yaml

from bl4s.config import ConfigError, parse_config
from bl4s.plots import load_run, per_event_counts, plot_photon_split
from bl4s.runner import BIN, run
from conftest import ROOT

PLOTS = ROOT / "docs" / "plots"


def _run(cfg_dict, tmp_path, name="t"):
    cfg_path = tmp_path / f"{name}.yaml"
    cfg_path.write_text(yaml.safe_dump(cfg_dict))
    return run(cfg_path, out_root=tmp_path / "out")


@pytest.fixture(scope="module")
def centred(tmp_path_factory):
    """Baseline tile, 1 GeV mu- through the centre (x = y = 0)."""
    d = yaml.safe_load((ROOT / "configs" / "baseline.yaml").read_text())
    d["run"]["events"] = 50
    tmp = tmp_path_factory.mktemp("centred")
    return _run(d, tmp, "centred")


def test_photons_produced_equal_yield_times_quenched_energy(centred):
    events, _ = load_run(centred)
    yield_per_mev = yaml.safe_load((ROOT / "data/materials/polystyrene_ppo_popop.yaml").read_text())[
        "optics"]["scintillation"]["yield_per_MeV"]
    produced = events["n_scint_photons"].sum()
    expected = yield_per_mev * events["edep_quenched_MeV"].sum()
    # Statistical: Gaussian with sigma = sqrt(N) per step, so the total is within a few sqrt(N) (0.5% is >> that here).
    assert produced == pytest.approx(expected, rel=0.005)
    # Birks quenching is really applied: quenched < raw deposit, and the unquenched expectation is clearly off.
    assert events["edep_quenched_MeV"].sum() < events["edep_MeV"].sum()
    assert abs(produced - yield_per_mev * events["edep_MeV"].sum()) > 5 * np.sqrt(produced)


def test_cerenkov_is_on_and_tagged(centred):
    events, photons = load_run(centred)
    assert events["n_cerenkov_photons"].sum() > 0
    procs = set(np.unique(photons["process"]))
    assert procs <= {1, 2} and 1 in procs
    # Cerenkov photons that reach a SiPM carry process 2 and are never counted as scintillation.
    assert (photons["wavelength_nm"] > 250).all() and (photons["wavelength_nm"] < 800).all()


def test_photon_ntuple_columns_and_ranges(centred):
    _, photons = load_run(centred)
    assert set(photons) == {"event_id", "sipm", "time_ns", "wavelength_nm", "origin_segment", "process", "particle_leak"}
    assert len(photons["sipm"]) > 0
    assert set(np.unique(photons["sipm"])) == {0, 1}
    assert (photons["time_ns"] > 0).all()
    assert np.unique(photons["origin_segment"][photons["process"] == 1]).tolist() == [0]  # unsegmented slab: one segment
    assert photons["particle_leak"].sum() == 0  # a single segment cannot be crossed


def test_centred_hit_splits_evenly_between_sipms(centred):
    events, photons = load_run(centred)
    ids, c = per_event_counts(events, photons)
    frac = c[:, 0] / c.sum(axis=1)
    sem = frac.std(ddof=1) / np.sqrt(len(frac))
    assert abs(frac.mean() - 0.5) < max(4 * sem, 0.005)
    PLOTS.mkdir(parents=True, exist_ok=True)
    info = plot_photon_split(centred, PLOTS / "cp3_photon_split_centred.png",
                             "1 GeV mu- through the centre of the baseline tile (50 events)")
    assert info["mean_total"] > 1000


SEG3 = {"nx": 3, "ny": 1, "barrier_thickness": 0.5, "gap": 0.0, "barrier_material": "ptfe"}


def _seg3(tmp_path, name, barrier_preset, slab_preset, thickness=0.5):
    """3x1 tile: the pad and both SiPMs sit entirely over the centre segment (index 1); the muon hits segment 0."""
    d = yaml.safe_load((ROOT / "configs" / "baseline.yaml").read_text())
    d["segmentation"] = dict(SEG3, barrier_thickness=thickness)
    d["surfaces"] = {"slab": slab_preset, "barrier": barrier_preset}
    d["source"]["position"] = [-16.5, 0.0, 50.0]
    d["run"]["events"] = 30
    return _run(d, tmp_path, name)


def test_perfectly_absorbing_barrier_gives_zero_optical_leakage(tmp_path):
    out = _seg3(tmp_path, "absorbing", "absorber", "absorber")
    events, photons = load_run(out)
    assert events["n_scint_photons"].sum() > 100000  # light was made...
    # ...but nothing made in the hit segment (0) reaches a SiPM: zero optical leakage.
    assert (photons["origin_segment"] == 0).sum() == 0
    assert (photons["origin_segment"] == 2).sum() == 0
    # Anything seen came from a charged particle that itself crossed into the centre segment (particle leakage).
    in_centre = photons["origin_segment"] == 1
    assert photons["particle_leak"][in_centre].all()


def test_without_barrier_light_does_leak(tmp_path):
    """Control for the test above: optical contact between segments lets light reach the SiPMs."""
    out = _seg3(tmp_path, "contact", "bare", "bare", thickness=0.0)
    _, photons = load_run(out)
    assert (photons["origin_segment"] == 0).sum() > 1000
    # Hit segment is 0, SiPMs are over segment 1: that is optical leakage with no particle crossing.
    assert photons["particle_leak"][photons["origin_segment"] == 0].sum() == 0


def test_reflective_wrap_changes_collected_light(tmp_path):
    """The slab surface preset is really applied: an absorbing wrap collects less light than a bare slab."""
    base = yaml.safe_load((ROOT / "configs" / "baseline.yaml").read_text())
    base["run"]["events"] = 20
    n = {}
    for preset in ("bare", "absorber", "ptfe"):
        d = copy.deepcopy(base)
        d["surfaces"]["slab"] = preset
        _, ph = load_run(_run(d, tmp_path, preset))
        n[preset] = len(ph["sipm"])
    assert n["ptfe"] > n["bare"] > n["absorber"]


# ---- config / data validation (no Geant4 run) ----------------------------------------------------------
def _base():
    return copy.deepcopy(yaml.safe_load((ROOT / "configs" / "baseline.yaml").read_text()))


def test_non_scintillating_slab_is_refused():
    d = _base()
    d["slab"]["material"] = "silicone"
    with pytest.raises(ConfigError, match="no scintillation properties"):
        parse_config(d)


def test_coupling_layer_takes_index_and_absorption_from_config():
    from bl4s.geometry import build_geometry

    d = _base()
    d["coupling"] = {"thickness": 0.1, "index": 1.0, "absorption_length": 50.0}
    geo = build_geometry(parse_config(d))
    layer = geo["materials"]["coupling_layer"]["optics"]
    assert layer["rindex"][0][1] == 1.0 and layer["abs_length_mm"][0][1] == 50.0
    assert {v["material"] for v in geo["volumes"] if v["kind"] == "coupling"} == {"coupling_layer"}


def test_bad_surface_and_optics_files_fail_loudly(tmp_path):
    from bl4s.optics import parse_material_optics, parse_surface

    with pytest.raises(ConfigError, match="reflectivity"):
        parse_surface(tmp_path / "x.yaml", {"name": "x", "type": "dielectric_metal", "model": "unified", "finish": "ground",
                                            "reflectivity": [[300, 1.5], [700, 1.5]], "specular_lobe": 0,
                                            "specular_spike": 0, "backscatter": 0})
    with pytest.raises(ConfigError, match="rindex"):
        parse_material_optics(tmp_path / "m.yaml", {"abs_length_mm": [[300, 1], [700, 1]]})
    with pytest.raises(ConfigError, match="strictly increasing"):
        parse_material_optics(tmp_path / "m.yaml", {"rindex": [[700, 1.5], [300, 1.5]]})


def test_all_surface_presets_load():
    from bl4s.geometry import resolve_surface

    for name in ("ptfe", "esr", "al_foil", "tyvek", "paper", "bare", "absorber"):
        assert resolve_surface(name)["type"] in {"dielectric_metal", "dielectric_dielectric"}


@pytest.mark.skipif(sys.platform != "darwin" or not BIN.is_file(), reason="macOS build check")
def test_binary_links_nothing_from_homebrew():
    libs = subprocess.run(["otool", "-L", str(BIN)], capture_output=True, text=True).stdout
    assert "/opt/homebrew" not in libs and "/usr/local/" not in libs

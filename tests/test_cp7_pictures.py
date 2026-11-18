"""Checkpoint 7: trajectory storage and event pictures."""
import shutil
import subprocess
import sys

import numpy as np
import pytest
import yaml

from bl4s.config import ConfigError, parse_config
from bl4s.pictures import load_tracks, render_event
from bl4s.plots import load_run
from bl4s.runner import run
from conftest import ROOT

PLOTS = ROOT / "docs" / "plots"


def _run(d, tmp_path, name):
    p = tmp_path / f"{name}.yaml"
    p.write_text(yaml.safe_dump(d))
    return run(p, out_root=tmp_path / "out")


@pytest.fixture(scope="module")
def pictured(tmp_path_factory):
    """Baseline tile, 6 events, trajectories stored for events 1 and 4 (300 photons each)."""
    d = yaml.safe_load((ROOT / "configs" / "baseline.yaml").read_text())
    d["run"]["events"] = 6
    d["pictures"] = {"events": [1, 4], "photon_sample": 300}
    return _run(d, tmp_path_factory.mktemp("pictures"), "pictured")


def test_tracks_stored_only_for_chosen_events(pictured):
    t = load_tracks(pictured)
    assert set(t["event_id"].tolist()) == {1, 4}
    for e in (1, 4):
        sel = t["event_id"] == e
        photons = sel & (t["pdg"] == -22)
        assert photons.sum() == 300  # exactly the sample
        muons = sel & (t["pdg"] == 13) & (t["parent_id"] == 0)
        assert muons.sum() == 1
        # the muon trajectory starts at the source and crosses the slab
        z = t["z_mm"][np.flatnonzero(muons)[0]]
        assert z[0] == pytest.approx(50.0) and z.min() < -9.9
        # photon fates are tagged and every stored track has at least two points
        fates = set(t["fate"][photons].tolist())
        assert fates <= {0, 1, 2, 3, 4} and len(fates) >= 2
        assert all(len(x) >= 2 for x in t["x_mm"][sel])
    # detected photons carry their SiPM and agree with the photons ntuple for those events
    _, ph = load_run(pictured)
    det = t[("fate")] == 1
    assert set(t["sipm"][det].tolist()) <= {0, 1}
    assert det.sum() <= ((ph["event_id"] == 1) | (ph["event_id"] == 4)).sum()
    # the events ntuple is unaffected by the recording
    ev, _ = load_run(pictured)
    assert len(ev["event_id"]) == 6


def test_no_pictures_means_empty_tracks(tmp_path):
    d = yaml.safe_load((ROOT / "configs" / "baseline.yaml").read_text())
    d["run"]["events"] = 2
    out = _run(d, tmp_path, "plain")
    with pytest.raises(ConfigError, match="no trajectories"):
        load_tracks(out)


def test_invalid_pictures_config():
    d = yaml.safe_load((ROOT / "configs" / "baseline.yaml").read_text())
    d["pictures"] = {"events": [-1]}
    with pytest.raises(ConfigError, match="pictures.events"):
        parse_config(d)
    d["pictures"] = {"events": [0], "photon_sample": -5}
    with pytest.raises(ConfigError, match="photon_sample"):
        parse_config(d)


def test_event_ids_beyond_run_are_refused(tmp_path):
    d = yaml.safe_load((ROOT / "configs" / "baseline.yaml").read_text())
    d["run"]["events"] = 2
    d["pictures"] = {"events": [5]}
    with pytest.raises(ConfigError, match="must be < run.events"):
        _run(d, tmp_path, "beyond")


def test_render_and_cli(pictured):
    c = render_event(pictured, 1, pictured / "ev1.png")
    assert c["charged"] >= 1 and sum(v for k, v in c.items() if k != "charged") == 300
    assert (pictured / "ev1.png").stat().st_size > 20_000
    with pytest.raises(ConfigError, match="no stored trajectories"):
        render_event(pictured, 2, pictured / "ev2.png")
    r = subprocess.run([sys.executable, "-m", "bl4s", "pictures", str(pictured)], capture_output=True, text=True, cwd=ROOT)
    assert r.returncode == 0, r.stderr
    assert (pictured / "plots" / "event_1.png").is_file() and (pictured / "plots" / "event_4.png").is_file()


def test_cp7_plots(tmp_path):
    """Example pictures for the docs: a centred hit and an edge hit on the baseline tile."""
    PLOTS.mkdir(parents=True, exist_ok=True)
    for name, hit in (("centred", [0.0, 0.0]), ("edge", [-22.0, 0.0])):
        d = yaml.safe_load((ROOT / "configs" / "baseline.yaml").read_text())
        d["run"]["events"] = 1
        d["source"]["hit"] = hit
        d["pictures"] = {"events": [0], "photon_sample": 400}
        out = _run(d, tmp_path, name)
        render_event(out, 0, PLOTS / f"cp7_event_{name}.png", max_photons=250,
                     title=f"Baseline tile, 1 GeV/c mu- at x = {hit[0]} mm: muon track and 250 sampled photons by fate")
        assert (PLOTS / f"cp7_event_{name}.png").stat().st_size > 20_000

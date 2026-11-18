"""Checkpoint 5: SiPM response and crosstalk analysis."""
import shutil
import subprocess
import sys

import numpy as np
import pandas as pd
import pytest
import yaml

from bl4s.analysis import analyse, classify, crosstalk_matrix, load_ntuples, sipm_segments
from bl4s.config import ConfigError, parse_config
from bl4s.runner import run
from bl4s.sipm import CATEGORIES, load_model, respond
from conftest import ROOT

PLOTS = ROOT / "docs" / "plots"


def _run(d, tmp_path, name):
    p = tmp_path / f"{name}.yaml"
    p.write_text(yaml.safe_dump(d))
    return run(p, out_root=tmp_path / "out")


@pytest.fixture(scope="module")
def baseline(tmp_path_factory):
    d = yaml.safe_load((ROOT / "configs" / "baseline.yaml").read_text())
    d["run"]["events"] = 60
    return _run(d, tmp_path_factory.mktemp("baseline"), "baseline")


@pytest.fixture(scope="module")
def seg2x1(tmp_path_factory):
    """2x1 tile, SiPM 0 over segment 0 (x < 0) and SiPM 1 over segment 1; the muon hits segment 0 at x = -10."""
    d = yaml.safe_load((ROOT / "configs" / "seg2x1.yaml").read_text())
    d["run"]["events"] = 40
    d["source"]["hit"] = [-10.0, 0.0]
    return _run(d, tmp_path_factory.mktemp("seg2x1"), "seg2x1")


def _photons_and_ids(run_dir):
    events, photons = load_ntuples(run_dir)
    return events, photons, np.sort(events["event_id"])


def test_zero_pde_gives_zero_pe(baseline):
    events, photons, ids = _photons_and_ids(baseline)
    model = load_model("onsemi_6mm", {"pde_scale": 0.0, "dark_count_rate_MHz": 0.0})
    r = respond(photons, ids, classify(photons, [0, 0]), 2, model)
    assert r["pe"].sum() == 0 and r["signal_pe"].sum() == 0 and not r["triggered"].any()
    # and with the real PDE there is plenty of signal
    full = respond(photons, ids, classify(photons, [0, 0]), 2, load_model("onsemi_6mm"))
    assert full["pe"].sum() > 1000 and full["triggered"].all()


def test_internal_crosstalk_off_makes_sipm_component_zero(baseline):
    events, photons, ids = _photons_and_ids(baseline)
    cat = classify(photons, [0, 0])
    quiet = load_model("onsemi_6mm", {"internal_crosstalk_prob": 0.0, "afterpulse_prob": 0.0, "dark_count_rate_MHz": 0.0})
    r = respond(photons, ids, cat, 2, quiet)
    assert r["sipm"].sum() == 0 and r["xt"].sum() == 0 and r["ap"].sum() == 0 and r["dark"].sum() == 0
    m = crosstalk_matrix(r, np.zeros(len(ids), dtype=int), [0, 0])
    assert (m[m.component == "sipm"]["value"] == 0).all()
    # internal crosstalk only: about p / (1 - p) extra pe per primary pe for a Borel branching process
    xt_only = load_model("onsemi_6mm", {"afterpulse_prob": 0.0, "dark_count_rate_MHz": 0.0})
    r2 = respond(photons, ids, cat, 2, xt_only)
    prim = r2["direct"] + r2["optical"] + r2["particle"]
    assert r2["xt"].sum() / prim.sum() == pytest.approx(0.08 / 0.92, rel=0.1)


def test_matrix_diagonal_is_one_and_components_add_up(baseline):
    res = analyse(baseline, make_plots=False)
    m = res["matrix"]
    for i in (0, 1):
        d = m[(m.from_sipm == i) & (m.to_sipm == i)]
        assert d[d.component == "total"]["value"].iloc[0] == pytest.approx(1.0)
        assert d[d.component != "total"]["value"].sum() == pytest.approx(1.0)
        assert (d[d.component != "total"]["value"] > 0).sum() >= 2  # direct light and SiPM noise
    # unsegmented tile: no particle or optical leakage, both SiPMs see about the same light
    assert (m[m.component == "particle"]["value"] == 0).all()
    off = m[(m.from_sipm == 0) & (m.to_sipm == 1) & (m.component == "total")].iloc[0]
    assert off.value == pytest.approx(1.0, abs=0.1) and 0 < off.error < 0.05
    assert res["summary"]["pe_per_MeV"] > 100
    assert set(res["summary"]["sipm_segments"]) == {0}


def test_segmented_tile_crosstalk(seg2x1):
    res = analyse(seg2x1, make_plots=True)
    assert res["summary"]["sipm_segments"] == [0, 1]
    assert (res["hit_segment"] == 0).all()
    m = res["matrix"]
    x01 = {r.component: r.value for r in m[(m.from_sipm == 0) & (m.to_sipm == 1)].itertuples()}
    assert x01["direct"] == 0  # SiPM 1 sits on segment 1, which the muon never enters
    assert 0 < x01["total"] < 1
    assert x01["optical"] > 0  # light crosses through the shared pad
    # rows with no hit in the SiPM's segment carry no statistics
    assert m[(m.from_sipm == 1) & (m.component == "total")]["n_events"].iloc[0] == 0
    assert np.isnan(m[(m.from_sipm == 1) & (m.component == "total")]["value"]).all()
    for f in ("analysis/crosstalk.csv", "analysis/summary.csv", "analysis/per_event.csv", "plots/crosstalk_matrix.png",
              "plots/pulse_height.png"):
        assert (seg2x1 / f).is_file()
    s = pd.read_csv(seg2x1 / "analysis/summary.csv").iloc[0]
    assert s["X_0to0_total"] == pytest.approx(1.0) and s["X_0to1_total"] == pytest.approx(x01["total"])


def test_response_is_reproducible(baseline):
    events, photons, ids = _photons_and_ids(baseline)
    cat = classify(photons, [0, 0])
    a = respond(photons, ids, cat, 2, load_model("onsemi_6mm"), seed=5)
    b = respond(photons, ids, cat, 2, load_model("onsemi_6mm"), seed=5)
    assert np.array_equal(a["signal_pe"], b["signal_pe"])


def test_threshold_and_window_apply(baseline):
    events, photons, ids = _photons_and_ids(baseline)
    cat = classify(photons, [0, 0])
    high = respond(photons, ids, cat, 2, load_model("onsemi_6mm", {"threshold_pe": 1e9}))
    assert not high["triggered"].any()
    short = respond(photons, ids, cat, 2, load_model("onsemi_6mm", {"integration_window_ns": 1.0, "dark_count_rate_MHz": 0}))
    full = respond(photons, ids, cat, 2, load_model("onsemi_6mm", {"dark_count_rate_MHz": 0}))
    assert 0 < short["pe"].sum() < full["pe"].sum()


def test_cli_analyse(baseline):
    r = subprocess.run([sys.executable, "-m", "bl4s", "analyse", str(baseline)], capture_output=True, text=True, cwd=ROOT)
    assert r.returncode == 0, r.stderr
    assert "SiPM 0 -> 1" in r.stdout and "light yield" in r.stdout
    r = subprocess.run([sys.executable, "-m", "bl4s", "analyse", str(baseline / "nope")], capture_output=True, text=True, cwd=ROOT)
    assert r.returncode == 1 and "not found" in r.stderr


def test_bad_sipm_config_is_refused():
    d = yaml.safe_load((ROOT / "configs" / "baseline.yaml").read_text())
    d["sipm"]["model"] = "nope"
    with pytest.raises(ConfigError, match="no response file"):
        parse_config(d)
    d["sipm"]["model"] = "onsemi_6mm"
    d["sipm"]["overrides"] = {"pde": 1}
    with pytest.raises(ConfigError, match="unknown keys"):
        parse_config(d)
    d["sipm"]["overrides"] = {"pde_scale": -1}
    with pytest.raises(ConfigError, match="pde_scale"):
        parse_config(d)
    with pytest.raises(ConfigError, match="not found"):
        load_model("missing_model")


def test_cp5_plots(baseline, seg2x1):
    PLOTS.mkdir(parents=True, exist_ok=True)
    analyse(baseline, make_plots=True)
    shutil.copy(baseline / "plots" / "crosstalk_matrix.png", PLOTS / "cp5_crosstalk_baseline.png")
    shutil.copy(baseline / "plots" / "pulse_height.png", PLOTS / "cp5_pulse_height_baseline.png")
    shutil.copy(seg2x1 / "plots" / "crosstalk_matrix.png", PLOTS / "cp5_crosstalk_seg2x1.png")
    for f in ("cp5_crosstalk_baseline.png", "cp5_pulse_height_baseline.png", "cp5_crosstalk_seg2x1.png"):
        assert (PLOTS / f).stat().st_size > 10_000

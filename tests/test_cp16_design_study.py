"""Checkpoint 16: design study metrics, ranking and the Designs tab."""
import numpy as np
import pandas as pd
import pytest
import yaml

from bl4s import design_study as D
from bl4s.config import parse_config
from bl4s.gui import designs as DS
from conftest import ROOT


def _row(design, source, x, side, xt, err=0.01, y_side=300.0, y_all=600.0, opt=None):
    return {"design": design, "source": source, "x": x, "y": 0.0 if source == "beam" else None, "side": side, "n_events": 100,
            "X_optical": opt if opt is not None else xt, "X_optical_err": err, "X_particle": 0.0, "X_particle_err": 0.0,
            "X_sipm": 0.0, "X_sipm_err": 0.0, "X_total": xt, "X_total_err": err,
            "pe_per_MeV_side": y_side, "pe_per_MeV_side_err": 1.0, "pe_per_MeV": y_all, "pe_per_MeV_err": 2.0}


def test_summarise_ranks_by_total_crosstalk_and_propagates_errors():
    rows = []
    for x, yside in [(-12.0, 300.0), (12.0, 150.0)]:  # uniformity = min/mean of the hit side's pe per MeV
        rows.append(_row("A", "beam", x, 0, 0.8, 0.02, yside))
        rows.append(_row("B", "beam", x, 0, 0.1, 0.03, 200.0, 400.0))
    rows += [_row("A", "cosmic", None, s, 0.9) for s in (0, 1)] + [_row("B", "cosmic", None, s, 0.2) for s in (0, 1)]
    t = D.summarise(pd.DataFrame(rows))
    assert list(t.design) == ["B", "A"] and list(t["rank"]) == [1, 2]
    b, a = t.iloc[0], t.iloc[1]
    assert b.X_total == pytest.approx(0.1) and b.X_total_err == pytest.approx(np.hypot(0.03, 0.03) / 2)
    assert a.uniformity == pytest.approx(150 / 225) and b.uniformity == pytest.approx(1.0)
    assert a.cosmic_X_total == pytest.approx(0.9) and b.pe_per_MeV == pytest.approx(400.0)
    assert (t.set_index("design").loc["A", "rank_uniformity"], t.set_index("design").loc["B", "rank_yield"]) == (2, 2)


def test_entry_point_into_the_slab():
    prim = {k: np.array(v, float) for k, v in dict(
        x_mm=[5, 0, 100, 40], y_mm=[0, 0, 0, 0], z_mm=[50, 50, 50, -5], dx=[0, 1, 0, -1], dy=[0, 0, 0, 0], dz=[-1, -1, -1, 0.0]).items()}
    x, y = D._entry_x_y(prim, (25, 25), -10)
    assert x[0] == pytest.approx(5)          # straight down
    assert np.isnan(x[1])                    # 45 degrees from x = 0 reaches z = 0 only at x = 50: misses
    assert np.isnan(x[2])                    # misses the tile
    assert x[3] == pytest.approx(25)         # shallow muon enters through the +x side face


def test_design_study_numbers_on_real_runs(tmp_path):
    """A shared slab leaks most of the light to the other SiPM; the segmented design D leaks (almost) none."""
    from bl4s.runner import run

    res = {}
    for letter in ("A", "D"):
        d = yaml.safe_load(D.design_files()[letter].read_text())
        d["source"]["hit"] = [-12, 0]
        d["run"]["events"] = 40
        p = tmp_path / f"{letter}.yaml"
        p.write_text(yaml.safe_dump(d))
        rows = D.run_metrics(run(p, out_root=tmp_path / "out"))
        assert [r["side"] for r in rows] == [0]  # a hit at x = -12 belongs to SiPM 0
        res[letter] = rows[0]
    assert res["A"]["X_optical"] > 0.4 and res["A"]["X_particle"] == 0.0
    assert res["D"]["X_total"] < 0.02 and res["D"]["X_total"] < res["A"]["X_total"] / 20
    assert res["A"]["pe_per_MeV"] > res["D"]["pe_per_MeV"] > 0


def test_every_design_is_a_valid_two_sipm_config():
    files = D.design_files()
    assert sorted(files) == list("ABCDEF")
    for p in files.values():
        assert len(parse_config(yaml.safe_load(p.read_text())).sipm.positions) == 2


def test_designs_tab_loader_and_table(tmp_path):
    assert DS.load_study(tmp_path) is None
    runs = pd.DataFrame([_row("A", "beam", -12.0, 0, 0.8), _row("A", "beam", 12.0, 1, 0.8), _row("A", "cosmic", None, 0, 0.9)])
    rk = D.save_ranking(runs, tmp_path)
    runs.to_csv(tmp_path / "runs.csv", index=False)
    D.make_plots(runs, rk, tmp_path)
    ranking, r2, images = DS.load_study(tmp_path)
    assert len(images) == 4 and all(p.is_file() for p, _ in images)
    tab = DS.display_table(ranking, {"A": "A: shared pad"})
    assert tab.loc[0, "Design"] == "A: shared pad" and tab.loc[0, "Total"] == f"0.800 ± {np.hypot(0.01, 0.01) / 2:.3f}"


def test_gui_has_designs_tab():
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_file(str(ROOT / "bl4s/gui/app.py"), default_timeout=60).run()
    assert not at.exception
    assert "Designs" in [t.label for t in at.tabs]


def test_saved_study_results_are_consistent():
    """The committed study (docs/plots/designs/): all designs, both sources, segmented designs far below shared slabs."""
    loaded = DS.load_study()
    if loaded is None:
        pytest.skip("design study not run")
    ranking, runs, images = loaded
    assert sorted(ranking.design) == list("ABCDEF") and len(images) == 4
    assert set(runs.source) == {"beam", "cosmic"}
    x = ranking.set_index("design").X_total
    assert max(x["D"], x["E"]) < 0.05 and min(x["A"], x["B"], x["C"]) > 0.5
    assert max(x["F"], x["D"], x["E"]) < 0.05
    assert set(ranking.design[:3]) == {"D", "E", "F"}

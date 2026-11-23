import math
import time
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import yaml
from streamlit.testing.v1 import AppTest

from bl4s.analysis import analyse
from bl4s.config import ConfigError, load_config, parse_config
from bl4s.gui import results as R
from bl4s.gui.runmanager import RunQueue, SweepManager
from bl4s.runner import run
from bl4s.sweep import load_sweep, point_config, points

REPO = Path(__file__).resolve().parents[1]
APP = REPO / "bl4s" / "gui" / "app.py"


def _seg_cfg(**over):
    d = yaml.safe_load((REPO / "configs/seg2x1.yaml").read_text())
    d["run"]["events"] = 60
    d["source"]["hit"] = [-10, 0]
    for k, v in over.items():
        d.setdefault(k.split(".")[0], {})
        d[k.split(".")[0]][k.split(".")[1]] = v
    return d


@pytest.fixture(scope="module")
def runs(tmp_path_factory):
    out = tmp_path_factory.mktemp("res")
    res = []
    for name, barrier in (("a", "ptfe"), ("b", "absorber")):
        d = _seg_cfg()
        d["surfaces"]["barrier"] = barrier
        p = out / f"{name}.yaml"
        p.write_text(yaml.safe_dump(d))
        res.append(run(p, out_root=out / "out"))
    return out / "out", res


def test_results_match_cli_analysis(runs):
    _, (ra, _) = runs
    res = R.load_results(ra)
    cli = analyse(ra, seed=1, make_plots=False)
    pd.testing.assert_frame_equal(res["matrix"], cli["matrix"])
    csv = pd.read_csv(ra / "analysis" / "crosstalk.csv")
    t = csv[(csv.from_sipm == 0) & (csv.to_sipm == 1) & (csv.component == "total")].iloc[0]
    row = R.matrix_table(res["matrix"]).query("`from` == 'SiPM 1' and to == 'SiPM 2'").iloc[0]
    assert row["total"] == f"{t.value:.4f} ± {t.error:.4f}"
    assert R.summary_numbers(res)["pe_per_MeV"] == pytest.approx(cli["summary"]["pe_per_MeV"])


def test_figures_build(runs):
    _, (ra, _) = runs
    res = R.load_results(ra)
    assert len(R.matrix_figure(res["matrix"]).data) == 1
    assert len(R.breakdown_figure(res["matrix"]).data) == 4
    assert len(R.pulse_height_figure(res).data) == 2


def test_list_runs_and_missing(runs, tmp_path):
    out, (ra, rb) = runs
    assert {p.name for p in R.list_runs(out)} == {ra.name, rb.name}
    assert R.list_runs(tmp_path / "none") == []
    with pytest.raises(ConfigError, match="no sim.root"):
        R.load_results(tmp_path)


def test_compare_values_and_errors():
    def m(v, e):
        return pd.DataFrame([{"from_sipm": 0, "to_sipm": 1, "component": "total", "value": v, "error": e, "n_events": 10}])
    c = R.compare_matrices(m(0.10, 0.03), m(0.30, 0.04))
    r = c.iloc[0]
    assert r["diff"] == pytest.approx(-0.20) and r["diff_error"] == pytest.approx(0.05) and r["sigma"] == pytest.approx(-4.0)
    ly = R.compare_light_yield({"pe_per_MeV": 900.0, "pe_per_MeV_error": 3.0}, {"pe_per_MeV": 800.0, "pe_per_MeV_error": 4.0})
    assert ly["diff"] == 100.0 and ly["diff_error"] == pytest.approx(5.0)
    with pytest.raises(ConfigError):
        R.compare_matrices(m(0.1, 0.1), m(0.1, 0.1).assign(from_sipm=5))


def test_compare_real_runs(runs):
    """The comparison output is internally correct for two real analyses (physics is not tested here)."""
    _, (ra, rb) = runs
    a, b = R.load_results(ra), R.load_results(rb)
    cmp = R.compare_matrices(a["matrix"], b["matrix"])
    assert len(cmp) == len(a["matrix"])
    cols = ["value_a", "error_a", "value_b", "error_b", "diff", "diff_error"]
    # X(i->j) is undefined (NaN) only when no event hit the segment of SiPM i (the beam hits one segment here)
    n_ev = a["matrix"][["from_sipm", "to_sipm", "component", "n_events"]]
    n_events = cmp.merge(n_ev, on=["from_sipm", "to_sipm", "component"], how="left")["n_events"].to_numpy()
    defined = n_events > 0
    assert defined.any() and np.isfinite(cmp.loc[defined, cols].to_numpy()).all()
    assert np.isnan(cmp.loc[~defined, "value_a"]).all()
    d = cmp[defined]
    np.testing.assert_allclose(d["diff"], d["value_a"] - d["value_b"], rtol=1e-12, atol=1e-15)
    np.testing.assert_allclose(d["diff_error"], np.hypot(d["error_a"], d["error_b"]), rtol=1e-12, atol=1e-15)
    assert set(cmp.component) == {"direct", "optical", "particle", "sipm", "total"}
    fig = R.compare_figure(cmp, "A", "B")
    assert [t.name for t in fig.data] == ["A", "B"] and fig.layout.yaxis.title.text == "X total"
    ly = R.compare_light_yield(a["summary"], b["summary"])
    assert ly["diff"] == pytest.approx(ly["a"] - ly["b"]) and ly["diff_error"] > 0


def test_parse_values():
    assert R.parse_values("1.0, 1.2, ptfe, [1, 2]") == [1.0, 1.2, "ptfe", [1, 2]]
    with pytest.raises(ValueError):
        R.parse_values(" , ")


def test_gui_sweep_spec_equals_cli_spec(tmp_path):
    cfg = parse_config(_seg_cfg())
    spec_path, n = R.write_sweep_files(cfg, "coupling.index", [1.0, 1.2, 1.46], 50, root=tmp_path)
    spec = load_sweep(spec_path)
    # the hand-written CLI sweep with the same content loads to the same model
    d = R.sweep_spec_dict(spec.name, spec.base, "coupling.index", [1.0, 1.2, 1.46], 50)
    hand = tmp_path / "hand.yaml"
    hand.write_text(yaml.safe_dump(d))
    assert load_sweep(hand) == spec and n == 3
    cfgs = [point_config(spec, p) for p in points(spec)]
    assert [c["coupling"]["index"] for c in cfgs] == [1.0, 1.2, 1.46] and all(c["run"]["events"] == 50 for c in cfgs)


def test_sweep_refuses_bad_path_and_value(tmp_path):
    cfg = parse_config(_seg_cfg())
    with pytest.raises(ConfigError, match="not in the base config"):
        R.write_sweep_files(cfg, "nonsense.key", [1], 50, root=tmp_path)
    with pytest.raises(ConfigError):
        R.write_sweep_files(cfg, "coupling.index", [0.5], 50, root=tmp_path)  # index < 1


def test_sweep_runs_and_plots(tmp_path):
    cfg = parse_config(_seg_cfg())
    spec_path, n = R.write_sweep_files(cfg, "surfaces.barrier", ["ptfe", "absorber"], 30, root=tmp_path)
    sm = SweepManager()
    sm.start(spec_path, n)
    seen = []
    t0 = time.time()
    while sm.status().state == "running" and time.time() - t0 < 180:
        seen.append(sm.status().done)
        time.sleep(0.5)
    st = sm.status()
    assert st.state == "done", st.message
    df = pd.read_csv(st.run_dir / "sweep.csv")
    assert len(df) == 2 and seen == sorted(seen)
    fig = R.sweep_figure(df)
    assert len(fig.data) == 5 and list(fig.data[0].x) == ["ptfe", "absorber"]


def test_sweep_cancel(tmp_path):
    cfg = parse_config(_seg_cfg())
    spec_path, n = R.write_sweep_files(cfg, "coupling.index", [1.0, 1.2], 100000, root=tmp_path)
    sm = SweepManager()
    sm.start(spec_path, n)
    time.sleep(3)
    sm.cancel()
    assert sm.status().state == "cancelled"


def test_queue_runs_a_then_b(tmp_path):
    q = RunQueue()
    a, b = parse_config(_seg_cfg()), parse_config(_seg_cfg(**{"coupling.thickness": 0.1}))
    for c in (a, b):
        c.run.events = 20
    q.submit([("A", a), ("B", b)], out_root=tmp_path)
    t0 = time.time()
    while q.busy and time.time() - t0 < 180:
        q.tick()
        time.sleep(0.3)
    q.tick()
    assert [n for n, _ in q.finished] == ["A", "B"] and not q.error
    assert all((p / "sim.root").is_file() for _, p in q.finished)


def test_queue_reports_failure(tmp_path, monkeypatch):
    import bl4s.runner as RR

    monkeypatch.setattr(RR, "BIN", tmp_path / "missing")
    q = RunQueue()
    q.submit([("A", parse_config(_seg_cfg()))], out_root=tmp_path)
    assert q.error and "build first" in q.error and not q.busy


def test_app_tabs_load():
    at = AppTest.from_file(str(APP), default_timeout=120).run()
    assert not at.exception and not at.error
    assert [t.label for t in at.tabs][:5] == ["Geometry", "Events", "Results", "Compare A/B", "Sweep"]

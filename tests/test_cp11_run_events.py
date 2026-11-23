import time
from pathlib import Path

import pytest
import yaml
from streamlit.testing.v1 import AppTest

from bl4s.config import ConfigError, load_config, parse_config
from bl4s.gui import settings as S
from bl4s.gui.events3d import PHOTON_GROUPS, event_figure, event_paths, stored_events
from bl4s.gui.runmanager import RunManager, check_ready

REPO = Path(__file__).resolve().parents[1]
APP = REPO / "bl4s" / "gui" / "app.py"


def _cfg(events, pics=(), sample=200):
    d = yaml.safe_load((REPO / "configs/baseline.yaml").read_text())
    d["run"]["events"] = events
    d["pictures"] = {"events": list(pics), "photon_sample": sample}
    return parse_config(d)


def _wait(m, limit=120):
    t0 = time.time()
    while m.status().state == "running" and time.time() - t0 < limit:
        time.sleep(0.3)
    return m.status()


@pytest.fixture(scope="module")
def finished(tmp_path_factory):
    out = tmp_path_factory.mktemp("guirun")
    m = RunManager()
    seen = []
    m.start(_cfg(100, pics=[0, 1]), name="t", out_root=out)
    t0 = time.time()
    while m.status().state == "running" and time.time() - t0 < 120:
        seen.append(m.status().done)
        time.sleep(0.2)
    return m, m.status(), seen


def test_run_finishes_with_progress(finished):
    m, st, seen = finished
    assert st.state == "done" and st.done == st.total == 100
    assert (st.run_dir / "sim.root").is_file() and (st.run_dir / "config.yaml").is_file()
    assert seen == sorted(seen) and all(0 <= s <= 100 for s in seen)


def test_cancel_stops_run(tmp_path):
    m = RunManager()
    m.start(_cfg(200000), name="c", out_root=tmp_path)
    time.sleep(3)
    assert m.status().state == "running"
    m.cancel()
    st = m.status()
    assert st.state == "cancelled" and m.proc.poll() is not None


def test_second_start_refused_while_running(tmp_path):
    m = RunManager()
    m.start(_cfg(200000), name="c", out_root=tmp_path)
    try:
        with pytest.raises(RuntimeError, match="already"):
            m.start(_cfg(100), name="d", out_root=tmp_path)
    finally:
        m.cancel()


def test_failed_run_reports_log(tmp_path, monkeypatch):
    import bl4s.runner as R

    monkeypatch.setattr(R, "BIN", tmp_path / "missing")
    with pytest.raises(RuntimeError, match="build first"):
        RunManager().start(_cfg(10), out_root=tmp_path)


def test_stored_events_and_photon_cap(finished):
    _, st, _ = finished
    assert stored_events(st.run_dir) == [0, 1]
    for cap in (0, 50, 200):
        p = event_paths(st.run_dir, 0, max_photons=cap)
        assert sum(len(v) for v in p["photons"].values()) == min(cap, 200)
    assert any(abs(pdg) == 13 for pdg, *_ in event_paths(st.run_dir, 0)["charged"])
    with pytest.raises(ConfigError, match="no stored"):
        event_paths(st.run_dir, 5)


def test_fates_and_sipm_labels(finished):
    _, st, _ = finished
    p = event_paths(st.run_dir, 0, 200)
    assert set(p["photons"]) == set(PHOTON_GROUPS)
    det = len(p["photons"]["sipm0"]) + len(p["photons"]["sipm1"])
    assert sum(len(v) for v in p["photons"].values()) == 200 and len(p["photons"]["absorbed"]) > 0
    assert det >= 0
    # every photon path labelled detected at SiPM k ends inside SiPM k's x range (SiPMs at x=-4 and +4)
    for x, y, z in p["photons"]["sipm0"]:
        assert x[-1] < 0
    for x, y, z in p["photons"]["sipm1"]:
        assert x[-1] > 0


def test_event_figure_layers(finished):
    _, st, _ = finished
    full = event_figure(st.run_dir, 0, max_photons=100)
    names = [t.name for t in full.data if t.name]
    assert any(n.startswith("Charged tracks") for n in names)
    only_ch = event_figure(st.run_dir, 0, layers={"Charged tracks"})
    assert not any(t.meta and t.meta.get("layer") in PHOTON_GROUPS for t in only_ch.data)
    assert not any(t.type == "mesh3d" for t in only_ch.data)
    no_ph = event_figure(st.run_dir, 0, max_photons=0)
    assert not any(t.meta and "count" in (t.meta or {}) for t in no_ph.data)


def test_no_trajectories_message(tmp_path):
    m = RunManager()
    m.start(_cfg(20), name="n", out_root=tmp_path)
    st = _wait(m)
    assert st.state == "done"
    with pytest.raises(ConfigError, match="no trajectories|no 'tracks'"):
        stored_events(st.run_dir)


def test_settings_roundtrip_includes_pictures():
    cfg = _cfg(100, pics=[2, 5], sample=123)
    st = S.state_from_config(cfg)
    assert (st["pic_events"], st["photon_sample"]) == (2, 123)
    assert S.build_config_dict(st, cfg.model_dump(mode="json"))["pictures"]["events"] == [2, 5]
    st["pic_events"] = 3
    assert S.build_config_dict(st, cfg.model_dump(mode="json"))["pictures"]["events"] == [0, 1, 2]


def test_check_ready_and_app_run_button():
    assert check_ready() is None
    at = AppTest.from_file(str(APP), default_timeout=90).run()
    assert not at.exception and not at.error
    run_btn = [b for b in at.button if b.label == "Run simulation"][0]
    assert not run_btn.disabled
    at.number_input(key="s_slab_x").set_value(-1.0).run()
    assert [b for b in at.button if b.label == "Run simulation"][0].disabled

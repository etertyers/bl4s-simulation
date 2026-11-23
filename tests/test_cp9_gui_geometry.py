from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from bl4s.config import load_config
from bl4s.geometry import build_geometry
from bl4s.gui.app import list_configs, load_config_file
from bl4s.gui.geometry_view import geometry_figure
from bl4s.gui.launch import streamlit_command

REPO = Path(__file__).resolve().parents[1]
APP = REPO / "bl4s" / "gui" / "app.py"


def _volume_traces(fig):
    return [t for t in fig.data if t.type == "mesh3d"]


def _bounds(fig):
    xs = [v for t in _volume_traces(fig) for v in t.x]
    ys = [v for t in _volume_traces(fig) for v in t.y]
    zs = [v for t in _volume_traces(fig) for v in t.z]
    return (min(xs), max(xs)), (min(ys), max(ys)), (min(zs), max(zs))


def test_baseline_figure_matches_config():
    cfg = load_config(REPO / "configs/baseline.yaml")
    fig = geometry_figure(cfg)
    names = [t.name for t in _volume_traces(fig)]
    assert names == [v["name"] for v in build_geometry(cfg)["volumes"]]
    assert len(names) == 4  # slab, pad, 2 SiPMs
    (x0, x1), (y0, y1), (z0, z1) = _bounds(fig)
    assert (x0, x1) == pytest.approx((-25, 25)) and (y0, y1) == pytest.approx((-25, 25))
    assert z0 == pytest.approx(-10) and z1 == pytest.approx(1.7)  # SiPM top: pad 1 + 0.7


def test_seg2x1_has_segments_and_barrier():
    fig = geometry_figure(load_config(REPO / "configs/seg2x1.yaml"))
    metas = [t.meta["kind"] for t in _volume_traces(fig)]
    assert metas.count("segment") == 2 and metas.count("barrier") == 1


def test_toggles():
    cfg = load_config(REPO / "configs/seg2x1.yaml")
    assert all(t.opacity == 1.0 for t in _volume_traces(geometry_figure(cfg, opacity=1.0)))
    assert not any(t.type == "scatter3d" and t.mode == "text" for t in geometry_figure(cfg, labels=False).data)
    only = geometry_figure(cfg, show={"sipm"})
    assert {t.meta["kind"] for t in _volume_traces(only)} == {"sipm"}
    by_kind = geometry_figure(cfg, colour_by="kind")
    assert {t.color for t in _volume_traces(by_kind)} >= {"#4c9be8", "#d1495b"}


def test_all_example_configs_render():
    for p in list_configs():
        cfg, err = load_config_file(p)
        assert err is None, f"{p.name}: {err}"
        assert _volume_traces(geometry_figure(cfg))


def test_invalid_config_gives_message(tmp_path):
    bad = tmp_path / "bad.yaml"
    bad.write_text((REPO / "configs/baseline.yaml").read_text().replace("[16, 8, 1]", "[-1, 8, 1]"))
    cfg, err = load_config_file(bad)
    assert cfg is None and err


def test_launch_command():
    cmd = streamlit_command(8600, headless=True)
    assert cmd[1:4] == ["-m", "streamlit", "run"] and "8600" in cmd and cmd[-2:] == ["--browser.gatherUsageStats", "false"]


def test_app_loads_without_exception():
    at = AppTest.from_file(str(APP), default_timeout=60).run()
    assert not at.exception
    assert not at.error

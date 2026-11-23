from pathlib import Path

import pytest
import yaml
from streamlit.testing.v1 import AppTest

from bl4s.config import ConfigError, load_config
from bl4s.gui import results as R
from bl4s.gui import settings as S
from bl4s.gui.export import figure_png, png_size
from bl4s.gui.geometry_view import geometry_figure
from bl4s.gui.runmanager import RunManager, check_ready

REPO = Path(__file__).resolve().parents[1]
APP = REPO / "bl4s" / "gui" / "app.py"


def test_png_export_is_high_resolution():
    fig = geometry_figure(load_config(REPO / "configs/baseline.yaml"), colour_by="kind")
    data = figure_png(fig, width=800, height=500, scale=2)
    assert png_size(data) == (1600, 1000)
    with pytest.raises(ValueError):
        png_size(b"not a png at all, really not.....")


def test_png_export_failure_is_a_clear_message(monkeypatch):
    import plotly.graph_objects as go

    def boom(self, *a, **k):
        raise OSError("no chrome")

    monkeypatch.setattr(go.Figure, "to_image", boom)
    with pytest.raises(RuntimeError, match="PNG export failed.*kaleido"):
        figure_png(go.Figure())


def test_unexpected_error_becomes_a_message_not_a_traceback():
    script = (
        "import bl4s.gui.app as app\n"
        "def boom():\n    raise KeyError('x')\n"
        "app.main = boom\n"
        "app.safe_main()\n"
    )
    import bl4s.gui.app as app_module

    original = app_module.main
    try:
        at = AppTest.from_string(script, default_timeout=60).run()
    finally:
        app_module.main = original  # the script replaced it in this process
    assert not at.exception
    assert any("Unexpected error: KeyError" in e.value for e in at.error)


def test_missing_data_file_is_reported_not_raised(tmp_path):
    d = yaml.safe_load((REPO / "configs/baseline.yaml").read_text())
    d["sipm"]["model"] = "does_not_exist"
    p = tmp_path / "bad.yaml"
    p.write_text(yaml.safe_dump(d))
    cfg, err = S.load_preset(p)
    assert cfg is None and "does_not_exist" in err
    d = yaml.safe_load((REPO / "configs/baseline.yaml").read_text())
    d["slab"]["material"] = "no_such_material"
    p.write_text(yaml.safe_dump(d))
    cfg, err = S.load_preset(p)
    assert cfg is None and "no_such_material" in err


def test_missing_binary_message_says_how_to_build(monkeypatch, tmp_path):
    import bl4s.runner as RR

    monkeypatch.setattr(RR, "BIN", tmp_path / "bl4s_sim")
    msg = check_ready()
    assert msg and "cmake --build build" in msg
    with pytest.raises(RuntimeError, match="build first"):
        RunManager().start(load_config(REPO / "configs/baseline.yaml"), out_root=tmp_path)


def test_app_disables_run_without_build(monkeypatch, tmp_path):
    import bl4s.runner as RR

    monkeypatch.setattr(RR, "BIN", tmp_path / "bl4s_sim")
    script = "import bl4s.gui.app as app\napp.safe_main()\n"
    at = AppTest.from_string(script, default_timeout=90).run()
    assert not at.exception
    assert any("cmake --build build" in w.value for w in at.warning)
    assert [b for b in at.button if b.label == "Run simulation"][0].disabled


def test_results_of_unfinished_or_corrupt_run(tmp_path):
    with pytest.raises(ConfigError, match="no sim.root"):
        R.load_results(tmp_path)
    (tmp_path / "sim.root").write_bytes(b"garbage")
    with pytest.raises(ConfigError, match="cannot analyse|not found|config"):
        R.load_results(tmp_path)


def test_failed_run_message_has_log_tail(tmp_path):
    """A bl4s_sim that exits non-zero is reported as 'failed' with the end of its log."""
    import subprocess
    import sys

    m = RunManager()
    m.run_dir = tmp_path
    (tmp_path / "sim.log").write_text("line1\nFatal exception: boom\n")
    m.total = 10
    m.proc = subprocess.Popen([sys.executable, "-c", "import sys; sys.exit(3)"])
    m.proc.wait()
    st = m.status()
    assert st.state == "failed" and "code 3" in st.message and "boom" in st.message


def test_sweep_tab_warns_when_coupling_index_has_no_effect():
    at = AppTest.from_file(str(APP), default_timeout=90).run()  # baseline: coupling thickness 0
    at.selectbox(key="sw_param").select("Coupling index").run()
    assert any("no effect" in w.value for w in at.warning)
    at.selectbox(key="sw_param").select("Hit x (mm)").run()
    assert not any("no effect" in w.value for w in at.warning)

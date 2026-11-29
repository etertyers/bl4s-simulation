from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from bl4s.config import load_config, parse_config
from bl4s.gui import settings as S

REPO = Path(__file__).resolve().parents[1]
APP = REPO / "bl4s" / "gui" / "app.py"
CONFIGS = [p for p in sorted((REPO / "configs").glob("*.yaml")) if p.name != "site.yaml"] +sorted((REPO / "configs" / "designs").glob("*.yaml"))


@pytest.mark.parametrize("path", CONFIGS, ids=lambda p: p.name)
def test_roundtrip_all_example_configs(path):
    cfg = load_config(path)
    base = cfg.model_dump(mode="json")
    out = S.build_config_dict(S.state_from_config(cfg), base)
    assert parse_config(out) == cfg


def test_controls_change_config():
    cfg = load_config(REPO / "configs/seg2x1.yaml")
    st = S.state_from_config(cfg)
    st.update(nx=3, barrier_preset="esr", coupling_medium="air", events=50, seed=7, slab_material="pvt")
    new, err = S.validate(S.build_config_dict(st, cfg.model_dump(mode="json")))
    assert err is None
    assert new.segmentation.nx == 3 and new.surfaces.barrier == "esr" and new.segmentation.barrier_material == "esr"
    assert (new.coupling.index, new.coupling.thickness) == (1.0, 0.1)
    assert new.run.events == 50 and new.run.seed == 7 and new.slab.material == "pvt"


def test_coupling_custom_and_media_detection():
    cfg = load_config(REPO / "configs/baseline.yaml")
    st = S.state_from_config(cfg)
    assert st["coupling_medium"] == "none"
    st.update(coupling_medium="custom", coupling_index=1.33, coupling_thickness=0.2)
    new, _ = S.validate(S.build_config_dict(st, cfg.model_dump(mode="json")))
    assert (new.coupling.index, new.coupling.thickness) == (1.33, 0.2)
    assert S.state_from_config(new)["coupling_medium"] == "custom"


@pytest.mark.parametrize("stype", ["cosmic", "sr90", "beam"])
def test_source_switch(stype):
    cfg = load_config(REPO / "configs/baseline.yaml")
    st = S.state_from_config(cfg)
    st.update(source_type=stype, energy_kind="momentum", energy_MeV=500.0, energy_min_MeV=200.0, energy_max_MeV=5000.0,
              sr90_x=0.0, sr90_y=0.0, sr90_z=20.0, collimator_radius=1.0, hit_x=3.0, hit_y=-2.0)
    new, err = S.validate(S.build_config_dict(st, cfg.model_dump(mode="json")))
    assert err is None and new.source.type == stype
    if stype == "beam":
        assert new.source.momentum_MeV == 500.0 and new.source.hit == [3.0, -2.0]


def test_invalid_input_gives_error():
    cfg = load_config(REPO / "configs/baseline.yaml")
    st = S.state_from_config(cfg)
    st["slab_x"] = -5.0
    c, err = S.validate(S.build_config_dict(st, cfg.model_dump(mode="json")))
    assert c is None and "slab" in err
    st = S.state_from_config(cfg)
    st.update(nx=40, barrier_thickness=2.0)  # barriers eat the whole slab
    assert S.validate(S.build_config_dict(st, cfg.model_dump(mode="json")))[0] is None


def test_options_come_from_library():
    o = S.options()
    assert "polystyrene_ppo_popop" in o["slab_material"] and "pvt" in o["slab_material"]
    assert {"ptfe", "esr", "absorber"} <= set(o["barrier_preset"]) and "onsemi_6mm" in o["sipm_model"]
    assert {"air", "grease", "silicone_pad", "mineral_oil", "tape", "custom"} <= set(o["coupling_medium"])


def test_pick_grid_and_selection():
    xs, ys = S.pick_grid((50, 50), 1.0)
    assert len(xs) == len(ys) == 2500 and max(xs) <= 25 and min(xs) >= -25
    assert S.point_from_selection({"selection": {"points": [{"x": 3.5, "y": -2.5}]}}) == (3.5, -2.5)
    assert S.point_from_selection({"selection": {"points": []}}) is None and S.point_from_selection(None) is None


def test_preset_save_load_lossless(tmp_path):
    cfg = load_config(REPO / "configs/seg2x1.yaml")
    p = S.save_preset("my_test-1", cfg, tmp_path)
    loaded, err = S.load_preset(p)
    assert err is None and loaded == cfg
    with pytest.raises(FileExistsError):
        S.save_preset("my_test-1", cfg, tmp_path)
    S.save_preset("my_test-1", cfg, tmp_path, overwrite=True)
    assert [x.name for x in S.list_presets(tmp_path)] == ["my_test-1.yaml"]


@pytest.mark.parametrize("bad", ["../evil", "a/b", "", ".hidden", "x" * 80, "a b", "a.yaml"])
def test_preset_refuses_unsafe_names(tmp_path, bad):
    cfg = load_config(REPO / "configs/baseline.yaml")
    with pytest.raises(ValueError):
        S.save_preset(bad, cfg, tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_load_preset_bad_file(tmp_path):
    f = tmp_path / "bad.yaml"
    f.write_text("slab: [unclosed")
    assert S.load_preset(f)[0] is None
    assert S.load_preset(tmp_path / "missing.yaml")[0] is None


def test_app_edit_flow():
    at = AppTest.from_file(str(APP), default_timeout=90).run()
    assert not at.exception and not at.error
    at.number_input(key="s_nx").set_value(2).run()
    assert not at.exception and not at.error
    at.number_input(key="s_slab_x").set_value(-3.0).run()   # invalid: error shown, no crash
    assert not at.exception and any("Invalid settings" in e.value for e in at.error)
    assert [b for b in at.button if b.label == "Run simulation"][0].disabled
    at.number_input(key="s_slab_x").set_value(50.0).run()
    assert not at.error
    at.selectbox(key="s_coupling_medium").select("custom").run()
    assert not at.exception and at.number_input(key="s_coupling_index")


def test_app_click_sets_hit_position():
    at = AppTest.from_file(str(APP), default_timeout=90).run()
    at.session_state["pick_chart"] = {"selection": {"points": [{"x": 7.0, "y": -3.0}], "point_indices": [0], "box": [], "lasso": []}}
    at.run()
    assert not at.exception
    assert at.number_input(key="s_hit_x").value == 7.0 and at.number_input(key="s_hit_y").value == -3.0

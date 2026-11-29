"""Checkpoint 14: design variants (pads list, dividers, SiPM spacing, presets A-E)."""
import copy
import glob

import numpy as np
import pytest
import yaml

from bl4s.config import ConfigError, load_config, parse_config
from bl4s.geometry import build_geometry, find_overlaps
from bl4s.plots import load_run
from bl4s.runner import run
from conftest import ROOT

DESIGNS = sorted(glob.glob(str(ROOT / "configs" / "designs" / "*.yaml")))


def _d(name="design_d_segmented"):
    return copy.deepcopy(yaml.safe_load((ROOT / "configs" / "designs" / f"{name}.yaml").read_text()))


def refused(d, *needles):
    with pytest.raises(ConfigError) as e:
        parse_config(d)
    for n in needles:
        assert n in str(e.value), str(e.value)


def test_all_designs_load_without_overlaps():
    assert len(DESIGNS) == 6
    for f in DESIGNS:
        assert find_overlaps(build_geometry(load_config(f))["volumes"]) == [], f


def test_old_config_geometry_unchanged():
    """`pad:` and `pad.per_sipm` still load and give the same boxes as the equivalent `pads:` list."""
    old = yaml.safe_load((ROOT / "configs" / "seg2x1.yaml").read_text())
    new = copy.deepcopy(old)
    del new["pad"]
    new["pads"] = [{"size": [16, 8, 1], "position": [0, 0]}]
    a, b = (build_geometry(parse_config(c))["volumes"] for c in (old, new))
    assert [{**v, "name": v["name"].replace("Pad_0", "Pad")} for v in b] == a  # a list of one pad is named Pad_0
    old["pad"]["per_sipm"] = True
    new = copy.deepcopy(old)
    del new["pad"]
    new["pads"] = [{"size": [7.13, 7.13, 1], "at_sipm": k} for k in (0, 1)]
    assert build_geometry(parse_config(old))["volumes"] == build_geometry(parse_config(new))["volumes"]


def test_spacing_sets_positions_and_must_agree():
    cfg = parse_config(_d("design_e_wide_spacing"))
    assert cfg.sipm.positions == [[-6.0, 0.0], [6.0, 0.0]]
    d = _d()
    d["sipm"]["positions"] = [[-3, 0], [3, 0]]
    refused(d, "spacing=8", "differ from positions")
    cfg2 = parse_config(cfg.model_dump(mode="json"))  # a dumped config (spacing and positions) reloads
    assert cfg2.sipm.positions == cfg.sipm.positions


def test_pads_follow_sipm_spacing_and_pad_moves():
    d = _d()
    d["sipm"]["spacing"] = 14
    geo = build_geometry(parse_config(d))
    assert [v["center"][0] for v in geo["volumes"] if v["kind"] == "pad"] == [-7.0, 7.0]
    assert next(v for v in geo["volumes"] if v["kind"] == "divider")["center"][0] == 0.0


def test_sipm_not_fully_on_a_pad_refused():
    d = _d()
    d["pads"][1] = {"size": [5, 7.13, 1], "position": [4, 0]}
    refused(d, "sipm.positions[1]", "not fully on a single pad")


def test_overlapping_pads_refused():
    d = _d()
    d["pads"][1] = {"size": [7.13, 7.13, 1], "position": [-1, 0]}
    d["dividers"] = []
    d["sipm"].pop("spacing")
    d["sipm"]["positions"] = [[-4, 0], [-1, 0]]
    refused(d, "pads[0] and pads[1] overlap")


def test_divider_problems_refused():
    d = _d()
    d["dividers"][0]["thickness"] = 1.0  # gap between the pads is 0.87
    refused(d, "larger than the gap")
    d = _d()
    d["dividers"][0]["between"] = [0, 5]
    refused(d, "two different pad indices")
    d = _d()
    d["dividers"][0]["surface"] = "nonsense"
    refused(d, "unknown surface preset 'nonsense'")
    d = _d()
    d["pads"][1]["size"] = [7.13, 7.13, 1]
    d["pads"][1]["position"] = [3.13, 0]
    del d["pads"][1]["at_sipm"]
    d["sipm"].pop("spacing")
    d["sipm"]["positions"] = [[-4, 0], [3.13, 0]]
    refused(d, "not side by side with a gap")  # pads touch: an air divider needs a gap


def test_pad_spec_needs_exactly_one_location():
    d = _d()
    d["pads"][0]["position"] = [0, 0]
    refused(d, "exactly one of position")
    d = _d()
    d["pads"] = None
    refused(d, "exactly one of `pad`")


def _leak(tmp_path, d, name):
    p = tmp_path / f"{name}.yaml"
    p.write_text(yaml.safe_dump(d))
    events, photons = load_run(run(p, out_root=tmp_path / "out"))
    assert events["n_scint_photons"].sum() > 100000
    # hit in segment 0, SiPM 1 sits over segment 1: made in segment 0 and seen by SiPM 1 = optical leakage
    return int(((photons["origin_segment"] == 0) & (photons["sipm"] == 1)).sum()), len(photons["sipm"])


def test_design_d_absorbing_barrier_and_opaque_divider_gives_zero_optical_leakage(tmp_path):
    d = _d()
    d["surfaces"]["barrier"] = "absorber"
    d["dividers"][0]["type"] = "opaque"
    d["run"]["events"] = 40
    leak, seen = _leak(tmp_path, d, "opaque")
    assert seen > 1000 and leak == 0
    # Control: the same design with an air gap instead of the divider does leak, so the zero is not an empty test.
    d["dividers"][0] = {"between": [0, 1], "type": "air"}
    leak_air, _ = _leak(tmp_path, d, "air")
    assert leak_air > 0


# ---- GUI -----------------------------------------------------------------------------------------------------
def test_gui_controls_spacing_and_divider():
    from bl4s.gui import settings as S

    cfg = load_config(ROOT / "configs/designs/design_d_segmented.yaml")
    st = S.state_from_config(cfg)
    assert st["sipm_spacing"] == 8 and st["divider_type"] == "opaque"
    st.update(sipm_spacing=12, divider_type="reflective")
    new, err = S.validate(S.build_config_dict(st, cfg.model_dump(mode="json")))
    assert err is None
    assert new.sipm.positions == [[-6, 0], [6, 0]]
    assert [q["center"][0] for q in new.resolved_pads()] == [-6, 6]
    assert new.dividers[0].type == "reflective" and new.dividers[0].surface_name() == "ptfe"


def test_gui_design_dropdown_loads_each_design_and_stays_editable():
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_file(str(ROOT / "bl4s/gui/app.py"), default_timeout=60).run()
    assert not at.exception
    designs = list(at.selectbox(key="design").options)
    assert designs[1:] == ["A: shared pad", "B: air gap", "C: opaque divider", "D: segmented", "E: wide spacing", "F: two tiles"]
    at.selectbox(key="design").select("E: wide spacing").run()
    assert not at.exception
    assert at.session_state["s_sipm_spacing"] == 12 and at.session_state["s_nx"] == 2
    at.number_input(key="s_sipm_spacing").set_value(14).run()  # still editable
    assert not at.exception and at.session_state["s_sipm_spacing"] == 14
    at.selectbox(key="design").select("A: shared pad").run()
    assert at.session_state["s_nx"] == 1 and at.session_state["s_divider_type"] is None


@pytest.mark.parametrize("path", DESIGNS, ids=lambda p: p.split("/")[-1])
def test_geant4_overlap_check_passes_for_every_design(path, tmp_path):
    out = run(path, geometry_only=True, out_root=tmp_path / "out")
    assert "no overlaps" in (out / "sim.log").read_text()

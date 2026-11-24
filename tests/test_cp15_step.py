"""Checkpoint 15: STEP import/export round trip (gmsh, units, role mapping)."""
import copy
import glob
import re

import pytest
import yaml

from bl4s import step as st
from bl4s.cli import main
from bl4s.config import ConfigError, load_config, parse_config
from bl4s.geometry import build_geometry
from conftest import ROOT

ONSHAPE = ROOT / "cad" / "Scintillator_Pad_SiPM.step"
CONFIGS = [ROOT / "configs/baseline.yaml", ROOT / "configs/seg2x1.yaml"] + [
    __import__("pathlib").Path(p) for p in sorted(glob.glob(str(ROOT / "configs/designs/*.yaml")))]


def boxes(cfg):
    """Geometry as a comparable list, independent of volume names: (kind, centre, half, sipm index)."""
    out = [(v["kind"], tuple(round(c, 5) for c in v["center"]), tuple(round(h, 5) for h in v["half"]),
            v.get("sipm_index")) for v in build_geometry(cfg)["volumes"]]
    return sorted(out, key=str)


def test_onshape_step_imports_as_the_baseline_tile():
    cfg, rep = st.import_step(ONSHAPE)
    base = load_config(ROOT / "configs/baseline.yaml")
    assert boxes(parse_config(cfg)) == boxes(base)  # units: the file is in metres, the config in mm
    assert rep["shift_mm"] == [0.0, 0.0, 0.0]
    assert rep["parts"] == {"SiPM 1": "sipm", "Optical Pad": "pad", "Scintillator": "scintillator", "SiPM 2": "sipm"}
    assert cfg["slab"]["size"] == [50.0, 50.0, 10.0] and cfg["sipm"]["positions"] == [[-4.0, 0.0], [4.0, 0.0]]


def test_step_file_really_is_in_metres():
    assert re.search(r"SI_UNIT\(\$,\.METRE\.\)", ONSHAPE.read_text())
    slab = next(p for p in st.read_step(ONSHAPE) if p.name == "Scintillator")
    assert slab.size == pytest.approx((50, 50, 10))


@pytest.mark.parametrize("path", CONFIGS, ids=lambda p: p.name)
def test_export_then_import_gives_the_same_geometry(path, tmp_path):
    cfg = load_config(path)
    out = st.export_step(cfg, tmp_path / "x.step")
    back, _ = st.import_step(out)
    assert boxes(parse_config(back)) == boxes(cfg)


def test_exported_step_has_one_named_product_per_part(tmp_path):
    out = st.export_step(load_config(ROOT / "configs/designs/design_d_segmented.yaml"), tmp_path / "d.step")
    names = [p.name for p in st.read_step(out)]
    assert sorted(names) == sorted(["Scintillator 0_0", "Scintillator 1_0", "Barrier x0", "Optical Pad 0", "Optical Pad 1",
                                    "SiPM 1", "SiPM 2", "Barrier divider 0"])


def test_roundtrip_crosstalk_matches_within_errors(tmp_path):
    """Run design D (hit in segment 0) and its exported-and-reimported copy with the same seed: same crosstalk."""
    from bl4s.analysis import analyse
    from bl4s.runner import run

    d = yaml.safe_load((ROOT / "configs/designs/design_d_segmented.yaml").read_text())
    d["run"]["events"] = 60
    d["surfaces"]["barrier"] = "ptfe"
    a = tmp_path / "a.yaml"
    a.write_text(yaml.safe_dump(d))
    out = st.export_step(load_config(a), tmp_path / "a.step")
    back, _ = st.import_step(out)
    back["source"], back["run"], back["surfaces"] = d["source"], d["run"], d["surfaces"]
    b = tmp_path / "b.yaml"
    b.write_text(yaml.safe_dump(back))
    res = []
    for cfgp in (a, b):
        r = analyse(run(cfgp, out_root=tmp_path / "out"), make_plots=False)
        res.append((r["matrix"], r["summary"]))
    (ma, sa), (mb, sb) = res
    assert sa["pe_per_MeV"] == pytest.approx(sb["pe_per_MeV"], abs=3 * max(sa["pe_per_MeV_error"], sb["pe_per_MeV_error"], 1e-9))
    assert ma.shape == mb.shape
    # same geometry and seed: identical numbers, not just consistent ones
    assert ma.equals(mb)


# ---- roles and mapping ---------------------------------------------------------------------------------------
def test_unmatched_part_names_need_a_mapping(tmp_path):
    cfg = load_config(ROOT / "configs/baseline.yaml")
    out = st.export_step(cfg, tmp_path / "x.step")
    text = out.read_text().replace("'Scintillator'", "'Block A'")
    odd = tmp_path / "odd.step"
    odd.write_text(text)
    with pytest.raises(ConfigError, match=r"no role for part\(s\) \['Block A'\]"):
        st.import_step(odd)
    m = tmp_path / "map.yaml"
    m.write_text(yaml.safe_dump({"parts": {"Block A": "scintillator"}}))
    cfg2, _ = st.import_step(odd, m)
    assert cfg2["slab"]["size"] == [50.0, 50.0, 10.0]
    m.write_text(yaml.safe_dump({"parts": {"re:^Block": {"role": "scintillator", "material": "pvt"}}}))
    assert st.import_step(odd, m)[0]["slab"]["material"] == "pvt"


def test_bad_mapping_refused(tmp_path):
    m = tmp_path / "m.yaml"
    m.write_text(yaml.safe_dump({"parts": {"A": "wizard"}}))
    with pytest.raises(ConfigError, match="role 'wizard' not in"):
        st.load_mapping(m)
    m.write_text(yaml.safe_dump({"parts": {"A": {"role": "pad", "material": "nope"}}}))
    with pytest.raises(ConfigError, match="no material file"):
        st.load_mapping(m)


def test_missing_and_broken_files_refused(tmp_path):
    with pytest.raises(ConfigError, match="not found"):
        st.import_step(tmp_path / "none.step")
    bad = tmp_path / "bad.step"
    bad.write_text("not a step file")
    with pytest.raises(ConfigError):
        st.import_step(bad)


def test_a_shifted_frame_is_centred(tmp_path):
    """A STEP whose scintillator is not centred with its top at z = 0 is shifted; the report says by how much."""
    cfg = load_config(ROOT / "configs/baseline.yaml")
    out = st.export_step(cfg, tmp_path / "x.step")
    parts = st.read_step(out)
    moved = [st.Part(p.name, (p.lo[0] + 100, p.lo[1] - 7, p.lo[2] + 3), (p.hi[0] + 100, p.hi[1] - 7, p.hi[2] + 3), p.volume) for p in parts]
    back, rep = st.parts_to_config(st.assign_roles(moved), "moved")
    assert rep["shift_mm"] == [100.0, -7.0, 3.0]
    assert boxes(parse_config(back)) == boxes(cfg)


def test_non_box_part_refused():
    p = st.Part("Scintillator", (0, 0, 0), (10, 10, 10), 500.0)
    with pytest.raises(ConfigError, match="is not a box"):
        st.parts_to_config(st.assign_roles([p, st.Part("Pad", (0, 0, 10), (5, 5, 11), 25.0),
                                            st.Part("SiPM", (1, 1, 11), (3, 3, 12), 4.0)]), "x")


# ---- CLI ---------------------------------------------------------------------------------------------------
def test_cli_import_and_export(tmp_path, capsys):
    out = tmp_path / "tile.yaml"
    assert main(["import-step", str(ONSHAPE), "-o", str(out)]) == 0
    assert boxes(load_config(out)) == boxes(load_config(ROOT / "configs/baseline.yaml"))
    assert main(["import-step", str(ONSHAPE), "-o", str(out)]) == 1  # no silent overwrite
    assert "already exists" in capsys.readouterr().err
    step = tmp_path / "tile.step"
    assert main(["export-step", str(ROOT / "configs/seg2x1.yaml"), "-o", str(step)]) == 0
    assert step.is_file() and main(["export-step", str(ROOT / "configs/seg2x1.yaml"), "-o", str(step)]) == 1

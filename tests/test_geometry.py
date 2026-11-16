import pytest

from bl4s.config import load_config
from bl4s.geometry import build_geometry, find_overlaps
from conftest import ROOT


def vols(name):
    geo = build_geometry(load_config(ROOT / "configs" / f"{name}.yaml"))
    return {v["name"]: v for v in geo["volumes"]}, geo


def test_baseline_layout():
    v, _ = vols("baseline")
    assert set(v) == {"Slab", "Pad", "SiPM_0", "SiPM_1"}
    assert v["Slab"]["center"] == [0, 0, -5] and v["Slab"]["half"] == [25, 25, 5]
    assert v["Pad"]["center"][2] == pytest.approx(0.5)
    assert v["SiPM_0"]["center"][:2] == [-4, 0] and v["SiPM_1"]["center"][:2] == [4, 0]
    assert v["SiPM_0"]["center"][2] == pytest.approx(1.35)  # pad top 1.0 + half of 0.7


def test_seg2x1_layout():
    v, _ = vols("seg2x1")
    w = (50 - 0.5) / 2
    assert v["Seg_0_0"]["half"][0] == pytest.approx(w / 2)
    assert v["Seg_0_0"]["center"][0] == pytest.approx(-25 + w / 2)
    assert v["Seg_1_0"]["center"][0] == pytest.approx(25 - w / 2)
    assert v["Barrier_x0"]["center"][0] == pytest.approx(0.0)
    assert v["Barrier_x0"]["half"][0] == pytest.approx(0.25)


@pytest.mark.parametrize("name", ["baseline", "seg2x1"])
def test_no_overlaps(name):
    v, _ = vols(name)
    assert find_overlaps(list(v.values())) == []


def test_materials_resolved_and_normalised():
    _, geo = vols("baseline")
    m = geo["materials"]["polystyrene_ppo_popop"]
    assert sum(e["mass_fraction"] for e in m["elements"]) == pytest.approx(1.0)
    assert geo["materials"]["air"]["nist"] == "G4_AIR"

"""pad.per_sipm: one separate pad under each SiPM (used to model tiles whose segments share no pad)."""
from pathlib import Path

import pytest
import yaml

from bl4s.config import ConfigError, parse_config
from bl4s.geometry import build_geometry, find_overlaps
from bl4s.runner import run

REPO = Path(__file__).resolve().parents[1]


def _d(**pad):
    d = yaml.safe_load((REPO / "configs/seg2x1.yaml").read_text())
    d["pad"].update(pad)
    return d


def test_one_pad_per_sipm_with_sipm_footprint():
    geo = build_geometry(parse_config(_d(per_sipm=True)))
    pads = [v for v in geo["volumes"] if v["kind"] == "pad"]
    assert [p["name"] for p in pads] == ["Pad_0", "Pad_1"]
    for k, p in enumerate(pads):
        sip = next(v for v in geo["volumes"] if v["name"] == f"SiPM_{k}")
        assert p["center"][:2] == sip["center"][:2] and p["half"][:2] == sip["half"][:2]
        assert p["center"][2] == pytest.approx(0.5) and p["half"][2] == pytest.approx(0.5)
    assert find_overlaps(geo["volumes"]) == []
    assert not any(abs(p["center"][0]) < p["half"][0] for p in pads)  # no pad crosses the barrier at x = 0


def test_default_is_one_shared_pad():
    geo = build_geometry(parse_config(_d()))
    assert [v["name"] for v in geo["volumes"] if v["kind"] == "pad"] == ["Pad"]


def test_sipm_off_the_slab_refused():
    d = _d(per_sipm=True)
    d["sipm"]["positions"] = [[-24, 0], [4, 0]]
    with pytest.raises(ConfigError, match="sticks out of the slab"):
        parse_config(d)


def test_geant4_overlap_check_passes(tmp_path):
    p = tmp_path / "c.yaml"
    p.write_text(yaml.safe_dump(_d(per_sipm=True)))
    out = run(p, geometry_only=True, out_root=tmp_path / "out")
    assert "no overlaps" in (out / "sim.log").read_text()

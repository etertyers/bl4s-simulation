"""Checkpoint 8: STL mesh import."""
import struct

import numpy as np
import pytest
import yaml

from bl4s.analysis import analyse
from bl4s.config import ConfigError, load_config, parse_config
from bl4s.geometry import build_geometry
from bl4s.mesh import bounding_box, box_triangles, read_stl, write_stl
from bl4s.runner import run
from conftest import ROOT

MESH_CFG = ROOT / "configs" / "baseline_mesh.yaml"


def _run(d, tmp_path, name):
    p = tmp_path / f"{name}.yaml"
    p.write_text(yaml.safe_dump(d))
    return run(p, out_root=tmp_path / "out")


def test_stl_round_trip_binary_and_ascii(tmp_path):
    tris = box_triangles((-1, -2, -3), (1, 2, 3))
    for binary in (True, False):
        f = tmp_path / f"box_{binary}.stl"
        write_stl(f, tris, binary=binary)
        back = read_stl(f)
        assert back.shape == (12, 3, 3) and np.allclose(back, tris)
        lo, hi = bounding_box(back, scale=1000.0, offset=(0, 0, 5))
        assert lo == pytest.approx([-1000, -2000, -2995]) and hi == pytest.approx([1000, 2000, 3005])


def test_bad_stl_files_are_refused(tmp_path):
    with pytest.raises(ConfigError, match="not found"):
        read_stl(tmp_path / "missing.stl")
    (tmp_path / "empty.stl").write_text("solid x\nendsolid x\n")
    with pytest.raises(ConfigError, match="no triangles"):
        read_stl(tmp_path / "empty.stl")
    (tmp_path / "trunc.stl").write_bytes(b"\0" * 80 + struct.pack("<I", 3) + b"\0" * 20)
    with pytest.raises(ConfigError, match="binary STL"):
        read_stl(tmp_path / "trunc.stl")
    (tmp_path / "odd.stl").write_text("solid x\nfacet normal 0 0 1\nouter loop\nvertex 0 0 0\nvertex 1 0 0\nendloop\nendfacet\nendsolid\n")
    with pytest.raises(ConfigError, match="multiple of 3"):
        read_stl(tmp_path / "odd.stl")


def test_mesh_config_validation(tmp_path):
    d = yaml.safe_load(MESH_CFG.read_text())
    cfg = parse_config(d)
    assert [v["kind"] for v in build_geometry(cfg)["volumes"]] == ["segment", "pad", "sipm", "sipm"]
    bad = yaml.safe_load(MESH_CFG.read_text())
    bad["meshes"]["parts"][0]["file"] = "cad/stl/baseline/nope.stl"
    with pytest.raises(ConfigError, match="mesh file not found"):
        parse_config(bad)
    bad = yaml.safe_load(MESH_CFG.read_text())
    bad["meshes"]["parts"][2]["sipm_index"] = 5
    with pytest.raises(ConfigError, match="without gaps"):
        parse_config(bad)
    bad = yaml.safe_load(MESH_CFG.read_text())
    bad["meshes"]["parts"][0]["kind"] = "blob"
    with pytest.raises(ConfigError, match="kind"):
        parse_config(bad)
    bad = yaml.safe_load(MESH_CFG.read_text())
    bad["meshes"]["replace"] = ["slab", "lid"]
    with pytest.raises(ConfigError, match="unknown parts"):
        parse_config(bad)
    bad = yaml.safe_load(MESH_CFG.read_text())
    bad["meshes"]["parts"] = bad["meshes"]["parts"][1:]  # slab replaced but no segment mesh
    with pytest.raises(ConfigError, match="no part of kind 'segment'"):
        parse_config(bad)
    bad = yaml.safe_load(MESH_CFG.read_text())
    bad["meshes"]["parts"][0]["material"] = "silicone"
    with pytest.raises(ConfigError, match="no scintillation properties"):
        parse_config(bad)


def test_overlapping_or_open_mesh_stops_geant4(tmp_path):
    d = yaml.safe_load(MESH_CFG.read_text())
    d["run"]["events"] = 1
    # a pad shifted into the slab overlaps it
    d["meshes"]["parts"][1]["offset"] = [0, 0, -0.5]
    with pytest.raises(RuntimeError, match="overlap"):
        _run(d, tmp_path, "overlap")
    # an inverted mesh (negative volume) is refused by the reader
    tris = box_triangles((-8, -4, 0), (8, 4, 1))[:, ::-1, :]
    write_stl(tmp_path / "inverted.stl", tris)
    d = yaml.safe_load(MESH_CFG.read_text())
    d["run"]["events"] = 1
    d["meshes"]["parts"][1]["file"] = str(tmp_path / "inverted.stl")
    with pytest.raises(RuntimeError, match="not positive"):
        _run(d, tmp_path, "inverted")


@pytest.mark.parametrize("scale", [1.0, 1000.0])
def test_scaled_mesh_gives_same_geometry(tmp_path, scale):
    tris = box_triangles((-8, -4, 0), (8, 4, 1)) / scale
    f = tmp_path / f"pad_{scale}.stl"
    write_stl(f, tris, binary=scale == 1.0)
    d = yaml.safe_load(MESH_CFG.read_text())
    d["meshes"]["parts"][1].update({"file": str(f), "scale": scale})
    geo = build_geometry(parse_config(d))
    pad = next(v for v in geo["volumes"] if v["name"] == "Pad")
    assert pad["center"] == pytest.approx([0, 0, 0.5]) and pad["half"] == pytest.approx([8, 4, 0.5])


def test_mesh_tile_matches_parametric_tile(tmp_path):
    """Same seed, 60 events: the mesh baseline gives the same light yield and crosstalk as the parametric baseline
    within statistical uncertainties (same tile, so the only differences are tessellated-solid navigation)."""
    res = {}
    for name, cfg in (("param", ROOT / "configs" / "baseline.yaml"), ("mesh", MESH_CFG)):
        d = yaml.safe_load(cfg.read_text())
        d["run"]["events"] = 60
        out = _run(d, tmp_path, name)
        log = (out / "sim.log").read_text()
        assert "geometry OK" in log
        if name == "mesh":
            assert log.count("facets") == 4
        res[name] = analyse(out, make_plots=False)["summary"]
    p, m = res["param"], res["mesh"]
    for key in ("pe_per_MeV", "X_0to1_total"):
        diff = abs(p[key] - m[key])
        err = np.hypot(p[f"{key}_err" if key != "pe_per_MeV" else "pe_per_MeV_error"], m[f"{key}_err" if key != "pe_per_MeV" else "pe_per_MeV_error"])
        assert diff < 3 * err, f"{key}: parametric {p[key]:.4f} vs mesh {m[key]:.4f} (combined error {err:.4f})"
    assert m["sipm_segments"] == [0, 0]

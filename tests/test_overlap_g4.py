import json
import subprocess

import pytest

from bl4s.runner import BIN, run
from conftest import ROOT


@pytest.mark.parametrize("name", ["baseline", "seg2x1"])
def test_geant4_overlap_check_passes(name, tmp_path):
    out = run(ROOT / "configs" / f"{name}.yaml", geometry_only=True, out_root=tmp_path)
    assert "no overlaps" in (out / "sim.log").read_text()


def test_geant4_refuses_overlapping_geometry(tmp_path):
    box = lambda n, x: {"name": n, "kind": "segment", "material": "air", "center": [x, 0, 0],
                        "half": [5, 5, 5], "scintillator": False, "segment_index": 0}
    geo = {"world": {"material": "air", "half": [50, 50, 50]}, "materials": {"air": {"name": "air", "nist": "G4_AIR"}},
           "volumes": [box("A", 0), box("B", 3)]}
    (tmp_path / "geometry.json").write_text(json.dumps(geo))
    (tmp_path / "run.mac").write_text("/run/initialize\n")
    r = subprocess.run([str(BIN), "geometry.json", "run.mac"], cwd=tmp_path, capture_output=True, text=True)
    assert r.returncode != 0
    assert "overlap" in (r.stdout + r.stderr)

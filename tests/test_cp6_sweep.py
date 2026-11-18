"""Checkpoint 6: sweep runner."""
import subprocess
import sys

import numpy as np
import pandas as pd
import pytest
import yaml

from bl4s.config import ConfigError
from bl4s.plots import load_run
from bl4s.sweep import load_sweep, point_config, points, run_sweep, set_path
from conftest import ROOT

SWEEPS = sorted((ROOT / "configs" / "sweeps").glob("*.yaml"))


def _write(tmp_path, name, **over):
    d = {"name": name, "base": "configs/seg2x1.yaml", "parameters": [{"path": "surfaces.barrier", "values": ["ptfe", "absorber"]}]}
    d.update(over)
    p = tmp_path / f"{name}.yaml"
    p.write_text(yaml.safe_dump(d))
    return p


@pytest.mark.parametrize("over, needle", [
    ({"mode": "random"}, "mode"),
    ({"mode": "zip", "parameters": [{"path": "surfaces.barrier", "values": ["ptfe"]}, {"path": "run.seed", "values": [1, 2]}]}, "zip"),
    ({"base": "configs/missing.yaml"}, "not found"),
    ({"parameters": [{"path": "surfaces.barrier", "values": []}]}, "values"),
    ({"parameters": [{"path": "surfaces.barrier", "values": ["ptfe"]}, {"path": "surfaces.barrier", "values": ["esr"]}]}, "duplicate"),
    ({"events": 0}, "events"),
])
def test_invalid_sweep_files_are_refused(tmp_path, over, needle):
    with pytest.raises(ConfigError, match=needle):
        load_sweep(_write(tmp_path, "bad", **over))


def test_unknown_parameter_path_or_bad_value_is_refused(tmp_path):
    spec = load_sweep(_write(tmp_path, "p", parameters=[{"path": "surfaces.wrap", "values": ["ptfe"]}]))
    with pytest.raises(ConfigError, match="Extra inputs are not permitted"):
        point_config(spec, points(spec)[0])
    spec = load_sweep(_write(tmp_path, "p2", parameters=[{"path": "wrap.barrier", "values": ["ptfe"]}]))
    with pytest.raises(ConfigError, match="not in the base config"):
        point_config(spec, points(spec)[0])
    spec = load_sweep(_write(tmp_path, "q", parameters=[{"path": "surfaces.barrier", "values": ["nope"]}]))
    with pytest.raises(ConfigError, match="unknown surface preset"):
        point_config(spec, points(spec)[0])


def test_points_grid_zip_and_list_paths():
    spec = load_sweep(_write(ROOT / "out", "g", parameters=[{"path": "a", "values": [1, 2]}, {"path": "b", "values": ["x", "y", "z"]}]))
    assert len(points(spec)) == 6 and points(spec)[1] == {"a": 1, "b": "y"}
    spec = load_sweep(_write(ROOT / "out", "z", mode="zip", parameters=[{"path": "a", "values": [1, 2]}, {"path": "b", "values": ["x", "y"]}]))
    assert points(spec) == [{"a": 1, "b": "x"}, {"a": 2, "b": "y"}]
    d = {"source": {"hit": [0, 0]}, "slab": {"size": [50, 50, 10]}}
    set_path(d, "source.hit.0", -10)
    set_path(d, "slab.size", [40, 40, 10])
    assert d == {"source": {"hit": [-10, 0]}, "slab": {"size": [40, 40, 10]}}


@pytest.mark.parametrize("sweep", SWEEPS, ids=[s.stem for s in SWEEPS])
def test_example_sweeps_validate(sweep):
    spec = load_sweep(sweep)
    pts = points(spec)
    assert len(pts) >= 6
    for p in pts:
        d = point_config(spec, p)
        assert d["run"]["events"] == spec.events


def test_sweep_runs_and_reruns_bit_identically(tmp_path):
    sweep = _write(tmp_path, "tiny", events=15, parameters=[{"path": "surfaces.barrier", "values": ["ptfe", "absorber"]},
                                                              {"path": "source.hit", "values": [[-10, 0]]}])
    a = run_sweep(sweep, out_dir=tmp_path / "a")
    b = run_sweep(sweep, out_dir=tmp_path / "b")
    da, db = pd.read_csv(a / "sweep.csv"), pd.read_csv(b / "sweep.csv")
    assert list(da.columns) == list(db.columns) and len(da) == 2
    assert da["param:surfaces.barrier"].tolist() == ["ptfe", "absorber"]
    cols = [c for c in da.columns if c != "run_seconds"]
    pd.testing.assert_frame_equal(da[cols], db[cols])
    for k in (0, 1):
        ea, pa = load_run(a / f"point_{k:03d}" / "run")
        eb, pb = load_run(b / f"point_{k:03d}" / "run")
        for key in pa:
            assert np.array_equal(np.sort(pa[key]), np.sort(pb[key])), key
        assert np.array_equal(np.sort(ea["edep_MeV"]), np.sort(eb["edep_MeV"]))
        prov = yaml.safe_load((a / f"point_{k:03d}" / "run" / "provenance.json").read_text())
        assert len(prov["git_commit"]) == 40 and prov["seed"] == 12345
        assert (a / f"point_{k:03d}" / "run" / "config.yaml").is_file()
    # the absorbing barrier collects less light than the reflective PTFE one; the shared pad still leaks light
    assert da.loc[1, "pe_per_MeV"] < da.loc[0, "pe_per_MeV"]
    assert da.loc[0, "X_0to1_optical"] > 0 and da.loc[0, "X_0to1_direct"] == 0
    assert (a / "sweep_crosstalk.png").stat().st_size > 10_000 and (a / "sweep.yaml").is_file()


def test_cli_sweep_reports_errors(tmp_path):
    r = subprocess.run([sys.executable, "-m", "bl4s", "sweep", str(tmp_path / "none.yaml")], capture_output=True, text=True, cwd=ROOT)
    assert r.returncode == 1 and "not found" in r.stderr

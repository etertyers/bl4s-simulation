"""Checkpoint 17: role+index part names and colours in the STEP export, and the FeatureScript export."""
import re
import subprocess
import sys

import pytest
import yaml

from bl4s import featurescript as fs
from bl4s import step as st
from bl4s.config import ConfigError, load_config, parse_config
from bl4s.geometry import build_geometry
from conftest import ROOT
from test_cp15_step import CONFIGS, boxes

NAME = re.compile(r"^(Scintillator segment|Barrier|Pad|Coupling|SiPM|Divider|Reflective divider) (\d+)$")


def reflective_config(tmp_path):
    d = yaml.safe_load((ROOT / "configs/designs/design_c_opaque_divider.yaml").read_text())
    d["dividers"][0]["type"] = "reflective"
    p = tmp_path / "refl.yaml"
    p.write_text(yaml.safe_dump(d))
    return p


def coupled_config(tmp_path):
    d = yaml.safe_load((ROOT / "configs/baseline.yaml").read_text())
    d["coupling"] = {"thickness": 0.15, "index": 1.46, "absorption_length": 1000.0}
    p = tmp_path / "coupled.yaml"
    p.write_text(yaml.safe_dump(d))
    return p


def all_configs(tmp_path):
    return CONFIGS + [reflective_config(tmp_path), coupled_config(tmp_path)]


# ---- STEP ------------------------------------------------------------------------------------------------------
def test_step_part_names_are_role_and_index_and_round_trip_without_a_mapping(tmp_path):
    for path in all_configs(tmp_path):
        cfg = load_config(path)
        out = st.export_step(cfg, tmp_path / "x.step")
        names = [p.name for p in st.read_step(out)]
        assert names == [n for _, n, _ in st.part_labels(build_geometry(cfg)["volumes"])], path.name
        per_role = {}
        for n in names:
            m = NAME.match(n)
            assert m, f"{path.name}: '{n}' is not 'role index'"
            per_role.setdefault(m.group(1), []).append(int(m.group(2)))
        for role, idx in per_role.items():
            assert idx == list(range(1, len(idx) + 1)), (path.name, role)
        back, rep = st.import_step(out)  # no mapping YAML
        assert boxes(parse_config(back)) == boxes(cfg), path.name
        assert set(rep["parts"]) == set(names)


def test_reflective_divider_keeps_its_type_through_the_name(tmp_path):
    cfg = load_config(reflective_config(tmp_path))
    out = st.export_step(cfg, tmp_path / "r.step")
    assert "Reflective divider 1" in [p.name for p in st.read_step(out)]
    assert st.import_step(out)[0]["dividers"][0]["type"] == "reflective"


def test_step_parts_are_coloured_per_role(tmp_path):
    out = st.export_step(load_config(ROOT / "configs/designs/design_d_segmented.yaml"), tmp_path / "c.step")
    text = out.read_text()
    assert text.count("STYLED_ITEM(") == text.count("MANIFOLD_SOLID_BREP(") == 8
    gmsh = st._gmsh()
    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.option.setNumber("Geometry.OCCImportLabels", 1)
        with st._quiet():
            gmsh.model.occ.importShapes(str(out))
            gmsh.model.occ.synchronize()
        got = {gmsh.model.getEntityName(3, t).split("/")[-1]: gmsh.model.getColor(3, t)[:3] for _, t in gmsh.model.getEntities(3)}
    finally:
        gmsh.finalize()
    near = lambda got_rgb, key: got_rgb == pytest.approx([255 * c for c in st.ROLE_COLOURS[key]], abs=1)
    for part, key in (("Scintillator segment 1", "segment"), ("Barrier 1", "barrier"), ("Pad 2", "pad"),
                      ("SiPM 1", "sipm"), ("Divider 1", "divider")):
        assert near(got[part], key), part


def test_export_step_command_prints_only_the_path(tmp_path):
    out = tmp_path / "q.step"
    r = subprocess.run([sys.executable, "-m", "bl4s", "export-step", str(ROOT / "configs/designs/design_d_segmented.yaml"),
                        "-o", str(out)], capture_output=True, text=True, cwd=ROOT)
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == str(out) and r.stderr.strip() == ""


# ---- FeatureScript ---------------------------------------------------------------------------------------------
def parse_fs(text):
    """(parameter defaults in mm, evaluated constants, [(name, colour var, lo, hi)]) from a generated .fs file."""
    defaults = {n: float(d) for n, d in re.findall(
        r"isLength\(definition\.(\w+), \{ \(millimeter\) : \[[^,]+, ([^,]+), [^\]]+\] \} as LengthBoundSpec\);", text)}
    env = {n: defaults[n] for n in re.findall(r"const (\w+) = definition\.\1 / millimeter;", text)}
    assert set(env) == set(defaults)  # every parameter is read
    for n, expr in re.findall(r"const (\w+) = ([^;]*);", text):
        if "definition." not in expr and not expr.startswith("color("):
            env[n] = eval(expr, {}, env)
    parts = []
    for name, c1, c2, col in re.findall(
            r'makeBox\(context, id \+ "\w+", "([^"]+)", vector\(([^;]*?)\), vector\(([^;]*?)\), (\w+)\);', text):
        parts.append((name, col, [eval(e, {}, env) for e in c1.split(", ")], [eval(e, {}, env) for e in c2.split(", ")]))
    return defaults, env, parts


def test_featurescript_has_every_part_with_the_config_dimensions(tmp_path):
    for path in all_configs(tmp_path):
        cfg = load_config(path)
        if cfg.tiles is not None:  # separate tiles: export-step only, refused loudly
            with pytest.raises(ConfigError, match="only for one slab"):
                fs.export_featurescript(cfg, path.stem, tmp_path / "t.fs")
            continue
        out = fs.export_featurescript(cfg, path.stem, tmp_path / (path.stem + ".fs"))
        text = out.read_text()
        defaults, env, parts = parse_fs(text)
        labels = st.part_labels(build_geometry(cfg)["volumes"])
        assert [p[0] for p in parts] == [n for _, n, _ in labels], path.name
        for (v, name, key), (_, col, lo, hi) in zip(labels, parts):
            want_lo = [c - h for c, h in zip(v["center"], v["half"])]
            want_hi = [c + h for c, h in zip(v["center"], v["half"])]
            assert lo == pytest.approx(want_lo, abs=1e-6) and hi == pytest.approx(want_hi, abs=1e-6), (path.name, name)
            assert re.search(rf"const {col} = color\({', '.join(fs._n(c) for c in st.ROLE_COLOURS[key])}\);", text)
        assert (defaults["slabX"], defaults["slabY"], defaults["slabZ"]) == tuple(cfg.slab.size)
        assert (defaults["sipmX"], defaults["sipmY"], defaults["sipmZ"]) == tuple(cfg.sipm.size)
        for k, (x, y) in enumerate(cfg.sipm.positions, 1):
            assert (defaults[f"sipm{k}PosX"], defaults[f"sipm{k}PosY"]) == (x, y)
        assert text.startswith("FeatureScript 3083;") and text.count("setProperty(") == 2
        assert "PropertyType.NAME" in text and "PropertyType.APPEARANCE" in text


def test_featurescript_parameters_move_the_parts(tmp_path):
    """Changing a default (as a user would in Onshape) moves exactly the parts that depend on it."""
    cfg = load_config(ROOT / "configs/designs/design_d_segmented.yaml")
    text = fs.build_featurescript(cfg, "d")
    _, _, base = parse_fs(text)
    wider = re.sub(r"(definition\.slabX, \{ \(millimeter\) : \[[^,]+, )50,", r"\g<1>60,", text)
    _, _, after = parse_fs(wider)
    changed = {b[0] for b, a in zip(base, after) if b[2:] != a[2:]}
    # the centred barrier stays put when the slab widens; the segments grow and the SiPMs do not move
    assert {"Scintillator segment 1", "Scintillator segment 2"} <= changed and not {"SiPM 1", "Pad 1", "Barrier 1"} & changed


def test_export_featurescript_command(tmp_path):
    out = tmp_path / "d.fs"
    r = subprocess.run([sys.executable, "-m", "bl4s", "export-featurescript",
                        str(ROOT / "configs/designs/design_d_segmented.yaml"), "-o", str(out)],
                       capture_output=True, text=True, cwd=ROOT)
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == str(out) and "export const bl4sDesignDSegmented" in out.read_text()
    again = subprocess.run([sys.executable, "-m", "bl4s", "export-featurescript",
                            str(ROOT / "configs/designs/design_d_segmented.yaml"), "-o", str(out)],
                           capture_output=True, text=True, cwd=ROOT)
    assert again.returncode != 0 and "already exists" in (again.stdout + again.stderr)


def test_featurescript_refuses_mesh_configs():
    with pytest.raises(ConfigError, match="mesh"):
        fs.build_featurescript(load_config(ROOT / "configs/baseline_mesh.yaml"), "baseline_mesh")

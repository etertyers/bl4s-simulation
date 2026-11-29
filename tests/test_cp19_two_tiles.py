"""Checkpoint 19: separate tiles, independent barriers, pads/SiPMs on any face, assembly import, design F."""
import copy
import hashlib
import json
import re

import numpy as np
import pytest
import yaml

from bl4s import design_study as D
from bl4s import step as st
from bl4s.cli import main
from bl4s.config import ConfigError, load_config, parse_config
from bl4s.geometry import build_geometry
from conftest import ROOT

F = ROOT / "configs" / "designs" / "F.yaml"
ASSEMBLY = ROOT / "cad" / "design-v3" / "Full_Assembly.step"
needs_assembly = pytest.mark.skipif(not ASSEMBLY.is_file(), reason=f"{ASSEMBLY} is not in this checkout")
IGNORED = {"BOOT button", "USB-C receptacle", "Header plastic A", "Header plastic B", "Header pins A", "Header pins B",
           "Power LED", "ESP32 PCB", "EN button", "Wire A (SiPM A to GPIO34)", "Wire B (SiPM B to GPIO35)", "Bottom",
           "Walls", "WROOM-32 RF shield", "WROOM-32 module PCB", "3.3 V regulator", "CP2102 USB-UART"}


def f_dict():
    return yaml.safe_load(F.read_text())


def vols(cfg, kind):
    return [v for v in build_geometry(cfg)["volumes"] if v["kind"] == kind]


def extent(v):
    return ([round(c - h, 4) for c, h in zip(v["center"], v["half"])],
            [round(c + h, 4) for c, h in zip(v["center"], v["half"])])


def boxes(cfg):
    return sorted(((v["kind"], *extent(v), v.get("sipm_index"), v.get("host_segment"))
                   for v in build_geometry(cfg)["volumes"]), key=str)


def check_f_dimensions(cfg):
    t0, t1 = (extent(v) for v in vols(cfg, "segment"))
    assert t0 == ([-52, -25, -10], [-2, 25, 0]) and t1 == ([2, -25, -10], [52, 25, 0])  # 50x50x10, 4 mm apart
    (bar,) = vols(cfg, "barrier")
    assert extent(bar) == ([-1.8, -31.3, -20], [1.8, 31.3, 0])  # 3.6 x 62.6 x 20, centred in the gap
    pads = vols(cfg, "pad")
    assert [extent(p) for p in pads] == [([-10, -4, -11], [-2, 4, -10]), ([2, -4, -11], [10, 4, -10])]  # bottom face
    sipms = vols(cfg, "sipm")
    assert [s["center"][:2] for s in sipms] == [pytest.approx([-6, 0]), pytest.approx([6, 0])]  # 12 mm apart
    for s in sipms:
        assert [2 * h for h in s["half"]] == pytest.approx([7.13, 7.13, 0.7])
        assert extent(s)[1][2] == -11  # under the pad
    assert [s["host_segment"] for s in sipms] == [0, 1]


# ---- design F ----------------------------------------------------------------------------------------------------

def test_design_f_dimensions():
    check_f_dimensions(load_config(F))


@needs_assembly
def test_assembly_import_matches_design_f_and_lists_ignored_parts():
    cfg, rep = st.import_step(ASSEMBLY)
    check_f_dimensions(parse_config(cfg))
    assert boxes(parse_config(cfg)) == boxes(load_config(F))
    assert set(rep["ignored"]) == IGNORED
    assert any("Optical barrier" in w and "not a box" in w for w in rep["warnings"])


@needs_assembly
def test_include_case_adds_passive_pla_meshes(tmp_path):
    cfg, rep = st.import_step(ASSEMBLY, include_case=True, stl_dir=tmp_path / "stl")
    parts = {p["name"]: p for p in cfg["meshes"]["parts"]}
    assert set(parts) == {"Walls", "Bottom", "Optical_barrier"}
    assert parts["Walls"]["kind"] == parts["Bottom"]["kind"] == "other" and parts["Walls"]["material"] == "pla"
    assert "barriers" not in cfg and parts["Optical_barrier"]["kind"] == "barrier"
    assert "Walls" not in rep["ignored"] and len(rep["ignored"]) == 15
    (bar,) = vols(parse_config(cfg), "barrier")
    assert [2 * h for h in bar["half"]] == pytest.approx([3.6, 62.6, 20], abs=0.01) and bar["all_faces"]
    cfg["source"]["hit"], cfg["run"]["events"] = [-12, 0], 5
    p = tmp_path / "case.yaml"
    p.write_text(yaml.safe_dump(cfg))
    from bl4s.runner import run

    out = run(p, out_root=tmp_path / "out")  # Geant4's overlap check covers the meshes
    assert "no overlaps" in (out / "sim.log").read_text()


def test_f_export_reimports_to_the_same_geometry(tmp_path):
    cfg = load_config(F)
    back, rep = st.import_step(st.export_step(cfg, tmp_path / "f.step"))
    assert boxes(parse_config(back)) == boxes(cfg) and rep["warnings"] == []


def run_f(tmp_path, name, **change):
    """Beam into tile 0; returns (photons made in tile 0 that reached SiPM 1, photons detected by SiPM 0, analysis)."""
    from bl4s.analysis import analyse, load_ntuples
    from bl4s.runner import run

    d = f_dict()
    d["run"].update(events=40, seed=19)
    d.update(change)
    p = tmp_path / f"{name}.yaml"
    p.write_text(yaml.safe_dump(d))
    out = run(p, out_root=tmp_path / "out")
    _, ph = load_ntuples(out)
    leak = int(((ph["sipm"] == 1) & (ph["origin_segment"] == 0) & (ph["particle_leak"] == 0)).sum())
    return leak, int((ph["sipm"] == 0).sum()), analyse(out, make_plots=False)


def test_f_with_absorbing_barrier_has_no_optical_leakage(tmp_path):
    leak, own, res = run_f(tmp_path, "absorb", surfaces={"slab": "bare", "barrier": "absorber"})
    assert own > 1000 and leak == 0
    m = res["matrix"]
    x = m[(m.from_sipm == 0) & (m.to_sipm == 1) & (m.component == "optical")]
    assert x.n_events.item() == 40 and x.value.item() == 0.0
    # control: without the barrier, light does cross the 4 mm gap, so the zero above means something
    leak_open, _, _ = run_f(tmp_path, "open", barriers=[])
    assert leak_open > 0


# ---- config checks -------------------------------------------------------------------------------------------------

def refused(d, needle):
    with pytest.raises(ConfigError) as e:
        parse_config(d)
    assert needle in str(e.value), str(e.value)


def test_bad_tile_configs_are_refused():
    d = f_dict(); d["slab"] = {"size": [10, 10, 10]}; refused(d, "exactly one of `slab`")
    d = f_dict(); d["segmentation"] = {"nx": 2}; refused(d, "only for a `slab`")
    d = f_dict(); del d["sipm"]["mounts"]; refused(d, "sipm.mounts: required")
    d = f_dict(); d["sipm"]["mounts"] = d["sipm"]["mounts"][:1]; refused(d, "1 entries for 2 SiPM")
    d = f_dict(); d["sipm"]["mounts"][0]["face"] = "top"; refused(d, "not fully on a single pad")
    d = f_dict(); d["pads"][0]["position"] = [-4, 0]; refused(d, "does not fit on the bottom face")
    d = f_dict(); d["pads"][0]["tile"] = 5; refused(d, "there are 2 tile(s)")
    d = f_dict(); d["barriers"][0]["size"][0] = 5; refused(d, "overlapping parts")
    d = f_dict(); d["tiles"].append(copy.deepcopy(d["tiles"][0])); refused(d, "overlapping parts")
    d = f_dict(); d["dividers"] = [{"between": [0, 1]}]; refused(d, "use `barriers`")
    d = f_dict(); d["barriers"][0]["material"] = "nope"; refused(d, "barriers[0].material")


@pytest.mark.parametrize("face", ["top", "bottom", "x-", "x+", "y-", "y+"])
def test_pad_and_sipm_grow_outwards_from_any_face(face):
    d = f_dict()
    d["barriers"] = []
    d["tiles"] = [{"size": [20, 30, 10], "position": [5, -3, 2]}]
    pos = {"x": [-3, 2], "y": [5, 2]}.get(face[0], [5, -3])  # the middle of that face
    d["pads"] = [{"size": [8, 8, 1], "at_sipm": 0}]
    d["sipm"] = {"size": [6, 6, 0.5], "positions": [pos], "mounts": [{"tile": 0, "face": face}]}
    d["coupling"] = {"thickness": 0.1, "index": 1.46, "absorption_length": 1000.0}
    cfg = parse_config(d)  # no overlaps
    tile, pad, coup, sipm = (vols(cfg, k)[0] for k in ("segment", "pad", "coupling", "sipm"))
    axis = {"t": 2, "b": 2, "x": 0, "y": 1}[face[0]]
    sign = 1 if face in ("top", "x+", "y+") else -1
    w = tile["center"][axis] + sign * tile["half"][axis]
    for v, near, far in ((pad, 0, 1), (coup, 1, 1.1), (sipm, 1.1, 1.6)):
        assert sorted([extent(v)[0][axis], extent(v)[1][axis]]) == pytest.approx(sorted([w + sign * near, w + sign * far]))
    parse_config(cfg.model_dump(mode="json"))  # a dumped config reloads


# ---- old configs ----------------------------------------------------------------------------------------------------

def test_old_configs_and_designs_a_to_e_build_unchanged_geometry():
    """tests/golden_geometry.json: hashes of build_geometry output taken from main before checkpoint 19."""
    golden = json.loads((ROOT / "tests" / "golden_geometry.json").read_text())
    assert len(golden) == 10
    for name, digest in golden.items():
        s = json.dumps(build_geometry(load_config(ROOT / name)), sort_keys=True).replace(str(ROOT), "<repo>")
        assert hashlib.sha1(s.encode()).hexdigest() == digest, name


# ---- importer: assemblies and names -----------------------------------------------------------------------------------

def _two_instance_assembly(path, offsets):
    """A STEP assembly with one box product (2 x 3 x 4 mm at the origin) placed several times."""
    gmsh = st._gmsh()
    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.model.occ.addBox(0, 0, 0, 2, 3, 4)
        gmsh.model.occ.synchronize()
        gmsh.write(str(path))
    finally:
        gmsh.finalize()
    text = path.read_text()
    rep = int(re.search(r"#(\d+)\s*=\s*ADVANCED_BREP_SHAPE_REPRESENTATION", text).group(1))
    pdef = int(re.search(r"#(\d+)\s*=\s*PRODUCT_DEFINITION\(", text).group(1))
    ctx = int(re.search(r"#(\d+)\s*=\s*PRODUCT_DEFINITION_CONTEXT", text).group(1))
    pctx = int(re.search(r"#(\d+)\s*=\s*PRODUCT_CONTEXT", text).group(1))
    geo = int(re.findall(r"ADVANCED_BREP_SHAPE_REPRESENTATION\([^;]*?,\s*#(\d+)\)\s*;", text, re.S)[0])
    text = re.sub(r"PRODUCT\(\s*'[^']*',\s*'[^']*'", "PRODUCT('SiPM','SiPM'", text, count=1)
    n = max(int(m) for m in re.findall(r"#(\d+)\s*=", text)) + 1
    out = []

    def add(s):
        nonlocal n
        out.append(f"#{n} = {s};")
        n += 1
        return n - 1

    def axis(p):
        c = add(f"CARTESIAN_POINT('',({p[0]:.1f},{p[1]:.1f},{p[2]:.1f}))")
        z, x = add("DIRECTION('',(0.,0.,1.))"), add("DIRECTION('',(1.,0.,0.))")
        return add(f"AXIS2_PLACEMENT_3D('',#{c},#{z},#{x})")

    prod = add(f"PRODUCT('top','top','',(#{pctx}))")
    form = add(f"PRODUCT_DEFINITION_FORMATION('','',#{prod})")
    top = add(f"PRODUCT_DEFINITION('design','',#{form},#{ctx})")
    pds = add(f"PRODUCT_DEFINITION_SHAPE('','',#{top})")
    origin = axis((0, 0, 0))
    places = [axis(o) for o in offsets]
    items = ",".join(f"#{a}" for a in [origin, *places])
    toprep = add(f"SHAPE_REPRESENTATION('',({items}),#{geo})")
    add(f"SHAPE_DEFINITION_REPRESENTATION(#{pds},#{toprep})")
    for k, a in enumerate(places):
        nauo = add(f"NEXT_ASSEMBLY_USAGE_OCCURRENCE('{k}','SiPM','',#{top},#{pdef},$)")
        shp = add(f"PRODUCT_DEFINITION_SHAPE('','',#{nauo})")
        tr = add(f"ITEM_DEFINED_TRANSFORMATION('','',#{origin},#{a})")
        rel = add(f"( REPRESENTATION_RELATIONSHIP('','',#{rep},#{toprep}) "
                  f"REPRESENTATION_RELATIONSHIP_WITH_TRANSFORMATION(#{tr}) SHAPE_REPRESENTATION_RELATIONSHIP() )")
        add(f"CONTEXT_DEPENDENT_SHAPE_REPRESENTATION(#{rel},#{shp})")
    i = text.rindex("ENDSEC;")
    path.write_text(text[:i] + "\n".join(out) + "\n" + text[i:])
    return path


def test_assembly_instances_are_placed_and_duplicate_names_numbered(tmp_path):
    parts = st.read_step(_two_instance_assembly(tmp_path / "a.step", [(10, 0, 0), (0, 20, 5)]))
    assert [p.name for p in parts] == ["SiPM #1", "SiPM #2"] and {p.base for p in parts} == {"SiPM"}
    assert sorted(p.lo for p in parts) == [pytest.approx((0, 20, 5)), pytest.approx((10, 0, 0))]
    assert [s["role"] for _, s in st.assign_roles(parts)] == ["sipm", "sipm"]
    assert [s["role"] for _, s in st.assign_roles(parts, {"SiPM #2": {"role": "ignore"}})] == ["sipm", "ignore"]
    assert [s["role"] for _, s in st.assign_roles(parts, {"SiPM": {"role": "pad"}})] == ["pad", "pad"]


def test_duplicate_names_warn_on_import(tmp_path, capsys):
    out = st.export_step(load_config(F), tmp_path / "f.step")
    dup = tmp_path / "dup.step"
    dup.write_text(out.read_text().replace("'SiPM 2'", "'SiPM 1'"))
    assert main(["import-step", str(dup), "-o", str(tmp_path / "dup.yaml")]) == 0
    err = capsys.readouterr().err
    assert "2 parts are named 'SiPM 1'" in err and "'SiPM 1 #1' .. 'SiPM 1 #2'" in err


@pytest.mark.parametrize("name,role", [
    ("Walls", "ignore"), ("Bottom", "ignore"), ("Header plastic A", "ignore"), ("Wire A (SiPM A to GPIO34)", "ignore"),
    ("ESP32 PCB", "ignore"), ("Power LED", "ignore"), ("Optical barrier", "barrier"), ("Barrier wall", "barrier"),
    ("Optical Pad 1", "pad"), ("SiPM 1 #2", "sipm"), ("Scintillator 2", "scintillator"), ("Reflective divider 1", "reflector")])
def test_default_roles(name, role):
    assert st.assign_roles([st.Part(name, (0, 0, 0), (1, 1, 1), 1.0, name)])[0][1]["role"] == role


# ---- study, site, GUI -------------------------------------------------------------------------------------------

def test_f_is_listed_and_gets_its_own_beam_grid_and_cosmic_plane():
    files = D.design_files()
    assert list(files) == list("ABCDEF") and D.design_title("F", files["F"]) == "F: two tiles"
    cfg = load_config(F)
    grid = D.beam_grid(cfg)
    assert len(grid) == 24 and sorted({x for x, _ in grid}) == [-42, -26, -14, -6, 6, 14, 26, 42]
    assert D.cosmic_source(cfg)["plane_half_size"] == [67, 40]
    a = load_config(files["A"])
    assert D.beam_grid(a) == [(x, y) for y in D.GRID_Y for x in D.GRID_X]
    assert json.dumps(D.cosmic_source(a)["plane_half_size"]) == "[40, 40]"


def test_site_grid_applies_barrier_presets_to_f():
    from bl4s import site as S

    site = S.load_site_config(ROOT / "configs" / "site.yaml")
    assert "F" in site.designs
    a = S.effective_config(site, "F", "absorber", "grease", "beam")
    p = S.effective_config(site, "F", "ptfe", "grease", "beam")
    assert a["surfaces"]["barrier"] == "absorber" and a["barriers"][0]["material"] == "ptfe" and S.run_key(a) != S.run_key(p)
    assert S._design_info("F", D.design_files()["F"], True)["description"].startswith("Two tiles")


def test_gui_loads_design_f():
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_file(str(ROOT / "bl4s" / "gui" / "app.py"), default_timeout=60).run()
    for choice in ("F: two tiles", "A: shared pad", "F: two tiles"):  # switching back and forth keeps working
        at.selectbox(key="design").select(choice).run()
        assert not at.exception and not at.error, [e.value for e in at.error]
        assert at.success and at.success[0].value == "Settings are valid"
    at.selectbox(key="s_barrier_preset").select("absorber").run()
    assert not at.error and at.success[0].value == "Settings are valid"

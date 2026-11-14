import pytest

from bl4s.config import ConfigError, load_config, parse_config
from conftest import ROOT


@pytest.mark.parametrize("name", ["baseline", "seg2x1"])
def test_example_configs_load(name):
    cfg = load_config(ROOT / "configs" / f"{name}.yaml")
    assert cfg.slab.size == [50, 50, 10]


def refused(d, *needles):
    with pytest.raises(ConfigError) as e:
        parse_config(d)
    for n in needles:
        assert n in str(e.value), str(e.value)


def test_negative_size(baseline_dict):
    baseline_dict["slab"]["size"] = [50, -50, 10]
    refused(baseline_dict, "slab.size", "greater than 0")


def test_sipm_off_pad(baseline_dict):
    baseline_dict["sipm"]["positions"] = [[-6, 0], [4, 0]]
    refused(baseline_dict, "sipm.positions[0]", "sticks out of the pad")


def test_sipms_overlap(baseline_dict):
    baseline_dict["sipm"]["positions"] = [[-1, 0], [1, 0]]
    refused(baseline_dict, "overlapping parts", "SiPM_0", "SiPM_1")


def test_segments_too_narrow(baseline_dict):
    baseline_dict["segmentation"] = {"nx": 2, "ny": 1, "barrier_thickness": 60}
    refused(baseline_dict, "segmentation", "no room")


def test_missing_material_file(baseline_dict):
    baseline_dict["slab"]["material"] = "unobtainium"
    refused(baseline_dict, "slab.material", "unobtainium")


def test_unknown_surface_preset(baseline_dict):
    baseline_dict["surfaces"]["slab"] = "velvet"
    refused(baseline_dict, "surfaces.slab", "velvet")


def test_unknown_field_refused(baseline_dict):
    baseline_dict["slab"]["colour"] = "red"
    refused(baseline_dict, "colour")


def test_missing_config_file(tmp_path):
    with pytest.raises(ConfigError, match="not found"):
        load_config(tmp_path / "nope.yaml")

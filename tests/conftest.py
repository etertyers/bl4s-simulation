import copy
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def baseline_dict():
    return copy.deepcopy(yaml.safe_load((ROOT / "configs" / "baseline.yaml").read_text()))

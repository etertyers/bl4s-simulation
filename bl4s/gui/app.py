"""Streamlit entry point: `python -m bl4s gui`."""
from __future__ import annotations

from pathlib import Path

import streamlit as st
import yaml

from bl4s.config import ConfigError, parse_config
from bl4s.gui.geometry_view import KIND_LABELS, geometry_figure

REPO = Path(__file__).resolve().parents[2]
CONFIG_DIR = REPO / "configs"


def list_configs(config_dir: Path = CONFIG_DIR) -> list[Path]:
    return sorted(config_dir.glob("*.yaml"))


def load_config_file(path: Path):
    """Return (Config, None) or (None, error message). Never raises on bad user input."""
    try:
        return parse_config(yaml.safe_load(Path(path).read_text())), None
    except (ConfigError, ValueError, OSError, yaml.YAMLError) as e:
        return None, str(e)


def main() -> None:
    st.set_page_config(page_title="BL4S scintillator explorer", layout="wide")
    st.title("BL4S scintillator explorer")
    files = list_configs()
    with st.sidebar:
        st.header("Config")
        choice = st.selectbox("Config file", files, format_func=lambda p: p.name) if files else None
        st.header("3D view")
        colour_by = st.radio("Colour by", ["material", "kind"], horizontal=True)
        transparent = st.toggle("Transparent", value=True)
        labels = st.toggle("Labels", value=True)
        shown = st.multiselect("Parts", list(KIND_LABELS), default=list(KIND_LABELS), format_func=KIND_LABELS.get)
    if choice is None:
        st.error(f"No config files found in {CONFIG_DIR}")
        return
    cfg, err = load_config_file(choice)
    if err:
        st.error(f"Invalid config {choice.name}:\n\n{err}")
        return
    try:
        fig = geometry_figure(cfg, opacity=0.35 if transparent else 1.0, colour_by=colour_by, labels=labels, show=set(shown))
    except (ConfigError, ValueError, OSError) as e:
        st.error(f"Cannot build geometry: {e}")
        return
    st.plotly_chart(fig, use_container_width=True)


main()

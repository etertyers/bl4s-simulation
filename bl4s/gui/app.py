"""Streamlit entry point: `python -m bl4s gui`."""
from __future__ import annotations

from pathlib import Path

import plotly.graph_objects as go
import streamlit as st
import yaml

from bl4s.config import ConfigError, load_config
from bl4s.gui import settings as S
from bl4s.gui.events3d import LAYERS, event_figure, stored_events
from bl4s.gui.runmanager import RunManager, check_ready
from bl4s.gui.geometry_view import KIND_LABELS, geometry_figure

CONFIG_DIR = S.CONFIG_DIR
list_configs = S.list_presets


def load_config_file(path: Path):
    """Return (Config, None) or (None, error message). Never raises on bad user input."""
    return S.load_preset(path)


def _init_state(cfg) -> None:
    for k, v in S.state_from_config(cfg).items():
        st.session_state[f"s_{k}"] = v
    if st.session_state["s_pic_events"] == 0:  # store a few trajectories by default so the 3D event display has data
        st.session_state["s_pic_events"] = min(3, cfg.run.events)
    st.session_state["base"] = cfg.model_dump(mode="json")


def _state() -> dict:
    return {k[2:]: v for k, v in st.session_state.items() if k.startswith("s_")}


def _pick_figure(cfg_dict: dict) -> go.Figure:
    sx, sy, _ = cfg_dict["slab"]["size"]
    xs, ys = S.pick_grid((sx, sy), 1.0)
    fig = go.Figure(go.Scatter(x=xs, y=ys, mode="markers", marker=dict(size=4, color="rgba(76,155,232,0.35)"),
                               hovertemplate="x=%{x:.1f} y=%{y:.1f}<extra></extra>"))
    px, py, _ = cfg_dict["pad"]["size"]
    fig.add_shape(type="rect", x0=-sx / 2, x1=sx / 2, y0=-sy / 2, y1=sy / 2, line=dict(color="#4c9be8"))
    fig.add_shape(type="rect", x0=-px / 2, x1=px / 2, y0=-py / 2, y1=py / 2, line=dict(color="#f2b134"))
    for x, y in cfg_dict["sipm"]["positions"]:
        hx, hy = cfg_dict["sipm"]["size"][0] / 2, cfg_dict["sipm"]["size"][1] / 2
        fig.add_shape(type="rect", x0=x - hx, x1=x + hx, y0=y - hy, y1=y + hy, line=dict(color="#d1495b"))
    src = cfg_dict["source"]
    if src["type"] == "beam":
        fig.add_trace(go.Scatter(x=[src["hit"][0]], y=[src["hit"][1]], mode="markers", hoverinfo="skip",
                                 marker=dict(size=12, color="#d1495b", symbol="x")))
    fig.update_layout(height=330, margin=dict(l=0, r=0, t=0, b=0), showlegend=False, dragmode="select",
                      xaxis=dict(title="x (mm)", range=[-sx / 2 - 1, sx / 2 + 1]),
                      yaxis=dict(title="y (mm)", scaleanchor="x", range=[-sy / 2 - 1, sy / 2 + 1]))
    return fig


def _run_controls(cfg, err, name: str) -> None:
    mgr = st.session_state.setdefault("mgr", RunManager())
    st.session_state["mgr_ready"] = check_ready()
    if st.session_state["mgr_ready"]:
        st.warning(st.session_state["mgr_ready"])
    running = mgr.status().state == "running"
    c = st.columns(2)
    if c[0].button("Run simulation", disabled=err is not None or running or bool(st.session_state["mgr_ready"]), type="primary"):
        try:
            mgr.start(cfg, name=name)
            st.session_state["was_running"] = True
            st.rerun()
        except (ConfigError, RuntimeError, OSError, ValueError) as e:
            st.error(f"Could not start the run: {e}")
    if c[1].button("Cancel", disabled=not running):
        mgr.cancel()
        st.rerun()

    def show():
        stt = mgr.status()
        if stt.state == "running":
            st.progress(stt.fraction, text=f"Running {stt.done}/{stt.total} events")
        elif st.session_state.get("was_running"):
            st.session_state["was_running"] = False
            if stt.state == "done":
                st.session_state["last_run"] = str(stt.run_dir)
            st.rerun()
        elif stt.state == "done":
            st.success(f"Finished: {stt.run_dir.name}")
        elif stt.state in ("failed", "cancelled"):
            (st.error if stt.state == "failed" else st.warning)(stt.message)

    st.fragment(show, run_every=1 if running else None)()


def _event_tab() -> None:
    run_dir = st.session_state.get("last_run")
    if not run_dir:
        st.info("Run a simulation to see single events here.")
        return
    try:
        events = stored_events(run_dir)
    except (ConfigError, OSError, ValueError) as e:
        st.warning(f"No trajectories to show for {Path(run_dir).name}: {e}")
        return
    c = st.columns([1, 1, 2])
    ev = c[0].selectbox("Event", events, key="ev_pick")
    cap = c[1].slider("Max photon paths", 0, 2000, 300, 50, key="ev_cap")
    layers = c[2].multiselect("Layers", LAYERS, default=LAYERS, key="ev_layers")
    try:
        st.plotly_chart(event_figure(run_dir, ev, layers=set(layers), max_photons=cap), width="stretch")
    except (ConfigError, OSError, ValueError) as e:
        st.error(str(e))
    st.caption(f"Run: {Path(run_dir).name}")


def main() -> None:
    st.set_page_config(page_title="BL4S scintillator explorer", layout="wide")
    st.title("BL4S scintillator explorer")
    files = S.list_presets()
    if not files:
        st.error(f"No config files found in {CONFIG_DIR}")
        return
    opt = S.options()

    # a click on the tile picture from the previous run sets the hit position before the widgets are built
    pick = S.point_from_selection(st.session_state.get("pick_chart"))
    if pick and pick != st.session_state.get("pick_applied") and "s_hit_x" in st.session_state:
        st.session_state["s_hit_x"], st.session_state["s_hit_y"] = round(pick[0], 3), round(pick[1], 3)
        st.session_state["pick_applied"] = pick

    with st.sidebar:
        st.header("Preset")
        choice = st.selectbox("Load config", files, format_func=lambda p: p.name, key="choice")
        if st.session_state.get("loaded") != str(choice):
            cfg0, err0 = S.load_preset(choice)
            if err0:
                st.error(f"Cannot load {choice.name}:\n\n{err0}")
                return
            _init_state(cfg0)
            st.session_state["loaded"] = str(choice)
        ss = st.session_state
        st.header("Scintillator")
        c = st.columns(3)
        c[0].number_input("x (mm)", key="s_slab_x", min_value=0.0, step=1.0)
        c[1].number_input("y (mm)", key="s_slab_y", min_value=0.0, step=1.0)
        c[2].number_input("z (mm)", key="s_slab_z", min_value=0.0, step=1.0)
        st.selectbox("Material", opt["slab_material"] + [m for m in [ss["s_slab_material"]] if m not in opt["slab_material"]], key="s_slab_material")
        st.header("Segmentation and barrier")
        c = st.columns(2)
        c[0].number_input("Segments in x", key="s_nx", min_value=1, step=1)
        c[1].number_input("Segments in y", key="s_ny", min_value=1, step=1)
        c = st.columns(2)
        c[0].number_input("Barrier thickness (mm)", key="s_barrier_thickness", min_value=0.0, step=0.1)
        c[1].number_input("Air gap per side (mm)", key="s_gap", min_value=0.0, step=0.1)
        st.selectbox("Wrapping / barrier preset", opt["barrier_preset"], key="s_barrier_preset")
        st.header("Coupling and SiPM")
        media = S.coupling_media()
        st.selectbox("Coupling medium", opt["coupling_medium"], key="s_coupling_medium",
                     format_func=lambda m: media[m]["label"] if m in media else "Custom index")
        if ss["s_coupling_medium"] == "custom":
            c = st.columns(2)
            c[0].number_input("Index", key="s_coupling_index", min_value=1.0, step=0.01)
            c[1].number_input("Thickness (mm)", key="s_coupling_thickness", min_value=0.0, step=0.05)
        elif ss["s_coupling_medium"] in media:
            m = media[ss["s_coupling_medium"]]
            st.caption(f"n = {m['index']}, {m['thickness']} mm. {m['source']}")
        st.selectbox("SiPM model", opt["sipm_model"], key="s_sipm_model")
        st.header("Source")
        st.selectbox("Type", opt["source_type"], key="s_source_type")
        t = ss["s_source_type"]
        if t != "sr90":
            st.selectbox("Particle", opt["particle"], key="s_particle")
        if t == "beam":
            st.radio("Energy given as", ["kinetic", "momentum"], key="s_energy_kind", horizontal=True)
            st.number_input("Energy / momentum (MeV)", key="s_energy_MeV", min_value=0.001, step=10.0)
            c = st.columns(2)
            c[0].number_input("Hit x (mm)", key="s_hit_x", step=0.5)
            c[1].number_input("Hit y (mm)", key="s_hit_y", step=0.5)
            c = st.columns(2)
            c[0].number_input("Spot sigma (mm)", key="s_spot_sigma", min_value=0.0, step=0.1)
            c[1].number_input("Divergence (mrad)", key="s_divergence_mrad", min_value=0.0, step=0.5)
        elif t == "cosmic":
            c = st.columns(2)
            c[0].number_input("Emin (MeV)", key="s_energy_min_MeV", min_value=0.0, step=100.0)
            c[1].number_input("Emax (MeV)", key="s_energy_max_MeV", min_value=0.0, step=1000.0)
        else:
            c = st.columns(3)
            c[0].number_input("x", key="s_sr90_x", step=1.0)
            c[1].number_input("y", key="s_sr90_y", step=1.0)
            c[2].number_input("z", key="s_sr90_z", step=1.0)
            st.number_input("Collimator radius (mm)", key="s_collimator_radius", min_value=0.0, step=0.5)
        st.header("Run")
        c = st.columns(2)
        c[0].number_input("Events", key="s_events", min_value=1, step=100)
        c[1].number_input("Seed", key="s_seed", min_value=0, step=1)
        c = st.columns(2)
        c[0].number_input("Events with 3D tracks", key="s_pic_events", min_value=0, max_value=int(ss["s_events"]), step=1)
        c[1].number_input("Photon paths stored per event", key="s_photon_sample", min_value=0, max_value=5000, step=100)
        st.header("3D view")
        colour_by = st.radio("Colour by", ["material", "kind"], horizontal=True)
        transparent = st.toggle("Transparent", value=True)
        labels = st.toggle("Labels", value=True)
        shown = st.multiselect("Parts", list(KIND_LABELS), default=list(KIND_LABELS), format_func=KIND_LABELS.get)

    # live validation: only the checked state ever reaches the schema
    state = _state()
    d = S.build_config_dict(state, st.session_state["base"])
    cfg, err = S.validate(d)
    left, right = st.columns([3, 2])
    with right:
        if err:
            st.error(f"Invalid settings:\n\n{err}")
        else:
            st.success("Settings are valid")
        _run_controls(cfg, err, choice.stem)
        with st.expander("Save as preset"):
            name = st.text_input("Preset name", key="preset_name")
            over = st.checkbox("Overwrite if it exists")
            if st.button("Save preset", disabled=err is not None or not name):
                try:
                    p = S.save_preset(name, cfg, overwrite=over)
                    st.success(f"Saved {p.relative_to(S.REPO)}")
                except (ValueError, FileExistsError, OSError) as e:
                    st.error(str(e))
        if cfg is not None and cfg.source.type == "beam":
            st.caption("Click a point on the tile to set the hit position")
            st.plotly_chart(_pick_figure(d), width="stretch", key="pick_chart", on_select="rerun",
                            selection_mode="points")
    with left:
        tab_geo, tab_ev = st.tabs(["Geometry", "Events"])
        with tab_geo:
            if cfg is not None:
                try:
                    fig = geometry_figure(cfg, opacity=0.35 if transparent else 1.0, colour_by=colour_by, labels=labels, show=set(shown))
                    st.plotly_chart(fig, width="stretch")
                except (ConfigError, ValueError, OSError) as e:
                    st.error(f"Cannot build geometry: {e}")
            else:
                st.info("Fix the settings to see the 3D view.")
        with tab_ev:
            _event_tab()


if __name__ == "__main__":
    main()

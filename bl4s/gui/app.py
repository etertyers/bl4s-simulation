"""Streamlit entry point: `python -m bl4s gui`."""
from __future__ import annotations

from pathlib import Path

import plotly.graph_objects as go
import streamlit as st
import yaml
from streamlit.runtime.scriptrunner import RerunException, StopException

from bl4s.config import ConfigError, load_config
from bl4s.gui import settings as S
from bl4s.gui.events3d import LAYERS, event_figure, stored_events
from bl4s.gui import results as R
from bl4s.gui.export import figure_png
from bl4s.gui.runmanager import RunManager, RunQueue, SweepManager, check_ready
from bl4s.gui.geometry_view import KIND_LABELS, geometry_figure

CONFIG_DIR = S.CONFIG_DIR
NO_DESIGN = "(none)"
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
    if cfg_dict.get("tiles"):  # (x0, x1, y0, y1) of each scintillator body
        rects = [(t["position"][0] - t["size"][0] / 2, t["position"][0] + t["size"][0] / 2,
                  t["position"][1] - t["size"][1] / 2, t["position"][1] + t["size"][1] / 2) for t in cfg_dict["tiles"]]
    else:
        sx, sy = cfg_dict["slab"]["size"][:2]
        rects = [(-sx / 2, sx / 2, -sy / 2, sy / 2)]
    sx = 2 * max(max(-r[0], r[1]) for r in rects)  # the picture and click grid cover all bodies, centred on 0
    sy = 2 * max(max(-r[2], r[3]) for r in rects)
    xs, ys = S.pick_grid((sx, sy), 1.0)
    fig = go.Figure(go.Scatter(x=xs, y=ys, mode="markers", marker=dict(size=4, color="rgba(76,155,232,0.35)"),
                               hovertemplate="x=%{x:.1f} y=%{y:.1f}<extra></extra>"))
    for x0, x1, y0, y1 in rects:
        fig.add_shape(type="rect", x0=x0, x1=x1, y0=y0, y1=y1, line=dict(color="#4c9be8"))
    try:  # pads and dividers as built (a half-edited config may not validate; then only the slab is drawn)
        from bl4s.config import parse_config
        from bl4s.geometry import build_geometry
        for v in build_geometry(parse_config(cfg_dict))["volumes"]:
            if v["kind"] in ("pad", "divider", "barrier"):
                fig.add_shape(type="rect", x0=v["center"][0] - v["half"][0], x1=v["center"][0] + v["half"][0],
                              y0=v["center"][1] - v["half"][1], y1=v["center"][1] + v["half"][1],
                              line=dict(color="#f2b134" if v["kind"] == "pad" else "#636363"))
            elif v["kind"] == "sipm":  # as built: correct for every face
                fig.add_shape(type="rect", x0=v["center"][0] - v["half"][0], x1=v["center"][0] + v["half"][0],
                              y0=v["center"][1] - v["half"][1], y1=v["center"][1] + v["half"][1], line=dict(color="#d1495b"))
    except Exception:
        pass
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
        _show_fig(event_figure(run_dir, ev, layers=set(layers), max_photons=cap), f"event_{ev}", "ev")
    except (ConfigError, OSError, ValueError) as e:
        st.error(str(e))
    st.caption(f"Run: {Path(run_dir).name}")


def _show_fig(fig, name: str, key: str) -> None:
    """Plotly chart plus a button that renders it as a 2x PNG (rendering takes a second, so it is on request)."""
    st.plotly_chart(fig, width="stretch")
    if st.button("Prepare PNG (high resolution)", key=f"png_btn_{key}"):
        try:
            st.session_state[f"png_{key}"] = figure_png(fig)
        except RuntimeError as e:
            st.error(str(e))
    if f"png_{key}" in st.session_state:
        st.download_button("Download PNG", st.session_state[f"png_{key}"], file_name=f"{name}.png", mime="image/png",
                           key=f"png_dl_{key}")


def _run_label(p) -> str:
    return Path(p).name


@st.cache_data(show_spinner="Analysing run...")
def _results(run_dir: str, mtime: float):
    return R.load_results(run_dir)


def _show_results(run_dir) -> dict | None:
    try:
        res = _results(str(run_dir), Path(run_dir, "sim.root").stat().st_mtime)
    except (ConfigError, OSError, ValueError) as e:
        st.error(str(e))
        return None
    n = R.summary_numbers(res)
    c = st.columns(3)
    c[0].metric("Light yield (pe/MeV)", f"{n['pe_per_MeV']:.0f} ± {n['pe_per_MeV_error']:.0f}")
    c[1].metric("Events", n["events"])
    c[2].metric("Trigger fraction", ", ".join(f"{t:.2f}" for t in n["trigger_fraction"]))
    _show_fig(R.matrix_figure(res["matrix"]), "crosstalk_matrix", "mx")
    st.dataframe(R.matrix_table(res["matrix"]), hide_index=True)
    if len(res["matrix"]["from_sipm"].unique()) > 1:
        st.plotly_chart(R.breakdown_figure(res["matrix"]), width="stretch")
    _show_fig(R.pulse_height_figure(res), "pulse_height", "ph")
    return res


def _results_tab() -> None:
    runs = R.list_runs()
    if not runs:
        st.info("No finished runs in out/ yet. Press Run simulation.")
        return
    last = st.session_state.get("last_run")
    idx = next((i for i, r in enumerate(runs) if str(r) == last), 0)
    run_dir = st.selectbox("Run", runs, index=idx, format_func=_run_label, key="res_run")
    # analysing a big run (10k events) takes minutes: only the run just finished here loads by itself
    if str(run_dir) == last or st.session_state.get("res_loaded") == str(run_dir):
        _show_results(run_dir)
    elif st.button("Load results for this run"):
        st.session_state["res_loaded"] = str(run_dir)
        st.rerun()


def _designs_tab() -> None:
    from bl4s.gui import designs as DS

    study = DS.load_study()
    if study is None:
        st.info("The design study has not been run. In a terminal: `python -m bl4s design-study` (about 25 minutes).")
        return
    ranking, runs, images = study
    st.caption("Designs A-F, 1 GeV muon beam on a grid of hit positions and cosmic muons. Crosstalk = pe in the other "
               "SiPM per pe in the hit side's SiPM (mean over the grid, ± statistical error). Ranked by total crosstalk. "
               "Written up in docs/design_study.md.")
    st.dataframe(DS.display_table(ranking, DS.design_titles()), hide_index=True, use_container_width=True)
    for path, caption in images:
        st.image(str(path), caption=caption)


def _compare_tab(cfg, choice) -> None:
    runs = R.list_runs()
    st.subheader("Compare two runs")
    if len(runs) < 2:
        st.info("Need at least two finished runs.")
    else:
        c = st.columns(2)
        ra = c[0].selectbox("A", runs, format_func=_run_label, key="cmp_a")
        rb = c[1].selectbox("B", runs, index=min(1, len(runs) - 1), format_func=_run_label, key="cmp_b")
        key = (str(ra), str(rb))
        if st.button("Compare these runs"):
            st.session_state["cmp_loaded"] = key
        if st.session_state.get("cmp_loaded") != key:
            st.caption("Analysis can take a while for large runs, so it starts on request.")
            ra = None
        try:
            if ra is None:
                raise StopIteration
            a, b = _results(str(ra), Path(ra, "sim.root").stat().st_mtime), _results(str(rb), Path(rb, "sim.root").stat().st_mtime)
            cmp = R.compare_matrices(a["matrix"], b["matrix"])
            ly = R.compare_light_yield(a["summary"], b["summary"])
        except StopIteration:
            pass
        except (ConfigError, OSError, ValueError) as e:
            st.error(str(e))
        else:
            st.plotly_chart(R.compare_figure(cmp, "A", "B"), width="stretch")
            st.caption(f"Light yield A {ly['a']:.0f}, B {ly['b']:.0f} pe/MeV; A - B = {ly['diff']:.0f} ± {ly['diff_error']:.0f}")
            st.dataframe(cmp.round(4), hide_index=True)
    st.subheader("Run two saved configs and compare")
    files = S.list_presets()
    c = st.columns(3)
    ca = c[0].selectbox("Config A", files, format_func=lambda p: p.name, key="cfg_a")
    cb = c[1].selectbox("Config B", files, index=min(1, len(files) - 1), format_func=lambda p: p.name, key="cfg_b")
    q = st.session_state.setdefault("queue", RunQueue())
    if c[2].button("Run A then B", disabled=q.busy or bool(check_ready())):
        loaded = [S.load_preset(p) for p in (ca, cb)]
        bad = [f"{p.name}: {e}" for p, (_, e) in zip((ca, cb), loaded) if e]
        if bad:
            st.error("; ".join(bad))
        else:
            q.submit([(f"A_{ca.stem}", loaded[0][0]), (f"B_{cb.stem}", loaded[1][0])])
            st.rerun()

    def show():
        q.tick()
        if q.busy:
            stt = q.mgr.status()
            st.progress(stt.fraction, text=f"{q.current}: {stt.done}/{stt.total} events")
        elif q.error:
            st.error(q.error)
        elif len(q.finished) == 2:
            st.success("Both runs done: choose them as A and B above.")
            st.session_state["cmp_ready"] = [str(p) for _, p in q.finished]

    st.fragment(show, run_every=1 if q.busy else None)()


def _sweep_tab(cfg, err) -> None:
    labels = list(R.SWEEP_PARAMS) + ["Custom path"]
    c = st.columns(2)
    lab = c[0].selectbox("Parameter", labels, key="sw_param")
    if lab == "Custom path":
        path, example = c[1].text_input("Dotted config path", "coupling.index", key="sw_path"), [1.0, 1.46]
    else:
        path, example = R.SWEEP_PARAMS[lab]
    if path.startswith("coupling.index") and cfg is not None and cfg.coupling.thickness == 0:
        st.warning("The coupling layer is 0 mm thick (none), so its index has no effect. Choose a coupling medium in the "
                   "sidebar first, or sweep 'Coupling thickness' together with it.")
    text = st.text_input("Values (comma separated)", ", ".join(str(v) for v in example), key=f"sw_vals_{path}")
    events = st.number_input("Events per point", 10, 100000, 100, step=50, key="sw_events")
    sm = st.session_state.setdefault("sweepmgr", SweepManager())
    running = sm.status().state == "running"
    c = st.columns(2)
    if c[0].button("Start sweep", disabled=err is not None or running or bool(check_ready())):
        try:
            spec_path, n = R.write_sweep_files(cfg, path, R.parse_values(text), int(events))
            sm.start(spec_path, n)
            st.rerun()
        except (ConfigError, ValueError, RuntimeError, OSError) as e:
            st.error(f"Cannot start the sweep: {e}")
    if c[1].button("Cancel sweep", disabled=not running):
        sm.cancel()
        st.rerun()

    def show():
        stt = sm.status()
        if stt.state == "running":
            st.progress(stt.fraction, text=f"Sweep point {stt.done}/{stt.total}")
        elif stt.state in ("failed", "cancelled"):
            (st.error if stt.state == "failed" else st.warning)(stt.message)
        elif stt.state == "done":
            import pandas as pd

            df = pd.read_csv(stt.run_dir / "sweep.csv")
            _show_fig(R.sweep_figure(df), "sweep", "sw")
            st.dataframe(df[[c for c in df.columns if c.startswith("param:") or c.endswith("_total") or c == "pe_per_MeV"]], hide_index=True)
            st.caption(str(stt.run_dir))
        if stt.state != "running" and st.session_state.get("sw_was_running"):
            st.session_state["sw_was_running"] = False
            st.rerun()
        st.session_state["sw_was_running"] = stt.state == "running"

    st.fragment(show, run_every=1 if running else None)()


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
        ss = st.session_state
        choice = st.selectbox("Load config", files, format_func=lambda p: p.name, key="choice")
        to_load = None
        if ss.get("last_choice") != str(choice):
            ss["last_choice"], ss["design"], ss["last_design"], to_load = str(choice), NO_DESIGN, NO_DESIGN, choice
        designs = S.list_designs()
        design = st.selectbox("Design", [NO_DESIGN] + list(designs), key="design",
                              help="Preset designs A-F (configs/designs/). Loads the design; every control stays editable.")
        if design != ss.get("last_design"):
            ss["last_design"] = design
            if design != NO_DESIGN:
                to_load = designs[design]
        if to_load is not None:
            cfg0, err0 = S.load_preset(to_load)
            if err0:
                st.error(f"Cannot load {Path(to_load).name}:\n\n{err0}")
                return
            _init_state(cfg0)
            ss["loaded"] = str(to_load)
        st.header("Scintillator")
        tiled = ss["base"].get("tiles")
        if tiled:
            sizes = "; ".join(" x ".join(f"{v:g}" for v in t["size"]) for t in tiled)
            n_bar = len(ss["base"].get("barriers") or [])
            st.caption(f"{len(tiled)} separate tiles ({sizes} mm) and {n_bar} barrier box(es). "
                       "Their sizes and positions are set in the YAML file.")
            st.header("Barrier")
        else:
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
        if ss.get("s_sipm_spacing") is not None:
            st.number_input("SiPM spacing, centre to centre (mm)", key="s_sipm_spacing", min_value=0.1, step=0.5)
        if ss.get("s_divider_type") is not None:
            st.selectbox("Divider between pads", ["air", "reflective", "opaque"], key="s_divider_type")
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
        tab_geo, tab_ev, tab_res, tab_cmp, tab_sw, tab_des = st.tabs(
            ["Geometry", "Events", "Results", "Compare A/B", "Sweep", "Designs"])
        with tab_geo:
            if cfg is not None:
                try:
                    fig = geometry_figure(cfg, opacity=0.35 if transparent else 1.0, colour_by=colour_by, labels=labels, show=set(shown))
                    _show_fig(fig, f"geometry_{choice.stem}", "geo")
                except (ConfigError, ValueError, OSError) as e:
                    st.error(f"Cannot build geometry: {e}")
            else:
                st.info("Fix the settings to see the 3D view.")
        with tab_ev:
            _event_tab()
        with tab_res:
            _results_tab()
        with tab_cmp:
            _compare_tab(cfg, choice)
        with tab_sw:
            _sweep_tab(cfg, err)
        with tab_des:
            _designs_tab()


def safe_main() -> None:
    """Run the app; any unexpected error becomes a message instead of a traceback in the page."""
    try:
        main()
    except (RerunException, StopException):
        raise  # Streamlit's own control flow
    except Exception as e:
        st.error(f"Unexpected error: {type(e).__name__}: {e}")
        st.caption("The settings and runs on disk are untouched. Reload the page; if it keeps happening, report the message above.")


if __name__ == "__main__":
    safe_main()

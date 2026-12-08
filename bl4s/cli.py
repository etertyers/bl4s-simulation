import argparse
import sys

from bl4s.config import ConfigError

_STUBS = {}


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="bl4s", description="BL4S scintillator crosstalk simulation")
    sub = p.add_subparsers(dest="command", required=True)
    r = sub.add_parser("run", help="Validate a config and run one simulation")
    r.add_argument("target", help="config file")
    r.add_argument("--geometry-only", action="store_true", help="build geometry and run the overlap check only")
    a = sub.add_parser("analyse", help="Analyse a run directory: crosstalk matrix, light yield, pulse heights")
    a.add_argument("target", help="run directory (out/<run_id>)")
    a.add_argument("--seed", type=int, default=1, help="seed of the SiPM response model (default 1)")
    a.add_argument("--no-plots", action="store_true")
    w = sub.add_parser("sweep", help="Run a parameter sweep: one run + analysis per point, sweep.csv and plots")
    w.add_argument("target", help="sweep file (configs/sweeps/<name>.yaml)")
    w.add_argument("--no-plots", action="store_true")
    pc = sub.add_parser("pictures", help="Render stored event trajectories as 3D PNGs")
    pc.add_argument("target", help="run directory (out/<run_id>)")
    pc.add_argument("--events", type=int, nargs="*", help="event ids to draw (default: all stored)")
    pc.add_argument("--max-photons", type=int, default=300)
    ist = sub.add_parser("import-step", help="Generate a config from a STEP file (Onshape export; parts mapped to roles by name)")
    ist.add_argument("target", help="STEP file, e.g. cad/Scintillator_Pad_SiPM.step")
    ist.add_argument("--mapping", help="YAML mapping part names to roles (see docs/onshape_export.md)")
    ist.add_argument("--include-case", action="store_true",
                     help="also import the casing parts Walls and Bottom as passive PLA meshes (STL in cad/stl/<name>/)")
    ist.add_argument("-o", "--output", help="config to write (default configs/<step name>.yaml)")
    ist.add_argument("--force", action="store_true", help="overwrite an existing output file")
    est = sub.add_parser("export-step", help="Write a config's parts as a STEP file to import into Onshape")
    est.add_argument("target", help="config file")
    est.add_argument("-o", "--output", help="STEP file to write (default cad/<config name>.step)")
    est.add_argument("--force", action="store_true", help="overwrite an existing output file")
    efs = sub.add_parser("export-featurescript", help="Write a config as an Onshape FeatureScript feature (paste into a Feature Studio)")
    efs.add_argument("target", help="config file")
    efs.add_argument("-o", "--output", help="FeatureScript file to write (default cad/<config name>.fs)")
    efs.add_argument("--force", action="store_true", help="overwrite an existing output file")
    ds = sub.add_parser("design-study", help="Run designs A-F (beam grid + cosmic muons) and write the ranking and plots")
    ds.add_argument("--beam-events", type=int, default=150, help="events per grid position (default 150)")
    ds.add_argument("--cosmic-events", type=int, default=3000, help="cosmic events per design (default 3000)")
    ds.add_argument("--analyse-only", action="store_true", help="rebuild ranking and plots from docs/plots/designs/runs.csv")
    bs = sub.add_parser("build-site", help="Build the static showcase site (precomputed grid) for Cloudflare Pages")
    bs.add_argument("target", help="site config (configs/site.yaml)")
    bs.add_argument("-o", "--output", help="output directory (default site/)")
    bs.add_argument("--dry-run", action="store_true", help="print the combinations and the runtime estimate, run nothing")
    bs.add_argument("--force", action="store_true", help="ignore cached runs and simulate everything again")
    g = sub.add_parser("gui", help="Open the interactive browser app")
    g.add_argument("--port", type=int, default=8501)
    g.add_argument("--headless", action="store_true", help="do not open a browser window")
    for name, (help_, _cp) in _STUBS.items():
        s = sub.add_parser(name, help=help_)
        s.add_argument("target", help="config file or run directory")
    return p


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    if args.command in _STUBS:
        print(f"bl4s {args.command}: not implemented until checkpoint {_STUBS[args.command][1]}", file=sys.stderr)
        return 1
    if args.command == "gui":
        from bl4s.gui.launch import launch

        return launch(port=args.port, headless=args.headless)
    try:
        if args.command == "analyse":
            from bl4s.analysis import analyse, format_table

            res = analyse(args.target, seed=args.seed, make_plots=not args.no_plots)
            s = res["summary"]
            print(format_table(res["matrix"]))
            print(f"light yield: {s['pe_per_MeV']:.1f} +- {s['pe_per_MeV_error']:.1f} pe/MeV over {s['n_events']} events; "
                  f"trigger fraction per SiPM: {', '.join(f'{t:.2f}' for t in s['trigger_fraction'])}")
            print(f"written: {args.target}/analysis/crosstalk.csv, summary.csv, per_event.csv")
            return 0
        if args.command in ("import-step", "export-step"):
            from pathlib import Path

            from bl4s import step as st
            from bl4s.config import REPO, load_config

            src = Path(args.target)
            if args.command == "import-step":
                out = Path(args.output) if args.output else REPO / "configs" / (src.stem.lower() + ".yaml")
            else:
                out = Path(args.output) if args.output else REPO / "cad" / (src.stem + ".step")
            if out.exists() and not args.force:
                raise ConfigError(f"{out} already exists (use --force to overwrite)")
            if args.command == "import-step":
                cfg, rep = st.import_step(src, args.mapping, include_case=args.include_case,
                                          stl_dir=REPO / "cad" / "stl" / out.stem)
                st.write_config_yaml(cfg, out, f"# Imported from {src.name} by `bl4s import-step`. Units: mm, MeV.\n"
                                               f"# Frame shifted by {rep['shift_mm']} mm so the scintillator is centred with its top at z = 0.\n"
                                               f"# Parts: { {k: v for k, v in rep['parts'].items() if v != 'ignore'} }\n"
                                               + (f"# Ignored: {', '.join(rep['ignored'])}\n" if rep["ignored"] else "")
                                               + "".join(f"# Warning: {w}\n" for w in rep["warnings"])
                                               + "# Materials, surfaces, source and run are defaults: edit them.\n")
                for w in rep["warnings"]:
                    print(f"warning: {w}", file=sys.stderr)
                roles = {k: v for k, v in rep["parts"].items() if v != "ignore"}
                print(f"{out}: roles {roles}, frame shift {rep['shift_mm']} mm")
                if rep["ignored"]:
                    print(f"ignored {len(rep['ignored'])} part(s): {', '.join(rep['ignored'])}")
            else:
                print(st.export_step(load_config(src), out))
            return 0
        if args.command == "export-featurescript":
            from pathlib import Path

            from bl4s import featurescript as fs
            from bl4s.config import REPO, load_config

            src = Path(args.target)
            out = Path(args.output) if args.output else REPO / "cad" / (src.stem + ".fs")
            if out.exists() and not args.force:
                raise ConfigError(f"{out} already exists (use --force to overwrite)")
            print(fs.export_featurescript(load_config(src), src.stem, out))
            return 0
        if args.command == "design-study":
            import pandas as pd

            from bl4s import design_study as D

            runs = pd.read_csv(D.OUT_DIR / "runs.csv") if args.analyse_only else D.run_study(args.beam_events, args.cosmic_events)
            rk = D.save_ranking(runs)
            D.make_plots(runs, rk)
            print(rk[["rank", "design", "X_optical", "X_particle", "X_sipm", "X_total", "pe_per_MeV", "uniformity"]].round(3).to_string(index=False))
            return 0
        if args.command == "build-site":
            from bl4s.site import build_site

            build_site(args.target, out_dir=args.output, force=args.force, dry_run=args.dry_run)
            return 0
        if args.command == "pictures":
            from pathlib import Path

            from bl4s.pictures import load_tracks, render_event

            ids = args.events or sorted(set(load_tracks(args.target)["event_id"].tolist()))
            pdir = Path(args.target) / "plots"
            pdir.mkdir(exist_ok=True)
            for e in ids:
                out = pdir / f"event_{e}.png"
                c = render_event(args.target, e, out, max_photons=args.max_photons)
                print(f"{out}: {c['charged']} charged tracks, {sum(v for k, v in c.items() if k != 'charged')} photons")
            return 0
        if args.command == "sweep":
            from bl4s.sweep import run_sweep

            out = run_sweep(args.target, make_plots=not args.no_plots)
            print(out)
            return 0
        from bl4s.runner import run

        out = run(args.target, geometry_only=args.geometry_only)
    except (ConfigError, RuntimeError) as e:
        print(f"bl4s {args.command}: {e}", file=sys.stderr)
        return 1
    print(out)
    return 0

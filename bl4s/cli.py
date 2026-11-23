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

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
    for name, (help_, _cp) in _STUBS.items():
        s = sub.add_parser(name, help=help_)
        s.add_argument("target", help="config file or run directory")
    return p


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    if args.command in _STUBS:
        print(f"bl4s {args.command}: not implemented until checkpoint {_STUBS[args.command][1]}", file=sys.stderr)
        return 1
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

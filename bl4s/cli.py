import argparse
import sys

from bl4s.config import ConfigError

_STUBS = {
    "sweep": ("Run a parameter sweep", 6),
    "analyse": ("Analyse a run directory", 5),
}


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="bl4s", description="BL4S scintillator crosstalk simulation")
    sub = p.add_subparsers(dest="command", required=True)
    r = sub.add_parser("run", help="Validate a config and run one simulation")
    r.add_argument("target", help="config file")
    r.add_argument("--geometry-only", action="store_true", help="build geometry and run the overlap check only")
    for name, (help_, _cp) in _STUBS.items():
        s = sub.add_parser(name, help=help_)
        s.add_argument("target", help="config file or run directory")
    return p


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    if args.command in _STUBS:
        print(f"bl4s {args.command}: not implemented until checkpoint {_STUBS[args.command][1]}", file=sys.stderr)
        return 1
    from bl4s.runner import run

    try:
        out = run(args.target, geometry_only=args.geometry_only)
    except (ConfigError, RuntimeError) as e:
        print(f"bl4s run: {e}", file=sys.stderr)
        return 1
    print(out)
    return 0

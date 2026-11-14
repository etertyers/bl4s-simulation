import argparse
import sys

_COMMANDS = {
    "run": ("Validate a config and run one simulation", 2),
    "sweep": ("Run a parameter sweep", 6),
    "analyse": ("Analyse a run directory", 5),
}


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="bl4s", description="BL4S scintillator crosstalk simulation")
    sub = p.add_subparsers(dest="command", required=True)
    for name, (help_, _cp) in _COMMANDS.items():
        s = sub.add_parser(name, help=help_)
        s.add_argument("target", help="config file or run directory")
    return p


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    cp = _COMMANDS[args.command][1]
    print(f"bl4s {args.command}: not implemented until checkpoint {cp}", file=sys.stderr)
    return 1

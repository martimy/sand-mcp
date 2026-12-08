"""Command line:  python -m sand run CONFIG.yaml [-o OUT.json] | list | describe ALGORITHM"""
import argparse
import json
import sys
from pathlib import Path

from . import registry
from .config import load_config, run_file


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m sand")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="run a YAML configuration")
    r.add_argument("config")
    r.add_argument("-o", "--output", help="write the solution JSON here instead of the configured path")
    sub.add_parser("list", help="list available algorithms")
    d = sub.add_parser("describe", help="show an algorithm's params and slot choices as JSON")
    d.add_argument("algorithm")
    args = ap.parse_args(argv)

    try:
        if args.cmd == "list":
            print("\n".join(registry.list_algorithms()))
        elif args.cmd == "describe":
            if args.algorithm not in registry.list_algorithms():
                raise registry.ConfigError(f"unknown algorithm {args.algorithm!r}; "
                                           f"available: {registry.list_algorithms()}")
            print(json.dumps(registry.describe(args.algorithm), indent=2))
        else:
            cfg, base = load_config(args.config)
            sol = run_file(args.config, write=True, out=args.output)
            dest = Path(args.output) if args.output else base / cfg.output.path
            print(f"algorithm : {sol.algorithm}  (slots: {sol.slots_used})")
            print(f"total cost: {sol.total_cost:.2f}   links: {len(sol.links)}")
            for k, v in sol.metrics.items():
                print(f"  {k:<22}{v:.2f}")
            print(f"written to {dest}")
    except (ValueError, FileNotFoundError) as e:  # ConfigError and pydantic errors are ValueErrors
        print(f"error: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())

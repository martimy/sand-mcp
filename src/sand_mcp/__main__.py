"""Command line:  python -m sand_mcp run CONFIG.yaml [-o OUT.json] | list | describe NAME | serve"""
import argparse
import json
import sys
from pathlib import Path

from . import __version__, registry
from .config import load_config, run_file


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="sand-mcp")
    ap.add_argument("--version", action="version", version=f"sand-mcp {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="run a YAML configuration")
    r.add_argument("config")
    r.add_argument("-o", "--output", help="write the solution JSON here instead of the configured path")
    sub.add_parser("list", help="list algorithms and the slot methods they can use")
    d = sub.add_parser("describe", help="show parameters and choices as JSON Schema")
    d.add_argument("algorithm", metavar="NAME",
                   help="an algorithm, or KIND/METHOD for a slot method (for example cmst/sharma)")
    sv = sub.add_parser("serve", help="run the MCP server (stdio by default)")
    sv.add_argument("--transport", choices=["stdio", "streamable-http"], default="stdio")
    sv.add_argument("--host", default="127.0.0.1", help="streamable-http only")
    sv.add_argument("--port", type=int, default=8000, help="streamable-http only")
    args = ap.parse_args(argv)

    try:
        if args.cmd == "serve":
            from .server import serve  # imported here so other commands start fast

            serve(args.transport, args.host, args.port)
        elif args.cmd == "list":
            descs = registry.algorithm_descriptions()
            width = max(map(len, descs))
            print("algorithms (use as `algorithm:` in a config):")
            for name, text in descs.items():
                print(f"  {name:<{width}}  {text}")
            users = registry.slot_users()
            print("\nslot methods (chosen under `slots:` of the algorithm that uses them):")
            for kind, methods in registry.list_slot_methods().items():
                where = ", ".join(users.get(kind, [])) or "no algorithm yet"
                print(f"  {kind}: {', '.join(methods)}   [{where}]")
            print("\nsand-mcp describe NAME            parameters of an algorithm")
            print("sand-mcp describe KIND/METHOD     parameters of a slot method, e.g. cmst/sharma")
        elif args.cmd == "describe":
            if "/" in args.algorithm:
                kind, method = args.algorithm.split("/", 1)
                data = registry.describe_slot(kind, method)
            elif args.algorithm in registry.list_algorithms():
                data = registry.describe(args.algorithm)
            else:
                raise registry.ConfigError(f"unknown algorithm {args.algorithm!r}; "
                                           f"available: {registry.list_algorithms()}")
            print(json.dumps(data, indent=2))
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

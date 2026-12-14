"""Compare the capacitated-tree algorithms on one problem:  python examples/compare_cmst.py [CONFIG.yaml]

Runs every `cmst` method through centralized_tree on the problem and parameters in the config
(default: examples/centralized.yaml) and prints one row per method.
"""
import sys
from pathlib import Path

import sand_mcp  # noqa: F401  (registers algorithms)
from sand_mcp import registry
from sand_mcp.config import load_config

METHODS = [
    ("greedy", {}),
    ("esau_williams", {}),
    ("unified", {"vfunction": "kruskal"}),
    ("sharma", {}),
    ("prim", {}),
    ("martin", {}),
    ("vam", {}),
    ("hybrid", {"center_factor": 2.0}),
    ("sharma", {"direction": "both", "iterate_starts": True}),
]


def main(path):
    cfg, base = load_config(path)
    problem = cfg.problem.build(base)
    print(f"{'method':<15}{"options":<50}{'cost':>8}{'saving':>8}{'branches':>9}{'max load':>9}")
    for method, params in METHODS:
        sol = registry.resolve(cfg.algorithm, cfg.params, {"tree": {"method": method, "params": params}}).run(problem)
        m = sol.metrics
        print(f"{method:<15}{str(params or ''):<50}{sol.total_cost:>8.1f}{m['saving_pct']:>7.1f}%"
              f"{m['branches']:>9.0f}{m['max_branch_load']:>9.0f}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).with_name("centralized.yaml"))

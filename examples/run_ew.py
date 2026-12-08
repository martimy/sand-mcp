"""Run the Esau-Williams example:  python examples/run_ew.py [examples/ew_example.yaml]"""
import sys
from pathlib import Path

import networkx as nx
import yaml

sys.path.insert(0, str(Path(__file__).parent.parent))
import sand  # noqa: F401,E402  (registers algorithms)
from sand import registry  # noqa: E402
from sand.config import ProblemSpec  # noqa: E402


def branches(problem, tree, center):
    g = nx.Graph(tree)
    g.remove_node(center)
    return sorted((sorted(c) for c in nx.connected_components(g)), key=lambda c: c[0])


def cost(problem, edges):
    return sum(problem.distance(a, b) for a, b in edges)


def solve(problem, slot_cfg, capacity=None):
    params = dict(slot_cfg.get("params", {}))
    if capacity is not None:
        params["capacity"] = capacity
    slot = registry.bind_slot(slot_cfg["kind"], slot_cfg["method"], params)
    return slot(problem), slot.params


def plot(problem, tree, center, path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(6, 6))
    colors = plt.cm.tab10.colors
    for k, br in enumerate(branches(problem, tree, center)):
        for a, b in tree:
            if a in br or b in br:
                pa, pb = problem.index[a], problem.index[b]
                ax.plot([pa.x, pb.x], [pa.y, pb.y], color=colors[k % 10], lw=2, zorder=1)
        for n in br:
            nd = problem.index[n]
            ax.scatter(nd.x, nd.y, s=60 + 40 * nd.weight, color=colors[k % 10], zorder=2)
            ax.annotate(f"{n} (w={nd.weight:g})", (nd.x, nd.y), textcoords="offset points", xytext=(6, 6), fontsize=8)
    c = problem.index[center]
    ax.scatter(c.x, c.y, marker="s", s=140, color="black", zorder=3)
    ax.set_aspect("equal"); ax.set_title("Esau-Williams tree (square = center)")
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=130, bbox_inches="tight")


def main(cfg_path):
    cfg_path = Path(cfg_path)
    cfg = yaml.safe_load(cfg_path.read_text())
    problem = ProblemSpec.model_validate(cfg["problem"]).build(cfg_path.parent)
    center = cfg["slot"]["params"]["center"]
    star = sum(problem.distance(center, n.id) for n in problem.nodes if n.id != center)

    rows = []
    print(f"star cost: {star:.1f}\n")
    print(f"{'capacity':>9} {'branches':>9} {'max load':>9} {'cost':>8} {'saving':>7}")
    for cap in cfg.get("compare_capacities", []):
        tree, _ = solve(problem, cfg["slot"], cap)
        brs = branches(problem, tree, center)
        load = max(sum(problem.index[n].weight for n in b) for b in brs)
        c = cost(problem, tree)
        rows.append((cap, len(brs), load, c))
        print(f"{cap:>9g} {len(brs):>9} {load:>9g} {c:>8.1f} {100 * (1 - c / star):>6.1f}%")

    tree, params = solve(problem, cfg["slot"])
    print(f"\nconfigured run (capacity {params.capacity:g}):")
    for b in branches(problem, tree, center):
        print(f"  branch {b}  load {sum(problem.index[n].weight for n in b):g}")
    if cfg.get("plot"):
        try:
            plot(problem, tree, center, cfg_path.parent / cfg["plot"])
            print(f"plot written to {cfg_path.parent / cfg['plot']}")
        except ImportError:
            print("matplotlib not installed; skipping plot")
    return tree, rows


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).with_name("ew_example.yaml"))

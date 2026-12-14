"""5.1.5: the V-function family (Prim, Martin, VAM, weight-based, hybrids), 5.1.7 bin packing, and Example 5.6."""
import random
import statistics

import networkx as nx
import pytest

from sand_mcp import registry
from sand_mcp.assignment import OptimalParams, _instance, _shortest_path, compressed_graph
from sand_mcp.binpack import PackParams, best_fit, first_fit, worst_fit
from sand_mcp.ch5 import CmstParams, EsauWilliamsParams, UnifiedParams, esau_williams, greedy, unified
from sand_mcp.config import run_file
from sand_mcp.models import Node, PairCost, Problem
from sand_mcp.variants import HybridParams, WeightParams, hybrid, martin, prim, vam, weight
from pathlib import Path

EX = Path(__file__).parent.parent / "examples"


def random_problem(rng, n, weights=(1, 3)):
    return Problem(nodes=[Node(id="O", x=50, y=50)] + [
        Node(id=f"n{k}", x=rng.uniform(0, 100), y=rng.uniform(0, 100), weight=rng.randint(*weights)) for k in range(n)])


def cp(cap):
    return CmstParams(center="O", capacity=cap)


def check_tree(p, edges, cap):
    g = nx.Graph(edges)
    assert g.number_of_nodes() == len(p.nodes) and nx.is_tree(g)
    g.remove_node("O")
    for comp in nx.connected_components(g):
        assert sum(p.index[n].weight for n in comp) <= cap + 1e-9


def total(p, edges):
    return sum(p.distance(a, b) for a, b in edges)


ALL = {
    "hybrid": lambda p, c: hybrid(p, params=HybridParams(center="O", capacity=c)),
    "hybrid_2x": lambda p, c: hybrid(p, params=HybridParams(center="O", capacity=c, center_factor=2, weight_factor=0.5)),
    "weight": lambda p, c: weight(p, params=WeightParams(center="O", capacity=c, scale=5)),
    "prim": lambda p, c: prim(p, params=cp(c)),
    "martin": lambda p, c: martin(p, params=cp(c)),
    "vam": lambda p, c: vam(p, params=cp(c)),
}


@pytest.mark.parametrize("name", ALL)
def test_every_variant_gives_a_valid_capacitated_tree(name):
    rng = random.Random(31)
    for _ in range(30):
        p = random_problem(rng, rng.randint(3, 18))
        cap = rng.choice([3, 5, 8, 1000])
        check_tree(p, ALL[name](p, cap), cap)


def test_the_exhaustive_engine_reproduces_the_heap_versions():
    rng = random.Random(3)
    for _ in range(150):
        p = random_problem(rng, rng.randint(3, 16))
        cap = rng.choice([3, 5, 8, 1000])
        assert hybrid(p, params=HybridParams(center="O", capacity=cap)) == unified(p, params=UnifiedParams(center="O", capacity=cap))
        assert hybrid(p, params=HybridParams(center="O", capacity=cap, center_factor=0)) == greedy(p, params=cp(cap))


def reference_prim(p, cap):
    """Constrained Prim from the center, written directly from its description."""
    ids = [n.id for n in p.nodes if n.id != "O"]
    order = {n: i for i, n in enumerate(["O"] + ids)}
    line = {}                                  # node -> index of its line
    load = {}
    tree = []
    while len(line) < len(ids):
        best = None
        for u in ["O"] + [n for n in ids if n in line]:
            for v in ids:
                if v in line:
                    continue
                room = p.index[v].weight + (0 if u == "O" else load[line[u]]) <= cap + 1e-9
                if room:
                    key = (p.distance(u, v), order[u], order[v])
                    if best is None or key < best:
                        best = key
        _, ou, ov = best
        u, v = (["O"] + ids)[ou], (["O"] + ids)[ov]
        if u == "O":
            line[v] = len(load)
            load[line[v]] = p.index[v].weight
        else:
            line[v] = line[u]
            load[line[u]] += p.index[v].weight
        tree.append(tuple(sorted((u, v))))
    return sorted(tree)


def reference_martin(p, cap):
    ids = [n.id for n in p.nodes if n.id != "O"]
    order = {n: i for i, n in enumerate(["O"] + ids)}
    left = list(ids)
    tree = []
    while left:
        root = max(left, key=lambda n: (p.distance(n, "O"), -order[n]))            # the farthest node left starts a line
        line, load = [root], p.index[root].weight
        left.remove(root)
        while True:
            best = None
            for u in line:
                for v in ["O"] + left:
                    if v != "O" and load + p.index[v].weight > cap + 1e-9:
                        continue
                    key = (p.distance(u, v), order[u], order[v])
                    if best is None or key < best:
                        best = key
            _, ou, ov = best
            u, v = (["O"] + ids)[ou], (["O"] + ids)[ov]
            tree.append(tuple(sorted((u, v))))
            if v == "O":
                break                                                              # the line attached to the center
            line.append(v)
            load += p.index[v].weight
            left.remove(v)
    return sorted(tree)


def test_prim_and_martin_equal_independent_implementations():
    rng = random.Random(8)
    for _ in range(120):
        p = random_problem(rng, rng.randint(3, 16))
        cap = rng.choice([3, 4, 6, 1000])
        assert prim(p, params=cp(cap)) == reference_prim(p, cap)
        assert martin(p, params=cp(cap)) == reference_martin(p, cap)


def test_the_books_claims_about_the_methods_hold_on_average():
    rng = random.Random(11)
    rel = {k: [] for k in ("prim", "martin", "vam", "greedy")}
    for _ in range(80):
        p = random_problem(rng, rng.randint(15, 30), weights=(1, 1))
        cap = rng.choice([4, 6, 8])
        ew = total(p, esau_williams(p, params=EsauWilliamsParams(center="O", capacity=cap)))
        for k, fn in (("prim", lambda: prim(p, params=cp(cap))), ("martin", lambda: martin(p, params=cp(cap))),
                      ("vam", lambda: vam(p, params=cp(cap))), ("greedy", lambda: greedy(p, params=cp(cap)))):
            rel[k].append(total(p, fn()) / ew - 1)
    mean = {k: statistics.mean(v) for k, v in rel.items()}
    assert all(m > 0 for m in mean.values())                       # Esau-Williams is better than each on average
    assert mean["prim"] > mean["martin"] and mean["prim"] > mean["greedy"]          # Prim is the weakest


def test_figure_5_1_with_the_variants():
    p = Problem(nodes=[Node(id=str(i), weight=0 if i == 0 else 1) for i in range(6)], distance_metric="explicit",
                link_costs=[PairCost(a=a, b=b, cost=c) for (a, b), c in {
                    ("0", "1"): 7, ("0", "2"): 8, ("0", "3"): 11, ("0", "4"): 14, ("0", "5"): 17, ("1", "2"): 6,
                    ("1", "3"): 5, ("1", "4"): 10, ("1", "5"): 12, ("2", "3"): 10, ("2", "4"): 7, ("2", "5"): 14,
                    ("3", "4"): 8, ("3", "5"): 8, ("4", "5"): 9}.items()])
    got = {name: total(p, fn(p, params=cls(center="0", capacity=3))) for name, fn, cls in [
        ("prim", prim, CmstParams), ("martin", martin, CmstParams), ("vam", vam, CmstParams)]}
    got["weight"] = total(p, weight(p, params=WeightParams(center="0", capacity=3)))
    got["hybrid2"] = total(p, hybrid(p, params=HybridParams(center="0", capacity=3, center_factor=2)))
    # the book gives no numbers for these (exercise 5.1); this pins what this implementation produces
    assert got == {"prim": 41, "martin": 35, "vam": 41, "weight": 41, "hybrid2": 35}


def test_variants_respect_partial_cost_tables():
    rng = random.Random(6)
    for _ in range(25):
        n = rng.randint(5, 9)
        ids = [f"n{i}" for i in range(n)]
        pts = {i: (rng.uniform(0, 100), rng.uniform(0, 100)) for i in ids}
        pairs = {tuple(sorted((a, b))) for a in ids for b in ids if a < b and rng.random() < 0.6}
        pairs |= {tuple(sorted((ids[i], ids[(i + 1) % n]))) for i in range(n)}
        p = Problem(nodes=[Node(id=i, x=pts[i][0], y=pts[i][1], weight=1) for i in ids], distance_metric="explicit",
                    link_costs=[PairCost(a=a, b=b, cost=((pts[a][0] - pts[b][0]) ** 2 + (pts[a][1] - pts[b][1]) ** 2) ** 0.5)
                                for a, b in pairs])
        for fn in (lambda: hybrid(p, params=HybridParams(center=ids[0], capacity=6)),
                   lambda: vam(p, params=cp_(ids[0])), lambda: prim(p, params=cp_(ids[0])), lambda: martin(p, params=cp_(ids[0]))):
            try:
                tree = fn()
            except ValueError as e:
                assert "could not connect" in str(e)
                continue
            assert all(tuple(sorted(e)) in pairs for e in tree) and len(tree) == n - 1


def cp_(center):
    return CmstParams(center=center, capacity=6)


def test_variants_are_selectable_in_centralized_tree():
    cfg_p = {"center": "O", "capacity": 5}
    assert {"hybrid", "weight", "prim", "martin", "vam"} <= set(registry.list_slot_methods()["cmst"])
    d = registry.describe_slot("cmst", "hybrid")
    assert {"center_factor", "weight_factor"} <= set(d["params_schema"]["properties"])
    plan = registry.resolve("centralized_tree", cfg_p, {"tree": {"method": "hybrid", "params": {"center_factor": 2}}})
    assert plan.slots["tree"].params.center_factor == 2 and plan.slots["tree"].params.capacity == 5


# ------------------------------------------------------------------- 5.1.7 bin packing ----
def bins_of(p, fn, cap=20, **kw):
    return [[int(p.index[t].weight) for t in b] for b in fn(p, params=PackParams(capacity=cap, **kw))]


@pytest.fixture
def example_5_4():
    return Problem(nodes=[Node(id=f"t{i}", weight=s) for i, s in enumerate([7, 2, 6, 5, 2, 6, 9, 3])],
                   distance_metric="explicit")


def test_example_5_4_table_5_1(example_5_4):
    # terminals of weights 7 2 6 5 2 6 9 3 on lines of capacity 20: the book's Table 5.1
    assert bins_of(example_5_4, first_fit) == [[9, 7, 3], [6, 6, 5, 2], [2]]
    assert bins_of(example_5_4, best_fit) == [[9, 7, 2, 2], [6, 6, 5, 3]]
    assert bins_of(example_5_4, worst_fit) == [[9, 7, 3], [6, 6, 5, 2], [2]]
    assert bins_of(example_5_4, first_fit, decreasing=False) == [[7, 2, 6, 5], [2, 6, 9, 3]]   # in node order


def test_bin_packing_properties_and_errors(example_5_4):
    rng = random.Random(2)
    for _ in range(80):
        sizes = [rng.randint(1, 10) for _ in range(rng.randint(3, 25))]
        p = Problem(nodes=[Node(id=f"t{i}", weight=s) for i, s in enumerate(sizes)], distance_metric="explicit")
        for fn in (first_fit, best_fit, worst_fit):
            bins = fn(p, params=PackParams(capacity=10))
            assert sorted(t for b in bins for t in b) == sorted(f"t{i}" for i in range(len(sizes)))
            assert all(sum(p.index[t].weight for t in b) <= 10 for b in bins)
            assert len(bins) >= -(-sum(sizes) // 10)                                    # never below the lower bound
            assert len(bins) <= 1.7 * -(-sum(sizes) // 10) + 1                          # first-fit-decreasing guarantee, loosely
    with pytest.raises(ValueError, match="larger than the bin"):
        first_fit(example_5_4, params=PackParams(capacity=8))
    with pytest.raises(ValueError, match="edges"):
        first_fit(example_5_4, [("t0", "t1")], params=PackParams(capacity=20))
    with pytest.raises(ValueError, match="no terminals"):
        first_fit(Problem(nodes=[Node(id="a", terminal=False), Node(id="b", terminal=False)], distance_metric="explicit"),
                  params=PackParams(capacity=5))


def test_bin_packing_algorithm(example_5_4):
    plan = registry.resolve("bin_packing", {"capacity": 20, "line_cost": 100}, {"packing": {"method": "best_fit"}})
    s = plan.run(example_5_4)
    assert s.total_cost == 200 and s.metrics["lines"] == 2 and s.metrics["lower_bound"] == 2
    assert s.metrics["average_fill"] == 1.0 and set(s.assignment.values()) == {"line1", "line2"} and s.slots_used == {"packing": "best_fit"}
    assert registry.resolve("bin_packing", {"capacity": 20}).slots["packing"].params.capacity == 20


# ------------------------------------------------------- Example 5.6, completed on page 219 ----
def test_example_5_6_step_by_step():
    C = {"a": (6, 3, 8), "b": (2, 9, 4), "c": (3, 1, 4), "d": (2, 5, 9), "e": (1, 6, 3), "f": (2, 7, 9)}
    p = Problem(nodes=[Node(id=t, weight=1) for t in C] + [Node(id=c, terminal=False, site_capacity=2) for c in "GHI"],
                link_costs=[PairCost(a=t, b=c, cost=v[i]) for t, v in C.items() for i, c in enumerate("GHI")],
                distance_metric="explicit")
    inst = _instance(p, None, OptimalParams(), "test")
    limit = {"G": 2, "H": 2, "I": 2}
    nodes = ["S", "F", "G", "H"]
    # first augmentation: the direct arc, e to I at cost 3 (an equally cheap chain via G would move b)
    state = {"a": "H", "b": "G", "c": "H", "d": "G"}
    arcs = compressed_graph(inst, state, {"G": 2, "H": 2, "I": 0}, limit)
    dist, pred = _shortest_path(arcs, nodes)
    assert dist["F"] == 3 and pred["F"] == "S" and arcs[("S", "F")][1:] == ("e", "I")
    # second: the graph of Figure 5.8b; the path S -> G -> F puts f on G and moves b from G to I, at cost 4
    state["e"] = "I"
    arcs = compressed_graph(inst, state, {"G": 2, "H": 2, "I": 1}, limit)
    assert {k: v[:2] for k, v in arcs.items()} == {
        ("S", "G"): (2, "f"), ("S", "H"): (7, "f"), ("S", "F"): (9, "f"),
        ("G", "H"): (3, "d"), ("G", "F"): (2, "b"), ("H", "G"): (2, "c"), ("H", "F"): (3, "c")}
    dist, pred = _shortest_path(arcs, nodes)
    assert dist["F"] == 4 and pred["F"] == "G" and pred["G"] == "S"
    assert (arcs[("S", "G")][1], arcs[("G", "F")][1:]) == ("f", ("b", "I"))
    assert 8 + 3 + 4 == 15                                                            # a, b, c, d nearest; then 3 and 4

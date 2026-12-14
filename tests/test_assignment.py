"""Section 5.2 of the book: terminal assignment (greedy, exchanges, optimal augmenting paths)."""
import itertools
import random
from pathlib import Path

import networkx as nx
import pytest

from sand_mcp import registry
from sand_mcp.assignment import GreedyParams, OptimalParams, compressed_graph, greedy, optimal, _instance
from sand_mcp.config import run_file
from sand_mcp.models import Node, PairCost, Problem

EX = Path(__file__).parent.parent / "examples"
T52 = {"a": (6, 3, 8), "b": (2, 9, 4), "c": (3, 1, 4), "d": (2, 5, 9), "e": (1, 6, 3), "f": (2, 7, 9)}   # Table 5.2


def make(costs, caps, weights=None, concs=None):
    """costs: {terminal: [cost to each concentrator]}; caps: capacity of each concentrator."""
    concs = concs or [f"C{i}" for i in range(len(caps))]
    weights = weights or {t: 1 for t in costs}
    nodes = [Node(id=t, weight=weights[t]) for t in costs]
    nodes += [Node(id=c, terminal=False, site_capacity=k) for c, k in zip(concs, caps)]
    links = [PairCost(a=t, b=c, cost=v) for t, row in costs.items() for c, v in zip(concs, row)]
    return Problem(nodes=nodes, link_costs=links, distance_metric="explicit")


def cost(p, assoc):
    return sum(p.distance(t, c) for t, c in assoc.items())


def loads(p, assoc):
    out = {}
    for t, c in assoc.items():
        out[c] = out.get(c, 0) + p.index[t].weight
    return out


@pytest.fixture(scope="module")
def t52():
    return make(T52, [2, 2, 2], concs=list("GHI"))


def test_compressed_graph_is_figure_5_8a(t52):
    # the book's first phase: (a,H), (b,G), (c,H), (d,G); G and H are full, e and f are unassigned
    inst = _instance(t52, None, OptimalParams(), "test")
    state = {"a": "H", "b": "G", "c": "H", "d": "G"}
    arcs = compressed_graph(inst, state, {"G": 2, "H": 2, "I": 0}, {"G": 2, "H": 2, "I": 2})
    assert {k: (v[0], v[1]) for k, v in arcs.items()} == {
        ("S", "G"): (1, "e"), ("S", "H"): (6, "e"), ("S", "F"): (3, "e"),
        ("G", "H"): (3, "d"), ("H", "G"): (2, "c"), ("G", "F"): (2, "b"), ("H", "F"): (3, "c")}
    assert arcs[("S", "F")][2] == "I" and arcs[("G", "F")][2] == "I" and arcs[("H", "F")][2] == "I"


def test_table_5_2_assignments_are_least_cost(t52):
    best = min(sum(T52[t][i] for t, i in zip(T52, combo)) for combo in itertools.product(range(3), repeat=6)
               if all(combo.count(i) <= 2 for i in range(3)))
    assert best == 15
    for fn, params in [(optimal, OptimalParams()), (greedy, GreedyParams()), (greedy, GreedyParams(exchange=True))]:
        a = fn(t52, params=params)
        assert cost(t52, a) == 15 and max(loads(t52, a).values()) <= 2 and set(a) == set(T52)


def flow_optimum(costs, caps):
    g = nx.DiGraph()
    for t, row in costs.items():
        g.add_node(t, demand=-1)
        for j, v in enumerate(row):
            g.add_edge(t, f"C{j}", weight=v, capacity=1)
    for j, k in enumerate(caps):
        g.add_edge(f"C{j}", "sink", weight=0, capacity=k)
    g.add_node("sink", demand=len(costs))
    return nx.min_cost_flow_cost(g)


def test_optimal_matches_an_independent_min_cost_flow_solution():
    rng = random.Random(5)
    for _ in range(60):
        n_t, n_c = rng.randint(4, 12), rng.randint(2, 5)
        caps = [rng.randint(1, 4) for _ in range(n_c)]
        while sum(caps) < n_t:
            caps[rng.randrange(n_c)] += 1
        costs = {f"t{i}": [rng.randint(1, 30) for _ in range(n_c)] for i in range(n_t)}
        p = make(costs, caps)
        a = optimal(p, params=OptimalParams())
        assert cost(p, a) == flow_optimum(costs, caps)
        assert all(loads(p, a).get(f"C{j}", 0) <= k for j, k in enumerate(caps))


def test_greedy_is_feasible_exchanges_never_hurt_and_optimal_beats_both():
    rng = random.Random(9)
    worse = tried = 0
    for _ in range(80):
        n_t, n_c = rng.randint(6, 14), rng.randint(2, 5)
        caps = [rng.randint(2, 5) for _ in range(n_c)]
        while sum(caps) < n_t + 2:
            caps[rng.randrange(n_c)] += 1
        costs = {f"t{i}": [rng.randint(1, 40) for _ in range(n_c)] for i in range(n_t)}
        p = make(costs, caps)
        try:
            g = greedy(p, params=GreedyParams())
        except ValueError as e:
            assert "could not place" in str(e)
            continue
        tried += 1
        ge = greedy(p, params=GreedyParams(exchange=True))
        o = optimal(p, params=OptimalParams())
        for a in (g, ge, o):
            assert all(loads(p, a).get(f"C{j}", 0) <= k for j, k in enumerate(caps)) and set(a) == set(costs)
        assert cost(p, o) <= cost(p, ge) <= cost(p, g)
        worse += cost(p, g) > cost(p, o)
    assert tried > 60 and worse > 0                       # greedy usually works, and is sometimes beaten


def test_different_weights_greedy_only():
    costs = {"a": [1, 5], "b": [2, 6], "c": [3, 7]}
    p = make(costs, [5, 5], weights={"a": 4, "b": 2, "c": 3})
    a = greedy(p, params=GreedyParams())
    assert all(v <= 5 for v in loads(p, a).values()) and set(a) == set(costs)
    with pytest.raises(ValueError, match="equal weight"):
        optimal(p, params=OptimalParams())


def test_partial_cost_tables_and_clear_errors():
    nodes = [Node(id="t1", weight=1), Node(id="t2", weight=1), Node(id="A", terminal=False, site_capacity=1),
             Node(id="B", terminal=False, site_capacity=1)]
    only_a = [PairCost(a="t1", b="A", cost=1), PairCost(a="t2", b="A", cost=2), PairCost(a="t1", b="B", cost=9)]
    p = Problem(nodes=nodes, link_costs=only_a, distance_metric="explicit")
    assert optimal(p, params=OptimalParams()) == {"t1": "B", "t2": "A"}        # t2 can only use A, so t1 goes to B
    jammed = Problem(nodes=[Node(id="t1", weight=1), Node(id="t2", weight=1), Node(id="t3", weight=1),
                            Node(id="A", terminal=False, site_capacity=1), Node(id="B", terminal=False, site_capacity=1)],
                     link_costs=[PairCost(a="t1", b="A", cost=1), PairCost(a="t1", b="B", cost=1),
                                 PairCost(a="t2", b="A", cost=1), PairCost(a="t3", b="B", cost=1)],
                     distance_metric="explicit")                         # three terminals, room for two
    with pytest.raises(ValueError, match="could not place"):
        greedy(jammed, params=GreedyParams())
    full = make({"a": [1], "b": [1], "c": [1]}, [2])
    with pytest.raises(ValueError, match="cannot hold all"):
        optimal(full, params=OptimalParams())
    with pytest.raises(ValueError, match="no link to any concentrator"):
        greedy(Problem(nodes=[*nodes, Node(id="t3", weight=1)], link_costs=only_a, distance_metric="explicit"),
               params=GreedyParams())
    with pytest.raises(ValueError, match="fits on none"):
        greedy(make({"a": [1]}, [1], weights={"a": 3}), params=GreedyParams())
    with pytest.raises(ValueError, match="edges"):
        greedy(p, [("t1", "A")], params=GreedyParams())
    with pytest.raises(ValueError, match="no concentrators"):
        greedy(Problem(nodes=[Node(id="x"), Node(id="y")], link_costs=[PairCost(a="x", b="y", cost=1)],
                       distance_metric="explicit"), params=GreedyParams())


def test_terminal_assignment_algorithm_and_example_files():
    s = run_file(EX / "terminal_assignment_optimal.yaml", write=False)
    assert s.algorithm == "terminal_assignment" and s.total_cost == 15 == sum(l.cost for l in s.links)
    assert set(s.assignment) == set(T52) and s.slots_used == {"assignment": "optimal"}
    assert s.metrics["max_load"] == 2 and s.metrics["max_utilization"] == 1 and s.concentrators == ["G", "H", "I"]
    plan = registry.resolve("terminal_assignment", {}, {"assignment": {"method": "greedy", "params": {"alpha": 0.5}}})
    assert plan.slots["assignment"].params.alpha == 0.5
    assert registry.describe("terminal_assignment")["slots"]["assignment"]["inherits"] == ["center", "capacity"]
    assert set(registry.list_slot_methods()["assignment"]) == {"greedy", "optimal"}


def test_a_terminal_at_its_own_concentrator_needs_no_link():
    nodes = [Node(id="X", weight=1, site_capacity=2), Node(id="Y", weight=1), Node(id="Z", weight=1, site_capacity=1)]
    p = Problem(nodes=nodes, link_costs=[PairCost(a="X", b="Y", cost=3), PairCost(a="X", b="Z", cost=4),
                                         PairCost(a="Y", b="Z", cost=1)], distance_metric="explicit")
    a = optimal(p, params=OptimalParams())
    assert a == {"X": "X", "Y": "X", "Z": "Z"} and cost(p, a) == 3      # Z keeps its own room, so Y goes to X
    s = registry.resolve("terminal_assignment", {}, {"assignment": {"method": "optimal"}}).run(p)
    assert all(l.a != l.b for l in s.links) and s.total_cost == 3 and len(s.links) == 1

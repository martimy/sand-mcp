"""Explicit link costs and the six-node capacitated-tree example that uses them."""

import itertools
import math
from pathlib import Path

import networkx as nx
import pytest

from sand_mcp import registry
from sand_mcp.cmst import (
    CmstParams,
    EsauWilliamsParams,
    SharmaParams,
    esau_williams,
    greedy,
    sharma,
)
from sand_mcp.config import load_config
from sand_mcp.models import CapacityOption, DiscreteTariff, Node, PairCost, Problem

FIG = Path(__file__).parent.parent / "examples" / "centralized_tree_explicit_costs.yaml"
TARIFF = DiscreteTariff(options=[CapacityOption(capacity=3, cost_per_distance=1)])


@pytest.fixture(scope="module")
def prob():
    cfg, base = load_config(FIG)
    return cfg.problem.build(base)


def cost(prob, tree):
    return sum(prob.distance(a, b) for a, b in tree)


def lines(tree, center="0"):
    g = nx.Graph(tree)
    g.remove_node(center)
    return sorted(sorted(c) for c in nx.connected_components(g))


def test_costs_match_the_figure(prob):
    for a, b, v in [
        ("0", "1", 7),
        ("0", "2", 8),
        ("0", "3", 11),
        ("0", "4", 14),
        ("0", "5", 17),
        ("1", "2", 6),
        ("1", "3", 5),
        ("1", "4", 10),
        ("1", "5", 12),
        ("2", "3", 10),
        ("2", "4", 7),
        ("2", "5", 14),
        ("3", "4", 8),
        ("3", "5", 8),
        ("4", "5", 9),
    ]:
        assert prob.distance(a, b) == prob.distance(b, a) == v


def test_sharma_clockwise_is_the_book_solution_of_cost_36(prob):
    # "sweep out clockwise from the center ... nodes 2, 4, and 5 in the first line, then 3 and 1 ... total cost of 36"
    t = sharma(prob, params=SharmaParams(center="0", capacity=3))
    assert lines(t) == [["1", "3"], ["2", "4", "5"]] and cost(prob, t) == 36


def test_sharma_counterclockwise_equals_esau_williams_at_35(prob):
    # "partition {1,3,5}, {2,4} ... the same solution as the Esau-Williams algorithm"
    ccw = sharma(
        prob, params=SharmaParams(center="0", capacity=3, direction="counterclockwise")
    )
    ew = esau_williams(prob, params=EsauWilliamsParams(center="0", capacity=3))
    assert (
        lines(ccw) == [["1", "3", "5"], ["2", "4"]]
        and ccw == ew
        and cost(prob, ew) == 35
    )
    best = sharma(
        prob,
        params=SharmaParams(
            center="0", capacity=3, direction="both", iterate_starts=True
        ),
    )
    assert cost(prob, best) == 35


def test_greedy_is_clearly_worse_than_sharma(prob):
    # the book calls Sharma "a noticeable improvement over Kruskal's"
    assert cost(prob, greedy(prob, params=CmstParams(center="0", capacity=3))) == 41


def test_centralized_tree_runs_the_example_end_to_end(prob):
    cfg, _ = load_config(FIG)
    for method, expected in [
        ("esau_williams", 35),
        ("sharma", 36),
        ("greedy", 41),
        ("unified", 35),
    ]:
        sol = registry.resolve(
            cfg.algorithm, cfg.params, {"tree": {"method": method}}
        ).run(prob)
        assert (
            sol.total_cost == pytest.approx(expected)
            and sol.metrics["max_branch_load"] <= 3
        )


# ---------------------------------------------------------------- explicit metric validation ----
def P(nodes, costs, **kw):
    return Problem(
        nodes=nodes, link_costs=costs, distance_metric="explicit", tariff=TARIFF, **kw
    )


NODES = [Node(id=i) for i in "ABC"]
FULL = [
    PairCost(a="A", b="B", cost=1),
    PairCost(a="A", b="C", cost=2),
    PairCost(a="C", b="B", cost=3),
]


def test_explicit_costs_need_no_coordinates_and_are_symmetric():
    p = P(NODES, FULL)
    assert (
        p.distance("B", "C") == p.distance("C", "B") == 3 and p.distance("A", "A") == 0
    )


@pytest.mark.parametrize(
    "costs,msg",
    [
            (FULL + [PairCost(a="B", b="A", cost=9)], "duplicate"),
        (FULL[:2] + [PairCost(a="B", b="Z", cost=1)], "unknown"),
        (FULL + [PairCost(a="A", b="A", cost=1)], "itself"),
    ],
)
def test_explicit_cost_table_is_validated(costs, msg):
    with pytest.raises(ValueError, match=msg):
        P(NODES, costs)


def test_coordinates_still_required_for_geometric_metrics():
    with pytest.raises(ValueError, match="need x and y"):
        Problem(nodes=NODES, tariff=TARIFF)
    with pytest.raises(ValueError, match="only apply"):
        Problem(
            nodes=[Node(id=i, x=0, y=0) for i in "AB"],
            link_costs=[PairCost(a="A", b="B", cost=1)],
            tariff=TARIFF,
        )


def test_sharma_needs_coordinates():
    p = P(NODES, FULL)
    with pytest.raises(ValueError, match="coordinates"):
        sharma(p, params=SharmaParams(center="A", capacity=5))


# ------------------------------------------------------------ partial cost tables ----
from sand_mcp import registry as _registry
from sand_mcp.graph import mst, shortest_path
from sand_mcp.cmst import UnifiedParams, unified
from sand_mcp.models import Demand


def partial():
    """A-B-C-D chain plus a long A-D shortcut; B-D, A-C and everything else has no link. Center is A."""
    nodes = [Node(id=i, weight=1) for i in "ABCD"]
    costs = [PairCost(a="A", b="B", cost=2), PairCost(a="B", b="C", cost=2), PairCost(a="C", b="D", cost=2),
             PairCost(a="A", b="D", cost=9)]
    return Problem(nodes=nodes, link_costs=costs, distance_metric="explicit", demands=[Demand(src="A", dst="D", volume=1)])


def test_unlisted_pairs_have_no_link():
    p = partial()
    assert not p.complete and p.linked("A", "B") and p.linked("B", "A") and p.linked("A", "A")
    assert not p.linked("A", "C") and p.distance("A", "C") == math.inf and p.distance("D", "A") == 9
    assert p.linked_pairs() == {("A", "B"), ("B", "C"), ("C", "D"), ("A", "D")}
    assert Problem(nodes=[Node(id="a", x=0, y=0), Node(id="b", x=1, y=1)]).complete
    with pytest.raises(ValueError):
        PairCost(a="a", b="b", cost=math.inf)                       # a link has a finite cost or does not exist


def test_graph_algorithms_only_use_links_that_exist():
    p = partial()
    assert mst(p) == [("A", "B"), ("B", "C"), ("C", "D")]           # 6, not the 9 shortcut
    assert shortest_path(p, [("A", "B"), ("B", "C"), ("C", "D")])["A->D"] == ["A", "B", "C", "D"]
    assert shortest_path(p)["A->D"] == ["A", "B", "C", "D"] or shortest_path(p)["A->D"] == ["A", "D"]
    with pytest.raises(ValueError, match="no link between A and C"):
        mst(p, [("A", "C")])


def test_capacitated_trees_stay_on_existing_links():
    p = partial()
    tree = unified(p, params=UnifiedParams(center="A", capacity=3))
    assert all(p.linked(a, b) for a, b in tree) and len(tree) == 3
    sol = _registry.resolve("centralized_tree", {"center": "A", "capacity": 3}, {"tree": {"method": "unified"}}).run(
        p.model_copy(update={"tariff": TARIFF}))
    assert "star_cost" not in sol.metrics                            # A has no direct link to C, so no star to compare
    with pytest.raises(ValueError, match="center"):
        from sand_mcp.cmst import esau_williams
        esau_williams(p, params=EsauWilliamsParams(center="A", capacity=3))   # EW starts from a star it cannot build


def test_random_partial_networks_only_ever_use_existing_links():
    import random
    from sand_mcp.cmst import CmstParams, SharmaParams, greedy, sharma
    rng = random.Random(4)
    ok = 0
    for _ in range(60):
        n = rng.randint(5, 10)
        pts = {f"n{i}": (rng.uniform(0, 100), rng.uniform(0, 100)) for i in range(n)}
        ids = list(pts)
        pairs = {tuple(sorted((a, b))) for a in ids for b in ids if a < b and rng.random() < 0.5}
        pairs |= {tuple(sorted((ids[i], ids[(i + 1) % n]))) for i in range(n)}          # keep it connected
        nodes = [Node(id=i, x=pts[i][0], y=pts[i][1], weight=rng.randint(1, 2)) for i in ids]
        costs = [PairCost(a=a, b=b, cost=math.dist(pts[a], pts[b])) for a, b in pairs]
        p = Problem(nodes=nodes, link_costs=costs, distance_metric="explicit")
        assert p.linked_pairs() == pairs and p.complete == (len(pairs) == n * (n - 1) // 2)
        cap, c = 6, ids[0]
        for fn, params in [(greedy, CmstParams(center=c, capacity=cap)), (unified, UnifiedParams(center=c, capacity=cap)),
                           (sharma, SharmaParams(center=c, capacity=cap, direction="both", iterate_starts=True))]:
            try:
                tree = fn(p, params=params)
            except ValueError as e:
                assert "could not connect" in str(e)                  # the network and capacity may rule out a tree
                continue
            ok += 1
            assert all(tuple(sorted(e)) in pairs for e in tree) and len(tree) == n - 1
        t = mst(p)
        assert all(tuple(sorted(e)) in pairs for e in t) and len(t) == n - 1
    assert ok > 60                                                    # most instances do produce trees


# ------------------------------------------------------- Examples 5.2 and 5.3 (pages 185-188) ----
def edges_of(*pairs):
    return [tuple(sorted(p)) for p in pairs]


def test_example_5_2_greedy_cmst_in_the_books_order(prob):
    from sand_mcp.cmst import CmstParams, _greedy_links
    # "selects links (1,3), (1,2), and (0,1) ... completed with links (4,5) and (4,0). The total cost is 41"
    order = _greedy_links(prob, None, CmstParams(center="0", capacity=3))
    assert order == edges_of(("1", "3"), ("1", "2"), ("0", "1"), ("4", "5"), ("0", "4"))
    assert cost(prob, order) == 41
    # "lower cost feasible trees exist, for example (0,1), (1,3), (0,2), (2,4), (4,5), which has a cost of 36"
    assert cost(prob, edges_of(("0", "1"), ("1", "3"), ("0", "2"), ("2", "4"), ("4", "5"))) == 36


def test_example_5_3_esau_williams_steps_and_optimality(prob):
    from sand_mcp.cmst import UnifiedParams, _unified_links
    d, center = prob.distance, "0"
    # the tradeoffs of each node's nearest neighbor, as printed: 5-7, 6-8, 5-11, 7-14, 8-17
    nearest = {n: min(d(n, m) for m in "12345" if m != n) for n in "12345"}
    assert [nearest[n] - d(n, center) for n in "12345"] == [-2, -2, -6, -7, -9]
    order = _unified_links(prob, None, UnifiedParams(center="0", capacity=3))
    assert order[:3] == edges_of(("3", "5"), ("2", "4"), ("1", "3"))         # (5,3), (4,2), (3,1), as in the text
    assert sorted(order[3:]) == edges_of(("0", "1"), ("0", "2")) and cost(prob, order) == 35
    # "It is in fact the optimal solution ... known by exhaustively trying all possible solutions"
    best = float("inf")
    for seq in itertools.product(range(6), repeat=4):                       # every labeled tree on 6 nodes
        tree = nx.from_prufer_sequence(list(seq))
        if all(sum(1 for v in comp if v != 0) <= 3 for comp in
               nx.connected_components(tree.subgraph(set(tree) - {0}))):
            best = min(best, sum(d(str(a), str(b)) for a, b in tree.edges))
    assert best == 35

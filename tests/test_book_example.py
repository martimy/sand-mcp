"""Figure 5.1 of the book (explicit link costs) and the explicit-cost feature itself."""

from pathlib import Path

import networkx as nx
import pytest

from sand_mcp import registry
from sand_mcp.ch5 import (
    CmstParams,
    EsauWilliamsParams,
    SharmaParams,
    esau_williams,
    greedy,
    sharma,
)
from sand_mcp.config import load_config
from sand_mcp.models import CapacityOption, DiscreteTariff, Node, PairCost, Problem

FIG = Path(__file__).parent.parent / "examples" / "book_fig_5_1.yaml"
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
        (FULL[:2], "missing"),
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

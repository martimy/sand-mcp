import math

import pytest

from sand_mcp import registry
from sand_mcp.graph import (
    MstParams,
    NoRouteError,
    ShortestPathParams,
    components,
    max_flow,
    min_cost_flow,
    mst,
    shortest_path,
)
from sand_mcp.models import Demand, LinearTariff, Node, Problem


@pytest.fixture
def prob():
    return Problem(
        nodes=[
            Node(id="A", x=0, y=0),
            Node(id="B", x=10, y=0),
            Node(id="C", x=10, y=8),
            Node(id="D", x=0, y=9),
        ],
        demands=[
            Demand(src="A", dst="B", volume=2),
            Demand(src="A", dst="C", volume=1.5),
            Demand(src="D", dst="C", volume=1),
        ],
        tariff=LinearTariff(cost_per_unit=0.01),
    )


def total(prob, edges):
    return sum(prob.distance(a, b) for a, b in edges)


@pytest.mark.parametrize("alg", ["kruskal", "prim", "boruvka"])
def test_mst_algorithms_agree(prob, alg):
    t = mst(prob, params=MstParams(algorithm=alg))
    assert t == [("A", "B"), ("A", "D"), ("B", "C")]
    assert math.isclose(total(prob, t), 27)


@pytest.mark.parametrize("alg", ["dijkstra", "bellman_ford", "floyd_warshall"])
def test_shortest_path_algorithms_agree(prob, alg):
    tree = mst(prob)
    r = shortest_path(prob, tree, params=ShortestPathParams(algorithm=alg))
    assert r["A->C"] == ["A", "B", "C"] and r["D->C"] == ["D", "A", "B", "C"]


def test_complete_graph_default_goes_direct(prob):
    assert shortest_path(prob)["A->C"] == ["A", "C"]


def test_no_route(prob):
    with pytest.raises(NoRouteError):
        shortest_path(prob, [("A", "B")])
    with pytest.raises(NoRouteError):
        shortest_path(
            prob, [("A", "B")], params=ShortestPathParams(algorithm="floyd_warshall")
        )


def test_components(prob):
    assert components(prob, [("A", "B")]) == [["A", "B"], ["C"], ["D"]]
    assert components(prob) == [["A", "B", "C", "D"]]


def test_flows(prob):
    edges = [("A", "B"), ("B", "C")]
    cap = {("A", "B"): 3, ("B", "C"): 5}
    value, flow = max_flow(prob, edges, capacity=cap, source="A", sink="C")
    assert value == 3 and flow[("A", "B")] == 3
    f = min_cost_flow(
        prob, edges, capacity={("A", "B"): 10, ("B", "C"): 10}, supply={"A": 2, "C": -2}
    )
    assert f == {("A", "B"): 2, ("B", "C"): 2}


def test_registered_as_slots_with_consistent_signature(prob):
    plan = registry.resolve("tree_routing", {}, {"backbone": {"method": "mst", "params": {"algorithm": "prim"}}})
    t = plan.slots["backbone"](prob)                      # edges=None -> complete graph
    r = plan.slots["routing"](prob, t)                    # same (problem, edges) shape
    assert r["A->C"] == ["A", "B", "C"]
    assert "boruvka" in str(registry.describe("tree_routing")["slots"]["backbone"]["choices"]["mst"])

import random

import networkx as nx
import pytest

from sand_mcp import registry
from sand_mcp.ch5 import EsauWilliamsParams, esau_williams
from sand_mcp.models import LinearTariff, Node, Problem


def make(nodes):
    return Problem(nodes=[Node(id=i, x=x, y=y, weight=w) for i, x, y, w in nodes],
                   tariff=LinearTariff(cost_per_unit=1))


@pytest.fixture
def small():
    return make([("O", 0, 0, 0), ("A", 10, 0, 1), ("B", 12, 0, 1), ("C", 0, 10, 1)])


def P(cap, center="O"):
    return EsauWilliamsParams(center=center, capacity=cap)


def check_tree(prob, edges, center, cap):
    g = nx.Graph(edges)
    assert g.number_of_nodes() == len(prob.nodes) and nx.is_tree(g)
    g.remove_node(center)
    for comp in nx.connected_components(g):
        assert sum(prob.index[n].weight for n in comp) <= cap + 1e-9


def test_capacity_one_gives_star(small):
    assert esau_williams(small, params=P(1)) == [("A", "O"), ("B", "O"), ("C", "O")]


def test_hand_checked_example(small):
    # B joins A (saving 12-2=10); C cannot join without exceeding capacity 2
    assert esau_williams(small, params=P(2)) == [("A", "B"), ("A", "O"), ("C", "O")]
    assert esau_williams(small, params=P(3)) == [("A", "B"), ("A", "O"), ("C", "O")]  # no saving for C


def test_random_instances_valid_and_no_worse_than_star():
    rng = random.Random(7)
    for _ in range(20):
        n = rng.randint(5, 25)
        prob = make([("O", 50, 50, 0)] + [(f"n{k}", rng.uniform(0, 100), rng.uniform(0, 100),
                                           rng.randint(1, 3)) for k in range(n)])
        cap = rng.choice([3, 6, 10, 1000])
        t = esau_williams(prob, params=P(cap))
        check_tree(prob, t, "O", cap)
        cost = sum(prob.distance(a, b) for a, b in t)
        star = sum(prob.distance("O", i.id) for i in prob.nodes if i.id != "O")
        assert cost <= star + 1e-9


def test_restricted_edges(small):
    allowed = [("A", "O"), ("B", "O"), ("C", "O"), ("A", "B")]
    assert esau_williams(small, allowed, params=P(2)) == [("A", "B"), ("A", "O"), ("C", "O")]
    with pytest.raises(ValueError, match="center"):
        esau_williams(small, [("A", "B")], params=P(2))


def test_bad_inputs(small):
    with pytest.raises(ValueError):
        esau_williams(small)                      # params required
    with pytest.raises(ValueError):
        esau_williams(small, params=P(0.5))       # node weight 1 > capacity
    with pytest.raises(ValueError):
        esau_williams(small, params=P(2, center="Z"))


def test_registered_as_cmst_slot():
    schema = registry._SLOT_IMPLS["cmst"]["esau_williams"].params_model.model_json_schema()
    assert set(schema["required"]) == {"center", "capacity"}

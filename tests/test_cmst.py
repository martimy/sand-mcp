import random

import networkx as nx
import pytest

from sand_mcp import registry
from sand_mcp.graph import mst
from sand_mcp.cmst import (CmstParams, EsauWilliamsParams, SharmaParams, UnifiedParams,
                          esau_williams, greedy, sharma, unified)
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


# ---------------------------------------------------------------- 5.1.2 / 5.1.4 / 5.1.5 ----
def random_problem(rng, n):
    return make([("O", 50, 50, 0)] + [(f"n{k}", rng.uniform(0, 100), rng.uniform(0, 100), rng.randint(1, 3))
                                      for k in range(n)])


def cp(cap):
    return CmstParams(center="O", capacity=cap)


ALL = [
    ("greedy", lambda p, cap: greedy(p, params=cp(cap))),
    ("esau_williams", lambda p, cap: esau_williams(p, params=P(cap))),
    ("unified_ew", lambda p, cap: unified(p, params=UnifiedParams(center="O", capacity=cap))),
    ("unified_kruskal", lambda p, cap: unified(p, params=UnifiedParams(center="O", capacity=cap, vfunction="kruskal"))),
    ("sharma", lambda p, cap: sharma(p, params=SharmaParams(center="O", capacity=cap))),
    ("sharma_best", lambda p, cap: sharma(p, params=SharmaParams(center="O", capacity=cap, direction="both",
                                                                 iterate_starts=True))),
]


@pytest.mark.parametrize("name,fn", ALL, ids=[a for a, _ in ALL])
def test_every_method_gives_a_valid_capacitated_tree(name, fn):
    rng = random.Random(11)
    for _ in range(25):
        prob = random_problem(rng, rng.randint(4, 22))
        cap = rng.choice([3, 5, 8, 1000])
        check_tree(prob, fn(prob, cap), "O", cap)


def test_unified_with_distance_to_center_is_esau_williams():
    # the book presents EW as the Unified algorithm with V = distance to the center
    rng = random.Random(3)
    for _ in range(100):
        prob = random_problem(rng, rng.randint(4, 22))
        cap = rng.choice([3, 4, 6, 10, 1000])
        assert unified(prob, params=UnifiedParams(center="O", capacity=cap)) == \
            esau_williams(prob, params=P(cap))


def test_kruskal_variants_agree_and_reduce_to_mst_when_capacity_is_loose():
    rng = random.Random(5)
    for _ in range(100):
        prob = random_problem(rng, rng.randint(4, 22))
        cap = rng.choice([3, 6, 1000])
        g = greedy(prob, params=cp(cap))
        assert g == unified(prob, params=UnifiedParams(center="O", capacity=cap, vfunction="kruskal"))
        if cap == 1000:
            assert g == mst(prob)   # "if the constraint is sufficiently loose, it becomes Kruskal's"


def test_greedy_hand_checked(small):
    # links by cost: A-B 2, A-O 10, C-O 10, B-O 12 ...; capacity 2 stops C joining A or B
    assert greedy(small, params=cp(2)) == [("A", "B"), ("A", "O"), ("C", "O")]


@pytest.fixture
def sectors():
    # two pairs of close nodes on opposite sides of the center
    return make([("O", 0, 0, 0), ("A", 10, 0, 1), ("B", 12, 1, 1), ("C", -10, 0, 1), ("D", -12, -1, 1)])


def S(**kw):
    return SharmaParams(center="O", capacity=2, **kw)


def test_sharma_sweep_direction_and_start_matter(sectors):
    cost = lambda t: sum(sectors.distance(a, b) for a, b in t)
    good = [("A", "B"), ("A", "O"), ("C", "D"), ("C", "O")]
    assert sharma(sectors, params=S(direction="counterclockwise")) == good
    cw = sharma(sectors, params=S())                      # sweep from +x clockwise splits A from B
    assert cost(cw) > cost(good)
    assert sharma(sectors, params=S(direction="both")) == good
    assert sharma(sectors, params=S(iterate_starts=True)) == good   # starting the sweep at B fixes it
    assert cost(good) == pytest.approx(20 + 2 * 5 ** 0.5)


def test_sharma_respects_allowed_edges(sectors):
    allowed = [("A", "O"), ("B", "O"), ("C", "O"), ("D", "O"), ("A", "B"), ("C", "D")]
    assert sharma(sectors, allowed, params=S(direction="counterclockwise")) == \
        [("A", "B"), ("A", "O"), ("C", "D"), ("C", "O")]
    with pytest.raises(ValueError):
        sharma(sectors, [("A", "B")], params=S(direction="counterclockwise"))


def test_new_methods_validate_inputs(small):
    for fn, params in [(greedy, cp(0.5)), (unified, UnifiedParams(center="O", capacity=0.5)),
                       (sharma, SharmaParams(center="O", capacity=0.5))]:
        with pytest.raises(ValueError):
            fn(small, params=params)          # node weight 1 > capacity
        with pytest.raises(ValueError):
            fn(small)                         # params required


def test_all_cmst_methods_are_registered_and_selectable_from_centralized_tree():
    from pathlib import Path
    from sand_mcp.config import load_config
    assert set(registry._SLOT_IMPLS["cmst"]) == {"esau_williams", "greedy", "unified", "sharma", "hybrid", "prim", "martin", "vam", "weight"}
    cfg, base = load_config(Path(__file__).parent.parent / "examples" / "centralized.yaml")
    problem = cfg.problem.build(base)
    for method in registry._SLOT_IMPLS["cmst"]:
        sol = registry.resolve("centralized_tree", cfg.params, {"tree": {"method": method}}).run(problem)
        assert sol.slots_used == {"tree": method} and len(sol.links) == 12
        assert sol.metrics["max_branch_load"] <= 5

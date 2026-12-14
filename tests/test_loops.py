"""5.1.6: loops by the Clarke-Wright algorithm, with optional TSP improvement."""
import itertools
import random
from pathlib import Path

import pytest

from sand_mcp import registry
from sand_mcp.config import run_file
from sand_mcp.loops import LoopParams, clarke_wright, tour_cost, _exact_tour, _two_opt
from sand_mcp.models import Node, PairCost, Problem

EX = Path(__file__).parent.parent / "examples"


def line_problem():
    """The center O between two pairs of terminals on a line, so each pair belongs on its own loop."""
    xs = [("A", 10), ("B", 12), ("C", -10), ("D", -12)]
    return Problem(nodes=[Node(id="O", x=0, y=0, terminal=False)] + [Node(id=i, x=x, y=0, weight=1) for i, x in xs])


def lp(**kw):
    return LoopParams(center="O", **kw)


def test_pairs_form_loops_and_limits_split_them():
    p = line_problem()
    assert clarke_wright(p, params=lp()) == [["A", "B"], ["C", "D"]]
    assert clarke_wright(p, params=lp(max_nodes=1)) == [["A"], ["B"], ["C"], ["D"]]
    assert clarke_wright(p, params=lp(capacity=1)) == [["A"], ["B"], ["C"], ["D"]]
    assert clarke_wright(p, params=lp(capacity=2)) == [["A", "B"], ["C", "D"]]
    # joining A and C saves nothing (10 + 10 - 20 = 0), so the two pairs never merge even with no limit


def random_problem(rng, n):
    return Problem(nodes=[Node(id="O", x=50, y=50, terminal=False)] + [
        Node(id=f"n{k}", x=rng.uniform(0, 100), y=rng.uniform(0, 100), weight=rng.randint(1, 3)) for k in range(n)])


def test_loops_partition_the_terminals_within_the_limits_and_beat_direct_connections():
    rng = random.Random(4)
    for _ in range(60):
        p = random_problem(rng, rng.randint(2, 14))
        cap, mx = rng.choice([4, 7, None]), rng.choice([3, 5, None])
        loops = clarke_wright(p, params=lp(capacity=cap, max_nodes=mx))
        flat = [t for l in loops for t in l]
        assert sorted(flat) == sorted(n.id for n in p.nodes if n.id != "O")
        for l in loops:
            assert (cap is None or sum(p.index[t].weight for t in l) <= cap) and (mx is None or len(l) <= mx)
        assert sum(tour_cost(p.distance, "O", l) for l in loops) <= sum(2 * p.distance("O", t) for t in flat) + 1e-9


def test_tsp_improvement_only_helps():
    rng = random.Random(9)
    for _ in range(40):
        p = random_problem(rng, rng.randint(3, 11))
        cost = lambda loops: sum(tour_cost(p.distance, "O", l) for l in loops)
        base = clarke_wright(p, params=lp(capacity=8))
        two, exact = clarke_wright(p, params=lp(capacity=8, tsp="two_opt")), clarke_wright(p, params=lp(capacity=8, tsp="exact"))
        assert cost(exact) <= cost(two) + 1e-9 <= cost(base) + 2e-9
        assert sorted(sorted(l) for l in exact) == sorted(sorted(l) for l in base)           # same partition into loops


def test_exact_tour_equals_brute_force():
    rng = random.Random(1)
    for _ in range(30):
        p = random_problem(rng, rng.randint(2, 7))
        ids = [n.id for n in p.nodes if n.id != "O"]
        best = min(tour_cost(p.distance, "O", list(pm)) for pm in itertools.permutations(ids))
        assert tour_cost(p.distance, "O", _exact_tour(p.distance, "O", ids)) == pytest.approx(best)
        assert tour_cost(p.distance, "O", _two_opt(p.distance, "O", ids)) <= tour_cost(p.distance, "O", ids) + 1e-9
    big = random_problem(random.Random(2), 14)
    with pytest.raises(ValueError, match="at most 12"):
        clarke_wright(big, params=lp(tsp="exact", capacity=1000))


def test_loop_design_solution_is_consistent():
    p = line_problem()
    s = registry.resolve("loop_design", {"center": "O", "capacity": 2}).run(p)
    assert s.total_cost == pytest.approx(sum(l.cost for l in s.links)) == pytest.approx(2 * (10 + 2 + 12))
    assert s.routes["A->O"] == ["A", "B", "O"] and s.routes["B->O"] == ["B", "O"] and s.assignment["C"] == s.assignment["D"] != s.assignment["A"]
    flows = {(l.a, l.b): l.flow for l in s.links}
    assert flows[("O", "A")] == 0 and flows[("A", "B")] == 1 and flows[("B", "O")] == 2     # weight passed so far, one way round
    assert s.metrics["loops"] == 2 and s.metrics["baseline_cost"] == 88 and s.metrics["saving_pct"] == pytest.approx(100 * (1 - 48 / 88))
    assert s.slots_used == {"loops": "clarke_wright"}
    assert registry.describe("loop_design")["slots"]["loops"]["inherits"] == ["center", "capacity"]
    assert {"none", "two_opt", "exact"} <= set(registry.describe_slot("loops", "clarke_wright")["params_schema"]["properties"]["tsp"]["enum"])


def test_validation():
    p = line_problem()
    with pytest.raises(ValueError, match="requires params"):
        clarke_wright(p)
    with pytest.raises(ValueError, match="not a node"):
        clarke_wright(p, params=LoopParams(center="Z"))
    with pytest.raises(ValueError, match="exceeds the loop capacity"):
        clarke_wright(p, params=lp(capacity=0.5))
    with pytest.raises(ValueError, match="edges"):
        clarke_wright(p, [("A", "B")], params=lp())
    cut = Problem(nodes=[Node(id=i, weight=1) for i in "OAB"], distance_metric="explicit",
                  link_costs=[PairCost(a="O", b="A", cost=1), PairCost(a="A", b="B", cost=1)])
    with pytest.raises(ValueError, match="'B' has no link to the center"):
        clarke_wright(cut, params=lp())


def test_example_file_runs():
    s = run_file(EX / "loop_design_explicit_costs.yaml", write=False)
    assert s.algorithm == "loop_design" and s.total_cost == pytest.approx(sum(l.cost for l in s.links))
    assert set(s.assignment) == {"1", "2", "3", "4", "5"} and s.metrics["saving_pct"] > 0

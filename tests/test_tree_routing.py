import json
from pathlib import Path

import pytest

from sand_mcp import registry
from sand_mcp.__main__ import main
from sand_mcp.config import load_config
from sand_mcp.models import (CapacityOption, Demand, DiscreteTariff, LinearTariff,
                             Node, Problem)

EX = Path(__file__).parent.parent / "examples" / "routing.yaml"


@pytest.fixture(scope="module")
def setup():
    cfg, base = load_config(EX)
    return cfg, cfg.problem.build(base)


def solve(cfg, problem, slots=None):
    slots = {k: v.model_dump() for k, v in cfg.slots.items()} if slots is None else slots
    return registry.resolve(cfg.algorithm, cfg.params, slots).run(problem)


def test_flows_costs_routes_and_metrics(setup):
    cfg, problem = setup
    s = solve(cfg, problem)
    # MST is A-B, A-D, B-C; routes A->B, A->C via B, D->C via A and B
    assert {(l.a, l.b): l.flow for l in s.links} == {("A", "B"): 4.5, ("A", "D"): 1.0, ("B", "C"): 2.5}
    assert s.routes == {"A->B": ["A", "B"], "A->C": ["A", "B", "C"], "D->C": ["D", "A", "B", "C"]}
    # linear tariff, utilization 0.8: cost = flow / 0.8 * 0.01 * distance
    assert s.total_cost == pytest.approx(4.5 / 0.8 * 0.1 + 1 / 0.8 * 0.09 + 2.5 / 0.8 * 0.08)
    assert s.metrics["backbone_length"] == pytest.approx(27)
    assert s.metrics["total_demand"] == 4.5 and s.metrics["max_hops"] == 3
    assert s.metrics["avg_hops"] == pytest.approx((2 * 1 + 1.5 * 2 + 1 * 3) / 4.5)
    assert s.metrics["max_link_utilization"] == pytest.approx(0.8)
    assert s.slots_used == {"backbone": "mst", "routing": "shortest_path"}


def test_defaults_and_alternative_methods_agree(setup):
    cfg, problem = setup
    base = solve(cfg, problem, slots={})   # all defaults: kruskal MST, dijkstra
    for slots in [{"backbone": {"method": "mst", "params": {"algorithm": "boruvka"}}},
                  {"routing": {"method": "shortest_path", "params": {"algorithm": "floyd_warshall"}}}]:
        s = solve(cfg, problem, slots)
        assert s.total_cost == pytest.approx(base.total_cost) and s.routes == base.routes


def test_max_hops_is_enforced(setup):
    cfg, problem = setup
    tight = problem.model_copy(update={"max_hops": 2})
    with pytest.raises(ValueError, match=r"D->C has 3 hops.*max_hops=2"):
        solve(cfg, tight)
    ok = problem.model_copy(update={"max_hops": 3})
    assert solve(cfg, ok).metrics["max_hops"] == 3


def test_needs_demands():
    p = Problem(nodes=[Node(id="A", x=0, y=0), Node(id="B", x=1, y=0)], tariff=LinearTariff(cost_per_unit=1))
    with pytest.raises(ValueError, match="needs demands"):
        registry.resolve("tree_routing").run(p)


def test_discrete_tariff_picks_lines_and_reports_overload():
    nodes = [Node(id=i, x=x, y=0) for i, x in zip("ABC", (0, 10, 20))]
    demands = [Demand(src="A", dst="C", volume=3)]
    tariff = DiscreteTariff(options=[CapacityOption(capacity=4, cost_per_distance=1)])
    p = Problem(nodes=nodes, demands=demands, tariff=tariff)
    s = registry.resolve("tree_routing").run(p)
    assert [l.capacity for l in s.links] == [4, 4] and s.total_cost == pytest.approx(20)
    big = p.model_copy(update={"demands": [Demand(src="A", dst="C", volume=9)]})
    with pytest.raises(ValueError, match="link A-B"):
        registry.resolve("tree_routing").run(big)


# --------------------------------------------------------------------- discovery ----
def test_registry_lists_algorithms_and_slot_methods():
    assert registry.list_algorithms() == ["bin_packing", "centralized_tree", "concentrator_location", "loop_design", "terminal_assignment", "terminal_clustering", "tree_routing"]
    assert all(registry.algorithm_descriptions().values())
    assert registry.list_slot_methods()["cmst"].keys() == {"esau_williams", "greedy", "unified", "sharma", "hybrid", "prim", "martin", "vam", "weight"}
    users = registry.slot_users()
    assert users["cmst"] == ["centralized_tree.tree"]
    assert users["backbone"] == ["tree_routing.backbone"] and users["routing"] == ["tree_routing.routing"]
    d = registry.describe_slot("cmst", "sharma")
    assert "iterate_starts" in d["params_schema"]["properties"] and d["used_by"] == ["centralized_tree.tree"]
    with pytest.raises(registry.ConfigError, match="kinds"):
        registry.describe_slot("nope", "x")
    with pytest.raises(registry.ConfigError, match="options"):
        registry.describe_slot("cmst", "nope")


def test_cli_list_and_describe(capsys):
    assert main(["list"]) == 0
    out = capsys.readouterr().out
    assert "centralized_tree" in out and "tree_routing" in out
    assert "backbone: mst" in out and "cmst: esau_williams, greedy, hybrid, martin, prim, sharma, unified, vam, weight" in out
    assert "tree_routing.routing" in out
    assert main(["describe", "cmst/sharma"]) == 0
    assert json.loads(capsys.readouterr().out)["method"] == "sharma"
    assert main(["describe", "tree_routing"]) == 0
    d = json.loads(capsys.readouterr().out)
    assert d["slots"]["backbone"]["choices"]["mst"]["properties"]["algorithm"]
    assert main(["describe", "cmst/nope"]) == 2 and main(["describe", "nope"]) == 2


def test_cli_runs_the_example(tmp_path, capsys):
    assert main(["run", str(EX), "-o", str(tmp_path / "s.json")]) == 0
    assert "avg_hops" in capsys.readouterr().out


def test_algorithms_that_cost_links_say_so_when_the_problem_has_no_tariff():
    nodes = [Node(id="A", x=0, y=0), Node(id="B", x=1, y=0)]
    p = Problem(nodes=nodes, demands=[Demand(src="A", dst="B", volume=1)])     # tariff is optional now
    with pytest.raises(ValueError, match="needs a tariff"):
        registry.resolve("tree_routing").run(p)
    with pytest.raises(ValueError, match="discrete tariff"):
        registry.resolve("centralized_tree", {"center": "A", "capacity": 1}).run(p)


def test_version_flag(capsys):
    import sand_mcp
    with pytest.raises(SystemExit) as e:
        main(["--version"])
    assert e.value.code == 0 and capsys.readouterr().out.strip() == f"sand-mcp {sand_mcp.__version__}"

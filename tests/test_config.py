import json
from pathlib import Path

import pytest

from sand_mcp import registry
from sand_mcp.config import load_config, run_file
from sand_mcp.registry import ConfigError

ROUTING = Path(__file__).parent.parent / "examples" / "routing.yaml"


def test_loads_and_resolves():
    cfg, base = load_config(ROUTING)
    problem = cfg.problem.build(base)
    assert len(problem.nodes) == 4 and len(problem.demands) == 3
    assert problem.distance("A", "B") == 10
    plan = registry.resolve(cfg.algorithm, cfg.params, {k: v.model_dump() for k, v in cfg.slots.items()})
    assert plan.slots["routing"].impl.name == "shortest_path"
    assert plan.slots["backbone"].params.algorithm == "prim"


def test_run_file_writes_the_solution(tmp_path):
    out = tmp_path / "s.json"
    sol = run_file(ROUTING, out=out)
    assert json.loads(out.read_text())["algorithm"] == "tree_routing"
    assert sol.total_cost == pytest.approx(0.925)


def test_unknown_names_list_the_options():
    with pytest.raises(ConfigError, match="tree_routing"):
        registry.resolve("nope")
    with pytest.raises(ConfigError, match="mst"):
        registry.resolve("tree_routing", {}, {"backbone": {"method": "nope"}})
    with pytest.raises(ConfigError, match="backbone"):
        registry.resolve("tree_routing", {}, {"typo": {"method": "mst"}})


def test_bad_params_are_rejected():
    with pytest.raises(ConfigError):
        registry.resolve("tree_routing", {"typo": 1})
    with pytest.raises(ConfigError):
        registry.resolve("tree_routing", {}, {"backbone": {"method": "mst", "params": {"algorithm": "nope"}}})
    with pytest.raises(ConfigError):
        registry.resolve("centralized_tree", {"center": "O", "capacity": -1})


def test_describe_is_json_ready():
    d = registry.describe("tree_routing")
    json.dumps(d)
    assert d["description"] and set(d["slots"]) == {"backbone", "routing"}

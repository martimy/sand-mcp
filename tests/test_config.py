import json
from pathlib import Path

import pytest

from sand_mcp import registry
from sand_mcp.config import load_config, run_file
from sand_mcp.registry import ConfigError

DATA = Path(__file__).parent / "data" / "toy.yaml"


def test_loads_and_resolves():
    cfg, base = load_config(DATA)
    problem = cfg.problem.build(base)
    assert len(problem.nodes) == 4 and len(problem.demands) == 3
    assert problem.distance("A", "B") == 10
    plan = registry.resolve(cfg.algorithm, cfg.params, {k: v.model_dump() for k, v in cfg.slots.items()})
    assert plan.slots["routing"].impl.name == "shortest_path"   # default applied
    assert plan.slots["backbone"].params.algorithm == "prim"


def test_run_file_end_to_end(tmp_path):
    out = tmp_path / "s.json"
    sol = run_file(DATA, out=out)
    flows = {(l.a, l.b): l.flow for l in sol.links}
    assert flows == {("A", "B"): 4.5, ("B", "C"): 2.5, ("A", "D"): 1.0}
    assert sol.total_cost == pytest.approx(0.925)
    assert json.loads(out.read_text())["algorithm"] == "toy_routing"


def test_unknown_method_lists_options():
    with pytest.raises(ConfigError, match="mst"):
        registry.resolve("toy_routing", {}, {"backbone": {"method": "nope"}})


def test_bad_param_rejected():
    with pytest.raises(ConfigError):
        registry.resolve("toy_routing", {"alpha": 3})
    with pytest.raises(ConfigError):
        registry.resolve("toy_routing", {"typo": 1})
    with pytest.raises(ConfigError):
        registry.resolve("toy_routing", {}, {"backbone": {"method": "mst", "params": {"algorithm": "nope"}}})


def test_describe_is_json_ready():
    json.dumps(registry.describe("toy_routing"))

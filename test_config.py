from pathlib import Path

import pytest

import sand.mentor  # noqa: F401  (registers)
from sand import registry
from sand.config import load_config
from sand.registry import ConfigError

EX = Path(__file__).parent.parent / "examples" / "mentor.yaml"


def test_loads_and_resolves():
    cfg, base = load_config(EX)
    problem = cfg.problem.build(base)
    assert len(problem.nodes) == 4 and problem.distance("A", "B") == 10
    plan = registry.resolve(
        cfg.algorithm, cfg.params, {k: v.model_dump() for k, v in cfg.slots.items()}
    )
    assert plan.slots["routing"].impl.name == "shortest_path"  # default applied
    assert plan.slots["clustering"].params.capacity == 10


def test_unknown_method_lists_options():
    with pytest.raises(ConfigError, match="esau_williams"):
        registry.resolve("mentor", {}, {"clustering": {"method": "nope"}})


def test_bad_param_rejected():
    with pytest.raises(ConfigError):
        registry.resolve("mentor", {"alpha": 3})
    with pytest.raises(ConfigError):
        registry.resolve("mentor", {"typo": 1})


def test_describe_is_json_ready():
    import json

    json.dumps(registry.describe("mentor"))

import sys
from pathlib import Path

import pytest

from sand_mcp import registry
from sand_mcp.registry import ConfigError

EX = Path(__file__).parent.parent / "examples"
sys.path.insert(0, str(EX))
import run_ew  # noqa: E402


def test_example_runs_and_is_valid(tmp_path):
    cfg = (EX / "ew_example.yaml").read_text().replace("plot: out/ew_example.png", "")
    (tmp_path / "ew_nodes.csv").write_text((EX / "ew_nodes.csv").read_text())
    (tmp_path / "c.yaml").write_text(cfg)
    tree, rows = run_ew.main(tmp_path / "c.yaml")
    assert len(tree) == 12  # 13 nodes -> 12 edges
    for cap, n_branches, max_load, cost in rows:
        assert max_load <= cap
    # regression snapshot of the heuristic's output at capacity 5
    from sand_mcp.config import ProblemSpec
    import yaml
    problem = ProblemSpec.model_validate(yaml.safe_load(cfg)["problem"]).build(tmp_path)
    brs = run_ew.branches(problem, tree, "O")
    assert brs == [["n1", "n12", "n3"], ["n10", "n9"], ["n11", "n4", "n5"],
                   ["n2"], ["n6"], ["n7", "n8"]]


def test_bind_slot_errors():
    with pytest.raises(ConfigError, match="esau_williams"):
        registry.bind_slot("cmst", "nope")
    with pytest.raises(ConfigError):
        registry.bind_slot("cmst", "esau_williams", {"capacity": 5})  # center missing

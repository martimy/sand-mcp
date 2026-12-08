import json
from pathlib import Path

import pytest

from sand_mcp import registry
from sand_mcp.__main__ import main
from sand_mcp.config import run_file
from sand_mcp.registry import ConfigError

EX = Path(__file__).parent.parent / "examples" / "centralized.yaml"


@pytest.fixture(scope="module")
def sol():
    return run_file(EX, write=False)


def test_end_to_end_matches_earlier_example(sol):
    # one line type at 1.0/unit distance == the plain Esau-Williams objective
    assert sol.algorithm == "centralized_tree" and sol.slots_used == {"tree": "esau_williams"}
    assert sol.total_cost == pytest.approx(288.3, abs=0.05)
    assert sol.metrics["star_cost"] == pytest.approx(441.6, abs=0.05)
    assert sol.metrics["branches"] == 6 and sol.metrics["max_branch_load"] <= 5


def test_flows_and_routes_are_consistent(sol):
    assert len(sol.links) == 12
    into_center = sum(l.flow for l in sol.links if l.b == "O")
    assert into_center == pytest.approx(sum(w for w in [2, 1, 2, 1, 2, 1, 3, 1, 2, 1, 2, 1]))
    assert sol.total_cost == pytest.approx(sum(l.cost for l in sol.links))
    assert all(l.flow <= l.capacity for l in sol.links)
    assert len(sol.routes) == 12 and all(r[-1] == "O" for r in sol.routes.values())
    assert sol.routes["n12->O"] == ["n12", "n3", "n1", "O"]


def test_inherited_params_conflict_is_rejected():
    with pytest.raises(ConfigError, match="conflicts"):
        registry.resolve("centralized_tree", {"center": "O", "capacity": 5},
                         {"tree": {"method": "esau_williams", "params": {"capacity": 9}}})
    # same value is fine
    registry.resolve("centralized_tree", {"center": "O", "capacity": 5},
                     {"tree": {"method": "esau_williams", "params": {"capacity": 5}}})


def test_linear_tariff_is_rejected(tmp_path):
    cfg = EX.read_text().replace("type: discrete", "type: linear\n    cost_per_unit: 1.0") \
        .replace("    options:\n      - {capacity: 5, cost_per_distance: 1.0}\n", "")
    (tmp_path / "ew_nodes.csv").write_text((EX.parent / "ew_nodes.csv").read_text())
    (tmp_path / "c.yaml").write_text(cfg)
    with pytest.raises(ValueError, match="discrete tariff"):
        run_file(tmp_path / "c.yaml", write=False)


def test_two_line_types_choose_cheapest_that_fits(tmp_path):
    cfg = EX.read_text().replace("      - {capacity: 5, cost_per_distance: 1.0}",
                                 "      - {capacity: 2, cost_per_distance: 0.6}\n"
                                 "      - {capacity: 5, cost_per_distance: 1.0}")
    (tmp_path / "ew_nodes.csv").write_text((EX.parent / "ew_nodes.csv").read_text())
    (tmp_path / "c.yaml").write_text(cfg)
    s = run_file(tmp_path / "c.yaml", write=False)
    for l in s.links:
        assert l.capacity == (2 if l.flow <= 2 else 5)
    assert s.total_cost < 288.3  # light links now use the cheaper line


def test_cli(tmp_path, capsys):
    out = tmp_path / "s.json"
    assert main(["run", str(EX), "-o", str(out)]) == 0
    assert json.loads(out.read_text())["algorithm"] == "centralized_tree"
    assert "total cost" in capsys.readouterr().out
    assert main(["list"]) == 0 and "centralized_tree" in capsys.readouterr().out
    assert main(["describe", "centralized_tree"]) == 0
    assert json.loads(capsys.readouterr().out)["slots"]["tree"]["inherits"] == ["center", "capacity"]
    assert main(["describe", "nope"]) == 2
    assert main(["run", str(tmp_path / "missing.yaml")]) == 2

import asyncio
import json
import shutil
import sys
from pathlib import Path

import pytest
from mcp.client.client import Client, StdioServerParameters

from sand_mcp.server import mcp

EX = Path(__file__).parent.parent / "examples"
DISCRETE5 = {"type": "discrete", "options": [{"capacity": 5, "cost_per_distance": 1.0}]}


def call(name, args=None, server=mcp):
    async def go():
        async with Client(server) as c:
            r = await c.call_tool(name, args or {})
            return r.is_error, (r.structured_content or r.content[0].text)

    return asyncio.run(go())


def test_tools_prompt_and_instructions_are_exposed():
    async def go():
        async with Client(mcp) as c:
            tools = {t.name for t in (await c.list_tools()).tools}
            prompts = {p.name for p in (await c.list_prompts()).prompts}
            return tools, prompts, c.server_info.name, c.instructions

    tools, prompts, name, instructions = asyncio.run(go())
    assert tools == {"list_algorithms", "describe_algorithm", "describe_slot_method",
                     "get_input_formats", "validate_inputs", "run_algorithm", "run_config_file"}
    assert prompts == {"design_network"} and name == "sand-mcp" and "list_algorithms" in instructions


def test_discovery_tools():
    err, out = call("list_algorithms")
    assert not err
    names = {a["name"]: a for a in out["algorithms"]}
    assert set(names) == {"bin_packing", "centralized_tree", "concentrator_location", "loop_design", "terminal_assignment", "terminal_clustering", "tree_routing"}
    tree = names["centralized_tree"]["slots"]["tree"]
    assert tree["default"] == "esau_williams" and "sharma" in tree["methods"]
    assert tree["inherits_from_params"] == ["center", "capacity"]
    assert "mst" in out["slot_methods"]["backbone"]

    err, out = call("describe_algorithm", {"name": "centralized_tree"})
    assert not err and out["params_schema"]["required"] == ["center", "capacity"]
    err, out = call("describe_slot_method", {"kind": "cmst", "method": "sharma"})
    assert not err and "iterate_starts" in out["params_schema"]["properties"]

    err, msg = call("describe_algorithm", {"name": "nope"})
    assert err and "tree_routing" in msg                      # the error lists the valid choices
    err, msg = call("describe_slot_method", {"kind": "cmst", "method": "nope"})
    assert err and "esau_williams" in msg


def test_input_formats_describe_the_problem_schema():
    err, out = call("get_input_formats")
    assert not err and "nodes" in out["problem_schema"]["properties"]
    assert set(out["csv_formats"]) == {"nodes", "demands", "link_costs"}


def test_run_centralized_tree_from_csv_matches_the_library():
    args = {"algorithm": "centralized_tree", "base_dir": str(EX),
            "problem": {"nodes": "ew_nodes.csv", "tariff": DISCRETE5},
            "params": {"center": "O", "capacity": 5}}
    err, out = call("run_algorithm", args)
    assert not err and out["total_cost"] == pytest.approx(288.29, abs=0.01)
    assert out["slots_used"] == {"tree": "esau_williams"} and len(out["links"]) == 12
    # swapping the slot method is just another argument
    err, out = call("run_algorithm", {**args, "slots": {"tree": {"method": "sharma", "params": {"iterate_starts": True}}}})
    assert not err and out["slots_used"] == {"tree": "sharma"}


def test_run_tree_routing_from_inline_data():
    nodes = [{"id": "A", "x": 0, "y": 0}, {"id": "B", "x": 10, "y": 0},
             {"id": "C", "x": 10, "y": 8}, {"id": "D", "x": 0, "y": 9}]
    demands = [{"src": "A", "dst": "B", "volume": 2}, {"src": "A", "dst": "C", "volume": 1.5},
               {"src": "D", "dst": "C", "volume": 1}]
    problem = {"nodes": nodes, "demands": demands, "max_utilization": 0.8,
               "tariff": {"type": "linear", "cost_per_unit": 0.01}}
    err, out = call("run_algorithm", {"algorithm": "tree_routing", "problem": problem})
    assert not err and out["total_cost"] == pytest.approx(0.925)
    assert out["routes"]["D->C"] == ["D", "A", "B", "C"]
    err, msg = call("run_algorithm", {"algorithm": "tree_routing", "problem": {**problem, "max_hops": 2}})
    assert err and "max_hops=2" in msg


def test_book_example_with_explicit_costs_via_config_file():
    err, out = call("run_config_file", {"config_path": str(EX / "centralized_tree_explicit_costs.yaml")})
    assert not err and out["total_cost"] == 35


def test_validate_inputs_reports_problems_in_plain_words():
    good = {"algorithm": "centralized_tree", "base_dir": str(EX),
            "problem": {"nodes": "ew_nodes.csv", "tariff": DISCRETE5},
            "params": {"center": "O", "capacity": 5}}
    err, out = call("validate_inputs", good)
    assert not err and out["valid"] and out["nodes"] == 13 and out["slots"]["tree"]["method"] == "esau_williams"
    assert out["slots"]["tree"]["params"]["capacity"] == 5     # inherited from the algorithm params

    bad_method = {**good, "slots": {"tree": {"method": "nope"}}}
    err, msg = call("validate_inputs", bad_method)
    assert err and "esau_williams" in msg
    err, msg = call("validate_inputs", {**good, "params": {"center": "O", "capacity": -1}})
    assert err and "capacity" in msg
    err, msg = call("validate_inputs", {**good, "problem": {"nodes": "missing.csv", "tariff": DISCRETE5}})
    assert err and "missing.csv" in msg


def test_save_to_and_the_root_restriction(tmp_path, monkeypatch):
    for f in ("centralized_tree_explicit_costs.yaml", "six_node_network_nodes.csv", "six_node_network_costs.csv"):
        shutil.copy(EX / f, tmp_path / f)
    monkeypatch.setenv("SAND_MCP_ROOT", str(tmp_path))
    cfg = str(tmp_path / "centralized_tree_explicit_costs.yaml")
    err, out = call("run_config_file", {"config_path": cfg, "save_to": "out/sol.json"})
    assert not err and json.loads(Path(out["saved_to"]).read_text())["total_cost"] == 35
    assert Path(out["saved_to"]).is_relative_to(tmp_path)

    err, msg = call("run_config_file", {"config_path": cfg, "save_to": "../escape.json"})
    assert err and "SAND_MCP_ROOT" in msg and not (tmp_path.parent / "escape.json").exists()
    err, msg = call("run_config_file", {"config_path": str(EX / "centralized.yaml")})
    assert err and "SAND_MCP_ROOT" in msg
    err, msg = call("run_algorithm", {"algorithm": "tree_routing", "base_dir": str(EX),
                                      "problem": {"nodes": "routing_nodes.csv", "tariff": DISCRETE5}})
    assert err and "SAND_MCP_ROOT" in msg


def test_real_stdio_server_via_the_cli_entry_point():
    server = StdioServerParameters(command=sys.executable, args=["-m", "sand_mcp", "serve"])
    err, out = call("list_algorithms", server=server)
    assert not err and {a["name"] for a in out["algorithms"]} == {"bin_packing", "centralized_tree", "concentrator_location", "loop_design", "terminal_assignment", "terminal_clustering", "tree_routing"}


def test_location_problem_from_csv_with_explicit_costs():
    problem = {"nodes": "concentrator_location_nodes.csv", "link_costs": "concentrator_location_costs.csv",
               "distance_metric": "explicit"}
    args = {"algorithm": "concentrator_location", "base_dir": str(EX), "problem": problem,
            "params": {"center": "0"}, "slots": {"location": {"method": "drop"}}}
    err, out = call("run_algorithm", args)
    assert not err and out["total_cost"] == 367 and out["concentrators"] == ["5", "9"]
    err, out = call("run_algorithm", {**args, "slots": {"location": {"method": "relaxation"}}})
    assert not err and out["metrics"]["lower_bound"] == 367
    err, msg = call("run_algorithm", {**args, "params": {}, "slots": {"location": {"method": "add"}}})
    assert err and "needs a center" in msg                       # the message says what to fix
    err, out = call("run_algorithm", {"algorithm": "terminal_clustering", "base_dir": str(EX),
                                      "problem": {"nodes": "terminal_clustering_nodes.csv"},
                                      "slots": {"clustering": {"method": "com", "params": {
                                          "n_clusters": 3, "weight_limit": 4, "cost_factor": 0.5,
                                          "cost_rounding": "trunc"}}}})
    assert not err and len(out["concentrators"]) == 3


def test_terminal_assignment_through_the_server():
    problem = {"nodes": "terminal_assignment_nodes.csv", "link_costs": "terminal_assignment_costs.csv", "distance_metric": "explicit"}
    args = {"algorithm": "terminal_assignment", "base_dir": str(EX), "problem": problem}
    err, out = call("run_algorithm", {**args, "slots": {"assignment": {"method": "optimal"}}})
    assert not err and out["total_cost"] == 15 and out["metrics"]["max_load"] == 2
    err, out = call("run_algorithm", {**args, "slots": {"assignment": {"method": "greedy", "params": {"exchange": True}}}})
    assert not err and out["total_cost"] == 15


def test_bin_packing_and_loops_through_the_server():
    err, out = call("run_algorithm", {"algorithm": "bin_packing", "base_dir": str(EX), "params": {"capacity": 20},
                                      "problem": {"nodes": "bin_packing_nodes.csv", "distance_metric": "explicit"},
                                      "slots": {"packing": {"method": "first_fit"}}})
    assert not err and out["metrics"]["lines"] == 3
    err, out = call("run_config_file", {"config_path": str(EX / "loop_design_explicit_costs.yaml")})
    assert not err and out["algorithm"] == "loop_design" and out["metrics"]["loops"] >= 1

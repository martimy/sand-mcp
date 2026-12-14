"""MCP server: lets an AI assistant discover, configure and run the network design algorithms.

Start it with ``sand-mcp serve`` (stdio) or ``sand-mcp serve --transport streamable-http``.
Set SAND_MCP_ROOT to a directory to confine every file the server reads or writes to it.
"""
import os
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import yaml
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from . import __version__, registry
from .config import ProblemSpec, RunConfig, SlotChoice, load_config, plan_for, solve

INSTRUCTIONS = """\
Telecommunications network design algorithms (after Kershenbaum's textbook).
Typical workflow: list_algorithms -> get_input_formats -> validate_inputs -> run_algorithm.
- An algorithm (e.g. centralized_tree) has parameters and named slots; each slot is filled by a
  chosen method (e.g. tree: esau_williams | greedy | unified | sharma). Use describe_algorithm and
  describe_slot_method to see the exact parameters and defaults.
- Give the problem inline (nodes as a list of objects) or as CSV file paths. Node ids are text:
  keep numeric ids as strings, e.g. "0".
- Results are heuristic designs: report costs in the units of the tariff or link costs, and say
  which method and parameters produced them.
"""

mcp = MCPServer("sand-mcp", instructions=INSTRUCTIONS, version=__version__)


# ------------------------------------------------------------------ helpers ----
def _root() -> Path | None:
    r = os.environ.get("SAND_MCP_ROOT")
    return Path(r).expanduser().resolve() if r else None


def _allowed(path: Path) -> Path:
    path = path.expanduser().resolve()
    root = _root()
    if root is not None and not path.is_relative_to(root):
        raise ToolError(f"path {path} is outside SAND_MCP_ROOT ({root})")
    return path


def _base(base_dir: str | None) -> Path:
    return _allowed(Path(base_dir) if base_dir else (_root() or Path.cwd()))


@contextmanager
def _friendly():
    """Turn library errors into tool errors whose message the assistant can act on."""
    try:
        yield
    except ToolError:
        raise
    except (ValueError, FileNotFoundError, KeyError, yaml.YAMLError) as e:
        raise ToolError(str(e).strip() or type(e).__name__) from None
    except Exception as e:  # a bug, not bad input: still return something readable
        raise ToolError(f"internal error ({type(e).__name__}): {e}") from None


def _check_files(spec: ProblemSpec, base: Path) -> None:
    for src in (spec.nodes, spec.demands, spec.link_costs):
        if isinstance(src, Path):
            _allowed(base / src)


def _config(algorithm, problem, params, slots) -> RunConfig:
    return RunConfig(problem=problem, algorithm=algorithm, params=params or {}, slots=slots or {})


def _save(sol, save_to: str | None, base: Path) -> dict[str, Any]:
    out = sol.model_dump()
    if save_to:
        dest = _allowed(base / save_to)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(sol.model_dump_json(indent=2))
        out["saved_to"] = str(dest)
    return out


# -------------------------------------------------------------- discovery ----
@mcp.tool()
def list_algorithms() -> dict[str, object]:
    """List the algorithms (with their slots and the methods each slot accepts) and every slot method."""
    algorithms = []
    for name, description in registry.algorithm_descriptions().items():
        slots = registry.describe(name)["slots"]
        algorithms.append({
            "name": name,
            "description": description,
            "slots": {s: {"default": v["default"], "methods": sorted(v["choices"]),
                          "inherits_from_params": v["inherits"]} for s, v in slots.items()},
        })
    return {"algorithms": algorithms, "slot_methods": registry.list_slot_methods()}


@mcp.tool()
def describe_algorithm(name: str) -> dict[str, object]:
    """Parameters (JSON Schema) and slot choices of one algorithm, e.g. centralized_tree."""
    with _friendly():
        if name not in registry.list_algorithms():
            raise ToolError(f"unknown algorithm {name!r}; available: {registry.list_algorithms()}")
        return registry.describe(name)


@mcp.tool()
def describe_slot_method(kind: str, method: str) -> dict[str, object]:
    """Parameters (JSON Schema) of one slot method, e.g. kind='cmst', method='sharma'."""
    with _friendly():
        try:
            return registry.describe_slot(kind, method)
        except registry.ConfigError as e:
            raise ToolError(str(e)) from None


@mcp.tool()
def get_input_formats() -> dict[str, object]:
    """How to describe a problem: the JSON Schema of the `problem` argument, CSV layouts, and rules."""
    return {
        "problem_schema": ProblemSpec.model_json_schema(),
        "csv_formats": {
            "nodes": "header id,x,y,weight,terminal,site_cost,site_capacity; only id is required; x,y are needed "
                     "for euclidean/manhattan metrics, com and sharma; weight defaults to 0; terminal defaults to true",
            "demands": "header src,dst,volume; one row per directed demand; volume > 0",
            "link_costs": "header a,b,cost; one row per available link (symmetric); a pair that is not listed "
                          "has no link; used with distance_metric: explicit",
        },
        "notes": [
            "nodes/demands/link_costs may be inline lists or CSV paths (relative paths resolve against base_dir).",
            "Node ids are text; write numeric ids as strings, e.g. \"0\".",
            "distance_metric is euclidean, manhattan, or explicit (then link_costs is required).",
            "tariff.type 'linear': cost = flow x cost_per_unit x distance. "
            "'discrete': line types {capacity, cost_per_distance}; each link gets the cheapest line that fits.",
            "centralized_tree needs a discrete tariff; node 'weight' is the traffic sent to the center, "
            "and params {center, capacity} (capacity = max total weight per branch).",
            "tree_routing needs demands; max_hops, if set, is enforced.",
            "concentrator_location: terminals are the nodes with terminal=true (default) except the center; "
            "candidate concentrator sites are the nodes with site_cost set (cost includes the line to the center; "
            "optional site_capacity). The cost of linking terminal i to site j is the link cost or distance; a node that "
            "is both terminal and site connects to itself at cost 0. add needs params.center and supports capacity; "
            "drop and relaxation are uncapacitated; relaxation also reports a lower bound.",
            "terminal_assignment: the concentrators are the nodes with site_capacity (or site_cost) set; give terminals a "
            "weight (for example 1 when a concentrator holds a number of terminals) so capacities bind. Methods: greedy "
            "(any weights; alpha, exchange) and optimal (equal weights, provably least cost).",
            "bin_packing: packs terminal weights onto lines of params.capacity (first_fit, best_fit, worst_fit); "
            "loop_design: Clarke-Wright loops through params.center (slots.loops.params: max_nodes, tsp none|two_opt|exact).",
            "cmst methods for centralized_tree: esau_williams, greedy, unified, sharma, hybrid, prim, martin, vam, weight.",
            "terminal_clustering needs x,y; choose slots.clustering.method 'com' and give n_clusters, weight_limit, "
            "cost_factor (cost_rounding 'trunc' reproduces the book's integer arithmetic).",
            "tariff is optional: concentrator_location and terminal_clustering do not use one.",
            "Sharma's sweep needs x and y for every node.",
        ],
    }


# -------------------------------------------------------------------- run ----
@mcp.tool()
def validate_inputs(
    algorithm: str,
    problem: ProblemSpec,
    params: dict[str, Any] | None = None,
    slots: dict[str, SlotChoice] | None = None,
    base_dir: str | None = None,
) -> dict[str, object]:
    """Check a problem, algorithm, params and slot choices without running anything."""
    with _friendly():
        base = _base(base_dir)
        _check_files(problem, base)
        built, plan = plan_for(_config(algorithm, problem, params, slots), base)
        return {
            "valid": True,
            "algorithm": algorithm,
            "nodes": len(built.nodes),
            "demands": len(built.demands),
            "params": plan.params.model_dump(),
            "slots": {s: {"method": b.impl.name, "params": b.params.model_dump()} for s, b in plan.slots.items()},
        }


@mcp.tool()
def run_algorithm(
    algorithm: str,
    problem: ProblemSpec,
    params: dict[str, Any] | None = None,
    slots: dict[str, SlotChoice] | None = None,
    base_dir: str | None = None,
    save_to: str | None = None,
) -> dict[str, object]:
    """Run an algorithm on a problem and return the solution: links (flow, capacity, cost), routes,
    total_cost, metrics and the slot methods used. Optionally save the JSON to `save_to`
    (relative to base_dir)."""
    with _friendly():
        base = _base(base_dir)
        _check_files(problem, base)
        return _save(solve(_config(algorithm, problem, params, slots), base), save_to, base)


@mcp.tool()
def run_config_file(config_path: str, save_to: str | None = None) -> dict[str, object]:
    """Run a YAML configuration file on this machine (as used by `sand-mcp run`) and return the solution."""
    with _friendly():
        path = _allowed(Path(config_path))
        cfg, base = load_config(path)
        _check_files(cfg.problem, base)
        return _save(solve(cfg, base), save_to, base)


@mcp.prompt()
def design_network(goal: str = "") -> str:
    """Guide for designing a network with these tools."""
    return (
        f"Help me design a network. {('Goal: ' + goal) if goal else ''}\n"
        "1. Call list_algorithms and pick the algorithm that fits (say why).\n"
        "2. Call get_input_formats, then ask me for any missing data (nodes, demands or weights, "
        "tariff, capacities).\n"
        "3. Call validate_inputs; fix problems with me before running.\n"
        "4. Call run_algorithm. If useful, rerun with other slot methods and compare the costs.\n"
        "5. Summarize the design: cost, branches or links, utilization, and any caveats."
    )


def serve(transport: str = "stdio", host: str = "127.0.0.1", port: int = 8000) -> None:
    if transport == "stdio":
        mcp.run("stdio")
    else:
        mcp.run("streamable-http", host=host, port=port)

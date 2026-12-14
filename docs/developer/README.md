# sand-mcp developer guide

This directory documents the implementation for people who need to change it: add an
algorithm, add a slot method, fix a solver bug, extend the MCP server, or understand why a
configuration behaves the way it does.

The public-facing overview is the repository [README](../../README.md). These pages go one
level deeper and follow the code as it exists now.

> **Status:** alpha. Public interfaces may still change. The documentation describes the
> current implementation, not a frozen API contract.

## What the project is

`sand-mcp` implements telecommunications network-design algorithms from Aaron
Kershenbaum's *Telecommunications Network Design Algorithms*. It exposes the same core
library through three front ends:

| Front end | Entry point | Best for |
|---|---|---|
| Python library | `sand_mcp` package | embedding algorithms in scripts or other services |
| CLI | `sand-mcp` / `python -m sand_mcp` | running YAML configurations and inspecting schemas |
| MCP server | `sand-mcp serve` | letting an AI assistant discover, validate and run designs |

The current algorithm families are:

- capacitated tree design: `centralized_tree`
- a baseline tree + routed demands design: `tree_routing`
- concentrator location: `concentrator_location`
- terminal clustering: `terminal_clustering`
- terminal assignment: `terminal_assignment`
- bin packing: `bin_packing`
- loop design: `loop_design`

Each top-level algorithm is assembled from one or more **slots**; each slot is filled by a
named **slot method**. For example, `centralized_tree` has a `tree` slot whose methods are
`esau_williams`, `greedy`, `unified`, `sharma`, `hybrid`, `prim`, `martin`, `vam`, and
`weight`.

## The 30-second mental model

```text
YAML file / MCP call / Python
            │
            ▼
     ProblemSpec / RunConfig       (pydantic, input shape)
            │  build()
            ▼
         Problem                  (validated domain data)
            │
            │  registry.resolve(algorithm, params, slot choices)
            ▼
          Plan                    (validated params + BoundSlots)
            │  run(problem)
            ▼
    algorithm function            (problem, params, slots)
            │
            ▼
        Solution                  (links, routes, cost, metrics, assignment)
            │
            ▼
       JSON / CLI output / MCP tool result
```

Every run has the same shape:

1. **Describe the problem.** Nodes, optional demands, tariff, distance metric, optional
   explicit link costs, and design parameters.
2. **Choose an algorithm and its slots.** The registry validates the names and parameters
   and binds the chosen methods.
3. **Run it.** The top-level algorithm calls its bound slots, builds a `Solution`, and the
   registry records which methods were used in `Solution.slots_used`.
4. **Serialize or adapt it.** The CLI writes JSON; the MCP server returns a JSON-compatible
   dict; Python callers get a `Solution` model.

A minimal library call:

```python
import sand_mcp  # imports the bundled modules, which registers algorithms and slots
from sand_mcp.graph import mst
from sand_mcp.models import Node, Problem, LinearTariff

problem = Problem(
    nodes=[Node(id="A", x=0, y=0), Node(id="B", x=10, y=0), Node(id="C", x=10, y=8)],
    tariff=LinearTariff(cost_per_unit=0.01),
)

print(mst(problem))  # [('A', 'B'), ('B', 'C')]
```

Importing `sand_mcp` matters for registry-based calls. The individual algorithm modules
register themselves as a side effect of import; see
[architecture.md](architecture.md#registration-and-import-side-effects).

## Key concepts

| Concept | Code | Meaning |
|---|---|---|
| Problem | `models.Problem` | Validated nodes, demands, tariff, distance rules and design limits. Immutable in practice; algorithms do not edit it. |
| Node role | `models.Node` | `terminal`, `site_cost` and `site_capacity` let one node be a terminal, a candidate concentrator, or both. |
| Tariff | `LinearTariff` / `DiscreteTariff` | Converts flow and link length into capacity and cost. Optional for algorithms that do not price links. |
| Top-level algorithm | `@algorithm(...)` | A named design procedure that consumes a `Problem` and returns a `Solution`. |
| Slot kind | `SlotDecl("cmst", ...)` | A named extension point. The kind decides the method's calling convention and return type. |
| Slot method | `@slot_impl("cmst", "sharma", ...)` | One concrete implementation of a slot kind. |
| Plan | `registry.Plan` | Validated algorithm params plus bound slot methods, ready to run. |
| Bound slot | `registry.BoundSlot` | A slot method with its validated params already attached; callable like a function. |
| Solution | `models.Solution` | Uniform output: links, routes, total cost, metrics, used slots, and optional assignment/concentrators. |

## Repository map

```text
src/sand_mcp/
  models.py        domain models and validation
  registry.py      algorithm/slot registration, resolution, descriptions
  config.py        YAML/CSV loading and the ProblemSpec -> Problem pipeline
  graph.py         graph algorithms: MST, shortest paths, flows, components
  cmst.py          capacitated tree methods (Esau-Williams, greedy, unified, Sharma)
  variants.py      Unified-family variants (prim, martin, vam, weight, hybrid)
  centralized.py   centralized_tree top-level algorithm
  tree_routing.py  tree_routing top-level algorithm
  location.py      concentrator location + COM clustering
  assignment.py    terminal assignment (greedy and optimal augmenting paths)
  binpack.py       first-fit / best-fit / worst-fit bin packing
  loops.py         Clarke-Wright loop design and optional TSP improvement
  server.py        MCP server, tools and prompt
  __main__.py      CLI
  __init__.py      version and registration imports
examples/          runnable YAML/CSV examples, mostly from the book
tests/             pytest suite, including book regressions and property tests
docs/developer/    this guide
dev/               scratch/planning files, not part of the installed package
```

The algorithms receive a `Problem` and return a `Solution` (or a slot-specific return
value). They do not read files, parse YAML, or write JSON. File and network I/O live in
`config.py`, `__main__.py`, and `server.py`. Keep that separation when adding code.

## Recommended reading order

The pages are arranged from high level to task-oriented detail:

1. **[README.md](README.md)** — this page: purpose, mental model, map and quick start.
2. **[architecture.md](architecture.md)** — layers, request lifecycle, registry internals,
   call conventions and extension points.
3. **[domain-model.md](domain-model.md)** — `Problem`, `Solution`, node roles, tariffs,
   distance metrics, sparse link tables and YAML/CSV conversion.
4. **[algorithms.md](algorithms.md)** — catalog of every top-level algorithm and slot method,
   including inputs, return types, metrics and current limitations.
5. **[extending.md](extending.md)** — recipes for adding slot methods, top-level algorithms,
   slot kinds, MCP tools, examples and tests.
6. **[mcp-server.md](mcp-server.md)** — server tools, transports, sandboxing, error handling
   and how to extend the server.
7. **[testing-and-debugging.md](testing-and-debugging.md)** — how the suite is organized,
   how to run and add tests, and how to debug a failing design.
8. **[examples.md](examples.md)** — the example catalog, expected book results and how to
   add a new example.

A reader who only wants to add one algorithm should read the first four pages, then jump to
[extending.md](extending.md#recipe-1-add-a-slot-method).

## Developer quick start

```bash
# from a clone of the repository
pip install -e ".[dev,plot]"
pytest

# inspect what is registered
sand-mcp list
sand-mcp describe centralized_tree
sand-mcp describe cmst/sharma

# run an example
sand-mcp run examples/centralized.yaml

# start the MCP server over stdio
sand-mcp serve
```

`pytest` uses `testpaths = ["tests"]` from `pyproject.toml`. The `plot` extra is only needed
by the standalone `examples/run_ew.py` script.

For a quick Python check:

```python
import sand_mcp
from sand_mcp import registry

print(registry.list_algorithms())
print(registry.list_slot_methods())
```

## Design principles

These principles explain most code decisions and are worth preserving:

- **Configuration is validated before execution.** Pydantic models reject unknown keys,
   bad ranges and inconsistent problems. Errors should name the offending key and list valid
   choices.
- **Algorithms are selected by name.** The registry, CLI, MCP server and JSON schema output
   all derive from the same decorators. Adding a method should not require a central switch.
- **Slots have stable contracts.** A slot kind defines a calling convention and return type.
   A top-level algorithm should not care which method fills a slot.
- **The domain layer is pure.** `Problem` in, result out. No file I/O or environment access
   inside algorithms.
- **Outputs are deterministic.** Canonical edge ordering, sorted output lists and explicit
   tie-breakers make tests and comparisons meaningful.
- **Missing links are meaningful.** With explicit costs, an unlisted pair has no link and
   costs infinity. Algorithms must use `Problem.linked()` / `linked_pairs()` rather than
   assuming a complete graph.
- **Book examples are regression tests.** Where the book provides numbers, tests pin them.
   Where it does not, tests use independent reference implementations or brute force.

## Where to make a change

| Goal | Start here |
|---|---|
| Add a method to an existing slot (for example a new `cmst`) | [extending.md: add a slot method](extending.md#recipe-1-add-a-slot-method) |
| Add a complete design procedure | [extending.md: add a top-level algorithm](extending.md#recipe-2-add-a-top-level-algorithm) |
| Add a new kind of plug-in (new return type) | [extending.md: add a slot kind](extending.md#recipe-3-add-a-new-slot-kind) |
| Add an input field or node role | [domain-model.md](domain-model.md) and `models.py` |
| Add a YAML/CSV format or output target | `config.py` and [domain-model.md](domain-model.md#configuration-layer) |
| Add an MCP tool or prompt | [mcp-server.md: extending the server](mcp-server.md#extending-the-server) |
| Fix a solver or reproduce a book result | [testing-and-debugging.md](testing-and-debugging.md) and `tests/` |
| Add a runnable example | [examples.md](examples.md) and `examples/` |

## Scope and non-goals

The package is deliberately small and teaching-oriented. Many methods are heuristics with
`O(n^3)` exhaustive searches or simple greedy rules; the code prioritizes clarity and
book fidelity over large-instance performance. The current limitations are listed at the
end of [algorithms.md](algorithms.md#current-limitations). In particular, delay-based
routing/capacity assignment and mesh topology optimization are not implemented yet, and
dual-homed loops are out of scope for `loop_design`.

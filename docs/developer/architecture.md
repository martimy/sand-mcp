# Architecture

This page describes how a request becomes a design: the layers, the registry that binds
named components, the calling conventions between them, and the invariants the code relies
on. Read [README.md](README.md) first if you have not seen the mental model.

## Layers and dependency direction

```text
                    ┌──────────────────────────────────────────┐
   front ends       │  __main__.py (CLI)   server.py (MCP)     │
                    └───────────────┬──────────────────────────┘
                                    │
                    ┌───────────────▼──────────────────────────┐
   configuration    │  config.py: YAML/CSV → Problem + Plan    │
                    └───────────────┬──────────────────────────┘
                                    │
                    ┌───────────────▼──────────────────────────┐
   orchestration    │  registry.py: named algorithms and slots │
                    └───────────────┬──────────────────────────┘
                                    │
                    ┌───────────────▼──────────────────────────┐
   algorithms       │  centralized, tree_routing, location,     │
                    │  assignment, binpack, cmst, graph, loops │
                    └───────────────┬──────────────────────────┘
                                    │
                    ┌───────────────▼──────────────────────────┐
   domain           │  models.py: Problem, Solution, Node, ...  │
                    └──────────────────────────────────────────┘
```

Dependencies point downward. `models.py` knows nothing about the registry or algorithms.
Algorithm modules import models, the registry and (for shared helpers) each other.
`config.py`, `__main__.py` and `server.py` are the only modules that touch files, YAML,
CSV or transports.

That separation is deliberate: a slot method receives a fully validated `Problem` and
returns a plain Python value. It must not read files, write JSON or inspect environment
variables. If a method needs new input, add it to the domain model or its params model
instead.

## Registration and import side effects

There is no central table of algorithms. Each module registers itself when imported:

```python
@algorithm("centralized_tree", CentralizedTreeParams, slots={...})
def centralized_tree(problem, params, slots) -> Solution: ...

@slot_impl("cmst", "esau_williams", EsauWilliamsParams)
def esau_williams(problem, edges=None, *, params=None) -> list[Edge]: ...
```

The decorators write into two module-level dictionaries in `registry.py`:

```python
_ALGORITHMS: dict[str, AlgorithmSpec]
_SLOT_IMPLS: dict[str, dict[str, SlotImpl]]   # kind -> method name -> impl
```

`src/sand_mcp/__init__.py` imports every module that registers something:

```python
from . import assignment, binpack, centralized, cmst, graph, location, loops, tree_routing, variants
```

Consequences to keep in mind:

- **Import `sand_mcp` before using registry calls.** Importing a submodule directly also
  runs the package `__init__`, so `from sand_mcp.cmst import greedy` registers everything.
- **Registration is global and last-wins.** Registering the same algorithm name or the same
  `(kind, method)` pair twice silently replaces the earlier one. Names are not namespaced by
  module. Be careful when adding a method: `greedy` exists under both `cmst` and `assignment`
  because the kind distinguishes them, but a second `greedy` in the same kind would shadow
  the first.
- **Adding a new module means editing `__init__.py`.** Otherwise the CLI, MCP server and
  `registry.list_*` will not see it, even though direct imports work.
- **The CLI imports `server` lazily.** `sand-mcp serve` imports `sand_mcp.server` only in
  that branch, so ordinary commands do not load the MCP dependency stack. A new front end
  should follow the same pattern.

## Request lifecycle

All three front ends converge on the same four steps.

### 1. Describe the problem

For YAML, `config.load_config` parses the file and validates it with `RunConfig`.
`RunConfig.problem` is a `ProblemSpec`, whose `build(base)` turns CSV paths into `Node`,
`Demand` and `PairCost` lists and then constructs a `Problem`. Relative CSV paths resolve
against the directory containing the YAML file.

For MCP, the `problem` argument is itself a `ProblemSpec`; `base_dir` supplies the
directory for relative paths.

For Python, construct `Problem` directly.

### 2. Resolve the algorithm and its slots

`registry.resolve(name, params, slot_choices)` returns a `Plan`:

```python
@dataclass
class Plan:
    spec: AlgorithmSpec
    params: BaseModel
    slots: dict[str, BoundSlot]

    def run(self, problem: Problem) -> Solution: ...
```

Resolution performs these checks in order:

1. The algorithm name exists.
2. The algorithm params validate against `AlgorithmSpec.params_model`.
3. Every supplied slot name exists on the algorithm (typos are rejected, not ignored).
4. For each declared slot, the chosen method is known for that slot's kind. If no choice was
   supplied, `SlotDecl.default` is used; a default of `None` makes the slot mandatory.
5. The slot params validate against the method's params model, after inheritance.

Errors are `registry.ConfigError`, a `ValueError` subclass, and they list valid choices:

```text
centralized_tree.tree: unknown method 'foo'; options: ['esau_williams', 'greedy', ...]
```

### 3. Run

`Plan.run(problem)` calls the algorithm function:

```python
solution = spec.fn(problem, plan.params, plan.slots)
solution.slots_used = {slot: bound.impl.name for slot, bound in plan.slots.items()}
```

The algorithm reads its validated params and calls bound slots like ordinary functions.
A `BoundSlot` injects its own params:

```python
class BoundSlot:
    def __call__(self, *args, **kwargs):
        return self.impl.fn(*args, params=self.params, **kwargs)
```

After it returns, `Plan` overwrites `Solution.slots_used` with the actual methods. An
algorithm should not try to set that field itself.

### 4. Serialize

- CLI: `run_file` writes `Solution.model_dump_json(indent=2)` to `output.path` (relative to
  the YAML) or to `-o`, then prints a summary.
- MCP: `Solution.model_dump()` is returned as structured content; `save_to` optionally writes
  the same JSON.
- Python: the caller gets the `Solution` model.

## Registry internals

### `SlotDecl`

```python
@dataclass(frozen=True)
class SlotDecl:
    kind: str
    default: str | None = None
    inherit: tuple[str, ...] = ()
```

- `kind` is the key into `_SLOT_IMPLS`. It defines the calling convention and return type.
- `default` is the method used when the config omits the slot.
- `inherit` lists algorithm params copied into the slot's params. This is how
  `centralized_tree` passes `center` and `capacity` to whichever `cmst` method is chosen
  without making the user write them twice.

Inheritance rules:

- A field is copied only if the algorithm params model has it **and** the slot params model
  declares it.
- A value supplied explicitly in the slot params wins only if it equals the algorithm value.
  Supplying a different value raises `ConfigError`. This prevents two sources of truth.

Example:

```yaml
algorithm: centralized_tree
params: {center: O, capacity: 5}
slots:
  tree: {method: esau_williams}          # inherits center=O, capacity=5
```

### `AlgorithmSpec`

```python
@dataclass(frozen=True)
class AlgorithmSpec:
    name: str
    params_model: type[BaseModel]
    slots: dict[str, SlotDecl]
    fn: Callable[[Problem, BaseModel, dict[str, BoundSlot]], Solution]
    description: str
```

The description defaults to the first line of the function docstring. `sand-mcp list` and
the MCP discovery tools surface it, so keep that first line short and specific.

### Slot implementation lookup

`_SLOT_IMPLS[kind][method]` is the only lookup. There is no inheritance between slot kinds;
a `cmst` method cannot be chosen for a `packing` slot even if the signature looks similar.
Reuse code through helper functions, not through pretending a kind is another kind.

`registry.bind_slot(kind, method, params)` validates and binds one method without a parent
algorithm. This is useful for scripts that compare methods directly:

```python
slot = registry.bind_slot("cmst", "sharma", {"center": "O", "capacity": 5})
edges = slot(problem)
```

## Calling conventions

### Top-level algorithms

```python
fn(problem: Problem, params: BaseModel, slots: dict[str, BoundSlot]) -> Solution
```

Return a `Solution`. Raise `ValueError` with a message that tells the user what to change.
Do not catch `ValueError` just to reword it unless you can add useful context.

### Slot methods

```python
fn(problem: Problem,
   edges: Iterable[tuple[str, str]] | None = None,
   *,
   params: BaseModel | None = None,
   **inputs) -> <kind-specific result>
```

- `problem` is positional.
- `edges` is an optional positional restriction. `None` means "every pair allowed", which
  is the complete graph for geometric metrics and only the listed pairs for a partial
  explicit table.
- `params` is keyword-only and is injected by `BoundSlot`. A direct caller may omit it and
  the method should use defaults when sensible, or raise a clear error when the params are
  truly required.
- Extra keyword-only inputs are allowed by the convention, but only `graph` currently uses
  them (`max_flow` needs `capacity`, `source`, `sink`; `min_cost_flow` needs `capacity`,
  `supply`).

Slot kinds and their return types:

| Kind | Used by | Returns |
|---|---|---|
| `backbone` | `tree_routing` | `list[tuple[str, str]]`, sorted undirected edges |
| `routing` | `tree_routing` | `dict["src->dst", list[str]]`, one path per demand |
| `cmst` | `centralized_tree` | `list[tuple[str, str]]`, a capacitated spanning tree |
| `location` | `concentrator_location` | `location.LocationResult` |
| `clustering` | `terminal_clustering` | `list[list[str]]`, clusters of terminal ids |
| `assignment` | `terminal_assignment` | `dict[terminal, concentrator]` |
| `packing` | `bin_packing` | `list[list[str]]`, bins of terminal ids in placement order |
| `loops` | `loop_design` | `list[list[str]]`, each loop in order from the center and back |

Several kinds do not use `edges` (`location`, `clustering`, `assignment`, `packing`, `loops`).
Their implementations reject a non-`None` value with `ValueError` rather than silently
ignoring it. Keep that behaviour: a caller passing a restriction expects it to apply.

### Edges and partial networks

`Problem.linked(a, b)` answers whether a link can be built. `Problem.linked_pairs()` returns
every allowed pair. With `distance_metric: explicit`, `Problem.distance(a, b)` returns
`math.inf` for an unlisted pair, and `build_graph` skips such pairs when the caller did not
pass an explicit edge list.

Algorithms that enumerate pairs themselves should use one of:

- `problem.linked(a, b)` before adding an edge;
- `problem.linked_pairs()` as the candidate set;
- the `_allowed()` / `_prepare()` helpers in `cmst.py`, which intersect a caller-supplied
  edge list with the available pairs.

Do not assume `distance` is finite. `math.inf` is a valid signal meaning "no link".

## Solution assembly

`Solution` is intentionally uniform so serialization and comparison are simple:

```python
class Solution(BaseModel):
    algorithm: str
    links: list[Link]
    routes: dict[str, list[str]] = {}
    total_cost: float
    metrics: dict[str, float] = {}
    slots_used: dict[str, str] = {}
    assignment: dict[str, str] = {}
    concentrators: list[str] = []
```

Guidelines used by the existing algorithms:

- Sort `links` canonically, normally by `(a, b)`. This makes output stable and tests
  comparable.
- Store an undirected link once. For tree designs, `Link.a` is the child side and `Link.b`
  the parent side, so `flow` reads as "from a to b".
- Put diagnostic numbers in `metrics` as floats. Give them the same names across algorithms
  where the meaning is the same (`max_link_utilization`, `max_load`, etc.).
- Use `assignment` for terminal-to-concentrator maps and `concentrators` for selected sites
  or cluster heads. Both are empty for pure tree/routing designs.
- `total_cost` must be in the same units as the tariff or explicit costs. Do not mix a
  tariff cost with a raw distance.

## Determinism and state

The algorithms are deterministic. The techniques used throughout:

- sorted node ids and sorted edge lists;
- explicit tie-breakers in sort keys (node order, method order, `(distance, a, b)`);
- stable Python sorts where first-seen order matters;
- heap entries carry a monotonically increasing version or order index so stale entries are
  distinguishable.

Randomness appears only in tests, with fixed `random.Random(seed)` instances.

The registry is read-only after import. `Problem.index`, `Problem.cost_index` and
`Problem.complete` are `cached_property` values; treat a `Problem` as immutable once
constructed. Algorithms allocate their own working state, so concurrent MCP requests do not
share solver state.

## Error policy

| Layer | Raises | Front end behaviour |
|---|---|---|
| Pydantic models | `ValidationError` (a `ValueError`) | CLI prints `error: ...`; MCP turns it into a `ToolError` |
| Registry | `ConfigError` (a `ValueError`) | same |
| Algorithms and slots | `ValueError` | same |
| Missing files | `FileNotFoundError` | same |
| MCP helpers | `ToolError` | passed through unchanged |

Rules for new code:

- Validate eagerly in params models (`Field(gt=0)`, `Literal[...]`, `extra="forbid"`).
- In algorithm code, check semantic preconditions that Pydantic cannot express (center is a
  node, a tariff is present, coordinates exist, every node can be reached) and raise
  `ValueError` naming the offending id or parameter.
- Never print from library or algorithm code. Return a value or raise.
- Do not expose tracebacks to MCP clients; `_friendly` in `server.py` already maps unexpected
  exceptions to an `internal error (...)` message.

## Invariants worth preserving

1. **No I/O below `config.py`/`server.py`/`__main__.py`.** Algorithms take data and return
   data.
2. **No central switch on method names.** New methods register themselves; callers select by
   name.
3. **One signature per slot kind.** A top-level algorithm may swap methods without knowing
   which one it got.
4. **Validated inputs before any work.** Unknown keys and bad ranges fail during resolution,
   not halfway through a computation.
5. **Stable output.** Sort and tie-break explicitly.
6. **Missing links stay missing.** Never turn an unlisted explicit pair into a computed
   distance.
7. **Parameters have one home.** Shared values live under the algorithm's `params` and are
   inherited by slots; conflicting duplicates are rejected.

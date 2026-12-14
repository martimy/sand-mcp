# Extending sand-mcp

This page is task-oriented. Each recipe is a complete change you can make without touching
the core. Read [architecture.md](architecture.md) first if you need the registry internals;
read [algorithms.md](algorithms.md) for the existing contracts.

The common thread: register a named component, validate its parameters, keep I/O out of it,
add a test, and let the CLI/MCP discovery pick it up automatically.

## Recipe 1: add a slot method

Use this when a new method fits an existing kind and returns the same type. Example: a
`next_fit` packing method.

### 1. Add the implementation

Put it in the module that owns the kind (`binpack.py` here), next to the others:

```python
# src/sand_mcp/binpack.py

def _next(slack, s):
    return len(slack) - 1 if slack and s <= slack[-1] + EPS else None

@slot_impl("packing", "next_fit", PackParams)
def next_fit(problem: Problem, edges=None, *, params: PackParams | None = None) -> list[list[str]]:
    """Next Fit (Decreasing): keep only the most recently opened line open."""
    return _pack(problem, edges, params, "next_fit", _next)
```

The pieces that matter:

- `@slot_impl(kind, name, params_model)` registers it. Reuse the kind's existing params
  model unless the method needs new knobs.
- The signature matches the kind exactly. `params` is keyword-only and injected by
  `BoundSlot`.
- Return the kind's type: here `list[list[str]]`, bins in placement order.
- Follow the module's conventions for errors. `_pack` already validates `capacity`,
  `center`, item weights and the `edges` argument.
- The docstring's first line becomes the summary in `sand-mcp list` and MCP discovery.
  Keep it one sentence.

If you create a new module instead (for example `src/sand_mcp/cutting.py`), add it to the
registration imports:

```python
# src/sand_mcp/__init__.py
from . import assignment, binpack, centralized, cmst, cutting, graph, location, loops, tree_routing, variants
```

Without that import, direct imports still work but the CLI and MCP server will not list the
new method.

### 2. Add a test

Put it in the file that tests the kind (`tests/test_variants.py` covers packing today):

```python
def test_next_fit_uses_only_the_current_bin():
    p = Problem(nodes=[Node(id=t, weight=w) for t, w in [("a", 9), ("b", 8), ("c", 2), ("d", 1)]])
    bins = next_fit(p, params=PackParams(capacity=10))
    assert bins == [["a"], ["b", "c"], ["d"]]   # d cannot go back to the first bin
```

Test the rule, not just "it runs": the expected bins, the largest-first ordering, the
`decreasing: false` case, and an input that should raise.

### 3. Check discovery

```bash
sand-mcp list                                      # next_fit appears under packing
sand-mcp describe packing/next_fit                 # its params as JSON Schema
sand-mcp run examples/bin_packing_best_fit.yaml    # switch the YAML method and inspect the result
```

Nothing else needs editing. The registry, `list`, `describe`, the MCP tools and JSON schema
output all derive from the decorator.

### Checklist

- [ ] Signature and return type match the kind.
- [ ] Params model uses `extra="forbid"` and validates ranges.
- [ ] No file I/O, printing or environment access.
- [ ] Respects `edges` if the kind supports it; rejects it if the kind does not.
- [ ] Handles partial explicit tables via `problem.linked` / `linked_pairs`, not by assuming
      a complete graph.
- [ ] Raises `ValueError` with an actionable message when it cannot produce a result.
- [ ] First docstring line is a useful summary.
- [ ] Module imported in `__init__.py` if new.
- [ ] Tests cover behaviour and errors.
- [ ] README's "What is included" table updated.

## Recipe 2: add a top-level algorithm

A top-level algorithm consumes a `Problem`, optionally calls bound slots, and returns a
`Solution`. Example: a direct-star design that sizes every node-to-center link.

### 1. Define params and the function

Put it in a new module, `src/sand_mcp/star.py`:

```python
"""A direct-star design, used as the simplest top-level algorithm example."""
from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from .models import Link, Problem, Solution
from .registry import algorithm


class StarParams(BaseModel):
    model_config = ConfigDict(extra="forbid")
    center: str


@algorithm(
    "star_design",
    StarParams,
    slots={},
    description="Send every node's weight directly to the center over one sized link",
)
def star_design(problem: Problem, params: StarParams, slots) -> Solution:
    """One link from every other node to the center, sized by the node's weight."""
    if problem.tariff is None:
        raise ValueError("star_design needs a tariff to size and cost the links")
    c = params.center
    if c not in problem.index:
        raise ValueError(f"center {c!r} is not a node")

    links = []
    for n in problem.nodes:
        if n.id == c:
            continue
        if not problem.linked(n.id, c):
            raise ValueError(f"node {n.id!r} has no link to the center {c!r}")
        flow = n.weight
        links.append(Link(a=n.id, b=c, flow=flow,
                          capacity=problem.link_capacity(flow),
                          cost=problem.link_cost(n.id, c, flow)))
    links.sort(key=lambda l: (l.a, l.b))
    return Solution(
        algorithm="star_design",
        links=links,
        total_cost=sum(l.cost for l in links),
        metrics={"links": float(len(links))},
    )
```

What the registry does for you:

- validates the algorithm name, params and slot choices;
- passes a validated `StarParams` instance;
- fills `Solution.slots_used` after the call (empty here);
- exposes `star_design` through `list`, `describe`, the MCP tools and the YAML `algorithm`
  key once the module is imported.

### 2. Register the module

```python
# src/sand_mcp/__init__.py
from . import assignment, binpack, centralized, cmst, graph, location, loops, star, tree_routing, variants
```

### 3. Add a YAML example and a test

`examples/star.yaml`:

```yaml
problem:
  nodes: ew_nodes.csv
  tariff:
    type: discrete
    options: [{capacity: 5, cost_per_distance: 1.0}]
  distance_metric: euclidean
algorithm: star_design
params: {center: O}
output: {path: out/star.json}
```

Test:

```python
def test_star_design_sizes_every_link():
    p = Problem(
        nodes=[Node(id="O", x=0, y=0), Node(id="A", x=3, y=4, weight=2)],
        tariff=LinearTariff(cost_per_unit=1.0),
    )
    sol = registry.resolve("star_design", {"center": "O"}).run(p)
    assert [(l.a, l.b, l.flow, l.capacity) for l in sol.links] == [("A", "O", 2.0, 2.0)]
    assert sol.total_cost == 10.0     # flow 2 x unit cost 1 x distance 5
```

### 4. If the algorithm needs slots

Declare them on the decorator and pass the dict through:

```python
@algorithm(
    "tree_plus",
    TreePlusParams,
    slots={
        "tree": SlotDecl("cmst", default="esau_williams", inherit=("center", "capacity")),
        "routing": SlotDecl("routing", default="shortest_path"),
    },
)
def tree_plus(problem, params, slots) -> Solution:
    tree = slots["tree"](problem)
    routes = slots["routing"](problem, tree)
    ...
```

Use `inherit` for values the top level owns (center, capacity, limits). Do not copy the
same value into both models by hand; the conflict check exists to catch that.

### Checklist

- [ ] Returns a fully populated `Solution` with a canonical `links` order.
- [ ] Does not set `slots_used` manually.
- [ ] Metrics use float values and existing names where the meaning matches.
- [ ] `total_cost` is in tariff/cost units, not raw distance, when links are costed.
- [ ] Semantic preconditions are checked with clear `ValueError`s.
- [ ] Module imported in `__init__.py`.
- [ ] Example YAML and a test added.
- [ ] `sand-mcp list`, `describe` and `README.md` updated.
- [ ] `CHANGELOG.md` updated.

## Recipe 3: add a new slot kind

A slot kind is a calling convention plus a return type. Add one when no existing kind fits.
Example: a `partition` kind that returns groups of node ids.

### 1. Decide the contract

Write it down before coding:

```text
kind: partition
signature: fn(problem, edges=None, *, params) -> list[list[str]]
meaning: an ordered partition of the problem's nodes
edges: not used; reject a non-None value
```

### 2. Implement the method

```python
# src/sand_mcp/partition.py
"""A slot kind that partitions nodes into groups."""
from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from .models import Problem
from .registry import SlotDecl, algorithm, slot_impl


class SplitParams(BaseModel):
    model_config = ConfigDict(extra="forbid")
    group_size: int = Field(gt=0)


@slot_impl("partition", "split", SplitParams)
def split(problem: Problem, edges=None, *, params: SplitParams | None = None) -> list[list[str]]:
    """Split the nodes into consecutive groups of group_size."""
    if params is None:
        raise ValueError("split requires params (group_size)")
    if edges is not None:
        raise ValueError("split does not use `edges`")
    ids = [n.id for n in problem.nodes]
    return [ids[i:i + params.group_size] for i in range(0, len(ids), params.group_size)]
```

The kind string (`"partition"`) is created by first use. There is no separate kind registry
to update; `_SLOT_IMPLS.setdefault(kind, {})` does it in `slot_impl`.

### 3. Consume the kind

```python
class GroupedParams(BaseModel):
    model_config = ConfigDict(extra="forbid")
    group_size: int = Field(gt=0)


@algorithm(
    "grouped_nodes",
    GroupedParams,
    slots={"groups": SlotDecl("partition", default="split", inherit=("group_size",))},
    description="Group the nodes and report the groups",
)
def grouped_nodes(problem, params, slots) -> Solution:
    """Report one group per line; no topology is built."""
    groups = slots["groups"](problem)
    return Solution(
        algorithm="grouped_nodes",
        links=[],
        total_cost=0.0,
        metrics={"groups": float(len(groups)),
                 "largest_group": float(max(map(len, groups), default=0))},
    )
```

`inherit=("group_size",)` copies the algorithm's `group_size` into `SplitParams` because both
models declare it.

### 4. Document and test the convention

- Add the kind and return type to the table in
  [architecture.md](architecture.md#calling-conventions).
- Add it to [algorithms.md](algorithms.md).
- Add the user-facing description to `README.md`.
- Add the CSV/parameter rules to `server.get_input_formats`, which is hand-written.
- Test the method directly and through the top-level algorithm, and test `bind_slot`:

```python
def test_partition_is_a_registered_kind():
    slot = registry.bind_slot("partition", "split", {"group_size": 2})
    assert slot(problem) == [["O", "A"], ["B", "C"]]
```

### Checklist

- [ ] The kind has a documented signature and return type.
- [ ] All methods of the kind agree on that contract.
- [ ] The top-level algorithm does not depend on which method filled the slot.
- [ ] `edges` behaviour is explicit (used or rejected).
- [ ] Discovery output shows the new kind (`sand-mcp list`).
- [ ] Architecture and algorithm catalogs updated.
- [ ] Tests cover direct binding and algorithm composition.

## Recipe 4: add an input field or node role

Use this when the problem data itself needs a new attribute (not an algorithm knob).

1. **Model it.** Add the field to `Node`, `Demand`, `Problem` or a params model, with a
   default and validation:

   ```python
   class Node(BaseModel):
       ...
       priority: int = Field(1, ge=1, le=5)
   ```

2. **Expose it in YAML.** Add it to `ProblemSpec` and pass it through `build`:

   ```python
   class ProblemSpec(BaseModel):
       ...
       priority: ...
   ```

   If it is a node column, no parser change is needed; headers are matched to model field
   names.

3. **Validate cross-field rules** in `Problem._consistent`, not in every algorithm.

4. **Update the documentation paths**:
   - `domain-model.md` field table;
   - `server.get_input_formats` CSV description;
   - `README.md` node/configuration table;
   - any example that should demonstrate it.

5. **Test** a valid value, an invalid value, and an algorithm that consumes it.

Keep algorithm-specific tuning out of `Node`. If only one method needs a knob, put it in
that method's params model.

## Recipe 5: add a tariff type

A tariff has two responsibilities: choose a capacity and compute a link cost.

1. **Define the class** in `models.py`:

   ```python
   class StepTariff(_Base):
       type: Literal["step"] = "step"
       base: float = Field(ge=0)
       per_unit: float = Field(ge=0)

       def capacity_for(self, flow: float) -> float:
           return flow

       def link_cost(self, flow: float, distance: float) -> float:
           return self.base + self.per_unit * flow * distance
   ```

2. **Extend the discriminated union**:

   ```python
   Tariff = Annotated[Union[LinearTariff, DiscreteTariff, StepTariff],
                      Field(discriminator="type")]
   ```

3. **Check the contract.** `Problem.link_cost` calls
   `tariff.link_cost(flow / max_utilization, distance)`, and `Problem.link_capacity` calls
   `tariff.capacity_for(flow / max_utilization)`. A tariff that cannot carry a flow must
   raise `ValueError` with a useful message.

4. **Document** the new `type` in `README.md` and in `server.get_input_formats`.

5. **Test** capacity selection, cost arithmetic, `max_utilization`, and an overload.

If the new tariff changes which algorithms are valid, update their precondition checks and
tests. For example, `centralized_tree` requires a `DiscreteTariff`; a step tariff with
continuous capacity would need that check revisited.

## Recipe 6: add an MCP tool or prompt

Tools live in `server.py`. They are ordinary functions with type hints; the MCP framework
turns the signature into a JSON schema.

```python
@mcp.tool()
def count_nodes(problem: ProblemSpec, base_dir: str | None = None) -> dict[str, object]:
    """Count the nodes in a problem without running an algorithm."""
    with _friendly():
        base = _base(base_dir)
        _check_files(problem, base)
        return {"nodes": len(problem.build(base).nodes)}
```

Rules used by the existing tools:

- Wrap the body in `_friendly()` so validation and file errors become readable `ToolError`s.
- Resolve every path through `_base` / `_allowed`; never open a path directly.
- Call `_check_files` before building a `ProblemSpec`.
- Return JSON-serializable data (`dict`, list, primitives, or `Solution.model_dump()`).
- Keep the docstring user-facing; it becomes the tool description the model reads.
- Add the tool to `INSTRUCTIONS` if it belongs in the recommended workflow.
- Update the tool table in `README.md` and [mcp-server.md](mcp-server.md).
- Add a test in `tests/test_server.py` using the `call(...)` helper and the `Client(mcp)`
  context manager. Assert both success and the error path.

Prompts use `@mcp.prompt()` and return a string. Keep them short and action-oriented; they
should name the tools in the order they expect them to be called.

## Recipe 7: add an example

Examples are the project's acceptance tests and its best documentation.

1. Put data next to the YAML in `examples/` (`*_nodes.csv`, `*_costs.csv`,
   `*_demands.csv`).
2. Start the YAML with a comment naming the source and the expected result.
3. Use a relative `output.path` under `out/`; that directory is git-ignored.
4. Run it and record the real numbers:

   ```bash
   sand-mcp run examples/my_example.yaml -o /tmp/my_example.json
   ```

5. Add a regression test. Prefer asserting the book's published numbers, a link-by-link
   order, or an independently computed value. See `tests/test_explicit_costs.py` and
   `tests/test_example.py` for patterns; use `Path(__file__).parent.parent / "examples"` so
   tests do not depend on the working directory.
6. Add the example to [examples.md](examples.md).

## Final checklist for any change

```bash
pip install -e ".[dev,plot]"
pytest
sand-mcp list
sand-mcp describe <algorithm-or-kind/method>
```

- [ ] New names are registered and listed.
- [ ] Params reject unknown keys and bad ranges.
- [ ] Errors name the offending id/parameter and the valid alternatives.
- [ ] Output is deterministic (sorted links, explicit tie-breakers).
- [ ] Partial explicit tables are handled.
- [ ] Tests cover the happy path, an error path, and a regression value.
- [ ] README, this guide and `CHANGELOG.md` reflect the change.

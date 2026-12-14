# Testing and debugging

The suite is plain `pytest`; there are no custom plugins, markers or fixtures outside the
test files. `pyproject.toml` sets `testpaths = ["tests"]`, so a bare `pytest` runs everything.

## Running the tests

```bash
pip install -e ".[dev,plot]"
pytest                       # whole suite
pytest -q                    # quiet
pytest -x                    # stop at the first failure
pytest tests/test_cmst.py    # one file
pytest -k sharma             # tests whose name matches
pytest --lf                  # rerun the last failures
pytest -vv                   # verbose, with test ids
```

The `plot` extra is only needed by `examples/run_ew.py`. The test suite does not need
matplotlib: `run_ew.py` imports it lazily and skips plotting when it is missing.

Most tests are fast. The slowest are the property-style loops in `test_cmst.py`,
`test_variants.py` and `test_location.py`, and the end-to-end stdio server test.

## What each file covers

| File | Focus |
|---|---|
| `test_graph.py` | MST algorithms agree, shortest paths agree, components, max/min-cost flow, slot registration. |
| `test_cmst.py` | CMST methods: hand-checked trees, capacity constraints, restricted edges, cross-method equivalence, randomized validity, registration. |
| `test_variants.py` | Unified-family variants against independent implementations, book claims on average, Figure 5.1, partial tables, bin packing and Example 5.6. |
| `test_location.py` | Add/Drop/Relaxation against Tables 5.4–5.9 and Figure 5.11, COM clustering, capacities, validation, registration. |
| `test_assignment.py` | Compressed graph (Figure 5.8a), Table 5.2, optimal vs. min-cost-flow reference, greedy/exchange properties, weights, partial tables. |
| `test_loops.py` | Clarke-Wright partition/limits, TSP improvement vs. brute force, solution consistency, example file. |
| `test_explicit_costs.py` | Explicit costs (Figures 5.1, Examples 5.2/5.3), no-coordinate operation, partial networks, book link order. |
| `test_centralized.py` | End-to-end centralized tree, flow/route consistency, inherited-param conflict, tariff selection, CLI. |
| `test_tree_routing.py` | Routing metrics, alternatives, `max_hops`, tariffs, registry/CLI discovery, version flag. |
| `test_config.py` | YAML loading, `run_file`, unknown names, bad params, JSON-ready `describe`. |
| `test_example.py` | Example run validity and `bind_slot` errors. |
| `test_server.py` | Tool/prompt discovery, schemas, inline and CSV runs, config file, validation errors, sandbox, real stdio. |

## Testing conventions

### Build the smallest `Problem` that shows the behaviour

Most tests construct models directly instead of writing YAML:

```python
from sand_mcp.models import LinearTariff, Node, Problem

def make(nodes):
    return Problem(nodes=[Node(id=i, x=x, y=y, weight=w) for i, x, y, w in nodes],
                   tariff=LinearTariff(cost_per_unit=1))
```

Use coordinates when the algorithm needs geometry, weights when capacity matters, and
`PairCost` + `distance_metric="explicit"` when connectivity matters.

### Assert the contract, not the implementation

Prefer:

- exact expected edges for a hand-checked instance;
- a structural check (`nx.is_tree`, every branch within capacity);
- a cost equality against an independent computation;
- a comparison with a reference implementation (min-cost flow, brute force, MSP);
- an error type and a substring of the message.

Avoid asserting private intermediate values unless the test is specifically for that helper
(`compressed_graph`, `_greedy_links`, `_exact_tour`).

### Use fixed seeds for randomized tests

```python
rng = random.Random(7)
for _ in range(20):
    ...
```

Randomized tests are property tests in disguise: they generate a valid instance, call the
method, and assert invariants (tree, capacity, no forbidden edges, cost no worse than a
star). Keep the iteration count small enough that the suite stays fast, and keep the seed
fixed so failures are reproducible.

### Book regressions

When Kershenbaum gives a number, pin it:

```python
assert cost(prob, tree) == 41
assert order == edges_of(("1", "3"), ("1", "2"), ("0", "1"), ("4", "5"), ("0", "4"))
```

When the book gives only a description, use an independent reference (Prim/Martin
implementations, brute-force spanning trees, NetworkX min-cost flow) as `test_variants.py`
and `test_assignment.py` do.

### File-writing tests

Use `tmp_path`:

```python
def test_run_file_writes_the_solution(tmp_path):
    out = tmp_path / "s.json"
    sol = run_file(ROUTING, out=out)
    assert json.loads(out.read_text())["algorithm"] == "tree_routing"
```

Do not write into the repository. `examples/out/` is git-ignored, but tests should still use
temporary directories.

### Server tests

Use the in-process `Client(mcp)` helper shown in
[mcp-server.md](mcp-server.md#testing-the-server). For sandbox tests, set
`SAND_MCP_ROOT` with `monkeypatch.setenv` and assert that an outside path is rejected.

## Debugging a failing design

Work from the outside in.

### 1. Ask the registry what it knows

```bash
sand-mcp list
sand-mcp describe centralized_tree
sand-mcp describe cmst/sharma
```

If a method is missing from `list`, the module was not imported in `__init__.py`. If its
params look wrong, the params model is the place to fix it.

### 2. Validate without running

```python
from sand_mcp.config import load_config, plan_for

cfg, base = load_config("examples/centralized.yaml")
problem, plan = plan_for(cfg, base)
print(plan.params)
print({name: (b.impl.name, b.params) for name, b in plan.slots.items()})
```

The MCP `validate_inputs` tool does the same thing. This separates configuration errors from
algorithm errors.

### 3. Reduce the instance

Copy the problem into a small Python script and shrink it until the behaviour is obvious:

```python
import sand_mcp
from sand_mcp import registry
from sand_mcp.models import LinearTariff, Node, Problem

p = Problem(
    nodes=[Node(id="O", x=0, y=0),
           Node(id="A", x=0, y=10, weight=1),
           Node(id="B", x=0, y=12, weight=1)],
    tariff=LinearTariff(cost_per_unit=1),
)
plan = registry.resolve("centralized_tree", {"center": "O", "capacity": 2},
                        {"tree": {"method": "esau_williams"}})
sol = plan.run(p)
print(sol.model_dump())
```

Two or three terminals with integer coordinates make the tradeoffs easy to check by hand.

### 4. Inspect the topology and the allowed edges

```python
print(problem.complete)
print(sorted(problem.linked_pairs()))
print([(l.a, l.b, l.flow, l.capacity, l.cost) for l in sol.links])
print(sol.metrics)
```

For explicit-cost problems, `problem.distance(a, b)` is `inf` for an unlisted pair. If a
method reports a stranded node, check `linked_pairs()` and whether the center has a link to
every node (required by `esau_williams`).

### 5. Check where the cost comes from

`total_cost` should equal the sum of link costs for tree, routing, assignment, clustering and
loop designs. `concentrator_location` also equals the sum of link costs when a center is set;
without a center its selected-site costs are not represented by links. `bin_packing` has no
links at all. If the equality fails where it should hold, look for a mix of raw distance and
tariff cost, or a metric accidentally added to `total_cost`.

```python
assert abs(sol.total_cost - sum(l.cost for l in sol.links)) < 1e-9
```

For `bin_packing` there are no links; `total_cost` is `lines * line_cost`.

### 6. Profile before optimizing

The methods are intentionally simple. Use `cProfile` on a representative instance:

```bash
python -m cProfile -s cumulative examples/run_ew.py
```

Common hot spots are the exhaustive pair loops in `esau_williams` and the `variants` engine
(`O(n^3)`), Sharma's `iterate_starts` (one sweep per start), exact TSP (exponential), and the
exchange pass in assignment (pair swaps). If you need large-instance performance, prefer the
lazy-heap `unified` method or add a faster implementation as a new slot method rather than
complicating an existing one.

## Common errors

| Message (substring) | Cause | Fix |
|---|---|---|
| `unknown algorithm 'x'; available: [...]` | Name typo or module not imported | Use a listed name; check `__init__.py`. |
| `slot 'tree' must be set; options: [...]` | Slot has no default and no choice was given | Add `slots.tree.method`. |
| `unknown method 'x'; options: [...]` | Method typo or wrong kind | Use a listed method for that kind. |
| `has no slot(s) ['typo']` | Slot name typo | Use one of the algorithm's slot names. |
| `conflicts with algorithm param` | Same field set differently under `params` and `slots` | Set it once under `params`. |
| `need x and y for the euclidean metric` | Coordinate-based metric with missing coordinates | Add `x`/`y`, or use `explicit` costs. |
| `link_costs only apply with distance_metric: explicit` | Costs supplied with a geometric metric | Set `distance_metric: explicit`. |
| `duplicate link cost` / `references unknown node` | Bad explicit table | List each pair once and only known ids. |
| `this problem has no tariff` | Costing algorithm without a tariff | Add a `tariff`. |
| `needs a discrete tariff` | `centralized_tree` with `linear` | Use `type: discrete`. |
| `branch capacity exceeds the largest line capacity` | `capacity` too large for the tariff, or low `max_utilization` | Raise the largest option or lower `capacity`. |
| `flow ... exceeds largest capacity` | A link carries more than any line option | Add larger options or raise capacity. |
| `tree slot did not return a spanning tree` | A custom `cmst` method returned a forest/cycle | Fix the method; it must span every node. |
| `starts from a star` | `esau_williams` on a partial explicit table | Add center links or use `greedy`/`unified`. |
| `could not connect every node` | Capacity or allowed edges make a spanning tree impossible | Increase capacity or add links. |
| `has no link to any candidate site or to the center` | Stranded terminal | Add a cost row or mark a reachable site. |
| `optimal assignment needs terminals of equal weight` | `optimal` with mixed weights | Use `greedy`, or make weights equal. |
| `no path for demand` | Disconnected graph / missing link | Add the link or change the demand. |
| `path ... is outside SAND_MCP_ROOT` | MCP sandbox violation | Move the file under the root or change the root. |
| `internal error (...)` | A bug, not bad input | Reproduce in Python, add a regression test, fix the cause. |

## Adding a regression test for a bug

1. Reproduce with the smallest `Problem` or YAML that shows the bug.
2. Assert the **correct** behaviour, not the current wrong one. If the expected value comes
   from the book, cite the page/example in a comment.
3. Put the test next to the related file (`test_cmst.py` for CMST, `test_location.py` for
   location, and so on).
4. Run the single test with `pytest path::name -q`.
5. Run the whole suite; a fix in a shared helper often changes several methods.
6. If the bug was a missing validation, add a test for the error message too.

## Known test-suite gaps

- No coverage measurement is configured; use `pytest --cov` locally if you install
  `pytest-cov`.
- No type checker or linter is configured in `pyproject.toml`.
- Performance and very large instances are not tested; the algorithms target teaching-size
  problems.
- The HTTP transport is exercised manually, not in the suite; `test_server.py` covers stdio
  and the in-process client.

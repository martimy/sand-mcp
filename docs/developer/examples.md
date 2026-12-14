# Examples

The `examples/` directory is both a user-facing tutorial and a regression corpus. Most files
reproduce worked examples from Kershenbaum's book, and the tests pin their published numbers.

## Running an example

```bash
sand-mcp run examples/centralized.yaml
sand-mcp run examples/centralized.yaml -o /tmp/centralized.json
python -m sand_mcp run examples/routing.yaml
```

`run` writes JSON to the YAML's `output.path` (relative to the YAML), creating the directory.
`examples/out/` is git-ignored. Use `-o` for a scratch location.

The examples are not installed with the package, so they are only available from a clone of
the repository.

## Catalog

All expected values below were produced by the current code and are asserted by the tests
where a test exists.

| File | Algorithm (method) | Expected result |
|---|---|---|
| `centralized.yaml` | `centralized_tree` (`esau_williams`) | cost 288.29, 12 links, 6 branches, star 441.60, saving 34.72% |
| `routing.yaml` | `tree_routing` (`mst` + `shortest_path`) | cost 0.93, 3 links, backbone length 27, total demand 4.5, avg hops 1.78 |
| `centralized_tree_explicit_costs.yaml` | `centralized_tree` (`esau_williams`), explicit costs | cost 35, 5 links, star 57, saving 38.60% |
| `loop_design_explicit_costs.yaml` | `loop_design` (`clarke_wright`) | cost 63, 7 links, 2 loops, baseline 114, saving 44.74% |
| `terminal_assignment_optimal.yaml` | `terminal_assignment` (`optimal`) | cost 15, 6 links, 3 concentrators, max load 2 |
| `terminal_clustering_com.yaml` | `terminal_clustering` (`com`) | cost 137.08, 7 links, 3 clusters, max weight 4 |
| `concentrator_location_drop.yaml` | `concentrator_location` (`drop`) | cost 367, 10 links, 2 concentrators, site cost 148, access 219 |
| `concentrator_location_rectangular.yaml` | `concentrator_location` (`relaxation`) | cost 22, 4 links, lower bound 21, gap 4.55% |
| `bin_packing_best_fit.yaml` | `bin_packing` (`best_fit`) | 2 lines, cost 2; `first_fit` needs 3 |
| `ew_example.yaml` | not a run config | Configuration for `examples/run_ew.py` (see below) |

## The examples in detail

### `centralized.yaml`

The canonical YAML example, also used by the README. `ew_nodes.csv` has node `O` as the
center and weights as traffic to the center. The tariff has one line type (capacity 5, cost
1.0 per unit distance), and the branch capacity is 5.

```yaml
problem:
  nodes: ew_nodes.csv
  tariff:
    type: discrete
    options: [{capacity: 5, cost_per_distance: 1.0}]
  distance_metric: euclidean
algorithm: centralized_tree
params: {center: O, capacity: 5}
slots:
  tree: {method: esau_williams}
output: {path: out/centralized.json}
```

Compare every `cmst` method on it:

```bash
python examples/compare_cmst.py
```

Current output:

```text
method         options                                               cost  saving branches max load
greedy                                                              300.1   32.0%        5        5
esau_williams                                                       288.3   34.7%        6        5
unified        {'vfunction': 'kruskal'}                             300.1   32.0%        5        5
sharma                                                              297.5   32.6%        6        5
prim                                                                298.9   32.3%        5        5
martin                                                              297.9   32.6%        6        5
vam                                                                 314.0   28.9%        4        5
hybrid         {'center_factor': 2.0}                               288.3   34.7%        6        5
sharma         {'direction': 'both', 'iterate_starts': True}        286.1   35.2%        5        5
```

`compare_cmst.py` accepts another config as its first argument. It uses nested same-quote
f-strings, a Python 3.12 feature (PEP 701); on 3.10/3.11 the script is a syntax error, so
rewrite the header line with distinct quote characters if you need to run it there.

### `routing.yaml`

A complete `tree_routing` example: a spanning-tree backbone (`mst` with Prim) and
shortest-path routing of three demands, with `max_utilization: 0.8` and a linear tariff.

```yaml
problem:
  nodes: routing_nodes.csv
  demands: routing_demands.csv
  tariff: {type: linear, cost_per_unit: 0.01}
  distance_metric: euclidean
  max_utilization: 0.8
algorithm: tree_routing
slots:
  backbone: {method: mst, params: {algorithm: prim}}
  routing: {method: shortest_path}
```

Metrics: `backbone_length` 27, `total_demand` 4.5, `avg_hops` 1.78, `max_hops` 3,
`max_link_utilization` 0.8. This is a reference design, not an optimizer; the backbone and
the routing are chosen independently.

### `centralized_tree_explicit_costs.yaml`

Figure 5.1 of the book, expressed with explicit pairwise costs instead of coordinates. The
test suite checks the book's link order for Greedy (Example 5.2, cost 41) and Esau-Williams
(Example 5.3, cost 35), plus Sharma's clockwise (36) and counterclockwise (35) results.

```yaml
problem:
  nodes: six_node_network_nodes.csv
  link_costs: six_node_network_costs.csv
  distance_metric: explicit
algorithm: centralized_tree
...
```

This is the best example for learning how sparse explicit costs behave: an unlisted pair has
no link, and `esau_williams` requires the center to be linked to every node because it starts
from a star.

### `loop_design_explicit_costs.yaml`

The same nodes connected on loops through node 0 instead of a tree. The Clarke-Wright saving
is `d(i, center) + d(j, center) - d(i, j)`; the book's printed formula is garbled in the scan
used, so the implementation follows the standard Clarke-Wright rule. Dual-homed loops are not
implemented.

### `terminal_assignment_optimal.yaml`

Six terminals of weight 1 and three concentrators that hold two each. Only
terminal-to-concentrator costs exist (a rectangular explicit table), so the file is a good
example of a partial network. The least cost is 15, found by `optimal`; `greedy` also reaches
it here, and `exchange: true` can improve a greedy start on tighter instances.

### `terminal_clustering_com.yaml`

The COM clustering example. The book's clusters are `(10,3,4)`, `(2,1,9,8)`, `(7,5,6)`.
`cost_rounding: trunc` reproduces the book's integer arithmetic. `terminal_clustering` links
each terminal to its cluster head and reports `clusters` and `max_cluster_weight`; no
concentrator cost is involved.

### `concentrator_location_drop.yaml`

The concentrator-location example. `drop` reproduces the book's 367 with concentrators 5 and
9. Switch the method to compare:

```yaml
slots:
  location: {method: add}          # 374
  # location: {method: relaxation} # lower bound 367, gap 0 for Drop
```

`add` supports capacity and `th_move`; `drop` and `relaxation` are uncapacitated and reject
finite capacities.

### `concentrator_location_rectangular.yaml`

A small rectangular example with no center: four terminals and four candidate concentrators,
only terminal-to-concentrator links listed. `relaxation` reports lower bound 21 and a
solution of cost 22. The tests also reproduce the book's Tables 5.5–5.9.

### `bin_packing_best_fit.yaml`

Bin packing: terminals of weights 7, 2, 6, 5, 2, 6, 9, 3 onto lines of capacity 20. First Fit
needs three lines (`[9 7 3] [6 6 5 2] [2]`); Best Fit needs two
(`[9 7 2 2] [6 6 5 3]`), matching the book's Table 5.1. `worst_fit` is also available.

## Scripts

### `examples/run_ew.py`

A standalone Esau-Williams study, not a `sand-mcp run` config:

```bash
python examples/run_ew.py
python examples/run_ew.py examples/ew_example.yaml
```

It loads `ew_example.yaml` with `yaml.safe_load`, builds the problem through `ProblemSpec`,
binds the `cmst` slot directly with `registry.bind_slot`, and prints a table over
`compare_capacities`. It optionally writes a plot with matplotlib (the `plot` extra); if
matplotlib is missing, it prints a skip message. This is the best reference for using the
library without the CLI.

`ew_example.yaml` has top-level keys (`slot`, `compare_capacities`, `plot`) that are not part
of `RunConfig`. Running `sand-mcp run examples/ew_example.yaml` therefore fails validation;
that is expected.

### `examples/compare_cmst.py`

Runs every `cmst` method through `centralized_tree` on one config and prints cost, saving,
branch count and max load. Defaults to `centralized.yaml`. It uses `registry.resolve` directly,
which is a compact example of composing an algorithm with a chosen slot.

### `examples/run_mst.py`

The smallest library example: builds a three-node `Problem`, calls `mst` and
`shortest_path` directly, and prints the tree and route. Useful as a smoke test of the
installed package.

## Adding an example

1. Choose a source. Prefer a worked book example or a small, explainable network.
2. Add the data as CSV with exact headers:
   `id,x,y,weight,terminal,site_cost,site_capacity`, `src,dst,volume`, or `a,b,cost`.
3. Write the YAML with a leading comment naming the source and expected result.
4. Use `output: {path: out/<name>.json}`.
5. Run it with `-o /tmp/...` to get the real numbers, then update the comment.
6. Add a test:
   - exact cost or link order in `tests/test_explicit_costs.py` for book examples;
   - end-to-end validity in `tests/test_example.py` for a general example.
7. Add a row to the catalog above.

Guidelines:

- Keep ids stable and readable. Quote numeric ids in YAML (`center: "0"`).
- Use `distance_metric: explicit` when the source gives a cost table; use coordinates when
  the source describes geometry.
- For location examples, mark terminals and sites with `terminal`, `site_cost` and
  `site_capacity`; headers may be omitted when the default (`terminal: true`) is enough.
- Do not rely on the current working directory in tests; use
  `Path(__file__).parent.parent / "examples"`.
- Keep runtime under a second or two. Exact TSP and `iterate_starts` grow quickly.

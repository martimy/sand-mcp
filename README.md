<!-- mcp-name: io.github.martimy/sand-mcp -->

# sand-mcp

Telecommunications network design algorithms, driven by YAML configuration files, as a Python library, a command-line tool, and an MCP server that lets AI assistants discover and run them. 

**Status: alpha.** The interfaces may still change.

[![Sand MCP server](https://mcprush.com/badge/sand-mcp/card.svg?theme=light)](https://mcprush.com/to/sand-mcp?ref=badge)

## Install

```bash
pip install sand-mcp
```

From a clone of the repository (needed for the example files):

```bash
git clone https://github.com/martimy/sand-mcp
cd sand-mcp
pip install -e ".[dev,plot]"
pytest
```

## Quick start

```bash
sand-mcp run examples/centralized.yaml
```

```yaml
problem:
  nodes: ew_nodes.csv            # node O is the center; weight = traffic sent to the center
  tariff:
    type: discrete               # one line type: up to 5 units, cost 1.0 per unit distance
    options:
      - {capacity: 5, cost_per_distance: 1.0}
  distance_metric: euclidean
algorithm: centralized_tree
params: {center: O, capacity: 5}  # max total weight per branch
slots:
  tree: {method: esau_williams}
output: {path: out/centralized.json}
```

```
algorithm : centralized_tree  (slots: {'tree': 'esau_williams'})
total cost: 288.29   links: 12
  star_cost             441.60
  saving_pct            34.72
  branches              6.00
  max_branch_load       5.00
  max_link_utilization  1.00
written to examples/out/centralized.json
```

The tree built for this example (square = center, colors = branches):

![Esau-Williams tree](https://raw.githubusercontent.com/martimy/sand-mcp/main/docs/ew_example.png)

A second example uses demands: `sand-mcp run examples/routing.yaml` builds a spanning-tree backbone, routes three demands over it, and reports flows, costs, hop counts and utilization. It is a simple reference design, not an optimizer.

## MCP server

`sand-mcp serve` starts an [MCP](https://modelcontextprotocol.io) server over stdio. For example, in Claude Desktop's configuration:

```json
{
  "mcpServers": {
    "sand-mcp": { "command": "uvx", "args": ["sand-mcp", "serve"] }
  }
}
```

For Claude Code: `claude mcp add sand-mcp -- uvx sand-mcp serve`.

| Tool | Purpose |
|---|---|
| `list_algorithms` | Algorithms, their slots and the methods each slot accepts |
| `describe_algorithm`, `describe_slot_method` | Parameters as JSON Schema |
| `get_input_formats` | Schema of the `problem` argument, CSV layouts, and rules |
| `validate_inputs` | Check a problem, parameters and slot choices without running |
| `run_algorithm` | Run on an inline or CSV-based problem; optionally save the solution JSON |
| `run_config_file` | Run a YAML configuration file, like `sand-mcp run` |

The server also offers a `design_network` prompt that walks an assistant through discover, validate, run and compare. Problems can be passed inline or as CSV paths; relative paths resolve against the `base_dir` argument, and unless you pass one, against the server's working directory. Set the environment variable `SAND_MCP_ROOT` to a directory to confine every file the server reads or writes to it. Errors come back as plain messages that list the valid choices. `sand-mcp serve --transport streamable-http` serves over HTTP on `127.0.0.1:8000` instead (use `--host` and `--port`; no authentication is built in).

## Command line

| Command | Purpose |
|---|---|
| `sand-mcp run CONFIG.yaml [-o OUT.json]` | Run a configuration and write the solution as JSON |
| `sand-mcp list` | List algorithms, and the slot methods each can use |
| `sand-mcp serve [--transport stdio\|streamable-http]` | Run the MCP server (stdio by default) |
| `sand-mcp describe NAME` | Print an algorithm's parameters and slot choices as JSON Schema. `NAME` can also be `KIND/METHOD` for one slot method, e.g. `cmst/sharma` |

`python -m sand_mcp` works too.

## Configuration

| Key | Meaning |
|---|---|
| `problem` | Nodes, demands, tariff, distance metric (and `link_costs` if explicit), `max_utilization` (0 to 1), `max_hops` |
| `algorithm` | Name of a top-level algorithm (see `sand-mcp list`) |
| `params` | That algorithm's parameters, validated against its schema |
| `slots` | Sub-algorithms chosen **by name**, each with its own `params`. Omitted slots use the algorithm's default. |
| `output.path` | Where the solution JSON is written, relative to the YAML file |

Errors name the offending key and list the valid choices. Parameters shared with a slot (here `center` and `capacity`) are written once under `params` and passed down; repeating a conflicting value in the slot is an error.

### Nodes

`nodes` is either a CSV path or an inline list (`nodes: [{id: A, x: 0, y: 0, weight: 5}, ...]`).

```csv
id,x,y,weight
A,0,0,5
B,10,0,3
```

- `id` (unique text) is required. `x`, `y` (numbers) are required for the `euclidean` and `manhattan` metrics and for Sharma's sweep, and optional with `explicit` costs. `weight` is optional, non-negative, default 0: traffic originated or terminals at the node.
- For concentrator location, three more optional columns say what a node is: `terminal` (default true; false for a pure candidate site), `site_cost` (makes it a candidate concentrator site; the cost includes the line to the center) and `site_capacity`. A node can be both a terminal and a site.
- Quote numeric ids in YAML (`center: "0"`) so they stay text.
- Header names must match exactly; unknown columns are rejected; empty cells count as missing.
- Units of `x` and `y` are yours to choose, since tariffs are per unit of distance. `distance_metric` is `euclidean`, `manhattan`, or `explicit` (below).

### Explicit link costs

Real problems often come with a cost for each possible link instead of coordinates. Set `distance_metric: explicit` and give `link_costs` as a CSV path or an inline list:

```csv
a,b,cost
0,1,7
0,2,8
1,2,6
```

List each link once (costs are symmetric; a duplicate is rejected). **A pair you don't list has no link**: the algorithms never use it, and a terminal or node that ends up with no usable link is reported as an error. Leave out pairs freely for a partial network, or for rectangular data such as terminals-by-concentrators (`examples/concentrator_location_rectangular.yaml`). `esau_williams` is the one method that needs the center linked to every node, since it starts from a star; `unified`, `greedy` and `sharma` work on sparser networks. The cost then plays the role of distance everywhere, so a discrete tariff's `cost_per_distance: 1.0` makes the total cost the sum of the chosen link costs. `examples/centralized_tree_explicit_costs.yaml` reproduces a worked example from Kershenbaum's book this way: Greedy gives 41 (Example 5.2), Sharma's sweep gives 36 clockwise and 35 counterclockwise, and Esau-Williams gives 35 (Example 5.3), which the book says is optimal; an exhaustive search over all spanning trees agrees. The tests follow the order in which the book's examples accept links.

### Demands

`demands` is a CSV path or an inline list. One row per directed demand:

```csv
src,dst,volume
A,B,2
A,C,1.5
```

`src` and `dst` must be node ids, `volume` must be greater than 0, and a node cannot demand to itself. Both directions need their own row. Repeated pairs are not merged. Demands are used by `tree_routing`; `centralized_tree` ignores them and uses node weights instead. `max_hops`, if set, caps the number of hops on any route; `tree_routing` enforces it and the other algorithms ignore it.

### Tariff

```yaml
tariff: {type: linear, cost_per_unit: 0.01}       # cost = flow x cost_per_unit x distance
tariff:                                           # line types: capacity + cost per unit distance
  type: discrete
  options:
    - {capacity: 2, cost_per_distance: 0.6}
    - {capacity: 5, cost_per_distance: 1.0}
```

With a discrete tariff each link gets the cheapest line type that carries its flow, respecting `max_utilization`. `centralized_tree` requires a discrete tariff. The tariff is optional for algorithms that don't cost links this way, such as `concentrator_location`.

### Concentrator location

`concentrator_location` takes terminals (nodes with `terminal` true, except the center), candidate sites (nodes with `site_cost`), and a `center`. The cost of linking terminal *i* to site *j* is their link cost or distance, and 0 for a node that is both. `total_cost` is the cost of the chosen concentrators plus every terminal's connection cost.

```bash
sand-mcp run examples/concentrator_location_drop.yaml     # change `method: drop` to add or relaxation
```

This is the book's Table 5.4 problem, and it reproduces the book's results: Drop 367 with concentrators 5 and 9, Add 374, and a Relaxation lower bound of 367, so Drop's solution is provably optimal. `add` needs a `center` and supports capacity (`capacity`, or `site_capacity` per site, plus `th_move` for moving terminals between concentrators); `drop` and `relaxation` are uncapacitated. The capacitated `add` reproduces the book's Figure 5.11 (capacity 3, cost 386), and `relaxation` matches every entry of the book's Table 5.9 trace.

`examples/concentrator_location_rectangular.yaml` is the book's small rectangular example, with no center and only terminal-to-concentrator links; its relaxation bound is 21 and its solution costs 22.

`examples/terminal_clustering_com.yaml` runs `terminal_clustering` with COM on the book's ten-terminal example.

### Terminal assignment

`terminal_assignment` connects each terminal to one of the given concentrators (nodes with `site_capacity` or `site_cost`) at least cost, within capacity. Give terminals a `weight` so that capacities bind; with weight 1, a capacity of 2 means two terminals. `examples/terminal_assignment_optimal.yaml` is the book's six-terminal example, with only terminal-to-concentrator costs: its least cost is 15.

- `greedy` takes the terminal that would lose most if its nearest concentrator filled up (`alpha`, near 1, controls this) and works for any weights. It can fail when the capacity is very tight; `exchange: true` then swaps or moves terminals to improve the result.
- `optimal` finds the least-cost assignment with the book's augmenting-path method (terminals of equal weight only).

### Bin packing and loops

`bin_packing` packs terminal weights onto lines of a fixed capacity, largest first. `examples/bin_packing_best_fit.yaml` is the book's Example 5.4: First Fit needs three lines and Best Fit two, as in its Table 5.1.

`loop_design` joins terminals into loops through the center (Clarke-Wright): every terminal starts on its own loop with two direct links, and loops merge at their end nodes while that saves money. The formula for the saving is garbled in the scan I worked from, so this is the standard Clarke-Wright saving, c_i0 + c_j0 - c_ij; check it against your copy of the book. Dual-homed loops (two centers) are not implemented. `examples/loop_design_explicit_costs.yaml` runs it on Figure 5.1's nodes.

For the Unified-family tree methods (`prim`, `martin`, `vam`, `weight`, `hybrid`) the book gives the idea but no worked numbers. They are tested against independent implementations (Prim and Martin) and against the heap-based methods (Esau-Williams and Kruskal expressed as V functions), and on average they rank as the book says: Esau-Williams best, Prim's weakest. They re-evaluate every tradeoff after each merge, so they are slower than `unified` on large problems.

## What is included

| Name | Kind | Description |
|---|---|---|
| `centralized_tree` | algorithm | Single-center tree design: a `tree` slot builds a capacitated spanning tree, then links are sized and costed |
| `concentrator_location` | algorithm | Choose concentrator sites and assign terminals to them (`location` slot: `add`, `drop`, `relaxation`) |
| `bin_packing` | algorithm | Pack terminal weights onto as few lines of a given capacity as possible (`packing` slot: `first_fit`, `best_fit`, `worst_fit`) |
| `loop_design` | algorithm | Connect terminals to the center on loops instead of a tree (`loops` slot: `clarke_wright`) |
| `terminal_assignment` | algorithm | Connect each terminal to one of the given concentrators at least cost within their capacities (`assignment` slot: `greedy`, `optimal`) |
| `terminal_clustering` | algorithm | Group terminals into weight-limited clusters (`clustering` slot: `com`) and name a head for each |
| `tree_routing` | algorithm | Baseline design: a `backbone` slot builds a tree, a `routing` slot routes every demand over it, then links are sized and costed |
| `greedy`, `optimal` | slot `assignment` | Terminal assignment. `greedy` handles any weights (tradeoff parameter `alpha`, optional pairwise `exchange`); `optimal` finds the least-cost assignment for terminals of equal weight by augmenting paths |
| `add`, `drop` | slot `location` | Greedy concentrator location: start from the center and add concentrators, or start with all sites and drop them. `add` also handles concentrator capacity |
| `relaxation` | slot `location` | Erlenkotter's relaxation: a lower bound on the best total cost, and a solution (Drop on the concentrators whose spare cost ran out) |
| `com` | slot `clustering` | Center-of-mass clustering; `cost_rounding: trunc` reproduces the book's integer arithmetic |
| `esau_williams` | slot `cmst` | Esau-Williams capacitated minimum spanning tree heuristic |
| `greedy` | slot `cmst` | Greedy CMST: Kruskal's algorithm with a limit on branch weight |
| `unified` | slot `cmst` | Unified algorithm; `vfunction` is `esau_williams` (default) or `kruskal` |
| `sharma` | slot `cmst` | Sharma's angular sweep followed by an MST per sector; `direction`, `iterate_starts` |
| `hybrid` | slot `cmst` | The Unified algorithm with V = `center_factor` x (distance to the center) + `weight_factor` x (component weight): Kruskal is (0, 0), Esau-Williams (1, 0), "twice the cost from the center" (2, 0) |
| `prim`, `martin` | slot `cmst` | Prim's algorithm grown from the center, and Martin's reverse Prim (grow a line from the farthest node until it attaches to the center) |
| `vam` | slot `cmst` | Vogel's approximation on feasible neighbors: V is the gap between a component's nearest and second-nearest feasible links |
| `weight` | slot `cmst` | V proportional to the component's weight (`scale` converts weight to cost units) |
| `first_fit`, `best_fit`, `worst_fit` | slot `packing` | Bin packing, largest first (`decreasing: false` packs in node order) |
| `clarke_wright` | slot `loops` | Loops through the center by the Clarke-Wright savings rule; `max_nodes`, and `tsp: none, two_opt or exact` to reorder each loop |
| `mst` | slot `backbone` | Minimum spanning tree: `kruskal`, `prim`, `boruvka` |
| `shortest_path` | slot `routing` | Routes each demand: `dijkstra`, `bellman_ford`, `floyd_warshall` |
| `components`, `max_flow`, `min_cost_flow` | library functions | Connected components and single-commodity flows |

Choose any `cmst` method in the YAML, for example `tree: {method: sharma, params: {iterate_starts: true}}`, or compare them all with `python examples/compare_cmst.py`.

All of these share one signature, `fn(problem, edges=None, *, params=None, **inputs)`, where `edges=None` means the complete graph, so any of them can be called directly from Python:

```python
from sand_mcp.models import Problem, Node, Demand, LinearTariff
from sand_mcp.graph import mst, shortest_path

problem = Problem(
    nodes=[Node(id="A", x=0, y=0), Node(id="B", x=10, y=0), Node(id="C", x=10, y=8)],
    demands=[Demand(src="A", dst="C", volume=1)],
    tariff=LinearTariff(cost_per_unit=0.01),
)
tree = mst(problem)               # [('A', 'B'), ('B', 'C')]
shortest_path(problem, tree)      # {'A->C': ['A', 'B', 'C']}
```

Solutions (`Solution` in `sand_mcp.models`) hold `links` (child side `a`, parent side `b`, `flow`, `capacity`, `cost`), `routes`, `total_cost`, `metrics`, and `slots_used`.

## Roadmap

Delay-based routing and capacity assignment, and mesh topology optimization. None of these exist yet.

## Project layout

```
src/sand_mcp/   package: models, registry, config, graph (graph algorithms), cmst (capacitated trees), location (concentrator location, clustering), centralized, tree_routing, server, CLI
examples/       runnable configurations and data
tests/          pytest suite
docs/           images used by this README
```

## Acknowledgement

The algorithms follow Aaron Kershenbaum's *Telecommunications Network Design Algorithms*. This is an independent implementation and is not affiliated with the author or publisher.

## References

Kershenbaum, A. *Telecommunications Network Design Algorithms*. McGraw-Hill, 1993.


## License

Apache-2.0. See [LICENSE](LICENSE).


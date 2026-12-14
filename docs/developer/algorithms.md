# Algorithm and slot catalog

This page is the reference for what each registered algorithm and slot method does today:
what it consumes, what it returns, which metrics it reports and where its limits are. It is
also the place to update when behaviour changes.

Algorithms are top-level entries in `registry._ALGORITHMS`. Slot methods are entries in
`registry._SLOT_IMPLS[kind]`. `sand-mcp list` prints the live list; use it as the source of
truth if this page drifts.

## Top-level algorithms

| Algorithm | Slots (defaults) | Needs | Main output |
|---|---|---|---|
| `centralized_tree` | `tree` (`esau_williams`) | discrete tariff, `center`, `capacity` | capacitated tree, sized links, routes to center |
| `tree_routing` | `backbone` (`mst`), `routing` (`shortest_path`) | demands, tariff | backbone links, routes, flows |
| `concentrator_location` | `location` (`add`) | terminals, candidate sites | selected sites, assignment, links |
| `terminal_assignment` | `assignment` (`greedy`) | terminals, given concentrators, capacities | assignment, access links |
| `terminal_clustering` | `clustering` (no default) | terminals with coordinates | clusters, heads, access links |
| `bin_packing` | `packing` (`first_fit`) | terminal weights, capacity | bins/lines, line count |
| `loop_design` | `loops` (`clarke_wright`) | terminals, center | loops, links, routes |

## `centralized_tree`

**Purpose.** Single-center tree design. A `cmst` method builds a spanning tree rooted at a
center with a per-branch weight limit; the top level then sizes and costs every link.

**Params** (`CentralizedTreeParams`):

| Name | Type | Notes |
|---|---|---|
| `center` | `str` | Must be a node id. Inherited by the `tree` slot. |
| `capacity` | `float > 0` | Maximum total node weight on a branch. Inherited by the `tree` slot. |

**Requirements.**

- `problem.tariff` must be a `DiscreteTariff`. The error explains that with a linear tariff
  the direct star is always cheapest.
- `capacity` must not exceed the largest line capacity times `max_utilization`.
- The `tree` slot must return a spanning tree; `nx.is_tree` is checked. This catches a slot
  that returns a forest or a cycle.
- Every node except the center must be reachable under the chosen method's rules. With a
  partial explicit table, methods can fail to connect a node; that is reported.

**Computation.**

1. Call `slots["tree"](problem)` to get undirected edges.
2. BFS from the center to get parents and a root-first order.
3. `load[n]` starts as `Node.weight` and is accumulated bottom-up, so a link carries the
   weight of the whole subtree below it.
4. Emit one `Link` per non-center node with `a = child`, `b = parent`, `flow = load[child]`,
   and capacity/cost from the tariff. Sort by `(a, b)`.
5. Build `routes["n->center"]` by walking parents.
6. Compute metrics.

**Metrics.**

| Metric | Meaning |
|---|---|
| `star_cost` | Cost of connecting every non-center node directly to the center. Omitted when the center is not linked to every node (possible with a partial explicit table). |
| `saving_pct` | `100 * (1 - total / star)`, when `star_cost` exists and is positive. |
| `branches` | Number of neighbors of the center in the tree. |
| `max_branch_load` | Largest total weight hanging off one center neighbor. |
| `max_link_utilization` | Maximum `flow / capacity`. |

**Note on `total_cost`.** The sum of link costs, not the star cost. For a tree the tariff
cost of each link already reflects the chosen line type.

## `tree_routing`

**Purpose.** A baseline, not an optimizer: build a spanning-tree backbone, route every
demand over it, then size and cost the links.

**Params.** `NoParams` (empty).

**Requirements.**

- At least one demand.
- A tariff (linear or discrete).

**Computation.**

1. `backbone` slot (`mst` by default) returns a tree.
2. `routing` slot returns one path per demand over that tree.
3. Each demand adds its volume to every edge on its path, in both directions. The result is
   an undirected `flow` per edge.
4. Edges in the backbone that no route uses remain with `flow = 0` and are costed at zero
   under a linear tariff (and at the smallest option's distance cost under a discrete
   tariff).
5. `max_hops`, if set, rejects any route with more hops.

**Metrics.**

| Metric | Meaning |
|---|---|
| `backbone_length` | Sum of link distances. |
| `total_demand` | Sum of volumes. |
| `avg_hops` | Volume-weighted average hop count. |
| `max_hops` | Largest hop count among the demands. |
| `max_link_utilization` | Maximum `flow / capacity` over positive-capacity links. |

**Limitations.** The backbone and routing are independent; this is not a joint
topology/routing optimizer. It is a useful reference design and a template for future
algorithms.

## `concentrator_location`

**Purpose.** Choose which candidate sites become concentrators and assign terminals to them.

**Params** (`LocationParams`):

| Name | Type | Notes |
|---|---|---|
| `center` | `str \| None` | If set, terminals may connect directly to it, and selected sites link to it. |
| `capacity` | `float > 0 \| None` | Default concentrator capacity. A site's `site_capacity` overrides it. |

**Roles.**

- Terminals: nodes with `terminal=True`, excluding the center.
- Sites: nodes with `site_cost` set, excluding the center.
- The cost of connecting terminal `t` to site `s` is `Problem.distance(t, s)`; it is 0 when
  `t == s`, so a terminal that is also a site can serve itself for free.
- A terminal may connect to the center if `center` is set; that connection costs
  `distance(t, center)`.
- `site_cost` includes the line from the site to the center. When a center is set, the top
  level adds a `site -> center` link whose cost is the site cost, so `total_cost` is also the
  sum of link costs. Without a center, selected sites are still charged in `total_cost`, but
  there is no site link to carry that cost.

**Output.**

- `total_cost = sum(site_cost of selected) + sum(access cost of every terminal)`.
- `links`: terminal-to-site (or terminal-to-center) access links, plus site-to-center links
  when a center exists. Sorted by `(a, b)`.
- `routes`: `t->center` (via the assigned site) when a center exists, otherwise `t->home`.
- `metrics`: `concentrators`, `concentrator_cost`, `access_cost`, `max_load`.
- `relaxation` additionally reports `lower_bound` and `gap_pct`.
- `assignment` maps every terminal to its concentrator or to the center.
- `concentrators` lists the selected sites (the center is not listed).

**Methods.** See [`add`](#add), [`drop`](#drop), [`relaxation`](#relaxation).

## `terminal_assignment`

**Purpose.** Given fixed concentrators, connect every terminal to one of them within
capacity at least total cost.

**Params** (`AssignmentParams`):

| Name | Type | Notes |
|---|---|---|
| `center` | `str \| None` | Excluded from terminals and concentrators. |
| `capacity` | `float > 0 \| None` | Default capacity when a concentrator has no `site_capacity`. |

**Roles.**

- Terminals: `terminal=True` nodes, excluding the center.
- Concentrators: nodes, excluding the center, with `site_cost` **or** `site_capacity` set.
- Capacity: `site_capacity`, else `params.capacity`, else unlimited.
- Costs: `Problem.distance(t, c)`.

**Output.**

- `total_cost` is the sum of terminal-to-concentrator costs only. The concentrators are
  given, so their site costs are not counted.
- A terminal placed on itself costs 0 and emits no link.
- `metrics`: `terminals`, `concentrators_used`, `max_load`, `max_utilization`.
- `concentrators` is the sorted set of concentrators that received at least one terminal.

**Methods.** [`greedy`](#assignment-greedy), [`optimal`](#assignment-optimal).

## `terminal_clustering`

**Purpose.** Group terminals into weight-limited clusters and name one head per cluster.

**Params** (`ClusteringParams`): `center` (optional, excluded from clustering).

**Output.**

- Each terminal is linked to its cluster's head. `total_cost` is the sum of those link
  costs; no concentrator cost is involved.
- A head is the member closest to the cluster's weighted center of mass; for zero total
  weight the unweighted centroid is used.
- `metrics`: `clusters`, `max_cluster_weight`.
- `assignment` maps each terminal to its head; `concentrators` lists the heads.

**Method.** [`com`](#com).

## `bin_packing`

**Purpose.** Pack terminal weights onto as few lines of fixed capacity as possible.

**Params** (`BinPackingParams`):

| Name | Type | Default | Notes |
|---|---|---|---|
| `capacity` | `float > 0` | required | Line capacity. |
| `center` | `str \| None` | `None` | Excluded from the items. |
| `decreasing` | `bool` | `True` | Largest-first; `False` packs in node order. |
| `line_cost` | `float >= 0` | `1.0` | Cost of one line. |

**Output.**

- `links` is empty; there is no topology.
- `assignment` maps each terminal to `line1`, `line2`, ...
- `total_cost = number_of_lines * line_cost`.
- `metrics`: `lines`, `lower_bound` (`ceil(total_weight / capacity)`), `average_fill`,
  `max_load`.

**Methods.** [`first_fit`](#packing-methods), [`best_fit`](#packing-methods),
[`worst_fit`](#packing-methods).

## `loop_design`

**Purpose.** Connect terminals to the center on loops instead of a tree.

**Params** (`LoopDesignParams`):

| Name | Type | Notes |
|---|---|---|
| `center` | `str` | Required. |
| `capacity` | `float > 0 \| None` | Maximum loop weight; inherited by the `loops` slot. |

**Computation.**

- The `loops` slot returns loops as ordered terminal ids, starting from the center and
  returning to it.
- Traffic travels one way around each loop. For the path `[center, t1, t2, ..., c]`, the
  first link carries 0; after visiting a node its weight is added to the carried flow. This
  models traffic heading toward the center.
- Link capacity is `max(params.capacity or loop_weight, carried)`.
- Routes are the suffix of the loop from each terminal back to the center.
- `assignment` maps terminals to `loop1`, `loop2`, ...
- `metrics`: `loops`, `max_nodes_on_a_loop`, `max_loop_weight`, `baseline_cost`
  (`2 * distance(t, center)` per terminal), `saving_pct`.

**Method.** [`clarke_wright`](#clarke_wright).

**Limit.** Dual-homed loops are not implemented.

## Slot methods

### `cmst` (used by `centralized_tree.tree`)

Every `cmst` method takes `CmstParams` or a subclass: `center` and `capacity`. All return a
sorted list of undirected edges forming a spanning tree whose branches off the center stay
within `capacity`. `edges`, when supplied, restricts the allowed links; see
[architecture.md](architecture.md#edges-and-partial-networks).

| Method | Params | Idea | Notes |
|---|---|---|---|
| `esau_williams` | `EsauWilliamsParams` | Start from a star; repeatedly add the most negative tradeoff `d(i,j) - d(gateway, center)` that fits. | Requires a center link to every node. `O(n^3)`. |
| `greedy` | `CmstParams` | Kruskal by increasing distance, accepting a link when the merged component fits. | Reduces to MST when capacity is loose. |
| `unified` | `UnifiedParams` | Lazy heap of `d(i,j) - V(component)`. | `vfunction: esau_williams` reproduces Esau-Williams; `kruskal` reproduces greedy. |
| `sharma` | `SharmaParams` | Sort by angle around the center, sweep into capacity-sized sectors, then an MST per sector. | Needs `x`/`y` for every node. `direction: clockwise \| counterclockwise \| both`; `iterate_starts`. |
| `hybrid` | `HybridParams` | Exhaustive best tradeoff with `V = center_factor * d(component, center) + weight_factor * weight(component)`. | `(1,0)` = Esau-Williams, `(0,0)` = Kruskal. `O(n^3)`. |
| `weight` | `WeightParams` | `V = scale * component weight`. | Favours heavy components; ignores center distance. |
| `prim` | `CmstParams` | Prim grown from the center, respecting capacity. | Tends to strand far nodes. |
| `martin` | `CmstParams` | Reverse Prim: grow a line from the farthest node until it reaches the center; repeat. | Can strand nodes between lines. |
| `vam` | `CmstParams` | Vogel: `V = second-nearest feasible link cost - nearest`. | Re-evaluates after every merge. |

The variants in `variants.py` (`hybrid`, `weight`, `prim`, `martin`, `vam`) use an
exhaustive engine that recomputes tradeoffs after every merge. The book's "strict" form is
`O(n^3)`; `unified` keeps a lazy heap and is faster on large instances.

### `backbone` (used by `tree_routing.backbone`)

| Method | Params | Returns |
|---|---|---|
| `mst` | `MstParams`: `weight: distance \| hops`, `algorithm: kruskal \| prim \| boruvka` | Sorted edges of a minimum spanning tree, or a spanning forest if disconnected. |

`weight: hops` treats every edge as length 1, so the tree minimizes hop count rather than
distance.

### `routing` (used by `tree_routing.routing`)

| Method | Params | Returns |
|---|---|---|
| `shortest_path` | `ShortestPathParams`: `weight: distance \| hops`, `algorithm: dijkstra \| bellman_ford \| floyd_warshall` | `{"src->dst": [nodes]}` for every demand. |

A demand with no path raises `NoRouteError` (a `ValueError`). With `weight: hops`, the
shortest path minimizes hop count. The routing method is given the backbone edges as its
`edges` argument, so it routes only over the tree.

### `location` (used by `concentrator_location.location`)

All return `location.LocationResult`:

```python
@dataclass
class LocationResult:
    selected: list[str]
    assignment: dict[str, str]
    lower_bound: float | None = None
    details: dict = {}
```

#### `add`

Params: `AddParams` (`center`, `capacity`, `th_move`).

- Requires `center`; every terminal must be linked to the center because it starts there.
- Starts with every terminal on the center.
- Repeatedly evaluates each site: the site cost plus the savings from moving terminals to
  it, respecting its capacity.
- Adds the site with the most negative expense while one exists.
- A terminal already on a concentrator moves only if the saving exceeds `th_move`.
- Supports capacities through `site_capacity` or `params.capacity`.

#### `drop`

Params: `DropParams` (`center`, `capacity` unused).

- Uncapacitated only. If any site has a finite capacity (from `site_capacity` or
  `params.capacity`), it raises rather than silently ignoring it.
- Starts with every site selected.
- Repeatedly computes the expense of dropping a site (its cost saved minus the increase in
  access cost for terminals that used it) and drops the most negative while one exists.
- The center is never dropped.

#### `relaxation`

Params: `RelaxationParams` (`center`, `capacity` unused).

- Uncapacitated only, same check as `drop`.
- Erlenkotter-style relaxation: pushes terminals up through their nearest-site levels,
  paying out of the "spare" cost of nearer sites, producing a lower bound.
- Builds a feasible solution with `drop` restricted to the sites whose spare ran out.
- `details` contains `row_values`, `spare`, `bounds_by_level`, `trace`,
  `zero_spare_sites`.
- The top level adds `lower_bound` and `gap_pct` to metrics.

### `clustering` (used by `terminal_clustering.clustering`)

#### `com`

Params: `ComParams`:

| Name | Type | Meaning |
|---|---|---|
| `center` | `str \| None` | Excluded from terminals. |
| `n_clusters` | `int > 0` | Stop when this many clusters remain. |
| `weight_limit` | `float > 0` | Maximum total weight of a cluster. |
| `cost_factor` | `float > 0` | Merge only while centers are closer than `cost_factor * max_pairwise_distance`. |
| `cost_rounding` | `none \| trunc` | `trunc` truncates distances and centers to integers, reproducing the book's arithmetic. |

- Requires `x` and `y` for every terminal.
- Starts with one cluster per terminal and merges the closest pair of live clusters, using
  centers of mass, while both limits allow it and the distance threshold is not reached.
- A heap carries pair distances with version stamps, so merges invalidate stale entries.
- Returns clusters sorted by first-member order, with members in original node order.

### `assignment` (used by `terminal_assignment.assignment`)

Both return `dict[terminal, concentrator]`.

#### `assignment: greedy`

Params: `GreedyParams` (`center`, `capacity`, `alpha`, `exchange`).

- `alpha` in `[0, 1]` weights the second-nearest alternative in the tradeoff
  `c(nearest) - alpha * c(second nearest)`.
- Terminals with a large tradeoff (they lose most if their nearest fills) are placed first.
- `exchange: true` runs the local improvement pass: single moves and pairwise swaps while
  a cheaper feasible change exists, up to 10,000 iterations.
- Handles arbitrary weights. Can fail on tightly constrained instances; the error suggests
  adding capacity or using `optimal`.

#### `assignment: optimal`

Params: `OptimalParams` (`center`, `capacity`).

- Requires all terminal weights to be equal (within `1e-9`). Capacity then becomes a count:
  `floor(capacity / weight)` terminals per concentrator.
- Phase 1: assign each terminal to its nearest concentrator while there is room.
- Phase 2: for each unassigned terminal, build the compressed auxiliary graph and find the
  cheapest augmenting path (Bellman-Ford; negative arcs are possible, negative cycles are
  not). Reassign along the path.
- The result is provably least cost for equal weights.
- Raises if total capacity is insufficient or a terminal cannot reach any concentrator.

### `packing` (used by `bin_packing.packing`)

All take `PackParams` (`capacity`, `center`, `decreasing`) and return bins as lists of
terminal ids in placement order. Items are sorted largest first unless `decreasing: false`.
A terminal heavier than the bin capacity is an error.

#### Packing methods

| Method | Rule |
|---|---|
| `first_fit` | First bin with room. |
| `best_fit` | Bin with room and the least slack. |
| `worst_fit` | Bin with room and the most slack. |

Ties go to the earlier bin. When no bin fits, a new one is opened.

### `loops` (used by `loop_design.loops`)

#### `clarke_wright`

Params: `LoopParams`:

| Name | Type | Meaning |
|---|---|---|
| `center` | `str` | Required. |
| `capacity` | `float \| None` | Maximum total weight on one loop. |
| `max_nodes` | `int \| None` | Maximum terminals on one loop. |
| `tsp` | `none \| two_opt \| exact` | Reorder each loop as a shorter tour through the center. |

- Requires every terminal to have a link to the center (loops start from direct links).
- Starts with one loop per terminal: `[t]`, meaning two direct center links.
- Savings are `d(i, center) + d(j, center) - d(i, j)`.
- Merges happen at loop end nodes only, biggest saving first, while the saving is positive
  and the weight/member limits allow it.
- `tsp: exact` uses Held-Karp and allows at most 12 terminals per loop; `two_opt` is the
  fallback for larger loops.

## Library-only graph functions

`graph.py` also provides functions that are not registered as slots:

```python
components(problem, edges=None, *, params=None) -> list[list[str]]
max_flow(problem, edges=None, *, params=None, capacity, source, sink) -> (value, arcs)
min_cost_flow(problem, edges=None, *, params=None, capacity, supply) -> dict[arc, flow]
```

- `components` returns sorted connected components.
- `max_flow` treats each undirected edge as two arcs of equal capacity.
- `min_cost_flow` uses the edge weight as cost per unit flow; `supply` is positive at
  sources and negative at sinks and must sum to zero. NetworkX's solver is most reliable with
  integer capacities, supplies and weights (use `weight: hops` or scale distances).

These are useful building blocks for a future top-level algorithm. If you want them
selectable in YAML, wrap them in a slot kind (see
[extending.md](extending.md#recipe-3-add-a-new-slot-kind)).

## Current limitations

These are deliberate scope choices, not bugs:

- **No delay-based routing or capacity assignment.** The roadmap mentions it; nothing in the
  package models queueing delay or assigns capacities to minimize delay.
- **No mesh topology optimization.** Only tree, loop, star-like location and packing
  designs exist.
- **Dual-homed loops are not implemented.** `loop_design` assumes one center.
- **`drop` and `relaxation` are uncapacitated.** The book gives no capacitated version.
  They raise rather than ignore a finite capacity. Use `add` for capacitated location.
- **`optimal` assignment requires equal terminal weights.** It counts terminals per
  concentrator. Use `greedy` for arbitrary weights.
- **Exact TSP is capped at 12 terminals per loop.** Held-Karp is exponential.
- **Heuristics, not exact solvers.** Most `cmst` methods are `O(n^3)` and intended for
  teaching-size problems. `unified` uses a lazy heap; the variants recompute exhaustively.
- **`max_hops` is only enforced by `tree_routing`.** Other algorithms accept the field but
  ignore it.
- **`centralized_tree` requires a discrete tariff.** A linear tariff makes the direct star
  optimal by construction, so the algorithm rejects it instead of returning a misleading
  result.
- **`esau_williams` requires a complete star from the center.** On a sparse explicit
  network, use `greedy`, `unified`, `sharma`, or a variant.
- **No multi-commodity flow.** `max_flow` and `min_cost_flow` are single-commodity.

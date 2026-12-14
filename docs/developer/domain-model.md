# Domain model and configuration

The domain layer is `src/sand_mcp/models.py`. It defines the validated `Problem` that every
algorithm consumes and the `Solution` that every algorithm returns. `src/sand_mcp/config.py`
sits above it and converts YAML plus CSV files into those objects.

Read this page before changing a model field, adding a node role, or debugging a
configuration that "looks right" but is rejected.

## Inputs

### `Node`

```python
class Node(BaseModel):
    id: str
    x: float | None = None
    y: float | None = None
    weight: float = 0.0          # >= 0
    terminal: bool = True
    site_cost: float | None = None       # >= 0
    site_capacity: float | None = None   # > 0
```

| Field | Required | Meaning |
|---|---|---|
| `id` | yes | Unique text id. Numeric ids are strings; write `"0"` in YAML. |
| `x`, `y` | depends | Required for `euclidean` and `manhattan`. Required by methods that use geometry: `sharma` (angles) and `com` (center of mass). Optional for `explicit`. |
| `weight` | no | Non-negative. Traffic originated, terminal count, or demand magnitude, depending on the algorithm. Default 0. |
| `terminal` | no | `True` means the node needs service. `False` marks a pure candidate site. Default `True`. |
| `site_cost` | no | Makes the node a candidate concentrator site. The cost includes the line from the site to the center, when a center exists. |
| `site_capacity` | no | Capacity of a concentrator placed at this node. Overrides the algorithm's default capacity. |

A node can be both a terminal and a candidate site. When a terminal is assigned to itself,
`Problem.distance(t, t)` is 0 and no link is emitted.

Roles are interpreted per algorithm, not globally:

- `centralized_tree` ignores `terminal`/`site_*`; it uses `weight` and a `center` parameter.
- `concentrator_location` uses terminals, sites and an optional center.
- `terminal_assignment` uses terminals and treats `site_cost` or `site_capacity` as the mark
  of a given concentrator.
- `terminal_clustering`, `bin_packing` and `loop_design` use `terminal` and `weight`.
- `tree_routing` uses nodes as graph vertices; `demands` carry the traffic.

### `Demand`

```python
class Demand(BaseModel):
    src: str
    dst: str
    volume: float   # > 0
```

One row per **directed** demand. `A->B` and `B->A` are separate rows. Self-demands are
rejected. Repeated pairs are allowed and are not merged; `tree_routing` accumulates their
volume.

### `PairCost`

```python
class PairCost(BaseModel):
    a: str
    b: str
    cost: float   # >= 0, finite
```

An explicit link cost. Costs are symmetric, so list each pair once. `Problem` normalizes
pairs with `a <= b` internally. Duplicate pairs and self-links are rejected.

### Tariffs

A tariff converts flow and distance into a line capacity and a cost. It is a discriminated
union on `type`:

```python
tariff: {type: linear, cost_per_unit: 0.01}
tariff:
  type: discrete
  options:
    - {capacity: 2, cost_per_distance: 0.6}
    - {capacity: 5, cost_per_distance: 1.0}
```

`LinearTariff`:

- `capacity_for(flow) = flow` (continuous capacity);
- `link_cost(flow, distance) = flow * cost_per_unit * distance`.

`DiscreteTariff`:

- options must have strictly increasing capacities;
- `option_for(flow)` picks the first option whose capacity is at least `flow`;
- `capacity_for(flow)` is that option's capacity;
- `link_cost(flow, distance)` is that option's `cost_per_distance * distance`;
- a flow above the largest capacity raises `ValueError`.

Tariffs are optional at the `Problem` level because location, clustering, assignment, packing
and loop examples can work with raw distances. Algorithms that size links call
`problem.link_cost` / `problem.link_capacity` and fail clearly when no tariff is present.

### Utilization

`Problem.max_utilization` is in `(0, 1]` and defaults to 1.0. Both link helpers divide the
flow by it before consulting the tariff:

```python
def link_cost(self, a, b, flow):
    return self._tariff().link_cost(flow / self.max_utilization, self.distance(a, b))

def link_capacity(self, flow):
    return self._tariff().capacity_for(flow / self.max_utilization)
```

So with `max_utilization: 0.8`, a flow of 4 is priced and sized as 5. The reported
`Link.flow` remains the real flow; utilization is `flow / capacity`.

## `Problem` and its invariants

```python
class Problem(BaseModel):
    nodes: list[Node]                 # at least 2
    demands: list[Demand] = []
    tariff: Tariff | None = None
    distance_metric: Literal["euclidean", "manhattan", "explicit"] = "euclidean"
    link_costs: list[PairCost] = []
    max_utilization: float = 1.0      # 0 < x <= 1
    max_hops: int | None = None       # >= 1
```

The model validator enforces:

- node ids are unique;
- demands reference known nodes and are not self-demands;
- with `explicit`: every `link_costs` endpoint is a known node, no self-link, no duplicate
  pair;
- with `euclidean` or `manhattan`: `link_costs` must be empty and every node must have
  `x` and `y`;
- `max_utilization` and `max_hops` ranges.

Derived values (cached, treat `Problem` as immutable):

| Member | Meaning |
|---|---|
| `index` | `{node id: Node}` |
| `cost_index` | `{(a, b): cost}` with `a <= b`, from `link_costs` |
| `complete` | `True` unless an explicit table is missing some pairs |
| `linked(a, b)` | `True` if the link can exist; a node is linked to itself |
| `linked_pairs()` | Every allowed pair as sorted tuples |
| `distance(a, b)` | Computed length, explicit cost, 0 for `a == b`, `math.inf` if unlisted |

### Sparse explicit networks

`distance_metric: explicit` turns `link_costs` into the complete truth about connectivity.
A pair that is not listed has no link. `distance` returns `math.inf` for it; the graph
helpers skip it or raise depending on whether the caller passed an edge restriction.

This is why several algorithms check `problem.linked(...)` before adding an edge, and why
`cmst._allowed` intersects a caller's edge list with `linked_pairs()`. `esau_williams` is the
one `cmst` method that requires a center link to every node, because it starts from a star.

## Outputs

### `Link`

```python
class Link(BaseModel):
    a: str
    b: str
    capacity: float
    flow: float = 0.0
    cost: float = 0.0
```

An undirected link, stored once. For tree designs `a` is the child side and `b` the parent
side. `capacity` is the line size chosen by the tariff; `flow` is the real carried flow;
`cost` is the tariff cost for that link.

### `Solution`

```python
class Solution(BaseModel):
    algorithm: str
    links: list[Link]
    routes: dict[str, list[str]] = {}   # "src->dst" -> node path
    total_cost: float
    metrics: dict[str, float] = {}
    slots_used: dict[str, str] = {}     # slot -> method name, set by Plan.run
    assignment: dict[str, str] = {}     # terminal -> concentrator / cluster head
    concentrators: list[str] = []       # selected sites or cluster heads
```

Example (abridged from `examples/centralized.yaml`):

```json
{
  "algorithm": "centralized_tree",
  "links": [
    {"a": "n1", "b": "O", "capacity": 5.0, "flow": 5.0, "cost": 28.284271247461902},
    {"a": "n10", "b": "n9", "capacity": 5.0, "flow": 1.0, "cost": 30.4138126514911}
  ],
  "routes": {"n1->O": ["n1", "O"], "n10->O": ["n10", "n9", "O"]},
  "total_cost": 288.28507415724806,
  "metrics": {"star_cost": 441.5995021528007, "saving_pct": 34.717980262238456, "branches": 6.0},
  "slots_used": {"tree": "esau_williams"}
}
```

Rules:

- `slots_used` is written by `Plan.run` after the algorithm returns.
- `metrics` values are floats. Keep names consistent when the meaning matches.
- `routes` keys use `graph.route_key(src, dst)` → `"src->dst"`.
- `assignment` and `concentrators` are only populated by location, clustering, assignment,
  packing and loop algorithms.

## Configuration layer

`config.py` defines the YAML shape and the conversion to `Problem`.

```python
class ProblemSpec(BaseModel):
    nodes: Path | list[Node]
    demands: Path | list[Demand] = []
    tariff: Tariff | None = None
    distance_metric: str = "euclidean"
    link_costs: Path | list[PairCost] = []
    max_utilization: float = 1.0
    max_hops: int | None = None

    def build(self, base: Path) -> Problem: ...

class SlotChoice(BaseModel):
    method: str
    params: dict[str, Any] = {}

class RunConfig(BaseModel):
    problem: ProblemSpec
    algorithm: str
    params: dict[str, Any] = {}
    slots: dict[str, SlotChoice] = {}
    output: OutputSpec = Field(default_factory=OutputSpec)
```

All three models use `extra="forbid"`, so a typo such as `sites:` instead of `slots:` is a
validation error, not a silent omission.

### CSV loading

`ProblemSpec.build(base)` uses one helper for all three tables:

```python
def rows(src, model):
    if isinstance(src, list):
        return src
    with open(base / src, newline="") as f:
        return [model(**{k: v for k, v in r.items() if v not in (None, "")})
                for r in csv.DictReader(f)]
```

Consequences:

- Header names must match the model field names exactly.
- Unknown columns fail because the models forbid extra fields.
- Empty cells are dropped, so the model default applies. `x=` with no value is treated as
  missing, not as zero.
- Values arrive as strings from `csv`; Pydantic coerces numbers and booleans.
- Relative paths resolve against `base`, which is the YAML file's directory or the MCP
  `base_dir`.

Expected headers:

```csv
id,x,y,weight,terminal,site_cost,site_capacity
src,dst,volume
a,b,cost
```

Only the columns a model requires need to be present. Common minimal files:

```csv
id,x,y,weight
O,50,50,0
n1,10,10,2
```

```csv
a,b,cost
0,1,7
0,2,8
1,2,6
```

### The four entry points

```python
load_config(path) -> (RunConfig, base_dir)
plan_for(cfg, base) -> (Problem, Plan)      # validate without running
solve(cfg, base) -> Solution
run_file(path, write=True, out=None) -> Solution
```

- `load_config` only parses and validates the YAML; it does not build the `Problem`.
- `plan_for` builds the `Problem` and resolves the `Plan`. This is the right call for a
  "validate only" path; the MCP `validate_inputs` tool uses it.
- `solve` builds and runs.
- `run_file` loads, solves and (unless `write=False`) writes JSON to `out` or
  `base / cfg.output.path`.

`output.path` defaults to `out/solution.json` and is resolved relative to the YAML file, not
the current working directory. The CLI's `-o` overrides it; the parent directory is created
if needed.

### YAML to model mapping

| YAML | Model |
|---|---|
| `problem.nodes` (path or list) | `list[Node]` |
| `problem.demands` | `list[Demand]` |
| `problem.link_costs` | `list[PairCost]`, only with `explicit` |
| `problem.tariff` | `LinearTariff` or `DiscreteTariff` |
| `problem.distance_metric` | `Problem.distance_metric` |
| `problem.max_utilization` | `Problem.max_utilization` |
| `problem.max_hops` | `Problem.max_hops` |
| `algorithm` | registry name |
| `params` | algorithm params model |
| `slots.<name>.method` / `.params` | `SlotChoice` |
| `output.path` | where `run_file` writes |

## Adding or changing a field

If you add a field that algorithms need:

1. Add it to `Node`, `Problem` or a params model with validation and a default.
2. If it comes from YAML, add it to `ProblemSpec` and pass it through `build`.
3. If it comes from CSV, no parser change is needed as long as the header matches the model
   field name; update the documented CSV layout in `server.get_input_formats` and the README.
4. Add a test that rejects invalid values and one that exercises the new behaviour.
5. If the field changes the meaning of existing output, update [algorithms.md](algorithms.md)
   and the `Solution` docs above.

Avoid putting algorithm-specific knobs on `Node`. Prefer a params model owned by the
algorithm or slot. `Node` fields are for data that describes the problem itself; `weight`
and the site roles are shared by several algorithms, which is why they live there.

# sand-mcp
An MCP-Server as an AI interfaces for telecommunication networks design alogorithms.


## Content

- `models.py`: The `Problem` object holds nodes, demands, a tariff (linear or discrete capacities), the distance metric, max utilization, and max hops. `Solution` holds links, routes, total cost, and the slot methods used. Validation catches duplicate nodes, unknown demand endpoints, and self-demands.
- `registry.py`: Algorithms register with `@algorithm` and sub-algorithms with `@slot_impl(kind, name)`. `resolve()` validates the params and slot choices, applies slot defaults, and returns a `Plan`. Errors list the valid options. `describe()` returns JSON Schema for an algorithm's params and slot choices, which is what your MCP layer can use to guide a designer.
- `config.py`: Loads the YAML and builds the `Problem` from CSV files for nodes and demands, so the YAML stays small.
- `mentor.py`: Declares MENTOR's params and its three slots (clustering, backbone, routing) with stub implementations. The parameter names are placeholders until we port the actual algorithm.


## Nodes

`nodes.csv` has a header row and one row per node:

```csv
id,x,y,weight
A,0,0,5
B,10,0,3
C,10,8,4
D,0,9,2
```

| Column | Required | Meaning |
|---|---|---|
| `id` | yes | Unique node name (text). Duplicates are rejected. |
| `x`, `y` | yes | Coordinates (numbers). Distances come from these, using `distance_metric` in the YAML (`euclidean` or `manhattan`). |
| `weight` | no | Non-negative number, default 0. Meant for things like traffic originated or terminal count at the node. |

Rules:

- The header names must match exactly, and unknown columns are rejected.
- Empty cells are treated as missing, so a blank `weight` falls back to 0.
- The units of `x` and `y` are yours to choose, since tariffs are applied per unit of distance.

The matching `demands.csv` uses the header `src,dst,volume`. Both `src` and `dst` must be node ids from `nodes.csv`, `volume` must be greater than 0, and a node can't have a demand to itself.

You can also skip the CSVs and list nodes inline in the YAML as `nodes: [{id: A, x: 0, y: 0, weight: 5}, ...]`.

# Demands

```csv
src,dst,volume
A,B,2
A,C,1.5
D,C,1
```

This is the file `demands.csv`, and it matches the four nodes A to D in `nodes.csv`.

- **Columns:** `src` and `dst` are node ids that must exist in `nodes.csv`. `volume` is a number greater than 0, in whatever traffic units your tariff uses.
- **Direction:** Each row is one demand from `src` to `dst`, and routes are keyed that way (`"A->C"`). If traffic flows both ways, add a second row (`C,A,1.5`). The loader does not assume demands are symmetric. If an algorithm later needs to treat them as undirected, that will be explicit in its params.
- **Duplicates:** Repeating the same `src,dst` pair creates two separate demands. They are not merged, so combine them yourself if you want one.
- **Empty file:** A header-only file is valid and gives a problem with no demands, but routing then returns nothing.

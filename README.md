# sand-mcp
An MCP-Server as an AI interfaces for telecommunication networks design alogorithms.


## Content

- `models.py`: The `Problem` object holds nodes, demands, a tariff (linear or discrete capacities), the distance metric, max utilization, and max hops. `Solution` holds links, routes, total cost, and the slot methods used. Validation catches duplicate nodes, unknown demand endpoints, and self-demands.
- `registry.py`: Algorithms register with `@algorithm` and sub-algorithms with `@slot_impl(kind, name)`. `resolve()` validates the params and slot choices, applies slot defaults, and returns a `Plan`. Errors list the valid options. `describe()` returns JSON Schema for an algorithm's params and slot choices, which is what your MCP layer can use to guide a designer.
- `config.py`: Loads the YAML and builds the `Problem` from CSV files for nodes and demands, so the YAML stays small.
- `mentor.py`: Declares MENTOR's params and its three slots (clustering, backbone, routing) with stub implementations. The parameter names are placeholders until we port the actual algorithm.

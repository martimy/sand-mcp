# MCP server

`sand-mcp serve` exposes the registry and the solver to MCP clients such as Claude Desktop
or Claude Code. The implementation is `src/sand_mcp/server.py`, built on the `mcp` package
(`mcp.server.mcpserver.MCPServer`, pinned to `mcp>=2,<3`).

The server is a thin adapter: it validates paths, converts inputs into a `RunConfig`, and
calls the same `config.plan_for` / `config.solve` functions the CLI uses. It does not
reimplement any algorithm logic.

## Running it

```bash
sand-mcp serve                              # stdio, the default
sand-mcp serve --transport streamable-http  # HTTP on 127.0.0.1:8000
sand-mcp serve --transport streamable-http --host 0.0.0.0 --port 9000
```

Example client configuration:

```json
{
  "mcpServers": {
    "sand-mcp": { "command": "uvx", "args": ["sand-mcp", "serve"] }
  }
}
```

The CLI imports `server` only for the `serve` command, so the other commands do not pay the
MCP import cost (see `__main__.py`).

## Tools

All tools are defined in `server.py` and decorated with `@mcp.tool()`. Their JSON schemas are
derived from the type hints and Pydantic models.

| Tool | Signature | Behaviour |
|---|---|---|
| `list_algorithms` | `() -> dict` | Algorithms with descriptions, slot defaults, methods and inherited params; plus every slot method with its one-line summary. |
| `describe_algorithm` | `(name: str) -> dict` | `registry.describe(name)`: description, params JSON Schema, slots and their choices. |
| `describe_slot_method` | `(kind: str, method: str) -> dict` | `registry.describe_slot(kind, method)`: summary, params schema, and `used_by` (`algorithm.slot` places). |
| `get_input_formats` | `() -> dict` | JSON Schema of `ProblemSpec`, documented CSV layouts, and a list of algorithm-specific rules. |
| `validate_inputs` | `(algorithm, problem, params=None, slots=None, base_dir=None) -> dict` | Builds the problem and resolves the plan without running it. Returns node/demand counts and validated params. |
| `run_algorithm` | `(algorithm, problem, params=None, slots=None, base_dir=None, save_to=None) -> dict` | Solves and returns `Solution.model_dump()`, optionally writing JSON to `save_to`. |
| `run_config_file` | `(config_path, save_to=None) -> dict` | Loads a YAML file and runs it, like `sand-mcp run`. |

The recommended workflow is encoded in `INSTRUCTIONS` and in the `design_network` prompt:

```text
list_algorithms -> get_input_formats -> validate_inputs -> run_algorithm
```

`get_input_formats` is **hand-maintained**. When you add an algorithm, a node role, a CSV
column or a rule, update that function; it is the server's user manual. The algorithm and
slot lists are automatic, but the prose is not.

### Prompt

`design_network(goal: str = "") -> str` walks the assistant through:

1. choose an algorithm and explain why;
2. gather missing nodes, demands, weights, tariffs and capacities;
3. validate and fix problems before running;
4. run, optionally compare slot methods;
5. summarize cost, branches, utilization and caveats.

Prompts are registered with `@mcp.prompt()` and return a plain string.

## Problem input

`problem` is a `ProblemSpec`, exactly the `problem` block of a YAML file. It accepts either
inline lists or CSV paths for `nodes`, `demands` and `link_costs`. Relative paths resolve
against `base_dir`; if `base_dir` is omitted, against `SAND_MCP_ROOT` or the process working
directory.

Node ids are text. Numeric ids must be quoted as strings (`"0"`), both inline and in CSV.

The CSV layouts are documented by `get_input_formats`:

```text
nodes:       id,x,y,weight,terminal,site_cost,site_capacity
demands:     src,dst,volume
link_costs:  a,b,cost
```

Unknown columns are rejected by Pydantic, so the header must match the model exactly.

## Path handling and sandboxing

The server reads and writes files, so it constrains paths.

```python
def _root() -> Path | None:
    r = os.environ.get("SAND_MCP_ROOT")
    return Path(r).expanduser().resolve() if r else None

def _allowed(path: Path) -> Path:
    path = path.expanduser().resolve()
    root = _root()
    if root is not None and not path.is_relative_to(root):
        raise ToolError(f"path {path} is outside SAND_MCP_ROOT ({root})")
    return path
```

Rules:

- `SAND_MCP_ROOT`, when set, is an absolute boundary. Every path passed to `_allowed` must
  resolve inside it.
- `_base(base_dir)` resolves `base_dir`, or falls back to the root, or to the current
  working directory.
- `_check_files(spec, base)` checks the three possible file inputs before building the
  problem, so a path outside the root fails before any file is opened.
- `_save` resolves `save_to` through `_allowed`, creates the parent directory, and writes
  JSON. `saved_to` is added to the returned dict.
- `run_config_file` resolves the YAML path through `_allowed`; the config's own CSV paths
  are then checked against the YAML's directory.
- Symlinks are resolved before the check, so a symlink cannot point outside the root.

The root restriction is a safety boundary for a local tool, not a security sandbox against a
malicious process. It does not restrict CPU or memory, and it does not authenticate clients.

## Error handling

`_friendly()` is a context manager that turns library exceptions into `ToolError`s with
readable messages:

| Exception | Result |
|---|---|
| `ToolError` | passed through |
| `ValueError` (includes `ConfigError` and Pydantic `ValidationError`) | message preserved |
| `FileNotFoundError` | message preserved |
| `KeyError` | message preserved |
| `yaml.YAMLError` | message preserved |
| anything else | `internal error (TypeName): message` |

The goal is that the assistant can act on the message: it should name the bad key, the
missing file, or the valid choices. Do not catch exceptions inside a tool and return a
success dict with an error string; raise, or let `_friendly` do it.

## Return values

`run_algorithm` and `run_config_file` return `Solution.model_dump()`, which is
JSON-compatible. The fields are documented in
[domain-model.md](domain-model.md#outputs). `validate_inputs` returns a small summary rather
than a solution:

```json
{
  "valid": true,
  "algorithm": "centralized_tree",
  "nodes": 13,
  "demands": 0,
  "params": {"center": "O", "capacity": 5.0},
  "slots": {"tree": {"method": "esau_williams", "params": {"center": "O", "capacity": 5.0}}}
}
```

## Testing the server

`tests/test_server.py` uses the in-process client from the `mcp` package:

```python
import asyncio
from mcp.client.client import Client
from sand_mcp.server import mcp

def call(name, args=None):
    async def go():
        async with Client(mcp) as c:
            r = await c.call_tool(name, args or {})
            return r.is_error, (r.structured_content or r.content[0].text)
    return asyncio.run(go())
```

Patterns worth copying:

- assert the exact tool and prompt names (`test_tools_prompt_and_instructions_are_exposed`);
- assert discovery output and that errors list valid choices;
- run an algorithm from CSV and compare with the library result;
- run a config file and check the solution;
- test `save_to` both inside and outside `SAND_MCP_ROOT`;
- start the real stdio server through the CLI entry point for an end-to-end check.

Use `tmp_path` for writes and `monkeypatch.setenv("SAND_MCP_ROOT", ...)` for sandbox tests.

## Extending the server

To add a tool:

1. Write the function in `server.py` with typed arguments and a docstring.
2. Decorate it with `@mcp.tool()`.
3. Wrap the body in `with _friendly():`.
4. Resolve every path with `_base` / `_allowed`; call `_check_files` for a `ProblemSpec`.
5. Return JSON-serializable data.
6. Add it to `INSTRUCTIONS` if it belongs in the workflow.
7. Update the table in this page and in `README.md`.
8. Add tests in `tests/test_server.py`, including the error path.

To add a prompt, use `@mcp.prompt()` and return a string. Keep the instructions concrete and
in the order the tools should be called.

To expose a new resource or transport, follow the `mcp` package's API and keep the same
principles: resolve paths through the sandbox helpers, map errors to `ToolError`, and do not
put algorithm logic in the server.

## Limitations

- No authentication or TLS. `streamable-http` binds to `127.0.0.1` by default; if you bind
  elsewhere, put it behind a trusted proxy.
- No request timeouts or cancellation beyond what the client and transport provide.
  Algorithms are CPU-bound and synchronous; a large problem blocks its request.
- The server trusts the `mcp` library for protocol validation. Its own validation is the
  same Pydantic layer as the CLI, so the two front ends reject the same inputs.
- `get_input_formats` can drift from the code because it is prose plus schemas. Treat it as
  part of the change when you add a feature.

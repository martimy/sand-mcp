"""Test-only host algorithm that exercises the backbone and routing slots."""
from pydantic import BaseModel, ConfigDict, Field

from sand_mcp.ch4 import edge_key
from sand_mcp.models import Link, Solution
from sand_mcp.registry import SlotDecl, algorithm


class ToyParams(BaseModel):
    model_config = ConfigDict(extra="forbid")
    alpha: float = Field(0.5, ge=0, le=1)


@algorithm("toy_routing", ToyParams, slots={
    "backbone": SlotDecl("backbone", default="mst"),
    "routing": SlotDecl("routing", default="shortest_path"),
})
def toy_routing(problem, params, slots):
    tree = slots["backbone"](problem)
    routes = slots["routing"](problem, tree)
    flow = {}
    for d in problem.demands:
        path = routes[f"{d.src}->{d.dst}"]
        for a, b in zip(path, path[1:]):
            flow[edge_key(a, b)] = flow.get(edge_key(a, b), 0.0) + d.volume
    links = [Link(a=a, b=b, flow=flow.get((a, b), 0.0),
                  capacity=problem.link_capacity(flow.get((a, b), 0.0)),
                  cost=problem.link_cost(a, b, flow.get((a, b), 0.0))) for a, b in tree]
    return Solution(algorithm="toy_routing", links=links, routes=routes,
                    total_cost=sum(l.cost for l in links))

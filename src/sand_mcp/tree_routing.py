"""Baseline algorithm: a spanning-tree backbone with every demand routed over it."""
from __future__ import annotations

from .graph import edge_key, route_key
from .models import Link, Problem, Solution
from .registry import NoParams, SlotDecl, algorithm


@algorithm(
    "tree_routing",
    NoParams,
    slots={
        "backbone": SlotDecl("backbone", default="mst"),
        "routing": SlotDecl("routing", default="shortest_path"),
    },
    description="Baseline: spanning-tree backbone, every demand routed over it, links sized and costed",
)
def tree_routing(problem: Problem, params: NoParams, slots) -> Solution:
    """Build a backbone tree, route the demands over it, then size and cost the links.

    A simple reference design, not an optimizer: the `backbone` slot picks the tree
    (default: minimum spanning tree), the `routing` slot routes each demand over that
    tree (default: shortest path). Link flow is the total volume carried in both
    directions. Links the routes never use stay in the backbone and are costed at
    zero flow (free under a linear tariff). Honors max_hops (a route with more hops is
    an error) and max_utilization (through the tariff).
    """
    if not problem.demands:
        raise ValueError("tree_routing needs demands to route; the problem has none")
    if problem.tariff is None:
        raise ValueError("tree_routing needs a tariff to size and cost the links; the problem has none")
    tree = slots["backbone"](problem)
    routes = slots["routing"](problem, tree)

    flow = {edge_key(a, b): 0.0 for a, b in tree}
    trips = []  # (hops, volume) per demand
    for d in problem.demands:
        path = routes[route_key(d.src, d.dst)]
        hops = len(path) - 1
        if problem.max_hops is not None and hops > problem.max_hops:
            raise ValueError(
                f"route {d.src}->{d.dst} has {hops} hops, more than max_hops={problem.max_hops}"
            )
        trips.append((hops, d.volume))
        for a, b in zip(path, path[1:]):
            flow[edge_key(a, b)] += d.volume

    links = []
    for (a, b), f in sorted(flow.items()):
        try:
            capacity, cost = problem.link_capacity(f), problem.link_cost(a, b, f)
        except ValueError as e:
            raise ValueError(f"link {a}-{b}: {e}") from None
        links.append(Link(a=a, b=b, flow=f, capacity=capacity, cost=cost))

    volume = sum(v for _, v in trips)
    return Solution(
        algorithm="tree_routing",
        links=links,
        routes=routes,
        total_cost=sum(l.cost for l in links),
        metrics={
            "backbone_length": sum(problem.distance(l.a, l.b) for l in links),
            "total_demand": volume,
            "avg_hops": sum(h * v for h, v in trips) / volume,
            "max_hops": float(max(h for h, _ in trips)),
            "max_link_utilization": max((l.flow / l.capacity for l in links if l.capacity > 0), default=0.0),
        },
    )

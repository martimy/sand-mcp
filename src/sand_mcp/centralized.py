"""Top-level algorithm: centralized (single-center) tree network design.

Pipeline: a `tree` slot (a capacitated-MST heuristic such as Esau-Williams)
builds a spanning tree rooted at the center; this module then sizes the links
and fills in the Solution (flows, line capacities, costs, routes, metrics).
"""
from __future__ import annotations

import networkx as nx
from pydantic import BaseModel, ConfigDict, Field

from .graph import route_key
from .models import DiscreteTariff, Link, Problem, Solution
from .registry import SlotDecl, algorithm


class CentralizedTreeParams(BaseModel):
    model_config = ConfigDict(extra="forbid")
    center: str
    capacity: float = Field(gt=0)  # max total node weight per branch (inherited by the tree slot)


@algorithm("centralized_tree", CentralizedTreeParams, slots={
    "tree": SlotDecl("cmst", default="esau_williams", inherit=("center", "capacity")),
}, description="Single-center tree design: a capacitated spanning tree (tree slot), then sized and costed links")
def centralized_tree(problem: Problem, params: CentralizedTreeParams, slots) -> Solution:
    """Each node sends its `weight` to the center. Link flow = weight of everything
    below the link, so Link.a is the child side and Link.b the parent side (flow a -> b).
    """
    c = params.center
    if c not in problem.index:
        raise ValueError(f"center {c!r} is not a node")
    if not isinstance(problem.tariff, DiscreteTariff):
        raise ValueError("centralized_tree needs a discrete tariff (line capacities with a cost "
                         "per unit distance); with a linear tariff the direct star is always cheapest")
    if params.capacity > problem.tariff.options[-1].capacity * problem.max_utilization + 1e-9:
        raise ValueError("branch capacity exceeds the largest line capacity (after max_utilization)")

    edges = slots["tree"](problem)
    g = nx.Graph()
    g.add_nodes_from(n.id for n in problem.nodes)
    g.add_edges_from(edges)
    if not nx.is_tree(g):
        raise ValueError("tree slot did not return a spanning tree")

    parent = {v: u for u, v in nx.bfs_edges(g, c)}
    order = list(nx.bfs_tree(g, c))
    load = {n: problem.index[n].weight for n in order}
    for n in reversed(order[1:]):
        load[parent[n]] += load[n]

    links = []
    for n in order[1:]:
        flow = load[n]
        links.append(Link(a=n, b=parent[n], flow=flow, capacity=problem.link_capacity(flow),
                          cost=problem.link_cost(n, parent[n], flow)))
    links.sort(key=lambda l: (l.a, l.b))

    routes = {}
    for n in order[1:]:
        path = [n]
        while path[-1] != c:
            path.append(parent[path[-1]])
        routes[route_key(n, c)] = path

    total = sum(l.cost for l in links)
    has_star = all(problem.linked(c, n) for n in order[1:])   # a partial cost table may lack some center links
    star = sum(problem.link_cost(c, n, problem.index[n].weight) for n in order[1:]) if has_star else None
    top = [load[n] for n in g.neighbors(c)]
    return Solution(
        algorithm="centralized_tree", links=links, routes=routes, total_cost=total,
        metrics={
            **({"star_cost": star, "saving_pct": 100 * (1 - total / star) if star > 0 else 0.0}
               if has_star else {}),
            "branches": float(len(top)),
            "max_branch_load": max(top, default=0.0),
            "max_link_utilization": max((l.flow / l.capacity for l in links), default=0.0),
        },
    )

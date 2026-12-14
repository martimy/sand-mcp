"""Graph algorithms (MST, shortest paths, flows, components), wrapped around networkx.

Signature convention (every function here, and every slot implementation):

    fn(problem, edges=None, *, params=None, **inputs)

- problem: the shared Problem (nodes, demands, distance metric)
- edges:   iterable of (a, b) node-id pairs; None means the complete graph
- params:  a pydantic params model (defaults used when None)
- inputs:  extra keyword-only data an algorithm needs (e.g. capacity, source)

Return types are fixed per kind:
    trees        -> list[Edge]                    (sorted, undirected)
    routing      -> dict["src->dst", list[node]]  (one entry per demand)
    components   -> list[list[node]]
    flows        -> dict[Arc, float]              (directed arcs)
"""

from __future__ import annotations

from itertools import combinations
from typing import Iterable, Literal, Mapping

import networkx as nx
from pydantic import BaseModel, ConfigDict

from .models import Problem
from .registry import NoParams, slot_impl

Edge = tuple[str, str]  # undirected, stored with a <= b
Arc = tuple[str, str]  # directed


class NoRouteError(ValueError):
    pass


def edge_key(a: str, b: str) -> Edge:
    return (a, b) if a <= b else (b, a)


def route_key(src: str, dst: str) -> str:
    return f"{src}->{dst}"


# ------------------------------------------------------------- params ----
class _P(BaseModel):
    model_config = ConfigDict(extra="forbid")


class GraphParams(_P):
    weight: Literal["distance", "hops"] = "distance"


class MstParams(GraphParams):
    algorithm: Literal["kruskal", "prim", "boruvka"] = "kruskal"


class ShortestPathParams(GraphParams):
    algorithm: Literal["dijkstra", "bellman_ford", "floyd_warshall"] = "dijkstra"


# ------------------------------------------------------------ helpers ----
def build_graph(
    problem: Problem, edges: Iterable[Edge] | None = None, weight: str = "distance"
) -> nx.Graph:
    ids = [n.id for n in problem.nodes]
    g = nx.Graph()
    g.add_nodes_from(ids)
    for a, b in (combinations(ids, 2) if edges is None else edges):
        if a not in problem.index or b not in problem.index:
            raise ValueError(f"edge ({a}, {b}) references unknown node")
        if not problem.linked(a, b):
            if edges is None:
                continue                                   # no such link in a partial cost table
            raise ValueError(f"no link between {a} and {b} (it has no entry in link_costs)")
        g.add_edge(a, b, weight=1.0 if weight == "hops" else problem.distance(a, b))
    return g


# -------------------------------------------------------------- 4.1 ------
def components(
    problem: Problem, edges=None, *, params: NoParams | None = None
) -> list[list[str]]:
    """4.1.2 Connected components."""
    g = build_graph(problem, edges)
    return sorted(sorted(c) for c in nx.connected_components(g))


@slot_impl("backbone", "mst", MstParams)
def mst(problem: Problem, edges=None, *, params: MstParams | None = None) -> list[Edge]:
    """4.1.3 Minimum spanning tree (spanning forest if the graph is disconnected)."""
    p = params or MstParams()
    g = build_graph(problem, edges, p.weight)
    t = nx.minimum_spanning_tree(g, weight="weight", algorithm=p.algorithm)
    return sorted(edge_key(a, b) for a, b in t.edges)


# -------------------------------------------------------------- 4.2 ------
@slot_impl("routing", "shortest_path", ShortestPathParams)
def shortest_path(
    problem: Problem, edges=None, *, params: ShortestPathParams | None = None
) -> dict[str, list[str]]:
    """4.2.1-4.2.3 Route every demand along a shortest path."""
    p = params or ShortestPathParams()
    g = build_graph(problem, edges, p.weight)
    routes: dict[str, list[str]] = {}
    if p.algorithm == "floyd_warshall":
        pred, _ = nx.floyd_warshall_predecessor_and_distance(g, weight="weight")
    for d in problem.demands:
        try:
            if p.algorithm == "floyd_warshall":
                if d.dst not in pred.get(d.src, {}):
                    raise nx.NetworkXNoPath
                path = nx.reconstruct_path(d.src, d.dst, pred)
            else:
                path = nx.shortest_path(
                    g,
                    d.src,
                    d.dst,
                    weight="weight",
                    method=p.algorithm.replace("_", "-"),
                )
        except nx.NetworkXNoPath:
            raise NoRouteError(f"no path for demand {d.src}->{d.dst}") from None
        routes[route_key(d.src, d.dst)] = path
    return routes


# -------------------------------------------------------------- 4.3 ------
def _arcs(problem, edges, capacity: Mapping[Edge, float], weight: str) -> nx.DiGraph:
    g = build_graph(problem, edges, weight)
    dg = nx.DiGraph()
    dg.add_nodes_from(g.nodes)
    for a, b, w in g.edges(data="weight"):
        cap = capacity.get(edge_key(a, b))
        if cap is None:
            raise ValueError(f"missing capacity for edge {edge_key(a, b)}")
        dg.add_edge(a, b, capacity=cap, weight=w)
        dg.add_edge(b, a, capacity=cap, weight=w)
    return dg


def max_flow(
    problem: Problem,
    edges=None,
    *,
    params: GraphParams | None = None,
    capacity: Mapping[Edge, float],
    source: str,
    sink: str,
) -> tuple[float, dict[Arc, float]]:
    """4.3.1 Maximum flow (undirected edge = two arcs of equal capacity)."""
    p = params or GraphParams()
    dg = _arcs(problem, edges, capacity, p.weight)
    value, flow = nx.maximum_flow(dg, source, sink)
    return value, {
        (a, b): f for a, nbrs in flow.items() for b, f in nbrs.items() if f > 0
    }


def min_cost_flow(
    problem: Problem,
    edges=None,
    *,
    params: GraphParams | None = None,
    capacity: Mapping[Edge, float],
    supply: Mapping[str, float],
) -> dict[Arc, float]:
    """4.3.2 Minimum cost flow. supply > 0 at sources, < 0 at sinks, sums to 0.

    Cost per unit of flow is the edge weight. networkx's solver is most
    reliable with integer capacities, supplies and weights (use weight="hops",
    or scale distances).
    """
    p = params or GraphParams()
    dg = _arcs(problem, edges, capacity, p.weight)
    for n in dg.nodes:
        dg.nodes[n]["demand"] = -supply.get(n, 0)
    try:
        flow = nx.min_cost_flow(dg)
    except nx.NetworkXUnfeasible as e:
        raise NoRouteError(str(e)) from e
    return {(a, b): f for a, nbrs in flow.items() for b, f in nbrs.items() if f > 0}

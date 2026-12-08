"""Kershenbaum Ch. 5 centralized network design: capacitated trees.

Same signature convention as ch4.py:  fn(problem, edges=None, *, params=None)
Returns a sorted list of undirected edges forming a spanning tree rooted at
params.center, where every branch hanging off the center carries at most
params.capacity of node weight.
"""
from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from .ch4 import Edge, edge_key
from .models import Problem
from .registry import slot_impl


class EsauWilliamsParams(BaseModel):
    model_config = ConfigDict(extra="forbid")
    center: str                      # node id of the central site
    capacity: float = Field(gt=0)    # max total node weight per branch


@slot_impl("cmst", "esau_williams", EsauWilliamsParams)
def esau_williams(problem: Problem, edges=None, *,
                  params: EsauWilliamsParams | None = None) -> list[Edge]:
    """5.1.3 Esau-Williams capacitated-MST heuristic.

    Start from a star (every node linked to the center). Repeatedly pick the
    link (i, j), i and j in different branches, with the largest saving
    d(gateway(i), center) - d(i, j) among those whose merged branch stays within
    capacity; add it and drop i's old gateway link. Stop when no saving > 0.

    If `edges` is given it limits which links may be added, and must include a
    link from the center to every other node (the initial star).
    O(n^3) as written, which is fine for teaching-size problems.
    """
    if params is None:
        raise ValueError("esau_williams requires params (center, capacity)")
    c, cap = params.center, params.capacity
    if c not in problem.index:
        raise ValueError(f"center {c!r} is not a node")
    ids = sorted(n.id for n in problem.nodes if n.id != c)
    w = {i: problem.index[i].weight for i in ids}
    if max(w.values(), default=0) > cap:
        raise ValueError("a node's weight exceeds the branch capacity")

    allowed = None if edges is None else {edge_key(a, b) for a, b in edges}
    if allowed is not None:
        missing = [i for i in ids if edge_key(c, i) not in allowed]
        if missing:
            raise ValueError(f"edges must link the center to every node; missing {missing}")

    d = problem.distance
    comp = {i: i for i in ids}        # node -> branch id
    weight = dict(w)                  # branch id -> total weight
    gate = {i: i for i in ids}        # branch id -> node linked to the center
    tree = {edge_key(c, i) for i in ids}

    while True:
        best = None
        for i in ids:
            ci = comp[i]
            g_cost = d(gate[ci], c)
            for j in ids:
                cj = comp[j]
                if cj == ci or weight[ci] + weight[cj] > cap:
                    continue
                if allowed is not None and edge_key(i, j) not in allowed:
                    continue
                t = d(i, j) - g_cost  # trade-off; negative = saving
                if best is None or t < best[0]:
                    best = (t, i, j)
        if best is None or best[0] >= 0:
            break
        _, i, j = best
        ci, cj = comp[i], comp[j]
        tree.discard(edge_key(gate[ci], c))
        tree.add(edge_key(i, j))
        weight[cj] += weight.pop(ci)
        gate.pop(ci)
        for n in ids:
            if comp[n] == ci:
                comp[n] = cj
    return sorted(tree)

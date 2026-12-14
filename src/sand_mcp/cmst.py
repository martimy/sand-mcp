"""Capacitated minimum spanning tree (CMST) methods for centralized network design.

Same signature convention as graph.py:  fn(problem, edges=None, *, params=None)
Returns a sorted list of undirected edges forming a spanning tree rooted at
params.center, where every branch hanging off the center carries at most
params.capacity of node weight.
"""
from __future__ import annotations

import heapq
import math
from typing import Literal

import networkx as nx
from pydantic import BaseModel, ConfigDict, Field

from .graph import Edge, edge_key
from .models import Problem
from .registry import slot_impl


class CmstParams(BaseModel):
    model_config = ConfigDict(extra="forbid")
    center: str                      # node id of the central site
    capacity: float = Field(gt=0)    # max total node weight per branch (Wmax)


class EsauWilliamsParams(CmstParams):
    pass


class UnifiedParams(CmstParams):
    # V(component) in the tradeoff cost(i, j) - V: distance to the center (Esau-Williams) or 0 (Kruskal)
    vfunction: Literal["esau_williams", "kruskal"] = "esau_williams"


class SharmaParams(CmstParams):
    direction: Literal["clockwise", "counterclockwise", "both"] = "clockwise"
    iterate_starts: bool = False     # also start the sweep at every node and keep the cheapest


def _allowed(problem: Problem, edges) -> set[Edge] | None:
    """Links an algorithm may use: None means every pair, otherwise the set. For a partial
    explicit cost table only the links that exist qualify."""
    if edges is None:
        return None if problem.complete else problem.linked_pairs()
    given = {edge_key(a, b) for a, b in edges}
    return given if problem.complete else given & problem.linked_pairs()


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

    allowed = _allowed(problem, edges)
    if allowed is not None:
        missing = [i for i in ids if edge_key(c, i) not in allowed]
        if missing:
            raise ValueError("esau_williams starts from a star, so the center must have a link to every node "
                             f"(missing: {missing}); use unified or greedy for a sparser network")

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


# ------------------------------------------------------------------------------
# Shared machinery for the Kruskal-style algorithms (5.1.2 and 5.1.5)
# ------------------------------------------------------------------------------
class _Lines:
    """Components ("multipoint lines") with weight, a connected-to-center flag, and V.

    The center is never merged into a component; linking to it only sets the
    flag, and two flagged components may not merge (that would close a cycle
    through the center).
    """

    def __init__(self, center: str, weights: dict[str, float], cap: float, v0: dict[str, float]):
        self.c, self.cap = center, cap
        self.parent = {n: n for n in weights}
        self.wt, self.V = dict(weights), dict(v0)
        self.conn = {n: False for n in weights}

    def find(self, x: str) -> str:
        if x == self.c:
            return x
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def can_merge(self, a: str, b: str) -> bool:  # a, b are roots or the center
        if a == self.c:
            a, b = b, a
        if b == self.c:
            return not self.conn[a] and self.wt[a] <= self.cap + 1e-9
        return self.wt[a] + self.wt[b] <= self.cap + 1e-9 and not (self.conn[a] and self.conn[b])

    def merge(self, a: str, b: str) -> None:
        if a == self.c:
            a, b = b, a
        if b == self.c:
            self.conn[a] = True
            self.V[a] = 0.0          # as in the book's Esau-Williams code: a connected line costs nothing more to reach the center
            return
        self.parent[b] = a
        self.wt[a] += self.wt[b]
        self.conn[a] = self.conn[a] or self.conn[b]
        self.V[a] = min(self.V[a], self.V[b])  # ResetV: the merged line is as close as its closest part


def _prepare(problem: Problem, edges, params: CmstParams | None, name: str):
    if params is None:
        raise ValueError(f"{name} requires params (center, capacity)")
    c, cap = params.center, params.capacity
    if c not in problem.index:
        raise ValueError(f"center {c!r} is not a node")
    ids = sorted(n.id for n in problem.nodes if n.id != c)
    w = {i: problem.index[i].weight for i in ids}
    if max(w.values(), default=0) > cap:
        raise ValueError("a node's weight exceeds the branch capacity")
    allowed = _allowed(problem, edges)
    return c, cap, ids, w, allowed


def _not_connected() -> ValueError:
    return ValueError("could not connect every node (check capacity and the allowed edges)")


@slot_impl("cmst", "greedy", CmstParams)
def greedy(problem: Problem, edges=None, *, params: CmstParams | None = None) -> list[Edge]:
    """5.1.2 Greedy CMST: Kruskal's algorithm with a limit on branch weight.

    Links are taken in order of increasing cost; a link is kept if it joins two
    different components that can be merged without breaking the constraints.
    With a loose capacity this is exactly Kruskal's MST.
    """
    return sorted(_greedy_links(problem, edges, params))


def _greedy_links(problem, edges, params) -> list[Edge]:
    """The links, in the order they are accepted."""
    c, cap, ids, w, allowed = _prepare(problem, edges, params, "greedy")
    d = problem.distance
    links = sorted((d(a, b), a, b) for a, b in
                   ((x, y) for i, x in enumerate(ids + [c]) for y in (ids + [c])[i + 1:])
                   if allowed is None or edge_key(a, b) in allowed)
    lines = _Lines(c, w, cap, {i: 0.0 for i in ids})
    tree: list[Edge] = []
    for _, a, b in links:
        ca, cb = lines.find(a), lines.find(b)
        if ca != cb and lines.can_merge(ca, cb):
            lines.merge(ca, cb)
            tree.append(edge_key(a, b))
            if len(tree) == len(ids):
                return tree
    raise _not_connected()


@slot_impl("cmst", "unified", UnifiedParams)
def unified(problem: Problem, edges=None, *, params: UnifiedParams | None = None) -> list[Edge]:
    """5.1.5 Unified algorithm: a heap of per-node tradeoffs cost(i, j) - V(component of i).

    Each node offers its best remaining neighbor. The smallest tradeoff is
    examined; a stale tradeoff (V or the neighbor changed) is recomputed and
    re-queued, a feasible link merges the two components, and the node then
    moves on to its next neighbor. vfunction="esau_williams" (V = distance of
    the component to the center) gives Esau-Williams; "kruskal" (V = 0) gives
    the greedy CMST.
    """
    return sorted(_unified_links(problem, edges, params))


def _unified_links(problem, edges, params) -> list[Edge]:
    """The links, in the order they are accepted."""
    c, cap, ids, w, allowed = _prepare(problem, edges, params, "unified")
    d = problem.distance
    v0 = {i: (d(i, c) if params.vfunction == "esau_williams" else 0.0) for i in ids}
    lines = _Lines(c, w, cap, v0)
    order = {n: k for k, n in enumerate(ids)}
    nbrs = {n: sorted((m for m in ids + [c] if m != n and (allowed is None or edge_key(n, m) in allowed)),
                      key=lambda m: (d(n, m), m)) for n in ids}   # NeighborStruct: sorted lists + pointer
    ptr = {n: 0 for n in ids}

    def best(n):  # FindBestNeighbor: skip neighbors already in n's component
        cn = lines.find(n)
        while ptr[n] < len(nbrs[n]) and lines.find(nbrs[n][ptr[n]]) == cn:
            ptr[n] += 1
        return nbrs[n][ptr[n]] if ptr[n] < len(nbrs[n]) else None

    heap, cur = [], {}

    def push(n):
        m = best(n)
        if m is None:
            cur.pop(n, None)
            return
        t = d(n, m) - lines.V[lines.find(n)]
        cur[n] = t
        heapq.heappush(heap, (t, order[n], n))

    for n in ids:
        push(n)
    tree: list[Edge] = []
    while len(tree) < len(ids):
        if not heap:
            raise _not_connected()
        t, _, n1 = heapq.heappop(heap)
        if cur.get(n1) != t:          # superseded heap entry
            continue
        n2 = best(n1)
        if n2 is None:
            continue
        c1, c2 = lines.find(n1), lines.find(n2)
        if t != d(n1, n2) - lines.V[c1]:   # tradeoff went stale: recompute and re-queue
            push(n1)
            continue
        if lines.can_merge(c1, c2):
            lines.merge(c1, c2)
            tree.append(edge_key(n1, n2))
        ptr[n1] += 1                   # FindNextNeighbor
        push(n1)
    return tree


@slot_impl("cmst", "sharma", SharmaParams)
def sharma(problem: Problem, edges=None, *, params: SharmaParams | None = None) -> list[Edge]:
    """5.1.4 Sharma's sweep: partition nodes into angular sectors, then an MST per sector.

    Nodes are sorted by angle around the center (measured from the +x axis) and
    swept in one direction, filling each sector up to the capacity. Each sector
    plus the center then gets its own MST. Needs x, y coordinates. With
    iterate_starts the sweep is also started at every node and the cheapest
    result is kept; direction="both" tries both sweep directions.
    """
    c, cap, ids, w, allowed = _prepare(problem, edges, params, "sharma")
    if any(problem.index[n].x is None or problem.index[n].y is None for n in ids + [c]):
        raise ValueError("sharma needs x and y coordinates for every node (the sweep uses angles)")
    d = problem.distance
    cx, cy = problem.index[c].x, problem.index[c].y

    def angle(n):
        dx, dy = problem.index[n].x - cx, problem.index[n].y - cy
        return 0.0 if dx == 0 and dy == 0 else math.degrees(math.atan2(dy, dx)) % 360

    def sectors(seq):
        out, cur, wt = [], [], 0.0
        for n in seq:
            if cur and wt + w[n] > cap + 1e-9:
                out.append(cur)
                cur, wt = [], 0.0
            cur.append(n)
            wt += w[n]
        return out + ([cur] if cur else [])

    def sector_tree(nodes):
        g = nx.Graph()
        g.add_nodes_from(nodes)
        g.add_weighted_edges_from((a, b, d(a, b)) for i, a in enumerate(nodes) for b in nodes[i + 1:]
                                  if allowed is None or edge_key(a, b) in allowed)
        if not nx.is_connected(g):
            raise _not_connected()
        return [edge_key(a, b) for a, b in nx.minimum_spanning_tree(g).edges]

    dirs = ["clockwise", "counterclockwise"] if params.direction == "both" else [params.direction]
    best = None
    for direction in dirs:
        key = (lambda n: ((360 - angle(n)) % 360, d(c, n), n)) if direction == "clockwise" \
            else (lambda n: (angle(n), d(c, n), n))
        order = sorted(ids, key=key)
        for k in (range(len(order)) if params.iterate_starts else [0]):
            try:
                tree = [e for sec in sectors(order[k:] + order[:k]) for e in sector_tree([c] + sec)]
            except ValueError:
                continue
            cost = sum(d(a, b) for a, b in tree)
            if best is None or cost < best[0] - 1e-12:
                best = (cost, tree)
    if best is None:
        raise _not_connected()
    return sorted(best[1])

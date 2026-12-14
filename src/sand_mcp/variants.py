"""Kershenbaum 5.1.5: the other members of the Unified family of capacitated-tree heuristics.

The Unified algorithm repeatedly takes the link (i, j) with the smallest tradeoff  cost(i, j) - V(component of i)
that joins two components that may be merged (weight limit; at most one of them connected to the center). Each
heuristic is a different V function:

    prim      Prim's algorithm grown from the center (a node's V is 0 once it is in the tree, very negative before)
    martin    Martin's reverse Prim: grow a line from the node farthest from the center until it attaches to the center
    vam       Vogel's approximation: V = (second nearest feasible link) - (nearest feasible link) of a component
    weight    V proportional to the weight of the component
    hybrid    V = center_factor x (distance to the center) + weight_factor x (component weight), which covers Kruskal
              (0, 0), Esau-Williams (1, 0), "twice the cost from the center" (2, 0) and mixes of them

All share the cmst signature  fn(problem, edges=None, *, params) -> list of links  and the constraints of greedy,
unified and sharma. They evaluate every tradeoff afresh after each merge (the book's "strictest" form), which is
O(n^3) and fine for teaching-size problems; the lazy heap of the unified method is faster for large ones.
"""
from __future__ import annotations

import math

from pydantic import Field

from .ch4 import Edge, edge_key
from .ch5 import CmstParams, _Lines, _not_connected, _prepare
from .models import Problem
from .registry import slot_impl

INF = math.inf


class HybridParams(CmstParams):
    center_factor: float = 1.0          # weight of the component's distance to the center in V
    weight_factor: float = 0.0          # weight of the component's total node weight in V (cost units per unit of weight)


class WeightParams(CmstParams):
    scale: float = Field(1.0, ge=0)     # V = scale x component weight, so scale converts weight into cost units


class _Engine:
    """Components, their distance to the center, and an exhaustive search for the best tradeoff."""

    def __init__(self, problem: Problem, edges, params: CmstParams | None, name: str):
        self.c, cap, self.ids, w, self.allowed = _prepare(problem, edges, params, name)
        self.d = problem.distance
        self.lines = _Lines(self.c, w, cap, {i: 0.0 for i in self.ids})
        self.nodes = [self.c] + self.ids                          # the center first, as node 0 in the book
        self.order = {n: i for i, n in enumerate(self.nodes)}
        self.dc = {i: self.d(i, self.c) for i in self.ids}        # component -> distance to the center (0 once connected)
        self.members = {i: [i] for i in self.ids}
        self.tree: list[Edge] = []
        finite = [self.d(a, b) for a in self.nodes for b in self.nodes if a != b and self.ok(a, b)]
        self.big = 1e6 * (max(finite, default=1.0) + 1.0)           # stands in for "a large negative number"

    def ok(self, a: str, b: str) -> bool:
        return a != b and (self.allowed is None or edge_key(a, b) in self.allowed) and math.isfinite(self.d(a, b))

    def comp(self, n: str) -> str:
        return self.lines.find(n)

    def conn(self, comp: str) -> bool:
        return comp == self.c or self.lines.conn[comp]

    def merge(self, n1: str, n2: str) -> None:
        c1, c2 = self.comp(n1), self.comp(n2)
        self.lines.merge(c1, c2)
        self.tree.append(edge_key(n1, n2))
        if self.c in (c1, c2):
            self.dc[c2 if c1 == self.c else c1] = 0.0             # connected to the center
        else:
            self.members[c1] += self.members.pop(c2)
            self.dc[c1] = min(self.dc[c1], self.dc.pop(c2))

    def best_link(self, sources, v, targets=None):
        """The (tradeoff, source, target) with the smallest tradeoff cost - V(component of source), over feasible merges."""
        best = None
        for n1 in sources:
            c1 = self.comp(n1)
            for n2 in self.nodes:
                if n2 == n1 or not self.ok(n1, n2) or (targets is not None and not targets(n2)):
                    continue
                c2 = self.comp(n2)
                if c1 == c2 or not self.lines.can_merge(c1, c2):
                    continue
                key = (self.d(n1, n2) - v(c1), self.order[n1], self.order[n2])
                if best is None or key < best:
                    best = key
        return best

    def run(self, sources, v, targets=None, after=None):
        while len(self.tree) < len(self.ids):
            best = self.best_link(sources() if callable(sources) else sources, v, targets)
            if best is None:
                raise _not_connected()
            _, o1, o2 = best
            n1, n2 = self.nodes[o1], self.nodes[o2]
            self.merge(n1, n2)
            if after:
                after(n1, n2)
        return sorted(self.tree)


@slot_impl("cmst", "hybrid", HybridParams)
def hybrid(problem: Problem, edges=None, *, params: HybridParams | None = None) -> list[Edge]:
    """V = center_factor x (distance of the component to the center) + weight_factor x (component weight).
    (1, 0) is Esau-Williams, (0, 0) is Kruskal's greedy; other values give the hybrids the book mentions."""
    e = _Engine(problem, edges, params, "hybrid")
    return e.run(e.ids, lambda c: params.center_factor * e.dc[c] + params.weight_factor * e.lines.wt[c])


@slot_impl("cmst", "weight", WeightParams)
def weight(problem: Problem, edges=None, *, params: WeightParams | None = None) -> list[Edge]:
    """Weight-based: V grows with the component's weight, so heavy components, which are easily stranded, go first
    and lines fill up. Ignores the distance to the center, so it tends to do slightly worse than Esau-Williams."""
    e = _Engine(problem, edges, params, "weight")
    return e.run(e.ids, lambda c: params.scale * e.lines.wt[c])


@slot_impl("cmst", "prim", CmstParams)
def prim(problem: Problem, edges=None, *, params: CmstParams | None = None) -> list[Edge]:
    """Prim's algorithm from the center, within the weight limit: repeatedly add the cheapest link from the tree
    (the center and every line already connected to it) to a node that fits. Tends to strand far nodes."""
    e = _Engine(problem, edges, params, "prim")
    return e.run([e.c] + e.ids, lambda c: 0.0 if e.conn(c) else -e.big)


@slot_impl("cmst", "martin", CmstParams)
def martin(problem: Problem, edges=None, *, params: CmstParams | None = None) -> list[Edge]:
    """Martin's reverse Prim: grow a line from the node farthest from the center, always adding the cheapest feasible
    node, until the center is the cheapest feasible attachment; then start another line from the farthest node left.
    Fills lines well, but can strand nodes between two lines growing toward each other."""
    e = _Engine(problem, edges, params, "martin")
    state = {"root": None}

    def new_root():
        left = [n for n in e.ids if not e.conn(e.comp(n))]
        state["root"] = max(left, key=lambda n: (e.d(n, e.c), -e.order[n])) if left else None

    def after(n1, n2):
        if e.c in (n1, n2):                 # the line attached to the center: start the next one
            new_root()

    new_root()
    return e.run(lambda: e.members[e.comp(state["root"])] if state["root"] else [],
                 lambda c: 0.0 if state["root"] and c == e.comp(state["root"]) else -e.big,
                 targets=lambda n: n == e.c or not e.conn(e.comp(n)), after=after)


@slot_impl("cmst", "vam", CmstParams)
def vam(problem: Problem, edges=None, *, params: CmstParams | None = None) -> list[Edge]:
    """Vogel's approximation: a component whose best link is much cheaper than its second best (which would hurt
    most if lost) goes first. Its V is C2 - C1, where C1 and C2 are the costs of its nearest and second-nearest
    feasible merges, so the tradeoff is C1 - V = 2 C1 - C2. Uses feasible neighbors, re-evaluated after every merge
    (the book's strict version)."""
    e = _Engine(problem, edges, params, "vam")
    while len(e.tree) < len(e.ids):
        best = None
        for c1 in sorted(e.members, key=lambda k: e.order[k]):
            links: dict[str, tuple] = {}                       # other component -> its cheapest link from c1
            for n1 in e.members[c1]:
                for n2 in e.nodes:
                    if not e.ok(n1, n2):
                        continue
                    c2 = e.comp(n2)
                    if c2 == c1 or not e.lines.can_merge(c1, c2):
                        continue
                    key = (e.d(n1, n2), e.order[n1], e.order[n2])
                    if c2 not in links or key < links[c2]:
                        links[c2] = key
            if not links:
                continue
            ranked = sorted(links.values())
            c_1 = ranked[0][0]
            tradeoff = -INF if len(ranked) == 1 else 2 * c_1 - ranked[1][0]
            cand = (tradeoff, ranked[0][1], ranked[0][2])
            if best is None or cand < best:
                best = cand
        if best is None:
            raise _not_connected()
        e.merge(e.nodes[best[1]], e.nodes[best[2]])
    return sorted(e.tree)

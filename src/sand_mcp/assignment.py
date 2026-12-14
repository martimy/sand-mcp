"""Kershenbaum 5.2: terminal assignment (greedy with tradeoffs, pairwise exchanges, optimal augmenting paths).

Given the concentrators, connect every terminal to one of them at least total connection cost without
overloading any concentrator: minimize sum c_ij x_ij, each terminal on one concentrator, the weights on a
concentrator within its capacity.

Roles (on Problem.nodes): terminals are the nodes with terminal=True (except params.center); concentrators
are the nodes with site_capacity or site_cost set. A concentrator's capacity is its site_capacity, else
params.capacity, else unlimited. The cost of linking terminal i to concentrator j is Problem.distance(i, j).

Assignment methods share one signature and return type, like the other slot kinds:
    fn(problem, edges=None, *, params) -> dict[terminal id, concentrator id]        (edges is not used)
"""
from __future__ import annotations

import heapq
import math
from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict, Field

from .models import Link, Problem, Solution
from .registry import SlotDecl, algorithm, slot_impl

INF = math.inf
EPS = 1e-9


class AssignmentParams(BaseModel):
    model_config = ConfigDict(extra="forbid")
    center: str | None = None                      # node id excluded from the terminals
    capacity: float | None = Field(None, gt=0)     # default concentrator capacity; None = unlimited


class GreedyParams(AssignmentParams):
    alpha: float = Field(1.0, ge=0, le=1)          # preference for terminals that would lose their nearest concentrator
    exchange: bool = False                         # then improve by swapping and moving terminals (5.2.2)


class OptimalParams(AssignmentParams):
    pass


@dataclass
class _Inst:
    problem: Problem
    terminals: list[str]
    concs: list[str]
    w: dict[str, float]
    cap: dict[str, float]

    def cost(self, t: str, c: str) -> float:
        return self.problem.distance(t, c)

    def reachable(self, t: str) -> list[str]:
        """Concentrators terminal t can be linked to, nearest first (ties keep the concentrator order)."""
        return sorted((c for c in self.concs if self.problem.linked(t, c)), key=lambda c: self.cost(t, c))


def _instance(problem: Problem, edges, params: AssignmentParams | None, name: str) -> _Inst:
    if params is None:
        raise ValueError(f"{name} requires params")
    if edges is not None:
        raise ValueError(f"{name} does not use `edges`; costs come from the problem")
    center = params.center
    if center is not None and center not in problem.index:
        raise ValueError(f"center {center!r} is not a node")
    terminals = [n.id for n in problem.nodes if n.terminal and n.id != center]
    concs = [n.id for n in problem.nodes if n.id != center and (n.site_cost is not None or n.site_capacity is not None)]
    if not terminals:
        raise ValueError("the problem has no terminals")
    if not concs:
        raise ValueError("the problem has no concentrators (set site_capacity or site_cost on their nodes)")
    cap = {}
    for c in concs:
        v = problem.index[c].site_capacity
        cap[c] = v if v is not None else (params.capacity if params.capacity is not None else INF)
    inst = _Inst(problem, terminals, concs, {t: problem.index[t].weight for t in terminals}, cap)
    for t in terminals:
        if not any(problem.linked(t, c) for c in concs):
            raise ValueError(f"terminal {t!r} has no link to any concentrator")
        if not any(inst.w[t] <= cap[c] + EPS for c in inst.reachable(t)):
            raise ValueError(f"terminal {t!r} (weight {inst.w[t]:g}) fits on none of the concentrators it can reach")
    return inst


def _loads(inst: _Inst, assoc: dict[str, str]) -> dict[str, float]:
    load = {c: 0.0 for c in inst.concs}
    for t, c in assoc.items():
        load[c] += inst.w[t]
    return load


# ------------------------------------------------------------------- greedy ----
def _greedy(inst: _Inst, alpha: float) -> dict[str, str] | None:
    """5.2.1 GreedyTA. Returns the assignment, or None if some terminal is left with no feasible concentrator."""
    order = {t: i for i, t in enumerate(inst.terminals)}
    nbrs = {t: inst.reachable(t) for t in inst.terminals}
    load = {c: 0.0 for c in inst.concs}
    assoc: dict[str, str] = {}
    start = {t: 0 for t in inst.terminals}
    first: dict[str, str] = {}
    second: dict[str, str | None] = {}
    vtrade: dict[str, float] = {}
    clist: dict[str, set[str]] = {c: set() for c in inst.concs}      # terminals whose tradeoff uses concentrator c

    def fits(t, c):
        return inst.w[t] + load[c] <= inst.cap[c] + EPS

    def refresh(t) -> bool:
        """Recompute t's nearest and second-nearest feasible concentrators and its tradeoff (UpdateTradeoff)."""
        n, i = nbrs[t], start[t]
        while i < len(n) and not fits(t, n[i]):
            i += 1                      # a concentrator that cannot hold t now never can again
        if i == len(n):
            return False
        j = i + 1
        while j < len(n) and not fits(t, n[j]):
            j += 1
        start[t], first[t] = i, n[i]
        second[t] = n[j] if j < len(n) else None
        clist[first[t]].add(t)
        if second[t] is None:
            vtrade[t] = -INF            # t has gone critical: only one feasible concentrator remains
        else:
            clist[second[t]].add(t)
            vtrade[t] = inst.cost(t, first[t]) - alpha * inst.cost(t, second[t])      # TradeF
        return True

    heap: list = []
    version = {t: 0 for t in inst.terminals}

    def push(t):
        version[t] += 1
        heapq.heappush(heap, (vtrade[t], order[t], version[t], t))

    for t in inst.terminals:
        if not refresh(t):
            return None
        push(t)
    while len(assoc) < len(inst.terminals):
        while heap and (heap[0][3] in assoc or heap[0][2] != version[heap[0][3]]):
            heapq.heappop(heap)        # already assigned, or superseded
        if not heap:
            return None
        _, _, _, t = heapq.heappop(heap)
        c = first[t]
        assoc[t] = c
        load[c] += inst.w[t]
        for u in list(clist[c]):       # only terminals using c in their tradeoff can be affected
            if u in assoc:
                clist[c].discard(u)
            elif not fits(u, c):
                clist[c].discard(u)
                if not refresh(u):
                    return None
                push(u)
    return assoc


def _improve(inst: _Inst, assoc: dict[str, str]) -> dict[str, str]:
    """5.2.2: exchange the assignments of two terminals, or move one, whenever that is cheaper and feasible."""
    assoc = dict(assoc)
    load = _loads(inst, assoc)
    ok = lambda t, c: inst.problem.linked(t, c)
    for _ in range(10_000):
        best = None
        for t in inst.terminals:                                   # single moves
            j = assoc[t]
            for m in inst.concs:
                if m != j and ok(t, m) and load[m] + inst.w[t] <= inst.cap[m] + EPS:
                    gain = inst.cost(t, j) - inst.cost(t, m)
                    if gain > EPS and (best is None or gain > best[0]):
                        best = (gain, "move", t, m)
        for i, t in enumerate(inst.terminals):                     # pair swaps: c_ij + c_km > c_im + c_jk
            for k in inst.terminals[i + 1:]:
                j, m = assoc[t], assoc[k]
                if j == m or not (ok(t, m) and ok(k, j)):
                    continue
                if load[j] - inst.w[t] + inst.w[k] > inst.cap[j] + EPS or load[m] - inst.w[k] + inst.w[t] > inst.cap[m] + EPS:
                    continue
                gain = inst.cost(t, j) + inst.cost(k, m) - inst.cost(t, m) - inst.cost(k, j)
                if gain > EPS and (best is None or gain > best[0]):
                    best = (gain, "swap", t, k)
        if best is None:
            return assoc
        _, kind, a, b = best
        if kind == "move":
            load[assoc[a]] -= inst.w[a]
            load[b] += inst.w[a]
            assoc[a] = b
        else:
            ja, jb = assoc[a], assoc[b]
            load[ja] += inst.w[b] - inst.w[a]
            load[jb] += inst.w[a] - inst.w[b]
            assoc[a], assoc[b] = jb, ja
    return assoc


@slot_impl("assignment", "greedy", GreedyParams)
def greedy(problem: Problem, edges=None, *, params: GreedyParams | None = None) -> dict[str, str]:
    """5.2.1 Greedy assignment: repeatedly connect the terminal with the biggest tradeoff c_i1 - alpha c_i2
    (it loses most if its nearest concentrator fills up) to its nearest feasible concentrator.
    Optionally followed by pairwise exchanges (5.2.2). Can fail on tightly constrained problems."""
    inst = _instance(problem, edges, params, "greedy")
    assoc = _greedy(inst, params.alpha)
    if assoc is None:
        raise ValueError("greedy assignment could not place every terminal: the concentrators are too tight for it. "
                         "Add capacity, or try the optimal method (equal weights)")
    return _improve(inst, assoc) if params.exchange else assoc


# ------------------------------------------------------------------ optimal ----
def compressed_graph(inst: _Inst, assoc: dict[str, str], load: dict[str, float], limit: dict[str, int]):
    """The compressed auxiliary graph of Fig. 5.7b for the current partial assignment, as
    {(from, to): (length, terminal, concentrator it goes to)}. Nodes are 'S', 'F' and the full concentrators."""
    full = [c for c in inst.concs if load[c] >= limit[c]]
    open_ = [c for c in inst.concs if load[c] < limit[c]]
    un = [t for t in inst.terminals if t not in assoc]
    arcs: dict = {}

    def offer(a, b, length, t, c):
        if length < arcs.get((a, b), (INF,))[0]:
            arcs[(a, b)] = (length, t, c)

    ok = inst.problem.linked
    for t in un:
        for c in inst.concs:
            if ok(t, c):
                offer("S", c if c in full else "F", inst.cost(t, c), t, c)
    for t, y1 in assoc.items():
        if y1 not in full:
            continue                                    # terminals on non-full concentrators stay put
        for c in inst.concs:
            if c != y1 and ok(t, c):
                offer(y1, c if c in full else "F", inst.cost(t, c) - inst.cost(t, y1), t, c)
    return arcs


def _shortest_path(arcs: dict, nodes: list[str]):
    """Bellman-Ford from 'S' (the compressed graph can contain negative arcs, but no negative cycles).
    Among equally cheap paths the one with fewer arcs, so fewer terminals are moved, wins."""
    dist = {n: INF for n in nodes}
    hops = {n: 0 for n in nodes}
    pred: dict = {}
    dist["S"] = 0.0
    for _ in range(len(nodes)):
        changed = False
        for (a, b), (length, _, _) in arcs.items():
            d = dist[a] + length
            if d < dist[b] - EPS or (abs(d - dist[b]) <= EPS and hops[a] + 1 < hops[b] and dist[a] < INF):
                dist[b], hops[b], pred[b] = d, hops[a] + 1, a
                changed = True
        if not changed:
            break
    else:
        raise RuntimeError("negative cycle in the auxiliary graph (should be impossible)")
    return dist, pred


@slot_impl("assignment", "optimal", OptimalParams)
def optimal(problem: Problem, edges=None, *, params: OptimalParams | None = None) -> dict[str, str]:
    """5.2.2 Optimal assignment by augmenting paths, for terminals of equal weight (a concentrator then holds
    floor(capacity / weight) terminals). Connect each terminal to its nearest concentrator while there is room;
    every terminal left over is added by the cheapest chain of reassignments, found as a shortest path in the
    compressed auxiliary graph. The result is provably least cost."""
    inst = _instance(problem, edges, params, "optimal")
    weights = {inst.w[t] for t in inst.terminals}
    if max(weights) - min(weights) > EPS:
        raise ValueError("optimal assignment needs terminals of equal weight (the book's version counts terminals); "
                         "use greedy for different weights")
    w = inst.w[inst.terminals[0]]
    limit = {c: (math.floor(inst.cap[c] / w + EPS) if w > 0 and math.isfinite(inst.cap[c]) else 10**9)
             for c in inst.concs}                      # weight 0 uses no capacity
    if sum(min(limit[c], len(inst.terminals)) for c in inst.concs) < len(inst.terminals):
        raise ValueError("the concentrators cannot hold all the terminals: total capacity is too small")
    assoc: dict[str, str] = {}
    load = {c: 0 for c in inst.concs}
    for t in inst.terminals:                                   # phase 1: nearest concentrator, if it has room
        c = inst.reachable(t)[0]
        if load[c] < limit[c]:
            assoc[t] = c
            load[c] += 1
    while len(assoc) < len(inst.terminals):                    # phase 2: one augmentation per unassigned terminal
        arcs = compressed_graph(inst, assoc, load, limit)
        nodes = ["S", "F"] + [c for c in inst.concs if load[c] >= limit[c]]
        dist, pred = _shortest_path(arcs, nodes)
        if dist["F"] == INF:
            raise ValueError("no feasible assignment: some terminals cannot reach a concentrator with room")
        node = "F"
        while node != "S":
            a = pred[node]
            _, t, c = arcs[(a, node)]
            if a == "S":
                load[c] += 1                                    # the new terminal enters here
                if t in assoc:
                    raise RuntimeError("terminal assigned twice")
            else:
                load[assoc[t]] -= 1
                load[c] += 1
            assoc[t] = c
            node = a
        # every move keeps counts consistent: leaving concentrator -1, receiving +1, net +1 overall
    return assoc


# ------------------------------------------------------------ top-level algorithm ----
@algorithm(
    "terminal_assignment",
    AssignmentParams,
    slots={"assignment": SlotDecl("assignment", default="greedy", inherit=("center", "capacity"))},
    description="Connect each terminal to a concentrator at least cost within capacities (assignment slot: greedy, optimal)",
)
def terminal_assignment(problem: Problem, params: AssignmentParams, slots) -> Solution:
    """Assign every terminal to one of the given concentrators, within their capacities.

    total_cost is the sum of the terminal-to-concentrator connection costs (the concentrators themselves are given,
    so their cost is not counted). A terminal located at its concentrator costs 0 and gets no link.
    """
    assoc = slots["assignment"](problem)
    terminals = list(assoc)
    w = {t: problem.index[t].weight for t in terminals}
    load: dict[str, float] = {}
    for t, c in assoc.items():
        load[c] = load.get(c, 0.0) + w[t]
    links = []
    for t, c in assoc.items():
        if t != c:
            cap = problem.index[c].site_capacity or params.capacity or load[c]
            links.append(Link(a=t, b=c, flow=w[t], capacity=max(cap, load[c]), cost=problem.distance(t, c)))
    caps = {c: problem.index[c].site_capacity or params.capacity for c in load}
    util = max((load[c] / caps[c] for c in load if caps[c]), default=0.0)
    return Solution(
        algorithm="terminal_assignment", links=sorted(links, key=lambda l: (l.a, l.b)), routes={},
        total_cost=sum(l.cost for l in links),
        metrics={"terminals": float(len(terminals)), "concentrators_used": float(len(load)),
                 "max_load": max(load.values(), default=0.0), "max_utilization": util},
        assignment=dict(assoc), concentrators=sorted(load),
    )

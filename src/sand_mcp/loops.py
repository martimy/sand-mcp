"""Loop topologies through the center, by the Clarke-Wright algorithm.

Every terminal starts on its own loop with two direct links to the center. Loops merge at their end nodes whenever
that saves money: joining end nodes i and j drops their two center links and adds the link (i, j), a tradeoff of
t_ij = c_ij - c_i0 - c_j0 (negative means a saving). Merging stops when no feasible profitable merge is left. The
book's printed formula is garbled in the scan; this is the standard Clarke-Wright savings that its description gives.

Methods share one signature and return type, like the other slot kinds:
    fn(problem, edges=None, *, params) -> list of loops, each the terminal ids in order from the center and back to it
Dual-homed loops (two centers) are not implemented.
"""
from __future__ import annotations

import itertools
import math
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .graph import route_key
from .models import Link, Problem, Solution
from .registry import SlotDecl, algorithm, slot_impl

INF = math.inf


class LoopParams(BaseModel):
    model_config = ConfigDict(extra="forbid")
    center: str                                       # node id of the center the loops start and end at
    capacity: float | None = Field(None, gt=0)        # most total weight on one loop; None = unlimited
    max_nodes: int | None = Field(None, ge=1)         # most terminals on one loop; None = unlimited
    tsp: Literal["none", "two_opt", "exact"] = "none"  # then reorder each loop's nodes as a shortest tour


def tour_cost(d, center: str, nodes: list[str]) -> float:
    path = [center, *nodes, center]
    return sum(d(a, b) for a, b in zip(path, path[1:]))


def _two_opt(d, center: str, nodes: list[str]) -> list[str]:
    best = list(nodes)
    improved = True
    while improved:
        improved = False
        for i in range(len(best) - 1):
            for j in range(i + 1, len(best)):
                trial = best[:i] + best[i:j + 1][::-1] + best[j + 1:]
                if tour_cost(d, center, trial) < tour_cost(d, center, best) - 1e-9:
                    best, improved = trial, True
    return best


def _exact_tour(d, center: str, nodes: list[str]) -> list[str]:
    """Held-Karp dynamic programming: the cheapest tour through the center and all the nodes."""
    n = len(nodes)
    if n > 12:
        raise ValueError("tsp: exact handles at most 12 terminals per loop; use two_opt")
    if n <= 1:
        return list(nodes)
    full = (1 << n) - 1
    cost = {(1 << i, i): d(center, nodes[i]) for i in range(n)}
    for mask in range(1, full + 1):
        for last in range(n):
            if (mask, last) not in cost:
                continue
            base = cost[(mask, last)]
            for nxt in range(n):
                if mask & (1 << nxt):
                    continue
                key = (mask | (1 << nxt), nxt)
                c = base + d(nodes[last], nodes[nxt])
                if c < cost.get(key, INF):
                    cost[key] = c
    last = min(range(n), key=lambda i: cost.get((full, i), INF) + d(nodes[i], center))
    order, mask = [], full
    while mask:
        order.append(last)
        prev_mask = mask ^ (1 << last)
        if not prev_mask:
            break
        last = min((j for j in range(n) if prev_mask & (1 << j) and (prev_mask, j) in cost),
                   key=lambda j: cost[(prev_mask, j)] + d(nodes[j], nodes[last]))
        mask = prev_mask
    return [nodes[i] for i in reversed(order)]


@slot_impl("loops", "clarke_wright", LoopParams)
def clarke_wright(problem: Problem, edges=None, *, params: LoopParams | None = None) -> list[list[str]]:
    """5.1.6 Clarke-Wright: merge single-terminal loops at their end nodes, biggest saving first, within the limits."""
    if params is None:
        raise ValueError("clarke_wright requires params (center)")
    if edges is not None:
        raise ValueError("clarke_wright does not use `edges`")
    c = params.center
    if c not in problem.index:
        raise ValueError(f"center {c!r} is not a node")
    d = problem.distance
    ids = [n.id for n in problem.nodes if n.id != c and n.terminal]
    if not ids:
        raise ValueError("the problem has no terminals")
    w = {t: problem.index[t].weight for t in ids}
    cap = params.capacity if params.capacity is not None else INF
    if max(w.values()) > cap + 1e-9:
        raise ValueError("a terminal's weight exceeds the loop capacity")
    stranded = [t for t in ids if not problem.linked(t, c)]
    if stranded:
        raise ValueError(f"terminal {stranded[0]!r} has no link to the center; loops start from direct links to it")
    order = {t: i for i, t in enumerate(ids)}
    savings = sorted(((d(i, c) + d(j, c) - d(i, j), order[i], order[j]) for a, i in enumerate(ids) for j in ids[a + 1:]
                      if problem.linked(i, j)), key=lambda s: (-s[0], s[1], s[2]))
    loop_of = {t: [t] for t in ids}                     # terminal -> the (shared) list for its loop
    for s, oi, oj in savings:
        if s <= 1e-9:
            break
        i, j = ids[oi], ids[oj]
        a, b = loop_of[i], loop_of[j]
        if a is b or i not in (a[0], a[-1]) or j not in (b[0], b[-1]):
            continue                                    # same loop, or a node that is not at the end of its loop
        if sum(w[t] for t in a + b) > cap + 1e-9 or (params.max_nodes and len(a) + len(b) > params.max_nodes):
            continue
        a = a if a[-1] == i else a[::-1]                # i last, j first, so the new link joins them
        b = b if b[0] == j else b[::-1]
        merged = a + b
        for t in merged:
            loop_of[t] = merged
    loops, seen = [], set()
    for t in ids:
        if id(loop_of[t]) not in seen:
            seen.add(id(loop_of[t]))
            loops.append(list(loop_of[t]))
    if params.tsp != "none":
        improve = _two_opt if params.tsp == "two_opt" else _exact_tour
        loops = [improve(d, c, lp) if tour_cost(d, c, improve(d, c, lp)) < tour_cost(d, c, lp) - 1e-9 else lp
                 for lp in loops]
    return loops


class LoopDesignParams(BaseModel):
    model_config = ConfigDict(extra="forbid")
    center: str
    capacity: float | None = Field(None, gt=0)


@algorithm(
    "loop_design",
    LoopDesignParams,
    slots={"loops": SlotDecl("loops", default="clarke_wright", inherit=("center", "capacity"))},
    description="Connect the terminals to the center on loops instead of a tree (loops slot: clarke_wright)",
)
def loop_design(problem: Problem, params: LoopDesignParams, slots) -> Solution:
    """Partition the terminals into loops through the center and report the links.

    Traffic travels one way round each loop, so the flow on a link is the weight of the terminals it has passed since
    the center (the first link carries nothing toward the center). Each terminal's route is the rest of its loop.
    metrics report the saving against giving every terminal two direct links to the center.
    """
    loops = slots["loops"](problem)
    c = params.center
    d = problem.distance
    links, routes, assignment = [], {}, {}
    for k, lp in enumerate(loops, 1):
        path = [c, *lp, c]
        carried = 0.0
        loop_weight = sum(problem.index[t].weight for t in lp)
        cap = params.capacity or loop_weight
        for a, b in zip(path, path[1:]):
            links.append(Link(a=a, b=b, flow=carried, capacity=max(cap, carried), cost=d(a, b)))
            if b != c:
                carried += problem.index[b].weight
        for idx, t in enumerate(lp):
            routes[route_key(t, c)] = [*lp[idx:], c]
            assignment[t] = f"loop{k}"
    total = sum(l.cost for l in links)
    baseline = sum(2 * d(t, c) for lp in loops for t in lp)
    return Solution(
        algorithm="loop_design", links=links, routes=routes, total_cost=total,
        metrics={"loops": float(len(loops)), "max_nodes_on_a_loop": float(max(len(lp) for lp in loops)),
                 "max_loop_weight": max(sum(problem.index[t].weight for t in lp) for lp in loops),
                 "baseline_cost": baseline, "saving_pct": 100 * (1 - total / baseline) if baseline > 0 else 0.0},
        assignment=assignment, concentrators=[],
    )

"""Kershenbaum 5.3: concentrator location (Add, Drop, Relaxation) and terminal clustering (COM).

Problem roles (all on Problem.nodes):
  terminal    nodes with terminal=True (the default), except the center, need service
  site        nodes with site_cost set are candidate concentrator sites; the cost includes the
              line from the concentrator to the center; site_capacity optionally limits its load
  center      params.center: a node that terminals may also connect to directly (cost c_i0)
The cost of connecting terminal i to site j is Problem.distance(i, j), and is 0 when they are the
same node, as when a terminal's own location is a candidate site.

Location methods share one signature and return type, like the other slot kinds:
    fn(problem, edges=None, *, params) -> LocationResult        (edges is not used)
"""
from __future__ import annotations

import heapq
import math
from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .ch4 import route_key
from .models import Link, Problem, Solution
from .registry import SlotDecl, algorithm, slot_impl

INF = math.inf


@dataclass
class LocationResult:
    selected: list[str]                 # concentrator sites in the solution (the center is not listed)
    assignment: dict[str, str]          # terminal -> concentrator id, or the center id
    lower_bound: float | None = None    # set by methods that prove one (relaxation)
    details: dict = field(default_factory=dict)


# ------------------------------------------------------------------ params ----
class LocationParams(BaseModel):
    model_config = ConfigDict(extra="forbid")
    center: str | None = None                       # node id of the center
    capacity: float | None = Field(None, gt=0)      # default concentrator capacity; None = unlimited


class AddParams(LocationParams):
    th_move: float = Field(0.0, ge=0)   # a terminal already on a concentrator moves only if it saves more than this


class DropParams(LocationParams):
    pass


class RelaxationParams(LocationParams):
    pass


class ComParams(BaseModel):
    model_config = ConfigDict(extra="forbid")
    center: str | None = None           # excluded from the terminals if it is a node of the problem
    n_clusters: int = Field(gt=0)       # stop when this many clusters remain (nClus)
    weight_limit: float = Field(gt=0)   # largest total weight of a cluster (Wlimit)
    cost_factor: float = Field(gt=0)    # clusters farther apart than cost_factor x (largest pairwise distance) never merge (Cfac)
    cost_rounding: Literal["none", "trunc"] = "none"   # "trunc": integer distances and centers, as in the book's example


# ------------------------------------------------------------ shared setup ----
@dataclass
class _Inst:
    problem: Problem
    center: str | None
    terminals: list[str]
    sites: list[str]
    w: dict[str, float]
    d: dict[str, float]               # site -> cost
    cap: dict[str, float]             # site -> capacity (inf = unlimited)

    def cost(self, t: str, c: str) -> float:
        return self.problem.distance(t, c)

    def total(self, selected, assignment) -> float:
        return sum(self.d[c] for c in selected) + sum(self.cost(t, assignment[t]) for t in self.terminals)


def _instance(problem: Problem, edges, params: LocationParams | None, name: str, *,
              need_center: bool = False, uncapacitated_only: bool = False) -> _Inst:
    if params is None:
        raise ValueError(f"{name} requires params")
    if edges is not None:
        raise ValueError(f"{name} does not use `edges`; costs come from the problem")
    center = params.center
    if center is not None and center not in problem.index:
        raise ValueError(f"center {center!r} is not a node")
    if need_center and center is None:
        raise ValueError(f"{name} needs a center (params.center): terminals start out connected to it")
    terminals = [n.id for n in problem.nodes if n.terminal and n.id != center]
    sites = [n.id for n in problem.nodes if n.site_cost is not None and n.id != center]
    if not terminals:
        raise ValueError("the problem has no terminals")
    if not sites:
        raise ValueError("the problem has no candidate sites (set site_cost on the nodes that can host a concentrator)")
    cap = {}
    for s in sites:
        c = problem.index[s].site_capacity
        cap[s] = c if c is not None else (params.capacity if params.capacity is not None else INF)
    if uncapacitated_only and any(math.isfinite(c) for c in cap.values()):
        raise ValueError(f"{name} is the uncapacitated algorithm (the book gives no capacitated version); "
                         "remove capacity and site_capacity, or use the add method")
    reach = sites + ([center] if center else [])
    for t in terminals:                                  # a partial cost table may leave a terminal stranded
        if not any(problem.linked(t, c) for c in reach):
            raise ValueError(f"terminal {t!r} has no link to any candidate site or to the center")
        if need_center and not problem.linked(t, center):
            raise ValueError(f"terminal {t!r} has no link to the center {center!r}; add starts with every "
                             "terminal connected to the center")
    return _Inst(problem, center, terminals, sites, {t: problem.index[t].weight for t in terminals},
                 {s: problem.index[s].site_cost for s in sites}, cap)


# --------------------------------------------------------------------- Add ----
@slot_impl("location", "add", AddParams)
def add(problem: Problem, edges=None, *, params: AddParams | None = None) -> LocationResult:
    """5.3.2 Add: start with every terminal on the center; greedily add the concentrator that saves most.

    Handles concentrator capacity (the book's capacitated pseudocode): a concentrator takes the
    terminals that save most, as long as they fit, and a terminal already on a concentrator only
    moves if it saves more than th_move.
    """
    inst = _instance(problem, edges, params, "add", need_center=True)
    center, th = inst.center, params.th_move
    assoc = {t: center for t in inst.terminals}

    def moves_for(c):
        out = []
        for t in inst.terminals:
            s = inst.cost(t, c) - inst.cost(t, assoc[t])
            if s < 0:
                out.append((s, t))
        out.sort(key=lambda m: m[0])               # biggest saving first; ties keep terminal order
        return out

    def take(c, commit):
        expense, slack = inst.d[c], inst.cap[c]
        for s, t in moves_for(c):
            if inst.w[t] <= slack and (assoc[t] == center or s + th < 0):
                expense += s
                slack -= inst.w[t]
                if commit:
                    assoc[t] = c
        return expense

    order = {c: i for i, c in enumerate(inst.sites)}
    expense = {c: take(c, False) for c in inst.sites}
    last_eval = {c: 0 for c in inst.sites}
    heap = [(expense[c], order[c], c) for c in inst.sites]
    heapq.heapify(heap)
    selected: list[str] = []
    while True:
        while heap and expense.get(heap[0][2]) != heap[0][0]:
            heapq.heappop(heap)                    # superseded entry
        if not heap or heap[0][0] >= 0:
            break
        _, _, c = heapq.heappop(heap)
        if last_eval[c] == len(selected):          # evaluated since the last addition: still valid
            take(c, True)
            selected.append(c)
            del expense[c]
        else:
            expense[c] = take(c, False)
            last_eval[c] = len(selected)
            heapq.heappush(heap, (expense[c], order[c], c))
    return LocationResult(selected, assoc)


# -------------------------------------------------------------------- Drop ----
def _drop(inst: _Inst, candidates: list[str]) -> tuple[list[str], dict[str, str]]:
    """Greedy Drop over `candidates` (plus the center, which is never dropped)."""
    pool = ([inst.center] if inst.center else []) + list(candidates)

    def nearest(t, among):
        return min(among, key=lambda c: inst.cost(t, c))      # first of equals, center first

    assoc = {t: nearest(t, pool) for t in inst.terminals}

    def savings_expense(c):
        rest = [x for x in pool if x != c]
        if not rest:
            return INF                                          # cannot drop the last concentrator
        return -inst.d[c] + sum(inst.cost(t, nearest(t, rest)) - inst.cost(t, c)
                                for t in inst.terminals if assoc[t] == c)

    order = {c: i for i, c in enumerate(candidates)}
    expense = {c: savings_expense(c) for c in candidates}
    last_eval = {c: len(pool) for c in candidates}
    heap = [(expense[c], order[c], c) for c in candidates]
    heapq.heapify(heap)
    while True:
        while heap and expense.get(heap[0][2]) != heap[0][0]:
            heapq.heappop(heap)
        if not heap or heap[0][0] >= 0:
            break
        _, _, c = heapq.heappop(heap)
        if last_eval[c] == len(pool):
            pool.remove(c)
            for t in inst.terminals:
                if assoc[t] == c:
                    assoc[t] = nearest(t, pool)
            del expense[c]
        else:
            expense[c] = savings_expense(c)
            last_eval[c] = len(pool)
            heapq.heappush(heap, (expense[c], order[c], c))
    return [c for c in candidates if c in pool], assoc


@slot_impl("location", "drop", DropParams)
def drop(problem: Problem, edges=None, *, params: DropParams | None = None) -> LocationResult:
    """5.3.3 Drop: start with every site selected; greedily drop the concentrator that saves most (uncapacitated)."""
    inst = _instance(problem, edges, params, "drop", uncapacitated_only=True)
    selected, assoc = _drop(inst, inst.sites)
    return LocationResult(selected, assoc)


# -------------------------------------------------------------- Relaxation ----
@slot_impl("location", "relaxation", RelaxationParams)
def relaxation(problem: Problem, edges=None, *,
               params: RelaxationParams | None = None) -> LocationResult:
    """5.3.4 Relaxation (Erlenkotter): a lower bound by spending each concentrator's cost as penalties, plus a solution.

    Terminals are pushed up through their nearest-concentrator levels, each paying out of the
    "spare" cost of the concentrators it would otherwise use. The lower bound is the sum of the
    resulting row values. A feasible solution comes from Drop, restricted to the concentrators
    whose spare ran out. Uncapacitated.
    """
    inst = _instance(problem, edges, params, "relaxation", uncapacitated_only=True)
    cols = ([inst.center] if inst.center else []) + inst.sites       # the center is a column of cost 0
    ccost = {c: (0.0 if c == inst.center else inst.d[c]) for c in cols}
    permu = {t: sorted(cols, key=lambda c: inst.cost(t, c)) for t in inst.terminals}   # stable
    level = {t: 1 for t in inst.terminals}
    row_val = {t: inst.cost(t, permu[t][0]) for t in inst.terminals}
    spare = dict(ccost)
    highest = 1
    bounds = [sum(row_val.values())]
    trace = [(dict(row_val), dict(spare))]            # state before each level, then after it
    for lv in range(2, len(cols) + 1):
        if highest < lv - 1:
            break
        for t in inst.terminals:
            if level[t] < lv - 1:
                continue
            near, nxt = permu[t][lv - 2], permu[t][lv - 1]
            delta = inst.cost(t, nxt) - inst.cost(t, near)
            closer = permu[t][:lv - 1]                                  # concentrators nearer than the lv-th
            for c in closer:
                delta = min(spare[c], delta)
            for c in closer:
                spare[c] -= delta
            row_val[t] += delta
            if math.isclose(row_val[t], inst.cost(t, nxt), abs_tol=1e-9):
                level[t] = lv
                highest = lv
        bounds.append(sum(row_val.values()))
        trace.append((dict(row_val), dict(spare)))
    lower_bound = sum(row_val.values())
    exhausted = [c for c in inst.sites if spare[c] <= 1e-9]
    selected, assoc = _drop(inst, exhausted or inst.sites)
    return LocationResult(selected, assoc, lower_bound,
                          {"row_values": row_val, "spare": spare, "bounds_by_level": bounds, "trace": trace,
                           "zero_spare_sites": exhausted})


# ------------------------------------------------------------ COM clustering ----
@slot_impl("clustering", "com", ComParams)
def com(problem: Problem, edges=None, *, params: ComParams | None = None) -> list[list[str]]:
    """5.3.1 Center of Mass: merge the two closest clusters (at their centers of mass) within limits.

    Clusters merge only if their combined weight stays within weight_limit and their centers are
    closer than cost_factor x (largest pairwise terminal distance). Stops at n_clusters clusters
    or when no merge is allowed. Uses Euclidean distances between x, y coordinates.
    """
    if params is None:
        raise ValueError("com requires params (n_clusters, weight_limit, cost_factor)")
    if edges is not None:
        raise ValueError("com does not use `edges`")
    terms = [n for n in problem.nodes if n.terminal and n.id != params.center]
    if not terms:
        raise ValueError("the problem has no terminals")
    if any(n.x is None or n.y is None for n in terms):
        raise ValueError("com needs x and y coordinates for every terminal")
    if max(n.weight for n in terms) > params.weight_limit:
        raise ValueError("a terminal's weight exceeds weight_limit")
    rnd = (lambda v: float(int(v))) if params.cost_rounding == "trunc" else float
    dist = lambda p, q: rnd(math.hypot(p[0] - q[0], p[1] - q[1]))

    ids = [n.id for n in terms]
    order = {t: i for i, t in enumerate(ids)}
    pos = {n.id: (float(n.x), float(n.y)) for n in terms}
    wt = {n.id: n.weight for n in terms}
    members = {t: [t] for t in ids}
    version = {t: 0 for t in ids}
    cmax = max((dist(pos[a], pos[b]) for i, a in enumerate(ids) for b in ids[:i]), default=0.0)
    thresh = rnd(cmax * params.cost_factor)

    heap = [(dist(pos[a], pos[b]), order[a], order[b], 0, 0) for i, a in enumerate(ids) for b in ids[i + 1:]]
    heapq.heapify(heap)
    ids_by_order = {order[t]: t for t in ids}
    live = set(ids)
    while len(live) > params.n_clusters and heap:
        d, oa, ob, va, vb = heapq.heappop(heap)
        a, b = ids_by_order[oa], ids_by_order[ob]
        if a not in live or b not in live or version[a] != va or version[b] != vb:
            continue                                   # one of them has merged since: stale
        if d >= thresh:
            break                                      # every remaining pair is at least this far apart
        if wt[a] + wt[b] > params.weight_limit:
            continue
        total = wt[a] + wt[b]
        if total > 0:
            pos[a] = tuple(rnd((pos[a][k] * wt[a] + pos[b][k] * wt[b]) / total) for k in (0, 1))
        else:
            pos[a] = tuple(rnd((pos[a][k] + pos[b][k]) / 2) for k in (0, 1))
        wt[a] = total
        members[a] += members.pop(b)
        live.discard(b)
        version[a] += 1
        for c in live:
            if c != a:
                x, y = (a, c) if order[a] < order[c] else (c, a)
                heapq.heappush(heap, (dist(pos[x], pos[y]), order[x], order[y], version[x], version[y]))
    clusters = [sorted(m, key=order.get) for m in members.values()]
    return sorted(clusters, key=lambda m: order[m[0]])


# ------------------------------------------------------------ top-level algorithms ----
@algorithm(
    "concentrator_location",
    LocationParams,
    slots={"location": SlotDecl("location", default="add", inherit=("center", "capacity"))},
    description="Choose concentrator sites and assign terminals to them (location slot: add, drop, relaxation)",
)
def concentrator_location(problem: Problem, params: LocationParams, slots) -> Solution:
    """Run a location method and report the design with its links, loads and costs.

    total_cost is the cost of the selected concentrators plus every terminal's connection cost.
    When a center is given, each concentrator is linked to it at the concentrator's cost, so
    total_cost is also the sum of the link costs. The relaxation method also reports a lower bound
    on the best possible total and the gap to it.
    """
    result: LocationResult = slots["location"](problem)
    # rebuild the same view of the problem the method used (center, terminals, sites)
    center = params.center
    terminals = [n.id for n in problem.nodes if n.terminal and n.id != center]
    weight = {t: problem.index[t].weight for t in terminals}
    site_cost = {n.id: n.site_cost for n in problem.nodes if n.site_cost is not None}
    load = {c: 0.0 for c in result.selected}
    for t in terminals:
        if result.assignment[t] in load:
            load[result.assignment[t]] += weight[t]

    links, routes = [], {}
    access = 0.0
    for t in terminals:
        home = result.assignment[t]
        c = problem.distance(t, home)
        access += c
        if t != home:
            links.append(Link(a=t, b=home, flow=weight[t], capacity=weight[t], cost=c))
        if center is not None:
            routes[route_key(t, center)] = [t, center] if home in (t, center) else [t, home, center]
        else:
            routes[route_key(t, home)] = [t, home] if t != home else [t]
    conc_cost = sum(site_cost[c] for c in result.selected)
    if center is not None:
        for c in result.selected:
            cap = problem.index[c].site_capacity or params.capacity or load[c]
            links.append(Link(a=c, b=center, flow=load[c], capacity=max(cap, load[c]), cost=site_cost[c]))
    total = conc_cost + access
    metrics = {
        "concentrators": float(len(result.selected)),
        "concentrator_cost": conc_cost,
        "access_cost": access,
        "max_load": max(load.values(), default=0.0),
    }
    if result.lower_bound is not None:
        metrics["lower_bound"] = result.lower_bound
        metrics["gap_pct"] = 100 * (total - result.lower_bound) / total if total > 0 else 0.0
    return Solution(algorithm="concentrator_location", links=sorted(links, key=lambda l: (l.a, l.b)),
                    routes=routes, total_cost=total, metrics=metrics,
                    assignment=dict(result.assignment), concentrators=list(result.selected))


class ClusteringParams(BaseModel):
    model_config = ConfigDict(extra="forbid")
    center: str | None = None


@algorithm(
    "terminal_clustering",
    ClusteringParams,
    slots={"clustering": SlotDecl("clustering", default=None, inherit=("center",))},
    description="Group terminals into weight-limited clusters (clustering slot: com) and pick a head for each",
)
def terminal_clustering(problem: Problem, params: ClusteringParams, slots) -> Solution:
    """Cluster the terminals and name the member nearest each cluster's center of mass its head.

    Each terminal is linked to its cluster's head; total_cost is the sum of those link costs
    (a measure of how tight the clusters are), and no concentrator cost is involved.
    """
    clusters = slots["clustering"](problem)
    links, assignment, heads = [], {}, []
    max_w = 0.0
    for members in clusters:
        pts = [problem.index[m] for m in members]
        w = sum(p.weight for p in pts)
        max_w = max(max_w, w)
        if w > 0:
            cx = sum(p.x * p.weight for p in pts) / w
            cy = sum(p.y * p.weight for p in pts) / w
        else:
            cx = sum(p.x for p in pts) / len(pts)
            cy = sum(p.y for p in pts) / len(pts)
        head = min(members, key=lambda m: math.hypot(problem.index[m].x - cx, problem.index[m].y - cy))
        heads.append(head)
        for m in members:
            assignment[m] = head
            if m != head:
                links.append(Link(a=m, b=head, flow=problem.index[m].weight, capacity=w,
                                  cost=problem.distance(m, head)))
    return Solution(algorithm="terminal_clustering", links=sorted(links, key=lambda l: (l.a, l.b)),
                    routes={}, total_cost=sum(l.cost for l in links),
                    metrics={"clusters": float(len(clusters)), "max_cluster_weight": max_w},
                    assignment=assignment, concentrators=heads)

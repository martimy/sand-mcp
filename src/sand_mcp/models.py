"""Core data model shared by every SAND algorithm."""
from __future__ import annotations

import math
from functools import cached_property
from typing import Annotated, Literal, Union

from pydantic import BaseModel, ConfigDict, Field, model_validator


class _Base(BaseModel):
    model_config = ConfigDict(extra="forbid")


# --------------------------------------------------------------- inputs ----
class Node(_Base):
    id: str
    x: float | None = None   # needed for euclidean/manhattan metrics and for Sharma's sweep
    y: float | None = None
    weight: float = Field(0.0, ge=0)  # e.g. traffic originated / terminals
    # roles in concentrator location problems (all optional):
    terminal: bool = True                          # needs service (False for a pure candidate site)
    site_cost: float | None = Field(None, ge=0)    # candidate concentrator site: its cost, incl. the line to the center
    site_capacity: float | None = Field(None, gt=0)  # capacity of a concentrator placed here (None: use the algorithm's)


class Demand(_Base):
    src: str
    dst: str
    volume: float = Field(gt=0)


class PairCost(_Base):
    """Explicit cost (or length) of the link between two nodes; symmetric."""

    a: str
    b: str
    cost: float = Field(ge=0, allow_inf_nan=False)


class LinearTariff(_Base):
    """Cost = flow * cost_per_unit * distance (continuous capacities)."""

    type: Literal["linear"] = "linear"
    cost_per_unit: float = Field(gt=0)

    def capacity_for(self, flow: float) -> float:
        return flow

    def link_cost(self, flow: float, distance: float) -> float:
        return flow * self.cost_per_unit * distance


class CapacityOption(_Base):
    capacity: float = Field(gt=0)
    cost_per_distance: float = Field(ge=0)


class DiscreteTariff(_Base):
    """Link capacities come in discrete sizes, each with a cost per unit distance."""

    type: Literal["discrete"] = "discrete"
    options: list[CapacityOption] = Field(min_length=1)

    @model_validator(mode="after")
    def _increasing(self):
        caps = [o.capacity for o in self.options]
        if caps != sorted(set(caps)):
            raise ValueError("option capacities must be strictly increasing")
        return self

    def option_for(self, flow: float) -> CapacityOption:
        for o in self.options:
            if o.capacity >= flow - 1e-9:
                return o
        raise ValueError(f"flow {flow} exceeds largest capacity")

    def capacity_for(self, flow: float) -> float:
        return self.option_for(flow).capacity

    def link_cost(self, flow: float, distance: float) -> float:
        return self.option_for(flow).cost_per_distance * distance


Tariff = Annotated[Union[LinearTariff, DiscreteTariff], Field(discriminator="type")]


class Problem(_Base):
    nodes: list[Node] = Field(min_length=2)
    demands: list[Demand] = []
    tariff: Tariff | None = None   # not needed by every algorithm (e.g. concentrator location)
    distance_metric: Literal["euclidean", "manhattan", "explicit"] = "euclidean"
    link_costs: list[PairCost] = []   # required for (and only used with) distance_metric: explicit
    max_utilization: float = Field(1.0, gt=0, le=1)
    max_hops: int | None = Field(None, ge=1)

    @model_validator(mode="after")
    def _consistent(self):
        ids = [n.id for n in self.nodes]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate node ids")
        known = set(ids)
        if self.distance_metric == "explicit":
            seen = set()
            for p in self.link_costs:
                if p.a not in known or p.b not in known:
                    raise ValueError(f"link cost {p.a}-{p.b} references unknown node")
                if p.a == p.b:
                    raise ValueError(f"link cost from {p.a} to itself")
                k = (p.a, p.b) if p.a <= p.b else (p.b, p.a)
                if k in seen:
                    raise ValueError(f"duplicate link cost for {k[0]}-{k[1]}")
                seen.add(k)
        else:
            if self.link_costs:
                raise ValueError("link_costs only apply with distance_metric: explicit")
            no_xy = [n.id for n in self.nodes if n.x is None or n.y is None]
            if no_xy:
                raise ValueError(f"nodes {no_xy} need x and y for the {self.distance_metric} metric")
        for d in self.demands:
            if d.src not in known or d.dst not in known:
                raise ValueError(f"demand {d.src}->{d.dst} references unknown node")
            if d.src == d.dst:
                raise ValueError(f"self-demand at {d.src}")
        return self

    @cached_property
    def index(self) -> dict[str, Node]:
        return {n.id: n for n in self.nodes}

    @cached_property
    def cost_index(self) -> dict[tuple[str, str], float]:
        return {((p.a, p.b) if p.a <= p.b else (p.b, p.a)): p.cost for p in self.link_costs}

    @cached_property
    def complete(self) -> bool:
        """True when every pair of nodes can be linked (always, except for a partial explicit table)."""
        n = len(self.nodes)
        return self.distance_metric != "explicit" or len(self.cost_index) == n * (n - 1) // 2

    def linked(self, a: str, b: str) -> bool:
        """Can a link between a and b be built? A node is trivially linked to itself."""
        if a == b or self.distance_metric != "explicit":
            return True
        return ((a, b) if a <= b else (b, a)) in self.cost_index

    def linked_pairs(self) -> set[tuple[str, str]]:
        """Every available link as a sorted (a, b) pair."""
        if self.distance_metric == "explicit":
            return set(self.cost_index)
        ids = sorted(self.index)
        return {(a, b) for i, a in enumerate(ids) for b in ids[i + 1:]}

    def distance(self, a: str, b: str) -> float:
        """Link length/cost between two nodes: computed from coordinates, or looked up in the explicit
        table, where a pair with no entry has no link and costs infinity."""
        if a == b:
            return 0.0
        if self.distance_metric == "explicit":
            return self.cost_index.get((a, b) if a <= b else (b, a), math.inf)
        p, q = self.index[a], self.index[b]
        dx, dy = p.x - q.x, p.y - q.y
        return math.hypot(dx, dy) if self.distance_metric == "euclidean" else abs(dx) + abs(dy)

    def _tariff(self):
        if self.tariff is None:
            raise ValueError("this problem has no tariff, but the algorithm needs one to cost links")
        return self.tariff

    def link_cost(self, a: str, b: str, flow: float) -> float:
        return self._tariff().link_cost(flow / self.max_utilization, self.distance(a, b))

    def link_capacity(self, flow: float) -> float:
        """Capacity of the line chosen to carry `flow` (respecting max_utilization)."""
        return self._tariff().capacity_for(flow / self.max_utilization)


# -------------------------------------------------------------- outputs ----
class Link(_Base):
    a: str
    b: str
    capacity: float
    flow: float = 0.0
    cost: float = 0.0


class Solution(_Base):
    algorithm: str
    links: list[Link]
    routes: dict[str, list[str]] = {}  # "src->dst" -> node path
    total_cost: float
    metrics: dict[str, float] = {}
    slots_used: dict[str, str] = {}  # slot -> method name
    assignment: dict[str, str] = {}  # location/clustering: terminal -> concentrator (or center) it connects to
    concentrators: list[str] = []    # location/clustering: the selected concentrators or cluster heads

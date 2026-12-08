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
    x: float
    y: float
    weight: float = Field(0.0, ge=0)  # e.g. traffic originated / terminals


class Demand(_Base):
    src: str
    dst: str
    volume: float = Field(gt=0)


class LinearTariff(_Base):
    """Cost = flow * cost_per_unit * distance (continuous capacities)."""

    type: Literal["linear"] = "linear"
    cost_per_unit: float = Field(gt=0)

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

    def link_cost(self, flow: float, distance: float) -> float:
        for o in self.options:
            if o.capacity >= flow:
                return o.cost_per_distance * distance
        raise ValueError(f"flow {flow} exceeds largest capacity")


Tariff = Annotated[Union[LinearTariff, DiscreteTariff], Field(discriminator="type")]


class Problem(_Base):
    nodes: list[Node] = Field(min_length=2)
    demands: list[Demand] = []
    tariff: Tariff
    distance_metric: Literal["euclidean", "manhattan"] = "euclidean"
    max_utilization: float = Field(1.0, gt=0, le=1)
    max_hops: int | None = Field(None, ge=1)

    @model_validator(mode="after")
    def _consistent(self):
        ids = [n.id for n in self.nodes]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate node ids")
        known = set(ids)
        for d in self.demands:
            if d.src not in known or d.dst not in known:
                raise ValueError(f"demand {d.src}->{d.dst} references unknown node")
            if d.src == d.dst:
                raise ValueError(f"self-demand at {d.src}")
        return self

    @cached_property
    def index(self) -> dict[str, Node]:
        return {n.id: n for n in self.nodes}

    def distance(self, a: str, b: str) -> float:
        p, q = self.index[a], self.index[b]
        dx, dy = p.x - q.x, p.y - q.y
        return (
            math.hypot(dx, dy)
            if self.distance_metric == "euclidean"
            else abs(dx) + abs(dy)
        )

    def link_cost(self, a: str, b: str, flow: float) -> float:
        return self.tariff.link_cost(flow / self.max_utilization, self.distance(a, b))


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

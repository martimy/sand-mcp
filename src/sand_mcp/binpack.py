"""Kershenbaum 5.1.7: bin packing, to pack the terminals of one city onto as few multipoint lines as possible.

Objects (the terminals' weights) go into bins (lines) of a fixed capacity. Each method puts the objects, largest
first, into a bin chosen by its rule, opening a new bin when none fits:
    first_fit   the first bin with room
    best_fit    the bin with room and the least slack left
    worst_fit   the bin with room and the most slack left
Methods share one signature and return type, like the other slot kinds:
    fn(problem, edges=None, *, params) -> list of bins, each a list of terminal ids in the order placed   (edges is not used)
"""
from __future__ import annotations

import math

from pydantic import BaseModel, ConfigDict, Field

from .models import Problem, Solution
from .registry import SlotDecl, algorithm, slot_impl

EPS = 1e-9


class PackParams(BaseModel):
    model_config = ConfigDict(extra="forbid")
    capacity: float = Field(gt=0)          # the size of a bin (the capacity of a multipoint line)
    center: str | None = None              # a node that is not a terminal
    decreasing: bool = True                # the book stresses that largest-first matters; False packs in node order


def _pack(problem: Problem, edges, params: PackParams | None, name: str, choose) -> list[list[str]]:
    if params is None:
        raise ValueError(f"{name} requires params (capacity)")
    if edges is not None:
        raise ValueError(f"{name} does not use `edges`")
    if params.center is not None and params.center not in problem.index:
        raise ValueError(f"center {params.center!r} is not a node")
    items = [n.id for n in problem.nodes if n.terminal and n.id != params.center]
    if not items:
        raise ValueError("the problem has no terminals to pack")
    size = {t: problem.index[t].weight for t in items}
    too_big = [t for t in items if size[t] > params.capacity + EPS]
    if too_big:
        raise ValueError(f"terminal {too_big[0]!r} (weight {size[too_big[0]]:g}) is larger than the bin capacity")
    if params.decreasing:
        items = sorted(items, key=lambda t: -size[t])                  # a stable sort: ties keep node order
    bins: list[list[str]] = []
    slack: list[float] = []
    for t in items:
        k = choose(slack, size[t])
        if k is None:                                                  # no bin has room: open a new one
            bins.append([])
            slack.append(params.capacity)
            k = len(bins) - 1
        bins[k].append(t)
        slack[k] -= size[t]
    return bins


def _first(slack, s):
    return next((b for b, free in enumerate(slack) if s <= free + EPS), None)


def _best(slack, s):
    fits = [(free, b) for b, free in enumerate(slack) if s <= free + EPS]
    return min(fits)[1] if fits else None                              # least slack; ties: the earliest bin


def _worst(slack, s):
    fits = [(-free, b) for b, free in enumerate(slack) if s <= free + EPS]
    return min(fits)[1] if fits else None                              # most slack; ties: the earliest bin


@slot_impl("packing", "first_fit", PackParams)
def first_fit(problem: Problem, edges=None, *, params: PackParams | None = None) -> list[list[str]]:
    """First Fit (Decreasing): place each terminal on the first line with room. The fastest of the three."""
    return _pack(problem, edges, params, "first_fit", _first)


@slot_impl("packing", "best_fit", PackParams)
def best_fit(problem: Problem, edges=None, *, params: PackParams | None = None) -> list[list[str]]:
    """Best Fit (Decreasing): place each terminal on the line with room that it fills most tightly."""
    return _pack(problem, edges, params, "best_fit", _best)


@slot_impl("packing", "worst_fit", PackParams)
def worst_fit(problem: Problem, edges=None, *, params: PackParams | None = None) -> list[list[str]]:
    """Worst Fit (Decreasing): place each terminal on the line with the most spare capacity."""
    return _pack(problem, edges, params, "worst_fit", _worst)


class BinPackingParams(BaseModel):
    model_config = ConfigDict(extra="forbid")
    capacity: float = Field(gt=0)
    center: str | None = None
    decreasing: bool = True
    line_cost: float = Field(1.0, ge=0)        # cost of one line, so total_cost = lines x line_cost


@algorithm(
    "bin_packing",
    BinPackingParams,
    slots={"packing": SlotDecl("packing", default="first_fit", inherit=("capacity", "center", "decreasing"))},
    description="Pack terminals onto as few capacity-limited lines as possible (packing slot: first_fit, best_fit, worst_fit)",
)
def bin_packing(problem: Problem, params: BinPackingParams, slots) -> Solution:
    """Pack the terminals' weights onto lines of the given capacity and report the lines.

    Each terminal is assigned to a line named line1, line2, ...; total_cost is the number of lines times line_cost
    (the cost of interconnecting the terminals within a city is the same whichever way they are packed).
    """
    bins = slots["packing"](problem)
    weight = {n.id: n.weight for n in problem.nodes}
    assignment = {t: f"line{k + 1}" for k, members in enumerate(bins) for t in members}
    loads = [sum(weight[t] for t in members) for members in bins]
    total = sum(loads)
    return Solution(
        algorithm="bin_packing", links=[], routes={}, total_cost=len(bins) * params.line_cost,
        metrics={"lines": float(len(bins)), "lower_bound": float(math.ceil(total / params.capacity - 1e-9)),
                 "average_fill": total / (len(bins) * params.capacity), "max_load": max(loads)},
        assignment=assignment, concentrators=[],
    )

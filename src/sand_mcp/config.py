"""YAML run configuration -> validated Problem + resolved algorithm Plan."""
from __future__ import annotations

import csv
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field

from . import registry
from .models import Demand, Node, PairCost, Problem, Solution, Tariff


class _Base(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SlotChoice(_Base):
    method: str
    params: dict[str, Any] = {}


class ProblemSpec(_Base):
    nodes: Path | list[Node]          # CSV: id,x,y,weight
    demands: Path | list[Demand] = []  # CSV: src,dst,volume
    tariff: Tariff | None = None
    distance_metric: str = "euclidean"   # euclidean | manhattan | explicit
    link_costs: Path | list[PairCost] = []  # CSV: a,b,cost  (with distance_metric: explicit)
    max_utilization: float = 1.0
    max_hops: int | None = None

    def build(self, base: Path) -> Problem:
        def rows(src, model):
            if isinstance(src, list):
                return src
            with open(base / src, newline="") as f:
                return [model(**{k: v for k, v in r.items() if v not in (None, "")})
                        for r in csv.DictReader(f)]
        return Problem(
            nodes=rows(self.nodes, Node), demands=rows(self.demands, Demand),
            link_costs=rows(self.link_costs, PairCost),
            tariff=self.tariff, distance_metric=self.distance_metric,
            max_utilization=self.max_utilization, max_hops=self.max_hops,
        )


class OutputSpec(_Base):
    path: Path = Path("out/solution.json")


class RunConfig(_Base):
    problem: ProblemSpec
    algorithm: str
    params: dict[str, Any] = {}
    slots: dict[str, SlotChoice] = {}
    output: OutputSpec = Field(default_factory=OutputSpec)


def load_config(path: str | Path) -> tuple[RunConfig, Path]:
    path = Path(path)
    return RunConfig.model_validate(yaml.safe_load(path.read_text())), path.parent


def plan_for(cfg: RunConfig, base: Path):
    """Build the problem and resolve the algorithm without running it: (problem, plan)."""
    problem = cfg.problem.build(base)
    plan = registry.resolve(cfg.algorithm, cfg.params,
                            {k: v.model_dump() for k, v in cfg.slots.items()})
    return problem, plan


def solve(cfg: RunConfig, base: Path) -> Solution:
    problem, plan = plan_for(cfg, base)
    return plan.run(problem)


def run_file(path: str | Path, write: bool = True, out: str | Path | None = None) -> Solution:
    cfg, base = load_config(path)
    sol = solve(cfg, base)
    if write:
        dest = Path(out) if out else base / cfg.output.path
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(sol.model_dump_json(indent=2))
    return sol

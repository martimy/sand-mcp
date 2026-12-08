"""MENTOR skeleton: declares params and slots only; the body is the next step."""
from pydantic import BaseModel, ConfigDict, Field

from .models import Problem, Solution
from .registry import NoParams, SlotDecl, algorithm, slot_impl


class MentorParams(BaseModel):
    model_config = ConfigDict(extra="forbid")
    alpha: float = Field(0.5, ge=0, le=1)               # placeholder tradeoff parameter
    backbone_threshold: float = Field(0.6, ge=0, le=1)  # placeholder


class EsauWilliamsParams(BaseModel):
    model_config = ConfigDict(extra="forbid")
    capacity: float = Field(gt=0)


@slot_impl("clustering", "esau_williams", EsauWilliamsParams)
def _ew(problem: Problem, *, params): raise NotImplementedError

@slot_impl("clustering", "threshold_star")
def _tstar(problem: Problem, *, params): raise NotImplementedError

@slot_impl("backbone", "mst")
def _mst(problem: Problem, *, params): raise NotImplementedError

@slot_impl("backbone", "branch_exchange")
def _bx(problem: Problem, *, params): raise NotImplementedError

@slot_impl("routing", "shortest_path")
def _sp(problem: Problem, *, params): raise NotImplementedError

@slot_impl("routing", "flow_deviation")
def _fd(problem: Problem, *, params): raise NotImplementedError


@algorithm("mentor", MentorParams, slots={
    "clustering": SlotDecl("clustering", default="threshold_star"),
    "backbone": SlotDecl("backbone", default="mst"),
    "routing": SlotDecl("routing", default="shortest_path"),
})
def mentor(problem: Problem, params: MentorParams, slots) -> Solution:
    raise NotImplementedError("MENTOR body comes next")

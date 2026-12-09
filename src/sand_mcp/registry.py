"""Algorithm and slot registries. Everything is selected by name."""
from __future__ import annotations

import inspect
from dataclasses import dataclass
from typing import Any, Callable, Mapping

from pydantic import BaseModel, ConfigDict, ValidationError

from .models import Problem, Solution


class ConfigError(ValueError):
    pass


class NoParams(BaseModel):
    model_config = ConfigDict(extra="forbid")


@dataclass(frozen=True)
class SlotDecl:
    kind: str                 # key into the slot-implementation registry
    default: str | None = None  # None => the config must choose one
    inherit: tuple[str, ...] = ()  # algorithm params copied into the slot's params


@dataclass(frozen=True)
class SlotImpl:
    kind: str
    name: str
    params_model: type[BaseModel]
    fn: Callable[..., Any]


@dataclass(frozen=True)
class AlgorithmSpec:
    name: str
    params_model: type[BaseModel]
    slots: dict[str, SlotDecl]
    fn: Callable[[Problem, BaseModel, dict[str, "BoundSlot"]], Solution]
    description: str = ""


_ALGORITHMS: dict[str, AlgorithmSpec] = {}
_SLOT_IMPLS: dict[str, dict[str, SlotImpl]] = {}


def _first_line(fn) -> str:
    doc = (inspect.getdoc(fn) or "").strip()
    return doc.splitlines()[0].strip() if doc else ""


def algorithm(name: str, params_model: type[BaseModel] = NoParams,
              slots: Mapping[str, SlotDecl] | None = None, description: str | None = None):
    def deco(fn):
        _ALGORITHMS[name] = AlgorithmSpec(name, params_model, dict(slots or {}), fn,
                                          description or _first_line(fn))
        return fn
    return deco


def slot_impl(kind: str, name: str, params_model: type[BaseModel] = NoParams):
    def deco(fn):
        _SLOT_IMPLS.setdefault(kind, {})[name] = SlotImpl(kind, name, params_model, fn)
        return fn
    return deco


class BoundSlot:
    """A chosen implementation with validated params; call it like a function."""

    def __init__(self, impl: SlotImpl, params: BaseModel):
        self.impl, self.params = impl, params

    def __call__(self, *args, **kwargs):
        return self.impl.fn(*args, params=self.params, **kwargs)


def _validate(model: type[BaseModel], data: Mapping, where: str) -> BaseModel:
    try:
        return model.model_validate(dict(data))
    except ValidationError as e:
        raise ConfigError(f"{where}: {e}") from e


@dataclass
class Plan:
    spec: AlgorithmSpec
    params: BaseModel
    slots: dict[str, BoundSlot]

    def run(self, problem: Problem) -> Solution:
        sol = self.spec.fn(problem, self.params, self.slots)
        sol.slots_used = {k: s.impl.name for k, s in self.slots.items()}
        return sol


def resolve(name: str, params: Mapping | None = None,
            slot_choices: Mapping[str, Mapping] | None = None) -> Plan:
    if name not in _ALGORITHMS:
        raise ConfigError(f"unknown algorithm {name!r}; available: {sorted(_ALGORITHMS)}")
    spec = _ALGORITHMS[name]
    p = _validate(spec.params_model, params or {}, f"{name}.params")

    choices = dict(slot_choices or {})
    extra = set(choices) - set(spec.slots)
    if extra:
        raise ConfigError(f"{name} has no slot(s) {sorted(extra)}; slots: {sorted(spec.slots)}")

    bound: dict[str, BoundSlot] = {}
    for slot, decl in spec.slots.items():
        choice = choices.get(slot)
        method = choice["method"] if choice else decl.default
        if method is None:
            raise ConfigError(f"{name}: slot {slot!r} must be set; options: {sorted(_SLOT_IMPLS.get(decl.kind, {}))}")
        impls = _SLOT_IMPLS.get(decl.kind, {})
        if method not in impls:
            raise ConfigError(f"{name}.slots.{slot}: unknown method {method!r}; options: {sorted(impls)}")
        impl = impls[method]
        sp_data = dict((choice or {}).get("params", {}))
        for fld in decl.inherit:
            if hasattr(p, fld) and fld in impl.params_model.model_fields:
                val = getattr(p, fld)
                if fld in sp_data and sp_data[fld] != val:
                    raise ConfigError(f"{name}.slots.{slot}.params.{fld}={sp_data[fld]!r} "
                                      f"conflicts with algorithm param {fld}={val!r}")
                sp_data[fld] = val
        sp = _validate(impl.params_model, sp_data, f"{name}.slots.{slot}.{method}.params")
        bound[slot] = BoundSlot(impl, sp)
    return Plan(spec, p, bound)


def bind_slot(kind: str, method: str, params: Mapping | None = None) -> BoundSlot:
    """Validate and bind one slot implementation on its own (no parent algorithm)."""
    impls = _SLOT_IMPLS.get(kind, {})
    if method not in impls:
        raise ConfigError(f"unknown {kind} method {method!r}; options: {sorted(impls)}")
    impl = impls[method]
    return BoundSlot(impl, _validate(impl.params_model, params or {}, f"{kind}.{method}.params"))


def list_algorithms() -> list[str]:
    return sorted(_ALGORITHMS)


def algorithm_descriptions() -> dict[str, str]:
    return {n: _ALGORITHMS[n].description for n in sorted(_ALGORITHMS)}


def list_slot_methods() -> dict[str, dict[str, str]]:
    """slot kind -> {method name: one-line summary}"""
    return {kind: {m: _first_line(i.fn) for m, i in sorted(impls.items())}
            for kind, impls in sorted(_SLOT_IMPLS.items())}


def slot_users() -> dict[str, list[str]]:
    """slot kind -> the "algorithm.slot" places where a method of that kind can be chosen"""
    out: dict[str, list[str]] = {}
    for a in sorted(_ALGORITHMS):
        for slot, decl in _ALGORITHMS[a].slots.items():
            out.setdefault(decl.kind, []).append(f"{a}.{slot}")
    return out


def describe_slot(kind: str, method: str) -> dict:
    """JSON-serializable description of one slot method (parameters and where it is used)."""
    if kind not in _SLOT_IMPLS:
        raise ConfigError(f"unknown slot kind {kind!r}; kinds: {sorted(_SLOT_IMPLS)}")
    impls = _SLOT_IMPLS[kind]
    if method not in impls:
        raise ConfigError(f"unknown {kind} method {method!r}; options: {sorted(impls)}")
    i = impls[method]
    return {"kind": kind, "method": method, "summary": _first_line(i.fn),
            "params_schema": i.params_model.model_json_schema(),
            "used_by": slot_users().get(kind, [])}


def describe(name: str) -> dict:
    """JSON-serializable description: what a designer (or an MCP client) can configure."""
    spec = _ALGORITHMS[name]
    return {
        "algorithm": name,
        "description": spec.description,
        "params_schema": spec.params_model.model_json_schema(),
        "slots": {
            slot: {
                "default": d.default,
                "inherits": list(d.inherit),
                "choices": {n: i.params_model.model_json_schema()
                            for n, i in _SLOT_IMPLS.get(d.kind, {}).items()},
            }
            for slot, d in spec.slots.items()
        },
    }

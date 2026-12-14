"""Section 5.3 of the book: COM, Add, Drop, Relaxation, using its worked examples, plus property tests."""
import itertools
import math
import random
from pathlib import Path

import pytest

from sand_mcp import registry
from sand_mcp.config import load_config, run_file
from sand_mcp.location import (AddParams, ComParams, DropParams, LocationParams, RelaxationParams,
                               add, com, drop, relaxation)
from sand_mcp.models import Node, PairCost, Problem

EX = Path(__file__).parent.parent / "examples"


def load(name):
    cfg, base = load_config(EX / name)
    return cfg, cfg.problem.build(base)


@pytest.fixture(scope="module")
def t54():
    return load("concentrator_location_drop.yaml")[1]


# ------------------------------------------------------------------ Table 5.4 ----
def test_table_5_4_is_loaded_as_printed(t54):
    assert t54.distance("1", "0") == 36 and t54.distance("0", "10") == 97 and t54.distance("3", "10") == 13
    assert t54.distance("7", "6") == 15 and t54.index["9"].site_cost == 46 and t54.index["0"].site_cost is None


def test_drop_matches_the_book_example(t54):
    r = drop(t54, params=DropParams(center="0"))
    assert r.selected == ["5", "9"]
    assert {t: r.assignment[t] for t in ("3", "10", "6", "7")} == {t: "5" for t in ("3", "10", "6", "7")}
    assert {t: r.assignment[t] for t in ("4", "8", "1", "2")} == {t: "9" for t in ("4", "8", "1", "2")}


def test_add_matches_the_books_374(t54):
    r = add(t54, params=AddParams(center="0"))
    assert sorted(r.selected, key=int) == ["1", "5", "8"]


def test_relaxation_matches_the_books_bound_of_367(t54):
    r = relaxation(t54, params=RelaxationParams(center="0"))
    assert r.lower_bound == 367
    assert r.details["zero_spare_sites"] == ["1", "5", "9"]       # "concentrators 1, 5, and 9 ... slack of 0"
    assert r.selected == ["5", "9"]                                # Drop on those drops 1, ending at 367


def solve(cfg, problem, method):
    return registry.resolve(cfg.algorithm, cfg.params, {"location": {"method": method}}).run(problem)


def test_concentrator_location_reports_costs_and_links(t54):
    cfg, _ = load("concentrator_location_drop.yaml")
    for method, cost in [("drop", 367), ("add", 374), ("relaxation", 367)]:
        s = solve(cfg, t54, method)
        assert s.total_cost == cost and s.slots_used == {"location": method}
        assert s.total_cost == pytest.approx(sum(l.cost for l in s.links))      # center given: links add up
        assert set(s.assignment) == {str(i) for i in range(1, 11)}
        assert s.metrics["concentrators"] == len(s.concentrators)
    s = solve(cfg, t54, "drop")
    assert s.metrics["concentrator_cost"] == 148 and s.metrics["access_cost"] == 219
    assert s.routes["3->0"] == ["3", "5", "0"] and s.routes["5->0"] == ["5", "0"]
    r = solve(cfg, t54, "relaxation")
    assert r.metrics["lower_bound"] == 367 and r.metrics["gap_pct"] == 0


# ------------------------------------------------------------------ Table 5.5 ----
C55 = {"t1": [5, 9, 2, 6], "t2": [3, 1, 4, 1], "t3": [5, 8, 9, 7], "t4": [9, 3, 2, 4]}


@pytest.fixture(scope="module")
def t55():
    # rectangular data: 4 terminals x 4 concentrators of cost 5 each; only terminal-to-site links exist
    terms, sites = list(C55), ["c1", "c2", "c3", "c4"]
    nodes = [Node(id=t) for t in terms] + [Node(id=s, terminal=False, site_cost=5) for s in sites]
    costs = [PairCost(a=t, b=s, cost=C55[t][j]) for t in terms for j, s in enumerate(sites)]
    return Problem(nodes=nodes, link_costs=costs, distance_metric="explicit")


def test_relaxation_reproduces_tables_5_5_to_5_8(t55):
    r = relaxation(t55, params=RelaxationParams())
    assert r.details["bounds_by_level"] == [10, 16, 20, 21]        # 10, then Tables 5.6, 5.7, 5.8
    assert r.details["row_values"] == {"t1": 6, "t2": 4, "t3": 8, "t4": 3}
    assert r.details["spare"] == {"c1": 0, "c2": 2, "c3": 0, "c4": 1}
    assert r.lower_bound == 21 and r.details["zero_spare_sites"] == ["c1", "c3"]
    # concentrators 1 and 3, terminals 2 and 3 on 1, terminals 1 and 4 on 3, for a cost of 22
    assert r.selected == ["c1", "c3"]
    assert r.assignment == {"t1": "c3", "t2": "c1", "t3": "c1", "t4": "c3"}
    assert 5 + 5 + 3 + 5 + 2 + 2 == 22


# ------------------------------------------------------------------ Table 5.3 ----
def clusters_of(result):
    return sorted(sorted(c, key=int) for c in result)


def test_com_reproduces_the_books_clusters():
    _, p = load("terminal_clustering_com.yaml")
    params = ComParams(n_clusters=3, weight_limit=4, cost_factor=0.5, cost_rounding="trunc")
    assert clusters_of(com(p, params=params)) == [["1", "2", "8", "9"], ["3", "4", "10"], ["5", "6", "7"]]


def test_com_respects_its_limits():
    _, p = load("terminal_clustering_com.yaml")
    # the printed "<" would give 4 clusters; a weight of exactly 4 is allowed, 3 is not enough for these clusters
    big = com(p, params=ComParams(n_clusters=1, weight_limit=100, cost_factor=2))
    assert len(big) == 1
    small = com(p, params=ComParams(n_clusters=1, weight_limit=2, cost_factor=2))
    assert all(len(c) <= 2 for c in small) and len(small) == 5
    tight = com(p, params=ComParams(n_clusters=1, weight_limit=100, cost_factor=0.05))
    assert len(tight) == 10                                         # no pair is close enough to merge
    with pytest.raises(ValueError, match="x and y"):
        com(Problem(nodes=[Node(id="a"), Node(id="b")], link_costs=[PairCost(a="a", b="b", cost=1)],
                    distance_metric="explicit"), params=ComParams(n_clusters=1, weight_limit=9, cost_factor=1))


def test_terminal_clustering_names_a_head_per_cluster():
    cfg, p = load("terminal_clustering_com.yaml")
    s = registry.resolve(cfg.algorithm, cfg.params, {k: v.model_dump() for k, v in cfg.slots.items()}).run(p)
    assert len(s.concentrators) == 3 and set(s.assignment) == {str(i) for i in range(1, 11)}
    assert all(s.assignment[h] == h for h in s.concentrators)
    assert s.total_cost == pytest.approx(sum(l.cost for l in s.links)) and s.metrics["max_cluster_weight"] == 4
    assert run_file(EX / "terminal_clustering_com.yaml", write=False).total_cost == s.total_cost


# --------------------------------------------------------------- properties ----
def random_instance(rng, n_terms=7, n_sites=6, capacity=None):
    pts = lambda: (rng.uniform(0, 100), rng.uniform(0, 100))
    nodes = [Node(id="O", x=50, y=50, terminal=False)]
    nodes += [Node(id=f"t{i}", x=pts()[0], y=pts()[1], weight=rng.randint(1, 3)) for i in range(n_terms)]
    nodes += [Node(id=f"s{i}", x=pts()[0], y=pts()[1], terminal=False, site_cost=rng.uniform(15, 80),
                   site_capacity=capacity) for i in range(n_sites)]
    return Problem(nodes=nodes)


def total_cost(p, selected, assoc):
    return sum(p.index[c].site_cost for c in selected) + sum(p.distance(t, c) for t, c in assoc.items())


def best_assoc(p, terms, pool):
    return {t: min(pool, key=lambda c: p.distance(t, c)) for t in terms}


def brute_force_optimum(p):
    terms = [n.id for n in p.nodes if n.terminal]
    sites = [n.id for n in p.nodes if n.site_cost is not None]
    best = math.inf
    for k in range(len(sites) + 1):
        for subset in itertools.combinations(sites, k):
            a = best_assoc(p, terms, ["O", *subset])
            best = min(best, total_cost(p, subset, a))
    return best


def exhaustive_greedy_add(p):
    terms = [n.id for n in p.nodes if n.terminal]
    sites = [n.id for n in p.nodes if n.site_cost is not None]
    sel, assoc = [], {t: "O" for t in terms}
    while True:
        def exp(c):
            return p.index[c].site_cost + sum(min(0, p.distance(t, c) - p.distance(t, assoc[t])) for t in terms)
        cand = [(exp(c), c) for c in sites if c not in sel]
        if not cand or min(cand)[0] >= 0:
            return sel, assoc
        c = min(cand)[1]
        sel.append(c)
        for t in terms:
            if p.distance(t, c) < p.distance(t, assoc[t]):
                assoc[t] = c


def exhaustive_greedy_drop(p):
    terms = [n.id for n in p.nodes if n.terminal]
    sel = [n.id for n in p.nodes if n.site_cost is not None]
    while True:
        def exp(c):
            rest = [x for x in sel if x != c]
            a = best_assoc(p, terms, ["O", *sel])
            return -p.index[c].site_cost + sum(min(p.distance(t, x) for x in ["O", *rest]) - p.distance(t, c)
                                               for t in terms if a[t] == c)
        cand = [(exp(c), c) for c in sel]
        if not cand or min(cand)[0] >= 0:
            return sel
        sel.remove(min(cand)[1])


def test_lazy_heaps_agree_with_exhaustive_greedy_and_bound_the_optimum():
    rng = random.Random(21)
    for _ in range(40):
        p = random_instance(rng)
        terms = [n.id for n in p.nodes if n.terminal]
        a = add(p, params=AddParams(center="O"))
        d = drop(p, params=DropParams(center="O"))
        r = relaxation(p, params=RelaxationParams(center="O"))
        ca, cd, cr = (total_cost(p, x.selected, x.assignment) for x in (a, d, r))
        sel, assoc = exhaustive_greedy_add(p)
        assert ca == pytest.approx(total_cost(p, sel, assoc))
        assert d.selected == exhaustive_greedy_drop(p)
        opt = brute_force_optimum(p)
        assert r.lower_bound <= opt + 1e-9 <= min(ca, cd, cr) + 2e-9          # bound <= optimum <= every heuristic
        for res in (a, d, r):
            assert set(res.assignment) == set(terms)
            assert all(c in res.selected or c == "O" for c in res.assignment.values())


def test_capacitated_add_respects_concentrator_capacity():
    rng = random.Random(8)
    for _ in range(25):
        p = random_instance(rng, n_terms=9, n_sites=5, capacity=5)
        r = add(p, params=AddParams(center="O", th_move=2))
        load = {}
        for t, c in r.assignment.items():
            load[c] = load.get(c, 0) + p.index[t].weight
        assert all(load[c] <= 5 for c in load if c != "O")
    # every terminal is still served when capacity is tight
    tight = random_instance(random.Random(8), n_terms=9, n_sites=5, capacity=3)
    r = add(tight, params=AddParams(center="O"))
    assert set(r.assignment) == {n.id for n in tight.nodes if n.terminal}


def test_site_capacity_overrides_the_default():
    p = random_instance(random.Random(2), n_terms=8, n_sites=3)
    small = [n.model_copy(update={"site_capacity": 3}) if n.id == "s0" else n for n in p.nodes]
    r = add(p.model_copy(update={"nodes": small}), params=AddParams(center="O", capacity=100))
    load = sum(p.index[t].weight for t, c in r.assignment.items() if c == "s0")
    assert load <= 3


# ---------------------------------------------------------------- validation ----
def test_inputs_are_validated(t54):
    with pytest.raises(ValueError, match="needs a center"):
        add(t54, params=AddParams())
    with pytest.raises(ValueError, match="uncapacitated"):
        drop(t54, params=DropParams(center="0", capacity=3))
    with pytest.raises(ValueError, match="uncapacitated"):
        relaxation(t54, params=RelaxationParams(center="0", capacity=3))
    with pytest.raises(ValueError, match="edges"):
        add(t54, [("1", "2")], params=AddParams(center="0"))
    with pytest.raises(ValueError, match="not a node"):
        drop(t54, params=DropParams(center="zz"))
    with pytest.raises(ValueError, match="requires params"):
        drop(t54)
    nosites = Problem(nodes=[Node(id="a", x=0, y=0), Node(id="b", x=1, y=0)])
    with pytest.raises(ValueError, match="no candidate sites"):
        drop(nosites, params=DropParams(center="a"))


def test_registered_slots_and_algorithms():
    assert set(registry.list_slot_methods()["location"]) == {"add", "drop", "relaxation"}
    assert set(registry.list_slot_methods()["clustering"]) == {"com"}
    users = registry.slot_users()
    assert users["location"] == ["concentrator_location.location"] and users["clustering"] == ["terminal_clustering.clustering"]
    with pytest.raises(registry.ConfigError, match="must be set"):
        registry.resolve("terminal_clustering")                       # com has no sensible default
    d = registry.describe("concentrator_location")["slots"]["location"]
    assert d["default"] == "add" and d["inherits"] == ["center", "capacity"]


def test_a_stranded_terminal_is_reported(t55):
    lonely = t55.model_copy(update={"nodes": [*t55.nodes, Node(id="t5")]})
    with pytest.raises(ValueError, match="'t5' has no link"):
        relaxation(lonely, params=RelaxationParams())


def test_add_needs_every_terminal_linked_to_the_center():
    nodes = [Node(id="O"), Node(id="t1"), Node(id="t2"), Node(id="s", terminal=False, site_cost=5)]
    costs = [PairCost(a="O", b="t1", cost=9), PairCost(a="t1", b="s", cost=1), PairCost(a="t2", b="s", cost=1)]
    p = Problem(nodes=nodes, link_costs=costs, distance_metric="explicit")
    with pytest.raises(ValueError, match="t2.*no link to the center"):
        add(p, params=AddParams(center="O"))
    assert drop(p, params=DropParams(center="O")).selected == ["s"]    # t2 can only reach s, so s stays


def test_table_5_5_runs_from_its_example_files():
    s = run_file(EX / "concentrator_location_rectangular.yaml", write=False)
    assert s.metrics["lower_bound"] == 21 and s.total_cost == 22
    assert s.concentrators == ["c1", "c3"] and s.assignment == {"t1": "c3", "t2": "c1", "t3": "c1", "t4": "c3"}
    assert s.routes["t1->c3"] == ["t1", "c3"]                        # no center: routes end at the concentrator


# ----------------------------------------------- checks against pages 227-243 of the book ----
BOOK_59_SPARE = {   # Table 5.9, "Conclusion": the spare of each concentrator after levels 0..5
    "0": [0, 0, 0, 0, 0, 0], "1": [36, 21, 2, 0, 0, 0], "2": [46, 31, 12, 10, 10, 10], "3": [109, 96, 51, 36, 21, 20],
    "4": [67, 41, 41, 26, 15, 14], "5": [102, 88, 77, 9, 0, 0], "6": [122, 107, 98, 23, 14, 13],
    "7": [116, 102, 82, 14, 6, 6], "8": [58, 45, 26, 19, 8, 7], "9": [46, 33, 14, 5, 0, 0], "10": [97, 84, 39, 24, 12, 11]}
BOOK_59_ROWS = {    # Table 5.9: the row value of each terminal after levels 0..5 (terminal 1's row is not printed)
    "2": [0, 15, 30, 30, 30, 30], "3": [0, 13, 38, 45, 46, 46], "4": [0, 26, 26, 33, 38, 38], "5": [0, 14, 24, 45, 48, 48],
    "6": [0, 15, 24, 38, 43, 43], "7": [0, 14, 15, 48, 48, 48], "8": [0, 13, 26, 26, 26, 26], "9": [0, 13, 19, 19, 19, 19],
    "10": [0, 13, 33, 41, 47, 48]}


def test_relaxation_reproduces_every_entry_of_table_5_9(t54):
    r = relaxation(t54, params=RelaxationParams(center="0"))
    assert r.details["bounds_by_level"][:6] == [0, 151, 254, 346, 366, 367]            # the "Bound" row
    assert r.details["bounds_by_level"][5:] == [367, 367]                              # nothing changes after level 5
    trace = r.details["trace"]
    for c, values in BOOK_59_SPARE.items():
        assert [trace[lv][1][c] for lv in range(6)] == values
    for t, values in BOOK_59_ROWS.items():
        assert [trace[lv][0][t] for lv in range(6)] == values


def test_capacitated_add_reproduces_figure_5_11(t54):
    # same data, concentrators holding 3 terminals instead of 4 (unit weights): the book's cost is 386
    for th_move in (0, 1, 5):                                  # the book does not give its penalty; small ones agree
        r = add(t54, params=AddParams(center="0", capacity=3, th_move=th_move))
        assert r.selected == ["5", "10", "1", "9"]                       # the order the book selects them in
        assert r.assignment == {"1": "1", "2": "1", "3": "10", "4": "9", "5": "5", "6": "5", "7": "5",
                                "8": "9", "9": "9", "10": "10"}          # terminals 4 and 8 moved to concentrator 9
        assert total_cost(t54, r.selected, r.assignment) == 386
    heavy = add(t54, params=AddParams(center="0", capacity=3, th_move=1000))
    assert total_cost(t54, heavy.selected, heavy.assignment) > 386       # a large move penalty locks terminals in place

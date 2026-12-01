#!/usr/bin/env python3
"""Reproduce every experiment in the paper. Run from the repository root:

    python experiments/run_paper.py                    # all experiments (~1 min)
    python experiments/run_paper.py main exactness     # a subset

  main        landmarks, orderings and solvability of the six controllers   (Table 1)
  exactness   RHW output vs. exhaustive ground truth                         (Table 1)
  ablation    FSC and generic-gate encodings vs. the faithful encoding        (Table 2)
  induced     hand-written vs. SARSOP-induced controllers                     (Table 3)
  mutation    fault injection: do landmark diffs flag commitment bugs?        (Table 4)
  scaling     Sensor-n and Mine-kxk                                           (Table 5)

Writes experiments/results/<experiment>.json. Every Fast Downward run keeps its
files in experiments/results/work/<experiment>/<run>/ for debugging.
"""

from __future__ import annotations

import json
import math
import re
import sys
import time
from itertools import combinations
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # repo root, for the package

from policy_landmarks import domains, extraction  # noqa: E402
from policy_landmarks.exact import StateGraph, closure, reduction  # noqa: E402
from policy_landmarks.domains import HAND_WRITTEN  # noqa: E402
from policy_landmarks.ground_truth import Task  # noqa: E402
from policy_landmarks.induction import TRACE_SOURCES, induce  # noqa: E402
from policy_landmarks.planner import (  # noqa: E402
    counts, edge_types, graph, is_belief_fact, run_fd, run_spec, show,
)
from policy_landmarks.spec import (  # noqa: E402
    BSCSpec, BSCTransition, BeliefUpdate, CommitCondition,
)

HERE = Path(__file__).resolve().parent
RESULTS = HERE / "results"
WORK = RESULTS / "work"
BASELINES = HERE / "baselines"   # frozen PDDL of earlier encodings (see README)
DISPLAY = {"tiger": "Tiger", "channel": "Channel", "mine-2x2": "Mine-2x2",
           "sensor-2": "Sensor-2", "sensor-3": "Sensor-3", "rocksample-4": "RockSample-4"}


def run_baseline(experiment: str, encoding: str, name: str) -> dict:
    d = BASELINES / encoding
    return run_fd(WORK / experiment / f"{name}-{encoding}",
                  (d / f"{name}-domain.pddl").read_text(),
                  (d / f"{name}-problem.pddl").read_text())


def _belief_lms(parsed: dict) -> list:
    return [k for k in graph(parsed)[0] if all(is_belief_fact(f) for f in k)]


# ===========================================================================
#  Experiments
# ===========================================================================

def exp_main() -> dict:
    rows = {}
    for name, make in HAND_WRITTEN.items():
        spec = make()
        r = run_spec(WORK / "main" / name, spec)
        solve = run_spec(WORK / "main" / f"{name}-blind", spec, search="astar(blind())")
        assert solve["plan_length"], f"{name}: compiled task is unsolvable"
        keys, _ = graph(r["parsed"])
        rows[DISPLAY[name]] = {
            "vars": len(spec.hidden_variables),
            "max_card": max(v.cardinality for v in spec.hidden_variables),
            **counts(r["parsed"]),
            "plan_length": solve["plan_length"],
            "lm_time_s": r["lm_time"],
            "landmark_list": sorted(show(k) for k in keys),
        }
    return rows


def exp_exactness() -> dict:
    rows = {}
    for name, make in HAND_WRITTEN.items():
        r = run_spec(WORK / "exactness" / name, make())
        task = Task(r["sas"])
        keys, edges = graph(r["parsed"])
        types = edge_types(r["parsed"])
        rhw_simple = {next(iter(k)) for k in keys if len(k) == 1}
        nontrivial = [n for n, (v, x) in task.fact.items() if task.init[v] != x]
        true_simple = {n for n in nontrivial if task.is_landmark({n})}
        disj = [k for k in keys if len(k) > 1]
        # Same-predicate belief disjunctions that are landmarks: did RHW find each?
        classes = {}
        for n in nontrivial:
            m = re.match(r"Atom ((?:k-|uncertain-)[^(]*)\(", n)
            if m:
                classes.setdefault(m.group(1), set()).add(n)
        true_classes = [c for c in classes.values()
                        if len(c) > 1 and not c & true_simple and task.is_landmark(c)]
        rows[DISPLAY[name]] = {
            "rhw_landmarks_true": sum(task.is_landmark(k) for k in keys),
            "rhw_landmarks": len(keys),
            "rhw_edges_true": sum(_ordering_holds(task, a, b, types[(a, b)]) for a, b in edges),
            "rhw_sound_edges": len(edges),
            "true_nontrivial_simple": len(true_simple),
            "rhw_found_nontrivial_simple": len(true_simple & rhw_simple),
            "true_belief_disjunctions": len(true_classes),
            "rhw_found_belief_disjunctions": sum(any(k <= c for k in disj) for c in true_classes),
            "missed": sorted(true_simple - rhw_simple),
        }
    return rows


def exp_ablation() -> dict:
    rows = {}
    for name, make in HAND_WRITTEN.items():
        faithful = Task(run_spec(WORK / "ablation" / f"{name}-faithful", make())["sas"])
        row = {}
        for encoding in ("generic_gates", "fsc"):
            if not (BASELINES / encoding / f"{name}-domain.pddl").exists():
                continue                         # no FSC model for RockSample
            r = run_baseline("ablation", encoding, name)
            keys, _ = graph(r["parsed"])
            unrequired = [k for k in _belief_lms(r["parsed"]) if not faithful.is_landmark(k)]
            structural = [k for k in keys if not any(
                f.split(" ", 1)[1].startswith(("k-", "uncertain-", "committed", "neg-committed",
                                               "confirmed", "done"))
                for f in k)]
            row[encoding] = {**counts(r["parsed"]), "structural": len(structural),
                             "belief_not_required_by_policy": len(unrequired),
                             "examples": sorted(show(k) for k in unrequired)[:4]}
        rows[DISPLAY[name]] = row
    return rows


def exp_induced() -> dict:
    rows = {}
    for name in TRACE_SOURCES:
        spec, report = induce(name)
        ind = run_spec(WORK / "induced" / f"{name}-induced", spec)
        hnd = run_spec(WORK / "induced" / f"{name}-hand", HAND_WRITTEN[name]())
        ki, ei = graph(ind["parsed"])
        kh, eh = graph(hnd["parsed"])
        rows[DISPLAY[name]] = {
            "hand": counts(hnd["parsed"]), "induced": counts(ind["parsed"]),
            "theta_commit": report.theta_commit,
            "coverage": round(report.coverage_fraction(), 3),
            "transitions_induced": report.n_transitions,
            "graded_decrement": report.has_graded_decrement,
            "only_induced": sorted(show(k) for k in ki - kh),
            "only_hand": sorted(show(k) for k in kh - ki),
            "identical": ki == kh and ei == eh,
        }
    return rows


def _with(spec: BSCSpec, **changes) -> BSCSpec:
    fields = dict(name=spec.name, hidden_variables=spec.hidden_variables,
                  observations=spec.observations, transitions=spec.transitions,
                  commit_conditions=spec.commit_conditions)
    fields.update(changes)
    return BSCSpec(**fields)


def _mutants(spec: BSCSpec):
    """Commitment bugs: drop a commit literal, commit blind, over-confident first update."""
    for i, cc in enumerate(spec.commit_conditions):
        for j, lit in enumerate(cc.belief_precs):
            ccs = list(spec.commit_conditions)
            ccs[i] = CommitCondition(cc.variable, cc.commit_value,
                                     cc.belief_precs[:j] + cc.belief_precs[j + 1:])
            yield ("drop-literal",
                   f"commit {cc.variable}={cc.commit_value} without "
                   f"{'k' if lit.polarity == 'pos' else 'k-not'}({lit.value})",
                   _with(spec, commit_conditions=ccs))
    for v in spec.hidden_variables:
        yield ("blind-commit", f"commit {v.name}={v.domain[0]} with no evidence",
               _with(spec, commit_conditions=list(spec.commit_conditions)
                     + [CommitCondition(v.name, v.domain[0], ())]))
    var_dom = {v.name: v.domain for v in spec.hidden_variables}
    for i, t in enumerate(spec.transitions):
        ups = [u for u in t.belief_updates if u.polarity == "pos"]
        if not ups or any(r.holds for r in t.belief_precs):
            continue                             # only first-evidence transitions
        u = ups[0]
        extra = tuple(BeliefUpdate(u.variable, o, "neg") for o in var_dom[u.variable]
                      if o != u.value)
        ts = list(spec.transitions)
        ts[i] = BSCTransition(t.observation, t.belief_precs, t.belief_updates + extra,
                              t.retractions)
        yield ("overconfident-update",
               f"first '{t.observation}' already rules out the alternatives",
               _with(spec, transitions=ts))


def exp_mutation() -> dict:
    rows, cases = {}, []
    for name in ("tiger", "channel", "mine-2x2", "sensor-2"):
        base = HAND_WRITTEN[name]()
        k0, e0 = graph(run_spec(WORK / "mutation" / name / "original", base)["parsed"])
        tally = {"TP": 0, "FP": 0, "FN": 0, "TN": 0}
        for n, (op, what, mutant) in enumerate(_mutants(base)):
            r = run_spec(WORK / "mutation" / name / f"m{n}", mutant)
            task = Task(r["sas"])
            k1, e1 = graph(r["parsed"])
            changed = (any(not task.is_landmark(k) for k in k0)
                       or any(not task.order_holds(*e) for e in e0))
            detected = bool(k0 - k1 or e0 - e1)
            tally[("T" if changed == detected else "F") + ("P" if detected else "N")] += 1
            cases.append({"domain": DISPLAY[name], "operator": op, "mutant": what,
                          "changed": changed, "detected": detected,
                          "lost_landmarks": sorted(show(k) for k in k0 - k1),
                          "lost_orderings": sorted(f"{show(a)} < {show(b)}"
                                                   for a, b in e0 - e1)})
        rows[DISPLAY[name]] = tally
    return {"per_domain": rows, "cases": cases}


def exp_scaling() -> dict:
    rows = {"sensor": [], "mine": []}
    for n in (1, 2, 4, 8, 16, 32, 64, 128):
        spec = domains.sensor_bsc_scaled(n)
        r = run_spec(WORK / "scaling" / f"sensor-{n}", spec)
        rows["sensor"].append({"n": n, "actions": len(spec.transitions)
                               + len(spec.commit_conditions) + 1,
                               **counts(r["parsed"]), "lm_time_s": r["lm_time"],
                               "wall_s": round(r["wall"], 2)})
    for k in (2, 3, 4, 5, 6, 8):
        spec = domains.mine_bsc_scaled(k, k)
        r = run_spec(WORK / "scaling" / f"mine-{k}x{k}", spec)
        disj = [lm for lm in r["parsed"]["landmarks"] if lm["kind"] == "disjunctive"]
        rows["mine"].append({"cells": k * k, "actions": len(spec.transitions)
                             + len(spec.commit_conditions) + 1,
                             **counts(r["parsed"]),
                             "largest_disjunction": max((len(lm["facts"]) for lm in disj),
                                                        default=0),
                             "lm_time_s": r["lm_time"], "wall_s": round(r["wall"], 2)})
    return rows


def _syntactic_baseline(ctrl: dict) -> set:
    """Disjunctions readable from the goal achievers alone (one backchaining step, Prop. 2)."""
    achievers = [s for s, _, _, t, _ in ctrl["edges"] if "terminal" in t]
    achievers += [s for s, _ in ctrl["commits"]]
    found = set()
    for pred in {f.split("(")[0] for s in achievers for f in s if "(" in f}:
        per = [{f for f in s if f.startswith(pred + "(")} for s in achievers]
        if all(per) and not (set().union(*per) & ctrl["init"]):
            found.add(frozenset(f"Atom {f}" for f in set().union(*per)))
    return found


def _ordering_holds(task: Task, a, b, kinds: set) -> bool:
    """Check every reported type: greedy-necessary exactly, natural as natural."""
    return all(task.gn_holds(a, b) if k == "gn" else task.order_holds(a, b) for k in kinds)


def exp_extracted() -> dict:
    """Controllers extracted from SARSOP policy graphs (faithful by construction)."""
    rows = {}
    for path in sorted((HERE / "policy_graphs").glob("*.json")):
        g = extraction.load(path)
        ctrl = extraction.controller(g)
        r = run_fd(WORK / "extracted" / path.stem, *extraction.to_pddl(ctrl, path.stem))
        task = Task(r["sas"])
        keys, edges = graph(r["parsed"])
        init_atoms = {f"Atom {f}" for f in ctrl["init"]}
        nontrivial = [k for k in keys if not k & init_atoms and not any(
            a.startswith("NegatedAtom") for a in k) and "Atom done()" not in k]
        beliefs = [k for k in nontrivial if all(a.startswith("Atom ev-") for a in k)]
        base = _syntactic_baseline(ctrl)
        commits = sorted({show(k) for k in nontrivial if any(
            a.startswith(("Atom sampled(", "Atom chose(")) for a in k)})
        levels = [k for k in beliefs if len({a.split("(")[0] for a in k}) == 1]
        var = lambda k: {a.split("(")[0] for a in k}  # noqa: E731
        cross = [(a, b) for a, b in edges if a in beliefs and b in beliefs and not var(a) & var(b)]
        types = edge_types(r["parsed"])
        ends, steps = extraction.first_hit(g, {n["id"]: 1.0 for n in g["nodes"] if n["kind"] != "inner"})
        t0 = time.perf_counter()
        sound_lms = sum(task.is_landmark(k) for k in keys)
        sound_orders = sum(_ordering_holds(task, a, b, types[(a, b)]) for a, b in edges)
        # every single fact that is a landmark, found or not (a model checker's "A F f" per fact)
        exact = {n for n in task.fact if n.startswith("Atom ") and n not in init_atoms
                 and task.is_landmark([n])}
        exhaustive_s = time.perf_counter() - t0
        rows[path.stem] = {
            "problem": g["problem"], **{k: g[k] for k in ("p_correct", "n", "k", "seed") if k in g},
            "solve_s": round(g["solve_seconds"], 1), "value_b0": round(g["value_at_b0"], 2),
            "exact_value": round(extraction.policy_value(g), 3),
            "policy_nodes": ctrl["policy_nodes"], "policy_edges": ctrl["policy_edges"],
            "controller_states": ctrl["controller_states"],
            **counts(r["parsed"]),
            "belief_landmarks": len(beliefs),
            "belief_landmarks_beyond_syntactic": sum(k not in base for k in beliefs),
            "syntactic_baseline": len(base),
            "commitment_landmarks": commits,
            "evidence_chain": sorted(show(k) for k in levels),
            "injective": ctrl["controller_states"] == ctrl["policy_nodes"],
            "sound_landmarks": sound_lms, "landmarks_total": len(keys),
            "sound_orderings": sound_orders, "orderings_total": len(edges),
            "single_fact_landmarks_exact": len(exact),
            "single_fact_landmarks_missed": sorted(n[5:] for n in exact if frozenset([n]) not in keys),
            "exhaustive_check_s": round(exhaustive_s, 3),
            "cross_variable_orderings": len(cross),
            "cross_variable_examples": sorted(f"{show(a)} < {show(b)}" for a, b in cross)[:6],
            "p_terminate": round(ends, 6),
            "expected_steps": round(steps, 3) if steps is not None else None,
            "p_end_within_100": round(extraction.p_end_within(g, 100), 4),
            "timeline": {show(k): extraction.landmark_timeline(
                g, ctrl, frozenset(a[5:] for a in k)) for k in sorted(beliefs, key=show)},
            "lm_time_s": r["lm_time"],
        }
    return rows


def _names(key) -> frozenset:
    """RHW atom names -> fact names of the exact engine ('Atom done()' -> 'done')."""
    return frozenset(a[5:-2] if a.endswith("()") else a[5:] for a in key)


def _exact_row(g: dict, ctrl: dict, rhw: dict | None = None) -> dict:
    """Exact landmarks/orderings of one controller, their classes, and RHW's recall."""
    sg = StateGraph(ctrl)
    t0 = time.perf_counter()
    lms = sg.landmarks(max_size=3)
    order = sg.orderings(lms)
    exact_s = time.perf_counter() - t0
    nat = {pair for pair, kinds in order.items() if "nat" in kinds}
    pred = lambda k: {f.split("(")[0] for f in k}  # noqa: E731
    belief = [k for k in lms if all(f.startswith("ev-") for f in k)]
    base = {_names(k) for k in _syntactic_baseline(ctrl)}
    moves = [k for k in lms if all(f.startswith("at(") for f in k)]
    commits = [k for k in lms if any(f.startswith(("sampled(", "chose(")) for f in k)]
    chosen = set(belief) | set(moves)
    cross = [(a, b) for a, b in nat if a in chosen and b in chosen and not pred(a) & pred(b)]
    show_ = lambda k: " | ".join(sorted(k))  # noqa: E731
    row = {
        "exact_landmarks": len(lms), "exact_natural": len(nat),
        "exact_gn": sum("gn" in kinds for kinds in order.values()),
        "exact_hasse_edges": len(reduction(nat)),
        "belief_landmarks": len(belief), "baseline": len([k for k in belief if k in base]),
        "belief_beyond_baseline": len([k for k in belief if k not in base]),
        "move_landmarks": len(moves), "commit_landmarks": [show_(k) for k in commits],
        "cross_variable_orderings": len(cross),
        "cross_variable_hasse": sorted(f"{show_(a)} < {show_(b)}" for a, b in reduction(set(cross))),
        "landmarks": sorted(show_(k) for k in lms), "exact_s": round(exact_s, 3),
        "truncated_groups": sorted(sg.truncated),
        "states": len(sg.states),
    }
    if rhw is not None:
        keys, edges = graph(rhw["parsed"])
        initial = sg.facts[0]
        found = {_names(k) for k in keys
                 if all(a.startswith("Atom ") for a in k) and not _names(k) & initial}
        assert all(sg.is_landmark(k) for k in found), "RHW reported a non-landmark"
        rhw_order = closure({(_names(a), _names(b)) for a, b in edges})
        row.update({
            "rhw_landmarks_found": len(found & set(lms)),
            "rhw_nonminimal": sorted(show_(k) for k in found - set(lms)),
            "rhw_missed": sorted(show_(k) for k in set(lms) - found),
            "rhw_natural_found": len(nat & rhw_order),
            "rhw_lm_ms": round(rhw["lm_time"] * 1000, 3),
        })
    return row


def exp_exact() -> dict:
    """Complete landmark graphs by search on the explicit state graph, and RHW's recall."""
    rows = {}
    for path in sorted((HERE / "policy_graphs").glob("*.json")):
        g = extraction.load(path)
        ctrl = extraction.controller(g)
        rhw = run_fd(WORK / "extracted" / path.stem, *extraction.to_pddl(ctrl, path.stem))
        rows[path.stem] = _exact_row(g, ctrl, rhw)
    return rows


BIN_VARIANTS = {"default": (0.5, 2.5, 4.5), "coarse": (1.0, 4.0), "shifted": (1.0, 3.0, 5.0),
                "fine": (0.25, 1.5, 3.0, 4.5)}


def _p_sampled(g: dict, rocks: list) -> dict:
    """Probability that a run samples each rock: hitting probability of the nodes whose
    action is sample on the rock's cell (the node after sampling merges with 'checked bad',
    so it cannot be the target)."""
    ctrl = extraction.controller(g)
    out = {}
    for r in rocks:
        at = "at(c" + next(xy for xy, rr in g["rock_at"].items() if rr == r).replace(",", "-") + ")"
        src = {n["id"]: 1.0 for n in g["nodes"] if n["kind"] == "inner" and n["action"] == extraction.RS_SAMPLE
               and at in ctrl["node_state"][n["id"]]}
        out[r] = round(extraction.first_hit(g, src)[0], 4)
    return out


def exp_bins() -> dict:
    """RockSample: do landmark counts and the rock resolution order survive other bin edges?"""
    rows = {}
    for path in sorted((HERE / "policy_graphs").glob("rocksample-*.json")):
        g = extraction.load(path)
        per = {}
        for name, bins in BIN_VARIANTS.items():
            ctrl = extraction.controller(g, bins)
            row = _exact_row(g, ctrl)
            # each rock's last belief landmark, and when it is first reached
            last = {}
            for lm in row["landmarks"]:
                facts = frozenset(lm.split(" | "))
                rock = next(iter(facts)).split("(")[0]
                if rock.startswith("ev-") and len({f.split("(")[0] for f in facts}) == 1:
                    t = extraction.landmark_timeline(g, ctrl, facts)["expected_steps"]
                    if t is not None and t > last.get(rock, (-1, ""))[0]:
                        last[rock] = (t, lm)
            per[name] = {"controller_states": ctrl["controller_states"],
                         "injective": ctrl["controller_states"] == ctrl["policy_nodes"],
                         "landmarks": row["exact_landmarks"],
                         "cross_variable_orderings": row["cross_variable_orderings"],
                         "resolution_order": [r[3:] for r, _ in sorted(last.items(), key=lambda kv: kv[1][0])]}
        ref = per["default"]["resolution_order"]
        per["p_sampled"] = _p_sampled(g, ref)               # settled rocks: by sampling vs by checks
        for k, v in per.items():
            if k != "p_sampled":
                v["same_order_as_default"] = v["resolution_order"] == ref
        rows[path.stem] = per
    return rows


def interpretable(lm: str) -> bool:
    """Single facts, belief disjunctions of one strength or one direction, and
    commitment disjunctions. Leaves out mixed-level and route disjunctions, which
    are minimal but restate the evidence chain or list alternative routes."""
    facts = lm.split(" | ")
    if len(facts) == 1:
        return True
    if all(f.startswith(("chose(", "sampled(")) for f in facts):
        return True
    if all(f.startswith("ev-") for f in facts):
        levels = [f.split("(")[1][:-1] for f in facts]
        return "unk" not in levels and (len({x[3:] for x in levels}) == 1
                                        or len({x[:3] for x in levels}) == 1)
    return False


def _graph_summary(g: dict) -> dict:
    """Exact interpretable landmarks/orderings of one policy graph, plus behaviour numbers."""
    ctrl = extraction.controller(g)
    sg = StateGraph(ctrl)
    if 0 not in sg.alive:                        # no run ends: landmarks would hold vacuously
        return {"nodes": len(g["nodes"]), "landmarks": None, "orderings": None, "terminates": False,
                "value": round(extraction.policy_value(g), 3), "p_end_within_100": 0.0,
                "actions": sorted({n["action"] for n in g["nodes"] if n["action"] not in (None, "nothing")})}
    lms = [k for k in sg.landmarks(max_size=3) if interpretable(" | ".join(sorted(k)))]
    nat = {(a, b) for (a, b), kinds in sg.orderings(lms).items() if "nat" in kinds}
    show_ = lambda k: " | ".join(sorted(k))  # noqa: E731
    ends, steps = extraction.first_hit(g, {n["id"]: 1.0 for n in g["nodes"] if n["kind"] != "inner"})
    return {"nodes": len(g["nodes"]), "terminates": True, "landmarks": sorted(show_(k) for k in lms),
            "orderings": sorted(f"{show_(a)} < {show_(b)}" for a, b in reduction(nat)),
            "value": round(extraction.policy_value(g), 3),
            "p_end_within_100": round(extraction.p_end_within(g, 100), 4),
            "actions": sorted({n["action"] for n in g["nodes"] if n["action"] not in (None, "nothing")})}


def _resolving(g: dict, sg: StateGraph | None = None) -> dict:
    """{variable: (landmark, expected steps)}: each hidden variable's belief landmark that
    the policy reaches last on average, the one the resolution order sorts by."""
    ctrl = extraction.controller(g)
    lms = [k for k in (sg or StateGraph(ctrl)).landmarks(max_size=1)
           if all(f.startswith("ev-") for f in k) and len({f.split("(")[0] for f in k}) == 1]
    last: dict = {}
    for k in lms:
        t = extraction.landmark_timeline(g, ctrl, frozenset(k))["expected_steps"]
        var = next(iter(k)).split("(")[0][3:]
        if t is not None and t > last.get(var, (None, -1.0))[1]:
            last[var] = (frozenset(k), t)
    return last


def _resolution_order(g: dict) -> list:
    """Hidden variables sorted by when the policy first reaches its last belief landmark."""
    return [v for v, _ in sorted(_resolving(g).items(), key=lambda kv: kv[1][1])]


def _pairs_agree(a: list, b: list) -> tuple:
    """(variable pairs ordered the same way, pairs ordered in both lists)."""
    common = [v for v in a if v in b]
    pairs = [(x, y) for i, x in enumerate(common) for y in common[i + 1:]]
    return sum(b.index(x) < b.index(y) for x, y in pairs), len(pairs)


def exp_pbvi() -> dict:
    """SARSOP vs PBVI (a second point-based solver) on the same models."""
    return _compare_solvers("pbvi", order=True)


def exp_qmdp() -> dict:
    """SARSOP vs QMDP policies of the same models: what changes in the landmark graph."""
    return _compare_solvers("qmdp")


def _compare_solvers(folder: str, order: bool = False) -> dict:
    rows = {}
    for path in sorted((HERE / "policy_graphs" / folder).glob("*.json")):
        q = extraction.load(path)
        if "error" in q:
            rows[path.stem] = {"error": q["error"]}
            continue
        s = extraction.load(HERE / "policy_graphs" / path.name)
        a, b = _graph_summary(s), _graph_summary(q)
        rows[path.stem] = {
            "sarsop": a, "other": b,
            "only_sarsop": sorted(set(a["landmarks"]) - set(b["landmarks"] or [])),
            "only_other": sorted(set(b["landmarks"] or []) - set(a["landmarks"])),
            "same_graph": a["landmarks"] == b["landmarks"] and a["orderings"] == b["orderings"],
            "merges": q.get("merges")}
        if order and q["problem"] == "rocksample" and b["terminates"]:
            ra, rb = _resolution_order(s), _resolution_order(q)
            agree, total = _pairs_agree(ra, rb)
            rows[path.stem].update({"order_sarsop": ra, "order_other": rb,
                                    "order_pairs_agree": agree, "order_pairs": total})
    return rows


def _abstract_reach(g: dict) -> tuple:
    """Two landmark-free references for the mutant study: the abstract states reached with
    positive probability, and those visited on every run that ends (None if no run ends)."""
    c = extraction.controller(g)
    succ: dict = {}
    for s, _, _, t, _ in c["edges"]:
        succ.setdefault(s, set()).add(t)
    ends = {c["node_state"][n["id"]] for n in g["nodes"] if n["kind"] != "inner"}

    def reach(removed=None):
        if c["init"] == removed:
            return set()
        seen, todo = {c["init"]}, [c["init"]]
        while todo:
            for t in succ.get(todo.pop(), ()):
                if t != removed and t not in seen:
                    seen.add(t)
                    todo.append(t)
        return seen

    support = reach()
    sure = frozenset(s for s in support if not reach(s) & ends) if support & ends else None
    return frozenset(support), sure


def exp_mutants() -> dict:
    """Single-action mutants: does the landmark graph change when behaviour changes?"""
    rows = {}
    folder = HERE / "policy_graphs" / "mutants"
    for base_path in sorted(folder.glob("*-base.json")):
        name = base_path.stem[:-5]
        base = _graph_summary(extraction.load(base_path))
        base_reach = _abstract_reach(extraction.load(base_path))
        per = []
        for path in sorted(folder.glob(f"{name}-m*.json")):
            m = extraction.load(path)
            if "error" in m:
                per.append({"mutant": path.stem, "error": m["error"], **m.get("mutation", {})})
                continue
            x = _graph_summary(m)
            p_term, _ = extraction.first_hit(m, {n["id"]: 1.0 for n in m["nodes"] if n["kind"] != "inner"})
            lm_changed = x["terminates"] and (x["landmarks"] != base["landmarks"]
                                              or x["orderings"] != base["orderings"])
            category = ("lm" if lm_changed else "end" if p_term < 1 - 1e-9
                        else "cost" if abs(x["value"] - base["value"]) > 1e-6 else "same")
            per.append({"mutant": path.stem, **m.get("mutation", {}), "category": category,
                        "p_terminate": round(p_term, 6),
                        "graph_changed": x["nodes"] != base["nodes"] or x["actions"] != base["actions"]
                                         or x["value"] != base["value"],
                        "value_change": round(x["value"] - base["value"], 3),
                        "terminates": x["terminates"],
                        "landmarks_lost": sorted(set(base["landmarks"]) - set(x["landmarks"] or [])),
                        "landmarks_gained": sorted(set(x["landmarks"] or []) - set(base["landmarks"])),
                        "orderings_changed": x["orderings"] != base["orderings"],
                        "p_end_within_100": x["p_end_within_100"],
                        "support_changed": _abstract_reach(m)[0] != base_reach[0],
                        "sure_states_changed": _abstract_reach(m)[1] != base_reach[1]})
        cats = [m.get("category", "error") for m in per]
        rows[name] = {"base": base, "mutants": per,
                      "summary": {c: cats.count(c) for c in ("lm", "end", "cost", "same", "error")},
                      "support_changed": sum(bool(m.get("support_changed")) for m in per),
                      "sure_states_changed": sum(bool(m.get("sure_states_changed")) for m in per),
                      "lm_and_some_runs_never_end": sum(m.get("category") == "lm" and m["p_terminate"] < 1 - 1e-9
                                                        for m in per)}
    return rows


def exp_kept() -> dict:
    """Table 1: exact landmarks in the kept classes, ordering-diagram edges, cross-variable
    orderings, RHW's share of the kept landmarks, termination, and timings."""
    exact = json.loads((RESULTS / "exact.json").read_text())
    rows = {}
    for path in sorted((HERE / "policy_graphs").glob("*.json")):
        g = extraction.load(path)
        ctrl = extraction.controller(g)
        sg = StateGraph(ctrl)
        t0 = time.perf_counter()
        lms = [k for k in sg.landmarks() if interpretable(" | ".join(sorted(k)))]
        nat = {pair for pair, kinds in sg.orderings(lms).items() if "nat" in kinds}
        seconds = time.perf_counter() - t0
        pred = lambda k: {f.split("(")[0] for f in k}  # noqa: E731
        choice = [k for k in lms if all(f.startswith(("ev-", "at(")) for f in k)]
        cross = {(a, b) for a, b in nat if a in choice and b in choice and not pred(a) & pred(b)}
        missed = set(exact[path.stem]["rhw_missed"])
        p_term, steps = extraction.first_hit(g, {n["id"]: 1.0 for n in g["nodes"] if n["kind"] != "inner"})
        rows[path.stem] = {"landmarks": len(lms), "rhw": sum(" | ".join(sorted(k)) not in missed for k in lms),
                           "diagram_edges": len(reduction(nat)), "natural": len(nat),
                           "cross_variable": len(cross), "p_terminate": round(p_term, 6),
                           "p_end_within_100": round(extraction.p_end_within(g, 100), 4),
                           "exact_kept_s": round(seconds, 3), "exact_all_s": exact[path.stem]["exact_s"],
                           "rhw_ms": exact[path.stem]["rhw_lm_ms"]}
    return rows


def _relaxed_landmark(ctrl: dict, facts: frozenset) -> bool:
    """Is a fact set a landmark of the delete relaxation of the compiled task? It is iff
    the goal is unreachable, ignoring deletes, without the actions that add one of its
    facts (none of them holds initially). Actions as in extraction.to_pddl: one per edge
    (adds the target's new facts and any commitment, or done for a terminal target), one
    per commitment (adds chose(a)), and finish actions (chose(a) -> done)."""
    actions = []
    for s, a, _, t, extra in ctrl["edges"]:
        actions.append((s, ({"done"} if "terminal" in t else set(t - s)) | set(extra)))
    for s, a in ctrl["commits"]:
        chose = f"chose({extraction._san(a)})"
        actions += [(s, {chose}), (frozenset({chose}), {"done"})]
    reached, changed = set(ctrl["init"]), True
    while changed:
        changed = False
        for pre, add in actions:
            if not add & facts and pre <= reached and not add <= reached:
                reached |= add
                changed = True
    return "done" not in reached


def exp_rhw_misses() -> dict:
    """Are RHW's misses in the kept classes inherent to the delete relaxation? For each
    kept-class landmark that RHW misses (exact.json), test whether it is a landmark of
    the delete relaxation. If not, every method that reasons only about the delete
    relaxation must miss it."""
    exact = json.loads((RESULTS / "exact.json").read_text())
    rows, tally = {}, {"missed": 0, "relaxation_landmark": 0}
    for path in sorted((HERE / "policy_graphs").glob("*.json")):
        missed = [m for m in exact[path.stem]["rhw_missed"] if interpretable(m)]
        if not missed:
            continue
        ctrl = extraction.controller(extraction.load(path))
        verdict = {m: _relaxed_landmark(ctrl, frozenset(m.split(" | "))) for m in missed}
        rows[path.stem] = verdict
        tally["missed"] += len(verdict)
        tally["relaxation_landmark"] += sum(verdict.values())
    rows["summary"] = tally
    return rows


def exp_exact_crosscheck(max_cells: int = 2) -> dict:
    """Cross-check the exact search (StateGraph on the controller) against a second,
    independent implementation: ground_truth.Task, which searches the SAS+ task that
    Fast Downward's translator wrote for the RHW runs (work/extracted/<policy>). Every
    candidate of the searched classes is tested by both: single facts, every set of
    levels of one variable, every set of commitments, and sets of up to `max_cells`
    cells; and every ordered pair of exact landmarks, for natural and greedy-necessary
    orderings. Reports every disagreement."""
    out, total = {}, {"candidates": 0, "landmark_disagree": 0, "pairs": 0, "ordering_disagree": 0, "pruned": 0}
    for path in sorted((HERE / "policy_graphs").glob("*.json")):
        sas = WORK / "extracted" / path.stem / "output.sas"
        if not sas.exists():
            continue
        ctrl = extraction.controller(extraction.load(path))
        sg, task = StateGraph(ctrl), Task(sas)
        initial = sg.facts[0]
        facts = sorted(f for f in sg.holds if f not in initial)
        groups: dict = {}
        for f in facts:
            groups.setdefault(f.split("(")[0] if "(" in f else f, []).append(f)
        cands = [frozenset([f]) for f in facts]
        for pred, group in groups.items():
            top = len(group) if pred.startswith(("ev-", "kn-", "chose")) else min(max_cells, len(group))
            for size in range(2, top + 1):
                cands += [frozenset(c) for c in combinations(group, size)]
        atom = lambda k: {f"Atom {f}" if "(" in f else f"Atom {f}()" for f in k}  # noqa: E731  (done -> Atom done())
        bad, pruned = [], 0
        for k in cands:
            if not task.facts(atom(k)):
                pruned += 1                     # the translator dropped every fact: cannot compare
                continue
            if sg.is_landmark(k) != task.is_landmark(atom(k)):
                bad.append(" | ".join(sorted(k)))
        lms = [k for k in sg.landmarks(max_size=max_cells + 1) if interpretable(" | ".join(sorted(k)))]
        bad_ord, pairs = [], 0
        for a in lms:
            for b in lms:
                if a == b:
                    continue
                pairs += 1
                if (sg.natural(a, b) != task.order_holds(atom(a), atom(b))
                        or sg.greedy_necessary(a, b) != task.gn_holds(atom(a), atom(b))):
                    bad_ord.append(f"{' | '.join(sorted(a))} < {' | '.join(sorted(b))}")
        out[path.stem] = {"candidates": len(cands) - pruned, "pruned": pruned, "landmark_disagree": bad,
                          "pairs": pairs, "ordering_disagree": bad_ord}
        total["candidates"] += len(cands) - pruned
        total["pruned"] += pruned
        total["landmark_disagree"] += len(bad)
        total["pairs"] += pairs
        total["ordering_disagree"] += len(bad_ord)
        print(path.stem, out[path.stem]["candidates"], len(bad), pairs, len(bad_ord), flush=True)  # progress
    out["summary"] = total
    return out


def exp_large() -> dict:
    """Larger RockSample models (policy_graphs/large): the cost follows the policy graph,
    not the state space."""
    rows = {}
    for path in sorted((HERE / "policy_graphs" / "large").glob("*.json")):
        g = extraction.load(path)
        if "error" in g:
            rows[path.stem] = {"error": g["error"]}
            continue
        ctrl = extraction.controller(g)
        sg = StateGraph(ctrl)
        t0 = time.perf_counter()
        lms = [k for k in sg.landmarks() if interpretable(" | ".join(sorted(k)))]
        nat = {pair for pair, kinds in sg.orderings(lms).items() if "nat" in kinds}
        seconds = time.perf_counter() - t0
        pred = lambda k: {f.split("(")[0] for f in k}  # noqa: E731
        choice = [k for k in lms if all(f.startswith(("ev-", "at(")) for f in k)]
        cross = {(a, b) for a, b in nat if a in choice and b in choice and not pred(a) & pred(b)}
        rhw = run_fd(WORK / "large" / path.stem, *extraction.to_pddl(ctrl, path.stem))
        keys, _ = graph(rhw["parsed"])
        found = {_names(k) for k in keys if all(a.startswith("Atom ") for a in k)}
        p_term, steps = extraction.first_hit(g, {n["id"]: 1.0 for n in g["nodes"] if n["kind"] != "inner"})
        rows[path.stem] = {
            "states": len(g["states"]), "solve_s": round(g["solve_seconds"], 1),
            "policy_nodes": ctrl["policy_nodes"], "controller_states": ctrl["controller_states"],
            "merges": g.get("merges"), "value_b0": round(g["value_at_b0"], 3),
            "exact_value": round(extraction.policy_value(g), 3),
            "p_terminate": round(p_term, 6), "expected_steps": None if steps is None else round(steps, 2),
            "landmarks": len(lms), "rhw": sum(k in found for k in lms),
            "diagram_edges": len(reduction(nat)), "cross_variable": len(cross),
            "resolution_order": _resolution_order(g), "truncated_groups": sorted(sg.truncated),
            "exact_kept_s": round(seconds, 3), "rhw_ms": round(rhw["lm_time"] * 1000, 3),
            "rhw_wall_s": round(rhw["wall"], 2)}
    return rows


def exp_variants() -> dict:
    """Same model, other SARSOP settings (discount 0.90/0.99 for solving, 10 s/30 s time
    limits): policies with nearly the same value (under the paper's discount 0.95) but
    different landmark graphs."""
    rows = {}
    for base in sorted((HERE / "policy_graphs").glob("rocksample-[45]-*.json")):
        pols = {"base": base} | {p.stem.split("-")[-1]: p for p in
                                 sorted((HERE / "policy_graphs" / "variants").glob(base.stem + "-*.json"))}
        info = {}
        for name, path in pols.items():
            g = extraction.load(path)
            if "error" in g:
                continue
            summ = _graph_summary(g)
            info[name] = {"value": summ["value"], "terminates": summ["terminates"],
                          "landmarks": summ["landmarks"], "orderings": summ["orderings"],
                          "order": _resolution_order(g) if summ["terminates"] else None,
                          "nodes": summ["nodes"], "lossy": (g.get("merges") or {}).get("lossy")}
        pairs = []
        names = sorted(info)
        for i, a in enumerate(names):
            for b in names[i + 1:]:
                va, vb = info[a]["value"], info[b]["value"]
                if not (info[a]["terminates"] and info[b]["terminates"]):
                    continue
                pairs.append({"a": a, "b": b, "value_gap_pct": round(100 * abs(va - vb) / max(abs(va), abs(vb)), 2),
                              "same_landmarks": info[a]["landmarks"] == info[b]["landmarks"],
                              "same_orderings": info[a]["orderings"] == info[b]["orderings"],
                              "same_order": info[a]["order"] == info[b]["order"],
                              "only_a": sorted(set(info[a]["landmarks"]) - set(info[b]["landmarks"])),
                              "only_b": sorted(set(info[b]["landmarks"]) - set(info[a]["landmarks"]))})
        rows[base.stem] = {"policies": info, "pairs": pairs}
    return rows


def _order_facts(g: dict) -> dict:
    """What backs a policy's resolution order: the natural orderings between the
    variables' resolving landmarks, and the facts a per-fact reachability check reports."""
    ctrl = extraction.controller(g)
    sg = StateGraph(ctrl)
    if 0 not in sg.alive:
        return {"terminates": False}
    res = _resolving(g, sg)
    terminal = {next(iter(k)).split("(")[0][len("Atom ev-"):]: frozenset(f[5:] for f in k)
                for k in _syntactic_baseline(ctrl) if next(iter(k)).startswith("Atom ev-")}
    backed = sorted([v, w] for v in res for w in res if v != w and sg.natural(res[v][0], res[w][0]))
    lms = sg.landmarks(max_size=3)
    return {"terminates": True,
            "order": [v for v, _ in sorted(res.items(), key=lambda kv: kv[1][1])],
            "resolving": {v: " | ".join(sorted(k)) for v, (k, _) in res.items()},
            "resolving_is_terminal": sorted(v for v, (k, _) in res.items() if terminal.get(v) == k),
            "backed": backed,
            "single_facts": sorted(next(iter(k)) for k in lms if len(k) == 1),
            "landmarks": sorted(" | ".join(sorted(k)) for k in lms if interpretable(" | ".join(sorted(k)))),
            "value": round(extraction.policy_value(g), 3), "nodes": len(g["nodes"])}


def exp_order_support() -> dict:
    """Which differences in resolution order are landmark orderings. For the RQ4 policy
    pairs and the RQ3 graphs: a pair's order difference is ordering-backed when the
    natural orderings between the resolving landmarks differ (one policy resolves V before
    W on every run that ends and the other does not), and expected-time only otherwise.
    Also: pairs whose per-fact almost-sure facts agree but whose landmark graphs differ."""
    out = {"maps": {}, "graphs": {}}
    for base in sorted((HERE / "policy_graphs").glob("rocksample-[45]-*.json")):
        paths = [base] + sorted((HERE / "policy_graphs" / "variants").glob(base.stem + "-*.json"))
        info, seen = {}, {}
        for p in paths:
            g = extraction.load(p)
            if "error" in g:
                continue
            name = "base" if p == base else p.stem.split("-")[-1]
            key = (tuple((n["belief"], n["action"], n["kind"]) for n in g["nodes"]),
                   tuple((e["from"], e["obs"], e["to"]) for e in g["edges"]))
            if key in seen:                       # the same belief graph found twice
                info[seen[key]]["same_as"].append(name)
                continue
            seen[key] = name
            info[name] = _order_facts(g) | {"same_as": []}
        live = {n: x for n, x in info.items() if x["terminates"]}
        pairs = []
        for a, b in combinations(sorted(live), 2):
            x, y = live[a], live[b]
            bx, by = {tuple(p) for p in x["backed"]}, {tuple(p) for p in y["backed"]}
            pairs.append({"a": a, "b": b,
                          "value_gap_pct": round(100 * abs(x["value"] - y["value"])
                                                 / max(abs(x["value"]), abs(y["value"])), 2),
                          "order_differs": x["order"] != y["order"],
                          "backed_differs": bx != by,
                          "reversed": sorted(p for p in bx if p[::-1] in by),
                          "only_a": sorted(bx - by), "only_b": sorted(by - bx),
                          "same_single_facts": x["single_facts"] == y["single_facts"],
                          "same_landmarks": x["landmarks"] == y["landmarks"]})
        shared = set.intersection(*({tuple(p) for p in x["backed"]} for x in live.values()))
        out["maps"][base.stem] = {"policies": info, "pairs": pairs, "shared_backed": sorted(shared)}
    for name in ("rocksample-4-4-s1", "rocksample-7-8-s1"):
        out["graphs"][name] = _order_facts(extraction.load(HERE / "policy_graphs" / f"{name}.json"))
    for p in sorted((HERE / "policy_graphs" / "large").glob("rocksample-11-11*.json")):
        out["graphs"][p.stem] = _order_facts(extraction.load(p))
    near = [p for m in out["maps"].values() for p in m["pairs"] if p["value_gap_pct"] < 1]
    far = [p for m in out["maps"].values() for p in m["pairs"] if p["value_gap_pct"] >= 1]
    tally = lambda ps: {"pairs": len(ps),  # noqa: E731
                        "order_differs": sum(p["order_differs"] for p in ps),
                        "backed_differs": sum(p["backed_differs"] for p in ps),
                        "order_differs_backed": sum(p["order_differs"] and p["backed_differs"] for p in ps),
                        "order_differs_time_only": sum(p["order_differs"] and not p["backed_differs"] for p in ps),
                        "backed_differs_same_order": sum(p["backed_differs"] and not p["order_differs"] for p in ps),
                        "reversed": sum(bool(p["reversed"]) for p in ps),
                        "same_single_facts_other_landmarks": sum(p["same_single_facts"] and not p["same_landmarks"] for p in ps),
                        "same_landmarks_backed_differs": sum(p["same_landmarks"] and p["backed_differs"] for p in ps)}
    out["summary"] = {"within_1pct": tally(near), "beyond_1pct": tally(far)}
    return out


def _rock_marginals(g: dict, node: dict) -> dict:
    """P(rock good) per rock at a RockSample node."""
    marg = {f"rock{j + 1}": 0.0 for j in range(g["k"])}
    for i, p in extraction._belief(node).items():
        if g["states"][i] != "terminal":
            for j, c in enumerate(g["states"][i].split("|")[1]):
                marg[f"rock{j + 1}"] += p if c == "1" else 0.0
    return marg


def _outcomes(g: dict) -> dict:
    """What a run of a RockSample policy ends with: per rock, the distribution of its
    evidence level when the robot exits, and the expected numbers of bad rocks sampled
    and of good rocks left behind (from the beliefs, so exact for an exact graph)."""
    ctrl = extraction.controller(g)
    nodes = {n["id"]: n for n in g["nodes"]}
    terminal = {n["id"] for n in g["nodes"] if n["kind"] == "terminal"}
    exits = {e["from"] for e in g["edges"] if e["to"] in terminal}
    reach = {i: extraction.first_hit(g, {i: 1.0})[0] for i in exits}
    level_at_exit: dict = {}
    good_left = 0.0
    for i, p in reach.items():
        marg = _rock_marginals(g, nodes[i])
        good_left += p * sum(marg.values())
        for f in ctrl["node_state"][i]:
            if f.startswith("ev-"):
                var, lv = f[3:-1].split("(")
                level_at_exit.setdefault(var, {}).setdefault(lv, 0.0)
                level_at_exit[var][lv] += p
    # expected bad samples: every visit to a sampling node, weighted by P(bad) there
    ids, ix, P = extraction._chain(g)
    start = np.zeros(len(ids))
    start[0] = 1.0
    free = [k for k, i in enumerate(ids) if i not in terminal]
    N = np.linalg.inv(np.eye(len(free)) - P[np.ix_(free, free)])   # expected visits
    visits = {ids[free[c]]: N[0, c] for c in range(len(free))}
    bad_samples = 0.0
    for i, v in visits.items():
        n = nodes[i]
        if n["action"] == extraction.RS_SAMPLE:
            cell = next(f for f in ctrl["node_state"][i] if f.startswith("at("))[4:-1]
            if cell in g["rock_at"]:
                bad_samples += v * (1 - _rock_marginals(g, n)[g["rock_at"][cell]])
    return {"p_exit": round(sum(reach.values()), 6),
            "level_at_exit": {v: {lv: round(p, 4) for lv, p in sorted(d.items())}
                              for v, d in sorted(level_at_exit.items())},
            "good_rocks_left": round(good_left, 4), "bad_samples": round(bad_samples, 4),
            "steps": round(extraction.first_hit(g, dict.fromkeys(terminal, 1.0))[1], 3)}


def exp_sensor_change(name: str = "rocksample-4-4-s1") -> dict:
    """A maintenance scenario: the RockSample sensor's half-efficiency distance changes
    from 20 to 10 or 40 and the policy is solved again (policy_graphs/sensor/). For each
    policy: its landmark graph, what backs its rock order, and the outcomes behind each
    difference."""
    paths = {"e20": HERE / "policy_graphs" / f"{name}.json"} | {
        p.stem.split("-")[-1]: p for p in sorted((HERE / "policy_graphs" / "sensor").glob(f"{name}-e*.json"))
        if not p.stem.endswith("alphas")}
    out = {}
    for key, p in paths.items():
        g = extraction.load(p)
        facts = _order_facts(g)
        summ = _graph_summary(g)
        out[key] = facts | {"orderings": summ["orderings"], "outcomes": _outcomes(g),
                            "merges": g.get("merges"), "value_at_b0": g.get("value_at_b0")}
    return out


def _p_before(g: dict, ctrl: dict, first: frozenset, second: frozenset) -> float:
    """P(the policy reaches `first` strictly before `second` | the run ends)."""
    nodes = [i for i, s in ctrl["node_state"].items() if s & (first | second)]
    p_term = extraction.first_hit(g, {n["id"]: 1.0 for n in g["nodes"] if n["kind"] != "inner"})[0]
    p = extraction.first_hit(g, {i: float(bool(ctrl["node_state"][i] & first)
                                          and not ctrl["node_state"][i] & second) for i in nodes})[0]
    return p / p_term if p_term > 0 else 0.0


def _reorders(g: dict, ctrl: dict, first: frozenset, second: frozenset) -> dict | None:
    """Fixed witness: P(`first` strictly first | the run ends) and P(`second` strictly first
    | the run ends) on this policy, if it reaches `second` strictly first on some ending runs
    (else a share of `first` below 1 means only runs that reach neither or both at once)."""
    v, w = _p_before(g, ctrl, first, second), _p_before(g, ctrl, second, first)
    return {"v_first": round(v, 4), "w_first": round(w, 4)} if v < 1 - 1e-9 and w > 1e-9 else None


def _terminal_levels(ctrl: dict) -> dict:
    """{variable: its terminal landmark as a set of facts}."""
    return {next(iter(k))[len("Atom ev-"):].split("(")[0]: frozenset(f[5:] for f in k)
            for k in _syntactic_baseline(ctrl) if next(iter(k)).startswith("Atom ev-")}


def exp_difference_outcomes() -> dict:
    """What the landmark differences of RQ4 cost. For each pair of distinct RockSample
    graphs within 1% (as in order_support) and each mutant whose landmark graph changes:
    the kind of each difference (rock order, route cells, evidence at the stop, other
    evidence levels, termination), the probability mass behind it (the share of ending
    runs on which the second policy breaks the first one's ordering, or misses its
    landmark), and the expected outcomes of both (exit evidence, bad samples, good rocks
    left, steps; for mutants the value and the termination probability). Fixed witness: for
    each ordering only one policy guarantees, the shares of the other's ending runs that reach
    the first policy's own resolving facts strictly in that order and strictly in the other
    order; a pair where the other order has positive share for some ordering reorders the same
    evidence events (order_differs_same_events, both shares stored), else the other policy
    only resolves a rock at another evidence level."""
    out = {"pairs": [], "mutants": []}
    support = json.loads((RESULTS / "order_support.json").read_text())
    for base in sorted((HERE / "policy_graphs").glob("rocksample-[45]-*.json")):
        info = support["maps"][base.stem]
        graphs = {n: extraction.load(base if n == "base" else
                                     HERE / "policy_graphs" / "variants" / f"{base.stem}-{n}.json")
                  for n, x in info["policies"].items() if x["terminates"]}
        ctrls = {n: extraction.controller(g) for n, g in graphs.items()}
        res = {n: {v: frozenset(f.split(" | ")) for v, f in info["policies"][n]["resolving"].items()}
               for n in graphs}
        outc = {n: _outcomes(g) for n, g in graphs.items()}
        for p in info["pairs"]:
            if p["value_gap_pct"] >= 1:
                continue
            a, b = p["a"], p["b"]
            la, lb = set(info["policies"][a]["landmarks"]), set(info["policies"][b]["landmarks"])
            ta, tb = _terminal_levels(ctrls[a]), _terminal_levels(ctrls[b])
            mass, same_events, same_res = {}, {}, []
            for x, y, only in ((a, b, p["only_a"]), (b, a, p["only_b"])):
                for v, w in only:                 # x resolves v before w on every run; y does not
                    mass[f"{y}: {v} before {w}"] = round(_p_before(graphs[y], ctrls[y], res[y][v], res[y][w]), 4)
                    # fixed witness: x's own resolving facts in y; y reorders the same evidence
                    # events if it reaches w's strictly first on some ending runs
                    if (fw := _reorders(graphs[y], ctrls[y], res[x][v], res[x][w])):
                        same_events[f"{y}: {v} before {w}"] = fw
                    if res[a][v] == res[b][v] and res[a][w] == res[b][w]:
                        same_res.append(f"{x}: {v} before {w}")
            for x, y, lost in ((a, b, la - lb), (b, a, lb - la)):
                for lm in sorted(lost):
                    if lm.startswith("at("):      # a cell the other policy may skip
                        facts = frozenset(lm.split(" | "))
                        mass[f"{y}: {lm}"] = round(extraction.landmark_timeline(
                            graphs[y], ctrls[y], facts)["p_reach"], 4)
            diff = la ^ lb
            kinds = sorted(({"order"} if p["backed_differs"] else set())
                           | ({"route"} if any(d.startswith("at(") for d in diff) else set())
                           | ({"stop evidence"} if ta != tb else set())
                           | ({"other evidence"} if any(d.startswith("ev-") for d in diff) and ta == tb else set()))
            if not kinds:
                continue
            oa, ob = outc[a], outc[b]
            out["pairs"].append({
                "map": base.stem, "a": a, "b": b, "value_gap_pct": p["value_gap_pct"], "kinds": kinds,
                "mass": mass, "order_differs": p["order_differs"], "reversed": p["reversed"],
                "order_differs_same_events": same_events, "same_resolving_facts": same_res,
                "good_left": [oa["good_rocks_left"], ob["good_rocks_left"]],
                "bad_samples": [oa["bad_samples"], ob["bad_samples"]],
                "steps": [oa["steps"], ob["steps"]],
                "exit_levels_differ": oa["level_at_exit"] != ob["level_at_exit"]})
    for name, row in json.loads((RESULTS / "mutants.json").read_text()).items():
        base_value = row["base"]["value"]
        for m in row["mutants"]:
            if m.get("category") != "lm":
                continue
            g = extraction.load(HERE / "policy_graphs" / "mutants" / f"{m['mutant']}.json")
            ctrl = extraction.controller(g)
            p_term = m["p_terminate"]
            ends = {n["id"]: 1.0 for n in g["nodes"] if n["kind"] != "inner"}
            miss = {}
            for lm in m["landmarks_lost"]:        # share of ending runs that end before it
                facts = frozenset(lm.split(" | "))
                hit = {i: 0.0 for i, s in ctrl["node_state"].items() if s & facts}
                miss[lm] = round(extraction.first_hit(g, ends | hit)[0] / p_term, 4) if p_term > 0 else None
            weakened = any(v and v > 1e-9 for v in miss.values())
            kind = ("weaker" if weakened else "orderings only" if not m["landmarks_lost"] and not m["landmarks_gained"]
                    else "stronger")             # lost landmarks still hold: a stronger one replaced them
            out["mutants"].append({"mutant": m["mutant"], "kind": kind, "value_change": m["value_change"],
                                   "value_change_pct": round(100 * m["value_change"] / abs(base_value), 2)
                                   if base_value else None,
                                   "p_terminate": p_term, "lost_missed_by": miss,
                                   "gained": m["landmarks_gained"]})
    pairs, muts = out["pairs"], out["mutants"]
    od = [p for p in pairs if p["order_differs"]]
    names = lambda key: [f"{p['map']}: {p['a']} vs {p['b']}" for p in od if p[key]]  # noqa: E731
    out["summary"] = {
        "pairs": len(pairs),
        "order_differs": {"pairs": len(od), "same_events": names("order_differs_same_events"),
                          "reversed": names("reversed"), "same_resolving_facts": names("same_resolving_facts")},
        "by_kind": {k: sum(k in p["kinds"] for p in pairs)
                    for k in ("order", "route", "stop evidence", "other evidence")},
        "exit_levels_differ": sum(p["exit_levels_differ"] for p in pairs),
        "order_mass": sorted(v for p in pairs for k, v in p["mass"].items() if "before" in k),
        "mutants": len(muts),
        "mutants_value_change_over_1pct": sum(abs(x["value_change_pct"] or 0) > 1 for x in muts),
        "mutants_runs_missing_a_lost_landmark": sorted(max(x["lost_missed_by"].values(), default=0) for x in muts)}
    return out


def exp_monitor() -> dict:
    """Runtime monitoring: flag a run when a landmark of the nominal policy is not yet
    reached later than in 99% of nominal runs. Thresholds come from half of the nominal
    runs; false alarms are measured on the other half."""
    rows = {}
    folder = HERE / "monitor"
    for seed in sorted({p.stem.split("-")[1] for p in folder.glob("rs44-*.jsonl")}):
        g = extraction.load(HERE / "policy_graphs" / f"rocksample-4-4-{seed}.json")
        ctrl = extraction.controller(g)
        lms = [k for k in StateGraph(ctrl).landmarks(max_size=1)
               if interpretable(" | ".join(sorted(k))) and all(f.startswith(("ev-", "at(")) for f in k)]

        def runs(eff):
            out = []
            for line in (folder / f"rs44-{seed}-eff{eff}.jsonl").read_text().splitlines():
                e = json.loads(line)
                facts = [extraction.abstract(g, {int(i): float(x) for i, x in
                                                 (t.split(":") for t in st["b"].split())})
                         for st in e["steps"]]
                first = {k: next((t for t, f in enumerate(facts) if f & k), None) for k in lms}
                out.append({"first": first, "len": len(facts), "ended": e["ended"], "ret": e["return"]})
            return out

        nominal = runs(20)
        calib, test = nominal[::2], nominal[1::2]
        q99 = lambda xs: sorted(xs)[min(len(xs) - 1, int(0.99 * len(xs)))]  # noqa: E731
        tau = {k: q99([r["first"][k] if r["first"][k] is not None else r["len"] for r in calib]) for k in lms}
        tau_len = q99([r["len"] for r in calib])

        def flags(r):
            lm = [max(tau[k] + 1, 0) for k in lms if (r["first"][k] if r["first"][k] is not None else 10**9) > tau[k]]
            lm_t = min(lm) if lm else None                    # step at which a landmark is overdue
            first_lm = min((k for k in lms if (r["first"][k] if r["first"][k] is not None else 10**9) > tau[k]),
                           key=lambda k: tau[k], default=None)
            len_t = tau_len + 1 if r["len"] > tau_len else None
            return lm_t, len_t, first_lm

        per = {}
        for eff, data in (("20 (held-out)", test), *((e, runs(e)) for e in (10, 5, 2))):
            fl = [flags(r) for r in data]
            hit = [f for f in fl if f[0] is not None]
            per[str(eff)] = {
                "runs": len(data), "mean_return": round(sum(r["ret"] for r in data) / len(data), 3),
                "ended": sum(r["ended"] for r in data),
                "flagged_by_landmarks": len(hit),
                "flagged_by_length": sum(f[1] is not None for f in fl),
                "median_flag_step": sorted(f[0] for f in hit)[len(hit) // 2] if hit else None,
                "median_length_flag_step": tau_len + 1,
                "landmark_flagged_first_by_count": dict(sorted(
                    __import__("collections").Counter(" | ".join(sorted(f[2])) for f in hit).items(),
                    key=lambda kv: -kv[1])[:5])}
        rows[seed] = {"landmarks": len(lms), "tau_len": tau_len, "worlds": per}
    return rows


def _confidence_before_acting(g: dict, var: str, tol: float = 1e-4) -> float | None:
    """Largest c such that every run that ends first believes `var` or its negation
    with probability >= c ("knows" it in the knowledge view with eps = 1 - c).
    Bisection on eps; a K-or-Knot landmark only gets easier as eps grows."""
    def known(eps):
        sg = StateGraph(extraction.controller(extraction.knowledge_graph(g, eps), eps=eps))
        return 0 in sg.alive and sg.is_landmark([f"kn-{var}(K)", f"kn-{var}(Knot)"])
    lo, hi = 0.0, 0.5                             # eps; at 0.5 every belief is "known"
    if not known(hi - 1e-9):
        return None
    while hi - lo > tol:
        mid = (lo + hi) / 2
        lo, hi = (lo, mid) if known(mid) else (mid, hi)
    return round(1 - hi, 4)


def exp_knowledge() -> dict:
    """Knowledge view (eps = 0.05) landmarks, and the confidence each policy always
    reaches about each hidden variable before the episode ends. The view reads what the
    policy knows about the hidden state it started in: a step that sets a variable (a
    RockSample sample) keeps that variable's knowledge (extraction.knowledge_graph).
    The task is also written to PDDL and given to RHW, as on the evidence levels."""
    rows = {}
    for path in sorted((HERE / "policy_graphs").glob("*.json")):
        g0 = extraction.load(path)
        g = extraction.knowledge_graph(g0, 0.05)
        ctrl = extraction.controller(g, eps=0.05)
        sg = StateGraph(ctrl)
        if 0 not in sg.alive:
            rows[path.stem] = {"terminates": False}
            continue
        lms = [k for k in sg.landmarks(max_size=1)
               if all(f.startswith(("kn-", "chose", "at(")) for f in k) and not any(f.endswith("(U)") for f in k)]
        nat = {pair for pair, kinds in sg.orderings(lms).items() if "nat" in kinds}
        show_ = lambda k: " | ".join(sorted(k))  # noqa: E731
        conf = {v: _confidence_before_acting(g0, v) for v in extraction.hidden_vars(g0)}
        # RHW on the PDDL of this task (FD lowercases names; kn-V(U) holds initially)
        r = run_fd(WORK / "knowledge" / path.stem, *extraction.to_pddl(ctrl, path.stem))
        keys, _ = graph(r["parsed"])
        rhw = {" | ".join(sorted(a[5:].replace("()", "") for a in k)).lower() for k in keys
               if not any(a.startswith("NegatedAtom") for a in k)}
        kn = [show_(k) for k in lms if all(f.startswith("kn-") for f in k)]
        rows[path.stem] = {"landmarks": sorted(show_(k) for k in lms),
                           "set_steps": len(g.get("set_steps", {})), "unfolded_nodes": len(g["nodes"]),
                           "policy_nodes": len(g0["nodes"]),
                           "knowledge_landmarks": len(kn),
                           "knowledge_disjunctions": sum(" | " in x for x in kn),
                           "rhw_found_knowledge": sum(x.lower() in rhw for x in kn),
                           "orderings": sorted(f"{show_(a)} < {show_(b)}" for a, b in reduction(nat)),
                           "confidence_before_acting": conf,
                           "min_confidence": min((c for c in conf.values() if c is not None), default=None)}
    return rows


def exp_sampling() -> dict:
    """R1: landmarks from N sampled runs vs the exact graph (single facts and
    same-predicate pairs). True landmarks always survive; we count the
    non-landmarks that survive by chance, and compare with the exact survival
    probability (1 - q)^N, q = P(a run that ends avoids F)."""
    import random as _random
    from policy_landmarks import sampling
    sizes, reps = (5, 10, 20, 50, 100, 300), 10
    rows = {}
    paths = sorted((HERE / "policy_graphs").glob("*.json")) + [HERE / "policy_graphs" / "large" / "tag.json"]
    for path in paths:
        g = extraction.load(path)
        ctrl = extraction.controller(g)
        sg = StateGraph(ctrl)
        if 0 not in sg.alive:
            continue
        exact = set(sg.landmarks(max_size=2, complete=()))
        initial = sg.facts[0]
        p_term = extraction.first_hit(g, {n["id"]: 1.0 for n in g["nodes"] if n["kind"] != "inner"})[0]
        rng = _random.Random(1)
        per = {}
        worst = {}
        for n_runs in sizes:
            fp, exact_hits = [], 0
            for _ in range(reps):
                runs = []
                while len(runs) < n_runs:
                    r = sampling.run_facts(g, ctrl, rng)
                    if r is not None:
                        runs.append(r)
                emp = sampling.empirical_landmarks(runs, initial)
                false = emp - exact
                fp.append(len(false))
                exact_hits += emp == exact
                for f in false:
                    worst[f] = worst.get(f, 0) + 1
            per[str(n_runs)] = {"mean_false": round(sum(fp) / reps, 2), "max_false": max(fp),
                                "share_exact": exact_hits / reps}
        # survival bound for the most persistent false landmarks
        top = sorted(worst.items(), key=lambda kv: -kv[1])[:3]
        bound = []
        for key, count in top:
            avoid = sampling.avoid_probability(g, ctrl, key)
            q = None if avoid is None else avoid / p_term
            bound.append({"landmark": " | ".join(sorted(key)), "times_survived": count,
                          "q_avoid": None if q is None else round(q, 6),
                          "runs_for_1pct": None if not q or q >= 1 else
                          __import__("math").ceil(__import__("math").log(0.01) / __import__("math").log(1 - q))})
        rows[path.stem] = {"exact_landmarks": len(exact), "p_terminate": round(p_term, 4),
                           "by_runs": per, "most_persistent_false": bound}
    return rows


def _kept_symbolic(ctrl: dict) -> set:
    """Kept-class landmarks of a controller, ignoring the cell-identity facts cx-V(i)."""
    return {" | ".join(sorted(k)) for k in StateGraph(ctrl).landmarks()
            if not any(f.startswith("cx-") for f in k) and interpretable(" | ".join(sorted(k)))}


def exp_symbolic() -> dict:
    """R3: landmarks from the alpha-vectors alone (no belief enumeration), refined by
    halving cells, compared with the exact landmarks of the enumerated policy graph.
    Sound means every symbolic landmark is a landmark of the exact graph."""
    from policy_landmarks import symbolic as sy
    rows = {}
    for f in sorted((HERE / "policy_graphs" / "alphas").glob("*.alphas.json")):
        name = f.name.replace(".alphas.json", "")
        g = extraction.load(HERE / "policy_graphs" / f"{name}.json")
        if g["problem"] == "probe":
            continue                                         # see exp_symbolic_categorical
        model = sy.Model(g, json.loads(f.read_text()))
        exact_ctrl = extraction.controller(g)
        exact_sg = StateGraph(exact_ctrl)
        exact = _kept_symbolic(exact_ctrl)
        levels = []
        for h in range(5 if model.u else 3):
            grid = sy.unit_grid(model, h) if model.u else sy.bin_grid(model, h)
            t0 = time.perf_counter()
            ctrl = sy.abstract_controller(model, grid)
            found = _kept_symbolic(ctrl)
            levels.append({"halvings": h, "abstract_states": ctrl["abstract_states"],
                           "mixed_states": ctrl["mixed_states"], "found": len(found),
                           "sound": all(exact_sg.is_landmark(lm.split(" | ")) for lm in found),
                           "equal": found == exact, "seconds": round(time.perf_counter() - t0, 2)})
            if found == exact:
                break
        rows[name] = {"policy_nodes": len(g["nodes"]), "exact_landmarks": len(exact),
                      "alphas": len(model.A), "refinement": levels}
    return rows


def exp_symbolic_categorical() -> dict:
    """R3 on one categorical variable (Channel, Mine): coordinates are log-weights, so a
    cell fixes the net hits on each value. Facts here mean net evidence, not the exact
    graph's marginal levels, so we compare what both can state exactly: which values
    the policy may commit to, and whether committing is a landmark."""
    from policy_landmarks import symbolic as sy
    rows = {}
    for name in ("channel-3-0.85", "mine-4-0.85", "mine-9-0.85"):
        f = HERE / "policy_graphs" / "alphas" / f"{name}.alphas.json"
        g = extraction.load(HERE / "policy_graphs" / f"{name}.json")
        model = sy.Model(g, json.loads(f.read_text()))
        exact = StateGraph(extraction.controller(g))
        exact_commit = sorted(" | ".join(sorted(k)) for k in exact.landmarks()
                              if any(x.startswith("chose") for x in k))
        t0 = time.perf_counter()
        try:
            # lattice model: exact at lattice points inside the window, tails summarize the rest
            ctrl = sy.abstract_controller(model, sy.unit_grid(model, 0, levels=6), max_states=200_000,
                                          points=True)
        except RuntimeError as e:
            rows[name] = {"error": str(e), "seconds": round(time.perf_counter() - t0, 1)}
            continue
        sg = StateGraph(ctrl)
        ends = 0 in sg.alive
        commit = (sorted(" | ".join(sorted(k)) for k in sg.landmarks(max_size=1, complete=("chose",))
                         if any(x.startswith("chose") for x in k)) if ends else None)
        rows[name] = {"abstract_states": ctrl["abstract_states"], "mixed_states": ctrl["mixed_states"],
                      "commit_actions": sorted({a for _, a in ctrl["commits"]}),
                      "commit_landmarks": commit, "exact_commit_landmarks": exact_commit,
                      "graph_lossy_merges": (g.get("merges") or {}).get("lossy"),
                      "seconds": round(time.perf_counter() - t0, 1)}
    return rows


def exp_cegar(names=("rocksample-4-4-s5", "rocksample-4-4-s3", "rocksample-4-4-s1"),
              context: str = "coarse", folder: str = "alphas") -> dict:
    """R3c: verify every candidate belief landmark (single levels and kept-class pairs
    per rock) with counterexample-guided refinement, and compare with the exact graph.
    context="any" starts the other variables unconstrained (rule count linear in rocks)."""
    from policy_landmarks import cegar, symbolic as sy
    levels = ["neg3", "neg2", "neg1", "unk", "pos1", "pos2", "pos3"]     # bin grid cells 0..6
    pairs = [("neg2", "neg3"), ("pos2", "pos3"), ("neg1", "pos1"), ("neg2", "pos2"), ("neg3", "pos3")]
    rows = {}
    for name in names:
        g = extraction.load(HERE / "policy_graphs" / folder / f"{name}.json")
        m = sy.Model(g, json.loads((HERE / "policy_graphs" / folder / f"{name}.alphas.json").read_text()))
        grid, edges = sy.bin_grid(m, 0), (-4.5, 4.5)
        span = dict(zip(levels, zip(grid.edges[0], grid.edges[0][1:])))   # before any split
        positions = [(i, j) for i in range(1, m.n + 1) for j in range(1, m.n + 1)]
        exact = StateGraph(extraction.controller(g))
        t0 = time.perf_counter()
        rules = cegar.initial_rules(m, grid, positions, edges, context)
        n0 = len(rules)
        results = []
        for v, var in enumerate(m.vars):
            cands = [(lv,) for lv in levels if lv != "unk"] + pairs
            for cand in cands:
                facts = [f"ev-{var}({lv})" for lv in cand]
                truth = exact.is_landmark(facts)
                t = time.perf_counter()
                res = cegar.verify(m, grid, rules, {v: [span[lv] for lv in cand]}, WORK / f"cegar-{context}" / name,
                                   edges, max_iter=400)
                results.append({"candidate": " | ".join(facts), "exact": truth, "proven": res["landmark"],
                                "certified_counterexample": res.get("certified"), "reason": res.get("reason"),
                                "iterations": res["iterations"], "seconds": round(time.perf_counter() - t, 1)})
        proven = [r for r in results if r["proven"]]
        rows[name] = {"candidates": len(results), "exact_landmarks": sum(r["exact"] for r in results),
                      "proven": len(proven), "unsound": sum(not r["exact"] for r in proven),
                      "recall": f"{sum(r['exact'] for r in proven)}/{sum(r['exact'] for r in results)}",
                      "undecided": sum(r["proven"] is None for r in results),
                      "refuted_certified": sum(bool(r["certified_counterexample"]) for r in results),
                      "refuted_uncertified": sum(r["proven"] is False and not r["certified_counterexample"]
                                                 for r in results),
                      "context": context, "rules_initial": n0, "rules_final": len(rules),
                      "cells_final": [len(e) - 1 for e in grid.edges],
                      "seconds": round(time.perf_counter() - t0, 1), "results": results}
    return rows


def exp_cegar_region(names=("rocksample-4-4-s5", "rocksample-4-4-s3", "rocksample-4-4-s1"),
                     regions=((0.0, 0.0), (-0.5, 0.5), (-2.5, 2.5)), samples: int = 50,
                     folder: str = "alphas", time_limit: float | None = None, relative: bool = False,
                     search: str = "lazy_greedy([ff()])", recheck: bool = False, prover: str = "rules",
                     test_first: bool = True) -> dict:
    """search: the planner's search (blind search measures what the FF heuristic adds);
    recheck: confirm each proof by a blind search of the same final task ("rechecked").
    prover: "rules" (cegar.verify, a rule table shared by the candidates) or "lazy"
    (cegar.lazy_verify: box tests per visited state, cached per model, a grid per test);
    test_first=False skips the lazy prover's test of the region's centre and corners.
    With relative=True, levels are taken relative to the prior (cegar.RelativeModel:
    evidence starts at 0 for every prior, the prior is a fixed coordinate picked from the
    region); ground truth and witnesses are then checked with prior-shifted ranges.
    Prior-robust landmarks: CEGAR proves a candidate for every product prior whose
    per-rock log-odds lie in the region (a point = one prior). Ground truth: exact belief
    graphs built from the alpha vectors at the centre, the corners of the region (where
    random samples rarely land) and `samples` random priors; a proof refuted by any of them
    would be unsound. Certified refutations carry a witness prior, checked on its own
    graph; "relative_holds_at_witness" says whether the candidate holds there when levels
    are taken relative to the prior, i.e. whether only the absolute binning (bin skipping)
    refutes it. "minimal" marks proofs not implied by a proven single level."""
    import itertools
    import random
    from policy_landmarks import cegar, symbolic as sy
    levels = ["neg3", "neg2", "neg1", "unk", "pos1", "pos2", "pos3"]     # bin grid cells 0..6
    pairs = [("neg2", "neg3"), ("pos2", "pos3"), ("neg1", "pos1"), ("neg2", "pos2"), ("neg3", "pos3")]
    rows = {}
    for name in names:
        g = extraction.load(HERE / "policy_graphs" / folder / f"{name}.json")
        m = sy.Model(g, json.loads((HERE / "policy_graphs" / folder / f"{name}.alphas.json").read_text()))
        k = len(m.vars)
        pm = cegar.RelativeModel(m) if relative else m          # the model the prover sees
        cache = cegar.BoxCache(pm) if prover == "lazy" else None
        for lo, hi in regions:
            grid, edges = sy.bin_grid(m, 0), (-4.5, 4.5)
            if relative:                                          # prior cell [lo, hi] holds hi
                grid = sy.Grid(grid.edges + [[-sy.INF, lo, math.nextafter(hi, sy.INF), sy.INF] for _ in range(k)])
            shift = (lambda pr, v, rr: [(a + pr[v], b + pr[v]) for a, b in rr]) if relative else (lambda pr, v, rr: rr)
            span = dict(zip(levels, zip(grid.edges[0], grid.edges[0][1:])))   # before any split
            positions = ([(i, j) for i in range(1, m.n + 1) for j in range(1, m.n + 1)]
                         if m.start() is not None else [None])
            rng = random.Random(0)
            corners = [list(c) for c in itertools.product((lo, hi), repeat=k)] if lo < hi else []
            priors = [[(lo + hi) / 2] * k] + corners + (
                [[rng.uniform(lo, hi) for _ in range(k)] for _ in range(samples)] if lo < hi else [])
            graphs = [cegar.exact_graph(m, pr) for pr in priors]
            t0 = time.perf_counter()
            rules = cegar.initial_rules(pm, grid, positions, edges, "any") if prover == "rules" else []
            tests0 = cache.tests if cache else 0
            n_rules0 = len(rules)
            region = ({**{v: (0.0, 0.0) for v in range(k)}, **{k + v: (lo, hi) for v in range(k)}}
                      if relative else {v: (lo, hi) for v in range(k)})
            results = []
            for v, var in enumerate(m.vars):
                for cand in [(lv,) for lv in levels if lv != "unk"] + pairs:
                    ranges = [span[lv] for lv in cand]
                    holds = [cegar.exact_landmark(st, su, v, shift(pr, v, ranges)) for (st, su), pr in zip(graphs, priors)]
                    if prover == "rules":
                        res = cegar.verify(pm, grid, rules, {v: ranges}, WORK / "cegar-region" / name, edges,
                                           max_iter=400, region=region, time_limit=time_limit,
                                           search=search, recheck=recheck)
                    else:
                        res = cegar.lazy_verify(pm, grid, {v: ranges}, WORK / "cegar-region" / name, edges,
                                                region=region, max_iter=400, time_limit=time_limit,
                                                search=search, recheck=recheck, cache=cache,
                                                test_priors=None if test_first else ())
                    w = res.get("witness")
                    if w is not None and relative:
                        w = w[k:]                                 # the prior; evidence starts at 0
                    wg = cegar.exact_graph(m, w) if w is not None else None
                    results.append({"candidate": " | ".join(f"ev-{var}({lv})" for lv in cand),
                                    "var": v, "levels": list(cand),
                                    "proven": res["landmark"], "certified": res.get("certified"),
                                    "witness": w, "reason": res.get("reason"), "iterations": res["iterations"],
                                    "rechecked": res.get("rechecked"), "tested": res.get("tested"),
                                    "box_tests": res.get("box_tests"), "visited": res.get("visited"),
                                    "cells_final": res.get("cells_final"),
                                    "holds_at_centre": holds[0], "holds_at_all_samples": all(holds),
                                    "holds_at_corners": all(holds[1:1 + len(corners)]),
                                    "witness_confirmed": None if w is None else not cegar.exact_landmark(
                                        *wg, v, shift(w, v, ranges)),
                                    "relative_holds_at_witness": None if w is None or relative else cegar.exact_landmark(
                                        *wg, v, [(a + w[v], b + w[v]) for a, b in ranges])})
            proven_single = {(r["var"], r["levels"][0]) for r in results if r["proven"] is True and len(r["levels"]) == 1}
            for r in results:
                r["minimal"] = r["proven"] is True and (
                    len(r["levels"]) == 1 or not any((r["var"], lv) in proven_single for lv in r["levels"]))
            rows[f"{name} [{lo}, {hi}]" + (" rel" if relative else "")] = {
                "candidates": len(results), "priors_sampled": len(priors),
                "proven": sum(r["proven"] is True for r in results),
                "unsound": sum(r["proven"] is True and not r["holds_at_all_samples"] for r in results),
                "refuted_certified": sum(bool(r["certified"]) for r in results),
                "witness_confirmed": sum(bool(r["witness_confirmed"]) for r in results),
                "undecided": sum(r["proven"] is None for r in results),
                "hold_at_all_samples": sum(r["holds_at_all_samples"] for r in results),
                "hold_at_centre": sum(r["holds_at_centre"] for r in results),
                "proven_minimal": sum(r["minimal"] for r in results),
                "refuted_bin_skipping": sum(bool(r["certified"]) and bool(r["relative_holds_at_witness"]) for r in results),
                "corners": len(corners), "search": search, "prover": prover, "test_first": test_first,
                "box_tests": cache.tests - tests0 if cache else None,
                "proofs_rechecked": sum(r["rechecked"] is True for r in results),
                "rules_initial": n_rules0 if prover == "rules" else None,
                "rules_final": len(rules) if prover == "rules" else None,
                "cells_final": [len(e) - 1 for e in grid.edges] if prover == "rules" else
                [max(r["cells_final"][u] for r in results) for u in range(len(grid.edges))],
                "seconds": round(time.perf_counter() - t0, 1), "results": results}
    return rows


def exp_region_validation(samples: int = 10_000, bisections: int = 300, seed: int = 2027) -> dict:
    """Check every RQ5 region proof at priors the prover never ran. For each region of
    the lazy result files: `samples` uniform random priors (a new seed, so none is the
    prover's centre or corner) and boundary priors: for up to `bisections` pairs of random
    priors whose candidate verdicts differ, bisect the segment between them 50 times and
    keep both ends, which lie within ~1e-15 of a prior where some candidate flips. A proof
    that fails at any of these priors is unsound. Also counts refuted candidates that hold
    at all of them (refutations that this sampling would miss)."""
    import random
    from policy_landmarks import cegar, symbolic as sy
    levels = ["neg3", "neg2", "neg1", "unk", "pos1", "pos2", "pos3"]
    out = {}
    for fname, relative in (("cegar_region_small_lazy.json", False), ("cegar_region_lazy.json", False),
                            ("cegar_region_rel_small_lazy.json", True), ("cegar_region_rel_lazy.json", True)):
        for key, row in json.loads((RESULTS / fname).read_text()).items():
            name, lo, hi = re.match(r"(\S+) \[(\S+), (\S+)\]", key).groups()
            lo, hi = float(lo), float(hi)
            if lo == hi:
                continue                          # one prior, checked exactly by the prover's run
            g = extraction.load(HERE / "policy_graphs" / "alphas" / f"{name}.json")
            m = sy.Model(g, json.loads((HERE / "policy_graphs" / "alphas" / f"{name}.alphas.json").read_text()))
            k = len(m.vars)
            span = dict(zip(levels, zip(sy.bin_grid(m, 0).edges[0], sy.bin_grid(m, 0).edges[0][1:])))
            cands = [(r["var"], [span[lv] for lv in r["levels"]]) for r in row["results"]]

            def verdicts(pr):
                st, su = cegar.exact_graph(m, pr)
                return tuple(cegar.exact_landmark(st, su, v, [(a + pr[v], b + pr[v]) for a, b in rr]
                                                  if relative else rr) for v, rr in cands)
            rng = random.Random(seed)
            priors = [[rng.uniform(lo, hi) for _ in range(k)] for _ in range(samples)]
            seen = [verdicts(pr) for pr in priors]
            boundary, tried = [], 0
            idx = list(range(samples))
            rng.shuffle(idx)
            for i, j in zip(idx[::2], idx[1::2]):
                if tried >= bisections:
                    break
                if seen[i] == seen[j]:
                    continue
                tried += 1
                a, b, va = priors[i], priors[j], seen[i]
                for _ in range(50):
                    mid = [(x + y) / 2 for x, y in zip(a, b)]
                    if verdicts(mid) == va:
                        a = mid
                    else:
                        b = mid
                for pr in (a, b):
                    boundary.append(pr)
                    seen.append(verdicts(pr))
            holds_all = [all(s[c] for s in seen) for c in range(len(cands))]
            proven = [c for c, r in enumerate(row["results"]) if r["proven"] is True]
            refuted = [c for c, r in enumerate(row["results"]) if r["certified"]]
            out[key + (" rel" if relative and not key.endswith("rel") else "")] = {
                "relative": relative, "proofs": len(proven), "random_priors": samples,
                "boundary_priors": len(boundary), "bisected_pairs": tried,
                "proofs_failing": [row["results"][c]["candidate"] for c in proven if not holds_all[c]],
                "refuted_holding_everywhere": sum(holds_all[c] for c in refuted)}
    rows = list(out.values())
    out["summary"] = {"regions": len(rows), "proofs": sum(r["proofs"] for r in rows),
                      "priors": sum(r["random_priors"] + r["boundary_priors"] for r in rows),
                      "proofs_failing": sum(len(r["proofs_failing"]) for r in rows),
                      "refuted_holding_everywhere": sum(r["refuted_holding_everywhere"] for r in rows)}
    return out


def exp_region_recheck(time_limit: float = 600.0, only: str | None = None) -> dict:
    """Recheck every RQ5 proof (lazy result files) without the prover's rule builder:
    rerun the prover on the proven candidate to get its final grid of cells, then rebuild
    the abstraction on that grid with region_check.check_proof (interval corner tests,
    own successor cells) and search it for a terminating path that avoids the candidate.
    `only`: a substring of the result keys, to run a subset."""
    from policy_landmarks import cegar, region_check, symbolic as sy
    levels = ["neg3", "neg2", "neg1", "unk", "pos1", "pos2", "pos3"]
    files = (("cegar_region_small_lazy.json", "alphas", False), ("cegar_region_lazy.json", "alphas", False),
             ("cegar_region_rel_small_lazy.json", "alphas", True), ("cegar_region_rel_lazy.json", "alphas", True),
             ("cegar_region_rs57_lazy.json", "mid", False))
    out, caches, models = {}, {}, {}
    for fname, folder, relative in files:
        for key, row in json.loads((RESULTS / fname).read_text()).items():
            if only and only not in key:
                continue
            name, lo, hi = re.match(r"(\S+) \[(\S+), (\S+)\]", key).groups()
            lo, hi = float(lo), float(hi)
            if name not in models:
                g = extraction.load(HERE / "policy_graphs" / folder / f"{name}.json")
                models[name] = sy.Model(g, json.loads((HERE / "policy_graphs" / folder / f"{name}.alphas.json").read_text()))
            m = models[name]
            k = len(m.vars)
            pm = cegar.RelativeModel(m) if relative else m
            cache = caches.setdefault((name, relative), cegar.BoxCache(pm))
            grid0, edges = sy.bin_grid(m, 0), (-4.5, 4.5)
            span = dict(zip(levels, zip(grid0.edges[0], grid0.edges[0][1:])))
            if relative:
                grid0 = sy.Grid(grid0.edges + [[-sy.INF, lo, math.nextafter(hi, sy.INF), sy.INF] for _ in range(k)])
            region = ({**{v: (0.0, 0.0) for v in range(k)}, **{k + v: (lo, hi) for v in range(k)}}
                      if relative else {v: (lo, hi) for v in range(k)})
            for r in row["results"]:
                if r["proven"] is not True:
                    continue
                ranges = [span[lv] for lv in r["levels"]]
                t0 = time.perf_counter()
                res = cegar.lazy_verify(pm, sy.Grid([list(e) for e in grid0.edges]), {r["var"]: ranges},
                                        WORK / "recheck" / name, edges, region=region, max_iter=400,
                                        time_limit=time_limit, cache=cache)
                t1 = time.perf_counter()
                check = (region_check.check_proof(m, m.A, m.states, res["grid"], (r["var"], ranges), region, relative)
                         if res["landmark"] is True else {"confirmed": None, "reason": "not reproved"})
                out.setdefault(key + (" rel" if relative and not key.endswith("rel") else ""), []).append({
                    "candidate": r["candidate"], "reproved": res["landmark"] is True,
                    "same_cells": res["cells_final"] == r["cells_final"], "cells_final": res["cells_final"],
                    "confirmed": check["confirmed"], "check_states": check.get("states"),
                    "reason": check.get("reason"), "prove_s": round(t1 - t0, 2),
                    "check_s": round(time.perf_counter() - t1, 2)})
                x = out[key + (" rel" if relative and not key.endswith("rel") else "")][-1]
                print(key, x["candidate"], x["reproved"], x["confirmed"], x["check_s"], flush=True)  # progress
    rows = [x for v in out.values() for x in v]
    out["summary"] = {"proofs": len(rows), "reproved": sum(x["reproved"] for x in rows),
                      "confirmed": sum(x["confirmed"] is True for x in rows),
                      "not_confirmed": [x["candidate"] for x in rows if x["confirmed"] is not True],
                      "check_seconds": round(sum(x["check_s"] for x in rows), 1)}
    return out


def exp_mine_sim(episodes: int = 2000, max_steps: int = 1000, seed: int = 7) -> dict:
    """Mine-3x3: simulate the exported alpha-vectors (whose belief graph equals the released
    one: same nodes and edges) with exact Bayes updates, and list the commit actions the
    alpha-vector set can choose at all."""
    import random
    import numpy as np
    base = HERE / "policy_graphs" / "alphas"
    g = json.loads((base / "mine-9-0.85.json").read_text())
    al = json.loads((base / "mine-9-0.85.alphas.json").read_text())
    released = json.loads((HERE / "policy_graphs" / "mine-9-0.85.json").read_text())
    A, acts, states = np.array(al["alphas"]), al["actions"], al["states"]
    cells = [s for s in states if s != "done"]
    q, gamma = g["p_correct"], 0.95
    rng = random.Random(seed)
    rets, ended, commits, sure_probe = [], 0, {}, 0
    for _ in range(episodes):
        mine = rng.choice(cells)
        b = np.array([1.0 / len(cells) if s != "done" else 0.0 for s in states])
        ret, disc, done = 0.0, 1.0, False
        for _ in range(max_steps):
            a = acts[int((A @ b).argmax())]
            kind, c = a.split("-")
            if kind == "commit":
                ret += disc * (20.0 if c == mine else -20.0)
                commits[c] = commits.get(c, 0) + 1
                done = True
                break
            ret -= disc
            disc *= gamma
            hit = rng.random() < (q if mine == c else 1 - q)
            like = np.array([0.0 if s == "done" else (q if s == c else 1 - q) if hit else
                             (1 - q if s == c else q) for s in states])
            b = b * like
            b /= b.sum()
        else:
            sure_probe += float(b.max()) > 0.9999
        ended += done
        rets.append(ret)
    r = np.array(rets)
    return {"same_graph_as_released": g["nodes"] == released["nodes"] and g["edges"] == released["edges"],
            "alpha_vectors": len(A), "commit_actions_in_alpha_set": sorted({a for a in acts if a.startswith("commit")}),
            "episodes": episodes, "mean_return": round(float(r.mean()), 3),
            "se": round(float(r.std() / np.sqrt(episodes)), 3), "end_within_max_steps": ended / episodes,
            "commits": commits, "unended_believing_above_0.9999": sure_probe / episodes}


def exp_graph_stats() -> dict:
    """Per-graph exactness and cost facts (review items REV-22, REV-11, B6, G5), from files
    already on disk: injectivity under the abstraction; the lossy merges the exporter logged
    (null: exported before merges were logged); the largest probability mass missing from
    an inner node's out-edges (observations skipped below 1e-12 plus float rounding); the
    skipped observations of positive probability as the exporter records them (count, total
    and largest probability; null: exported before they were recorded, which includes every
    archived graph); the belief-graph enumeration time of the
    timing re-solves (policy_graphs/timing/), flagged by whether the re-solve gave the
    released graph; and Table 1's landmark extraction times (kept.json, exact.json, large.json)."""
    pg = HERE / "policy_graphs"
    kept, exact, large = (json.loads((RESULTS / f"{n}.json").read_text()) for n in ("kept", "exact", "large"))
    enum = {}
    for log, name in {"rs55": "rocksample-5-5-s1", "rs78": "rocksample-7-8-s1", "rs88": "large/rocksample-8-8-s1",
                      "rs1111": "large/rocksample-11-11-s1", "tag": "large/tag"}.items():
        t, r = extraction.load(pg / "timing" / f"{Path(name).name}.json"), extraction.load(pg / f"{name}.json")
        enum[name] = {"seconds": float(re.search(r"enumerate=([\d.]+)s", (pg / "timing" / f"{log}.log").read_text())[1]),
                      "nodes": len(t["nodes"]), "same_graph": (t["nodes"], t["edges"]) == (r["nodes"], r["edges"])}
    groups = ("", "large", "variants", "sensor", "qmdp", "pbvi", "mutants")
    rows = {}
    for group in groups:
        for path in sorted((pg / group).glob("*.json")):
            g = extraction.load(path)
            if "error" in g or path.name.endswith(".alphas.json"):
                continue
            name = f"{group}/{path.stem}" if group else path.stem
            ctrl = extraction.controller(g)
            out: dict = {}
            for e in g["edges"]:
                out.setdefault(e["from"], []).append(e["p"])
            deficit = max((abs(1 - math.fsum(out.get(n["id"], []))) for n in g["nodes"] if n["kind"] == "inner"),
                          default=0.0)
            merges = g.get("merges") or {}
            times = kept.get(path.stem, {}) if not group else large.get(path.stem, {}) if group == "large" else {}
            rows[name] = {
                "nodes": ctrl["policy_nodes"], "abstract_states": ctrl["controller_states"],
                "injective": ctrl["controller_states"] == ctrl["policy_nodes"],
                "lossy_merges": merges.get("lossy"), "lossy_self_loops": merges.get("lossy_self_loops"),
                "max_merge_diff": merges.get("max_diff"),
                "out_mass_deficit": float(f"{deficit:.2g}"),
                "skipped_observations": g.get("skipped"),
                "enumeration": enum.get(name),
                "extraction_kept_s": times.get("exact_kept_s"),
                "extraction_all_s": None if group else exact[path.stem]["exact_s"],
                "rhw_ms": times.get("rhw_ms")}
    summary = {}
    for group in groups:
        rs = {k: v for k, v in rows.items() if (k.split("/")[0] if "/" in k else "") == group}
        summary[group or "main"] = {
            "graphs": len(rs), "not_injective": sorted(k for k, v in rs.items() if not v["injective"]),
            "lossy_merges_logged": sum(v["lossy_merges"] or 0 for v in rs.values()),
            "merges_not_logged": sorted(k for k, v in rs.items() if v["lossy_merges"] is None),
            "max_out_mass_deficit": max(v["out_mass_deficit"] for v in rs.values())}
    return {"summary": summary, "graphs": rows}


def _exporter_model(g: dict):
    """trans(s, a) -> [(s', p)] and obs(a, s') -> {o: p} over the indices of g["states"], for
    the actions inner nodes take, as pomdp/extract_policy_graph.jl defines them (RockSample:
    RockSample.jl; Tiger, Sensor and Channel/Mine inner nodes only listen, read or probe)."""
    S, pr, pc = g["states"], g["problem"], g.get("p_correct")
    ix = {s: i for i, s in enumerate(S)}
    if pr in ("tiger", "sensor", "probe"):
        def obs(a, sp):
            yes, no, true = (("left", "right", S[sp] == "left") if pr == "tiger" else
                             (f"{a[-1]}-agree", f"{a[-1]}-disagree", f"{a[-1]}-ok" in S[sp]) if pr == "sensor"
                             else (f"hit-{a[6:]}", f"miss-{a[6:]}", S[sp] == a[6:]))
            return {yes: pc if true else 1 - pc, no: 1 - pc if true else pc}
        return (lambda s, a: [(s, 1.0)]), obs
    if pr == "rocksample":
        n, eff = g["n"], g.get("efficiency", 20.0)
        rock = {int(r[4:]): tuple(map(int, xy.split("-"))) for xy, r in g["rock_at"].items()}
        at = {xy: r for r, xy in rock.items()}

        def parse(s):
            xy, bits = S[s].split("|")
            return tuple(map(int, xy.split(","))), bits

        def trans(s, a):                          # 1 samples, 2-5 move N E S W, 6+ check a rock
            (x, y), bits = parse(s)
            if a == "1" and (x, y) in at:
                bits = bits[:at[x, y] - 1] + "0" + bits[at[x, y]:]
            dx, dy = {"2": (0, 1), "3": (1, 0), "4": (0, -1), "5": (-1, 0)}.get(a, (0, 0))
            if x + dx > n:                        # exit to the east
                return [(ix["terminal"], 1.0)]
            return [(ix[f"{max(x + dx, 1)},{min(max(y + dy, 1), n)}|{bits}"], 1.0)]

        def obs(a, sp):
            if int(a) <= 5 or S[sp] == "terminal":
                return {"3": 1.0}
            r = int(a) - 5
            (x, y), bits = parse(sp)
            e = 0.5 * (1 + math.exp(-math.hypot(x - rock[r][0], y - rock[r][1]) * math.log(2) / eff))
            return {"1": e, "2": 1 - e} if bits[r - 1] == "1" else {"1": 1 - e, "2": e}
        return trans, obs
    assert pr == "tag", pr
    cells = {(x, y) for y in (1, 2) for x in range(1, 11)} | {(x, y) for y in (3, 4, 5) for x in (6, 7, 8)}
    dirs = {"north": (0, 1), "south": (0, -1), "east": (1, 0), "west": (-1, 0)}
    move = lambda c, d: (c[0] + d[0], c[1] + d[1]) if (c[0] + d[0], c[1] + d[1]) in cells else c  # noqa: E731
    dist = lambda u, v: abs(u[0] - v[0]) + abs(u[1] - v[1])                                    # noqa: E731

    def parse(s):
        r, o = S[s].split("|")
        return tuple(map(int, r.split(","))), tuple(map(int, o.split(",")))

    def trans(s, a):                              # the opponent moves away w.p. 0.8, else stays
        r, o = parse(s)
        if a == "tag" and r == o:
            return [(ix["terminal"], 1.0)]
        r2 = r if a == "tag" else move(r, dirs[a])
        away = list(dict.fromkeys(move(o, d) for d in dirs.values() if dist(move(o, d), r) > dist(o, r)))
        moves = [(m, 0.8 / len(away)) for m in away] + [(o, 0.2)] if away else [(o, 1.0)]
        return [(ix[f"{r2[0]},{r2[1]}|{m[0]},{m[1]}"], p) for m, p in moves]

    def obs(a, sp):
        if S[sp] == "terminal":
            return {"(0, 0, 0)": 1.0}
        r, o = parse(sp)
        return {f"({r[0]}, {r[1]}, {int(r == o)})": 1.0}
    return trans, obs


def _skip_scan(g: dict) -> dict:
    """One graph of exp_skip_check: each inner node's belief is recomputed in float64 along
    the edge that created its node (from b0, uniform over its support in every model) and its
    action replayed through the exporter's model. An observation is possible if some state of
    the stored belief's support (the exporter's b > 0) gives it positive probability; a
    possible observation with no out-edge was skipped (the exporter drops those below 1e-12)."""
    trans, obs = _exporter_model(g)
    out: dict = {}
    for e in g["edges"]:
        out.setdefault(e["from"], {})[e["obs"]] = e
    root = extraction._belief(g["nodes"][0])
    rep = {g["nodes"][0]["id"]: dict.fromkeys(root, 1 / len(root))}
    r = {"inner_nodes": 0, "skipped": 0, "skipped_max_p": 0.0, "impossible_edges": 0,
         "max_edge_p_diff": 0.0, "min_edge_p": 1.0}
    for node in g["nodes"]:                       # in BFS order: creating edges come first
        if node["kind"] != "inner":
            continue
        r["inner_nodes"] += 1
        stored, a = extraction._belief(node), node["action"]
        b = rep.get(node["id"], stored)
        post, possible = {}, set()
        for s in stored:
            if g["states"][s] in ("terminal", "done"):           # as the exporter's obs_prob
                continue
            for sp, t in trans(s, a):
                for o, q in obs(a, sp).items():
                    if t * q > 0:
                        possible.add(o)
                        m = post.setdefault(o, {})
                        m[sp] = m.get(sp, 0.0) + b.get(s, 0.0) * t * q
        p = {o: math.fsum(m.values()) for o, m in post.items()}
        edges = out.get(node["id"], {})
        for o, e in edges.items():
            r["impossible_edges"] += o not in possible
            r["max_edge_p_diff"] = max(r["max_edge_p_diff"], abs(e["p"] - p.get(o, 0.0)))
            r["min_edge_p"] = min(r["min_edge_p"], e["p"])
            if e["to"] not in rep and p.get(o):
                rep[e["to"]] = {s: v / p[o] for s, v in post[o].items()}
        for o in possible - edges.keys():
            r["skipped"] += 1
            r["skipped_max_p"] = max(r["skipped_max_p"], p.get(o, 0.0))
    return r


def exp_skip_check() -> dict:
    """Skipped observations in the archived graphs (_skip_scan). Per set and in total: inner
    nodes, skipped observations (with the graphs that have one and the largest recomputed
    probability among them), edges on impossible observations, the largest |stored -
    recomputed| edge probability, and the smallest edge probability (with its graph)."""
    sets = {}
    for group in ("", "large", "variants", "sensor", "qmdp", "pbvi", "mutants", "mid"):
        scans = {}
        for path in sorted((HERE / "policy_graphs" / group).glob("*.json")):
            g = extraction.load(path)
            if "error" not in g and not path.name.endswith(".alphas.json"):
                scans[f"{group}/{path.stem}" if group else path.stem] = _skip_scan(g)
        sets[group or "main"] = scans
    rows = {}
    for name, scans in [("total", {k: v for x in sets.values() for k, v in x.items()}), *sets.items()]:
        low = min(scans, key=lambda k: scans[k]["min_edge_p"])
        rows[name] = {"graphs": len(scans),
                      **{k: sum(x[k] for x in scans.values()) for k in ("inner_nodes", "skipped", "impossible_edges")},
                      "graphs_with_skipped": sorted(k for k, x in scans.items() if x["skipped"]),
                      **{k: max(x[k] for x in scans.values()) for k in ("skipped_max_p", "max_edge_p_diff")},
                      "min_edge_p": scans[low]["min_edge_p"], "min_edge_p_graph": low}
    return {"total": rows.pop("total"), "sets": rows}


EXPERIMENTS = {"main": exp_main, "exactness": exp_exactness, "ablation": exp_ablation,
               "induced": exp_induced, "mutation": exp_mutation, "scaling": exp_scaling,
               "extracted": exp_extracted, "exact": exp_exact, "bins": exp_bins,
               "qmdp": exp_qmdp, "pbvi": exp_pbvi, "mutants": exp_mutants, "kept": exp_kept,
               "large": exp_large, "variants": exp_variants, "order_support": exp_order_support,
               "region_validation": exp_region_validation, "sensor_change": exp_sensor_change,
               "region_recheck": exp_region_recheck, "difference_outcomes": exp_difference_outcomes,
               "rhw_misses": exp_rhw_misses, "exact_crosscheck": exp_exact_crosscheck,
               "monitor": exp_monitor,
               "knowledge": exp_knowledge, "sampling": exp_sampling,
               "symbolic": exp_symbolic, "symbolic_categorical": exp_symbolic_categorical,
               "cegar": exp_cegar, "cegar_region": exp_cegar_region,
               "mine_sim": exp_mine_sim, "graph_stats": exp_graph_stats, "skip_check": exp_skip_check}


def main(argv: list) -> int:
    unknown = set(argv) - set(EXPERIMENTS)
    if unknown:
        print(f"unknown experiment(s): {sorted(unknown)}; choose from {list(EXPERIMENTS)}")
        return 2
    RESULTS.mkdir(parents=True, exist_ok=True)
    for name in argv or list(EXPERIMENTS):
        t0 = time.perf_counter()
        result = EXPERIMENTS[name]()
        (RESULTS / f"{name}.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
        print(f"[OK] {name} ({time.perf_counter() - t0:.0f}s) -> {RESULTS / (name + '.json')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

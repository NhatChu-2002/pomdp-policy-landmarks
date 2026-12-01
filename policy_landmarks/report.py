"""What the command line prints: a policy's landmark graph, and the diff of two policies.

Both read a belief graph JSON (pomdp/extract_policy_graph.jl: export_landmark_graph for any
POMDPs.jl model, or the paper's benchmark graphs) and use passes.py for the landmarks and
orderings, with exact.StateGraph as an optional check.
"""

from __future__ import annotations

from . import extraction, passes
from .exact import StateGraph, closure, reduction

KEPT = "Single facts, belief disjunctions of one strength or one direction, commitment disjunctions"


def show(k) -> str:
    return " | ".join(sorted(k))


def kept(k) -> bool:
    """The four classes the paper keeps (see run_paper.interpretable)."""
    facts = sorted(k)
    if len(facts) == 1 or all(f.startswith(("chose(", "sampled(")) for f in facts):
        return True
    if all(f.startswith("kn-") for f in facts) and len({f.split("(")[0] for f in facts}) == 1:
        return {f.split("(")[1][:-1] for f in facts} == {"K", "Knot"}     # knows V either way
    if all(f.startswith("ev-") for f in facts) and len({f.split("(")[0] for f in facts}) == 1:
        levels = [f.split("(")[1][:-1] for f in facts]
        return not ({"unk", "U"} & set(levels)) and (len({x[3:] for x in levels}) == 1
                                                     or len({x[:3] for x in levels}) == 1)
    return False


def node_facts(g: dict, ctrl: dict) -> dict:
    """Facts that hold at each node of the belief graph: its abstract state, plus chose(a)
    and done at a node that commits to a, and done at a node that ends otherwise."""
    out = {}
    for n in g["nodes"]:
        fs = set(ctrl["node_state"][n["id"]])
        if n["kind"] == "commit_end":
            fs |= {f"chose({extraction._san(n['action'])})", "done"}
        elif n["kind"] != "inner":
            fs.add("done")
        out[n["id"]] = frozenset(fs)
    return out


def hits(g: dict, ctrl: dict, key) -> tuple:
    """(node ids, offset): the nodes where the landmark `key` first holds, and 0; or, for a
    fact that an action adds on its edges (RockSample's sampled(R)), the nodes that take
    that action, and 1, since the fact holds one step later on every one of their edges."""
    key = set(key)
    effects = ctrl.get("node_effects", {})
    if effects and key <= set().union(*effects.values()):
        return {u for u, e in effects.items() if e & key}, 1
    return {i for i, s in node_facts(g, ctrl).items() if s & key}, 0


def analyse(g: dict, bins=extraction.BINS, eps: float | None = None, all_classes: bool = False,
            max_size: int = 3, check: bool = False) -> dict:
    """Landmarks, orderings, and reading aids of one belief graph."""
    if eps is not None:                           # knowledge view: unfold steps that set a variable
        g = extraction.knowledge_graph(g, eps)
    ctrl = extraction.controller(g, bins, eps)
    sg = StateGraph(ctrl)
    end_p = extraction.p_end(g)
    p_term, warnings = end_p[g["nodes"][0]["id"]], []
    merges, skipped = g.get("merges") or {}, g.get("skipped") or {}
    if merges.get("lossy") or p_term > 1 + 1e-9:     # a lossy merge can close a loop through several nodes
        horizon = 10 * len(g["nodes"])
        within = extraction.p_end_within(g, horizon)
        # shortcut: runs that merely end slowly (as in tiger-0.6) can also exceed 1e-3, upgrade if that misfires
        if p_term > 1 + 1e-9 or abs(p_term - within) > 1e-3:   # merged loops make never-ending runs long ones
            merged = (f"{merges.get('lossy')} beliefs ({merges.get('lossy_self_loops')} into self-loops)"
                      if g.get("merges") else "an unlogged number of beliefs")
            warnings.append(f"lossy graph: P(a run ends) solves to {p_term:.6f} on the merged graph, but only "
                            f"{within:.4f} of runs end within {horizon} steps; the exporter merged {merged}, "
                            f"so P(a run ends) (shown at most 1) and the step times describe the merged graph")
    if skipped.get("count"):
        warnings.append(f"the exporter skipped {skipped['count']} observations of positive probability below 1e-12 "
                        f"(total {skipped['mass']:.3g}, largest {skipped['max']:.3g}): the landmarks are "
                        f"guaranteed only on runs that take no skipped observation")
    out = {"nodes": g.get("policy_nodes", len(g["nodes"])), "abstract_states": ctrl["controller_states"],
           "injective": ctrl["controller_states"] == len(g["nodes"]),
           "p_terminate": round(min(1.0, p_term), 6), "lossy_merges": merges.get("lossy"), "warnings": warnings}
    if 0 not in sg.alive:
        return out | {"landmarks": [], "orderings": [], "note": "no run ends: landmarks would hold vacuously",
                      "check": "nothing to check: no run ends"}
    lms = passes.landmarks(sg, max_size=max_size)
    if not all_classes:
        lms = [k for k in lms if kept(k)]
    order = passes.orderings(sg, lms)
    nat = {pair for pair, kinds in order.items() if "nat" in kinds}
    rows = []
    for k in sorted(lms, key=show):
        nodes, offset = hits(g, ctrl, k)
        _, steps = extraction.first_hit(g, {i: end_p[i] for i in nodes})    # given that the run ends
        rows.append({"landmark": show(k), "expected_steps": None if steps is None else round(steps + offset, 3)})
    before = {}                                   # ties in time are listed in ordering order
    for x, y in closure(nat):
        before[show(y)] = before.get(show(y), 0) + 1
    rows.sort(key=lambda r: (r["expected_steps"] is None, r["expected_steps"] or 0,
                             before.get(r["landmark"], 0), r["landmark"]))
    out |= {"landmarks": rows,
            "orderings": sorted(f"{show(a)} < {show(b)}" for a, b in reduction(nat)),
            "greedy_necessary": sorted(f"{show(a)} < {show(b)}" for (a, b), kinds in order.items()
                                       if "gn" in kinds),
            "truncated": sorted(sg.truncated)}
    if check:
        ref = set(sg.landmarks(max_size=max_size))
        ref = {k for k in ref if all_classes or kept(k)}
        out["check"] = "agrees with exact.StateGraph" if ref == set(lms) and sg.orderings(
            sorted(lms, key=show)) == passes.orderings(sg, sorted(lms, key=show)) else "DISAGREES"
    return out


def diff(g1: dict, g2: dict, bins=extraction.BINS, eps: float | None = None) -> dict:
    """Landmarks and orderings of two policies of the same model, matched by fact name, with
    the share of the other policy's ending runs behind each difference."""
    if eps is not None:
        g1, g2 = extraction.knowledge_graph(g1, eps), extraction.knowledge_graph(g2, eps)
    a, b = analyse(g1, bins, eps), analyse(g2, bins, eps)
    la, lb = {r["landmark"] for r in a["landmarks"]}, {r["landmark"] for r in b["landmarks"]}

    def reach(g, lm):
        nodes, _ = hits(g, extraction.controller(g, bins, eps), lm.split(" | "))
        ends = {n["id"]: 1.0 for n in g["nodes"] if n["kind"] != "inner"}
        p_term = extraction.first_hit(g, ends)[0]
        hit = dict.fromkeys(nodes, 0.0)
        missed = extraction.first_hit(g, ends | hit)[0]       # ending runs that never reach it
        return round(1 - missed / p_term, 4) if p_term > 0 else None

    def natural(x):
        """The full natural ordering relation between the landmarks both policies have: the
        closure of the diagram edges (natural orderings are transitive). Comparing diagram
        edges instead reports an ordering both keep when one inserts a landmark between."""
        pairs = closure({tuple(o.split(" < ")) for o in x["orderings"]})
        return {f"{u} < {v}" for u, v in pairs if u in la & lb and v in la & lb}
    ta, tb = ({r["landmark"]: r["expected_steps"] for r in x["landmarks"]} for x in (a, b))
    return {"p_terminate": [a["p_terminate"], b["p_terminate"]], "warnings": [a["warnings"], b["warnings"]],
            "shared": [{"landmark": x, "expected_steps": [ta[x], tb[x]]} for x in sorted(la & lb)],
            "only_first": [{"landmark": x, "second_reaches_on": reach(g2, x)} for x in sorted(la - lb)],
            "only_second": [{"landmark": x, "first_reaches_on": reach(g1, x)} for x in sorted(lb - la)],
            "orderings_only_first": sorted(natural(a) - natural(b)),
            "orderings_only_second": sorted(natural(b) - natural(a))}


def dot(result: dict) -> str:
    """Graphviz source of the ordering diagram, each landmark with its expected step."""
    lines = ["digraph landmarks {", "  rankdir=TB; node [shape=box, fontname=Helvetica];"]
    ids = {r["landmark"]: f"n{i}" for i, r in enumerate(result["landmarks"])}
    for r in result["landmarks"]:
        t = "" if r["expected_steps"] is None else f"\\nstep {r['expected_steps']:.1f}"
        lines.append(f'  {ids[r["landmark"]]} [label="{r["landmark"]}{t}"];')
    for o in result["orderings"]:
        x, y = o.split(" < ")
        lines.append(f"  {ids[x]} -> {ids[y]};")
    return "\n".join(lines + ["}"])

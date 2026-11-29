"""Command line for the pipeline. Run from the repository root:

    python -m policy_landmarks list
    python -m policy_landmarks compile tiger            # PDDL only
    python -m policy_landmarks explain tiger            # landmarks + orderings
    python -m policy_landmarks explain sensor-2 --induced --check

    python -m policy_landmarks graph policy.json [--dot out.dot] [--knowledge 0.05]
    python -m policy_landmarks diff old.json new.json

graph and diff read a belief graph written by export_landmark_graph
(pomdp/extract_policy_graph.jl) for any POMDPs.jl model, or a benchmark graph of
experiments/policy_graphs. Files of explain go to generated/<name>/.
"""

from __future__ import annotations

import argparse
import json
import sys

from .domains import HAND_WRITTEN
from .encoder import compile_to_pddl
from .ground_truth import Task
from .induction import TRACE_SOURCES, induce
from .planner import REPO, graph, run_spec, show


def _controller(name: str, induced: bool):
    if induced:
        spec, report = induce(name)
        print(f"induced from trace: theta_commit={report.theta_commit}, "
              f"{report.n_transitions} sensing rules, "
              f"coverage {report.coverage_fraction():.0%}")
        return f"{name}-induced", spec
    return name, HAND_WRITTEN[name]()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m policy_landmarks", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list", help="show available controllers")
    pg = sub.add_parser("graph", help="landmark graph of a belief graph JSON")
    pd = sub.add_parser("diff", help="landmark diff of two policies of one model")
    pg.add_argument("file")
    pd.add_argument("first")
    pd.add_argument("second")
    for q in (pg, pd):
        q.add_argument("--bins", default="0.5,2.5,4.5",
                       help="|log-odds| edges of evidence levels 1, 2, ... (default 0.5,2.5,4.5)")
        q.add_argument("--knowledge", type=float, metavar="EPS",
                       help="knowledge view K / Knot / U at confidence 1 - EPS instead of levels")
        q.add_argument("--json", metavar="PATH", help="also write the result as JSON")
    pg.add_argument("--all", action="store_true", help="all classes, not only the four the paper keeps")
    pg.add_argument("--dot", metavar="PATH", help="write the ordering diagram as Graphviz")
    pg.add_argument("--check", action="store_true", help="compare with the per-candidate exact search")
    for cmd in ("compile", "explain"):
        p = sub.add_parser(cmd)
        p.add_argument("name", choices=sorted(HAND_WRITTEN))
        p.add_argument("--induced", action="store_true",
                       help=f"induce the controller from its SARSOP trace "
                            f"({', '.join(TRACE_SOURCES)})")
        if cmd == "explain":
            p.add_argument("--check", action="store_true",
                           help="verify every landmark and ordering by exhaustive search")
    args = ap.parse_args(argv)

    if args.cmd in ("graph", "diff"):
        return _graph_or_diff(args)

    if args.cmd == "list":
        print("hand-written:", ", ".join(HAND_WRITTEN))
        print("induced (--induced):", ", ".join(TRACE_SOURCES))
        return 0

    if args.induced and args.name not in TRACE_SOURCES:
        ap.error(f"no trace for {args.name}; choose from {', '.join(TRACE_SOURCES)}")
    label, spec = _controller(args.name, args.induced)
    out = REPO / "generated" / label

    if args.cmd == "compile":
        out.mkdir(parents=True, exist_ok=True)
        domain, problem = compile_to_pddl(spec)
        (out / "domain.pddl").write_text(domain + "\n", encoding="utf-8")
        (out / "problem.pddl").write_text(problem + "\n", encoding="utf-8")
        print(f"wrote {out / 'domain.pddl'} and problem.pddl")
        return 0

    run = run_spec(out, spec)
    keys, edges = graph(run["parsed"])
    print(f"{label}: {len(keys)} landmarks, {len(edges)} sound orderings "
          f"(files in {out})")
    print("\nLandmarks")
    for key in sorted(keys, key=show):
        print("  " + show(key))
    print("\nOrderings (a  ->  b: a holds before b is first reached)")
    for a, b in sorted(edges, key=lambda e: (show(e[0]), show(e[1]))):
        print(f"  {show(a)}  ->  {show(b)}")
    if args.check:
        task = Task(run["sas"])
        bad = [show(k) for k in keys if not task.is_landmark(k)]
        bad += [f"{show(a)} -> {show(b)}" for a, b in edges if not task.order_holds(a, b)]
        print("\nExhaustive check:", "all confirmed" if not bad else f"FAILED: {bad}")
        return 1 if bad else 0
    return 0


STEP_RULE = "step of the node where it holds; chose and done: the node that commits or ends; sampled: one step after sampling"


def _graph_or_diff(args) -> int:
    from . import extraction, report
    bins = tuple(float(x) for x in args.bins.split(","))
    if args.cmd == "diff":
        res = report.diff(extraction.load(args.first), extraction.load(args.second), bins, args.knowledge)
        print(f"termination probability: {res['p_terminate'][0]} -> {res['p_terminate'][1]}")
        for which, ws in zip(("first", "second"), res["warnings"]):
            for w in ws:
                print(f"WARNING ({which} policy): {w}")
        print(f"\nShared landmarks (expected step at which each first holds, over the runs that end: "
              f"first -> second; {STEP_RULE})")
        for x in res["shared"]:
            s1, s2 = x["expected_steps"]
            print(f"  {x['landmark']}   [{s1} -> {s2}]")
        print("\nLandmarks only of the first policy (share of the second's ending runs that reach it)")
        for x in res["only_first"]:
            print(f"  {x['landmark']}   [{x['second_reaches_on']}]")
        print("\nLandmarks only of the second policy (share of the first's ending runs that reach it)")
        for x in res["only_second"]:
            print(f"  {x['landmark']}   [{x['first_reaches_on']}]")
        print("\nNatural orderings between shared landmarks that only the first policy guarantees")
        for o in res["orderings_only_first"]:
            print("  " + o)
        print("\nNatural orderings between shared landmarks that only the second policy guarantees")
        for o in res["orderings_only_second"]:
            print("  " + o)
    else:
        res = report.analyse(extraction.load(args.file), bins, args.knowledge, args.all, check=args.check)
        print(f"{res['nodes']} belief nodes, {res['abstract_states']} abstract states "
              f"({'injective' if res['injective'] else 'NOT injective: landmarks are sound, not exact'}), "
              f"lossy merges: {res['lossy_merges']}, P(a run ends) = {res['p_terminate']}")
        for w in res["warnings"]:
            print("WARNING: " + w)
        if res.get("note"):
            print(res["note"])
        print(f"\nLandmarks, by expected step at which each first holds, over the runs that end\n({STEP_RULE})")
        for r in res["landmarks"]:
            t = "  -" if r["expected_steps"] is None else f"{r['expected_steps']:5.1f}"
            print(f"  {t}  {r['landmark']}")
        print("\nNatural orderings (diagram edges: a holds before b is first reached)")
        for o in res["orderings"]:
            print("  " + o)
        if res.get("truncated"):
            print("\nsets of these predicates were cut at the size cap:", ", ".join(res["truncated"]))
        if args.check:
            print("\ncheck:", res.get("check"))
        if args.dot:
            with open(args.dot, "w", encoding="utf-8") as f:
                f.write(report.dot(res) + "\n")
            print(f"\nwrote {args.dot}")
    if args.json:
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump(res, f, indent=2)
    return 1 if res.get("check") == "DISAGREES" else 0


if __name__ == "__main__":
    sys.exit(main())

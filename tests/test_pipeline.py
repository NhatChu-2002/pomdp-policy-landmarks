"""Fast checks for the pipeline. Run from the repository root:

    python -m pytest tests          (or: python tests/test_pipeline.py)
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from policy_landmarks.domains import HAND_WRITTEN  # noqa: E402
from policy_landmarks.encoder import compile_to_pddl  # noqa: E402
from policy_landmarks.ground_truth import Task  # noqa: E402
from policy_landmarks.planner import FAST_DOWNWARD, graph, run_spec, show  # noqa: E402

TOY_SAS = "\n".join([   # one variable s0 -> a -> b, goal b
    "begin_version", "3", "end_version", "begin_metric", "0", "end_metric", "1",
    "begin_variable", "var0", "-1", "3", "Atom s0()", "Atom a()", "Atom b()",
    "end_variable", "0", "begin_state", "0", "end_state", "begin_goal", "1", "0 2",
    "end_goal", "2",
    "begin_operator", "go-a", "0", "1", "0 0 0 1", "1", "end_operator",
    "begin_operator", "go-b", "0", "1", "0 0 1 2", "1", "end_operator", "0"])


def test_ground_truth_on_toy_task(tmp_path=None):
    sas = Path(tmp_path or ROOT / "experiments" / "results" / "work") / "toy.sas"
    sas.parent.mkdir(parents=True, exist_ok=True)
    sas.write_text(TOY_SAS)
    task = Task(sas)
    assert task.is_landmark({"Atom a()"}) and task.is_landmark({"Atom b()"})
    assert task.order_holds({"Atom a()"}, {"Atom b()"})
    assert not task.order_holds({"Atom b()"}, {"Atom a()"})


def test_encoder_commits_only_through_policy_rules():
    spec = HAND_WRITTEN["tiger"]()
    domain, _ = compile_to_pddl(spec)
    assert domain.count("(:action commit-") == len(spec.commit_conditions)
    assert "neg-commit" not in domain and "confirm" not in domain


def test_well_formedness_rejects_sign_flip():
    from policy_landmarks.spec import BSCTransition, BeliefRef, BeliefUpdate
    spec = HAND_WRITTEN["tiger"]()
    # leaning left + growl right jumps straight to leaning right: adds k(right) while k(left) holds
    spec.transitions.append(BSCTransition(
        "right", (BeliefRef("direction", "left", "pos", holds=True),),
        (BeliefUpdate("direction", "right", "pos"),),
        (BeliefUpdate("direction", "left", "pos"),)))
    try:
        compile_to_pddl(spec)
    except ValueError:
        return
    raise AssertionError("malformed controller was compiled")


def test_landmarks_differ_between_policies(tmp_path=None):
    if not (FAST_DOWNWARD.parent / "builds" / "release64").exists():
        import pytest
        pytest.skip("Fast Downward build not found")
    work = Path(tmp_path or ROOT / "experiments" / "results" / "work" / "tests")
    tiger, _ = graph(run_spec(work / "tiger", HAND_WRITTEN["tiger"]())["parsed"])
    channel, _ = graph(run_spec(work / "channel", HAND_WRITTEN["channel"]())["parsed"])
    assert len(tiger) == 7 and len(channel) == 6
    assert any("k-not-direction" in show(k) for k in tiger)      # Tiger rules out a door
    assert not any("k-not-channel" in show(k) for k in channel)  # Channel commits at once


if __name__ == "__main__":
    for test in (test_ground_truth_on_toy_task, test_encoder_commits_only_through_policy_rules,
                 test_well_formedness_rejects_sign_flip, test_landmarks_differ_between_policies):
        test()
        print("ok", test.__name__)


def test_first_hit_geometric_chain():
    """Root loops on itself with p=0.5 and ends otherwise: P(end)=1, E[steps]=2."""
    from policy_landmarks.extraction import first_hit
    g = {"nodes": [{"id": 0, "kind": "inner"}, {"id": 1, "kind": "commit_end"}],
         "edges": [{"from": 0, "to": 0, "p": 0.5}, {"from": 0, "to": 1, "p": 0.5}]}
    p, steps = first_hit(g, {1: 1.0})
    assert abs(p - 1) < 1e-9 and abs(steps - 2) < 1e-6
    assert first_hit(g, {0: 1.0}) == (1.0, 0.0)          # target holds at the root


def test_p_end_within_geometric_chain():
    from policy_landmarks.extraction import p_end_within
    g = {"nodes": [{"id": 0, "kind": "inner"}, {"id": 1, "kind": "commit_end"}],
         "edges": [{"from": 0, "to": 0, "p": 0.5}, {"from": 0, "to": 1, "p": 0.5}]}
    assert abs(p_end_within(g, 3) - 0.875) < 1e-12


def test_exact_engine_on_a_toy_controller():
    """unk -> pos1 | neg1 -> end: the disjunction is the only belief landmark, ordered before done."""
    from policy_landmarks.exact import StateGraph, closure
    F = frozenset
    unk, pos, neg = F({"ev-x(unk)"}), F({"ev-x(pos1)"}), F({"ev-x(neg1)"})
    ctrl = {"init": unk, "commits": {(pos, "open-a")},
            "edges": {(unk, "look", "a", pos, F()), (unk, "look", "b", neg, F()),
                      (neg, "leave", "none", F({"terminal"}), F())}}
    sg = StateGraph(ctrl)
    lms = set(sg.landmarks())
    disj, done = F({"ev-x(pos1)", "ev-x(neg1)"}), F({"done"})
    assert lms == {disj, done}
    order = sg.orderings(list(lms))
    # natural only: on the commit branch the state just before done holds chose(open-a)
    # alone (commit deletes the abstract state, then finish adds done, as in the task)
    assert order == {(disj, done): {"nat"}}
    assert not sg.is_landmark(["chose(open-a)"])          # only the pos branch commits
    assert closure({(1, 2), (2, 3)}) == {(1, 2), (2, 3), (1, 3)}


def test_empirical_landmarks_and_avoid_probability():
    """Root -> A (p=0.9) or B (p=0.1) -> end. 'A' survives only runs that miss B."""
    import random
    from policy_landmarks import sampling
    F = frozenset
    g = {"problem": "toy",
         "nodes": [{"id": 0, "kind": "inner", "action": "x"}, {"id": 1, "kind": "inner", "action": "x"},
                   {"id": 2, "kind": "inner", "action": "x"}, {"id": 3, "kind": "terminal", "action": None}],
         "edges": [{"from": 0, "to": 1, "p": 0.9, "obs": "a"}, {"from": 0, "to": 2, "p": 0.1, "obs": "b"},
                   {"from": 1, "to": 3, "p": 1.0, "obs": "n"}, {"from": 2, "to": 3, "p": 1.0, "obs": "n"}]}
    ctrl = {"node_state": {0: F({"s(r)"}), 1: F({"s(a)"}), 2: F({"s(b)"}), 3: F({"terminal"})}}
    runs = [sampling.run_facts(g, ctrl, random.Random(k)) for k in range(200)]
    assert all("done" in r for r in runs)
    emp = sampling.empirical_landmarks(runs, F({"s(r)"}))
    assert F({"s(a)", "s(b)"}) in emp and F({"done"}) in emp
    assert abs(sampling.avoid_probability(g, ctrl, F({"s(a)"})) - 0.1) < 1e-9


def test_symbolic_controller_is_sound_on_a_threshold_policy():
    """Tiger with two hand-made alpha-vector families: listen near the middle, open a
    door beyond +-1.5 log-odds units. The abstract controller built from the vectors
    alone must make 'one net growl either way' a landmark."""
    import math
    from policy_landmarks import symbolic as sy
    from policy_landmarks.exact import StateGraph
    q = 0.8
    g = {"problem": "tiger", "p_correct": q, "states": ["left", "right"]}
    alphas = {"states": ["left", "right"], "actions": ["listen", "right", "left"],
              "alphas": [[0.0, 0.0], [10.0, -100.0], [-100.0, 10.0]]}
    m = sy.Model(g, alphas)
    ctrl = sy.abstract_controller(m, sy.unit_grid(m, 2))
    sg = StateGraph(ctrl)
    assert sg.is_landmark(["ev-direction(pos1)", "ev-direction(neg1)"])
    assert ctrl["commits"]                                  # some cell opens a door


def test_cegar_cell_split_keeps_every_policy_choice_covered():
    """After fine-cell splits, every belief's policy action must still be allowed by some
    rule whose box contains that belief (the rule task stays an over-approximation)."""
    import numpy as np
    from policy_landmarks import cegar, symbolic as sy
    g = {"problem": "tiger", "p_correct": 0.8, "states": ["left", "right"]}
    alphas = {"states": ["left", "right"], "actions": ["listen", "right", "left"],
              "alphas": [[0.0, 0.0], [10.0, -100.0], [-100.0, 10.0]]}
    m = sy.Model(g, alphas)
    grid, edges = sy.Grid([[-sy.INF, -3.0, -1.0, 1.0, 3.0, sy.INF]]), (-1.0, 1.0)
    rules = cegar.initial_rules(m, grid, [None], edges)
    assert cegar.split_cell(m, grid, rules, 0, 0.0, edges)
    assert cegar.split_cell(m, grid, rules, 0, 2.0, edges)
    assert not cegar.split_cell(m, grid, rules, 0, 2.0, edges)          # already an edge
    for x in np.linspace(-6, 6, 97):
        a = m.actions[int((m.A @ m.corner(None, [x])).argmax())]
        boxes = [cegar._box(m, assign, edges)[0] for _, ra, assign in rules if ra == a]
        assert any(lo <= x <= hi for lo, hi in boxes), x


def test_cegar_split_away_removes_the_spurious_box_and_keeps_policy_choices():
    """split_away must drop the spurious step's fine box from a rule and keep every
    belief of the rule's box where the policy picks the rule's action."""
    import json
    import random
    from policy_landmarks import cegar, extraction, symbolic as sy
    base = ROOT / "experiments/policy_graphs/alphas"
    g = extraction.load(base / "rocksample-4-4-s5.json")
    m = sy.Model(g, json.loads((base / "rocksample-4-4-s5.alphas.json").read_text()))
    grid, edges = sy.bin_grid(m, 0), (-4.5, 4.5)
    rng = random.Random(1)
    cells = [cegar._cells(grid, v) for v in range(len(m.vars))]
    rules = cegar.initial_rules(m, grid, [(1, 1), (2, 3)], edges, "any")
    checked = 0
    for pos, a, assign in rules:
        box = cegar._box(m, assign, edges)
        for _ in range(20):                                  # a fine box inside the rule's box
            fine = [rng.choice([c for c in cells[v] if box[v][0] <= c[0] and c[1] <= box[v][1]])
                    for v in range(len(m.vars))]
            if a not in m.possible_actions(pos, fine):
                break
        else:
            continue
        kids = cegar.split_away(m, grid, (pos, a, assign), fine, edges)
        mid = [(lo + hi) / 2 if abs(lo) < 1e9 and abs(hi) < 1e9 else (lo + 1 if abs(lo) < 1e9 else hi - 1)
               for lo, hi in fine]                       # an interior point of the fine box
        assert not any(all(lo <= x <= hi for x, (lo, hi) in zip(mid, cegar._box(m, k[2], edges))) for k in kids)
        for _ in range(200):
            x = [rng.uniform(max(lo, -8), min(hi, 8)) for lo, hi in box]
            if m.actions[int((m.A @ m.corner(pos, x)).argmax())] == a:
                assert any(all(lo <= xi <= hi for xi, (lo, hi) in zip(x, cegar._box(m, k[2], edges)))
                           for k in kids), (pos, a, x)
        checked += 1
    assert checked >= 5


def test_cegar_region_proves_for_every_prior_and_refutes_with_a_witness_in_the_region(tmp_path=None):
    """Toy Tiger: the policy listens while |log-odds| < 2.3 and opens a door beyond it.
    Every prior in [-0.5, 0.5] starts in the cell [-1, 1), so the cell is a landmark for
    the whole region; from priors in [2.0, 2.2] one growl reaches 3.5 and the policy
    opens, so CEGAR must refute it with a witness prior inside the region that is a real
    counterexample on its exact belief graph."""
    if not (FAST_DOWNWARD.parent / "builds" / "release64").exists():
        import pytest
        pytest.skip("Fast Downward build not found")
    from policy_landmarks import cegar, symbolic as sy
    g = {"problem": "tiger", "p_correct": 0.8, "states": ["left", "right"]}
    alphas = {"states": ["left", "right"], "actions": ["listen", "right", "left"],
              "alphas": [[0.0, 0.0], [10.0, -100.0], [-100.0, 10.0]]}
    work = Path(tmp_path or ROOT / "experiments" / "results" / "work" / "tests") / "cegar-region"
    cand = {0: [(-1.0, 1.0)]}
    for region, expect in (((0.0, 0.0), True), ((-0.5, 0.5), True), ((2.0, 2.2), False)):
        m = sy.Model(g, alphas)
        grid, edges = sy.Grid([[-sy.INF, -3.0, -1.0, 1.0, 3.0, sy.INF]]), (-1.0, 1.0)
        rules = cegar.initial_rules(m, grid, [None], edges, "any")
        res = cegar.verify(m, grid, rules, cand, work, edges, region={0: region}, recheck=True)
        assert res["landmark"] is expect, (region, res)
        assert res.get("rechecked") is (True if expect else None), res     # blind search agrees
        blind = cegar.verify(m, grid, cegar.initial_rules(m, grid, [None], edges, "any"), cand, work,
                             edges, region={0: region}, search="astar(blind())")
        assert blind["landmark"] is expect, (region, blind)
        if not expect:
            assert res["certified"] and region[0] <= res["witness"][0] <= region[1]
            assert not cegar.exact_landmark(*cegar.exact_graph(m, res["witness"]), 0, cand[0])


def test_cegar_region_certifies_a_witness_that_lands_on_a_cell_edge(tmp_path=None):
    """Toy Tiger with a cell edge at exactly one growl (u): from the midpoint prior 0 the
    first replay lands exactly on that edge, whose cell the double-precision update
    decides, so the refutation must be certified."""
    if not (FAST_DOWNWARD.parent / "builds" / "release64").exists():
        import pytest
        pytest.skip("Fast Downward build not found")
    from policy_landmarks import cegar, symbolic as sy
    g = {"problem": "tiger", "p_correct": 0.8, "states": ["left", "right"]}
    alphas = {"states": ["left", "right"], "actions": ["listen", "right", "left"],
              "alphas": [[0.0, 0.0], [10.0, -100.0], [-100.0, 10.0]]}
    m = sy.Model(g, alphas)
    work = Path(tmp_path or ROOT / "experiments" / "results" / "work" / "tests") / "cegar-tie"
    grid, edges = sy.Grid([[-sy.INF, -3.0, -1.0, m.u, 3.0, sy.INF]]), (-1.0, 1.0)
    rules = cegar.initial_rules(m, grid, [None], edges, "any")
    cand = {0: [(-3.0, -1.0)]}                               # runs that growl right twice avoid it
    res = cegar.verify(m, grid, rules, cand, work, edges, region={0: (-0.5, 0.5)})
    assert res["landmark"] is False and res["certified"], res
    assert -0.5 <= res["witness"][0] <= 0.5
    assert not cegar.exact_landmark(*cegar.exact_graph(m, res["witness"]), 0, cand[0])


def test_cegar_region_includes_its_upper_end_point(tmp_path=None):
    """The region [-0.5, 1.0] is closed: the prior 1.0 starts in the cell [1, 3), and one
    growl from there reaches 2.39, where the policy opens a door without entering
    [-1, 1). A region open at its upper end would wrongly prove that cell a landmark."""
    if not (FAST_DOWNWARD.parent / "builds" / "release64").exists():
        import pytest
        pytest.skip("Fast Downward build not found")
    from policy_landmarks import cegar, symbolic as sy
    g = {"problem": "tiger", "p_correct": 0.8, "states": ["left", "right"]}
    m = sy.Model(g, {"states": ["left", "right"], "actions": ["listen", "right", "left"],
                     "alphas": [[0.0, 0.0], [10.0, -100.0], [-100.0, 10.0]]})
    work = Path(tmp_path or ROOT / "experiments" / "results" / "work" / "tests") / "cegar-closed"
    grid, edges = sy.Grid([[-sy.INF, -3.0, -1.0, 1.0, 3.0, sy.INF]]), (-1.0, 1.0)
    cand = {0: [(-1.0, 1.0)]}
    res = cegar.verify(m, grid, cegar.initial_rules(m, grid, [None], edges, "any"), cand, work, edges,
                       region={0: (-0.5, 1.0)})
    assert res["landmark"] is False and res["certified"] and res["witness"] == [1.0], res
    assert not cegar.exact_landmark(*cegar.exact_graph(m, [1.0]), 0, cand[0])


def test_sas_task_has_the_same_plans_as_the_translated_pddl_task(tmp_path=None):
    """compile_sas skips the translator. With each candidate cell banned, it must agree
    with compile_task + translator on whether a plan exists and whether the search space
    is exhausted: Sensor (two variables, a region) and RockSample (robot cell)."""
    if not (FAST_DOWNWARD.parent / "builds" / "release64").exists():
        import pytest
        pytest.skip("Fast Downward build not found")
    import json
    from policy_landmarks import cegar, extraction, symbolic as sy
    from policy_landmarks.planner import run_fd, run_fd_sas
    base = ROOT / "experiments/policy_graphs/alphas"
    work = Path(tmp_path or ROOT / "experiments" / "results" / "work" / "tests") / "sas-equivalence"
    cases = [("sensor-0.85", (-0.5, 0.5), None), ("rocksample-4-4-s5", (0.0, 0.0), [(1, 2)])]
    for name, (lo, hi), only in cases:
        m = sy.Model(extraction.load(base / f"{name}.json"), json.loads((base / f"{name}.alphas.json").read_text()))
        grid, edges = sy.bin_grid(m, 0), (-4.5, 4.5)
        positions = [(i, j) for i in range(1, m.n + 1) for j in range(1, m.n + 1)] if m.start() else [None]
        rules = cegar.initial_rules(m, grid, positions, edges, "any")
        region = {v: (lo, hi) for v in range(len(m.vars))}
        checks = only or [(v, c) for v in range(len(m.vars)) for c in range(1, len(grid.edges[v]) - 2)]
        for v, c in checks:
            banned = {v: {cegar._cells(grid, v)[c]}}
            seen = []
            for sub, run in (("pddl", lambda w: run_fd(w, *cegar.compile_task(m, grid, rules, banned, edges, region),
                                                         search="lazy_greedy([ff()])")),
                             ("sas", lambda w: run_fd_sas(w, cegar.compile_sas(m, grid, rules, banned, edges, region),
                                                          "lazy_greedy([ff()])"))):
                w = work / sub
                (w / "sas_plan").unlink(missing_ok=True)
                r = run(w)
                seen.append(((w / "sas_plan").exists(), r["exhausted"]))
            assert seen[0] == seen[1], (name, v, c, seen)
        if name == "sensor-0.85":
            # A real proof: refine on the SAS path until sensor a's +-2 level is a proven
            # landmark (a known result), then the translated task with the same rules must
            # be exhausted too, not only the trivial "start cell banned" cases above.
            e = grid.edges[0]
            cand = {0: [(e[1], e[2]), (e[5], e[6])]}                   # neg2 | pos2
            res = cegar.verify(m, grid, rules, cand, work / "verify", edges, region=region)
            assert res["landmark"] is True, res
            banned = cegar._banned(grid, cand)
            w = work / "pddl"
            (w / "sas_plan").unlink(missing_ok=True)
            r = run_fd(w, *cegar.compile_task(m, grid, rules, banned, edges, region), search="lazy_greedy([ff()])")
            assert r["exhausted"] and not (w / "sas_plan").exists()


def test_relative_levels_prove_evidence_for_every_prior_and_refute_with_a_prior(tmp_path=None):
    """Toy Tiger with prior-relative levels: one growl (1.386) moves the evidence into
    [1, 3) or [-3, -1) and the policy, which opens only beyond |log-odds| 2.3, is still
    listening for every prior in [-0.5, 0.5], so that level is a landmark for the region.
    Evidence 3 or more is never reached (the policy opens first), so it is refuted, and
    the witness is a prior whose own graph confirms it."""
    if not (FAST_DOWNWARD.parent / "builds" / "release64").exists():
        import pytest
        pytest.skip("Fast Downward build not found")
    import math
    from policy_landmarks import cegar, symbolic as sy
    g = {"problem": "tiger", "p_correct": 0.8, "states": ["left", "right"]}
    m = sy.Model(g, {"states": ["left", "right"], "actions": ["listen", "right", "left"],
                     "alphas": [[0.0, 0.0], [10.0, -100.0], [-100.0, 10.0]]})
    rm = cegar.RelativeModel(m)
    work = Path(tmp_path or ROOT / "experiments" / "results" / "work" / "tests") / "cegar-relative"
    lo, hi = -0.5, 0.5
    shifted = lambda pr, rr: [(a + pr, b + pr) for a, b in rr]       # noqa: E731
    for cand, expect in (([(-3.0, -1.0), (1.0, 3.0)], True), ([(3.0, sy.INF)], False)):
        grid = sy.Grid([[-sy.INF, -3.0, -1.0, 1.0, 3.0, sy.INF], [-sy.INF, lo, math.nextafter(hi, sy.INF), sy.INF]])
        edges = (-1.0, 1.0)
        rules = cegar.initial_rules(rm, grid, [None], edges, "any")
        res = cegar.verify(rm, grid, rules, {0: cand}, work, edges, region={0: (0.0, 0.0), 1: (lo, hi)})
        assert res["landmark"] is expect, (cand, res)
        if expect:
            assert all(cegar.exact_landmark(*cegar.exact_graph(m, [pr]), 0, shifted(pr, cand)) for pr in (lo, 0.0, hi))
        else:
            w = res["witness"]
            assert res["certified"] and w[0] == 0.0 and lo <= w[1] <= hi
            assert not cegar.exact_landmark(*cegar.exact_graph(m, [w[1]]), 0, shifted(w[1], cand))


def test_relative_levels_decide_evidence_that_lands_exactly_on_a_cell_edge(tmp_path=None):
    """With prior-relative levels the evidence starts at exactly 0 for every prior, so one
    growl lands exactly on the cell edge u for every witness. The replay follows the
    double-precision update the cells are exact for, so this is no tie: runs that growl
    right twice avoid [-3, -1), and the refutation is certified."""
    if not (FAST_DOWNWARD.parent / "builds" / "release64").exists():
        import pytest
        pytest.skip("Fast Downward build not found")
    import math
    from policy_landmarks import cegar, symbolic as sy
    g = {"problem": "tiger", "p_correct": 0.8, "states": ["left", "right"]}
    m = sy.Model(g, {"states": ["left", "right"], "actions": ["listen", "right", "left"],
                     "alphas": [[0.0, 0.0], [10.0, -100.0], [-100.0, 10.0]]})
    rm = cegar.RelativeModel(m)
    work = Path(tmp_path or ROOT / "experiments" / "results" / "work" / "tests") / "cegar-relative-edge"
    lo, hi = -0.5, 0.5
    grid = sy.Grid([[-sy.INF, -3.0, -1.0, m.u, 3.0, sy.INF], [-sy.INF, lo, math.nextafter(hi, sy.INF), sy.INF]])
    edges = (-1.0, 1.0)
    rules = cegar.initial_rules(rm, grid, [None], edges, "any")
    cand = [(-3.0, -1.0)]
    res = cegar.verify(rm, grid, rules, {0: cand}, work, edges, region={0: (0.0, 0.0), 1: (lo, hi)})
    assert res["landmark"] is False and res["certified"], res
    w = res["witness"]
    assert w[0] == 0.0 and lo <= w[1] <= hi
    assert not cegar.exact_landmark(*cegar.exact_graph(m, [w[1]]), 0, [(a + w[1], b + w[1]) for a, b in cand])


def test_box_test_keeps_an_action_that_loses_only_within_float_error():
    """'right' beats 'listen' by 1e-14 at every belief, far below the float error of
    values of size 100; dropping 'listen' would rest on rounding, so it must stay. A
    clear loss (by 1) is still dropped."""
    from policy_landmarks import symbolic as sy
    g = {"problem": "tiger", "p_correct": 0.8, "states": ["left", "right"]}
    for gap, kept in ((1e-14, True), (1.0, False)):
        m = sy.Model(g, {"states": ["left", "right"], "actions": ["listen", "right", "left"],
                         "alphas": [[0.0, 0.0], [gap, gap], [-100.0, 10.0]]})
        assert ("listen" in m.possible_actions(None, [(-1.0, 1.0)])) is kept, gap


def test_value_error_bound_covers_the_float_error_of_every_value():
    """The bound used by the box test and the replay must bound |fl(alpha . b) - alpha . b|
    for the beliefs the code computes. 1 - sigmoid(lam) is accurate only in absolute terms,
    so a bound relative to |alpha| b fails near p = 1 (485x at lam = 10 for alpha = (0, 1));
    checked here against 50-digit arithmetic for one and for two variables."""
    from decimal import Decimal, getcontext
    from policy_landmarks import symbolic as sy
    getcontext().prec = 50

    def exact_sigmoid(x):
        return Decimal(1) / (1 + Decimal(-x).exp())

    tiger = {"problem": "tiger", "p_correct": 0.8, "states": ["left", "right"]}
    sensor_states = ["a-ok,b-ok", "a-ok,b-bad", "a-bad,b-ok", "a-bad,b-bad"]
    sensor = {"problem": "sensor", "p_correct": 0.8, "states": sensor_states}
    cases = [(tiger, ["left", "right"], [[0.0, 1.0], [1.0, 0.0], [10.0, -100.0], [-1.0, 1.0]]),
             (sensor, sensor_states, [[0.0, 0.0, 0.0, 1.0], [5.0, -3.0, 0.0, 7.0], [0.0, 1.0, 1.0, 0.0]])]
    for g, states, alphas in cases:
        m = sy.Model(g, {"states": states, "actions": [f"a{i}" for i in range(len(alphas))], "alphas": alphas})
        bound = m.value_error(None)
        k = len(m.vars)
        for lam in (0.0, 3.0, 10.0, -10.0, 20.0, -20.0, 30.0, 36.5):
            for lams in ([lam] * k, [lam, -lam / 2][:k]):
                vals = m.A @ m.corner(None, lams)
                p = [exact_sigmoid(x) for x in lams]
                for row, val in zip(alphas, vals):
                    exact = sum(Decimal(row[i]) * _prod(p[v] if bits[v] else 1 - p[v] for v in range(k))
                                for i, bits in m.rows[None])
                    assert abs(Decimal(val) - exact) <= Decimal(bound), (g["problem"], lams, row)


def _prod(xs):
    out = 1
    for x in xs:
        out *= x
    return out


def test_successor_cells_follow_the_double_precision_update_exactly():
    """A cell [lo, hi) moves to the cells between fl(lo + s) and fl(top + s), top the
    largest double below hi; nothing is trimmed near an edge (the old 1e-9 trim dropped
    a reachable cell), and a split at threshold() separates the two sides exactly."""
    import math
    from policy_landmarks import symbolic as sy
    s, e = math.log(0.8 / 0.2), 0.5
    grid = sy.Grid([[-sy.INF, e, sy.INF]])
    lo = e - s - 1e-12                                       # lo + s lies just below the edge
    assert lo + s < e and list(grid.successors(0, lo, 1.0, s)) == [0, 1]
    t = sy.threshold(e, s)
    assert t + s >= e > math.nextafter(t, -sy.INF) + s
    assert list(grid.successors(0, -1.0, t, s)) == [0] and list(grid.successors(0, t, 1.0, s)) == [1]
    assert list(grid.successors(0, -sy.INF, t, s)) == [0] and list(grid.successors(0, t, sy.INF, s)) == [1]
    assert list(grid.successors(0, 0.0, 1.0, -sy.INF)) == [0]   # sampling sets -inf
    t0 = sy.threshold(s, s)                                  # edge = shift: the split is near 0
    assert t0 + s >= s > math.nextafter(t0, -sy.INF) + s


def test_exact_graph_from_alphas_matches_the_julia_policy_graph():
    """The Python belief graph built from alpha vectors at the uniform prior must give the
    same landmark verdicts as the SARSOP policy graph exported from Julia."""
    import json
    from policy_landmarks import cegar, extraction, symbolic as sy
    from policy_landmarks.exact import StateGraph
    levels = ["neg3", "neg2", "neg1", "unk", "pos1", "pos2", "pos3"]
    pairs = [("neg2", "neg3"), ("pos2", "pos3"), ("neg1", "pos1"), ("neg2", "pos2"), ("neg3", "pos3")]
    base = ROOT / "experiments/policy_graphs/alphas"
    for seed in (1, 3, 5):
        g = extraction.load(base / f"rocksample-4-4-s{seed}.json")
        m = sy.Model(g, json.loads((base / f"rocksample-4-4-s{seed}.alphas.json").read_text()))
        e = sy.bin_grid(m, 0).edges[0]
        span = dict(zip(levels, zip(e, e[1:])))
        start, succ = cegar.exact_graph(m, [0.0] * len(m.vars))
        julia = StateGraph(extraction.controller(g))
        for v, var in enumerate(m.vars):
            for cand in [(lv,) for lv in levels if lv != "unk"] + pairs:
                assert cegar.exact_landmark(start, succ, v, [span[lv] for lv in cand]) == \
                    julia.is_landmark([f"ev-{var}({lv})" for lv in cand]), (seed, var, cand)


def test_box_test_agrees_with_the_per_action_dominance_check():
    """possible_actions tests vectors winner by winner after a quick filter; it must keep
    exactly the actions of the plain per-action check (each vector beaten at every corner
    by one corner winner by more than the margin) on random boxes, points and end cells."""
    import itertools
    import json
    import math
    import random
    import numpy as np
    from policy_landmarks import extraction, symbolic as sy

    def reference(m, pos, box):
        pts = list(itertools.product(*[(lo,) if lo == hi else (lo, hi) for lo, hi in box]))
        A_pos, bits = m._pos_rows(pos)                     # the old code's corner beliefs
        with np.errstate(over="ignore"):
            P = 1.0 / (1.0 + np.exp(-np.array(pts, dtype=float)))
        M = A_pos @ np.where(bits[None], P[:, None, :], 1.0 - P[:, None, :]).prod(axis=2).T
        margin = sy.SAFETY * 2 * m.value_error(pos)
        acts = np.array(m.actions)
        winners = np.unique(M.argmax(axis=0))
        out = set(acts[winners])
        for a in set(m.actions) - out:
            mine = M[acts == a]
            if not (M[winners][None] - mine[:, None] > margin).all(axis=2).any(axis=1).all():
                out.add(a)
        return out

    rng = random.Random(0)
    cuts = [-math.inf, -4.5, -3.0, -1.5, -0.5, 0.5, 1.5, 3.0, 4.5, math.inf]
    base = ROOT / "experiments/policy_graphs/alphas"
    for name in ("sensor-0.75", "rocksample-4-4-s1"):
        m = sy.Model(extraction.load(base / f"{name}.json"), json.loads((base / f"{name}.alphas.json").read_text()))
        for _ in range(300):
            pos = rng.choice(list(m.rows))
            box = []
            for _v in m.vars:
                i = rng.randrange(len(cuts) - 1)
                lo, hi = cuts[i], cuts[i + 1]
                if rng.random() < 0.3 and -math.inf < lo and hi < math.inf:
                    lo = hi = rng.uniform(lo, hi)
                box.append((lo, hi))
            assert m.possible_actions(pos, box) == reference(m, pos, box), (name, pos, box)


def test_lazy_prover_agrees_with_the_rule_prover_on_toy_tiger(tmp_path=None):
    """The toy Tiger cases above through lazy_verify, with and without testing the
    region's centre and corners first: same verdicts, a proof rechecked by blind search,
    and every witness a prior in the region refuted on its own exact graph. Relative
    levels too (prior coordinate 1)."""
    if not (FAST_DOWNWARD.parent / "builds" / "release64").exists():
        import pytest
        pytest.skip("Fast Downward build not found")
    import math
    from policy_landmarks import cegar, symbolic as sy
    g = {"problem": "tiger", "p_correct": 0.8, "states": ["left", "right"]}
    m = sy.Model(g, {"states": ["left", "right"], "actions": ["listen", "right", "left"],
                     "alphas": [[0.0, 0.0], [10.0, -100.0], [-100.0, 10.0]]})
    work = Path(tmp_path or ROOT / "experiments" / "results" / "work" / "tests") / "cegar-lazy"
    edges = (-1.0, 1.0)
    grid = sy.Grid([[-sy.INF, -3.0, -1.0, 1.0, 3.0, sy.INF]])
    cases = [({0: [(-1.0, 1.0)]}, (0.0, 0.0), True), ({0: [(-1.0, 1.0)]}, (-0.5, 0.5), True),
             ({0: [(-1.0, 1.0)]}, (2.0, 2.2), False), ({0: [(-1.0, 1.0)]}, (-0.5, 1.0), False),
             ({0: [(-3.0, -1.0)]}, (-0.5, 0.5), False)]
    for cand, region, expect in cases:
        for test_priors in (None, ()):
            res = cegar.lazy_verify(m, grid, cand, work, edges, region={0: region}, recheck=True,
                                    test_priors=test_priors)
            assert res["landmark"] is expect, (cand, region, test_priors, res)
            if expect:
                assert res["rechecked"] is True, res
            else:
                w = res["witness"]
                assert res["certified"] and region[0] <= w[0] <= region[1], res
                assert not cegar.exact_landmark(*cegar.exact_graph(m, w), 0, cand[0])
    assert grid.edges == [[-sy.INF, -3.0, -1.0, 1.0, 3.0, sy.INF]]         # the caller's grid is untouched
    rm = cegar.RelativeModel(m)
    rgrid = sy.Grid([[-sy.INF, -3.0, -1.0, 1.0, 3.0, sy.INF], [-sy.INF, -0.5, math.nextafter(0.5, sy.INF), sy.INF]])
    for cand, expect in (([(-3.0, -1.0), (1.0, 3.0)], True), ([(3.0, sy.INF)], False)):
        for test_priors in (None, ()):
            res = cegar.lazy_verify(rm, rgrid, {0: cand}, work, edges, region={0: (0.0, 0.0), 1: (-0.5, 0.5)},
                                    test_priors=test_priors)
            assert res["landmark"] is expect, (cand, test_priors, res)
            if not expect:
                w = res["witness"]
                assert w[0] == 0.0 and -0.5 <= w[1] <= 0.5
                assert not cegar.exact_landmark(*cegar.exact_graph(m, [w[1]]), 0, [(a + w[1], b + w[1]) for a, b in cand])


def test_lazy_prover_is_sound_on_sensor_and_rocksample_regions(tmp_path=None):
    """Every Sensor-0.85 candidate at +-0.5 and the RockSample(4,4) seed-5 rock-1 levels at
    +-0.5 through lazy_verify without the centre/corner tests (so plans, refinement and the
    Fast Downward re-proof all run): a proof must hold at the centre, the corners and random
    priors; a refutation's witness must be refuted on its own exact graph."""
    if not (FAST_DOWNWARD.parent / "builds" / "release64").exists():
        import pytest
        pytest.skip("Fast Downward build not found")
    import itertools
    import json
    import random
    from policy_landmarks import cegar, extraction, symbolic as sy
    base = ROOT / "experiments/policy_graphs/alphas"
    work = Path(tmp_path or ROOT / "experiments" / "results" / "work" / "tests") / "cegar-lazy-sound"
    rng = random.Random(0)
    proven = refuted = 0
    for name, variables in (("sensor-0.85", None), ("rocksample-4-4-s5", [0])):
        m = sy.Model(extraction.load(base / f"{name}.json"), json.loads((base / f"{name}.alphas.json").read_text()))
        k = len(m.vars)
        grid, edges = sy.bin_grid(m, 0), (-4.5, 4.5)
        region = {v: (-0.5, 0.5) for v in range(k)}
        priors = [[0.0] * k] + [list(c) for c in itertools.product((-0.5, 0.5), repeat=k)] + \
                 [[rng.uniform(-0.5, 0.5) for _ in range(k)] for _ in range(10)]
        graphs = [cegar.exact_graph(m, p) for p in priors]
        cache = cegar.BoxCache(m)
        for v in (variables or range(k)):
            for c in range(len(grid.edges[v]) - 1):
                cell = (grid.edges[v][c], grid.edges[v][c + 1])
                res = cegar.lazy_verify(m, grid, {v: [cell]}, work, edges, region=region, time_limit=120,
                                        cache=cache, test_priors=())
                if res["landmark"] is True:
                    proven += 1
                    assert all(cegar.exact_landmark(*gr, v, [cell]) for gr in graphs), (name, v, cell)
                elif res["landmark"] is False:
                    refuted += 1
                    assert res["certified"] and all(-0.5 <= x <= 0.5 for x in res["witness"])
                    assert not cegar.exact_landmark(*cegar.exact_graph(m, res["witness"]), v, [cell])
    assert proven >= 1 and proven + refuted == 21, (proven, refuted)        # every test decided


def test_lazy_certificate_checks_the_candidate_on_exact_values(tmp_path=None):
    """Toy Tiger with a cell edge c = round(0.1 + u, 12) just above 0.1 + u: from the prior
    0.1 one growl lands at 0.1 + u, inside the candidate [1, c), but the 1e-12 rounding of
    the belief graph puts it at c, outside. Every run reaches the candidate, so it is a
    landmark (verify() proves it); the lazy prover must not certify the rounded run."""
    if not (FAST_DOWNWARD.parent / "builds" / "release64").exists():
        import pytest
        pytest.skip("Fast Downward build not found")
    from policy_landmarks import cegar, symbolic as sy
    g = {"problem": "tiger", "p_correct": 0.8, "states": ["left", "right"]}
    m = sy.Model(g, {"states": ["left", "right"], "actions": ["listen", "right", "left"],
                     "alphas": [[0.0, 0.0], [10.0, -100.0], [-100.0, 10.0]]})
    c = round(0.1 + m.u, 12)
    assert 0.1 + m.u < c
    grid, edges = sy.Grid([[-sy.INF, -3.0, -1.0, 1.0, c, 3.0, sy.INF]]), (-1.0, 1.0)
    cand = {0: [(-3.0, -1.0), (1.0, c)]}
    work = Path(tmp_path or ROOT / "experiments" / "results" / "work" / "tests") / "cegar-lazy-round"
    for test_priors in (None, ()):
        res = cegar.lazy_verify(m, grid, cand, work, edges, region={0: (0.1, 0.1)}, test_priors=test_priors)
        assert res["landmark"] is not False, res
    assert cegar.verify(m, sy.Grid([list(e) for e in grid.edges]), cegar.initial_rules(m, grid, [None], edges, "any"),
                        cand, work, edges, region={0: (0.1, 0.1)})["landmark"] is True


def test_resolution_order_of_the_figure_policy_is_fixed_by_landmark_orderings():
    """Figure 1's policy resolves rock 4, 3, 1, 2 on every run that ends: each pair of the
    expected-time order is a natural ordering between terminal landmarks, and the exit
    outcomes add up to one run per rock."""
    sys.path.insert(0, str(ROOT / "experiments"))
    import run_paper
    from policy_landmarks import extraction
    g = extraction.load(ROOT / "experiments/policy_graphs/rocksample-4-4-s1.json")
    facts = run_paper._order_facts(g)
    order = facts["order"]
    assert order == ["rock4", "rock3", "rock1", "rock2"]
    assert sorted(map(tuple, facts["backed"])) == sorted(
        (order[i], order[j]) for i in range(4) for j in range(i + 1, 4))
    assert facts["resolving_is_terminal"] == sorted(order)
    out = run_paper._outcomes(g)
    assert abs(out["p_exit"] - 1) < 1e-9
    assert all(abs(sum(d.values()) - 1) < 1e-6 for d in out["level_at_exit"].values())


def test_region_check_confirms_a_proof_and_rejects_a_refuted_candidate(tmp_path=None):
    """The independent checker (no rule builder) confirms a landmark that the lazy prover
    proves on Tiger and finds a terminating path for a candidate the prover refutes."""
    import json
    from policy_landmarks import cegar, extraction, region_check, symbolic as sy
    base = ROOT / "experiments/policy_graphs/alphas"
    m = sy.Model(extraction.load(base / "tiger-0.6.json"), json.loads((base / "tiger-0.6.alphas.json").read_text()))
    e = sy.bin_grid(m, 0).edges[0]
    span = dict(zip(["neg3", "neg2", "neg1", "unk", "pos1", "pos2", "pos3"], zip(e, e[1:])))
    work = Path(tmp_path or ROOT / "experiments" / "results" / "work" / "tests") / "region-check"
    region = {0: (-0.5, 0.5)}
    proven = [span["neg2"], span["pos2"]]                  # +-2: a landmark here (RQ5)
    res = cegar.lazy_verify(m, sy.bin_grid(m, 0), {0: proven}, work, (-4.5, 4.5), region=region)
    assert res["landmark"] is True
    assert region_check.check_proof(m, m.A, m.states, res["grid"], (0, proven), region, False)["confirmed"]
    refuted = [span["neg3"]]                               # some run opens a door before neg3
    assert cegar.lazy_verify(m, sy.bin_grid(m, 0), {0: refuted}, work, (-4.5, 4.5), region=region)["landmark"] is False
    assert region_check.check_proof(m, m.A, m.states, sy.bin_grid(m, 0).edges, (0, refuted), region,
                                    False)["confirmed"] is False


def test_region_check_corner_bounds_enclose_the_exact_values():
    """The fast corner bounds (200-bit probabilities, double products with a rigorous
    margin) must enclose every alpha-vector's exact value at the exact corner belief."""
    import json
    import random
    import mpmath
    from policy_landmarks import extraction, region_check as rc, symbolic as sy
    base = ROOT / "experiments/policy_graphs/alphas"
    m = sy.Model(extraction.load(base / "rocksample-4-4-s1.json"),
                 json.loads((base / "rocksample-4-4-s1.alphas.json").read_text()))
    rows = rc.state_rows(m.states, m.problem)
    cv = rc.CornerValues(m.A, rows)
    rng = random.Random(3)
    pos = (1, 1)
    corners = [tuple(rng.choice([-rc.INF, rc.INF, rng.uniform(-6, 6)]) for _ in range(4)) for _ in range(5)]
    L, U = cv.bounds_all(pos, corners)
    with mpmath.workprec(200):
        for c, corner in enumerate(corners):
            p = [mpmath.mpf(1) if x == rc.INF else mpmath.mpf(0) if x == -rc.INF
                 else 1 / (1 + mpmath.exp(-mpmath.mpf(x))) for x in corner]
            b = [mpmath.fprod(q if bit else 1 - q for q, bit in zip(p, bits)) for _, bits in rows[pos]]
            for i in range(0, m.A.shape[0], 25):
                exact = mpmath.fsum(mpmath.mpf(float(a)) * q for a, q in zip(cv._vec[pos][i], b))
                assert mpmath.mpf(float(L[i, c])) <= exact <= mpmath.mpf(float(U[i, c]))


def test_passes_agree_with_the_exact_search_on_every_paper_policy():
    """passes.py (a few passes per predicate and per landmark) returns exactly the landmarks
    and orderings of exact.StateGraph (one search per candidate) on the 25 SARSOP graphs."""
    from policy_landmarks import extraction, passes
    from policy_landmarks.exact import StateGraph
    for path in sorted((ROOT / "experiments/policy_graphs").glob("*.json")):
        ctrl = extraction.controller(extraction.load(path))
        sg = StateGraph(ctrl)
        ref = set(sg.landmarks(max_size=3))
        assert set(passes.landmarks(StateGraph(ctrl), max_size=3)) == ref, path.stem
        lms = sorted(ref, key=sorted)
        assert passes.orderings(sg, lms) == sg.orderings(lms), path.stem


def _as_generic(g: dict) -> dict:
    """A paper graph rewritten in the generic format of export_landmark_graph."""
    from policy_landmarks import extraction
    out = dict(g, problem="generic", terminal_states=[i for i, s in enumerate(g["states"]) if s == "terminal"])
    hidden = {v: [] for v in extraction.hidden_vars(g)}
    obs = []
    for i, s in enumerate(g["states"]):
        if s == "terminal":
            obs.append(None)
            continue
        if g["problem"] == "tiger":
            obs.append(None)
            if s == "left":
                hidden["direction"].append(i)
            continue
        xy, bits = s.split("|")
        obs.append(xy)
        for j, c in enumerate(bits):
            if c == "1":
                hidden[f"rock{j + 1}"].append(i)
    out["hidden"], out["observable"] = hidden, obs
    out["unit"] = extraction.unit_of(g)
    return out


def test_generic_graphs_give_the_paper_landmarks():
    """The generic format (any POMDPs.jl model) reproduces the landmarks of the paper's
    Tiger and RockSample graphs, up to the names of cells and RockSample's sampled facts."""
    from policy_landmarks import extraction
    from policy_landmarks.exact import StateGraph
    for name in ("tiger-0.75", "rocksample-4-4-s1", "rocksample-5-5-s2"):
        g = extraction.load(ROOT / "experiments/policy_graphs" / f"{name}.json")
        names = lambda lms: {" | ".join(sorted(f.replace("obs(", "at(c") for f in k))  # noqa: E731
                             for k in lms if not any(f.startswith("sampled(") for f in k)}
        ref = names(StateGraph(extraction.controller(g)).landmarks(max_size=3))
        gen = names(StateGraph(extraction.controller(_as_generic(g))).landmarks(max_size=3))
        assert gen == ref, name


def test_landmark_tool_command_line_on_the_screening_example(tmp_path=None):
    """python -m policy_landmarks graph / diff on the exported screening example."""
    from policy_landmarks.__main__ import main
    base = ROOT / "examples/screening"
    out = Path(tmp_path or ROOT / "experiments" / "results" / "work" / "tests") / "screening.dot"
    out.parent.mkdir(parents=True, exist_ok=True)
    assert main(["graph", str(base / "screening.json"), "--check", "--dot", str(out)]) == 0
    assert "->" in out.read_text()
    assert main(["diff", str(base / "screening.json"), str(base / "screening-better-A.json")]) == 0


def test_review_v1_findings_stay_fixed(tmp_path=None):
    """Regressions from the independent review of tool v1: sampled() timing and share,
    graph --check when no run ends, terminal mass and degenerate priors in generic graphs,
    the size cap and bare fact names in passes.py, and a non-positive unit."""
    import json
    import pytest
    from policy_landmarks import extraction, passes, report
    from policy_landmarks.__main__ import main
    from policy_landmarks.exact import StateGraph
    F = frozenset
    mut = ROOT / "experiments/policy_graphs/mutants"
    base, m2 = extraction.load(mut / "rocksample-4-4-s1-base.json"), extraction.load(mut / "rocksample-4-4-s1-m2.json")
    row = next(r for r in report.analyse(m2)["landmarks"] if r["landmark"] == "sampled(rock4)")
    assert row["expected_steps"] is not None
    share = next(x for x in report.diff(base, m2)["only_second"] if x["landmark"] == "sampled(rock4)")
    assert abs(share["first_reaches_on"] - 0.5) < 1e-9

    work = Path(tmp_path or ROOT / "experiments" / "results" / "work" / "tests")
    work.mkdir(parents=True, exist_ok=True)
    g = json.loads((ROOT / "examples/screening/screening.json").read_text())
    for n in g["nodes"]:
        if n["kind"] != "inner":
            n["kind"] = "inner"
            g["edges"].append({"from": n["id"], "obs": "none", "to": n["id"], "p": 1.0})
    (work / "noend.json").write_text(json.dumps(g))
    assert main(["graph", str(work / "noend.json"), "--check"]) == 0

    gen = {"problem": "generic", "states": ["x", "notx", "T"], "hidden": {"x": [0]},
           "observable": [None, None, None], "terminal_states": [2], "unit": None,
           "nodes": [{"id": 0, "kind": "inner", "action": "a", "belief": "0:0.5 1:0.5"}], "edges": []}
    assert extraction.abstract(gen, {0: 0.257, 1: 0.072, 2: 0.671}) == F({"ev-x(pos1)"})   # 0.78 live
    certain = dict(gen, nodes=[{"id": 0, "kind": "inner", "action": "a", "belief": "0:1.0"}])
    assert extraction.abstract(certain, {0: 0.99, 1: 0.01}) == F({"ev-x(pos3)"})          # vs 50%
    with pytest.raises(ValueError):
        extraction.unit_of(dict(gen, unit=-1.0))

    init = F({"s"})
    fan = {"init": init, "commits": set(), "node_state": {},
           "edges": {(init, "go", str(i), F({f"at(c{i})"}), F()) for i in range(6)}
           | {(F({f"at(c{i})"}), "exit", "o", F({"terminal"}), F()) for i in range(6)}}
    sg = StateGraph(fan)
    assert set(passes.landmarks(StateGraph(fan), max_size=6, max_combos=10)) == set(sg.landmarks(max_size=6, max_combos=10))
    bare = {"init": init, "commits": set(), "node_state": {},
            "edges": {(init, "a", "1", F({"at"}), F()), (init, "b", "2", F({"at(c1)"}), F()),
                      (F({"at"}), "exit", "o", F({"terminal"}), F()),
                      (F({"at(c1)"}), "exit", "o", F({"terminal"}), F())}}
    assert set(passes.landmarks(StateGraph(bare))) == set(StateGraph(bare).landmarks())


def test_sarsop_gaps_pair_each_policy_with_the_run_that_wrote_it():
    """Audit A1: each released policy file is matched to exactly one run of its producing
    log (lower bound, node count and solve time), not to a later or earlier run."""
    sys.path.insert(0, str(ROOT / "experiments"))
    import sarsop_gaps
    gaps = sarsop_gaps.gaps()
    assert gaps["mine-9-0.85.json"]["gap"] == 10.393                 # not batch-probe's 11.05
    assert gaps["rocksample-4-4-s2.json"]["gap"] <= 1e-3             # this run converged (not 0.16)
    assert all("timing" not in v["log"] and "probe" not in v["log"] for v in gaps.values())
    assert gaps["mid/rocksample-5-7-s1.json"]["gap"] == 5.223        # RQ5's RS(5,7), from mid/
    assert all("\\" not in k + v["log"] for k, v in gaps.items())     # same keys on every OS


def test_tag_levels_are_relative_to_the_initial_belief():
    """Audit A2: Definition 2 takes each variable's prior from b0 (here 1/2, not 1/len(vars)),
    with 50% for a variable that is certain at b0 (the robot's start cell in Tag)."""
    from policy_landmarks import extraction
    F = frozenset
    g = {"problem": "tag", "states": ["1,1|1,1", "1,1|2,1", "1,1|3,1", "terminal"],
         "nodes": [{"id": 0, "kind": "inner", "action": "east", "belief": "1:0.5 2:0.5"}]}
    assert extraction.abstract(g, {0: 0.5, 1: 0.25, 2: 0.25}) == F(
        {"ev-opp1-1(unk)", "ev-opp2-1(neg1)", "ev-opp3-1(neg1)", "at(c1-1)"})
    tag = extraction.load(ROOT / "experiments/policy_graphs/large/tag.json")
    assert extraction.controller(tag)["controller_states"] == 205


def test_sampling_an_empty_cell_earns_nothing():
    """Audit A3: RockSample.jl rewards a sample only at a rock (else the step penalty, 0)."""
    from policy_landmarks import extraction
    g = {"problem": "rocksample", "states": ["1,1|1", "1,1|0"], "rock_at": {"2-1": "rock1"}}
    node = {"action": extraction.RS_SAMPLE, "belief": "0:0.5 1:0.5"}
    assert extraction._reward(g, node) == 0.0
    assert extraction._reward(dict(g, rock_at={"1-1": "rock1"}), node) == 5.0
    m5 = extraction.load(ROOT / "experiments/policy_graphs/mutants/rocksample-5-5-s1-m5.json")
    assert round(extraction.policy_value(m5), 3) == 14.899


def test_sampled_commitments_are_kept_and_enumerated_in_full():
    """Audit B5: sampled(R) disjunctions are commitments, as chose(a) ones: kept, and
    enumerated beyond max_size."""
    sys.path.insert(0, str(ROOT / "experiments"))
    import run_paper
    from policy_landmarks import passes, report
    from policy_landmarks.exact import StateGraph
    F = frozenset
    assert run_paper.interpretable("sampled(rock10) | sampled(rock11)")
    assert report.kept(F({"sampled(rock10)", "sampled(rock11)"}))
    init = F({"s"})
    fan = {"init": init, "commits": set(), "node_state": {},
           "edges": {(init, "go", str(i), F({f"at(c{i})"}), F({f"sampled(r{i})"})) for i in range(4)}
           | {(F({f"at(c{i})"}), "exit", "o", F({"terminal"}), F()) for i in range(4)}}
    every = F(f"sampled(r{i})" for i in range(4))
    assert every in StateGraph(fan).landmarks(max_size=3)
    assert every in passes.landmarks(StateGraph(fan), max_size=3)


def test_greedy_orderings_survive_many_parallel_edges():
    """Audit A6: 128 parallel edges into B must not overflow the int8 edge count, which
    reported the false greedy-necessary ordering at(a) < at(b)."""
    from policy_landmarks import passes
    from policy_landmarks.exact import StateGraph
    F = frozenset
    s, a, b = F({"s"}), F({"at(a)"}), F({"at(b)"})
    chain = {"init": s, "commits": set(), "node_state": {},
             "edges": {(s, "go", str(i), b, F()) for i in range(128)}
             | {(s, "go", "x", a, F()), (a, "go", "o", b, F()), (b, "exit", "o", F({"terminal"}), F())}}
    sg = StateGraph(chain)
    lms = [a, b, F({"done"})]
    assert passes.orderings(sg, lms) == sg.orderings(lms)


def test_diff_orderings_step_times_and_lossy_graphs():
    """Audit A5, B25, A11: diff reports only natural orderings between shared landmarks
    that one policy guarantees and the other does not (each checked by the exact search),
    not diagram edges; step times are averaged over the runs that end; a lossy graph's
    P(a run ends) is at most 1 and comes with a warning."""
    from policy_landmarks import extraction, report
    from policy_landmarks.exact import StateGraph
    ex, pg = ROOT / "examples/screening", ROOT / "experiments/policy_graphs"
    d = report.diff(extraction.load(ex / "screening.json"), extraction.load(ex / "screening-better-A.json"))
    assert d["orderings_only_first"] == d["orderings_only_second"] == []    # was ev-sick(2) < chose
    g1, g2 = extraction.load(pg / "rocksample-5-5-s3.json"), extraction.load(pg / "variants/rocksample-5-5-s3-g0.90.json")
    d = report.diff(g1, g2)
    sg1, sg2 = (StateGraph(extraction.controller(g)) for g in (g1, g2))
    for first, second, lines in ((sg1, sg2, d["orderings_only_first"]), (sg2, sg1, d["orderings_only_second"])):
        assert lines
        for o in lines:
            u, v = (frozenset(x.split(" | ")) for x in o.split(" < "))
            assert first.natural(u, v) and not second.natural(u, v), o
    m2 = extraction.load(pg / "mutants/rocksample-4-4-s1-m2.json")          # half of its runs never end
    steps = {r["landmark"]: r["expected_steps"] for r in report.analyse(m2)["landmarks"]}
    assert (steps["at(c2-1)"], steps["ev-rock3(neg3)"], steps["at(c3-1)"]) == (5.0, 6.5, 7.5)   # not 3.5, 5, 6
    mine = report.analyse(extraction.load(pg / "mine-9-0.85.json"))          # solves to 1.000005
    assert mine["p_terminate"] == 1.0 and "0.2619 of runs end within 1210 steps" in mine["warnings"][0]


def test_lossy_warning_covers_every_logged_lossy_merge():
    """A lossy merge that is not a self-loop also triggers the P(end) check (qmdp/mine-4's
    merge relabelled as one into a longer loop), and a graph without merge logs says so."""
    from policy_landmarks import extraction, report
    pg = ROOT / "experiments/policy_graphs"
    g = extraction.load(pg / "qmdp/mine-4-0.85.json")
    g["merges"] = g["merges"] | {"lossy_self_loops": 0}
    assert "lossy graph" in report.analyse(g)["warnings"][0]
    w = report.analyse(extraction.load(pg / "longer-solves/mine-9-0.85-long.json"))["warnings"][0]
    assert "an unlogged number of beliefs" in w and "None" not in w


def test_fixed_witness_finds_four_pairs_that_reorder_the_same_evidence():
    """RQ4: of the 12 within-1% RockSample pairs whose resolution orders differ, only 4
    reorder the same evidence events (the other policy reaches the first one's own
    resolving facts in the other order on some ending runs); all on rocksample-5-5-s3."""
    sys.path.insert(0, str(ROOT / "experiments"))
    import run_paper
    s = run_paper.exp_difference_outcomes()["summary"]["order_differs"]
    pairs = [f"rocksample-5-5-s3: {x}" for x in ("base vs g0.90", "g0.90 vs g0.99", "g0.90 vs t10", "g0.90 vs t30")]
    assert s["pairs"] == 12 and s["same_events"] == pairs
    assert set(s["reversed"]) <= set(pairs) and len(s["reversed"]) == 3
    # a share below 1 is not a reordering when the other runs reach neither fact
    F = frozenset
    g = {"nodes": [{"id": 0, "kind": "inner"}, {"id": 1, "kind": "inner"}, {"id": 2, "kind": "inner"},
                   {"id": 3, "kind": "commit_end"}],
         "edges": [{"from": 0, "to": 1, "p": 0.5}, {"from": 0, "to": 2, "p": 0.5},
                   {"from": 1, "to": 3, "p": 1.0}, {"from": 2, "to": 3, "p": 1.0}]}
    neither = {"node_state": {0: F(), 1: F({"v"}), 2: F(), 3: F()}}
    assert run_paper._p_before(g, neither, F({"v"}), F({"w"})) == 0.5
    assert run_paper._reorders(g, neither, F({"v"}), F({"w"})) is None
    swapped = {"node_state": {0: F(), 1: F({"v"}), 2: F({"w"}), 3: F()}}
    assert run_paper._reorders(g, swapped, F({"v"}), F({"w"})) == {"v_first": 0.5, "w_first": 0.5}


def test_graph_warns_about_skipped_observations(tmp_path):
    """The exporter records observations of positive probability below 1e-12 that it
    skipped; graph warns that the landmarks then hold only on runs that take none."""
    import contextlib
    import io
    import json
    from policy_landmarks.__main__ import main
    work = tmp_path
    g = json.loads((ROOT / "examples/screening/screening.json").read_text())
    for skipped, warned in (({"count": 1, "mass": 1e-16, "max": 1e-16}, True),
                            ({"count": 0, "mass": 0.0, "max": 0.0}, False)):
        (work / "skipped.json").write_text(json.dumps(g | {"skipped": skipped}))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            assert main(["graph", str(work / "skipped.json")]) == 0
        assert ("skipped 1 observations" in out.getvalue()
                and "no skipped observation" in out.getvalue()) == warned


def test_skip_check_replays_beliefs_through_the_exporter_models():
    """skip_check: archived Tiger, Sensor, Mine, RockSample and Tag graphs skip no observation
    and their edge probabilities match the replayed beliefs; relabelling the root's second
    edge of Tag to an observation its belief rules out is found twice (an impossible edge, and
    the real observation, now without an edge)."""
    sys.path.insert(0, str(ROOT / "experiments"))
    import run_paper
    from policy_landmarks import extraction
    pg = ROOT / "experiments/policy_graphs"
    for name in ("tiger-0.85", "sensor-0.8", "mine-4-0.85", "rocksample-4-4-s1", "large/tag"):
        g = extraction.load(pg / f"{name}.json")
        r = run_paper._skip_scan(g)
        assert r["skipped"] == r["impossible_edges"] == 0 and r["max_edge_p_diff"] < 1e-12, name
    e = g["edges"][1]
    assert e["from"] == 0 and e["obs"] == "(2, 1, 1)"
    g["edges"][1] = e | {"obs": "(3, 1, 1)"}
    r = run_paper._skip_scan(g)
    assert r["impossible_edges"] == 1 and r["skipped"] == 1 and abs(r["skipped_max_p"] - e["p"]) < 1e-12

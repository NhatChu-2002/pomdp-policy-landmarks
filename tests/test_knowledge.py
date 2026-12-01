"""Checks for the knowledge view (extraction.knowledge_graph): what the policy knows about
the hidden state it started in. Run from the repository root: python -m pytest tests"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from policy_landmarks import extraction as X  # noqa: E402
from policy_landmarks.exact import StateGraph  # noqa: E402

GRAPHS = ROOT / "experiments" / "policy_graphs"
EPS = 0.05


def load(name):
    return X.load(GRAPHS / f"{name}.json")


def knowledge(name):
    g = X.knowledge_graph(load(name), EPS)
    return g, StateGraph(X.controller(g, eps=EPS))


def test_static_models_are_not_unfolded():
    # Tiger, Sensor, Channel, and Mine never change the hidden state: nothing is set
    for name in ("tiger-0.85", "sensor-0.9", "channel-3-0.85", "mine-4-0.85"):
        g = load(name)
        assert X.set_steps(g) == {} and X.knowledge_graph(g, EPS) is g


def test_only_sampling_sets_a_rock():
    # every detected set step is a sample at a rock's cell that makes a possibly good rock bad,
    # and every such sample is detected
    g = load("rocksample-4-4-s1")
    sets = X.set_steps(g)
    nodes = {n["id"]: n for n in g["nodes"]}
    for i, s in sets.items():
        assert nodes[i]["action"] == X.RS_SAMPLE and set(s.values()) == {0.0}
    for n in g["nodes"]:
        if n["action"] != X.RS_SAMPLE or n["kind"] != "inner":
            continue
        cell = next(f for f in X.abstract(g, X._belief(n)) if f.startswith("at("))[4:-1]
        rock = g["rock_at"].get(cell)
        if rock and X.marginals(g, X._belief(n))[rock] > 1e-9:
            assert rock in sets.get(n["id"], {}), (n["id"], rock)


def test_unfolding_keeps_the_chain():
    # same chance of ending and same value: the unfolded chain has the policy's runs
    g = load("rocksample-4-4-s1")
    k = X.knowledge_graph(g, EPS)
    assert len(k["nodes"]) >= len(g["nodes"]) and k["nodes"][0]["id"] == 0
    assert abs(X.p_end(g)[0] - X.p_end(k)[0]) < 1e-12
    assert abs(X.policy_value(g) - X.policy_value(k)) < 1e-9


def test_kept_value_is_the_value_before_sampling():
    g = load("rocksample-4-4-s1")
    k = X.knowledge_graph(g, EPS)
    by_id = {n["id"]: n for n in k["nodes"]}
    sets = X.set_steps(g)
    for e in k["edges"]:
        a, b = by_id[e["from"]], by_id[e["to"]]
        for v in sets.get(a["policy_node"], {}):
            if v not in a["kept"]:   # first setting step on this path
                before = X.marginals(g, X._belief(a))[v]
                assert b["kept"][v] == X._known(before, EPS)


def test_controller_refuses_an_unfolded_view():
    try:
        X.controller(load("rocksample-4-4-s1"), eps=EPS)
    except ValueError:
        return
    raise AssertionError("knowledge view built without keeping sampled rocks")


def test_unfolded_graph_rejects_another_eps():
    # the kept facts were read at EPS; reading the beliefs at another eps would mix thresholds
    k = X.knowledge_graph(load("rocksample-4-4-s1"), EPS)
    try:
        X.controller(k, eps=0.001)
    except ValueError:
        return
    raise AssertionError("controller mixed two confidence thresholds")


def test_tiger_knows_the_side_either_way():
    _, sg = knowledge("tiger-0.85")
    assert sg.is_landmark(["kn-direction(K)", "kn-direction(Knot)"])
    assert not sg.is_landmark(["kn-direction(K)"]) and not sg.is_landmark(["kn-direction(Knot)"])


def test_rover_finds_out_each_rock_in_order():
    # the hand-written controller's 'k-rock(good) | k-rock(bad)', now from SARSOP's policy
    _, sg = knowledge("rocksample-4-4-s1")
    lm = {r: frozenset({f"kn-{r}(K)", f"kn-{r}(Knot)"}) for r in ("rock1", "rock2", "rock3", "rock4")}
    for r, k in lm.items():
        assert sg.is_landmark(k), r
        assert not sg.is_landmark([f"kn-{r}(Knot)"]), r   # a good rock is sampled, not ruled out
    for a, b in (("rock4", "rock3"), ("rock3", "rock1"), ("rock1", "rock2")):
        assert sg.natural(lm[a], lm[b]), (a, b)


def test_evidence_levels_unchanged():
    # the evidence view (no eps) does not unfold and keeps its landmarks
    g = load("rocksample-4-4-s1")
    sg = StateGraph(X.controller(g))
    assert sg.is_landmark(["ev-rock3(neg3)"])


if __name__ == "__main__":
    for name, f in list(globals().items()):
        if name.startswith("test_"):
            f()
            print("ok", name)

"""Controllers extracted from a solved policy (no hand-writing, no sampling).

pomdp/extract_policy_graph.jl enumerates every belief a SARSOP policy reaches
from the initial belief, following the policy's action and every observation
with nonzero probability. This module abstracts each belief into graded
evidence facts and compiles the resulting controller graph into PDDL:

  ev-V(lvl)    evidence about hidden variable V: unk, or posK / negK, the log-odds
               of V's first value in units of one observation (Tiger) or binned
               at |lo| = 0.5, 2.5, 4.5 (RockSample, whose sensor accuracy varies)
  at(cell)     the observable robot position (RockSample)
  sampled(R)   the policy sampled rock R           (commitment, add-only)
  chose(A)     the policy took terminal decision A (commitment, e.g. open a door)
  done         the episode ended

Each controller edge becomes one action whose precondition is the full
abstract source state. Every positive-probability execution of the policy is
therefore a plan, so every landmark of the task holds on every execution
(the controller over-approximates the policy; it is exact when the abstraction
keeps reachable beliefs apart).
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np

BINS = (0.5, 2.5, 4.5)       # |log-odds| thresholds for evidence levels 1, 2, 3
EPS = 1e-9
RS_SAMPLE = "1"              # RockSample.jl: 1 sample, 2-5 move N/E/S/W, 5+i check rock i


def level(p: float, unit: float | None = None, prior: float = 0.5, bins: tuple = BINS) -> str:
    """Evidence level of P(first value) = p: log-odds relative to the prior,
    in units of `unit` (one observation), else binned."""
    p = min(1 - EPS, max(EPS, p))
    lo = math.log(p / (1 - p)) - math.log(prior / (1 - prior))
    k = min(9, round(abs(lo) / unit)) if unit else sum(abs(lo) >= b for b in bins)
    return "unk" if k == 0 else ("pos" if lo > 0 else "neg") + str(k)


def unit_of(g: dict) -> float | None:
    """Tiger, Sensor: one observation's log-odds, so level k = k net consistent readings.
    A generic graph may give its own unit."""
    if g["problem"] in ("tiger", "sensor", "probe"):
        return math.log(g["p_correct"] / (1 - g["p_correct"]))
    if g["problem"] == "generic":
        unit = g.get("unit")
        if unit is not None and not unit > 0:
            raise ValueError(f"unit must be the positive log-odds of one reading, got {unit}")
        return unit
    return None


def _belief(node) -> dict:
    return {int(i): float(p) for i, p in (t.split(":") for t in node["belief"].split())}


def load(path: Path) -> dict:
    return json.loads(Path(path).read_text())


def hidden_vars(g: dict) -> list:
    if g["problem"] == "generic":
        return list(g["hidden"])
    if g["problem"] == "tiger":
        return ["direction"]                       # pos = tiger left
    if g["problem"] == "sensor":
        return ["sensor-a", "sensor-b"]            # pos = sensor ok
    if g["problem"] == "probe":
        return [f"v{i + 1}" for i in range(g["k"])]  # pos = this value is the hidden one
    if g["problem"] == "tag":                      # pos = the opponent is in this cell
        cells = sorted({s.split("|")[1] for s in g["states"] if s != "terminal"})
        return [f"opp{c.replace(',', '-')}" for c in cells]
    k = len(next(s for s in g["states"] if s != "terminal").split("|")[1])
    return [f"rock{i + 1}" for i in range(k)]      # pos = rock good


def abstract(g: dict, belief: dict, bins: tuple = BINS, eps: float | None = None) -> frozenset:
    """Abstract facts of a belief. Default: graded evidence levels ev-V(level), relative to
    V's probability at the initial belief (node 0; Definition 2), or to 50% for a variable
    that is certain there. With `eps`, the knowledge view instead: kn-V(K) if P(V) >= 1 - eps
    (the policy knows V), kn-V(Knot) if P(V) <= eps (it knows not V), else kn-V(U)."""
    if g["problem"] == "generic":
        return _abstract_generic(g, belief, bins, eps)
    states = g["states"]
    if all(states[i] == "terminal" for i in belief):
        return frozenset({"terminal"})
    marg, cells = _marginals(g, belief)
    assert len(cells) <= 1, "robot position is observable in RockSample and Tag"
    if eps is not None:
        facts = {f"kn-{v}({'K' if marg[v] >= 1 - eps else 'Knot' if marg[v] <= eps else 'U'})"
                 for v in marg}
    else:
        prior = {v: q if 1e-6 < q < 1 - 1e-6 else 0.5
                 for v, q in _marginals(g, _belief(g["nodes"][0]))[0].items()}
        facts = {f"ev-{v}({level(marg[v], unit_of(g), prior[v], bins)})" for v in marg}
    return frozenset(facts | {f"at(c{xy.replace(',', '-')})" for xy in cells})


def _marginals(g: dict, belief: dict) -> tuple:
    """({hidden variable: P(its first value)}, {observable robot cells}) of a belief."""
    states = g["states"]
    vars_ = hidden_vars(g)
    marg = dict.fromkeys(vars_, 0.0)
    cells = set()
    for i, p in belief.items():
        s = states[i]
        if g["problem"] == "tiger":
            marg["direction"] += p if s == "left" else 0.0
            continue
        if g["problem"] == "probe":
            if s in marg:
                marg[s] += p
            continue
        if g["problem"] == "tag":
            robot, opp = s.split("|")
            cells.add(robot)
            marg[f"opp{opp.replace(',', '-')}"] += p
            continue
        if g["problem"] == "sensor":
            if s != "done":
                marg["sensor-a"] += p if s.startswith("a-ok") else 0.0
                marg["sensor-b"] += p if s.endswith("b-ok") else 0.0
            continue
        xy, bits = s.split("|")
        cells.add(xy)
        for j, c in enumerate(bits):
            marg[f"rock{j + 1}"] += p if c == "1" else 0.0
    return marg, cells


def _abstract_generic(g: dict, belief: dict, bins: tuple, eps: float | None) -> frozenset:
    """abstract() for a graph exported by export_landmark_graph (pomdp/extract_policy_graph.jl):
    g["hidden"] maps each binary hidden variable to the indices of the states where it is
    true, g["observable"] gives each state's observable label (or null), and
    g["terminal_states"] lists the terminal states. Levels are relative to the variable's
    probability at the initial belief (Definition 2), or to 50% for a variable that is
    certain there (prior 0 or 1, from which relative log-odds would not be finite).
    Probabilities are taken over the non-terminal states of the belief, which can carry
    terminal mass when an episode may end unobserved."""
    terminal = set(g.get("terminal_states", []))
    if all(i in terminal for i in belief):
        return frozenset({"terminal"})
    if "_true" not in g:                          # cache: state index sets and priors
        g["_true"] = {v: set(ix) for v, ix in g["hidden"].items()}
        b0 = {i: p for i, p in _belief(g["nodes"][0]).items() if i not in terminal}
        z0 = sum(b0.values())
        g["_prior"] = {v: (lambda q: q if 1e-6 < q < 1 - 1e-6 else 0.5)(
            sum(p for i, p in b0.items() if i in ix) / z0) for v, ix in g["_true"].items()}
    live = {i: p for i, p in belief.items() if i not in terminal}
    z = sum(live.values())
    marg = {v: sum(p for i, p in live.items() if i in ix) / z for v, ix in g["_true"].items()}
    labels = {g["observable"][i] for i in belief if i not in terminal and g["observable"][i] is not None}
    assert len(labels) <= 1, f"the observable part must be known in every belief, got {labels}"
    if eps is not None:
        facts = {f"kn-{v}({'K' if marg[v] >= 1 - eps else 'Knot' if marg[v] <= eps else 'U'})"
                 for v in marg}
    else:
        unit = unit_of(g)
        facts = {f"ev-{v}({level(marg[v], unit, g['_prior'][v], bins)})" for v in marg}
    return frozenset(facts | {f"obs({_san(x)})" for x in labels})


SET_TOL = 1e-6   # exported beliefs keep E[P(V)] over an observation to 3.2e-8 on the 25 graphs


def marginals(g: dict, belief: dict) -> dict | None:
    """{hidden variable: P(its first value)} of a belief, or None for a terminal belief."""
    if g["problem"] == "generic":
        terminal = set(g.get("terminal_states", []))
        live = {i: p for i, p in belief.items() if i not in terminal}
        if not live:
            return None
        z = sum(live.values())
        return {v: sum(p for i, p in live.items() if i in set(ix)) / z for v, ix in g["hidden"].items()}
    if all(g["states"][i] == "terminal" for i in belief):
        return None
    return _marginals(g, belief)[0]


def set_steps(g: dict) -> dict:
    """{node id: {hidden variable: the value 0 or 1 its action sets it to}}.

    Bayes' rule keeps each variable's expected probability over the next observation
    (a martingale), so a step whose observations change it on average has changed the
    variable itself: in our benchmarks, RockSample's sample action, which makes a good
    rock bad. Steps with an end node among their successors are not tested. A change
    that does not set the variable to 0 or 1 for every observation is an error: the
    knowledge view below can only keep a variable's value through a step that sets it."""
    nodes = {n["id"]: n for n in g["nodes"]}
    marg = {i: marginals(g, _belief(n)) for i, n in nodes.items()}
    out: dict = {}
    for e in g["edges"]:
        out.setdefault(e["from"], []).append(e)
    sets: dict = {}
    for i, es in out.items():
        succ = [(e["p"], marg[e["to"]]) for e in es]
        if marg[i] is None or any(m is None for _, m in succ):
            continue
        z = sum(p for p, _ in succ)
        for v, before in marg[i].items():
            if abs(sum(p * m[v] for p, m in succ) / z - before) <= SET_TOL:
                continue
            after = {round(m[v], 9) for _, m in succ}
            if len(after) != 1 or not after <= {0.0, 1.0}:
                raise ValueError(f"{v} changes at node {i} without being set to 0 or 1 ({sorted(after)})")
            sets.setdefault(i, {})[v] = after.pop()
    return sets


def _known(p: float, eps: float) -> str:
    return "K" if p >= 1 - eps else "Knot" if p <= eps else "U"


def knowledge_graph(g: dict, eps: float) -> dict:
    """The policy graph for the knowledge view at `eps`: what the policy knows about the
    hidden state it started in. A step that sets a variable (set_steps) does not tell
    the policy anything about that variable's value before the step, so from then on the
    variable keeps the K / Knot / U it had just before (a sampled good rock stays
    'known good', not 'known bad'). That kept value depends on the path, so we unfold
    the graph into nodes (policy node, kept values): a Markov chain with the same runs
    and probabilities, whose node 0 is the root. Returns g itself if nothing is set."""
    if g.get("knowledge_eps") is not None:
        if g["knowledge_eps"] != eps:
            raise ValueError("graph already unfolded for another eps")
        return g
    sets = set_steps(g)
    if not sets:
        return g
    nodes = {n["id"]: n for n in g["nodes"]}
    out: dict = {}
    for e in g["edges"]:
        out.setdefault(e["from"], []).append(e)
    ids, queue, new_nodes, new_edges, head = {(0, frozenset()): 0}, [(0, frozenset())], [], [], 0
    while head < len(queue):
        key = queue[head]
        head += 1
        n, kept = key
        new_nodes.append({**nodes[n], "id": ids[key], "policy_node": n, "kept": dict(kept)})
        known = dict(kept)
        if n in sets:
            m = marginals(g, _belief(nodes[n]))
            known |= {v: _known(m[v], eps) for v in sets[n] if v not in known}
        after = frozenset(known.items())
        for e in out.get(n, []):
            k2 = (e["to"], after)
            if k2 not in ids:
                ids[k2] = len(ids)
                queue.append(k2)
            new_edges.append({**e, "from": ids[key], "to": ids[k2]})
    return {**g, "nodes": new_nodes, "edges": new_edges, "knowledge_eps": eps,
            "policy_nodes": len(nodes), "set_steps": {str(i): s for i, s in sets.items()}}


def controller(g: dict, bins: tuple = BINS, eps: float | None = None) -> dict:
    """Quotient of the policy graph under the abstraction. For the knowledge view (eps),
    pass knowledge_graph(g, eps) when some step sets a hidden variable."""
    if eps is not None and g.get("knowledge_eps") not in (None, eps):
        raise ValueError("graph already unfolded for another eps")
    if eps is not None and g.get("knowledge_eps") is None and set_steps(g):
        raise ValueError("a step sets a hidden variable: pass knowledge_graph(g, eps)")
    nodes = {n["id"]: n for n in g["nodes"]}
    state = {i: abstract(g, _belief(n), bins, eps) for i, n in nodes.items()}
    for i, n in nodes.items():               # knowledge view: values kept through a setting step
        if eps is not None and n.get("kept") and state[i] != {"terminal"}:
            state[i] = frozenset({f for f in state[i] if f.split("(")[0] not in {f"kn-{v}" for v in n["kept"]}}
                                 | {f"kn-{v}({x})" for v, x in n["kept"].items()})
    edges, node_effects = set(), {}
    for e in g["edges"]:
        src, a = state[e["from"]], nodes[e["from"]]["action"]
        effect = set()
        if g["problem"] == "rocksample" and a == RS_SAMPLE:
            cell = next(f for f in src if f.startswith("at("))[4:-1]
            if cell in g["rock_at"]:             # sampling an empty cell changes nothing (reward 0)
                effect.add(f"sampled({g['rock_at'][cell]})")
        if effect:                                # the node's action has it on every edge
            node_effects[e["from"]] = frozenset(effect)
        edges.add((src, a, e["obs"], state[e["to"]], frozenset(effect)))
    commits = {(state[i], n["action"]) for i, n in nodes.items() if n["kind"] == "commit_end"}
    return {"init": state[0], "edges": edges, "commits": commits, "node_state": state,
            "node_effects": node_effects,
            "policy_nodes": len(nodes), "policy_edges": len(g["edges"]),
            "controller_states": len(set(state.values()))}


def _chain(g: dict):
    """Node ids, their index, and the transition matrix of the policy graph."""
    ids = [n["id"] for n in g["nodes"]]
    ix = {i: k for k, i in enumerate(ids)}
    P = np.zeros((len(ids), len(ids)))
    for e in g["edges"]:
        P[ix[e["from"]], ix[e["to"]]] += e["p"]
    return ids, ix, P


def first_hit(g: dict, value: dict) -> tuple[float, float | None]:
    """Run the policy's Markov chain from the root until it first enters a node of
    `value` (node id -> number) or an end node. Returns E[value of that node] and
    E[steps to it], the latter weighted by value (so with 0/1 values it is the
    expected time to the target given that the target is reached; with the values
    of p_end it is the expected time given that the run ends)."""
    ids, h, m = _first_hit_all(g, value)
    return float(h[0]), (float(m[0] / h[0]) if h[0] > 1e-12 else None)


def p_end(g: dict) -> dict:
    """{node id: probability that a run from that node reaches an end node}."""
    ids, h, _ = _first_hit_all(g, {n["id"]: 1.0 for n in g["nodes"] if n["kind"] != "inner"})
    return dict(zip(ids, h.tolist()))


def _first_hit_all(g: dict, value: dict) -> tuple:
    """first_hit from every node: node ids (root first), E[value], E[steps x value]."""
    ids, ix, P = _chain(g)
    v = np.array([value.get(i, 0.0) for i in ids])
    free = np.array([n["kind"] == "inner" and n["id"] not in value for n in g["nodes"]])
    # Free nodes that can reach a nonzero target; elsewhere h = m = 0. Restricted to
    # them, I - P is invertible because every such node is transient.
    live = (v != 0) & ~free
    while True:
        grow = free & ~live & (P[:, live].sum(axis=1) > 0)
        if not grow.any():
            break
        live |= grow
    R = np.flatnonzero(free & live)
    h, m = np.where(free, 0.0, v), np.zeros(len(ids))
    if len(R):
        A = np.eye(len(R)) - P[np.ix_(R, R)]
        h[R] = np.linalg.solve(A, P[R] @ np.where(free, 0.0, v))
        m[R] = np.linalg.solve(A, P[R] @ h)
    return ids, h, m


def p_end_within(g: dict, steps: int) -> float:
    """Probability that the policy reaches an end node within `steps` steps."""
    _, _, P = _chain(g)
    end = np.array([n["kind"] != "inner" for n in g["nodes"]])
    x = np.zeros(len(end)); x[0] = 1.0
    for _ in range(steps):
        x = x @ P + np.where(end, x, 0.0)        # end nodes have no edges: keep their mass
    return float(x[end].sum())


def _reward(g: dict, node: dict) -> float:
    """Expected immediate reward of the node's action under its belief (models in extract_policy_graph.jl)."""
    b, states, a = _belief(node), g["states"], node["action"]
    if g["problem"] == "tiger":
        return -1.0 if a == "listen" else sum(p * (-100.0 if states[i] == a else 10.0) for i, p in b.items())
    if g["problem"] == "tag":
        if a != "tag":
            return -1.0
        return sum(p * (10.0 if states[i].split("|")[0] == states[i].split("|")[1] else -10.0)
                   for i, p in b.items() if states[i] != "terminal")
    if g["problem"] in ("sensor", "probe"):
        if not a.startswith("commit"):
            return -1.0
        right = sum(p for i, p in b.items() if a == f"commit-{states[i]}")
        return 20.0 * right - 20.0 * (1 - right)
    if a != RS_SAMPLE:                           # RockSample: moves and checks are free
        return 0.0
    total = 0.0
    for i, p in b.items():
        xy, bits = states[i].split("|")
        rock = g["rock_at"].get(xy.replace(",", "-"))
        if not rock:                             # RockSample.jl: an empty cell earns the step penalty, 0
            continue
        total += p * (20.0 if bits[int(rock[4:]) - 1] == "1" else -10.0)
    return total


def policy_value(g: dict, gamma: float = 0.95) -> float:
    """Exact discounted value of the extracted graph at the initial belief.
    Tiger restarts from the initial belief after a door is opened; RockSample earns
    10 for exiting (an edge into the terminal node)."""
    ids, ix, P = _chain(g)
    kind = np.array([n["kind"] for n in g["nodes"]])
    r = np.array([_reward(g, n) if n["kind"] != "terminal" else 0.0 for n in g["nodes"]])
    if g["problem"] == "rocksample":
        r += 10.0 * P[:, kind == "terminal"].sum(axis=1)
    if g["problem"] == "tiger":
        P[kind == "commit_end", 0] = 1.0         # the next episode starts from b0 (node 0)
    return float(np.linalg.solve(np.eye(len(ids)) - gamma * P, r)[0])


def landmark_timeline(g: dict, ctrl: dict, facts: frozenset) -> dict:
    """For a landmark (abstract facts, any of which suffices): P(the policy reaches it),
    expected steps until it first holds, and how often each fact is the one reached."""
    hits = {i: s & facts for i, s in ctrl["node_state"].items() if s & facts}
    p, steps = first_hit(g, dict.fromkeys(hits, 1.0))
    split = {f: first_hit(g, {i: float(f in h) for i, h in hits.items()})[0] for f in sorted(facts)}
    return {"p_reach": round(p, 6), "expected_steps": None if steps is None else round(steps, 3),
            "first_reached": {f: round(q, 4) for f, q in split.items() if q > 0}}


def _atom(f: str) -> str:
    return f"({f.replace('(', ' ').rstrip(')')})" if "(" in f else f"({f})"


def to_pddl(ctrl: dict, name: str) -> tuple[str, str]:
    """One action per controller edge; preconditions are the full source state."""
    actions = []
    for i, (s, a, o, t, extra) in enumerate(sorted(ctrl["edges"], key=str)):
        if "terminal" in t:
            eff = ["(done)"]
        else:
            eff = [_atom(f) for f in sorted(t - s)] + [f"(not {_atom(f)})" for f in sorted(s - t)]
        eff += [_atom(f) for f in sorted(extra)]
        actions.append(_action(f"e{i}-a{_san(a)}-o{_san(o)}", s, eff))
    # A commitment adds chose(a); a separate finish action needs it to add done, so the
    # translator keeps chose facts (it drops facts that no action or goal needs).
    # Deleting the source state stops every policy step after a commitment.
    for j, (s, a) in enumerate(sorted(ctrl["commits"], key=str)):
        actions.append(_action(f"c{j}-{_san(a)}", s, [_atom(f"chose({_san(a)})")]
                               + [f"(not {_atom(f)})" for f in sorted(s)]))
    for a in sorted({_san(a) for _, a in ctrl["commits"]}):
        actions.append(_action(f"finish-{a}", frozenset({f"chose({a})"}), ["(done)"]))

    facts = set(ctrl["init"])
    for s, _, _, t, extra in ctrl["edges"]:
        facts |= s | t | extra
    facts |= {f"chose({_san(a)})" for _, a in ctrl["commits"]}
    facts.discard("terminal")
    unary = sorted({f.split("(")[0] for f in facts if "(" in f})
    zero = sorted({f for f in facts if "(" not in f} | {"done"})
    objs = sorted({f.split("(")[1].rstrip(")") for f in facts if "(" in f})
    domain = "\n".join([
        f"(define (domain {name})",
        "  (:requirements :strips)",
        "  (:predicates " + " ".join(f"({p} ?x)" for p in unary)
        + " " + " ".join(f"({z})" for z in zero) + ")",
        *actions, ")"])
    problem = "\n".join([
        f"(define (problem p-{name}) (:domain {name})",
        f"  (:objects {' '.join(objs)})",
        "  (:init " + " ".join(_atom(f) for f in sorted(ctrl["init"])) + ")",
        "  (:goal (done)))"])
    return domain, problem


def _action(name: str, pre: frozenset, eff: list) -> str:
    precond = " ".join(_atom(f) for f in sorted(pre) if f != "terminal")
    return (f"  (:action {name} :parameters ()\n    :precondition (and {precond})\n"
            f"    :effect (and {' '.join(eff)}))")


def _san(x) -> str:
    return "".join(c if c.isalnum() else "-" for c in str(x)).lower()

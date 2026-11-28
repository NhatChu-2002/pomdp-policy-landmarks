"""Landmarks and orderings of a compiled controller by a few passes over its state graph.

exact.StateGraph decides each candidate fact set by its own search, so its cost grows with
the number of candidates times the graph size. This module computes the same answers with
passes over the graph, one per predicate group and one per landmark; a predicate group of
k facts still costs up to 2^k subsets, as in the reference:

- Disjunctions over one predicate (belief levels, knowledge, commitments). For every state
  we keep the minimal sets of that predicate's facts that some path from the start has
  visited (an antichain; a superset is dominated, since a set that meets it meets every
  subset's supersets too). A disjunction is a landmark iff it meets every minimal visited
  set at the goal, so the minimal landmarks are the minimal hitting sets of those sets.
  Single facts are hitting sets of size one.
- Single facts, all at once: the facts that hold on every path to each state (a
  must-analysis with bitsets); the single-fact landmarks are those at every goal state.
- Other predicates (robot cells), whose visited sets could grow large: each disjunction of
  2 to `max_size` facts is tested by StateGraph's search, as before.
- Orderings, one search per landmark instead of one per pair. Natural A < B fails iff
  some goal-reaching state with a fact of B is entered from states that avoided A, so one
  search through the states without A finds every B it fails for. Greedy-necessary A < B
  fails iff a state without B and without A, reached without B, has a successor with B
  that can reach the goal; one search through the states without B, per B, collects the
  states just before B, and A must meet every one of them.

Same definitions and results as StateGraph (tests/test_pipeline.py checks every policy of
the paper), which stays the reference implementation.
"""

from __future__ import annotations

from collections import deque
from itertools import combinations
from math import comb

from .exact import StateGraph

COMPLETE = ("ev-", "kn-", "chose")        # predicates whose disjunctions are enumerated in full


def _pred(fact: str) -> str:
    return fact.split("(")[0] if "(" in fact else fact


def visited_antichains(sg: StateGraph, group: list) -> list:
    """For each state, the minimal sets (bitmasks over `group`) of facts of `group` that
    some path from the start to that state has visited, the state included."""
    bit = {f: 1 << i for i, f in enumerate(group)}
    mask = [sum(bit[f] for f in fs if f in bit) for fs in sg.facts]
    sets: list = [[] for _ in sg.states]
    sets[0] = [mask[0]]
    queue, queued = deque([0]), {0}
    while queue:
        u = queue.popleft()
        queued.discard(u)
        for v in sg.succ[u]:
            if v not in sg.alive:
                continue                          # only paths that can still end matter
            changed = False
            for s in sets[u]:
                t = s | mask[v]
                if any(x & t == x for x in sets[v]):
                    continue                      # t contains a known minimal set
                sets[v] = [x for x in sets[v] if x & t != t] + [t]
                changed = True
            if changed and v not in queued:
                queued.add(v)
                queue.append(v)
    return sets


def must_facts(sg: StateGraph) -> tuple:
    """(names, masks): masks[v] is the set (a bitmask over `names`) of facts that hold at
    some state on every path from the start to v, v included. A greatest fixed point:
    start from all facts and intersect over predecessors until nothing changes. Single-
    fact landmarks are the facts in this set at every goal state."""
    names = sorted(sg.holds)
    bit = {f: 1 << i for i, f in enumerate(names)}
    own = [sum(bit[f] for f in fs) for fs in sg.facts]
    full = (1 << len(names)) - 1
    pred: dict = {}
    for u, js in enumerate(sg.succ):
        if u in sg.alive:
            for j in js:
                if j in sg.alive:
                    pred.setdefault(j, []).append(u)
    masks = [full] * len(sg.states)
    masks[0] = own[0]                             # the empty path visits the start only
    queue = deque(j for j in sg.succ[0] if j in sg.alive and j != 0)
    queued = set(queue)
    while queue:
        v = queue.popleft()
        queued.discard(v)
        acc = full
        for u in pred.get(v, []):
            acc &= masks[u]
        new = own[v] | acc
        if new != masks[v]:
            masks[v] = new
            for j in sg.succ[v]:
                if j in sg.alive and j != 0 and j not in queued:
                    queued.add(j)
                    queue.append(j)
    return names, masks


def _hitting_sets(hits: list, size: int, cap: int | None) -> list:
    """Minimal sets of bit indices (as bitmasks) that meet every mask in `hits`."""
    found: list = []
    for k in range(1, (size if cap is None else min(cap, size)) + 1):
        for combo in combinations(range(size), k):
            m = sum(1 << i for i in combo)
            if any(f & m == f for f in found):
                continue                          # contains a smaller landmark
            if all(h & m for h in hits):
                found.append(m)
    return found


def landmarks(sg: StateGraph, max_size: int = 3, max_combos: int = 20_000) -> list:
    """All minimal landmarks, as StateGraph.landmarks returns them (facts true initially
    left out; disjunctions over one predicate, in full for COMPLETE predicates, else of up
    to `max_size` facts)."""
    initial = sg.facts[0]
    facts = sorted(f for f in sg.holds if f not in initial)
    groups: dict = {}                             # bare facts (done) never join a predicate group
    for f in facts:
        groups.setdefault(("p", _pred(f)) if "(" in f else ("f", f), []).append(f)
    goal_alive = [t for t in sg.goal if t in sg.alive]
    sg.truncated = set()
    if not goal_alive:                            # no plan: every fact is a landmark (vacuously)
        return [frozenset([f]) for f in facts]
    names, masks = must_facts(sg)                 # single-fact landmarks, one pass for all
    common = (1 << len(names)) - 1
    for t in goal_alive:
        common &= masks[t]
    single = {f for i, f in enumerate(names) if common >> i & 1 and f not in initial}
    found: list = []
    for (kind, pred), group in sorted(groups.items()):
        if kind == "f":
            found += [frozenset(group)] if group[0] in single else []
            continue
        if pred.startswith(COMPLETE) and len(group) > 1:
            sets = visited_antichains(sg, group)
            hits = {s for t in goal_alive for s in sets[t]}
            if not hits or 0 in hits:
                continue                          # some plan visits none of these facts
            for m in _hitting_sets(sorted(hits), len(group), None):
                found.append(frozenset(group[i] for i in range(len(group)) if m >> i & 1))
            continue
        singles = [frozenset([f]) for f in group if f in single]
        found += singles
        rest = [f for f in group if frozenset([f]) not in singles]
        for size in range(2, min(max_size, len(rest)) + 1):
            if comb(len(rest), size) > max_combos:
                sg.truncated.add(pred)
                continue                          # as StateGraph: a larger size may fit again
            for combo in combinations(rest, size):
                key = frozenset(combo)
                if not any(k < key for k in found) and sg.is_landmark(key):
                    found.append(key)
    return found


def orderings(sg: StateGraph, lms: list) -> dict:
    """{(A, B): {"nat", "gn"}} for every ordered pair of landmarks with an ordering, as
    StateGraph.orderings returns them, with one search per landmark."""
    holds = [sg._states(k) for k in lms]
    at: dict = {}                                 # state -> indices of landmarks holding there
    for i, H in enumerate(holds):
        for j in H:
            at.setdefault(j, set()).add(i)
    result: dict = {}
    # natural: from the start, through states without A; a state with B that can reach
    # the goal and is entered this way breaks A < B (a state with B entered through
    # another one with B is either broken there too or cannot reach the goal)
    for ia, a in enumerate(lms):
        A = holds[ia]
        broken: set = set()                       # indices of B broken for this A
        if 0 not in A:
            seen, queue = {0}, deque([0])
            while queue:
                for j in sg.succ[queue.popleft()]:
                    if j in seen:
                        continue
                    seen.add(j)
                    if j in sg.alive:
                        broken |= at.get(j, set())
                    if j not in A:
                        queue.append(j)
        for ib in range(len(lms)):
            if ib != ia and ib not in broken and 0 not in holds[ib]:
                result.setdefault((a, lms[ib]), set()).add("nat")
    # greedy-necessary: per B, the states just before B is first reached on a path to the goal
    for ib, b in enumerate(lms):
        B = holds[ib]
        if 0 in B:
            for ia in range(len(lms)):
                if ia != ib:
                    result.setdefault((lms[ia], b), set()).add("gn")
            continue
        before, seen, queue = set(), {0}, deque([0])
        while queue:
            i = queue.popleft()
            for j in sg.succ[i]:
                if j in B:
                    if j in sg.alive:
                        before.add(i)
                elif j not in seen:
                    seen.add(j)
                    queue.append(j)
        common = set(range(len(lms)))             # landmarks holding at every state before B
        for i in before:
            common &= at.get(i, set())
        for ia in common - {ib}:
            result.setdefault((lms[ia], b), set()).add("gn")
    return result

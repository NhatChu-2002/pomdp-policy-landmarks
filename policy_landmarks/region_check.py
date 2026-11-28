"""Independent check of a region proof.

The prover (cegar.lazy_verify) proves that every terminating run of the log-odds policy
from every prior in a region reaches a candidate set of cells. This module rechecks such
a proof without the prover's rule builder: given only the final grid of cells that the
prover's search used, it rebuilds the abstraction from scratch and confirms that no
abstract path reaches a terminal step while avoiding the candidate.

What it shares with the prover: the grid (data) and the model's step() (which action
shifts which variable by how much), which the test suite checks against the Julia
belief graphs. What it does not share:

- Actions per box. Each variable's probability at a corner is enclosed by an mpmath
  interval at 200 bits, rounded outward to doubles; the belief entries are their
  products in double precision, widened by a rigorous bound on the product's rounding;
  each alpha-vector's value at a corner is bounded below and above with a rigorous
  bound on the rounding error of the dot product. A vector is dropped only if another vector's lower bound beats its upper
  bound at every corner by more than 2e, where e is the bound of Lemma 1 on the policy's
  own double-precision error. The exact difference of two values is multilinear in the
  probabilities, so it exceeds 2e on the whole box, and the policy's computed values
  keep their order there.
- Successor cells, recomputed from the double-precision update fl(x + s) with Python's
  IEEE arithmetic, which rounds monotonically.

Unlike the prover's corner test (margin 16e on float values), the margin here is 2e on
rigorous bounds, so this check is sound on its own and needs no SAFETY factor.
"""

from __future__ import annotations

import itertools
import math
from collections import deque

import mpmath
import numpy as np

INF = math.inf
EPS = 2.0 ** -52          # machine epsilon
UNIT = 2.0 ** -53         # unit roundoff
mpmath.mp.prec = 200


def state_rows(states: list, problem: str) -> dict:
    """{observable part: [(state index, bit per hidden variable)]}, parsed from the
    state names (own parser, not the prover's)."""
    rows: dict = {}
    for i, s in enumerate(states):
        if s in ("terminal", "done"):
            continue
        if problem == "tiger":
            pos, bits = None, (s == "left",)
        elif problem == "sensor":
            pos, bits = None, (s.startswith("a-ok"), s.endswith("b-ok"))
        elif problem == "rocksample":
            xy, b = s.split("|")
            pos, bits = tuple(int(t) for t in xy.split(",")), tuple(c == "1" for c in b)
        else:
            raise ValueError(f"no region check for {problem}")
        rows.setdefault(pos, []).append((i, bits))
    return rows


def _down(x: mpmath.mpf) -> float:
    f = float(x)
    return math.nextafter(f, -INF) if mpmath.mpf(f) > x else f


def _up(x: mpmath.mpf) -> float:
    f = float(x)
    return math.nextafter(f, INF) if mpmath.mpf(f) < x else f


def _prob(x: float) -> tuple:
    """Enclosure [lo, hi] (mpf) of the exact sigmoid of the double x; exact at +-inf."""
    if x == INF:
        return mpmath.mpf(1), mpmath.mpf(1)
    if x == -INF:
        return mpmath.mpf(0), mpmath.mpf(0)
    p = mpmath.iv.mpf(1) / (1 + mpmath.iv.exp(-mpmath.iv.mpf(x)))
    return mpmath.mpf(p.a), mpmath.mpf(p.b)


class CornerValues:
    """Rigorous bounds on every alpha-vector's exact value at a corner belief."""

    def __init__(self, alphas: np.ndarray, rows: dict):
        self.alphas, self.rows = alphas, rows
        self._belief: dict = {}
        self._vec: dict = {}
        self._bits: dict = {}
        self._prob: dict = {}                   # x -> double bounds of p and 1 - p
        self.error: dict = {}                   # Lemma 1: e for each observable part
        for pos, r in rows.items():
            A = alphas[:, [i for i, _ in r]]
            n, k = len(r), len(r[0][1])
            self._vec[pos] = A
            self._bits[pos] = np.array([bits for _, bits in r], dtype=bool)
            self.error[pos] = (n + 7 * k) * EPS * float(np.abs(A).sum(axis=1).max()) * (1 + 1e-9)

    def prob_bounds(self, x: float) -> tuple:
        """Double bounds (p_lo, p_hi, q_lo, q_hi) on the exact p = sigmoid(x) and q = 1 - p,
        from a 200-bit interval enclosure rounded outward."""
        if x not in self._prob:
            lo, hi = _prob(x)
            widen = mpmath.mpf(2) ** -190
            self._prob[x] = (_down(lo * (1 - widen)), _up(hi * (1 + widen)),
                             _down((1 - hi) * (1 - widen)), _up((1 - lo) * (1 + widen)))
        return self._prob[x]

    def bounds_all(self, pos, corners: list) -> tuple:
        """(L, U), each vectors x corners: L <= exact value <= U at each corner belief.

        Belief entries: each is a product of k factors in [0, 1] whose double bounds come
        from prob_bounds; a double product of k factors errs by at most (k - 1) UNIT in
        relative terms, so scaling by 1 -+ 2k UNIT (and a 1e-300 underflow term) encloses
        the exact product. Values: L and U are dot products of the vector's positive and
        negative parts with the entry bounds; any summation order (BLAS included) errs by
        at most n UNIT times the sum of |terms| to first order, which 2 (n + 2) UNIT T,
        with T = |A| @ hi >= that sum, covers together with the final 2 UNIT |S|."""
        A, bits = self._vec[pos], self._bits[pos]
        n, k = bits.shape
        P = np.array([[self.prob_bounds(x) for x in c] for c in corners])          # C x k x 4
        lo = np.where(bits[None], P[:, None, :, 0], P[:, None, :, 2]).prod(axis=2)   # C x n
        hi = np.where(bits[None], P[:, None, :, 1], P[:, None, :, 3]).prod(axis=2)
        lo = np.maximum(lo * (1 - 2 * k * UNIT) - 1e-300, 0.0)
        hi = hi * (1 + 2 * k * UNIT) + 1e-300
        Ap, An = np.maximum(A, 0.0), np.minimum(A, 0.0)
        S_lo, S_hi = Ap @ lo.T + An @ hi.T, Ap @ hi.T + An @ lo.T
        T = np.abs(A) @ hi.T
        slack_lo = 2 * (n + 2) * UNIT * T + 2 * UNIT * np.abs(S_lo) + n * 1e-300
        slack_hi = 2 * (n + 2) * UNIT * T + 2 * UNIT * np.abs(S_hi) + n * 1e-300
        return S_lo - slack_lo, S_hi + slack_hi

    def belief(self, pos, corner: tuple) -> tuple:
        """Outward-rounded double bounds (lo, hi) on the exact belief at a corner."""
        key = (pos, corner)
        if key not in self._belief:
            probs = [_prob(x) for x in corner]
            lo, hi = [], []
            for _, bits in self.rows[pos]:
                a, b = mpmath.mpf(1), mpmath.mpf(1)
                for (p_lo, p_hi), bit in zip(probs, bits):
                    if bit:
                        a, b = a * p_lo, b * p_hi
                    else:
                        a, b = a * (1 - p_hi), b * (1 - p_lo)
                # products of nonnegative enclosures; mpmath rounds each step to 200 bits,
                # far below the double rounding we apply next
                lo.append(_down(a * (1 - mpmath.mpf(2) ** -190)))
                hi.append(_up(b * (1 + mpmath.mpf(2) ** -190)))
            self._belief[key] = (np.array(lo), np.array(hi))
        return self._belief[key]

    def bounds(self, pos, corner: tuple) -> tuple:
        """(L, U): for every vector, L <= exact value <= U at every belief within the
        corner's enclosure. Each double product errs by at most UNIT times its size and
        a sum of n terms by at most (n - 1) UNIT times the sum of sizes (to first order);
        the factor 2 and the 2 UNIT |S| term cover the second-order terms and the last
        rounding."""
        A = self._vec[pos]
        lo, hi = self.belief(pos, corner)
        n = A.shape[1]
        out = []
        for low_side in (True, False):
            P = np.where((A >= 0) == low_side, A * lo, A * hi)
            S, T = P.sum(axis=1), np.abs(P).sum(axis=1)
            slack = 2 * (n + 2) * UNIT * T + 2 * UNIT * np.abs(S) + n * 1e-300   # + underflow
            out.append(S - slack if low_side else S + slack)
        return out[0], out[1]


def _cells(edges: list) -> list:
    return [(edges[i], edges[i + 1]) for i in range(len(edges) - 1)]


def _cell_of(edges: list, x: float) -> int:
    """Index of the cell [l, r) holding x; the last cell also holds +inf."""
    if x == INF:
        return len(edges) - 2
    for i in range(len(edges) - 1):
        if edges[i] <= x < edges[i + 1]:
            return i
    raise ValueError(x)


def _below(r: float) -> float:
    """Largest value a cell [l, r) holds (r itself for r = +inf, which the last cell holds)."""
    return r if r == INF else math.nextafter(r, -INF)


def _add(a: float, b: float) -> float:
    """fl(a + b) with -inf winning over a finite value (no inf - inf arises here)."""
    return a + b


def successor_cells(edges: list, cell: tuple, shift: float, sample: bool) -> list:
    """Cells that fl(x + shift) reaches from the doubles x of a cell [l, r). An infinite
    shift sets the value; it is impossible from the opposite infinity unless it samples."""
    l, r = cell
    if shift in (INF, -INF):
        if sample or not (l == -shift and _below(r) == -shift):
            return [_cell_of(edges, shift)]
        return []
    lo, hi = _add(l, shift), _add(_below(r), shift)
    return [i for i, (a, b) in enumerate(_cells(edges))
            if a <= hi and (lo < b or (b == INF and lo == INF))]


def check_proof(model, alphas: np.ndarray, states: list, grid_edges: list, candidate: tuple,
                region: dict, relative: bool, max_states: int = 2_000_000) -> dict:
    """Rebuild the abstraction on the prover's final grid and search it for a terminating
    path that avoids the candidate. candidate = (variable, [(lo, hi), ...]) on the level
    coordinate (the evidence in relative mode); region = {coordinate: (lo, hi)} for the
    prior log-odds (absolute) or the prior coordinates k..2k-1 (relative)."""
    k = len(model.vars)
    rows = state_rows(states, model.problem)
    values = CornerValues(alphas, rows)
    names = list(model.actions)                       # action of each vector
    cells = [_cells(e) for e in grid_edges]
    v_cand, ranges = candidate

    def in_candidate(box) -> bool:
        lo, hi = cells[v_cand][box[v_cand]]
        return any(a <= lo and hi <= b for a, b in ranges)

    def lam_interval(box, v):
        """Closed interval holding the log-odds that the policy acts on."""
        lo, hi = cells[v][box[v]]
        if not relative:
            return lo, hi
        clo, chi = cells[k + v][box[k + v]]
        return _add(lo, clo), _add(hi, chi)          # fl is monotone in both summands

    action_cache: dict = {}

    def actions(pos, box) -> set:
        corner_sets = tuple(tuple(sorted(set(lam_interval(box, v)))) for v in range(k))
        key = (pos, corner_sets)
        if key in action_cache:
            return action_cache[key]
        corners = list(itertools.product(*corner_sets))
        L, U = values.bounds_all(pos, corners)
        margin = 2 * values.error[pos]
        # A vector is dropped if another one beats it at every corner. Only the corner
        # winners (best lower bound at some corner) are tried as the beater; trying fewer
        # beaters keeps more actions, which is sound.
        winners = np.unique(L.argmax(axis=0))
        dropped = np.zeros(alphas.shape[0], dtype=bool)
        for w in winners:
            diff = L[w][None, :] - U                  # rounding of this subtraction:
            ok = (diff - 2 * UNIT * (np.abs(L[w])[None, :] + np.abs(U))) > margin
            dropped |= ok.all(axis=1)
        allowed = {names[i] for i in np.flatnonzero(~dropped)}
        action_cache[key] = allowed
        return allowed

    # start states: the level coordinates hold the prior (absolute) or 0 (relative)
    def meets(cell, lo, hi):
        return cell[0] <= lo < cell[1] if lo == hi else cell[0] <= hi and lo < cell[1]
    start_cells = []
    for v in range(len(grid_edges)):
        lo, hi = (0.0, 0.0) if relative and v < k else region[v]
        start_cells.append([i for i, cell in enumerate(cells[v]) if meets(cell, lo, hi)])
    start_pos = model.start()
    todo = deque((start_pos, box) for box in itertools.product(*start_cells))
    seen = set()
    while todo:
        pos, box = todo.popleft()
        if (pos, box) in seen or in_candidate(box):
            continue
        seen.add((pos, box))
        if len(seen) > max_states:
            return {"confirmed": None, "reason": "state cap", "states": len(seen)}
        for a in sorted(actions(pos, box)):
            for obs, v, shift, npos, term in model.step(pos, a):
                if term:
                    return {"confirmed": False, "reason": "terminal step avoids the candidate",
                            "at": [pos, list(box), a], "states": len(seen)}
                if v is None or shift is None:
                    todo.append((npos, box))
                    continue
                sample = model.problem == "rocksample" and a == "1"
                for c in successor_cells(grid_edges[v], cells[v][box[v]], shift, sample):
                    nbox = box[:v] + (c,) + box[v + 1:]
                    todo.append((npos, nbox))
    return {"confirmed": True, "states": len(seen), "action_sets": len(action_cache)}

"""Supplement Table C (every RQ5 test, both ablations) and the minimal-proof counts of the RQ5
Limits paragraph, read from the committed result files (read-only).
Usage: python experiments/rq5/inventory.py"""
import json
from pathlib import Path

res = Path(__file__).resolve().parents[1] / "results"  # experiments/results
parts = ("_small", "", "_rel_small", "_rel", "_rs57")
load = lambda f: json.loads((res / f).read_text(encoding="utf-8"))  # noqa: E731
lazy = {p: load(f"cegar_region{p}_lazy.json") for p in parts}
v7 = {p: load(f"cegar_region{p}.json") for p in parts}
notest = load("cegar_region_lazy_notest.json")
wide = "[-2.5, 2.5]"


def line(label, rows):
    rows = list(rows)
    n, p, r, u, s = (sum(x[k] for x in rows) for k in ("candidates", "proven", "refuted_certified", "undecided", "seconds"))
    print(f"{label:46s} tests {n:5d}  P/R/U {p}/{r}/{u}  {s:,.1f} s")  # paper rounds to whole seconds


line("Tiger, Sensor; abs.; 0, +-0.5, +-2.5", lazy["_small"].values())
line("RS(4,4) s1, s3, s5; abs.; 0, +-0.5, +-1.5", (x for k, x in lazy[""].items() if wide not in k))
line("RS(4,4) s1, s3, s5; abs.; +-2.5", (x for k, x in lazy[""].items() if wide in k))
line("Tiger, Sensor; rel.; 0, +-0.5, +-2.5", lazy["_rel_small"].values())
line("RS(4,4) s1, s3, s5; rel.; 0, +-0.5, +-1.5", lazy["_rel"].values())
line("RS(5,7) seed 1; abs.; 0", lazy["_rs57"].values())
line("All tests (RQ5 counts)", (x for d in lazy.values() for x in d.values()))
line("Ablation 1: one rule table (v7), all tests", (x for d in v7.values() for x in d.values()))
line("Ablation 2: no runs from centre and corners", notest.values())
with_runs = {**lazy[""], **lazy["_rel"], **lazy["_rs57"]}
line("Ablation 2: the same tests, with the runs", (with_runs[k] for k in notest))
for s in (5, 3, 1):
    n = f"rocksample-4-4-s{s}"
    print(f"seed {s}: minimal proofs +-1.5 rel {lazy['_rel'][f'{n} [-1.5, 1.5] rel']['proven_minimal']}, "
          f"+-1.5 abs {lazy[''][f'{n} [-1.5, 1.5]']['proven_minimal']}, +-2.5 abs {lazy[''][f'{n} {wide}']['proven_minimal']}")

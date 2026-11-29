"""Merge the v7 RQ5 jobs (value-error fix) into the result files and print what the paper uses.
cegar_region_small.json, cegar_region_rel_small.json: Tiger/Sensor; cegar_region.json,
cegar_region_rel.json: RockSample(4,4); cegar_region_blind.json: blind-search ablation;
cegar_region_rs57.json: RockSample(5,7) at the uniform prior."""
import json
import math
from pathlib import Path

res = Path(__file__).resolve().parents[1] / "results"  # experiments/results
w = res / "work"
load = lambda t: json.loads((w / f"v7_{t}.json").read_text(encoding="utf-8")) if (w / f"v7_{t}.json").exists() else {}
out = {"cegar_region_small.json": load("small-abs"), "cegar_region_rel_small.json": load("small-rel"),
       "cegar_region.json": {**load("rs-near"), **load("rs-wide")},
       "cegar_region_rel.json": {**load("rs-rel-near"), **load("rs-rel-wide")},
       "cegar_region_blind.json": load("blind"), "cegar_region_rs57.json": load("rs57")}
for name, rows in out.items():
    if not rows:
        print("MISSING", name); continue
    for k, r in rows.items():
        assert r["unsound"] == 0, (name, k)
        assert r["witness_confirmed"] == r["refuted_certified"], (name, k)
        if r["search"] != "astar(blind())":
            rech = sum(x["rechecked"] is True for x in r["results"])
            assert rech == r["proven"], (name, k, rech, r["proven"])      # every proof rechecked blind
    (res / name).write_text(json.dumps(rows, indent=2), encoding="utf-8")
    print("==", name, len(rows), "rows")
    for k, r in rows.items():
        reasons = sorted({x["reason"] for x in r["results"] if x["proven"] is None})
        print(f"  {k}: proven {r['proven']} min {r['proven_minimal']} ref {r['refuted_certified']} und {r['undecided']} "
              f"bs {r['refuted_bin_skipping']} s {r['seconds']} rules {r['rules_initial']}->{r['rules_final']} "
              f"jobs {r.get('parallel_jobs')} und-reasons {reasons}")

# Table 3 totals (absolute: Tiger/Sensor point, +-0.5, +-2.5; RockSample point, +-0.5, +-1.5)
small, rs = out["cegar_region_small.json"], out["cegar_region.json"]
rows = list(small.values()) + [r for k, r in rs.items() if "[-2.5, 2.5]" not in k]
if rows:
    t = sum(r["candidates"] for r in rows)
    print("TABLE3 tests", t, "prove", sum(r["proven"] for r in rows), "refute", sum(r["refuted_certified"] for r in rows),
          "undecided", sum(r["undecided"] for r in rows),
          "non-minimal", sum(r["proven"] - r["proven_minimal"] for r in rows))

# seed-1 witness at +-0.5 for the rock-2 terminal landmark
r = rs.get("rocksample-4-4-s1 [-0.5, 0.5]")
if r:
    for x in r["results"]:
        if x["candidate"] in ("ev-rock2(neg3)",) and x["certified"]:
            print("seed-1 witness ev-rock2(neg3):", [round(100 / (1 + math.exp(-v)), 1) for v in x["witness"]])

# cross-check with the Julia belief graphs at the uniform prior
exact = json.loads((res / "exact.json").read_text())
for s in (5, 3, 1):
    r = rs.get(f"rocksample-4-4-s{s} [0.0, 0.0]")
    if not r: continue
    lms = [set(l.split(" | ")) for l in exact[f"rocksample-4-4-s{s}"]["landmarks"]]
    agree = sum((x["proven"] is True) == any(l <= set(x["candidate"].split(" | ")) for l in lms) for x in r["results"])
    print(f"seed {s}: prover at the point agrees with the Julia graph on {agree} of {len(r['results'])} candidates")

# planner ablation: FF vs blind at point and +-0.5
blind = out["cegar_region_blind.json"]
for k, b in blind.items():
    f = (small | rs).get(k)
    if f:
        same = [x["proven"] for x in f["results"]] == [x["proven"] for x in b["results"]]
        print(f"ABL {k}: ff {f['seconds']} s (und {f['undecided']}) blind {b['seconds']} s (und {b['undecided']}) same-verdicts {same}")

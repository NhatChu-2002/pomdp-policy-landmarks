"""Table 3 (tab:priors) numbers and the RQ5 text numbers, from the v7 or the lazy result files."""
import json, math, sys
from pathlib import Path
RES = Path(__file__).resolve().parents[1] / "results"  # experiments/results (was: the current directory)
suf = sys.argv[1] if len(sys.argv) > 1 else ""
L = lambda f: json.load(open(RES / f"{f}{suf}.json"))
small, rs, rel, relsmall, r57 = L("cegar_region_small"), L("cegar_region"), L("cegar_region_rel"), L("cegar_region_rel_small"), L("cegar_region_rs57")
def wide(name): return "[-2.5, 2.5]" if not name.startswith("rocksample") else "[-1.5, 1.5]"
names = [f"tiger-{p}" for p in ("0.6","0.65","0.7","0.75","0.8","0.85","0.9","0.95")] + [f"sensor-{p}" for p in ("0.75","0.8","0.85","0.9","0.95")] + [f"rocksample-4-4-s{s}" for s in (5,3,1)]
allrows = {**small, **rs}
tests = prove = refute = und = nonmin = 0
for n in names:
    a, b, c = allrows[f"{n} [0.0, 0.0]"], allrows[f"{n} [-0.5, 0.5]"], allrows[f"{n} {wide(n)}"]
    print(f"{n:22s} cand {a['candidates']:3d} min {a['proven_minimal']} {b['proven_minimal']} {c['proven_minimal']} und {c['undecided']} BS {b['refuted_bin_skipping']}/{c['refuted_bin_skipping']} time {c['seconds']}")
rows = list(small.values()) + [r for k, r in rs.items() if "[-2.5, 2.5]" not in k]
print("TABLE3 tests", sum(r["candidates"] for r in rows), "prove", sum(r["proven"] for r in rows), "refute", sum(r["refuted_certified"] for r in rows),
      "undecided", sum(r["undecided"] for r in rows), "non-minimal", sum(r["proven"] - r["proven_minimal"] for r in rows))
# refutations of candidates that hold at every sampled and corner prior
for k, r in {**small, **rs}.items():
    for x in r["results"]:
        if x["certified"] and x["holds_at_all_samples"]:
            print("REFUTED-BUT-HOLDS-AT-SAMPLES", k, x["candidate"], [round(100 / (1 + math.exp(-v))) for v in x["witness"]])
pc = lambda w: [round(100 / (1 + math.exp(-v)), 1) for v in w]
for key, cand in (("rocksample-4-4-s1 [-0.5, 0.5]", "ev-rock2(neg3)"), ("tiger-0.9 [-0.5, 0.5]", None)):
    for x in allrows[key]["results"]:
        if (cand is None or x["candidate"] == cand) and x["certified"] and (cand or x["relative_holds_at_witness"]):
            print("WITNESS", key, x["candidate"], pc(x["witness"]), "BS" if x["relative_holds_at_witness"] else "")
for n in ("sensor-0.75", "sensor-0.8", "sensor-0.85"):
    for x in allrows[f"{n} [-2.5, 2.5]"]["results"]:
        if x["certified"] and not x["proven"] and n and x["candidate"].count("|") == 0 and "pos" in x["candidate"] or False:
            pass
# BS among Tiger/Sensor losses between 0 and +-0.5
lost = bs = 0
for n in names[:13]:
    a, b = allrows[f"{n} [0.0, 0.0]"], allrows[f"{n} [-0.5, 0.5]"]
    for x, y in zip(a["results"], b["results"]):
        if x["proven"] is True and x["minimal"] and y["certified"]:
            lost += 1; bs += bool(y["relative_holds_at_witness"])
print("Tiger/Sensor minimal landmarks lost 0 -> +-0.5:", lost, "BS:", bs)
for s in (5, 3, 1):
    print(f"RS s{s}: +-1.5", [rs[f'rocksample-4-4-s{s} [-1.5, 1.5]'][x] for x in ('proven','refuted_certified','undecided','seconds')],
          "+-2.5", [rs[f'rocksample-4-4-s{s} [-2.5, 2.5]'][x] for x in ('proven','refuted_certified','undecided','seconds')],
          "rel +-1.5", [rel[f'rocksample-4-4-s{s} [-1.5, 1.5] rel'][x] for x in ('proven','refuted_certified','undecided','seconds')],
          "und holding at all samples +-1.5:", sum(x['proven'] is None and x['holds_at_all_samples'] for x in rs[f'rocksample-4-4-s{s} [-1.5, 1.5]']['results']))
print("RS57", {x: r57["rocksample-5-7-s1 [0.0, 0.0]"][x] for x in ("proven","refuted_certified","undecided","seconds","hold_at_all_samples")})
print("rel +-0.5 BS proofs: rel proven - abs proven at +-0.5 (Tiger/Sensor, RS):",
      sum(relsmall[k + " rel"]["proven"] - small[k]["proven"] for k in small if "[-0.5, 0.5]" in k),
      sum(rel[k + " rel"]["proven"] - rs[k]["proven"] for k in rs if "[-0.5, 0.5]" in k))

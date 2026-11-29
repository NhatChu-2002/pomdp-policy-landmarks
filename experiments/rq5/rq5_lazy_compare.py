"""Compare the lazy-prover RQ5 rerun (work/v8lazy_*.json) with v7 (the result files), row by row.
Flags contradictions (one prover proves what the other refutes), unsound proofs, unconfirmed
witnesses and unrechecked proofs. Writes the merged lazy rows to results/cegar_region*_lazy.json."""
import json
from pathlib import Path

res = Path(__file__).resolve().parents[1] / "results"  # experiments/results
w = res / "work"
lazy = lambda t: json.loads((w / f"v8lazy_{t}.json").read_text(encoding="utf-8")) if (w / f"v8lazy_{t}.json").exists() else {}  # noqa: E731
files = {"cegar_region_small.json": lazy("small-abs"), "cegar_region_rel_small.json": lazy("small-rel"),
         "cegar_region.json": {**lazy("rs-near"), **lazy("rs-wide")},
         "cegar_region_rel.json": {**lazy("rs-rel-near"), **lazy("rs-rel-wide")},
         "cegar_region_rs57.json": lazy("rs57")}
tot = {"v7": [0, 0, 0, 0.0], "lazy": [0, 0, 0, 0.0]}
problems = []
for fname, rows in files.items():
    if not rows:
        print("MISSING", fname)
        continue
    v7 = json.loads((res / fname).read_text(encoding="utf-8"))
    (res / fname.replace(".json", "_lazy.json")).write_text(json.dumps(rows, indent=2), encoding="utf-8")
    print("==", fname)
    for key, r in rows.items():
        o = v7.get(key)
        rech = sum(x["rechecked"] is True for x in r["results"])
        if r["unsound"] or r["witness_confirmed"] != r["refuted_certified"] or rech != r["proven"]:
            problems.append((fname, key, "unsound/unconfirmed/unrechecked", r["unsound"], r["witness_confirmed"], rech))
        line = f"  {key}: lazy {r['proven']}/{r['refuted_certified']}/{r['undecided']} {r['seconds']} s"
        if o:
            line += f" | v7 {o['proven']}/{o['refuted_certified']}/{o['undecided']} {o['seconds']} s"
            for a, b in zip(r["results"], o["results"]):
                assert a["candidate"] == b["candidate"]
                if a["proven"] is not None and b["proven"] is not None and a["proven"] != b["proven"]:
                    problems.append((fname, key, "CONTRADICTION", a["candidate"], a["proven"], b["proven"]))
            gained = [a["candidate"] for a, b in zip(r["results"], o["results"]) if b["proven"] is None and a["proven"] is not None]
            lost = [a["candidate"] for a, b in zip(r["results"], o["results"]) if a["proven"] is None and b["proven"] is not None]
            line += f" | decided +{len(gained)} -{len(lost)}" + (f" lost {lost}" if lost else "")
            for t, x in (("v7", o), ("lazy", r)):
                tot[t][0] += x["proven"]; tot[t][1] += x["refuted_certified"]; tot[t][2] += x["undecided"]; tot[t][3] += x["seconds"]
        tested = sum(bool(x.get("tested")) for x in r["results"])
        line += f" | tested-refutations {tested} box {r['box_tests']}"
        print(line)
print("TOTAL proven/refuted/undecided/seconds", {t: [round(x, 1) for x in v] for t, v in tot.items()})
print("PROBLEMS", problems or "none")

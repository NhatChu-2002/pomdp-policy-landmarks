"""Re-certify every refutation of the lazy RQ5 rerun with the fixed certificate (the candidate is
checked on exact values): from the stored witness prior, a run of the policy that avoids the
candidate must exist (cegar._test_run) and replay exactly (cegar._replay_steps with the candidate).
Usage: rq5_lazy_recertify.py <work/v8lazy_tag.json> [relative] [folder]"""
import json
import math
import sys
from pathlib import Path

root = Path(__file__).resolve().parents[2]  # the repo: this file is experiments/rq5/<name>
sys.path[:0] = [str(root), str(root / "experiments")]
import run_paper  # noqa: E402
from policy_landmarks import cegar, extraction, symbolic as sy  # noqa: E402

path, relative = Path(sys.argv[1]), len(sys.argv) > 2 and sys.argv[2] == "relative"
folder = sys.argv[3] if len(sys.argv) > 3 else "alphas"
rows = json.loads(path.read_text(encoding="utf-8"))
levels = ["neg3", "neg2", "neg1", "unk", "pos1", "pos2", "pos3"]
bad, ok = [], 0
for key, row in rows.items():
    name = key.split(" [")[0]
    lo, hi = map(float, key.split("[")[1].split("]")[0].split(","))
    m = sy.Model(extraction.load(run_paper.HERE / "policy_graphs" / folder / f"{name}.json"),
                 json.loads((run_paper.HERE / "policy_graphs" / folder / f"{name}.alphas.json").read_text()))
    k = len(m.vars)
    grid = sy.bin_grid(m, 0)
    span = dict(zip(levels, zip(grid.edges[0], grid.edges[0][1:])))
    pm = cegar.RelativeModel(m) if relative else m
    if relative:
        grid = sy.Grid(grid.edges + [[-sy.INF, lo, math.nextafter(hi, sy.INF), sy.INF] for _ in range(k)])
    for r in row["results"]:
        if not r["certified"]:
            continue
        w = r["witness"]
        lam0 = [0.0] * k + w if relative else w
        cand = {r["var"]: [span[lv] for lv in r["levels"]]}
        inside = all(lo <= x <= hi for x in w)
        run = cegar._test_run(pm, grid, cand, lam0)
        if inside and run is not None and cegar._replay_steps(pm, grid, run, lam0, cand) is None:
            ok += 1
        else:
            bad.append((key, r["candidate"], w, inside, run is not None))
print(path.name, "re-certified", ok, "failed", len(bad))
for b in bad:
    print("  FAILED", b)

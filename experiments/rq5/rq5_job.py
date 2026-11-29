"""One RQ5 job after the value-error fix. Usage: rq5_job.py <out.json> <spec.json>
spec: {"tag": str, "relative": bool, "search": str, "recheck": bool, "jobs": int,
       "segments": [[names, regions, time_limit], ...]}
Rows are written after every segment, with time_limit, parallel_jobs and search."""
import json
import sys
from pathlib import Path

root = Path(__file__).resolve().parents[2]  # the repo: this file is experiments/rq5/<name>
sys.path.insert(0, str(root))
sys.path.insert(0, str(root / "experiments"))
import run_paper  # noqa: E402

out, spec = Path(sys.argv[1]), json.loads(Path(sys.argv[2]).read_text())
run_paper.WORK = run_paper.WORK / f"v7-{spec['tag']}"
rows = {}
for names, regions, limit in spec["segments"]:
    new = run_paper.exp_cegar_region(tuple(names), regions=tuple(tuple(r) for r in regions), time_limit=limit,
                                     relative=spec["relative"], search=spec["search"], recheck=spec["recheck"],
                                     folder=spec.get("folder", "alphas"))
    for key, row in new.items():
        row["time_limit"], row["parallel_jobs"] = limit, spec["jobs"]
        print(key, {k: row[k] for k in ("proven", "proven_minimal", "refuted_certified", "undecided", "unsound",
                                         "refuted_bin_skipping", "proofs_rechecked", "seconds")}, flush=True)
    rows.update(new)
    out.write_text(json.dumps(rows, indent=2), encoding="utf-8")

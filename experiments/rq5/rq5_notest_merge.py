"""Merge the ablation without the centre/corner test (rq5_notest_all.sh -> work/v8notest_*.json)
into results/cegar_region_lazy_notest.json. The paper's file was merged by hand; it equals this
merge (same rows, same order). Usage: python experiments/rq5/rq5_notest_merge.py"""
import json
from pathlib import Path

res = Path(__file__).resolve().parents[1] / "results"  # experiments/results
rows = {}
for tag in ("rs-wide", "rs-rel-wide", "rs57"):
    rows.update(json.loads((res / "work" / f"v8notest_{tag}.json").read_text(encoding="utf-8")))
(res / "cegar_region_lazy_notest.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")
print("cegar_region_lazy_notest.json:", len(rows), "rows")

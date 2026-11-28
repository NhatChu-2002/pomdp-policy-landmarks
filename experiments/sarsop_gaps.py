"""Final SARSOP bounds of the paper's policies, recovered from the batch logs.

Each extraction job prints SARSOP's progress table (time, iterations, lower bound,
upper bound, precision, ...) and then "nodes=... solve=...". A job's last table row
holds its final bounds. A policy file is matched to the job whose output path is the
file and whose final lower bound equals the file's value_at_b0 (to 1e-3), so a job that
was run again later cannot be mistaken for the one that wrote the file.

    python experiments/sarsop_gaps.py      -> results/sarsop_gaps.json
"""

import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROW = re.compile(r"^\s*([\d.]+)\s+(\d+)\s+(-?[\d.]+)\s+(-?[\d.]+)\s+([\d.e+-]+)\s+\d+\s+\d+\s*$")


def jobs(log: Path):
    path, last = None, None
    for line in log.read_text(errors="replace").splitlines():
        if line.startswith("job:"):
            path, last = line.split()[-1], None
        elif (m := ROW.match(line)):
            last = tuple(float(x) for x in m.groups())
        elif line.startswith("nodes=") and last:  # single-job logs have no job line
            yield (Path(path).name if path else None), {"seconds": last[0], "lower": last[2], "upper": last[3]}
            last = None


def main() -> dict:
    logs = sorted(HERE.glob("policy_graphs/**/*.log"))
    found: dict = {}
    for log in logs:
        for name, b in jobs(log):
            found.setdefault(name, []).append(b | {"log": str(log.relative_to(HERE))})
    out = {}
    files = (sorted(HERE.glob("policy_graphs/*.json")) + sorted(HERE.glob("policy_graphs/large/*.json"))
             + sorted(HERE.glob("policy_graphs/variants/*.json")))
    for f in files:
        g = json.loads(f.read_text())
        if "value_at_b0" not in g or g.get("solver", "sarsop") != "sarsop":
            continue
        hits = [b for b in found.get(f.name, []) + found.get(None, []) if abs(b["lower"] - g["value_at_b0"]) < 1e-3]
        out[str(f.relative_to(HERE / "policy_graphs"))] = (
            hits[-1] | {"gap": round(hits[-1]["upper"] - hits[-1]["lower"], 4)} if hits else None)
    (HERE / "results" / "sarsop_gaps.json").write_text(json.dumps(out, indent=2))
    return out


if __name__ == "__main__":
    res = main()
    for k, v in res.items():
        print(f"{k:45s}", "no log" if v is None else f"gap {v['gap']:.4f}  ({v['lower']:.3f}, {v['upper']:.3f})  {v['seconds']:.0f}s")

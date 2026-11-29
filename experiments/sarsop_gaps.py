"""Final SARSOP bounds of the paper's policies, recovered from the batch logs.

Each extraction job prints SARSOP's progress table (time, iterations, lower bound,
upper bound, precision, ...) and then "nodes=... edges=... solve=...s". A job's last
table row holds its final bounds. Only the logs of the runs that wrote the released
files are read (LOGS). A policy file is matched to the job of its file name whose final
lower bound, node count and solve time equal the file's value_at_b0 (to 5e-7), number of
nodes and solve_seconds (as the log rounds it, to 0.1 s); exactly one job must match, so a
job that was run again, before or after, cannot be mistaken for the one that wrote the file.

    python experiments/sarsop_gaps.py      -> results/sarsop_gaps.json
"""

import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROW = re.compile(r"^\s*([\d.]+)\s+(\d+)\s+(-?[\d.]+)\s+(-?[\d.]+)\s+([\d.e+-]+)\s+\d+\s+\d+\s*$")
DONE = re.compile(r"^nodes=(\d+) edges=\d+ solve=([\d.]+)s")
# The producing logs (under policy_graphs/). Batch logs name each output in a "job:" line;
# a single-job log has none, so its file is named here.
LOGS = {"batch-all.log": None,                        # every main graph but RockSample(7,8)
        "batch-rs78.log": "rocksample-7-8-s1.json",
        "large/batch-rs88.log": "rocksample-8-8-s1.json",
        "large/batch-rs1111.log": "rocksample-11-11-s1.json",
        "large/check-tag.log": "tag.json",
        "mid/rs57-s1.log": "rocksample-5-7-s1.json",   # RQ5's RockSample(5,7)
        **{f"variants/{p.name}": None for p in sorted(HERE.glob("policy_graphs/variants/*.log"))}}


def jobs(log: Path, name: str | None = None):
    """(output file name, nodes, solve seconds, final bounds) of every job in a log."""
    last = None
    for line in log.read_text(errors="replace").splitlines():
        if line.startswith("job:"):
            name, last = Path(line.split()[-1]).name, None
        elif (m := ROW.match(line)):
            last = tuple(float(x) for x in m.groups())
        elif (m := DONE.match(line)) and last:
            yield name, int(m[1]), float(m[2]), {"seconds": last[0], "lower": last[2], "upper": last[3]}
            last = None


def gaps() -> dict:
    found: dict = {}
    for rel, name in LOGS.items():
        log = HERE / "policy_graphs" / rel
        for job, nodes, solve, b in jobs(log, name):
            found.setdefault(job, []).append((nodes, solve, b | {"log": log.relative_to(HERE).as_posix()}))
    out = {}
    files = (sorted(HERE.glob("policy_graphs/*.json")) + sorted(HERE.glob("policy_graphs/large/*.json"))
             + sorted(HERE.glob("policy_graphs/variants/*.json")) + sorted(HERE.glob("policy_graphs/mid/*.json")))
    for f in files:
        g = json.loads(f.read_text())
        if "value_at_b0" not in g or g.get("solver", "sarsop") != "sarsop":
            continue
        hits = [b for nodes, solve, b in found.get(f.name, [])
                if abs(b["lower"] - g["value_at_b0"]) < 5e-7 and nodes == len(g["nodes"])
                and abs(solve - round(g["solve_seconds"], 1)) <= 0.05]
        assert len(hits) == 1, f"{f.name}: {len(hits)} runs match, expected exactly one"
        out[f.relative_to(HERE / "policy_graphs").as_posix()] = hits[0] | {
            "gap": round(hits[0]["upper"] - hits[0]["lower"], 4)}
    return out


def main() -> dict:
    out = gaps()
    (HERE / "results" / "sarsop_gaps.json").write_text(json.dumps(out, indent=2))
    return out


if __name__ == "__main__":
    for k, v in main().items():
        print(f"{k:45s}", f"gap {v['gap']:.4f}  ({v['lower']:.3f}, {v['upper']:.3f})  {v['seconds']:.0f}s")

"""Review item 27: does a current Fast Downward release give the same RHW counts?

Runs lm_rhw of a Fast Downward checkout (FD_ROOT, default external/downward-26.6.0 next
to this repository) on the compiled task of each of the 25 SARSOP policies
(results/work/extracted/<policy>, written by `run_paper.py exact`), reads the landmark
graph it dumps at verbosity=debug, and counts the found landmarks against the exact
landmarks of results/exact.json, as RQ2 does for the 2018 snapshot.

Current translators reject constants used in a domain but declared only as problem
objects, so the objects are moved to the domain's :constants (the task is unchanged).

    python experiments/rhw_current_fd.py [label]   -> results/rhw_current_fd[_label].json
"""

import json
import os
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from run_paper import interpretable  # noqa: E402

FD_ROOT = Path(os.environ.get("FD_ROOT", HERE.parents[1] / "external" / "downward-26.6.0"))
NODE = re.compile(r'^\s*lm(\d+) \[label="([^"]*)"(.*)\];')


def with_constants(domain: str, problem: str) -> tuple:
    objects = re.search(r"\(:objects ([^)]*)\)", problem).group(1)
    domain = domain.replace("(:predicates", f"(:constants {objects})\n  (:predicates", 1)
    return domain, re.sub(r"\s*\(:objects [^)]*\)", "", problem, count=1)


def rhw_landmarks(work: Path, out: Path) -> tuple:
    out.mkdir(parents=True, exist_ok=True)
    d, p = with_constants((work / "domain.pddl").read_text(), (work / "problem.pddl").read_text())
    (out / "domain.pddl").write_text(d)
    (out / "problem.pddl").write_text(p)
    run = subprocess.run([sys.executable, str(FD_ROOT / "fast-downward.py"), "domain.pddl", "problem.pddl",
                          "--search", "astar(landmark_sum(lm_factory=lm_rhw(verbosity=debug)))"],
                         cwd=out, capture_output=True, text=True)
    (out / "fd.log").write_text(run.stdout + run.stderr)
    found, conjunctive = set(), 0
    for line in run.stdout.splitlines():
        m = NODE.match(line)
        if not m:
            continue
        if " & " in m.group(2):
            conjunctive += 1
            continue
        if "style=bold" in m.group(3):
            continue                              # true initially: not a landmark we count
        atoms = [a.strip() for a in m.group(2).split(" | ")]
        names = []
        for a in atoms:
            a = a.removeprefix("Atom ")
            pred, args = a.split("(", 1)
            args = args.rstrip(")")
            names.append(pred if not args else f"{pred}({args})")
        found.add(" | ".join(sorted(names)))
    return found, conjunctive, "Solution found" in run.stdout


def main(label: str = "") -> dict:
    exact = json.loads((HERE / "results" / "exact.json").read_text())
    rows, tot = {}, {"exact_all": 0, "found_all": 0, "exact_kept": 0, "found_kept": 0,
                     "not_exact": 0, "conjunctive": 0}
    for name in sorted(exact):
        work = HERE / "results" / "work" / "extracted" / name
        if not (work / "domain.pddl").exists():
            continue
        found, conj, solved = rhw_landmarks(work, HERE / "results" / "work" / f"rhw_current{label}" / name)
        lms = set(exact[name]["landmarks"])
        kept = {k for k in lms if interpretable(k)}
        rows[name] = {"exact": len(lms), "found": len(found & lms), "exact_kept": len(kept),
                      "found_kept": len(found & kept), "not_exact": sorted(found - lms),
                      "missed_kept": sorted(kept - found), "conjunctive": conj, "solved": solved}
        tot["exact_all"] += len(lms)
        tot["found_all"] += len(found & lms)
        tot["exact_kept"] += len(kept)
        tot["found_kept"] += len(found & kept)
        tot["not_exact"] += len(found - lms)
        tot["conjunctive"] += conj
    rows["summary"] = tot | {"fd_root": str(FD_ROOT)}
    (HERE / "results" / f"rhw_current_fd{'_' + label if label else ''}.json").write_text(json.dumps(rows, indent=2))
    return rows


if __name__ == "__main__":
    r = main(sys.argv[1] if len(sys.argv) > 1 else "")
    print(json.dumps(r["summary"], indent=1))

# RQ5: landmarks for a region of priors

The drivers, job specs and run logs behind the RQ5 results: Table 3, the RQ5
counts (2,189 tests: 296 proven, 1,882 refuted, 11 undecided), supplement
Table C with both ablations, the 697,000-prior check and the independent
recheck of the 296 proofs. Run every command from the repository root. The
scripts find the repository from their own location, so the working directory
does not matter.

## Requirements

- Python 3.12 with numpy 1.26.3, scipy 1.15.2 and mpmath 1.3.0 (mpmath is
  used by `policy_landmarks/region_check.py`).
- Fast Downward built in `fast-downward/builds/release64`
  (`cd fast-downward && python build.py release64`). The prover calls it on
  every exhausted search (FF search, then a blind recheck).
- The alpha-vectors in `experiments/policy_graphs/alphas/` (tracked) and, for
  RockSample(5,7), `experiments/policy_graphs/mid/rocksample-5-7-s1.alphas.json`
  (165,716,315 bytes, gitignored). That file is the reference input: it came
  from a SARSOP run with a 300 s wall-clock limit and cannot be regenerated
  bit for bit. If it is shipped as `.gz`, unpack it into `mid/` first
  (`gunzip -k rocksample-5-7-s1.alphas.json.gz`); the loader does not read
  `.gz`.

## Paper numbers and how to get them

The `*_lazy.json` and v7 result files in `experiments/results/` are
committed. The read-only commands (marked "print") recompute every paper
number from them in under a second. The run commands regenerate them;
times are from the run logs in `logs/`, on one AMD Ryzen 7 7735HS machine.
"Summed" is the sum of the per-test wall-clock seconds that the paper reports.
"Wall" is the elapsed time of the whole batch.

| Paper number | Command | Input | Output | Time, concurrency |
|---|---|---|---|---|
| Table 3, RQ5 text (990 tests: 134/855/1, 38 non-minimal; BS 11 of 12; RS(5,7) 12 of 77 in 318 s; witnesses) | print: `python experiments/rq5/table3.py _lazy` | `results/cegar_region{_small,,_rel_small,_rel,_rs57}_lazy.json` | stdout | < 1 s |
| RQ5 counts, supplement Table C, Limits paragraph minimal proofs (4, 2, 1 vs 4, 4, 3; 2, 1, 1) | print: `python experiments/rq5/inventory.py` | the same files, the v7 files and `results/cegar_region_lazy_notest.json` | stdout | < 1 s |
| The lazy runs behind both rows above | run: `bash experiments/rq5/rq5_lazy_all.sh`, then `python experiments/rq5/rq5_lazy_compare.py` | `spec_lazy_*.json` (7 jobs) | `results/work/v8lazy_<tag>.json` and `.log`, then the five `results/cegar_region*_lazy.json` | 2,264 s summed; wall about 17 min: wave 1 (rs57, rs-wide, rs-rel-wide; 3 jobs at once, 120 s per test) about 16 min, wave 2 (small-abs, small-rel, rs-near, rs-rel-near; 4 jobs at once, no limit) about 1 min |
| Ablation 1: one rule table, the v7 prover (2,189 tests: 273/1,803/113, 30,859 s) | run, one process per job: `python experiments/rq5/rq5_job.py experiments/results/work/v7_<tag>.json experiments/rq5/rq5_<tag>.json`, then `python experiments/rq5/rq5_merge.py`; print with `inventory.py` | `rq5_{small-abs,small-rel,rs-near,rs-rel-near,rs-wide,rs-rel-wide,rs57}.json` | `results/work/v7_<tag>.json`, then `results/cegar_region{_small,_rel_small,,_rel,_rs57}.json` | 30,859 s summed; wall about 3.9 h. Phase 1: small-abs, small-rel, rs-near and rs-rel-near (4 at once, no limit), about 20 min. Then rs-wide and rs-rel-wide (3 at once with the blind-search ablation job, 120 s per test), about 2.1 h. rs57 ran from the start beside them (120 s per test; the spec records 5 jobs), 13,864 s |
| Ablation 2: no runs from the centre and corners (473 tests: 52/395/26, 3,868 s; with the runs 52/410/11, 2,114.6 s) | run: `bash experiments/rq5/rq5_notest_all.sh`, then `python experiments/rq5/rq5_notest_merge.py`; print with `inventory.py` | `spec_notest_*.json` (3 jobs) | `results/work/v8notest_<tag>.json` and `.log`, then `results/cegar_region_lazy_notest.json` | 3,868 s summed; wall about 38 min, 3 jobs at once, 120 s per test |
| Check at 697,000 priors (67 regions, 158 proofs, 670,000 random and 27,000 boundary priors, 0 failures, 14 corner-only refutations) | run: `python experiments/run_paper.py region_validation` | the four `results/cegar_region*_lazy.json` of Tiger, Sensor and RS(4,4) (not RS(5,7), a single prior) | `results/region_validation.json` | 1,616 s, one process (`logs/region_validation.log`). Deterministic (seed 2027) |
| Independent recheck of the 296 proofs (all reproved with the same final grids, all confirmed, up to 103,914 abstract states, 567 s checking) | run: `python experiments/run_paper.py region_recheck` | all five `results/cegar_region*_lazy.json`; needs the RS(5,7) alpha-vectors | `results/region_recheck.json` | 876 s, one process (`logs/region_recheck.log`) |
| Re-certification of the 1,882 refutations with the fixed certificate (provenance; see below) | run: `rq5_lazy_recertify.py` on each result file (commands below) | the five `results/cegar_region*_lazy.json` | stdout (`logs/recert_committed.txt`) | under 30 s in total (25 s for RS(5,7), mostly loading its alpha-vectors) |

`run_paper.py` with no arguments runs every experiment of the paper (hours).
Always name the experiment.

### Job tags and result files

| Tag | Lazy spec | v7 spec | Result file (lazy / v7) |
|---|---|---|---|
| small-abs | `spec_lazy_small-abs.json` | `rq5_small-abs.json` | `cegar_region_small_lazy.json` / `cegar_region_small.json` |
| small-rel | `spec_lazy_small-rel.json` | `rq5_small-rel.json` | `cegar_region_rel_small_lazy.json` / `cegar_region_rel_small.json` |
| rs-near, rs-wide | `spec_lazy_rs-{near,wide}.json` | `rq5_rs-{near,wide}.json` | `cegar_region_lazy.json` / `cegar_region.json` |
| rs-rel-near, rs-rel-wide | `spec_lazy_rs-rel-{near,wide}.json` | `rq5_rs-rel-{near,wide}.json` | `cegar_region_rel_lazy.json` / `cegar_region_rel.json` |
| rs57 | `spec_lazy_rs57.json` | `rq5_rs57.json` | `cegar_region_rs57_lazy.json` / `cegar_region_rs57.json` |

Ablation 2 uses `spec_notest_{rs-wide,rs-rel-wide,rs57}.json`, and
`rq5_notest_merge.py` joins them into `cegar_region_lazy_notest.json`.

The merge scripts (`rq5_lazy_compare.py`, `rq5_merge.py`,
`rq5_notest_merge.py`) overwrite the committed result files. Run on the
original work files (gitignored, not in the artifact), they reproduce all
eleven files byte for byte. After a
rerun, check the changes with `git diff --stat experiments/results`.
`rq5_lazy_compare.py` also prints the v7-against-lazy totals and any
contradiction, unsound proof, unconfirmed witness or unrechecked proof
("PROBLEMS none" for the paper's files). `rq5_merge.py` prints "MISSING
cegar_region_blind.json": the blind-search ablation is no longer in the paper,
and its spec is not included.

### Re-certification commands

```
python experiments/rq5/rq5_lazy_recertify.py experiments/results/cegar_region_small_lazy.json
python experiments/rq5/rq5_lazy_recertify.py experiments/results/cegar_region_lazy.json
python experiments/rq5/rq5_lazy_recertify.py experiments/results/cegar_region_rel_small_lazy.json relative
python experiments/rq5/rq5_lazy_recertify.py experiments/results/cegar_region_rel_lazy.json relative
python experiments/rq5/rq5_lazy_recertify.py experiments/results/cegar_region_rs57_lazy.json absolute mid
```

The second argument is `relative` or any other word, and the third is the
`policy_graphs` folder. The Ablation 2 file mixes absolute and relative rows,
so re-certify its parts instead: `results/work/v8notest_rs-wide.json`,
`v8notest_rs-rel-wide.json relative` and `v8notest_rs57.json absolute mid`.
These exist only after a rerun.

## Which results the current code cannot regenerate exactly

- **Lazy wave 1 (RS(5,7); RS(4,4) absolute at ±1.5 and ±2.5; relative at
  ±1.5).** These jobs ran on an uncommitted working tree, before the fix
  that makes a certificate check the candidate on exact log-odds instead of
  values rounded to 1e-12. That code state is not in the repository, so these
  rows cannot be regenerated with the code that produced them. The other
  lazy jobs and Ablation 2 ran after the fix but before the commit, so their
  exact code is not recorded either. The prover in `policy_landmarks/cegar.py`
  is the fixed one, and since then it has changed only to return the final
  grid. A rerun uses the same settings, but the 120 s limits with three jobs
  at once can move the undecided counts. Instead of a rerun, the evidence is:
  - Every committed refutation passes the fixed certificate: 1,817 in
    `logs/rc1-6.txt`, the 395 of Ablation 2 in `logs/nc1-3.txt`, and all
    1,882 in the committed files in `logs/recert_committed.txt` (current code).
    The 65 RS(5,7) witnesses are the uniform prior in both the main and the
    ablation run.
  - Every proof was reproved by the current code with the same final grid and
    confirmed by `region_check` (`region_recheck` above).
- **Ablation 1 (the v7 rule-table prover)** needs no old code. It is
  `exp_cegar_region(prover="rules")`, the default, and `cegar.verify` has not
  changed since those runs. The box test was later vectorized and returns the
  same action sets. Its rows have 120 s limits and RS(5,7) took 13,864 s, so a
  rerun can differ in the undecided tests and the times. The original v7
  runner shell script was not kept; the order above comes from
  `logs/v7_status.log`.
- `region_validation` (seeded) and `region_recheck` run on the current code
  and are reproducible from the committed result files.

## Files

- `rq5_lazy_job.py`, `rq5_lazy_job2.py`: one lazy-prover job
  (`<out.json> <spec.json>`). `job2` adds the spec key `test_first`, used by
  Ablation 2. Both use the FF search and recheck every proof by blind search.
- `rq5_lazy_all.sh`, `rq5_notest_all.sh`: start the lazy jobs and the
  Ablation 2 jobs in the waves above. They write to `experiments/results/work/`
  and create it.
- `rq5_job.py`: one v7 rule-table job (Ablation 1).
- `rq5_lazy_compare.py`, `rq5_merge.py`, `rq5_notest_merge.py`: merge the
  work files into the result files.
- `rq5_lazy_recertify.py`: re-certify the refutations of a rows file.
- `table3.py`, `inventory.py`: print the paper's numbers (read-only).
  `table3.py` with no argument prints the v7 Table 3 (990 tests:
  129/851/10).
- `logs/`: the job logs and status logs of the runs, the re-certification
  logs, and the `run_paper.py` logs of `region_validation` and
  `region_recheck`. In the last two, the absolute repository path is
  replaced by `<repo>`.

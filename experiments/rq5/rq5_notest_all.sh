#!/bin/bash
# Ablation: the wide rows and RS(5,7) with the lazy prover but without the centre/corner test (3 jobs, as in wave 1).
cd "$(dirname "$0")"   # experiments/rq5: the job scripts and specs
W=../results/work       # experiments/results/work (gitignored)
mkdir -p $W
run() { python rq5_lazy_job2.py $W/v8notest_$1.json spec_notest_$1.json > $W/v8notest_$1.log 2>&1; echo "$1 exit $?" >> $W/v8notest_status.log; }
: > $W/v8notest_status.log
for t in rs57 rs-wide rs-rel-wide; do run $t & done
wait
echo "all done" >> $W/v8notest_status.log

#!/bin/bash
# Wave 1: the time-limited jobs (v7 ran its wide rows three at a time, RS(5,7) with five);
# wave 2: four untimed jobs, started when the two RockSample(4,4) wide jobs end.
cd "$(dirname "$0")"   # experiments/rq5: the job scripts and specs
W=../results/work       # experiments/results/work (gitignored)
mkdir -p $W
run() { python rq5_lazy_job.py $W/v8lazy_$1.json spec_lazy_$1.json > $W/v8lazy_$1.log 2>&1; echo "$1 exit $?" >> $W/v8lazy_status.log; }
: > $W/v8lazy_status.log
run rs57 & R57=$!
run rs-wide & A=$!
run rs-rel-wide & B=$!
wait $A $B
echo "wave1 done" >> $W/v8lazy_status.log
for t in small-abs small-rel rs-near rs-rel-near; do run $t & done
wait
echo "all done" >> $W/v8lazy_status.log

#!/bin/sh
# Belief-graph enumeration time and memory (review item 30) on re-solves of the larger
# models, with the paper's SARSOP limits, and the QMDP simulations of Channel and Mine
# (review item 32: the number of simulated runs). Run from the repository root.
D=experiments/policy_graphs/timing
for s in "channel 3" "mine 4" "mine 9"; do
  SOLVER=qmdp julia --project=pomdp pomdp/simulate_policy.jl probe $s 0.85 > "$D/qmdp-sim-$(echo $s | tr ' ' '-').log" 2>&1
done
SARSOP_TIME=120 julia --project=pomdp pomdp/extract_policy_graph.jl rocksample 5 5 1 "$(pwd)/$D/rocksample-5-5-s1.json" > $D/rs55.log 2>&1
SARSOP_TIME=300 julia --project=pomdp pomdp/extract_policy_graph.jl rocksample 7 8 1 "$(pwd)/$D/rocksample-7-8-s1.json" > $D/rs78.log 2>&1
SARSOP_TIME=900 SARSOP_INIT_TIME=600 julia --project=pomdp pomdp/extract_policy_graph.jl rocksample 8 8 1 "$(pwd)/$D/rocksample-8-8-s1.json" > $D/rs88.log 2>&1
SARSOP_TIME=900 SARSOP_INIT_TIME=600 julia --project=pomdp pomdp/extract_policy_graph.jl rocksample 11 11 1 "$(pwd)/$D/rocksample-11-11-s1.json" > $D/rs1111.log 2>&1
SARSOP_TIME=600 SARSOP_INIT_TIME=300 julia --project=pomdp pomdp/extract_policy_graph.jl tag "$(pwd)/$D/tag.json" > $D/tag.log 2>&1
grep -h "enumerate=\|nodes=" $D/*.log

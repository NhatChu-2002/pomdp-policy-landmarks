# Independent checks of the knowledge view

These scripts check `extraction.knowledge_graph` (the knowledge view of the initial hidden
state) without reusing its code path. Run them from the repository root.

| Script | What it checks | Output |
|---|---|---|
| `simulate_model.jl` | Simulates RockSample(4,4) seed 1 and RockSample(7,8) with the RockSample.jl model (20,000 runs each): true rocks from the prior, the graph's actions, observations from the model, and its own Bayes update of each rock's initial quality. Every `K or Knot` landmark and listed ordering of `results/knowledge.json` must hold on every run that ends. Run: `julia --project=pomdp experiments/audit/simulate_model.jl` | `julia-model.json` |
| `rock_check.py` | The same check with a separate Python simulator, on all nine RockSample maps | `rock-check.json` |
| `graph_check.py` | Recomputes set steps from the joint beliefs, checks that unfolding keeps every edge, belief, and weight, and compares RHW's knowledge landmarks with the exact search. The RHW part reads Fast Downward logs from `experiments/audit/work/knowledge/<policy>/fd.log`; write them by running `exp_knowledge` with its work folder pointed there, or skip that part | `graph-check.json` |
| `scope_examples.py` | Small models where keeping a fact would be wrong: a later observation that bears on the old value, and a change that keeps the expected probability. They mark the limits stated in the paper | printed |

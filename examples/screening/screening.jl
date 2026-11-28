# Landmarks of a screening policy: an illustrative model, not clinical advice.
#
# A patient is sick with prior probability 0.2. Test A costs 1 and is right with
# probability ACC_A; test B costs 5 and is right with probability 0.95. Treating or
# discharging ends the episode. SARSOP solves the model, and export_landmark_graph writes
# the policy's belief graph for the landmark tool:
#
#   julia --project=pomdp examples/screening/screening.jl          (from the repository root)
#   python -m policy_landmarks graph examples/screening/screening.json
#   python -m policy_landmarks diff examples/screening/screening.json examples/screening/screening-better-A.json
#
# The second file re-solves the model with a more accurate test A (0.9), the maintenance
# case: same model, new sensor, solved again.

include(joinpath(@__DIR__, "..", "..", "pomdp", "extract_policy_graph.jl"))
using QuickPOMDPs

function screening(acc_a)
    acc = Dict(:testA => acc_a, :testB => 0.95)
    QuickPOMDP(
        states = [:sick, :well, :done],
        actions = [:testA, :testB, :treat, :discharge],
        observations = [:pos, :neg, :none],
        discount = 0.95,
        initialstate = SparseCat([:sick, :well], [0.2, 0.8]),
        isterminal = s -> s == :done,
        transition = (s, a) -> a in (:treat, :discharge) ? Deterministic(:done) : Deterministic(s),
        observation = (a, sp) -> !(a in (:testA, :testB)) ? Deterministic(:none) :
            sp == :sick ? SparseCat([:pos, :neg], [acc[a], 1 - acc[a]]) :
                          SparseCat([:pos, :neg], [1 - acc[a], acc[a]]),
        reward = (s, a) -> a == :testA ? -1.0 : a == :testB ? -5.0 :
                 a == :treat ? (s == :sick ? 20.0 : -30.0) : (s == :well ? 10.0 : -100.0),
    )
end

# Levels count net test-A readings of the original test (unit = its log-odds, log 4), so
# both policies are read on the same scale; a test-B reading counts as about 2.1 of them.
for (acc_a, name) in ((0.8, "screening"), (0.9, "screening-better-A"))
    m = screening(acc_a)
    policy, _ = solve_policy(m; max_time = 10.0)
    export_landmark_graph(m, policy, joinpath(@__DIR__, "$name.json");
                          hidden = s -> (sick = s == :sick,),
                          ends = a -> a in (:treat, :discharge),
                          unit = log(0.8 / 0.2))
end

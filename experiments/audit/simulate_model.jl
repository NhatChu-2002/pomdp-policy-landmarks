# Sample the installed model itself. The graph supplies only policy actions and routing.
using Random, POMDPs, RockSample
const JSON = Base.require(Base.PkgId(Base.UUID("682c06a0-de6a-54ab-a142-c8b1cf79cde6"),"JSON"))
const here = @__DIR__
function run_model(name, N)
    g = JSON.parsefile(joinpath(here, "..", "policy_graphs", name*".json"))
    k = g["k"]; size = g["n"]
    rock_pos = Vector{Tuple{Int,Int}}(undef,k)
    for (xy,r) in g["rock_at"]
        rock_pos[parse(Int,r[5:end])] = Tuple(parse.(Int,split(xy,"-")))
    end
    m = RockSamplePOMDP(map_size=(size,size),rocks_positions=rock_pos,init_pos=(1,1),
                        sensor_efficiency=20.0,discount_factor=0.95,good_rock_reward=20.0)
    prior=initialstate(m); rng=MersenneTwister(20261130)
    edges=Dict((e["from"],parse(Int,e["obs"]))=>e["to"] for e in g["edges"])
    actions=[n["kind"]=="inner" ? parse(Int,n["action"]) : 0 for n in g["nodes"]]
    row=JSON.parsefile(joinpath(here,"..","results","knowledge.json"))[name]
    goals=String.(row["landmarks"])
    orders=[split(s," < ") for s in row["orderings"]]
    labels=Dict(parse(Int,match(r"rock([0-9]+)",s).captures[1])=>s for s in goals if startswith(s,"kn-"))
    ended=missing=violated=sample6=low6=half6=0
    for run in 1:N
        state=rand(rng,prior); i=0; p=fill(0.5,k); consumed=falses(k); hit=Dict{String,Int}(); sampled_low=false; sampled_half=false
        for step in 0:999
            action=actions[i+1]
            if action==0
                @assert isterminal(m,state)
                ended+=1; missing+=any(!haskey(hit,s) for s in goals)
                violated+=any(!haskey(hit,a) || !haskey(hit,b) || hit[a]>=hit[b] for (a,b) in orders)
                if k>=6
                    sample6+=consumed[6]; low6+=sampled_low; half6+=sampled_half
                end
                break
            end
            xy=state.pos
            get!(hit,"at(c$(xy[1])-$(xy[2]))",step)
            next=rand(rng,transition(m,state,action))
            obs=rand(rng,observation(m,action,next))
            if action>5
                r=action-5
                if !consumed[r]
                    # Independent scalar Bayes update for the ORIGINAL rock, using the published likelihood.
                    acc=(1+2.0^(-hypot(xy[1]-rock_pos[r][1],xy[2]-rock_pos[r][2])/20))/2
                    a,b=obs==1 ? (acc,1-acc) : (1-acc,acc)
                    p[r]=p[r]*a/(p[r]*a+(1-p[r])*b)
                    if haskey(labels,r) && max(p[r],1-p[r])>=.95-1e-12
                        get!(hit,labels[r],step+1)
                    end
                end
            elseif action==1
                @assert obs==3
                r=findfirst(==(Tuple(xy)),rock_pos)
                if !isnothing(r) && !consumed[r]
                    if r==6
                        sampled_low=.05<p[r]<.95; sampled_half=p[r]==.5
                    end
                    consumed[r]=true
                end
            end
            state=next; i=edges[(i,obs)]
        end
    end
    return (;N,ended,missing,violated,sample6,low6,half6)
end
results=Dict(n=>run_model(n,20000) for n in ["rocksample-4-4-s1","rocksample-7-8-s1"])
open(joinpath(here,"julia-model.json"),"w") do io
    JSON.print(io,results,2)
end
println(results)

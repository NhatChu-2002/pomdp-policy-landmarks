"""Follow graph actions but generate hidden qualities and observations from RockSample.jl.
See src/{actions,states,observations,transition}.jl in the installed bWyLQ package.
No graph belief or edge probability is read here."""
import json, math, random, re, time
from collections import Counter, defaultdict
from pathlib import Path
A=Path(__file__).resolve().parent
E=A.parent
def read(p):return json.loads(p.read_text())
def simulate(name,N,seed,knowledge,order):
    g=read(E/'policy_graphs'/(name+'.json'))
    at={tuple(map(int,xy.split('-'))):int(v[4:])-1 for xy,v in g['rock_at'].items()}
    loc={i:p for p,i in at.items()}; k=g['k']; size=g['n']
    edges={(e['from'],int(e['obs'])):e['to'] for e in g['edges']}
    actions=[int(n['action']) if n['kind']=='inner' else 0 for n in g['nodes']]
    targets=knowledge['landmarks']; orders=[s.split(' < ') for s in knowledge['orderings']]
    seq=[int(v[4:])-1 for v in order if any(t.startswith('kn-'+v+'(') for t in targets)]
    labels={int(re.search(r'rock(\d+)',t)[1])-1:t for t in targets if t.startswith('kn-')}
    rng=random.Random(seed);counts=Counter();sample=defaultdict(Counter); first_times=Counter(); example={}
    accuracy={(xy,r):(1+2**(-math.dist(xy,loc[r])/20))/2 for xy in [(x,y) for x in range(1,size+1) for y in range(1,size+1)] for r in range(k)}
    for _ in range(N):
        true=[rng.random()<.5 for _ in range(k)];p=[.5]*k; consumed=set();hit={};at_sample={};i=0;x=y=1
        for step in range(1000):
            a=actions[i]
            if not a:break
            hit.setdefault('at(c%d-%d)'%(x,y),step)
            o=3
            if a>=6:
                r=a-6; acc=accuracy[(x,y),r];truth=true[r] and r not in consumed
                o=1 if (rng.random()<acc)==truth else 2
                if r not in consumed:
                    good,bad=(acc,1-acc) if o==1 else (1-acc,acc)
                    p[r]=p[r]*good/(p[r]*good+(1-p[r])*bad)
                    if r in labels and max(p[r],1-p[r])>=.95-1e-12:hit.setdefault(labels[r],step+1)
            elif a==1 and (x,y) in at:
                r=at[x,y];at_sample.setdefault(r,p[r]);consumed.add(r)
            else:
                dx,dy={1:(0,0),2:(0,1),3:(1,0),4:(0,-1),5:(-1,0)}[a]
                x=max(1,min(size+1,x+dx));y=max(1,min(size,y+dy))
            i=edges[i,o]
        else:counts['censored']+=1;continue
        counts['ended']+=1
        counts['missing']+=int(any(t not in hit for t in targets))
        counts['violated_listed_order']+=int(any(a not in hit or b not in hit or hit[a]>=hit[b] for a,b in orders))
        bad=any(hit.get(labels[a],1e9)>=hit.get(labels[b],1e9) for a,b in zip(seq,seq[1:]))
        counts['violated_full_evidence_sequence']+=bad
        if bad and not example: example={str(r+1):hit.get(labels[r]) for r in seq}
        for r,t in labels.items():
            if t in hit:first_times[r+1]+=hit[t]
        for r,q in at_sample.items():sample[r+1][round(q,7)]+=1
    return {'N':N,'seed':seed,'counts':counts,'first_sample_initial_p':dict(sample),'mean_time_95':{r:n/counts['ended'] for r,n in first_times.items()},'example_95_times':example}
if __name__=='__main__':
    K=read(E/'results/knowledge.json');B=read(E/'results/bins.json');out={};start=time.perf_counter()
    for n in B:
        size=20000 if n in ('rocksample-4-4-s1','rocksample-7-8-s1') else 3000
        out[n]=simulate(n,size,20261130,K[n],B[n]['default']['resolution_order'])
        print(n,out[n]['counts'],flush=True)
    (A/'rock-check.json').write_text(json.dumps(out,indent=2))
    print('wall',time.perf_counter()-start)

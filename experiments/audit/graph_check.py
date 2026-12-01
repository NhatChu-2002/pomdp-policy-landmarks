"""Independent scan of the exported joint state distributions, structural unfolding,
unconditional sample frequencies, confidence bottlenecks and first-passage expectations."""
import heapq,json,math,os,re,sys
from collections import defaultdict,Counter
from pathlib import Path
os.environ['OPENBLAS_NUM_THREADS']='1'
import numpy as np
from scipy.sparse import csr_matrix,eye
from scipy.sparse.linalg import spsolve
A=Path(__file__).resolve().parent;E=A.parent;sys.path.insert(0,str(E.parent))
from policy_landmarks import extraction as X
K=json.loads((E/'results/knowledge.json').read_text());out={}
def marg(g,n):
    states=g['states']; b=[(int(s),float(v)) for s,v in (t.split(':') for t in n['belief'].split())]
    if g['problem']=='generic':
        b=[(s,v) for s,v in b if s not in g['terminal_states']]
        return {k:sum(v for s,v in b if s in indices)/sum(v for s,v in b) for k,indices in g['hidden'].items()} if b else {}
    if n['kind']=='terminal':return {}
    if g['problem']=='rocksample':
        return {'rock'+str(j+1):math.fsum(v for s,v in b if states[s].split('|')[1][j]=='1') for j in range(g['k'])}
    if g['problem']=='tiger':groups={'direction':{'left'}}
    elif g['problem']=='sensor':groups={k:{s for s in states if token in s} for k,token in [('sensor-a','a-ok'),('sensor-b','b-ok')]}
    else:groups={k:{k} for k in states if k!='done'}
    return {k:math.fsum(v for s,v in b if states[s] in group) for k,group in groups.items()}
def chain(g):
    n=len(g['nodes']);F,T,W=zip(*[(e['from'],e['to'],e['p']) for e in g['edges']])
    return csr_matrix((W,(F,T)),shape=(n,n))
def bottleneck(nodes,edges,m,setting,r):
    queue=[(0.,0,False)];seen=set()
    while queue:
        peak,i,frozen=heapq.heappop(queue)
        if (i,frozen) in seen:continue
        seen.add((i,frozen))
        if not frozen and m[i]:peak=max(peak,m[i][r],1-m[i][r])
        if nodes[i]['kind']!='inner':return peak
        frozen=frozen or setting.get(i)==r
        for p,j,o in edges[i]:
            if p>0:heapq.heappush(queue,(peak,j,frozen))
def hits(P,target,live):
    # Undiscounted counts before reaching a target; only states that can reach it.
    rev=P.T.tocsr(); reached=set(target);todo=list(target)
    for i in todo:
        for j in rev[i].indices:
            if j in live and j not in reached:reached.add(j);todo.append(j)
    f=sorted(reached-set(target));ans=np.zeros(P.shape[0]);ans[list(target)]=1.
    if f:
        M=eye(len(f),format='csr')-P[f][:,f];ans[f]=spsolve(M,P[f].dot(ans));times=spsolve(M,ans[f])
        return float(ans[0]),float(times[f.index(0)]/ans[0]) if 0 in f else 0.
    return float(ans[0]),0.
def check(path):
    g=json.loads(path.read_text());ns=g['nodes'];m=[marg(g,n) for n in ns];edges=defaultdict(list)
    for e in g['edges']:edges[e['from']].append((e['p'],e['to'],e['obs']))
    setting={};stable=0.;changed=1.;sample=0
    for i,es in edges.items():
        if any(not m[j] for _,j,_ in es):continue
        rock=None
        if g['problem']=='rocksample' and ns[i]['action']=='1':
            xy=g['states'][int(ns[i]['belief'].split(':')[0])].split('|')[0].replace(',','-');rock=g['rock_at'].get(xy);sample+=1
            assert [(p,o) for p,j,o in es]==[(1.,'3')] or (len(es)==1 and es[0][2]=='3' and abs(es[0][0]-1)<1e-12)
        for r,v in m[i].items():
            drift=abs(v-sum(p*m[j][r] for p,j,o in es)/sum(p for p,j,o in es))
            if r==rock and v>0:
                assert all(m[j][r]==0 for p,j,o in es);setting[i]=r;changed=min(changed,drift)
            else:stable=max(stable,drift)
    actual=X.set_steps(g)
    assert {i:list(x)[0] for i,x in actual.items()}==setting and all(len(x)==1 for x in actual.values())
    row={'samples':sample,'flags':len(setting),'static_max_drift':stable,'smallest_change':changed if setting else None}
    if path.stem not in K:return row
    u=X.knowledge_graph(g,.05);un=u['nodes'];projection=[n.get('policy_node',n['id']) for n in un]; ue=defaultdict(list)
    for e in u['edges']:ue[e['from']].append((e['p'],projection[e['to']],e['obs']))
    for i,j in enumerate(projection):
        assert sorted(edges[j])==sorted(ue[i]) and all(ns[j][k]==un[i][k] for k in ['action','belief','kind'])
    row.update(nodes=[len(ns),len(un)],value_delta=abs(X.policy_value(g)-X.policy_value(u)),termination_delta=abs(X.p_end(g)[0]-X.p_end(u)[0]))
    P=chain(g);live={n['id'] for n in ns if n['kind']=='inner'}
    row['peak']={r:bottleneck(ns,edges,m,setting,r) for r in m[0]}
    if setting:
        times={};freq={}
        for r in m[0]:
            stops={i for i,rock in setting.items() if r==rock}
            targets={i for i,ms in enumerate(m) if ms and max(ms[r],1-ms[r])>=.95-1e-9}
            p,t=hits(P,targets,live-stops)
            if p>=1-1e-8:times[r]=t
            probs=sorted({round(m[i][r],6) for i in stops})
            freq[r]={str(q):hits(P,{i for i in stops if round(m[i][r],6)==q},live-stops)[0] for q in probs}
        row['mean_first_95']=times;row['first_sample_mass']=freq
    # Parse only FD landmark definitions, never ordering references, and compare entire fact sets.
    lines=(A/'work/knowledge'/path.stem/'fd.log').read_text().splitlines()
    rhw=set()
    for line in lines:
        if line.startswith('LM '):
            facts=re.findall(r'(?:NegatedAtom|Atom) ([^\s]+)',line.split(' Achievers')[0])
            if facts and all(f.startswith('kn-') for f in facts) and 'NegatedAtom' not in line:rhw.add(frozenset(facts))
    want=[t for t in K[path.stem]['landmarks'] if t.startswith('kn-')]
    row['rhw_matches']=sum(frozenset(t.lower().split(' | ')) in rhw for t in want)
    row['rhw_case_sensitive']=sum(frozenset(t.split(' | ')) in rhw for t in want)
    assert row['rhw_matches']==len(want)
    return row
for path in sorted((E/'policy_graphs').glob('*.json'))+sorted((E.parent/'examples/screening').glob('*.json')):
    out[path.stem]=check(path)
(A/'graph-check.json').write_text(json.dumps(out,indent=2))
print(len(out),'graphs',sum(v['flags'] for v in out.values()),'flags')

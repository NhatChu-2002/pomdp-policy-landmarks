"""Counterexamples for two public knowledge-view assumptions. No released input is modified."""
from pathlib import Path
import sys
A=Path(__file__).resolve().parent;sys.path.insert(0,str(A.parents[1]))
from policy_landmarks import extraction as X
def test_correlated_initial_quality():
    # State labels (X,Y): 00,01,10,11. Initially X=Y with P(11)=.96.
    # reset sets X=0 silently; read observes Y perfectly, so observing Y=0
    # proves that the initial X was 0.
    nodes=[('inner','reset','0:0.04 3:0.96'),('inner','read-y','0:0.04 1:0.96'),
           ('commit_end','decide','1:1'),('commit_end','decide','0:1')]
    g={'problem':'generic','states':['00','01','10','11'],'hidden':{'x':[2,3],'y':[1,3]},
       'terminal_states':[],'observable':[None]*4,'nodes':[dict(id=i,kind=k,action=a,belief=b) for i,(k,a,b) in enumerate(nodes)],
       'edges':[dict(zip(('from','to','obs','p'),e)) for e in [(0,1,'none',1.),(1,2,'yes',.96),(1,3,'no',.04)]]}
    u=X.knowledge_graph(g,.05); c=X.controller(u,eps=.05)
    n=next(n for n in u['nodes'] if n['policy_node']==3)
    assert 'kn-x(Knot)' in c['node_state'][n['id']],c['node_state'][n['id']]
def test_mismatched_eps():
    g=X.load(A.parent/'policy_graphs/rocksample-4-4-s1.json');u=X.knowledge_graph(g,.05)
    # The public controller must reject a different epsilon or rebuild the kept facts.
    try:c=X.controller(u,eps=.001)
    except ValueError:return
    correct=X.controller(X.knowledge_graph(g,.001),eps=.001)
    assert c['edges']==correct['edges'],'produces hybrid thresholds'

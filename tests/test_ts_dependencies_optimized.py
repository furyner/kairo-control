import random
import pytest
from kairo_pc_full.ts_dependencies import components,resolve_local,build_graph

@pytest.mark.parametrize("suffix,decl",[(".js",".d.ts"),(".mjs",".d.mts"),(".cjs",".d.cts")])
def test_runtime_pair_and_ambiguity(suffix,decl):
    name="lib"+suffix
    companion="lib"+decl
    assert resolve_local("a.ts","./"+name,{name,companion})==(name,"resolved")
    assert resolve_local("a.ts","./"+name+"?raw",{name,companion})==(name,"resolved")
    other={".js":"lib.ts",".mjs":"lib.mts",".cjs":"lib.cts"}[suffix]
    assert resolve_local("a.ts","./"+name,{name,companion,other})==(None,"ambiguous")

def test_stem_and_index_ambiguity():
    assert resolve_local("src/a.ts","./lib",{"src/lib","src/lib/index.ts"})==(None,"ambiguous")
    assert resolve_local("src/a.ts","./lib/",{"src/lib","src/lib/index.ts"})==("src/lib/index.ts","resolved")

def test_scc_against_mutual_reachability():
    rng=random.Random(121)
    for _ in range(60):
        nodes={str(i) for i in range(rng.randint(1,35))}
        ordered=sorted(nodes)
        adj={n:{m for m in ordered if rng.random()<.09} for n in ordered}
        rev={n:{m for m in nodes if n in adj[m]} for n in nodes}
        def visit(n):
            seen={n}
            pending=[n]
            while pending:
                for m in adj[pending.pop()]:
                    if m not in seen:
                        seen.add(m);pending.append(m)
            return seen
        reach={n:visit(n) for n in nodes}
        groups={tuple(sorted(m for m in reach[n] if n in reach[m])) for n in nodes}
        expected=sorted([list(g) for g in groups if len(g)>1 or g[0] in adj[g[0]]],key=lambda c:(-len(c),c))
        assert components(nodes,adj,rev)==expected

def test_large_iterative_cycle():
    nodes={str(i) for i in range(1500)}
    adj={str(i):{str((i+1)%1500)} for i in range(1500)}
    rev={str(i):{str((i-1)%1500)} for i in range(1500)}
    assert components(nodes,adj,rev)==[sorted(nodes)]

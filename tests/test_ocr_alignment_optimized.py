import random
from kairo_pc_full.ocr_engine import align_readings

def reading(rects):
    return {"lines":[{"words":[{"text":str(i),"rect":r} for i,r in enumerate(rects)]}]}

def test_touching_edges_and_degenerate_boxes():
    a=reading([[0,0,10,10],[20,0,30,10],[5,5,5,20]])
    b=reading([[0,10,10,20],[30,0,40,10]])
    r=align_readings(a,b)
    assert r["counts"]=={"agreement":0,"single_reading":5,"conflict":0}

def test_fractional_threshold_and_transitive_group():
    a=reading([[0.,0.,10.,10.],[10.,0.,20.,10.]])
    b=reading([[5.,0.,15.,10.]])
    r=align_readings(a,b)
    assert len(r["groups"])==1
    assert r["groups"][0]["word_counts"]==[2,1]
    assert r["groups"][0]["status"]=="conflict"

def test_full_word_limit_grid():
    rects=[[i%20*45,i//20*24,i%20*45+35,i//20*24+18] for i in range(1000)]
    r=align_readings(reading(rects),reading(rects))
    assert not r["partial"] and r["counts"]["agreement"]==1000
    assert len(r["groups"])==1000

def test_random_groups_against_pairwise_oracle():
    rng=random.Random(313)
    for _ in range(80):
        rects=[]
        for j in range(2):
            group=[]
            for i in range(rng.randrange(1,35)):
                x,y=rng.randrange(-20,100),rng.randrange(-20,100)
                group.append([x,y,x+rng.randrange(1,50),y+rng.randrange(1,50)])
            rects.append(group)
        a,b=rects
        n=len(a)
        adj=[set() for _ in a+b]
        for i,x in enumerate(a):
            for j,y in enumerate(b):
                w=max(0,min(x[2],y[2])-max(x[0],y[0]))
                h=max(0,min(x[3],y[3])-max(x[1],y[1]))
                minimum=min((x[2]-x[0])*(x[3]-x[1]),(y[2]-y[0])*(y[3]-y[1]))
                if 2*w*h>=minimum:
                    adj[i].add(n+j);adj[n+j].add(i)
        seen=set();expected=[]
        for i in range(len(adj)):
            if i in seen:continue
            stack=[i];seen.add(i);group=[]
            while stack:
                j=stack.pop();group.append(j)
                for k in adj[j]:
                    if k not in seen:seen.add(k);stack.append(k)
            boxes=[(a+b)[j] for j in group]
            expected.append(([min(r[0] for r in boxes),min(r[1] for r in boxes),max(r[2] for r in boxes),max(r[3] for r in boxes)],[sum(j<n for j in group),sum(j>=n for j in group)]))
        result=align_readings(reading(a),reading(b))
        assert sorted((g["rect"],g["word_counts"]) for g in result["groups"])==sorted(expected)

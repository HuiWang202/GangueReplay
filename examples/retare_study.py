"""Independent exact checks using physical mass endpoints and planar line arrangements."""
import argparse
from fractions import Fraction as F
from itertools import combinations, pairwise, product
from pathlib import Path
from random import Random

from cohort_scale_study import ABOVE, WITHIN, ALL, atoms, direct_scores, encode, grades, worlds
from ganguereplay.files import new_output, write_csv, write_json
from ganguereplay.linear_feasibility import SearchBudget, witness
from ganguereplay.retare import analyse

ZERO=F(0)


def fixed_worlds(items,limit,offset,radii):
    fixed=[]
    for outlet,role,m,band,sid in items:
        if m is not None:
            lo,hi=m+offset[sid]-radii[sid],m+offset[sid]+radii[sid]
            if band:
                lo,hi=max(lo,band[0]),min(hi,band[1])
            assert lo<=hi
            band=lo,hi
        fixed.append((outlet,role,None,band))
    return worlds(fixed,limit,ZERO,ZERO)


def encode_case(data,limits,patterns,radii,bounds):
    bare=[[item[:4] for item in batch] for batch in data]
    entry,*rest=encode(bare,limits,patterns,ZERO,bounds[0])
    entries=[]
    for s in range(len(radii)):
        reads=[r for r in entry['readings'] if data[int(r['run_id'])][int(r['object_id'])][4]==s]
        entries.append(dict(entry,session_id=str(s),readings=reads,repeatability_kg=radii[s],correction_kg=bounds[s]))
    return dict(sessions=entries),*rest


def clipping(items,radii,bounds):
    cuts=[]
    for sid,r in enumerate(radii):
        lo,hi=bounds[sid]
        bands=[(m,b) for batch in items for _,_,m,b,s in batch if s==sid and b is not None]
        for m,(a,b) in bands:
            lo,hi=max(lo,a-m-r),min(hi,b-m+r)
        assert lo<=hi
        knots={lo,hi}
        for m,(a,b) in bands:
            knots.update(t for t in (a-m+r,b-m-r) if lo<t<hi)
        cuts.append(list(pairwise(sorted(knots))) or [(lo,hi)])
    return cuts


def arrange(lines,box):
    """Cover all faces, edges and vertices, including an isolated equality or a zero-width box."""
    (x0,x1),(y0,y1)=box
    xs={x0,x1}
    for a,b,c in lines:
        if a:
            for y in (y0,y1):
                x=-(b*y+c)/a
                if x0<=x<=x1:xs.add(x)
    for (a,b,c),(d,e,f) in combinations(lines,2):
        det=a*e-b*d
        if det:
            x,y=(b*f-c*e)/det,(c*d-a*f)/det
            if x0<=x<=x1 and y0<=y<=y1:xs.add(x)
    for x in atoms(xs):
        ys={y0,y1}
        for a,b,c in lines:
            if b:
                y=-(a*x+c)/b
                if y0<=y<=y1:ys.add(y)
        for y in atoms(ys):
            yield x,y


def oracle(data,limits,patterns,radii,bounds):
    attainable=set()
    points=set()
    for box in product(*clipping(data,radii,bounds)):
        (x0,x1),(y0,y1)=box
        lines=set()
        for items,limit in zip(data,limits,strict=True):
            at=[fixed_worlds(items,limit,p,radii) for p in ((x0,y0),(x1,y0),(x0,y1))]
            for left,right,up in zip(*at,strict=True):
                if left[0]==0 or left[1]:continue
                a=(right[2]-left[2])/(x1-x0) if x1!=x0 else ZERO
                b=(up[2]-left[2])/(y1-y0) if y1!=y0 else ZERO
                if a or b:
                    norm=next(v for v in (a,b) if v)
                    lines.add((a/norm,b/norm,(left[2]-a*x0-b*y0)/norm))
        points.update(arrange(lines,box))
    for pt in points:
        grading=[grades(fixed_worlds(batch,l,pt,radii)) for batch,l in zip(data,limits,strict=True)]
        attainable.update(direct_scores(grading,patterns))
    return attainable,len(points)


def crossing(matrix,n):
    """Closed-polytope vertex by exact Gaussian elimination, independently of projection."""
    rows=[list(a)+[b] for a,b,_ in matrix]
    for i in range(n):
        j=next((j for j in range(i,n) if rows[j][i]),None)
        if j is None:return None
        rows[i],rows[j]=rows[j],rows[i]
        pivot=rows[i][i]
        rows[i]=[x/pivot for x in rows[i]]
        for j in range(n):
            if i!=j:
                k=rows[j][i]
                rows[j]=[x-k*y for x,y in zip(rows[j],rows[i],strict=True)]
    return tuple(row[-1] for row in rows)


def check_projection(box,conditions):
    n=len(box)
    rows=list(conditions)
    for i,(lo,hi) in enumerate(box):
        unit=tuple(F(i==j) for j in range(n))
        rows.extend([(unit,hi,False),(tuple(-a for a in unit),-lo,False)])
    def residual(p,row):
        a,b,_=row
        return b-sum(x*y for x,y in zip(p,a,strict=True))
    vertices=set()
    for subset in combinations(rows,n):
        p=crossing(subset,n)
        if p is not None and all(residual(p,r)>=0 for r in rows):vertices.add(p)
    # Averaging one supporting vertex per strict row gives a common strictly feasible point.
    feasible=bool(vertices) and all(any(residual(p,r)>0 for p in vertices) for r in rows if r[2])
    actual=witness(box,conditions,SearchBudget(1000000))
    assert (actual is not None)==feasible
    if feasible:assert all(residual(actual,r)>0 if r[2] else residual(actual,r)>=0 for r in rows)
    return feasible


def cases(rng):
    for i in range(64):
        eps=(F(0),F(1,10**18),-F(1,10**18),F(1,100))[i%4]
        radii=(F((i//4)%2,200),F((i//8)%2,200))
        bounds=[(-F(1,50),F(1,50))]*2
        if i%13==0:bounds[1]=(F(1,100),F(1,100))
        limits=[F(3,5),F(1,2)]
        patterns=[(WITHIN,ABOVE),(WITHIN,ABOVE)]
        data=[[('product',0,F(6)+eps,None,0),('product',1,F(9),None,1)],
              [('product',1,F(2),None,0),('product',0,F(2),None,1)]]
        if i%3==0:
            data[1][1]=('product',0,F(2),(F(399,200),F(403,200)),1)
        if i%5==0:data[1][0]=('',1,F(2),None,0)
        if i%7==0:data[0][0]=('product',None,F(6)+eps,None,0)
        if i%4==1:
            data.append([('product',1,F(3),None,1),('product',0,None,(F(2),F(2)),None)])
            limits.append(F(3,5));patterns.append(rng.choice([(WITHIN,ABOVE),('partial','defer'),(ABOVE,'absent')]))
        if i%9==0:
            data[0].append(('',None,None,None,None))
        yield data,limits,patterns,radii,bounds


def run(folder):
    rng=Random(2525)
    records=[]
    witness_rows=[]
    for i,args in enumerate(cases(rng),1):
        data,limits,patterns,radii,bounds=args
        expected,probes=oracle(*args)
        result=analyse(*encode_case(*args))
        pair,=result['pairs']
        assert expected==set(pair['attainable_differences'])
        for row in result['witnesses']:
            xy=[F(row['correction_kg'][str(s)]) for s in range(2)]
            for s,cells in enumerate(clipping(data,radii,bounds)):
                assert cells[0][0]<=xy[s]<=cells[-1][1]
            grading=[grades(fixed_worlds(b,l,xy,radii)) for b,l in zip(data,limits,strict=True)]
            assert row['difference'] in direct_scores(grading,patterns)
            witness_rows.append(dict(case=i,difference=row['difference'],x_kg=str(xy[0]),y_kg=str(xy[1])))
        records.append(dict(case=i,batches=len(data),points=probes,scores=' '.join(map(str,sorted(expected))),witnesses=len(expected)))
    geometry=[]
    for i in range(150):
        n=1+i%3
        box=[(-F(1),F(1))]*n
        if i%7==0:box[0]=(ZERO,ZERO)
        rows=[(tuple(F(rng.randrange(-2,3)) for _ in range(n)),F(rng.randrange(-4,5),2),bool(rng.randrange(2))) for _ in range(1+i%5)]
        geometry.append(check_projection(box,rows))
    # An equality face with an arbitrarily thin, half-open feasible strip.
    face=[((F(1),F(-1)),ZERO,False),((F(-1),F(1)),ZERO,False)]
    for eps in (F(0),F(1,10**18),-F(1,10**18)):
        geometry.append(check_projection([(ZERO,F(1))]*2,face+[((F(1),ZERO),eps,True)]))
    counts=dict(cohorts=len(records),batches=sum(r['batches'] for r in records),planar_points=sum(r['points'] for r in records),
                score_witnesses=sum(r['witnesses'] for r in records),geometry_problems=len(geometry),geometry_feasible=sum(geometry))
    write_csv(folder/'cohorts.csv',tuple(records[0]),records)
    write_csv(folder/'witnesses.csv',tuple(witness_rows[0]),witness_rows)
    write_json(folder/'summary.json',counts)
    return counts


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output',type=Path)
    with new_output(parser.parse_args().output) as folder:
        print(run(folder))

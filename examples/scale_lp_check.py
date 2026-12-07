"""Independent continuous LP projections after enumerating unidentified outlet IDs."""
import argparse
from fractions import Fraction
from itertools import product
from pathlib import Path
from random import Random
import numpy as np
import scipy
from scipy.optimize import linprog
from ganguereplay import Config, assess_outlets
from ganguereplay.files import new_output, write_csv, write_json
from scale_study import Reading, inputs, NAMES


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument("output",type=Path);args=parser.parse_args()
    rng=Random(814913); results=[]
    for case in range(18):
        n=8+2*case; radius=(0,4,13,21)[case%4]; common=(-9,0,5,11)[case%4]
        missing=set(rng.sample(range(4,n),min(n-4,3+case%3)))
        pieces=[];actual=[];known=[]
        for i in range(n):
            nominal=rng.randrange(150,851,5)
            tagged=i%3!=2
            target=i%2==0
            z=(1 if i<2 else 0) if i<4 else rng.randrange(2)
            m=nominal+common+rng.randint(-radius,radius) if tagged else nominal+rng.randrange(-7,8)
            absolute=(min(m,nominal)-rng.randrange(6),max(m,nominal)+rng.randrange(6))
            if tagged and i%4==0:
                absolute=None
            pieces.append(Reading(nominal,target,tagged,absolute,None if i in missing else z))
            actual.append(m);known.append(z)
        totals=[sum(m for m,z in zip(actual,known) if z==flag) for flag in (1,0)]
        half=(0,3,17,35)[case%4]
        bins=[(v-half,v+half) for v in totals]
        if case%3!=2:
            bins[case%3]=None
        checks=[(1000,(1000+common-3,1000+common+3))] if case%2==0 else []
        truth,ev,scale,ticket=inputs(pieces,(-30,30),radius,checks,bins)
        audit=assess_outlets(truth,ev,Config(),scale_offset=scale,weighing=ticket).balance
        assert audit.summary["status"]=="feasible"
        dim=n+1;I=np.eye(dim);A=[];h=[]
        def band(row,lo,hi):
            A.extend([row,-row]);h.extend([hi,-lo])
        band(I[0],-30,30)
        for obs,(lo,hi) in checks:
            band(I[0],lo-obs-radius,hi-obs+radius)
        for i,p in enumerate(pieces):
            if p.tagged:
                band(I[i+1]-I[0],p.indicated-radius,p.indicated+radius)
            if p.absolute:
                band(I[i+1],*p.absolute)
        joint=np.array(A); rhs=np.array(h)
        vals={name:[] for name in NAMES};corr=[];fits=0;solves=0
        flags=np.array([p.target for p in pieces],dtype=bool)
        options=dict(method="highs",bounds=[(None,None)]*dim)
        for route in product(*[(p.route,) if p.route is not None else (0,1) for p in pieces]):
            z=np.array(route,dtype=bool)
            matrix=list(joint); limits=list(rhs)
            for mask,ticket_band in zip((z,~z),bins):
                if ticket_band:
                    a=np.r_[0,mask.astype(float)]
                    matrix.extend([a,-a]);limits.extend([ticket_band[1],-ticket_band[0]])
            mat=np.array(matrix); lim=np.array(limits)
            lo=linprog(I[0],A_ub=mat,b_ub=lim,**options);solves+=1
            if lo.status==2:
                continue
            assert lo.success
            hi=linprog(-I[0],A_ub=mat,b_ub=lim,**options);solves+=1
            assert hi.success
            corr.append((lo.fun/1000,-hi.fun/1000));fits+=1
            for name,clas in zip(NAMES[:2],(flags,~flags)):
                v=int(sum(z & clas))/int(sum(clas));vals[name].append((v,v))
            # Charnes–Cooper homogenization: y=x*t, denominator(y)=1.
            transform=np.column_stack((mat,-lim))
            for name,numer,denom in zip(NAMES[2:],(z&flags,z&~flags,z&flags,~z&flags),(flags,~flags,z,~z)):
                objective=np.r_[0,numer.astype(float),0]
                normalize=np.r_[0,denom.astype(float),0][None,:]
                scores=[]
                for sign in (1,-1):
                    lp=linprog(sign*objective,A_ub=transform,b_ub=np.zeros(len(lim)),A_eq=normalize,b_eq=[1.],
                               bounds=[(None,None)]*dim+[(0,None)],method="highs")
                    solves+=1
                    assert lp.success and lp.x[-1]>0,(case,name,lp.message)
                    recovered=lp.x[:-1]/lp.x[-1]
                    assert np.max(mat@recovered-lim)<1e-5
                    scores.append(sign*lp.fun)
                vals[name].append(scores)
        s=audit.summary
        assert fits==s["feasible_assignments"] and fits>0
        tolerance=1e-8
        def merged(bands):
            m=[]
            for lo,hi in sorted(bands):
                if m and lo<=m[-1][1]+1e-9:
                    m[-1][1]=max(m[-1][1],hi)
                else:
                    m.append([lo,hi])
            return m
        def compare_union(bands,exact):
            u=merged(bands)
            assert len(u)==len(exact),(case,u,exact)
            for actual,expected in zip(u,exact):
                assert all(abs(k-float(Fraction(e)))<tolerance for k,e in zip(actual,expected))
        compare_union(corr,s["feasible_correction_ranges_kg"])
        for name,records in vals.items():
            for x,key in ((min(v[0] for v in records),"lower"),(max(v[1] for v in records),"upper")):
                assert abs(x-float(Fraction(s["bounds"][name][key])))<tolerance
            if name in NAMES[2:]:
                compare_union(records,s["attainable_mass_ranges"][name])
        results.append(dict(case=case,objects=n,unobserved=len(missing),candidates=2**len(missing),
                            feasible_routes=fits,endpoints=12,linear_programs=solves))
    with new_output(args.output) as d:
        write_csv(d/"cases.csv",tuple(results[0]),results)
        write_json(d/"summary.json",dict(cases=len(results),min_objects=8,max_objects=42,scipy=scipy.__version__,
                    absolute_tolerance=1e-8,**{k:sum(r[k] for r in results) for k in ("candidates","endpoints","feasible_routes","linear_programs")}))
    print(args.output)


if __name__=="__main__":
    main()

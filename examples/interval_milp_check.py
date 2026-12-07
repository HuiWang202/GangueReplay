"""Check sharp mass and count ratios using binary routes and continuous per-piece weights."""
import argparse
from decimal import Decimal
from fractions import Fraction
from pathlib import Path
from random import Random

import numpy as np
import scipy
from scipy.optimize import Bounds, LinearConstraint, milp
from scipy.sparse import lil_matrix

from ganguereplay import Config, Object, OutletEvent, OutletWeighing, assess_outlets
from ganguereplay.files import new_output, write_csv, write_json

METRICS=("target_reject_count_fraction","non_target_reject_count_fraction","target_reject_mass_fraction",
         "non_target_reject_mass_fraction","reject_target_mass_share","product_target_mass_share")


def grams(value):
    return str(Decimal(int(value))/1000)


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument("output",type=Path);args=parser.parse_args()
    rng=Random(90131);rows=[]
    for case in range(20):
        n=12+2*case
        low=np.array([rng.randrange(100,510,10) for _ in range(n)])
        high=low+np.array([rng.choice((0,13,27,61)) for _ in range(n)])
        actual=[rng.randint(int(lo),int(hi)) for lo,hi in zip(low,high)]
        target=np.array([i%2==0 for i in range(n)],dtype=int); non=1-target
        true_route=[rng.randint(0,1) for _ in range(n)];true_route[:4]=[1,1,0,0]
        unobserved=set(rng.sample(range(4,n),min(n-4,4+case%5)))
        reject=sum(w*x for w,x in zip(actual,true_route));product_mass=sum(actual)-reject
        half=(0,7,23,60)[case%4];bins=[(reject-half,reject+half),(product_mass-half,product_mass+half)]
        weighing=OutletWeighing("mip","synthetic joint bins",*(tuple(map(grams,band)) for band in bins))
        cohort=[Object(str(i),"gangue" if target[i] else "coal",0,0,run_id="mip",
                       mass_low_kg=grams(low[i]),mass_high_kg=grams(high[i])) for i in range(n)]
        events=[OutletEvent("mip","r"+str(i),str(i),1,"reject" if x else "product") for i,x in enumerate(true_route) if i not in unobserved]
        result=assess_outlets(cohort,events,Config(),weighing=weighing).balance.summary
        assert result["status"]=="feasible"
        # Variables per block: binary reject indicator x, reject mass r, product mass p.
        A=lil_matrix((4*n+2,3*n),dtype=float); lb=[];ub=[]
        for i,(lo,hi) in enumerate(zip(low.tolist(),high.tolist())):
            j=4*i
            A[j,i],A[j,n+i]=-lo,1;lb.append(0);ub.append(np.inf)
            A[j+1,i],A[j+1,n+i]=-hi,1;lb.append(-np.inf);ub.append(0)
            A[j+2,i],A[j+2,2*n+i]=lo,1;lb.append(lo);ub.append(np.inf)
            A[j+3,i],A[j+3,2*n+i]=hi,1;lb.append(-np.inf);ub.append(hi)
        A[-2,n:2*n]=1;A[-1,2*n:]=1
        lb.extend([x[0] for x in bins]);ub.extend([x[1] for x in bins])
        constraint=LinearConstraint(A.tocsr(),lb,ub)
        xlo=[0 if i in unobserved else v for i,v in enumerate(true_route)]
        xhi=[1 if i in unobserved else v for i,v in enumerate(true_route)]
        domain=Bounds(np.r_[xlo,np.zeros(2*n)],np.r_[xhi,high,high])
        planted=np.r_[true_route,np.array(actual)*np.array(true_route),np.array(actual)*(1-np.array(true_route))]
        constraint_values=A.tocsr()@planted
        assert np.all(constraint_values >= np.array(lb)) and np.all(constraint_values <= np.array(ub))
        integrality=np.r_[np.ones(n),np.zeros(2*n)]
        zero=np.zeros(n);one=np.ones(n)
        # Every run has a positive denominator for each objective.
        objectives=[
          (np.r_[target,zero,zero],np.zeros(3*n),sum(target)),
          (np.r_[non,zero,zero],np.zeros(3*n),sum(non)),
          (np.r_[zero,target,zero],np.r_[zero,target,target],0),
          (np.r_[zero,non,zero],np.r_[zero,non,non],0),
          (np.r_[zero,target,zero],np.r_[zero,one,zero],0),
          (np.r_[zero,zero,target],np.r_[zero,zero,one],0)]
        solves=0;worst=0.
        for name,(a,b,constant) in zip(METRICS,objectives):
            for side,sign in (("lower",1),("upper",-1)):
                q=0.
                for _ in range(24):
                    solution=milp(c=sign*(a-q*b),bounds=domain,constraints=constraint,
                                  integrality=integrality,options={"mip_rel_gap":0.0,"presolve":False})
                    assert solution.success and solution.status==0,(case,name,side,q,solution.message)
                    solves+=1;v=solution.x
                    x=np.round(v[:n]);r=v[n:2*n];p=v[2*n:]
                    tol=1e-5
                    assert max(abs(x-v[:n]))<tol and np.all((x==0)|(x==1))
                    assert np.all(r>=low*x-tol) and np.all(r<=high*x+tol)
                    assert np.all(p>=low*(1-x)-tol) and np.all(p<=high*(1-x)+tol)
                    assert all(x[i]==true_route[i] for i in range(n) if i not in unobserved)
                    assert all(lo-tol<=mass<=hi+tol for (lo,hi),mass in zip(bins,(sum(r),sum(p))))
                    denominator=b@v+constant
                    assert denominator>0
                    value=(a@v)/denominator
                    if abs(value-q)<1e-11:break
                    q=value
                else: raise AssertionError("fractional optimum did not converge")
                exact=float(Fraction(result["bounds"][name][side]))
                error=abs(exact-value);assert error<1e-8,(case,name,side,exact,value)
                worst=max(worst,error)
        rows.append(dict(case=case,objects=n,unobserved=len(unobserved),ticket_halfwidth_g=half,
                         attained_routes=result["feasible_assignments"],endpoints=12,milp_solves=solves,
                         tolerance_met=worst<1e-8))
    with new_output(args.output) as d:
        write_csv(d/"cases.csv",tuple(rows[0]),rows)
        write_json(d/"summary.json",dict(cases=len(rows),endpoints=sum(r["endpoints"] for r in rows),
                   solves=sum(r["milp_solves"] for r in rows),minimum_objects=12,maximum_objects=50,
                   absolute_endpoint_tolerance=1e-8,scipy=scipy.__version__,
                   method="Binary routes, continuous outlet masses and iterated linear objectives"))
    print(args.output)


if __name__=="__main__":
    main()

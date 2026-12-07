"""Independent binary-program check on larger synthetic batches. Requires NumPy and SciPy."""
import argparse
from fractions import Fraction
from pathlib import Path
from random import Random

import numpy as np
import scipy
from scipy.optimize import Bounds, LinearConstraint, milp

from ganguereplay import Config, Object, OutletEvent, OutletWeighing, assess_outlets
from ganguereplay.files import new_output, write_csv, write_json


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output",type=Path)
    args=parser.parse_args()
    rng=Random(53110)
    rows=[]
    for k in range(24):
        n=24+2*k
        weights=[rng.randint(1,19) for _ in range(n)]  # integer 10 g units
        target=[int(i%2==0) for i in range(n)]
        chosen=[rng.randrange(2) for _ in range(n)]
        chosen[0],chosen[1]=0,1
        observed={i:chosen[i] for i in range(n) if rng.random()<.30}
        reject=sum(w*x for w,x in zip(weights,chosen))
        product=sum(weights)-reject
        truth=[Object(str(i),"gangue" if target[i] else "coal",0,0,run_id="milp",
                      mass_kg=str(weights[i]/100)) for i in range(n)]
        events=[OutletEvent("milp","s"+str(i),str(i),1,"reject" if x else "product") for i,x in observed.items()]
        t=OutletWeighing("milp","Exact synthetic split",reject_kg=[reject/100]*2,product_kg=[product/100]*2)
        report=assess_outlets(truth,events,Config(),weighing=t).balance.summary
        assert report["status"]=="feasible"
        intervals=[]
        lower=[observed.get(i,0) for i in range(n)]
        upper=[observed.get(i,1) for i in range(n)]
        for cost in ([w*f for w,f in zip(weights,target)],target,[1-f for f in target]):
            ends=[]
            for sense in (1,-1):
                opt=milp(c=sense*np.asarray(cost),integrality=np.ones(n),bounds=Bounds(lower,upper),
                         constraints=LinearConstraint([weights],reject,reject),
                         options={"mip_rel_gap":0.0})
                assert opt.success and opt.status==0
                bits=[round(x) for x in opt.x]
                assert all(abs(x-b)<1e-6 for x,b in zip(opt.x,bits))
                assert all(bits[i]==v for i,v in observed.items())
                assert all(x in (0,1) for x in bits) and sum(w*x for w,x in zip(weights,bits))==reject
                ends.append(sum(c*x for c,x in zip(cost,bits)))
            intervals.append(ends)
        (ml,mh),(cl,ch),(ol,oh)=intervals
        tm=sum(w for w,f in zip(weights,target) if f)
        comparisons={
            "target_reject_count_fraction":(cl,ch,sum(target)),
            "non_target_reject_count_fraction":(ol,oh,n-sum(target)),
            "target_reject_mass_fraction":(ml,mh,tm),
            "non_target_reject_mass_fraction":(reject-mh,reject-ml,sum(weights)-tm),
            "reject_target_mass_share":(ml,mh,reject),
            "product_target_mass_share":(tm-mh,tm-ml,product)}
        for name,(a,b,denom) in comparisons.items():
            assert report["bounds"][name]==dict(lower=str(Fraction(a,denom)),upper=str(Fraction(b,denom)),undefined_possible=False)
        rows.append(dict(case=k,objects=n,observed=len(observed),feasible_assignments=report["feasible_assignments"],
                         transitions=report["transitions"],peak_states=report["peak_states"],
                         exact_unit_grams=10,target_rejected_units_min=ml,target_rejected_units_max=mh,
                         solver_objectives=6))
    with new_output(args.output) as d:
        write_csv(d/"cases.csv",tuple(rows[0]),rows)
        write_json(d/"summary.json",dict(kind="synthetic_complete_batch",cases=len(rows),scipy=scipy.__version__,
                   comparator="scipy.optimize.milp",integer_solves=6*len(rows),interval_endpoints=12*len(rows),
                   min_objects=min(r["objects"] for r in rows),max_objects=max(r["objects"] for r in rows)))
    print(args.output)


if __name__=="__main__":
    main()

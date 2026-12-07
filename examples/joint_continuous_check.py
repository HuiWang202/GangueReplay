"""Optional SciPy MILP cross-check on perturbed, off-grid reference positions and gates."""
import argparse
from bisect import bisect_left
from dataclasses import replace
from math import sin
from pathlib import Path

import numpy as np
import scipy
from scipy.optimize import Bounds, LinearConstraint, milp

from ganguereplay import EncoderTrace, audit_joint
from ganguereplay.files import new_output, write_csv, write_json
from joint_study import REGIMES, lattice_case


def solve_continuous(ds, objs, cfg, samples, gap_limit, max_speed_m_s=None):
    time = sorted({t for t,_ in samples}|{o.zero_s for o in objs}|{d.contact_s for d in ds})
    index={t:i for i,t in enumerate(time)}
    edges=[(i,j) for i,d in enumerate(ds) for j,o in enumerate(objs) if o.label in cfg.target_labels
           and o.zero_s<=d.contact_s and abs(d.y_m-o.y)<=cfg.match_y_m+1e-10]
    size=len(time)+len(edges)
    lower=np.zeros(size); upper=np.ones(size)
    ts=[t for t,_ in samples]; ss=[x for _,x in samples]; measured=dict(samples)
    for i,t in enumerate(time):
        if t in measured:
            lower[i]=upper[i]=measured[t]
        else:
            k=bisect_left(ts,t)
            lower[i],upper[i]=ss[k-1],ss[k]
            if ts[k]-ts[k-1]<=gap_limit:
                val=ss[k-1]+(ss[k]-ss[k-1])*(t-ts[k-1])/(ts[k]-ts[k-1])
                lower[i]=upper[i]=val
    matrix=[];lb=[];ub=[]
    def row(entries,a,b):
        x=np.zeros(size)
        for k,v in entries:x[k]+=v
        matrix.append(x);lb.append(a);ub.append(b)
    for i in range(1,len(time)):
        travel=np.inf if max_speed_m_s is None else max_speed_m_s*(time[i]-time[i-1])
        row([(i,1),(i-1,-1)],0,travel)
    for i in range(len(ds)):
        row([(len(time)+k,1) for k,(a,_) in enumerate(edges) if a==i],0,1)
    for j in range(len(objs)):
        row([(len(time)+k,1) for k,(_,b) in enumerate(edges) if b==j],0,1)
    big=(ss[-1]-ss[0])+max(abs(cfg.window_in_m),abs(cfg.window_out_m))+2
    for k,(i,j) in enumerate(edges):
        d,o=ds[i],objs[j]
        terms=[(index[d.contact_s],1),(index[o.zero_s],-1)]
        lo=max(cfg.window_in_m,d.x_m-cfg.match_x_m)-1e-10
        hi=min(cfg.window_out_m,d.x_m+cfg.match_x_m)+1e-10
        row(terms+[(len(time)+k,-big)],lo-big,np.inf)
        row(terms+[(len(time)+k,big)],-np.inf,hi+big)
    obj=np.zeros(size);obj[len(time):]=-1
    integers=np.zeros(size);integers[len(time):]=1
    result=milp(obj,integrality=integers,bounds=Bounds(lower,upper),
                constraints=LinearConstraint(np.array(matrix),np.array(lb),np.array(ub)),
                options={"mip_rel_gap":0.0})
    if not result.success:
        raise RuntimeError(result.message)
    return round(-result.fun)


def run(out):
    rows=[]
    for regime in REGIMES:
        for seed in range(32):
            ds,objs,cfg,anchors=lattice_case(regime,seed)
            time=lambda t:t+.011*t*t
            samples=[(time(t),.193+.932*(a/8)+.021*(a/8)**2) for t,a in anchors]
            cfg=replace(cfg,window_in_m=.209,window_out_m=1.781,match_x_m=.081+.003*(seed%9))
            ds=[replace(d,contact_s=time(d.contact_s),x_m=d.x_m*.967+.013*sin(seed+i+1))
                for i,d in enumerate(ds)]
            objs=[replace(o,zero_s=time(o.zero_s)) for o in objs]
            gap=.27 if seed%2 else .1
            comparator=solve_continuous(ds,objs,cfg,samples,gap)
            result=audit_joint(ds,objs,cfg,EncoderTrace(samples,gap)).summary
            if result["status"]!="maximum_proved" or result["maximum_upper"]!=comparator:
                raise AssertionError((regime,seed,comparator,result))
            rows.append(dict(regime=regime,seed=seed,relaxed=result["relaxed_upper"],shared=result["maximum_upper"],
                             milp=comparator,nodes=result["nodes_examined"]))
    write_csv(out/"off_grid.csv",rows[0].keys(),rows)
    write_json(out/"summary.json",dict(cases=len(rows),agreed=sum(r["shared"]==r["milp"] for r in rows),
                                       tightened=sum(r["relaxed"]>r["shared"] for r in rows),
                                       comparator="scipy.optimize.milp",scipy_version=scipy.__version__))


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("output",type=Path)
    with new_output(p.parse_args().output) as out:
        run(out)

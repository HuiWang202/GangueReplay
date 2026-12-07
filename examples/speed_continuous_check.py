"""Independent continuous-position MILP comparison for speed-limited, off-grid logs."""
import argparse
from dataclasses import replace
from math import sin
from pathlib import Path
import scipy
from ganguereplay import EncoderTrace, audit_joint
from ganguereplay.files import new_output, write_csv, write_json
from joint_continuous_check import solve_continuous
from speed_study import REGIMES, make_case


def run(out):
    rows=[]
    for regime in REGIMES:
        for seed in range(32):
            cfg,objs,ds,_,full,keep,max_step,*_=make_case(regime,seed)
            times=[i*.25+.009*sin((i+1)*(seed+.31)) for i in range(7)]
            positions=[.971*x*.125+.002*i for i,x in enumerate(full)]
            anchors=[(times[i],positions[i]) for i in keep]
            dnew=[replace(d,contact_s=times[round(d.contact_s*4)],x_m=d.x_m*.971+.019*sin(seed+j))
                  for j,d in enumerate(ds)]
            onew=[replace(o,zero_s=times[round(o.zero_s*4)]) for o in objs]
            limit=max_step*.5*1.10
            max_gap=.30 if seed%2 else .1
            expected=solve_continuous(dnew,onew,cfg,anchors,max_gap,max_speed_m_s=limit)
            enc=EncoderTrace(anchors,max_gap,max_speed_m_s=limit)
            summary=audit_joint(dnew,onew,cfg,enc).summary
            base=audit_joint(dnew,onew,cfg,EncoderTrace(anchors,max_gap)).summary
            assert summary["status"]=="maximum_proved" and summary["maximum_upper"]==expected
            rows.append(dict(regime=regime,seed=seed,limit_m_s=limit,uncapped=base["maximum_upper"],
                             maximum=summary["maximum_upper"],milp_maximum=expected))
    write_csv(out/"off_grid.csv",rows[0].keys(),rows)
    write_json(out/"summary.json",dict(cases=len(rows),agree=sum(r["maximum"]==r["milp_maximum"] for r in rows),
                                       tightened=sum(r["maximum"]<r["uncapped"] for r in rows),
                                       comparator="scipy.optimize.milp",scipy_version=scipy.__version__))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output",type=Path)
    with new_output(parser.parse_args().output) as folder:
        run(folder)

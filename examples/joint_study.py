"""Compare shared-trajectory maxima with independent enumerations and measured shaft traces."""
import argparse
from collections import Counter, defaultdict
from functools import lru_cache
from itertools import combinations_with_replacement
from math import degrees
from pathlib import Path
import random

from ganguereplay import Config, EncoderTrace, Object, audit_joint, replay
from ganguereplay.files import load_encoder, load_scene, new_output, read_csv, write_csv, write_json
from ganguereplay.replay import Decision

HERE = Path(__file__).resolve().parent
BUDGETS = (0,1,8,512)
REGIMES = ("contact_gap","passage_gap","mixed_gap")
SEEDS = range(48)


def event(i,t,x,y):
    return Decision(i,"gangue",1.0,2,0.0,t-.01,t,t+.01,t,0.0,x,y,0.0)


def lattice_case(regime, seed):
    rng=random.Random(17009+7919*REGIMES.index(regime)+seed)
    lanes=[-.12,0,.12] if seed%4 else [0,0,.12]
    if regime=="contact_gap":
        anchors=[(-2,0),(-1,2),(0,5),(1,16)]
        passages=[-2,-1,0]
        times=[.2,.35,.55,.8]
    elif regime=="passage_gap":
        anchors=[(-1,0),(0,10),(.25,12),(.5,14),(.75,16),(1,18)]
        passages=[-.75,-.5,-.25] if seed%3 else [-.5,-.5,-.25]
        times=[.25,.5,.75,1]
    else:
        anchors=[(-1,0),(0,2),(1,14)]
        passages=[-1,.2,.2] if seed%2 else [0,.2,.4]
        times=[.4,.6,.8] if seed%3 else [.4,.6,.6,.8]
    objs=[Object(chr(65+i),"coal" if i==2 and seed%5==0 else "gangue",t,y)
          for i,(t,y) in enumerate(zip(passages,lanes))]
    ds=[event(i+1,t,rng.choice(range(3,12))/8,rng.choice(lanes)) for i,t in enumerate(times)]
    cfg=Config(window_in_m=.25,window_out_m=1.625,match_x_m=.125,match_y_m=.05)
    return ds,objs,cfg,anchors


@lru_cache(maxsize=8192)
def distinct_count(masks):
    """Exhaust every zero-or-one identity credit per event, using an ID bit set."""
    states={0}
    for mask in masks:
        previous=states.copy()
        bit=1
        while bit<=mask:
            if mask & bit:
                states.update(old|bit for old in previous if not old & bit)
            bit <<= 1
    return max(val.bit_count() for val in states)


def grid_oracle(ds,objs,cfg,anchors):
    """Enumerate every admissible 1/8 m position at the query times in this fixture family."""
    known=dict(anchors)
    times=sorted({d.contact_s for d in ds}|{obj.zero_s for obj in objs})
    hidden=[t for t in times if t not in known]
    left=max(t for t in known if t<hidden[0])
    right=min(t for t in known if t>hidden[-1])
    index={t:i for i,t in enumerate(times)}
    pos=[known.get(t,0) for t in times]
    unknown=[index[t] for t in hidden]
    eligible=[]
    for d in ds:
        low=round(8*max(cfg.window_in_m,d.x_m-cfg.match_x_m))
        high=round(8*min(cfg.window_out_m,d.x_m+cfg.match_x_m))
        pairs=[(index[o.zero_s],1<<i) for i,o in enumerate(objs)
               if o.label in cfg.target_labels and o.zero_s<=d.contact_s and abs(d.y_m-o.y)<=cfg.match_y_m]
        eligible.append((index[d.contact_s],low,high,pairs))
    count=maximum=0
    for vals in combinations_with_replacement(range(known[left],known[right]+1),len(hidden)):
        for i,x in zip(unknown,vals):
            pos[i]=x
        masks=tuple(sum(bit for j,bit in pairs if lo<=pos[t]-pos[j]<=hi) for t,lo,hi,pairs in eligible)
        maximum=max(maximum,distinct_count(masks))
        count+=1
    return maximum,count


def synthetic_cases(out):
    cases=[];budgets=[]
    for regime in REGIMES:
        for seed in SEEDS:
            ds,obs,cfg,anchors=lattice_case(regime,seed)
            enc=EncoderTrace([(t,x/8) for t,x in anchors],max_gap_s=.1)
            oracle,n=grid_oracle(ds,obs,cfg,anchors)
            for budget in BUDGETS:
                result=audit_joint(ds,obs,cfg,enc,max_nodes=budget).summary
                low,high=result["witnessed_targets"],result["maximum_upper"]
                if not low<=oracle<=high or (result["status"]=="maximum_proved" and low!=oracle):
                    raise AssertionError((regime,seed,budget,oracle,result))
                budgets.append(dict(regime=regime,seed=seed,budget=budget,status=result["status"],
                                    witness=low,upper=high,oracle=oracle,nodes=result["nodes_examined"]))
            if result["status"]!="maximum_proved":
                raise AssertionError(("unresolved at default budget",regime,seed))
            cases.append(dict(regime=regime,seed=seed,path_count=n,exact_enumeration=oracle,
                              relaxed_upper=result["relaxed_upper"],maximum=high,nodes=result["nodes_examined"],
                              conflicts=result["distinct_conflicts"],individually_confirmed=result["individually_confirmed_targets"]))
    write_csv(out/"lattice_cases.csv",cases[0].keys(),cases)
    write_csv(out/"budget_cases.csv",budgets[0].keys(),budgets)
    grouped=[]
    for regime in REGIMES:
        g=[r for r in cases if r["regime"]==regime]
        grouped.append(dict(regime=regime,cases=len(g),paths=sum(r["path_count"] for r in g),
                            relaxed_too_high=sum(r["relaxed_upper"]>r["maximum"] for r in g),
                            exact_agreement=sum(r["maximum"]==r["exact_enumeration"] for r in g),
                            peak_nodes=max(r["nodes"] for r in g)))
    by_budget=[dict(budget=k,cases=len(cases),proved=sum(r["status"]=="maximum_proved" for r in budgets if r["budget"]==k),
                    contained=sum(r["witness"]<=r["oracle"]<=r["upper"] for r in budgets if r["budget"]==k))
               for k in BUDGETS]
    write_csv(out/"by_regime.csv",grouped[0].keys(),grouped)
    write_csv(out/"by_budget.csv",by_budget[0].keys(),by_budget)
    return dict(regimes=grouped,budgets=by_budget,enumerated_paths=sum(r["path_count"] for r in cases))


def scaling_cases(out):
    """Analytically checkable coupled instances. Every B request precedes every A request."""
    rows=[]
    for n in (1,4,8,16,24):
        step=.4/(2*n)
        cfg=Config(window_in_m=.9,window_out_m=1.1,match_x_m=.04,match_y_m=step/3)
        objs=[Object(f"{lane}{j:02d}","gangue",-1 if lane=="A" else 0,
                     -.2+step*(2*j+int(lane=="B"))) for lane in ("A","B") for j in range(n)]
        order=objs[n:]*2+objs[:n]
        ds=[event(j+1,.15+.6*j/(3*n),1,o.y) for j,o in enumerate(order)]
        enc=EncoderTrace([(-1,0),(0,1),(1,2.4)])
        for limit in ((512,2048) if n==24 else (512,)):
            s=audit_joint(ds,objs,cfg,enc,max_nodes=limit).summary
            if not s["witnessed_targets"]<=n<=s["maximum_upper"]:
                raise AssertionError(("analytical cap",n,s))
            rows.append(dict(objects=2*n,reservations=len(ds),budget=limit,analytic_maximum=n,
                             relaxed_upper=s["relaxed_upper"],attained=s["witnessed_targets"],
                             upper=s["maximum_upper"],status=s["status"],nodes=s["nodes_examined"]))
    write_csv(out/"scaling.csv",rows[0].keys(),rows)
    return rows


def shaft_windows(out):
    series=defaultdict(list)
    for r in read_csv(HERE/"shaft_measurement/angle.csv",("experiment","t_s","angle_rad_unwrapped")):
        series[int(r["experiment"])].append((float(r["t_s"]),float(r["angle_rad_unwrapped"])))
    rows=[]
    for exp,data in sorted(series.items()):
        for left in range(0,len(data)-100,100):
            w=data[left:left+101]
            t0,angle0=w[0];t1,angle1=w[-1]
            span=angle1-angle0
            if span <= 0:
                raise ValueError("this study requires positive block displacement")
            # The retained endpoints set scale. Interior angles are used only for post-hoc checking.
            enc=EncoderTrace([(t0,0),(t1,span)],max_gap_s=.0006)
            cfg=Config(window_in_m=0,window_out_m=span,match_x_m=.03*span,match_y_m=.04)
            objs=[Object("A","gangue",w[10][0],-.1),Object("B","gangue",w[20][0],.1)]
            for protocol in ("linear_requests","reversed_requests"):
                fractions=(.25,.45,.75) if protocol=="linear_requests" else (.68,.68,.28)
                times=(45,65,85); origins=(20,20,10)
                ds=[event(i+1,w[idx][0],f*span,y) for i,(idx,f,y) in enumerate(zip(times,fractions,(.1,.1,-.1)))]
                result=audit_joint(ds,objs,cfg,enc).summary
                actual=set()
                for d,idx,origin,obj in zip(ds,times,origins,("B","B","A")):
                    shift=w[idx][1]-w[origin][1]
                    if abs(shift-d.x_m)<=cfg.match_x_m+1e-10:
                        actual.add(obj)
                if result["status"]!="maximum_proved" or len(actual)>result["maximum_upper"]:
                    raise AssertionError((exp,left,protocol,actual,result))
                rows.append(dict(experiment=exp,start_index=left,end_index=left+100,span_deg=degrees(span),
                                 protocol=protocol,measured_virtual_count=len(actual),
                                 relaxed_upper=result["relaxed_upper"],proved_maximum=result["maximum_upper"],
                                 witness=result["witnessed_targets"],nodes=result["nodes_examined"]))
    write_csv(out/"shaft_windows.csv",rows[0].keys(),rows)
    totals=[]
    for protocol in ("linear_requests","reversed_requests"):
        g=[r for r in rows if r["protocol"]==protocol]
        counts=Counter(r["measured_virtual_count"] for r in g)
        totals.append(dict(protocol=protocol,blocks=len(g),virtual_zero=counts[0],virtual_one=counts[1],
                           virtual_two=counts[2],relaxed_sum=sum(r["relaxed_upper"] for r in g),
                           maximum_sum=sum(r["proved_maximum"] for r in g),
                           actual_within_upper=sum(r["measured_virtual_count"]<=r["proved_maximum"] for r in g)))
    write_csv(out/"shaft_summary.csv",totals[0].keys(),totals)
    return totals


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("output",type=Path)
    args=p.parse_args()
    with new_output(args.output) as out:
        cases=[]
        for name in ("repeat","ordered","passage"):
            scene=HERE/("joint_"+name)
            fs,objs,cfg=load_scene(scene)
            enc=load_encoder(scene,cfg)
            ds=replay(fs,cfg)[0]
            s=audit_joint(ds,objs,cfg,enc).summary
            cases.append(dict(scene=name,reservations=len(ds),confirmed=s["individually_confirmed_targets"],
                              relaxed=s["relaxed_upper"],attained=s["witnessed_targets"],maximum=s["maximum_upper"],
                              nodes=s["nodes_examined"],conflicts=s["distinct_conflicts"]))
        write_csv(out/"replays.csv",cases[0].keys(),cases)
        write_json(out/"summary.json",dict(replays=cases,lattice=synthetic_cases(out),scaling=scaling_cases(out),shaft=shaft_windows(out)))


if __name__=="__main__":
    main()

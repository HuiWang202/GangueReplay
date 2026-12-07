"""Reference speed bounds on enumerable conveyor logs and held-out measured shaft traces."""
import argparse
import csv
from collections import defaultdict
from fractions import Fraction
from itertools import accumulate
from math import ceil, degrees
from pathlib import Path
from random import Random
from statistics import median

from ganguereplay import Config, EncoderTrace, Object, audit_coverage, audit_joint
from ganguereplay.files import new_output, write_csv, write_json
from joint_study import event

HERE = Path(__file__).resolve().parent
STEP_S, UNIT_M = .25, .125
REGIMES = ("endpoints_only", "one_interior", "two_interior")


def make_case(regime, seed):
    rng = Random(1979 + 104729*seed + 977*REGIMES.index(regime))
    max_step = seed % 4 + 1
    full = list(accumulate((rng.randrange(max_step+1) for _ in range(6)), initial=0))
    kept = sorted({0,6,*rng.sample(range(1,6),REGIMES.index(regime))})
    samples = [(i*STEP_S, full[i]*UNIT_M) for i in kept]
    passages = [rng.randint(0,3) for _ in range(3)]
    lanes = [0., .1, .1 if seed % 3 == 0 else -.1]
    objects = [Object(chr(65+j),"gangue",k*STEP_S,lanes[j]) for j,k in enumerate(passages)]
    reservations = []
    gates = []
    for i,k in enumerate(sorted(rng.sample(range(2,7),4)),1):
        j = rng.choice([index for index,p in enumerate(passages) if p <= k] or [0])
        centre = max(1, full[k]-full[passages[j]]+rng.choice((-3,-2,-1,0,1,2,3)))
        gates.append((k,centre,lanes[j]))
        reservations.append(event(i,k*STEP_S,centre*UNIT_M,lanes[j]))
    cfg = Config(window_in_m=0,window_out_m=4,match_x_m=UNIT_M,match_y_m=.01)
    return cfg,objects,reservations,samples,full,kept,max_step,passages,lanes,gates


def allowed_paths(fixed, max_step):
    def extend(path):
        if len(path)==7:
            yield tuple(path)
            return
        i=len(path)
        for x in range(path[-1],min(path[-1]+max_step,fixed[6])+1):
            if i not in fixed or x == fixed[i]:
                yield from extend(path+[x])
    yield from extend([fixed[0]])


def exhaustive_count(options):
    def assign(i,used):
        if i==len(options):
            return len(used)
        best=assign(i+1,used)
        for obj in options[i]-used:
            best=max(best,assign(i+1,used|{obj}))
        return best
    return assign(0,set())


def grid_cases(out):
    rows=[]
    for regime in REGIMES:
        for seed in range(48):
            cfg,objs,ds,samples,full,kept,max_step,passages,lanes,gates=make_case(regime,seed)
            fixed={k:full[k] for k in kept}
            found=[set() for _ in ds]
            optimum=paths=0
            # Oracle uses integer steps and direct gate comparisons. It does not call the audit solver.
            for path in allowed_paths(fixed,max_step):
                options=[]
                for i,(contact,centre,lane) in enumerate(gates):
                    hits={j for j,p in enumerate(passages) if p<=contact and lanes[j]==lane
                          and abs(path[contact]-path[p]-centre)<=1}
                    options.append(hits)
                    found[i].add(tuple(sorted(hits)))
                optimum=max(optimum,exhaustive_count(options))
                paths+=1
            certain=set()
            for possibilities in found:
                if len(possibilities)==1:
                    only=next(iter(possibilities))
                    if len(only)==1:
                        certain.add(only[0])
            limit=max_step*UNIT_M/STEP_S
            enc=EncoderTrace(samples,.1,max_speed_m_s=limit)
            base=audit_joint(ds,objs,cfg,EncoderTrace(samples,.1)).summary
            result=audit_joint(ds,objs,cfg,enc).summary
            budget0=audit_joint(ds,objs,cfg,enc,max_nodes=0).summary
            coverage=audit_coverage(ds,objs,cfg,enc)
            observed_ids={row["object_id"] for row in coverage.objects if row["identified_reservations"] and row["is_target"]}
            assert observed_ids=={objs[j].id for j in certain}
            assert result["status"]=="maximum_proved" and result["maximum_upper"]==optimum
            assert result["individually_confirmed_targets"]==coverage.summary["identified_target_lower"]==len(certain)
            assert budget0["witnessed_targets"]<=optimum<=budget0["maximum_upper"]
            assert base["maximum_upper"]>=optimum and base["individually_confirmed_targets"]<=len(certain)
            rows.append(dict(regime=regime,seed=seed,cap_m_s=limit,paths=paths,uncapped_max=base["maximum_upper"],
                             bounded_max=result["maximum_upper"],enumerated_max=optimum,
                             uncapped_confirmed=base["individually_confirmed_targets"],bounded_confirmed=result["individually_confirmed_targets"],
                             enumerated_confirmed=len(certain),nodes=result["nodes_examined"],
                             zero_witness=budget0["witnessed_targets"],zero_upper=budget0["maximum_upper"]))
    write_csv(out/"grid_cases.csv",rows[0].keys(),rows)
    groups=[]
    for regime in REGIMES:
        subset=[r for r in rows if r["regime"]==regime]
        groups.append(dict(regime=regime,cases=len(subset),paths=sum(r["paths"] for r in subset),
                           max_agrees=sum(r["bounded_max"]==r["enumerated_max"] for r in subset),
                           maxima_reduced=sum(r["bounded_max"]<r["uncapped_max"] for r in subset),
                           confirmations_gained=sum(r["bounded_confirmed"]>r["uncapped_confirmed"] for r in subset),
                           budget_zero_proved=sum(r["zero_witness"]==r["zero_upper"] for r in subset)))
    write_csv(out/"grid_summary.csv",groups[0].keys(),groups)
    return groups


def measured_windows(out):
    # Withhold an entire experiment when choosing its illustrative speed cap.
    series=defaultdict(list)
    with (HERE/"shaft_measurement/angle.csv").open(newline="") as stream:
        for row in csv.DictReader(stream):
            pair=(Fraction(str(float(row["t_s"]))),Fraction(str(float(row["angle_rad_unwrapped"]))))
            series[int(row["experiment"])].append(pair)
    maxima={i:max((b-a)/(tb-ta) for (ta,a),(tb,b) in zip(run,run[1:])) for i,run in series.items()}
    rows=[]
    for held,trace in sorted(series.items()):
        other_peak=max(v for i,v in maxima.items() if i!=held)
        for multiplier in (Fraction(1),Fraction(5,4)):
            # Round upwards to 0.1 rad/s after applying the prescribed margin.
            limit=Fraction(ceil(10*multiplier*other_peak),10)
            for left in range(0,len(trace)-100,100):
                w=trace[left:left+101]
                (t0,s0),(t1,s1)=w[0],w[-1]
                row=dict(experiment=held,multiplier=float(multiplier),cap_rad_s=float(limit),first=left,
                         last=left+100,span_deg=degrees(s1-s0),endpoints_compatible=(s1-s0<=limit*(t1-t0)),
                         exceeds_secant=None,positions_outside=None,midpoint_width_deg=None)
                if row["endpoints_compatible"]:
                    ref=EncoderTrace([(float(t0),float(s0)),(float(t1),float(s1))],.0006,
                                     max_speed_m_s=float(limit))
                    # Raw angles are interpreted numerically as arc length at unit radius.
                    bands=[ref.model_band(float(t)) for t,_ in w[1:-1]]
                    row["positions_outside"]=sum(not b.lower<=s<=b.upper for (_,s),b in zip(w[1:-1],bands))
                    row["exceeds_secant"]=any(b-a>limit*(tb-ta) for (ta,a),(tb,b) in zip(w,w[1:]))
                    row["midpoint_width_deg"]=degrees(bands[49].upper-bands[49].lower)
                rows.append(row)
    write_csv(out/"shaft_windows.csv",rows[0].keys(),rows)
    summaries=[]
    for held in sorted(series):
        for factor in (1.,1.25):
            g=[r for r in rows if r["experiment"]==held and r["multiplier"]==factor]
            accepted=[r for r in g if r["endpoints_compatible"]]
            summaries.append(dict(experiment=held,multiplier=factor,cap_rad_s=g[0]["cap_rad_s"],
                                  windows=len(g),accepted=len(accepted),
                                  hidden_rate_exceeds=sum(r["exceeds_secant"] for r in accepted),
                                  windows_outside=sum(r["positions_outside"]>0 for r in accepted),
                                  median_midpoint_reduction_pct=(median(100*(1-r["midpoint_width_deg"]/r["span_deg"])
                                                                 for r in accepted) if accepted else None)))
    write_csv(out/"shaft_summary.csv",summaries[0].keys(),summaries)
    return summaries


def run(out):
    write_json(out/"summary.json",{"grid":grid_cases(out),"shaft":measured_windows(out)})


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output",type=Path)
    with new_output(parser.parse_args().output) as folder:
        run(folder)

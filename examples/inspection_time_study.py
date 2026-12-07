"""Verify timed checklists by enumerating all decision trees and by deadline feasibility."""
import argparse
import csv
from collections import Counter
from fractions import Fraction as F
from functools import lru_cache
from itertools import combinations, product
from math import lcm
from pathlib import Path
from random import Random

from ganguereplay import Config, Object, audit_inspection_log, plan_outlet_checks
from ganguereplay.files import (load_outlet_events, load_outlet_weighing, load_reference,
                               new_output, read_json, write_csv, write_json)
from inspection_study import OUTLETS, possible, scalar_inputs, world_table
from scale_study import Reading, inputs, kg

EX = Path(__file__).resolve().parent


def all_trees(worlds, threshold, allowed):
    """Enumerate informative adaptive policies that stop as soon as the answer is known."""
    @lru_cache(None)
    def visit(rows):
        group = frozenset(rows)
        labels, _ = possible(worlds, group, threshold)
        if len(labels) == 1:
            return [next(iter(labels))]
        result = []
        for j in allowed:
            left = tuple(i for i in rows if not worlds[i][0][j])
            right = tuple(i for i in rows if worlds[i][0][j])
            if left and right:
                result.extend((j, a, b) for a,b in product(visit(left),visit(right)))
        return result
    return visit(tuple(range(len(worlds))))


def assess_tree(tree, settings, ids, opened):
    """Price each complete path independently. Opening a source is counted once on that path."""
    times, depths = [], []
    def walk(t, path):
        if isinstance(t, str):
            sources = {settings["checks"][ids[j]]["source_id"] for j,_ in path}
            start = sum(F(settings["open_s"][s]) for s in sources-set(opened))
            reads = sum(F(settings["checks"][ids[j]][OUTLETS[v]+"_s"]) for j,v in path)
            times.append(start+reads)
            depths.append(len(path))
            return
        col, left, right = t
        walk(left,path+[(col,0)])
        walk(right,path+[(col,1)])
    walk(tree,[])
    return max(depths), max(times)


def frontier(scores, cap):
    points = {}
    for depth, time in scores:
        if cap is None or depth<=cap:
            points[depth] = min(time,points.get(depth,time))
    kept = []
    for depth, time in sorted(points.items()):
        if not kept or time<kept[-1][1]:
            kept.append((depth,time))
    return kept


def check_export(node, worlds, threshold, ids, allowed, settings, opened):
    audited=0
    def walk(current, group, history):
        nonlocal audited
        audited+=1
        labels,bounds=possible(worlds,group,threshold)
        assert set(current["possible_outcomes"])==labels and current["bounds"]==bounds
        assert current["feasible_assignments"]==len(group)
        past={settings["checks"][ids[j]]["source_id"] for j,_ in history}
        elapsed=sum(F(settings["open_s"][s]) for s in past-set(opened))
        elapsed+=sum(F(settings["checks"][ids[j]][OUTLETS[v]+"_s"]) for j,v in history)
        assert F(current["elapsed_before_s"])==elapsed
        if current["kind"]=="conclusion":
            assert len(labels)==1 and current["worst_remaining_s"]=="0"
            return len(history),elapsed
        j=ids.index(current["object_id"])
        assert j in allowed and all(k!=j for k,_ in history)
        rec=settings["checks"][ids[j]]
        assert current["source_id"]==rec["source_id"]
        assert F(current["opening_s"])==(0 if rec["source_id"] in past|set(opened) else F(settings["open_s"][rec["source_id"]]))
        children=[]
        for v,outlet in enumerate(OUTLETS):
            assert F(current[outlet+"_read_s"])==F(rec[outlet+"_s"])
            sub=frozenset(i for i in group if worlds[i][0][j]==v)
            assert sub
            children.append(walk(current["branches"][outlet],sub,history+[(j,v)]))
        end=max(t for d,t in children)
        assert F(current["worst_remaining_s"])==end-elapsed
        return max(d for d,t in children),end
    pair=walk(node,frozenset(range(len(worlds))),[])
    return pair,audited


def compare(truth, events, ticket, scale, worlds, threshold, settings, *, allowed=None, opened=(), cap=None,
            reviewed=(), seconds=F(5), budget=6000):
    ids=[o.id for o in truth]
    allowed=tuple(range(len(ids))) if allowed is None else tuple(allowed)
    worlds=[(r,v) for r,v in worlds if all(OUTLETS[r[ids.index(oid)]]==s for oid,s in reviewed)]
    plan=plan_outlet_checks(truth,events,Config(),limit=threshold,weighing=ticket,scale_offset=scale,
                            eligible_ids=[ids[j] for j in allowed],reviewed=reviewed,timing=settings,
                            opened_sources=opened,max_checks=cap,time_limit_s=seconds,plan_budget=budget)
    row=dict(status=plan["status"],worlds=len(worlds),trees=0,frontier_points=0,checked_nodes=0,
             more_checks_faster=0,states=plan["evaluated_states"])
    if not worlds:
        assert plan["status"]=="infeasible" and plan["tree"] is None
        return plan,row
    labels,bounds=possible(worlds,frozenset(range(len(worlds))),threshold)
    assert plan["root"]["bounds"]==bounds and set(plan["root"]["possible_outcomes"])==labels
    trees=all_trees(worlds,threshold,allowed)
    scores=[assess_tree(t,settings,ids,opened) for t in trees]
    expected=frontier(scores,cap)
    row.update(trees=len(trees),frontier_points=len(expected))
    if not expected:
        assert plan["tree"] is None and plan["minimum_worst_case_s"] is None
        if plan["status"]=="unresolvable_by_outlet_checks":
            assert not trees
            proof=plan["detail"]; sig=proof["eligible_signature"]
            group=frozenset(i for i,(r,_) in enumerate(worlds) if all(OUTLETS[r[j]]==sig[ids[j]] for j in allowed))
            cls,band=possible(worlds,group,threshold)
            assert len(cls)>1 and proof["bounds"]==band and set(proof["possible_outcomes"])==cls
        else:
            assert cap is not None and plan["status"]=="no_plan_within_check_cap"
        return plan,row
    obtained=[(v["worst_case_checks"],F(v["worst_case_s"])) for v in plan["time_frontier"]]
    assert obtained==expected,(obtained,expected)
    assert plan["minimum_worst_case_checks"]==expected[0][0]
    assert (plan["selected_worst_case_checks"],F(plan["minimum_worst_case_s"]))==expected[-1]
    assert F(plan["time_margin_s"])==seconds-expected[-1][1]
    assert plan["time_limit_verdict"]==("meets" if expected[-1][1]<=seconds else "exceeds")
    score,count=check_export(plan["tree"],worlds,threshold,ids,allowed,settings,opened)
    assert score==expected[-1]
    row.update(checked_nodes=count,more_checks_faster=int(expected[0][0]<expected[-1][0]))
    return plan,row


def timing(ids, rng, run="test"):
    starts={"s0":str(F(rng.randint(0,9),2)),"s1":str(F(rng.randint(0,12),2))}
    checks={oid:dict(source_id="s"+str(rng.randrange(2)),product_s=str(F(rng.randrange(9),2)),
                     reject_s=str(F(rng.randrange(9),2))) for oid in ids}
    return dict(run_id=run,source="Synthetic branch times, in seconds",open_s=starts,checks=checks)


def enumerated_series():
    rng=Random(15025);rows=[]
    for batch in range(120):
        n=3+batch%2
        scalar=batch<60
        shared=not scalar and batch%2==0
        if scalar:
            pieces=[Reading(1000*rng.randint(1,5),bool(rng.randrange(2)),False,None,None) for i in range(n)]
            base=sum(p.indicated for p in pieces)
            lo=1000*rng.randrange(base//1000+1);hi=lo+1000*rng.randrange(4)
            bins=((lo,hi),None) if batch%4 else (None,None)
            truth,events,ticket=scalar_inputs(pieces,bins);scale=None
            worlds=world_table(pieces,bins)
        else:
            pieces=[Reading(1000,True,shared,(980,1020),None),Reading(1010,False,shared,(990,1030),None)]
            pieces.extend(Reading(900+200*i,bool((batch+i)%3),False,None,0 if i==1 and batch%3 else None) for i in range(n-2))
            prior=(-20,20) if shared else (0,0); radius=(0,5,12)[(batch//2)%3] if shared else 0
            centre=(0,900,1000,1010,1900,2010,2100,3000)[(batch//2)%8];width=(0,5,25)[batch%3]
            bins=((max(0,centre-width),centre+width),None) if batch%5 else (None,None)
            checks=[(2000,(1980,1990))] if shared and batch%4==0 else []
            if shared:
                truth,events,scale,ticket=inputs(pieces,prior,radius,checks,bins)
            else:
                truth,events,ticket=scalar_inputs(pieces,bins);scale=None
                truth=[Object(o.id,o.label,0,0,run_id="test",mass_kg=kg(p.indicated),
                              mass_low_kg=kg(p.absolute[0]) if p.absolute else None,
                              mass_high_kg=kg(p.absolute[1]) if p.absolute else None) for o,p in zip(truth,pieces)]
            worlds=world_table(pieces,bins,prior,radius,checks,calibrated=True)
        settings=timing([o.id for o in truth],rng)
        for k,threshold in enumerate((F(1,2),F(3,5),F(batch%7,6))):
            opened=("s0",) if (batch+k)%3==0 else ()
            allowed=tuple(i for i in range(n) if k!=2 or batch%3!=0 or i%2==0)
            cap=None if k!=1 or batch%2 else batch%4
            review=[("0",OUTLETS[batch%2])] if batch%13==0 else []
            _,row=compare(truth,events,ticket,scale,worlds,threshold,settings,allowed=allowed,opened=opened,
                          cap=cap,reviewed=review,seconds=F(5,2)+k)
            rows.append(dict(model="fixed" if scalar else ("shared_scale" if shared else "individual_intervals"),
                             batch=batch,limit=str(threshold),**row))
    return rows


def example(out):
    source=EX/"inspection_adaptive"
    truth,events,ticket=load_reference(source),load_outlet_events(source),load_outlet_weighing(source)
    ids=[o.id for o in truth]
    worlds=[]
    for reject in product((0,1),repeat=4):
        masses=[3,2,1,3]
        if 2<=sum(m for m,z in zip(masses,reject) if z)<=5:
            kept=sum(m for m,z in zip(masses,reject) if not z)
            gangue=3+sum(m for m,z in zip(masses[1:],reject[1:]) if not z)
            share=F(gangue,4+kept)
            route=tuple(dict(zip("ABCD",reject)).get(oid,0) for oid in ids)
            worlds.append((route,(share,share)))
    limit=F(3,5)
    sweep=[]
    for tick in range(41):
        extra=F(tick,2)
        settings=read_json(source/"inspection_times.json")
        settings["open_s"]["archive"]=str(extra)
        p,row=compare(truth,events,ticket,None,worlds,limit,settings,seconds=F(9))
        assert row["trees"]==81
        f=p["time_frontier"]
        assert F(f[0]["worst_case_s"])==7+extra and F(f[-1]["worst_case_s"])==min(7+extra,9)
        sweep.append(dict(archive_open_s=str(extra),best_two_s=f[0]["worst_case_s"],fastest_s=p["minimum_worst_case_s"],
                          checks=p["selected_worst_case_checks"],first=p["tree"]["object_id"]))
    write_csv(out/"opening_sweep.csv",list(sweep[0]),sweep)
    scenarios=[]
    for setup in ((),("archive",),("local",),("archive","local")):
        settings=read_json(source/"inspection_times.json")
        p,row=compare(truth,events,ticket,None,worlds,limit,settings,opened=setup,seconds=F(9))
        scenarios.append(dict(already_open=",".join(setup),first=p["tree"]["object_id"],checks=p["selected_worst_case_checks"],
                              seconds=p["minimum_worst_case_s"],best_two_s=p["time_frontier"][0]["worst_case_s"]))
    write_csv(out/"warm_sources.csv",list(scenarios[0]),scenarios)
    raw=read_json(source/"inspection_outcome_times.json"); actual,_=compare(truth,events,ticket,None,worlds,limit,raw)
    conservative=read_json(source/"inspection_outcome_times.json");conservative["checks"]["D"]["product_s"]=4
    coarse,_=compare(truth,events,ticket,None,worlds,limit,conservative)
    assert actual["tree"]["object_id"]=="D" and coarse["tree"]["object_id"]=="C"
    assert actual["minimum_worst_case_s"]=="4" and coarse["minimum_worst_case_s"]=="5"
    return dict(routes=len(worlds),trees_per_profile=81,sweep_points=len(sweep),warm_source_combinations=len(scenarios),
                outcome_specific_s="4",maximum_for_both_outcomes_s="5")


def deadline_series():
    # Exactly one reject among equally heavy pieces. The independent verifier
    # knows the possible rejected identity, not the software's conditional balance.
    rng=Random(1515);rows=[]
    for n in (5,6,7,8,9):
        pieces=[Reading(1000,i%2==0,False,None,None) for i in range(n)]
        truth,events,ticket=scalar_inputs(pieces,((1000,1000),None))
        ids=[o.id for o in truth];target=sum(p.target for p in pieces)
        threshold=F(2*target-1,2*(n-1))
        worlds=[]
        for rejected in range(n):
            share=F(target-int(pieces[rejected].target),n-1)
            worlds.append((tuple(int(i==rejected) for i in range(n)),(share,share)))
        for trial in (0,1):
            settings=timing(ids,rng);opened=("s1",) if trial else ()
            plan=plan_outlet_checks(truth,events,Config(),limit=threshold,weighing=ticket,timing=settings,
                                    opened_sources=opened,plan_budget=12000)
            f=[(v["worst_case_checks"],F(v["worst_case_s"])) for v in plan["time_frontier"]]
            assert f and plan["status"]=="plan_found"
            score,nodes=check_export(plan["tree"],worlds,threshold,ids,range(n),settings,opened)
            assert score==f[-1]
            sources=list(sorted(settings["open_s"]));readings=[settings["checks"][i] for i in ids]
            tick=lcm(*(F(s).denominator for s in list(settings["open_s"].values())+
                       [r[k+"_s"] for r in readings for k in OUTLETS]))
            extra=[int(tick*F(settings["open_s"][s])) for s in sources]
            elapsed=[[int(tick*F(r[k+"_s"])) for k in OUTLETS] for r in readings]
            index=[sources.index(r["source_id"]) for r in readings]
            initial=sum(1<<sources.index(s) for s in opened)
            total=sum(extra)+sum(max(pair) for pair in elapsed)
            full=(1<<n)-1
            a=sum(1<<i for i,p in enumerate(pieces) if p.target)
            @lru_cache(None)
            def fits(mask, active, remaining, checks_left):
                if remaining<0:
                    return False
                if mask&a==0 or mask&(full^a)==0:
                    return True
                if not checks_left:
                    return False
                for j in range(n):
                    one=1<<j
                    if not mask&one:
                        continue
                    source_bit=1<<index[j]
                    available=remaining-(0 if active&source_bit else extra[index[j]])
                    # A reject identifies the one rejected item. Only a product
                    # result can leave several possible rejected identities.
                    if available>=elapsed[j][1] and fits(mask^one,active|source_bit,
                                                         available-elapsed[j][0],checks_left-1):
                        return True
                return False
            probes=0
            for cap in range(n+1):
                candidates=[cost for count,cost in f if count<=cap]
                if not candidates:
                    assert not fits(full,initial,total,cap)
                    probes+=1
                    continue
                t=min(candidates)*tick
                assert t.denominator==1
                assert fits(full,initial,int(t),cap) and not fits(full,initial,int(t)-1,cap)
                probes+=2
            rows.append(dict(pieces=n,profile=trial,routes=n,states=plan["evaluated_states"],tick_s=str(F(1,tick)),
                             tested_caps=n+1,deadline_probes=probes,frontier_points=len(f),
                             min_checks=f[0][0],selected_checks=score[0],worst_s=str(score[1]),checked_nodes=nodes))
    return rows


def trace_trials(out):
    """Construct session-clock traces from raw component durations and check matched prefix totals."""
    source=EX/"inspection_adaptive"
    truth,events,ticket=load_reference(source),load_outlet_events(source),load_outlet_weighing(source)
    profile=read_json(source/"inspection_times.json")
    with (EX/"inspection_results/adaptive_worlds.csv").open(newline="") as stream:
        worlds=list(csv.DictReader(stream))
    trials=[]
    for opened in ((),("archive",),("local",),("archive","local")):
        plan=plan_outlet_checks(truth,events,Config(),limit=F(3,5),weighing=ticket,timing=profile,
                                opened_sources=opened,time_limit_s=9)
        for index,world in enumerate(worlds):
            for variant in range(3):
                node=plan["tree"];records=[]
                active=set(opened); clock=work=wait=F(0);exceptions=0
                while node["kind"]=="inspect":
                    oid=node["object_id"];outlet="reject" if oid in world["rejected_ids"].split(",") else "product"
                    item=profile["checks"][oid];sid=item["source_id"]
                    base_open=F(0) if sid in active else F(profile["open_s"][sid])
                    base_read=F(item[outlet+"_s"])
                    i=len(records)
                    gap=F((index+i)%3,2) if variant else F(0)
                    open_delta=F(1,3) if variant==2 and i==0 else F(0)
                    read_delta=F(1,4) if variant==2 and i==1 else F(0)
                    start=clock+gap;ready=start+base_open+open_delta;end=ready+base_read+read_delta
                    records.append(dict(run_id=profile["run_id"],object_id=oid,outlet=outlet,
                                        start_s=str(start),ready_s=str(ready),end_s=str(end)))
                    work+=base_open+base_read+open_delta+read_delta;wait+=gap;clock=end
                    exceptions+=int(open_delta>0)+int(read_delta>0)
                    active.add(sid);node=node["branches"][outlet]
                summary,steps=audit_inspection_log(plan,records)
                assert summary["status"]=="finished" and summary["conclusion"]==world["decision"]
                assert F(summary["matched_work_s"])==work and F(summary["matched_wait_s"])==wait
                assert F(summary["matched_elapsed_s"])==work+wait==clock and summary["component_overruns"]==exceptions
                assert (summary["work_within_limit"],summary["elapsed_within_limit"])==(work<=9,clock<=9)
                prefix,_=audit_inspection_log(plan,records[:-1])
                assert prefix["status"]=="prefix" and prefix["next_object_id"]==records[-1]["object_id"]
                assert prefix["elapsed_within_limit"] is None
                changed=records[:-1]+[dict(records[-1],object_id="G0")]
                wrong,_=audit_inspection_log(plan,changed)
                assert wrong["status"]=="off_checklist" and wrong["matched_steps"]==len(records)-1
                assert wrong["matched_elapsed_s"]==prefix["matched_elapsed_s"] and wrong["conclusion"] is None
                trials.append(dict(open_sources=",".join(opened),route=index,pattern=variant,checked_steps=len(steps),
                                   work_s=str(work),waiting_s=str(wait),elapsed_s=str(clock),component_overruns=exceptions))
    write_csv(out/"trace_trials.csv",list(trials[0]),trials)
    return dict(complete=len(trials),prefixes=len(trials),off_checklist=len(trials),
                completed_steps=sum(r["checked_steps"] for r in trials))


def run(out):
    rows=enumerated_series()
    write_csv(out/"enumerations.csv",list(rows[0]),rows)
    larger=deadline_series()
    write_csv(out/"deadline_probes.csv",list(larger[0]),larger)
    def summarise(data):
        return dict(cases=len(data),statuses=dict(sorted(Counter(r["status"] for r in data).items())),
                    **{key:sum(r[key] for r in data) for key in
                       ("worlds","trees","frontier_points","checked_nodes","more_checks_faster")})
    write_json(out/"summary.json",dict(enumeration=summarise(rows),
               by_model={m:summarise([r for r in rows if r["model"]==m]) for m in sorted({r["model"] for r in rows})},
               deadline_validation=dict(cases=len(larger),max_pieces=max(r["pieces"] for r in larger),
                   tested_caps=sum(r["tested_caps"] for r in larger),deadline_probes=sum(r["deadline_probes"] for r in larger),
                   checked_nodes=sum(r["checked_nodes"] for r in larger)),illustration=example(out),log_validation=trace_trials(out)))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output",type=Path)
    with new_output(parser.parse_args().output) as dest:
        run(dest)

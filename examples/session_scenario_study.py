"""Verify one checklist across whole-session duration bounds using full trees and independent deadlines."""
import argparse
from collections import Counter
from fractions import Fraction as F
from functools import lru_cache
from itertools import product
from pathlib import Path
from random import Random

from ganguereplay import Config, Object, audit_inspection_log, plan_outlet_checks
from ganguereplay.files import load_reference, load_outlet_events, load_outlet_weighing, new_output, read_json, write_csv, write_json
from inspection_study import OUTLETS, possible, scalar_inputs, world_table
from inspection_time_study import all_trees, assess_tree, frontier
from scale_study import Reading, inputs, kg

EX = Path(__file__).resolve().parent
SCENE = EX / "inspection_adaptive"


def random_scenarios(ids, rng, count, run_id):
    sources = {oid: ("s0" if rng.randrange(2) else "s1") for oid in ids}
    profiles = {}
    for i in range(count):
        profiles[f"case_{i+1}"] = dict(
            open_s={s:str(F(rng.randrange(13), 2)) for s in ("s0","s1")},
            checks={oid:dict(source_id=s, product_s=str(F(rng.randrange(12), 2)),
                             reject_s=str(F(rng.randrange(12), 2))) for oid,s in sources.items()})
    return dict(run_id=run_id, source="Seeded synthetic upper bounds in seconds", scenarios=profiles)


def combine_max(profiles):
    first = profiles[0]
    return dict(open_s={s:max(F(p["open_s"][s]) for p in profiles) for s in first["open_s"]},
                checks={i:dict(source_id=r["source_id"],
                               **{k:max(F(p["checks"][i][k]) for p in profiles)
                                  for k in ("product_s","reject_s")}) for i,r in first["checks"].items()})


def path_cost(path, profile, opened):
    sources = {profile["checks"][oid]["source_id"] for oid,_ in path}
    return sum(F(profile["open_s"][s]) for s in sources - set(opened)) + sum(
        F(profile["checks"][oid][outlet+"_s"]) for oid,outlet in path)


def check_tree(plan, ids, worlds, limit, data, opened, allowed):
    profiles = data["scenarios"]
    count = 0
    def visit(node, group, path):
        nonlocal count
        count += 1
        labels, band = possible(worlds, group, limit)
        assert set(node["possible_outcomes"]) == labels and node["bounds"] == band
        assert node["feasible_assignments"] == len(group)
        assert set(node["scenario_times"]) == set(profiles)
        elapsed = {s:path_cost(path,p,opened) for s,p in profiles.items()}
        if node["kind"] == "conclusion":
            assert len(labels) == 1
            finish = elapsed
        else:
            oid=node["object_id"]; j=ids.index(oid)
            assert j in allowed and all(old != oid for old,_ in path)
            branches=[]
            for side,outlet in enumerate(OUTLETS):
                subset = {idx for idx in group if worlds[idx][0][j]==side}
                assert subset
                branches.append(visit(node["branches"][outlet],subset,path+[(oid,outlet)]))
            finish={s:max(b[s] for b in branches) for s in profiles}
            for s,p in profiles.items():
                info = node["scenario_times"][s]
                for side,outlet in enumerate(OUTLETS):
                    assert F(info["opening_s"])+F(info[outlet+"_read_s"]) == path_cost(path+[(oid,outlet)],p,opened)-elapsed[s]
                assert branches[OUTLETS.index(info["critical_outlet"])][s] == finish[s]
        for s in profiles:
            info=node["scenario_times"][s]
            assert [F(info[k]) for k in ("elapsed_before_s","worst_remaining_s","worst_finish_s")] == [
                elapsed[s],finish[s]-elapsed[s],finish[s]]
        assert F(node["worst_finish_s"]) == max(finish.values())
        return finish
    totals=visit(plan["tree"],set(range(len(worlds))),[])
    for s,p in profiles.items():
        witness=plan["scenario_witnesses"][s]
        path=[(r["object_id"],r["outlet"]) for r in witness["path"]]
        assert totals[s]==path_cost(path,p,opened)==F(witness["active_s"])
        compatible={i for i,(r,_) in enumerate(worlds) if all(r[ids.index(oid)]==OUTLETS.index(o) for oid,o in path)}
        assert compatible and possible(worlds,compatible,limit)[0]=={witness["conclusion"]}
    return count


def evaluate(truth, events, ticket, scale, worlds, limit, data, allowed, opened, cap, reviewed=()):
    ids=[o.id for o in truth]
    worlds=[(r,v) for r,v in worlds if all(OUTLETS[r[ids.index(oid)]]==outlet for oid,outlet in reviewed)]
    model=data["scenarios"]; ps=list(model.values())
    plan=plan_outlet_checks(truth,events,Config(),weighing=ticket,scale_offset=scale,limit=limit,
                            eligible_ids=[ids[j] for j in allowed],reviewed=reviewed,timing=data,
                            opened_sources=opened,max_checks=cap,time_limit_s="25/2",plan_budget=6000)
    row=dict(status=plan["status"],worlds=len(worlds),profiles=len(ps),trees=0,profile_tree_scores=0,
             frontier_points=0,checked_nodes=0,known_bound=None,common_s=None,envelope_s=None,
             strict_lower=0,strict_upper=0,both_strict=0)
    if not worlds:
        assert plan["status"]=="infeasible"
        return row
    trees=all_trees(worlds,limit,allowed)
    priced=[([assess_tree(t,p,ids,opened) for p in ps],t) for t in trees]
    row.update(trees=len(trees),profile_tree_scores=len(ps)*len(trees))
    expected=frontier([(ss[0][0],max(v for _,v in ss)) for ss,t in priced],cap)
    candidates=[(ss,t) for ss,t in priced if cap is None or ss[0][0]<=cap]
    if not candidates:
        assert not expected and plan["tree"] is None
        assert plan["status"] in ("unresolvable_by_outlet_checks","no_plan_within_check_cap")
        if trees:assert plan["status"]=="no_plan_within_check_cap"
        return row
    actual=[(v["worst_case_checks"],F(v["worst_case_s"])) for v in plan["time_frontier"]]
    assert actual==expected and expected[-1]==(plan["selected_worst_case_checks"],F(plan["minimum_worst_case_s"]))
    assert plan["time_limit_verdict"]==("meets" if expected[-1][1]<=F(25,2) else "exceeds")
    known=[min(ss[j][1] for ss,_ in candidates) for j in range(len(ps))]
    upper_profile=combine_max(ps)
    upper=min(assess_tree(t,upper_profile,ids,opened)[1] for _,t in candidates)
    low=max(known);value=actual[-1][1];comparison=plan["scenario_comparison"]
    assert low<=value<=upper
    assert [F(comparison["known_scenario_optima"][name]["worst_s"]) for name in model]==known
    assert [F(comparison[k]) for k in ("advance_information_lower_bound_s","common_policy_worst_s",
                                       "componentwise_upper_bound_s")]==[low,value,upper]
    nodes=check_tree(plan,ids,worlds,limit,data,opened,allowed)
    row.update(frontier_points=len(actual),checked_nodes=nodes,known_bound=str(low),common_s=str(value),
               envelope_s=str(upper),strict_lower=int(low<value),strict_upper=int(value<upper),
               both_strict=int(low<value<upper))
    return row


def six_pieces():
    truth,events,ticket=load_reference(SCENE),load_outlet_events(SCENE),load_outlet_weighing(SCENE)
    pieces=[Reading(m*1000, target, False, None, 0 if i>=4 else None)
            for i,(m,target) in enumerate(zip((3,2,1,3,3,1),(False,True,True,True,True,False)))]
    return truth,events,ticket,world_table(pieces,((2000,5000),None))


def batch_tests():
    rng=Random(16012);rows=[]
    truth,events,ticket,worlds=six_pieces()
    for i in range(48):
        data=random_scenarios(list("ABCD"),rng,2+i%3,truth[0].run_id)
        for trial,cap in enumerate((None,2)):
            opened=("s1",) if i%3==1 else ()
            row=evaluate(truth,events,ticket,None,worlds,F(3,5),data,range(4),opened,cap)
            rows.append(dict(family="six_piece",batch=i,trial=trial,**row))
    for i in range(54):
        n=3+i%2
        if i<18:
            pieces=[Reading(1000*rng.randint(1,4),bool(rng.randrange(2)),False,None,None) for j in range(n)]
            mass=sum(p.indicated for p in pieces);lo=1000*rng.randrange(1+mass//1000)
            bins=(None,None) if i%4==0 else ((lo,lo+1000*(i%3)),None)
            truth,events,ticket=scalar_inputs(pieces,bins);scale=None;family="fixed"
            worlds=world_table(pieces,bins)
        else:
            shared=i>=36;family="shared_scale" if shared else "individual_intervals"
            pieces=[Reading(1000,True,shared,(980,1020),None),Reading(1010,False,shared,(990,1030),None)]
            pieces.extend(Reading(900+100*j,j%2==0,False,None,0 if j==1 and i%3 else None) for j in range(n-2))
            centre=(990,1000,1010,1900,2000,3010)[i%6];width=(0,5,25)[i%3]
            bins=(None,None) if i%4==0 else ((centre-width,centre+width),None)
            prior=(-20,20) if shared else (0,0);radius=(0,5,10)[i%3] if shared else 0
            cal=[(2000,(1980,2000))] if shared and i%5==0 else []
            if shared:
                truth,events,scale,ticket=inputs(pieces,prior,radius,cal,bins)
            else:
                truth,events,ticket=scalar_inputs(pieces,bins);scale=None
                truth=[Object(o.id,o.label,0,0,run_id="test",mass_kg=kg(p.indicated),
                              mass_low_kg=kg(p.absolute[0]) if p.absolute else None,
                              mass_high_kg=kg(p.absolute[1]) if p.absolute else None) for o,p in zip(truth,pieces)]
            worlds=world_table(pieces,bins,prior,radius,cal,calibrated=True)
        ids=[o.id for o in truth];data=random_scenarios(ids,rng,2+i%3,truth[0].run_id)
        for trial,limit in enumerate((F(1,2),F(3,5))):
            allowed=tuple(range(n)) if not (trial and i%4==0) else tuple(range(0,n,2))
            cap=1 if trial and i%7==0 else None
            reviewed=[(ids[0],OUTLETS[i%2])] if i%11==0 else []
            row=evaluate(truth,events,ticket,scale,worlds,limit,data,allowed,("s0",) if trial else (),cap,reviewed)
            rows.append(dict(family=family,batch=i,trial=trial,**row))
    return rows


def known_examples(out):
    truth,events,ticket,worlds=six_pieces()
    ids=[o.id for o in truth]
    trees=all_trees(worlds,F(3,5),range(4))
    rows=[]
    for file in ("session_scenarios","branch_scenarios"):
        data=read_json(SCENE/(file+".json"));ps=list(data["scenarios"].values())
        upper=combine_max(ps)
        tested=evaluate(truth,events,ticket,None,worlds,F(3,5),data,range(4),(),None)
        assert tested["trees"]==81
        for index,t in enumerate(trees,1):
            depth,a=assess_tree(t,ps[0],ids,());_,b=assess_tree(t,ps[1],ids,())
            rows.append(dict(example=file,tree=index,first_id=ids[t[0]],checks=depth,
                             condition_1_s=str(a),condition_2_s=str(b),joint_worst_s=str(max(a,b)),
                             componentwise_s=str(assess_tree(t,upper,ids,())[1])))
    write_csv(out/"illustrative_trees.csv",list(rows[0]),rows)
    extra=[r for r in rows if r["example"]=="branch_scenarios"]
    def optimal(field):
        best=min(F(r[field]) for r in extra)
        return [r for r in extra if F(r[field])==best]
    assert [{r["first_id"] for r in optimal(k)} for k in
            ("condition_1_s","condition_2_s","joint_worst_s")]==[{"B"},{"D"},{"C"}]
    assert [min(F(r["joint_worst_s"]) for r in optimal(k)) for k in ("condition_1_s","condition_2_s")]==[13,11]
    return len(rows)


def deadline_tests():
    # Exactly one reject. The state here is the mask of possible rejected pieces
    # and an independent remaining time allowance for each fixed condition.
    rng=Random(16043);rows=[]
    for n in range(5,10):
        pieces=[Reading(1000,j%2==0,False,None,None) for j in range(n)]
        truth,events,ticket=scalar_inputs(pieces,((1000,1000),None))
        ids=[o.id for o in truth];target=sum(p.target for p in pieces)
        limit=F(2*target-1,2*(n-1));full=(1<<n)-1;target_mask=sum(1<<j for j,p in enumerate(pieces) if p.target)
        for trial in range(2):
            raw=random_scenarios(ids,rng,2+trial,"test");ps=list(raw["scenarios"].values())
            sources=sorted(ps[0]["open_s"]);opened=(sources[0],) if trial else ()
            costs=[[[int(2*F(p["checks"][oid][o+"_s"])) for o in OUTLETS] for oid in ids] for p in ps]
            starts=[[int(2*F(p["open_s"][s])) for s in sources] for p in ps]
            group=[sources.index(ps[0]["checks"][oid]["source_id"]) for oid in ids]
            maximum=max(sum(s)+sum(max(pair) for pair in q) for s,q in zip(starts,costs))
            @lru_cache(None)
            def fits(mask, active, left, cap):
                if min(left)<0:return False
                if not (mask&target_mask) or not (mask&(full^target_mask)):return True
                if not cap:return False
                for j in range(n):
                    bit=1<<j
                    if not mask&bit:continue
                    source_bit=1<<group[j]
                    prefix=[a-(0 if active&source_bit else starts[k][group[j]]) for k,a in enumerate(left)]
                    if any(a<costs[k][j][1] for k,a in enumerate(prefix)):continue
                    product_left=tuple(a-costs[k][j][0] for k,a in enumerate(prefix))
                    if fits(mask^bit,active|source_bit,product_left,cap-1):return True
                return False
            plan=plan_outlet_checks(truth,events,Config(),limit=limit,weighing=ticket,timing=raw,
                                    opened_sources=opened,plan_budget=20000)
            assert plan["status"]=="plan_found"
            points=[(v["worst_case_checks"],F(v["worst_case_s"])) for v in plan["time_frontier"]]
            probes=0
            for cap in range(n+1):
                values=[time for count,time in points if count<=cap]
                def allowed(t):return fits(full,int(bool(opened)),(t,)*len(ps),cap)
                if values:
                    ticks=min(values)*2
                    assert ticks.denominator==1 and allowed(int(ticks)) and not allowed(int(ticks)-1)
                    probes+=2
                else:
                    assert not allowed(maximum);probes+=1
            rows.append(dict(pieces=n,profiles=len(ps),caps=n+1,probes=probes,tick_s="1/2",
                             optimum_s=plan["minimum_worst_case_s"],first=plan["tree"]["object_id"]))
    return rows


def log_tests():
    truth,events,ticket,worlds=six_pieces();rows=[]
    ids=[o.id for o in truth]
    for file in ("session_scenarios","branch_scenarios"):
        raw=read_json(SCENE/(file+".json"));profiles=list(raw["scenarios"].items())
        for opened in ((),("archive",)):
            plan=plan_outlet_checks(truth,events,Config(),limit="3/5",weighing=ticket,timing=raw,
                                    opened_sources=opened,time_limit_s=13)
            for index,(route,_) in enumerate(worlds,1):
                for pattern in range(4):
                    node=plan["tree"];active=set(opened);clock=F(0);entries=[];fail={key:None for key,p in profiles}
                    while node["kind"]=="inspect":
                        step=len(entries)+1;oid=node["object_id"];outlet=OUTLETS[route[ids.index(oid)]]
                        chosen=pattern if pattern<2 else (step+pattern)%2
                        p=profiles[chosen][1];sid=p["checks"][oid]["source_id"]
                        actual_open=0 if sid in active else F(p["open_s"][sid])
                        actual_read=F(p["checks"][oid][outlet+"_s"])+(F(1,2) if pattern==3 else 0)
                        start=clock+(F(1,2) if step%2==0 else 0);ready=start+actual_open;clock=ready+actual_read
                        entries.append(dict(run_id=truth[0].run_id,object_id=oid,outlet=outlet,
                                            start_s=str(start),ready_s=str(ready),end_s=str(clock)))
                        for key,other in profiles:
                            bound_open=0 if sid in active else F(other["open_s"][sid])
                            bound_read=F(other["checks"][oid][outlet+"_s"])
                            if fail[key] is None and (actual_open>bound_open or actual_read>bound_read):
                                fail[key]=step
                        node=node["branches"][outlet];active.add(sid)
                    expected=sorted(key for key,v in fail.items() if v is None)
                    report,evidence=audit_inspection_log(plan,entries)
                    assert report["status"]=="finished" and report["compatible_scenarios"]==expected
                    assert report["first_incompatible_step"]==(None if expected else max(fail.values()))
                    assert report["conclusion"]==node["possible_outcomes"][0] and F(report["matched_elapsed_s"])==clock
                    assert len(evidence)==len(entries)*len(profiles)
                    prefix,_=audit_inspection_log(plan,entries[:-1])
                    assert prefix["status"]=="prefix" and prefix["next_object_id"]==entries[-1]["object_id"]
                    assert prefix["compatible_scenarios"]==sorted(k for k,v in fail.items() if v is None or v==len(entries))
                    bad,_=audit_inspection_log(plan,entries[:-1]+[dict(entries[-1],object_id="wrong")])
                    assert bad["status"]=="off_checklist" and bad["compatible_scenarios"]==prefix["compatible_scenarios"]
                    rows.append(dict(example=file,open_sources=",".join(opened),route=index,pattern=pattern,
                                     steps=len(entries),compatible_count=len(expected),work_s=report["matched_work_s"]))
    return rows


def run(out):
    enumerated=batch_tests();larger=deadline_tests();logs=log_tests()
    for name,rows in (("enumeration",enumerated),("deadline_probes",larger),("trace_checks",logs)):
        write_csv(out/(name+".csv"),list(rows[0]),rows)
    def totals(rows):
        metrics=("worlds","trees","profile_tree_scores","frontier_points","checked_nodes","strict_lower",
                 "strict_upper","both_strict")
        return dict(cases=len(rows),statuses=dict(sorted(Counter(r["status"] for r in rows).items())),
                    **{k:sum(r[k] for r in rows) for k in metrics})
    write_json(out/"summary.json",dict(enumeration=totals(enumerated),
               by_family={f:totals([r for r in enumerated if r["family"]==f]) for f in sorted({r["family"] for r in enumerated})},
               deadlines=dict(batches=len(larger),max_pieces=max(r["pieces"] for r in larger),
                              caps=sum(r["caps"] for r in larger),probes=sum(r["probes"] for r in larger)),
               traces=dict(complete=len(logs),prefixes=len(logs),off_checklist=len(logs),
                           outside_all=sum(r["compatible_count"]==0 for r in logs),steps=sum(r["steps"] for r in logs)),
               illustrative_trees=known_examples(out)))


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument("output",type=Path)
    with new_output(parser.parse_args().output) as destination:
        run(destination)

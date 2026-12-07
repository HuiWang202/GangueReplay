"""Independently verify elapsed-time-dependent outlet review using full duration grids and deadline feasibility."""
import argparse
from collections import Counter
from fractions import Fraction as F
from functools import lru_cache
from itertools import product
from pathlib import Path
from random import Random

from ganguereplay import Config, Object, audit_inspection_log, plan_outlet_checks, resume_outlet_checks
from ganguereplay.files import new_output, read_json, write_csv, write_json
from inspection_study import OUTLETS, possible, scalar_inputs, world_table
from inspection_time_study import all_trees, assess_tree
from session_scenario_study import six_pieces
from scale_study import Reading, inputs, kg

EX = Path(__file__).resolve().parent
SCENE = EX/"inspection_adaptive"


def profiles(ids, count, rng, tick, run):
    source = {oid:("a" if rng.randrange(2) else "b") for oid in ids}
    data = {}
    for i in range(count):
        data[f"p{i}"] = dict(open_s={s:str(tick*rng.randrange(5)) for s in ("a","b")},
                              checks={oid:dict(source_id=s, product_s=str(tick*rng.randrange(6)),
                                               reject_s=str(tick*rng.randrange(6))) for oid,s in source.items()})
    return dict(run_id=run,source="Seeded synthetic bounds in seconds",scenarios=data)


class GridOracle:
    """Can a decision be made by the given integer deadline? Every admissible duration pair is visited."""
    def __init__(self, ids, worlds, limit, models, tick, opened):
        self.ids=ids;self.worlds=worlds;self.limit=limit;self.tick=tick
        self.names=tuple(sorted(models));self.data=models;self.opened=frozenset(opened)
        self.start={s:{k:self.ticks(v) for k,v in p["open_s"].items()} for s,p in models.items()}
        self.sources={oid:r["source_id"] for oid,r in next(iter(models.values()))["checks"].items()}
        self.read={s:{oid:tuple(self.ticks(r[o+"_s"]) for o in OUTLETS) for oid,r in p["checks"].items()}
                   for s,p in models.items()}
        self.maximum = sum(max(q[sid] for q in self.start.values()) for sid in next(iter(self.start.values()))) + sum(
            max(max(q[oid]) for q in self.read.values()) for oid in self.sources)
        self._fits=lru_cache(None)(self._decision);self.observations=lru_cache(None)(self._observations)
        self.labels=lru_cache(None)(lambda group:possible(worlds,group,limit))
        self.probes=0

    def ticks(self,value):
        number=F(value)/self.tick
        assert number.denominator==1
        return int(number)

    def _observations(self, oid, sid_open, names, bit):
        source=self.sources[oid]
        limits=[(s,0 if sid_open else self.start[s][source],self.read[s][oid][bit]) for s in names]
        values=[]
        for u in range(max(r[1] for r in limits)+1):
            for v in range(max(r[2] for r in limits)+1):
                active=tuple(s for s,a,b in limits if u<=a and v<=b)
                if active:values.append((u,v,active))
        return sorted(values,key=lambda entry:entry[0]+entry[1],reverse=True)

    def _decision(self, group, available, opened, names, remaining, cap):
        if remaining<0:return False
        if len(self.labels(group)[0])==1:return True
        if cap==0:return False
        for j in available:
            oid=self.ids[j];src=self.sources[oid]
            children=[tuple(i for i in group if self.worlds[i][0][j]==b) for b in (0,1)]
            if not all(children):continue
            future=tuple(i for i in available if i!=j)
            for bit,sub in enumerate(children):
                if not all(self._fits(sub,future,opened|{src},active,remaining-u-v,cap-1)
                           for u,v,active in self.observations(oid,src in opened,names,bit)):
                    break
            else:return True
        return False

    def optimum(self, allowed, cap):
        group=tuple(range(len(self.worlds)))
        def can(seconds):
            self.probes+=1
            return self._fits(group,tuple(allowed),self.opened,self.names,seconds,cap)
        if not can(self.maximum):return None
        lo,hi=-1,self.maximum
        while hi-lo>1:
            mid=(hi+lo)//2
            if can(mid):hi=mid
            else:lo=mid
        assert can(hi) and not can(hi-1)
        return hi*self.tick

    def verify_graph(self, plan, allowed):
        policy=plan["observed_policy"];nodes=policy["nodes"];done={};observed_pairs=0
        def walk(index,facts,names):
            nonlocal observed_pairs
            node=nodes[index-1];assert node["node"]==index
            assert node["reviewed_here"]==dict(facts) and tuple(node["compatible_scenarios"])==names
            if index in done:return done[index]
            group=tuple(i for i,(r,_) in enumerate(self.worlds)
                        if all(OUTLETS[r[self.ids.index(oid)]]==out for oid,out in facts))
            possible_result,bound=self.labels(group)
            assert set(node["possible_outcomes"])==possible_result and node["bounds"]==bound
            assert node["feasible_assignments"]==len(group)
            if node["kind"]=="conclusion":
                assert len(possible_result)==1
                value,depth=0,0
            else:
                oid=node["object_id"];j=self.ids.index(oid);source=self.sources[oid]
                assert j in allowed and oid not in dict(facts)
                opened=self.opened.union(self.sources[i] for i,o in facts)
                assert set(node["open_sources"])==opened
                for s in names:
                    rec=node["time_bounds"][s]
                    assert self.ticks(rec["opening_s"])==(0 if source in opened else self.start[s][source])
                    assert tuple(self.ticks(rec[o+"_read_s"]) for o in OUTLETS)==self.read[s][oid]
                times=[];depths=[]
                for bit,outlet in enumerate(OUTLETS):
                    edges={tuple(e["compatible_scenarios"]):e for e in node["transitions"] if e["outlet"]==outlet}
                    pairs=self.observations(oid,source in opened,names,bit);observed_pairs+=len(pairs)
                    assert set(edges)=={a for u,v,a in pairs}
                    for active,edge in edges.items():
                        subset=[(u,v) for u,v,a in pairs if a==active]
                        work=max(u+v for u,v in subset)
                        assert (self.ticks(edge["max_opening_s"]),self.ticks(edge["max_reading_s"])) in subset
                        assert self.ticks(edge["max_step_s"])==work
                        new=tuple(sorted((*facts,(oid,outlet))))
                        sub,extra=walk(edge["next_node"],new,active)
                        value=work*self.tick+sub
                        assert value==F(edge["worst_within_class_s"])
                        times.append(value);depths.append(1+extra)
                value,depth=max(times),max(depths)
            assert (F(node["worst_remaining_s"]),node["max_remaining_checks"])==(value,depth)
            done[index]=value,depth
            return value,depth
        got=walk(policy["root_node"],(),self.names)
        assert len(done)==len(nodes) and got==(F(plan["minimum_worst_case_s"]),plan["selected_worst_case_checks"])
        witness=policy["worst_case_witness"];spent=F(0);log=[]
        for r in witness["steps"]:
            ready=spent+F(r["opening_s"]);end=ready+F(r["reading_s"])
            log.append(dict(run_id=plan["run_id"],object_id=r["object_id"],outlet=r["outlet"],
                            start_s=str(spent),ready_s=str(ready),end_s=str(end)));spent=end
        audit,_=audit_inspection_log(plan,log)
        assert audit["status"]=="finished" and F(audit["matched_work_s"])==got[0]
        assert audit["compatible_scenarios"]==witness["compatible_scenarios"] and audit["conclusion"]==witness["conclusion"]
        return len(nodes),observed_pairs


def verify_case(truth, events, ticket, scale, worlds, limit, settings, allowed, opened, cap, tick, reviewed=()):
    ids=[o.id for o in truth]
    worlds=[(r,v) for r,v in worlds if all(OUTLETS[r[ids.index(i)]]==o for i,o in reviewed)]
    p=plan_outlet_checks(truth,events,Config(),weighing=ticket,scale_offset=scale,limit=limit,
                         timing=settings,observe_times=True,eligible_ids=[ids[j] for j in allowed],reviewed=reviewed,
                         opened_sources=opened,max_checks=cap,plan_budget=20000,policy_budget=800000)
    report=dict(status=p["status"],routes=len(worlds),profiles=len(settings["scenarios"]),caps=0,probes=0,
                nodes=0,grid_pairs=0,frontier_points=0,known_s=None,observed_s=None,common_s=None,
                strict_saving=0,nonzero_known_gap=0)
    if not worlds:
        assert p["status"]=="infeasible" and p["observed_policy"] is None
        return report
    g=GridOracle(ids,worlds,limit,settings["scenarios"],tick,opened)
    tested=len(allowed) if cap is None else min(cap,len(allowed))
    expected=[]
    for d in range(tested+1):
        optimum=g.optimum(allowed,d)
        if optimum is not None and (not expected or optimum<expected[-1][1]):expected.append((d,optimum))
    report.update(caps=tested+1,probes=g.probes)
    if not expected:
        assert p["observed_policy"] is None and p["status"] in ("unresolvable_by_outlet_checks","no_plan_within_check_cap")
    else:
        assert p["status"] in ("decided","plan_found")
        actual=[(r["worst_case_checks"],F(r["worst_case_s"])) for r in p["time_frontier"]]
        assert actual==expected,(actual,expected)
        nodes,pairs=g.verify_graph(p,allowed)
        comp=p["information_comparison"];known=F(comp["advance_information_lower_bound_s"])
        observed=actual[-1][1];common=F(comp["outlet_only_worst_s"])
        assert known<=observed<=common
        if len(allowed)<=4:
            trees=all_trees(worlds,limit,allowed)
            scores=[[assess_tree(t,model,ids,opened) for model in settings["scenarios"].values()] for t in trees]
            scores=[a for a in scores if a[0][0]<=tested]
            assert common==min(max(val for d,val in a) for a in scores)
            assert known==max(min(a[j][1] for a in scores) for j in range(len(settings["scenarios"])))
        report.update(nodes=nodes,grid_pairs=pairs,frontier_points=len(actual),known_s=str(known),
                      observed_s=str(observed),common_s=str(common),strict_saving=int(observed<common),
                      nonzero_known_gap=int(known<observed))
    g._fits.cache_clear();g.labels.cache_clear();g.observations.cache_clear()
    return report


def benchmarks(verify=verify_case):
    rng=Random(17071);rows=[]
    truth,events,ticket,worlds=six_pieces()
    for i in range(48):
        tick=F(1,(1,2,3)[i%3])
        if i<2:
            timing=read_json(SCENE/(("session_scenarios","branch_scenarios")[i]+".json"));tick=F(1)
        else:timing=profiles(list("ABCD"),2+i%3,rng,tick,truth[0].run_id)
        opened=() if i<2 or i%3!=0 else ("a",)
        status=verify(truth,events,ticket,None,worlds,F(3,5),timing,range(4),opened,None,tick)
        rows.append(dict(family="six_piece",batch=i,trial=0,tick_s=str(tick),**status))
    for i in range(48):
        n=3+i%2;ids=list(map(str,range(n)));tick=F(1,1+i%3)
        if i<16:
            family="fixed";pieces=[Reading(1000*rng.randrange(1,5),bool(rng.randrange(2)),False,None,None) for j in range(n)]
            amount=sum(x.indicated for x in pieces);low=1000*rng.randrange(1+amount//1000)
            bins=(None,None) if i%3==0 else ((low,low+1000*(i%3)),None)
            truth,events,ticket=scalar_inputs(pieces,bins);scale=None;worlds=world_table(pieces,bins)
        else:
            shared=i>=32;family="shared_scale" if shared else "individual_intervals"
            pieces=[Reading(1000,True,shared,(980,1020),None),Reading(1010,False,shared,(990,1030),None)]
            pieces.extend(Reading(900+100*j,j%2==0,False,None,0 if j==1 and i%3 else None) for j in range(n-2))
            centre=(990,1000,1010,1900,2000,3010)[i%6];width=(0,5,25)[i%3]
            bins=(None,None) if i%4==0 else ((centre-width,centre+width),None)
            prior=(-20,20) if shared else (0,0);radius=(0,5,10)[i%3] if shared else 0
            checks=[(2000,(1980,2000))] if shared and i%5==0 else []
            if shared:truth,events,scale,ticket=inputs(pieces,prior,radius,checks,bins)
            else:
                truth,events,ticket=scalar_inputs(pieces,bins);scale=None
                truth=[Object(o.id,o.label,0,0,run_id="test",mass_kg=kg(q.indicated),
                       mass_low_kg=kg(q.absolute[0]) if q.absolute else None,
                       mass_high_kg=kg(q.absolute[1]) if q.absolute else None) for o,q in zip(truth,pieces)]
            worlds=world_table(pieces,bins,prior,radius,checks,calibrated=True)
        timing=profiles(ids,2+i%2,rng,tick,truth[0].run_id)
        for trial,limit in enumerate((F(1,2),F(3,5))):
            allowed=tuple(range(n)) if not (trial and i%4==0) else tuple(range(0,n,2))
            cap=1 if trial and i%7==0 else None
            reviewed=[(ids[0],OUTLETS[i%2])] if i%11==0 else []
            case=verify(truth,events,ticket,scale,worlds,limit,timing,allowed,("a",) if trial else (),cap,tick,reviewed)
            rows.append(dict(family=family,batch=i,trial=trial,tick_s=str(tick),**case))
    for n in (5,6,7,8):
        pieces=[Reading(1000,j%2==0,False,None,None) for j in range(n)]
        truth,events,ticket=scalar_inputs(pieces,((1000,1000),None));ids=[o.id for o in truth]
        target=sum(p.target for p in pieces);limit=F(2*target-1,2*(n-1))
        worlds=[]
        for rejected in range(n):
            share=F(target-int(pieces[rejected].target),n-1)
            worlds.append((tuple(int(i==rejected) for i in range(n)),(share,share)))
        for trial in (0,1):
            tick=F(1,2);timing=profiles(ids,2+trial,rng,tick,truth[0].run_id)
            case=verify(truth,events,ticket,None,worlds,limit,timing,range(n),("a",) if trial else (),None,tick)
            rows.append(dict(family="one_reject",batch=n,trial=trial,tick_s=str(tick),**case))
    return rows


def fixed_regime_traces():
    truth,events,ticket,worlds=six_pieces()
    raw=read_json(SCENE/"session_scenarios.json")
    profiles=raw["scenarios"];ids=[o.id for o in truth]
    plan=plan_outlet_checks(truth,events,Config(),weighing=ticket,limit="3/5",timing=raw,
                            observe_times=True,time_limit_s=11)
    graph=plan["observed_policy"];rows=[]
    for index,(route,extremes) in enumerate(worlds,1):
        for profile,actual in profiles.items():
            totals=dict(complete_traces=0,matched_steps=0,max_work_s=0)
            def descend(node,live,opened,history,work):
                if node["kind"]=="conclusion":
                    r,_=audit_inspection_log(plan,history)
                    decision="at_or_below_limit" if extremes[0]<=F(3,5) else "above_limit"
                    assert r["status"]=="finished" and r["conclusion"]==decision
                    assert r["compatible_scenarios"]==sorted(live) and profile in live
                    assert F(r["matched_work_s"])==work and r["work_within_limit"]
                    totals["complete_traces"]+=1;totals["matched_steps"]+=len(history)
                    totals["max_work_s"]=max(totals["max_work_s"],work)
                    return
                oid=node["object_id"];rec=actual["checks"][oid];sid=rec["source_id"]
                outlet=OUTLETS[route[ids.index(oid)]]
                opening=0 if sid in opened else actual["open_s"][sid]
                for u in range(opening+1):
                    for v in range(rec[outlet+"_s"]+1):
                        after={s for s in live if u<=(0 if sid in opened else profiles[s]["open_s"][sid])
                               and v<=profiles[s]["checks"][oid][outlet+"_s"]}
                        edges=[e for e in node["transitions"] if e["outlet"]==outlet and set(e["compatible_scenarios"])==after]
                        assert len(edges)==1
                        h=dict(run_id=truth[0].run_id,object_id=oid,outlet=outlet,
                               start_s=str(work),ready_s=str(work+u),end_s=str(work+u+v))
                        descend(graph["nodes"][edges[0]["next_node"]-1],after,opened|{sid},history+[h],work+u+v)
            descend(graph["nodes"][0],set(profiles),set(),[],0)
            rows.append(dict(route=index,true_condition=profile,**totals))
    assert max(r["max_work_s"] for r in rows)==11
    return rows


def restart_trials():
    from inspection_study import minimum_depth
    truth,events,ticket,worlds=six_pieces();ids=[o.id for o in truth]
    raw=read_json(SCENE/"session_scenarios.json");data=raw["scenarios"];rows=[]
    for oid,bit,already in product("ABCD",(0,1),(False,True)):
        outlet=OUTLETS[bit];j=ids.index(oid)
        models=[(s,p["checks"][oid]["source_id"],p) for s,p in data.items()]
        sid=models[0][1];opened={sid} if already else set()
        candidates={(0,0),(1,2),(1,3),(2,2),(2,3)}
        for s,source,p in models:
            candidates.add((0 if already else p["open_s"][sid],p["checks"][oid][outlet+"_s"]))
        live_worlds=[(r,v) for r,v in worlds if r[j]==bit]
        for u,v in sorted(candidates):
            retained={s:p for s,_,p in models if u<=(0 if already else p["open_s"][sid]) and v<=p["checks"][oid][outlet+"_s"]}
            cost=u+v;start=2
            hist=[dict(run_id=truth[0].run_id,object_id=oid,outlet=outlet,start_s=str(start),
                       ready_s=str(start+u),end_s=str(start+cost))]
            p=resume_outlet_checks(truth,events,Config(),history=hist,timing=raw,limit="3/5",opened_sources=opened,
                                   weighing=ticket,max_checks=3,time_limit_s=11)
            session=p["session"]
            assert session["compatible_scenarios"]==sorted(retained)
            assert F(session["spent_wait_s"])==start and F(session["spent_active_s"])==cost
            assert session["remaining_allowance_s"]==str(11-cost) and session["checks_left"]==2
            remaining=None;depth=None
            if retained:
                g=GridOracle(ids,live_worlds,F(3,5),retained,F(1),opened|{sid})
                remaining=g.optimum(tuple(i for i in range(4) if i!=j),2)
                g._fits.cache_clear();g.labels.cache_clear();g.observations.cache_clear()
                if remaining is None:assert p["status"]=="no_plan_within_check_cap"
                else:assert F(session["remaining_work_bound_s"])==remaining
            else:
                depth=minimum_depth(live_worlds,tuple(i for i in range(4) if i!=j),F(3,5))
                if depth<=2:assert p["minimum_worst_case_checks"]==depth
                else:assert p["status"]=="no_plan_within_check_cap"
                if depth==0:remaining=0
            want="already_exceeded" if cost>11 else ("undetermined" if remaining is None else
                                                     "meets" if cost+remaining<=11 else "exceeds")
            assert session["session_time_verdict"]==want
            assert session["projected_finish_active_s"]==(None if remaining is None else str(cost+remaining))
            rows.append(dict(first=oid,outlet=outlet,already_open=already,opening_s=u,reading_s=v,
                             survivors=len(retained),forecast_s=session["projected_finish_active_s"],
                             count_only_depth=depth,verdict=want))
    return rows


def run(out):
    rows=benchmarks();traces=fixed_regime_traces();hist=restart_trials()
    for name,records in (("grid_deadlines",rows),("fixed_regime_traces",traces),("resumed_histories",hist)):
        write_csv(out/(name+".csv"),list(records[0]),records)
    def totals(group):
        metrics=("routes","caps","probes","nodes","grid_pairs","frontier_points","strict_saving","nonzero_known_gap")
        return dict(settings=len(group),statuses=dict(sorted(Counter(r["status"] for r in group).items())),
                    **{k:sum(row[k] for row in group) for k in metrics})
    write_json(out/"summary.json",dict(grid=totals(rows),
               by_family={f:totals([r for r in rows if r["family"]==f]) for f in sorted({r["family"] for r in rows})},
               trajectories=dict(route_conditions=len(traces),traces=sum(r["complete_traces"] for r in traces),
                                 steps=sum(r["matched_steps"] for r in traces),maximum_work_s=max(r["max_work_s"] for r in traces)),
               resumptions=dict(histories=len(hist),out_of_model=sum(not r["survivors"] for r in hist),
                                off_initial_policy=sum(r["first"]!="C" for r in hist))))


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument("output",type=Path)
    with new_output(parser.parse_args().output) as destination:run(destination)

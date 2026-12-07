"""Independent checks of paid timestamps against explicit material worlds and physical duration grids."""
import argparse
import json
from collections import Counter, defaultdict
from fractions import Fraction as F
from functools import lru_cache
from itertools import product
from pathlib import Path
from random import Random

from ganguereplay import Config, audit_inspection_log, compare_capture_policies, plan_outlet_checks, resume_outlet_checks
from ganguereplay.files import new_output, read_json, write_csv, write_json
from inspection_study import OUTLETS, possible
from observed_time_study import benchmarks, six_pieces

EX=Path(__file__).resolve().parent
SCENE=EX/"inspection_adaptive"
RULES=("never","always","adaptive")


class Oracle:
    """Independent yes/no recursion. It enumerates each physical pair before grouping by visible data."""
    def __init__(self,ids,worlds,limit,models,costs,tick):
        self.ids=ids;self.worlds=worlds;self.limit=limit;self.data=models;self.tick=tick
        self.names=tuple(sorted(models))
        self.sources={oid:rec["source_id"] for oid,rec in next(iter(models.values()))["checks"].items()}
        def units(x):
            q=F(x)/tick
            assert q.denominator==1
            return int(q)
        self.open={s:{sid:units(v) for sid,v in p["open_s"].items()} for s,p in models.items()}
        self.read={s:{oid:[units(q[o+"_s"]) for o in OUTLETS] for oid,q in p["checks"].items()} for s,p in models.items()}
        self.costs={sid:(units(t["setup_s"]),units(t["record_s"])) for sid,t in costs.items()}
        self.maximum=sum(max(m.values(),default=0) for m in self.open.values())*max(1,len(set(self.sources.values())))
        self.maximum+=sum(max(max(m[oid]) for m in self.read.values()) for oid in self.sources)
        self.maximum+=sum(s for s,r in self.costs.values())+len(self.sources)*max((r for s,r in self.costs.values()),default=0)
        self.visible=lru_cache(None)(self._visible)
        self.labels=lru_cache(None)(lambda group:possible(worlds,group,limit)[0])
        self.fit=lru_cache(None)(self._fit)
        self.probes=0

    def _visible(self,oid,open_before,names,bit,mark):
        grouped=defaultdict(set)
        sid=self.sources[oid]
        for name in names:
            u_max=0 if open_before else self.open[name][sid]
            for u,v in product(range(u_max+1),range(self.read[name][oid][bit]+1)):
                grouped[(u,v) if mark else (u+v,)].add(name)
        return sorted(((sum(reading),tuple(sorted(admitted))) for reading,admitted in grouped.items()),reverse=True)

    def branches(self,group,oid,j,opened,names,marked):
        kids=[tuple(i for i in group if self.worlds[i][0][j]==b) for b in (0,1)]
        if not all(kids):
            return ()
        return [(kids[b],next_names,t) for b in (0,1)
                for t,next_names in self.visible(oid,self.sources[oid] in opened,names,b,marked)]

    def _fit(self,group,available,opened,armed,names,deadline,depth,marks,rule):
        if deadline<0:return False
        if len(self.labels(group))==1:return True
        if depth==0:return False
        for j in available:
            oid=self.ids[j];sid=self.sources[oid];remaining=tuple(k for k in available if k!=j)
            modes=(False,) if sid not in self.costs or rule=="never" else (True,) if rule=="always" else (False,True)
            for marked in modes:
                if marked and marks==0:continue
                setup,rec=self.costs[sid] if marked else (0,0)
                charge=(0 if sid in armed else setup)+rec
                outcomes=self.branches(group,oid,j,opened,names,marked)
                if outcomes and all(self.fit(sub,remaining,opened|{sid},armed|({sid} if marked else set()),nn,
                     deadline-t-charge,depth-1,marks-int(marked),rule) for sub,nn,t in outcomes):return True
        return False

    def optimum(self,allowed,opened,armed,cap,mark_cap,rule):
        group=tuple(range(len(self.worlds)))
        def fits(limit):
            self.probes+=1
            return self.fit(group,tuple(allowed),frozenset(opened),frozenset(armed),self.names,limit,cap,
                            len(allowed) if mark_cap is None else mark_cap,rule)
        if not fits(self.maximum):return None
        lo,hi=-1,self.maximum
        while hi-lo>1:
            mid=(lo+hi)//2
            if fits(mid):hi=mid
            else:lo=mid
        assert fits(hi) and not fits(hi-1)
        return hi*self.tick

    def close(self):
        self.fit.cache_clear();self.visible.cache_clear();self.labels.cache_clear()


def nondominated(pairs):
    return tuple(sorted((p for p in pairs if not any(q!=p and q[0]<=p[0] and q[1]<=p[1] for q in pairs))))


def symbolic_main():
    """Efficient pairs of worst clip times on paths with zero or one capture. -1 denotes no such path."""
    truth,events,ticket,worlds=six_pieces();ids=[x.id for x in truth]
    models=read_json(SCENE/"session_scenarios.json")["scenarios"]
    oracle=Oracle(ids,worlds,F(3,5),models,{"local":{"setup_s":0,"record_s":0}},F(1))
    @lru_cache(None)
    def vectors(group,remaining,opened,names,marks):
        if len(oracle.labels(group))==1:return ((0,-1),)
        options=set()
        for j in remaining:
            oid=ids[j];sid=oracle.sources[oid];future=tuple(i for i in remaining if i!=j)
            for buy in (False,True):
                if buy and (not marks or sid!="local"):continue
                kids=oracle.branches(group,oid,j,opened,names,buy)
                if not kids:continue
                biggest={}
                for sub,after,t in kids:
                    biggest[(sub,after)]=max(t,biggest.get((sub,after),0))
                active={(-1,-1)}
                for (sub,after),elapsed in biggest.items():
                    choices=vectors(sub,future,opened|{sid},after,marks-int(buy))
                    advanced=set()
                    for a,b in choices:
                        if buy:advanced.add((-1,elapsed+a))
                        else:advanced.add((elapsed+a if a>=0 else -1,elapsed+b if b>=0 else -1))
                    active=nondominated({(max(a,c),max(b,d)) for a,b in active for c,d in advanced})
                options.update(active)
        return nondominated(options)
    result=vectors(tuple(range(len(worlds))),tuple(range(4)),frozenset(),oracle.names,1)
    oracle.close()
    return [dict(no_capture_clip_s=None if a<0 else a,one_capture_clip_s=None if b<0 else b) for a,b in result]


def read_cost(name):
    return read_json(SCENE/(name+".json"))


def physical_witness(plan, data, raw):
    w=plan["observed_policy"]["worst_case_witness"];real=w["one_feasible_realization"];p=data[real["scenario"]]
    assert real["scenario"] in w["compatible_scenarios"]
    armed=set(plan["initially_armed_sources"]);opened=set(plan["initially_open_sources"]);rows=[];clock=F(0)
    assert len(w["steps"])==len(real["steps"])
    for s,hidden in zip(w["steps"],real["steps"]):
        oid=s["object_id"];out=s["outlet"];sid=p["checks"][oid]["source_id"];marked=s["capture_mode"]=="components"
        entry=raw["sources"].get(sid,{})
        overhead=F(entry["setup_s"]) if marked and sid not in armed else 0
        record=F(entry["record_s"]) if marked else 0
        u,v=map(F,(hidden["opening_s"],hidden["reading_s"]))
        assert F(s["setup_s"])==F(hidden["setup_s"])==overhead and F(s["record_s"])==F(hidden["record_s"])==record
        assert 0<=u<=(0 if sid in opened else F(p["open_s"][sid])) and 0<=v<=F(p["checks"][oid][out+"_s"]) and u+v==F(s["clip_s"])
        start=clock+overhead;end=start+u+v
        row=dict(run_id=plan["run_id"],object_id=oid,outlet=out,capture_mode=s["capture_mode"],work_start_s=str(clock),
                 start_s=str(start),end_s=str(end),work_end_s=str(end+record))
        if marked:
            assert F(s["opening_s"])==u and F(s["reading_s"])==v
            row["ready_s"]=str(start+u);armed.add(sid)
        else:assert "opening_s" not in s
        rows.append(row);opened.add(sid);clock=end+record
    aud,_=audit_inspection_log(plan,rows)
    assert aud["status"]=="finished" and aud["conclusion"]==w["conclusion"] and aud["compatible_scenarios"]==w["compatible_scenarios"]
    assert F(aud["active_s"])==clock==F(plan["minimum_worst_case_s"])


def regenerate_branch():
    rng=Random(1917)
    for index in range(1435):
        sources={oid:rng.choice(("archive","local","station3")) for oid in "ABCD"}
        if len(set(sources.values()))<2:continue
        models={}
        for k in range(2+int(index%3==0)):
            checks={oid:dict(source_id=sid,product_s=rng.randrange(1,9),reject_s=rng.randrange(1,9))
                    for oid,sid in sources.items()}
            models["condition_"+str(k+1)]=dict(open_s={sid:rng.randrange(1,10) for sid in sorted(set(sources.values()))},checks=checks)
    model=read_json(SCENE/"capture_branch_scenarios.json")
    assert models==model["scenarios"]
    return model


def cost_grid():
    truth,events,ticket,worlds=six_pieces();raw=read_json(SCENE/"session_scenarios.json")
    settings=dict(weighing=ticket,limit="3/5",timing=raw)
    # The physical pairs are integer-bounded here. Once a local clip is open,
    # its total gives its read time exactly. A second split can always be skipped.
    frontier=symbolic_main()
    assert {(r["no_capture_clip_s"],r["one_capture_clip_s"]) for r in frontier}=={(13,None),(None,11)}
    rows=[]
    for setup,per in product((F(0),F(1,4),F(1),F(3,2)),(F(0),F(1,4),F(1,2),F(3,4),F(1),F(5,4),F(3,2),F(7,4),F(2),F(9,4),F(3))):
        terms=read_cost("capture_local");terms["sources"]["local"]=dict(setup_s=str(setup),record_s=str(per))
        for hot in (False,True):
            comp=compare_capture_policies(truth,events,Config(),capture_costs=terms,armed_sources=["local"] if hot else (),**settings)
            never,always,adaptive=comp["policies"];charge=(0 if hot else setup)+per
            best=min(max(v for v in (s["no_capture_clip_s"],None if s["one_capture_clip_s"] is None else s["one_capture_clip_s"]+charge)
                         if v is not None) for s in frontier)
            assert F(adaptive["minimum_worst_s"])==best==min(13,11+charge) and never["minimum_worst_s"]=="13"
            assert adaptive["max_captures"]==(1 if charge<2 else 0)
            rows.append(dict(setup_s=str(setup),record_s=str(per),prearmed=hot,never_s=never["minimum_worst_s"],
                             always_s=always["minimum_worst_s"],adaptive_s=adaptive["minimum_worst_s"],
                             first_id=adaptive["first_object_id"],first_mode=adaptive["first_mode"],max_requests=adaptive["max_captures"]))
    return frontier,rows


def verify_cases():
    check_rows=[];policy_rows=[];cases=[];rng=Random(1919)
    def verify(truth,events,ticket,scale,worlds,limit,raw,allowed,opened,cap,tick,reviewed=(),*,tariff=None,armed=(),marks="draw"):
        case=len(cases)+1;ids=[q.id for q in truth];models=raw["scenarios"]
        sources=sorted({x["source_id"] for x in next(iter(models.values()))["checks"].values()})
        worlds=[(r,val) for r,val in worlds if all(OUTLETS[r[ids.index(i)]]==o for i,o in reviewed)]
        if tariff is None:
            terms={sid:dict(setup_s=str(tick*rng.randrange(5)),record_s=str(tick*rng.randrange(4))) for sid in sources if rng.randrange(5)}
            tariff=dict(run_id=truth[0].run_id,source="Seeded synthetic capture bounds",sources=terms)
            armed=tuple(s for s in terms if rng.randrange(4)==0)
        if marks=="draw":marks=(None,0,1,2)[case%4]
        args=dict(weighing=ticket,scale_offset=scale,limit=limit,timing=raw,eligible_ids=[ids[i] for i in allowed],
                  reviewed=reviewed,opened_sources=opened,max_checks=cap,capture_costs=tariff,armed_sources=armed,
                  max_captures=marks,plan_budget=20000,policy_budget=800000)
        ceiling=len(allowed) if cap is None else min(cap,len(allowed))
        oracle=Oracle(ids,worlds,limit,models,tariff["sources"],tick)
        opt={}
        for rule in RULES:
            plan=plan_outlet_checks(truth,events,Config(),capture_rule=rule,**args)
            prior=oracle.probes;value=None;points=[]
            if worlds:
                for depth in range(ceiling+1):
                    probes=oracle.probes
                    value=oracle.optimum(allowed,opened,armed,depth,marks,rule)
                    if value is not None and (not points or value<points[-1][1]):points.append((depth,value))
                    check_rows.append(dict(case=case,rule=rule,max_checks=depth,max_captures=marks,minimum_s=None if value is None else str(value),probes=oracle.probes-probes))
                assert [(q["worst_case_checks"],F(q["worst_case_s"])) for q in plan["time_frontier"] or []]==points,(case,rule,points)
                if value is not None:
                    assert F(plan["minimum_worst_case_s"])==value
                    physical_witness(plan,models,tariff)
                else:assert plan["status"] in ("no_plan_within_review_caps","no_plan_within_check_cap","unresolvable_by_outlet_checks")
            else:assert plan["status"]=="infeasible"
            opt[rule]=value
            policy_rows.append(dict(case=case,rule=rule,max_checks=cap,max_captures=marks,status=plan["status"],
                                    optimum_s=None if value is None else str(value),queries=oracle.probes-prior))
        assert opt["adaptive"]==opt["never"] or (opt["adaptive"] is not None and opt["never"] is not None and opt["adaptive"]<opt["never"])
        if opt["always"] is not None:assert opt["adaptive"]<=opt["always"]
        cases.append(dict(case=case,family=None,material_decision=plan["status"],sources=len(sources),equipped=len(tariff["sources"]),
                          tariff=json.dumps(tariff["sources"],sort_keys=True),armed=json.dumps(list(armed)),max_captures=marks,
                          never_s=None if opt["never"] is None else str(opt["never"]),always_s=None if opt["always"] is None else str(opt["always"]),
                          adaptive_s=None if opt["adaptive"] is None else str(opt["adaptive"])))
        oracle.close()
        return {}
    old=benchmarks(verify)
    for rec,original in zip(cases,old):rec["family"]=original["family"]
    truth,events,ticket,worlds=six_pieces()
    for profile,cost,tick in ((read_json(SCENE/"session_scenarios.json"),read_cost("capture_local"),F(1)),
                              (read_json(SCENE/"session_scenarios.json"),read_cost("capture_setup"),F(1,4)),
                              (regenerate_branch(),read_cost("capture_branch_costs"),F(1,2))):
        for marks,armed in ((None,()),(1,()),(1,tuple(cost["sources"])),(0,())):
            verify(truth,events,ticket,None,worlds,F(3,5),profile,range(4),(),None,tick,tariff=cost,armed=armed,marks=marks)
            cases[-1]["family"]="worked_branch" if "station3" in cost["sources"] else "worked_local"
    return cases,policy_rows,check_rows


def complete_paths():
    truth,events,ticket,worlds=six_pieces();ids=[o.id for o in truth];raw=read_json(SCENE/"session_scenarios.json")
    costs=read_cost("capture_local");data=[]
    for rule in RULES:
        p=plan_outlet_checks(truth,events,Config(),weighing=ticket,limit="3/5",timing=raw,capture_costs=costs,capture_rule=rule)
        nodes=p["observed_policy"]["nodes"]
        for j,(route,share) in enumerate(worlds,1):
            for name,model in raw["scenarios"].items():
                counter=dict(paths=0,steps=0,peak_s=0,peak_captures=0)
                def walk(node,opened,rows,t,m):
                    if node["kind"]=="conclusion":
                        ans,_=audit_inspection_log(p,rows)
                        assert ans["status"]=="finished" and ans["conclusion"]==("at_or_below_limit" if share[0]<=F(3,5) else "above_limit")
                        assert ans["active_s"]==str(t) and name in ans["compatible_scenarios"] and ans["captures"]==m
                        counter["paths"]+=1;counter["steps"]+=len(rows)
                        counter["peak_s"]=max(counter["peak_s"],t);counter["peak_captures"]=max(counter["peak_captures"],m)
                        return
                    oid=node["object_id"];out=OUTLETS[route[ids.index(oid)]];sid=model["checks"][oid]["source_id"]
                    mark=node["timing_observation"]=="components"
                    for u,v,record in product(range(1+(0 if sid in opened else model["open_s"][sid])),
                                range(1+model["checks"][oid][out+"_s"]),range(2 if mark else 1)):
                        row=dict(run_id=p["run_id"],object_id=oid,outlet=out,capture_mode=node["timing_observation"],
                                 work_start_s=str(t),start_s=str(t),end_s=str(t+u+v),work_end_s=str(t+u+v+record))
                        if mark:row["ready_s"]=str(t+u)
                        nn=[]
                        for n in node["compatible_scenarios"]:
                            mod=raw["scenarios"][n];mx=0 if sid in opened else mod["open_s"][sid];my=mod["checks"][oid][out+"_s"]
                            fit=(u<=mx and v<=my) if mark else any(x+y==u+v for x in range(mx+1) for y in range(my+1))
                            if fit:nn.append(n)
                        edge=next(q for q in node["transitions"] if q["outlet"]==out and q["compatible_scenarios"]==nn)
                        walk(nodes[edge["next_node"]-1],opened|{sid},rows+[row],t+u+v+record,m+int(mark))
                walk(nodes[0],set(),[],0,0)
                data.append(dict(rule=rule,route=j,condition=name,**counter))
        subset=[r for r in data if r["rule"]==rule]
        assert max(q["peak_s"] for q in subset)==F(p["minimum_worst_case_s"])
        assert max(q["peak_captures"] for q in subset)==nodes[0]["max_remaining_captures"]
    return data


def check_restarts():
    truth,events,ticket,worlds=six_pieces();ids=[o.id for o in truth];raw=read_json(SCENE/"session_scenarios.json")
    terms=read_cost("capture_local");terms["sources"]["local"]["setup_s"]="1"
    data=[]
    for oid,out,hot,u_v,mode,missing,over in product(("B","C"),OUTLETS,(False,True),((1,3),(2,2),(2,3),(4,3)),
                                            ("total","components"),(False,True),(False,True)):
        if mode=="total" and missing:continue
        u,v=u_v;mark=mode=="components";setup=1 if mark and not hot else 0;record=int(mark)+int(over)
        begin=2;start=begin+setup;end=start+u+v
        row=dict(run_id=truth[0].run_id,object_id=oid,outlet=out,capture_mode=mode,work_start_s=str(begin),
                 start_s=str(start),end_s=str(end),work_end_s=str(end+record))
        if mark and not missing:row["ready_s"]=str(start+u)
        visible=mark and not missing;models={}
        for n,p in raw["scenarios"].items():
            phys={(a,b) for a in range(p["open_s"]["local"]+1) for b in range(p["checks"][oid][out+"_s"]+1)}
            if ((u,v) in phys if visible else any(a+b==u+v for a,b in phys)):models[n]=p
        s=resume_outlet_checks(truth,events,Config(),limit="3/5",weighing=ticket,timing=raw,capture_costs=terms,history=[row],
                               armed_sources=["local"] if hot else (),max_checks=3,max_captures=1,time_limit_s=12)
        session=s["capture_session"];spent=setup+u+v+record
        assert session["active_s"]==str(spent) and session["waiting_s"]==str(begin) and session["captures_left"]==1-int(mark)
        assert session["compatible_scenarios"]==sorted(models) and bool(session["first_overhead_overrun"])==over
        want=None
        if models:
            reduced=[(r,b) for r,b in worlds if OUTLETS[r[ids.index(oid)]]==out]
            o=Oracle(ids,reduced,F(3,5),models,terms["sources"],F(1))
            best=o.optimum([i for i in range(4) if ids[i]!=oid],{"local"},{"local"} if hot or mark else set(),2,1-int(mark),"adaptive")
            o.close()
            if best is not None:want=str(spent+best)
            assert session["projected_finish_active_s"]==want
        else:assert session["confirmed_outlets"]=={oid:out} and (session["conclusion"] or session["projected_finish_active_s"] is None)
        data.append(dict(object_id=oid,outlet=out,armed=hot,physical_open_s=u,physical_read_s=v,mode=mode,
                         lost_ready=missing,overrun=over,survivors=len(models),forecast_s=session["projected_finish_active_s"]))
    return data


def run(out):
    cases,policies,depths=verify_cases();pairs,sweep=cost_grid();paths=complete_paths();restart=check_restarts()
    for name,rows in (("cases",cases),("policy_results",policies),("deadline_checks",depths),("symbolic_frontier",pairs),
                      ("cost_sweep",sweep),("complete_paths",paths),("restarts",restart)):
        write_csv(out/(name+".csv"),list(rows[0]),rows)
    feasible=[r for r in cases if r["material_decision"]=="plan_found"]
    summary=dict(settings=len(cases),rules_checked=len(policies),depth_checks=len(depths),deadline_queries=sum(r["probes"] for r in depths),
                 witness_replays=sum(r["optimum_s"] is not None for r in policies),price_settings=len(sweep),symbolic_pairs=len(pairs),
                 nontrivial_cases=len(feasible),strict_vs_never=sum(F(r["adaptive_s"])<F(r["never_s"]) for r in feasible),
                 all_three_feasible=sum(r["always_s"] is not None for r in feasible),
                 strict_vs_both=sum(r["always_s"] is not None and F(r["adaptive_s"])<min(F(r["always_s"]),F(r["never_s"])) for r in feasible),
                 physical_paths=sum(r["paths"] for r in paths),physical_steps=sum(r["steps"] for r in paths),restarts=len(restart),
                 restarts_outside=sum(r["survivors"]==0 for r in restart),restarts_overrun=sum(r["overrun"] for r in restart),
                 by_family=dict(Counter(r["family"] for r in cases)),material_status=dict(Counter(r["material_decision"] for r in cases)))
    write_json(out/"summary.json",summary)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument("output",type=Path)
    with new_output(parser.parse_args().output) as directory:run(directory)

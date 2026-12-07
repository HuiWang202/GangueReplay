"""Verify source-specific timestamps against explicit latent-duration pairs and held-out material routes."""
import argparse
import json
from collections import Counter, defaultdict
from fractions import Fraction as F
from itertools import combinations, product
from pathlib import Path
from random import Random

from ganguereplay import Config, audit_inspection_log, compare_ready_sources, plan_outlet_checks, resume_outlet_checks
from ganguereplay.files import new_output, read_json, write_csv, write_json
from inspection_study import OUTLETS
from observed_time_study import GridOracle, benchmarks, six_pieces

EX = Path(__file__).resolve().parent
SCENE = EX/"inspection_adaptive"


class VisibilityOracle(GridOracle):
    """Group physical opening/read measurements by the timestamps the operator can see."""
    def __init__(self, ready, *args):
        self.ready = frozenset(ready)
        super().__init__(*args)

    def _observations(self, oid, already_open, names, bit):
        sid = self.sources[oid]
        classes = defaultdict(set)
        for name in names:
            opening_max = 0 if already_open else self.start[name][sid]
            read_max = self.read[name][oid][bit]
            for u,v in product(range(opening_max+1), range(read_max+1)):
                visible = (u,v) if sid in self.ready else (u+v,0)
                classes[visible].add(name)
        return sorted(((u,v,tuple(sorted(names))) for (u,v),names in classes.items()),
                      key=lambda item:item[0]+item[1],reverse=True)

    def close(self):
        self._fits.cache_clear()
        self.labels.cache_clear()
        self.observations.cache_clear()


def layouts(sources):
    return [combo for size in range(len(sources)+1) for combo in combinations(sorted(sources),size)]


def contrast_profiles():
    """Regenerate the two deliberately selected examples from their original candidate indices."""
    rng = Random(1807)
    chosen = {28:"logging_total_informative", 1172:"logging_either_source"}
    for index in range(max(chosen)+1):
        source = {oid:rng.choice(("local","archive")) for oid in "ABCD"}
        if len(set(source.values())) < 2:
            continue
        models = {}
        for k in range(2 + (index % 4 == 0)):
            checks = {oid:dict(source_id=sid, product_s=rng.randint(1,8), reject_s=rng.randint(1,8))
                      for oid,sid in source.items()}
            models["mode_"+str(k+1)] = dict(open_s={sid:rng.randint(1,9) for sid in ("local","archive")},checks=checks)
        if index in chosen:
            name = chosen[index]
            data = read_json(SCENE/(name+".json"))
            assert models == data["scenarios"], (name,index)
            yield name,data


def check_witness(plan, models, initially_open, ready):
    witness=plan["observed_policy"]["worst_case_witness"]
    physical=witness["one_feasible_realization"];actual=models[physical["scenario"]];opened=set(initially_open)
    clock=F(0);log=[]
    assert len(witness["steps"])==len(physical["steps"])
    for visible,hidden in zip(witness["steps"],physical["steps"]):
        oid=visible["object_id"];out=visible["outlet"];entry=actual["checks"][oid];sid=entry["source_id"]
        assert [oid,out]==[hidden["object_id"],hidden["outlet"]]
        u,v=map(F,(hidden["opening_s"],hidden["reading_s"]))
        assert 0<=u<=(0 if sid in opened else F(actual["open_s"][sid])) and 0<=v<=F(entry[out+"_s"])
        row=dict(run_id=plan["run_id"],object_id=oid,outlet=out,start_s=str(clock),end_s=str(clock+u+v))
        if sid in ready:
            assert (u,v)==(F(visible["opening_s"]),F(visible["reading_s"]))
            row["ready_s"]=str(clock+u)
        else:
            assert set(visible)=={"object_id","outlet","active_s"} and u+v==F(visible["active_s"])
        clock+=u+v;opened.add(sid);log.append(row)
    ex,_=audit_inspection_log(plan,log)
    assert ex["status"]=="finished" and F(ex["matched_work_s"])==clock==F(plan["minimum_worst_case_s"])
    assert ex["compatible_scenarios"]==witness["compatible_scenarios"] and ex["conclusion"]==witness["conclusion"]


def run(out):
    settings=[]; rows=[]; depths=[]
    def verify(truth,events,ticket,scale,worlds,limit,raw,allowed,opened,cap,tick,reviewed=()):
        case=len(settings)+1;ids=[o.id for o in truth];models=raw["scenarios"]
        worlds=[(r,v) for r,v in worlds if all(OUTLETS[r[ids.index(oid)]]==side for oid,side in reviewed)]
        sources=sorted({r["source_id"] for r in next(iter(models.values()))["checks"].values()})
        masks=layouts(sources); costs={}
        args=dict(weighing=ticket,scale_offset=scale,limit=limit,timing=raw,eligible_ids=[ids[j] for j in allowed],
                  reviewed=reviewed,opened_sources=opened,max_checks=cap,plan_budget=20000,policy_budget=800000)
        checks=min(len(allowed),cap) if cap is not None else len(allowed)
        for mask in masks:
            plan=plan_outlet_checks(truth,events,Config(),ready_sources=mask,**args)
            snapshot=dict(case=case,ready_sources=json.dumps(mask),status=plan["status"],
                          checks_tested=0,deadline_queries=0,minimum_s=None,first_id=None,known_s=None,outlets_s=None)
            if worlds:
                oracle=VisibilityOracle(mask,ids,worlds,limit,models,tick,opened)
                frontier=[];best_cost=None
                for d in range(checks+1):
                    older=oracle.probes
                    best_cost=oracle.optimum(allowed,d)
                    depths.append(dict(case=case,ready_sources=json.dumps(mask),max_checks=d,
                                       optimum_s=None if best_cost is None else str(best_cost),probes=oracle.probes-older))
                    if best_cost is not None and (not frontier or best_cost<frontier[-1][1]):frontier.append((d,best_cost))
                actual=[(r["worst_case_checks"],F(r["worst_case_s"])) for r in (plan["time_frontier"] or [])]
                assert actual==frontier,(case,mask,actual,frontier)
                snapshot.update(checks_tested=checks+1,deadline_queries=oracle.probes)
                if best_cost is not None:
                    comp=plan["information_comparison"]
                    assert best_cost==F(comp["observed_times_worst_s"])==F(plan["minimum_worst_case_s"])
                    assert F(comp["advance_information_lower_bound_s"])<=best_cost<=F(comp["outlet_only_worst_s"])
                    snapshot.update(minimum_s=str(best_cost),first_id=comp["observed_times_first_id"],
                                    known_s=comp["advance_information_lower_bound_s"],outlets_s=comp["outlet_only_worst_s"])
                    costs[mask]=best_cost
                    check_witness(plan,models,opened,mask)
                else:
                    assert plan["status"] in ("unresolvable_by_outlet_checks","no_plan_within_check_cap")
                oracle.close()
            else:
                assert plan["status"]=="infeasible"
            rows.append(snapshot)
        record=dict(case=case,source_count=len(sources),layouts=len(masks),status=plan["status"],routes=len(worlds),tick_s=str(tick),
                    totals_s=None,full_s=None,outlets_s=None,deadline_s=None,minimum_sources=None)
        if costs:
            assert len(costs)==len(masks)
            assert all(costs[a]>=costs[b] for a in masks for b in masks if set(a)<=set(b))
            best=costs[masks[-1]];deadline=best
            expected=[list(m) for m in masks if costs[m]<=deadline]
            fewest=min(map(len,expected))
            design=compare_ready_sources(truth,events,Config(),time_limit_s=deadline,**args)
            assert design["minimum_ready_sources"]==fewest and design["minimum_layouts_complete"]
            assert design["best_verified_layouts"]==[m for m in expected if len(m)==fewest]
            record.update(totals_s=str(costs[()]),full_s=str(best),outlets_s=comp["outlet_only_worst_s"],
                          deadline_s=str(deadline),minimum_sources=fewest)
        settings.append(record)
        return {}
    old=benchmarks(verify)
    for i,v in enumerate(old):
        settings[i]["family"]=v["family"]
    truth,events,ticket,worlds=six_pieces()
    for name,profile in contrast_profiles():
        verify(truth,events,ticket,None,worlds,F(3,5),profile,range(4),(),None,F(1))
        settings[-1]["family"]=name
    # Split the original local clip into two independent sources; opening a newly used clip is charged again.
    base=read_json(SCENE/"session_scenarios.json")
    for separate in ("B","C","D","BC","BD","CD"):
        raw=json.loads(json.dumps(base))
        for model in raw["scenarios"].values():
            model["open_s"]["camera2"]=model["open_s"]["local"]
            for oid in separate:model["checks"][oid]["source_id"]="camera2"
        verify(truth,events,ticket,None,worlds,F(3,5),raw,range(4),(),None,F(1))
        settings[-1]["family"]="three_sources"
    traces=physical_walks(); resumes=resumption_trials()
    for filename,data in (("settings",settings),("layouts",rows),("depth_deadlines",depths),("physical_paths",traces),("missing_events",resumes)):
        write_csv(out/(filename+".csv"),list(data[0]),data)
    informative=[s for s in settings if s["full_s"] is not None and s["status"]=="plan_found"]
    report=dict(settings=len(settings),layouts=len(rows),depth_checks=len(depths),deadline_queries=sum(r["deadline_queries"] for r in rows),
                status_counts=dict(sorted(Counter(s["status"] for s in settings).items())),
                witness_replays=sum(r["minimum_s"] is not None for r in rows),nontrivial_settings=len(informative),
                splits_improve=sum(F(s["full_s"])<F(s["totals_s"]) for s in informative),
                totals_improve_on_outlets=sum(F(s["totals_s"])<F(s["outlets_s"]) for s in informative),
                placements_checked=sum(s["minimum_sources"] is not None for s in settings),
                physical_paths=sum(row["paths"] for row in traces),physical_steps=sum(row["steps"] for row in traces),
                resumption_trials=len(resumes),shared_layouts=Counter(s["family"] for s in settings))
    write_json(out/"summary.json",report)


def physical_walks():
    truth,events,ticket,worlds=six_pieces(); raw=read_json(SCENE/"session_scenarios.json")
    ids=[o.id for o in truth];models=raw["scenarios"];data=[]
    for mask in layouts(["local","archive"]):
        plan=plan_outlet_checks(truth,events,Config(),weighing=ticket,limit="3/5",timing=raw,ready_sources=mask)
        policy=plan["observed_policy"];worst=F(plan["minimum_worst_case_s"])
        for i,(route,bounds) in enumerate(worlds):
            for name,model in models.items():
                tally=dict(paths=0,steps=0,peak_s=0)
                def walk(node,opened,hist,t):
                    if node["kind"]=="conclusion":
                        a,_=audit_inspection_log(plan,hist)
                        assert a["conclusion"]==("at_or_below_limit" if bounds[0]<=F(3,5) else "above_limit")
                        assert a["matched_work_s"]==str(t) and t<=worst and name in a["compatible_scenarios"]
                        tally["paths"]+=1;tally["steps"]+=len(hist);tally["peak_s"]=max(t,tally["peak_s"])
                        return
                    oid=node["object_id"];outlet=OUTLETS[route[ids.index(oid)]]
                    check=model["checks"][oid];sid=check["source_id"]
                    for u,v in product(range(1+(0 if sid in opened else model["open_s"][sid])),range(check[outlet+"_s"]+1)):
                        row=dict(run_id=plan["run_id"],object_id=oid,outlet=outlet,start_s=str(t),end_s=str(t+u+v))
                        if sid in mask:row["ready_s"]=str(t+u)
                        history=hist+[row];audit,_=audit_inspection_log(plan,history)
                        assert name in audit["compatible_scenarios"] and audit["status"] in ("finished","prefix")
                        walk(policy["nodes"][audit["next_node"]-1],opened|{sid},history,t+u+v)
                walk(policy["nodes"][0],set(),[],0)
                data.append(dict(ready_sources=json.dumps(mask),route=i+1,regime=name,**tally))
        assert max(row["peak_s"] for row in data if row["ready_sources"]==json.dumps(mask))==worst
    return data


def resumption_trials():
    truth,events,ticket,worlds=six_pieces();ids=[q.id for q in truth]
    raw=read_json(SCENE/"session_scenarios.json");models=raw["scenarios"];rows=[]
    for mask in layouts(["local","archive"]):
        for oid,outlet,(u,v),flag in product("ABCD",OUTLETS,((1,2),(1,3),(2,2),(2,3),(3,4)),(False,True)):
            sid=next(iter(models.values()))["checks"][oid]["source_id"]
            row=dict(run_id=truth[0].run_id,object_id=oid,outlet=outlet,start_s="1",end_s=str(1+u+v))
            if flag:row["ready_s"]=str(1+u)
            split=sid in mask and flag; compatible={}
            for name,model in models.items():
                actual={(x,y) for x in range(1+model["open_s"][sid]) for y in range(1+model["checks"][oid][outlet+"_s"])}
                agrees=(u,v) in actual if split else any(x+y==u+v for x,y in actual)
                if agrees:compatible[name]=model
            ans=resume_outlet_checks(truth,events,Config(),history=[row],timing=raw,weighing=ticket,limit="3/5",
                                     time_limit_s=11,max_checks=3,ready_sources=mask)
            sess=ans["session"];assert sess["compatible_scenarios"]==sorted(compatible)
            assert sess["spent_active_s"]==str(u+v) and sess["checks_left"]==2 and sess["spent_wait_s"]=="1"
            expected=None
            if compatible:
                reduced=[(r,b) for r,b in worlds if OUTLETS[r[ids.index(oid)]]==outlet]
                independent=VisibilityOracle(mask,ids,reduced,F(3,5),compatible,F(1),{sid})
                expected=independent.optimum([i for i in range(4) if ids[i]!=oid],2)
                independent.close()
                assert sess["remaining_work_bound_s"]==(None if expected is None else str(expected))
            else:
                assert sess["confirmed_outlets"]=={oid:outlet} and (sess["conclusion"] or sess["projected_finish_active_s"] is None)
            rows.append(dict(ready_sources=json.dumps(mask),object_id=oid,outlet=outlet,physical_open_s=u,physical_read_s=v,
                             supplied_ready=flag,used_components=split,compatible=len(compatible),remaining_s=sess["remaining_work_bound_s"]))
    return rows


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument("output",type=Path)
    with new_output(parser.parse_args().output) as folder:run(folder)

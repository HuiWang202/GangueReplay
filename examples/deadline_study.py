"""Independent enumeration of partial review trees and wall-clock deadline checks."""
import argparse
from collections import Counter
from fractions import Fraction as F
from functools import lru_cache
from itertools import product
from pathlib import Path

from ganguereplay import Config, plan_deadline_checks
from ganguereplay.files import new_output, read_json, write_csv, write_json
from inspection_study import OUTLETS, possible
from observed_time_study import benchmarks, six_pieces

EX = Path(__file__).resolve().parent
SCENE = EX / 'inspection_adaptive'


def profiles(raw):
    return raw.get('scenarios', {'fixed':raw})


def path_finishes(history, models, opened, wait, now=0):
    """Price an actual ordered list of checks separately in each persistent condition."""
    at = {}
    for name, model in models.items():
        elapsed = F(now)
        live = set(opened)
        for oid, out in history:
            check = model['checks'][oid]
            sid = check['source_id']
            if sid not in live:
                elapsed += F(model['open_s'][sid])
            elapsed += wait + F(check[out+'_s'])
            live.add(sid)
        at[name] = elapsed
    return at


def policy_distribution(ids, worlds, limit, models, allowed, opened, cap, wait):
    """Count every informative binary inspection tree, allowing a stop at each unresolved node.

    The key is (certified routing count, latest elapsed time). Combining two
    histograms counts different trees without storing their full descriptions.
    No deadline or production planner is used in generating these counts.
    """
    listed = next(iter(models.values()))['checks']
    @lru_cache(None)
    def enumerate_from(group, facts):
        finish = max(path_finishes(facts,models,opened,wait).values())
        labels,_ = possible(worlds,group,limit)
        if len(labels)==1:
            return {(len(group),finish):1}
        histogram = Counter({(0,finish):1})
        if cap is not None and len(facts)>=cap:
            return histogram
        for j in allowed:
            oid=ids[j]
            if oid not in listed:
                continue
            groups = [tuple(k for k in group if worlds[k][0][j]==bit) for bit in (0,1)]
            if not all(groups):
                continue
            children = [enumerate_from(g,tuple(sorted((*facts,(oid,out))))) for g,out in zip(groups,OUTLETS)]
            for ((a,ta),ca),((b,tb),cb) in product(children[0].items(),children[1].items()):
                histogram[(a+b,max(ta,tb))] += ca*cb
        return histogram
    output = enumerate_from(tuple(range(len(worlds))), ())
    enumerate_from.cache_clear()
    return output


def score_policy(plan, ids, worlds, limit, models, opened, wait, cutoff, *, verify=False):
    """Follow every material route, refusing a check unless either outlet always fits."""
    nodes={n['node']:n for n in plan['nodes']}
    scored=[]; terminal=Counter()
    for route,(assignment,_) in enumerate(worlds,1):
        current=nodes[1]; path=[]
        while current['kind']=='inspect':
            oid=current['object_id']
            forced=max(max(path_finishes(path+[(oid,out)],models,opened,wait).values()) for out in OUTLETS)
            if forced>cutoff:
                break
            out=OUTLETS[assignment[ids.index(oid)]]
            path.append((oid,out))
            current=nodes[current['branches'][out]]
        finish=max(path_finishes(path,models,opened,wait).values())
        assert finish<=cutoff
        group=tuple(k for k,(r,_) in enumerate(worlds) if all(OUTLETS[r[ids.index(i)]]==o for i,o in path))
        labels,bounds=possible(worlds,group,limit)
        classified=len(labels)==1
        if verify:
            assert current['kind']==('classify' if classified else 'defer')
            assert current['bounds']==bounds and set(current['possible_outcomes'])==labels
            assert current['feasible_assignments']==len(group)
            assert {k:F(v) for k,v in current['finish_by_s'].items()}==path_finishes(path,models,opened,wait)
        terminal[current['node']]+=1
        scored.append(dict(route=route,checked=' '.join(i+'='+o for i,o in path),decided=classified,
                           outcome=next(iter(labels)) if classified else None,finish_s=str(finish),node=current['node']))
    if verify:
        assert sum(r['decided'] for r in scored)==plan['certified_assignments']
        assert sum(terminal.values())==plan['assignments']
        assert all(n['feasible_assignments']==terminal[n['node']] for n in nodes.values() if n['kind']!='inspect')
    return scored


def comparison():
    truth,events,ticket,worlds=six_pieces()
    ids=[p.id for p in truth]
    curves=[]; route_rows=[]; spectrum=[]; table=[]
    for profile in ('inspection_times','session_scenarios','inspection_outcome_times','branch_scenarios'):
        raw=read_json(SCENE/(profile+'.json'))
        for wait in (F(0),F(1,2),F(1)):
            opts=dict(limit=F(3,5),weighing=ticket,timing=raw,wait_s=wait)
            models=profiles(raw)
            hist=policy_distribution(ids,worlds,F(3,5),models,range(4),(),None,wait)
            total=sum(hist.values())
            full=plan_deadline_checks(truth,events,Config(),deadline_s=max(s for _,s in hist),**opts)
            for (cov,finish),count in sorted(hist.items()):
                spectrum.append(dict(profile=profile,wait_s=str(wait),classified=cov,worst_elapsed_s=str(finish),tree_count=count))
            for k in range(37):
                cutoff=F(k,2)
                plan=plan_deadline_checks(truth,events,Config(),deadline_s=cutoff,**opts)
                best,neg=min(((-c,s) for c,s in hist if s<=cutoff))
                assert (-best,neg)==(plan['certified_assignments'],F(plan['worst_finish_elapsed_s'])) and plan['search_complete']
                own=score_policy(plan,ids,worlds,F(3,5),models,(),wait,cutoff,verify=True)
                base=score_policy(full,ids,worlds,F(3,5),models,(),wait,cutoff)
                old=sum(row['decided'] for row in base)
                curves.append(dict(profile=profile,wait_s=str(wait),deadline_s=str(cutoff),trees=total,
                                   covered=-best,deferred=len(worlds)+best,full_tree_cut_short=old,
                                   first_id=plan['nodes'][0]['object_id'],worst_finish_s=str(neg)))
                if profile=='inspection_times' and wait==0 and cutoff in (5,7,9):
                    route_rows += [dict(deadline_s=str(cutoff),**row) for row in own]
                    table.append(dict(deadline_s=str(cutoff),first_id=plan['nodes'][0]['object_id'],certified=-best,
                                      truncated_full_tree=old,assignments=len(worlds),trees=total))
    return curves,route_rows,spectrum,table


def benchmark_checks():
    settings=[];queries=[]
    def verify(truth,events,ticket,scale,worlds,limit,raw,allowed,opened,cap,tick,reviewed=()):
        case=len(settings)+1; ids=[x.id for x in truth]
        worlds=[(r,m) for r,m in worlds if all(OUTLETS[r[ids.index(i)]]==out for i,out in reviewed)]
        wait=tick*(case%3);models=profiles(raw)
        options=dict(limit=limit,weighing=ticket,scale_offset=scale,timing=raw,opened_sources=opened,
                     max_checks=cap,reviewed=reviewed,eligible_ids=[ids[i] for i in allowed],wait_s=wait,
                     plan_budget=20000,policy_budget=20000)
        hist=policy_distribution(ids,worlds,limit,models,allowed,opened,cap,wait) if worlds else {}
        # Probe every coverage transition and its immediate left neighbour on a
        # finer grid. Additional probes cover empty time, fractional slack and the final point.
        deadlines={F(0),tick/3}
        peak=-1
        for s in sorted({t for _,t in hist}):
            attained=max(c for c,t in hist if t==s)
            if attained>peak:
                peak=attained
                deadlines.update((s,max(0,s-tick/3),s+tick/3))
        if hist: deadlines.add(max(s for c,s in hist))
        for cutoff in sorted(deadlines):
            plan=plan_deadline_checks(truth,events,Config(),deadline_s=cutoff,**options)
            if not worlds:
                assert plan['status']=='infeasible'
                queries.append(dict(case=case,deadline_s=str(cutoff),classified=None,worst_finish_s=None,route_walks=0,partial=False))
                continue
            negative,finish=min((-c,s) for c,s in hist if s<=cutoff)
            assert plan['coverage_optimal'] and plan['coverage_upper_bound']==plan['certified_assignments']==-negative
            assert finish==F(plan['worst_finish_elapsed_s'])
            routes=score_policy(plan,ids,worlds,limit,models,opened,wait,cutoff,verify=True)
            queries.append(dict(case=case,deadline_s=str(cutoff),classified=-negative,worst_finish_s=str(finish),
                                route_walks=len(routes),partial=0<-negative<len(worlds)))
        settings.append(dict(case=case,family='',assignments=len(worlds),partial_trees=sum(hist.values()),
                             signatures=len(hist),wait_s=str(wait),checks_cap=cap,cutoffs=len(deadlines)))
        return {}
    tags=benchmarks(verify)
    for row,tag in zip(settings,tags):
        row['family']=tag['family']
    return settings,queries


def check_handover():
    truth,events,ticket,worlds=six_pieces(); ids=[x.id for x in truth]
    raw=read_json(SCENE/'session_scenarios.json');models=profiles(raw);records=[]
    for oid,out,total,waited,idle,outer in product('BCD',OUTLETS,(2,4,5,6),(0,1),(0,2),(False,True)):
        start=waited;end=start+total; wall=end+int(outer);now=wall+idle
        step=dict(run_id=truth[0].run_id,object_id=oid,outlet=out,start_s=str(start),end_s=str(end))
        if outer:step.update(work_start_s=str(start),work_end_s=str(wall),capture_mode='components',ready_s='')
        survivors={k:m for k,m in models.items() if F(m['open_s']['local'])+F(m['checks'][oid][out+'_s'])>=total}
        sub=[(r,ext) for r,ext in worlds if OUTLETS[r[ids.index(oid)]]==out]
        plan=plan_deadline_checks(truth,events,Config(),weighing=ticket,limit=F(3,5),timing=raw,
                                  deadline_s=11,wait_s=1,history=[step],as_of_s=now,max_checks=3)
        assert plan['assignments']==len(sub) and F(plan['history']['end_elapsed_s'])==wall
        assert set(plan['history']['compatible_scenarios'])==set(survivors) and plan['checks_left']==2
        if survivors:
            hist=policy_distribution(ids,sub,F(3,5),survivors,range(4),('local',),2,F(1))
            ways,finish=min((-c,s) for c,s in hist if s<=11-now)
            assert plan['certified_assignments']==-ways and F(plan['worst_finish_elapsed_s'])==finish+now
        else:
            labels,_=possible(sub,tuple(range(len(sub))),F(3,5))
            assert plan['certified_assignments']==(len(sub) if len(labels)==1 else 0)
            assert plan['coverage_optimal']==(len(labels)==1)
        records.append(dict(object_id=oid,outlet=out,footage_s=total,pre_wait_s=waited,post_wait_s=idle,
                            with_accounting=outer,elapsed_now_s=now,conditions=len(survivors),
                            certified=plan['certified_assignments'],routes=len(sub),status=plan['status']))
    return records


def run(out):
    curves,routes,spectrum,main=comparison()
    cases,queries=benchmark_checks()
    handover=check_handover()
    tables=dict(profiles=cases,deadlines=queries,curves=curves,worked_routes=routes,tree_spectrum=spectrum,
                handovers=handover,main=main)
    for name,rows in tables.items():
        write_csv(out/(name+'.csv'),tuple(rows[0]),rows)
    result=dict(settings=len(cases),deadline_queries=len(queries),route_walks=sum(q['route_walks'] for q in queries),
                partial_queries=sum(q['partial'] for q in queries),infeasible_settings=sum(c['assignments']==0 for c in cases),
                trees_across_settings=sum(c['partial_trees'] for c in cases),worked_partial_trees=main[0]['trees'],
                cost_deadline_comparisons=len(curves),strict_over_truncation=sum(c['covered']>c['full_tree_cut_short'] for c in curves),
                worked_route_rows=len(routes),handover_cases=len(handover),handover_outside=sum(not r['conditions'] for r in handover))
    write_json(out/'summary.json',result)
    print(result)

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output',type=Path)
    with new_output(parser.parse_args().output) as folder:
        run(folder)

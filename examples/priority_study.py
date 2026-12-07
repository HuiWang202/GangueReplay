"""Enumerate partial outlet checklists, then price outcomes and test time extensions."""
import argparse
import json
from collections import Counter
from fractions import Fraction as F
from functools import lru_cache
from itertools import combinations, product
from pathlib import Path

from ganguereplay import Config, Object, plan_deadline_checks
from ganguereplay.files import new_output, read_json, write_csv, write_json
from deadline_study import path_finishes, profiles, score_policy
from inspection_study import OUTLETS, possible
from observed_time_study import benchmarks, six_pieces

EX = Path(__file__).resolve().parent
SCENE = EX/'inspection_adaptive'
LABELS = ('above_limit','at_or_below_limit','empty_product')


def distribution(ids, worlds, limit, models, allowed, opened, cap, wait):
    """Each key counts trees with the same three classified totals and latest finish.

    Construct every admissible outlet partition without using priorities, a deadline,
    dominance rules, or the production mass or policy engines.
    """
    known_checks = next(iter(models.values()))['checks']
    @lru_cache(None)
    def build(group, facts):
        cost = max(path_finishes(facts,models,opened,wait).values())
        labels,_ = possible(worlds,group,limit)
        values = tuple(len(group) if labels=={label} else 0 for label in LABELS)
        hist = Counter({(values,cost):1})
        if len(labels)==1 or (cap is not None and len(facts)>=cap):
            return hist
        for j in allowed:
            oid=ids[j]
            if oid not in known_checks:
                continue
            split = [tuple(i for i in group if worlds[i][0][j]==bit) for bit in (0,1)]
            if not all(split):
                continue
            alternatives = [build(g,tuple(sorted((*facts,(oid,out))))) for g,out in zip(split,OUTLETS)]
            for ((av,ta),ca),((bv,tb),cb) in product(*(h.items() for h in alternatives)):
                hist[tuple(x+y for x,y in zip(av,bv)),max(ta,tb)] += ca*cb
        return hist
    result=build(tuple(range(len(worlds))),())
    build.cache_clear()
    return result


def meets(vec,floors):
    return all(a>=b for a,b in zip(vec,floors))


def prices(hist,cutoff):
    costs={}
    for (vec,t) in hist:
        if t<=cutoff and (vec not in costs or t<costs[vec]):
            costs[vec]=t
    return costs


def undominated(costs):
    return {v:t for v,t in costs.items() if not any(v!=w and meets(w,v) for w in costs)}


def tariff(run,weights=(1,1,1),floors=(0,0,0)):
    return dict(run_id=run,source='Synthetic sensitivity calculation',
                weights=dict(zip(LABELS,map(str,weights))),minimum_certified=dict(zip(LABELS,floors)))


def vec(record):
    return tuple(record['counts'][k] for k in LABELS)


def score(counts,weights):
    return sum(x*y for x,y in zip(counts,weights))


def optimum(costs,weights,floors):
    good=[(-score(v,weights),-sum(v),t) for v,t in costs.items() if meets(v,floors)]
    return min(good,default=None)


def contains(row,x):
    lo=F(row['above_weight_min']);hi=row['above_weight_max']
    return (x>lo or (x==lo and row['min_inclusive'])) and (hi is None or x<F(hi) or (x==F(hi) and row['max_inclusive']))


def verify_ranges(available,weights,floors,info,current):
    """Probe every line crossing, plus an interior point on each interval."""
    good={v:t for v,t in available.items() if meets(v,floors)}
    if not good:
        assert not info['above_weight_ranges']
        return 0
    roots={F(0)}
    for va,vb in combinations(good,2):
        if va[0]!=vb[0]:
            x=(score(vb[1:],weights[1:])-score(va[1:],weights[1:]))/(va[0]-vb[0])
            if x>=0:roots.add(F(x))
    for row in info['above_weight_ranges']:
        roots.add(F(row['above_weight_min']))
        if row['above_weight_max'] is not None:roots.add(F(row['above_weight_max']))
    grid=sorted(roots); probes=roots|{(a+b)/2 for a,b in zip(grid,grid[1:])}|{grid[-1]+1}
    count=0
    for x in sorted(probes):
        rows=[r for r in info['above_weight_ranges'] if contains(r,x)]
        if x==0 and not any(weights[1:]):
            assert not rows
            continue
        assert len(rows)==1,(x,rows)
        item=current[rows[0]['policy_id']];v=vec(item);w=(x,*weights[1:])
        assert (-score(v,w),-sum(v),F(item['latest_finish_s']))==optimum(available,w,floors)
        count+=1
    return count


def audit(plan,hist,deadline,horizon,weights,floors,ids,worlds,limit,models,opened,wait):
    info=plan['priority_review']
    costs=prices(hist,deadline);expected=optimum(costs,weights,floors)
    current={p['policy_id']:p for p in info['policies'] if p['at_requested_frontier']}
    actual={vec(p):F(p['latest_finish_s']) for p in current.values()}
    assert info['frontier_complete'] and actual==undominated(costs)
    if expected:
        chosen=current[info['selected_policy_id']];v=vec(chosen)
        assert plan['nodes']==chosen['nodes'] and info['score_optimal'] and info['requirements_status']=='met'
        assert (F(info['score']),plan['certified_assignments'],F(plan['worst_finish_elapsed_s']))==(-expected[0],-expected[1],expected[2])
        assert meets(v,floors) and score(v,weights)==F(info['score_upper_bound'])
    else:
        assert info['requirements_status']=='infeasible_at_deadline' and info['selected_policy_id'] is None
        assert not plan['nodes'] and plan['certified_assignments'] is None
    earliest=min((t for v,t in hist if t<=horizon and meets(v,floors)),default=None) if any(floors) else None
    assert info['earliest_witness_s']==(str(earliest) if earliest is not None else None)
    if earliest is not None:
        assert info['earliest_proven'] and F(info['extra_time_for_witness_s'])==max(0,earliest-deadline)
    walk_count=0
    for pol in info['policies']:
        t=F(pol['latest_finish_s']);assert t<=horizon
        assert pol['fits_requested_deadline']==(t<=deadline)
        assert pol['at_requested_frontier'] or pol['earliest_witness']
        if pol['earliest_witness']:
            assert t==earliest and meets(vec(pol),floors)
        view=dict(nodes=pol['nodes'],certified_assignments=pol['certified_assignments'],assignments=len(worlds))
        routes=score_policy(view,ids,worlds,limit,models,opened,wait,F(pol['evaluated_cutoff_s']),verify=True)
        counts=Counter(r['outcome'] for r in routes if r['decided'])
        assert vec(pol)==tuple(counts[k] for k in LABELS)
        assert F(pol['score'])==score(vec(pol),weights) and max(F(r['finish_s']) for r in routes)==t
        walk_count+=len(routes)
    ranges=verify_ranges(undominated(costs),weights,floors,info,current)
    return dict(status=info['requirements_status'],score=info['score'],vectors=len(current),witnesses=len(info['policies']),
                classified=plan['certified_assignments'],max_classifiable=max(map(sum,costs)),earliest_s=info['earliest_witness_s'],
                extension=(earliest is not None and earliest>deadline),sensitivity_probes=ranges,route_walks=walk_count)


def benchmark_checks():
    cases=[];queries=[]
    def verify(truth,events,ticket,scale,worlds,limit,raw,allowed,opened,cap,tick,reviewed=(),forced_family=''):
        cid=len(cases)+1;ids=[o.id for o in truth]
        worlds=[(r,m) for r,m in worlds if all(OUTLETS[r[ids.index(i)]]==out for i,out in reviewed)]
        wait=tick*((cid+1)%3);models=profiles(raw)
        opts=dict(limit=limit,weighing=ticket,scale_offset=scale,timing=raw,eligible_ids=[ids[i] for i in allowed],
                  reviewed=reviewed,opened_sources=opened,wait_s=wait,max_checks=cap,plan_budget=20000,
                  policy_budget=40000,frontier_budget=300000)
        hist=distribution(ids,worlds,limit,models,allowed,opened,cap,wait) if worlds else {}
        times=sorted({t for v,t in hist})
        # Probe actual changes of the coverage frontier and a point immediately below each.
        deadlines={F(0),tick/2}
        last=None
        for t in times:
            at=set(undominated(prices(hist,t)))
            if at!=last:
                deadlines.update((t,max(0,t-tick/4)))
            last=at
        if times:deadlines.add(times[-1])
        for index,d in enumerate(sorted(deadlines)):
            horizon=max(d,times[-1] if times else d) if index%2==0 else d+2*tick
            rules=[((F(1),F(1),F(1)),(0,0,0)),
                   (((F(4),F(1),F(1)),(F(1,3),F(2),F(1,2)),(F(1),F(0),F(0)))[(cid+index)%3],
                    ((1,0,0),(1,1,0),(0,0,1),(0,0,0))[(cid+2*index)%4])]
            for weights,floors in rules:
                plan=plan_deadline_checks(truth,events,Config(),deadline_s=d,search_until_s=horizon,
                                         priorities=tariff(truth[0].run_id,weights,floors),**opts)
                if worlds:
                    stats=audit(plan,hist,d,horizon,weights,floors,ids,worlds,limit,models,opened,wait)
                else:
                    assert plan['status']=='infeasible' and plan['assignments'] is None
                    stats=dict(status='material_infeasible',score=None,vectors=0,witnesses=0,classified=None,
                               max_classifiable=None,earliest_s=None,extension=False,sensitivity_probes=0,route_walks=0)
                queries.append(dict(case=cid,deadline_s=str(d),horizon_s=str(horizon),weights=json.dumps(list(map(str,weights)),separators=(',',':')),
                                    over_min=floors[0],within_min=floors[1],empty_min=floors[2],**stats))
        cases.append(dict(case=cid,family=forced_family,assignments=len(worlds),partial_trees=sum(hist.values()),
                          class_time_signatures=len(hist),wait_s=str(wait),deadline_settings=len(deadlines)))
        return {}
    tags=benchmarks(verify)
    for c,t in zip(cases,tags):c['family']=t['family']
    # The empty bin is a third decision, including cases with no mass in the product bin.
    for i in range(12):
        n=2+i%3
        truth=[Object(str(k),'gangue' if k%2==0 else 'coal',0,0,'three',k+1) for k in range(n)]
        worlds=[]
        for assignment in product((0,1),repeat=n):
            masses=[k+1 for k,out in enumerate(assignment) if out==0]
            target=sum(k+1 for k,out in enumerate(assignment) if k%2==0 and out==0)
            share=F(target,sum(masses)) if masses else None
            worlds.append((assignment,(share,)))
        raw=dict(run_id='three',source='constructed two-bin trial',open_s={'local':i%2},
                 checks={str(k):dict(source_id='local',product_s=1+(i+k)%3,reject_s=1+(i+2*k)%4) for k in range(n)})
        verify(truth,[],None,None,worlds,F(1,2),raw,range(n),(),None,F(1,2),forced_family='empty_product')
    return cases,queries


def worked():
    truth,events,ticket,worlds=six_pieces()
    ids=[o.id for o in truth];raw=read_json(SCENE/'branch_scenarios.json')
    models=profiles(raw)
    base=dict(limit=F(3,5),weighing=ticket,timing=raw)
    spectrum=[];front=[];prices_grid=[];quotas=[];budgets=[];routes=[]
    for opened in ((),('archive',)):
        name='cold' if not opened else 'archive_open'
        hist=distribution(ids,worlds,F(3,5),models,range(4),opened,None,F(0))
        assert sum(hist.values())==335
        for (v,t),n in sorted(hist.items()):
            spectrum.append(dict(initial=name,above=v[0],within=v[1],empty=v[2],latest_s=str(t),trees=n))
        for d in map(F,range(11)):
            costs=prices(hist,d)
            for v,t in sorted(undominated(costs).items()):
                front.append(dict(initial=name,deadline_s=str(d),above=v[0],within=v[1],empty=v[2],earliest_s=str(t)))
        if opened:continue
        for r in (F(0),F(1,2),F(1),F(2),F(2999999,1000000),F(3),F(3000001,1000000),F(4),F(10)):
            w=(r,F(1),F(1));floors=(0,0,0)
            q=plan_deadline_checks(truth,events,Config(),deadline_s=6,priorities=tariff(truth[0].run_id,w),**base)
            audit(q,hist,6,6,w,floors,ids,worlds,F(3,5),models,(),0)
            info=q['priority_review'];pol=next(p for p in info['policies'] if p['selected_at_deadline'])
            assert pol['first_object_id']==('D' if r<=3 else 'A')
            prices_grid.append(dict(above_weight=str(r),within_weight='1',first_id=pol['first_object_id'],above=vec(pol)[0],
                                within=vec(pol)[1],total=pol['certified_assignments'],score=pol['score']))
            if r in (1,4):
                view=dict(nodes=pol['nodes'],assignments=len(worlds),certified_assignments=pol['certified_assignments'])
                routes.extend(dict(above_weight=str(r),**row) for row in score_policy(view,ids,worlds,F(3,5),models,(),0,6,verify=True))
        for floors in product(range(6),range(6),(0,)):
            w=(F(4),F(1),F(1))
            q=plan_deadline_checks(truth,events,Config(),deadline_s=6,search_until_s=12,
                                   priorities=tariff(truth[0].run_id,w,floors),**base)
            data=audit(q,hist,6,12,w,floors,ids,worlds,F(3,5),models,(),0)
            quotas.append(dict(minimum_above=floors[0],minimum_within=floors[1],status=data['status'],earliest_s=data['earliest_s'],
                              extra_s=q['priority_review']['extra_time_for_witness_s']))
        for cap in list(range(17))+[24,32,48,64,96,128]:
            for resource in ('frontier_budget','policy_budget','plan_budget'):
                w=(F(4),F(1),F(1));floors=(3,1,0)
                q=plan_deadline_checks(truth,events,Config(),deadline_s=6,search_until_s=10,priorities=tariff(truth[0].run_id,w,floors),
                                       **base,**{resource:cap})
                info=q['priority_review']
                assert not q['nodes'] and not info['selected_policy_id']
                if info['frontier_complete']:assert info['requirements_status']=='infeasible_at_deadline' and info['earliest_witness_s']=='9'
                else:assert info['requirements_status'] in ('undetermined','not_evaluated') and not info['earliest_proven']
                for p in info['policies']:
                    view=dict(nodes=p['nodes'],assignments=len(worlds),certified_assignments=p['certified_assignments'])
                    score_policy(view,ids,worlds,F(3,5),models,(),0,F(p['evaluated_cutoff_s']),verify=True)
                budgets.append(dict(resource=resource,budget=cap,status=q['status'],requirements=info['requirements_status'],
                                    earliest_witness_s=info['earliest_witness_s'],earliest_proven=info['earliest_proven']))
    return spectrum,front,prices_grid,quotas,budgets,routes


def handovers():
    truth,events,ticket,worlds=six_pieces();ids=[o.id for o in truth]
    raw=read_json(SCENE/'session_scenarios.json');models=profiles(raw)
    output=[]
    for oid,out,t,gap,idle,paid in product('BCD',OUTLETS,(2,4,5,6),(0,1),(0,2),(False,True)):
        end=gap+t;now=end+int(paid)+idle
        row=dict(run_id=truth[0].run_id,object_id=oid,outlet=out,start_s=gap,end_s=end)
        if paid:row.update(capture_mode='components',ready_s='',work_start_s=gap,work_end_s=end+1)
        live={k:m for k,m in models.items() if F(m['open_s']['local'])+F(m['checks'][oid][out+'_s'])>=t}
        m_world=[(r,v) for r,v in worlds if OUTLETS[r[ids.index(oid)]]==out]
        floors=(1,1,0);w=(F(4),F(1),F(1))
        q=plan_deadline_checks(truth,events,Config(),limit='3/5',weighing=ticket,timing=raw,deadline_s=11,
                               wait_s=1,max_checks=3,history=[row],as_of_s=now,search_until_s=15,
                               priorities=tariff(truth[0].run_id,w,floors))
        info=q['priority_review']
        assert q['assignments']==len(m_world)
        if live:
            h=distribution(ids,m_world,F(3,5),live,range(4),('local',),2,1)
            hist={(v,ts+now):n for (v,ts),n in h.items()}
            expected=optimum(prices(hist,11),w,floors)
            earliest=min((ts for v,ts in hist if ts<=15 and meets(v,floors)),default=None)
            assert info['score']==(str(-expected[0]) if expected else None)
            assert info['earliest_witness_s']==(str(earliest) if earliest is not None else None)
        else:
            labels,_=possible(m_world,tuple(range(len(m_world))),F(3,5))
            assert info['requirements_status']==('infeasible_at_deadline' if len(labels)==1 else 'undetermined')
        output.append(dict(id=oid,outlet=out,footage_s=t,wait_s=gap,extra_idle_s=idle,old_paid_log=paid,
                           now_s=now,conditions=len(live),assignments=len(m_world),status=info['requirements_status'],
                           score=info['score'],earliest_s=info['earliest_witness_s']))
    return output


def run(out):
    cases,queries=benchmark_checks()
    spectrum,front,price,quotas,budgets,routes=worked()
    hand=handovers()
    tables=dict(cases=cases,deadline_queries=queries,tree_histogram=spectrum,worked_frontiers=front,
                price_sweep=price,quota_sweep=quotas,resource_limits=budgets,worked_routes=routes,handovers=hand)
    for name,rows in tables.items():write_csv(out/(name+'.csv'),tuple(rows[0]),rows)
    summary=dict(settings=len(cases),material_infeasible=sum(not c['assignments'] for c in cases),
        trees_across_settings=sum(c['partial_trees'] for c in cases),deadline_queries=len(queries),
        feasible_requests=sum(r['status']=='met' for r in queries),infeasible_requests=sum(r['status']=='infeasible_at_deadline' for r in queries),
        strict_coverage_tradeoffs=sum(r['classified'] is not None and r['classified']<r['max_classifiable'] for r in queries),
        multi_vector_queries=sum(r['vectors']>1 for r in queries),extension_witnesses=sum(r['extension'] for r in queries),
        replayed_policies=sum(r['witnesses'] for r in queries),route_walks=sum(r['route_walks'] for r in queries),
        weight_probes=sum(r['sensitivity_probes'] for r in queries),worked_trees=335,worked_price_tests=len(price),
        quota_tests=len(quotas),resource_tests=len(budgets),handovers=len(hand),outside_handover=sum(not r['conditions'] for r in hand))
    write_json(out/'summary.json',summary);print(summary)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output',type=Path)
    with new_output(parser.parse_args().output) as out:run(out)

"""Exact paired audit for independently tared sessions, including batches spanning a reset."""
from collections import defaultdict
from dataclasses import replace
from fractions import Fraction
from itertools import combinations, pairwise, product
from math import inf
import json

from . import cohort_scale
from .closing import closing_pieces, possible_classes
from .enrolled import _batch_pair, _Margins
from .files import write_csv
from .linear_feasibility import SearchBudget, holds, witness
from .priority import OUTCOMES

FORMAT = 'ganguereplay-review-audit-3'
DEFAULT_BUDGET = 1_000_000
ZERO = Fraction(0)


def _components(groups):
    """Batches link every session used for their pieces; disjoint components can be added."""
    neighbours = defaultdict(set)
    for rid, sessions in groups.items():
        for sid in sessions:
            neighbours[sid].add(rid)
    unseen = set(groups)
    result = []
    for rid in groups:
        if rid not in unseen:
            continue
        ids, sessions, pending = set(), set(), [rid]
        while pending:
            r = pending.pop()
            if r not in unseen:
                continue
            unseen.remove(r)
            ids.add(r)
            for sid in groups[r] - sessions:
                sessions.add(sid)
                pending.extend(neighbours[sid] & unseen)
        result.append((tuple(sorted(ids)),tuple(sorted(sessions))))
    return result


def _calibrated(record, links, instruments, point):
    pieces=[]
    for oid,p in record.items():
        if oid in links:
            sid, item = links[oid]
            p = replace(p, mass=instruments[sid].at(item, point[sid]))
        pieces.append(p)
    return pieces


def _row_for_grade(values, box, strict):
    """Express eligibility as coefficients·offsets <= bound, with optional strictness."""
    f0, *far = values
    if f0 == inf:
        return True
    slopes = [(end-f0)/(b-a) if a!=b else ZERO for end,(a,b) in zip(far,box,strict=True)]
    base = f0 - sum((s*a for s,(a,_) in zip(slopes,box,strict=True)),ZERO)
    # Test the actual extrema on this closed box before inserting an inequality.
    low = base + sum((min(s*a,s*b) for s,(a,b) in zip(slopes,box,strict=True)),ZERO)
    high = base + sum((max(s*a,s*b) for s,(a,b) in zip(slopes,box,strict=True)),ZERO)
    if low > 0 or (low == 0 and not strict):
        return True
    if high < 0 or (high == 0 and strict):
        return False
    return tuple(-s for s in slopes), base, strict


def _grade_conditions(batch, limit, links, instruments, sids, box):
    anchor = {s:a for s,(a,_) in zip(sids,box,strict=True)}
    def evaluate(point):
        return possible_classes(_calibrated(batch,links,instruments,point),limit)
    outcomes, minus_low, high = evaluate(anchor)
    if all(p.outlet!='product' for p in batch.values()):
        return {o:True for o in outcomes}
    # Within each Cartesian product of clipping intervals the two finite extrema
    # are affine sums. Strictly positive masses fix the preferred outlet and role.
    lows, highs = [minus_low[0]], [high[0]]
    for sid,(_,upper) in zip(sids,box,strict=True):
        _, low_edge, high_edge = evaluate({**anchor,sid:upper})
        lows.append(low_edge[0])
        highs.append(high_edge[0])
    result = {OUTCOMES[0]:_row_for_grade(highs,box,True),
              OUTCOMES[1]:_row_for_grade(lows,box,not minus_low[1])}
    return {name:test for name,test in result.items() if test is not False}


def _margins(classes, replays, left, right, cache):
    total = _Margins()
    for rid, labels in classes.items():
        key = rid, left, right, tuple(labels)
        if key not in cache:
            cache[key] = _batch_pair(replays[rid,left],replays[rid,right],labels)['differences']
        total = total.add(cache[key])
    return cohort_scale._values(total.describe())


def _solve_joined(ids,sids,batches,pieces,links,instruments,pairs,replays,budget):
    found = {pair:{} for pair in pairs}
    cache = {}
    spans = []
    for sid in sids:
        points = instruments[sid].knots
        spans.append(tuple(pairwise(points)) if len(points)>1 else [(points[0],points[0])])
    for box in product(*spans):
        budget.spend()
        fixed, variable = {}, []
        for rid in ids:
            choices = _grade_conditions(pieces[rid],batches[rid]['limit'],links[rid],instruments,sids,box)
            if all(c is True for c in choices.values()):
                fixed[rid] = tuple(choices)
            else:
                variable.append((rid,choices))
        # Keep a feasible correction vector at every prefix. A stricter branch
        # needs projection only when this particular vector no longer satisfies it.
        pending=[(0, (), fixed, tuple((a+b)/2 for a,b in box))]
        while pending:
            budget.spend()
            depth, constraints, classes, point = pending.pop()
            if depth == len(variable):
                sample = {sid:str(x) for sid,x in zip(sids,point,strict=True)}
                for left,right in pairs:
                    for diff in _margins(classes,replays,left,right,cache):
                        found[left,right].setdefault(diff,sample)
                continue
            rid, choices = variable[depth]
            for label, row in choices.items():
                conditions = constraints if row is True else (*constraints,row)
                new_point = point
                if row is not True and not holds(row,point):
                    new_point = witness(box,conditions,budget)
                if new_point is not None:
                    pending.append((depth+1, conditions, {**classes,rid:(label,)}, new_point))
    return found


def _single(ids,sid,batches,pieces,links,instruments,policies,replays):
    profiles, relaxed = {}, {}
    for rid in ids:
        tagged = {oid:item for oid,(_,item) in links[rid].items()}
        model = cohort_scale._Batch(pieces[rid],batches[rid]['limit'],instruments[sid],tagged)
        profiles[rid], relaxed[rid] = model.profile(), model.relaxed()
    _, rows = cohort_scale._comparisons(profiles,relaxed,replays,policies)
    result = {pair:{} for pair in combinations(policies,2)}
    for row in rows:
        samples = result[row['left'],row['right']]
        for value in cohort_scale._values(row):
            samples.setdefault(value,{sid:row['sample_kg']})
    return result


def _combine(parts):
    # Store a predecessor for each distinct sum. Reconstruct only final witnesses.
    paths = {0:None}
    for options in parts:
        following = {}
        for subtotal, tail in paths.items():
            for delta, calibration in options.items():
                following.setdefault(subtotal+delta, (tail,delta,calibration))
        paths = following
    rows = []
    for value in sorted(paths):
        corrections, contributions, tail = {}, [], paths[value]
        while tail is not None:
            tail, delta, calibration = tail
            corrections.update(calibration)
            contributions.append(delta)
        rows.append((value,corrections,list(reversed(contributions))))
    return rows


def analyse(spec,batches,policies,roster,final,replays):
    cohort_scale._fields(spec, ('sessions',), ('search_budget',))
    if not isinstance(spec['sessions'],list) or not spec['sessions']:
        raise ValueError('a retare audit needs at least one explicitly recorded weighing session')
    pieces = {rid:{p.object_id:p for p in closing_pieces(roster[rid],final[rid],b['targets'])}
              for rid,b in batches.items()}
    budget = SearchBudget(spec.get('search_budget',DEFAULT_BUDGET))
    links = {rid:{} for rid in batches}
    groups = {rid:set() for rid in batches}
    instruments = {}
    sessions = []
    for entry in spec['sessions']:
        readings, items = cohort_scale._instrument(entry,pieces)
        sid = readings.scale.run_id
        if sid in instruments:
            raise ValueError(f'duplicate tare session {sid}')
        instruments[sid] = readings
        info = cohort_scale.instrument_report(readings,items)
        sessions.append({k:v for k,v in info.items() if k not in ('pair_regions','batch_regions','pairs')})
        for (rid,oid),item in items.items():
            if oid in links[rid]:
                raise ValueError(f'piece {rid}/{oid} was attributed to more than one tare session')
            links[rid][oid] = sid,item
            groups[rid].add(sid)
    conflicts = sorted(s['session_id'] for s in sessions if s['status']!='feasible')
    result = dict(status='inconsistent_correction' if conflicts else 'feasible',conflicting_sessions=conflicts,
                  sessions=sessions, components=[], component_pairs=[], pairs=[], witnesses=[],
                  search_budget=budget.limit,search_work=0)
    if conflicts:
        return result
    pairs = list(combinations(policies,2))
    solution = {pair:[] for pair in pairs}
    for index,(ids,sids) in enumerate(_components(groups),1):
        start = budget.used
        if not sids:
            mode='independent_inventory'
            classes={rid:possible_classes(list(pieces[rid].values()),batches[rid]['limit'])[0] for rid in ids}
            found={p:{d:{} for d in _margins(classes,replays,*p,{})} for p in pairs}
        elif len(sids)==1:
            mode='one_tare'
            found=_single(ids,sids[0],batches,pieces,links,instruments,policies,replays)
        else:
            mode='coupled_tares'
            found=_solve_joined(ids,sids,batches,pieces,links,instruments,pairs,replays,budget)
        result['components'].append(dict(component=index,batches=list(ids),sessions=list(sids),
                                         method=mode,search_work=budget.used-start))
        for pair,options in found.items():
            if not options:
                raise ArithmeticError('feasible scale measurements yielded no feasible closing class')
            result['component_pairs'].append(dict(component=index,left=pair[0],right=pair[1],
                                                  attainable_differences=sorted(options)))
            solution[pair].append(options)
    for (left,right), options in solution.items():
        merged=_combine(options)
        values=[v for v,_,_ in merged]
        result['pairs'].append(dict(left=left,right=right,enrolled=len(batches),attainable_differences=values,
                                    difference_rates=[str(Fraction(v,len(batches))) for v in values],
                                    difference_min=values[0],difference_max=values[-1],tie_possible=0 in values,
                                    orderings=[k for k,present in [('left_better',values[0]<0),('tie',0 in values),
                                              ('right_better',values[-1]>0)] if present]))
        for value,calibration,contributions in merged:
            result['witnesses'].append(dict(left=left,right=right,difference=value,
                correction_kg=calibration,component_differences=contributions))
    result['search_work']=budget.used
    return result


def save_tables(folder, report):
    for name,source,fields in [
            ('tare_sessions',report['sessions'],('session_id','scale_id','source','status','prior_kg','repeatability_kg','admissible_kg','conflict')),
            ('tare_constraints',(dict(**r,session_id=s['session_id']) for s in report['sessions'] for r in s['constraints']),
             ('session_id','kind','id','run_id','object_id','low_kg','high_kg')),
            ('tare_readings',(dict(**r,session_id=s['session_id']) for s in report['sessions'] for r in s['readings']),
             ('session_id','run_id','object_id','indicated_kg','marginal_low_kg','marginal_high_kg')),
            ('tare_components',report['components'],('component','batches','sessions','method','search_work')),
            ('component_comparisons',report['component_pairs'],('component','left','right','attainable_differences')),
            ('retare_comparisons',report['pairs'],('left','right','enrolled','attainable_differences','difference_rates',
                                                 'difference_min','difference_max','tie_possible','orderings')),
            ('retare_witnesses',report['witnesses'],('left','right','difference','correction_kg','component_differences'))]:
        rows=({k:json.dumps(row[k],ensure_ascii=False,sort_keys=True) if isinstance(row[k],(list,dict)) else row[k]
               for k in fields} for row in source)
        write_csv(folder/(name+'.csv'),fields,rows)

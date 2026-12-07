"""Enumerate physical corners and score pairs independently of the production breakpoint sweep."""
import argparse
from fractions import Fraction as F
from itertools import pairwise, product
from pathlib import Path
from random import Random

from ganguereplay import audit_reviews
from ganguereplay.cohort_scale import scale_comparison
from ganguereplay.files import new_output, write_csv, write_json

ABOVE, WITHIN, EMPTY = 'above_limit', 'at_or_below_limit', 'empty_product'
ALL = (ABOVE, WITHIN, EMPTY)
EX = Path(__file__).resolve().parent
ZERO = F(0)


def atoms(points):
    ordered = sorted(set(points))
    return sorted(set(ordered) | {(a+b)/2 for a,b in pairwise(ordered)})


def contains(row, x):
    a,b = F(row['low_kg']), F(row['high_kg'])
    return (a<x or (a==x and row['low_inclusive'])) and (x<b or (b==x and row['high_inclusive']))


def worlds(items, limit, x, radius):
    """Enumerate outlet, label and mass endpoints; unbounded masses use ε and 1/ε."""
    options = []
    for item in items:
        outlet, role, indication, band = item
        choices = []
        if outlet != 'product':
            choices.append((0, ZERO, ZERO, ZERO))
        if outlet != 'reject':
            if indication is not None:
                lo,hi = indication+x-radius, indication+x+radius
                if band:
                    lo,hi = max(lo,band[0]),min(hi,band[1])
                weights = [(ZERO,lo,ZERO),(ZERO,hi,ZERO)]
            elif band:
                weights = [(ZERO,band[0],ZERO),(ZERO,band[1],ZERO)]
            else:
                weights = [(F(1),ZERO,ZERO),(ZERO,ZERO,F(1))]
            for label in ((0,1) if role is None else (role,)):
                for weight in weights:
                    choices.append((1, *((label-limit)*v for v in weight)))
        options.append(choices)
    return [tuple(map(sum, zip(*assignment))) for assignment in product(*options)]


def grades(evaluations):
    result = set()
    for items,big,constant,small in evaluations:
        if items == 0:
            result.add(EMPTY)
        else:
            sign = next((v for v in (big,constant,small) if v), ZERO)
            result.add(ABOVE if sign>0 else WITHIN)
    return result


def brute_cuts(cohort, limits, radius, domain):
    lo,hi = domain
    structural = {lo,hi}
    for items in cohort:
        for _,_,m,band in items:
            if m is not None and band:
                structural.update(x for x in (band[0]-m+radius,band[1]-m-radius) if lo<x<hi)
    cuts = set(structural)
    # Roots of every individual physical assignment, including ones which never
    # maximize or minimize the surplus. No production envelope or root is used.
    for a,b in pairwise(sorted(structural)):
        for items,limit in zip(cohort,limits,strict=True):
            left,right = worlds(items,limit,a,radius),worlds(items,limit,b,radius)
            for u,v in zip(left,right,strict=True):
                if u[0] and not u[1] and u[2]*v[2]<0:
                    cuts.add(a-u[2]*(b-a)/(v[2]-u[2]))
    return cuts


def responses(pattern):
    if pattern in ALL:
        return [pattern], dict(status='classified',decision=pattern,reachable_decisions=[pattern])
    if pattern == 'defer':
        return [None], dict(status='deferred',decision=None,reachable_decisions=[])
    available = [ABOVE,WITHIN] if pattern == 'partial' else list(ALL)
    return [None,*available], dict(status='missing_step',decision=None,reachable_decisions=available)


def direct_scores(grading, patterns):
    per_batch=[]
    for classes,(l,r) in zip(grading,patterns,strict=True):
        pairs=product(responses(l)[0], responses(r)[0], classes)
        per_batch.append({int(b==c)-int(a==c) for a,b,c in pairs})
    return {sum(x) for x in product(*per_batch)}


def encode(cohort, limits, patterns, radius, bounds):
    spec=dict(session_id='study',scale_id='bench',source='enumerated synthetic records',
              correction_kg=list(bounds),repeatability_kg=radius,readings=[])
    batches={};roster={};closing={};replays={}
    for index,(items,limit,pattern) in enumerate(zip(cohort,limits,patterns,strict=True)):
        rid=str(index)
        batches[rid]=dict(limit=limit,targets=['gangue'])
        roster[rid]=set();closing[rid]={}
        for j,(outlet,role,m,band) in enumerate(items):
            oid=str(j)
            roster[rid].add(oid)
            row=dict(outlet=outlet,label={0:'coal',1:'gangue',None:''}[role])
            if band:
                row.update(mass_low_kg=str(band[0]), mass_high_kg=str(band[1]))
            closing[rid][oid]=row
            if m is not None:
                spec['readings'].append(dict(run_id=rid,object_id=oid,indicated_kg=m))
        for name,token in zip(('D','A'),pattern,strict=True):
            replays[rid,name]=responses(token)[1]
    return spec,batches,['D','A'],roster,closing,replays


def random_case(rng, index):
    radius=(F(0), F(1,4), F(1,2))[index%3]
    limits=[];patterns=[];cohort=[]
    for i in range(1+index%3):
        items=[]
        for j in range(2+rng.randrange(2)):
            outlet=rng.choice(('product','product','reject',''))
            role=rng.choice((0,0,1,1,None))
            m=F(rng.randrange(2,7)) if not (i or j) or rng.random()<.55 else None
            band=None
            if m is not None and rng.random()<.65:
                band=(m-F(rng.randrange(3),4),m+F(rng.randrange(3),4))
            elif m is None and rng.random()<.75:
                low=F(rng.randrange(1,6));band=(low,low+F(rng.randrange(3),4))
            items.append((outlet,role,m,band))
        cohort.append(items)
        limits.append(rng.choice((F(0), F(1,3), F(1,2), F(3,5), F(1))))
        patterns.append((rng.choice((*ALL,'defer','partial','absent')),rng.choice((*ALL,'defer','partial','absent'))))
    return cohort,limits,patterns,radius,(F(-1),F(1))


def verify_case(cohort,limits,patterns,radius,bounds):
    answer=scale_comparison(*encode(cohort,limits,patterns,radius,bounds))
    constraints=[(b[0]-m-radius,b[1]-m+radius) for items in cohort for _,_,m,b in items if m is not None and b]
    lo=max([bounds[0],*(a for a,b in constraints)])
    hi=min([bounds[1],*(b for a,b in constraints)])
    assert answer['admissible_kg']==[str(lo),str(hi)]
    cuts=brute_cuts(cohort,limits,radius,(lo,hi))
    cuts.update(F(row[key]) for rows in (answer['batch_regions'],answer['pair_regions']) for row in rows
                for key in ('low_kg','high_kg'))
    probes=atoms(cuts)
    expected=set()
    class_unions=[set() for _ in cohort]
    for x in probes:
        grading=[grades(worlds(items,limit,x,radius)) for items,limit in zip(cohort,limits,strict=True)]
        for i,s in enumerate(grading):
            matched=[r for r in answer['batch_regions'] if r['run_id']==str(i) and contains(r,x)]
            assert len(matched)==1 and set(matched[0]['outcomes'])==s
            class_unions[i].update(s)
        delta=direct_scores(grading,patterns)
        matched=[r for r in answer['pair_regions'] if contains(r,x)]
        assert len(matched)==1
        r=matched[0]
        assert delta==set(range(r['difference_min'],r['difference_max']+1,r['difference_stride'] or 1))
        expected.update(delta)
    pair=answer['pairs'][0]
    assert expected==set(pair['attainable_differences']) and (0 in expected)==pair['tie_possible']
    assert direct_scores(class_unions,patterns)==set(pair['independent_batch_differences'])
    loose=[]
    for items,limit in zip(cohort,limits,strict=True):
        marginal=[]
        for outlet,role,m,band in items:
            if m is not None:
                a,b=m+lo-radius,m+hi+radius
                if band:a,b=max(a,band[0]),min(b,band[1])
                band=(a,b)
            marginal.append((outlet,role,None,band))
        loose.append(grades(worlds(marginal,limit,ZERO,ZERO)))
    assert direct_scores(loose,patterns)==set(pair['independent_piece_differences'])
    for end in ('min','max'):
        x=F(pair[end+'_witness_kg'])
        gr=[grades(worlds(items,limit,x,radius)) for items,limit in zip(cohort,limits,strict=True)]
        assert pair['difference_'+end] in direct_scores(gr,patterns)
    return dict(batches=len(cohort),corrections=len(probes),batch_checks=len(probes)*len(cohort),
                feasible=' '.join(map(str,sorted(expected))),pair_regions=len(answer['pair_regions']))


def run(folder):
    rng=Random(23024)
    rows=[]
    for i in range(180):
        rows.append(dict(case=i+1,**verify_case(*random_case(rng,i))))
    # A finely separated pair of grade changes and an isolated equality at the domain edge.
    for gap in [F(0),F(1,10**18),F(-1,10**18),F(1,100),F(-1,100)]:
        for radius in [F(0),F(1,200)]:
            a=[('product',1,None,(F(9),F(9))),('product',0,F(6),None)]
            b=[('product',0,None,(F(6),F(6))),('product',1,F(9)+gap,None)]
            result=verify_case([a,b],[F(3,5)]*2,[(WITHIN,ABOVE)]*2,radius,(F(-1,50),F(1,50)))
            rows.append(dict(case=len(rows)+1,**result))
    records=[]
    for name in ('session','positive_check','zero_check','residual','checked_residual','within_batch','conflict','original_logs'):
        d=audit_reviews(EX/'cohort_scale_cases'/(name+'.json'))['shared_scale']
        values=d['pairs'][0]['attainable_differences'] if d['pairs'] else []
        records.append(dict(case=name,status=d['status'],support=' '.join(map(str,values)),regions=len(d['pair_regions'])))
    counts=dict(cohorts=len(rows),batches=sum(r['batches'] for r in rows),corrections=sum(r['corrections'] for r in rows),
                batch_class_checks=sum(r['batch_checks'] for r in rows),endpoint_witnesses=2*len(rows),
                close_root_cases=10,cli_models=len(records))
    write_csv(folder/'cohorts.csv',tuple(rows[0]),rows)
    write_csv(folder/'examples.csv',tuple(records[0]),records)
    write_json(folder/'summary.json',counts)
    return counts


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output',type=Path)
    with new_output(parser.parse_args().output) as folder:
        print(run(folder))

"""Independent small-cohort enumeration for incomplete closing evidence and paired scores."""
import argparse
from collections import Counter
from fractions import Fraction as F
from itertools import combinations, combinations_with_replacement, product
from pathlib import Path
from random import Random

from ganguereplay import audit_reviews
from ganguereplay.closing import closing_envelope
from ganguereplay.enrolled import _Margins, _batch_pair, _followups
from ganguereplay.files import new_output, write_csv, write_json

EX=Path(__file__).resolve().parent
ABOVE,WITHIN,EMPTY='above_limit','at_or_below_limit','empty_product'
CLASSES=(ABOVE,WITHIN,EMPTY)
LIMITS=(F(0),F(1,3),F(1,2),F(3,5),F(1))


def choices(row):
    """One independent trial choice, six coefficients for target and product mass.

    A missing mass is tested at ε and 1/ε, with ε tending to zero from above.
    A half-space can attain either side only if its appropriate endpoint permits it.
    The constant and ε coefficients retain strictness at an unattained zero.
    """
    result=set()
    if row.get('outlet','')!='product':result.add((0,0,0,0,0,0))
    if row.get('outlet','')=='reject':return result
    label=row.get('label','')
    roles=(0,1) if not label else (int(label=='gangue'),)
    if row.get('mass_kg'):
        masses=[(0,F(row['mass_kg']),0)]
    elif row.get('mass_low_kg'):
        masses=[(0,F(row[k]),0) for k in ('mass_low_kg','mass_high_kg')]
    else:
        masses=[(1,0,0),(0,0,1)]
    for role,(big,fixed,small) in product(roles,masses):
        result.add((role*big,role*fixed,role*small,big,fixed,small))
    return result


def worlds(roster,rows):
    total=set()
    for outcome in product(*(choices(rows.get(i,{})) for i in roster)):
        total.add(tuple(map(sum,zip(*outcome))))
    return total


def physical_oracle(assignments,limit):
    answers=set()
    for tb,tf,ts,b,f,s in assignments:
        if (b,f,s)==(0,0,0):
            answers.add(EMPTY)
            continue
        terms=(tb*limit.denominator-b*limit.numerator,tf*limit.denominator-f*limit.numerator,
               ts*limit.denominator-s*limit.numerator)
        leading=next((v for v in terms if v),0)
        answers.add(ABOVE if leading>0 else WITHIN)
    return answers


def verify_questions(roster,rows,limit,qs):
    tested=0
    for q in qs:
        oid=q['object_id']
        for answer,expected in q['answers'].items():
            updated={k:v.copy() for k,v in rows.items()}
            item=updated.setdefault(oid,dict(label='',outlet=''))
            if q['kind']=='outlet':
                item['outlet']=answer
            elif q['kind']=='target':
                item['label']='gangue' if answer=='target' else 'coal'
            else:
                cutoff=F(q['threshold_kg'])
                lower=F(item.get('mass_low_kg') or 0);upper=F(item.get('mass_high_kg') or cutoff+2)
                if answer=='below' and cutoff<=lower or answer=='above' and cutoff>=upper:
                    continue
                m={'below':(lower+cutoff)/2,'equal':cutoff,'above':(upper+cutoff)/2}[answer]
                item.update(mass_low_kg='',mass_high_kg='',mass_kg=str(m))
            assert physical_oracle(worlds(roster,updated),limit)=={expected}
            tested+=1
    return tested


def physical_grid():
    types=[None,('reject','',''),('product','coal','1'),('product','gangue','2'),
           ('product','gangue','1:4'),('product','coal','2:5'),('product','','3'),('product','coal',''),
           ('product','gangue',''),('','coal','3'),('','gangue','1:2'),('','','2'),('product','','')]
    def row(kind):
        side,label,mass=kind
        record=dict(outlet=side,label=label)
        if ':' in mass:record['mass_low_kg'],record['mass_high_kg']=mass.split(':')
        elif mass:record['mass_kg']=mass
        return record
    rng=Random(6107)
    samples=[(i,) for i in range(len(types))]+list(combinations_with_replacement(range(len(types)),2))
    samples.extend(tuple(rng.randrange(len(types)) for _ in range(3+i%2)) for i in range(120))
    checks=[];questions=0
    for cid,sample in enumerate(samples,1):
        roster=tuple(str(i) for i in range(len(sample)))
        rows={oid:row(types[t]) for oid,t in zip(roster,sample) if types[t] is not None}
        assignments=worlds(roster,rows)
        for limit in LIMITS:
            expected=physical_oracle(assignments,limit)
            result=closing_envelope(roster,rows,{'gangue'},limit)
            assert set(result['possible_outcomes'])==expected
            count=verify_questions(roster,rows,limit,result['sufficient_item_checks'])
            questions+=count
            checks.append(dict(case=cid,limit=str(limit),objects=len(roster),distinct_corners=len(assignments),
                               outcomes=' '.join(sorted(expected)),item_answer_tests=count))
    return checks,questions


def signatures():
    # Enumerate possible observed terminal symbols, including stopping without a decision.
    yield dict(status='deferred',decision=None,reachable_decisions=[]),(None,)
    yield dict(status='late_step',decision=None,reachable_decisions=[]),(None,)
    yield dict(status='no_active_plan',decision=None,reachable_decisions=[]),(None,)
    for c in CLASSES:
        yield dict(status='classified',decision=c,reachable_decisions=[c]),(c,)
    for size in (0,1,2,3):
        for choice in combinations(CLASSES,size):
            yield dict(status='missing_step',decision=None,reachable_decisions=list(choice)),(None,*choice)


def direct_pair(a,b,classes):
    return {int(right==c)-int(left==c) for c,left,right in product(classes,a,b)}


def decode(result):
    return set(range(result['difference_min'],result['difference_max']+1,result['difference_stride'] or 1))


def pair_grid():
    cases=[];lookup=list(signatures());references=[c for k in (1,2,3) for c in combinations(CLASSES,k)]
    for cls,(ai,(a,av)),(bi,(b,bv)) in product(references,enumerate(lookup),enumerate(lookup)):
        expected=direct_pair(av,bv,cls)
        answer=_batch_pair(a,b,cls)
        assert set(answer['differences'])==expected
        for label in cls:
            assert set(answer['conditional'][label]['differences'])==direct_pair(av,bv,(label,))
        for name,delta in [('min_witness',min(expected)),('max_witness',max(expected))]:
            witness=answer[name];c=witness['reference']
            assert c in cls and witness['right_correct']-witness['left_correct']==delta
            assert witness['left_correct'] in {int(x==c) for x in av} and witness['right_correct'] in {int(x==c) for x in bv}
        cases.append(dict(left=ai,right=bi,classes=' '.join(cls),differences=' '.join(map(str,sorted(expected)))))
    return cases,lookup,references


def totals_grid():
    possibilities=[c for k in (1,2,3) for c in combinations((-1,0,1),k)]
    counts=Counter()
    for size in range(1,7):
        for group in combinations_with_replacement(possibilities,size):
            total=_Margins()
            for values in group:total=total.add(values)
            actual=total.describe()
            expected=set(map(sum,product(*group)))
            assert decode(actual)==expected and actual['attainable_count']==len(expected)
            assert actual['tie_possible']==(0 in expected)
            counts[size]+=1
    return counts


def followup_grid(lookup,references):
    rng=Random(128);checks=0;cohorts=0
    for _ in range(120):
        n=rng.randrange(1,6);data=[];envelopes={};total=_Margins();oracle=[]
        for i in range(n):
            a,av=rng.choice(lookup);b,bv=rng.choice(lookup);cls=rng.choice(references)
            row=_batch_pair(a,b,cls);rid=str(i)
            data.append(dict(left='a',right='b',run_id=rid,**row))
            envelopes[rid]=dict(sufficient_item_checks=[])
            oracle.append((av,bv,cls))
            total=total.add(row['differences'])
        answer=_followups(total,data,envelopes)
        all_sets=[direct_pair(av,bv,cls) for av,bv,cls in oracle]
        initial=set(map(sum,product(*all_sets)))
        assert initial==decode(total.describe())
        assert len(answer)==sum(len(cls)>1 for av,bv,cls in oracle)
        for item in answer:
            index=int(item['run_id']);av,bv,cls=oracle[index]
            reductions=[]
            for label in cls:
                sets=list(all_sets);sets[index]=direct_pair(av,bv,(label,))
                expected=set(map(sum,product(*sets)))
                assert decode(item['conditional_cohort_margins'][label])==expected
                reductions.append(len(initial)-len(expected));checks+=1
            assert (item['guaranteed_values_removed'],item['most_values_removed'])==(min(reductions),max(reductions))
            assert (item['rank'] is None)==(max(reductions)==0)
        cohorts+=1
    return cohorts,checks


def run(out):
    physical,qtests=physical_grid()
    pairs,lookup,refs=pair_grid()
    totals=totals_grid();cohorts,followups=followup_grid(lookup,refs)
    fixture=[]
    for folder,name in [('review_cohort','complete'),('review_cohort','disrupted')]+[
            ('enrolled_cases',s) for s in ('uncertain','lighter','boundary','straddling','missing_outlet')]:
        path=EX/folder/(name+'.json');base=audit_reviews(path)
        enriched=audit_reviews(path,all_batches=True);extra=enriched.pop('all_batches')
        assert enriched==base
        p=extra['pairs'][0]
        fixture.append(dict(example=name,enrolled=p['enrolled'],gradeable=p['legacy_gradeable'],possible=' '.join(map(str,sorted(decode(p)))),
                            tie=p['tie_possible']))
    write_csv(out/'reference_grid.csv',tuple(physical[0]),physical)
    write_csv(out/'batch_pairs.csv',tuple(pairs[0]),pairs)
    write_csv(out/'examples.csv',tuple(fixture[0]),fixture)
    summary=dict(physical_cases=len(physical)//len(LIMITS),physical_queries=len(physical),sufficient_item_answers=qtests,
                 paired_signatures=len(pairs),cohort_support_sets=sum(totals.values()),by_cohort_size=dict(totals),
                 conditional_cohorts=cohorts,conditional_followups=followups,cli_fixtures=len(fixture))
    write_json(out/'summary.json',summary)
    print(summary)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('output',type=Path)
    with new_output(parser.parse_args().output) as out:run(out)

"""Check paired replay against complete path tables and enumerate missing binary responses."""
import argparse
from collections import Counter
from fractions import Fraction as F
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory

from ganguereplay import audit_reviews
from ganguereplay.files import new_output, read_json, write_csv, write_json
from ganguereplay.review_audit import grade_review, reference_outcome, replay_review
from ganguereplay.review_cohort import _paired

EX=Path(__file__).resolve().parent
CASES=EX/'review_cohort'
ABOVE,WITHIN,EMPTY='above_limit','at_or_below_limit','empty_product'
# Independent path catalogue, taken directly from the eight piece routings.
BRANCHES={'coverage':[(('D:reject',),WITHIN),(('D:product','B:product'),ABOVE),(('D:product','B:reject'),None)],
          'above4':[(('A:reject',),ABOVE),(('A:product',),None)]}


def observations(tokens,endpoints):
    rows=[]
    for i,(token,finish) in enumerate(zip(tokens,endpoints)):
        oid,outlet=token.split(':')
        rows.append(dict(object_id=oid,outlet=outlet,start_s=str(0 if not i else endpoints[i-1]),end_s=str(finish)))
    return rows


def oracle(paths, tokens, times):
    prefix=()
    disposition=None
    for token,ending in zip(tokens,times):
        if any(path==prefix for path,grade in paths):
            break
        allowed=[path[len(prefix)].split(':')[0] for path,grade in paths if path[:len(prefix)]==prefix]
        if token.split(':')[0] not in allowed:
            disposition='off_plan'
            break
        if ending>6:
            disposition='late_step'
            break
        prefix+=token,
    complete=next(((True,label) for path,label in paths if path==prefix),(False,None))
    if disposition is None:
        disposition=('classified' if complete[1] else 'deferred') if complete[0] else 'missing_step'
    if disposition in ('off_plan','missing_step'):
        reachable={label for path,label in paths if path[:len(prefix)]==prefix and label}
    elif disposition=='classified':
        reachable={complete[1]}
    else:
        reachable=set()
    return disposition,complete[1] if disposition=='classified' else None,reachable,prefix


def run(out):
    signatures={};single=[];pair_results=[]
    time_sets={0:[()],1:[(F(5),),(F(6),),(F(6001,1000),)],
               2:[(F(2),F(6)),(F(5),F(6001,1000)),(F(6),F(6)),(F(6),F(7))]}
    tokens=('A:reject','A:product','B:reject','B:product','D:reject','D:product','C:product')
    references=(ABOVE,WITHIN,EMPTY,None)
    for policy,paths in BRANCHES.items():
        plan=read_json(CASES/'issued'/('BLIND-01_'+policy+'.json'))
        nodes={n['node']:n for n in plan['nodes']}
        for size in range(3):
            for words,dates in product(product(tokens,repeat=size),time_sets[size]):
                log=observations(words,dates)
                output=replay_review(plan,nodes,log,F(6))
                status,label,reachable,prefix=oracle(paths,words,dates)
                assert output['status']==status and output['decision']==label
                assert set(output['reachable_decisions'])==reachable and output['matched_steps']==len(prefix)
                single.append(dict(policy=policy,steps=' '.join(words),ends_s=' '.join(map(str,dates)),
                                   status=status,decision=label,matched=len(prefix)))
                for ref in references:
                    grade_review(output,dict(outcome=ref,status='decidable' if ref else 'missing_outlet'),{})
                    output['run_id']='study'
                    unresolved=status in ('missing_step','off_plan')
                    # Every unsupported path may remain uncompleted. To earn a
                    # positive response it must terminate with the reference class.
                    attainable=None if ref is None else ({0,int(ref in reachable)} if unresolved else {int(label==ref)})
                    if attainable is None:
                        assert output['correct_lower'] is None and output['correct_upper'] is None
                    else:
                        assert (output['correct_lower'],output['correct_upper'])==(min(attainable),max(attainable))
                    marker=(policy,status,label,tuple(sorted(reachable)),ref)
                    signatures.setdefault(marker,(dict(output),attainable))
    for ref in references:
        arms=[[value for key,value in signatures.items() if key[0]==p and key[-1]==ref] for p in BRANCHES]
        for (left,x),(right,y) in product(*arms):
            aggregate=_paired([left],[right])
            if x is None:
                assert aggregate['gradeable']==0 and aggregate['upper_difference_rate'] is None
            else:
                possible={b-a for a,b in product(x,y)}
                assert (aggregate['lower_difference'],aggregate['upper_difference'])==(min(possible),max(possible))
            pair_results.append(dict(reference=ref,left=left['status'],right=right['status'],
                                     lower=aggregate['lower_difference_rate'],upper=aggregate['upper_difference_rate']))
    # A separate corner enumeration checks every extreme of small positive
    # independent mass intervals directly from the selected product pieces.
    mass_rows=[]
    for outlets in product(('product','reject'),repeat=3):
        for labels in product(('coal','gangue'),repeat=3):
            rows={str(i):dict(outlet=o,label=l,mass_low_kg=str(i+1),mass_high_kg=str(2*i+3))
                  for i,(o,l) in enumerate(zip(outlets,labels))}
            for limit in (F(0),F(1,3),F(1,2),F(3,5),F(1)):
                ratios=[]
                for masses in product(*[(i+1,2*i+3) for i in range(3)]):
                    total=sum(m for o,m in zip(outlets,masses) if o=='product')
                    target=sum(m for o,l,m in zip(outlets,labels,masses) if o=='product' and l=='gangue')
                    if total:ratios.append(F(target,total))
                expected=(WITHIN if max(ratios)<=limit else ABOVE if min(ratios)>limit else None) if ratios else EMPTY
                report=reference_outcome(set(rows),rows,['gangue'],limit)
                assert report['outcome']==expected
                assert (report['fraction_min'],report['fraction_max'])==((str(min(ratios)),str(max(ratios))) if ratios else (None,None))
                mass_rows.append(dict(outlets=' '.join(outlets),labels=' '.join(labels),limit=str(limit),outcome=expected))
    # Check blinding by changing only final outlet evidence and closing weights.
    manifest=read_json(CASES/'disrupted.json')
    original=audit_reviews(CASES/'disrupted.json')
    with TemporaryDirectory() as scratch:
        scratch=Path(scratch)
        for key in ('roster','logs'):
            manifest[key]=str(CASES/manifest[key])
        for batch in manifest['batches']:
            for spec in batch['plans'].values():
                spec['path']=str(CASES/spec['path'])
        inventory=[dict(run_id=b['run_id'],object_id=oid,outlet='reject',label='',mass_kg='')
                   for b in manifest['batches'] for oid in ('G0','K0','A','B','C','D')]
        write_csv(scratch/'empty.csv',tuple(inventory[0]),inventory)
        manifest['reference']='empty.csv'
        write_json(scratch/'replacement.json',manifest)
        swapped=audit_reviews(scratch/'replacement.json')
    decision_fields=('run_id','policy','status','terminal_node','decision','terminal_elapsed_s','matched_steps','reachable_decisions','plan_sha256')
    assert [[r[k] for k in decision_fields] for r in swapped['reviews']]==[[r[k] for k in decision_fields] for r in original['reviews']]
    read_fields=('run_id','policy','step','observed_id','read_outlet','work_start_s','work_end_s','disposition')
    assert [[s[k] for k in read_fields] for s in swapped['steps']]==[[s[k] for k in read_fields] for s in original['steps']]
    assert {r['outcome'] for r in swapped['references']}=={EMPTY}
    write_csv(out/'transcript_tests.csv',tuple(single[0]),single)
    write_csv(out/'possible_pairs.csv',tuple(pair_results[0]),pair_results)
    write_csv(out/'mass_corner_checks.csv',tuple(mass_rows[0]),mass_rows)
    summary=dict(transcripts=len(single),transcript_reference_comparisons=len(single)*len(references),
                 paired_signature_comparisons=len(pair_results),independent_mass_comparisons=len(mass_rows),
                 changed_reference_reviews=len(swapped['reviews']),changed_reference_steps=len(swapped['steps']),
                 transcript_statuses=dict(Counter(r['status'] for r in single)))
    write_json(out/'summary.json',summary)
    print(summary)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('output',type=Path)
    with new_output(parser.parse_args().output) as stage:run(stage)

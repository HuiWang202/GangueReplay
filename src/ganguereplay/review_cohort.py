"""Offline paired audit of frozen checklists against observed work and a closing inventory."""
from collections import Counter, defaultdict
from decimal import Decimal
from fractions import Fraction
from hashlib import sha256
from io import StringIO
from itertools import combinations
from pathlib import Path
import json

from .files import read_table_stream, write_csv, write_json
from . import cohort_scale, retare
from .enrolled import all_batch_results, save_all_batch_tables
from .inspection import _limit
from .inspection_time import OUTLETS, _name, _seconds
from .priority import OUTCOMES
from .review_audit import grade_review, prepare_plan, reference_outcome, replay_review

FORMAT='ganguereplay-review-audit-1'
SHARED=('eligible_ids','history','initially_open_sources','max_checks','per_check_wait_bound_s','time_profile')
SUMMARY=('batches','reference_decidable','classified','graded_decisions','correct','disagreement','deferred',
         'late_step','missing_step','off_plan','no_active_plan','missing_plan','reference_unresolved',
         'matched_outlets_compared','matched_outlet_conflicts','verified_correct_per_decidable','upper_correct_per_decidable','correct_per_graded_decision')
PAIR=('gradeable','both_known','both_correct','left_only','right_only','neither','difference_on_pairs',
      'unknown_left','unknown_right','log_only_lower_difference','log_only_upper_difference','lower_difference','upper_difference','lower_difference_rate',
      'upper_difference_rate','timed_pairs','sum_elapsed_difference_s','mean_elapsed_difference_s')


def _json(data):
    def unique(items):
        obj={}
        for name,value in items:
            if name in obj:
                raise ValueError(f"duplicate JSON key {name!r}")
            obj[name]=value
        return obj
    return json.loads(data.decode('utf-8-sig'),object_pairs_hook=unique,parse_float=Decimal)


def _names(items, where):
    if not isinstance(items,list) or not items or any(not isinstance(x,str) or not x.strip() for x in items):
        raise ValueError(f"{where} must be a nonempty list of names")
    if len(set(items))!=len(items):
        raise ValueError(f"duplicate {where}")
    return items


def _rate(n,d):
    return str(Fraction(n,d)) if d else None


def _summary(rows):
    statuses=Counter(r['status'] for r in rows)
    grades=Counter(r['grade'] for r in rows)
    n=len(rows)-grades['reference_unresolved']
    decided=grades['correct']+grades['disagreement']
    result={k:statuses[k] for k in ('classified','deferred','late_step','missing_step','off_plan','no_active_plan','missing_plan')}
    result.update(batches=len(rows),reference_decidable=n,graded_decisions=decided,
                  correct=grades['correct'],disagreement=grades['disagreement'],reference_unresolved=grades['reference_unresolved'],
                  matched_outlets_compared=sum(r['matched_outlets_compared'] for r in rows),
                  matched_outlet_conflicts=sum(r['matched_outlet_conflicts'] for r in rows),
                  verified_correct_per_decidable=_rate(grades['correct'],n),
                  upper_correct_per_decidable=_rate(sum(r['correct_upper'] or 0 for r in rows),n),
                  correct_per_graded_decision=_rate(grades['correct'],decided))
    return result


def _paired(left,right):
    counts=Counter()
    elapsed=Fraction(0)
    for a,b in zip(left,right,strict=True):
        if a['run_id']!=b['run_id'] or a['reference_outcome']!=b['reference_outcome']:
            raise ValueError("policies must be paired on the same batch and reference")
        if a['terminal_elapsed_s'] is not None and b['terminal_elapsed_s'] is not None:
            elapsed+=Fraction(b['terminal_elapsed_s'])-Fraction(a['terminal_elapsed_s'])
            counts['timed_pairs']+=1
        if a['reference_outcome'] is None:
            continue
        counts['gradeable']+=1
        x,y=a['correct_by_cutoff'],b['correct_by_cutoff']
        counts['unknown_left']+=int(x is None)
        counts['unknown_right']+=int(y is None)
        counts['log_only_lower_difference']+=(0 if y is None else y)-(1 if x is None else x)
        counts['log_only_upper_difference']+=(1 if y is None else y)-(0 if x is None else x)
        counts['lower_difference']+=b['correct_lower']-a['correct_upper']
        counts['upper_difference']+=b['correct_upper']-a['correct_lower']
        if x is not None and y is not None:
            counts['both_known']+=1
            name=('neither','right_only','left_only','both_correct')[2*x+y]
            counts[name]+=1
    result={k:counts[k] for k in PAIR}
    result.update(difference_on_pairs=counts['right_only']-counts['left_only'],
                  lower_difference_rate=_rate(counts['lower_difference'],counts['gradeable']),
                  upper_difference_rate=_rate(counts['upper_difference'],counts['gradeable']),
                  sum_elapsed_difference_s=str(elapsed) if counts['timed_pairs'] else None,
                  mean_elapsed_difference_s=str(elapsed/counts['timed_pairs']) if counts['timed_pairs'] else None)
    return result


def audit_reviews(manifest_path, *, all_batches=False):
    """Read existing issuing artifacts and recorded actions, then score against separately acquired final evidence."""
    manifest_path=Path(manifest_path)
    raw=manifest_path.read_bytes()
    manifest=_json(raw)
    if not isinstance(manifest,dict) or manifest.get('format') not in (FORMAT, cohort_scale.FORMAT, retare.FORMAT):
        raise ValueError(f"expected manifest format {FORMAT}, {cohort_scale.FORMAT} or {retare.FORMAT}")
    uses_scale = manifest['format'] != FORMAT
    if uses_scale != ('closing_scale' in manifest):
        raise ValueError('a shared closing scale requires audit format 2 or 3 and a closing_scale file')
    source=_name(manifest['source'],'audit source')
    policies=_names(manifest['policies'],'policy names')
    batches={}
    for b in manifest['batches']:
        rid=_name(b['run_id'],'batch ID')
        if rid in batches:
            raise ValueError(f"duplicate audit batch {rid}")
        if not isinstance(b['plans'],dict) or set(b['plans'])-set(policies):
            raise ValueError(f"unknown policy in plans for {rid}")
        batches[rid]=dict(run_id=rid,limit=_limit(b['limit']),deadline=_seconds(b['deadline_s'],'batch deadline'),
                          targets=_names(b['target_labels'],'target labels'),plans=b['plans'])
    if not batches:
        raise ValueError("the audit requires at least one batch")
    root=manifest_path.parent
    paths={key:(root/_name(manifest[key],key)).resolve() for key in ('roster','logs','reference')}
    if uses_scale:
        paths['closing_scale'] = (root/_name(manifest['closing_scale'],'closing scale path')).resolve()
    if len(set(paths.values()))!=len(paths):
        raise ValueError("roster, review logs and final references require separate files")
    hashes={'manifest':sha256(raw).hexdigest()}
    def table(key,columns):
        data=paths[key].read_bytes()
        hashes[key]=sha256(data).hexdigest()
        fields,rows=read_table_stream(StringIO(data.decode('utf-8-sig'),newline=''),columns,paths[key].name)
        return fields,rows
    _,roster_rows=table('roster',('run_id','object_id'))
    roster={rid:set() for rid in batches}
    for row in roster_rows:
        rid,oid=row['run_id'],_name(row['object_id'],'roster object')
        if rid not in roster or oid in roster[rid]:
            raise ValueError(f"unknown batch or duplicate roster entry {rid}/{oid}")
        roster[rid].add(oid)
    if any(not members for members in roster.values()):
        raise ValueError("every declared batch must have a nonempty independent roster")

    _,log_rows=table('logs',('run_id','policy','object_id','outlet','start_s','end_s'))
    logs=defaultdict(list)
    for row in log_rows:
        rid,policy=row['run_id'],row['policy']
        if rid not in batches or row['object_id'] not in roster[rid] or policy not in policies or row['outlet'] not in OUTLETS:
            raise ValueError("unknown run, object, policy or outlet in review log")
        logs[rid,policy].append(row)
    replays={}
    for rid,b in batches.items():
        common=None
        material=None
        for policy in policies:
            spec=b['plans'].get(policy)
            plan=None
            nodes={}
            digest=None
            if spec is not None:
                if not isinstance(spec,dict) or 'path' not in spec or set(spec)-{'path','sha256'}:
                    raise ValueError("a plan entry requires path and an optional sha256")
                data=(root/_name(spec['path'],'plan path')).read_bytes()
                digest=sha256(data).hexdigest()
                if 'sha256' in spec and digest!=spec['sha256']:
                    raise ValueError(f"issued plan digest mismatch for {rid}/{policy}")
                plan=_json(data)
                nodes=prepare_plan(plan,b,roster[rid])
                context=[plan[k] for k in SHARED]
                if common is not None and context!=common:
                    raise ValueError(f"paired plans have different starting evidence or timing for {rid}")
                common=context
                if plan['root'] is not None:
                    if material is not None and material!=plan['root']:
                        raise ValueError(f"paired plans disagree on the starting material evidence for {rid}")
                    material=plan['root']
            replay=replay_review(plan,nodes,logs[rid,policy],b['deadline'])
            replay.update(run_id=rid,policy=policy,plan_sha256=digest,
                          hash_pinned=bool(spec and 'sha256' in spec),deadline_s=str(b['deadline']))
            replays[rid,policy]=replay
    # The reference is opened only after every policy has stopped following the operator logs.
    fields,closing=table('reference',('run_id','object_id','outlet','label'))
    if 'mass_kg' not in fields and not {'mass_low_kg','mass_high_kg'}<=set(fields):
        raise ValueError("reference CSV requires mass_kg or mass_low_kg and mass_high_kg")
    if ('mass_low_kg' in fields)!=('mass_high_kg' in fields):
        raise ValueError("reference CSV requires both interval endpoints")
    final={rid:{} for rid in batches}
    for row in closing:
        rid,oid=row['run_id'],row['object_id']
        if rid not in batches or oid not in roster[rid] or oid in final[rid]:
            raise ValueError(f"unknown or duplicate closing record {rid}/{oid}")
        final[rid][oid]=row
    refs=[];reviews=[];steps=[]
    for rid,b in batches.items():
        ref=reference_outcome(roster[rid],final[rid],b['targets'],b['limit'])
        refs.append(dict(run_id=rid,limit=str(b['limit']),target_labels=b['targets'],**ref))
        for policy in policies:
            record=replays[rid,policy]
            grade_review(record,ref,final[rid])
            steps.extend(dict(run_id=rid,policy=policy,**s) for s in record.pop('steps'))
            reviews.append(record)
    if uses_scale:
        data = paths['closing_scale'].read_bytes()
        hashes['closing_scale'] = sha256(data).hexdigest()
        if manifest['format'] == retare.FORMAT:
            key, evaluate = 'retare', retare.analyse
        else:
            key, evaluate = 'shared_scale', cohort_scale.scale_comparison
        scale = evaluate(_json(data), batches, policies, roster, final, replays)
        traces = [{k: record[k] for k in ('run_id','policy',*cohort_scale.TRACE_FIELDS)} for record in reviews]
        return dict(format=manifest['format'], source=source, policies=policies, input_sha256=hashes,
                    reviews=traces, steps=steps, **{key:scale})
    summaries=[];pairs=[]
    for group in ('all',*OUTCOMES):
        selected=[b for b in batches if group=='all' or replays[b,policies[0]]['reference_outcome']==group]
        arms={p:[replays[rid,p] for rid in selected] for p in policies}
        for p in policies:
            summaries.append(dict(policy=p,reference_group=group,**_summary(arms[p])))
        for a,b in combinations(policies,2):
            pairs.append(dict(left=a,right=b,reference_group=group,**_paired(arms[a],arms[b])))
    result=dict(format=FORMAT,source=source,input_sha256=hashes,policies=policies,references=refs,reviews=reviews,
                steps=steps,policy_summary=summaries,paired_comparisons=pairs)
    if all_batches:
        result['all_batches']=all_batch_results(batches,policies,roster,final,replays,refs)
    return result


def save_review_audit(folder, result):
    folder=Path(folder)
    write_json(folder/'audit.json',result)
    tables={
        'reference_results':('references',('run_id','limit','target_labels','status','outcome','fraction_min','fraction_max',
                                          'roster_size','recorded_objects','missing_objects')),
        'batch_reviews':('reviews',('run_id','policy','status','decision','reference_status','reference_outcome','grade',
                                   'correct_by_cutoff','correct_lower','correct_upper','reachable_decisions','deadline_s','start_elapsed_s','terminal_elapsed_s','terminal_node',
                                   'next_expected_id','matched_steps','recorded_steps','recorded_active_s','recorded_active_by_cutoff_s',
                                   'matched_outlets_compared','matched_outlet_conflicts','plan_status','hash_pinned','plan_sha256')),
        'review_steps':('steps',('run_id','policy','step','expected_id','observed_id','read_outlet','reference_outlet',
                                'outlet_agreement','work_start_s','work_end_s','disposition')),
        'policy_summary':('policy_summary',('policy','reference_group',*SUMMARY)),
        'paired_comparisons':('paired_comparisons',('left','right','reference_group',*PAIR))}
    if 'shared_scale' in result or 'retare' in result:
        tables = {'batch_reviews': ('reviews', ('run_id','policy',*cohort_scale.TRACE_FIELDS)),
                  'review_steps': tables['review_steps']}
        if 'retare' in result:
            retare.save_tables(folder, result['retare'])
        else:
            cohort_scale.save_scale_tables(folder, result['shared_scale'])
    for name,(key,columns) in tables.items():
        rows=({k:json.dumps(v,ensure_ascii=False) if isinstance(v,list) else v for k,v in row.items()} for row in result[key])
        write_csv(folder/(name+'.csv'),columns,rows)

    if 'all_batches' in result:
        save_all_batch_tables(folder,result['all_batches'])

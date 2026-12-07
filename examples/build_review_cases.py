"""Issue two checklists for eight synthetic batches, then construct the closing evidence separately."""
import argparse
from dataclasses import replace
from fractions import Fraction as F
from hashlib import sha256
from pathlib import Path

from ganguereplay import Config, plan_deadline_checks
from ganguereplay.files import (load_outlet_events, load_outlet_weighing, load_reference, new_output,
                               read_csv, read_json, write_csv, write_json)

EX=Path(__file__).resolve().parent
SCENE=EX/'inspection_adaptive'
POLICIES=['coverage','above4']


def build(out):
    timing=read_json(SCENE/'branch_scenarios.json')
    cfg=Config(**read_json(SCENE/'config.json'))
    inputs=load_reference(SCENE)
    batches=[];roster=[]
    (out/'issued').mkdir()
    for i in range(1,9):
        run=f'BLIND-{i:02d}'
        rows=[replace(obj,run_id=run) for obj in inputs]
        events=[replace(e,run_id=run) for e in load_outlet_events(SCENE)]
        weighing=replace(load_outlet_weighing(SCENE),run_id=run)
        policy_files={}
        for p in POLICIES:
            rules=None if p=='coverage' else {**read_json(SCENE/'priority_above4.json'),'run_id':run}
            q=plan_deadline_checks(rows,events,cfg,limit='3/5',deadline_s=6,timing={**timing,'run_id':run},
                                   weighing=weighing,priorities=rules)
            path=Path('issued')/(run+'_'+p+'.json')
            write_json(out/path,q)
            policy_files[p]=dict(path=path.as_posix(),sha256=sha256((out/path).read_bytes()).hexdigest())
        batches.append(dict(run_id=run,deadline_s='6',limit='3/5',target_labels=['gangue'],plans=policy_files))
        roster.extend(dict(run_id=run,object_id=x.id) for x in rows)
    write_csv(out/'roster.csv',('run_id','object_id'),roster)
    cases=read_csv(EX/'inspection_results/adaptive_worlds.csv',('rejected_ids',))
    for variant in ('complete','disrupted'):
        closing=[];logs=[]
        for n,(b,case) in enumerate(zip(batches,cases,strict=True),1):
            rid=b['run_id'];rejected=case['rejected_ids'].split(',')
            for obj in inputs:
                if variant=='disrupted' and n==3 and obj.id=='A':
                    continue
                outflow='reject' if obj.id in rejected else 'product'
                lo=hi=str(F(str(obj.mass_kg)))
                if variant=='disrupted' and n==5 and obj.id=='D':
                    lo,hi='14/5','16/5'
                closing.append(dict(run_id=rid,object_id=obj.id,outlet=outflow,label=obj.label,mass_low_kg=lo,mass_high_kg=hi))
            # Independent test script for the issued branches. These are generated
            # stopwatch records, not site measurements or paths read from the plans.
            station=timing['scenarios']['station_1' if n%2 else 'station_2']
            for policy in POLICIES:
                sequence=['A'] if policy=='above4' else (['D'] if 'D' in rejected else ['D','B'])
                if variant=='disrupted' and n==1 and policy=='coverage':
                    sequence=[]
                if variant=='disrupted' and n==2 and policy=='above4':
                    sequence=['C']
                if variant=='disrupted' and n==6 and policy=='coverage':
                    sequence=['D']
                t=F(0);opened=set()
                for oid in sequence:
                    outlet='reject' if oid in rejected else 'product'
                    if variant=='disrupted' and n==6 and policy=='coverage':
                        outlet='reject'
                    check=station['checks'][oid];sid=check['source_id']
                    ready=t+(0 if sid in opened else station['open_s'][sid]);end=ready+check[outlet+'_s']
                    work_end=F(6001,1000) if variant=='disrupted' and n==8 and policy=='above4' else end
                    logs.append(dict(run_id=rid,policy=policy,object_id=oid,outlet=outlet,work_start_s=str(t),start_s=str(t),
                                     ready_s=str(ready),end_s=str(end),work_end_s=str(work_end)))
                    t=work_end;opened.add(sid)
        write_csv(out/('closing_'+variant+'.csv'),tuple(closing[0]),closing)
        write_csv(out/('logs_'+variant+'.csv'),tuple(logs[0]),logs)
        write_json(out/(variant+'.json'),dict(format='ganguereplay-review-audit-1',source=
            'Synthetic six-piece batches. Each feasible routing is represented once. Review logs and final measurements are constructed. Variant: '+variant,
            roster='roster.csv',reference='closing_'+variant+'.csv',logs='logs_'+variant+'.csv',policies=POLICIES,batches=batches))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('output',type=Path)
    with new_output(parser.parse_args().output) as stage:
        build(stage)

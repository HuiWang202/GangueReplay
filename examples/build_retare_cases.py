"""Build matched handover audits with a documented reset between or within batches."""
import argparse
from copy import deepcopy
from pathlib import Path
from ganguereplay.files import new_output, read_csv, read_json, write_csv, write_json

EX = Path(__file__).resolve().parent
SOURCE = EX/'cohort_scale_cases'
CASES = ('one_tare','reset','opposite_checks','same_direction','same_session_conflict',
         'spanning','spanning_after_check','spanning_boundary','spanning_below','residual_reset')


def standard(name, indication):
    return dict(check_id=name, indicated_kg=indication, reference_kg=['2.000','2.000'])


def build(folder):
    base = read_json(SOURCE/'session.json')
    for key in ('roster','logs','reference'):
        base[key] = '../cohort_scale_cases/'+base[key]
    for b in base['batches']:
        for plan in b['plans'].values():
            plan['path'] = '../cohort_scale_cases/'+plan['path']
    instrument = read_json(SOURCE/'scale_session.json')
    closing = read_csv(SOURCE/'closing.csv',('run_id','object_id'))
    for r in closing:
        if (r['run_id'],r['object_id'])==('BLIND-06','G0'):
            r.update(mass_low_kg='',mass_high_kg='')
    write_csv(folder/'spanning_closing.csv',tuple(closing[0]),closing)
    for cutoff,mass in [('boundary','901/150'),('below','6.006')]:
        updated=deepcopy(closing)
        for r in updated:
            if (r['run_id'],r['object_id'])==('BLIND-06','K0'):
                r.update(mass_low_kg=mass,mass_high_kg=mass)
        write_csv(folder/('spanning_'+cutoff+'.csv'),tuple(updated[0]),updated)
    for name in CASES:
        m = deepcopy(base)
        first,second = deepcopy(instrument),deepcopy(instrument)
        first.update(session_id='T1',source='Synthetic closing scale before recorded tare reset',readings=first['readings'][:1])
        second.update(session_id='T2',source='Synthetic closing scale after recorded tare reset',readings=second['readings'][1:])
        parts=[first,second]
        if name=='one_tare':
            parts=[deepcopy(instrument)]
        elif name=='residual_reset':
            for s in parts:s['repeatability_kg']='0.005'
        elif name in ('opposite_checks','same_direction','same_session_conflict'):
            a=standard('REF-N','2.010' if name!='same_direction' else '1.990')
            b=standard('REF-P','1.990')
            if name=='same_session_conflict':
                first['checks']=[a,b]
            else:
                first['checks'],second['checks']=[a],[b]
        elif name.startswith('spanning'):
            first['readings'][0]['indicated_kg']='5.990'
            second['readings'].append(dict(run_id='BLIND-06',object_id='G0',indicated_kg='3.000'))
            m['reference']='spanning_closing.csv'
            if name!='spanning':
                second['checks']=[standard('AFTER','1.990')]
            if name in ('spanning_below','spanning_boundary'):
                m['reference']=name+'.csv'
        m.update(format='ganguereplay-review-audit-3', closing_scale='scale_'+name+'.json',
                 source='Synthetic matched tare-reset audit. Same frozen trees and operator logs in every case: '+name)
        write_json(folder/m['closing_scale'],dict(sessions=parts))
        write_json(folder/(name+'.json'),m)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('output',type=Path)
    with new_output(p.parse_args().output) as target:build(target)

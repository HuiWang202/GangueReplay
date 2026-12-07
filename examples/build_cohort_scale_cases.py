"""Prepare the declared two-batch synthetic closing-scale study from four frozen checklists."""
import argparse
from copy import deepcopy
from pathlib import Path
import shutil

from ganguereplay.files import new_output, read_csv, read_json, write_csv, write_json

SOURCE = Path(__file__).resolve().parent / 'enrolled_cases'
CASES = ('session', 'positive_check', 'zero_check', 'residual', 'checked_residual', 'within_batch', 'conflict')


def check(name, indication, lower, upper):
    return dict(check_id=name, indicated_kg=indication, reference_kg=[lower, upper])


def build(folder):
    manifest = read_json(SOURCE / 'uncertain.json')
    shutil.copytree(SOURCE / 'issued', folder / 'issued')
    shutil.copyfile(SOURCE / 'roster.csv', folder / 'roster.csv')
    # Both D-first reviewers now read reject and stop. Both A-first logs and the
    # batch-06 D-first log are the original synthetic records.
    logs = read_csv(SOURCE / 'logs.csv', ('run_id', 'policy', 'object_id'))
    d06 = next(r for r in logs if r['run_id'] == 'BLIND-06' and r['policy'] == 'coverage')
    logs = [r for r in logs if (r['run_id'], r['policy']) != ('BLIND-07', 'coverage')]
    logs.append(dict(d06, run_id='BLIND-07'))
    write_csv(folder / 'logs.csv', tuple(d06), logs)
    closing = read_csv(SOURCE / 'closing_uncertain.csv', ('run_id', 'object_id'))
    indexed = {(r['run_id'], r['object_id']): r for r in closing}
    for key in [('BLIND-06', 'K0'), ('BLIND-07', 'G0')]:
        indexed[key].update(mass_low_kg='', mass_high_kg='')
    indexed['BLIND-07', 'K0'].update(mass_low_kg='16/3', mass_high_kg='16/3')
    write_csv(folder / 'closing.csv', tuple(closing[0]), closing)
    evidence = dict(session_id='HANDOVER-1', scale_id='SCALE-A', source='Synthetic common tare and independent reference',
                    correction_kg=['-0.020', '0.020'], repeatability_kg='0', checks=[],
                    readings=[dict(run_id='BLIND-06', object_id='K0', indicated_kg='6.000'),
                              dict(run_id='BLIND-07', object_id='G0', indicated_kg='3.000')])
    manifest.update(format='ganguereplay-review-audit-2', reference='closing.csv',
                    source='Synthetic two-batch shared-scale experiment, using existing signed-off six-second checklists.')
    for name in CASES:
        cfg, m = deepcopy(evidence), deepcopy(manifest)
        if name in ('residual', 'checked_residual'):
            cfg['repeatability_kg'] = '0.005'
        if name == 'positive_check':
            cfg['checks'] = [check('REF-2', '1.990', '1.998', '2.002')]
        elif name == 'zero_check':
            cfg['checks'] = [check('REF-2', '2.000', '2.000', '2.000')]
        elif name == 'checked_residual':
            cfg['checks'] = [check('REF-2', '1.985', '2.000', '2.000')]
        elif name == 'conflict':
            cfg['checks'] = [check('REF-P', '1.990', '2.000', '2.000'), check('REF-N', '2.010', '2.000', '2.000')]
        elif name == 'within_batch':
            m['batches'] = m['batches'][:1]
            first = [dict(r) for r in closing if r['run_id'] == 'BLIND-06']
            for r in first:
                if r['object_id']=='G0':
                    r.update(mass_low_kg='', mass_high_kg='')
            write_csv(folder / 'closing_one.csv', tuple(first[0]), first)
            for field, rows in [('roster', read_csv(SOURCE / 'roster.csv', ('run_id','object_id'))), ('logs',logs)]:
                write_csv(folder / (field+'_one.csv'), tuple(rows[0]), (r for r in rows if r['run_id']=='BLIND-06'))
                m[field] = field + '_one.csv'
            m['reference'] = 'closing_one.csv'
            cfg['readings']=[dict(run_id='BLIND-06', object_id='K0', indicated_kg='5.990'),
                             dict(run_id='BLIND-06', object_id='G0', indicated_kg='3.000')]
        m['closing_scale'] = 'scale_' + name + '.json'
        write_json(folder / m['closing_scale'], cfg)
        write_json(folder / (name + '.json'), m)
    # Matched control: restore the unchanged v0.23 operator logs and keep every
    # physical record, scale setting and issued tree from the common-tare case.
    shutil.copyfile(SOURCE / 'logs.csv', folder / 'logs_original.csv')
    write_json(folder / 'original_logs.json', dict(manifest, logs='logs_original.csv',
               closing_scale='scale_session.json', source='Same synthetic common-tare case with the original BLIND-06/07 operator logs.'))
    # The legacy comparison is replayable with v0.23 using independent marginal
    # intervals constructed from exactly the same two scale indications and prior.
    independent = deepcopy(closing)
    for r in independent:
        key = r['run_id'], r['object_id']
        if key in [('BLIND-06','K0'), ('BLIND-07','G0')]:
            r['mass_low_kg'], r['mass_high_kg'] = ('5.980','6.020') if key[0]=='BLIND-06' else ('2.980','3.020')
    write_csv(folder / 'closing_independent.csv', tuple(closing[0]), independent)
    write_json(folder / 'independent.json', dict(manifest, format='ganguereplay-review-audit-1',
               reference='closing_independent.csv', source='Same synthetic handovers with independent mass ranges.'))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    with new_output(parser.parse_args().output) as target:
        build(target)

"""Construct two declared synthetic batches from the existing blinded review inputs."""
from argparse import ArgumentParser
from pathlib import Path
import shutil

from ganguereplay.files import new_output, read_csv, read_json, write_csv, write_json

EX = Path(__file__).resolve().parent
SOURCE = EX/'review_cohort'
RUNS = ('BLIND-06','BLIND-07')


def build(out):
    base=read_json(SOURCE/'disrupted.json')
    batches=[b for b in base['batches'] if b['run_id'] in RUNS]
    (out/'issued').mkdir()
    for b in batches:
        for spec in b['plans'].values():
            shutil.copyfile(SOURCE/spec['path'],out/spec['path'])
    for key in ('roster','logs'):
        rows=[r for r in read_csv(SOURCE/base[key],('run_id',)) if r['run_id'] in RUNS]
        write_csv(out/(key+'.csv'),tuple(rows[0]),rows)
    original=[r for r in read_csv(SOURCE/base['reference'],('run_id',)) if r['run_id'] in RUNS]
    for variant in ('uncertain','lighter','boundary','straddling','missing_outlet'):
        rows=[r.copy() for r in original]
        for r in rows:
            rid,oid=r['run_id'],r['object_id']
            if oid=='K0':
                lo,hi=(('1','7') if rid==RUNS[0] else ('5','6'))
                if rid==RUNS[0]:
                    if variant=='lighter':lo=hi='599/100'
                    if variant=='boundary':lo=hi='6'
                    if variant=='straddling':lo,hi='599/100','601/100'
                    if variant=='missing_outlet':lo=hi='1'
                r.update(mass_low_kg=lo,mass_high_kg=hi)
            if rid==RUNS[0] and oid=='B' and variant=='missing_outlet':
                r['outlet']=''
        write_csv(out/('closing_'+variant+'.csv'),tuple(rows[0]),rows)
        write_json(out/(variant+'.json'),dict(format=base['format'],policies=base['policies'],batches=batches,
                    roster='roster.csv',logs='logs.csv',reference='closing_'+variant+'.csv',
                    source='Synthetic two-batch sensitivity experiment using frozen BLIND-06/07 plans and disrupted logs. Closing measurements: '+variant))


if __name__=='__main__':
    parser=ArgumentParser(description=__doc__)
    parser.add_argument('output',type=Path)
    with new_output(parser.parse_args().output) as folder:
        build(folder)

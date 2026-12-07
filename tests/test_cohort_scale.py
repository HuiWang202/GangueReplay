import contextlib
import csv
import hashlib
import io
import json
from fractions import Fraction as F
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from ganguereplay import audit_reviews
from ganguereplay.cli import main
from ganguereplay.cohort_scale import scale_comparison
from ganguereplay.priority import OUTCOMES

EX = Path(__file__).resolve().parents[1]/'examples'
CASES = EX/'cohort_scale_cases'
ABOVE, WITHIN, EMPTY = OUTCOMES


def fixture(name):
    return audit_reviews(CASES/(name+'.json'))


def model(items=None, reading='3', limit='3/5', modify=None):
    if items is None:
        items={'p':dict(label='gangue',outlet='product'), 'q':dict(label='coal',outlet='product',mass_kg='2')}
    cfg=dict(session_id='shift',scale_id='S',source='test',correction_kg=['-.25','.25'],readings=[
        dict(run_id='r',object_id='p',indicated_kg=reading)])
    if modify:modify(cfg)
    pairs={('r','L'):dict(status='classified',decision=WITHIN,reachable_decisions=[WITHIN]),
           ('r','R'):dict(status='classified',decision=ABOVE,reachable_decisions=[ABOVE])}
    return scale_comparison(cfg,{'r':dict(limit=F(limit),targets=['gangue'])},['L','R'],
                            {'r':set(items)},{'r':items},pairs)


def selected(rows, x):
    x=F(x)
    hits=[r for r in rows if (F(r['low_kg'])<x or (F(r['low_kg'])==x and r['low_inclusive']))
                          and (F(r['high_kg'])>x or (F(r['high_kg'])==x and r['high_inclusive']))]
    assert len(hits)==1
    return hits[0]


def differences(row):
    return list(range(row['difference_min'],row['difference_max']+1,row['difference_stride'] or 1))


class SharedScaleCases(unittest.TestCase):
    def test_batchwise_and_piecewise_relaxations(self):
        q=fixture('session')['shared_scale']['pairs'][0]
        self.assertEqual((q['independent_piece_differences'],q['independent_batch_differences']),([-2,0,2],[-2,0,2]))
        self.assertEqual((q['attainable_differences'],q['difference_rates']),([-2,0],['-1','0']))

    def test_equality_is_an_isolated_point(self):
        rows=fixture('session')['shared_scale']['pair_regions']
        self.assertEqual(len(rows),3)
        self.assertEqual([differences(selected(rows,x)) for x in ('-1/10000000000000000000','0','1/10000000000000000000')],[[0],[-2],[0]])

    def test_zero_check_collapses_domain(self):
        q=fixture('zero_check')['shared_scale']
        self.assertEqual(q['admissible_kg'],['0','0'])
        self.assertEqual(q['pairs'][0]['attainable_differences'],[-2])
        self.assertFalse(q['pairs'][0]['tie_possible'])

    def test_positive_check_pins_tie(self):
        q=fixture('positive_check')['shared_scale']
        self.assertEqual(q['admissible_kg'],['1/125','3/250'])
        self.assertEqual(q['pairs'][0]['orderings'],['tie'])

    def test_residual_interior_restores_leader(self):
        q=fixture('residual')['shared_scale']
        self.assertEqual(differences(selected(q['pair_regions'],'0')),[-2,0,2])

    def test_residual_endpoint_treatment(self):
        rows=fixture('residual')['shared_scale']['pair_regions']
        for x in ('-1/200','1/200'):
            self.assertEqual(differences(selected(rows,x)),[-2,0])
        for x in ('-1/50','1/50'):
            self.assertEqual(differences(selected(rows,x)),[0])

    def test_reference_weighing_takes_same_residual(self):
        q=fixture('checked_residual')['shared_scale']
        self.assertEqual((q['admissible_kg'],q['pairs'][0]['attainable_differences']),(['1/100','1/50'],[0]))

    def test_shared_pieces_within_one_batch(self):
        p=fixture('within_batch')['shared_scale']['pairs'][0]
        self.assertEqual((p['independent_piece_differences'],p['independent_batch_differences'],p['attainable_differences']),([-1,1],[1],[1]))

    def test_conflict_returns_separate_sources(self):
        q=fixture('conflict')['shared_scale']
        self.assertIsNone(q['admissible_kg'])
        self.assertEqual((q['conflict']['lower_from']['id'],q['conflict']['upper_from']['id'],q['conflict']['gap_kg']),('REF-P','REF-N','1/50'))
        self.assertFalse(q['pairs'] or q['batch_regions'] or q['pair_regions'])

    def test_conflict_keeps_observed_paths(self):
        ordinary=fixture('session')
        conflict=fixture('conflict')
        self.assertEqual((ordinary['reviews'],ordinary['steps']),(conflict['reviews'],conflict['steps']))

    def test_input_hash_and_frozen_tree(self):
        q=fixture('session')
        self.assertEqual(q['input_sha256']['closing_scale'],hashlib.sha256((CASES/'scale_session.json').read_bytes()).hexdigest())
        self.assertTrue(all(r['hash_pinned'] for r in q['reviews']))

    def test_explicit_full_enrolment(self):
        path=CASES/'session.json'
        self.assertEqual(audit_reviews(path),audit_reviews(path,all_batches=True))

    def test_marginal_measurements_exported(self):
        rows=fixture('residual')['shared_scale']['readings']
        self.assertEqual((rows[0]['marginal_low_kg'],rows[0]['marginal_high_kg']),('239/40','241/40'))

    def test_restoring_original_operator_log_holds_scale_evidence_fixed(self):
        full=fixture('session')
        control=fixture('original_logs')
        self.assertEqual(full['input_sha256']['closing_scale'], control['input_sha256']['closing_scale'])
        self.assertEqual(full['input_sha256']['reference'], control['input_sha256']['reference'])
        self.assertEqual(full['shared_scale']['batch_regions'],control['shared_scale']['batch_regions'])
        self.assertEqual(control['shared_scale']['pairs'][0]['attainable_differences'], [-1,1])
        exact=selected(control['shared_scale']['pair_regions'],'0')
        self.assertEqual(differences(exact),[-1])

    def test_legacy_refusal_to_silently_ignore_scale(self):
        d=json.loads((CASES/'session.json').read_text())
        d['format']='ganguereplay-review-audit-1'
        with TemporaryDirectory() as temp:
            p=Path(temp)/'input.json';p.write_text(json.dumps(d))
            with self.assertRaisesRegex(ValueError,'closing_scale'):audit_reviews(p)

    def test_version_two_requires_scale_file(self):
        d=json.loads((CASES/'session.json').read_text());del d['closing_scale']
        with TemporaryDirectory() as temp:
            p=Path(temp)/'input.json';p.write_text(json.dumps(d))
            with self.assertRaisesRegex(ValueError,'closing_scale'):audit_reviews(p)

    def test_cli_uses_normal_entry_point(self):
        with TemporaryDirectory() as temp, contextlib.redirect_stdout(io.StringIO()):
            dest=Path(temp)/'audit'
            main(['audit-reviews',str(CASES/'session.json'),str(dest)])
            self.assertEqual(len(list(dest.iterdir())),8)
            with (dest/'scale_comparisons.csv').open() as f:r=next(csv.DictReader(f))
            self.assertEqual(json.loads(r['attainable_differences']),[-2,0])

    def test_reject_aliased_evidence_file(self):
        d=json.loads((CASES/'session.json').read_text());d['closing_scale']=d['logs']
        with TemporaryDirectory() as temp:
            p=Path(temp)/'input.json';p.write_text(json.dumps(d))
            with self.assertRaisesRegex(ValueError,'separate files'):audit_reviews(p)


class ClosingCalibration(unittest.TestCase):
    def test_fixed_positive_mass_removes_nonpositive_domain(self):
        s=model({'p':dict(label='gangue',outlet='product',mass_kg='0.1')},reading='0.2')
        self.assertEqual(s['admissible_kg'],['-1/10','-1/10'])

    def test_physical_positive_guard(self):
        with self.assertRaisesRegex(ValueError,'positive'):model(reading='.1')

    def test_rejects_negative_residual(self):
        with self.assertRaises(ValueError):model(modify=lambda d:d.update(repeatability_kg='-1'))

    def test_unknown_object_rejected(self):
        with self.assertRaisesRegex(ValueError,'roster'):model(modify=lambda d:d['readings'][0].update(object_id='absent'))

    def test_unknown_batch_rejected(self):
        with self.assertRaisesRegex(ValueError,'roster'):model(modify=lambda d:d['readings'][0].update(run_id='other'))

    def test_duplicate_reading_rejected(self):
        with self.assertRaisesRegex(ValueError,'duplicate'):model(modify=lambda d:d['readings'].append(dict(d['readings'][0])))

    def test_nonfinite_indication(self):
        with self.assertRaisesRegex(ValueError,'finite'):model(reading='NaN')

    def test_rejects_unknown_model_key(self):
        with self.assertRaisesRegex(ValueError,'fields'):model(modify=lambda d:d.update(scale_drift='0.02'))

    def test_nonlist_checks(self):
        with self.assertRaisesRegex(ValueError,'list'):model(modify=lambda d:d.update(checks={}))

    def test_empty_readings(self):
        with self.assertRaisesRegex(ValueError,'nonempty'):model(modify=lambda d:d.update(readings=[]))

    def test_equalities_at_exact_nondecimal_rational(self):
        items={'p':dict(outlet='product',label='coal'), 'q':dict(outlet='product',label='gangue',mass_kg='10/3')}
        q=model(items,reading='2',limit='3/5')
        self.assertEqual(selected(q['batch_regions'],'2/9')['outcomes'],[WITHIN])
        self.assertEqual(selected(q['batch_regions'],'2/9') ['low_kg'],'2/9')

    def test_optional_exit_and_label_allow_empty_and_both_classes(self):
        q=model({'p':dict(outlet='',label='')})
        self.assertEqual(q['batch_regions'][0]['outcomes'],list(OUTCOMES))
        self.assertEqual(len(q['batch_regions']),1)

    def test_empty_is_distinct_from_equality(self):
        q=model({'p':dict(outlet='reject',label='gangue')})
        self.assertEqual(q['batch_regions'][0]['outcomes'],[EMPTY])
        self.assertIsNone(q['batch_regions'][0]['sample_surplus_min_kg'])

    def test_untagged_unknown_mass_zero_limit(self):
        q=model({'p':dict(outlet='reject',label='coal'),'u':dict(outlet='product',label='gangue')},limit='0')
        row=q['batch_regions'][0]
        self.assertEqual((row['outcomes'],row['sample_surplus_min_kg'],row['sample_min_attained'],row['sample_surplus_max_kg']),([ABOVE],'0',False,'inf'))

    def test_untagged_unknown_mass_unit_limit(self):
        q=model({'p':dict(outlet='',label='gangue'),'u':dict(outlet='product',label='coal')},limit='1')
        row=q['batch_regions'][0]
        self.assertEqual((row['outcomes'],row['sample_surplus_max_kg'],row['sample_max_attained']),([WITHIN],'0',False))

    def test_absolute_check_can_come_from_reject(self):
        q=model({'p':dict(outlet='reject',label='coal',mass_kg='3.125'),'u':dict(outlet='product',label='gangue',mass_kg='1')})
        self.assertEqual(q['admissible_kg'],['1/8','1/8'])
        r=next(v for v in q['constraints'] if v['kind']=='absolute_piece_mass')
        self.assertEqual((r['run_id'],r['object_id']),('r','p'))

    def test_absolute_row_contradiction(self):
        q=model({'p':dict(outlet='product',label='gangue',mass_kg='9')})
        self.assertEqual(q['status'],'inconsistent_correction')
        self.assertEqual(q['conflict']['lower_from']['kind'],'absolute_piece_mass')

    def test_clipping_changes_mass_slope(self):
        q=model({'p':dict(outlet='product',label='gangue',mass_low_kg='2.95',mass_high_kg='3.05'),
                 'q':dict(outlet='product',label='coal',mass_kg='2')},modify=lambda d:d.update(repeatability_kg='.05'))
        self.assertEqual(q['admissible_kg'],['-1/10','1/10'])
        self.assertEqual(selected(q['batch_regions'],'-1/20')['outcomes'],[WITHIN])
        self.assertEqual(selected(q['batch_regions'],'1/20')['outcomes'],[ABOVE,WITHIN])
        self.assertEqual(selected(q['batch_regions'],'3/40')['outcomes'],[ABOVE])

    def test_unobserved_suffix_is_conditioned_on_final_grade(self):
        rid='r';spec=dict(session_id='x',scale_id='s',source='bench',correction_kg=['0','0'],readings=[
            dict(run_id=rid,object_id='p',indicated_kg='1')])
        row=dict(outlet='product',label='coal')
        pair={('r','left'):dict(status='deferred',reachable_decisions=[]),
              ('r','right'):dict(status='missing_step',reachable_decisions=[ABOVE])}
        q=scale_comparison(spec,{rid:dict(limit=F('3/5'),targets=['gangue'])},['left','right'],
                           {rid:{'p'}},{rid:{'p':row}},pair)
        self.assertEqual(q['pairs'][0]['attainable_differences'],[0])

    def test_three_policies_keep_manifest_sign(self):
        rid='r';spec=dict(session_id='x',scale_id='s',source='bench',correction_kg=['0','0'],readings=[
            dict(run_id=rid,object_id='p',indicated_kg='1')])
        policies=['w','a','b'];replays={(rid,k):dict(status='classified',decision=v,reachable_decisions=[v])
                                       for k,v in zip(policies,(WITHIN,ABOVE,ABOVE),strict=True)}
        q=scale_comparison(spec,{rid:dict(limit=F(0),targets=['g'])},policies,{rid:{'p'}},
                           {rid:{'p':dict(outlet='product',label='g')}},replays)
        self.assertEqual([(v['left'],v['right'],v['attainable_differences']) for v in q['pairs']],
                         [('w','a',[1]),('w','b',[1]),('a','b',[0])])

    def test_duplicate_calibration_identifier(self):
        check=dict(check_id='same',indicated_kg='1',reference_kg=['1','1'])
        with self.assertRaisesRegex(ValueError,'duplicate scale check'):
            model(modify=lambda d:d.update(checks=[check,dict(check)]))

    def test_cli_invalid_input_leaves_output_available_for_retry(self):
        d=json.loads((CASES/'session.json').read_text())
        for key in ('logs','roster','reference'):
            d[key]=str(CASES/d[key])
        for b in d['batches']:
            for s in b['plans'].values():s['path']=str(CASES/s['path'])
        with TemporaryDirectory() as temp, contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
            root=Path(temp);p=root/'manifest.json';dest=root/'output'
            bad=root/'bad.json';bad.write_text('{}')
            d['closing_scale']=str(bad);p.write_text(json.dumps(d))
            with self.assertRaises(SystemExit):main(['audit-reviews',str(p),str(dest)])
            self.assertFalse(dest.exists())
            d['closing_scale']=str(CASES/'scale_session.json');p.write_text(json.dumps(d))
            main(['audit-reviews',str(p),str(dest)])
            self.assertTrue((dest/'scale_comparisons.csv').is_file())

    def test_identical_changes_skip_the_middle_difference(self):
        self.assertEqual(self.two_batches('3')['pairs'][0]['attainable_differences'],[-2,2])

    def test_tiny_separation_preserves_open_interval(self):
        q=self.two_batches('3.000000000000000001')
        self.assertEqual(q['pairs'][0]['attainable_differences'],[-2,0,2])
        self.assertEqual(differences(selected(q['pair_regions'],'-1/2000000000000000000')),[0])
        self.assertEqual(differences(selected(q['pair_regions'],'-1/1000000000000000000')),[-2])

    @staticmethod
    def two_batches(other):
        spec=dict(session_id='s',scale_id='k',source='bench',correction_kg=['-.01','.01'],
                  readings=[dict(run_id=r,object_id='g',indicated_kg=m) for r,m in [('a','3'),('b',other)]])
        batches={r:dict(limit=F('3/5'),targets=['g']) for r in 'ab'}
        final={r:{'g':dict(outlet='product',label='g'), 'k':dict(outlet='product',label='coal',mass_kg='2')} for r in 'ab'}
        replay={(r,p):dict(status='classified',decision=c,reachable_decisions=[c])
                for r in 'ab' for p,c in [('left',WITHIN),('right',ABOVE)]}
        return scale_comparison(spec,batches,['left','right'],{r:set(v) for r,v in final.items()},final,replay)

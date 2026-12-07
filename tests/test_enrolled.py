import contextlib
import csv
import io
import json
import unittest
from fractions import Fraction as F
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory

from ganguereplay import audit_reviews
from ganguereplay.cli import main
from ganguereplay.closing import closing_envelope
from ganguereplay.enrolled import _Margins, _batch_pair, _followups
from ganguereplay.files import read_json
from ganguereplay.priority import OUTCOMES

EX=Path(__file__).resolve().parents[1]/'examples'
ABOVE,WITHIN,EMPTY=OUTCOMES


def env(rows,limit='3/5',extra=()):
    return closing_envelope(set(rows)|set(extra),rows,{'gangue'},F(limit))


def item(side='product',label='gangue',mass='1',bounds=None):
    r=dict(outlet=side,label=label)
    if bounds:r.update(mass_low_kg=bounds[0],mass_high_kg=bounds[1])
    else:r['mass_kg']=mass
    return r


def audit(name):
    folder='review_cohort' if name in ('complete','disrupted') else 'enrolled_cases'
    return audit_reviews(EX/folder/(name+'.json'),all_batches=True)['all_batches']


def obs(decision):
    return dict(status='classified',decision=decision,reachable_decisions=[decision])


def missing(labels):
    return dict(status='missing_step',decision=None,reachable_decisions=labels)


class ClosingTests(unittest.TestCase):
    def test_absent_row_all_physical_outcomes(self):
        q=env({},extra=('p',))
        self.assertEqual(q['possible_outcomes'],list(OUTCOMES))
        self.assertEqual((q['surplus_min_kg'],q['surplus_max_kg']),('-inf','inf'))
        self.assertFalse(q['surplus_min_attained'] or q['surplus_max_attained'])

    def test_empty_product_does_not_count_as_within(self):
        q=env({'a':item('reject')})
        self.assertEqual(q['possible_outcomes'],[EMPTY])
        self.assertIsNone(q['surplus_min_kg'])

    def test_optional_target_only(self):
        q=env({'x':item('','gangue','')})
        self.assertEqual(q['possible_outcomes'],[ABOVE,EMPTY])
        self.assertEqual((q['surplus_min_kg'],q['surplus_min_attained']),('0',False))

    def test_unknown_positive_mass_cannot_equal_zero(self):
        q=env({'p':item(mass='')},limit='0')
        self.assertEqual(q['possible_outcomes'],[ABOVE])
        self.assertFalse(q['surplus_min_attained'])

    def test_optional_zero_limit_untargeted(self):
        q=env({'p':item('','coal','')},limit='0')
        self.assertEqual(q['possible_outcomes'],[WITHIN,EMPTY])
        self.assertEqual((q['surplus_min_kg'],q['surplus_max_kg']),('0','0'))
        self.assertTrue(q['surplus_min_attained'] and q['surplus_max_attained'])

    def test_limit_one_all_unknown(self):
        self.assertEqual(env({},'1',('x',))['possible_outcomes'],[WITHIN,EMPTY])

    def test_single_optional_no_initial_product(self):
        q=env({'a':item('','coal','4'),'b':item('','coal','2')})
        self.assertEqual((q['surplus_max_kg'],q['surplus_min_kg']),('-6/5','-18/5'))
        self.assertEqual(q['possible_outcomes'],[WITHIN,EMPTY])

    def test_forced_piece_creates_fixed_product(self):
        q=env({'a':item(label='coal',mass='2'),'b':item('','gangue','3')})
        self.assertEqual(q['possible_outcomes'],[WITHIN])
        self.assertEqual((q['surplus_max_kg'],q['surplus_max_attained']),('0',True))

    def test_exact_boundary_can_be_only_within_value(self):
        q=env({'a':item(mass='3'),'b':item(label='coal',bounds=('1','2'))})
        self.assertEqual(q['possible_outcomes'],[ABOVE,WITHIN])
        check=q['sufficient_item_checks'][0]
        self.assertEqual((check['threshold_kg'],check['answers']),('2',{'below':ABOVE,'equal':WITHIN}))

    def test_single_mass_threshold_for_target(self):
        q=env({'a':item(bounds=('1','4')),'b':item(label='coal',mass='2')})
        test=q['sufficient_item_checks'][0]
        self.assertEqual((test['object_id'],test['threshold_kg'],test['answers']['above']),('a','3',ABOVE))

    def test_unmeasured_mass_threshold(self):
        q=env({'a':item(mass='3'),'b':item(label='coal',mass='')})
        test=q['sufficient_item_checks'][0]
        self.assertEqual((test['threshold_kg'],test['mass_max_kg'],test['min_inclusive']),('2','inf',False))

    def test_two_independent_uncertain_masses(self):
        q=env({'a':item(bounds=('1','4')),'b':item(label='coal',bounds=('1','3'))})
        self.assertEqual((q['possible_outcomes'],q['sufficient_item_checks']),([ABOVE,WITHIN],[]))

    def test_outlet_question_distinguishes_empty(self):
        q=env({'b':item('','gangue','1')})
        check=q['sufficient_item_checks'][0]
        self.assertEqual((check['kind'],check['answers']),('outlet',{'product':ABOVE,'reject':EMPTY}))

    def test_label_question(self):
        q=env({'p':item(label='',mass='3')})
        self.assertEqual(q['sufficient_item_checks'][0]['answers'],{'target':ABOVE,'non_target':WITHIN})

    def test_unknown_outlet_can_leave_class_determined(self):
        q=audit('missing_outlet')['closing'][0]
        self.assertEqual((q['legacy_reference_status'],q['outcome_if_unique'],q['surplus_min_kg']),('missing_outlet',ABOVE,'11/5'))

    def test_large_rational_mass_near_limit(self):
        n=10**65
        q=env({'a':item(mass=str(3*n)),'b':item(label='coal',mass=str(2*n-1))})
        self.assertEqual((q['possible_outcomes'],q['surplus_min_kg']),([ABOVE],'3/5'))

    def test_unknown_role_ignores_roster_labels(self):
        q=env({'a':item('product','','2')})
        self.assertEqual(q['possible_outcomes'],[ABOVE,WITHIN])

    def test_no_mutation_on_conditioning(self):
        r={'b':item('','coal','2'),'a':item('product','gangue','3/2')}
        before=json.dumps(r,sort_keys=True)
        env(r)
        self.assertEqual(json.dumps(r,sort_keys=True),before)


class DifferenceTests(unittest.TestCase):
    def test_opposite_observed_decisions_exclude_tie(self):
        q=_batch_pair(obs(ABOVE),obs(WITHIN),(ABOVE,WITHIN))
        self.assertEqual(q['differences'],[-1,1])
        self.assertEqual(q['min_witness']['reference'],ABOVE)
        self.assertEqual(q['max_witness']['reference'],WITHIN)

    def test_third_class_can_restore_tie(self):
        self.assertEqual(_batch_pair(obs(ABOVE),obs(WITHIN),OUTCOMES)['differences'],[-1,0,1])

    def test_identical_classified_reports_cancel(self):
        q=_batch_pair(obs(ABOVE),obs(ABOVE),(ABOVE,WITHIN))
        self.assertEqual((q['differences'],q['separate_reference_min'],q['separate_reference_max']),([0],-1,1))

    def test_two_missing_runs_distinct_completion(self):
        q=_batch_pair(missing([ABOVE]),missing([ABOVE]),(ABOVE,))
        self.assertEqual(q['differences'],[-1,0,1])

    def test_missing_with_no_possible_decision(self):
        self.assertEqual(_batch_pair(missing([]),missing([]),OUTCOMES)['differences'],[0])

    def test_two_holes_make_even_totals(self):
        a=_Margins().add([-1,1]).add([-1,1]).describe()
        self.assertEqual((a['difference_min'],a['difference_stride'],a['attainable_count'],a['tie_possible']),(-2,2,3,True))

    def test_single_unit_closes_gaps(self):
        a=_Margins().add([-1,1]).add([0,1]).describe()
        self.assertEqual((a['difference_stride'],a['attainable_count']), (1,4))

    def test_reverse_pair_support(self):
        a=obs(ABOVE);b=missing([WITHIN])
        f=_batch_pair(a,b,OUTCOMES);r=_batch_pair(b,a,OUTCOMES)
        self.assertEqual(f['differences'],sorted(-v for v in r['differences']))

    def test_large_parity_without_materializing_totals(self):
        q=_Margins()
        for _ in range(10001):q=q.add([-1,1])
        x=q.describe()
        self.assertEqual((x['difference_min'],x['difference_max'],x['attainable_count'],x['tie_possible']),(-10001,10001,10002,False))

    def test_substitute_one_batch(self):
        m=_Margins().add([-1,1]).add([-1,1]).add([0,1])
        self.assertEqual(m.add([0,1],-1).add([1]).describe()['difference_stride'],2)

    def test_full_cohort_singleton_and_no_positive_rank(self):
        q=audit('complete');p=q['pairs'][0]
        self.assertEqual((p['enrolled'],p['difference_min'],p['difference_max'],p['difference_stride'],q['followups']),(8,-2,-2,0,[]))

    def test_disrupted_changes_denominator(self):
        p=audit('disrupted')['pairs'][0]
        self.assertEqual((p['enrolled'],p['legacy_gradeable'],p['min_difference_per_enrolled'],p['max_difference_per_enrolled']),(8,6,'-1/4','-1/8'))

    def test_ungradable_deferrals_count_as_zero_difference(self):
        q=audit('disrupted')
        for rid in ('BLIND-03','BLIND-05'):
            b=next(x for x in q['batch_pairs'] if x['run_id']==rid)
            self.assertEqual(b['differences'],[0])
            f=next(x for x in q['followups'] if x['run_id']==rid)
            self.assertEqual((f['rank'],f['most_values_removed']),(None,0))

    def test_two_unknown_references_can_exclude_tie(self):
        p=audit('uncertain')['pairs'][0]
        self.assertEqual((p['legacy_gradeable'],p['closing_class_determined'],p['difference_stride'],p['orderings']),(0,0,2,['left_better','right_better']))
        self.assertEqual((p['separate_reference_min'],p['separate_reference_max']),(-2,2))

    def test_one_reweighing_guarantees_direction(self):
        a,b=audit('uncertain')['followups']
        self.assertEqual((a['run_id'],a['rank'],a['guaranteed_values_removed'],a['order_known_after_every_answer']),('BLIND-06',1,1,True))
        self.assertEqual((b['rank'],b['most_values_removed'],b['order_known_after_every_answer']),(None,0,False))
        self.assertEqual(a['sufficient_item_checks'][0]['threshold_kg'],'6')

    def test_narrower_interval_still_straddles_cutoff(self):
        for key in ('difference_min','difference_max','tie_possible','attainable_count'):
            self.assertEqual(audit('uncertain')['pairs'][0][key],audit('straddling')['pairs'][0][key])

    def test_real_weight_exactly_at_threshold(self):
        self.assertEqual(audit('boundary')['pairs'][0]['orderings'],['left_better'])
        self.assertEqual(audit('lighter')['pairs'][0]['orderings'],['right_better'])

    def test_every_endpoint_witness_is_admissible(self):
        for row in audit('disrupted')['batch_pairs']:
            for name,fn in [('min_witness',min),('max_witness',max)]:
                w=row[name];c=row['conditional'][w['reference']]
                self.assertIn(w['left_correct'],c['left_scores']);self.assertIn(w['right_correct'],c['right_scores'])
                self.assertEqual(w['right_correct']-w['left_correct'],fn(row['differences']))


class EntryTests(unittest.TestCase):
    def test_legacy_result_bytewise_identical(self):
        with TemporaryDirectory() as tmp,contextlib.redirect_stdout(io.StringIO()):
            new=Path(tmp)/'old';main(['audit-reviews',str(EX/'review_cohort/disrupted.json'),str(new)])
            self.assertEqual({p.name:p.read_bytes() for p in new.iterdir()},{p.name:p.read_bytes() for p in (EX/'review_disrupted').iterdir()})

    def test_csv_headers_and_full_json(self):
        with TemporaryDirectory() as tmp,contextlib.redirect_stdout(io.StringIO()):
            new=Path(tmp)/'full';main(['audit-reviews',str(EX/'enrolled_cases/uncertain.json'),str(new),'--all-batches'])
            self.assertEqual(len(list(new.iterdir())),10)
            self.assertEqual(read_json(new/'audit.json')['all_batches'],audit('uncertain'))
            with (new/'all_batch_comparisons.csv').open() as stream:r=next(csv.DictReader(stream))
            self.assertEqual((r['difference_stride'],r['tie_possible'],r['legacy_gradeable']),('2','False','0'))

    def test_replay_blind_to_new_closing_scenarios(self):
        previous=None
        for name in ('uncertain','boundary','lighter','missing_outlet','straddling'):
            r=audit_reviews(EX/'enrolled_cases'/(name+'.json'),all_batches=True)
            observed=[(x['run_id'],x['status'],x['decision'],x['terminal_elapsed_s'],x['plan_sha256']) for x in r['reviews']]
            if previous is not None:self.assertEqual(observed,previous)
            previous=observed

    def test_extended_view_leaves_ordinary_grades_untouched(self):
        for name in ('disrupted','complete'):
            p=EX/'review_cohort'/(name+'.json');r=audit_reviews(p,all_batches=True);r.pop('all_batches')
            self.assertEqual(r,audit_reviews(p))

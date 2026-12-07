import contextlib
import csv
import io
import json
import unittest
from copy import deepcopy
from fractions import Fraction as F
from pathlib import Path
from tempfile import TemporaryDirectory

from ganguereplay import audit_reviews
from ganguereplay.cli import main
from ganguereplay.files import read_json, write_csv, write_json
from ganguereplay.review_audit import grade_review, prepare_plan, reference_outcome, replay_review

EX=Path(__file__).resolve().parents[1]/'examples'
CASES=EX/'review_cohort'
IDS={'A','B','C','D','G0','K0'}
BATCH=dict(run_id='BLIND-01',limit=F(3,5),deadline=F(6),targets=['gangue'])


def rows(file):
    with file.open(newline='') as stream:
        return list(csv.DictReader(stream))


def report(kind):
    return audit_reviews(CASES/(kind+'.json'))


def subset(q,**where):
    return next(r for r in q if all(r[k]==v for k,v in where.items()))


def read(oid,outlet,start,end,**extra):
    return dict(object_id=oid,outlet=outlet,start_s=str(start),end_s=str(end),**extra)


def flow(log,side='coverage',plan=None,batch=BATCH):
    q=read_json(CASES/'issued'/('BLIND-01_'+side+'.json')) if plan is None else plan
    return replay_review(q,prepare_plan(q,batch,IDS),log,batch['deadline'])


class ReviewAuditTests(unittest.TestCase):
    def test_complete_matched_table(self):
        q=report('complete');p=q['paired_comparisons'][0]
        self.assertEqual([p[k] for k in ('gradeable','both_known','both_correct','left_only','right_only','neither')],[8,8,2,3,1,2])
        self.assertEqual((p['lower_difference'],p['upper_difference'],p['mean_elapsed_difference_s']),(-2,-2,'0'))

    def test_outcome_denominators(self):
        q=report('complete')['paired_comparisons']
        for group,n in [('above_limit','1/4'),('at_or_below_limit','-3/4'),('empty_product',None)]:
            self.assertEqual(subset(q,reference_group=group)['lower_difference_rate'],n)

    def test_missing_and_offplan_stay_unobserved(self):
        q=report('disrupted')['reviews']
        for rid,arm,status in [('BLIND-01','coverage','missing_step'),('BLIND-02','above4','off_plan')]:
            r=subset(q,run_id=rid,policy=arm)
            self.assertEqual((r['status'],r['grade'],r['decision'],r['correct_by_cutoff']),(status,'unobserved',None,None))

    def test_refines_unknown_only_when_tree_rules_out_reference(self):
        q=report('disrupted')['reviews']
        a=subset(q,run_id='BLIND-01',policy='coverage');b=subset(q,run_id='BLIND-02',policy='above4')
        self.assertEqual((a['correct_lower'],a['correct_upper'],b['correct_lower'],b['correct_upper']),(0,1,0,0))

    def test_missing_bounds_include_complete_pair_disagreement(self):
        p=report('disrupted')['paired_comparisons'][0]
        self.assertEqual((p['gradeable'],p['both_known'],p['difference_on_pairs']),(6,4,0))
        self.assertEqual((p['log_only_lower_difference'],p['log_only_upper_difference'],p['lower_difference_rate'],p['upper_difference_rate']),(-2,0,'-1/3','-1/6'))

    def test_wrong_read_stays_in_trace(self):
        q=report('disrupted');r=subset(q['reviews'],run_id='BLIND-06',policy='coverage')
        self.assertEqual((r['decision'],r['reference_outcome'],r['grade']),('at_or_below_limit','above_limit','disagreement'))
        step=subset(q['steps'],run_id='BLIND-06',policy='coverage')
        self.assertEqual((step['read_outlet'],step['reference_outlet'],step['outlet_agreement']),('reject','product',False))

    def test_verified_accuracy_denominator_is_explicit(self):
        r=subset(report('disrupted')['policy_summary'],policy='above4',reference_group='all')
        self.assertEqual((r['graded_decisions'],r['reference_decidable'],r['correct_per_graded_decision'],r['verified_correct_per_decidable']),(2,6,'1','1/3'))

    def test_outer_admin_can_overrun_on_time_read(self):
        r=subset(report('disrupted')['reviews'],run_id='BLIND-08',policy='above4')
        self.assertEqual((r['status'],r['decision'],r['recorded_active_s'],r['recorded_active_by_cutoff_s']),('late_step',None,'6001/1000','6'))

    def test_exact_deadline_inclusive(self):
        for end,status in [('6','classified'),('6000000000000000001/1000000000000000000','late_step')]:
            self.assertEqual(flow([read('D','reject',0,end)])['status'],status)

    def test_missing_suffix_uses_only_reachable_terminals(self):
        q=flow([read('D','product',0,2)])
        self.assertEqual((q['status'],q['next_expected_id'],q['reachable_decisions']),('missing_step','B',['above_limit']))
        grade_review(q,dict(outcome='at_or_below_limit',status='decidable'),{})
        self.assertIsNone(q['correct_by_cutoff'])
        self.assertEqual(q['correct_upper'],0)

    def test_offplan_does_not_skip_to_next_good_record(self):
        q=flow([read('C','reject',0,1),read('D','reject',1,2)])
        self.assertEqual((q['status'],q['matched_steps'],[s['disposition'] for s in q['steps']]),('off_plan',0,['off_plan','unused']))

    def test_record_after_terminal_kept_separate(self):
        q=flow([read('D','reject',0,3),read('B','product',4,8)])
        self.assertEqual((q['status'],q['terminal_elapsed_s'],q['recorded_active_s'],q['recorded_active_by_cutoff_s']),('classified','3','7','5'))
        self.assertEqual(q['steps'][1]['disposition'],'after_terminal')

    def test_reject_overlapping_outer_times(self):
        with self.assertRaisesRegex(ValueError,'overlapping'):
            flow([read('D','product',0,2,work_start_s='0',work_end_s='4'),read('B','product',3,5)])

    def test_invalid_internal_or_partial_outer_clock(self):
        for extra in ({'work_start_s':'0'},{'work_end_s':'4'},{'ready_s':'4'},{'work_start_s':'1','work_end_s':'3'}):
            with self.subTest(extra=extra),self.assertRaises(ValueError):
                flow([read('D','reject',0,3,**extra)])

    def test_no_future_witness_can_enter_active_audit(self):
        p=read_json(EX/'priority_extension/deadline_plan.json'); b={**BATCH,'run_id':p['run_id']}
        q=flow([read('A','reject',0,5)],plan=p,batch=b)
        self.assertEqual((q['status'],q['reachable_decisions'],q['matched_steps']),('no_active_plan',[],0))

    def test_missing_artifact_keeps_unknown_upper(self):
        q=replay_review(None,{},[],F(6))
        grade_review(q,dict(outcome='empty_product',status='decidable'),{})
        self.assertEqual((q['status'],q['correct_upper'],q['correct_by_cutoff']),('missing_plan',1,None))

    def test_resume_does_not_restart_clock(self):
        p=read_json(EX/'priority_handover/deadline_plan.json')
        b={**BATCH,'run_id':p['run_id'],'deadline':F(7)}
        q=flow([read('D','reject',5,7)],plan=p,batch=b)
        self.assertEqual((q['start_elapsed_s'],q['terminal_elapsed_s'],q['decision']),('5','7','at_or_below_limit'))
        with self.assertRaisesRegex(ValueError,'handover'):
            flow([read('D','reject',0,2)],plan=p,batch=b)

    def test_grade_references_include_missing_and_crossing(self):
        q=report('disrupted')['references']
        a=subset(q,run_id='BLIND-03');b=subset(q,run_id='BLIND-05')
        self.assertEqual((a['status'],a['missing_objects'],b['status'],b['fraction_min'],b['fraction_max']),
                         ('missing_outlet',['A'],'crosses_limit','29/49','31/51'))

    def test_exact_fraction_and_multiple_targets(self):
        r={'a':dict(outlet='product',label='debris',mass_kg='3/7'),'b':dict(outlet='product',label='coal',mass_kg='2/7')}
        v=reference_outcome(set(r),r,{'gangue','debris'},F(3,5))
        self.assertEqual((v['fraction_min'],v['fraction_max'],v['outcome']),('3/5','3/5','at_or_below_limit'))

    def test_reject_masses_not_needed_for_empty_bin(self):
        r={'a':dict(outlet='reject',label='')}
        self.assertEqual(reference_outcome(set(r),r,['gangue'],F(1))['outcome'],'empty_product')

    def test_missing_weight_or_label_never_grades(self):
        for row in (dict(outlet='product',label='gangue'),dict(outlet='product',label='',mass_kg='1')):
            self.assertEqual(reference_outcome({'X'},{'X':row},['gangue'],F(1))['status'],'missing_product_measurement')

    def test_invalid_mass_intervals(self):
        for vals in (dict(mass_kg='-1'),dict(mass_kg='0'),dict(mass_kg='NaN'),dict(mass_low_kg='1'),dict(mass_low_kg='2',mass_high_kg='1'),dict(mass_kg='1',mass_low_kg='1',mass_high_kg='1')):
            row=dict(outlet='product',label='gangue',**vals)
            with self.subTest(vals=vals),self.assertRaises(ValueError):
                reference_outcome({'X'},{'X':row},['gangue'],F(3,5))

    def test_malformed_or_disconnected_issued_tree(self):
        p=read_json(CASES/'issued/BLIND-01_coverage.json')
        variants=[]
        for k,v in [('branches',{'product':1,'reject':5}),('object_id','foreign'),('checked',{'A':'product'}),('worst_terminal_elapsed_s','7')]:
            q=deepcopy(p);q['nodes'][0][k]=v;variants.append(q)
        q=deepcopy(p);q['nodes'].append({**q['nodes'][-1],'node':100});variants.append(q)
        q=deepcopy(p);q['nodes'][0]['branches']['product']=True;variants.append(q)
        q=deepcopy(p);q['nodes'][-1]['possible_outcomes']=['above_limit'];variants.append(q)
        for v in variants:
            with self.assertRaises(ValueError):
                prepare_plan(v,BATCH,IDS)

    def test_plan_fingerprint_and_denominator(self):
        p=read_json(CASES/'issued/BLIND-01_coverage.json')
        for b in ({**BATCH,'run_id':'x'},{**BATCH,'limit':F(1)},{**BATCH,'targets':['coal']},{**BATCH,'deadline':F(5)}):
            with self.assertRaises(ValueError):prepare_plan(p,b,IDS)
        with self.assertRaises(ValueError):prepare_plan(p,BATCH,IDS-{'G0'})


class ManifestTests(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.dir=Path(self.tmp.name);self.man=read_json(CASES/'complete.json')
        for k in ('roster','reference','logs'):
            self.man[k]=str(CASES/self.man[k])
        for b in self.man['batches']:
            for p in b['plans'].values():
                p['path']=str(CASES/p['path'])

    def audit(self):
        file=self.dir/'manifest.json';write_json(file,self.man)
        return audit_reviews(file)

    def table(self,key,data,fields=None):
        f=self.dir/(key+'.csv');write_csv(f,fields or tuple(data[0]),data)
        self.man[key]=str(f)

    def test_pinned_hash_rejects_changed_plan(self):
        self.man['batches'][0]['plans']['coverage']['sha256']='0'*64
        with self.assertRaisesRegex(ValueError,'digest mismatch'):self.audit()

    def test_unpinned_plan_still_reported_with_actual_digest(self):
        self.man['batches'][0]['plans']['coverage'].pop('sha256')
        r=self.audit()['reviews'][0]
        self.assertFalse(r['hash_pinned'])
        self.assertEqual(len(r['plan_sha256']),64)

    def test_unknown_plan_entries_and_duplicate_policy_names(self):
        self.man['batches'][0]['plans']['wrong']={}
        with self.assertRaisesRegex(ValueError,'unknown policy'):self.audit()
        self.man['policies']=['coverage','coverage']
        with self.assertRaisesRegex(ValueError,'duplicate'):self.audit()

    def test_duplicate_batch_rejected(self):
        self.man['batches'].append(deepcopy(self.man['batches'][0]))
        with self.assertRaisesRegex(ValueError,'duplicate audit batch'):self.audit()

    def test_unknown_or_duplicate_closing_record(self):
        original=rows(Path(self.man['reference']))
        for extra in (original[0],{**original[0],'object_id':'foreign'},{**original[0],'run_id':'foreign'}):
            self.table('reference',[*original,extra])
            with self.assertRaisesRegex(ValueError,'closing'):self.audit()

    def test_missing_roster_and_foreign_log_member(self):
        ref=self.man['roster'];r=rows(Path(ref))
        self.table('roster',[s for s in r if s['run_id']!='BLIND-01'])
        with self.assertRaisesRegex(ValueError,'roster'):self.audit()
        self.man['roster']=ref
        logs=rows(Path(self.man['logs']));logs[0]['policy']='unknown';self.table('logs',logs)
        with self.assertRaisesRegex(ValueError,'review log'):self.audit()

    def test_swapped_reference_does_not_change_decisions(self):
        x=self.audit()
        r=rows(Path(self.man['reference']))
        for item in r:item['outlet']='reject'
        self.table('reference',r);y=self.audit()
        self.assertEqual([a['decision'] for a in x['reviews']],[a['decision'] for a in y['reviews']])
        self.assertEqual({a['reference_outcome'] for a in y['reviews']},{'empty_product'})
        self.assertNotEqual(x['input_sha256']['reference'],y['input_sha256']['reference'])

    def test_mismatched_policy_timing_is_rejected(self):
        spec=self.man['batches'][0]['plans']['above4'];p=read_json(Path(spec['path']));p['per_check_wait_bound_s']='1'
        file=self.dir/'q.json';write_json(file,p);spec.clear();spec['path']=str(file)
        with self.assertRaisesRegex(ValueError,'different starting'):self.audit()

    def test_input_roles_separate(self):
        self.man['reference']=self.man['logs']
        with self.assertRaisesRegex(ValueError,'separate'):self.audit()

    def test_missing_plan_and_trace_preserve_batch_denominator(self):
        self.man['batches'][0]['plans'].pop('coverage')
        results=self.audit()
        self.assertEqual(results['reviews'][0]['status'],'missing_plan')
        self.assertEqual(results['paired_comparisons'][0]['gradeable'],8)

    def test_one_policy_reports_no_pairs(self):
        self.man['policies']=['coverage']
        for b in self.man['batches']:b['plans'].pop('above4')
        self.table('logs',[r for r in rows(Path(self.man['logs'])) if r['policy']=='coverage'])
        audit=self.audit()
        self.assertEqual((len(audit['reviews']),audit['paired_comparisons']),(8,[]))

    def test_file_and_row_order_preserve_explicit_pairing(self):
        self.man['batches'].reverse()
        self.table('roster',list(reversed(rows(Path(self.man['roster'])))))
        self.assertEqual(self.audit()['paired_comparisons'][0]['difference_on_pairs'],-2)

    def test_duplicate_json_key_and_duplicate_csv_header(self):
        f=self.dir/'manifest.json';f.write_text('{"format":"none","format":"again"}')
        with self.assertRaisesRegex(ValueError,'duplicate'):audit_reviews(f)
        g=self.dir/'bad.csv';g.write_text('run_id,object_id,object_id\n')
        self.man['roster']=str(g)
        with self.assertRaisesRegex(ValueError,'duplicate column'):self.audit()

    def test_cli_writes_six_files_and_rejects_reused_output(self):
        out=self.dir/'out'
        cmd=['audit-reviews',str(CASES/'disrupted.json'),str(out)]
        with contextlib.redirect_stdout(io.StringIO()),contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(main(cmd),0)
            with self.assertRaises(SystemExit):main(cmd)
        self.assertEqual({p.name for p in out.iterdir()},{'audit.json','reference_results.csv','batch_reviews.csv','review_steps.csv','policy_summary.csv','paired_comparisons.csv'})
        self.assertEqual(read_json(out/'audit.json'),report('disrupted'))

    def test_invalid_cli_does_not_leave_partial_output(self):
        self.man['batches'][0]['plans']['coverage']['sha256']='mismatch'
        f=self.dir/'bad.json';write_json(f,self.man);out=self.dir/'out'
        with self.assertRaises(SystemExit),contextlib.redirect_stderr(io.StringIO()):
            main(['audit-reviews',str(f),str(out)])
        self.assertFalse(out.exists())

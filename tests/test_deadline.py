import csv
import json
import unittest
from fractions import Fraction as F
from math import comb
from pathlib import Path
from tempfile import TemporaryDirectory

from ganguereplay import Config, Object, OutletWeighing, plan_deadline_checks
from ganguereplay.cli import main
from ganguereplay.files import load_outlet_events, load_outlet_weighing, load_reference, read_json
from test_observed_policy import EX, RUN, SCENE, args


def plan(deadline=7, model='inspection_times', **extra):
    opts=dict(limit='3/5', deadline_s=deadline, timing=read_json(SCENE/(model+'.json')),
              weighing=load_outlet_weighing(SCENE))
    return plan_deadline_checks(*args(),**{**opts,**extra})


def history(file):
    with (SCENE/(file+'.csv')).open(newline='') as stream:
        return list(csv.DictReader(stream))


class DeadlineTests(unittest.TestCase):
    def test_three_deadlines_change_first_check(self):
        for t,obj,covered in ((5,'D',3),(7,'C',6),(9,'B',8)):
            q=plan(t)
            self.assertEqual((q['nodes'][0]['object_id'],q['certified_assignments'],q['coverage_upper_bound']),(obj,covered,covered))

    def test_exact_fractional_deadlines(self):
        for t,n in (('499999/100000',0),('699999/100000',3),('899999/100000',6)):
            self.assertEqual(plan(t)['certified_assignments'],n)

    def test_terminal_partition(self):
        q=plan();leaves=[n for n in q['nodes'] if n['kind']!='inspect']
        self.assertEqual(sum(n['feasible_assignments'] for n in leaves),8)
        self.assertEqual(sum(n['feasible_assignments'] for n in leaves if n['kind']=='classify'),6)

    def test_deferred_batch_has_two_live_answers_and_next_check(self):
        n=next(n for n in plan()['nodes'] if n['kind']=='defer')
        self.assertEqual(n['checked'],{'B':'product','C':'reject'})
        self.assertEqual((n['bounds']['lower'],n['bounds']['upper']),('5/9','8/9'))
        self.assertEqual((n['earliest_check_ids'],n['extra_s_to_start_one_check']),(['D'],'2'))

    def test_equal_fraction_is_classified(self):
        n=next(n for n in plan()['nodes'] if n['checked']=={'B':'reject','C':'reject'})
        self.assertEqual((n['bounds']['lower'],n['possible_outcomes']),('3/5',['at_or_below_limit']))

    def test_every_outlet_must_fit(self):
        q=plan(1,'inspection_outcome_times',eligible_ids=['D'])
        self.assertEqual((q['certified_assignments'],q['nodes'][0]['extra_s_to_start_one_check']),(0,'3'))

    def test_no_idle_when_stopping_immediately(self):
        q=plan(4,wait_s=2)
        self.assertEqual(q['worst_finish_elapsed_s'],'0')
        self.assertEqual(q['nodes'][0]['reason'],'no_whole_check_fits')

    def test_wait_before_first_and_repeated_source(self):
        for deadline,n in ((5,0),(6,3),(9,6),(12,8)):
            self.assertEqual(plan(deadline,wait_s=1)['certified_assignments'],n)

    def test_wait_fractional_boundary(self):
        self.assertEqual(plan('11/2',wait_s='1/2')['certified_assignments'],3)
        self.assertEqual(plan('21/2',wait_s='1/2')['certified_assignments'],8)

    def test_keep_persistent_scenarios(self):
        q=plan(13,'session_scenarios')
        self.assertEqual(q['status'],'all_classified')
        self.assertEqual(q['worst_finish_elapsed_s'],'13')
        self.assertIn({'slow_reading':'13','slow_retrieval':'9'},[n['finish_by_s'] for n in q['nodes']])

    def test_opened_footage_removes_only_setup(self):
        self.assertEqual(plan(2,opened_sources=['local'])['certified_assignments'],3)

    def test_session_cap_covers_prior_work(self):
        q=plan(7,history=history('deadline_early'),max_checks=2)
        self.assertEqual((q['certified_assignments'],q['checks_left'],q['nodes'][0]['reason']),(0,0,'check_allowance_used'))

    def test_repeated_same_outlet_consumes_time_and_count(self):
        rows=[dict(run_id=RUN,object_id='D',outlet='product',start_s='0',end_s='3'),
              dict(run_id=RUN,object_id='D',outlet='product',start_s='3',end_s='4')]
        q=plan(9,history=rows,max_checks=2)
        self.assertEqual((q['history']['end_elapsed_s'],q['checks_left'],q['assignments']),('4',0,5))

    def test_check_cap_already_passed(self):
        q=plan(9,history=history('deadline_early'),max_checks=1)
        self.assertEqual((q['status'],q['checks_left'],q['certified_assignments']),('check_cap_already_exceeded',-1,None))

    def test_faster_history_unlocks_next_check(self):
        q=plan(7,history=history('deadline_early'))
        self.assertEqual((q['certified_assignments'],q['assignments'],q['nodes'][0]['object_id'],q['worst_finish_elapsed_s']),(2,2,'D','7'))

    def test_time_since_last_record_counts(self):
        q=plan(7,history=history('deadline_early'),as_of_s=7)
        self.assertEqual((q['history']['idle_after_history_s'],q['certified_assignments']),('2',0))

    def test_paid_log_contains_full_admin_and_wait(self):
        q=plan(14,'session_scenarios',history=history('capture_pause'),wait_s=2)
        h=q['history']
        self.assertEqual((h['active_s'],h['waiting_s'],h['end_elapsed_s'],q['status']),('12','2','14','all_classified'))

    def test_past_wait_excess_keeps_physical_evidence(self):
        q=plan(14,'session_scenarios',history=history('capture_pause'),wait_s=0)
        self.assertEqual(q['history']['past_wait_overrun_steps'],[2])
        self.assertEqual(q['history']['compatible_scenarios'],['slow_reading'])

    def test_expired_replan_preserves_evidence(self):
        q=plan(13,'session_scenarios',history=history('capture_pause'))
        self.assertEqual((q['status'],q['coverage_upper_bound'],q['root']['possible_outcomes']),('deadline_passed',None,['above_limit']))

    def test_outside_physics_allows_only_stop(self):
        q=plan(12,'session_scenarios',history=history('capture_outside'))
        self.assertEqual((q['status'],q['history']['first_outside_step'],q['assignments']),('no_compatible_timing_scenario',1,3))
        self.assertFalse(q['coverage_optimal'])

    def test_outside_but_observed_outlet_already_decides(self):
        q=plan(12,'session_scenarios',history=[dict(run_id=RUN,object_id='D',outlet='reject',start_s=0,end_s=8)])
        self.assertEqual((q['status'],q['coverage_optimal'],q['certified_assignments']),('all_classified',True,3))

    def test_paid_missing_ready_reuses_total(self):
        q=plan(11,'session_scenarios',history=history('capture_missing'))
        self.assertEqual((q['history']['end_elapsed_s'],len(q['history']['compatible_scenarios'])),('5',2))

    def test_measured_component_eliminates_impossible_scenario(self):
        q=plan(11,'session_scenarios',history=history('capture_overrun'))
        self.assertEqual((q['history']['end_elapsed_s'],q['history']['compatible_scenarios']),('6',['slow_reading']))

    def test_incidental_ready_unused_for_total_mode(self):
        rows=history('capture_overrun');rows[0]['capture_mode']='total'
        self.assertEqual(len(plan(11,'session_scenarios',history=rows)['history']['compatible_scenarios']),2)

    def test_interruption_records_feasible_policy_and_honest_upper(self):
        q=plan(policy_budget=3)
        self.assertEqual((q['status'],q['certified_assignments'],q['coverage_upper_bound']),('policy_budget_exhausted',5,8))
        self.assertFalse(q['coverage_optimal'])

    def test_no_policy_budget_keeps_deferral(self):
        self.assertEqual(plan(policy_budget=0)['nodes'][0]['reason'],'search_incomplete')

    def test_material_budget_zero_does_not_claim_zero(self):
        q=plan(plan_budget=0)
        self.assertEqual((q['status'],q['assignments'],q['certified_assignments']),('plan_budget_exhausted',None,None))

    def test_material_budget_partial_never_invents_certification(self):
        for cap in (1,3,8,20):
            q=plan(plan_budget=cap)
            self.assertLessEqual(q['certified_assignments'],6)
            self.assertGreaterEqual(q['coverage_upper_bound'],6)

    def test_materially_unique_does_not_need_future_time(self):
        q=plan(0,limit=1,max_checks=0,policy_budget=0)
        self.assertEqual((q['certified_assignments'],q['nodes'][0]['kind']),(8,'classify'))

    def test_unmeasurable_object_check_deferred(self):
        data=read_json(SCENE/'inspection_times.json');data['checks']={}
        self.assertEqual(plan(timing=data)['nodes'][0]['reason'],'no_timed_eligible_check')

    def test_identical_accessible_outlets_cannot_certify(self):
        q=plan(25,eligible_ids=[])
        self.assertEqual((q['certified_assignments'],q['nodes'][0]['reason']),(0,'accessible_outlets_identical'))

    def test_mass_only_ambiguity_returns_weighing_check(self):
        f=EX/'mass_composition';truth=load_reference(f)
        profile=dict(run_id=truth[0].run_id,source='none needed',open_s={},checks={})
        q=plan_deadline_checks(truth,load_outlet_events(f),Config(),limit='3/5',timing=profile,deadline_s=50,weighing=load_outlet_weighing(f))
        n=q['nodes'][0]
        self.assertEqual((q['assignments'],n['reason'],n['mass_check']['object_ids'],n['mass_check']['cutoff_kg']),(1,'mass_uncertainty_at_fixed_outlets',['G1'],'1503/250'))

    def test_empty_product_is_separate(self):
        truth=[Object('A','gangue',0,0,'r',1)]
        profile=dict(run_id='r',source='zero',open_s={'s':0},checks={'A':dict(source_id='s',product_s=0,reject_s=0)})
        q=plan_deadline_checks(truth,[],Config(),limit=1,timing=profile,deadline_s=0)
        self.assertEqual({n['possible_outcomes'][0] for n in q['nodes'] if n['kind']=='classify'},{'at_or_below_limit','empty_product'})

    def test_integer_counts_above_float_precision(self):
        truth=[Object(str(i),'gangue' if i%2 else 'coal',0,0,'r',1) for i in range(60)]
        q=plan_deadline_checks(truth,[],Config(),limit=1,timing=dict(run_id='r',source='none',open_s={},checks={}),
                               deadline_s=0,weighing=OutletWeighing('r','fixed',('30','30'),None))
        self.assertEqual((q['assignments'],q['certified_assignments']),(comb(60,30),comb(60,30)))

    def test_review_conflicts_are_reported(self):
        self.assertEqual(plan(reviewed=[('G0','reject')])['status'],'infeasible')
        h=history('deadline_early')
        with self.assertRaises(ValueError):plan(history=h,reviewed=[('C','product')])

    def test_bad_time_and_selections_rejected(self):
        for opts in (dict(deadline_s=-1),dict(wait_s='NaN'),dict(as_of_s=-1),dict(opened_sources=['unknown']),
                     dict(max_checks=-1),dict(policy_budget=True),dict(plan_budget=-1),dict(eligible_ids=['A','A'])):
            with self.subTest(opts=opts),self.assertRaises(ValueError):plan(**opts)

    def test_malformed_history_rejected(self):
        for edits in (dict(run_id='foreign'),dict(start_s=5,end_s=2),dict(work_end_s=5),
                      dict(capture_mode='bad'),dict(ready_s=5),dict(object_id='unknown')):
            h=history('deadline_early');h[0].update(edits)
            with self.subTest(edits=edits),self.assertRaises(ValueError):plan(history=h)
        with self.assertRaises(ValueError):plan(history=history('deadline_early'),as_of_s=4)

    def test_cli_report_and_reject_invalid_without_partial_output(self):
        import contextlib,io
        with TemporaryDirectory() as tmp,contextlib.redirect_stdout(io.StringIO()),contextlib.redirect_stderr(io.StringIO()):
            out=Path(tmp)/'ok';base=['plan-deadline',str(SCENE),str(out),'--limit','3/5','--deadline-s','7','--times',str(SCENE/'inspection_times.json')]
            main(base)
            self.assertEqual({p.name for p in out.iterdir()},{'deadline_plan.json','deadline_actions.csv','deadline_leaves.csv'})
            with (out/'deadline_leaves.csv').open() as f:self.assertEqual(sum(int(x['assignments']) for x in csv.DictReader(f)),8)
            base[2]=str(Path(tmp)/'bad')
            with self.assertRaises(SystemExit):main(base+['--wait-s','-0.01'])
            self.assertFalse(Path(base[2]).exists())

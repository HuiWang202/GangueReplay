import contextlib
import csv
import io
import json
import unittest
from fractions import Fraction
from math import comb
from pathlib import Path
from tempfile import TemporaryDirectory

from ganguereplay import Config, Object, OutletWeighing, plan_deadline_checks, read_priorities
from ganguereplay.cli import main
from ganguereplay.files import load_outlet_events, load_outlet_weighing, load_reference, read_json
from test_deadline import history, plan
from test_observed_policy import EX, RUN, SCENE

LABELS = ('above_limit','at_or_below_limit','empty_product')


def config(weights=(4,1,1), minimum=(0,0,0), run=RUN):
    return dict(run_id=run,source='Synthetic test preference',weights=dict(zip(LABELS,weights)),
                minimum_certified=dict(zip(LABELS,minimum)))


def review(deadline=6, weights=(4,1,1), minimum=(0,0,0), model='branch_scenarios', **args):
    return plan(deadline,model,priorities=config(weights,minimum),**args)


def policies(q):
    return q['priority_review']['policies']


def counts(p):
    return tuple(p['counts'][k] for k in LABELS)


class PriorityTests(unittest.TestCase):
    def test_equal_priorities_choose_more_routings(self):
        q=review(weights=(1,1,1))
        self.assertEqual((q['nodes'][0]['object_id'],q['certified_assignments'],q['deferred_assignments']),('D',5,3))
        self.assertTrue(q['coverage_optimal'])

    def test_three_class_frontier(self):
        self.assertEqual([(p['first_object_id'],counts(p)) for p in policies(review())],[('A',(3,0,0)),('D',(2,3,0))])

    def test_score_optimal_can_leave_more_unresolved(self):
        q=review(); info=q['priority_review']
        self.assertEqual((q['nodes'][0]['object_id'],info['score'],info['score_upper_bound']),('A','12','12'))
        self.assertTrue(info['score_optimal'])
        self.assertFalse(q['coverage_optimal'])
        self.assertEqual((q['certified_assignments'],q['coverage_upper_bound']),(3,5))

    def test_rational_weight_on_either_side_of_tie(self):
        for w,first in [('2999999999999999999/1000000000000000000','D'),(3,'D'),
                        ('3000000000000000001/1000000000000000000','A')]:
            self.assertEqual(review(weights=(w,1,1))['nodes'][0]['object_id'],first)

    def test_exact_sensitivity_intervals(self):
        info=review()['priority_review']
        ranges=info['above_weight_ranges']
        self.assertEqual([(r['above_weight_min'],r['min_inclusive'],r['above_weight_max'],r['max_inclusive']) for r in ranges],
                         [('0',True,'3',True),('3',False,None,False)])
        self.assertEqual(info['sensitivity_scope'],'complete_frontier')

    def test_fractional_fixed_weight_shifts_breakpoint(self):
        info=review(weights=(1,'2/7',1))['priority_review']
        self.assertEqual(info['above_weight_ranges'][0]['above_weight_max'],'6/7')

    def test_sensitivity_excludes_all_zero_vector(self):
        info=review(weights=(1,0,0))['priority_review']
        self.assertEqual([(r['above_weight_min'],r['min_inclusive']) for r in info['above_weight_ranges']],[('0',False)])

    def test_branches_have_physical_basis(self):
        q=review()
        selected=[(n['checked'],n['possible_outcomes'],n['bounds']['lower'],n['bounds']['upper']) for n in q['nodes'][1:]]
        self.assertEqual(selected,[({'A':'product'},['at_or_below_limit','above_limit'],'1/2','7/11'),
                                   ({'A':'reject'},['above_limit'],'7/8','9/10')])

    def test_joint_minima_cannot_combine_different_checklists(self):
        q=review(minimum=(3,1,0)); info=q['priority_review']
        self.assertEqual((q['status'],info['requirements_status'],q['nodes'],info['score']),
                         ('priority_requirements_infeasible','infeasible_at_deadline',[],None))
        self.assertIsNone(q['certified_assignments'])
        self.assertTrue(all(not p['meets_minimum'] for p in policies(q)))

    def test_optional_extension_is_separate(self):
        q=review(minimum=(3,1,0),search_until_s=10); info=q['priority_review']
        self.assertEqual((info['earliest_witness_s'],info['extra_time_for_witness_s'],info['earliest_proven']),('9','3',True))
        p=next(p for p in policies(q) if p['earliest_witness'])
        self.assertEqual((counts(p),p['first_object_id'],p['evaluated_cutoff_s']),((3,2,0),'A','9'))
        self.assertFalse(p['fits_requested_deadline'])
        self.assertIsNone(info['selected_policy_id'])
        self.assertEqual(q['nodes'],[])

    def test_extension_has_its_own_deferred_leaf_clock(self):
        q=review(minimum=(3,1,0),search_until_s=10)
        p=next(p for p in policies(q) if p['earliest_witness'])
        leaf=next(n for n in p['nodes'] if n['kind']=='defer')
        self.assertEqual((leaf['checked'],leaf['earliest_safe_next_finish_s'],leaf['extra_s_to_start_one_check']),
                         ({'A':'product','B':'reject'},'14','5'))

    def test_moving_requested_cutoff_makes_extension_executable(self):
        q=review(9,minimum=(3,1,0))
        self.assertEqual((q['priority_review']['score'],q['nodes'][0]['object_id'],q['certified_assignments']),('14','A',5))
        self.assertEqual(q['priority_review']['extra_time_for_witness_s'],'0')

    def test_horizon_without_any_witness(self):
        info=review(minimum=(3,1,0),search_until_s=8)['priority_review']
        self.assertEqual((info['requirements_within_horizon'],info['earliest_witness_s']),('infeasible_through_horizon',None))

    def test_larger_joint_minimum_changes_first_piece(self):
        q=review(minimum=(3,3,0),search_until_s=10)
        p=next(p for p in policies(q) if p['earliest_witness'])
        self.assertEqual((p['first_object_id'],counts(p),p['latest_finish_s']),('C',(4,4,0),'10'))

    def test_preopened_archive_changes_frontier(self):
        r=review(5,weights=(1,1,1),minimum=(2,2,0),opened_sources=['archive'])
        self.assertEqual({p['first_object_id']:counts(p) for p in policies(r)},{'A':(3,0,0),'B':(2,2,0),'D':(0,3,0)})
        self.assertEqual(r['nodes'][0]['object_id'],'B')

    def test_requested_result_independent_of_longer_exhaustive_horizon(self):
        for w in (1,3,4):
            a,b=(review(weights=(w,1,1),search_until_s=t) for t in (6,13))
            for k in ('coverage_upper_bound','certified_assignments','nodes','deferred_assignments'):
                self.assertEqual(a[k],b[k])

    def test_interrupted_search_cannot_prove_first_extension(self):
        q=review(minimum=(3,1,0),search_until_s=10,frontier_budget=3); info=q['priority_review']
        self.assertEqual((q['status'],info['requirements_status'],info['earliest_witness_s']),
                         ('frontier_budget_exhausted','undetermined','9'))
        self.assertFalse(info['earliest_proven'])
        self.assertFalse(info['score_optimal'])
        self.assertEqual(info['sensitivity_scope'],'available_witnesses')

    def test_no_frontier_pairs_still_has_feasible_stop(self):
        q=review(frontier_budget=0); info=q['priority_review']
        self.assertEqual((q['frontier_pairs'],q['nodes'][0]['kind'],info['score']), (0,'defer','0'))
        self.assertGreaterEqual(Fraction(info['score_upper_bound']),12)

    def test_material_budget_does_not_fabricate_counts(self):
        q=review(plan_budget=0)
        self.assertEqual((q['assignments'],q['priority_review']['score'],q['nodes']),(None,None,[]))

    def test_handover_counts_only_remaining_routes(self):
        q=review(7,model='inspection_times',history=history('deadline_early'),minimum=(1,1,0))
        self.assertEqual((q['assignments'],q['priority_review']['score'],q['nodes'][0]['object_id']),(2,'5','D'))
        self.assertEqual(q['history']['end_elapsed_s'],'5')

    def test_elapsed_handover_and_check_cap(self):
        for opts in ({'as_of_s':7},{'max_checks':2}):
            q=review(7,model='inspection_times',history=history('deadline_early'),**opts)
            self.assertEqual((q['assignments'],q['certified_assignments']),(2,0))

    def test_past_deadline_never_issues_later_plan(self):
        q=review(13,model='session_scenarios',history=history('capture_pause'),minimum=(1,0,0),search_until_s=16)
        self.assertEqual((q['status'],q['root']['possible_outcomes'],policies(q)),('deadline_passed',['above_limit'],[]))

    def test_outside_timing_preserves_observed_material(self):
        q=review(12,model='session_scenarios',history=history('capture_outside'),minimum=(1,0,0))
        self.assertEqual((q['status'],q['assignments'],q['priority_review']['requirements_status']),('no_compatible_timing_scenario',3,'undetermined'))

    def test_material_uncertainty_survives_weighting(self):
        f=EX/'mass_composition';truth=load_reference(f); rid=truth[0].run_id
        q=plan_deadline_checks(truth,load_outlet_events(f),Config(),limit='3/5',deadline_s=50,weighing=load_outlet_weighing(f),
            timing=dict(run_id=rid,source='Synthetic',open_s={},checks={}),priorities=config((10**15,1,1),run=rid))
        n=q['nodes'][0]
        self.assertEqual((q['certified_assignments'],n['mass_check']['cutoff_kg'],n['priority_score']),(0,'1503/250','0'))

    def test_empty_product_has_its_own_score_and_quota(self):
        truth=[Object('A','gangue',0,0,'r',1)]
        timing=dict(run_id='r',source='fixture',open_s={'s':0},checks={'A':dict(source_id='s',product_s=0,reject_s=0)})
        q=plan_deadline_checks(truth,[],Config(),limit=1,timing=timing,deadline_s=0,priorities=config((0,2,7),(0,1,1),'r'))
        self.assertEqual((q['priority_review']['score'],counts(policies(q)[0])),('9',(0,1,1)))

    def test_counts_beyond_double_precision_and_fractional_score(self):
        truth=[Object(str(i),'gangue' if i%2 else 'coal',0,0,'r',1) for i in range(60)]
        q=plan_deadline_checks(truth,[],Config(),limit=1,deadline_s=0,timing=dict(run_id='r',source='fixed',open_s={},checks={}),
             weighing=OutletWeighing('r','fixed',('30','30'),None),priorities=config((1,'1/13',1),run='r'))
        self.assertEqual(Fraction(q['priority_review']['score']),Fraction(comb(60,30),13))
        self.assertGreater(q['certified_assignments'],2**53)

    def test_invalid_weights(self):
        for w in ((False,1,1),(-1,2,3),(0,0,0),(1,'NaN',0),(1,'1/0',1),(1,None,1)):
            with self.subTest(weights=w),self.assertRaises(ValueError):
                review(weights=w)

    def test_invalid_floors(self):
        for m in ((-1,0,0),(True,0,1),(0,1.0,0),(0,'1',0)):
            with self.subTest(minimum=m),self.assertRaises(ValueError):
                review(minimum=m)

    def test_missing_keys_unknown_keys_and_run(self):
        cases=[{**config(),'source':'  '},{**config(),'run_id':'unknown'},{**config(),'extra':1},
               {**config(),'weights':{'above_limit':1}},{**config(),'minimum_certified':{'other':0}}]
        for raw in cases:
            with self.subTest(rule=raw),self.assertRaises(ValueError):
                plan(priorities=raw)

    def test_optional_floor_and_sparse_floor(self):
        rule=config();rule.pop('minimum_certified')
        a=plan(6,'branch_scenarios',priorities=rule)
        rule['minimum_certified']={'above_limit':3}
        b=plan(6,'branch_scenarios',priorities=rule)
        self.assertEqual(a['nodes'],b['nodes'])

    def test_duplicate_keys_and_decimal_read(self):
        with TemporaryDirectory() as tmp:
            f=Path(tmp)/'rule.json';f.write_text('{"weights":1,"weights":2}')
            with self.assertRaisesRegex(ValueError,'duplicate'):
                read_priorities(f)
            raw=json.dumps(config()).replace('"above_limit": 4','"above_limit": 3.000000000000000001')
            f.write_text(raw)
            q=plan(6,'branch_scenarios',priorities=read_priorities(f))
            self.assertEqual(q['nodes'][0]['object_id'],'A')

    def test_horizon_and_resource_validation(self):
        for kwargs in ({'search_until_s':5},{'frontier_budget':-1},{'frontier_budget':True}):
            with self.subTest(kwargs=kwargs),self.assertRaises(ValueError):
                review(**kwargs)
        for kwargs in ({'search_until_s':7},{'frontier_budget':100}):
            with self.assertRaises(ValueError):
                plan(**kwargs)

    def test_cli_tables_join_and_original_actions_remain_empty(self):
        with TemporaryDirectory() as tmp,contextlib.redirect_stdout(io.StringIO()):
            out=Path(tmp)/'check'
            main(['plan-deadline',str(SCENE),str(out),'--limit','3/5','--times',str(SCENE/'branch_scenarios.json'),
                  '--deadline-s','6','--priorities',str(SCENE/'priority_joint.json'),'--search-until-s','10'])
            self.assertEqual(len(list(out.glob('*'))),7)
            def rows(name):
                with (out/(name+'.csv')).open(newline='') as src:
                    return list(csv.DictReader(src))
            self.assertEqual(rows('deadline_actions')+rows('deadline_leaves'),[])
            later=next(r['policy_id'] for r in rows('priority_frontier') if r['earliest_witness']=='True')
            self.assertEqual({r['policy_id'] for r in rows('priority_actions')},{r['policy_id'] for r in rows('priority_leaves')})
            self.assertEqual(sum(int(r['assignments']) for r in rows('priority_leaves') if r['policy_id']==later),8)

    def test_legacy_mode_preserves_unweighted_format(self):
        fixture=read_json(EX/'deadline_seven/deadline_plan.json')
        a=plan_deadline_checks(load_reference(SCENE),load_outlet_events(SCENE),Config(target_labels=('gangue',)),
            limit='3/5',timing=read_json(SCENE/'inspection_times.json'),deadline_s=7,weighing=load_outlet_weighing(SCENE))
        self.assertEqual(a,fixture)
        self.assertNotIn('priority_review',a)

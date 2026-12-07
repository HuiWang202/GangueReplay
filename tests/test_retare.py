import contextlib
from fractions import Fraction as F
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from ganguereplay import audit_reviews
from ganguereplay.cli import main
from ganguereplay.linear_feasibility import SearchBudget, holds, witness
from ganguereplay.priority import OUTCOMES
from ganguereplay.retare import analyse

EX=Path(__file__).resolve().parents[1]/'examples'
CASES=EX/'retare_cases'
ABOVE,WITHIN,EMPTY=OUTCOMES


def report(name):
    return audit_reviews(CASES/(name+'.json'))


def model(n=2,bridge=True):
    sessions=[];batches={};final={};replays={}
    for i in range(n):
        rid='shared' if bridge else str(i)
        label='gangue' if i%2==0 else 'coal'
        oid='piece'+str(i) if bridge else 'piece'
        batches[rid]=dict(limit=F(1,2),targets=['gangue'])
        final.setdefault(rid,{})[oid]=dict(outlet='product',label=label)
        sessions.append(dict(session_id=str(i),scale_id='same instrument',source='record',correction_kg=['-.1','.1'],
                             readings=[dict(run_id=rid,object_id=oid,indicated_kg='1')]))
        for p,d in [('D',WITHIN),('A',ABOVE)]:
            replays[rid,p]=dict(status='classified',decision=d,reachable_decisions=[d])
    return dict(sessions=sessions),batches,['D','A'],{r:set(v) for r,v in final.items()},final,replays


class TareResetAudit(unittest.TestCase):
    def test_single_session_agrees_with_v2(self):
        self.assertEqual(report('one_tare')['retare']['pairs'][0]['attainable_differences'],
                         audit_reviews(EX/'cohort_scale_cases/session.json')['shared_scale']['pairs'][0]['attainable_differences'])

    def test_split_sessions_allow_opposite_orderings(self):
        p=report('reset')['retare']['pairs'][0]
        self.assertEqual((p['attainable_differences'],p['difference_rates']),([-2,0,2],['-1','0','1']))

    def test_checks_identify_both_corrections(self):
        w,=report('opposite_checks')['retare']['witnesses']
        self.assertEqual((w['difference'],w['correction_kg']),(2,{'T1':'-1/100','T2':'1/100'}))

    def test_same_direction_leaves_only_tie(self):
        p,=report('same_direction')['retare']['pairs']
        self.assertEqual(p['orderings'],['tie'])

    def test_conflict_identifies_local_records(self):
        r=report('same_session_conflict')['retare']
        self.assertEqual((r['conflicting_sessions'],r['sessions'][0]['conflict']['gap_kg']),(['T1'],'1/50'))
        self.assertEqual((r['pairs'],r['witnesses']),([],[]))
        self.assertEqual(r['sessions'][1]['status'],'feasible')

    def test_observed_log_and_plan_path_preserved(self):
        one=report('one_tare')
        for name in ('reset','opposite_checks','spanning','same_session_conflict'):
            other=report(name)
            self.assertEqual((one['reviews'],one['steps']),(other['reviews'],other['steps']))

    def test_bridging_batch_connects_instruments(self):
        r=report('spanning')['retare']
        c,=r['components']
        self.assertEqual((c['method'],len(c['sessions']),len(c['batches'])),('coupled_tares',2,2))
        self.assertEqual(r['pairs'][0]['attainable_differences'],[-2,0,2])

    def test_fixing_second_offset_leaves_two_outcomes(self):
        r=report('spanning_after_check')['retare']
        self.assertEqual(r['pairs'][0]['attainable_differences'],[0,2])
        for w in r['witnesses']:
            x,y=(F(w['correction_kg'][s]) for s in ('T1','T2'))
            self.assertEqual(y,F(1,100))
            self.assertEqual(w['difference'],2*int(x<F(1,60)))

    def test_equality_on_nondecimal_boundary(self):
        w,=report('spanning_boundary')['retare']['witnesses']
        self.assertEqual((w['difference'],F(w['correction_kg']['T1'])),(0,F(1,60)))

    def test_interior_point_across_boundary(self):
        w,=report('spanning_below')['retare']['witnesses']
        self.assertEqual((w['difference'],F(w['correction_kg']['T1'])),(2,F(2,125)))

    def test_residuals_on_both_phases(self):
        r=report('residual_reset')['retare']
        self.assertEqual([s['repeatability_kg'] for s in r['sessions']],['1/200']*2)
        self.assertEqual(r['pairs'][0]['attainable_differences'],[-2,0,2])

    def test_duplicate_session_id(self):
        args=model()
        args[0]['sessions'][1]['session_id']='0'
        with self.assertRaisesRegex(ValueError,'duplicate tare session'):analyse(*args)

    def test_same_piece_cannot_belong_to_two_sessions(self):
        args=model()
        args[0]['sessions'][1]['readings']=args[0]['sessions'][0]['readings']
        with self.assertRaisesRegex(ValueError,'more than one'):analyse(*args)

    def test_session_may_reuse_local_object_names_between_batches(self):
        self.assertEqual(len(analyse(*model(3,False))['components']),3)

    def test_empty_sessions_rejected(self):
        with self.assertRaisesRegex(ValueError,'at least one'):analyse({'sessions':[]},*model()[1:])

    def test_fields_must_be_explicit(self):
        with self.assertRaisesRegex(ValueError,'fields'):analyse(dict(model()[0],assume_reset=True),*model()[1:])

    def test_unknown_batches_rejected(self):
        args=model()
        args[0]['sessions'][0]['readings'][0]['run_id']='not in roster'
        with self.assertRaisesRegex(ValueError,'outside'):analyse(*args)

    def test_nonpositive_or_boolean_search_budget(self):
        for value in (0,-1,True,2.5):
            with self.subTest(value=value),self.assertRaisesRegex(ValueError,'positive integer'):
                analyse(dict(model()[0],search_budget=value),*model()[1:])

    def test_three_sessions_in_single_batch(self):
        args=model(3);args[4]['shared']['piece2']['outlet']='reject'
        r=analyse(*args)
        self.assertEqual(r['pairs'][0]['attainable_differences'],[-1,1])
        self.assertTrue(all(len(w['correction_kg'])==3 for w in r['witnesses']))

    def test_many_disconnected_sessions(self):
        r=analyse(*model(33,False))
        self.assertEqual((len(r['components']),r['search_work'],r['pairs'][0]['attainable_differences']),(33,0,[1]))
        self.assertEqual(sum(r['witnesses'][0]['component_differences']),1)

    def test_unlinked_inventory_stays_in_denominator(self):
        args=model()
        args[1]['other']=dict(limit=F(1,2),targets=['gangue'])
        args[3]['other']={'Q'};args[4]['other']={'Q':dict(label='coal',outlet='product',mass_kg='3')}
        args[5].update({('other',p):dict(v) for (rid,p),v in list(args[5].items())})
        r=analyse(*args)
        self.assertEqual([c['method'] for c in r['components']],['coupled_tares','independent_inventory'])
        self.assertEqual((r['pairs'][0]['enrolled'],r['pairs'][0]['attainable_differences']),(2,[-2,0]))

    def test_optional_outlets_and_unknown_label_can_be_empty(self):
        args=model()
        for v in args[4]['shared'].values():v.update(outlet='',label='')
        args[5]['shared','A']=dict(status='classified',decision=EMPTY,reachable_decisions=[EMPTY])
        self.assertEqual(analyse(*args)['pairs'][0]['attainable_differences'],[-1,0,1])

    def test_unbounded_extra_mass_preserves_positive_mass_semantics(self):
        args=model()
        for v in args[4]['shared'].values():v['outlet']='reject'
        args[3]['shared'].add('u');args[4]['shared']['u']=dict(outlet='product',label='gangue')
        args[1]['shared']['limit']=F(0)
        self.assertEqual(analyse(*args)['pairs'][0]['attainable_differences'],[1])

    def test_multiple_policy_pairs_in_manifest_order(self):
        args=model();args[2].append('copy');args[5]['shared','copy']=args[5]['shared','A']
        p=analyse(*args)['pairs']
        self.assertEqual([(v['left'],v['right'],v['attainable_differences']) for v in p],
                         [('D','A',[-1,1]),('D','copy',[-1,1]),('A','copy',[0])])

    def test_single_policy_has_no_pair(self):
        args=model();args[2].pop()
        self.assertEqual(analyse(*args)['witnesses'],[])

    def test_format3_enrolment(self):
        self.assertEqual(report('reset'),audit_reviews(CASES/'reset.json',all_batches=True))

    def test_cli_budget_error_allows_complete_retry(self):
        d=json.loads((CASES/'spanning_after_check.json').read_text())
        for key in ('logs','roster','reference'):d[key]=str(CASES/d[key])
        for b in d['batches']:
            for plan in b['plans'].values():plan['path']=str(CASES/plan['path'])
        scale=json.loads((CASES/d['closing_scale']).read_text())
        with TemporaryDirectory() as temp,contextlib.redirect_stderr(io.StringIO()) as err,contextlib.redirect_stdout(io.StringIO()):
            root=Path(temp);dest=root/'audit';sp=root/'scale.json';mf=root/'manifest.json'
            d['closing_scale']=str(sp);mf.write_text(json.dumps(d))
            sp.write_text(json.dumps(dict(scale,search_budget=1)))
            with self.assertRaises(SystemExit):main(['audit-reviews',str(mf),str(dest)])
            self.assertIn('search_budget',err.getvalue());self.assertFalse(dest.exists())
            sp.write_text(json.dumps(dict(scale,search_budget=200)))
            main(['audit-reviews',str(mf),str(dest)])
            self.assertEqual(len(list(dest.glob('*'))),10)


class ExactFeasibility(unittest.TestCase):
    def test_intersect_open_planes_thinner_than_binary_precision(self):
        eps=F(1,10**32)
        box=[(F(0),F(1))]*2
        rows=[((1,-1),F(0),True),((-1,1),eps,True)]
        p=witness(box,rows,SearchBudget(200))
        self.assertTrue(all(isinstance(x,F) for x in p));self.assertTrue(0<p[1]-p[0]<eps)

    def test_open_face_cannot_be_replaced_by_closed_face(self):
        self.assertIsNone(witness([(F(0),F(1))],[((1,),F(1,2),True),((-1,),F(-1,2),False)],SearchBudget(200)))

    def test_closed_singleton_is_feasible(self):
        self.assertEqual(witness([(F(2,7),F(2,7))],[],SearchBudget(200)),(F(2,7),))

    def test_zero_normal_contradiction(self):
        self.assertIsNone(witness([(F(0),F(1))],[((0,),0,True)],SearchBudget(20)))

    def test_parallel_bounds_keep_strongest_open_row(self):
        conditions=[((1,1),1,False),((2,2),2,True),((-1,-1),-1,False)]
        self.assertIsNone(witness([(F(0),F(1))]*2,conditions,SearchBudget(100)))

    def test_three_missing_coordinates_reconstructed(self):
        rows=[((1,1,1),F(1,11),True),((-1,0,-1),F(-1,23),True)]
        p=witness([(F(0),F(1))]*3,rows,SearchBudget(500))
        self.assertTrue(all(holds(row,p) for row in rows))

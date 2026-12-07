import csv
import json
import random
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
from io import StringIO
from itertools import combinations_with_replacement
from math import inf
from pathlib import Path

from ganguereplay import Config, EncoderTrace, Object, assess, audit_coverage, replay
from ganguereplay.cli import main
from ganguereplay.coverage import _order_upper
from ganguereplay.encoder import CoverageError
from ganguereplay.files import analyse, load_encoder, load_scene
from ganguereplay.replay import Decision

EX = Path(__file__).resolve().parents[1]/"examples"


def case(name, policy="deadline"):
    src=EX/("reference_"+name)
    frames,truth,cfg=load_scene(src)
    enc=load_encoder(src,cfg)
    decisions=replay(frames,cfg,policy)[0]
    return decisions,truth,cfg,enc


def event(t=.5,y=0,x=1,i=1):
    return Decision(i,"gangue",1,2,0,t-.08,t,t+.1,t,0,x,y,0)


def limits(a):
    return a.summary["identified_target_lower"],a.summary["possible_target_upper"]


class ReferenceBands(unittest.TestCase):
    def test_strict_point_estimate_and_interval_use_same_short_gap(self):
        enc=EncoderTrace([(0,1),(.2,2)],.2)
        band=enc.bounds_at(.05)
        self.assertEqual((band.lower,band.upper,band.support),(1.25,1.25,"interpolated"))
        self.assertEqual(enc.at(.05),band.lower)

    def test_flat_outage_remains_unavailable_in_strict_interface(self):
        enc=EncoderTrace([(0,2),(1,2)])
        with self.assertRaises(CoverageError):enc.at(.2)
        self.assertEqual(enc.bounds_at(.2).support,"flat_gap")
        self.assertEqual(enc.travel_bounds(.2,.8),(0,0))

    def test_gap_preserves_both_measured_endpoints(self):
        enc=EncoderTrace([(0,1),(1,3)])
        self.assertEqual((enc.bounds_at(.4).lower,enc.bounds_at(.4).upper),(1,3))
        self.assertEqual(enc.travel_bounds(.2,.8),(0,2))
        self.assertEqual(enc.travel_bounds(0,1),(2,2))

    def test_equal_physical_time_is_zero_even_inside_gap(self):
        enc=EncoderTrace([(0,1),(1,3)])
        for t in (-1,.2,2):
            self.assertEqual(enc.travel_bounds(t,t),(0,0))

    def test_censored_ends_are_one_sided(self):
        enc=EncoderTrace([(0,1),(1,3)])
        self.assertEqual((enc.bounds_at(-1).lower,enc.bounds_at(2).upper),(-inf,inf))
        self.assertEqual(enc.travel_bounds(-1,2),(2,inf))
        self.assertEqual(enc.travel_bounds(1,2),(0,inf))

    def test_bad_time_order_and_nonfinite_time(self):
        enc=EncoderTrace([(0,1),(1,3)])
        for pair in [(1,0),(0,inf)]:
            with self.assertRaises(ValueError):enc.travel_bounds(*pair)

    def test_timestamp_roundoff_at_measured_reading(self):
        enc=EncoderTrace([(0,0),(.3,1)])
        self.assertEqual(enc.bounds_at(.1+.2).support,"sample")


class RecordedGeometry(unittest.TestCase):
    def test_first_known_reservation_survives_unrelated_gap(self):
        ds,truth,cfg,enc=case("gap")
        r=assess(ds,truth,cfg,encoder=enc)
        self.assertFalse(r.stats["scored"])
        self.assertIsNone(r.stats["recovered_targets"])
        self.assertEqual(limits(r.coverage),(1,2))
        self.assertEqual([c["status"] for c in r.coverage.contacts],["identified_target","unresolved"])
        self.assertEqual(r.coverage.candidates[1]["x_low_m"],1.5)
        self.assertEqual(r.coverage.candidates[1]["x_high_m"],2.5)

    def test_plateau_uniquely_identifies_second_target(self):
        ds,truth,cfg,enc=case("plateau")
        a=audit_coverage(ds,truth,cfg,enc)
        self.assertEqual(limits(a),(2,2))
        self.assertEqual(a.contacts[1]["support"],"flat_gap")

    def test_end_of_record_reports_separate_clearance(self):
        ds,truth,cfg,enc=case("tail")
        a=audit_coverage(ds,truth,cfg,enc)
        self.assertEqual(limits(a),(1,2))
        self.assertEqual([o["clearance_at_end"] for o in a.objects],["observed_by_end","not_reached_by_end"])
        self.assertIsNone(a.candidates[1]["x_high_m"])

    def test_uncertain_passage_before_record_can_block_unique_id(self):
        cfg=Config(window_in_m=.9,window_out_m=1.3)
        enc=EncoderTrace([(0,0),(.5,1),(1,2)])
        truth=[Object("A","gangue",0,0),Object("B","coal",-.2,0)]
        a=audit_coverage([event()],truth,cfg,enc)
        self.assertEqual(limits(a),(0,1))
        self.assertEqual(a.contacts[0]["always_in_gate_ids"],["A"])
        self.assertEqual(a.contacts[0]["possible_ids"],["A","B"])

    def test_later_upstream_passage_cannot_explain_previous_contact(self):
        a=audit_coverage([event()], [Object("B","gangue",.75,0)],Config(),
                         EncoderTrace([(0,0),(1,2)]))
        self.assertEqual(a.contacts[0]["status"],"no_candidate")
        self.assertEqual(limits(a),(0,0))

    def test_lateral_gate_rules_out_overlap_even_with_unbounded_position(self):
        a=audit_coverage([event(2)], [Object("B","gangue",-.2,.2)],Config(),
                         EncoderTrace([(0,0),(1,2)]))
        self.assertEqual(a.contacts[0]["status"],"no_candidate")

    def test_empty_cohort_and_empty_reservations(self):
        enc=EncoderTrace([(0,0),(1,2)])
        a=audit_coverage([event()],[],Config(),enc)
        self.assertIsNone(a.summary["lower_fraction"])
        a=audit_coverage([], [Object("B","gangue",2,0)],Config(),enc)
        self.assertEqual(limits(a),(0,0))
        self.assertEqual(a.objects[0]["clearance_at_end"],"not_reached_by_end")

    def test_duplicate_ids_and_missing_sources_rejected(self):
        o=Object("A","gangue",0,0);e=EncoderTrace([(0,0),(1,2)])
        for truth,enc in (([o,o],e),(None,e),([o],None)):
            with self.assertRaises(ValueError):audit_coverage([],truth,Config(),enc)

    def test_uncertain_clearance_and_future_passage(self):
        enc=EncoderTrace([(0,0),(1,3)])
        a=audit_coverage([], [Object("A","gangue",.5,0),Object("B","coal",2,0)],Config(),enc)
        self.assertEqual([v["clearance_at_end"] for v in a.objects],["uncertain_at_end","not_reached_by_end"])

    def test_one_target_cannot_be_credited_twice(self):
        ds,truth,cfg,enc=case("gap")
        a=audit_coverage([ds[1],ds[1]],truth,cfg,enc)
        self.assertEqual(limits(a),(0,1))
        self.assertEqual(len(a.matching),1)

    def test_canonical_full_log_agrees_with_strict_scores(self):
        for rule in ("confidence","deadline","travel"):
            ds,truth,cfg,enc=case("full",rule)
            result=assess(ds,truth,cfg,encoder=enc,coverage_audit=True)
            self.assertEqual(limits(result.coverage),(result.stats["recovered_targets"],result.stats["geometric_upper_targets"]))

    def test_non_target_has_own_identity_without_target_credit(self):
        ds,truth,cfg,enc=case("full")
        truth=[replace(o,label="coal") for o in truth]
        a=audit_coverage(ds,truth,cfg,enc)
        self.assertEqual(limits(a),(0,0))
        self.assertTrue(all(c["status"]=="identified_non_target" for c in a.contacts))

    def test_record_order_and_encoder_offset_do_not_change_counts(self):
        ds,truth,cfg,enc=case("gap")
        shifted=EncoderTrace(zip(enc.times,[v+100 for v in enc.positions]),enc.max_gap_s)
        a=audit_coverage(ds,reversed(truth),cfg,shifted)
        self.assertEqual(limits(a),(1,2))
        self.assertEqual([q["x_low_m"] for q in a.candidates],[2,1.5])

    def test_object_and_contact_ledgers_keep_arbitrary_utf8_ids(self):
        ds,truth,cfg,enc=case("gap")
        truth=[replace(o,id='标,"'+o.id) for o in truth]
        a=audit_coverage(ds,truth,cfg,enc)
        self.assertEqual(a.contacts[1]["possible_ids"],['标,"B'])


class TemporalUpper(unittest.TestCase):
    def test_time_order_removes_unattainable_second_identity(self):
        enc=EncoderTrace([(-1,0),(0,1),(1,2.4)])
        cfg=Config(window_in_m=.9,window_out_m=1.1)
        truth=[Object("A","gangue",-1,-.1),Object("B","gangue",0,.1)]
        ds=[event(.4,.1),event(.6,-.1,i=2)]
        a=audit_coverage(list(reversed(ds)),truth,cfg,enc)
        self.assertEqual(a.summary["matching_target_upper"],2)
        self.assertEqual(limits(a),(0,1))
        # Ordering alone can credit the same piece twice.
        a=audit_coverage([ds[0],event(.45,.1,i=3),ds[1]],truth,cfg,enc)
        self.assertEqual(limits(a),(0,2))

    def test_incompatible_greedy_first_choice_can_be_skipped(self):
        groups=[(1,[(9,9)]),(2,[(1,1)]),(3,[(2,3)]),(4,[(4,4)])]
        self.assertEqual(_order_upper(groups,4),3)

    def test_order_solver_matches_independent_enumeration(self):
        gen=random.Random(8807)
        for _ in range(220):
            groups=[]
            for i in range(gen.randint(1,6)):
                bands=[tuple(sorted(gen.sample(range(8),2))) for j in range(gen.randrange(4))]
                groups.append((i,bands))
            states={(-1,0)}
            for _,bands in groups:
                choices={x for lo,hi in bands for x in range(lo,hi+1)}
                states |= {(x,n+1) for last,n in states for x in choices if x>=last}
            true=max(n for _,n in states)
            for cap in (0,2,len(groups)):
                self.assertEqual(_order_upper(list(reversed(groups)),cap),min(cap,true))

    def test_global_monotone_completions_never_fall_outside_report(self):
        gen=random.Random(3837)
        cfg=Config(window_in_m=.5,window_out_m=2.5,match_x_m=.24,match_y_m=.06)
        for _ in range(80):
            y=[gen.choice([0,.05,.1]) for _ in range(2)]
            truth=[Object("A","gangue",-1,y[0]),Object("B","gangue",0,y[1]),Object("C","coal",0,.05)]
            ds=[event(t,gen.choice([0,.05,.1]),gen.choice([.75,1,1.25,1.5]),i) for i,t in enumerate((.3,.6,.8))]
            enc=EncoderTrace([(-1,0),(0,.5),(1,2)])
            lower,upper=limits(audit_coverage(ds,truth,cfg,enc))
            for a,b,c in combinations_with_replacement(range(2,9),3):
                known=EncoderTrace([(-1,0),(0,.5),(.3,a/4),(.6,b/4),(.8,c/4),(1,2),(2,4)])
                strict=assess(ds,truth,cfg,encoder=known)
                self.assertLessEqual(lower,strict.stats["recovered_targets"])
                self.assertGreaterEqual(upper,strict.stats["geometric_upper_targets"])


class CoverageEntryPoints(unittest.TestCase):
    def test_cli_partial_and_full_outputs(self):
        with tempfile.TemporaryDirectory() as tmp, redirect_stdout(StringIO()):
            root=Path(tmp)
            for name,flag in (("gap",[]),("full",["--audit-coverage"])):
                dest=root/name
                main(["replay",str(EX/("reference_"+name)),str(dest),*flag])
                for rule in ("deadline","travel","confidence"):
                    folder=dest/rule/"reference_coverage"
                    self.assertEqual(len(list(folder.iterdir())),5)
                    with (folder/"contacts.csv").open() as f: rows=list(csv.DictReader(f))
                    self.assertIsInstance(json.loads(rows[0]["possible_ids"]),list)
                self.assertEqual((dest/"deadline/decisions.csv").read_bytes(),
                                 (EX/"conflict_expected/deadline/decisions.csv").read_bytes())

    def test_explicit_audit_requires_independent_encoder(self):
        with tempfile.TemporaryDirectory() as tmp, redirect_stdout(StringIO()),redirect_stderr(StringIO()):
            dest=Path(tmp)/"replay"
            with self.assertRaises(SystemExit) as error:
                main(["replay",str(EX/"conflict"),str(dest),"--audit-coverage"])
            self.assertEqual(error.exception.code,2)
            self.assertFalse(dest.exists())

    def test_complete_default_keeps_original_summary(self):
        ds,truth,cfg,enc=case("full")
        r=assess(ds,truth,cfg,encoder=enc)
        self.assertIsNone(r.coverage)
        self.assertNotIn("reference_coverage",r.stats)

    def test_public_analyse_propagates_explicit_request(self):
        frames,truth,cfg=load_scene(EX/"reference_full")
        enc=load_encoder(EX/"reference_full",cfg)
        summary,_,_,_=analyse(frames,truth,cfg,"deadline",encoder=enc,coverage_audit=True)
        self.assertEqual(summary["reference_coverage"]["identified_target_lower"],2)

    def test_feedback_without_reference_remains_unassessed(self):
        ds,truth,cfg,_=case("full")
        a=assess(ds,truth,cfg,require_encoder=True)
        self.assertEqual(a.stats["evaluation_status"],"missing_reference_encoder")
        self.assertIsNone(a.coverage)

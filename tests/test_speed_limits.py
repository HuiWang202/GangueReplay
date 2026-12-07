import csv
from contextlib import redirect_stderr, redirect_stdout
from fractions import Fraction
from io import StringIO
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest

from ganguereplay import Config, EncoderTrace, Object, assess, audit_coverage, audit_joint, replay
from ganguereplay.cli import main
from ganguereplay.encoder import CoverageError
from ganguereplay.files import analyse, load_encoder, load_scene
from ganguereplay.jointio import verify_joint
from ganguereplay.replay import Decision

EX=Path(__file__).resolve().parents[1]/"examples"


def event(t,x,y=0):
    return Decision(1,"gangue",1,2,0,t-.01,t,t+.01,t,0,x,y,0)


def study(name):
    folder=EX/name
    frames,objs,cfg=load_scene(folder)
    return replay(frames,cfg)[0],objs,cfg,load_encoder(folder,cfg)


class SpeedBounds(unittest.TestCase):
    def test_two_sided_cones_in_gap(self):
        e=EncoderTrace([(0,0),(1,2)],.1,max_speed_m_s=3)
        self.assertEqual((e.bounds_at(.25).lower,e.bounds_at(.25).upper),(0.,.75))
        self.assertEqual((e.bounds_at(.75).lower,e.bounds_at(.75).upper),(1.25,2.))

    def test_reaching_limit_through_entire_gap_forces_position(self):
        e=EncoderTrace([(0,0),(1,2)],max_speed_m_s=2)
        self.assertEqual((e.bounds_at(.45).lower,e.bounds_at(.45).upper),(.9,.9))
        with self.assertRaises(CoverageError):e.at(.45)

    def test_equal_endpoints_and_zero_speed_force_stationary_tails(self):
        e=EncoderTrace([(0,7),(1,7)],max_speed_m_s=0)
        for t in (-2,.5,3):
            self.assertEqual((e.bounds_at(t).lower,e.bounds_at(t).upper),(7,7))

    def test_exterior_cones_allow_only_reachable_displacements(self):
        e=EncoderTrace([(0,5),(1,6)],max_speed_m_s=2)
        self.assertEqual((e.bounds_at(-.5).lower,e.bounds_at(-.5).upper),(4,5))
        self.assertEqual((e.bounds_at(1.5).lower,e.bounds_at(1.5).upper),(6,7))
        self.assertEqual(e.travel_bounds(-1,-.9),(0,.2))
        self.assertEqual(e.travel_bounds(2,2.1),(0,.2))

    def test_relative_travel_limited_even_with_overlapping_wide_bands(self):
        e=EncoderTrace([(0,0),(10,10)],max_speed_m_s=2)
        self.assertEqual(e.travel_bounds(5,5.1),(0,.2))
        cfg=Config(window_in_m=.95,window_out_m=1.05)
        ds=[event(5.1,1)]
        objects=[Object("A","gangue",5,0)]
        self.assertEqual(audit_coverage(ds,objects,cfg,e).candidates,[])
        self.assertEqual(audit_joint(ds,objects,cfg,e).summary["maximum_upper"],0)

    def test_absolute_offset_cancels_exactly_in_complete_run(self):
        e=EncoderTrace([(0,2**50),(.75,2**50+1),(1.5,2**50+2)],1,max_speed_m_s=2)
        cfg=Config(window_in_m=.32,window_out_m=.36,match_x_m=.002)
        a=assess([event(.25,1/3)],[Object("A","gangue",0,0)],cfg,encoder=e)
        self.assertEqual((a.stats["recovered_targets"],a.joint.summary["individually_confirmed_targets"]),(1,1))
        self.assertAlmostEqual(a.contacts[0]["reference_x_m"],1/3)

    def test_supported_interpolation_can_have_nondecimal_denominator(self):
        e=EncoderTrace([(0,0),(.75,1)],1,max_speed_m_s=2)
        self.assertEqual(e.model_band(.25).lower,Fraction(1,3))
        self.assertEqual(e.at(.25),1/3)

    def test_very_close_query_is_distinct_under_finite_speed(self):
        e=EncoderTrace([(0,0),(1,1)],.2,max_speed_m_s=1)
        self.assertLess(e.model_band(.99999999999).upper,1)
        self.assertEqual(e.bounds_at(1).support,"sample")

    def test_elapsed_time_and_human_decimal_endpoint_equality(self):
        e=EncoderTrace([(.1,.1),(.3,.7)],.05,max_speed_m_s=3)
        self.assertEqual(e.model_band(.2).lower,Fraction(2,5))

    def test_invalid_rate_value_or_source_rejected(self):
        for v in (-.01,float("nan"),float("inf"),True):
            with self.assertRaises(ValueError):EncoderTrace([(0,0),(1,0)],max_speed_m_s=v)
        for source in ("",4):
            with self.assertRaises(ValueError):EncoderTrace([(0,0),(1,0)],max_speed_m_s=3,limit_source=source)
        with self.assertRaises(ValueError):EncoderTrace([(0,0),(1,0)],limit_source="test")

    def test_contradiction_in_unused_interval_names_raw_interval(self):
        with self.assertRaisesRegex(ValueError,"1 to 2 s.*require 3"):
            EncoderTrace([(0,0),(1,1),(2,4)],max_speed_m_s=2)

    def test_zero_cap_rejects_moving_encoder(self):
        with self.assertRaisesRegex(ValueError,"above declared"):
            EncoderTrace([(0,0),(1,1e-12)],max_speed_m_s=0)

    def test_limit_omitted_preserves_unbounded_tails(self):
        e=EncoderTrace([(0,0),(1,2)])
        self.assertEqual((e.bounds_at(-1).lower,e.bounds_at(2).upper),(-float("inf"),float("inf")))

    def test_reference_cannot_match_before_passage_on_stationary_belt(self):
        e=EncoderTrace([(0,0),(1,0),(2,0),(3,2)],2,max_speed_m_s=2)
        cfg=Config(window_in_m=0,window_out_m=1,match_x_m=.05)
        a=assess([event(.5,0)],[Object("A","gangue",1,.0)],cfg,encoder=e)
        self.assertTrue(a.stats["scored"])
        self.assertEqual((a.stats["no_match"],a.joint.summary["maximum_upper"]),(1,0))

    def test_each_pair_individually_possible_joint_maximum_one(self):
        ds,objs,cfg,enc=study("speed_pair")
        partial=audit_coverage(ds,objs,cfg,enc)
        self.assertEqual([x["object_id"] for x in partial.candidates],["A","B","B"])
        self.assertEqual((partial.summary["possible_target_upper"],audit_joint(ds,objs,cfg,enc).summary["maximum_upper"]),(2,1))

    def test_approximate_boundary_and_large_cap_match_old_maximum(self):
        ds,objs,cfg,original=study("speed_pair")
        for limit,want in ((2.99999,1),(3.0,2),(4,2)):
            e=EncoderTrace(zip(original.times,original.positions),original.max_gap_s,max_speed_m_s=limit)
            self.assertEqual(audit_joint(ds,objs,cfg,e).summary["maximum_upper"],want)

    def test_saturation_resolves_an_identity_without_inventing_measurements(self):
        ds,objs,cfg,enc=study("speed_saturated")
        a=assess(ds,objs,cfg,encoder=enc)
        self.assertFalse(a.stats["scored"])
        self.assertEqual(a.joint.summary["individually_confirmed_targets"],2)
        self.assertEqual(a.coverage.contacts[1]["support"],"gap")

    def test_empty_log_still_exposes_all_measured_segments(self):
        e=EncoderTrace([(0,0),(1,1),(2,1)],max_speed_m_s=2)
        a=audit_joint([],[],Config(),e)
        self.assertEqual([r["margin_m"] for r in a.segments],[1,2])

    def test_unsearched_bound_contains_optimum(self):
        ds,objs,cfg,enc=study("speed_pair_boundary")
        a=audit_joint(ds,objs,cfg,enc,max_nodes=0).summary
        self.assertLessEqual(a["witnessed_targets"],2)
        self.assertGreaterEqual(a["maximum_upper"],2)

    def test_python_analyse_uses_attached_rate(self):
        f,o,c=load_scene(EX/"speed_pair")
        out=analyse(f,o,c,"deadline",encoder=load_encoder(EX/"speed_pair",c))[0]
        self.assertEqual(out["joint_geometry"]["maximum_upper"],1)


class SpeedFiles(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name);self.scene=self.root/"scene";self.out=self.root/"out"
        shutil.copytree(EX/"speed_pair",self.scene)
        self.declaration=self.scene/"reference_limit.json"

    def go(self,*args):
        with redirect_stdout(StringIO()),redirect_stderr(StringIO()):
            main(["replay",str(self.scene),str(self.out),*args])

    def test_saved_intervals_join_queries_and_original_samples(self):
        self.go();folder=self.out/"deadline/joint_geometry"
        with (folder/"segments.csv").open() as f:rows=list(csv.DictReader(f))
        self.assertEqual([float(r["end_s"]) for r in rows],[0,.4,.55,.7,1])
        self.assertTrue(all(float(r["margin_m"])>=0 for r in rows))
        for policy in ("confidence","travel","deadline"):
            self.assertTrue(verify_joint(self.scene,self.out,policy,recompute=True)["witness_valid"])

    def test_changed_limit_or_source_invalidates_witness(self):
        self.go()
        spec=json.loads(self.declaration.read_text())
        for key,value in (("source","changed"),("max_speed_m_s",3)):
            self.declaration.write_text(json.dumps(spec|{key:value}))
            with self.assertRaisesRegex(ValueError,"inputs differ"):verify_joint(self.scene,self.out)

    def test_tampered_segment_table_rejected(self):
        self.go();p=self.out/"deadline/joint_geometry/segments.csv"
        with p.open() as f:r=list(csv.DictReader(f))
        r[0]["average_speed_m_s"]="99"
        with p.open("w",newline="") as f:
            writer=csv.DictWriter(f,fieldnames=r[0].keys());writer.writeheader();writer.writerows(r)
        with self.assertRaisesRegex(ValueError,"segment values differ"):verify_joint(self.scene,self.out)

    def test_individually_valid_positions_cannot_break_adjacent_speed(self):
        self.go();p=self.out/"deadline/joint_geometry/positions.csv"
        with p.open() as f:r=list(csv.DictReader(f))
        # Both .4 and .55 positions lie in their own marginal bands, but their difference is too large.
        for row in r:
            if float(row["time_s"])==.55:row.update(position_m="1.6",position_units="8",position_denominator="5")
        with p.open("w",newline="") as f:
            writer=csv.DictWriter(f,fieldnames=r[0].keys());writer.writeheader();writer.writerows(r)
        with self.assertRaisesRegex(ValueError,"exceeds reference speed"):verify_joint(self.scene,self.out)

    def test_inconsistent_run_fails_without_partial_output(self):
        self.declaration.write_text('{"max_speed_m_s":1.3}')
        with self.assertRaises(SystemExit):self.go()
        self.assertFalse(self.out.exists())

    def test_unexpected_field_and_missing_limit_rejected(self):
        for body in ('{"max_speed_m_s":2.5,"spped":4}','{}','{"max_speed_m_s":null}','[]'):
            self.declaration.write_text(body)
            with self.assertRaises(SystemExit):self.go()
            self.assertFalse(self.out.exists())

    def test_missing_independent_encoder_rejected(self):
        (self.scene/"encoder.csv").unlink()
        with self.assertRaises(SystemExit):self.go()
        self.assertFalse(self.out.exists())

    def test_missing_passages_rejected(self):
        (self.scene/"truth.csv").unlink()
        with self.assertRaises(SystemExit):self.go()
        self.assertFalse(self.out.exists())

    def test_omitting_declaration_reproduces_previous_witness(self):
        self.declaration.unlink();self.go()
        old=EX/"joint_ordered_expected/deadline/joint_geometry"
        for f in old.iterdir():
            self.assertEqual(f.read_bytes(),(self.out/"deadline/joint_geometry"/f.name).read_bytes())

    def test_aligned_scene_keeps_limit_and_replays_mapped_encoder(self):
        spec={"run_id":"test","reference_clock":"line",
              "channels":{"frames.csv":{"capture_s":"line","ready_s":"line"},
                          "truth.csv":{"zero_s":"line"},"encoder.csv":{"t_s":"counter"}},
              "devices":{"counter":{"max_rate_error_ppm":0,"max_anchor_gap_s":3}}}
        (self.scene/"clock_map.json").write_text(json.dumps(spec))
        (self.scene/"clock_pulses.csv").write_text("run_id,device,pulse_id,role,local_s,reference_s,uncertainty_s\n"
                                                 "test,counter,first,anchor,1,-1,0\ntest,counter,last,anchor,3,1,0\n")
        (self.scene/"encoder.csv").write_text("t_s,distance_m\n1,0\n2,1\n3,2.4\n")
        self.go()
        aligned=self.root/"aligned";translated=self.root/"translated"
        with redirect_stdout(StringIO()):
            main(["align-clocks",str(self.scene),str(aligned)])
            main(["replay",str(aligned),str(translated)])
        self.assertEqual((aligned/"reference_limit.json").read_bytes(),self.declaration.read_bytes())
        for name in ("summary.json","positions.csv","segments.csv","credits.csv"):
            subset=Path("deadline/joint_geometry")/name
            self.assertEqual((translated/subset).read_bytes(),(self.out/subset).read_bytes())
        self.assertTrue(verify_joint(aligned,translated,recompute=True)["witness_valid"])

import csv
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
from fractions import Fraction
from io import StringIO
import json
from pathlib import Path
import random
import shutil
import tempfile
import unittest

from ganguereplay import Config, EncoderTrace, Object, assess, audit_joint, replay
from ganguereplay.cli import main
from ganguereplay.files import analyse, load_encoder, load_scene
from ganguereplay.jointio import verify_joint
from ganguereplay.replay import Decision

EX=Path(__file__).resolve().parents[1]/"examples"


def data(name):
    scene=EX/name
    frames,objects,cfg=load_scene(scene)
    return replay(frames,cfg)[0],objects,cfg,load_encoder(scene,cfg)


def event(i,t,x,y=0):
    return Decision(i,"gangue",1,2,0,t-.01,t,t+.01,t,0,x,y,0)


class JointModel(unittest.TestCase):
    def test_repeated_identity_cannot_make_a_reversal_feasible(self):
        a=audit_joint(*data("joint_repeat"))
        self.assertEqual((a.summary["relaxed_upper"],a.summary["maximum_upper"]),(2,1))
        self.assertEqual((a.summary["individually_confirmed_targets"],len(a.credits)),(0,1))

    def test_ordered_control_has_a_two_object_witness(self):
        a=audit_joint(*data("joint_ordered"))
        self.assertEqual({c["object_id"] for c in a.credits},{"A","B"})
        self.assertEqual(a.summary["maximum_upper"],2)

    def test_unknown_common_passage_is_one_variable(self):
        a=audit_joint(*data("joint_passage"))
        self.assertEqual(a.summary["relaxed_upper"],2)
        self.assertEqual(a.summary["maximum_upper"],1)
        self.assertEqual(sum(r["time_s"]==0 for r in a.positions),1)

    def test_shared_contact_time_uses_one_position(self):
        cfg=Config(window_in_m=.5,window_out_m=2,match_x_m=.03)
        objs=[Object("A","gangue",-1,-.1),Object("B","gangue",0,.1)]
        dec=[event(1,.5,1,-.1),event(2,.5,1,.1)]
        a=audit_joint(dec,objs,cfg,EncoderTrace([(-1,0),(0,1),(1,3)]))
        self.assertEqual(a.summary["maximum_upper"],1)

    def test_known_reference_gap_does_not_force_the_maximum_to_occur(self):
        a=audit_joint(*data("reference_gap"))
        self.assertEqual((a.summary["individually_confirmed_targets"],a.summary["maximum_upper"]),(1,2))

    def test_entirely_measured_geometry_can_need_no_search(self):
        a=audit_joint(*data("reference_full"),max_nodes=0)
        self.assertEqual((a.summary["nodes_examined"],a.summary["status"]),(0,"maximum_proved"))
        self.assertEqual(len(a.credits),2)

    def test_zero_budget_reports_attained_and_unresolved_cap(self):
        a=audit_joint(*data("joint_repeat"),max_nodes=0)
        self.assertEqual((a.summary["witnessed_targets"],a.summary["maximum_upper"],a.summary["status"]),
                         (1,2,"budget_limited"))

    def test_increasing_budget_narrows_certificate_monotonically(self):
        summaries=[audit_joint(*data("joint_repeat"),max_nodes=n).summary for n in range(8)]
        for a,b in zip(summaries,summaries[1:]):
            self.assertLessEqual(a["witnessed_targets"],b["witnessed_targets"])
            self.assertGreaterEqual(a["maximum_upper"],b["maximum_upper"])
        self.assertEqual(summaries[-1]["status"],"maximum_proved")

    def test_output_is_deterministic_for_reference_permutations(self):
        ds,obs,cfg,enc=data("joint_repeat")
        self.assertEqual(audit_joint(ds,obs,cfg,enc),audit_joint(iter(ds),reversed(obs),cfg,enc))

    def test_duplicate_reference_id_and_invalid_budget_raise(self):
        ds,obs,cfg,enc=data("joint_passage")
        with self.assertRaises(ValueError):audit_joint(ds,obs+obs,cfg,enc)
        for n in (-1,.5,True):
            with self.assertRaises(ValueError):audit_joint(ds,obs,cfg,enc,max_nodes=n)

    def test_no_references_or_reservations(self):
        cfg=Config();enc=EncoderTrace([(0,1),(1,2)])
        a=audit_joint([],[],cfg,enc)
        self.assertEqual((a.summary["maximum_upper"],a.positions,a.credits),(0,[],[]))
        self.assertEqual(audit_joint([event(1,.5,2)],[],cfg,enc).summary["maximum_upper"],0)

    def test_unbounded_ends_admit_a_finite_constructive_witness(self):
        objs=[Object("A","gangue",-1,0),Object("B","gangue",1,.1)]
        cfg=Config(window_in_m=.9,window_out_m=1.1,match_x_m=.01)
        ds=[event(1,0,1),event(2,2,1,.1)]
        enc=EncoderTrace([(0,100),(.5,100)])
        a=audit_joint(ds,objs,cfg,enc)
        self.assertEqual(a.summary["maximum_upper"],2)
        pos=[Fraction(int(r["position_units"]),int(a.summary["coordinate_denominator"])) for r in a.positions]
        self.assertEqual(pos,sorted(pos))

    def test_offset_cancels_even_when_float_addition_loses_the_gate_width(self):
        ds,obs,cfg,enc=data("joint_repeat")
        shifted=EncoderTrace(zip(enc.times,[x+2**46 for x in enc.positions]),enc.max_gap_s)
        self.assertEqual(audit_joint(ds,obs,cfg,shifted).summary["maximum_upper"],1)

    def test_exact_gate_guard_and_one_value_beyond_it(self):
        cfg=Config(window_in_m=.25,window_out_m=2,match_x_m=.125)
        o=[Object("A","gangue",0,0)];d=[event(1,1,1)]
        for pos,maximum in [(1.125,1),(1.125+5e-11,1),(1.125+2e-10,0)]:
            a=audit_joint(d,o,cfg,EncoderTrace([(0,0),(1,pos)]))
            self.assertEqual(a.summary["maximum_upper"],maximum)

    def test_nontarget_can_block_confirmation_but_cannot_earn_target_credit(self):
        o=[Object("A","gangue",0,0),Object("B","coal",0,0)]
        a=audit_joint([event(1,1,2)],o,Config(),EncoderTrace([(0,0),(1,2)]))
        self.assertEqual((a.summary["individually_confirmed_targets"],a.summary["maximum_upper"]),(0,1))
        self.assertEqual(a.credits[0]["object_id"],"A")

    def test_contact_before_origin_excluded_and_same_time_travel_zero(self):
        cfg=Config(window_in_m=0,window_out_m=1)
        enc=EncoderTrace([(0,0),(1,1)])
        obj=[Object("A","gangue",.5,0)]
        self.assertEqual(audit_joint([event(1,.4,0)],obj,cfg,enc).summary["maximum_upper"],0)
        self.assertEqual(audit_joint([event(1,.5,0)],obj,cfg,enc).summary["maximum_upper"],1)

    def test_lateral_conflict_is_excluded(self):
        a=audit_joint([event(2,1,2,.1)],[Object("A","gangue",0,0)],Config(),EncoderTrace([(0,0),(1,2)]))
        self.assertEqual(a.summary["maximum_upper"],0)

    def test_fixed_and_variable_knots_across_two_outages(self):
        ds=[event(1,.4,.5),event(2,1.4,.5,.1)]
        cfg=Config(window_in_m=.1,window_out_m=1)
        objs=[Object("A","gangue",0,0),Object("B","gangue",1,.1)]
        a=audit_joint(ds,objs,cfg,EncoderTrace([(0,0),(1,1),(2,2)]))
        self.assertEqual(a.summary["maximum_upper"],2)

    def test_large_finite_reference_interpolates_without_subtraction_overflow(self):
        enc=EncoderTrace([(0,-1e308),(.1,1e308)],max_gap_s=.2)
        self.assertEqual(enc.at(.05),0)
        a=audit_joint([event(1,.05,2)],[Object("A","gangue",-.1,0)],Config(),enc)
        self.assertEqual(a.summary["maximum_upper"],0)

    def test_a_single_reservation_and_repeated_id_get_one_credit_each(self):
        enc=EncoderTrace([(0,0),(1,2)])
        o=[Object("A","gangue",0,0),Object("B","gangue",0,0)]
        self.assertEqual(audit_joint([event(1,1,2)],o,Config(),enc).summary["maximum_upper"],1)
        self.assertEqual(audit_joint([event(1,1,2),event(2,1,2)],o[:1],Config(),enc).summary["maximum_upper"],1)


class SavedJointWitness(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.scene=self.root/"scene";self.out=self.root/"out"
        shutil.copytree(EX/"joint_ordered",self.scene)
        with redirect_stdout(StringIO()):main(["replay",str(self.scene),str(self.out)])
        self.joint=self.out/"deadline/joint_geometry"

    def edit(self,file,fn):
        p=self.joint/file
        with p.open(newline="") as f:
            r=csv.DictReader(f);fields=r.fieldnames;rows=list(r)
        fn(rows)
        with p.open("w",newline="") as f:
            w=csv.DictWriter(f,fields);w.writeheader();w.writerows(rows)

    def test_cli_repeats_search_and_checks_every_position(self):
        text=StringIO()
        with redirect_stdout(text):main(["verify-joint",str(self.scene),str(self.out),"--recompute"])
        r=json.loads(text.getvalue())
        self.assertTrue(r["witness_valid"] and r["search_recomputed"])
        self.assertEqual((r["checked_positions"],r["checked_credits"]),(5,2))

    def test_same_id_cannot_be_reused_in_certificate(self):
        self.edit("credits.csv",lambda r:r[1].update(object_id=r[0]["object_id"]))
        with self.assertRaises(ValueError):verify_joint(self.scene,self.out)

    def test_wrong_displayed_witness_value_is_rejected(self):
        self.edit("positions.csv",lambda r:r[0].update(position_m="999"))
        with self.assertRaises(ValueError):verify_joint(self.scene,self.out)

    def test_duplicate_or_missing_knot_is_rejected(self):
        self.edit("positions.csv",lambda r:r.pop())
        with self.assertRaises(ValueError):verify_joint(self.scene,self.out)

    def test_gate_must_hold_on_saved_common_trajectory(self):
        def change(rows):
            for r in rows:
                if float(r["time_s"])>=.55:
                    scale=int(json.loads((self.joint/"summary.json").read_text())["coordinate_denominator"])
                    r.update(position_m="1.5",position_units=str(scale*3//2))
        self.edit("positions.csv",change)
        with self.assertRaisesRegex(ValueError,"outside credit gate"):verify_joint(self.scene,self.out)

    def test_conflicts_are_checked_when_search_is_repeated(self):
        self.edit("conflicts.csv",lambda r:r.append(dict(conflict_number=1,reservation_number=1,object_id="A")))
        with self.assertRaisesRegex(ValueError,"conflict rows"):verify_joint(self.scene,self.out,recompute=True)

    def test_changed_reference_breaks_input_binding(self):
        p=self.scene/"encoder.csv";p.write_text(p.read_text().replace("2.4","2.5"))
        with self.assertRaisesRegex(ValueError,"inputs differ"):verify_joint(self.scene,self.out)

    def test_all_three_policies_verified_and_missing_inputs_rollback(self):
        for rule in ("deadline","travel","confidence"):
            self.assertTrue(verify_joint(self.scene,self.out,rule,recompute=True)["witness_valid"])
        with redirect_stderr(StringIO()),self.assertRaises(SystemExit):
            main(["replay",str(EX/"conflict"),str(self.root/"bad"),"--joint-nodes","1"])
        self.assertFalse((self.root/"bad").exists())

    def test_full_audit_requires_request_and_python_option_selects_it(self):
        ds,obs,cfg,enc=data("reference_full")
        self.assertIsNone(assess(ds,obs,cfg,encoder=enc).joint)
        result=assess(ds,obs,cfg,encoder=enc,joint_nodes=0)
        self.assertEqual(result.joint.summary["witnessed_targets"],2)

    def test_negative_node_limit_fails_atomically(self):
        with redirect_stderr(StringIO()),self.assertRaises(SystemExit):
            main(["replay",str(self.scene),str(self.root/"bad"),"--joint-nodes","-1"])
        self.assertFalse((self.root/"bad").exists())

    def test_budget_limited_summary_reproduces(self):
        with redirect_stdout(StringIO()):
            main(["replay",str(EX/"joint_repeat"),str(self.root/"limited"),"--joint-nodes","1"])
        r=verify_joint(EX/"joint_repeat",self.root/"limited",recompute=True)
        self.assertEqual(r["reported_status"],"budget_limited")

    def test_python_analyse_reports_attainability(self):
        f,o,c=load_scene(self.scene)
        stats,*_=analyse(f,o,c,"deadline",encoder=load_encoder(self.scene,c),joint_nodes=512)
        self.assertEqual(stats["joint_geometry"]["maximum_upper"],2)

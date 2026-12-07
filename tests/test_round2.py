import csv
import json
import random
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from ganguereplay import Config, EncoderTrace, Object, assess, evaluate, replay
from ganguereplay.adapters import summarize_telemetry
from ganguereplay.association import match_edges
from ganguereplay.cli import main
from ganguereplay.encoder import CoverageError
from ganguereplay.files import load_encoder, load_scene, read_csv, save_replay
from ganguereplay.replay import Decision

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def decision(t=.8, x=2.0, y=0, track=1):
    return Decision(track,"gangue",.9,2,.04,.12,t,t+.1,t+.04,.04,x,y,0.0)


def brute_pairs(n, edges):
    """Exhaust every feasible assignment, including unmatched rows (small graphs only)."""
    choices = {i: [] for i in range(n)}
    for cost,i,j in edges:
        choices[i].append((j,cost))
    def visit(i, used):
        if i == n:
            return (0,0)
        best = visit(i+1,used)
        for j,cost in choices[i]:
            if j not in used:
                nneg,c = visit(i+1,used | {j})
                best = min(best,(nneg-1,c+cost))
        return best
    return visit(0,set())


class AssignmentTests(unittest.TestCase):
    def test_global_against_200_exhaustive_oracles(self):
        rng=random.Random(7301)
        for _ in range(200):
            n,m=rng.randint(1,5),rng.randint(1,5)
            edges=[(rng.randrange(1,11)/10,i,j) for i in range(n) for j in range(m) if rng.random()<.60]
            costs={(i,j):d for d,i,j in edges}
            pairs=match_edges(edges,1.0,"optimal")
            cardinality,minimum=brute_pairs(n,edges)
            self.assertEqual(len(pairs),-cardinality)
            self.assertAlmostEqual(sum(costs[p] for p in pairs),minimum,places=10)
            self.assertEqual(len({i for i,j in pairs}),len(pairs))
            self.assertEqual(len({j for i,j in pairs}),len(pairs))
            self.assertEqual(pairs,match_edges(list(reversed(edges)),1.0,"optimal"))

    def test_crowded_observations_remain_two_tracks(self):
        f,_,c=load_scene(EXAMPLES/"crowded_pair")
        _,global_audit,_=replay(f,c)
        _,greedy,_=replay(f,replace(c,association_method="greedy"))
        self.assertEqual(sorted(a["hits"] for a in global_audit),[2,2])
        self.assertEqual(sorted(a["hits"] for a in greedy),[1,1,2])

    def test_disconnected_components_and_ties(self):
        edges=[(.1,1,2),(.1,1,4),(.1,3,2),(.1,3,4),(.9,7,8)]
        pairs=match_edges(edges,1,"optimal")
        self.assertEqual(pairs,[(1,2),(3,4),(7,8)])

    def test_invalid_association_setting(self):
        with self.assertRaises(ValueError): Config(association_method="nearest")


class AssessmentTests(unittest.TestCase):
    def test_mixed_identity_invariant_to_reference_names_and_order(self):
        f,truth,c=load_scene(EXAMPLES/"ambiguous_contact")
        d=replay(f,c)[0]
        for rows in (truth, list(reversed(truth)),[replace(o,id="Z" if o.id=="A" else "A") for o in truth]):
            res=assess(d,rows,c)
            self.assertEqual(res.contacts[0]["outcome"],"ambiguous")
            self.assertEqual(res.contacts[0]["object_id"],"")
            self.assertEqual(res.stats["recovered_targets"],0)
            self.assertEqual(res.stats["non_target"],0)
            self.assertEqual(res.stats["unresolved_targets"],1)
            self.assertEqual(res.stats["missed_targets"],0)
            self.assertEqual(len(res.contacts[0]["candidate_ids"]),2)

    def test_ambiguous_then_unique_and_repeat(self):
        c=Config()
        objs=[Object('a','gangue',0,0),Object('b','gangue',0,.07)]
        res=assess([decision(y=.035),decision(y=0),decision(y=0)],objs,c)
        self.assertEqual([row["outcome"] for row in res.contacts],["ambiguous","new_target","repeat"])
        self.assertEqual([r["status"] for r in res.objects],["recovered","ambiguous_only"])
        self.assertEqual((res.stats["recovered_targets"],res.stats["unresolved_targets"],res.stats["missed_targets"]),(1,1,0))

    def test_no_detections_preserves_all_eligible_objects(self):
        o=[Object('x','gangue',0,0),Object('y','coal',0,.1)]
        r=assess([],o,Config())
        self.assertEqual([v["status"] for v in r.objects],["missed","non_target_untouched"])
        self.assertEqual(r.stats["recovery_fraction"],0.0)

    def test_public_evaluate_still_returns_two_items(self):
        contacts,stats=evaluate([],[],Config())
        self.assertEqual(contacts,[])
        self.assertIsNone(stats["recovery_fraction"])

    def test_indexed_candidates_agree_with_direct_enumeration(self):
        rng=random.Random(803)
        cfg=Config()
        truth=[Object(f"g{j}","gangue",rng.uniform(0,3),rng.uniform(-.2,.2)) for j in range(100)]
        ds=[decision(t=rng.uniform(.75,3.75),x=rng.uniform(1.89,2.11),y=rng.uniform(-.17,.17)) for _ in range(180)]
        ds.sort(key=lambda d:d.contact_s)
        enc=EncoderTrace([(i/10, 1.8*(i/10)+.08*(i/10)**2) for i in range(51)])
        for ref in (None,enc):
            res=assess(ds,truth,cfg,encoder=ref)
            self.assertEqual(res.stats["evaluation_status"],"complete")
            for d,row in zip(ds,res.contacts):
                ids=[]
                for o in truth:
                    x=(d.contact_s-o.zero_s)*cfg.belt_m_s if ref is None else ref.at(d.contact_s)-ref.at(o.zero_s)
                    if cfg.window_in_m<=x<=cfg.window_out_m and abs(x-d.x_m)<=cfg.match_x_m and abs(o.y-d.y_m)<=cfg.match_y_m:
                        ids.append(o.id)
                self.assertEqual(row["candidate_ids"],sorted(ids))

    def test_references_with_duplicate_id_are_rejected(self):
        o=Object("x","gangue",0,0)
        with self.assertRaises(ValueError): assess([], [o,o],Config())


class EncoderTests(unittest.TestCase):
    def test_slowdown_and_nominal_share_identical_reservations(self):
        p=EXAMPLES/"encoder_slowdown"
        fs,truth,cfg=load_scene(p)
        picks=replay(fs,cfg)[0]
        enc=load_encoder(p,cfg)
        self.assertAlmostEqual(enc.at(.8)-enc.at(0),1.60)
        self.assertEqual(assess(picks,truth,cfg).stats["recovered_targets"],1)
        self.assertEqual(assess(picks,truth,cfg,encoder=enc).stats["recovered_targets"],0)
        self.assertEqual(picks,replay(fs,cfg)[0])

    def test_cli_writes_ledger_and_handles_no_reference(self):
        from contextlib import redirect_stdout
        import io
        with tempfile.TemporaryDirectory() as temp, redirect_stdout(io.StringIO()):
            base=Path(temp)
            main(["replay",str(EXAMPLES/"encoder_slowdown"),str(base/"a")])
            main(["replay",str(EXAMPLES/"crowded_pair"),str(base/"b")])
            a=json.loads((base/"a/summary.json").read_text())
            self.assertTrue(all(r["reference_motion"]=="encoder" and r["recovered_targets"]==0 for r in a))
            self.assertEqual(read_csv(base/"a/deadline/objects.csv",["status"])[0]["status"],"missed")
            self.assertFalse((base/"b/deadline/objects.csv").exists())
            b=json.loads((base/"b/summary.json").read_text())
            self.assertTrue(all(r["evaluation_status"]=="no_reference" for r in b))

    def test_absolute_offset_pause_and_exact_gap_endpoints(self):
        enc=EncoderTrace([(-.1,80),(0,80),(.1,80.2),(.8,82),(1.,82.3)],.25)
        self.assertAlmostEqual(enc.at(-.05),80)
        self.assertAlmostEqual(enc.at(.05),80.1)
        self.assertEqual(enc.at(.8),82)
        with self.assertRaises(CoverageError):enc.at(.45)
        with self.assertRaises(CoverageError):enc.at(1.3)

    def test_no_estimate_when_contact_falls_in_gap(self):
        trace=EncoderTrace([(0,0),(.1,.25),(1.2,3)],.25)
        r=assess([decision()],[Object("g","gangue",0,0)],Config(),encoder=trace)
        self.assertFalse(r.stats["scored"])
        self.assertIn("gap",r.stats["coverage_issue"])
        self.assertIsNone(r.stats["recovery_fraction"])
        self.assertIsNone(r.stats["missed_targets"])
        self.assertEqual(r.objects[0]["status"],"unassessed")
        self.assertEqual(r.contacts[0]["outcome"],"unassessed")

    def test_incomplete_reference_tail_or_missing_origin(self):
        cfg=Config()
        trace=EncoderTrace([(0,0),(.8,2),(.9,2.25)],1)
        for zero_s in (-.05,.8):
            r=assess([], [Object("late","gangue",zero_s,0)],cfg,encoder=trace)
            self.assertFalse(r.stats["scored"])
            self.assertIsNone(r.stats["recovered_targets"])

    def test_malformed_trace_is_rejected(self):
        for points in ([], [(0,0)],[(0,0),(0,1)],[(0,2),(1,1)],[(0,0),(1,float('nan'))]):
            with self.assertRaises(ValueError): EncoderTrace(points)

    def test_metric_identical_when_displacement_is_constant_speed_with_offset(self):
        truth=[Object("g","gangue",0,.01)]
        cfg=Config()
        trace=EncoderTrace([(i/10,7+cfg.belt_m_s*i/10) for i in range(11)])
        enc=assess([decision()],truth,cfg,encoder=trace)
        nom=assess([decision()],truth,cfg)
        self.assertEqual(enc.objects,nom.objects)
        self.assertEqual(enc.contacts[0]["candidate_ids"],nom.contacts[0]["candidate_ids"])
        self.assertAlmostEqual(enc.contacts[0]["residual_x_m"],nom.contacts[0]["residual_x_m"])


class QualityTests(unittest.TestCase):
    def test_missing_watts_gap_and_supported_cycle(self):
        with tempfile.TemporaryDirectory() as temp:
            reports=summarize_telemetry(EXAMPLES/"current_fixture.csv",Path(temp)/"meter.csv")
            a,b,c=reports
            self.assertEqual((a["net_energy_j"],b["energy_status"],c["energy_status"]),(15,"missing_power","gap_exceeds_limit"))
            self.assertIsNone(c["net_energy_j"])
            self.assertEqual(c["max_observed_gap_s"],10)
            again=summarize_telemetry(EXAMPLES/"current_fixture.csv",Path(temp)/"wide.csv",max_gap_s=10)
            self.assertEqual(again[2]["net_energy_j"],1000)

    def test_duplicate_csv_header_not_silently_overwritten(self):
        with tempfile.TemporaryDirectory() as temp:
            f=Path(temp)/"x.csv"
            f.write_text("t_s,t_s,distance_m\n0,0,0\n")
            with self.assertRaisesRegex(ValueError,"duplicate column"):read_csv(f,["t_s"])

    def test_meter_partial_cycle_and_zero_threshold(self):
        with tempfile.TemporaryDirectory() as temp:
            t=Path(temp);f=t/"partial.csv"
            f.write_text("cycle_id,t_s,current_a,active_power_w\nA,0,1,100\n")
            self.assertEqual(summarize_telemetry(f,t/"a.csv")[0]["energy_status"],"insufficient_samples")
            with self.assertRaises(ValueError):summarize_telemetry(f,t/"b.csv",max_gap_s=0)


if __name__=="__main__":
    unittest.main()

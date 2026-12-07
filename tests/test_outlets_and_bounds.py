import csv
import io
import itertools
import json
import random
import shutil
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
from pathlib import Path

from ganguereplay import Config, EncoderTrace, Object, OutletEvent, assess, assess_outlets, replay
from ganguereplay.ambiguity import distinct_credit_matching
from ganguereplay.cli import main
from ganguereplay.files import load_outlet_events, load_reference, load_scene, save_scene
from ganguereplay.replay import POLICIES, Decision

EX = Path(__file__).resolve().parents[1] / "examples"


def call(*args):
    with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
        return main([str(a) for a in args])


def rows(path):
    with path.open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def contact(y=0, track=1):
    return Decision(track, "gangue", .9, 2, .04, .16, .8, .9, .84, .04, 2, y, 0)


class AmbiguityBoundsTests(unittest.TestCase):
    def test_all_512_three_by_three_graphs_against_enumeration(self):
        for mask in range(512):
            graph = {i: [str(j) for j in range(3) if mask & (1 << (3*i+j))] for i in range(3)}
            options = [[None, *graph[i]] for i in range(3)]
            definitive = max(len(set(fill)-{None}) for fill in itertools.product(*options))
            witness = distinct_credit_matching(graph)
            self.assertEqual(len(set(witness.values())), definitive)
            self.assertEqual(len(witness), definitive)
            self.assertTrue(all(t in graph[i] for i,t in witness.items()))

    def test_overlapping_groups_can_restrict_the_upper_below_both_counts(self):
        graph = {0: ["a"], 1: ["a"], 2: ["b","c","d"]}
        self.assertEqual(len(distinct_credit_matching(graph)),2)

    def test_iterative_rematching_across_a_long_chain(self):
        n = 1500
        graph = {i: [str(i),str(i+1)] for i in range(n-1)}
        graph[n-1] = ["0"]
        witness = distinct_credit_matching(graph)
        self.assertEqual(len(set(witness.values())),n)
        self.assertEqual(witness[n-1],"0")

    def test_one_ambiguous_contact_cannot_credit_two_targets(self):
        frames, truth, cfg = load_scene(EX/"overlap_targets")
        ds = replay(frames,cfg)[0]
        result = assess(ds,truth,cfg)
        self.assertEqual(result.stats["unresolved_targets"],2)
        self.assertEqual((result.stats["recovered_targets"],result.stats["geometric_upper_targets"]),(0,1))
        self.assertEqual(result.stats["geometric_upper_fraction"],.5)
        self.assertEqual(result.upper_bound_witness, assess(ds,reversed(truth),cfg).upper_bound_witness)
        self.assertEqual(result.upper_bound_witness[0]["reservation_number"],1)
        self.assertEqual({r["status"] for r in result.objects},{"ambiguous_only"})

    def test_later_unique_and_repeat_are_never_credited_again(self):
        truth=[Object("A","gangue",0,0),Object("B","gangue",0,.07)]
        r=assess([contact(.035,1),contact(0,2),contact(0,3)],truth,Config())
        self.assertEqual((r.stats["recovered_targets"],r.stats["repeat"],r.stats["geometric_upper_targets"]),(1,1,2))
        self.assertEqual([(w["reservation_number"],w["possible_target_id"]) for w in r.upper_bound_witness],[(1,"B")])

    def test_no_eligible_targets_and_insufficient_reference(self):
        coal=[Object("A","coal",0,0),Object("B","coal",0,.02)]
        r=assess([contact()],coal,Config())
        self.assertEqual(r.stats["geometric_upper_targets"],0)
        self.assertIsNone(r.stats["geometric_upper_fraction"])
        self.assertEqual(r.upper_bound_witness,[])
        r=assess([contact()],coal,Config(),encoder=EncoderTrace([(0,0),(.1,.25)]))
        self.assertIsNone(r.stats["geometric_upper_targets"])
        self.assertEqual(r.upper_bound_witness,[])

    def test_random_geometries_against_full_contact_completions(self):
        rng=random.Random(319)
        for _ in range(75):
            truth=[Object(str(i),rng.choice(["gangue","coal"]),0,rng.uniform(-.10,.10)) for i in range(5)]
            ds=[contact(rng.uniform(-.08,.08),i) for i in range(4)]
            result=assess(ds,truth,Config())
            targets={o.id for o in truth if o.label=="gangue"}
            options=[]
            for c in result.contacts:
                if c["outcome"]=="ambiguous":
                    options.append([None,*c["candidate_ids"]])
                else:
                    options.append([c["object_id"] or None])
            possibles=[len(set(x)&targets) for x in itertools.product(*options)]
            self.assertEqual((min(possibles),max(possibles)),
                             (result.stats["recovered_targets"],result.stats["geometric_upper_targets"]))


class OutletMetricTests(unittest.TestCase):
    def setUp(self):
        self.cohort=load_reference(EX/"outlet_trace")
        self.events=load_outlet_events(EX/"outlet_trace")
        self.cfg=Config()

    def test_hand_calculated_count_and_mass_bounds(self):
        r=assess_outlets(self.cohort,self.events,self.cfg)
        target,other=r.summary["target"],r.summary["non_target"]
        self.assertEqual(target["count_reject_fraction"],dict(lower=.5,upper=.75,point=None))
        self.assertEqual(target["mass"]["reject_fraction"],dict(lower=.3,upper=.4,point=None))
        self.assertEqual(other["count_reject_fraction"],dict(lower=1/3,upper=2/3,point=None))
        self.assertEqual(other["mass"]["reject_fraction"],dict(lower=.4,upper=.7,point=None))
        self.assertEqual((r.summary["raw_event_rows"],r.summary["distinct_events"],r.summary["duplicate_rows"]),(9,8,1))
        self.assertEqual((target["conflicting_objects"],other["unobserved_objects"]),(1,1))

    def test_repeated_reports_are_not_repeated_objects(self):
        a=assess_outlets(self.cohort,self.events,self.cfg)
        b=assess_outlets(reversed(self.cohort),reversed(self.events*2),self.cfg)
        self.assertEqual(a.summary["target"],b.summary["target"])
        self.assertEqual(a.summary["non_target"],b.summary["non_target"])
        self.assertEqual([r["event_id"] for r in b.events],[r["event_id"] for r in a.events])
        obj={r["object_id"]:r for r in a.objects}
        self.assertEqual((obj["G1"]["outlet_status"],obj["G1"]["distinct_events"]),("product",2))
        self.assertEqual((obj["G2"]["distinct_events"],obj["G2"]["raw_rows"]),(1,2))
        self.assertEqual(obj["G4"]["event_ids"],["e05","e06"])

    def test_unknown_only_and_known_route_with_unknown_record(self):
        obj=self.cohort[0]
        e=OutletEvent(obj.run_id,"s0",obj.id,1,"unknown")
        r=assess_outlets([obj],[e],self.cfg)
        self.assertEqual(r.objects[0]["outlet_status"],"unknown_only")
        self.assertEqual(r.summary["target"]["count_reject_fraction"],dict(lower=0.,upper=1.,point=None))
        r=assess_outlets([obj],[e,replace(e,event_id="s1",outlet="reject")],self.cfg)
        self.assertEqual(r.objects[0]["outlet_status"],"reject")
        self.assertEqual(r.summary["target"]["mass"]["reject_fraction"]["point"],1.)

    def test_reused_event_id_with_a_different_payload_fails(self):
        original=self.events[0]
        for conflicting in (replace(original,t_s=1.5),replace(original,outlet="reject"),
                            replace(original,object_id="G2",t_s=2)):
            with self.assertRaisesRegex(ValueError,"different payload"):
                assess_outlets(self.cohort,[original,conflicting],self.cfg)

    def test_unknown_object_mixed_runs_and_impossible_clock(self):
        u=self.events[0]
        for event in (replace(u,run_id="another"),replace(u,object_id="other"),replace(u,t_s=-.2)):
            with self.assertRaises(ValueError):
                assess_outlets(self.cohort,[event],self.cfg)
        for invalid in (None,"other"):
            with self.assertRaisesRegex(ValueError,"same run_id"):
                assess_outlets([replace(self.cohort[0],run_id=invalid),self.cohort[1]],[],self.cfg)
        with self.assertRaises(ValueError):
            assess_outlets([self.cohort[0],self.cohort[0]],[],self.cfg)

    def test_partial_weights_withhold_only_the_affected_class(self):
        changed=[replace(self.cohort[0],mass_kg=None),*self.cohort[1:]]
        r=assess_outlets(changed,self.events,self.cfg).summary
        self.assertEqual(r["target"]["mass"]["status"],"incomplete")
        self.assertEqual(r["target"]["mass"]["weighed_objects"],3)
        self.assertIsNone(r["target"]["mass"]["reject_fraction"]["lower"])
        self.assertEqual(r["target"]["count_reject_fraction"]["lower"],.5)
        self.assertEqual(r["non_target"]["mass"]["reject_fraction"]["upper"],.7)
        unweighed=[replace(o,mass_kg=None) for o in self.cohort]
        self.assertEqual(assess_outlets(unweighed,[],self.cfg).summary["target"]["mass"]["status"],"not_recorded")

    def test_empty_cohort_and_missing_event_rows_are_distinct(self):
        empty=assess_outlets([],[],self.cfg).summary["target"]
        self.assertIsNone(empty["count_reject_fraction"]["upper"])
        self.assertEqual(empty["mass"]["status"],"empty_cohort")
        missing=assess_outlets(self.cohort,[],self.cfg).summary["target"]
        self.assertEqual((missing["unobserved_objects"],missing["count_reject_fraction"]["upper"]),(4,1))

    def test_mass_and_outlet_validation(self):
        for m in (False,0,-1,float("nan"),float("inf")):
            with self.assertRaises(ValueError):
                replace(self.cohort[0],mass_kg=m)
        for kw in (dict(t_s=True),dict(t_s=float("nan")),dict(event_id=" "),dict(outlet="left")):
            with self.assertRaises(ValueError):
                replace(self.events[0],**kw)
        with self.assertRaisesRegex(ValueError,"numeric range"):
            assess_outlets([replace(o,mass_kg=1.7e308) for o in self.cohort],[],self.cfg)

    def test_all_partial_routes_for_custom_target_labels(self):
        cfg=Config(target_labels=("coal",))
        cohort=[Object(str(i),"coal" if i<2 else "other",0,0,run_id="s",mass_kg=m)
                for i,m in enumerate((.5,2.5,3.,8.))]
        for routes in itertools.product(("product","reject","unknown"),repeat=4):
            events=[OutletEvent("s","e"+o.id,o.id,1,r) for o,r in zip(cohort,routes)]
            metrics=assess_outlets(cohort,events,cfg).summary
            missing=[i for i,v in enumerate(routes) if v=="unknown"]
            values={key:[] for key in ("target","non_target")}
            for fill in itertools.product(("reject","product"),repeat=len(missing)):
                assigned=list(routes)
                for i,v in zip(missing,fill):
                    assigned[i]=v
                for group,ids in (("target",(0,1)),("non_target",(2,3))):
                    selected=[i for i in ids if assigned[i]=="reject"]
                    values[group].append((len(selected)/2,sum(cohort[i].mass_kg for i in selected)/
                                         sum(cohort[i].mass_kg for i in ids)))
            for group,measurements in values.items():
                for j,metric in enumerate((metrics[group]["count_reject_fraction"],metrics[group]["mass"]["reject_fraction"])):
                    col=[v[j] for v in measurements]
                    self.assertEqual((metric["lower"],metric["upper"]),(min(col),max(col)))


class FileInterfaceTests(unittest.TestCase):
    def test_standalone_can_use_only_the_two_logs(self):
        with tempfile.TemporaryDirectory() as folder:
            tmp=Path(folder)
            scene=tmp/"line";scene.mkdir()
            for name in ("truth.csv","outlets.csv"):
                shutil.copy(EX/"outlet_trace"/name,scene/name)
            call("outlets",scene,tmp/"record")
            call("replay",EX/"outlet_trace",tmp/"replay")
            for name in ("summary.json","events.csv"):
                self.assertEqual((tmp/"record"/name).read_bytes(),(tmp/"replay/outlets"/name).read_bytes())
            observed=rows(tmp/"record/objects.csv")
            joined=rows(tmp/"replay/outlets/objects.csv")
            for a,b in zip(observed,joined):
                self.assertEqual(a,{k:b[k] for k in a})
            d={r["object_id"]:r for r in joined}
            self.assertEqual((d["G1"]["geometry_deadline"],d["G1"]["outlet_status"]),("recovered","product"))
            self.assertEqual((d["G3"]["geometry_deadline"],d["G3"]["outlet_status"]),("missed","reject"))

    def test_changing_outlets_never_changes_any_policy_replay(self):
        with tempfile.TemporaryDirectory() as folder:
            tmp=Path(folder);scene=tmp/"scene"
            shutil.copytree(EX/"outlet_trace",scene)
            call("replay",scene,tmp/"a")
            (scene/"outlets.csv").write_text("run_id,event_id,object_id,t_s,outlet\n")
            call("replay",scene,tmp/"b")
            (scene/"outlets.csv").unlink()
            call("replay",scene,tmp/"c")
            for file in (tmp/"a").rglob("*"):
                rel=file.relative_to(tmp/"a")
                if file.is_file() and rel.parts[0]!="outlets":
                    for test in ("b","c"):
                        self.assertEqual(file.read_bytes(),(tmp/test/rel).read_bytes())
            self.assertTrue((tmp/"b/outlets").is_dir())
            self.assertFalse((tmp/"c/outlets").exists())
            self.assertEqual(json.loads((tmp/"b/outlets/summary.json").read_text())["target"]["unobserved_objects"],4)

    def test_encoder_coverage_failure_does_not_erase_observed_outlets(self):
        with tempfile.TemporaryDirectory() as folder:
            tmp=Path(folder);scene=tmp/"scene";shutil.copytree(EX/"outlet_trace",scene)
            (scene/"encoder.csv").write_text("t_s,distance_m\n0,0\n0.1,0.25\n")
            call("replay",scene,tmp/"out")
            out=tmp/"out"
            self.assertTrue(all(r["geometry_deadline"]=="unassessed" for r in rows(out/"outlets/objects.csv")))
            target=json.loads((out/"outlets/summary.json").read_text())["target"]
            self.assertEqual(target["mass"]["reject_fraction"]["upper"],.4)
            self.assertIsNone(json.loads((out/"summary.json").read_text())[0]["geometric_upper_fraction"])

    def test_invalid_inputs_do_not_publish_a_partial_output(self):
        with tempfile.TemporaryDirectory() as folder:
            tmp=Path(folder);scene=tmp/"scene";shutil.copytree(EX/"outlet_trace",scene)
            p=scene/"outlets.csv"
            p.write_text(p.read_text()+"ANOTHER,r,G1,2,reject\n")
            for command in ("replay","outlets"):
                with self.assertRaises(SystemExit):call(command,scene,tmp/"out")
                self.assertFalse((tmp/"out").exists())
            p.unlink()
            with self.assertRaises(SystemExit):call("outlets",scene,tmp/"out")
            self.assertFalse((tmp/"out").exists())

    def test_scene_writer_preserves_one_pass_frames_and_optional_reference_columns(self):
        with tempfile.TemporaryDirectory() as folder:
            tmp=Path(folder)
            for n in ("outlet_trace","conflict"):
                frames,truth,cfg=load_scene(EX/n)
                save_scene(tmp/n,iter(frames),iter(truth),cfg)
                self.assertEqual(load_scene(tmp/n),(frames,truth,cfg))
                self.assertEqual((EX/n/"truth.csv").read_text().splitlines()[0],
                                 (tmp/n/"truth.csv").read_text().splitlines()[0])

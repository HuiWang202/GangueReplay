import contextlib
import io
import math
import shutil
import tempfile
import unittest
from pathlib import Path

from ganguereplay.adapters import from_coco, pixel_boxes
from ganguereplay.cli import main
from ganguereplay.files import load_scene, read_csv, read_json, write_json
from ganguereplay.plane import POINT_FIELDS, hull, inside, inspect_plane, project


EX = Path(__file__).resolve().parents[1]/"examples"
SCENE = EX/"plane_conflict"


def survey():
    return read_csv(SCENE/"landmarks.csv",POINT_FIELDS)


def clean():
    rows=survey()
    for r in rows:
        if r["point_id"]=="F06":
            r["x_m"]=.002*float(r["u_px"])
            r["y_m"]=.002*float(r["v_px"])-.25
    return rows


def assess_points(rows=None, **kwargs):
    return inspect_plane(clean() if rows is None else rows,.010,**kwargs)


class PlanarMath(unittest.TestCase):
    def test_affine_fit_checks_and_components(self):
        h,ring,ledger,q=assess_points()
        self.assertTrue(q['accepted'])
        self.assertEqual((q['fit_count'],q['check_count'],q['checks_in_support']),(8,6,6))
        self.assertLess(q['check_max_m'],1e-12)
        self.assertTrue(inside(ring,(20,140)))
        for r in ledger:
            self.assertAlmostEqual(r['error_m'],math.hypot(r['dx_m'],r['dy_m']))
            self.assertEqual(r['used_in_fit'],r['role']=='fit')
        self.assertAlmostEqual(project(h,(325,122))[0],.65)

    def test_general_projective_map_large_coordinate_origin(self):
        rows=clean()
        for r in rows:
            u,v=map(float,(r['u_px'],r['v_px']))
            z=1+.0006*u-.0005*v
            r.update(u_px=u+1000000,v_px=v+2000000,x_m=(.2+.001*u+.00005*v)/z,
                     y_m=(-.3+.0001*u+.002*v)/z)
        _,_,_,stats=assess_points(rows)
        self.assertLess(stats['check_max_m'],1e-9)

    def test_checks_never_change_fit_or_outlier(self):
        rows=survey()
        h,ring,_,original=assess_points(rows,allow_one_outlier=True)
        rows[-1]['x_m']=3.85
        h2,r2,_,bad=assess_points(rows,allow_one_outlier=True)
        self.assertEqual((h,ring),(h2,r2))
        self.assertTrue(original['accepted'])
        self.assertEqual(bad['excluded_anchor_ids'],['F06'])
        self.assertEqual(bad['reasons'],['check_error'])

    def test_single_mistake_explicit_recovery(self):
        self.assertFalse(assess_points(survey())[3]['accepted'])
        _,_,rows,result=assess_points(survey(),allow_one_outlier=True)
        self.assertTrue(result['accepted'])
        flagged=next(r for r in rows if r['point_id']=='F06')
        self.assertFalse(flagged['used_in_fit'])
        self.assertAlmostEqual(flagged['error_m'],.10)

    def test_two_bad_anchors_are_not_silently_dropped(self):
        rows=survey()
        rows[4]['x_m']=float(rows[4]['x_m'])+.065
        result=assess_points(rows,allow_one_outlier=True)[3]
        self.assertFalse(result['accepted'])
        self.assertIn('no_single_anchor_explains_errors',result['reasons'])

    def test_input_order_does_not_change_fit(self):
        self.assertEqual(assess_points(survey(),allow_one_outlier=True),
                         assess_points(survey()[::-1],allow_one_outlier=True))

    def test_explicit_supplied_matrix_is_checked_without_refit(self):
        supplied=read_json(SCENE/'settings.json')['pixel_to_belt']
        h,_,rows,q=assess_points(candidate=supplied)
        self.assertEqual(h,supplied)
        self.assertTrue(all(not r['used_in_fit'] for r in rows))
        self.assertFalse(q['accepted'])
        self.assertAlmostEqual(q['check_rmse_m'],.060)

    def test_checks_outside_support_prevent_acceptance_even_at_zero_error(self):
        rows=clean()
        rows[-1].update(u_px=700,x_m=1.4)
        _,_,_,q=assess_points(rows)
        self.assertEqual(q['checks_within_limit'],6)
        self.assertEqual(q['reasons'],['check_outside_support'])

    def test_jointly_distinct_ids_pixels_and_reference_positions(self):
        for keys in [('point_id',),('u_px','v_px'),('x_m','y_m')]:
            rows=clean()
            for k in keys: rows[-1][k]=rows[0][k]
            with self.subTest(keys=keys),self.assertRaisesRegex(ValueError,'duplicate'):
                assess_points(rows)

    def test_role_counts_and_noncollinearity(self):
        for count,role in [(3,'fit'),(2,'check')]:
            rows=clean()
            part=[r for r in rows if r['role']==role][:count]
            with self.assertRaises(ValueError):
                assess_points(part+[r for r in rows if r['role']!=role])
        rows=clean()
        for i,r in enumerate(rows):
            if r['role']=='check':r.update(u_px=101+i,v_px=89)
        with self.assertRaisesRegex(ValueError,'span a plane'):
            assess_points(rows)

    def test_degenerate_survey_and_horizon(self):
        rows=clean()
        for i,r in enumerate(rows):
            if r['role']=='fit': r.update(u_px=i,v_px=2*i)
        with self.assertRaisesRegex(ValueError,'span a plane'):
            assess_points(rows)
        with self.assertRaisesRegex(ValueError,'horizon'):
            assess_points(candidate=[[.002,0,0],[0,.002,-.25],[1,0,-300]])

    def test_invalid_numeric_values_matrix_and_mode(self):
        rows=clean()
        for threshold in (False,0,-1,float('nan')):
            with self.subTest(threshold=threshold), self.assertRaises(ValueError):
                inspect_plane(rows,threshold)
        with self.assertRaisesRegex(ValueError,'singular'):
            assess_points(candidate=[[1,0,0],[1,0,0],[0,0,1]])
        with self.assertRaises(ValueError):
            assess_points(candidate=[[1,0,0],[0,1,0],[0,0,1]],allow_one_outlier=True)
        rows[0]['u_px']='NaN'
        with self.assertRaises(ValueError): assess_points(rows)

    def test_tolerance_boundary_is_inclusive(self):
        q=inspect_plane(clean(),.01,candidate=[[.002,0,.01],[0,.002,-.25],[0,0,1]])[3]
        self.assertTrue(q['accepted'])

    def test_polygon_support_includes_edges(self):
        ring=hull([(0,0),(2,0),(2,1),(0,1),(1,0),(1,1)])
        self.assertEqual(len(ring),4)
        self.assertTrue(inside(ring,(1,0)))
        self.assertFalse(inside(ring,(2.01,.5)))


class PlanarWorkflow(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.tmp=Path(self.temp.name)

    def cli(self,*args):
        with contextlib.redirect_stdout(io.StringIO()),contextlib.redirect_stderr(io.StringIO()):
            return main(list(map(str,args)))

    def test_reject_writes_readable_evidence_without_usable_map(self):
        dst=self.tmp/'audit'
        with self.assertRaises(SystemExit) as e:
            self.cli('calibrate-plane',SCENE/'landmarks.csv',SCENE/'settings.json',dst,
                     '--max-error-m',.010,'--audit-existing')
        self.assertEqual(e.exception.code,3)
        self.assertEqual({p.name for p in dst.iterdir()},{'landmarks.csv','summary.json'})
        self.assertEqual(read_json(dst/'summary.json')['checks_within_limit'],0)

    def test_invalid_input_leaves_no_output(self):
        dst=self.tmp/'audit'
        with self.assertRaises(SystemExit) as e:
            self.cli('calibrate-plane',SCENE/'landmarks.csv',SCENE/'settings.json',dst,'--max-error-m',0)
        self.assertEqual(e.exception.code,2)
        self.assertFalse(dst.exists())

    def test_accepted_artifact_replays_from_raw_pixels(self):
        dst=self.tmp/'fit'
        self.assertEqual(self.cli('calibrate-plane',SCENE/'landmarks.csv',SCENE/'settings.json',dst,
                                  '--max-error-m',.010,'--allow-one-outlier'),0)
        self.assertEqual(read_json(dst/'calibration.json'),read_json(SCENE/'calibration.json'))
        output=self.tmp/'run'
        self.cli('replay',SCENE,output)
        result=next(r for r in read_json(output/'summary.json') if r['policy']=='deadline')
        self.assertEqual((result['reservations'],result['recovered_targets']),(2,2))

    def test_pixel_and_converted_csv_match_at_normal_entry(self):
        scene=self.tmp/'scene'
        shutil.copytree(SCENE,scene)
        from_coco(scene/'pixel_results.json',scene/'calibration.json',scene/'detections.csv')
        self.assertEqual(load_scene(scene,input_space='pixels'),load_scene(scene,input_space='belt'))
        self.assertEqual(load_scene(scene),load_scene(scene,input_space='pixels'))

    def test_metric_priority_and_explicit_pixel_override(self):
        scene=self.tmp/'scene'
        shutil.copytree(EX/'conflict',scene)
        (scene/'pixel_results.json').write_text('[]')
        self.assertEqual(sum(len(f.boxes) for f in load_scene(scene)[0]),4)
        self.assertEqual(sum(len(f.boxes) for f in load_scene(scene,input_space='pixels')[0]),0)

    def test_all_box_corners_must_be_within_the_survey(self):
        data=read_json(SCENE/'pixel_results.json')
        data[-1]['bbox']=[15,110,20,20]
        path=self.tmp/'bad.json'
        write_json(path,data)
        with self.assertRaisesRegex(ValueError,'outside'):
            from_coco(path,SCENE/'calibration.json',self.tmp/'partial.csv')
        self.assertFalse((self.tmp/'partial.csv').exists())

    def test_modified_stored_matrix_or_polygon_cannot_bypass_check(self):
        for what in ('matrix','polygon'):
            cfg=read_json(SCENE/'calibration.json')
            if what=='matrix':
                cfg['pixel_to_belt'][0][2]+=.075
            else:
                cfg['support_polygon_px'][0][0]-=1
            path=self.tmp/'edited.json'
            write_json(path,cfg)
            with self.subTest(what=what),self.assertRaisesRegex(ValueError,'landmark evidence'):
                pixel_boxes(SCENE/'pixel_results.json',path)

    def test_legacy_matrix_still_converts(self):
        a=pixel_boxes(EX/'conflict/pixel_results.json',EX/'conflict/calibration.json')
        self.assertEqual(len(a),4)
        self.assertAlmostEqual(a[0][1].x,1.0)

    def test_unknown_frame_rejected_in_pixel_only_scene(self):
        scene=self.tmp/'scene'
        shutil.copytree(SCENE,scene)
        items=read_json(scene/'pixel_results.json')
        items[1]['image_id']=58
        write_json(scene/'pixel_results.json',items)
        with self.assertRaisesRegex(ValueError,'unknown frame'):
            load_scene(scene)

    def test_existing_output_preserved(self):
        dst=self.tmp/'audit'
        dst.mkdir()
        (dst/'mine').write_text('old')
        with self.assertRaises(SystemExit):
            self.cli('calibrate-plane',SCENE/'landmarks.csv',SCENE/'settings.json',dst,'--max-error-m',.01)
        self.assertEqual([p.name for p in dst.iterdir()],['mine'])

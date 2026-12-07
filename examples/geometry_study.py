"""Reproduce the detector-box comparison and the five photographed planar targets."""
import argparse
from dataclasses import replace
from decimal import Decimal
from fractions import Fraction
from random import Random
import hashlib
from pathlib import Path
import tempfile
from zipfile import ZipFile

from ganguereplay.adapters import pixel_boxes
from ganguereplay.files import (analyse, load_scene, new_output, read_csv, read_json,
                               write_csv, write_json)
from ganguereplay.plane import POINT_FIELDS, RESIDUAL_FIELDS, inspect_plane
from ganguereplay.replay import POLICIES

HERE = Path(__file__).resolve().parent
ARCHIVE_SHA256 = "f6046befbf814608e389cf0ec340bd581ac3cd9f963fe5a92c1ce14983ec1187"


def from_zhang_archive(archive, target):
    """Rebuild the distributed landmark table from the cited Stanford toolbox archive."""
    if hashlib.sha256(Path(archive).read_bytes()).hexdigest() != ARCHIVE_SHA256:
        raise ValueError("archive differs from the cited Zhang toolbox copy")
    with ZipFile(archive) as z:
        def load(name):
            values = [Decimal(s) for s in z.read(name).decode("ascii").split()]
            if len(values) != 512:
                raise ValueError("expected 256 two-dimensional points per file")
            return list(zip(values[::2],values[1::2]))
        model = load("Model.txt")
        rows = []
        for view in range(1,6):
            observations = load(f"data{view}.txt")
            for i, ((x,y),(u,v)) in enumerate(zip(model,observations)):
                square,corner = divmod(i,4)
                row,col = divmod(square,8)
                use = (row in (0,7) or col in (0,7) or (row in (2,5) and col in (2,5)))
                rows.append(dict(view=view,point_id=f"r{row}c{col}_{corner}",role="fit" if use else "check",
                                 u_px=str(u),v_px=str(v),x_m=str(x*Decimal("0.0254")),
                                 y_m=str(y*Decimal("0.0254"))))
    write_csv(target,("view",)+POINT_FIELDS,rows,mode="x")


def public_study(output):
    points = read_csv(HERE/"plane_board"/"zhang_landmarks.csv",("view",)+POINT_FIELDS)
    summaries, evidence = [], []
    for view in range(1,6):
        selected = [r for r in points if int(r["view"])==view]
        for mm in (0.5,2.5):
            _,_,res,summary = inspect_plane(selected,mm/1000)
            summaries.append(dict(view=view,limit_mm=mm,fit=summary["fit_count"],check=summary["check_count"],
                                  in_support=summary["checks_in_support"],within_limit=summary["checks_within_limit"],
                                  rms_mm=summary["check_rmse_m"]*1000,max_mm=summary["check_max_m"]*1000,
                                  accepted=summary["accepted"],reasons="|".join(summary["reasons"])))
            if mm==2.5:
                evidence.extend(dict(view=view,**row) for row in res)
    write_csv(output/"board_summary.csv",summaries[0].keys(),summaries)
    write_csv(output/"board_landmarks.csv",("view",)+RESIDUAL_FIELDS,evidence)
    return summaries


def offset_study(output):
    root = HERE/"plane_conflict"
    points = read_csv(root/"landmarks.csv",POINT_FIELDS)
    _, _, _, quality = inspect_plane(points,0.010,allow_one_outlier=True)
    if not quality["accepted"]:
        raise RuntimeError("controlled calibration rejected")
    # Vary only translation of the physically correct map. Keep detector boxes and times fixed.
    frames,truth,config=load_scene(root,input_space="pixels")
    rows = []
    with tempfile.TemporaryDirectory() as tmp:
        cfgfile = Path(tmp)/"calibration.json"
        for dx in range(-80,81,5):
            cfg=read_json(HERE/"conflict"/"calibration.json")
            cfg["pixel_to_belt"][0][2]+=dx/1000
            write_json(cfgfile,cfg)
            pairs=pixel_boxes(root/"pixel_results.json",cfgfile)
            shifted=[replace(f,boxes=tuple(b for idx,b in pairs if idx==f.id)) for f in frames]
            # The held-out positions are independent of the deliberately damaged fitting anchor.
            _,_,_,audit=inspect_plane(points,.010,candidate=cfg["pixel_to_belt"])
            for policy in POLICIES:
                report,*_=analyse(shifted,truth,config,policy)
                rows.append(dict(offset_mm=dx,policy=policy,reservations=report["reservations"],
                                 contacts=report["recovered_targets"],unmatched=report["no_match"],
                                 check_max_mm=audit["check_max_m"]*1000,
                                 checks_within_10mm=audit["checks_within_limit"]))
    write_csv(output/"offset_sweep.csv",rows[0].keys(),rows)
    return quality



def exact_map_study(output):
    """Compare inferred coordinates against independently specified rational camera maps."""
    rng = Random(6217)
    fit_pixels = [(0,0),(700,0),(700,500),(0,500),(150,110),(480,115),(460,360),(160,395)]
    reports = []
    for trial in range(32):
        ax, ay = rng.randint(5,12), rng.randint(5,12)
        shear_x, shear_y = rng.randint(-2,2), rng.randint(-2,2)
        shift_x, shift_y = rng.randint(-600,600), rng.randint(-600,600)
        g,h = rng.randint(-3,3), rng.randint(-3,3)
        def exact(u,v):
            den = 5000 + g*u + h*v
            return Fraction(ax*u + shear_x*v + shift_x, den), Fraction(shear_y*u + ay*v + shift_y, den)
        rows = []
        checks = [(u,v) for u in (40,130,305,470,620) for v in (45,115,225,350,445)]
        for group, pixels in (("fit",fit_pixels),("check",checks)):
            for k,(u,v) in enumerate(pixels):
                x,y=exact(u,v)
                rows.append(dict(zip(POINT_FIELDS,(group+str(k),group,u,v,float(x),float(y)))))
        _,_,res,quality=inspect_plane(rows,1e-8)
        if not quality["accepted"]:
            raise AssertionError(quality)
        errors = [r["error_m"] for r in res if r["role"]=="check"]
        reports.append(dict(trial=trial,checks=len(errors),max_error_m=max(errors)))
    write_csv(output/"known_maps.csv",reports[0].keys(),reports)
    return max(r["max_error_m"] for r in reports)


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    sub=ap.add_subparsers(dest="task",required=True)
    a=sub.add_parser("verify"); a.add_argument("output",type=Path)
    a=sub.add_parser("convert-archive");a.add_argument("archive",type=Path);a.add_argument("csv",type=Path)
    args=ap.parse_args()
    if args.task=="convert-archive":
        from_zhang_archive(args.archive,args.csv)
        return
    with new_output(args.output) as out:
        summary=public_study(out)
        quality=offset_study(out)
        maximum=exact_map_study(out)
        write_json(out/"verification.json",dict(views=5,held_out_corners=640,
                    accepted_at_0_5mm=sum(r["accepted"] for r in summary if r["limit_mm"]==0.5),
                    accepted_at_2_5mm=sum(r["accepted"] for r in summary if r["limit_mm"]==2.5),
                    excluded_control_anchors=quality["excluded_anchor_ids"],offsets=33,policies=3,
                    known_map_trials=32, known_map_checks=800, maximum_known_map_error_m=maximum))


if __name__=="__main__":
    main()

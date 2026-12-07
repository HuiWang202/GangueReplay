"""Reproduce partial reference checks on controlled replays and published rotary angles."""
import argparse
from collections import Counter, defaultdict
from dataclasses import replace
from fractions import Fraction as F
from itertools import combinations_with_replacement
from math import comb, degrees
from pathlib import Path
from statistics import median

from ganguereplay import Config, EncoderTrace, Object, assess, audit_coverage, replay
from ganguereplay.files import load_encoder, load_scene, new_output, read_csv, write_csv, write_json
from ganguereplay.replay import Decision

HERE = Path(__file__).resolve().parent
PROFILES = ("steady", "late_slowdown", "early_slowdown", "plateau")
MUTABLE_TICKS = (-4, -3, -1, 0, 4, 5, 7, 8)


def displacement(t, profile):
    """Exact metres on the controlled reference, with t in rational seconds."""
    base = F(5,2)*(t+F(1,2))
    if profile == "steady":
        return base
    if profile in ("late_slowdown", "early_slowdown"):
        onset = F(1,2) if profile == "late_slowdown" else F(1,5)
        return base - max(F(0), t-onset)
    if t <= F(2,5):
        return base
    if t <= F(1,2):
        return F(9,4) + (t-F(2,5))*F(15,2)
    return F(3) + max(F(0), t-F(9,10))*F(5,2)


def controlled_masks(out):
    frames, truth, cfg = load_scene(HERE/"reference_full")
    cfg = replace(cfg, encoder_max_gap_s=.105)
    decisions = replay(frames, cfg)[0]
    if len(decisions) != 2 or any(abs(d.contact_s-t) > 1e-12 for d,t in zip(decisions,(.4,.7))):
        raise ValueError("original two-reservation input has changed")
    rows = []
    for profile in PROFILES:
        # Independent full-reference count. A and B are in separated lateral lanes.
        actual = {obj.id for obj,d in zip(truth,decisions)
                  if abs(displacement(F(str(round(d.contact_s,9))),profile)
                         - displacement(F(str(obj.zero_s)),profile) - 2) <= F(1,20)}
        for mask in range(1 << len(MUTABLE_TICKS)):
            omit = {tick for j,tick in enumerate(MUTABLE_TICKS) if mask & (1<<j)}
            readings = [(i/10,float(displacement(F(i,10),profile))) for i in range(-5,19) if i not in omit]
            enc = EncoderTrace(readings, cfg.encoder_max_gap_s)
            result = assess(decisions, truth, cfg, encoder=enc, coverage_audit=True)
            audit = result.coverage
            lower, upper = (audit.summary[k] for k in ("identified_target_lower","possible_target_upper"))
            if not lower <= len(actual) <= upper:
                raise AssertionError((profile,mask,actual,lower,upper))
            for obj in audit.objects:
                if obj["recorded_geometry"] == "identified" and obj["object_id"] not in actual:
                    raise AssertionError(("false confirmation",profile,mask,obj))
                if obj["recorded_geometry"] == "excluded" and obj["object_id"] in actual:
                    raise AssertionError(("false exclusion",profile,mask,obj))
            rows.append(dict(profile=profile, mask=mask, missing_readings=len(omit),
                             strict_scored=result.stats["scored"], true_full_count=len(actual),
                             identified_lower=lower, possible_upper=upper))
    write_csv(out/"synthetic_masks.csv",rows[0].keys(),rows)
    widths = Counter(r["possible_upper"]-r["identified_lower"] for r in rows)
    withheld = [r for r in rows if not r["strict_scored"]]
    return dict(cases=len(rows), per_profile=len(rows)//len(PROFILES),
                strict_withheld=len(withheld), contained=len(rows),
                point_counts=sum(r["identified_lower"]==r["possible_upper"] for r in rows),
                point_despite_withheld=sum(r["identified_lower"]==r["possible_upper"] for r in withheld),
                positive_lower_despite_withheld=sum(r["identified_lower"]>0 for r in withheld),
                widths={str(k):v for k,v in sorted(widths.items())})


def two_completions(out):
    """Two full forward histories with identical retained encoder readings and reservations."""
    scene=HERE/"reference_gap"
    frames,truth,cfg=load_scene(scene)
    masked=load_encoder(scene,cfg)
    decisions=replay(frames,cfg)[0]
    rows=[]
    counts={}
    for name in ("steady","hold_then_advance"):
        readings=[]
        for tick in range(-10,31):
            t=F(tick,20)
            position=displacement(t,"steady")
            if name=="hold_then_advance" and F(1,2)<t<F(9,10):
                position=F(5,2)+5*max(F(0),t-F(7,10))
            retained=float(t) in masked.times
            if retained and float(position)!=masked.at(float(t)):
                raise AssertionError("changed retained position")
            rows.append(dict(completion=name,t_s=float(t),distance_m=float(position),retained=retained))
            readings.append((float(t),float(position)))
        result=assess(decisions,truth,cfg,encoder=EncoderTrace(readings,cfg.encoder_max_gap_s))
        counts[name]=result.stats["recovered_targets"]
    if counts!={"steady":2,"hold_then_advance":1}:
        raise AssertionError(counts)
    write_csv(out/"gap_completions.csv",rows[0].keys(),rows)
    return counts


def ordering_example(out):
    cfg=Config(window_in_m=.9, window_out_m=1.1, match_x_m=.05)
    truth=[Object("A","gangue",-1,-.1),Object("B","gangue",0,.1)]
    # Early reservation is aligned with B. The later one is aligned with A.
    ds=[Decision(i,"gangue",1,2,0,t-.08,t,t+.10,t,0,1,y,0)
        for i,t,y in [(1,.4,.1),(2,.6,-.1)]]
    enc=EncoderTrace([(-1,0),(0,1),(1,2.4)])
    audit=audit_coverage(ds,truth,cfg,enc)
    # A second early reservation in B's lane allows the order calculation to reuse B.
    extra=replace(ds[0],track_id=3,contact_s=.45,release_s=.55)
    repeated=audit_coverage([ds[0],extra,ds[1]],truth,cfg,enc)
    rows=[]
    for early,late in combinations_with_replacement(range(20,49),2):
        one=F(early,20)
        two=F(late,20)
        b=abs(one-2)<=F(1,20)
        a=abs(two-1)<=F(1,20)
        rows.append(dict(early_m=float(one),late_m=float(two),b_geometric=int(b),a_geometric=int(a),
                         distinct_targets=int(b)+int(a)))
    write_csv(out/"order_completions.csv",rows[0].keys(),rows)
    maximum=max(row["distinct_targets"] for row in rows)
    repeat_max=max(int(abs(c-20)<=1) + int(abs(a-40)<=1 or abs(b-40)<=1)
                   for a,b,c in combinations_with_replacement(range(20,49),3))
    if (audit.summary["matching_target_upper"],audit.summary["possible_target_upper"],maximum)!=(2,1,1):
        raise AssertionError("two-event ordering counterexample changed")
    if (repeated.summary["possible_target_upper"],repeat_max)!=(2,1):
        raise AssertionError("repeated-identity counterexample changed")
    return dict(discrete_completions=len(rows),global_grid_maximum=maximum,
                lower=audit.summary["identified_target_lower"],matching_upper=audit.summary["matching_target_upper"],
                order_upper=audit.summary["possible_target_upper"],repeat_grid_completions=comb(31,3),
                repeat_outer_upper=repeated.summary["possible_target_upper"],repeat_grid_maximum=repeat_max)


def measured_blackouts(out):
    series=defaultdict(list)
    for r in read_csv(HERE/"shaft_measurement/angle.csv",("experiment","t_s","angle_rad_unwrapped")):
        series[int(r["experiment"])].append((float(r["t_s"]),float(r["angle_rad_unwrapped"])))
    rows=[]
    for exp,data in sorted(series.items()):
        for stride in (10,40,100):
            # Use complete, nonoverlapping blocks of original sampling intervals within a run.
            anchor=data[::stride]
            trace=EncoderTrace(anchor,max_gap_s=.0006)
            for block,((t0,s0),(t1,s1)) in enumerate(zip(anchor,anchor[1:])):
                left=block*stride
                n=covered=0
                maximum=0.0
                for t,s in data[left+1:left+stride]:
                    band=trace.bounds_at(t)
                    if band.support not in ("gap","flat_gap"):
                        raise AssertionError("artificial outage did not exceed the interpolation limit")
                    covered+=int(band.lower <= s <= band.upper)
                    n+=1
                    point=s0+(s1-s0)*(t-t0)/(t1-t0)
                    maximum=max(maximum,abs(degrees(point-s)))
                rows.append(dict(experiment=exp,nominal_gap_ms=stride//2,first_source_index=left,
                                 last_source_index=left+stride,start_s=t0,end_s=t1,hidden_samples=n,
                                 contained=covered,angle_span_deg=degrees(s1-s0),linear_max_error_deg=maximum))
    write_csv(out/"shaft_blocks.csv",rows[0].keys(),rows)
    summary=[]
    for ms in (5,20,50):
        group=[r for r in rows if r["nominal_gap_ms"]==ms]
        summary.append(dict(nominal_gap_ms=ms,blocks=len(group),
                        hidden_samples=sum(r["hidden_samples"] for r in group),
                        contained=sum(r["contained"] for r in group),
                        median_span_deg=median(r["angle_span_deg"] for r in group),
                        maximum_span_deg=max(r["angle_span_deg"] for r in group),
                        maximum_linear_error_deg=max(r["linear_max_error_deg"] for r in group)))
    write_csv(out/"shaft_summary.csv",summary[0].keys(),summary)
    return summary


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("output",type=Path)
    args=p.parse_args()
    with new_output(args.output) as out:
        write_json(out/"summary.json",dict(synthetic=controlled_masks(out),gap_completions=two_completions(out),
                                          order=ordering_example(out),
                                          measured=measured_blackouts(out)))


if __name__ == "__main__":
    main()

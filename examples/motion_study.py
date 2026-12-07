"""Compare planners on matched, analytically generated conveyor trajectories."""
import argparse
from dataclasses import asdict
from fractions import Fraction
from pathlib import Path

from ganguereplay import DriveFeed, DriveSample, EncoderTrace, MotionAudit, MotionLimits, replay
from ganguereplay.files import analyse, load_scene, new_output, write_csv, write_json

EXAMPLES = Path(__file__).resolve().parent
RULES = ("confidence","deadline","travel")
CHANGES = (0.20,0.40,0.60,0.70,0.85)
SPEEDS = (0.50,1.0,1.5,2.0,2.5,3.0,3.5,4.0)
DELAYS = (0.0,0.025,0.075,0.150)
LIMITS = MotionLimits(.12,.10,.26)


def distance(t, change, speed):
    return 2.5*min(t,change) + speed*max(0.0,t-change)


def moving_feed(change, speed, lag):
    records = []
    for i in range(-4,85):
        t = i/20
        records.append(DriveSample(t, round(t+lag,9), round(4+distance(t,change,speed),9)))
    return DriveFeed(records,LIMITS)


def exact_x(t, change, speed):
    time, transition, new = map(lambda x: Fraction(str(x)), (t,change,speed))
    return float(min(time,transition)*Fraction(5,2) + max(0,time-transition)*new)


def sweep(frames, truth, cfg):
    results = []
    for t0 in CHANGES:
        for new in SPEEDS:
            # Include the change instant exactly even if it falls between the 20 ms reference ticks.
            times = sorted({i/50 for i in range(211)} | {t0})
            encoder = EncoderTrace(((t, distance(t,t0,new)) for t in times),.12)
            for delay in DELAYS:
                drive = moving_feed(t0,new,delay)
                for mode in ("nominal","feedback"):
                    report, decisions, tracks, _ = analyse(frames,truth,cfg,"deadline",encoder=encoder,
                                                           drive=drive if mode=="feedback" else None)
                    if len(decisions)>1 or not report["scored"]:
                        raise AssertionError("single-target validation is unscored or duplicated")
                    t=x=None
                    if decisions:
                        pick=decisions[0];t=pick.contact_s;x=exact_x(t,t0,new)
                        hit = (cfg.window_in_m-1e-9 <= x <= cfg.window_out_m+1e-9 and
                               abs(x-pick.x_m) <= cfg.match_x_m+1e-9)
                    else:
                        hit=False
                    if report["recovered_targets"] != int(hit):
                        raise AssertionError("geometric outcome disagrees with analytic trajectory")
                    results.append(dict(change_s=t0, downstream_m_s=new, delay_ms=round(delay*1000),
                                        mode=mode, reservations=len(decisions), contacts=int(hit),
                                        contact_s=t, actual_x_m=x))
    return results


def check_prefixes(frames, cfg):
    """Vary future motion and packet latency while preserving everything released by each cutoff."""
    baseline=moving_feed(.4,2.5,.015)
    rows=[]
    for cut in (.05,.17,.39,.50,.61,.63,.69,.75,.81,1.02):
        for speed,extra in ((0,.08),(1.25,.11),(4.0,.215)):
            altered=[]
            # Preserve all received records, plus samples captured before the tested cutoff.
            # Later recordings and some later packet delays vary independently.
            for i,p in enumerate(baseline.arrivals):
                d=4+distance(p.sample_s,cut,speed)
                avail=p.available_s+(extra if p.available_s>cut and i%3==0 else 0)
                altered.append(DriveSample(p.sample_s,avail,round(d,9)))
            other=DriveFeed(altered,LIMITS)
            pairs=[(p.sample_s,p.available_s,p.distance_m) for p in baseline.arrivals if p.available_s<=cut]
            assert pairs==[(p.sample_s,p.available_s,p.distance_m) for p in other.arrivals if p.available_s<=cut]
            for rule in RULES:
                seen=[]
                for feed in (baseline,other):
                    audit=MotionAudit()
                    dec,_,_=replay(frames,cfg,rule,drive=feed,motion_audit=audit)
                    prior=[asdict(d) for d in dec if d.decision_s<=cut]
                    events=[r for r in audit.changes if r["at_s"]<=cut]
                    tracking=[r for r in audit.tracking if r["ready_s"]<=cut]
                    for r in audit.changes:
                        when=r["latest_evidence_available_s"]
                        if when is not None and when>r["at_s"]:
                            raise AssertionError("unreleased drive sample used")
                    seen.append((prior,events,tracking))
                if seen[0]!=seen[1]:
                    raise AssertionError((cut,rule,speed))
                rows.append(dict(cutoff_s=cut, later_speed_m_s=speed, extra_lag_s=extra,
                                 policy=rule, released_packets=len(pairs), invariant_decisions=len(seen[0][0]),
                                 invariant_state_changes=len(seen[0][1])))
    return rows


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output",type=Path)
    args=parser.parse_args()
    frames,truth,cfg=load_scene(EXAMPLES/"drive_slowdown")
    with new_output(args.output) as out:
        rows=sweep(frames,truth,cfg)
        write_csv(out/"runs.csv",rows[0].keys(),rows)
        paired=[]
        for delay in DELAYS:
            ms=round(1000*delay)
            group=[r for r in rows if r["delay_ms"]==ms]
            nom=[r for r in group if r["mode"]=="nominal"]
            fb=[r for r in group if r["mode"]=="feedback"]
            paired.append(dict(delay_ms=ms,cases=len(nom),nominal_contacts=sum(r["contacts"] for r in nom),
                               feedback_contacts=sum(r["contacts"] for r in fb),
                               feedback_reservations=sum(r["reservations"] for r in fb),
                               feedback_only=sum(a["contacts"]<b["contacts"] for a,b in zip(nom,fb)),
                               nominal_only=sum(a["contacts"]>b["contacts"] for a,b in zip(nom,fb))))
        write_csv(out/"paired.csv",paired[0].keys(),paired)
        prefixes=check_prefixes(frames,cfg)
        write_csv(out/"causal_prefixes.csv",prefixes[0].keys(),prefixes)
        write_json(out/"summary.json",dict(paired_scenarios=len(rows)//2, replay_runs=len(rows),
                   analytic_scores_checked=len(rows),prefix_pairs=len(prefixes),
                   nonempty_decision_prefixes=sum(r["invariant_decisions"]>0 for r in prefixes)))


if __name__=="__main__":
    main()

"""Save and independently read back a joint geometric witness for a logged policy."""
from fractions import Fraction
from pathlib import Path
from types import SimpleNamespace

from .clockio import open_clock
from .coverage import EPS
from .encoder import decimal_value
from .files import load_encoder, load_reference, read_csv, read_json
from .joint import (CONFLICT_FIELDS, CREDIT_FIELDS, POSITION_FIELDS, SEGMENT_FIELDS, _fingerprint,
                    _gate, _metres, audit_joint, node_limit)
from .model import Config, number


def _check(test, message):
    if not test:
        raise ValueError(f"joint geometry verification: {message}")


def verify_joint(scene, replay_folder, policy="deadline", *, clock_scenario=None, recompute=False):
    """Validate the saved path and its distinct credits against the supplied inputs."""
    from .replay import POLICIES
    _check(policy in POLICIES, "unknown policy")
    scene, report = Path(scene), Path(replay_folder)/policy
    folder = report/"joint_geometry"
    clock = open_clock(scene, clock_scenario)
    cfg = Config(**read_json(scene/"config.json"))
    truth = load_reference(scene, clock=clock)
    enc = load_encoder(scene,cfg,clock=clock)
    _check(truth is not None and enc is not None, "truth.csv and encoder.csv are required")
    objects = {o.id:o for o in truth}
    _check(len(objects)==len(truth), "duplicate reference ID")
    decisions = [SimpleNamespace(track_id=int(r["track_id"]),contact_s=number(r["contact_s"],"contact_s"),
                                 x_m=number(r["x_m"],"x_m"),y_m=number(r["y_m"],"y_m"))
                 for r in read_csv(report/"decisions.csv",("track_id","contact_s","x_m","y_m"))]
    stats = read_json(folder/"summary.json")
    _check(stats["input_sha256"]==_fingerprint(decisions, sorted(truth,key=lambda o:o.id), cfg, enc),
           "inputs differ from the audited reservations or reference")
    capped = enc.speed_limit is not None
    fields = POSITION_FIELDS
    if capped:
        _check(stats.get("reference_speed_limit")==enc.limit_metadata()["reference_speed_limit"] and
               stats.get("coordinate_encoding")=="per_row_rational_metres", "reference limit or encoding differs")
        fields += ("position_denominator",)
    else:
        denom = int(stats["coordinate_denominator"])
        _check(denom > 0 and denom & (denom-1)==0, "invalid coordinate denominator")
    times = sorted({o.zero_s for o in truth} | {d.contact_s for d in decisions})
    knots = read_csv(folder/"positions.csv",fields)
    _check([float(r["time_s"]) for r in knots]==times, "wrong or duplicate witness time")
    positions = {}
    previous = None
    for t,r in zip(times,knots):
        if capped:
            denom = int(r["position_denominator"])
            _check(denom > 0, "invalid coordinate denominator")
        units = int(r["position_units"])
        s = Fraction(units,denom)
        band = enc.model_band(t)
        _check(band.lower<=s<=band.upper and band.support==r["support"], "position outside encoder support")
        _check(previous is None or previous<=s, "witness trajectory reverses")
        display = None if r["position_m"]=="" else number(r["position_m"],"position_m")
        _check(display==_metres(units,denom), "displayed coordinate differs from the exact value")
        positions[t]=s
        previous=s
    if capped:
        # Include all raw anchors, even between two witness knots and outside their time range.
        measured = {t: decimal_value(value) for t,value in zip(enc.times,enc.positions)}
        timeline = sorted((measured | positions).items())
        segments = read_csv(folder/"segments.csv", SEGMENT_FIELDS)
        _check(len(segments)==len(timeline)-1, "wrong number of speed segments")
        for entry,(t0,s0),(t1,s1) in zip(segments,timeline,timeline[1:]):
            distance = s1-s0
            dt = decimal_value(t1)-decimal_value(t0)
            allowed = enc.speed_limit*dt
            _check(0 <= distance <= allowed, "segment exceeds reference speed limit")
            _check((float(entry["start_s"]),float(entry["end_s"]))==(t0,t1), "wrong segment times")
            for field, value in zip(SEGMENT_FIELDS[2:], (distance,distance/dt,allowed,allowed-distance)):
                displayed = None if entry[field]=="" else number(entry[field],field)
                _check(displayed==_metres(value,None), "segment values differ from the trajectory")
    credits = read_csv(folder/"credits.csv",CREDIT_FIELDS)
    seen_reservations, seen_ids = set(), set()
    for r in credits:
        ordinal = int(r["reservation_number"])
        oid = r["object_id"]
        _check(1<=ordinal<=len(decisions) and oid in objects, "unknown reservation or object")
        _check(ordinal not in seen_reservations and oid not in seen_ids, "credit repeated")
        d,o = decisions[ordinal-1],objects[oid]
        _check(int(r["track_id"])==d.track_id and float(r["passage_s"])==o.zero_s
               and float(r["contact_s"])==d.contact_s, "credit refers to different times or track")
        _check(o.label in cfg.target_labels and o.zero_s<=d.contact_s
               and d.y_m-cfg.match_y_m-EPS<=o.y<=d.y_m+cfg.match_y_m+EPS, "ineligible identity or lane")
        lo,hi = _gate(d,cfg)
        x = positions[d.contact_s]-positions[o.zero_s]
        exact = decimal_value if capped else Fraction
        _check(exact(lo)-exact(EPS)<=x<=exact(hi)+exact(EPS), "displacement outside credit gate")
        _check((float(r["gate_low_m"]),float(r["gate_high_m"]))==(lo,hi)
               and float(r["object_x_m"])==float(x), "displayed credit differs from geometry")
        seen_reservations.add(ordinal)
        seen_ids.add(oid)
    keys=("individually_confirmed_targets","witnessed_targets","maximum_upper","relaxed_upper",
          "matching_upper","reference_targets","reservations","nodes_examined","distinct_conflicts")
    _check(all(type(stats[k]) is int and stats[k]>=0 for k in keys), "invalid count")
    limit=node_limit(stats["node_limit"])
    _check(stats["individually_confirmed_targets"]<=len(credits)==stats["witnessed_targets"]
           <=stats["maximum_upper"]<=stats["relaxed_upper"]<=stats["matching_upper"]<=min(len(decisions),stats["reference_targets"])
           and stats["reference_targets"]==sum(o.label in cfg.target_labels for o in truth)
           and stats["reservations"]==len(decisions) and stats["nodes_examined"]<=limit,
           "inconsistent counts in summary")
    status="maximum_proved" if len(credits)==stats["maximum_upper"] else "budget_limited"
    _check(status==stats["status"], "status inconsistent with the bounds")
    if recompute:
        result=audit_joint(decisions,truth,cfg,enc,max_nodes=limit)
        _check(result.summary==stats, "search did not reproduce the reported summary")
        conflicts=read_csv(folder/"conflicts.csv",CONFLICT_FIELDS)
        _check(conflicts==[{k:str(v) for k,v in r.items()} for r in result.conflicts],
               "conflict rows differ from the repeated search")
    return dict(policy=policy,witness_valid=True,checked_positions=len(knots),checked_credits=len(credits),
                search_recomputed=recompute,reported_status=status,reported_maximum_upper=stats["maximum_upper"])

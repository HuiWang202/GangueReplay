"""Geometric evidence available for a fixed reservation log on a partly observed belt."""
from bisect import bisect_left, bisect_right
from collections import Counter
from dataclasses import dataclass
from math import inf, isfinite, nextafter

from .ambiguity import distinct_credit_matching
from .encoder import decimal_value, display_number

EPS = 1e-10
SUPPORT_FIELDS = ("support", "left_reading_s", "right_reading_s", "position_low_m", "position_high_m")
CONTACT_FIELDS = ("reservation_number", "track_id", "contact_s", *SUPPORT_FIELDS, "status",
                  "possible_ids", "always_in_gate_ids", "identified_id")
OBJECT_FIELDS = ("object_id", "label", "is_target", "zero_s", *SUPPORT_FIELDS, "clearance_at_end",
                 "recorded_geometry", "possible_reservations", "identified_reservations")
PAIR_FIELDS = ("reservation_number", "object_id", "is_target", "x_low_m", "x_high_m",
               "gate_low_m", "gate_high_m", "contact_position_low_m", "contact_position_high_m", "always_in_gate")
MATCH_FIELDS = ("reservation_number", "track_id", "contact_s", "possible_target_id")


@dataclass
class CoverageAudit:
    contacts: list
    objects: list
    candidates: list
    matching: list
    summary: dict


def _finite(value):
    converted = display_number(value)
    return converted if isfinite(converted) else None


def _support(band):
    return dict(support=band.support, left_reading_s=band.left_s, right_reading_s=band.right_s,
                position_low_m=_finite(band.lower), position_high_m=_finite(band.upper))


def _clearance(encoder, obj, passage, end, window_out):
    if obj.zero_s > encoder.times[-1]:
        return "not_reached_by_end"
    lower, upper = encoder.displacement_band(obj.zero_s, encoder.times[-1], passage, end)
    tolerance = EPS if encoder.speed_limit is None else decimal_value(EPS)
    threshold = window_out if encoder.speed_limit is None else decimal_value(window_out)
    if lower + tolerance >= threshold:
        return "observed_by_end"
    if upper + tolerance < threshold:
        return "not_reached_by_end"
    return "uncertain_at_end"


def _smallest_position(intervals, previous):
    for lo, hi in intervals:
        if hi >= previous:
            return max(lo, previous)
    return None


def _order_upper(groups, graph_upper):
    """Clip the matching upper by the largest chronologically feasible event count.

    The pass relaxes object uniqueness. Tails[k] is the smallest possible last
    displacement after selecting k events. Updating in reverse uses each event once.
    """
    if not graph_upper:
        return 0
    groups = [sorted(bands) for _, bands in sorted(groups, key=lambda g: g[0]) if bands]
    # A chronological subsequence of this length certifies the graph cap survives.
    count, last = 0, -inf
    for intervals in groups:
        position = _smallest_position(intervals, last)
        if position is not None:
            last = position
            count += 1
            if count == graph_upper:
                return graph_upper
    tails = [-inf]
    for intervals in groups:
        if intervals[0][0] >= tails[-1]:
            tails.append(intervals[0][0])
        else:
            for k in range(len(tails)-1, -1, -1):
                value = _smallest_position(intervals, tails[k])
                if value is None:
                    continue
                if k+1 == len(tails):
                    tails.append(value)
                elif value < tails[k+1]:
                    tails[k+1] = value
        if len(tails)-1 == graph_upper:
            return graph_upper
    return len(tails)-1


def audit_coverage(decisions, truth, cfg, encoder):
    """Separate confirmed identities and an outer upper count for these recorded reservations.

    An ambiguous reservation can add at most one target. Possible edges for different
    reservations must respect forward travel. Matching and temporal ordering are
    separate relaxations, so their smaller bound may still exceed a jointly feasible count.
    """
    if truth is None or encoder is None:
        raise ValueError("reference coverage requires truth.csv and an independent encoder.csv")
    decisions = tuple(decisions)
    truth = sorted(truth, key=lambda o: o.id)
    if len({o.id for o in truth}) != len(truth):
        raise ValueError("reference ids must be unique")
    end = encoder.model_band(encoder.times[-1])
    by_y = sorted(truth, key=lambda o: (o.y, o.id))
    ys = [o.y for o in by_y]
    passages = {o.id: encoder.model_band(o.zero_s) for o in truth}
    objects = {}
    for obj in truth:
        passage = passages[obj.id]
        objects[obj.id] = dict(object_id=obj.id, label=obj.label, is_target=obj.label in cfg.target_labels,
                               zero_s=obj.zero_s, **_support(passage),
                               clearance_at_end=_clearance(encoder, obj, passage, end, cfg.window_out_m),
                               recorded_geometry="excluded", possible_reservations=0, identified_reservations=0)
    contacts, candidates, order_groups = [], [], []
    for ordinal, d in enumerate(decisions, 1):
        band = encoder.model_band(d.contact_s)
        low, high = max(cfg.window_in_m, d.x_m-cfg.match_x_m), min(cfg.window_out_m, d.x_m+cfg.match_x_m)
        capped = encoder.speed_limit is not None
        gate_low = decimal_value(low)-decimal_value(EPS) if capped else low-EPS
        gate_high = decimal_value(high)+decimal_value(EPS) if capped else high+EPS
        possible, always, target_positions = [], [], []
        left = bisect_left(ys, d.y_m - cfg.match_y_m - EPS)
        right = bisect_right(ys, d.y_m + cfg.match_y_m + EPS)
        for obj in by_y[left:right]:
            if obj.zero_s > d.contact_s or (gate_low > gate_high if capped else low > high + EPS):
                continue
            xlow, xhigh = encoder.displacement_band(obj.zero_s, d.contact_s, passages[obj.id], band)
            if xlow > gate_high or xhigh < gate_low:
                continue
            inside = xlow >= gate_low and xhigh <= gate_high
            row = objects[obj.id]
            row["possible_reservations"] += 1
            possible.append(obj.id)
            if inside:
                always.append(obj.id)
            # Shift the geometric gate into the encoder coordinate system. Round the
            # two sums outwards so the time-order test cannot narrow a floating boundary.
            passage = passages[obj.id]
            left_gate, right_gate = passage.lower+gate_low, passage.upper+gate_high
            if not capped:
                left_gate, right_gate = nextafter(left_gate, -inf), nextafter(right_gate, inf)
            slo, shi = max(band.lower, left_gate), min(band.upper, right_gate)
            if row["is_target"]:
                target_positions.append((slo, shi))
            candidates.append(dict(reservation_number=ordinal, object_id=obj.id, is_target=row["is_target"],
                                   x_low_m=_finite(xlow) if capped else xlow, x_high_m=_finite(xhigh), gate_low_m=low, gate_high_m=high,
                                   contact_position_low_m=_finite(slo), contact_position_high_m=_finite(shi),
                                   always_in_gate=inside))
        order_groups.append((d.contact_s, target_positions))
        ident = None
        if not possible:
            status = "no_candidate"
        elif len(possible) == 1 and always:
            ident = possible[0]
            row = objects[ident]
            row["identified_reservations"] += 1
            status = "identified_target" if row["is_target"] else "identified_non_target"
        else:
            status = "unresolved"
        contacts.append(dict(reservation_number=ordinal, track_id=d.track_id, contact_s=d.contact_s,
                             **_support(band), status=status, possible_ids=sorted(possible),
                             always_in_gate_ids=sorted(always), identified_id=ident))
    for row in objects.values():
        if row["identified_reservations"]:
            row["recorded_geometry"] = "identified"
        elif row["possible_reservations"]:
            row["recorded_geometry"] = "possible_only"
    targets = {k for k, r in objects.items() if r["is_target"]}
    identified = {k for k in targets if objects[k]["identified_reservations"]}
    pending = targets - identified
    edges = {c["reservation_number"]: [k for k in c["possible_ids"] if k in pending]
             for c in contacts if c["status"] == "unresolved"}
    match = distinct_credit_matching(edges)
    witness = [dict(reservation_number=i, track_id=contacts[i-1]["track_id"], contact_s=contacts[i-1]["contact_s"],
                    possible_target_id=match[i]) for i in sorted(match)]
    lower, graph_upper = len(identified), len(identified) + len(match)
    upper = _order_upper(order_groups, graph_upper)
    clearance = Counter(q["clearance_at_end"] for q in objects.values())
    summary = dict(scope="distinct_geometric_target_matches_in_recorded_reservations", reservations=len(contacts),
                   reference_objects=len(truth), reference_targets=len(targets), identified_target_lower=lower,
                   matching_target_upper=graph_upper, possible_target_upper=upper, lower_fraction=lower/len(targets) if targets else None,
                   upper_fraction=upper/len(targets) if targets else None,
                   unresolved_reservations=sum(c["status"]=="unresolved" for c in contacts),
                   objects_cleared_by_end=clearance["observed_by_end"],
                   objects_not_cleared_by_end=clearance["not_reached_by_end"],
                   objects_clearance_uncertain=clearance["uncertain_at_end"],
                   upper_method="matching_and_chronological_outer_bound")
    summary.update(encoder.limit_metadata())
    return CoverageAudit(contacts, list(objects.values()), candidates, witness, summary)

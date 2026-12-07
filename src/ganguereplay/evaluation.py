"""Independent post-replay geometric scoring, including uncertain identities."""
from bisect import bisect_left, bisect_right
from dataclasses import dataclass, field
from .ambiguity import distinct_credit_matching
from .encoder import CoverageError, decimal_value, display_number
from .coverage import CoverageAudit, audit_coverage
from .joint import DEFAULT_NODE_LIMIT, JointAudit, audit_joint, node_limit

EPS = 1e-10
CONTACT_FIELDS = ("track_id", "object_id", "true_label", "outcome", "candidate_ids",
                  "belt_position_m", "reference_x_m", "residual_x_m", "residual_y_m")
OBJECT_FIELDS = ("object_id", "label", "is_target", "status", "unique_contacts",
                 "ambiguous_contacts", "first_unique_contact_s")
WITNESS_FIELDS = ("reservation_number", "track_id", "contact_s", "possible_target_id")


@dataclass
class Assessment:
    contacts: list
    objects: list
    stats: dict
    upper_bound_witness: list = field(default_factory=list)
    coverage: CoverageAudit | None = None
    joint: JointAudit | None = None


def _empty_contact(d):
    return dict(track_id=d.track_id, object_id="", true_label="", outcome="unassessed",
                candidate_ids=[], belt_position_m=None, reference_x_m=None,
                residual_x_m=None, residual_y_m=None)


def assess(decisions, truth, cfg, *, encoder=None, require_encoder=False, coverage_audit=False, joint_nodes=None):
    """Score a complete cohort. Encoder measurements are visible only to this function."""
    budget = DEFAULT_NODE_LIMIT if joint_nodes is None else node_limit(joint_nodes)
    capped = encoder is not None and encoder.speed_limit is not None
    coverage_audit = coverage_audit or joint_nodes is not None or capped
    guard = decimal_value(EPS) if capped else EPS
    if coverage_audit and (truth is None or encoder is None):
        raise ValueError("reference coverage requires truth.csv and an independent encoder.csv")
    decisions, truth = tuple(decisions), tuple(truth)
    if len({o.id for o in truth}) != len(truth):
        raise ValueError("reference ids must be unique")
    objects = {o.id: dict(object_id=o.id, label=o.label, is_target=o.label in cfg.target_labels,
                          status="unassessed", unique_contacts=None, ambiguous_contacts=None,
                          first_unique_contact_s=None) for o in truth}
    n = sum(o["is_target"] for o in objects.values())
    stats = {"reference_targets": n, "reference_motion": "encoder" if encoder is not None else "nominal",
             "scored": False, "evaluation_status": "insufficient_encoder_coverage", "coverage_issue": None,
             **dict.fromkeys(("recovered_targets", "missed_targets", "unresolved_targets",
                              "recovery_fraction", "no_match", "non_target", "repeat", "ambiguous",
                              "geometric_upper_targets", "geometric_upper_fraction"))}
    contacts = [_empty_contact(d) for d in decisions]
    if require_encoder and encoder is None:
        stats.update(reference_motion=None, evaluation_status="missing_reference_encoder",
                     coverage_issue="feedback-mode geometry requires an independent encoder.csv")
        return Assessment(contacts, list(objects.values()), stats)
    try:
        if encoder is None:
            origins = [(o.zero_s * cfg.belt_m_s, o.id, o) for o in truth]
            positions = [d.contact_s * cfg.belt_m_s for d in decisions]
        else:
            origins = []
            end = decimal_value(encoder.positions[-1]) if capped else encoder.positions[-1]
            clearance = decimal_value(cfg.window_out_m) if capped else cfg.window_out_m
            for o in truth:
                start = encoder.point_value(o.zero_s)
                if end - start + guard < clearance:
                    raise CoverageError(f"encoder ends before reference {o.id} clears the window")
                origins.append((start, o.id, o))
            positions = [encoder.point_value(d.contact_s) for d in decisions]
    except CoverageError as err:
        partial = audit_coverage(decisions, truth, cfg, encoder)
        joint = audit_joint(decisions, truth, cfg, encoder, max_nodes=budget)
        stats.update(coverage_issue=str(err), reference_coverage=partial.summary, joint_geometry=joint.summary)
        return Assessment(contacts, list(objects.values()), stats, coverage=partial, joint=joint)

    origins.sort()
    distances = [s for s, _, _ in origins]
    for row in objects.values():
        row.update(unique_contacts=0, ambiguous_contacts=0)
    for d, pos, contact in zip(decisions, positions, contacts):
        contact["belt_position_m"] = display_number(pos)
        low = max(cfg.window_in_m, d.x_m - cfg.match_x_m)
        high = min(cfg.window_out_m, d.x_m + cfg.match_x_m)
        if capped:
            low, high = decimal_value(low), decimal_value(high)
        # Only objects with an origin in this interval can be inside both x gates.
        first = bisect_left(distances, pos - high - guard)
        last = bisect_right(distances, pos - low + guard)
        candidates = [(s, obj) for s, _, obj in origins[first:last]
                      if obj.zero_s <= d.contact_s and abs(obj.y - d.y_m) <= cfg.match_y_m + EPS]
        contact["candidate_ids"] = sorted(obj.id for _, obj in candidates)
        if not candidates:
            contact["outcome"] = "no_match"
        elif len(candidates) > 1:
            contact["outcome"] = "ambiguous"
            for _, obj in candidates:
                objects[obj.id]["ambiguous_contacts"] += 1
        else:
            s, obj = candidates[0]
            row = objects[obj.id]
            outcome = "non_target" if not row["is_target"] else ("repeat" if row["unique_contacts"] else "new_target")
            contact.update(object_id=obj.id, true_label=obj.label, outcome=outcome, reference_x_m=display_number(pos-s),
                           residual_x_m=display_number(pos-s-(decimal_value(d.x_m) if capped else d.x_m)), residual_y_m=obj.y-d.y_m)
            row["unique_contacts"] += 1
            if row["first_unique_contact_s"] is None:
                row["first_unique_contact_s"] = d.contact_s

    for row in objects.values():
        if row["unique_contacts"]:
            row["status"] = "recovered" if row["is_target"] else "non_target_contact"
        elif row["ambiguous_contacts"]:
            row["status"] = "ambiguous_only"
        else:
            row["status"] = "missed" if row["is_target"] else "non_target_untouched"
    target_rows = [o for o in objects.values() if o["is_target"]]
    recovered = sum(o["status"] == "recovered" for o in target_rows)
    unresolved = sum(o["status"] == "ambiguous_only" for o in target_rows)
    edges = {}
    for i, c in enumerate(contacts):
        if c["outcome"] == "ambiguous":
            eligible = [oid for oid in c["candidate_ids"]
                        if objects[oid]["is_target"] and objects[oid]["status"] == "ambiguous_only"]
            if eligible:
                edges[i] = eligible
    matching = distinct_credit_matching(edges)
    upper = recovered + len(matching)
    witness = [dict(reservation_number=i+1, track_id=decisions[i].track_id,
                    contact_s=decisions[i].contact_s, possible_target_id=matching[i])
               for i in sorted(matching)]
    stats.update(scored=True, evaluation_status="complete", recovered_targets=recovered,
                 missed_targets=n - recovered - unresolved, unresolved_targets=unresolved,
                 recovery_fraction=recovered/n if n else None, geometric_upper_targets=upper,
                 geometric_upper_fraction=upper/n if n else None)
    for reason in ("no_match", "non_target", "repeat", "ambiguous"):
        stats[reason] = sum(c["outcome"] == reason for c in contacts)
    coverage = audit_coverage(decisions, truth, cfg, encoder) if coverage_audit else None
    joint = None
    if coverage is not None:
        joint = audit_joint(decisions, truth, cfg, encoder, max_nodes=budget)
        stats.update(reference_coverage=coverage.summary, joint_geometry=joint.summary)
    return Assessment(contacts, list(objects.values()), stats, witness, coverage, joint)


def evaluate(decisions, truth, cfg, *, encoder=None):
    """Original two-result API. Use assess() for a per-reference object ledger."""
    result = assess(decisions, truth, cfg, encoder=encoder)
    return result.contacts, result.stats

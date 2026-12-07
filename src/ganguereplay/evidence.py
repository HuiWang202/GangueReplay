"""Join independent human or synthetic detection labels to the finished replay."""
from collections import Counter, defaultdict

LINK_FIELDS = ("frame", "det_id", "object_id")
EVIDENCE_FIELDS = ("object_id", "frame", "det_id", "detected_label", "capture_s",
                   "raw_ready_s", "tracker_ready_s", "observation_status", "track_id",
                   "track_status", "decision_s", "available_at_decision", "contact_s",
                   "contact_outcome", "unique_contact_object_id", "contact_candidate_ids")
OBJECT_LINK_FIELDS = ("linked_observations", "tracked_linked_observations", "linked_track_ids")


def validate_links(rows, frames, truth):
    if truth is None:
        raise ValueError("observation_links.csv requires an independent truth.csv")
    objects = {obj.id for obj in truth}
    detections = {(f.id, b.id): (f, b) for f in frames for b in f.boxes}
    used = set()
    linked = []
    for frame_id, det_id, object_id in rows:
        if type(frame_id) is not int or not isinstance(det_id, str) or not isinstance(object_id, str):
            raise ValueError("observation links require an integer frame and string detection and object IDs")
        key = (frame_id, det_id)
        if key not in detections:
            raise ValueError(f"observation link refers to an unknown detection {key}")
        if object_id not in objects:
            raise ValueError(f"observation link refers to unknown object {object_id!r}")
        if key in used:
            raise ValueError(f"detection {key} has more than one observation link")
        used.add(key)
        frame, box = detections[key]
        linked.append((frame, box, object_id))
    return sorted(linked, key=lambda row: (row[0].capture, row[1].id))


def trace_links(linked, timings, observation_tracks, cfg, decisions, audit, result):
    timing = {t.frame: t for t in timings}
    track_statuses = {r["track_id"]: r["status"] for r in audit}
    reservations = {d.track_id: (d, c) for d, c in zip(decisions, result.contacts)}
    linked_count, tracked_count = Counter(), Counter()
    object_tracks = defaultdict(set)
    evidence = []
    for frame, box, object_id in linked:
        delivery = timing[frame.id]
        tid = observation_tracks.get((frame.id, box.id))
        if tid is not None:
            status = "tracked"
            tracked_count[object_id] += 1
            object_tracks[object_id].add(tid)
        elif delivery.status == "stale":
            status = "stale_frame"
        elif box.score < cfg.score_floor:
            status = "below_score_floor"
        else:
            status = "suppressed_nms"
        linked_count[object_id] += 1
        d, c = reservations.get(tid, (None, None))
        evidence.append(dict(object_id=object_id, frame=frame.id, det_id=box.id,
            detected_label=box.label, capture_s=frame.capture, raw_ready_s=frame.ready,
            tracker_ready_s=delivery.tracker_ready_s, observation_status=status, track_id=tid,
            track_status=track_statuses.get(tid), decision_s=d.decision_s if d else None,
            available_at_decision=(delivery.tracker_ready_s <= d.decision_s) if d else None,
            contact_s=d.contact_s if d else None, contact_outcome=c["outcome"] if c else "",
            unique_contact_object_id=c["object_id"] if c else "",
            contact_candidate_ids=c["candidate_ids"] if c else []))
    objects = []
    for row in result.objects:
        oid = row["object_id"]
        objects.append(dict(row, linked_observations=linked_count[oid],
                            tracked_linked_observations=tracked_count[oid],
                            linked_track_ids=sorted(object_tracks[oid])))
    return evidence, objects

"""Class-wise spatial suppression and belt-compensated one-to-one association."""
from dataclasses import dataclass
from math import hypot
from .model import Box
from .association import match_edges


def iou(a, b):
    def overlap(c1, w1, c2, w2):
        return max(0.0, min(c1 + w1 / 2, c2 + w2 / 2) - max(c1 - w1 / 2, c2 - w2 / 2))
    intersection = overlap(a.x, a.width, b.x, b.width) * overlap(a.y, a.height, b.y, b.height)
    return intersection / (a.width * a.height + b.width * b.height - intersection)


def filter_boxes(boxes, cfg):
    kept = []
    for box in sorted(boxes, key=lambda b: (-b.score, b.id)):
        if box.score < cfg.score_floor:
            continue
        if all(box.label != other.label or iou(box, other) < cfg.nms_iou for other in kept):
            kept.append(box)
    return kept


@dataclass
class Track:
    id: int
    box: Box
    t: float
    hits: int = 1
    selected: bool = False


class Tracker:
    def __init__(self):
        self.recent = {}
        self.tracks = {}
        self.next_id = 1
        self.kept = 0

    def update(self, frame, cfg, *, motion=None, motion_audit=None):
        boxes = filter_boxes(frame.boxes, cfg)
        self.kept += len(boxes)
        self.recent = {i: tr for i, tr in self.recent.items() if frame.capture - tr.t <= cfg.max_gap_s}
        edges = []
        supported = skipped = 0
        for i, tr in self.recent.items():
            if motion is None:
                shift = (frame.capture - tr.t) * cfg.belt_m_s
            else:
                shift = motion.displacement(tr.t, frame.capture)
                if shift is None:
                    skipped += 1
                    continue
                supported += 1
            x = tr.box.x + shift
            for j, box in enumerate(boxes):
                if box.label == tr.box.label:
                    distance = hypot(box.x - x, box.y - tr.box.y)
                    if distance <= cfg.association_m:
                        edges.append((distance, i, j))
        if motion_audit is not None:
            motion_audit.tracking.append(dict(frame=frame.id, capture_s=frame.capture, ready_s=frame.ready,
                                              previous_tracks_with_motion=supported,
                                              previous_tracks_without_motion=skipped))
        matched_boxes = set()
        for i, j in match_edges(edges, cfg.association_m, cfg.association_method):
            tr = self.recent[i]
            tr.box, tr.t, tr.hits = boxes[j], frame.capture, tr.hits + 1
            matched_boxes.add(j)
        for j, box in enumerate(boxes):
            if j not in matched_boxes:
                tr = Track(self.next_id, box, frame.capture)
                self.tracks[tr.id] = self.recent[tr.id] = tr
                self.next_id += 1
        return [self.recent[i] for i in self.recent if self.recent[i].t == frame.capture]

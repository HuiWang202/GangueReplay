"""Causal replay of an upstream camera and a single, home-returning actuator."""
from dataclasses import dataclass
from math import inf
from .delivery import prepare_delivery
from .perception import Tracker
from .motion import MotionAudit
from .evaluation import evaluate  # Retain the v0.1 import path.

POLICIES = ("confidence", "deadline", "travel")
EPS = 1e-10


def window(track, cfg):
    box = track.box
    return (track.t + (cfg.window_in_m - box.x) / cfg.belt_m_s,
            track.t + (cfg.window_out_m - box.x) / cfg.belt_m_s)


@dataclass(frozen=True)
class Decision:
    track_id: int
    label: str
    score: float
    hits: int
    observed_s: float
    decision_s: float
    contact_s: float
    release_s: float
    deadline_s: float
    slack_s: float
    x_m: float
    y_m: float
    lateral_roundtrip_m: float


def _priority(policy, track, deadline, cfg):
    b = track.box
    if policy == "confidence":
        return -b.score, deadline, track.id
    if policy == "deadline":
        return deadline, -b.score, track.id
    return -b.score + cfg.distance_weight * abs(b.y) / cfg.reach_half_width_m, deadline, track.id


def _reserve(track, now, contact, end, travel, x, cfg):
    b = track.box
    track.selected = True
    release = contact + cfg.recovery_s + travel
    return Decision(track.id, b.label, b.score, track.hits, track.t, now, contact,
                    release, end, max(0.0, end - contact), x, b.y, 2 * abs(b.y))


def replay(frames, cfg, policy="deadline", *, drive=None, motion_audit=None):
    """Return reservations and a track audit. The optional drive feed contains timed receipts."""
    delivery = prepare_delivery(frames, cfg.frame_delivery)
    return _schedule(delivery.frames, cfg, policy, drive=drive, motion_audit=motion_audit)


def _schedule(frames, cfg, policy, observation_tracks=None, *, drive=None, motion_audit=None):
    """Schedule from released observations; the optional ledger only records assignments."""
    if policy not in POLICIES:
        raise ValueError(f"unknown policy {policy}")
    if drive is not None:
        return _schedule_feedback(frames, cfg, policy, observation_tracks, drive, motion_audit)
    tracker = Tracker()
    cursor, now, busy_until = 0, 0.0, 0.0
    decisions, pending = [], {}
    confirmed_at, individually_feasible_at, ever_in_reach = {}, {}, set()
    while True:
        while cursor < len(frames) and frames[cursor].ready <= now:
            frame = frames[cursor]
            for tr in tracker.update(frame, cfg):
                if observation_tracks is not None:
                    observation_tracks[frame.id, tr.box.id] = tr.id
                if tr.hits >= cfg.min_hits and tr.box.label in cfg.target_labels:
                    confirmed_at.setdefault(tr.id, frames[cursor].ready)
                    if abs(tr.box.y) <= cfg.reach_half_width_m:
                        ever_in_reach.add(tr.id)
                        _, end = window(tr, cfg)
                        earliest = frames[cursor].ready + cfg.approach_s + abs(tr.box.y) / cfg.lateral_m_s
                        if earliest <= end + EPS:
                            individually_feasible_at.setdefault(tr.id, frames[cursor].ready)
                    if not tr.selected:
                        pending[tr.id] = tr
            cursor += 1
        next_frame = frames[cursor].ready if cursor < len(frames) else inf
        wake = inf
        candidates = []
        if now >= busy_until:
            for i, tr in list(pending.items()):
                b = tr.box
                if abs(b.y) > cfg.reach_half_width_m:
                    del pending[i]
                    continue
                entry, end = window(tr, cfg)
                travel = abs(b.y) / cfg.lateral_m_s
                approach = cfg.approach_s + travel
                contact = max((entry + end) / 2, now + approach)
                if contact > end + EPS:
                    del pending[i]
                    continue
                opening = entry - approach - cfg.reserve_lead_s
                if opening > now + EPS:
                    wake = min(wake, opening)
                    continue
                candidates.append((_priority(policy, tr, end, cfg), tr, contact, end, travel))
            if candidates:
                _, tr, contact, end, travel = min(candidates, key=lambda v: v[0])
                del pending[tr.id]
                x = tr.box.x + (contact - tr.t) * cfg.belt_m_s
                decision = _reserve(tr, now, contact, end, travel, x, cfg)
                decisions.append(decision)
                busy_until = decision.release_s
                continue
        else:
            wake = busy_until
        tick = min(next_frame, wake)
        if tick == inf:
            break
        now = tick

    return _track_results(tracker, cfg, decisions, confirmed_at, individually_feasible_at, ever_in_reach)


def _track_results(tracker, cfg, decisions, confirmed_at, individually_feasible_at, ever_in_reach,
                   motion_audit=None):
    audit = []
    for tr in tracker.tracks.values():
        if tr.selected:
            reason = "reserved"
        elif tr.box.label not in cfg.target_labels:
            reason = "pass_class"
        elif tr.hits < cfg.min_hits:
            reason = "unconfirmed"
        elif tr.id not in ever_in_reach:
            reason = "outside_reach"
        elif tr.id not in individually_feasible_at:
            reason = "too_late_even_if_idle" if motion_audit is None else motion_audit.last.get(
                tr.id, "no_supported_opportunity")
        else:
            reason = "unserved_after_feasible_observation"
        audit.append({"track_id": tr.id, "last_label": tr.box.label, "hits": tr.hits,
                      "last_capture_s": tr.t, "confirmed_ready_s": confirmed_at.get(tr.id),
                      "first_feasible_ready_s": individually_feasible_at.get(tr.id), "status": reason})
    return decisions, audit, tracker.kept


def _schedule_feedback(frames, cfg, policy, observation_tracks, drive, audit):
    """Reconsider uncommitted tracks when frames or controller packets become available."""
    tracker = Tracker()
    cursor = drive.cursor()
    audit = MotionAudit() if audit is None else audit
    pending, confirmed, feasible = {}, {}, {}
    ever_in_reach = set()
    decisions = []
    frame_index = 0
    now = busy_until = 0.0
    while True:
        cursor.advance(now)
        while frame_index < len(frames) and frames[frame_index].ready <= now:
            frame = frames[frame_index]
            for track in tracker.update(frame, cfg, motion=cursor, motion_audit=audit):
                if observation_tracks is not None:
                    observation_tracks[frame.id, track.box.id] = track.id
                if track.hits < cfg.min_hits or track.box.label not in cfg.target_labels:
                    continue
                confirmed.setdefault(track.id, frame.ready)
                if not track.selected:
                    pending[track.id] = track
            frame_index += 1
        wake = busy_until if now < busy_until else inf
        candidates = []
        for track_id, track in list(pending.items()):
            box = track.box
            if abs(box.y) > cfg.reach_half_width_m:
                audit.event(track, "outside_reach", cursor)
                del pending[track_id]
                continue
            ever_in_reach.add(track_id)
            forecast, problem = cursor.forecast(track.t, box.x)
            if problem:
                audit.event(track, problem, cursor)
                continue
            # Only an observed capture origin supports permanent retirement at a measured displacement.
            if forecast.capture.method != "projected" and forecast.x_at_sample > cfg.window_out_m + EPS:
                audit.event(track, "passed_window", cursor, forecast)
                del pending[track_id]
                continue
            if forecast.speed == 0:
                audit.event(track, "belt_stopped", cursor, forecast)
                continue
            entry = forecast.crossing(cfg.window_in_m)
            end = forecast.crossing(cfg.window_out_m)
            travel = abs(box.y) / cfg.lateral_m_s
            approach = cfg.approach_s + travel
            contact = max((entry + end) / 2, now + approach)
            if contact > end + EPS:
                # Slower motion may reopen this window before a measured passage.
                audit.event(track, "predicted_too_late", cursor, forecast)
                continue
            within_horizon = contact - forecast.right.sample_s <= cursor.limits.max_forecast_s + EPS
            if within_horizon:
                feasible.setdefault(track_id, now)
            opening = entry - approach - cfg.reserve_lead_s
            if opening > now + EPS:
                audit.event(track, "waiting_for_window", cursor, forecast)
                wake = min(wake, opening)
            elif not within_horizon:
                audit.event(track, "forecast_limit", cursor, forecast, contact)
            elif now < busy_until:
                audit.event(track, "arm_busy", cursor, forecast, contact)
            else:
                candidates.append((_priority(policy, track, end, cfg), track, forecast, contact, end, travel))
        if candidates:
            _, track, forecast, contact, end, travel = min(candidates, key=lambda item: item[0])
            decision = _reserve(track, now, contact, end, travel, forecast.position(contact), cfg)
            decisions.append(decision)
            audit.event(track, "reserved", cursor, forecast, contact)
            del pending[track.id]
            busy_until = decision.release_s
            continue
        if frame_index == len(frames) and not pending:
            break
        next_frame = frames[frame_index].ready if frame_index < len(frames) else inf
        now = min(next_frame, cursor.next_arrival, wake)
        if now == inf:
            break
    return _track_results(tracker, cfg, decisions, confirmed, feasible, ever_in_reach, audit)

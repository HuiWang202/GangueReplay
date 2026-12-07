"""Apply a declared delivery rule to a camera log, retaining both clocks."""
from dataclasses import dataclass, replace
from .model import check_frames


@dataclass(frozen=True)
class FrameTiming:
    frame: int
    capture_s: float
    raw_ready_s: float
    tracker_ready_s: float | None
    added_wait_s: float | None
    status: str


@dataclass
class DeliveryPlan:
    frames: list
    timings: list


def prepare_delivery(frames, mode):
    """Return tracker inputs and a receipt for every captured frame, including drops."""
    if mode not in ("strict", "buffer", "drop_stale"):
        raise ValueError("unknown frame delivery mode")
    frames = tuple(frames)
    check_frames(frames, ordered_ready=(mode == "strict"))
    accepted, timings = [], {}
    if mode == "drop_stale":
        # Deterministic ties: results at the same instant are consumed in capture order.
        last_capture = -1.0
        for f in sorted(frames, key=lambda f: (f.ready, f.capture)):
            if f.capture < last_capture:
                timings[f.id] = FrameTiming(f.id, f.capture, f.ready, None, None, "stale")
                continue
            accepted.append(f)
            last_capture = f.capture
            timings[f.id] = FrameTiming(f.id, f.capture, f.ready, f.ready, 0.0, "on_arrival")
    else:
        release = 0.0
        for f in frames:
            # Prefix maximum depends only on this and earlier captures.
            release = max(release, f.ready)
            wait = release - f.ready
            accepted.append(f if not wait else replace(f, ready=release))
            timings[f.id] = FrameTiming(f.id, f.capture, f.ready, release, wait,
                                        "buffered" if wait else "on_arrival")
    return DeliveryPlan(accepted, [timings[f.id] for f in frames])

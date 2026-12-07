"""Units and input validation shared by the Python and command-line interfaces."""
from dataclasses import dataclass, field, fields
from fractions import Fraction
from decimal import Decimal, InvalidOperation
from math import isfinite


def number(value, name):
    try:
        x = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be numeric") from exc
    if not isfinite(x) or isinstance(value, bool):
        raise ValueError(f"{name} must be finite and numeric")
    return x


@dataclass(frozen=True)
class Config:
    belt_m_s: float = 2.5
    window_in_m: float = 1.90
    window_out_m: float = 2.10
    reach_half_width_m: float = 0.25
    lateral_m_s: float = 0.90
    approach_s: float = 0.080
    recovery_s: float = 0.100
    reserve_lead_s: float = 0.050
    nms_iou: float = 0.50
    association_m: float = 0.060
    max_gap_s: float = 0.13
    min_hits: int = 2
    score_floor: float = 0.30
    distance_weight: float = 0.25
    match_x_m: float = 0.050
    match_y_m: float = 0.045
    target_labels: tuple = ("gangue", "debris")
    association_method: str = "optimal"
    encoder_max_gap_s: float = 0.25
    frame_delivery: str = "strict"

    def __post_init__(self):
        for field in fields(self):
            if field.name not in {"target_labels", "min_hits", "association_method", "frame_delivery"}:
                val = number(getattr(self, field.name), field.name)
                if val < 0:
                    raise ValueError(f"{field.name} must be nonnegative")
                object.__setattr__(self, field.name, val)
        if type(self.min_hits) is not int or self.min_hits < 1:
            raise ValueError("min_hits must be a positive integer")
        if self.association_method not in ("optimal", "greedy"):
            raise ValueError("association_method must be optimal or greedy")
        if self.frame_delivery not in ("strict", "buffer", "drop_stale"):
            raise ValueError("frame_delivery must be strict, buffer or drop_stale")
        required_positive = (self.belt_m_s, self.reach_half_width_m, self.lateral_m_s,
                             self.association_m, self.max_gap_s, self.match_x_m, self.match_y_m, self.encoder_max_gap_s)
        if min(required_positive) <= 0 or self.window_out_m <= self.window_in_m:
            raise ValueError("check positive speeds, extents, tolerances and the order of the pick window")
        if not 0 < self.nms_iou <= 1 or self.score_floor > 1:
            raise ValueError("nms_iou must be in (0,1] and score_floor in [0,1]")
        labels = self.target_labels
        if not isinstance(labels, (list, tuple)) or not labels or any(not isinstance(s, str) or not s.strip() for s in labels):
            raise ValueError("target_labels must be a nonempty list of label names")
        if len(set(labels)) != len(labels):
            raise ValueError("target_labels contains duplicates")
        object.__setattr__(self, "target_labels", tuple(labels))


@dataclass(frozen=True)
class Box:
    id: str
    label: str
    score: float
    x: float
    y: float
    width: float
    height: float

    def __post_init__(self):
        if not isinstance(self.id, str) or not self.id.strip() or not isinstance(self.label, str) or not self.label.strip():
            raise ValueError("box id and label must be nonempty strings")
        for key in ("score", "x", "y", "width", "height"):
            object.__setattr__(self, key, number(getattr(self, key), key))
        if not 0 <= self.score <= 1 or min(self.width, self.height) <= 0:
            raise ValueError("box score must be in [0,1] and box dimensions must be positive")


@dataclass(frozen=True)
class Frame:
    id: int
    capture: float
    ready: float
    boxes: tuple

    def __post_init__(self):
        if type(self.id) is not int:
            raise ValueError("frame id must be an integer")
        object.__setattr__(self, "capture", number(self.capture, "capture"))
        object.__setattr__(self, "ready", number(self.ready, "ready"))
        if self.capture < 0 or self.ready < self.capture:
            raise ValueError("capture must be nonnegative and ready must be at or after capture")
        object.__setattr__(self, "boxes", tuple(self.boxes))
        if len({b.id for b in self.boxes}) != len(self.boxes):
            raise ValueError(f"duplicate detection id in frame {self.id}")


class _RecordedMass(float):
    """Keep significant source digits through dataclass replacement and CSV export."""
    def __new__(cls, text):
        mass = super().__new__(cls, text)
        mass.decimal_text = text
        return mass

    def __str__(self):
        return self.decimal_text

    def __getnewargs__(self):
        return (self.decimal_text,)


@dataclass(frozen=True)
class Object:
    id: str
    label: str
    zero_s: float
    y: float
    run_id: str | None = None
    mass_kg: float | None = None
    mass_low_kg: Decimal | None = None
    mass_high_kg: Decimal | None = None
    mass_source: str | None = None
    _mass_text: str | None = field(default=None, init=False, repr=False, compare=False)

    @property
    def exact_mass_kg(self):
        """Mass as supplied, retaining decimal digits from a CSV field."""
        return Fraction(self._mass_text) if self._mass_text is not None else None

    @property
    def mass_interval_kg(self):
        """Closed bounds on true mass; a scalar measurement supplies a singleton."""
        if self.mass_low_kg is not None:
            return Fraction(self.mass_low_kg), Fraction(self.mass_high_kg)
        mass = self.exact_mass_kg
        return (mass, mass) if mass is not None else None

    def __post_init__(self):
        if not isinstance(self.id, str) or not self.id.strip() or not isinstance(self.label, str) or not self.label.strip():
            raise ValueError("truth id and label must be nonempty strings")
        object.__setattr__(self, "zero_s", number(self.zero_s, "zero_s"))
        object.__setattr__(self, "y", number(self.y, "y"))
        if self.run_id is not None and (not isinstance(self.run_id, str) or not self.run_id.strip()):
            raise ValueError("reference run_id must be a nonempty string when supplied")
        if self.mass_kg is not None:
            mass = number(self.mass_kg, "mass_kg")
            if mass <= 0:
                raise ValueError("mass_kg must be positive")
            text = str(self.mass_kg).strip()
            try:
                Decimal(text)
            except InvalidOperation:
                text = str(mass)
            object.__setattr__(self, "_mass_text", text)
            stored = _RecordedMass(text) if Fraction(text) != Fraction(str(mass)) else mass
            object.__setattr__(self, "mass_kg", stored)
        if (self.mass_low_kg is None) != (self.mass_high_kg is None):
            raise ValueError("mass_low_kg and mass_high_kg must be supplied together")
        if self.mass_source is not None and (self.mass_low_kg is None or
                not isinstance(self.mass_source, str) or not self.mass_source.strip()):
            raise ValueError("mass_source requires a nonempty description and a mass interval")
        if self.mass_low_kg is not None:
            for name in ("mass_low_kg", "mass_high_kg"):
                try:
                    value = Decimal(str(getattr(self, name)))
                except (InvalidOperation, ValueError) as exc:
                    raise ValueError(f"{name} must be a positive finite decimal") from exc
                if not value.is_finite() or value <= 0:
                    raise ValueError(f"{name} must be a positive finite decimal")
                object.__setattr__(self, name, value)
            if self.mass_low_kg > self.mass_high_kg:
                raise ValueError("mass_low_kg exceeds mass_high_kg")
            if self.mass_kg is not None:
                low, high = self.mass_interval_kg
                if not low <= self.exact_mass_kg <= high:
                    raise ValueError("nominal mass_kg falls outside the declared interval")


def check_frames(frames, *, ordered_ready=True):
    ids = set()
    last_capture = last_ready = -1.0
    for f in frames:
        if f.id in ids or f.capture <= last_capture:
            raise ValueError("frames require unique ids and strictly increasing capture times")
        if ordered_ready and f.ready < last_ready:
            raise ValueError("ready times are out of order; select frame_delivery buffer or drop_stale for asynchronous logs")
        ids.add(f.id)
        last_capture, last_ready = f.capture, f.ready

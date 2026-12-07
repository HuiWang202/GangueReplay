"""Reproducible synthetic conveyor observations; no camera images or learned model."""
import random
from math import ceil
from .model import Box, Config, Frame, Object

REGIMES = ("spaced", "burst")


def scene(seed=17, count=80, regime="burst", cfg=None):
    if regime not in REGIMES or type(count) is not int or count < 1:
        raise ValueError("choose a known regime and positive integer object count")
    cfg = cfg or Config()
    rng = random.Random(seed)
    truth, observed_classes, sizes = [], [], []
    arrival = 0.08
    for k in range(count):
        if k:
            interval = (0.50, 0.75) if regime == "spaced" or k % 5 == 0 else (0.040, 0.125)
            arrival += rng.uniform(*interval)
        label = rng.choices(["gangue", "coal", "debris"], [0.53, 0.32, 0.15])[0]
        truth.append(Object(f"o{k:04d}", label, arrival, rng.uniform(-0.22, 0.22)))
        observed_classes.append(rng.choice([c for c in ("gangue", "coal", "debris") if c != label])
                                if rng.random() < 0.04 else label)
        sizes.append((rng.uniform(0.085, 0.18), rng.uniform(0.065, 0.15)))
    frames = []
    finish = arrival + 0.75 / cfg.belt_m_s + 0.08
    for f in range(ceil(finish * 25) + 1):
        t = f / 25
        dets = []
        for k, obj in enumerate(truth):
            x = (t - obj.zero_s) * cfg.belt_m_s
            if not 0 <= x <= 0.75 or rng.random() < 0.16:
                continue
            label = observed_classes[k]
            s = rng.uniform(0.56, 0.95)
            xx, yy = x + rng.gauss(0, 0.010), obj.y + rng.gauss(0, 0.008)
            w,h = sizes[k]
            dets.append((label, s, xx, yy, w, h))
            if rng.random() < 0.18:
                dets.append((label, s-0.07, xx+0.009, yy+0.004, w, h))
        if rng.random() < 0.025:
            dets.append(("gangue", 0.64, rng.uniform(0, 0.75), rng.uniform(-0.22,0.22),0.10,0.08))
        rng.shuffle(dets)
        boxes = tuple(Box(f"d{n}", *vals) for n,vals in enumerate(dets))
        frames.append(Frame(f, t, t + rng.uniform(0.035, 0.065), boxes))
    return frames, truth, cfg

"""Jointly attainable distinct geometric credits on one forward reference trajectory."""
from bisect import bisect_left, bisect_right
from dataclasses import dataclass
from fractions import Fraction
import hashlib
import heapq
from itertools import count
import json
from math import inf, isfinite

from .ambiguity import distinct_credit_matching
from .coverage import EPS, _order_upper
from .encoder import decimal_value

DEFAULT_NODE_LIMIT = 512
POSITION_FIELDS = ("time_s", "support", "position_m", "position_units")
CREDIT_FIELDS = ("reservation_number", "track_id", "object_id", "passage_s", "contact_s",
                 "object_x_m", "gate_low_m", "gate_high_m")
CONFLICT_FIELDS = ("conflict_number", "reservation_number", "object_id")
SEGMENT_FIELDS = ("start_s", "end_s", "distance_m", "average_speed_m_s", "allowed_distance_m", "margin_m")


@dataclass
class JointAudit:
    summary: dict
    positions: list
    credits: list
    conflicts: list
    segments: list | None = None


def node_limit(value):
    if type(value) is not int or value < 0:
        raise ValueError("joint node limit must be a nonnegative integer")
    return value


def _units(value, scale):
    if scale is None:
        return decimal_value(value)
    if not isfinite(value):
        return value
    n, d = value.as_integer_ratio()
    return n * (scale // d)


def _metres(units, scale):
    try:
        return float(units) if scale is None else float(Fraction(units, scale))
    except OverflowError:
        return None  # The exact coordinate remains available in position_units.


def _gate(d, cfg):
    return max(cfg.window_in_m, d.x_m-cfg.match_x_m), min(cfg.window_out_m, d.x_m+cfg.match_x_m)


def _fingerprint(decisions, objects, cfg, encoder):
    # Only inputs defining this post-replay geometric problem enter the digest.
    inputs = [list(zip(encoder.times, encoder.positions)), encoder.max_gap_s,
              [cfg.window_in_m, cfg.window_out_m, cfg.match_x_m, cfg.match_y_m, sorted(cfg.target_labels)],
              [(obj.id, obj.label, obj.zero_s, obj.y) for obj in objects],
              [(d.track_id, float(d.contact_s), float(d.x_m), float(d.y_m)) for d in decisions]]
    if encoder.speed_limit is not None:
        inputs.append(encoder.limit_metadata())
    return hashlib.sha256(json.dumps(inputs, ensure_ascii=False, allow_nan=False,
                                    separators=(",", ":")).encode("utf-8")).hexdigest()


class _Network:
    """Difference constraints. Fixed query positions share one origin vertex and an offset."""
    def __init__(self, bounds, before_first, speed_offsets=None):
        self.locations = []
        self.base = []
        self.seed = [0]
        for lo, hi in bounds:
            if lo == hi:
                self.locations.append((0, lo))
                continue
            vertex = len(self.seed)
            self.locations.append((vertex, 0))
            self.seed.append(before_first if lo == -inf else lo)
            if hi != inf:
                self.base.append((0, vertex, hi, None))
            if lo != -inf:
                self.base.append((vertex, 0, -lo, None))
        for i in range(1,len(bounds)):
            entry = self.edge(i, i-1, 0, None)
            if entry is not None:
                self.base.append(entry)
            if speed_offsets is not None:
                allowed = speed_offsets[i]-speed_offsets[i-1]
                limit_edge = self.edge(i-1, i, allowed, None)
                if limit_edge is not None:
                    self.base.append(limit_edge)
        if any(self.seed[v] > self.seed[u]+w for u,v,w,_ in self.base):
            raise ValueError("encoder support does not admit a common forward trajectory")

    def edge(self, i, j, distance, owner):
        """Return p[j] <= p[i] + distance after substituting fixed coordinates."""
        u, off_i = self.locations[i]
        v, off_j = self.locations[j]
        w = distance + off_i - off_j
        if u == v and w >= 0:
            return None
        return u, v, w, owner

    def positions(self, p):
        return [p[v]-p[0]+offset for v,offset in self.locations]

    def solve(self, credit_edges):
        """Produce one feasible trajectory or all credited pairs on a negative cycle."""
        edges = self.base + credit_edges
        potentials = self.seed.copy()
        pred = [None]*len(potentials)
        for _ in range(len(potentials)):
            changed = None
            for edge in edges:
                u,v,w,_owner = edge
                candidate = potentials[u]+w
                if potentials[v] > candidate:
                    potentials[v] = candidate
                    pred[v] = edge
                    changed = v
            if changed is None:
                return self.positions(potentials), ()
        vertex = changed
        for _ in potentials:
            vertex = pred[vertex][0]
        start = vertex
        owners = set()
        cycle_weight = 0
        while True:
            vertex, _, weight, owner = pred[vertex]
            cycle_weight += weight
            if owner is not None:
                owners.add(owner)
            if vertex == start:
                break
        if not owners or cycle_weight >= 0:
            raise RuntimeError("invalid geometric conflict certificate")
        return None, tuple(sorted(owners))


class _Problem:
    def __init__(self, decisions, truth, cfg, encoder):
        if truth is None or encoder is None:
            raise ValueError("joint geometry requires truth.csv and an independent encoder.csv")
        self.encoder = encoder
        self.decisions = tuple(decisions)
        objects = sorted(truth, key=lambda o:o.id)
        self.objects = {o.id:o for o in objects}
        if len(self.objects) != len(objects):
            raise ValueError("reference ids must be unique")
        self.times = sorted({d.contact_s for d in self.decisions} | {o.zero_s for o in objects})
        self.index = {t:i for i,t in enumerate(self.times)}
        self.support = [encoder.model_band(t) for t in self.times]
        self.gates = [_gate(d,cfg) for d in self.decisions]
        self.scale = None
        self.speed_offsets = None
        if encoder.speed_limit is None:
            values = [EPS,encoder.positions[0]]
            values.extend(x for band in self.support for x in (band.lower,band.upper) if isfinite(x))
            values.extend(x for gate in self.gates for x in gate)
            self.scale = max(v.as_integer_ratio()[1] for v in values)
        else:
            self.speed_offsets = [encoder.speed_limit*decimal_value(t) for t in self.times]
        bounds = [(_units(b.lower,self.scale),_units(b.upper,self.scale)) for b in self.support]
        self.network = _Network(bounds, _units(encoder.positions[0], self.scale), self.speed_offsets)
        self.inputs = _fingerprint(self.decisions,objects,cfg,encoder)
        self.target_count = sum(o.label in cfg.target_labels for o in objects)
        self.edges = {}
        self.targets = {}
        self.confirmed = set()
        self.order_groups = []
        self._collect(cfg,objects,bounds)

    def _collect(self,cfg,objects,bounds):
        by_y = sorted(objects,key=lambda o:(o.y,o.id))
        ys = [obj.y for obj in by_y]
        guard = _units(EPS,self.scale)
        for ordinal,(d,(lo,hi)) in enumerate(zip(self.decisions,self.gates),1):
            end = self.index[d.contact_s]
            end_lo,end_hi = bounds[end]
            low, high = _units(lo,self.scale)-guard, _units(hi,self.scale)+guard
            eligible, all_time, options = [], [], []
            left = bisect_left(ys,d.y_m-cfg.match_y_m-EPS)
            right = bisect_right(ys,d.y_m+cfg.match_y_m+EPS)
            for obj in by_y[left:right]:
                if obj.zero_s > d.contact_s or low > high:
                    continue
                begin = self.index[obj.zero_s]
                a,b = bounds[begin]
                if begin == end:
                    xmin = xmax = 0
                else:
                    xmin = 0 if end_lo == -inf or b == inf else max(0, end_lo-b)
                    xmax = inf if end_hi == inf or a == -inf else end_hi-a
                if self.speed_offsets is not None:
                    xmax = min(xmax, self.speed_offsets[end]-self.speed_offsets[begin])
                if xmax < low or xmin > high:
                    continue
                eligible.append(obj.id)
                if xmin >= low and xmax <= high:
                    all_time.append(obj.id)
                if obj.label not in cfg.target_labels:
                    continue
                pair = ordinal,obj.id
                self.edges[pair] = (begin,end,low,high)
                self.targets.setdefault(ordinal,[]).append(obj.id)
                gate_left = -inf if a == -inf else a+low
                gate_right = inf if b == inf else b+high
                options.append((max(end_lo,gate_left),min(end_hi,gate_right)))
            if len(eligible) == 1 and all_time and self.objects[eligible[0]].label in cfg.target_labels:
                self.confirmed.add(eligible[0])
            self.order_groups.append((d.contact_s,options))
        for ids in self.targets.values():
            ids.sort()

    def solve(self, match):
        edges = []
        for i, oid in sorted(match.items()):
            a,b,lo,hi = self.edges[i,oid]
            for u,v,d in ((a,b,hi),(b,a,-lo)):
                edge = self.network.edge(u,v,d,(i,oid))
                if edge is not None:
                    edges.append(edge)
        return self.network.solve(edges)

    def credit_positions(self, positions):
        graph = {}
        for (i,oid),(a,b,lo,hi) in self.edges.items():
            if lo <= positions[b]-positions[a] <= hi:
                graph.setdefault(i,[]).append(oid)
        return distinct_credit_matching({i:sorted(ids) for i,ids in graph.items()})

    def export(self, positions, match, conflict_list, stats):
        knots = [dict(time_s=t,support=band.support,position_m=_metres(value,self.scale),
                      position_units=str(value)) for t,band,value in zip(self.times,self.support,positions)]
        if self.scale is None:
            for knot, value in zip(knots, positions):
                knot["position_units"] = str(value.numerator)
                knot["position_denominator"] = str(value.denominator)
        credits = []
        for i,oid in sorted(match.items()):
            d = self.decisions[i-1]
            obj = self.objects[oid]
            a,b,_,_ = self.edges[i,oid]
            lo,hi = self.gates[i-1]
            credits.append(dict(reservation_number=i,track_id=d.track_id,object_id=oid,
                                passage_s=obj.zero_s,contact_s=d.contact_s,
                                object_x_m=_metres(positions[b]-positions[a],self.scale),
                                gate_low_m=lo,gate_high_m=hi))
        conflicts = [dict(conflict_number=j,reservation_number=i,object_id=oid)
                     for j,group in enumerate(conflict_list,1) for i,oid in group]
        segments = None
        if self.speed_offsets is not None:
            measured = {t: decimal_value(x) for t,x in zip(self.encoder.times, self.encoder.positions)}
            timeline = sorted((measured | dict(zip(self.times, positions))).items())
            segments = []
            for (start,a),(end,b) in zip(timeline,timeline[1:]):
                duration = decimal_value(end)-decimal_value(start)
                distance = b-a
                allowed = self.encoder.speed_limit*duration
                segments.append(dict(start_s=start, end_s=end, distance_m=_metres(distance,None),
                                     average_speed_m_s=_metres(distance/duration,None),
                                     allowed_distance_m=_metres(allowed,None), margin_m=_metres(allowed-distance,None)))
        return JointAudit(stats, knots, credits, conflicts, segments)


def audit_joint(decisions, truth, cfg, encoder, *, max_nodes=DEFAULT_NODE_LIMIT):
    """Bound the maximum distinct credit on a single admissible reference completion."""
    limit = node_limit(max_nodes)
    problem = _Problem(decisions,truth,cfg,encoder)
    best_path = problem.network.positions(problem.network.seed)
    best = problem.credit_positions(best_path)
    root_match = distinct_credit_matching(problem.targets)
    relaxed = _order_upper(problem.order_groups,len(root_match))
    if len(best)>relaxed:
        raise RuntimeError("a feasible witness exceeds the reference bounds")
    serial = count()
    root = frozenset()
    frontier = [(-relaxed,next(serial),root)]
    visited = {root}
    conflicts = {}
    examined = 0
    while frontier and -frontier[0][0] > len(best) and examined < limit:
        neg_bound, _, banned = heapq.heappop(frontier)
        examined += 1
        if banned:
            graph = {i:[oid for oid in ids if (i,oid) not in banned]
                     for i,ids in problem.targets.items()}
            match = distinct_credit_matching(graph)
        else:
            match = root_match
        upper = min(-neg_bound,len(match))
        if upper <= len(best):
            continue
        path,conflict = problem.solve(match)
        if path is not None:
            # The matching already fits this path. Reconsider all root candidates for the witness.
            candidate = problem.credit_positions(path)
            if len(candidate)>len(best):
                best_path,best = path,candidate
            continue
        conflicts.setdefault(conflict,None)
        # A feasible assignment must omit at least one selected pair in this cycle.
        for pair in conflict:
            child = banned | {pair}
            if child not in visited:
                visited.add(child)
                heapq.heappush(frontier,(-upper,next(serial),child))
    maximum_upper = max(len(best),-frontier[0][0]) if frontier else len(best)
    if not len(problem.confirmed)<=len(best)<=maximum_upper<=relaxed:
        raise RuntimeError("inconsistent joint reference bounds")
    stats = dict(scope="maximum_distinct_target_credits_on_one_forward_completion",
                 status="maximum_proved" if maximum_upper==len(best) else "budget_limited",
                 reference_targets=problem.target_count,reservations=len(problem.decisions),
                 individually_confirmed_targets=len(problem.confirmed),
                 witnessed_targets=len(best),maximum_upper=maximum_upper,
                 relaxed_upper=relaxed,matching_upper=len(root_match),node_limit=limit,
                 nodes_examined=examined,distinct_conflicts=len(conflicts),
                 input_sha256=problem.inputs)
    if problem.scale is None:
        stats.update(coordinate_encoding="per_row_rational_metres", **encoder.limit_metadata())
    else:
        stats["coordinate_denominator"] = str(problem.scale)
    return problem.export(best_path,best,conflicts,stats)

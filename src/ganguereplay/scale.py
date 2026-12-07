"""Reconcile a closed batch when identified pieces share one additive scale correction."""
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from fractions import Fraction

from .balance import BalanceAudit, METRICS, OutletWeighing, _Cell
from .massbounds import _Bounds, _Piece, _count, _piece_routes, _witness_row


def _kg(x):
    if isinstance(x, Fraction):
        return x
    try:
        d = Decimal(str(x))
    except (ValueError, InvalidOperation) as err:
        raise ValueError("scale quantities must be finite decimal kg") from err
    if not d.is_finite():
        raise ValueError("scale quantities must be finite decimal kg")
    return Fraction(d)


def _band(values, name):
    if not isinstance(values, (list, tuple)) or len(values) != 2:
        raise ValueError(f"{name} needs a closed pair of kg values")
    low, high = map(_kg, values)
    if low > high:
        raise ValueError(f"{name} endpoints are reversed")
    return low, high


def _name(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("scale identifiers and sources must be nonempty strings")
    return value


@dataclass(frozen=True)
class ScaleCheck:
    check_id: str
    indicated_kg: object
    reference_kg: tuple

    def __post_init__(self):
        _name(self.check_id)
        indicated = _kg(self.indicated_kg)
        reference = _band(self.reference_kg, "reference_kg")
        if indicated <= 0 or reference[0] <= 0:
            raise ValueError("reference and indicated check masses must be positive")
        object.__setattr__(self, "indicated_kg", indicated)
        object.__setattr__(self, "reference_kg", reference)


@dataclass(frozen=True)
class ScaleOffset:
    """True mass = indication + one common correction + a bounded per-reading residual."""
    run_id: str
    scale_id: str
    source: str
    object_ids: tuple
    correction_kg: tuple
    repeatability_kg: object = 0
    checks: tuple = ()
    indications_kg: object = ()

    def __post_init__(self):
        for value in (self.run_id, self.scale_id, self.source):
            _name(value)
        if not isinstance(self.object_ids, (list, tuple)) or not self.object_ids:
            raise ValueError("object_ids must list at least one weighed piece")
        ids = tuple(sorted(_name(i) for i in self.object_ids))
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate scale object ID")
        if not isinstance(self.checks, (list, tuple)) or any(not isinstance(c, ScaleCheck) for c in self.checks):
            raise ValueError("checks must be a sequence of ScaleCheck records")
        checks = tuple(sorted(self.checks, key=lambda c:c.check_id))
        if len(checks) != len({c.check_id for c in checks}):
            raise ValueError("duplicate scale check ID")
        source = self.indications_kg
        if not isinstance(source,(dict,list,tuple)):
            raise ValueError("indications_kg must map scale IDs to positive decimal readings")
        entries = source.items() if isinstance(source,dict) else source
        readings = {}
        for oid, value in entries:
            if oid not in ids or oid in readings:
                raise ValueError("indications_kg contains an unknown or duplicate piece")
            readings[oid] = _kg(value)
            if readings[oid] <= 0:
                raise ValueError("upstream scale indications must be positive")
        object.__setattr__(self,"indications_kg",tuple(sorted(readings.items())))
        radius = _kg(self.repeatability_kg)
        if radius < 0:
            raise ValueError("repeatability_kg must be nonnegative")
        for key, value in (("object_ids", ids), ("checks", checks), ("repeatability_kg", radius),
                           ("correction_kg", _band(self.correction_kg,"correction_kg"))):
            object.__setattr__(self, key, value)


def _strings(pair):
    return [str(x) for x in pair]


def _union(intervals):
    joined = []
    for low, high in sorted(intervals):
        if joined and low <= joined[-1][1]:
            joined[-1][1] = max(high, joined[-1][1])
        else:
            joined.append([low, high])
    return list(map(_strings, joined))


class _Readings:
    """Piece intervals as functions of the common correction, on their shared domain."""
    def __init__(self, truth, scale):
        self.scale = scale
        self.tagged = set(scale.object_ids)
        cohort = {o.id:o for o in truth}
        if not self.tagged <= cohort.keys():
            raise ValueError("scale_offset contains an object outside the passage cohort")
        overrides = dict(scale.indications_kg)
        self.indications = {i:overrides.get(i,cohort[i].exact_mass_kg) for i in self.tagged}
        if not truth or any(o.run_id != scale.run_id for o in truth):
            raise ValueError("scale_offset belongs to another run")
        low, high = scale.correction_kg
        radius = scale.repeatability_kg
        self.constraints = [("declared_scale",scale.scale_id,low,high)]
        for c in scale.checks:
            left = c.reference_kg[0] - c.indicated_kg - radius
            right = c.reference_kg[1] - c.indicated_kg + radius
            self.constraints.append(("reference_check",c.check_id,left,right))
            low, high = max(low,left), min(high,right)
        self.checked = (low, high) if low <= high else None
        knots = set()
        self.missing = set()
        for o in sorted(truth,key=lambda o:o.id):
            if o.id not in self.tagged:
                if o.mass_interval_kg is None:
                    self.missing.add(o.id)
                continue
            indicated = self.indications[o.id]
            if indicated is None:
                self.missing.add(o.id)
            elif o.mass_low_kg is not None:
                left, right = o.mass_interval_kg
                self.constraints.append(("absolute_piece_mass",o.id,left-indicated-radius,right-indicated+radius))
                low = max(low, left-indicated-radius)
                high = min(high, right-indicated+radius)
                # Where either affine edge first hits an absolute piece limit.
                knots.update((left-indicated+radius, right-indicated-radius))
        self.domain = (low, high) if low <= high else None
        self.knots = sorted({low, high} | {b for b in knots if low < b < high}) if self.domain else []
        if self.domain:
            for oid in self.tagged:
                band = self.at(cohort[oid], low)
                if band is not None and band[0] <= 0:
                    raise ValueError("effective piece masses must be positive; supply absolute bounds or a narrower correction")

    def constraint_report(self):
        return [dict(kind=k,id=i,correction_kg=_strings((lo,hi))) for k,i,lo,hi in self.constraints]

    def conflict(self):
        if self.domain is not None:
            return None
        left = max(self.constraints,key=lambda c:c[2])
        right = min(self.constraints,key=lambda c:c[3])
        return dict(lower_from=dict(kind=left[0],id=left[1],kg=str(left[2])),
                    upper_from=dict(kind=right[0],id=right[1],kg=str(right[3])),
                    gap_kg=str(left[2]-right[3]))

    def at(self, obj, correction):
        if obj.id not in self.tagged:
            return obj.mass_interval_kg
        if self.indications[obj.id] is None:
            return None
        nominal = self.indications[obj.id] + correction
        low, high = nominal-self.scale.repeatability_kg, nominal+self.scale.repeatability_kg
        if obj.mass_low_kg is not None:
            a,b = obj.mass_interval_kg
            low, high = max(low,a), min(high,b)
        return low, high

    def annotate(self, rows, cohort):
        for row in rows:
            oid = row["object_id"]
            tagged = oid in self.tagged
            band = None
            if self.domain and oid not in self.missing:
                band = self.at(cohort[oid],self.domain[0])[0], self.at(cohort[oid],self.domain[1])[1]
            elif not tagged:
                band = cohort[oid].mass_interval_kg
            indication = self.indications.get(oid)
            row.update(indicated_mass_kg=str(indication) if indication is not None else None,
                       scale_id=self.scale.scale_id if tagged else None,
                       effective_low_kg=str(band[0]) if band else None,
                       effective_high_kg=str(band[1]) if band else None)

    def event_class(self, rows, cohort):
        if not any(r["object_id"] in self.tagged for r in rows):
            return None
        available = sum(r["object_id"] not in self.missing for r in rows)
        base = dict(status="inconsistent_offset" if not self.domain else "incomplete", weighed_objects=available,
                    total_kg=None, reject_kg=None, product_kg=None, unresolved_kg=None,
                    reject_fraction=dict(lower=None,upper=None,point=None))
        if not self.domain or available != len(rows):
            return base
        fractions, masses = [], {}
        for b in self.knots:
            sums = {outlet:[0,0] for outlet in ("reject","product","unresolved")}
            for row in rows:
                status = row["outlet_status"]
                entry = sums[status if status in ("reject","product") else "unresolved"]
                lo, hi = self.at(cohort[row["object_id"]], b)
                entry[0] += lo
                entry[1] += hi
            r,p,u = (sums[k] for k in ("reject","product","unresolved"))
            fractions.append((r[0]/(r[0]+p[1]+u[1]), (r[1]+u[1])/(r[1]+u[1]+p[0])))
            sums["total"] = (r[0]+p[0]+u[0], r[1]+p[1]+u[1])
            for k, (lo,hi) in sums.items():
                old = masses.get(k,(lo,hi))
                masses[k] = min(old[0],lo), max(old[1],hi)
        lo,hi=min(x[0] for x in fractions),max(x[1] for x in fractions)
        base.update(status="bounded",reject_fraction_exact=dict(lower=str(lo),upper=str(hi)),
                    reject_fraction=dict(lower=float(lo),upper=float(hi),point=float(lo) if lo==hi else None))
        base.update({k+"_kg_bounds":_strings(pair) for k,pair in masses.items()})
        return base


def _add(a,b):
    return tuple(x+y for x,y in zip(a,b))


def _at(a, b, t):
    if t == 0:
        return a
    if t == 1:
        return b
    return tuple(x+(y-x)*t for x,y in zip(a,b))


def _clip(interval, first, last, limit):
    """Restrict t in an existing interval so first+(last-first)*t <= limit."""
    lo,hi = interval
    if first == last:
        return interval if first <= limit else (1,0)
    crossing = Fraction(limit-first,last-first)
    return (lo,min(hi,crossing)) if last > first else (max(lo,crossing),hi)


def _cut_segment(r0, r1, p0, p1, limits):
    """Find the admissible correction segment and all changes of active corners."""
    lo,hi = 0,1
    switches = set()
    for left, right, (floor,ceiling) in zip((r0,p0),(r1,p1),limits):
        a,b = left[0]+left[2],right[0]+right[2]
        lo,hi = _clip((lo,hi),a,b,ceiling)
        a,b = left[1]+left[3],right[1]+right[3]
        lo,hi = _clip((lo,hi),-a,-b,-floor)
        if lo > hi:
            return ()
        for i,j in ((0,3),(1,2)):
            a,b = left[i]+left[j],right[i]+right[j]
            if a != b:
                switches.update(Fraction(k-a,b-a) for k in (floor,ceiling))
    return sorted({lo,hi} | {t for t in switches if lo < t < hi})


class _Projection:
    def __init__(self, total, knots, counts, limits, with_ranges):
        self.total, self.knots = total, knots
        self.counts, self.limits = counts, limits
        self.paths = {}
        self.undefined = set()
        self.corrections = []
        self.ranges = {m:[] for m in METRICS[2:]} if with_ranges else None

    def add(self, rejected, cell):
        # The four curves per knot are lower/upper target and lower/upper other.
        product = tuple(t-r for t,r in zip(self.total,rejected))
        route_ranges, locations = {}, set()
        indexes = range(len(self.knots))
        segments = zip(indexes,indexes[1:]) if len(indexes)>1 else ((0,0),)
        for first,last in segments:
            beg,end = 4*first,4*last
            r0,r1 = rejected[beg:beg+4],rejected[end:end+4]
            p0,p1 = product[beg:beg+4],product[end:end+4]
            for t in _cut_segment(r0,r1,p0,p1,self.limits):
                b = self.knots[first]+(self.knots[last]-self.knots[first])*t
                if b in locations:
                    continue
                locations.add(b)
                r,p = _at(r0,r1,t),_at(p0,p1,t)
                local = _Bounds(_add(r,p),self.counts,*self.limits)
                if not local.observe(r,cell):
                    raise ArithmeticError("internal scale projection inconsistency")
                self.undefined.update(local.undefined)
                for key, path in local.paths.items():
                    metric, side = key
                    value = path[-1]
                    old = self.paths.get(key)
                    if old is None or (value > old[-1] if side else value < old[-1]):
                        self.paths[key] = (b,*path)
                    if self.ranges is not None and metric in self.ranges:
                        lo,hi = route_ranges.get(metric,(value,value))
                        route_ranges[metric] = min(lo,value),max(hi,value)
        if not locations:
            return False
        if self.ranges is not None:
            # The per-route joint domain is convex in (correction, piece masses).
            self.corrections.append((min(locations),max(locations)))
            for key,band in route_ranges.items():
                self.ranges[key].append(band)
        return True

    def report(self):
        return {name:dict(lower=str(self.paths[name,0][-1]) if (name,0) in self.paths else None,
                          upper=str(self.paths[name,1][-1]) if (name,1) in self.paths else None,
                          undefined_possible=name in self.undefined) for name in METRICS}

    def witnesses(self, pieces, readings, cohort):
        rows = []
        for key, (b,*path) in sorted(self.paths.items()):
            resolved = []
            for x in pieces:
                lo,hi = readings.at(cohort[x.oid],b)
                resolved.append(_Piece(x.oid,x.target,x.status,lo,hi,x.bit))
            row = _witness_row(*key,*path,resolved,1)
            row["correction_kg"] = str(b)
            rows.append(row)
        return rows


def reconcile_scale(truth, records, ticket, budget, scale):
    if not isinstance(scale,ScaleOffset):
        raise ValueError("scale_offset must be a ScaleOffset")
    if type(budget) is not int or budget < 0:
        raise ValueError("balance budget must be a nonnegative integer")
    if ticket is not None and (not isinstance(ticket,OutletWeighing) or ticket.run_id != scale.run_id):
        raise ValueError("outlet weighing must belong to the scale run")
    cohort = {o.id:o for o in truth}
    readings = _Readings(truth,scale)
    readings.annotate(records,cohort)
    net = {k:getattr(ticket,k) for k in ("reject_kg","product_kg") if ticket and getattr(ticket,k) is not None}
    report = dict(run_id=scale.run_id, source=ticket.source if ticket else None, unit="kg",
                  mass_model="shared_additive_correction", scale_id=scale.scale_id, scale_source=scale.source,
                  scale_object_ids=list(scale.object_ids), correction_sign="true = indicated + correction + residual",
                  prior_correction_kg=_strings(scale.correction_kg), repeatability_kg=str(scale.repeatability_kg),
                  check_ids=[c.check_id for c in scale.checks], checked_correction_kg=_strings(readings.checked) if readings.checked else None,
                  correction_constraints=readings.constraint_report(), input_conflict=readings.conflict(),
                  input_correction_kg=_strings(readings.domain) if readings.domain else None,
                  net_intervals_kg={k:_strings(v) for k,v in net.items()}, cohort_objects=len(records),
                  missing_weight_ids=sorted(readings.missing), budget=budget, peak_states=0, transitions=0,
                  feasible_assignments=None, feasible_correction_ranges_kg=None,
                  event_only_bounds=None, bounds=None, attainable_mass_ranges=None)
    audit = BalanceAudit(report,[],[])
    class_mass = {flag:readings.event_class([r for r in records if r["is_target"]==flag],cohort) for flag in (True,False)}
    if readings.domain is None:
        report.update(status="infeasible",reason="no_common_input_correction",feasible_assignments=0,
                      feasible_correction_ranges_kg=[])
        return audit,class_mass
    if readings.missing:
        report["status"] = "incomplete_masses"
        return audit,class_mass

    zeros = (0,)*(4*len(readings.knots))
    total = fixed = zeros
    counts, fixed_counts = [0,0],[0,0]
    pieces, free = [],[]
    for row in sorted(records,key=lambda r:r["object_id"]):
        oid, target, status = row["object_id"],row["is_target"],row["outlet_status"]
        bit = 0 if status in ("reject","product") else 1 << len(free)
        series = []
        for b in readings.knots:
            lo,hi = readings.at(cohort[oid],b)
            series.extend((lo,hi,0,0) if target else (0,0,lo,hi))
        curve = tuple(series)
        x = _Piece(oid,target,status,readings.at(cohort[oid],readings.knots[0])[0],
                   readings.at(cohort[oid],readings.knots[-1])[1],bit)
        pieces.append(x)
        cls = 0 if target else 1
        counts[cls] += 1
        total = _add(total,curve)
        if bit:
            free.append((x,curve))
        elif status == "reject":
            fixed = _add(fixed,curve)
            fixed_counts[cls] += 1
    report["incoming_kg_bounds"] = _strings((total[0]+total[2],total[-3]+total[-1]))
    whole = (0,total[-3]+total[-1])
    limits = tuple(net.get(key,whole) for key in ("reject_kg","product_kg"))
    event = _Projection(total,readings.knots,counts,(whole,whole),False)
    for take_target,take_other in ((False,False),(True,False),(False,True),(True,True)):
        rejected, numbers, mask = fixed,list(fixed_counts),0
        for x,curve in free:
            if (take_target if x.target else take_other):
                rejected = _add(rejected,curve)
                numbers[0 if x.target else 1] += 1
                mask |= x.bit
        event.add(rejected,_Cell.single(numbers,mask))
    report["event_only_bounds"] = event.report()
    all_bits = (1 << len(free))-1
    if not ticket:
        report.update(status="feasible",feasible_assignments=_count(1 << len(free)),bounds=event.report(),
                      feasible_correction_ranges_kg=[_strings(readings.domain)])
        audit.routes = _piece_routes(pieces,all_bits,0)
        audit.witnesses = event.witnesses(pieces,readings,cohort)
        return audit,class_mass

    # Positive masses give inexpensive outer feasibility checks on a partial routing.
    rem_low = sum(c[0]+c[2] for _,c in free)
    rem_high = sum(c[-3]+c[-1] for _,c in free)
    def viable(key):
        r_low,r_high = key[0]+key[2],key[-3]+key[-1]
        return (r_low <= limits[0][1] and r_high+rem_high >= limits[0][0] and
                whole[1]-r_high >= limits[1][0] and total[0]+total[2]-r_low-rem_low <= limits[1][1])
    states = {fixed:_Cell.single(fixed_counts)} if viable(fixed) else {}
    report["peak_states"] = len(states)
    for x,curve in free:
        if not states:
            break
        rem_low -= curve[0]+curve[2]
        rem_high -= curve[-3]+curve[-1]
        layer = {}
        for key, cell in states.items():
            for reject in (False,True):
                if report["transitions"] == budget:
                    report["status"] = "budget_exhausted"
                    return audit,class_mass
                report["transitions"] += 1
                nxt = _add(key,curve) if reject else key
                if viable(nxt):
                    new = cell.add_reject((int(x.target),int(not x.target)),x.bit) if reject else cell
                    layer[nxt] = layer[nxt].merge(new) if nxt in layer else new
        states = layer
        report["peak_states"] = max(report["peak_states"],len(states))
    fitted = _Projection(total,readings.knots,counts,limits,True)
    ways, possible, forced = 0,0,all_bits
    for key,cell in states.items():
        if fitted.add(key,cell):
            ways += cell.ways
            possible |= cell.any_reject
            forced &= cell.all_reject
    if not ways:
        report.update(status="infeasible",reason="no_whole_object_assignment_with_common_correction",
                      feasible_assignments=0,feasible_correction_ranges_kg=[])
        return audit,class_mass
    report.update(status="feasible",feasible_assignments=_count(ways),bounds=fitted.report(),
                  feasible_correction_ranges_kg=_union(fitted.corrections),
                  attainable_mass_ranges={k:_union(v) for k,v in fitted.ranges.items()})
    audit.routes = _piece_routes(pieces,possible,forced)
    audit.witnesses = fitted.witnesses(pieces,readings,cohort)
    return audit,class_mass

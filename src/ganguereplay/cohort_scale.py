"""Paired closing decisions with one additive scale correction across enrolled batches."""
from collections import defaultdict
from dataclasses import dataclass, replace
from fractions import Fraction
from itertools import combinations, pairwise
import json
from math import inf

from .closing import closing_pieces, possible_classes
from .enrolled import _Margins, _batch_pair
from .files import write_csv
from .scale import ScaleCheck, ScaleOffset, _Readings

FORMAT = 'ganguereplay-review-audit-2'
TRACE_FIELDS = ('status', 'decision', 'reachable_decisions', 'deadline_s', 'start_elapsed_s',
                'terminal_elapsed_s', 'terminal_node', 'next_expected_id', 'matched_steps',
                'recorded_steps', 'recorded_active_s', 'recorded_active_by_cutoff_s',
                'matched_outlets_compared', 'matched_outlet_conflicts', 'plan_status',
                'hash_pinned', 'plan_sha256')
BOUND_FIELDS = ('low_kg', 'high_kg', 'low_inclusive', 'high_inclusive', 'sample_kg')


@dataclass(frozen=True)
class _ReadingItem:
    id: str
    run_id: str
    mass_interval_kg: tuple | None
    exact_mass_kg = None  # The scale indication is supplied separately.

    @property
    def mass_low_kg(self):
        return self.mass_interval_kg[0] if self.mass_interval_kg else None


def _fields(value, required, optional=()):
    if not isinstance(value, dict) or set(required) - value.keys() or value.keys() - set(required) - set(optional):
        raise ValueError('invalid closing scale fields, expected ' + ', '.join(required))


def _instrument(spec, pieces):
    _fields(spec, ('session_id', 'scale_id', 'source', 'correction_kg', 'readings'),
            ('repeatability_kg', 'checks'))
    if not isinstance(spec['readings'], list) or not spec['readings']:
        raise ValueError('closing scale requires a nonempty list of readings')
    raw_checks = spec.get('checks', [])
    if not isinstance(raw_checks, list):
        raise ValueError('closing scale checks must be a list')
    for check in raw_checks:
        _fields(check, ('check_id', 'indicated_kg', 'reference_kg'))
    checks = tuple(ScaleCheck(**entry) for entry in raw_checks)
    items = {}
    indications = {}
    for row in spec['readings']:
        _fields(row, ('run_id', 'object_id', 'indicated_kg'))
        rid, oid = row['run_id'], row['object_id']
        if not isinstance(rid, str) or not isinstance(oid, str) or rid not in pieces or oid not in pieces[rid]:
            raise ValueError('closing scale reading refers to a piece outside the enrolled roster')
        key = (rid, oid)
        if key in items:
            raise ValueError(f'duplicate scale reading for {rid}/{oid}')
        token = json.dumps(key, ensure_ascii=False, separators=(',', ':'))
        items[key] = _ReadingItem(token, spec['session_id'], pieces[rid][oid].mass)
        indications[token] = row['indicated_kg']
    scale = ScaleOffset(spec['session_id'], spec['scale_id'], spec['source'], tuple(indications),
                        spec['correction_kg'], spec.get('repeatability_kg', 0), checks, indications)
    return _Readings(list(items.values()), scale), items


@dataclass(frozen=True)
class _Region:
    low: Fraction
    high: Fraction
    low_inclusive: bool
    high_inclusive: bool

    @property
    def sample(self):
        return (self.low + self.high) / 2

    def fields(self):
        return dict(low_kg=str(self.low), high_kg=str(self.high), low_inclusive=self.low_inclusive,
                    high_inclusive=self.high_inclusive, sample_kg=str(self.sample))

def _atoms(cuts):
    points = sorted(set(cuts))
    for i, x in enumerate(points):
        if i:
            yield _Region(points[i - 1], x, False, False)
        yield _Region(x, x, True, True)


def _append(regions, region, value):
    if regions and regions[-1][1] == value:
        first = regions[-1][0]
        regions[-1] = (_Region(first.low, region.high, first.low_inclusive, region.high_inclusive), value)
    else:
        regions.append((region, value))


class _Batch:
    def __init__(self, pieces, limit, readings, tagged):
        self.pieces = pieces
        self.limit = limit
        self.readings = readings
        self.tagged = tagged

    def at(self, correction):
        """At a fixed correction all remaining per-piece uncertainties are independent."""
        return [replace(piece, mass=self.readings.at(self.tagged[oid], correction))
                if oid in self.tagged else piece for oid, piece in self.pieces.items()]

    def bounds(self, correction):
        return possible_classes(self.at(correction), self.limit)

    def relaxed(self):
        low, high = self.readings.domain
        corners = [replace(a, mass=(a.mass[0], b.mass[1])) if a.object_id in self.tagged else a
                   for a, b in zip(self.at(low), self.at(high), strict=True)]
        return possible_classes(corners, self.limit)[0]

    def profile(self):
        low, high = self.readings.domain
        cuts = {low, high}
        # With optional outlets only, any feasible positive-mass singleton (or an empty
        # product) is enough to test the two threshold directions at every correction.
        if any(p.outlet == 'product' for p in self.pieces.values()):
            radius = self.readings.scale.repeatability_kg
            for item in self.tagged.values():
                if item.mass_interval_kg:
                    a, b = item.mass_interval_kg
                    m = self.readings.indications[item.id]
                    cuts.update(x for x in (a - m + radius, b - m - radius) if low < x < high)
            # With one mandatory product, extrema sum per-item extrema. Positive
            # masses fix the preferred role and optional outlet in each direction.
            # The two envelopes are affine between adjacent clipping points.
            edges = [(x, self.bounds(x)[1:]) for x in sorted(cuts)]
            for (a, left), (b, right) in pairwise(edges):
                for u, v in zip(left, right, strict=True):
                    x, y = u[0], v[0]
                    if x != inf and y != inf and ((x < 0 < y) or (y < 0 < x)):
                        cuts.add(a - x * (b - a) / (y - x))
        regions = []
        for atom in _atoms(cuts):
            _append(regions, atom, tuple(self.bounds(atom.sample)[0]))
        return regions


def _values(bounds):
    return range(bounds['difference_min'], bounds['difference_max'] + 1, bounds['difference_stride'] or 1)


def _comparisons(profiles, relaxed, replays, policies):
    cuts = {x for p in profiles.values() for region, _ in p for x in (region.low, region.high)}
    events = defaultdict(list)
    for rid, profile in profiles.items():
        for region, signature in profile:
            events[region.low, region.low_inclusive].append((rid, signature))
    summaries, rows = [], []
    for left, right in combinations(policies, 2):
        independent_items, independent_batches = _Margins(), _Margins()
        contributions = {}
        for rid, profile in profiles.items():
            signatures = {v for _, v in profile}
            union = tuple(sorted({c for signature in signatures for c in signature}))
            loose = tuple(relaxed[rid])
            for signature in signatures | {union, loose}:
                comp = _batch_pair(replays[rid, left], replays[rid, right], signature)
                contributions[rid, signature] = comp['differences']
            independent_items = independent_items.add(contributions[rid, loose])
            independent_batches = independent_batches.add(contributions[rid, union])
        current = {}
        totals = _Margins()
        regions = []
        for atom in _atoms(cuts):
            for rid, signature in events.get((atom.low, atom.low_inclusive), ()):
                new = contributions[rid, signature]
                if current.get(rid) != new:
                    if rid in current:
                        totals = totals.add(current[rid], -1)
                    totals = totals.add(new)
                    current[rid] = new
            _append(regions, atom, totals.describe())
        support = set()
        witnesses = {}
        for region, totals_at_offset in regions:
            support.update(_values(totals_at_offset))
            for endpoint in ('difference_min', 'difference_max'):
                witnesses.setdefault(totals_at_offset[endpoint], str(region.sample))
            rows.append(dict(left=left, right=right, **region.fields(), **totals_at_offset))
        values = sorted(support)
        n = len(profiles)
        orderings = [k for k, yes in [('left_better', values[0] < 0), ('tie', 0 in support),
                                      ('right_better', values[-1] > 0)] if yes]
        summaries.append(dict(left=left, right=right, enrolled=n, attainable_differences=values,
                              attainable_count=len(values), difference_min=values[0], difference_max=values[-1],
                              difference_rates=[str(Fraction(v, n)) for v in values], tie_possible=0 in support,
                              orderings=orderings, min_witness_kg=witnesses[values[0]],
                              max_witness_kg=witnesses[values[-1]],
                              independent_piece_differences=list(_values(independent_items.describe())),
                              independent_batch_differences=list(_values(independent_batches.describe()))))
    return summaries, rows


def instrument_report(readings, items):
    scale = readings.scale
    domain = readings.domain
    constraints = []
    for kind, identity, low, high in readings.constraints:
        rid, oid = json.loads(identity) if kind == 'absolute_piece_mass' else (None, None)
        constraints.append(dict(kind=kind, id=identity, run_id=rid, object_id=oid,
                                low_kg=str(low), high_kg=str(high)))
    result = dict(status='feasible' if domain else 'inconsistent_correction', session_id=scale.run_id,
                  scale_id=scale.scale_id, source=scale.source, correction_sign='true = indicated + correction + residual',
                  repeatability_kg=str(scale.repeatability_kg), prior_kg=list(map(str, scale.correction_kg)),
                  admissible_kg=list(map(str, domain)) if domain else None, conflict=readings.conflict(),
                  constraints=constraints, readings=[], batch_regions=[], pair_regions=[], pairs=[])
    for (rid, oid), item in sorted(items.items()):
        low = readings.at(item, domain[0])[0] if domain else None
        high = readings.at(item, domain[1])[1] if domain else None
        result['readings'].append(dict(run_id=rid, object_id=oid, indicated_kg=str(readings.indications[item.id]),
                                       marginal_low_kg=str(low) if low is not None else None,
                                       marginal_high_kg=str(high) if high is not None else None))
    if not domain:
        for side in ('lower_from', 'upper_from'):
            cause = result['conflict'][side]
            if cause['kind'] == 'absolute_piece_mass':
                cause['run_id'], cause['object_id'] = json.loads(cause['id'])
    return result


def scale_comparison(spec, batches, policies, roster, final, replays):
    pieces = {rid: {p.object_id: p for p in closing_pieces(roster[rid], final[rid], b['targets'])}
              for rid, b in batches.items()}
    readings, items = _instrument(spec, pieces)
    result = instrument_report(readings, items)
    if not readings.domain:
        return result
    by_batch = {rid: {} for rid in batches}
    for (rid, oid), item in items.items():
        by_batch[rid][oid] = item
    profiles, relaxed = {}, {}
    for rid, b in batches.items():
        model = _Batch(pieces[rid], b['limit'], readings, by_batch[rid])
        profiles[rid] = model.profile()
        relaxed[rid] = model.relaxed()
        for region, classes in profiles[rid]:
            _, minus_low, high = model.bounds(region.sample)
            result['batch_regions'].append(dict(run_id=rid, limit=str(b['limit']), **region.fields(),
                outcomes=list(classes), sample_surplus_min_kg=str(-minus_low[0]) if minus_low else None,
                sample_min_attained=minus_low[1] if minus_low else None,
                sample_surplus_max_kg=str(high[0]) if high else None,
                sample_max_attained=high[1] if high else None))
    result['pairs'], result['pair_regions'] = _comparisons(profiles, relaxed, replays, policies)
    return result


def save_scale_tables(folder, result):
    tables = {
        'scale_constraints': ('constraints', ('kind','id','run_id','object_id','low_kg','high_kg')),
        'scale_readings': ('readings', ('run_id','object_id','indicated_kg','marginal_low_kg','marginal_high_kg')),
        'scale_batch_regions': ('batch_regions', ('run_id','limit',*BOUND_FIELDS,'outcomes','sample_surplus_min_kg',
                                                 'sample_min_attained','sample_surplus_max_kg','sample_max_attained')),
        'scale_pair_regions': ('pair_regions', ('left','right',*BOUND_FIELDS,'difference_min','difference_max',
                                               'difference_stride','attainable_count','tie_possible','orderings')),
        'scale_comparisons': ('pairs', ('left','right','enrolled','attainable_differences','attainable_count',
                                      'difference_min','difference_max','difference_rates','tie_possible','orderings',
                                      'min_witness_kg','max_witness_kg','independent_piece_differences',
                                      'independent_batch_differences'))
    }
    for name, (key, fields) in tables.items():
        rows = ({k: json.dumps(v, ensure_ascii=False) if isinstance(v, list) else v for k, v in row.items()}
                for row in result[key])
        write_csv(folder / (name + '.csv'), fields, rows)

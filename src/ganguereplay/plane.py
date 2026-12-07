"""Validate a fixed camera's pixel-to-plane map against surveyed landmarks."""
from dataclasses import dataclass
from math import copysign, dist, fsum, hypot, isfinite, sqrt

from .model import number

POINT_FIELDS = ("point_id", "role", "u_px", "v_px", "x_m", "y_m")
RESIDUAL_FIELDS = POINT_FIELDS + ("used_in_fit", "in_support", "mapped_x_m", "mapped_y_m",
                                  "dx_m", "dy_m", "error_m", "within_limit")
SCHEMA = "ganguereplay.planar-calibration/1"


@dataclass(frozen=True)
class Landmark:
    point_id: str
    role: str
    pixel: tuple
    plane: tuple


def landmarks(rows):
    points = []
    for row in rows:
        if not isinstance(row["point_id"], str) or not isinstance(row["role"], str):
            raise ValueError("landmark IDs and roles must be strings")
        key = row["point_id"].strip()
        role = row["role"].strip()
        if not key or role not in ("fit", "check"):
            raise ValueError("each landmark requires a point_id and role fit or check")
        values = [number(row[k], k) for k in POINT_FIELDS[2:]]
        points.append(Landmark(key, role, tuple(values[:2]), tuple(values[2:])))
    for attr in ("point_id", "pixel", "plane"):
        if len({getattr(p, attr) for p in points}) != len(points):
            raise ValueError(f"duplicate landmark {attr}; fit and check must be distinct observations")
    return sorted(points, key=lambda p: p.point_id)


def _cross(a, b, p):
    return (b[0]-a[0])*(p[1]-a[1]) - (b[1]-a[1])*(p[0]-a[0])


def hull(points):
    """Counterclockwise convex hull without repeated or collinear edge vertices."""
    points = sorted(set(points))
    def half(vertices):
        chain = []
        for p in vertices:
            while len(chain) >= 2 and _cross(chain[-2], chain[-1], p) <= 0:
                chain.pop()
            chain.append(p)
        return chain
    ring = half(points)[:-1] + half(reversed(points))[:-1]
    if len(ring) < 3:
        raise ValueError("landmarks must span a plane")
    dx = points[-1][0] - points[0][0]
    ys = [v for u, v in ring]
    scale = max(dx, max(ys)-min(ys))
    area2 = fsum(_cross(ring[0], a, b) for a, b in zip(ring[1:], ring[2:]))
    if area2 <= 1e-10 * scale * scale:
        raise ValueError("landmarks are too close to collinear")
    return ring


def inside(ring, point):
    # A length tolerance scaled to the spatial extent, independent of the origin.
    extent = max(max(p[k] for p in ring)-min(p[k] for p in ring) for k in (0, 1))
    return all(_cross(a, b, point) >= -1e-10 * extent * dist(a, b)
               for a, b in zip(ring, ring[1:] + ring[:1]))


def _normalize(points):
    n = len(points)
    center = tuple(fsum(p[j] for p in points)/n for j in (0, 1))
    spread = sqrt(fsum(dist(p, center)**2 for p in points)/n)
    if not spread:
        raise ValueError("landmarks coincide")
    scale = sqrt(2)/spread
    xy = [((p[0]-center[0])*scale, (p[1]-center[1])*scale) for p in points]
    return xy, center, scale


def _least_squares(a, b):
    """Column-pivoted Householder QR of the small, normalized 2n-by-8 system."""
    m, n = len(a), len(a[0])
    order = list(range(n))
    initial = max(hypot(*(row[j] for row in a)) for j in order)
    for k in range(n):
        pivot = max(range(k, n), key=lambda j: hypot(*(a[i][j] for i in range(k, m))))
        for row in a:
            row[k], row[pivot] = row[pivot], row[k]
        order[k], order[pivot] = order[pivot], order[k]
        v = [a[i][k] for i in range(k, m)]
        size = hypot(*v)
        if size <= 1e-10 * initial:
            raise ValueError("landmarks do not constrain a stable projective map")
        v[0] += copysign(size, v[0])
        norm = hypot(*v)
        v = [x/norm for x in v]
        for j in range(k, n):
            gain = 2*fsum(s*a[i][j] for i, s in enumerate(v, k))
            for i, s in enumerate(v, k):
                a[i][j] -= gain*s
        gain = 2*fsum(s*b[i] for i, s in enumerate(v, k))
        for i, s in enumerate(v, k):
            b[i] -= gain*s
    x = [0.0]*n
    for i in reversed(range(n)):
        x[i] = (b[i]-fsum(a[i][j]*x[j] for j in range(i+1,n)))/a[i][i]
    return [x[order.index(j)] for j in range(n)]


def _mult(a, b):
    return [[fsum(x*y for x,y in zip(row,col)) for col in zip(*b)] for row in a]


def fit_matrix(points):
    """Normalized algebraic least squares with unit denominator at the pixel centroid."""
    if len(points) < 4:
        raise ValueError("at least four fit landmarks are required")
    source, (u0,v0), s = _normalize([p.pixel for p in points])
    target, (x0,y0), t = _normalize([p.plane for p in points])
    a, b = [], []
    for (u,v),(x,y) in zip(source,target):
        a.extend(([u,v,1,0,0,0,-u*x,-v*x], [0,0,0,u,v,1,-u*y,-v*y]))
        b.extend((x,y))
    h = _least_squares(a,b) + [1.0]
    normalized = [h[0:3], h[3:6], h[6:9]]
    denorm = [[1/t,0,x0],[0,1/t,y0],[0,0,1]]
    transform = [[s,0,-u0*s],[0,s,-v0*s],[0,0,1]]
    return _mult(_mult(denorm, normalized), transform)


def validate_matrix(matrix):
    if not isinstance(matrix, (list, tuple)) or len(matrix) != 3 or any(
            not isinstance(row,(list,tuple)) or len(row)!=3 for row in matrix):
        raise ValueError("pixel_to_belt must be a 3 by 3 matrix")
    h = [[number(z, "homography") for z in row] for row in matrix]
    scale = max(abs(z) for row in h for z in row)
    if not scale:
        raise ValueError("zero homography")
    (a,b,c),(d,e,f),(g,i,j) = [[z/scale for z in row] for row in h]
    terms = [a*e*j,b*f*g,c*d*i,-c*e*g,-b*d*j,-a*f*i]
    if abs(fsum(terms)) <= 1e-12*fsum(abs(v) for v in terms):
        raise ValueError("singular or ill-conditioned homography")
    return h


def denominator(matrix, point):
    u,v = point
    g,i,j = matrix[2]
    den = g*u+i*v+j
    if abs(den) <= 1e-12*(abs(g*u)+abs(i*v)+abs(j)):
        raise ValueError("projective horizon at landmark or box")
    return den


def project(matrix, point):
    u,v = point
    z = denominator(matrix, point)
    xy = tuple((a*u+b*v+c)/z for a,b,c in matrix[:2])
    if not all(map(isfinite, xy)):
        raise ValueError("nonfinite planar projection")
    return xy


def _geometry(points):
    ring = hull([p.pixel for p in points])
    hull([p.plane for p in points])
    return ring


def _candidate(anchors):
    ring = _geometry(anchors)
    h = validate_matrix(fit_matrix(anchors))
    require_one_side(h, ring)
    return h


def require_one_side(matrix, ring):
    z = [denominator(matrix,p) for p in ring]
    if min(z) < 0 < max(z):
        raise ValueError("projective horizon crosses the supported region")


def _within(error, limit):
    return error <= limit + max(1e-12, 1e-10*limit)


def _choose(anchors, limit, allow_one):
    try:
        matrix = _candidate(anchors)
    except ValueError:
        if not allow_one:
            raise
        matrix = None
    if matrix is not None:
        if not allow_one or all(_within(dist(project(matrix,p.pixel),p.plane),limit) for p in anchors):
            return matrix, anchors, None
    options = []
    for i, omitted in enumerate(anchors):
        kept = anchors[:i]+anchors[i+1:]
        try:
            h = _candidate(kept)
            valid = all(_within(dist(project(h,p.pixel),p.plane),limit) for p in kept)
            discrepant = not _within(dist(project(h,omitted.pixel),omitted.plane),limit)
        except ValueError:
            continue
        if valid and discrepant:
            options.append((h,kept))
    if len(options) == 1:
        matrix, kept = options[0]
        return matrix, kept, None
    if matrix is None:
        raise ValueError("no unique stable map fits the retained landmarks")
    reason = "ambiguous_anchor_exclusion" if options else "no_single_anchor_explains_errors"
    return matrix, anchors, reason


def inspect_plane(rows, max_error_m, *, candidate=None, allow_one_outlier=False):
    """Return the matrix, residual ledger and fitness decision. Checks never enter the fit."""
    limit = number(max_error_m, "max_error_m")
    if limit <= 0:
        raise ValueError("max_error_m must be positive")
    points = landmarks(rows)
    anchors = [p for p in points if p.role == "fit"]
    checks = [p for p in points if p.role == "check"]
    if len(anchors)<4 or len(checks)<3:
        raise ValueError("supply at least four fit and three independent check landmarks")
    if allow_one_outlier and (candidate is not None or len(anchors)<6):
        raise ValueError("one-outlier fitting requires at least six fit landmarks and no supplied matrix")
    ring = _geometry(anchors)
    _geometry(checks)
    fit_issue = None
    if candidate is None:
        matrix, kept, fit_issue = _choose(anchors, limit, allow_one_outlier)
        ring = _geometry(kept)
    else:
        matrix, kept = validate_matrix(candidate), anchors
    require_one_side(matrix, ring)
    retained = {p.point_id for p in kept}
    residuals = []
    for p in points:
        supported = inside(ring,p.pixel)
        try:
            x,y = project(matrix,p.pixel)
            dx,dy = x-p.plane[0], y-p.plane[1]
            e = hypot(dx,dy)
        except ValueError:
            x=y=dx=dy=e=None
        residuals.append(dict(zip(POINT_FIELDS, (p.point_id,p.role,*p.pixel,*p.plane)),
                              used_in_fit=candidate is None and p.point_id in retained,
                              in_support=supported, mapped_x_m=x,mapped_y_m=y,dx_m=dx,dy_m=dy,error_m=e,
                              within_limit=e is not None and _within(e,limit)))
    ar = [r for r in residuals if r["point_id"] in retained]
    cr = [r for r in residuals if r["role"]=="check"]
    reasons = [fit_issue] if fit_issue else []
    if any(not r['within_limit'] for r in ar): reasons.append("anchor_error")
    if any(not r['in_support'] for r in cr): reasons.append("check_outside_support")
    if any(not r['within_limit'] for r in cr): reasons.append("check_error")
    errors = [r['error_m'] for r in cr if r['error_m'] is not None]
    summary = dict(schema=SCHEMA, accepted=not reasons, reasons=reasons,
                   method="supplied_matrix" if candidate is not None else "normalized_planar_least_squares",
                   max_error_m=limit, fit_count=len(anchors), retained_anchor_count=len(kept),
                   excluded_anchor_ids=sorted(p.point_id for p in anchors if p.point_id not in retained),
                   check_count=len(cr), checks_within_limit=sum(r['within_limit'] for r in cr),
                   checks_in_support=sum(r['in_support'] for r in cr),
                   check_rmse_m=sqrt(fsum(e*e for e in errors)/len(cr)) if len(errors)==len(cr) else None,
                   check_max_m=max(errors) if len(errors)==len(cr) else None)
    return matrix, ring, residuals, summary

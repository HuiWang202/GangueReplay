"""Exact independent vertex checks for shared scale corrections (standard library)."""
import argparse
import csv
import json
from dataclasses import dataclass, replace
from decimal import Decimal
from fractions import Fraction as F
from itertools import combinations, product
from pathlib import Path
from random import Random
from statistics import median

from ganguereplay import Config, Object, OutletEvent, OutletWeighing, ScaleCheck, ScaleOffset, assess_outlets
from ganguereplay.files import load_reference, load_outlet_events, load_outlet_weighing, load_scale_offset, new_output, write_csv, write_json

EX = Path(__file__).resolve().parent
NAMES = ("target_reject_count_fraction","non_target_reject_count_fraction","target_reject_mass_fraction",
         "non_target_reject_mass_fraction","reject_target_mass_share","product_target_mass_share")


@dataclass(frozen=True)
class Reading:
    indicated: int
    target: bool
    tagged: bool
    absolute: tuple | None
    route: int | None


def kg(value):
    return str(Decimal(int(value)) / 1000)


def inputs(pieces, prior, radius, checks, bins):
    truth = [Object(str(i),"gangue" if p.target else "coal",0,0,run_id="test",mass_kg=kg(p.indicated),
                    mass_low_kg=kg(p.absolute[0]) if p.absolute else None,
                    mass_high_kg=kg(p.absolute[1]) if p.absolute else None) for i,p in enumerate(pieces)]
    events = [OutletEvent("test",str(i),str(i),1,"reject" if p.route else "product") for i,p in enumerate(pieces) if p.route is not None]
    scale = ScaleOffset("test","A","synthetic metrology",tuple(str(i) for i,p in enumerate(pieces) if p.tagged),
                        tuple(map(kg,prior)),kg(radius),
                        tuple(ScaleCheck(str(i),kg(v),tuple(map(kg,z))) for i,(v,z) in enumerate(checks)))
    ticket = OutletWeighing("test","synthetic bin readouts",*(tuple(map(kg,b)) if b else None for b in bins)) if any(bins) else None
    return truth,events,scale,ticket


def values(pieces, route, masses):
    def quantity(indexes):
        return sum(masses[i] for i in indexes)
    target = [i for i,p in enumerate(pieces) if p.target]
    other = [i for i,p in enumerate(pieces) if not p.target]
    rt = [i for i in target if route[i]]
    ro = [i for i in other if route[i]]
    pt = [i for i in target if not route[i]]
    po = [i for i in other if not route[i]]
    pairs=((len(rt),len(target)),(len(ro),len(other)),(quantity(rt),quantity(target)),(quantity(ro),quantity(other)),
           (quantity(rt),quantity(rt+ro)),(quantity(pt),quantity(pt+po)))
    return [F(n,d) if d else None for n,d in pairs]


def determinant(a):
    if len(a)==1:
        return a[0][0]
    if len(a)==2:
        return a[0][0]*a[1][1]-a[0][1]*a[1][0]
    p,q,r=a
    return p[0]*(q[1]*r[2]-q[2]*r[1])-p[1]*(q[0]*r[2]-q[2]*r[0])+p[2]*(q[0]*r[1]-q[1]*r[0])


def vertices(constraints, dim):
    """Intersect every full-rank selection of boundary planes, then check every inequality."""
    unique={}
    for a,v in constraints:
        if not any(a):
            if v<0:
                return set()
        else:
            unique[a]=min(unique.get(a,v),v)
    found=set()
    for selected in combinations(unique.items(),dim):
        rows,h=zip(*selected)
        det=determinant(rows)
        if not det:
            continue
        numbers=[]
        for i in range(dim):
            substituted=[(*r[:i],v,*r[i+1:]) for r,v in selected]
            numbers.append(determinant(substituted))
        if det<0:
            numbers=[-x for x in numbers]; det=-det
        if all(sum(x*y for x,y in zip(r,numbers))<=bound*det for r,bound in unique.items()):
            found.add(tuple(F(x,det) for x in numbers))
    return found


def polytope(pieces, prior, radius, checks, bins, route):
    # Coordinates are b and at most two individual true masses. Other masses are
    # constant or exact affine functions of b. All working units are grams.
    variable=[i for i,p in enumerate(pieces) if not (p.absolute and p.absolute[0]==p.absolute[1]) and
              ((p.tagged and radius) or (not p.tagged and p.absolute and p.absolute[0]!=p.absolute[1]))]
    dim=1+len(variable)
    assert dim<=3
    zero=(0,)*(dim+1);bias=(0,1)+(0,)*(dim-1)
    constraints=[]
    def restrict(expression, interval):
        c,*a=expression
        constraints.extend(((tuple(a),interval[1]-c),(tuple(-x for x in a),c-interval[0])))
    restrict(bias,prior)
    for indicated,(lo,hi) in checks:
        restrict(bias,(lo-indicated-radius,hi-indicated+radius))
    expressions=[]
    for i,p in enumerate(pieces):
        x=list(zero)
        if i in variable:
            x[2+variable.index(i)]=1
        else:
            x[0]=p.indicated
            if p.tagged and not radius:
                x[1]=1
        if p.absolute:
            restrict(x,p.absolute)
        if p.tagged:
            diff=tuple(a-b for a,b in zip(x,bias))
            restrict(diff,(p.indicated-radius,p.indicated+radius))
        expressions.append(x)
    for tag,interval in zip((1,0),bins):
        if interval:
            select=[e for e,z in zip(expressions,route) if z==tag]
            restrict(tuple(map(sum,zip(*select))) if select else zero,interval)
    vs=vertices(constraints,dim)
    return [(v[0],[e[0]+sum(a*x for a,x in zip(e[1:],v)) for e in expressions]) for v in vs]


def equal_union(got,spans):
    actual=[tuple(map(F,p)) for p in got]
    assert all(lo<=hi for lo,hi in actual) and all(x[1]<y[0] for x,y in zip(actual,actual[1:]))
    points=sorted({q for pair in actual+spans for q in pair})
    for q in points+[(a+b)/2 for a,b in zip(points,points[1:])]:
        assert any(a<=q<=b for a,b in spans)==any(a<=q<=b for a,b in actual)


def compare(pieces,prior,radius,checks,bins):
    truth,events,scale,ticket=inputs(pieces,prior,radius,checks,bins)
    audit=assess_outlets(truth,events,Config(),weighing=ticket,scale_offset=scale).balance
    s=audit.summary
    routes={}
    examined=vertex_count=0
    spans={k:[] for k in NAMES}
    undefined=set()
    corrections=[]
    for route in product(*[(p.route,) if p.route is not None else (0,1) for p in pieces]):
        examined+=1
        points=polytope(pieces,prior,radius,checks,bins,route)
        if not points:
            continue
        vertex_count+=len(points)
        bs=[b/1000 for b,m in points]
        corrections.append((min(bs),max(bs)))
        routes[route]=points
        columns=list(zip(*(values(pieces,route,ms) for b,ms in points)))
        for name,vs in zip(NAMES,columns):
            if None in vs:
                undefined.add(name)
            defined=[v for v in vs if v is not None]
            if defined:
                spans[name].append((min(defined),max(defined)))
    assert s["feasible_assignments"]==len(routes)
    assert s["status"]==("feasible" if routes else "infeasible")
    equal_union(s["feasible_correction_ranges_kg"],corrections)
    if not routes:
        assert not audit.routes and not audit.witnesses and s["bounds"] is None
    else:
        for name in NAMES:
            vs=spans[name]
            assert s["bounds"][name]==dict(lower=str(min(x[0] for x in vs)) if vs else None,
                upper=str(max(x[1] for x in vs)) if vs else None,undefined_possible=name in undefined)
            if ticket and name in NAMES[2:]:
                equal_union(s["attainable_mass_ranges"][name],vs)
        if not ticket:
            assert s["attainable_mass_ranges"] is None
        for r in audit.routes:
            i=int(r["object_id"])
            assert set(r["allowed_outlets"].split(","))=={"reject" if z[i] else "product" for z in routes}
        assert len(audit.witnesses)==2*sum(bool(spans[k]) for k in NAMES)
        for row in audit.witnesses:
            b=1000*F(row["correction_kg"])
            assert prior[0]<=b<=prior[1] and all(lo-radius<=ind+b<=hi+radius for ind,(lo,hi) in checks)
            route=tuple(int(str(i) in row["rejected_ids"]) for i in range(len(pieces)))
            assert route in routes and len(row["rejected_ids"])==sum(route)
            m=[1000*F(row["object_masses_kg"][str(i)]) for i in range(len(pieces))]
            assert len(row["object_masses_kg"])==len(m)
            for p,v in zip(pieces,m):
                if p.tagged:
                    assert abs(v-p.indicated-b)<=radius
                if p.absolute:
                    assert p.absolute[0]<=v<=p.absolute[1]
                if not p.tagged and not p.absolute:
                    assert v==p.indicated
            for label,band,field in zip((1,0),bins,("reject_kg","product_kg")):
                total=sum(w for w,z in zip(m,route) if z==label)
                assert total==1000*F(row[field]) and (band is None or band[0]<=total<=band[1])
            actual=values(pieces,route,m)[NAMES.index(row["metric"])]
            assert actual==F(row["numerator"],row["denominator"])==F(s["bounds"][row["metric"]][row["endpoint"]])
    return dict(candidates=examined,feasible_routes=len(routes),vertices=vertex_count,
                witnesses=len(audit.witnesses),correction_components=len(s["feasible_correction_ranges_kg"]),
                mass_components=sum(map(len,(s["attainable_mass_ranges"] or {}).values())))


def scans():
    output=[]
    for scenario in ("scale_shared","scale_conflict"):
        f=EX/scenario
        truth,events,ticket,base=load_reference(f),load_outlet_events(f),load_outlet_weighing(f),load_scale_offset(f)
        for radius in range(31):
            scale=replace(base,repeatability_kg=kg(radius))
            s=assess_outlets(truth,events,Config(),weighing=ticket,scale_offset=scale).balance.summary
            wanted=(1+int(radius>=20)) if scenario=="scale_shared" else (2 if radius>=10 else 0)
            assert s["feasible_assignments"]==wanted
            output.append(dict(case=scenario,repeatability_g=radius,routes=wanted,
                corrections_kg=json.dumps(s["feasible_correction_ranges_kg"]),
                product_shares=json.dumps((s["attainable_mass_ranges"] or {}).get("product_target_mass_share",[]))))
    return output


def standards():
    with (EX/"mass_check_standard/measurements.csv").open(newline="") as f:
        rows=list(csv.DictReader(f))
    assert len(rows)==217 and [int(r["source_line"]) for r in rows]==list(range(25,242))
    groups=[]
    for i in range(0,len(rows),7):
        block=rows[i:i+7]
        v=[Decimal(r["check_value"]) for r in block]
        groups.append(dict(block=i//7+1,first_year=block[0]["date_year"],last_year=block[-1]["date_year"],
                      minimum=str(min(v)),maximum=str(max(v)),minimum_half_range=str((max(v)-min(v))/2)))
    half=[Decimal(r["minimum_half_range"]) for r in groups]
    return groups,dict(records=len(rows),blocks=len(groups),block_size=7,constant_blocks=half.count(Decimal(0)),
                       median_minimum_half_range=str(median(half)),largest_minimum_half_range=str(max(half)),
                       units="as recorded for the check-standard difference in NIST MASS.DAT")


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument("output",type=Path);args=parser.parse_args()
    result=[]
    profiles=[(0,[],(None,None)),(0,[],((950,1080),None)),(10,[],(None,(1040,1160))),
              (10,[],((985,1040),(1050,1120))),(2,[(1000,(1030,1035))],((900,1200),None)),(15,[(1000,(992,1005))],((980,1085),(1000,1190)))]
    for case,states in enumerate(product((0,1,None),repeat=4)):
        for profile,(radius,checks,bins) in enumerate(profiles):
            pieces=[Reading(m,t,tag,band,z) for (m,t,tag,band),z in zip(
                    [(500,True,True,(483,512)),(525,False,True,(513,548)),(510,True,False,None),(575,False,False,None)],states)]
            result.append(dict(series="grid",case=case,profile=profile,**compare(pieces,(-20,20),radius,checks,bins)))
    rng=Random(81437)
    for case in range(160):
        n=rng.randint(1,6);radius=rng.choice((0,4,11,21))
        tagged=set(rng.sample(range(n),rng.randint(1,min(n,2) if radius else n)))
        free_mass=(2-len(tagged)) if radius else 2
        pieces=[]
        for i in range(n):
            nominal=rng.randrange(200,901,5);tag=i in tagged
            absolute=None
            if tag and rng.random()<.65 or (not tag and free_mass and rng.random()<.6):
                absolute=(nominal-rng.randrange(0,25),nominal+rng.randrange(1,27))
                if not tag:
                    free_mass-=1
            pieces.append(Reading(nominal,i%3!=0,tag,absolute,rng.choice((0,1,None,None))))
        planted=[p.route if p.route is not None else rng.randrange(2) for p in pieces]
        reject=sum(p.indicated for p,z in zip(pieces,planted) if z); prod=sum(p.indicated for p in pieces)-reject
        d=rng.choice((-8,0,3,15));e=rng.choice((-8,0,5));h=rng.choice((0,3,12,40))
        bands=[(max(0,x-h),max(0,x+h)) for x in (reject+d,prod+e)]
        bins=((None,None),(bands[0],None),(None,bands[1]),tuple(bands))[case%4]
        checks=[] if case%5 else [(1000,(1004,1006))]
        result.append(dict(series="mixed",case=case,profile=case%4,**compare(pieces,(-20,20),radius,checks,bins)))
    pieces=[Reading(700,True,False,None,1), Reading(900,False,False,None,0),
            Reading(1000,True,True,(980,1020),None), Reading(1020,False,True,(1000,1040),None)]
    for case,(width,radius,checked) in enumerate(product((0,2,5,10),(0,2,5,10),(False,True))):
        checks=[(1000,(979,982))] if checked else []
        result.append(dict(series="gap",case=case,profile=int(checked),
                           **compare(pieces,(-20,20),radius,checks,((1700,1700+width),None))))
    groups,lab=standards()
    with new_output(args.output) as output:
        for name,data in (("cases",result),("repeatability_scan",scans()),("standard_blocks",groups)):
            write_csv(output/(name+".csv"),tuple(data[0]),data)
        summary={}
        for name in ("grid","mixed","gap"):
            rows=[r for r in result if r["series"]==name]
            summary[name]=dict(cases=len(rows),feasible_cases=sum(r["feasible_routes"]>0 for r in rows),
                          **{k:sum(r[k] for r in rows) for k in ("candidates","feasible_routes","vertices","witnesses","correction_components","mass_components")})
        write_json(output/"summary.json",summary)
        write_json(output/"standard_summary.json",lab)
    print(args.output)


if __name__=="__main__":
    main()

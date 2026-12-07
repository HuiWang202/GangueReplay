"""Check interval-mass audits against route enumeration and continuous box vertices."""
import argparse
import csv
from decimal import Decimal, localcontext
from fractions import Fraction
from hashlib import sha256
from itertools import product
from pathlib import Path
from random import Random
from statistics import mean, stdev

from ganguereplay import Config, Object, OutletEvent, OutletWeighing, assess_outlets
from ganguereplay.files import load_outlet_events, load_reference, load_outlet_weighing, new_output, write_csv, write_json

EX = Path(__file__).resolve().parent
NAMES = ("target_reject_count_fraction","non_target_reject_count_fraction","target_reject_mass_fraction",
         "non_target_reject_mass_fraction","reject_target_mass_share","product_target_mass_share")


def kg(grams):
    return str(Decimal(grams)/1000)


def bin_vertices(ids, bounds, labels, limits):
    """Project vertices generated in individual gram coordinates to the two class totals."""
    if limits is None:
        limits = (0, sum(bounds[i][1] for i in ids))
    points = set()
    def put(masses):
        total=sum(masses)
        if limits[0] <= total <= limits[1]:
            target=sum(m for i,m in zip(ids,masses) if labels[i])
            points.add((target,total-target))
    for corner in product(*(tuple(set(bounds[i])) for i in ids)):
        put(corner)
        for j,i in enumerate(ids):
            subtotal=sum(corner)-corner[j]
            for edge in limits:
                inside=edge-subtotal
                if bounds[i][0] <= inside <= bounds[i][1]:
                    put(corner[:j]+(inside,)+corner[j+1:])
    return points


def fractions(counts, rejected_counts, r, p):
    a,b=r
    c,d=p
    pairs=((rejected_counts[0],counts[0]),(rejected_counts[1],counts[1]),(a,a+c),(b,b+d),(a,a+b),(c,c+d))
    return tuple(Fraction(x,y) if y else None for x,y in pairs)


def brute(bounds, labels, status, tickets):
    nr=len(labels)
    counts=(sum(labels),nr-sum(labels))
    routes=set()
    endpoints=[set() for _ in NAMES]
    vertices=0
    components={name: [] for name in NAMES[2:]}
    for proposal in product(*((0,1) if s is None else (s,) for s in status)):
        reject=tuple(i for i,v in enumerate(proposal) if v)
        accept=tuple(i for i,v in enumerate(proposal) if not v)
        targets=sum(labels[i] for i in reject)
        rv=bin_vertices(reject,bounds,labels,tickets[0]); pv=bin_vertices(accept,bounds,labels,tickets[1])
        if rv and pv:
            routes.add(proposal)
            by_route=[set() for _ in NAMES]
            for r,p in product(rv,pv):
                vertices+=1
                for col,local,val in zip(endpoints,by_route,fractions(counts,(targets,len(reject)-targets),r,p)):
                    col.add(val);local.add(val)
            for name,values in zip(NAMES[2:],by_route[2:]):
                if values-{None}:
                    present=values-{None}
                    components[name].append((min(present),max(present)))
    result={}
    for name,values in zip(NAMES,endpoints):
        present=values-{None}
        result[name]=dict(lower=str(min(present)) if present else None,
                          upper=str(max(present)) if present else None,undefined_possible=None in values)
    return routes,result,vertices,components


def compare(bounds, labels, status, tickets):
    ids=list(map(str,range(len(bounds))))
    pieces=[Object(i,("gangue" if flag else "coal"),0,0,run_id="bench",
                   mass_low_kg=kg(lo),mass_high_kg=kg(hi)) for i,flag,(lo,hi) in zip(ids,labels,bounds)]
    events=[OutletEvent("bench","e"+str(i),str(i),1,"reject" if val else "product")
            for i,val in enumerate(status) if val is not None]
    limits=[None if interval is None else list(map(kg,interval)) for interval in tickets]
    ticket=OutletWeighing("bench","synthetic",*limits) if any(limits) else None
    assessment=assess_outlets(pieces,events,Config(),weighing=ticket)
    audit=assessment.balance
    free_routes,free,_,_=brute(bounds,labels,status,(None,None))
    routes,vals,vertices,components=brute(bounds,labels,status,tickets)
    assert audit.summary["event_only_bounds"]==free
    assert audit.summary["feasible_assignments"]==len(routes)
    assert audit.summary["status"]==("feasible" if routes else "infeasible")
    for label,metric in (("target",NAMES[2]),("non_target",NAMES[3])):
        if assessment.summary[label]["cohort_objects"]:
            interval=assessment.summary[label]["mass"]["reject_fraction_exact"]
            assert interval=={key:free[metric][key] for key in ("lower","upper")}
    component_count=0
    if routes and ticket:
        for key,spans in components.items():
            got=[tuple(map(Fraction,pair)) for pair in audit.summary["attainable_mass_ranges"][key]]
            assert all(a<=b for a,b in got) and all(r[1]<s[0] for r,s in zip(got,got[1:]))
            # Endpoints and all open intervals between consecutive endpoints
            # determine a finite union of closed intervals uniquely.
            breaks=sorted({x for pair in list(spans)+got for x in pair})
            probes=breaks+[(a+b)/2 for a,b in zip(breaks,breaks[1:])]
            for q in probes:
                assert any(a<=q<=b for a,b in got)==any(a<=q<=b for a,b in spans)
            component_count+=len(got)
    else:
        assert audit.summary["attainable_mass_ranges"] is None
    if not routes:
        assert audit.summary["bounds"] is None and not audit.routes and not audit.witnesses
    else:
        assert audit.summary["bounds"]==vals
        expected={(n,side) for n in NAMES for side in ("lower","upper") if vals[n][side] is not None}
        found=set()
        for row in audit.witnesses:
            k,side=row["metric"],row["endpoint"]
            assert set(row["object_masses_kg"])==set(ids)
            masses=[1000*Fraction(row["object_masses_kg"][i]) for i in ids]
            assert all(lo<=v<=hi for (lo,hi),v in zip(bounds,masses))
            rejected=set(row["rejected_ids"])
            pattern=tuple(int(i in rejected) for i in ids)
            assert pattern in routes and len(row["rejected_ids"])==len(rejected)
            sums=[sum(m for m,l,x in zip(masses,labels,pattern) if (l,x)==pair)
                  for pair in ((True,1),(False,1),(True,0),(False,0))]
            assert sum(sums[:2])/1000==Fraction(row["reject_kg"]) and sum(sums[2:])/1000==Fraction(row["product_kg"])
            for mass,lim in zip((sum(sums[:2]),sum(sums[2:])),tickets):
                assert lim is None or lim[0]<=mass<=lim[1]
            counts=(sum(labels),len(labels)-sum(labels))
            tr=sum(l*x for l,x in zip(labels,pattern))
            value=fractions(counts,(tr,sum(pattern)-tr),sums[:2],sums[2:])[NAMES.index(k)]
            assert value==Fraction(row["numerator"],row["denominator"])==Fraction(vals[k][side])
            found.add((k,side))
        assert found==expected and len(found)==len(audit.witnesses)
        assert {r["object_id"] for r in audit.routes}==set(ids)
        for r in audit.routes:
            i=int(r["object_id"])
            assert set(r["allowed_outlets"].split(","))=={"reject" if candidate[i] else "product" for candidate in routes}
    return dict(routes_examined=len(free_routes),feasible_routes=len(routes),vertex_pairs=vertices,
                endpoint_witnesses=len(audit.witnesses), verified_components=component_count)


def standard_check():
    path=EX/"mass_check_standard/measurements.csv"
    with path.open(encoding="utf8",newline="") as stream:
        rows=list(csv.DictReader(stream))
    raw=[(Decimal(r["date_year"]),Decimal(r["check_value"])) for r in rows]
    train=[v for t,v in raw if t < 85]
    test=[v for t,v in raw if t >= 85]
    assert raw==sorted(raw,key=lambda x:x[0]) and len(train)==99 and len(test)==118
    with localcontext() as ctx:
        ctx.prec=45
        centre=mean(train);sigma=stdev(train)
        limits=[("historical_range",min(train),max(train)),("three_sample_sd",centre-3*sigma,centre+3*sigma)]
        summary={}
        for name,low,high in limits:
            summary[name]=dict(low=str(low),high=str(high),inside=sum(low<=v<=high for v in test),
                               below=sum(v<low for v in test),above=sum(v>high for v in test))
        return dict(reference="NIST balance 12, standard 41, design 41",training=len(train),held_out=len(test),
                    split="date_year < 85 versus >= 85",mean=str(centre),sample_sd=str(sigma),bands=summary,
                    canonical_csv_sha256=sha256(path.read_bytes()).hexdigest())


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument("output",type=Path);args=parser.parse_args()
    rows=[]
    profiles=[(None,None),((250,350),None),(None,(450,650)),((380,530),(170,580)),((405,405),(495,495))]
    base=[(100,150),(125,300),(80,200),(200,350)];labels=[True,False,True,False]
    for n,status in enumerate(product((0,1,None),repeat=4)):
        for j,limits in enumerate(profiles):
            rows.append(dict(series="four_objects",case=n,profile=j,**compare(base,labels,status,limits)))
    rng=Random(81239)
    for n in range(180):
        count=rng.randrange(1,7)
        lower=[rng.choice((75,90,120,200,250)) for _ in range(count)]
        bounds=[(a,a+rng.choice((0,10,25,70))) for a in lower]
        labels=[bool(rng.randrange(2)) for _ in bounds]
        actual=[rng.randint(a,b) for a,b in bounds]
        route=[rng.randrange(2) for _ in bounds]
        status=[v if rng.random()<.48 else None for v in route]
        rr=sum(a*x for a,x in zip(actual,route));pp=sum(actual)-rr
        delta=rng.choice((0,5,20))
        shift=rng.choice((0,0,0,17,60))
        r=(max(0,rr+shift-delta),rr+shift+delta);p=(max(0,pp-delta),pp+delta)
        limits=(r,None) if n%3==0 else ((None,p) if n%3==1 else (r,p))
        rows.append(dict(series="mixed",case=n,profile=n%3,**compare(bounds,labels,status,limits)))
    scan=[]
    truth=load_reference(EX/"mass_boundary");events=load_outlet_events(EX/"mass_boundary")
    ticket=load_outlet_weighing(EX/"mass_boundary")
    for radius in range(31):
        cohort=[]
        for o in truth:
            nom=Decimal(str(o.mass_kg));d=Decimal(radius)/1000
            opts=dict(mass_low_kg=str(nom-d),mass_high_kg=str(nom+d)) if o.id in ("C3","G4") else {}
            cohort.append(Object(o.id,o.label,o.zero_s,o.y,run_id=o.run_id,mass_kg=o.mass_kg,**opts))
        audit=assess_outlets(cohort,events,Config(),weighing=ticket).balance
        vals=audit.summary["bounds"]["product_target_mass_share"]
        components=audit.summary["attainable_mass_ranges"]["product_target_mass_share"]
        scan.append(dict(radius_g=radius,routes=audit.summary["feasible_assignments"],lower=vals["lower"],upper=vals["upper"],components=len(components)))
        assert all(a==b for a,b in components) and len(components)==(1 if radius<20 else 2)
        assert (scan[-1]["routes"],vals["lower"],vals["upper"])==((1,"100/167","100/167") if radius<20 else (2,"100/167","117/167"))
    summary={}
    for series in ("four_objects","mixed"):
        group=[r for r in rows if r["series"]==series]
        summary[series]=dict(cases=len(group),feasible_cases=sum(r["feasible_routes"]>0 for r in group),
                             **{k:sum(r[k] for r in group) for k in ("routes_examined","feasible_routes","vertex_pairs","endpoint_witnesses","verified_components")})
    with new_output(args.output) as d:
        write_csv(d/"cases.csv",tuple(rows[0]),rows)
        write_csv(d/"tolerance_scan.csv",tuple(scan[0]),scan)
        write_json(d/"summary.json",summary);write_json(d/"scale_check.json",standard_check())
    print(args.output)


if __name__=="__main__":
    main()

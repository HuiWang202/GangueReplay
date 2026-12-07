"""Compare closed-bin reconciliation to independent enumeration of whole-piece routes."""
import argparse

from fractions import Fraction
from itertools import product
from math import comb
from pathlib import Path
from random import Random

from ganguereplay import Config, Object, OutletEvent, OutletWeighing, assess_outlets
from ganguereplay.files import load_reference, new_output, write_csv, write_json


def values(cohort, rejected, target_labels):
    target = [o for o in cohort if o.label in target_labels]
    other = [o for o in cohort if o.label not in target_labels]
    def weight(objects):
        return sum((Fraction(str(o.mass_kg)) for o in objects), Fraction())
    tr = [o for o in target if o.id in rejected]
    nr = [o for o in other if o.id in rejected]
    tp = [o for o in target if o.id not in rejected]
    np = [o for o in other if o.id not in rejected]
    pairs = dict(target_reject_count_fraction=(len(tr),len(target)),
                 non_target_reject_count_fraction=(len(nr),len(other)),
                 target_reject_mass_fraction=(weight(tr),weight(target)),
                 non_target_reject_mass_fraction=(weight(nr),weight(other)),
                 reject_target_mass_share=(weight(tr),weight(tr + nr)),
                 product_target_mass_share=(weight(tp),weight(tp + np)))
    return (weight(tr + nr), weight(tp + np),
            {k: Fraction(a,b) if b else None for k,(a,b) in pairs.items()})


def interval(all_values, keys):
    result = {}
    for key in keys:
        column = [val[key] for val in all_values]
        present = [v for v in column if v is not None]
        result[key] = dict(lower=str(min(present)) if present else None,
                           upper=str(max(present)) if present else None,
                           undefined_possible=None in column)
    return result


def check(cohort, known, spec, cfg):
    unknown = [o.id for o in cohort if o.id not in known]
    observed = [OutletEvent(o.run_id, "e-"+o.id, o.id, o.zero_s+1, known[o.id]) for o in cohort if o.id in known]
    audit = assess_outlets(cohort, observed, cfg, weighing=spec).balance
    baseline, allowed = {}, {}
    for draw in product((False,True),repeat=len(unknown)):
        rejected = frozenset(i for i,x in known.items() if x=="reject") | frozenset(i for i,x in zip(unknown,draw) if x)
        reject, product_kg, ratios = values(cohort,rejected,cfg.target_labels)
        baseline[rejected] = ratios
        if all(lim is None or lim[0]<=weight<=lim[1]
               for weight,lim in ((reject,spec.reject_kg),(product_kg,spec.product_kg))):
            allowed[rejected] = (reject,product_kg,ratios)
    keys = next(iter(baseline.values())).keys()
    assert audit.summary["event_only_bounds"] == interval(baseline.values(),keys)
    assert audit.summary["feasible_assignments"] == len(allowed)
    assert (audit.summary["status"] == "feasible") == bool(allowed)
    resolved = tightened = endpoints = 0
    if not allowed:
        assert audit.summary["status"] == "infeasible" and audit.summary["bounds"] is None
        assert not audit.routes and not audit.witnesses
    else:
        bound = interval([v[2] for v in allowed.values()],keys)
        assert audit.summary["bounds"] == bound
        tightened = sum(bound[k] != audit.summary["event_only_bounds"][k] for k in keys)
        expected_keys = {(k,side) for k in keys for side in ("lower","upper") if bound[k][side] is not None}
        got = set()
        for row in audit.witnesses:
            k,side = row["metric"],row["endpoint"]
            ids = frozenset(row["rejected_ids"])
            assert ids in allowed
            a,b,v = allowed[ids]
            assert a == Fraction(row["reject_kg"]) and b == Fraction(row["product_kg"])
            assert v[k] == Fraction(row["numerator"],row["denominator"]) == Fraction(bound[k][side])
            got.add((k,side))
        assert len(got) == len(audit.witnesses) and got == expected_keys
        endpoints = len(got)
        assert {r["object_id"] for r in audit.routes} == {o.id for o in cohort}
        for row in audit.routes:
            oid = row["object_id"]
            possibilities = {"reject" if oid in assignment else "product" for assignment in allowed}
            assert set(row["allowed_outlets"].split(",")) == possibilities
            resolved += oid in unknown and len(possibilities)==1
    return dict(hidden=len(unknown), enumerated=len(baseline), feasible=len(allowed), inferred=resolved,
                tighter_metrics=tightened, verified_endpoint_witnesses=endpoints)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output",type=Path)
    args = parser.parse_args()
    cohort = load_reference(Path(__file__).resolve().parent/"outlet_trace")
    profiles = dict(reject_only=([8,8],None), product_only=(None,[12,12]),
                    two_tolerances=([6,10],[11,13]), incompatible_bins=([7,8],[9,10]),
                    alternative_split=([9,9],[11,11]), uninformative=([0,20],None))
    truth = {"G2","G3","G4","C1"}
    rows = []
    for flags in product((0,1),repeat=len(cohort)):
        known = {o.id:"reject" if o.id in truth else "product" for f,o in zip(flags,cohort) if not f}
        for name,(r,p) in profiles.items():
            ticket = OutletWeighing(cohort[0].run_id,name,r,p)
            rows.append(dict(series="seven_piece",case="".join(map(str,flags)),profile=name,
                             **check(cohort,known,ticket,Config())))
    rng = Random(11409)
    for i in range(192):
        n=rng.randrange(1,11)
        grams=[rng.choice((25,50,80,125,250,333,405,620)) for _ in range(n)]
        cohort=[Object(str(j),rng.choice(("coal","gangue","debris")),0,0,run_id="random",
                       mass_kg=g/1000) for j,g in enumerate(grams)]
        cfg=Config(target_labels=(("coal",) if i%2 else ("gangue","debris")))
        choice=[rng.randrange(2) for _ in cohort]
        known={o.id:"reject" if c else "product" for o,c in zip(cohort,choice) if rng.random()<.38}
        rejected=sum(g*c for g,c in zip(grams,choice))
        d=rng.choice((0,10,35,120))
        center=rejected+(rng.choice((-37,0,37)) if i%3 else 0)
        a,b=max(0,center-d),max(0,center+d)
        total=sum(grams)
        r=(a/1000,b/1000)
        p=(max(0,total-rejected-d)/1000,(total-rejected+d)/1000)
        profile=("reject","product","both")[i%3]
        ticket=OutletWeighing("random",profile,None if profile=="product" else r,None if profile=="reject" else p)
        rows.append(dict(series="mixed",case=str(i),profile=profile,**check(cohort,known,ticket,cfg)))
    stress=[Object(str(i),"gangue" if i<30 else "coal",0,0,run_id="equal",mass_kg=.125) for i in range(60)]
    audit=assess_outlets(stress,[],Config(),weighing=OutletWeighing("equal","synthetic",["3.75","3.75"])).balance
    assert audit.summary["feasible_assignments"]==comb(60,30)
    assert all(r["basis"]=="unresolved" for r in audit.routes)
    assert all(v==dict(lower="0",upper="1",undefined_possible=False) for v in audit.summary["bounds"].values())
    summary={}
    for title in ("seven_piece","mixed"):
        group=[row for row in rows if row["series"]==title]
        summary[title]=dict(cases=len(group),enumerated=sum(r["enumerated"] for r in group),
                            feasible_cases=sum(bool(r["feasible"]) for r in group),
                            infeasible_cases=sum(not r["feasible"] for r in group),
                            tighter_cases=sum(r["tighter_metrics"]>0 for r in group),
                            inferred_cases=sum(r["inferred"]>0 for r in group),
                            verified_endpoint_witnesses=sum(r["verified_endpoint_witnesses"] for r in group))
    summary["equal_mass_stress"]={k:audit.summary[k] for k in ("cohort_objects","feasible_assignments","peak_states","transitions")}
    with new_output(args.output) as directory:
        write_csv(directory/"cases.csv",tuple(rows[0]),rows)
        write_json(directory/"summary.json",summary)
    print(args.output)


if __name__=="__main__":
    main()

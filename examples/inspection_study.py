"""Check outlet inspection policies against explicitly enumerated routings and mass vertices."""
import argparse
from collections import Counter
from dataclasses import replace
from fractions import Fraction
from itertools import combinations, product
from pathlib import Path
from random import Random

from ganguereplay import Config, Object, OutletEvent, OutletWeighing, plan_outlet_checks
from ganguereplay.files import load_reference, load_outlet_events, load_outlet_weighing, new_output, write_csv, write_json
from scale_study import Reading, inputs, kg, polytope, values

OUTLETS = ("product", "reject")


def outcomes(extremes, limit):
    return frozenset("empty_product" if x is None else
                     ("at_or_below_limit" if x <= limit else "above_limit") for x in extremes)


def possible(worlds, group, limit):
    extremes = {x for i in group for x in worlds[i][1]}
    valid = extremes - {None}
    bounds = dict(lower=str(min(valid)) if valid else None, upper=str(max(valid)) if valid else None,
                  undefined_possible=None in extremes)
    return outcomes(extremes, limit), bounds


def minimum_depth(worlds, eligible, limit):
    # Partition the explicit world table. Sorting the resulting subsets by size
    # lets us price every smaller partition before its parent, without depth search.
    root = frozenset(range(len(worlds)))
    groups, pending = {}, [root]
    while pending:
        group = pending.pop()
        if group in groups:
            continue
        labels, _ = possible(worlds, group, limit)
        splits = []
        if len(labels) > 1:
            for j in eligible:
                left = frozenset(i for i in group if not worlds[i][0][j])
                if left and left != group:
                    right = group - left
                    splits.append((left, right))
                    pending.extend((left, right))
        groups[group] = (len(labels), splits)
    cost = {}
    for group in sorted(groups, key=len):
        count, splits = groups[group]
        cost[group] = 0 if count == 1 else min(
            (1 + max(cost[a], cost[b]) for a,b in splits), default=float("inf"))
    return cost[root]


def fixed_design(worlds, eligible, limit, fields):
    for size in range(len(eligible)+1):
        passing = []
        for columns in combinations(eligible, size):
            answers = {}
            for route, extremes in worlds:
                signature = tuple(route[j] for j in columns)
                answers.setdefault(signature,set()).update(outcomes(extremes, limit))
            if all(len(labels) == 1 for labels in answers.values()):
                passing.append([fields[j] for j in columns])
        if passing:
            return size, passing
    return None, []


def audit(truth, events, ticket, scale, eligible, worlds, limit, reviewed=()):
    ids = [o.id for o in truth]
    study = plan_outlet_checks(truth, events, Config(), limit=limit, eligible_ids=[ids[i] for i in eligible],
                               reviewed=reviewed, weighing=ticket, scale_offset=scale, plan_budget=8000)
    still = [(route, extremes) for route, extremes in worlds
             if all(OUTLETS[route[ids.index(oid)]]==outlet for oid,outlet in reviewed)]
    worlds = still
    metrics = dict(routes=len(worlds), checked_nodes=0, checked_leaves=0,
                   state_evaluations=study["evaluated_states"], status=study["status"],
                   adaptive_depth=None, fixed_checks=None)
    if not worlds:
        assert study["status"] == "infeasible" and study["tree"] is None
        return metrics
    allrows = frozenset(range(len(worlds)))
    labels, bounds = possible(worlds, allrows, limit)
    assert (study["root"]["bounds"], set(study["root"]["possible_outcomes"])) == (bounds,labels)
    assert study["root"]["feasible_assignments"] == len(worlds)
    depth = minimum_depth(worlds, eligible, limit)
    fixed, _ = fixed_design(worlds, eligible, limit, ids)
    metrics["fixed_checks"] = fixed
    if depth == float("inf"):
        assert fixed is None and study["status"]=="unresolvable_by_outlet_checks" and study["tree"] is None
        detail=study["detail"]
        signature=detail["eligible_signature"]
        assert set(signature)=={ids[j] for j in eligible}
        group=frozenset(i for i,(route,_) in enumerate(worlds)
                        if all(OUTLETS[route[j]]==signature[ids[j]] for j in eligible))
        answers,interval=possible(worlds,group,limit)
        assert len(answers)>1 and answers==set(detail["possible_outcomes"])
        assert interval==detail["bounds"] and len(group)==detail["feasible_assignments"]
        for witness in detail["endpoints"]:
            row=tuple(int(i in witness["rejected_ids"]) for i in ids)
            match=next(ext for k,(route,ext) in enumerate(worlds) if k in group and route==row)
            ratio=Fraction(witness["numerator"],witness["denominator"])
            assert ratio in match and ratio==Fraction(interval[witness["endpoint"]])
            if "object_masses_kg" in witness:
                product_mass={o.id:Fraction(witness["object_masses_kg"][o.id]) for j,o in enumerate(truth) if not row[j]}
                target=sum(product_mass.get(o.id,0) for o in truth if o.label=="gangue")
                assert sum(product_mass.values())==Fraction(witness["product_kg"])
                assert target/sum(product_mass.values())==ratio
        if interval["undefined_possible"]:
            assert set(detail["empty_product_rejected_ids"])==set(ids)
            assert any(all(worlds[k][0]) for k in group)
        return metrics
    assert study["status"]==("decided" if depth==0 else "plan_found")
    assert study["minimum_worst_case_checks"]==depth<=fixed
    metrics["adaptive_depth"]=depth
    def visit(tree, group, inspected):
        metrics["checked_nodes"]+=1
        options, band=possible(worlds,group,limit)
        assert tree["feasible_assignments"]==len(group) and tree["bounds"]==band
        assert set(tree["possible_outcomes"])==options
        if tree["kind"]=="conclusion":
            assert len(options)==1
            metrics["checked_leaves"]+=1
            return len(inspected)
        j=ids.index(tree["object_id"])
        assert j in eligible and j not in inspected and all(i!=ids[j] for i,_ in reviewed)
        assert len(options)>1 and set(tree["branches"])==set(OUTLETS)
        children=[]
        for k, outlet in enumerate(OUTLETS):
            sub=frozenset(i for i in group if worlds[i][0][j]==k)
            assert sub
            children.append(visit(tree["branches"][outlet],sub,inspected|{j}))
        return max(children)
    assert visit(study["tree"],allrows,set())==depth
    return metrics


def world_table(pieces, bins, prior=(0,0), radius=0, checks=(), *, calibrated=False):
    rows=[]
    for route in product(*[(p.route,) if p.route is not None else (0,1) for p in pieces]):
        if calibrated:
            masses=[m for _,m in polytope(pieces,prior,radius,checks,bins,route)]
        else:
            sample=[p.indicated for p in pieces]
            totals=[sum(m for m,r in zip(sample,route) if r==k) for k in (1,0)]
            masses=[sample] if all(band is None or band[0]<=val<=band[1] for val,band in zip(totals,bins)) else []
        if masses:
            shares={values(pieces, route, m)[-1] for m in masses}
            rows.append((route,(min(shares),max(shares)) if None not in shares else (None,)))
    return rows


def scalar_inputs(pieces,bins,ids=None):
    ids=ids or list(map(str,range(len(pieces))))
    truth=[Object(i, "gangue" if p.target else "coal",0,0,run_id="test",mass_kg=kg(p.indicated))
           for i,p in zip(ids,pieces)]
    events=[OutletEvent("test","e"+i,i,1,OUTLETS[p.route]) for i,p in zip(ids,pieces) if p.route is not None]
    ticket=OutletWeighing("test","synthetic bin reading",*(None if band is None else tuple(map(kg,band)) for band in bins)) if any(bins) else None
    return truth,events,ticket


def adaptive_example(out):
    fields=["A","B","C","D","G0","K0"]
    masses=(3,2,1,3,3,1);labels=(False,True,True,True,True,False)
    pieces=[Reading(1000*m,t,False,None,0 if i>=4 else None) for i,(m,t) in enumerate(zip(masses,labels))]
    bins=((2000,5000),None)
    truth,events,ticket=scalar_inputs(pieces,bins,fields)
    worlds=world_table(pieces,bins)
    limit=Fraction(3,5)
    data=audit(truth,events,ticket,None,range(4),worlds,limit)
    fixed,sets=fixed_design(worlds,range(4),limit,fields)
    counterexamples=[]
    for i,j in combinations(range(4),2):
        pair=next((a,b) for a,b in combinations(worlds,2) if a[0][i]==b[0][i] and a[0][j]==b[0][j]
                  and outcomes(a[1],limit)!=outcomes(b[1],limit))
        a,b=pair
        counterexamples.append(dict(first=fields[i],second=fields[j],first_outlet=OUTLETS[a[0][i]],second_outlet=OUTLETS[a[0][j]],
                                    rejected_1=",".join(k for k,v in zip(fields,a[0]) if v),share_1=str(a[1][0]),
                                    rejected_2=",".join(k for k,v in zip(fields,b[0]) if v),share_2=str(b[1][0])))
    rows=[dict(rejected_ids=",".join(k for k,v in zip(fields,path) if v), product_share=str(ext[0]),
               decision=next(iter(outcomes(ext,limit)))) for path,ext in worlds]
    write_csv(out/"adaptive_worlds.csv",list(rows[0]),rows)
    write_csv(out/"fixed_pairs.csv",list(counterexamples[0]),counterexamples)
    # Labels remain constant between successive attainable shares. Test both
    # each left endpoint and an interior value, plus the closed upper boundary.
    breaks = sorted({Fraction(0), Fraction(1)} | {x for _,pair in worlds for x in pair})
    bands = []
    for left, right in zip(breaks, breaks[1:]):
        bounds = []
        for q in (left, (left+right)/2):
            comparison = audit(truth,events,ticket,None,range(4),worlds,q)
            bounds.append((comparison["adaptive_depth"],comparison["fixed_checks"]))
        assert bounds[0] == bounds[1]
        bands.append(dict(low=str(left), high=str(right), upper_included=False,
                          adaptive_checks=bounds[0][0], fixed_checks=bounds[0][1]))
    end=audit(truth,events,ticket,None,range(4),worlds,Fraction(1))
    bands.append(dict(low="1",high="1",upper_included=True,
                      adaptive_checks=end["adaptive_depth"],fixed_checks=end["fixed_checks"]))
    write_csv(out/"threshold_bands.csv",list(bands[0]),bands)
    return dict(**data,minimum_fixed_sets=sets,checked_fixed_pairs=len(counterexamples),
                threshold_bands=len(bands), threshold_probes=2*(len(bands)-1)+1)



def reweigh_example(out):
    source=Path(__file__).resolve().parent/"mass_composition"
    truth=load_reference(source)
    events,ticket=load_outlet_events(source),load_outlet_weighing(source)
    def analyse(pieces):
        return plan_outlet_checks(pieces,events,Config(),weighing=ticket,limit="3/5")
    exact_cutoff=Fraction(3,5)*Fraction("10.02")
    rule=analyse(truth)["detail"]["sufficient_mass_check"]
    assert rule["object_ids"]==["G1"] and Fraction(rule["cutoff_kg"])==exact_cutoff
    rows=[]
    for low,high in (("5.995","6.005"),("6.005","6.015"),("6.012","6.012"),("6.015","6.025")):
        # Independent synthetic intervals lie inside G1's original bound.
        revised=[replace(o,mass_kg=None,mass_low_kg=low,mass_high_kg=high) if o.id=="G1" else o for o in truth]
        result=analyse(revised)
        got=result["root"]["possible_outcomes"]
        expected=(["at_or_below_limit"] if Fraction(low)<=exact_cutoff else [])+(
                 ["above_limit"] if Fraction(high)>exact_cutoff else [])
        assert got==expected
        rows.append(dict(object_id="G1",low_kg=low,high_kg=high,cutoff_kg=str(exact_cutoff),
                         possible_outcomes=",".join(got),status=result["status"]))
    write_csv(out/"reweigh.csv",list(rows[0]),rows)
    return len(rows)


def run(out):
    rng=Random(14005);rows=[]
    for k in range(96):
        n=3+k%4
        pieces=[Reading(1000*rng.randint(1,5),bool(rng.randrange(2)),False,None,
                        rng.choice((0,1)) if j==0 and k%3==0 else None) for j in range(n)]
        weights=[p.indicated for p in pieces]; total=sum(weights)
        lo=rng.randrange(total//1000+1)*1000;hi=lo+rng.randrange(4)*1000
        bins=(None,None) if k%4==0 else ((lo,hi),(max(total-hi,0),total-lo) if k%3==0 else None)
        truth,events,ticket=scalar_inputs(pieces,bins)
        worlds=world_table(pieces,bins)
        checkable=tuple(j for j in range(n) if k%3!=1 or j%2==0)
        for label,limit in enumerate((Fraction(k%5,4), Fraction(rng.choice((1,2,3,4)),5))):
            reviewed=[(str(n-1),OUTLETS[k%2])] if k%7==0 else []
            entry=audit(truth,events,ticket,None,checkable,worlds,limit,reviewed)
            rows.append(dict(model="fixed",batch=k,threshold=label,limit=str(limit),**entry))
    for k in range(72):
        # Four pieces. The first two have either independently bounded masses or
        # one common offset; the same exact route-vertex oracle handles both models.
        shared=k%2==0
        pieces=[Reading(1000,True,shared,(980,1020),None),Reading(1010,False,shared,(990,1030),None),
                Reading(900,k%3==0,False,None,None if k%4<2 else 0),
                Reading(1100,k%3!=0,False,None,None if k%5<3 else 1)]
        prior=(-18,18) if shared else (0,0);radius=(0,5,12)[(k//2)%3] if shared else 0
        central=(0,900,1000,1010,1900,2010,2100,3000)[(k//3)%8]
        spread=(0,5,25,80)[k%4]
        bins=((max(0,central-spread),central+spread),None) if k%7 else (None,None)
        checks=[(2000,(1980,1990))] if shared and k%4==2 else []
        if shared:
            truth,events,scale,ticket=inputs(pieces,prior,radius,checks,bins)
        else:
            truth,events,ticket=scalar_inputs(pieces,bins)
            truth=[Object(o.id,o.label,0,0,run_id="test",mass_kg=kg(p.indicated),
                          mass_low_kg=kg(p.absolute[0]) if p.absolute else None,
                          mass_high_kg=kg(p.absolute[1]) if p.absolute else None)
                   for o,p in zip(truth,pieces)]
            scale=None
        worlds=world_table(pieces,bins,prior,radius,checks,calibrated=True)
        for label,limit in enumerate((Fraction(1,2),Fraction(3,5),Fraction(k%7,6))):
            eligible=tuple(j for j in range(4) if k%5!=0 or j in (0,2))
            entry=audit(truth,events,ticket,scale,eligible,worlds,limit)
            rows.append(dict(model="common_scale" if shared else "intervals",batch=k,threshold=label,limit=str(limit),**entry))
    write_csv(out/"cases.csv",list(rows[0]),rows)
    def counts(checked):
        return dict(cases=len(checked), statuses=dict(sorted(Counter(r["status"] for r in checked).items())),
                    feasible_routings=sum(r["routes"] for r in checked), tree_nodes=sum(r["checked_nodes"] for r in checked),
                    tree_leaves=sum(r["checked_leaves"] for r in checked),
                    adaptive_better=sum(r["fixed_checks"] is not None and r["fixed_checks"]>r["adaptive_depth"] for r in checked))
    write_json(out/"summary.json",dict(total=counts(rows),by_model={m:counts([r for r in rows if r["model"]==m])
               for m in ("fixed","intervals","common_scale")},six_piece_example=adaptive_example(out), reweigh_checks=reweigh_example(out)))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output",type=Path)
    with new_output(parser.parse_args().output) as destination:
        run(destination)

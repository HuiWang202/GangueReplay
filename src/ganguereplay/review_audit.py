"""Evaluate an issued deadline checklist using recorded actions and independent final weights."""
from fractions import Fraction

from .inspection import _limit, _outcomes
from .inspection_time import OUTLETS, _seconds
from .priority import OUTCOMES


def closing_mass_range(row, oid):
    """Read a positive, possibly absent, independent mass interval in kg."""
    fixed = row.get('mass_kg','') or ''
    low,high = row.get('mass_low_kg','') or '',row.get('mass_high_kg','') or ''
    if (bool(low) != bool(high)) or (fixed and low):
        raise ValueError(f"provide either one mass or a complete interval for {oid}")
    if fixed or low:
        try:
            lo,hi=(Fraction(v) for v in (fixed or low,fixed or high))
        except (ValueError,TypeError,ZeroDivisionError) as exc:
            raise ValueError(f'invalid reference mass in kg for {oid}') from exc
        if lo <= 0 or lo > hi:
            raise ValueError(f"reference masses must be positive and ordered for {oid}")
        return lo, hi
    return None


def reference_outcome(roster, rows, target_labels, limit):
    """A complete outlet inventory and independent positive product masses define the reference."""
    result = dict(status=None, outcome=None, fraction_min=None, fraction_max=None,
                  roster_size=len(roster), recorded_objects=len(rows), missing_objects=[])
    missing = [oid for oid in sorted(roster) if oid not in rows or not rows[oid]['outlet']]
    incomplete = []
    target_low = target_high = other_low = other_high = Fraction(0)
    for oid,row in rows.items():
        outlet = row['outlet']
        if outlet and outlet not in OUTLETS:
            raise ValueError(f"invalid reference outlet for {oid}")
        mass = closing_mass_range(row, oid)
        if outlet != 'product':
            continue
        if not row['label'].strip() or mass is None:
            incomplete.append(oid)
            continue
        lo, hi = mass
        if row['label'] in target_labels:
            target_low += lo
            target_high += hi
        else:
            other_low += lo
            other_high += hi
    if missing or incomplete:
        result.update(status='missing_outlet' if missing else 'missing_product_measurement',
                      missing_objects=sorted(set(missing+incomplete)))
    elif not target_high+other_high:
        result.update(status='decidable',outcome='empty_product')
    else:
        lower=target_low/(target_low+other_high)
        upper=target_high/(target_high+other_low)
        outcomes=_outcomes(dict(lower=lower,upper=upper,undefined_possible=False),limit)
        result.update(fraction_min=str(lower),fraction_max=str(upper),
                      status='decidable' if len(outcomes)==1 else 'crosses_limit',
                      outcome=outcomes[0] if len(outcomes)==1 else None)
    return result


def prepare_plan(plan, batch, roster):
    """Check the exported active tree and its branch identifiers before looking at the reference."""
    if (plan.get('run_id') != batch['run_id'] or plan.get('metric') != 'product_target_mass_share' or
        plan.get('comparison') != '<=' or _limit(plan['limit']) != batch['limit'] or
        _seconds(plan['deadline_s'],'plan deadline') != batch['deadline'] or
        set(plan['target_labels']) != set(batch['targets'])):
        raise ValueError("issued checklist does not match batch ID, metric, deadline, targets or limit")
    now=_seconds(plan['history']['as_of_s'],'handover time')
    if set(plan['eligible_ids'])-roster or set(plan['history']['confirmed_outlets'])-roster:
        raise ValueError('issued checklist references objects outside the roster')
    nodes = plan['nodes']
    root = plan['root_node']
    if not isinstance(nodes,list):
        raise ValueError("invalid checklist nodes")
    if not nodes:
        if root is not None:
            raise ValueError("empty checklist has a root")
        return {}
    if now>batch['deadline']:
        raise ValueError('an active checklist starts after its own cutoff')
    index={}
    for n in nodes:
        k=n['node']
        if type(k) is not int or k in index:
            raise ValueError("duplicate or invalid checklist node")
        index[k]=n
    visited=set()
    todo=[(root,{})]
    while todo:
        k,prior=todo.pop()
        if type(k) is not int or k not in index or k in visited:
            raise ValueError("checklist has an invalid branch, cycle or shared node")
        visited.add(k)
        n=index[k]
        if n['checked'] != prior:
            raise ValueError("branch and recorded prior outlets disagree in checklist")
        if not now<=_seconds(n['worst_terminal_elapsed_s'],'declared latest finish')<=batch['deadline']:
            raise ValueError('an issued node exceeds the declared time window')
        kind=n['kind']
        if kind=='inspect':
            oid=n['object_id']
            if oid not in roster or oid in prior or set(n['branches'])!=set(OUTLETS):
                raise ValueError("invalid inspection object or outlet branches")
            todo.extend((n['branches'][outlet],{**prior,oid:outlet}) for outlet in OUTLETS)
        elif kind in ('classify','defer'):
            if n['branches']:
                raise ValueError("terminal checklist node has children")
            if kind=='classify':
                possible=n['possible_outcomes']
                if len(possible)!=1 or possible[0] not in OUTCOMES or possible!=_outcomes(n['bounds'],batch['limit']):
                    raise ValueError("classified terminal node has inconsistent material evidence")
        else:
            raise ValueError("unknown checklist action")
    if visited!=set(index):
        raise ValueError("checklist contains unreachable nodes")
    return index


def _work_times(row):
    start,end=(_seconds(row[k],k) for k in ('start_s','end_s'))
    if bool(row.get('work_start_s')) != bool(row.get('work_end_s')):
        raise ValueError("both outer work timestamps are required together")
    begin=_seconds(row['work_start_s'],'work_start_s') if row.get('work_start_s') else start
    finish=_seconds(row['work_end_s'],'work_end_s') if row.get('work_end_s') else end
    ready=_seconds(row['ready_s'],'ready_s') if row.get('ready_s') else start
    if not begin<=start<=ready<=end<=finish:
        raise ValueError("invalid order of recorded work timestamps")
    return begin,finish


def replay_review(plan, nodes, log, deadline):
    """Follow recorded outlets only. Replanning and final inventory reconciliation are separate steps."""
    now=Fraction(plan['history']['as_of_s']) if plan else Fraction(0)
    previous=now
    node=nodes.get(plan['root_node']) if plan else None
    original_status=plan['status'] if plan else None
    status=None if node else 'no_active_plan' if plan else 'missing_plan'
    at=now
    matched=0
    recorded_work=within_work=Fraction(0)
    steps=[]
    for i,row in enumerate(log,1):
        begin,finish=_work_times(row)
        if begin<previous:
            raise ValueError("overlapping work or a log that starts before the review handover")
        previous=finish
        recorded_work+=finish-begin
        within_work+=max(Fraction(0),min(finish,deadline)-begin)
        expected=node['object_id'] if node and node['kind']=='inspect' and status is None else None
        if expected is None:
            disposition='after_terminal' if node and node['kind']!='inspect' and status is None else 'unused'
        elif row['object_id']!=expected:
            disposition=status='off_plan'
        elif finish>deadline:
            disposition=status='late_step'
        else:
            disposition='followed'
            matched+=1
            at=finish
            node=nodes[node['branches'][row['outlet']]]
        steps.append(dict(step=i,expected_id=expected,observed_id=row['object_id'],read_outlet=row['outlet'],
                          work_start_s=str(begin),work_end_s=str(finish),disposition=disposition))
    decision=None
    if status is None:
        if node['kind']=='inspect':
            status='missing_step'
        elif node['kind']=='defer':
            status='deferred'
        else:
            status='classified'
            decision=node['possible_outcomes'][0]
    # For a missing suffix, an unseen action cannot establish an outcome absent
    # from every reachable certified leaf. No reference outlet chooses a branch.
    possible=set()
    if status=='missing_plan':
        possible.update(OUTCOMES)
    elif status in ('missing_step','off_plan'):
        pending=[node]
        while pending:
            candidate=pending.pop()
            if candidate['kind']=='classify':
                possible.update(candidate['possible_outcomes'])
            else:
                pending.extend(nodes[i] for i in candidate['branches'].values())
    elif decision is not None:
        possible.add(decision)
    terminal=status in ('classified','deferred')
    return dict(status=status,decision=decision,reachable_decisions=sorted(possible),plan_status=original_status,terminal_node=node['node'] if terminal else None,
                next_expected_id=node['object_id'] if node and node['kind']=='inspect' else None,
                start_elapsed_s=str(now) if plan else None,terminal_elapsed_s=str(at) if terminal else None,
                matched_steps=matched,recorded_steps=len(log),recorded_active_s=str(recorded_work),
                recorded_active_by_cutoff_s=str(within_work),steps=steps)


def score_bounds(replay, outcome):
    """Potential on-time correct scores at a specified independent reference class."""
    if outcome is None:
        return None, None
    if replay['status']=='classified':
        correct=int(replay['decision']==outcome)
        return correct, correct
    return 0, int(outcome in replay['reachable_decisions'])


def grade_review(replay, ref, rows):
    """Keep unavailable evidence distinct from a witnessed deferral or incorrect decision."""
    mismatch=compared=0
    for step in replay['steps']:
        recorded=rows.get(step['observed_id'],{}).get('outlet') or None
        step['reference_outlet']=recorded
        step['outlet_agreement']=None if recorded is None else step['read_outlet']==recorded
        if step['disposition']=='followed' and recorded:
            compared+=1
            mismatch+=int(not step['outlet_agreement'])
    status=replay['status']
    score=None
    if ref['outcome'] is None:
        grade='reference_unresolved'
    elif status=='classified':
        score=int(replay['decision']==ref['outcome'])
        grade='correct' if score else 'disagreement'
    elif status in ('deferred','late_step'):
        score=0
        grade=status
    else:
        grade='unobserved'
    lower,upper=score_bounds(replay,ref['outcome'])
    replay.update(reference_status=ref['status'],reference_outcome=ref['outcome'],
                  grade=grade,correct_by_cutoff=score,
                  correct_lower=lower,correct_upper=upper,
                  matched_outlets_compared=compared,matched_outlet_conflicts=mismatch)

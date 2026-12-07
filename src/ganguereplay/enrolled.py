"""All-enrolled paired differences conditional on one shared physical outcome per batch."""
from dataclasses import dataclass
from fractions import Fraction
from itertools import combinations, product
import json

from .closing import closing_envelope
from .files import write_csv
from .review_audit import score_bounds


@dataclass(frozen=True)
class _Margins:
    low: int = 0
    high: int = 0
    holes: int = 0  # Number of individual batches contributing exactly {-1, +1}.

    def add(self, values, count=1):
        return _Margins(self.low+count*min(values), self.high+count*max(values),
                        self.holes+count*int(set(values)=={-1,1}))

    def describe(self):
        width = self.high-self.low
        # Isolated two-step choices give one parity. Any one-step choice
        # connects successive attainable totals. A fixed total has stride zero.
        stride = 0 if not width else 2 if width==2*self.holes else 1
        tie = self.low <= 0 <= self.high and (stride!=2 or self.low%2==0)
        orderings = []
        if self.low < 0:
            orderings.append('left_better')
        if tie:
            orderings.append('tie')
        if self.high > 0:
            orderings.append('right_better')
        return dict(difference_min=self.low, difference_max=self.high, difference_stride=stride,
                    attainable_count=width//max(1,stride)+1, tie_possible=tie, orderings=orderings)


def _batch_pair(left, right, classes):
    by_class = {}
    differences = set()
    left_possible, right_possible = set(), set()
    witnesses = {}
    for label in classes:
        a=sorted(set(score_bounds(left,label)))
        b=sorted(set(score_bounds(right,label)))
        values=set()
        for x,y in product(a,b):
            delta=y-x
            values.add(delta)
            witnesses.setdefault(delta,dict(reference=label,left_correct=x,right_correct=y))
        left_possible.update(a)
        right_possible.update(b)
        differences.update(values)
        by_class[label]=dict(left_scores=a,right_scores=b,differences=sorted(values))
    return dict(differences=sorted(differences),conditional=by_class,
                separate_reference_min=min(right_possible)-max(left_possible),
                separate_reference_max=max(right_possible)-min(left_possible),
                min_witness=witnesses[min(differences)],max_witness=witnesses[max(differences)])


def _followups(totals, rows, envelopes):
    result=[]
    before=totals.describe()
    for row in rows:
        if len(row['conditional'])==1:
            continue
        rest=totals.add(row['differences'],-1)
        scenarios={label:rest.add(case['differences']).describe() for label,case in row['conditional'].items()}
        remaining=[v['attainable_count'] for v in scenarios.values()]
        result.append(dict(left=row['left'],right=row['right'],run_id=row['run_id'],
                           guaranteed_values_removed=before['attainable_count']-max(remaining),
                           most_values_removed=before['attainable_count']-min(remaining),
                           order_known_after_every_answer=all(len(v['orderings'])==1 for v in scenarios.values()),
                           conditional_cohort_margins=scenarios,sufficient_item_checks=envelopes[row['run_id']]['sufficient_item_checks']))
    # Rank by guaranteed then best-case reduction. Sites supply their own effort/cost estimates.
    priorities=sorted({(r['guaranteed_values_removed'],r['most_values_removed']) for r in result
                       if r['most_values_removed']>0},reverse=True)
    ranks={key:i+1 for i,key in enumerate(priorities)}
    for r in result:
        r['rank']=ranks.get((r['guaranteed_values_removed'],r['most_values_removed']))
    return sorted(result,key=lambda r:(r['rank'] is None,r['rank'] or 0,r['run_id']))


def all_batch_results(batches, policies, roster, final, replays, references):
    envelopes={}
    for ref in references:
        rid=ref['run_id']
        b=batches[rid]
        envelope=closing_envelope(roster[rid],final[rid],b['targets'],b['limit'])
        envelopes[rid]=dict(run_id=rid,limit=str(b['limit']),legacy_reference_status=ref['status'],**envelope)
    pairs=[];batch_pairs=[];followups=[]
    n=len(batches)
    gradeable=sum(r['outcome'] is not None for r in references)
    determined=sum(r['outcome_if_unique'] is not None for r in envelopes.values())
    for left,right in combinations(policies,2):
        totals=_Margins()
        rows=[]
        for rid in batches:
            values=_batch_pair(replays[rid,left],replays[rid,right],envelopes[rid]['possible_outcomes'])
            rows.append(dict(left=left,right=right,run_id=rid,**values))
            totals=totals.add(values['differences'])
        pair=dict(left=left,right=right,enrolled=n,legacy_gradeable=gradeable,closing_class_determined=determined,
                  separate_reference_min=sum(r['separate_reference_min'] for r in rows),
                  separate_reference_max=sum(r['separate_reference_max'] for r in rows),
                  **totals.describe(),min_difference_per_enrolled=str(Fraction(totals.low,n)),
                  max_difference_per_enrolled=str(Fraction(totals.high,n)))
        pairs.append(pair)
        followups.extend(_followups(totals,rows,envelopes))
        batch_pairs.extend(rows)
    return dict(scope='all_enrolled_batches',difference_direction='right_minus_left',
                closing=list(envelopes.values()),pairs=pairs,batch_pairs=batch_pairs,followups=followups)


def save_all_batch_tables(folder, result):
    tables={
        'closing_possibilities':('closing',('run_id','limit','legacy_reference_status','possible_outcomes',
                          'outcome_if_unique','empty_possible','nonempty_possible','surplus_min_kg',
                          'surplus_min_attained','surplus_max_kg','surplus_max_attained','sufficient_item_checks')),
        'all_batch_comparisons':('pairs',('left','right','enrolled','legacy_gradeable','closing_class_determined',
                          'difference_min','difference_max','difference_stride','attainable_count','tie_possible',
                          'orderings','min_difference_per_enrolled','max_difference_per_enrolled','separate_reference_min','separate_reference_max')),
        'batch_pair_differences':('batch_pairs',('left','right','run_id','differences','conditional','min_witness',
                          'max_witness','separate_reference_min','separate_reference_max')),
        'closing_followups':('followups',('left','right','rank','run_id','guaranteed_values_removed','most_values_removed',
                          'order_known_after_every_answer','conditional_cohort_margins','sufficient_item_checks'))}
    for name,(key,columns) in tables.items():
        rows=({k:json.dumps(v,ensure_ascii=False,sort_keys=True) if isinstance(v,(list,dict)) else v for k,v in row.items()}
              for row in result[key])
        write_csv(folder/(name+'.csv'),columns,rows)

# Extended validation examples

The main paper follows a single batch from detection to outlet review. This appendix retains the detailed geometry, timing and weighing experiments from releases 0.1–0.14. Figures 1–15, Tables 1–11 and numbered references below use the numbering of that extended record. All input examples and calculation scripts remain in this directory.

## What can the closing evidence establish about every enrolled batch?

Version 0.23.0 retains each declared batch even when its final outlet or mass is incomplete. The earlier result on the subset with a decidable closing reference is reported alongside the new comparison. In the disrupted eight-batch example that subset contributes a difference of −2 or −1 (A first minus D first) across six. In the other two batches both reviewers explicitly deferred. Each contributes zero for any common closing class. The total remains −2 or −1, now across eight enrolled batches. [All-eight comparison](enrolled_disrupted/all_batch_comparisons.csv) and [individual batch contributions](enrolled_disrupted/batch_pair_differences.csv).

![Separate reference bounds and jointly attainable differences for the two-batch test; the threshold at six kilograms](validation_figures/enrolled_review.png)

The separate two-batch sensitivity fixture takes the checklists and operator logs of BLIND-06 and BLIND-07 and varies the *independent* final weights. In batch 06 the D-first rule issued a within-limit decision and the A-first rule issued an exceedance. Both issued an exceedance in batch 07. In both batches the initial final share spans 3/5. Assigning each policy its own reference would give individual score bounds from zero to two and a difference from −2 to +2. On one physical batch the reference class must be common. The feasible contributions are −1 or +1 in batch 06 and zero in batch 07. A tie is impossible, although the two endpoints have opposite signs. [Two-batch result](enrolled_uncertain/all_batch_comparisons.csv) and [closing possibilities and item checks](enrolled_uncertain/closing_possibilities.csv).

Batch 06 has 9 kg of gangue in product and coal piece K0 weighs between 1 and 7 kg. The fraction is 9/(9 + m). It exceeds 3/5 exactly when m < 6 kg. A mass of 5.99 kg gives a difference of +1, and exactly 6 kg gives −1. The interval [5.99, 6.01] kg does not settle it. Batch 07 has a separate material threshold at 16/3 kg. Reweighing it resolves that batch’s physical grade but cannot distinguish the two policies. In a further variant the outlet of gangue piece B in batch 06 is missing and K0 is independently known to weigh 1 kg. Whichever bin B entered, the product is above 3/5. [Ranked follow-ups](enrolled_uncertain/closing_followups.csv), [equality case](enrolled_boundary/all_batch_comparisons.csv) and [missing outlet case](enrolled_missing_outlet/closing_possibilities.csv).

For nonempty product, the calculation optimizes the signed surplus in both directions, with separate states for empty and nonempty product. Under the stated independent ranges the sign of the two extrema, and attainment of a finite zero, determine all possible classes. Unmeasured masses can approach zero from above. The comparison computes the binary score pair for each common class before combining batches. A batch can contribute any subset of {−1,0,+1} consistent with its evidence. If every variable contribution takes two-unit steps the cohort may have only one parity. A variable one-unit step fills the intervening integers. The follow-up report conditions on each feasible final class of one batch without changing its logged review path.

A separate program enumerates possible outlets, class membership and mass-box corners, including symbolic positive infinitesimal and unbounded masses. It checks 1,120 physical queries on 224 closing configurations, 1,372 single-batch score comparisons and 1,715 combinations of batch difference sets. Explicit re-enumeration checks 485 conditional follow-ups in 120 further cohorts. Seven command-line examples retain their complete ordinary audit when the all-batch section is removed. [Independent program](enrolled_study.py), [verification totals](enrolled_results/summary.json) and [fixture comparisons](enrolled_results/examples.csv).
## Can a timed checklist be verified against a separate closing inventory?

Version 0.22.0 adds a paired retrospective audit. The test fixture issues a D-first coverage rule and an A-first four-to-one priority rule for eight distinct synthetic batch IDs before constructing the review and closing tables. Each possible routing of the worked six-piece batch appears once. This gives complete mechanical coverage of the example and imposes no assumption about prevalence in a mine. [Fixture builder](build_review_cases.py) and [paired audit manifest](review_cohort/complete.json).

![Correct decisions in four above-limit and four within-limit batches and the signed paired differences with incomplete logs](validation_figures/blinded_review.png)

With complete transcripts D first returns five correct decisions and A first returns three. Among the four above-limit batches the counts are two and three. Among the four within-limit batches they are three and zero. Two batches are correct under both, three only under D first, one only under A first, and two under neither. The total recorded times to a terminal agree across the eight batches. The outlet and duration data in this fixture are synthetic. [Per-batch records](review_complete/batch_reviews.csv) and [matched results by independent outcome](review_complete/paired_comparisons.csv).

The disrupted version retains the same plans and IDs. It removes one opening record from the review of batch 01, records a different first piece in batch 02, removes a closing outlet from batch 03, broadens a closing mass interval in batch 05, reverses the recorded D outlet in batch 06 and moves the outer end of the A check in batch 08 to 6.001 s. Batch 05 permits product fractions between 29/49 and 31/51, spanning 3/5. In batch 06, D was read as reject while the closing record places it in product. This produces a wrong within-limit decision. In batch 08 the physical read ended at 5 s, but the recorded work finished after the 6 s cutoff. [Independent closing results](review_disrupted/reference_results.csv) and [piece-by-piece comparisons](review_disrupted/review_steps.csv).

Six closing references can be graded and four of those batches support both policy responses. A-first minus D-first is zero in those four pairs. Across all six batches, allowing any missing binary success gives a range from −2 to 0. In batch 02, the A-first checklist can certify only an above-limit outcome. This batch’s independent reference is within the limit, so its unsupported A-first run cannot add a correct decision. The resulting range across six batches is −2 to −1. These are bounds on this constructed finite set, under the issued checklists. [Paired differences and denominators](review_disrupted/paired_comparisons.csv).

The independent program checks the two policy transcripts against explicit lists of possible paths, prices the missing binary outcomes by direct enumeration, and obtains reference fractions independently at every mass-box corner. It checks 436 ordered transcripts, 1,744 transcript/reference comparisons, 160 paired signature combinations and 320 interval problems. Swapping every closing outlet to reject leaves all 16 issued-policy replay records and 19 recorded steps unchanged in their action and timing fields. [Program](review_audit_study.py) and [verification totals](review_audit_results/summary.json).

## Which outcomes should an inspector prioritize in version 0.21.0?

An inspector has six seconds and no queue delay. The six pieces, two persistent stations and inclusive 60% gangue limit are the examples already used for comparing complete checklists. Eight routings fit the measurements. Four exceed the limit and four meet it. The feasible weights and joint floors are supplied in each rule file. Counts refer to distinct routings for this batch. No probability distribution is assigned to them.

![Weighted scores at a six-second cutoff and the first time each joint target can be met](validation_figures/priority_tradeoffs.png)

Inspecting D first classifies two above-limit and three within-limit routings. Inspecting A first classifies three above-limit and zero within-limit routings. For a weight of r on above-limit and one each on within-limit and empty product, the scores are 2r + 3 and 3r. At r = 3 both score nine, and D classifies five routings in total. At r = 4, A wins by 12 to 11. When D enters reject, all three compatible routings meet the limit, including the boundary at 3/5. When A enters reject, all three compatible fractions exceed the limit and lie between 7/8 and 9/10. [Six-second checklist comparison](priority_over/priority_frontier.csv) · [Exact weight intervals](priority_over/priority_sensitivity.csv) · [Mass bounds and terminal states](priority_over/priority_leaves.csv).

In Figure B the shaded area requires at least three above-limit and one within-limit routing on one checklist. At 6 s the two attainable nondominated count vectors each miss one minimum. At 9 s inspect A, then B if A entered product. This classifies three above-limit and two within-limit routings. The original 6 s action table remains empty. Raising both minima to three first becomes feasible at 10 s and classifies all eight. Opening the archive before a separate 5 s review also changes the attainable combinations. [Joint minima at 6 s](priority_extension/deadline_plan.json) · [Later checklist](priority_extension/priority_actions.csv) · [Two minima of three](priority_joint_ten/priority_frontier.csv) · [Already-open archive](priority_warm/priority_frontier.csv).

The independent study enumerates informative partial trees without consulting the planner’s search or pruning. It obtains each terminal outcome from explicit routing and mass possibilities, prices every path under each persistent station, and filters the results by target time. The 164 settings include 16 with contradictory material evidence. Compared across feasible settings, the enumeration represents 242,549 trees. Of 2,600 requests, 1,929 meet all floors, 607 have no qualifying checklist at the requested deadline, and 64 start from inconsistent material evidence. Among the requests, 211 have a feasible later extension and 612 have multiple nondominated current vectors. Replaying 3,627 exported policies gives 28,712 routing paths. The study also tests exact weight ranges, 36 combinations of minima, 69 restricted searches, and 192 handovers. [Independent program](priority_study.py) · [Query-level comparison](priority_results/deadline_queries.csv) · [Time and weight checks](priority_results/summary.json) · [All eight routings under both first choices](priority_results/worked_routes.csv).

The search keeps the earliest attaining time for each set of counts and preserves a less complete policy if it can finish earlier. A search stopped after three branch combinations in the worked case already finds a 9 s witness. The status of the original 6 s request and the earliest qualifying time are still unproved in that run. [Interrupted search output](priority_interrupted/deadline_plan.json). Repeating a stopped search with a larger budget can resolve these questions.

## Batch decisions before a hard wall-clock cutoff in version 0.20.0

The [five-second](deadline_five/deadline_leaves.csv), [seven-second](deadline_seven/deadline_leaves.csv) and [nine-second](deadline_nine/deadline_leaves.csv) checklists use identical input material and a synthetic fixed timing profile. They certify 3, 6 and 8 of the eight bin assignments. With 7 s, C in reject followed by B in product leaves two assignments, one with a share of 5/9 and one with 8/9. D distinguishes them in at most another 2 s. With [one second of waiting before each inspection](deadline_queue/deadline_plan.json), the same six assignments can be certified at a 9 s deadline.

![Deadline-dependent routing coverage and product-fraction bounds at seven seconds](validation_figures/deadline_coverage.png)

**Model.** At each terminal group an assignment receives credit when every remaining route and admissible set of masses supports one decision. An empty product is its own conclusion. Otherwise the reviewer may defer the entire group. For a proposed next ID, both outlet branches must be safe. The wall-clock bound under each persistent model equals the current session time, cumulative per-check waits, the sum of opening bounds for previously closed sources and the outlet-specific read bounds. The same source is only opened once. Both tests use the same persistent model along a branch. Waiting and measured start-up state do not imply any particular future outlet. The optimizer adds the classified counts of the two disjoint branches and maximizes that sum, then minimizes their latest finish. The counts are bin assignments, including one count for an assignment admitting multiple masses. No prior frequency or probability is assumed.

**A full policy cut short.** Reusing the best complete outlet-only tree and stopping before a check can overrun classifies 0, 5 and 8 of the assignments at 5, 7 and 9 s. Choosing the checklist for the actual deadline changes the first ID from B to D at 5 s and from B to C at 7 s. The [curve table](deadline_results/curves.csv) repeats the comparison for four synthetic profiles, three wait bounds and 37 inclusive cutoffs. The deadline-specific plan has higher coverage in 135 of 444 combinations.

**Handover and limits.** The [early prefix](deadline_early_resume/deadline_plan.json) ends after 5 s with C in reject and B in product. Two seconds remain until the 7 s cutoff. D is still affordable. If two additional seconds have passed, the [handover at 7 s](deadline_late_handover/deadline_plan.json) defers both routes. The [costed-capture handover](deadline_paid_handover/deadline_plan.json) reads a previous-version log with 12 s of work and 2 s of idle time. The evidence is available at 14 s. A [13 s cutoff](deadline_expired/deadline_plan.json) is already past when that handover arrives. A [search stopped after three policy states](deadline_interrupted/deadline_plan.json) returns an executable five-of-eight tree and an upper bound of eight. The completed seven-second search proves the exact maximum of six. A [physical inconsistency](deadline_outside/deadline_plan.json) preserves the outlet range without a new time guarantee.

**Independent calculation.** An independent program generates all informative partial trees on the explicit material routes and prices completed paths in every named condition. It counts trees with the same certified count and latest finish in a histogram before considering the deadline. The main six-piece fixture admits 335 such trees. [Counts by setting](deadline_results/profiles.csv) and [individual deadline tests](deadline_results/deadlines.csv) cover 152 previously constructed material/timing settings, including 16 infeasible ones. The remaining settings represent 197,141 partial trees when counted with multiplicity across settings. All 1,338 deadline comparisons agreed, including 634 with positive partial coverage. Explicit follow-through checked 9,498 individual route paths and all their terminal decisions and mass bounds. The [handover cases](deadline_results/handovers.csv) cover 192 measured-format synthetic prefixes, including 48 outside all the physical bounds. The [main table](deadline_results/main.csv) and [per-route outcomes](deadline_results/worked_routes.csv) reproduce the three cited deadlines. These are constructed comparisons, with no plant throughput estimate attached.

```text
python examples/deadline_study.py new-deadline-results
```

## Operator time for a clip-ready event in version 0.19.0

In the [six-piece pricing comparison](capture_compare/capture_comparison.csv) the recorder is available at the local source with zero setup and an upper bound of 1 s per requested timestamp. Under the optimal adaptive policy the worst case contains 11 s of footage work plus one second of bookkeeping. The [attaining input file](capture_adaptive/capture_witness.csv) visits C, B and D. [The same path with a pause](capture_pause_audit/timing_steps.csv) takes 12 active seconds and 14 elapsed seconds. With a limit of one request, the [comparison under the cap](capture_constrained/capture_comparison.csv) shows that a mandatory event on every equipped check cannot always reach a material decision.

![Timing costs, break-even and a measured-format synthetic log](validation_figures/capture_cost.png)

The exact planning state comprises known outlets, remaining physical conditions, open clips, armed recorders and remaining check and request allowances. Before observing the next piece the decision fixes its ID and mode. Each possible outlet and visible time admits a group of physical conditions. Setup and recording upper bounds add independent active work to that step. Conditional on a persistent physical model covering the footage durations, either administrative upper bound may be attained together with any admissible footage pair. The cost terms provide no evidence about the physical condition. In an already-open clip, total duration equals reading time. With a single surviving condition, observing separate components cannot eliminate a further condition. Optional policies can then keep totals.

For the main example, an independent program computes the [two nondominated path-time pairs](capture_results/symbolic_frontier.csv) for policies using zero or one local event. The two coordinates are the largest footage-only times on unmarked and marked paths. A blank coordinate means the policy has no path of that type. A second marker on the same open clip has no informational benefit. Consequently the exact cost is min(13, 11 + b) where b is the outstanding setup bound plus the per-event bound. The [88 setup, charge and initial-state settings](capture_results/cost_sweep.csv) also compare the policy that always marks. The analytic formula applies only to the stated batch, source availability and physical timing bounds. [Cold setup](capture_unarmed/plan.json) and [pre-armed equipment](capture_armed/plan.json) illustrate the difference between readiness of the recorder and of the footage.

A [second timing example](capture_branch/plan.json) was selected to exhibit a deferred decision. With a half-second recording bound at each equipped source, D is first and uses total time. If D enters product and that takes more than 2 s and at most 6 s, inspect C with a marker. If the product observation takes at most 2 s or more than 6 s up to 8 s, inspect A with total time. A reject observation of D settles the threshold immediately. The study exactly regenerates the synthetic profile from seed 1917 at zero-based candidate 1434. The three unrestricted optima are 22 s for totals, 22.5 s for capture throughout and 21.5 s for optional capture. An allowance of one request preserves the latter value.

[Missing-marker handover](capture_missing_resume/capture_session.json), [accounting overrun](capture_overrun_audit/timing_audit.json) and [footage duration outside the physical scenarios](capture_outside_resume/capture_session.json) exercise three different observations. The [budget-limited plan](capture_interrupted/plan.json) has an executable 19 s witness but cannot decide a 12 s allowance.

The independent program enumerates physical duration pairs on whole-, half-, third- or quarter-second grids. It separately tests each deadline, check allowance and request rule using explicit material routes. The [case definitions](capture_results/cases.csv), [rules](capture_results/policy_results.csv), [deadline probes](capture_results/deadline_checks.csv), [physical path counts](capture_results/complete_paths.csv) and [restarts](capture_results/restarts.csv) reproduce the [summary](capture_results/summary.json). The 164 settings include 152 earlier material/timing settings with newly seeded capture costs and allowances, plus 12 controlled cost and activation variants. They yield 492 rule comparisons, 2,076 rule/depth combinations and 10,350 deadline queries. All 349 selected finite policies have an attaining, auditable path. The main case generated 10,120 complete integer-duration physical paths across the three rules, eight routes and two persistent conditions. Recording overhead was allowed to be zero or one second per requested event. Of the 111 settings admitting a nontrivial adaptive checklist, 7 improved on totals alone. Among the 67 nontrivial settings in which all three rules could meet the count caps, 2 strictly beat both alternatives. The proportions describe this constructed test design.

```text
python examples/capture_study.py new-capture-results
```

## Which sources need a clip-ready event in version 0.18.0?

Two timing conditions can allow different component splits of the same observed duration. For a first reject observation of C, a 1 s opening and 3 s read match the slow-reading condition. A 2 s opening and 2 s read match the slow-retrieval condition. The total of 4 s matches both. At a total-only source the reachable interval in each condition runs from zero to the sum of that condition's two upper bounds. Each visible total retains every condition that can produce it. The largest total retaining a particular set is the smallest sum cap among its members. Evaluating only these ends gives the exact continuous-time maximum for each observed class. The two components are independently bounded within each condition. A common persistent condition must cover the whole path.

![A four-second observation and the value of placing the ready marker](validation_figures/recording_layouts.png)

The [source-layout comparison](logging_layout_main/logging_layouts.csv) prices all four combinations for the original six-piece batch. The [observable total-only witness](logging_total_plan/plan.json) is supported by one actual opening/read sequence in the same file. The [mixed-source policy](logging_local_plan/policy_nodes.csv) selects C and achieves 11 s with only the local source split. The [two tried layouts](logging_layout_partial/logging_design.json) both exceed the deadline but leave the comparison undetermined. In two deliberately selected synthetic contrasts on the same mass layout, [totals suffice](logging_layout_elapsed/logging_layouts.csv) or [either single marker suffices](logging_layout_either/logging_layouts.csv). The study regenerates both profiles from seed 1807 at zero-based candidate indices 28 and 1172. These contrasts illustrate different behaviors and do not estimate prevalence.

The [four-second missed marker](logging_missing_resume/session.json) retains C's reject outcome and both conditions. It gives a new finish bound of 12 s, including the four seconds already spent. A [six-second total](logging_outside_resume/session.json) excludes both timing conditions and leaves one further material check. The [end-only trace](logging_total_audit/timing_steps.csv) uses 13 s of active work and 2 s of waiting. A [mixed-source handover](logging_mixed_audit/timing_audit.json) takes 9 s of work, with a separately logged one-second pause.

The independent [settings](logging_results/settings.csv), [layouts](logging_results/layouts.csv) and [deadline checks](logging_results/depth_deadlines.csv) enumerate physical opening/read pairs on grids with steps of 1, 1/2 or 1/3 s. The checker groups pairs by the timestamps visible to a reviewer and uses explicit feasible material routes. Across 160 synthetic settings it tested 604 layouts, 2,610 depth caps and 13,016 deadlines. In 9 of 107 settings admitting a nontrivial checklist, information from separate phases reduced the worst time beyond totals alone. In 3, observing totals improved on an outlet-only checklist. The 160 settings include 152 carried forward from the preceding benchmark, the two illustrative contrasts, and six cases splitting local footage across a third source. The [complete path counts](logging_results/physical_paths.csv) cover 5,272 physical integer-time paths across four layouts, eight material routes and two persistent conditions of the main example. Different physical histories can give identical visible totals. All [320 resumption cases](logging_results/missing_events.csv) test observed and omitted markers against an independent enumeration. The [summary](logging_results/summary.json) includes the checked counts.

```text
python examples/logging_study.py new-logging-results
```

## Stopwatch-guided review in version 0.17.0

The [complete policy](observed_time_plan/plan.json) starts with C. If its outlet is reject, two four-second visits call for different next pieces. The [1 s opening and 3 s read](observed_read_slow_audit/timing_audit.json) select A. The [2 s opening and 2 s read](observed_open_slow_audit/timing_audit.json) select B. At the [inclusive 1 s and 2 s boundary](observed_boundary_audit/timing_audit.json), both conditions survive. The [step bounds](observed_time_plan/policy_bounds.csv) and [transitions](observed_time_plan/policy_transitions.csv) encode those decisions for point observations, including fractions of a second.

![Duration regions and next check after C enters reject](validation_figures/observed_times.png)

Each material state describes confirmed outlets and all routings and masses still consistent with the bin weights. For each possible next outlet, let a condition allow an opening up to U and a reading up to V. If a measured pair leaves a set H of compatible conditions, the componentwise minima over H are simultaneously attainable: that corner keeps every member of H and cannot restore a condition excluded by the measured pair. It gives the largest step time leaving H. At closed sources the algorithm checks upper-bound corners. At already-open sources the allowed opening is zero. Dynamic programming minimizes the worst sum of this step and the compatible continuation, with the number of remaining inspections bounded. Only independent checks that may identify either outlet enter the action set. An [attaining trace with a two-second pause](observed_worst_wait_audit/timing_steps.csv) records 11 s of work and 13 s elapsed.

A reviewer may use the [old first move B](observed_resume_legacy/session.json) before requesting advice. With an elapsed opening of 1 s and a reading of 4 s, this prefix gives a projected active finish of 13 s. A [prefix outside all timing conditions](observed_resume_outside/session.json) still contributes evidence identifying C. With the 60% threshold, A is then sufficient. For a [completed history](observed_resume_finished/session.json) the measured work is known even when no condition survives.

An independent deadline recursion enumerates admissible stopwatch readings on a lattice against explicit possible material routings. The [per-cap results](observed_time_results/grid_deadlines.csv) cover 152 synthetic settings, 632 depth caps and 3,086 deadline probes, including the tick below each positive finite optimum. Of 99 settings requiring a checklist and admitting one, four have a strict gain over the best outlet-only policy; all four reuse the six-piece material layout with varying time bounds. [Complete traces](observed_time_results/fixed_regime_traces.csv) independently test all integer-time paths in the main example. The [restarted histories](observed_time_results/resumed_histories.csv) include off-policy first moves and observations outside all conditions. The [summary](observed_time_results/summary.json) counts inputs, decisions, checks and traces.

```text
python examples/observed_time_study.py out-observed
```

## Whole-session timing uncertainty in version 0.16.0

The same outlet-dependent checklist must work across the named duration bounds. The [common six-piece plan](scenario_common/plan.json) includes an attaining path for each condition. The [two-station example](scenario_compromise/plan.json) needs a different first object from either individually optimal choice. The [list of 81 trees per example](session_scenario_results/illustrative_trees.csv) prices each complete policy by both conditions and by the independent component maxima.

![Whole-session time bounds and individual policy costs](validation_figures/session_scenarios.png)

Python reproduces the [204 test settings](session_scenario_results/enumeration.csv), [separate deadline probes](session_scenario_results/deadline_probes.csv) and [trace checks](session_scenario_results/trace_checks.csv) with the command below. A [13-second consistent log](scenario_consistent_log/timing_audit.json) and a [9-second mixed log](scenario_mixed_log/timing_audit.json) show how a session-wide model is tested. The worked reading and retrieval durations are synthetic.

```text
python examples/session_scenario_study.py out-scenarios
```

## Reproducing the timed review in version 0.15.0

The [test cases](inspection_time_results/enumerations.csv) compare conditional mass balances against explicit feasible worlds and complete inspection trees. The [deadline checks](inspection_time_results/deadline_probes.csv) independently test success at each optimum and failure one time tick below. The worked batch has [eight feasible routes](inspection_results/adaptive_worlds.csv). Its [opening-time sweep](inspection_time_results/opening_sweep.csv) and [open-source comparisons](inspection_time_results/warm_sources.csv) give exact times. The [timed checklist](inspection_time_plan/checklist.csv) lists each next observation. The [pause log](inspection_audit_pause/timing_steps.csv) and [overrun log](inspection_audit_overrun/timing_steps.csv) give separate source-opening, reading and idle durations. All inspection durations and coal–gangue routing examples are synthetic.

![Time and checklist comparisons](validation_figures/inspection_time_cost.png)

The executable study uses only the Python standard library after installing the included wheel.

```text
python examples/inspection_time_study.py out-verification
```

## Extended methods and examples through version 0.14.0

### 1. Motivation and significance

A scheduled pick records what the arm was asked to do. Belt readings can show that a piece had already left the window. Outlet tags and bin weights can help establish where the material went.

The source design [1] combines upstream sensing, pre-tracking, power-aware suppression and mask-guided augmentation. Its 2 m camera-to-base separation sets the illustrative pick distance. Related work addresses gangue tracking [2], conveyor pick sequencing [3], multi-object tracking [4] and robot motion planning [5]. Here the same detector observations can be replayed against independent timing, object and outlet records.

![Figure 1](validation_figures/geometry_and_workflow.png)

Figure 1. Replay geometry and records. Drive packets reach tracking and scheduling at the logged receipt time. Reference passages and encoder measurements enter the contact evaluation after commitment.

### 2. Software description

### 2.1  Placing records on a common clock

A paired event links local time xᵢ to reference time rᵢ within half-width uᵢ. During Δ local seconds, reference time may advance by (1 − d)Δ to (1 + d)Δ, with d the fractional rate-error limit. Forward and backward passes tighten the anchor intervals. Inside each bracket their propagated intersection gives the earliest and latest attainable times. The default map uses their midpoint.

Each device uses one curve across the offline replay. Held-out pulses check that curve. The software rejects extrapolation and excessive anchor gaps. The time ledger preserves the original, earliest, latest and selected readings. An independent shortest-path solver matched both endpoints at 832 queries across 64 synthetic clocks.

### 2.2  From detector pixels to reservations

COCO-style boxes [6] can be projected onto the belt with a supplied or fitted homography. Survey rows pair pixels with longitudinal and lateral metres. Fitting centres and scales both coordinate sets, fixes the denominator at the pixel centroid, and solves eight linear coefficients by column-pivoted QR. A user-set limit applies to the Euclidean error of every retained anchor and every independent check point.

An optional one-outlier fit tries each single omission when the full fit fails. It accepts an omission only when exactly one explains the anchor discrepancy. Check points never select the fit. The importer rechecks the saved evidence and projects all four box corners inside the retained anchors’ convex hull. Rock height and rolling can displace a detection from the belt plane.

After class-wise suppression, Hungarian assignment maximizes gated same-class links and then minimizes distance [7]. Two observations normally confirm a track. Tracking and scheduling use nominal speed or received drive displacements (§3.11). The single arm stays reserved through its return. The ranking rules use confidence, earliest exit or travel-adjusted confidence.

### 2.3  Scoring geometric contact and terminal outcomes

An object crossing the origin at τ occupies S(t) − S(τ) at contact time t, where S is cumulative belt displacement. Feedback runs require a separate reference encoder for scoring. Nominal runs can use a fixed-speed reference. A candidate must satisfy the window and both position tolerances. Maximum bipartite matching [8] permits one credit per reservation and one per object.

For incomplete encoder traces we bound contacts under a common trajectory (§§3.13–3.16). The mass fraction rejected from an incoming class uses that class as its denominator. The target fraction in a bin uses the total mass in that bin. Either bin can be weighed. Piece masses can be fixed, interval-valued or linked by a scale correction. A reviewer can condition the same balance on a proposed outlet check (§§3.7.1–3.7.4). Signed power is integrated over controller cycles.

### 3. Illustrative examples

### 3.1  Two detected objects and one arm

At 0.32 s both tracks are confirmed. A has confidence 0.81 and exits at 0.44 s. B has confidence 0.88 and exits at 0.74 s. Confidence ordering reserves B until its return at 0.90 s. Earliest-exit ordering contacts A at 0.40 s and B at 0.70 s. An 80 ms delay in detector availability leaves time for B alone. An 80 ms offset in the detector clock produces the same apparent loss. In the offset fixture, synchronization pulses restore the second ready time from 0.40 to 0.32 s and the deadline rule again reaches both pieces.

![Figure 2](validation_figures/conflict_timeline.png)

Figure 2. Bars span commitment through return. Markers show modelled contacts. Object labels come from subsequent evaluation.

### 3.2  Checking a nominal contact against an encoder

A target crosses x = 0 at t = 0. Belt speed falls from 2.5 to 1.5 m/s at 0.40 s. At the nominal contact of 0.80 s the target has reached only 1.60 m, outside the 1.90–2.10 m window. Under seven downstream speeds, only 2.375, 2.50 and 2.625 m/s meet the 50 mm tolerance for this fixed reservation.

![Figure 3](validation_figures/encoder_reference.png)

Figure 3. The synthetic encoder and nominal predictor use the same initial speed. The vertical line marks the scheduled contact.

### 3.3  When observations arrive out of order

Three frames captured at 0, 0.04 and 0.08 s finish at 0.80, 0.05 and 0.09 s. Dropping the stale first result leaves two timely observations and one contact. If the third frame is empty and the first finishes at 0.30 s, buffering preserves the two observations needed for contact. The sorting benchmark keeps capture and completion times distinct.

### 3.4  Testing the clock near a pick deadline

Target A exits at 0.44 s and needs an 80 ms approach. In the uncertain-clock fixture, the second ready time ranges from 0.350 to 0.370 s. The earliest and midpoint maps both reach A. The latest map misses it. Across 21 central ready times, four changed the target count across the three maps (Fig. 4A). These three replays illustrate timing sensitivity. Aggregate recovery can also depend on ordering and on other devices.

On one Linux host, each raw monotonic clock read was bracketed by two monotonic reference reads. Of 81 pairs over 4.01 s, 9 were anchors. With a declared 500 ppm rate limit, all 72 held-out brackets intersected the calculated ranges. Only 18 included the mapped midpoint. The widest range was 248.5 µs. The largest midpoint residual was 5.07 µs (Fig. 4B).

![Figure 4](validation_figures/clock_evidence.png)

Figure 4. A. Modelled contacts at each ready time. The dotted line marks the latest feasible start for A. B. Residuals relative to each held-out bracket centre. Vertical bars span the two reference reads.

### 3.5  Tracking identities in crowded frames

Six boxes appear in two frames at lateral spacings of 25, 50 and 80 mm. Position errors have SD 10 mm in x and 20 mm in y. Each method uses a 60 mm gate and 100 seeds per condition. Turnover replaces one departing object.

**Table 1. Continuing identities and arriving objects. The last column counts new objects given an old ID.**

| Pattern | Method | Correct / total | Wrong | Unlinked | False / new |
| --- | --- | --- | --- | --- | --- |
| Continuous | Greedy | 1,283/1,800 | 399 | 118 | — |
| Continuous | Assignment | 1,457/1,800 | 298 | 45 | — |
| Turnover | Greedy | 1,061/1,500 | 339 | 100 | 273/300 |
| Turnover | Assignment | 1,196/1,500 | 262 | 42 | 287/300 |

Assignment gained 174 correct links in continuous trials. In turnover trials it gained 135 links among continuing objects while 14 more new objects inherited an old ID.

### 3.6  Matched conveyor streams

Twenty seeds generate 80-object streams at 25 Hz per regime, with omissions, jitter, duplicates and class errors. Spaced gaps are 0.50–0.75 s. Within clusters they are 0.040–0.125 s. Table 2 pairs the baseline with a 0.30 s delay every fifth frame.

**Table 2. Uniquely contacted targets per 1,089 targets in each regime. The original completion times supply the baseline. Buffer and drop apply to identical delayed inputs.**

| Arrivals | Completion rule | Confidence | Earliest exit | Travel |
| --- | --- | --- | --- | --- |
| Spaced | Baseline | 1,043 | 1,043 | 1,043 |
| Spaced | Buffer | 1,037 | 1,037 | 1,037 |
| Spaced | Drop stale | 1,036 | 1,036 | 1,036 |
| Clustered | Baseline | 352 | 353 | 352 |
| Clustered | Buffer | 352 | 354 | 353 |
| Clustered | Drop stale | 352 | 353 | 352 |

Under earliest-exit scheduling the two delay rules tied on 15 of 20 spaced streams and 17 of 20 clustered streams. These comparisons use geometric contact under nominal belt motion.

### 3.7  Reconciling planned contacts with terminal outlets

Four pieces of gangue and three of coal enter a synthetic run, 10 kg per class. Nine outlet rows describe eight distinct events. Two sensors disagree about the 1 kg gangue piece G4. No outlet reading identifies the 3 kg coal piece C3.

**Table 3. The four target objects. All three pick rules agree on geometric contact. A separate log supplies the terminal readings.**

| Object | Incoming kg | Modelled contact | Reported outlet |
| --- | --- | --- | --- |
| G1 | 6 | Unique | Product |
| G2 | 2 | Unique | Reject |
| G3 | 1 | Missed | Reject |
| G4 | 1 | Unique | Conflict |

![Figure 5](validation_figures/outlet_bounds.png)

Figure 5. Reject shares over each full incoming class. Endpoints give the smallest and largest shares compatible with the unresolved destinations.

The confirmed gangue rejects weigh 3 kg. G4 could add 1 kg, giving 30–40% removal by mass and 50–75% by count. Withholding all 128 subsets of readings from a fully labelled fixture and enumerating 2,187 completions verified the endpoints.

### 3.7.1  Which split agrees with the bin weights?

Reject tags identify G2 and G3 (3 kg together in Table 3) and coal piece C1 (4 kg), giving 7 kg in all. Depending on the routes of G4 and C3, the bin can weigh 7, 8, 10 or 11 kg (Fig. 6A). In the 20 kg batch, net readings of 7.90–8.10 kg for reject and 11.95–12.05 kg for product admit only 8 kg. G4 must enter reject and C3 must enter product. Gangue accounts for 6 of the 12 kg in product. This is the share of pieces labelled gangue by mass. Measuring ash requires a separate assay.

**Table 4. Synthetic bin readings and compatible assignments. Only the second row changes C3 from 3 kg to 1 kg. The identified outlet events are common to all rows.**

| Feed (kg) | Net reject (kg) | Net product (kg) | Assignments | Gangue in product |
| --- | --- | --- | --- | --- |
| 20 | 7.90–8.10 | 11.95–12.05 | 1 | 50% |
| 18 | 8 | 10 | 2 | 60% or 70% |
| 20 | 9 | 11 | 0 | No feasible split |

![Figure 6](validation_figures/bin_mass_evidence.png)

Figure 6. A. Possible reject masses when either unassigned piece, both or neither join the known 7 kg. Shading marks the reject scale interval. B. Lines show bounds from identified events. Diamonds give fractions after both bin weights are applied.

For exact masses the audit treats each piece as indivisible. At each attainable reject mass it keeps the minima and maxima of rejected target mass, target count and non-target count. The product mass follows by subtraction from feed mass. Merging equal totals preserves the union and intersection of rejected IDs, which determine the possible outlets for each piece. Each reported endpoint includes a complete assignment. A fraction for an empty bin is undefined. Bypass, breakage or unrecorded material can invalidate the balance.

An independent enumeration considered 18,653 assignments in 960 synthetic cases. The audit matched feasibility, all six fraction ranges, every possible object route and all 8,778 reported endpoint witnesses. A separate binary optimization returned the same 288 endpoints across 24 larger batches (24–70 pieces). The reference wheel uses the Python standard library. The independent optimizer uses SciPy.

### 3.7.2  How accurately must each piece be weighed?

Give G4 a nominal mass of 1.000 kg and C3 a nominal mass of 1.020 kg. The other five pieces keep the masses and outlet tags of §3.7.1. With net masses of 8.00 kg in reject and 10.02 kg in product, the two unresolved pieces must supply 1.000 and 1.020 kg respectively. At ±10 g only G4 can supply the first amount. At ±20 g either piece can (Fig. 7A).

**Table 5. Mass of gangue / total mass in product, for four synthetic records. The first three use the same bin readings. G1 and C2 have known product tags.**

| Piece-mass assumptions | Reject / product (kg) | Routes | Attainable gangue share |
| --- | --- | --- | --- |
| G4, C3 each ±10 g | 8.00 / 10.02 | 1 | 59.88% |
| G4, C3 each ±20 g | 8.00 / 10.02 | 2 | 59.88% or 70.06% |
| First row plus G1, C2 each ±100 g | 8.00 / 10.02 | 1 | 58.88–60.88% |
| G4, C3 each ±20 g | 8.01 / 10.03 | 1 | 59.82% |

The second row excludes 65%. In the third, the two tagged product masses can vary continuously at fixed total weight and 60% is possible. The last row needs G4 at 1.010 kg and C3 at 1.030 kg, inside both intervals. Checking only their input endpoints would miss this allocation.

![Figure 7](validation_figures/interval_mass_evidence.png)

Figure 7. A. Each marker is an attainable share at the indicated tolerance. B. Counts among 118 later NIST check-standard readings that fell inside or outside bands fitted to the first 99 [9].

NIST balance 12 measured differences between two kilogram reference standards [9]. The historical minimum and maximum covered 108 later readings. The earlier mean ±3 sample standard deviations covered 116. These laboratory data illustrate how to check a proposed band. The gram tolerances in Table 5 are synthetic.

For each routing, each bin’s two class masses lie in a rectangle clipped by its net-weight band. Its two opposing corners give simultaneous extrema for the two classes. Each defined mass ratio fills one interval for a fixed routing. Merging overlapping intervals across routings preserves any gaps. An endpoint record includes the outlet and mass of every piece.

Independent enumeration of 2,231 routings in 585 cases checked all 5,418 endpoint records and 1,935 connected ranges. In 20 larger batches (12–50 pieces), a separate mixed-integer model with iterated fractional objectives [10] matched all 240 endpoints within 0.00000001.

### 3.7.3  Could one scale have produced both readings?

A common instrument can introduce dependence between measurements [11]. For each tagged piece with indication dᵢ, write its mass as dᵢ + b + eᵢ. The correction b is constant across the session. Each residual lies within ±r. Reference readings constrain the same b. Any absolute piece limits continue to apply. Bin weights have their own independent tare.

**Table 6. Seven-piece batch from Table 5. The two upstream readings allow a common correction of ±20 g. The residual limit r applies to each scale reading. Bin weights and the check are synthetic.**

| Reject / product (kg) | r (g) | Routes | Possible b (g) | Gangue in product |
| --- | --- | --- | --- | --- |
| 8.00 / 10.02 | 0 | 1 | 0 | 59.88% |
| 8.01 / 10.01 | 0 | 0 | None | No feasible route |
| 8.01 / 10.01 | 10 | 2 | 0 | 59.94% or 70.03% |
| 8.00 / unweighed | 0 | 2 | −20 or 0 | 69.94% or 59.88%¹ |
| Same, plus check | 0 | 1 | −20 | 69.94% |

¹ At −20 g, coal C3 supplies the missing 1.000 kg in reject. Gangue G4 weighs 0.980 kg, so gangue makes up 6.98/9.98 of product. At zero, G4 goes to reject. A 2.000 kg check indication against a reference in [1.978, 1.982] kg rules out zero. With bin nets of 8.01 and 10.03 kg, a common +10 g fits both readings.

![Figure 8](validation_figures/shared_scale_evidence.png)

Figure 8. A. Each dot is a feasible correction with zero per-reading residual. The check uses only the reject bin. B. Counts of feasible routes across 31 residual limits for each pair of bin readings (reject / product).

The solver splits the correction interval wherever an absolute piece limit or active bin constraint changes. Between switches, each extreme mass ratio is a ratio of affine functions, so an endpoint attains its extremum. The attainable corrections and mass shares can have gaps across routings. Each reported endpoint names the correction, actual piece masses and outlets that attain it.

Direct enumeration of 2,529 routings and 6,522 polytope vertices in 678 synthetic cases matched all 5,290 endpoint records. A separate linear fractional transformation [12] matched all 216 endpoints in 18 batches of 8–42 pieces within 0.00000001. In the conflicting-check example, REF-H requires at least +10 g and REF-L allows at most −10 g. The report names both records and gives their 20 g gap.

### 3.7.4  Which piece should an inspector check next?

Suppose a reviewer needs to decide whether gangue accounts for at most 60% of product mass. In a six-piece synthetic batch, a 3 kg gangue piece and a 1 kg coal piece are known to be in product. Four outlet labels are missing. A is 3 kg of coal. B, C and D are gangue pieces weighing 2, 1 and 3 kg. A reject net between 2 and 5 kg permits eight routings with product shares from 50% to 90%.

![Figure 9](validation_figures/inspection_tree.png)

Figure 9. Minimum worst-case inspection tree for the six-piece batch. Each branch records an independently identified outlet. Each leaf counts compatible routings. Two routings arrive at exactly 60% and satisfy the inclusive limit.

Start with C (Fig. 9). If C entered product, D settles the decision. If C entered reject, inspect A. Every fixed pair of IDs admits two routings with the same checked outlets and opposite decisions. The minimum fixed lists are A, C, D and B, C, D. For this batch the adaptive advantage holds from 60% inclusive to 7/11 exclusive. The limit is an example chosen for this comparison.

The planner minimizes the maximum number of equal-cost inspections in a decision tree [13]. After each proposed observation it recomputes the exact product-share bounds. The lower endpoint determines whether a share at or below the limit is possible. The upper endpoint determines whether a share above it is possible. An empty bin gives a third outcome. The search tests increasing depths and requires a conclusion on both branches. A pair of explanations with identical accessible labels and different outcomes proves that outlet checks alone cannot guarantee an answer.

In the seven-piece batch with uncertain mass composition (Table 5), every piece has a fixed outlet. G1 is the sole gangue piece in 10.02 kg of product. Its mass must be at most 6.012 kg to meet a 60% limit. A reweighing interval of 5.995–6.005 kg settles the question, while 6.005–6.015 kg spans the cutoff.

An independent world-table calculation checked 408 further cases spanning fixed masses, piece intervals and a shared scale. Of these, 167 were already determined, 135 needed inspections, 39 admitted indistinguishable outcomes and 67 had incompatible evidence. In the 302 decidable cases the optimal fixed and adaptive counts agreed. The one-check saving in Fig. 9 is specific to the batch and threshold.

### 3.8  Meter readings at cycle boundaries

During cycle A, power falls from +100 to −100 W. The positive and negative areas each measure 10 J (Fig. 10). During B, two interior 100 W readings span 0.10 s. Using the controller interval of 0.85–1.05 s gives 20 J. Advancing only the meter timestamps by 100 ms gives apparent net energies of 17.5 J and 18.75 J for A and B. Paired pulses restore 0 J and 20 J.

![Figure 10](validation_figures/power_cycles.png)

Figure 10. Points are instantaneous synthetic meter readings. Shaded bands show controller intervals. The change of sign in A and both edges of B fall between readings.

**Table 7. Energy at the monitored connection. The two cycles and the time outside them partition the 1.20 s trace.**

| Interval | Import (J) | Return (J) | Net (J) |
| --- | --- | --- | --- |
| Cycle A | 10 | 10 | 0 |
| Cycle B | 20 | 0 | 20 |
| Outside cycles | 45 | 5 | 40 |
| Full trace | 75 | 15 | 60 |

Removing the 0.50 s reading leaves a 0.30 s gap, above the 0.25 s limit. A then has 25% coverage and no whole-cycle energy value. B retains 20 J. Across 900 test windows, an exact rational antiderivative verified the 699 computable integrals. All 201 windows overlapping the unsupported interval in the damaged trace were flagged.

### 3.9  When two reservations produce no geometric contacts

The pixel boxes in the two-target example are unchanged. Adding 60 mm to their longitudinal map still allows both earliest-exit reservations, but the independent reference objects now lie outside the 50 mm matching tolerance. All six held-out survey marks reveal the same 60 mm offset. In a separate fit to eight marks, F06 has a deliberately injected 100 mm error. Its unique exclusion leaves seven marks. The six checks pass a 10 mm limit and both A and B regain geometric credit.

Figure 11A varies the offset in 5 mm steps. All 33 cases yield two reservations. Both contacts receive credit in 21 cases from −50 to +50 mm inclusive. Neither receives credit in the other 12. This threshold follows the configured geometry of this fixture.

### 3.10  Checking a camera map on a photographed target

In each of Zhang’s five board photographs [14], the perimeter squares and four interior squares supplied 128 fit corners. The remaining 32 squares supplied 128 checks. We converted the board coordinates from inches to metres and fitted each view separately using its original, optically distorted pixels.

![Figure 11](validation_figures/plane_evidence.png)

Figure 11. A. Each dot is one synthetic offset. The shaded interval marks the longitudinal matching tolerance. B. Symbols give the root-mean-square and maximum planar errors over 128 held-out corners per view. The dashed line marks 0.5 mm.

All 640 checks lay inside the fitted regions. At 0.5 mm, 355 passed and every view had a failure. At 2.5 mm, all fit and check points passed. Held-out RMS errors ranged from 0.401 to 0.560 mm across the five board poses. The largest error was 0.885 mm.

### 3.11  Reconsidering a pending pick at packet arrival

A packet records sample time, receipt time and displacement. The two newest samples available at a decision give speed v. If the latest displacement is Sᵣ at time T, a detection at x and time c predicts position x + Sᵣ − S(c) + v(t − T) at contact time t. S(c) is estimated from received packets.

Table 8 uses the same two frames, 50 ms sampling and 15 ms delivery throughout. The sample gap, age and forecast limits are 120, 100 and 260 ms. A stationary belt suspends new reservations. A new packet can reopen a pending window. Committed contacts keep their times.

**Table 8. Planned contact (s) and independent geometric outcome under the earliest-exit rule.**

| Drive condition | Nominal planning | Feedback planning |
| --- | --- | --- |
| Slow at 0.40 s | 0.800, miss | 1.067, contact |
| Stop 0.40–0.90 s | 0.800, miss | 1.300, contact |
| Stop at 0.70 s¹ | 0.800, miss | 0.800, miss |
| Receipts end at 0.365 s | 0.800, contact | No reservation |

¹ Both planners committed at 0.63 s. The independent reference continued through the dropout.

### 3.12  Packet delay and short-horizon motion forecasts

Figure 12A crosses five speed-change times and eight downstream speeds at each of four imposed delivery delays. With 0, 25 or 75 ms delay, feedback reached 28 of 40 synthetic targets and the nominal rule reached 14. With 150 ms delay, feedback issued no reservation. We checked every geometric result against the integral of the generating speed profile. Changing later packets preserved the earlier events in all 90 paired comparisons, conditional on the chosen clock mapping. Offline clock fitting may itself use later synchronization pulses.

For a separate motion test, we used experiments 1, 800 and 1600 from De Groote et al.’s cam-follower rig [15]. We retained all 17,688 published time–angle pairs and exposed every twentieth sample to the predictor, assuming immediate receipt. A fixed-rate baseline used the first fifth of those samples per record. Both forecasts began at the measured angle at each later origin. Future angles were interpolated from the dense record.

![Figure 12](validation_figures/received_motion.png)

Figure 12. A. Contacts under earliest-exit scheduling on the synthetic conveyor. B. Pooled error against measured shaft angle at 5, 20 and 50 ms. There were 708, 704 and 695 forecasts, respectively. Each origin uses only the angle samples already supplied.

At 20 ms the two-sample estimate gave a mean absolute error of 0.385°, against 2.498° for the fixed rate. Run 1 supplied 556 of the 704 pairs. In run 1600 at 50 ms, the largest error rose to 40.63° with two samples, compared with 35.88° at the fixed rate. Windows overlap within each record. These data test angular prediction, without observed conveyor picks.

### 3.13  What a gap in the reference encoder permits

On a forward-only belt, displacement inside a long gap lies between the endpoint readings. Equal readings imply a stop. Without a speed limit, only one side is bounded before the first sample or after the last. The audit tests each contact against every laterally eligible passage. It confirms an identity if one object always falls inside the gate and all others are excluded.

For a proposed matching, we assign one displacement variable to each distinct passage or contact time. Retained readings bound those variables. Monotonicity links successive times, and each credited pair constrains their difference to the contact gate. A negative cycle identifies incompatible inequalities [16]. The search branches by excluding each implicated pair in turn. At a search limit it reports the best trajectory found and a remaining upper bound on the maximum.

### 3.14  Checking missing readings against the full record

**Table 9. Two earliest-exit reservations, at 0.40 and 0.70 s. Positions are relative to each object’s passage. The longitudinal gate is 1.95–2.05 m in both cases.**

| Independent record | A at 0.40 s (m) | B at 0.70 s (m) | Distinct targets |
| --- | --- | --- | --- |
| Full readings | 2.00 | 2.00 | 2 |
| Gap, 0.50–0.90 s | 2.00 | 1.50–2.50 | 1–2 |
| Flat across the gap | 2.00 | 2.00 | 2 |
| Ends at 0.55 s | 2.00 | ≥1.625 | 1–2 |

For the second row, steady motion gives two contacts. A belt that holds still until 0.70 s and then catches up gives one. Both histories reproduce every retained measurement. Under four motion profiles and all 256 masks of eight timestamps per profile, the interval contained the complete count in all 1,024 cases. Of 960 cases without a strict full-cohort score, 56 had a single count and 288 retained at least one confirmed target.

![Figure 13](validation_figures/reference_coverage.png)

Figure 13. A. Position at each planned contact after hiding readings strictly between 0.50 and 0.90 s. B. Intervals between retained shaft angles and the largest error from linear interpolation through each imposed outage length.

We withheld internal readings in complete blocks of 10, 40 or 100 sample intervals in the three shaft records [15]. The median angular spans were 1.11°, 4.43° and 11.08° at approximately 5, 20 and 50 ms. All withheld readings fell inside their bands. The records have forward motion, and the same samples recur across widths.

### 3.15  When individually possible contacts conflict

Three reservations on a single arm fall at 0.40, 0.55 and 0.70 s. The first two are in B’s lane, the last in A’s. B crossed the upstream origin at a belt reading of 1 m and A at 0 m. Each needs about 1 m of subsequent travel to reach its gate. Crediting B and then A would require the same belt to go from about 2 m back to 1 m (Fig. 14A). Placing A first allows both targets.

An upstream gap can create a different conflict. Two objects cross together at an unknown reading. The first contact requires that reading to be 0.95–1.05 m, the second 1.35–1.45 m. One common passage cannot satisfy both. Table 10 compares the three fixtures.

**Table 10. Distinct targets across the scheduled reservations. Confirmed identities are guaranteed by the retained record. The maximum counts distinct identities attainable on one forward trajectory with unrestricted speed.**

| Reservation sequence | Reservations | Confirmed | Previous upper | Proved maximum |
| --- | --- | --- | --- | --- |
| B, B, A | 3 | 0 | 2 | 1 |
| A, B, B | 3 | 0 | 2 | 2 |
| Common passage | 2 | 0 | 2 | 1 |

![Figure 14](validation_figures/joint_evidence.png)

Figure 14. A. Required belt positions at the three contact times and one forward history that reaches A. B. Cases with a proved maximum at four search budgets. Each budget used the same 144 cases.

Independent enumeration of 163,088 monotone paths matched the reported maxima in all 144 grid cases, including 25 with a tighter upper bound. A continuous-position mixed-integer model agreed on 96 additional off-grid cases. For a larger log with 48 objects and 72 reservations, 512 search nodes gave a trajectory for 24 targets and an upper bound of 27. At a budget of 2,048 nodes the search proved 24 after visiting 649.

We also hid the interior angles of 176 nonoverlapping shaft windows [15]. Virtual passages and gates defined two schedules per window. With gates set for uniform rotation, two credits were possible in all 176 windows and occurred on the measured path in 172. When the early gates required greater travel, the maximum fell to one in every window. The withheld measurements gave zero credits in all 176.

### 3.16  When the belt cannot travel fast enough

Return to the A, B, B sequence in Table 10. At 0.40 s the latest belt position compatible with A is 1.05 m. The last chance to reach B is at 0.70 s, at 1.95 m or more. Both pieces therefore need about 0.90 m of travel in 0.30 s. A 2.5 m/s limit allows 0.75 m. Raising it to 3.0 m/s makes a joint trajectory feasible (Fig. 15A).

For readings L and R at times a and b, the admissible position at t ranges from max(L, R − V(b − t)) to min(R, L + V(t − a)), where V is the upper speed. Consecutive event positions must also satisfy 0 ≤ ΔS ≤ VΔt. The software rejects a declared limit if any adjacent readings exceed it.

**Table 11. Earliest-exit rule with three different speed assumptions for A, B, B. The final row uses the separate missing interval in Table 9. All speed limits in this table are synthetic assumptions.**

| Record | Limit (m/s) | Confirmed targets | Attainable maximum |
| --- | --- | --- | --- |
| A, B, B | Unspecified | 0 | 2 |
| A, B, B | 2.5 | 0 | 1 |
| A, B, B | 3.0 | 0 | 2 |
| Table 9 gap | 2.5 | 2 | 2 |

![Figure 15](validation_figures/speed_evidence.png)

Figure 15. A. Two feasible trajectories for the same A, B, B reservations. Markers show the absolute positions needed for contact. B. Median reduction in midpoint uncertainty relative to the forward-only model. Each shaft record uses a limit estimated from the other two.

Independent enumeration of 26,492 speed-bounded paths matched both the maximum and the confirmed identities in 144 synthetic cases. Adding a speed limit lowered 12 maxima and raised the confirmed count in 16 cases. An independent mixed-integer model with continuous positions gave the same maximum in 96 further cases.

Across 176 shaft windows [15], each held-out record used the larger peak sampled speed from the other two, rounded up to 0.1 rad/s. All endpoint pairs met their assigned limits. In record 1600, two of 19 windows contained an interior sample interval above the estimated 35.9 rad/s, although every individual angle lay in its allowed band. Applying a 25% margin before rounding gave 44.8 rad/s and contained every sampled interval in that record (Fig. 15B).

### 4. Impact

Reviewers can restrict the checklist to visible pieces. All 31 seven-reading blocks in the NIST record [9] varied and could span calibration sessions. Coal images [17], power data [18], clock pulses [19] and mineral balances [20] address complementary parts of a sorting audit.

### 5. Conclusions

Belt motion constrains contact. Identified outlets and bin weights constrain composition. Inspection counts assume reliable IDs and equal costs. Plant comparisons require complete measured batches and the executed policy.

### References

[1] Intelligent Coal–Gangue Sorting via Data-Driven GDRCA: Spatiotemporal NMS and Generative Few-Shot Augmentation. Project manuscript supplied for the software design, undated.

[2] Wang P, Ma H, Zhang Y, Cao X, Wu X, Wei X, Zhou W. Trajectory planning for coal gangue sorting robot tracking fast-mass target under multiple constraints. Sensors. 2023, 23, 4412. [10.3390/s23094412](https://doi.org/10.3390/s23094412)

[3] Han SD, Feng SW, Yu J. Toward fast and optimal robotic pick-and-place on a moving conveyor. IEEE Robotics and Automation Letters. 2020, 5, 446–453. [10.1109/LRA.2019.2961605](https://doi.org/10.1109/LRA.2019.2961605)

[4] Zhang Y, Sun P, Jiang Y, et al. ByteTrack: Multi-object tracking by associating every detection box. European Conference on Computer Vision. 2022. [10.1007/978-3-031-20047-2_1](https://doi.org/10.1007/978-3-031-20047-2_1)

[5] Coleman D, Șucan IA, Chitta S, Correll N. Reducing the barrier to entry of complex robotic software: A MoveIt! case study. Journal of Software Engineering for Robotics. 2014, 5, 3–16. [10.6092/JOSER_2014_05_01_p3](https://doi.org/10.6092/JOSER_2014_05_01_p3)

[6] Lin TY, Maire M, Belongie S, et al. Microsoft COCO: Common objects in context. European Conference on Computer Vision. 2014, 740–755. [10.1007/978-3-319-10602-1_48](https://doi.org/10.1007/978-3-319-10602-1_48)

[7] Kuhn HW. The Hungarian method for the assignment problem. Naval Research Logistics Quarterly. 1955, 2, 83–97. [10.1002/nav.3800020109](https://doi.org/10.1002/nav.3800020109)

[8] Berge C. Two theorems in graph theory. Proceedings of the National Academy of Sciences of the United States of America. 1957, 43, 842–844. [10.1073/pnas.43.9.842](https://doi.org/10.1073/pnas.43.9.842)

[9] Heckert NA, Filliben JJ, Croarkin CM, et al. NIST/SEMATECH e-Handbook of Statistical Methods. Mass calibrations, §2.3.5.2.1. National Institute of Standards and Technology. [10.18434/M32189](https://doi.org/10.18434/M32189)

[10] Dinkelbach W. On nonlinear fractional programming. Management Science. 1967, 13, 492–498. [10.1287/mnsc.13.7.492](https://doi.org/10.1287/mnsc.13.7.492)

[11] Joint Committee for Guides in Metrology. Evaluation of measurement data. Guide to the expression of uncertainty in measurement. JCGM 100:2008, §§5.2.4 and F.1.2.3. [10.59161/JCGM100-2008E](https://doi.org/10.59161/JCGM100-2008E)

[12] Charnes A, Cooper WW. Programming with linear fractional functionals. Naval Research Logistics Quarterly. 1962, 9, 181–186. [10.1002/nav.3800090303](https://doi.org/10.1002/nav.3800090303)

[13] Buhrman H, de Wolf R. Complexity measures and decision tree complexity: a survey. Theoretical Computer Science. 2002, 288, 21–43. [10.1016/S0304-3975(01)00144-X](https://doi.org/10.1016/S0304-3975(01)00144-X)

[14] Zhang Z. A flexible new technique for camera calibration. IEEE Transactions on Pattern Analysis and Machine Intelligence. 2000, 22, 1330–1334. [10.1109/34.888718](https://doi.org/10.1109/34.888718)

[15] De Groote W, Van Hoecke S, Crevecoeur G. Prediction of follower jumps in cam-follower mechanisms: The benefit of using physics-inspired features in recurrent neural networks. Mechanical Systems and Signal Processing. 2022, 166, 108453. [10.1016/j.ymssp.2021.108453](https://doi.org/10.1016/j.ymssp.2021.108453)

[16] Dechter R, Meiri I, Pearl J. Temporal constraint networks. Artificial Intelligence. 1991, 49, 61–95. [10.1016/0004-3702(91)90006-6](https://doi.org/10.1016/0004-3702(91)90006-6)

[17] Lv Z, Fan Y, Sha T, et al. A large-scale open image dataset for deep learning-enabled intelligent sorting and analyzing of raw coal. Scientific Data. 2025, 12, 403. [10.1038/s41597-025-04719-0](https://doi.org/10.1038/s41597-025-04719-0)

[18] Gadaleta M, Berselli G, Pellicciari M, Grassia F. Extensive experimental investigation for the optimization of the energy consumption of a high payload industrial robot with open research dataset. Robotics and Computer-Integrated Manufacturing. 2021, 68, 102046. [10.1016/j.rcim.2020.102046](https://doi.org/10.1016/j.rcim.2020.102046)

[19] Elson J, Girod L, Estrin D. Fine-grained network time synchronization using reference broadcasts. ACM SIGOPS Operating Systems Review. 2002, 36 (SI), 147–163. [10.1145/844128.844143](https://doi.org/10.1145/844128.844143)

[20] Sadeghi M, Hodouin D, Bazin C. Mineral processing plant data reconciliation including mineral mass balance constraints. Minerals Engineering. 2018, 123, 117–127. [10.1016/j.mineng.2018.04.023](https://doi.org/10.1016/j.mineng.2018.04.023)

## Two batches weighed on one tare

The two six-second checklists and all four signed-off tree files are the ones issued for BLIND-06 and BLIND-07 in the previous demonstration. This separate synthetic study changes batch 07's D-first operator log to report D in reject at 5 s. Both D-first reviewers now report within limit and both A-first reviewers report an exceedance. The independent closing measurements below were constructed for this experiment. [Study builder](build_cohort_scale_cases.py), [manifest](cohort_scale_cases/session.json) and [operator log](cohort_scale_cases/logs.csv).

![Possible paired differences before and after a reference check, and their support under five-gram residuals](validation_figures/cohort_scale.png)

The limit is 3/5 and equality is within limit. In batch 06 the untagged product gangue weighs 9 kg and the scale indicates 6 kg for its coal piece K0. Batch 07 has 5 kg of fixed gangue, a gangue piece G0 indicating 3 kg, and 16/3 kg of independently weighed coal. With correction b in kg and zero residual their excess target masses above the threshold are −3b/5 and 2b/5. For any nonzero b, one checklist decision is correct per policy. At b = 0, both fractions equal the limit and D first is correct twice. Marginalizing the common correction separately in each batch gives the extra difference +2. The exact shared result retains only −2 and 0. [Comparison](cohort_scale_session/scale_comparisons.csv) and [exact correction regions](cohort_scale_session/scale_pair_regions.csv).

| Synthetic weighing condition | Compatible correction | Correct-batch differences, A first minus D first |
|---|---|---|
| Stated prior, zero residual | −20 through +20 g | −2 at zero, 0 elsewhere |
| Standard indicates 1.990 kg, reference 1.998–2.002 kg, zero residual | +8 through +12 g | 0 |
| Standard indicates and independently weighs exactly 2 kg, zero residual | 0 g | −2 |
| Stated prior and independent ±5 g residuals | −20 through +20 g | +2 is attainable strictly between −5 and +5 g. At either endpoint the options are −2 and 0. Outside that band only 0 remains. |
| Standard indicates 1.985 kg, reference 2 kg, ±5 g residuals | +10 through +20 g | 0 |
| Two exact 2 kg standards indicate 1.990 and 2.010 kg, zero residual | Empty intersection | Contradiction of 20 g. No cohort ranking. |

A matched [original-log control](cohort_scale_original_logs/scale_comparisons.csv) holds all scale, closing and checklist files fixed and restores the original D-first branch in batch 07. Both checklists then issue an exceedance in that batch. The session difference becomes +1 for b < 0 and −1 at or above zero. The zero-only D-first lead of two requires the two opposed decisions in each batch.

The [reference-check case](cohort_scale_positive_check/scale_constraints.csv), [individual error case](cohort_scale_residual/scale_pair_regions.csv), [checked residual case](cohort_scale_checked_residual/scale_comparisons.csv) and [conflict report](cohort_scale_conflict/audit.json) use the same logs. A separate [within-batch case](cohort_scale_within_batch/scale_comparisons.csv) links both K0 at 5.990 kg and G0 at 3.000 kg in batch 06. The fraction surplus is 0.006 − b/5 kg. Over the full ±20 g range its minimum is 0.002 kg. Shared weighing therefore confirms an exceedance, even though the individual mass ranges admit either grade.

At a fixed correction the independent piece ranges follow directly from the indications, residuals and any absolute mass measurements. For a batch with a mandatory product piece and strictly positive masses, each direction of the surplus extremum has a fixed preferred target status and outlet for the optional pieces. The extrema are affine between points where a residual bound meets an absolute bound. The algorithm checks each root, each clipping point and the intervening open intervals using exact rational arithmetic. If every outlet is optional, an admissible singleton suffices to decide which threshold directions are possible and an empty product is separately attainable. Across batches the audit updates contributions whenever a final class changes. Each reported endpoint has a compatible correction.

The independent verifier enumerates complete outlet, label and endpoint-mass assignments, including clipped readings and unknown positive masses. It takes roots of each individual assignment before comparing their union to the software. Across 190 synthetic cohorts (380 batches) it checked 1,114 correction values or interval representatives, 2,562 batch-class comparisons and 380 extrema witnesses. Ten deliberately close-root cases include coincident roots and roots one quintillionth of a kilogram apart. These counts measure deterministic agreement within the declared model. [Verification code](cohort_scale_study.py) and [counts](cohort_scale_results/summary.json).

## Recorded tare resets and coupled batch grades

A scale log declares which readings shared the same tare. In [the matched cases](retare_cases/reset.json) the roster, four issued trees, original review logs and closing inventory are identical across the one-tare, reset and reference-standard comparisons. Both D-first reviews record a within-limit decision, and both A-first reviews record an exceedance. Each individual mass lies in the intersection of its independently supplied interval and the indicated reading plus its session correction and bounded individual error. Every correction, strict boundary and decimal input is represented exactly.

| Two-batch condition | Attainable A-first minus D-first correct decisions |
| --- | --- |
| One unchanged tare | −2 or 0 |
| Recorded reset between the batches | −2, 0 or +2 |
| Separate reference checks fix the two corrections at −10 g and +10 g | +2 |
| Both corrections fixed at +10 g | 0 |
| Opposing checks assigned to one tare | Conflicting constraints 20 g apart. No score is issued. |

The [spanning-batch case](retare_cases/spanning_after_check.json) puts coal K0 on the first tare and gangue G0 on the second. At a 60% product threshold, batch 06 has signed surplus 0.006 + 2y/5 − 3x/5 kg and batch 07 has 2y/5 kg, where x and y are the two offsets in kilograms. A post-reset reference fixes y at 0.010 kg. Both batches exceed the limit when x < 1/60 kg. At equality or above it only batch 07 exceeds the limit. The released equality and 16 g cases exercise both sides using independently supplied masses on K0.

The audit groups batches by shared session identifiers. A single session is solved using a one-dimensional sweep. For spanning batches, the software divides the admissible correction box at mass-clipping points, derives affine inequalities for the attainable closing grades and solves them by rational elimination with open and closed half-spaces. It then adds the scores from independent groups. Each attainable difference has one witness. The optional work budget limits coupled searches and makes incomplete output an error.

The [independent study](retare_study.py) computes each physical assignment separately at the endpoints of the piece masses and examines all faces, edges and vertices in a two-dimensional arrangement of zero-surplus lines. Across 64 reproducibly generated cohorts (144 batches), it examined 11,053 correction vectors and independently checked all 226 published score witnesses. A second oracle enumerates closed-polytope vertices in one to three dimensions and independently checks strict feasibility. The two methods agreed on 153 systems, including equality faces and intervals only 10⁻¹⁸ kg wide. The independent checks are deterministic, synthetic and share the audit input format. The measured shaft experiment is separate. All source hashes, assumptions and component outputs are recorded in [shaft measurement provenance](shaft_measurement/origin.json) and [pooled results](shaft_results/pooled.csv).

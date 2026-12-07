# GangueReplay

GangueReplay is an offline Python tool for tracing how coal, gangue and debris detections become time-limited reservations for a single conveyor sorting arm. Use it to examine which objects miss the pick window, which tracks competed for the same arm, and how often a change of ordering changes modelled contact. The software accepts detector outputs. The demonstration needs only a CPU and the Python standard library.

The outlet review commands connect the replay to the independently observed bin and product gangue fraction. A reviewer facing a shift deadline can export a checklist with explicit decisions and deferred batches.

A batch may span a tare reset on the same scale. Each check weight constrains only readings taken during its own tare session. The examples below compare two checklists against the same handover log and report a feasible set of scale corrections for each attainable difference in correct decisions.

## Author and citation

**Hui Wang**  
College of Computer Science and Technology (College of Data Science), Taiyuan University of Technology, Taiyuan, Shanxi  
<huiwang202612@163.com>

Wang, H. *GangueReplay* (v0.25.0) [Computer software]. Zenodo. [https://doi.org/10.5281/zenodo.24943145](https://doi.org/10.5281/zenodo.24943145)

The [all-versions DOI](https://doi.org/10.5281/zenodo.24943144) links to the latest release. Machine-readable citation metadata is available in [CITATION.cff](CITATION.cff).

## Audit a documented tare reset

A scale may serve several batches before and after the operator re-zeros it. Group each physical piece reading by its recorded tare session. The same scale identifier may appear in both sessions. One batch may contain pieces from both. A standard constrains only the session in which it was weighed. Use the scale log to assign session IDs. An unexplained difference between standards is insufficient evidence of a reset.

After installing the offline wheel, run these commands from the release root.

```bash
python -m ganguereplay audit-reviews examples/retare_cases/opposite_checks.json audit-reset
python -m ganguereplay audit-reviews examples/retare_cases/spanning_after_check.json audit-spanning
python examples/retare_study.py verify-retare
```

The manifest format is `ganguereplay-review-audit-3`. Its `closing_scale` JSON contains a `sessions` array. Each entry uses the [single-session fields](examples/cohort_scale_cases/scale_session.json) for a unique session ID, scale ID, source, additive correction interval, optional bounded per-reading error, optional check weights and one or more enrolled piece indications. The [two-session example](examples/retare_cases/scale_spanning_after_check.json) includes a batch that crosses the reset. Masses are in kilograms. Decimal strings and rational strings such as `"1/60"` preserve exact values. Each `(run_id, object_id)` can have one indication. The independent closing inventory can also provide an absolute mass interval on that piece. Format 2 remains available for the full one-dimensional correction-region table.

Read `retare_comparisons.csv` for the full set of attainable differences in correct decisions by the deadline (right policy minus left). A missing integer between the reported extremes is unattainable. Each row in `retare_witnesses.csv` gives a feasible correction vector for one attainable score difference and the contribution from each connected group of batches. `tare_sessions.csv`, `tare_constraints.csv` and `tare_readings.csv` trace those offsets to the recorded instrument and source. Incompatible checks identify a session and two constraints. The audit retains reviewer paths and leaves the comparison empty. An exceedance means strictly above the stated limit. Equality belongs to the within-limit grade.

A constant offset applies within each declared session. Correlated drift across resets, gain error and inferred reset times require other models. Large linked groups may be computationally expensive. The optional positive integer `search_budget` in the scale JSON limits the multidimensional search (default 1,000,000 work units). An exhausted search returns an error before writing any audit results. Separate groups can be combined without enumerating their Cartesian product. Details and independent checks are in [validation notes](examples/validation_notes.md).

## Quick start

After extracting the archive, open the directory containing this README and run the commands below with Python 3.10 or later. In `examples/conflict`, two pieces of gangue compete for one arm. In `examples/encoder_slowdown`, an independent displacement record checks the predicted pick position. In `examples/async_delivery`, the first frame arrives after the next two. Run the buffer and drop-stale examples below to compare the two delivery rules. The file `frame_timing.csv` records when each frame was captured, when detection finished and when the tracker used it. If individual boxes have identity annotations, use the object ID in `observation_evidence.csv` to trace a box through tracking, reservation and geometric contact. The `examples/outlet_trace` run also checks the final outlet and reports the reject fraction by count and by mass. With continuous active-power readings and controller start and end times, use `power-audit` to calculate imported and returned energy over each cycle and locate gaps in coverage. If the camera, detector or meter uses a different clock, declare the clock domains in `clock_map.json` and supply paired synchronization pulses. The sorting, outlet and power examples use synthetic data. Separately, `examples/host_clock_measurement` contains 81 sets of clock readings measured on a Linux host. For pixel detections, use `calibrate-plane` to fit or check a calibration matrix against surveyed belt landmarks, then test it against the specified error limit using independent held-out points. The corner measurements from five published calibration-board photographs and their provenance are in `examples/plane_board`.

For drive-encoder data, record each sample time, the time the controller received the reading and the cumulative displacement in `drive_encoder.csv`. Replay the same scene in feedback and constant-speed modes, then compare the results with independent position and outlet records.

If the independent encoder has a gap at contact time, open `reference_coverage/contacts.csv` for the scheduling policy of interest. It lists the confirmed and possible targets for each contact. The companion `objects.csv` records whether each piece had cleared the pick window by the end of the recording.

When several reservations could select the same piece, consult `joint_geometry/summary.json`. It reports the number of individually confirmed targets, the count attained on one shared trajectory and an upper bound on the maximum. Use `verify-joint` to check each credited contact against the original data.

If net weights are available for both bins in a batch, run `python -m ganguereplay outlets examples/outlet_weighed out-weighed` to check the gangue fraction in the product and the coal lost to the reject bin.

Run `python -m ganguereplay outlets examples/mass_boundary out-boundary` to see how weighing uncertainty affects the outlet result. The attainable endpoints for the gangue mass fraction in the product are 59.88% and 70.06%. Each endpoint includes piece-level masses and destinations for independent recalculation. See “When an individual piece has a weighing interval” for four comparison cases.

Use `scale_offset.json` to identify pieces weighed on the same scale. Readings from a reference weight can narrow the set of possible destinations. Run `python -m ganguereplay outlets examples/scale_checked out-checked` for an example that combines one bin weight with a reference weight.

Use `plan-outlet-checks` to decide whether the gangue mass fraction in the product exceeds a specified limit. In the six-piece synthetic example with a 60% limit, check C first. Check D next if C entered the product bin, or A if C entered the reject bin. Open `checklist.csv` in a spreadsheet to follow the branches.

Use `--times` to supply footage retrieval and piece-identification times when each source needs to be opened only once per session. The report gives both the fewest checks required and the shortest worst-case review time. Add `--review-log` to compare active work, waiting and total elapsed time in a recorded review.

If the operating condition is unknown at the start of a review, specify a complete timing profile for each plausible condition in `session_scenarios.json`. The checklist selects the next piece using the observed outlet. The report gives its worst-case duration under each condition. The timing audit identifies the first step at which the observations rule out every declared condition.

Use `--observe-times` to let measured durations inform the next choice. Use `--resume-log` to continue from work another reviewer has already completed. See “Choosing the next check using observations already made” for two runnable examples.

Use `--total-times` when only start and end times are available. Use `--ready-source` when only certain footage sources record when the footage became readable. Four example commands appear below.

Use `--capture-costs` to include the time spent recording timestamps. The comparison command below reports the worst-case active time for each of three recording rules.

When a handover deadline limits review time, use `plan-deadline` with `--priorities` to set weights and minimum coverage counts for above-limit, within-limit and empty-product outcomes. The example shows whether to check A or D first with six seconds available and how soon both coverage targets can be met.

Use `audit-reviews` to compare an issued checklist with the operator log and independent closing weights. For each batch, the report identifies misread outlets, late decisions, missing records and gangue fractions that the closing evidence leaves unresolved.

Add `--all-batches` to `audit-reviews` to include batches with incomplete closing weights or outlet records. The report lists the attainable differences in correct decisions across the full cohort and identifies the batch whose reweighing would narrow that range most.

When several batches share one scale without a tare reset, the version 2 audit manifest accepts reference-weight readings, a common correction and a per-reading error bound. The report shows which corrections change the checklist ranking and identifies conflicting weighing evidence.

[Extended validation notes and figures](examples/validation_notes.md) collect the detailed tests supporting the manuscript.

## Install and replay

The wheel in the ZIP can be installed without network access. Run each output command with a new destination path.

```text
python -m pip install --no-index --no-deps dist/ganguereplay-0.25.0-py3-none-any.whl
python -m ganguereplay replay examples/conflict my-replay
python -m ganguereplay demo my-demo --seed 17 --objects 24 --regime burst
python -m ganguereplay replay examples/encoder_slowdown my-encoder-run
python -m ganguereplay replay examples/outlet_trace my-outlet-replay
python -m ganguereplay outlets examples/outlet_trace my-outlets
python examples/outlet_mask_study.py my-outlet-masks
python -m ganguereplay replay examples/async_delivery my-buffer --frame-delivery buffer
python -m ganguereplay replay examples/async_delivery my-drop --frame-delivery drop_stale
python examples/delivery_study.py my-delivery-study
python -m ganguereplay study my-study --seeds 20 --objects 80 --compare-association
python examples/summarize_study.py my-study/paired.csv
python examples/crowding_study.py my-crowding --seeds 100
python examples/encoder_sweep.py my-encoder-sweep.csv
python -m ganguereplay telemetry examples/current_fixture.csv my-cycles.csv --max-gap-s 0.25
python -m ganguereplay power-audit examples/power_cycles/meter.csv examples/power_cycles/cycles.csv my-power-run
python examples/power_study.py my-power-study
python -m ganguereplay replay examples/clock_offset my-clock-replay
python -m ganguereplay replay examples/clock_deadline my-late --clock-scenario latest
python -m ganguereplay align-clocks examples/clock_power my-aligned-input
python -m ganguereplay power-audit my-aligned-input/meter.csv my-aligned-input/cycles.csv my-aligned-power
python -m ganguereplay replay examples/plane_conflict my-plane-run --input-space pixels
python examples/geometry_study.py verify my-plane-study
python -m ganguereplay replay examples/drive_slowdown my-drive-run
python -m ganguereplay replay examples/drive_slowdown my-fixed-run --motion nominal
python examples/motion_study.py my-motion-study
python examples/shaft_study.py verify my-shaft-study
python -m ganguereplay replay examples/reference_gap my-gap-evidence
python -m ganguereplay replay examples/reference_full my-full-evidence --audit-coverage
python examples/coverage_study.py my-coverage-study
python -m ganguereplay replay examples/joint_repeat my-joint
python -m ganguereplay verify-joint examples/joint_repeat my-joint --policy deadline --recompute
python examples/joint_study.py my-joint-study
python -m unittest discover -s tests -v
```

For editable development, install from the source directory with `python -m pip install -e .` in an environment with setuptools available. Runtime support is declared for Python 3.10+ and was exercised on Linux with CPython 3.12.16. No driver, GPU, internet service or detector weights are required to replay a run. Building a new wheel uses setuptools and wheel.

### Which outlet record should be inspected next?

For a recorded, complete batch, `plan-outlet-checks` classifies the target mass fraction of the product bin against an inclusive upper limit supplied by the user. The target classes come from `config.json`. The input is the passage ledger `truth.csv` with run ID and piece masses, plus any available `outlets.csv`, bin weighing or scale configuration. The planner also works for a terminal-only run with no camera frames. Source events keep their original status. Each proposed inspection assumes an independent, conclusive identification of one whole piece at either terminal outlet. By default each new check counts once. A supplied time profile adds source opening and branch-specific reading costs.

```text
python -m ganguereplay plan-outlet-checks examples/inspection_adaptive out-plan --limit 3/5
python -m ganguereplay plan-outlet-checks examples/inspection_adaptive out-follow --limit 3/5 --reviewed-product C
python -m ganguereplay plan-outlet-checks examples/scale_split out-accessible --limit 0.65 --inspect-id G4
python -m ganguereplay plan-outlet-checks examples/mass_composition out-reweigh --limit 0.60
python examples/inspection_study.py out-independent
```

Start at step 1 of `checklist.csv`. Follow `if_product` or `if_reject` to the next numbered row after independently identifying that piece. A conclusion reports **at or below**, **above**, or **empty product**. When returning to a case, enter previously checked IDs with repeatable `--reviewed-product` and `--reviewed-reject`. A direct contradiction with an unambiguous prior observation is reported with the ID. A new independent observation can settle a formerly missing or conflicting tag. By default all cohort IDs are accessible. Repeat `--inspect-id` to name only those accessible for new inspection. Existing evidence and previous checks apply even when an ID is unavailable for a new check.

`plan.json` records the exact threshold, confirmed observations, permissible IDs, and the minimum worst-case number of **additional** checks. Ties use object ID order. At each node `feasible_assignments` counts distinct compatible outlet assignments, and `bounds` gives the attainable minimum and maximum product share with a separate empty-bin flag. These counts describe possibilities, with no probabilities attached. For a limit supplied as 3/5, a share of exactly 3/5 satisfies the limit. Select target labels and the decision limit for the actual material and purpose.

| Status | Interpretation |
|---|---|
| `decided` | Current evidence determines one of the three outcomes. Zero further checks. |
| `plan_found` | The numbered checklist guarantees a decision for every feasible result of the specified inspections. |
| `unresolvable_by_outlet_checks` | At least two outcomes share an identical accessible outlet signature. The detail contains the signature and exact endpoint explanations. Conditional checks shown in this certificate describe a possible branch. |
| `infeasible` or `incomplete_masses` | No compatible batch exists, or a required piece mass is missing. Inspect the reason or IDs. |
| `plan_budget_exhausted` or `balance_budget_exhausted` | The search stopped. The minimum depth and tree remain unset. `--plan-budget` caps distinct conditional balances, counting the root. `--balance-budget` caps transitions in each balance. |

The six-piece example has 8 compatible splits and a 60% illustrative limit. First inspect C. If C entered product, inspect D. If C entered reject, inspect A. Two checks always decide. The minimum fixed checklist chosen in advance has three entries. The archive lists all eight splits and a counterexample for each of the six possible fixed pairs in `examples/inspection_results/`. The adaptive advantage for this batch occurs at limits from 3/5 inclusive to 7/11 exclusive.

In `mass_composition` every piece has a fixed outlet, but the allowed product gangue share runs from 295/501 to 305/501. With an exact product net of 10.02 kg and only G1 contributing gangue, the share is at most 60% precisely when G1 weighs at most 6.012 kg. `detail.sufficient_mass_check` gives the equivalent mass cutoff when the whole routing and a positive product net are fixed, using the constituent group with fewer pieces. For target pieces the sum must be at or below the cutoff. For non-target pieces it must be at or above it. This is a sufficient measurement for the indicated branch. An independent mass interval that straddles the cutoff can leave both outcomes possible. Inspect `examples/inspection_results/reweigh.csv` for four synthetic reweighings.

The planner applies iterative depth-limited search to exact, conditioned material balances. Both answers to each proposed query must work. In the worst case the number of partial assignments grows exponentially with the number of inspectable pieces. An excluded or fallible observation, a split piece or an unrecorded outlet changes the problem. The supplied tests use synthetic routing labels and do not estimate identification error or inspection time on a plant.



### Minimize the time needed to review a batch

A time profile assigns nonnegative seconds to opening each evidence source and to identifying each possible outlet. Name the profile with `--times` to enable timing. A source stays open for the rest of the review session. Its opening time is charged once on each branch where it is used. Previously confirmed object IDs and currently open sources are independent inputs. All durations refer to one reviewer working sequentially. Specify upper time bounds if the result will be compared to a time allowance.

```text
python -m ganguereplay plan-outlet-checks examples/inspection_adaptive out-timed --limit 3/5 --times examples/inspection_adaptive/inspection_times.json --time-limit-s 9
python -m ganguereplay plan-outlet-checks examples/inspection_adaptive out-two --limit 3/5 --times examples/inspection_adaptive/inspection_times.json --max-checks 2
python -m ganguereplay plan-outlet-checks examples/inspection_adaptive out-warm --limit 3/5 --times examples/inspection_adaptive/inspection_times.json --opened-source archive
python examples/inspection_time_study.py out-time-verification
```

The JSON fields are `run_id`, `source` (provenance), `open_s` (source ID to opening time) and `checks` (object ID to `source_id`, `product_s` and `reject_s`). The example provides every duration for A–D. The two other objects have established outlets. Provide both durations for each remaining accessible ID that could enter either bin. An omitted cost gives `incomplete_inspection_times` and names the missing IDs. Use `--inspect-id` to explicitly restrict access. Decimal and fractional seconds are exact. Zero durations and zero budgets are accepted. The CSV and JSON use reduced rational strings for exact times.

The example uses an illustrative 60% maximum target mass fraction. The local clip takes 3 s to open, the archive 12 s, and each identification 2 s. The best two-check strategy starts with C and needs up to 19 s. Starting with B keeps every inspection on the local clip and needs up to three checks and 9 s. If the archive is already open, checking C first gives 7 s. With an archive-opening time of 2 s the two strategies tie in time, and the shallower one is selected. The second supplied profile makes D more expensive to recognize in reject. Its fastest tree starts with D. Both examples use synthetic inputs.

| Output field | Meaning |
|---|---|
| `minimum_worst_case_checks` | Fewest additional inspections that guarantee a decision. A time-minimizing tree can use more. |
| `time_frontier` | Nondominated pairs of worst-case checks and seconds through the reported check depth. To select a shallower point, rerun with `--max-checks`. |
| `minimum_worst_case_s`, `selected_worst_case_checks` | Fastest guaranteed active review time under the supplied check cap and the depth of its selected tree. Equal times favour fewer checks, then sorted object ID for ties at a node. |
| `time_limit_verdict`, `time_margin_s` | With `--time-limit-s`, equality meets the limit. The margin is allowance minus the selected maximum duration. Human breaks and queues are excluded from the time model. |
| `frontier_complete_through_checks` | Largest cap through which the reported frontier is certified, up to the number of initially informative accessible IDs. |
| `verified_worst_case_s`, `verified_tree` | A fully checked feasible policy retained after a computational limit. A sufficient policy can establish `met_by_verified_plan`. An overlong partial-search result leaves the time verdict undetermined. |

`--max-checks` is a hard per-path cap on additional observations. `--plan-budget` limits the solver's number of distinct conditional material balances. `--balance-budget` limits the individual balances. When no policy fits the requested depth, the status is `no_plan_within_check_cap`; a proof of ambiguous outcomes despite full accessible labels is reported as `unresolvable_by_outlet_checks`. Reports without a proven optimum leave `minimum_worst_case_s` unset. Each CSV row includes the source, opening and per-outlet read times, elapsed active time on arrival, and the worst time still needed. A policy retained under a solver limit uses `verified_checklist.csv`.

#### Compare a completed or partial review log

A separate CSV can record a real review on a single session clock. All times are nonnegative seconds from session start. Required columns are `run_id,object_id,outlet,start_s,ready_s,end_s`. Start marks the request, ready marks source availability, and end marks the completed independent identification. Rows must be ordered and nonoverlapping. Attach the file with `--review-log`. Log rows are used only after the plan has been selected.

```text
python -m ganguereplay plan-outlet-checks examples/inspection_adaptive out-audit --limit 3/5 --times examples/inspection_adaptive/inspection_times.json --time-limit-s 9 --review-log examples/inspection_adaptive/review_with_pause.csv
```

`timing_steps.csv` compares each matched row's opening and reading times with the allowance for that specific branch. `timing_audit.json` reports matched active work, waiting since session start and elapsed time through the last matched identification. A complete log receives a decision and the two time-limit comparisons. An unfinished log names the next object. An off-checklist log identifies the first mismatch and retains only the matched prefix for comparison. Overlapping times or a different run are rejected.

The illustrative pause log uses 9 s of work plus a 2 s pause, so the third identification finishes at 11 s. In `review_overrun.csv` the reviewer finishes at 9 s, but the first source opening and the second identification each exceed their allowances by 1 s. These two synthetic traces can be replaced with independent observations to test a site's time assumptions.

The timed solver builds complete layers of conditional material balances. For each candidate object it combines the product and reject frontiers at a common remaining depth cap. A parent's worst time is its opening cost plus the larger of each branch's reading and continuation times. Previously opened sources are recovered from the path. Exponentially many partial assignments are possible. The solver retains exact lower-depth results when interrupted. The research script enumerates complete small trees independently, then verifies exact departure points with separate deadline tests in batches of up to nine pieces.



### Plan when the session's timing condition is unknown

One workstation may open archived footage slowly while another takes longer to identify a piece. Give each plausible condition a name and a complete set of duration bounds in seconds. The same condition applies throughout a session. Each bound may be attained within its named condition. The reviewer follows one common checklist and can choose the next object after seeing the previous outlet. Recorded stopwatch readings can be audited afterwards.

From the installed project's root, run these commands with fresh output directories.

```text
cd examples/inspection_adaptive
python -m ganguereplay plan-outlet-checks . out-common --limit 3/5 --times session_scenarios.json --time-limit-s 13
python -m ganguereplay plan-outlet-checks . out-mixed --limit 3/5 --times session_scenarios.json --time-limit-s 13 --review-log review_mixed.csv
```

The top-level fields are `run_id`, `source` (provenance) and `scenarios`. Inside each named scenario, `open_s` and `checks` use the single-profile schema above. All scenarios must refer to the same physical source IDs and give the same object-to-source mapping. An object already identified by the batch evidence needs no cost. A previously confirmed outlet and a source already open remain separate facts. Fractional and decimal seconds, zero times, a singleton scenario and checks restricted by ID are supported. An example with outcome-specific bounds is in `branch_scenarios.json`.

| Result | Where to read it |
|---|---|
| First object, next ID under either outlet, latest active completion time from session start | `checklist.csv` and the selected tree in `plan.json` |
| Elapsed, opening, reading and worst remaining time for each named condition at each step | `scenario_times.csv`, joined to the checklist by `step` |
| One attainable worst branch per condition, including all IDs, outlets and the final decision | `scenario_witnesses` in `plan.json` |
| Optimal duration if the condition is known in advance, one common policy, and an upper bound combining all component maxima | `scenario_comparison` in `plan.json` |
| Conditions compatible with every matched step, and first row at which all conditions have failed | `timing_audit.json`; `timing_steps.csv` shows each step for each condition |

In the six-piece worked batch, a slow-retrieval condition allows 12 s to open the archive, 3 s to open the local clip and 2 s to read any object. A slow-reading condition allows 1 s to open either clip and 4 s per reading. The respective optimum times with the condition known are 9 and 10 s. Without advance knowledge the best common policy starts with B and takes up to 13 s. Applying every component maximum to the same session gives 15 s. In the mixed trace the first opening (3 s) rules out the slow-reading condition. The second reading (4 s) rules out slow retrieval. The two identifications finish in 9 s. The recorded routing still yields a conclusion. A real review outside all declared bounds is evidence to reassess the timing inputs.

At a terminal set of outlet observations the cost for one condition is the sum of its reading times and the one-time cost of each newly opened source. The sum depends on the observed IDs and outlets, so the planner may cache each set regardless of the order of checks. Terminal nodes receive the largest of these whole-path totals. At each earlier node the two possible outlet branches must both fit the remaining check cap. The solver chooses the ID with the smallest larger child total. This gives the exact fixed-scenario optimum at each completed depth and excludes elapsed-time-dependent decisions. The number of material-balance states can grow exponentially. Pricing several scenarios increases the work per state.

`scenario_comparison.through_checks` states the range of depths covered by all three numbers. On a computational limit, the verified policy remains usable when one was found. Its files are `verified_checklist.csv` and `verified_scenario_times.csv`. A lower bound calculated only through a shallower depth does not establish a global lower bound at larger depths. Wall-clock waits are recorded separately from the active-time deadline. Calibration or a real deployment needs bounds representative of entire review sessions, trustworthy outlet IDs and a complete batch. Conditions that change in mid-session require a different model.

From the project root run `python examples/session_scenario_study.py scenario-verification` to reproduce independent full-tree enumeration, deadline feasibility and trace checks. The Python entry point accepts either a mapping, an `InspectionScenarios` instance or the result of `load_inspection_times(path)` in the existing `timing=` argument to `plan_outlet_checks`.

## Audit two checklists when the final weights share one scale

A single tare correction may apply to selected pieces in several batches. The version-2 audit manifest names an independent closing-scale JSON file. Run the usual command from the extracted release root. Both the command-line entry point and `audit_reviews(manifest_path)` recognize the schema and include every declared batch.

```text
python -m ganguereplay audit-reviews examples/cohort_scale_cases/session.json audit-scale
python -m ganguereplay audit-reviews examples/cohort_scale_cases/positive_check.json audit-checked
python -m ganguereplay audit-reviews examples/cohort_scale_cases/residual.json audit-residual
python examples/cohort_scale_study.py verify-scale-cohort
```

Start with the [two-batch manifest](examples/cohort_scale_cases/session.json), [closing-scale record](examples/cohort_scale_cases/scale_session.json) and [independent closing inventory](examples/cohort_scale_cases/closing.csv). Set the manifest format to `ganguereplay-review-audit-2` and supply `closing_scale` as a distinct JSON file beside the roster, operator log and final inventory. The scale record requires `session_id`, `scale_id`, `source`, `correction_kg` (an ordered closed interval) and a nonempty `readings` list with unique `run_id`, `object_id` and positive `indicated_kg`. Enter scale quantities as decimal kg. The optional nonnegative `repeatability_kg` defaults to zero. Each optional check has a unique `check_id`, positive `indicated_kg` and independent closed `reference_kg` interval. The displayed sign convention is **true mass = indicated mass + common correction + individual residual**. The residual can vary independently between readings within ±repeatability, including reference checks.

Closing CSV masses for a listed piece are independent absolute bounds on its true mass. Leave them blank when the scale session supplies the only weight. An absolute mass or calibration check can narrow the common correction for every batch. Effective masses must remain strictly positive throughout the admissible range. Other pieces keep the ordinary incomplete-inventory rules for missing outlets, labels or masses. All pieces must have independent roster entries. The model is for one unchanged tare and one shared additive correction. Re-taring mid-session, proportional drift or correlated residuals require different information.

| File | What to inspect |
|---|---|
| `audit.json` | Read `shared_scale.status` first. A feasible session gives the admissible correction interval. For conflicting evidence the report retains the two binding constraints, their separation in kg and the frozen action traces. |
| `scale_comparisons.csv` | For each ordered pair in manifest order, `attainable_differences` lists the exact totals of correct decisions by the deadline, right minus left. Rates divide by all enrolled batches. Two sensitivity columns relax the correction separately for each piece or each batch. Example corrections attain the minimum and maximum. |
| `scale_pair_regions.csv` | Each row gives the exact correction interval and which differences it admits. The interval flags specify endpoint inclusion. `difference_stride` is zero for a single total. Read the union across rows when the correction is unknown. |
| `scale_batch_regions.csv` | Follow one batch across the correction range. The final classes apply throughout each row. The signed mass-surplus bounds and attainment flags refer to its specified sample correction. |
| `scale_constraints.csv` and `scale_readings.csv` | Trace the admitted session range to the initial declaration, reference checks and absolute piece measurements. Marginal bounds describe one piece at a time. |
| `batch_reviews.csv` and `review_steps.csv` | Inspect the issued action, deadline, observed proof of completion and independent outlet agreement. Every policy follows its original operator log before the scale constraints are applied. |

The original independent-mass audit keeps its version-1 manifest and output formats. The included [independent benchmark](examples/cohort_scale_cases/independent.json) runs on both v0.23 and v0.24 with `--all-batches`. For the same two synthetic handovers it admits −2, 0 or +2. With one common correction and zero residual the possible differences are −2 and 0. An independent check restricting the correction to +8 through +12 g leaves a tie. With ±5 g individual residuals a +2 difference becomes possible again. A [matched control with the previous operator logs](examples/cohort_scale_cases/original_logs.json) reuses the same scale record and yields exactly −1 or +1. The [worked examples](examples/validation_notes.md) give exact boundary cases, check readings and a contradictory session.

## Compare all enrolled batches when the closing inventory is incomplete

Add `--all-batches` to an existing `audit-reviews` command. The signed difference counts correct decisions by the original deadline for the **right policy minus the left policy** in manifest order. The denominator is all enrolled batches. Policy actions still come only from the issued tree and the operator log. The final inventory is independent. From the extracted release root after installing the bundled wheel:

```text
python -m ganguereplay audit-reviews examples/review_cohort/disrupted.json audit-eight --all-batches
python -m ganguereplay audit-reviews examples/enrolled_cases/uncertain.json audit-two --all-batches
python -m ganguereplay audit-reviews examples/enrolled_cases/boundary.json audit-at-six --all-batches
python examples/enrolled_study.py verify-enrolled
```

The earlier six-file audit remains available without the flag. In extended mode, `audit.json` adds an `all_batches` member and the five ordinary CSV tables retain their earlier definitions. Code using the Python interface can call `ganguereplay.audit_reviews(manifest_path, all_batches=True)`.

| Additional table | Decision it supports |
|---|---|
| `all_batch_comparisons.csv` | Read `enrolled`, `legacy_gradeable`, `closing_class_determined` and the signed differences. All possible counts run from `difference_min` to `difference_max` in increments of `difference_stride`. A stride of zero denotes a single value. Divide each by `enrolled` for the paired rate difference. `tie_possible` and `orderings` give the feasible directions. |
| `closing_possibilities.csv` | For each independent roster, inspect the possible final classes and the lower and upper signed surplus of gangue mass among nonempty product allocations. `inf` and `-inf` denote unbounded endpoints. Endpoint flags distinguish attaining a value from approaching it. The empty-product outcome is separate. |
| `batch_pair_differences.csv` | Inspect the contributions a batch can make, conditional on each shared reference class. Endpoint witnesses show the common reference and the two possible binary scores. They describe compatible scores, not observed extra inspections. |
| `closing_followups.csv` | Each ambiguous batch is evaluated as the one whose final class could be learned. The table gives the remaining cohort differences for every answer and ranks informative queries by their guaranteed, then best-case, reduction in the number of possible integer differences. A blank rank means the answer cannot narrow the comparison. A listed item check is sufficient under the other recorded bounds. A blank check means the analyst must design the follow-up. |

A complete, independently defined incoming roster is essential. A missing outlet permits either bin, a missing closing label permits either target membership, and an unmeasured piece can have any strictly positive finite mass. A stated interval has inclusive endpoints. Independent per-piece intervals and outlet choices can vary freely across batches. Use this interpretation only when appropriate for the closing measurements. Separate per-piece ranges do not encode a common scale offset or a joint bin-weight constraint. Prior planning measurements, operator readings and fitted frequencies are never substituted for missing closing evidence.

For a nonempty product and limit L, compare the signed surplus `target_kg − L × product_kg` with zero. Positive values exceed the limit. Equality is within it. Each policy is graded against **the same** final class in a batch. An unsupported review suffix may remain unfinished or reach a class certified by a remaining leaf. A missing entire plan permits any class under this sensitivity convention. A known-empty active checklist has no reachable certified class. The reported possibilities are conditional on these assumptions and have no confidence level.

The disrupted eight-batch fixture includes two ambiguous final references. Both policies deferred on those batches, so both contribute zero regardless of the final class. The total difference is −2 or −1 over eight (−1/4 or −1/8 per batch). In the selected two-batch fixture the original comparison has no gradable batch. Reusing a single reference per batch yields exactly −1 or +1. The two policies agree in batch 07, so resolving its final class cannot alter the difference. In batch 06, weighing coal piece K0 below 6 kg favors A first and a mass at or above 6 kg favors D first. Measuring an interval from 5.99 to 6.01 kg still permits both results. These are synthetic cases. See the [unresolved two-batch manifest](examples/enrolled_cases/uncertain.json) and [validation notes](examples/validation_notes.md) for the complete branch and mass records.

## Check issued decisions against independent closing records

`audit-reviews` follows an already issued deadline checklist using the recorded inspections. It then grades what the reviewer could establish by the original cutoff against separately recorded final outlets, labels and masses. The unit of comparison is **one batch**. Both policies must start from comparable material evidence and timing conditions in that batch.

From the release root after installing the offline wheel:

```text
python -m ganguereplay audit-reviews examples/review_cohort/complete.json my-audit
python -m ganguereplay audit-reviews examples/review_cohort/disrupted.json my-disrupted
python examples/review_audit_study.py my-audit-check
```

Use the supplied [manifest](examples/review_cohort/complete.json) as a starting point. Paths resolve relative to its directory. The `format` is `ganguereplay-review-audit-1`. Record a source description and an ordered list of policy names. Each batch declares its unique run ID, fraction limit, target labels, original absolute deadline and a mapping from policy names to issued `deadline_plan.json` paths. Version 0.20 and 0.21 active tree formats are supported. A missing policy entry is allowed and reported. Include the optional `sha256` for each plan to check its file revision. Custody, the time of issuance and independent collection of the closing evidence must be documented at the site.

| Input | Required information |
|---|---|
| Roster CSV | `run_id,object_id` for every incoming piece. The standard `truth.csv` can supply these columns for one batch. Stable IDs join the three input files. |
| Operator log CSV | `run_id,policy,object_id,outlet,start_s,end_s`. Entries for each batch and policy are in execution order. Times are on one session clock. Optional `ready_s` and paired `work_start_s,work_end_s` retain administrative work. For a plan resumed from a previous review, supply the actions after its recorded handover time. |
| Independent closing CSV | `run_id,object_id,outlet,label` plus a positive `mass_kg` or positive endpoints `mass_low_kg,mass_high_kg`. When both formats have columns, fill only one per row. `product` and `reject` are the outlet names. Product labels and masses are needed for grading. All-reject inventories can establish an empty product bin without masses. Missing records and intervals spanning the inclusive limit remain ungraded. |

A missing step or an unexpected piece stops the policy replay at its observed prefix. Closing records never supply an unrecorded branch. A matched action ending exactly at the cutoff is on time. When outer work times are supplied, completion includes the outer end. Work recorded after an already reached terminal is shown separately in the step ledger. A later candidate in a priority plan can only be audited as an executable checklist if separately issued with its own deadline.

| Output | Interpretation |
|---|---|
| `reference_results.csv` | One independent composition decision or reason it remains unknown per batch; exact fraction bounds and missing piece IDs. |
| `batch_reviews.csv`, `review_steps.csv` | Issued decision, observed steps, final reference, grade, timing, disagreement by piece and the SHA-256 of each plan. A blank `correct_by_cutoff` means the result could not be observed or graded. |
| `policy_summary.csv` | Per policy and reference outcome, separate counts of correct decisions, wrong decisions, deliberate deferrals, late actions and missing support. Distinct denominators cover all independently decidable batches and only graded decisions. |
| `paired_comparisons.csv` | For each ordered pair, signed differences use **right policy minus left policy**. The fully observed count uses `both_known` pairs. The two bounds use all `gradeable` batches. Time comparisons use `timed_pairs`, where both policies reached an observed terminal. |
| `audit.json` | Full machine-readable result including manifest, roster, log, closing file and plan digests. The Python entry point is `ganguereplay.audit_reviews(manifest_path)`. |

For an observed result, a correct decision earns one, and an incorrect decision, explicit deferral or matched late step earns zero. For an unobserved suffix the log-only interval is initially [0,1]. If the closing reference class appears at no reachable classified leaf, even a favorable continuation cannot earn one. The checklist-informed upper bound is then zero. For each graded batch, subtract the left upper bound from the right lower bound, and the left lower bound from the right upper bound. Sum these endpoints. The intervals describe compatibility with the supplied records; they have no statistical confidence level. Field work should log each policy independently and retain all enrolled batches.

## Choose which outcomes to prioritize before the deadline

If a supervisor values identifying an above-limit routing more than clearing a within-limit routing, give the planner a batch-specific JSON file. Each weight credits **one distinct routing whose outcome is settled**. All admissible piece masses must support that outcome. The three outcomes are above the inclusive gangue limit, at or below it, and an empty product bin. A weight is a review preference. Estimating site frequencies or financial loss requires separate observations.

From the release root, with the wheel installed:

```text
cd examples/inspection_adaptive
python -m ganguereplay plan-deadline . my-six --limit 3/5 --times branch_scenarios.json --deadline-s 6 --priorities priority_above4.json
python -m ganguereplay plan-deadline . my-joint --limit 3/5 --times branch_scenarios.json --deadline-s 6 --priorities priority_joint.json --search-until-s 10
```

The second command uses the following rule (the source field is a free-text description).

```json
{
  "run_id": "SYNTHETIC-INSPECTION-01",
  "source": "Illustrative six-piece batch; no site loss data",
  "weights": {"above_limit": 4, "at_or_below_limit": 1, "empty_product": 1},
  "minimum_certified": {"above_limit": 3, "at_or_below_limit": 1}
}
```

Use nonnegative weights, with at least one positive. Exact fractional strings such as `"7/3"` are accepted. The optional minima are integers and default to zero. Every minimum must hold on **one checklist**, across the routings compatible with the handover evidence. A single batch review follows one path. The planner chooses the greatest weighted sum, breaks a tie by the number of routings classified and then by the earliest worst finish. `score_optimal` and `coverage_optimal` refer to these two different objectives.

In the two-station example at 6 s, inspecting D first classifies two above-limit and three at-or-below-limit routings. Inspecting A first classifies three above-limit routings alone. With the other two weights at one, D wins up to and including an above-limit weight of three. At four, A wins. The simultaneous minima in the second command cannot be met at 6 s. The earliest checklist that meets them starts with A and finishes by 9 s in either station.

| File | How to use it |
|---|---|
| `deadline_plan.json` | Read `priority_review` for status, limits, objective bounds, and whether the earliest time is proven. |
| `deadline_actions.csv`, `deadline_leaves.csv` | Follow the checklist selected for the requested deadline. Header-only tables mean no checklist satisfying the rule is available at this cutoff. |
| `priority_frontier.csv` | Compare attainable outcome counts and times. Read `selected_at_deadline`, `fits_requested_deadline` and `earliest_witness` before using a row. |
| `priority_actions.csv`, `priority_leaves.csv` | Follow the branches for a chosen `policy_id`. Extra time on a deferred leaf is relative to that policy’s `evaluated_cutoff_s`. |
| `priority_sensitivity.csv` | Read the exact ranges of above-limit weight for which each qualifying checklist wins at the original deadline. The other two weights and all minima stay fixed. An empty upper endpoint means unbounded. |

`--search-until-s` is an optional, inclusive absolute time measured from the original start. A later witness is listed separately. A new checklist for execution at that time can be generated with a new explicit `--deadline-s`. The public Python entry point is `plan_deadline_checks`; pass a `priorities` mapping or read a JSON rule with `read_priorities(path)`.

`--frontier-budget` limits the number of product/reject policy combinations examined (default 200000). The existing material and policy budgets also apply. An incomplete search may return a verified score and a conservative upper bound. A later feasible witness alone cannot prove the original cutoff infeasible or establish the earliest extension. In this case weight ranges are labelled `available_witnesses`. Inspect the underlying material and timing status if no plan is selected.

## Finish or defer a review before a hard deadline

Use `plan-deadline` when the reviewer must stop by a specified wall-clock time and some material routes may have to be left undecided. It selects the next traceable piece using the outlet observations available so far. The objective counts the distinct feasible assignments of pieces to the two bins that the checklist can classify by the cutoff. Its secondary objective minimizes the latest finish among policies with that coverage. An assignment is counted only when every admissible mass value and every other still-compatible assignment at that leaf give the same threshold decision. Routing counts have no assigned probabilities.

After the offline wheel installation, start in the release root:

```text
cd examples/inspection_adaptive
python -m ganguereplay plan-deadline . seven --limit 3/5 --times inspection_times.json --deadline-s 7
python -m ganguereplay plan-deadline . queue --limit 3/5 --times session_scenarios.json --deadline-s 11 --wait-s 1
python -m ganguereplay plan-deadline . handover --limit 3/5 --times inspection_times.json --deadline-s 7 --history deadline_early.csv --as-of-s 5
```

Open `deadline_actions.csv` for the next piece and the product/reject branches. In `deadline_leaves.csv`, match the outlets already checked. Each terminal row gives the number of compatible routings, lower and upper product fractions, whether an empty product is possible, and the latest finish. A `defer` row can also identify the earliest next whole check and the extra time needed to start it safely. A separate sufficient mass check appears when the weighing evidence supports one. The full graph, elapsed-time bounds for each named condition and budget status are in `deadline_plan.json`.

For the supplied six pieces with fixed opening/reading bounds and zero waiting, 5 s permits a decision for 3 of 8 assignments, starting with D. At 7 s, start with C to classify 6 of 8. At 9 s, start with B to cover all eight. At 7 s the unresolved leaf has C in reject and B in product. The possible product gangue fractions include 5/9 and 8/9. Checking D on the already-open clip requires up to a further 2 s. If the first two checks actually ended at 5 s, the third example command can already fit D by 7 s. If a handover has consumed the intervening 2 s, setting `--as-of-s 7` keeps the leaf deferred.

**Timing.** `--deadline-s` is measured from the beginning of the session. `--wait-s` is an independent upper bound on idle time before *each new check*, including the first. Its default is zero. Model the footage opening once per source and the two outcome-specific read times in `--times`. A new check is offered only if every possible outlet can finish by the inclusive cutoff in every compatible persistent condition. Holding a condition fixed across a branch preserves correlations between opening and reading. The planned tree branches on outlets and requests no additional timestamp. A reviewer who observes faster work can restart it with the actual log. Field operation requires a traceable closed batch, a common clock, open sources that remain available, and defensible bounds for upcoming work and waiting.

**Handover.** `--history` accepts `run_id,object_id,outlet,start_s,end_s` and an optional `ready_s`. The outer `work_start_s,work_end_s` pair from a costed-capture log charges the whole observed interval, including any bookkeeping. Where a requested intermediate timestamp exists, both physical phases can exclude inconsistent historical conditions. A missing marker supplies the total footage interval. Waiting does not exclude a physical condition. Time since the last event is charged through `--as-of-s`; without it, replanning begins at the final recorded work end. The future wait cap starts anew at that instant. Earlier evidence can also be declared using `--reviewed-product`, `--reviewed-reject` and `--opened-source`. These describe the starting state. Recorded checks, including repeat inspections, consume the session-wide `--max-checks` allowance.

**Reading an interrupted result.** A retained feasible tree gives `certified_assignments` as a lower bound. Read it with `coverage_upper_bound`, `coverage_optimal` and `search_complete`. A finished search reports equal bounds. If no timing condition survives a handover, the material evidence remains available, and an unresolved batch is deferred. If the handover arrives after the cutoff or the prior check count already exceeded the allowance, the material state is reported and prospective coverage is left blank. Neither state establishes when a past decision was first available.

The Python entry point is `plan_deadline_checks(truth, events, cfg, *, limit, timing, deadline_s, wait_s=0, history=(), as_of_s=None, ...)`. For the separate objective of minimizing active work for a complete check, including optional paid timestamps, use `plan-outlet-checks`.

Use the outlets already verified to find the next piece in `deadline_actions.csv`. Read the decision or remaining range in `deadline_leaves.csv`. At seven seconds, some outlet assignments remain unresolved. The outputs show which pieces can still be checked, the time needed for further checks and how much time has already been spent waiting.

## Deciding when to request a ready timestamp

A reviewer always records the start and end of footage access. On an equipped source the reviewer may also request the instant the picture first becomes readable. A request can occupy staff time. `--capture-costs` accepts upper bounds for one-time recorder setup before footage access and for recording the event after the outlet has been identified. The reviewer chooses the piece and the recording mode together, before observing its outlet, time or condition.

From the release root, install the included wheel, then run:

```text
cd examples/inspection_adaptive
python -m ganguereplay plan-outlet-checks . prices --limit 3/5 --times session_scenarios.json --capture-costs capture_local.json --compare-capture --time-limit-s 12
python -m ganguereplay plan-outlet-checks . plan --limit 3/5 --times session_scenarios.json --capture-costs capture_local.json --max-captures 1 --time-limit-s 12
python -m ganguereplay plan-outlet-checks . audit --limit 3/5 --times session_scenarios.json --capture-costs capture_local.json --review-log capture_pause.csv --time-limit-s 12
python -m ganguereplay plan-outlet-checks . handover --limit 3/5 --times session_scenarios.json --capture-costs capture_local.json --resume-log capture_missing.csv --max-captures 1 --time-limit-s 12
```

The comparison independently optimizes the next piece under three rules. `never` reads total footage time at all sources. `always` requests a ready event on each visit to an equipped source. `adaptive` chooses on each visit. For the six-piece example with zero setup and a 1 s recording bound at the local source, their respective worst active times are 13, 14 and 12 s. The adaptive policy starts with C and uses one request. For this batch, let b be the outstanding setup bound plus the per-request bound for the local source. The exact adaptive optimum is min(13, 11 + b) s. At b = 2 s the returned policy starts with B and needs no paid event. If the recorder is already set up, b includes only the per-request bound. These times use the synthetic example supplied with the package.

`capture_comparison.csv` gives the first action and time guarantee for each rule. In a regular plan `policy_nodes.csv` states which piece, mode, setup and recording bounds apply. `policy_transitions.csv` separates the largest feasible footage time from the whole step including operator work. `capture_witness.csv` contains an attaining trace in the actual audit input format. In a resumed plan this witness starts at zero for the remaining work. `plan.json` includes one feasible physical decomposition under a persistent condition. On the attaining path, the setup and recording times equal their declared bounds. They are constructed validation values.

**Cost file.** Use the same run ID as the timing profile. List equipped sources only. Each entry requires `setup_s` and `record_s`. Nonnegative rational strings, decimals and integers are supported. The example data file is `capture_local.json`:

```json
{"run_id":"SYNTHETIC-INSPECTION-01","source":"Synthetic operator-time bounds","sources":{"local":{"setup_s":0,"record_s":1}}}
```

A source stays armed after its first requested event, even if the middle timestamp is lost. An opened clip stays open. Declare the two starting conditions separately with repeatable `--armed-source` and `--opened-source`. `--capture-rule` selects one rule (default `adaptive`). `--max-captures` bounds requests along each complete path. Failed requests still count when resuming. `--max-checks` limits the number of identified pieces. Bounds on time, checks and requests supplied to `--resume-log` cover the whole session. In a fresh plan the limits apply from the supplied initial evidence.

**Measured work.** The priced log requires these ordered intervals on one clock. `work_start_s` begins recorder setup. `start_s` begins footage retrieval. Optional `ready_s` marks the first readable frame. `end_s` completes the outlet identification. `work_end_s` completes the bookkeeping. A row also gives `run_id,object_id,outlet,capture_mode`. Use `total` or `components` for the mode actually requested. Active time is work end minus work start. A gap before the first row or between rows is waiting. Each step contains active work only. For a total-only step with zero administrative work the outer timestamps equal the footage start and end. A placeholder ready time is unnecessary. The audit uses an incidental middle timestamp only when it was requested.

Following the policy reports `off_checklist` for a different piece or mode and `missing_ready` for a requested event that was lost on an otherwise matching step. Resume from the actual rows to preserve the material facts and replan from the remaining time and capture allowance. On a lost marker, total footage time still constrains the possible timing conditions. If a setup or recording bound is exceeded, the measured work is charged in full. Future time figures then depend on future steps respecting the stated limits, reported as `conditional_meets` or `conditional_exceeds` when a budget decision is possible. An exhausted physical timing model retains the material evidence and permits a count-only continuation. The regression fixtures include both situations.

The Python entry points are `plan_outlet_checks(..., capture_costs=costs, capture_rule="adaptive", max_captures=1)`, `audit_inspection_log(plan, rows)`, `resume_outlet_checks(..., history=rows, capture_costs=costs, ...)` and `compare_capture_policies(..., capture_costs=costs, ...)`. All planning calls also take the named physical timing scenarios. Use `read_capture_costs(path)` for strict JSON input. Stopped searches distinguish an attained policy bound from an optimum. The usual material and observation-policy budgets apply to each rule in a comparison.

The first command compares three rules for recording when footage becomes readable: never, at every equipped source visit, or on demand. The second allows at most one request during the review. The third separates setup and bookkeeping time from footage review and waiting between steps. If a requested timestamp is missing at handover, the fourth retains the elapsed time and verified outlets.

## Working with incomplete footage timestamps

A review log always identifies the batch, piece, outlet, start and end of each check. Some players also record the first readable frame. The `--total-times` option uses the active duration from start to end at every source. Repeat `--ready-source ID` for the sources that record a readable-frame timestamp. Other sources provide total time. The established `--observe-times` mode uses opening and reading at every source.

After installing the bundled wheel, from the release root:

```text
cd examples/inspection_adaptive
python -m ganguereplay plan-outlet-checks . out-design --limit 3/5 --times session_scenarios.json --compare-ready-sources --time-limit-s 11
python -m ganguereplay plan-outlet-checks . out-total --limit 3/5 --times session_scenarios.json --total-times --review-log total_only_history.csv
python -m ganguereplay plan-outlet-checks . out-mixed --limit 3/5 --times session_scenarios.json --ready-source local --review-log mixed_ready_history.csv
python -m ganguereplay plan-outlet-checks . out-handover --limit 3/5 --times session_scenarios.json --ready-source local --time-limit-s 11 --resume-log missing_ready_c.csv
```

The first command returns four layouts for the same six-piece batch. If only start and end are available, the best worst-case time is 13 s. Adding a ready event to the local footage gives 11 s. Adding it only to the archive gives 13 s. Adding it to both gives 11 s. In `logging_design.json`, `minimum_ready_sources` is the proved minimum number of distinct sources needed for the declared deadline. `best_verified_layouts` lists the smallest certified passing layouts already found. `minimum_layouts_complete` says whether every equally small solution has been established. Each line of `logging_layouts.csv` gives the planning status, first ID and exact or verified time for one layout.

The layout search considers used source IDs in increasing subset size, in lexical order within each size. The default `--layout-budget 64` limits executions. Each execution respects the usual material and policy search budgets. A passing bound can establish feasibility. A stopped search with only an over-deadline feasible bound leaves that layout undetermined. The comparison counts sources equipped with a passive signal and assumes that logging itself adds zero active work. Pre-opened sources, confirmed material or a cap on new checks can be specified in the same command.

With partial or total-only logging, the required columns are `run_id,object_id,outlet,start_s,end_s`. Include `ready_s` for the checks on the selected component-recording sources. For all other sources the column can be omitted or blank. If an extra valid marker is present, it is preserved in the row and ignored when selecting a continuation at that source. With a missing required marker, following a precomputed split policy reports the missing observation. Use the same `--ready-source` choices with `--resume-log` to keep the past total and compute a fresh continuation. Under these explicit options a missing marker in a past row never implies zero opening time. An uninterrupted check must contain active opening and identification only. Waiting between rows is reported separately.

At a total-only step of length t, a timing condition stays possible whenever t is no longer than its own opening bound plus its own outlet-specific reading bound. A previously opened source has opening bound zero. A component-recording step tests both bounds separately. The exported node states which test to use. The policy CSV leaves the component maxima empty for total observations. In the new mode the witness in `plan.json` separates the visible measurements from `one_feasible_realization`, one possible decomposition under a single fixed condition. These example decompositions do not represent measured phase times.

In Python, pass `ready_sources=[]` or, for example, `ready_sources=["local"]` to `plan_outlet_checks` or `resume_outlet_checks`. Use `compare_ready_sources(truth, events, cfg, limit=..., weighing=..., timing=..., time_limit_s=...)` to compare layouts. The standalone `python examples/logging_study.py new-results` command runs the independent checks from the release root.

Use the second command when the log omits the footage-ready column. Use the third when only local footage has a ready timestamp. If a required timestamp is missing at handover, the fourth command preserves verified outlets, active time and the sources already open. The first command compares which sources would benefit from a ready timestamp and exports a table for spreadsheet review.

## Choosing the next check using observations already made

A closed batch can straddle the declared limit even after weighing. If the reviewer logs when a clip was requested, when it became readable, and when the outlet was identified, the next piece can depend on both the outlet and the two observed durations. Supply the named, whole-session upper bounds in `--times` and select `--observe-times`. One condition must explain the entire review. A fast opening or reading can fit several conditions. The planner keeps all of them. Each source stays open after first use. Available actions identify pieces whose two outlets are still feasible.

From the release root, after installing the bundled wheel:

```text
cd examples/inspection_adaptive
python -m ganguereplay plan-outlet-checks . out-live --limit 3/5 --times session_scenarios.json --observe-times --time-limit-s 11 --review-log observed_read_slow.csv
python -m ganguereplay plan-outlet-checks . out-resume --limit 3/5 --times session_scenarios.json --time-limit-s 11 --resume-log observed_legacy_prefix.csv
```

The first command follows the original policy through the supplied log. The second uses an independent history to plan the remaining work even if its first ID differs from the recommended one. Give each execution a fresh output directory. A log uses `run_id,object_id,outlet,start_s,ready_s,end_s`. Use one clock, ordered rows and a confirmed outlet per row. Opening is ready minus start. Reading is end minus ready. Gaps between rows contribute to elapsed time and are excluded from active work. Repeated concordant identifications count against the available inspections and active time each time, but contribute a single material fact. An ID with opposing confirmed outcomes or a row belonging to another run is rejected.

In the six-piece example the worst active time is 10 s with advance knowledge of the condition, 13 s when only outlets guide the next choice and 11 s when measured times can guide it. The last policy starts with C. If C enters reject after a 1 s opening and a 3 s read, inspect A next (at most 5 further seconds). A 2 s opening and 2 s read instead select B (at most 4 further seconds). At the shared upper bounds of 1 s and 2 s both conditions remain possible and B can require 8 further seconds.

The Python equivalents are `plan_outlet_checks(..., timing=profile, observe_times=True)`, `audit_inspection_log(plan, rows)` with parsed stopwatch records, and `resume_outlet_checks(..., timing=profile, history=rows, limit=...)`. The CLI writes the selected steps and timing conditions to `policy_nodes.csv`, `policy_bounds.csv` and `policy_transitions.csv`. Compute the compatible conditions using the per-condition bounds for that node and outlet, then select the transition with exactly that survivor set. The listed maxima are the largest attainable opening and reading for that set. `plan.json` gives the policy, an attaining trace and the information comparison.

A follow audit records the next ID or the first divergence in `timing_audit.json`. A resumed session writes `session.json` and `history_steps.csv` with the accepted evidence and remaining limits. The session-wide `--max-checks` and active-time allowance (`--time-limit-s`) include the work already logged. When all conditions are contradicted the outlet evidence still counts. The software reports a material decision if settled or seeks a count-only continuation. A time projection is then available only for a decision already reached, using the measured active time. At a search budget the software reports an achievable bound only for a fully constructed policy, labelled `verified_` when optimality is unresolved. `--plan-budget` limits conditional material balances. `--policy-budget` limits new policy subproblems and attempted duration corners (default 200000).

Use the first command to follow the issued checklist through completed steps. If another reviewer checked a different piece first, the second command replans from the confirmed outlets, open sources, elapsed time and checks already used. The log records footage retrieval and outlet identification separately and accounts for waiting between steps. If no timing condition explains the full session, valid outlet evidence still determines how many additional checks are needed. All example durations are synthetic.

From the release root run `python examples/observed_time_study.py out-verify` to reproduce the deadline, trajectory and resumption tables. See [the validation appendix](examples/validation_notes.md).

## What the two-object example shows

Two frames arrive for decision-making at 0.30 and 0.32 s. At 0.32 s two tracks become confirmed. A is at the arm centreline, has score 0.81 and exits at 0.44 s. B is 0.09 m off centre, has score 0.88 and exits at 0.74 s. The confidence policy reserves B first, contacts it at 0.70 s and becomes free at 0.90 s. The deadline policy contacts A at 0.40 s, becomes free at 0.50 s, then contacts B at 0.70 s. The travel policy chooses the same order. This constructed example uses a reservation lead of 0.20 s to expose a decision conflict. The synthetic study uses the default 0.05 s. See `examples/conflict_expected/` for the complete output.

## A run on your own conveyor data

Use one directory per uninterrupted, time-aligned sequence. Choose between a declared nominal belt speed and the packet-driven planning mode described below. An optional synchronized encoder record allows independent geometric scoring under changing forward speed or a stop. The belt-plane origin lies upstream. The positive x direction follows the belt, and y=0 is the actuator’s lateral home position. Distances are metres. Times are seconds on the reference clock after any declared normalization. List frames in capture order with their recorded detector completion times. Include a row for every acquired frame, including frames with zero boxes. A missing result or clock reset needs reconciliation before a buffer replay.

| File | Required columns or fields | Meaning |
| --- | --- | --- |
| frames.csv | frame,capture_s,ready_s | Unique integer frame ID, strictly increasing capture times and the raw availability time of each result, at or after capture. Out-of-order completions require an explicit asynchronous delivery rule. |
| detections.csv (or the two pixel files below) | frame,det_id,label,score,x_m,y_m,width_m,height_m | One detected rectangle per row. The centre and axis-aligned extents use belt-plane coordinates. IDs identify boxes within a frame. Scores are in [0,1]. |
| config.json | See the complete example config | Belt and service parameters, suppression and association settings, target labels and scoring tolerances. Omitted values use Config defaults. |
| truth.csv (optional) | object_id,label,zero_s,y_m | Independent reference for every object in the declared cohort, including missed objects and coal. zero_s is the time the object's centre crossed x=0. It can precede the recording origin. y_m is assumed constant. |
| encoder.csv (optional) | t_s,distance_m | Cumulative forward belt displacement in metres. An arbitrary fixed offset is allowed. Use strictly increasing timestamps on the same clock and nondecreasing distance. |
| drive_encoder.csv (optional) | sample_s,available_s,distance_m | Cumulative forward metres with the device sampling time and the time the controller actually received the packet. Used for planning in feedback mode. |
| motion.json (optional) | max_sample_gap_s, max_age_s, max_forecast_s | Positive maximum interval for a velocity pair, and nonnegative maximum sample age and prediction horizon. Omitted fields take the defaults below. |
| observation_links.csv (optional) | frame,det_id,object_id | Independent positive annotations identifying a raw detection as an object listed in truth.csv. At most one link per (frame,det_id). Partial annotations and several detections of one object are allowed. |
| outlets.csv (optional) | run_id,event_id,object_id,t_s,outlet | Independently identified terminal observations on the same clock. The two physical outlets are product and reject. Use unknown for an indeterminate reading. Supply the same run_id on every truth.csv row when auditing outlets. |

The optional passage columns support terminal identification and upstream weighing. The run_id column binds a passage cohort to its terminal log. A positive mass_kg gives independently supplied incoming object mass. An object without a scalar or paired mass bounds has unknown weight. See the individual weighing interval section for the two bounds and their source. Count metrics do not require weights.

For an incomplete or unlabelled run, omit truth.csv. The tool still returns reservations and track-level explanations. To compute recovery, provide the complete cohort whose passage is in scope, including full observation and service tails. Configure target_labels to the local sorting task. The example passes coal and selects gangue and debris. A label mismatch between the two target classes can be examined using the label columns.

### Camera survey and independent check points

For a fixed camera, measure distinct points on the belt plane. Keep independent check points within the region bounded by the fit marks. Both roles require a noncollinear layout. The survey CSV has columns `point_id,role,u_px,v_px,x_m,y_m`. Use `fit` or `check` for the role. Enter image pixels and surveyed longitudinal and transverse metres. The JSON settings contain the detector category-to-label mapping. An audit of an existing map also requires `pixel_to_belt` in those settings.

Run these commands from **examples/plane_conflict**. The first fits a replacement map for the synthetic survey. The second evaluates the original biased map. The third uses the ready-to-run fitted calibration shipped with the example.

```text
python -m ganguereplay calibrate-plane landmarks.csv settings.json my-fit --max-error-m 0.010 --allow-one-outlier
python -m ganguereplay calibrate-plane landmarks.csv settings.json my-audit --max-error-m 0.010 --audit-existing
python -m ganguereplay replay . my-replay --input-space pixels
```

For a new run, place the accepted `my-fit/calibration.json` alongside its `pixel_results.json`, `frames.csv` and `config.json`. `replay` uses the pixel files automatically when detections.csv is absent. If both are present, auto mode uses the metric CSV. Choose `--input-space pixels` to project the raw detections explicitly, or `--input-space belt` to require the metric CSV. The `from-coco` command uses the same box projection.

The fit normalizes both point sets, solves eight linear coefficients by column-pivoted QR, and sets the normalized denominator at the pixel centroid to one. An ordinary fit requires four anchor points and three separate checks. With at least six anchors, `--allow-one-outlier` may omit one fitting mark only if the full fit fails and exactly one removal explains the discrepancy. Check points do not select the matrix or an exclusion. The example has eight fitting marks, of which F06 is displaced 100 mm. Its six independent check marks have a 10 mm acceptance limit. This limit belongs to the demonstration. Choose the limit for a new run from the permissible positioning error of that measurement.

A completed audit writes `landmarks.csv` with each signed axis residual and Euclidean error in metres, the point role, inclusion in the fit, and inclusion in the supported pixel area. `summary.json` records the limit, exclusion, check RMS, maximum error and decision. All retained fit marks and all checks must pass. Each check must also lie inside the convex hull of the retained image marks. Exit 0 writes a reusable calibration. Exit 3 keeps diagnostics for a rejected map. Invalid inputs or an unconstrained geometry return exit 2. A new output directory is required. Accepted calibrations include the retained evidence and their support polygon. The pixel importer rechecks the stored matrix and support and requires all four corners of each box to be inside. A changed camera pose requires a fresh survey. A historical, unverified matrix in the original format can still be read.

The plane model assumes a fixed viewpoint and treats each imaged corner as a point on the belt. Rock height, camera movement, focus changes, and radial distortion can affect the projected coordinates. The validation limit describes the surveyed locations. The interior of a convex hull alone supplies no bound on every intervening point.

### Public board measurements and known geometry

From the release root, `python examples/geometry_study.py verify my-plane-study` reproduces all geometry-study tables offline. It runs the two-object translation sweep (33 offsets, three policies), verifies 800 points against 32 known rational projective maps, and tests five photographed views from Zhengyou Zhang’s published planar calibration dataset. In each board view, 32 complete squares supply 128 fit corners, and the other 32 supply 128 checks. All five maps are fitted independently to raw, distorted pixels. The 0.5 and 2.5 mm limits are illustrative survey tolerances. The board is a laboratory target.

The derived metric landmark table, source attribution, original file hashes, split rule and acquisition URL are in `examples/plane_board/`. To regenerate that table from the cited original toolbox ZIP, run `python examples/geometry_study.py convert-archive zhang_data.zip regenerated.csv`. The coordinates were published by Zhengyou Zhang. Zhang, Z. A flexible new technique for camera calibration. IEEE TPAMI 22 (2000), 1330–1334. [DOI](https://doi.org/10.1109/34.888718) · [Original project and measurements](https://www.microsoft.com/en-us/research/project/a-flexible-new-technique-for-camera-calibration-2/) · [Numerical archive](https://robots.stanford.edu/cs223b04/JeanYvesCalib/htmls/example2.html)

**Pixel inputs.** Export scored boxes as a COCO-style JSON array with image_id, category_id, score and bbox=[left,top,width,height]. Provide a 3 × 3 pixel-to-belt homography in metres and a mapping of category IDs to class names. The converter projects all four box corners and uses the axis-aligned envelope on the belt. The image_id must match the frame ID. The transformation assumes a locally planar belt. Height and pile-up can bias the contact estimate.

```text
python -m ganguereplay from-coco examples/conflict/pixel_results.json examples/conflict/calibration.json my-detections.csv
```

Use the resulting CSV as detections.csv alongside your frame clock and configuration. The reference importer accepts model predictions with scores. COCO annotation JSON with ground-truth boxes is a separate format.

### Mapping device time to a shared run clock

A detector, camera, encoder, outlet sensor, drive meter and controller can timestamp different parts of the same run. Give each time column its actual clock in `clock_map.json`. Supply the paired readings of independently identifiable events in `clock_pulses.csv`. An unchanged single-clock dataset can be used directly. An orphan pulse or manifest file is reported. The package does not estimate offset from pick success, conveyor annotations or energy.

The following is the complete manifest for the bundled offset fixture.

```json
{
  "run_id": "pick-01",
  "reference_clock": "line",
  "channels": {
    "frames.csv": {"capture_s": "line", "ready_s": "detector"},
    "truth.csv": {"zero_s": "line"}
  },
  "devices": {
    "detector": {"max_rate_error_ppm": 0, "max_anchor_gap_s": 2}
  }
}
```

Declare every timestamp column of each supported time-bearing file present in this run directory. Any run ID carried by a record must agree with the manifest. Missing run IDs in older passage files use the caller's grouping of a single run. Other standard inputs, including detector boxes, carry no clock assignment.

| File | Timestamp columns |
| --- | --- |
| frames.csv | capture_s, ready_s |
| truth.csv | zero_s |
| encoder.csv, outlets.csv, meter.csv | t_s in each file |
| cycles.csv | start_s, end_s |
| drive_encoder.csv | sample_s, available_s (may come from different clocks) |

Each pulse row contains `run_id,device,pulse_id,role,local_s,reference_s,uncertainty_s`. The reference reading represents the interval reference_s ± uncertainty_s for that exact local reading. Use seconds and a nonnegative half-width. Choose the rate limit and the acceptable gap from your instrumentation. The zero rate error in this example describes a deliberately fixed-offset clock. A physical device needs its own settings. Pulse IDs must be unique per device, and pulse rows for that device must follow local acquisition order. Split recording sessions at clock resets. At least two anchors bracket queries. Optional `check` rows are held out from the fit. Unsupported timestamps, excessive anchor gaps or individually or jointly incompatible check observations stop the requested calculation.

If the rate limit is d in fractional units, reference time advances between (1−d)Δ and (1+d)Δ across a positive local interval Δ. The two-pass calculation first tightens bounds at each anchor and then intersects the bands from the two neighbours around the query. It uses exact fractions for decimal input. The earliest, midpoint and latest curves each obey the declared rate and anchor constraints. Returned files express reference seconds as floating-point numbers. A short output reference epoch preserves downstream time resolution when raw device clocks have large epochs. These are deterministic bounds under the specified clock and event uncertainty model. Check rows test compatibility and never narrow the anchor-only ranges. A compatible measured bracket may still exclude the selected midpoint.

`replay`, `outlets` and `power-audit` automatically handle these files and emit a clock_audit directory. Clocked power inputs must be the declared meter.csv and cycles.csv in the same folder. Choose a consistent time map with `--clock-scenario earliest|midpoint|latest`. Midpoint is the default. Within one run a device always uses the same map. The three output schedules are sensitivity cases. With interacting clocks, candidate identities or decision orderings, they do not bound all possible policy outcomes. Selected frame or cycle times that violate their causal order are rejected. Calibration is an offline operation that can use pulses later than the event.

- `clock_audit/timestamps.csv` contains the file, data-row number (first data row is 1), record identity where available, original device timestamp, both endpoints, midpoint, width and selected reference time. Only timestamps consumed by the command are listed. The raw_ready_s in frame_timing.csv denotes availability on the reference clock before frame delivery rules are applied.
- `clock_audit/pulses.csv` retains the paired readings and half-widths, each fitted band, midpoint residual and whether the chosen curve enters the recorded interval. The summary lists anchor and check counts and the largest check residual per device.
- `align-clocks` exports a reusable input directory. It converts the supported time tables and copies the recognized configuration, detections, observation links, pixel-calibration inputs and origin metadata when present. The original clock manifest and pulse table are saved inside clock_audit. Replaying the exported inputs therefore applies the clock conversion once.

In examples/clock_offset, read detector time 0.40 s as 0.32 s on the line clock. The deadline rule again credits A and B. In examples/clock_deadline the second reading permits 0.350–0.370 s, around A's latest feasible start at 0.360 s. Earliest, midpoint and latest replays credit 2, 2 and 1 target. In examples/clock_power, a 100 ms meter offset changes the allocation of joules between cycles even though every power value and controller boundary is unchanged.

The host timing trace in examples/host_clock_measurement is a measurement of two Linux software clock interfaces on one computer. A raw monotonic reading is bracketed by two monotonic reference reads. Nine anchors and 72 held-out checks come from one recording. Replaying the bundled CSV reproduces the published figures and counts. A new capture produces a different trace. The command needs a platform exposing CLOCK_MONOTONIC_RAW for capture. The bundled trace can be analysed on any supported Python platform.

```text
python examples/clock_study.py my-clock-study
python examples/host_clock_study.py verify examples/host_clock_measurement/readings_ns.csv my-host-checks
python examples/host_clock_study.py capture my-new-host-trace
```

### Detector completion order

Set frame_delivery in config.json or pass --frame-delivery to the replay command. The default strict rule requires raw availability to follow capture order, preserving the original input contract. With buffer, a completed result waits for all earlier captures. Frame i reaches the tracker at the largest raw completion time for captures 0 through i. With drop_stale, results enter in completion order; an older capture that arrives after a newer one was processed is discarded. Equal completions are handled in capture order, and the scheduler sees the complete batch before reserving the arm. The tracker always advances in capture order. Raw input timestamps are retained in frame_timing.csv.

The bundled async_delivery scene captures one object at 0, 0.04 and 0.08 s, with completions at 0.80, 0.05 and 0.09 s. Buffering holds two observations until 0.80 s. The 80 ms approach then exceeds the 0.84 s exit. Dropping the stale first frame leaves two timely observations and one geometric contact. In a separate two-observation case the third frame is empty and the first finishes at 0.30 s. Only buffering collects the two observations required for confirmation.

## Controller-visible belt motion

Place the time-stamped drive packets in `drive_encoder.csv`. `replay --motion auto` (default) uses feedback when this file exists. Force the fixed-speed comparator with `--motion nominal` or require this file with `--motion feedback`. A reference-only `encoder.csv` retains the original nominal scheduling behaviour. For scoring a feedback replay, the independent reference can be a separately instrumented belt or a separately constructed reference in a controlled fixture. Document its provenance. The program can distinguish input roles but cannot establish sensor independence from the numbers.

The controller receives packets at `available_s`. Their sampling times must be unique and cumulative distance must be nondecreasing in sample order. Receipts may arrive out of order. The algorithm processes every packet available at a decision tick, then orders the visible packets by sampling time. Two consecutive latest samples give the velocity estimate. A constant displacement offset cancels. An observed capture position is recovered from an exact reading or a supported interpolation between received samples. A capture just after the newest sample may use a short forward projection. The tracker skips a previous track when its displacement is unsupported. Complete occlusion, material slip and reversal are outside the forward-belt model.

Let the last two admitted samples be (T₁,S₁) and (T₂,S₂). The forecast speed is (S₂−S₁)/(T₂−T₁). For a target observed at capture time c and position x, its predicted position at contact time t is x + S₂ − S(c) + speed × (t−T₂). The camera capture and controller receipts are compared on their declared common time base. When clock calibration uses later synchronization pulses, causality of motion decisions is conditional on the selected offline clock map.

| Setting | Default | Applies to |
| --- | --- | --- |
| max_sample_gap_s | 0.25 s | Separation of velocity-pair samples and maximum interpolation gap at capture. |
| max_age_s | 0.15 s | Decision time minus the latest admitted sample time. |
| max_forecast_s | 0.35 s | Scheduled contact time minus the latest admitted sample time. |

A capture extrapolation is limited by the smaller of age and horizon. When the speed is zero, feedback mode holds new reservations, including stationary pieces already in the window. When the forecast is stale, unsupported or too long, the track can be reconsidered at a later receipt. A predicted late arrival is reconsidered until a measured position shows that the track has passed. A committed movement keeps its original contact and return times. Subsequent speed changes can still cause a miss. The three ranking policies use the same motion forecast and service model.

Each policy’s `motion_events.csv` records state changes, the two speed readings and their receipt times, the inferred capture displacement, the forecast speed and the planning horizon. `latest_evidence_available_s` covers the drive readings used in that position forecast. `motion_tracking.csv` records how many previous tracks had supported displacement on each processed frame. In feedback mode, `tracks.csv/first_feasible_ready_s` is the first evaluation tick with an individually feasible, in-horizon forecast. It may occur when a packet arrives between frames. The Python API accepts `drive=DriveFeed(...)` in `replay`, `analyse` and `save_replay`; pass a `MotionAudit()` to `replay` or `analyse` for the state history.

Four synthetic runs share exactly the same two detector frames. In `drive_slowdown`, lowering speed from 2.5 to 1.5 m/s changes the modelled contact from 0.800 to 1.067 s. In `drive_restart`, a stationary interval from 0.40 to 0.90 s postpones contact to 1.300 s. `drive_committed_stop` stops too late to revise the reservation. `drive_dropout` truncates the controller stream while the independent reference continues. The controller samples are 50 ms apart with 15 ms delivery. The fixtures specify their own 0.12 s gap, 0.10 s age and 0.26 s horizon limits.

### Motion studies

Run `python examples/motion_study.py out-motion` for 160 paired scenarios and 90 comparisons in which only later packets differ. The grid crosses five speed-change times, eight final speeds and four delivery delays. `runs.csv` includes each planned contact and its independently integrated piece position. The number of contacts is a geometric result for the complete synthetic cohort.

Run `python examples/shaft_study.py verify out-shaft` to reanalyse the fixed three published cam-follower runs (experiments 1, 800 and 1600). The public traces contain measured shaft angles. Packet receipt is assumed instantaneous in this study. Use of a unit radius inside the predictor allows errors to be reported in degrees. The fixed-speed comparator estimates velocity from the first fifth of the controller samples (rounded down) in each run. At each later origin both methods start at the same measured angle. Each forecast is compared to the denser measured angle series. Times and horizons overlap across the rolling forecasts. `forecasts.csv`, `by_experiment.csv` and `pooled.csv` expose all errors and denominators. The three runs have different durations.

`examples/shaft_measurement/origin.json` includes the original data URLs pinned to a commit, source hashes and the conversion rule. To regenerate the derived angle table, provide the three original CSVs and run `python examples/shaft_study.py convert-source original-folder regenerated.csv`. The cam data are attributed to De Groote, Van Hoecke and Crevecoeur. [Dataset and signal definitions](https://github.com/wannesdegroote/cam-follower-dataset) · [Study DOI](https://doi.org/10.1016/j.ymssp.2021.108453).

## Replay rules

1. Filter by score and apply class-wise greedy IoU NMS at the chosen threshold. Project the last centre along the belt using capture-time differences. Within each connected group of gated, same-class candidates, the default optimal assignment maximizes the number of links and then minimizes total centre distance. A rectangular Hungarian assignment uses a penalty greater than the sum of possible normalized distances to represent an unmatched track. Set association_method to greedy for the original per-edge rule. The optimum is conditional on these gates and this objective. A newly appearing object near a departing one can inherit the wrong identity. Each association increments the hit count. Suppressed boxes have no effect on timing.
2. At each results-ready event, drive receipt in feedback mode, arm release, or opening of an eligible reservation, inspect confirmed target tracks. At a shared timestamp, all delivered observations are processed first. Future frames and reference object IDs are excluded from the decision interface. A reservation is final. The same track cannot be reserved twice.
3. In nominal mode, a track last seen at time t and position x reaches the two longitudinal boundaries at t + (boundary − x)/belt_m_s. From the lateral home position the model needs approach_s + |y|/lateral_m_s to make contact. It aims at the window midpoint, accepts a later feasible contact up to the exit and reserves only from the entry time minus the approach time and reserve_lead_s. A reservation occupies the arm until contact + recovery_s + |y|/lateral_m_s. Constant offsets approximate longitudinal and gripping motion. Nominal mode assumes constant belt speed. Both planning modes use a fixed rectangular window and return to home after each reservation.
4. Among eligible tracks, confidence ranks descending last score, deadline ranks earliest exit and travel ranks descending score − distance_weight × |y|/reach_half_width_m. Confidence and travel use earliest exit for ties. Deadline uses score for ties. Track ID breaks remaining ties. Distance_weight=0 recovers the confidence policy exactly. Distance expresses lateral travel. Converting it to current or energy requires separate calibration.
5. After replay, score possible contacts inside the physical window and both coordinate tolerances. One candidate gives a unique geometric assignment. Two or more give an ambiguous contact with all candidate IDs in a JSON array. A repeat and a uniquely contacted non-target are distinct outcomes. The numerator is the number of different eligible targets with a unique contact. The denominator is every target in the complete reference cohort. Verify actual lifting and discharge using independent plant observations.

### Independent reference motion

The CLI automatically reads encoder.csv when present. For object i at contact time t, reference x = S(t) − S(zero_s_i), where S is cumulative belt displacement. It uses exact readings or linear interpolation between two readings at most encoder_max_gap_s apart (default 0.25 s). Wider gaps at requested times and extrapolation are unsupported. A common displacement offset cancels. The object must move with the belt at constant lateral y. With no independent encoder, nominal-mode scoring uses belt_m_s × (t − zero_s_i). Feedback-mode geometric scores require an independently supplied encoder.csv and remain unassessed without it. The complete reference encoder affects only the assessment after reservation.

The strict full-cohort score requires a supported position at every passage and contact, and enough final travel for every reference object to clear the exit. If one of these conditions fails, its former point fields remain empty. The root summary records the first coverage issue and a new `reference_coverage` entry. Choose an interpolation limit from the sampling cadence and acceptable motion error on the line.

### Inspect an incomplete reference record

A replay with an incomplete independent encoder automatically writes a `reference_coverage/` directory for each affected policy. Add `--audit-coverage` to compute the same evidence on a complete run. This explicit option requires the reference cohort in `truth.csv` and the independent distance record in `encoder.csv`. In Python use `assess(..., encoder=trace, coverage_audit=True).coverage` or `audit_coverage(decisions, truth, cfg, trace)`.

The audit assumes a forward-only belt, a complete list of passage identities, fixed lateral positions and a shared time base. Between ordinary supported samples, the recorded reference is piecewise linear. A long gap gives the entire displacement interval between its endpoints. Equal readings imply stationarity there. Before the first sample only an upper position is known. After the last only a lower position is known. For travel from passage to contact, nonnegative motion links the two position intervals. The interval is exactly zero for equal times. CSV leaves unbounded endpoints empty. Recorded sampling resolution, slip and survey error require separate treatment.

| Audit output | How to interpret it |
| --- | --- |
| contacts.csv | Recorded reservation, sampled or bounded support, bracketing times, all possible object IDs, those inside for every admissible position, and any identified object. A contact is identified only if one object is always inside and every other object can be excluded. |
| objects.csv | Per-object passage evidence, possible and identified reservation counts, and whether clearance at the end of the recording is observed, ruled out by that time, or uncertain. |
| candidates.csv | Only possible reservation–object pairs. Compare the object’s longitudinal range with the gate in belt coordinates. Absolute encoder position bounds separately support the time-order check. |
| upper_matching.csv | One maximum identity matching for additional targets. Its rows can require mutually incompatible positions on a single belt. |
| summary.json | Bounds for distinct target identities among the listed reservations. The denominator is every target in the supplied cohort. A missing terminal reading or a truncated record does not create a future reservation. |

For an upper count, each reservation can be credited to at most one distinct target. A maximum bipartite matching bounds additional identities. A separate chronological check asks how many eligible reservations can have nondecreasing cumulative belt positions, temporarily allowing repeated identities. It retains the smallest reachable last position for each subsequence length and stops when the matching cap is reached. The smaller bound is reported. The count can still be conservative when chronology and identity conflict jointly. The lower count comprises different targets with a provably unique geometric match. All counts concern the recorded log; terminal destination and physical grasp require independent observations.

The four reproducible inputs start from the same two detections per frame. In `reference_gap`, B spans 1.50–2.50 m at the second contact, straddling the 1.95–2.05 m gate. A remains identified. In `reference_plateau`, both endpoint positions are 3.00 m and B is exactly at 2.00 m relative to its passage. `reference_tail` ends at 0.55 s, before B clears the window. `reference_full` supplies complete readings.

Run `python examples/coverage_study.py my-study-gap` for 1,024 controlled masks, a chronological counterexample and artificial outages applied to the three published forward rotary traces described above. For each gap width, complete disjoint blocks of 10, 40 or 100 original sample intervals are retained by their two endpoints and checked against every internal measurement. Block sets overlap between widths. The tabulated median span is taken across blocks. Measured angular spans are in degrees.

### Which contacts can share one belt trajectory?

An incomplete reference replay also creates `joint_geometry/` under each affected policy. For a complete encoder run, request the audit with `--audit-coverage`. Set `--joint-nodes N` to choose a nonnegative matching-search budget and request the audit explicitly. Its default is 512 nodes per policy. In Python, call `audit_joint(decisions, truth, cfg, encoder, max_nodes=N)` or inspect `assess(..., encoder=trace, joint_nodes=N).joint`.

| Summary field | Interpretation |
| --- | --- |
| individually_confirmed_targets | Distinct identities uniquely in the gate on every admissible completion. |
| witnessed_targets | How many different targets the saved trajectory and credit list can jointly support. |
| maximum_upper | Upper bound for the largest possible distinct credit count on a single trajectory. |
| status | `maximum_proved` means the witnessed count meets the upper bound. `budget_limited` leaves those two values distinct. |
| relaxed_upper | Upper bound before testing simultaneous displacement and identity constraints. |
| nodes_examined, node_limit | Matching subproblems processed and the permitted number. The limit is per policy and does not measure elapsed time. |

Each object can receive credit once, each reservation can credit one target, and a shared timestamp uses a single encoder position. Write S(t) for cumulative displacement. A candidate at contact t after passage z contributes a pair of inequalities limiting S(t) − S(z) to the intersection of the pick window and the longitudinal tolerance. Other constraints enforce the encoder support, nondecreasing position, time order and lateral eligibility. Without a declared speed limit, supported interpolations are fixed at the values returned by the existing reader. The solver uses a common exact binary unit for finite endpoints, gates and the 1e−10 m gate tolerance. Outside the record only one side is bounded. A separately declared upper speed can narrow these positions and couple adjacent events as described below.

At each search node, a maximum bipartite matching bounds the number of distinct credits. Difference constraints test that assignment on one belt. If the inequalities produce a negative cycle, every feasible assignment must omit at least one credited pair in that cycle. The search explores those alternatives in deterministic order. A remaining search frontier gives a certified upper bound if the node limit is reached. The optional SciPy cross-check is separate from the standard-library solver. [Dechter, Meiri and Pearl on constraint networks](https://doi.org/10.1016/0004-3702(91)90006-6)

* `positions.csv` contains a position for every distinct passage and reservation time. The integer column divided by `coordinate_denominator` gives its exact value. Together with the original readings these knots describe one allowable forward completion.
* `credits.csv` identifies the matched reservations and targets, their two times and the resulting displacement on that completion. `conflicts.csv` groups pairs whose joint inequalities are contradictory.
* `verify-joint SCENE REPLAY_FOLDER --policy deadline` checks the input fingerprint, each saved position and each distinct credit against the logged reservations. `--recompute` also reruns the search at the recorded budget and compares the summary and conflicts. Use the same `--clock-scenario` if the original replay specified a nondefault clock map. Translated CSVs use their ordinary common timestamps.

In `joint_repeat`, two early reservations could reach B only near cumulative displacement 2 m. A later reservation for A needs about 1 m, giving a maximum of one distinct target. Reordering the lanes in `joint_ordered` allows two. In `joint_passage`, two pieces share an unknown upstream position. The early and late contacts require mutually exclusive values of that same position. All three fixtures pass through the normal two-frame confirmation and single-arm scheduling routines.

Run `python examples/joint_study.py out-joint-study` for 144 lattice cases, their search budgets, larger coupled logs, and virtual gate requests on 176 measured rotary windows. The exhaustive reference checks 163,088 grid histories independently of the matching solver. Its input positions and gates are multiples of 1/8 m. The optional `python examples/joint_continuous_check.py out-continuous` uses NumPy and SciPy with HiGHS on 96 additional off-grid inputs. The shaft tables use actual sampled angles but impose hypothetical identities, passage times and requests. No physical picking outcomes were recorded.

### Applying a known upper speed to the independent reference

To audit an independently justified belt maximum, put an optional `reference_limit.json` beside `encoder.csv` and `truth.csv`. The limit applies in the common replay clock. The aligned-scene export preserves the declaration. The `source` field can record a measurement protocol, equipment specification or scenario assumption.

```json
{"max_speed_m_s": 2.5, "source": "Synthetic paired-target example"}
```

The number must be finite and nonnegative. Zero describes a stationary belt. On loading the record, every adjacent pair of measured displacements must satisfy 0 ≤ ΔS ≤ V Δt. If a pair contradicts the declaration, the error identifies its time interval and minimum required average speed. No partial replay directory is published. Omitting the file gives the forward-only audit. The planner uses its ordinary inputs, including the nominal speed or received drive packets. The reference declaration enters the later geometric evaluation.

For a long gap from (a,A) to (b,B), the possible displacement at t ranges from max(A, B − V(b − t)) to min(B, A + V(t − a)). Before or after the record the nearest anchor and elapsed time bound travel. Short supported intervals use linear interpolation. A separate inequality 0 ≤ S(v) − S(u) ≤ V(v − u) links each consecutive pair of event times. Satisfying every individual position band does not guarantee that two reservations can share a speed-bounded trajectory. The model permits stops and changes of speed at the recorded knots. It does not constrain acceleration, belt slip or measurement error.

```bash
python -m ganguereplay replay examples/speed_pair out-speed
python -m ganguereplay verify-joint examples/speed_pair out-speed --recompute
python examples/speed_study.py out-speed-study
```

- The Python equivalent is `EncoderTrace(samples, max_gap_s, max_speed_m_s=2.5, limit_source="Synthetic test")`. The cap automatically enables the per-reservation and joint evidence tables, even for a complete reference. Output summaries record the declared speed and source.
- In capped mode, exact calculations use the decimal representations of normalized input numbers. Retained samples have their original times, short-gap interpolation uses rational arithmetic and the positional gate alone has the usual 1e−10 m tolerance. In `joint_geometry/positions.csv`, each witness coordinate equals `position_units / position_denominator` metres. This per-row format supports values such as 1/3. Uncapped files retain the common `coordinate_denominator` in the summary.
- `joint_geometry/segments.csv` merges measured anchors with the witness knots. For each segment it lists distance, average speed, distance allowed by the declared upper speed and the unused allowance in metres. These describe the supplied feasible completion. The verifier checks every segment, every credited identity and the limit source against the input.
- In `speed_pair` the earliest-exit rule can credit A or B individually, but at 2.5 m/s it can credit at most one. The otherwise identical `speed_pair_boundary` can credit both at 3.0 m/s. In `speed_saturated` motion across the missing interval must occur at the declared cap, making the second piece identifiable.
- `examples/speed_study.py` reproduces the independent finite-grid enumeration and the three held-out shaft experiments. Optional `python examples/speed_continuous_check.py out-speed-milp` compares 96 additional off-grid cases using NumPy and SciPy (tested with SciPy 1.17.0). The normal replay has no dependency on either package.

The 2.5 m/s limit in `speed_pair` is a validation assumption. For a recorded run, enter a speed bound for the belt segment and its basis in `reference_limit.json`. In `joint_geometry/segments.csv`, `margin_m` is the additional distance each segment could cover under that bound. If the evidence does not support a speed bound, omit the file to use the forward-motion model.

### Outputs

| File per policy | Interpretation |
| --- | --- |
| decisions.csv | Last capture, commitment, predicted contact, release, deadline, slack and lateral travel. Identical with or without the reference encoder for the same scheduling inputs. |
| motion_events.csv and motion_tracking.csv (feedback) | Per-track changes of decision state with packet evidence, and per-frame counts of prior tracks with and without a usable displacement. |
| tracks.csv | First confirmation, first individually feasible evaluation and reason the track was served or missed. Multiple tracks may refer to the same physical object. |
| contacts.csv | One row per planned contact with outcome, all geometrically plausible IDs, and signed reference-minus-planned x/y residuals for a unique match. belt_position_m is cumulative at contact, so its origin may be arbitrary. Requires truth.csv. |
| objects.csv | One row for every supplied object, including targets absent from all detections. unique_contacts counts unambiguous contact events, including repeats. ambiguous_contacts counts events in which the object was a candidate. Requires truth.csv. |
| observation_evidence.csv | One row per supplied independent observation link. Shows delivery/score/NMS disposition, assigned track and final track status, reservation time, availability at the decision, and the independent geometric contact outcome. Requires observation_links.csv and truth.csv. |

frame_timing.csv is shared by all three policies and stays in the output root. It records capture, raw completion, tracker availability, buffer wait and disposition for every frame. A stale frame has empty tracker time and wait. With observation links, objects.csv also lists linked_observations, tracked_linked_observations and linked_track_ids. Zero links means the input provides no linked detection for that object. A linked box can arrive after its track was reserved; available_at_decision records this distinction. The contact ID is assigned by the geometric evaluator and may differ from the detection annotation, especially at a track switch. The annotation table never changes reservations or contact scoring.

For a complete run: reference_targets = recovered_targets + missed_targets + unresolved_targets. A target with only ambiguous contacts is unresolved. A target uniquely contacted at least once is recovered even if another event is ambiguous. The contact totals also reconcile: reservations = recovered_targets + repeat + non_target + no_match + ambiguous. summary.json gives reference_motion, evaluation_status, the counts and pooled geometric recovery. Prior code that interpreted missed_targets as the complement of recovered_targets must now also include unresolved_targets in that complement. A complete cohort with zero eligible objects has no defined recovery fraction.

Track statuses include reserved, pass_class, unconfirmed, outside_reach, too_late_even_if_idle and unserved_after_feasible_observation. For the last category, compare the reservation and observation times to diagnose the delay.

### Geometric ambiguity and terminal evidence

recovered_targets and recovery_fraction count distinct uniquely matched targets under the replay geometry. geometric_upper_targets and geometric_upper_fraction also allow each ambiguous reservation to credit zero or one previously uncredited target. The evaluator builds a bipartite graph of ambiguous reservations and unresolved target IDs. A maximum-cardinality matching supplies the largest possible number of additional distinct credits. Already credited IDs and non-target objects are excluded. upper_bound_witness.csv lists one feasible allocation attaining that upper bound. Its IDs are hypothetical. An encoder coverage failure leaves the geometric rates blank. In examples/overlap_targets, one ambiguous event has two possible targets, so the geometric count is between zero and one out of two.

The outlets command can run on truth.csv and outlets.csv alone. If config.json is present it supplies the target classes, otherwise the defaults are gangue and debris. A run records one passage and one terminal destination per object. Positive identity verification and a common clock are prerequisites for interpreting the log. An event cannot precede that object's upstream passage. A mismatched run ID, an unknown object, or one event ID with two different payloads produces an input error. Identical retransmissions of an event count once. Different events reporting the same outlet corroborate a single object. A report of unknown adds no destination. Two different known destinations leave the object in conflict. Missing, unknown-only and conflicted objects stay in the incoming cohort.

outlets/summary.json reports the reject fraction separately for incoming targets and non-targets. For each group the count fraction ranges from confirmed rejects divided by all incoming objects to confirmed plus unresolved divided by all incoming objects. The mass fractions use the same calculation in kilograms when the entire group is weighed. A partially weighed class has no mass rates. A class with zero objects has no fraction. The point field is populated for a fully resolved, nonempty denominator. The ranges contain the possible outcomes given the recorded evidence. Their widths arise from missing or conflicting outlet labels.

In a replay, the observed outlet audit is written once under outlets/. The events.csv ledger retains distinct event IDs, times and raw row counts. The objects.csv ledger includes every incoming object, outlet status and each scheduling policy's modelled geometric status side by side. A policy's simulated contact cannot establish actual grip, terminal route or responsibility for a removal. A separate outlets command writes the same terminal measurements directly to its output directory without the geometric columns. Replay skips terminal auditing when the scene has no outlet log, bin weighing, declared individual mass interval or scale-offset record. A header-only file with a declared, nonempty cohort records an entirely unobserved terminal log.

In `examples/outlet_trace`, four target pieces weigh 10 kg in total. Two pieces weighing 3 kg together are confirmed in the reject bin. A 6 kg piece reached the product bin, and the outlet records conflict for the remaining 1 kg piece. The target reject fraction is therefore 50–75% by count and 30–40% by mass. Use `outlets/objects.csv` to compare each piece’s outlet evidence with its geometric contact status under all three scheduling policies. The synthetic run has no record of a policy executed by a physical arm.

### Reconciling a complete batch with the bin scales

A net bin weight can help decide where a piece with a missing or contradictory tag went. Apply this audit to one closed run with exactly two outlets. The weighed batch must contain the complete upstream cohort, with every object routed whole to one of the two bins. Use comparable net masses after tare. Include the scale uncertainty in each interval. Unlogged bypass, retained material, fragmentation or unaccounted scale drift can invalidate this inference.

Put an optional `outlet_weighing.json` next to `truth.csv`. Supply either or both inclusive intervals in kg and their source. List a common `run_id` and each object's mass or weighing interval in the passage table. Identified outlet events are optional. This example contains simulated readings.

```json
{
  "run_id": "SYNTHETIC-OUTLET-01",
  "source": "Synthetic net bin weights for outlet_weighed",
  "reject_kg": ["7.90", "8.10"],
  "product_kg": ["11.95", "12.05"]
}
```

```bash
python -m ganguereplay outlets examples/outlet_weighed out-weighed
python -m ganguereplay replay examples/outlet_equal out-equal
python -m ganguereplay outlets examples/outlet_impossible out-inconsistent
python examples/balance_study.py out-validation
```

The standalone command writes `mass_balance/` under its output. Replay writes the same evidence under `outlets/mass_balance/`. Existing event summaries and policy outputs retain their event-only meaning.

| File | How to interpret it |
|---|---|
| `summary.json` | Read `status` first. `event_only_bounds` uses identified events. `bounds` uses the weighing as well and appears only for a feasible batch. Each endpoint is an exact fraction rendered as a string. `undefined_possible` tells whether a compatible assignment has a zero denominator. Endpoints with nonzero denominators include only assignments where the fraction is defined. |
| `routes.csv` | `identified_event` means a known route. `net_mass_and_events` means every compatible assignment places the object in that outlet. `unresolved` permits both. The original reading remains visible in `observed_status`. |
| `extrema.csv` | Each defined endpoint has one whole-batch assignment. `rejected_ids` is a JSON array. All other IDs belong to product. Recompute the ratio from those IDs and the incoming masses. Different endpoints can have different witnesses. |

The two incoming-class mass fractions divide the target mass rejected by all target mass, and the non-target mass rejected by all non-target mass. The two outlet shares divide the target mass in a bin by the total mass in that bin. Count fractions use the corresponding incoming object counts. A gangue-only target label yields the mass fraction of objects labelled gangue. Estimating ash content needs an assay.

For known point masses and a total incoming mass M, a product interval [a,b] permits reject mass between M−b and M−a. Both scales must hold simultaneously. The solver uses input decimal masses in exact common integer units and merges assignments with equal reject mass. At each mass it retains the extreme target mass, target count and non-target count, an attaining route for each, and the intersection and union of possible rejected IDs. Space depends on the number of distinct attainable totals. Fine mass resolution can produce many such totals. The default budget is 100,000 attempted split transitions. On `budget_exhausted` the joint answer is undetermined. A new run may use `--balance-budget 500000`. `infeasible` means no complete assignment fits. `incomplete_masses` lists missing weights. All three statuses retain the independent outlet-event report. Invalid file syntax and crossed run IDs cause an input error.

The public Python interface is `assess_outlets(truth, events, cfg, weighing=OutletWeighing(run_id, source, reject_kg=(lo, hi)), balance_budget=100000).balance`. Use decimal strings when the input precision exceeds a Python float. The paired scales are passive evidence after scheduling and remain attached when the scene is exported with aligned clocks.

The three seven-object examples isolate a unique assignment, a two-way equal-mass ambiguity, and an impossible 9 kg split. The standard-library study exhausts route assignments for 960 synthetic cases. For an independent binary optimizer comparison on batches of 24–70 objects, run `python examples/balance_milp_check.py out-milp` with NumPy and SciPy installed. Reference outputs are in `examples/balance_results/` and `examples/balance_milp_results/`.

Start with the status in `mass_balance/summary.json`, then check the evidence for each destination in `routes.csv`. A reject-bin weight of about 8 kg resolves the destinations of the 3 kg coal piece with no outlet record and the 1 kg gangue piece with conflicting records. If the two pieces weigh the same, the bin weight establishes only that one of them entered the reject bin. All sorting and weighing examples in this comparison use synthetic batches.


The independent masking example fixes the seven masses and a separate complete set of synthetic destinations, then withholds every subset of observations. It enumerates all binary completions to check both endpoints of each of the four class-by-unit intervals. See examples/outlet_mask_results/masks.csv and origin.json. The fixture concerns object counts and incoming class mass. Product assay, ash content, physical grasp success and causal policy effects need their own measurements.

### When an individual piece has a weighing interval

Use the same upstream ID in the passage table and in each terminal record. Either or both bin scales can constrain the run. In `truth.csv` the following columns are optional.

| Column | Meaning |
|---|---|
| `mass_kg` | Positive measured or nominal amount in kg. Alone it is treated as exact. With bounds it must fall inside them. |
| `mass_low_kg`, `mass_high_kg` | Inclusive lower and upper true mass in kg. Supply both as positive finite decimals. A nominal value is optional. Both blank means the scalar rule applies. |
| `mass_source` | Optional description of where this row's interval came from, such as a calibration limit or an explicitly assumed tolerance. |

The model permits each piece to take any mass inside its own interval, including interior values, independently of the others. An allocation moves a whole piece into a single bin. All declared net-weight intervals must be satisfied by the same set of actual piece masses. For a common upstream scale offset see the next section. Broken material, unweighed retained material or bypass requires additional evidence. Net-bin observations and piece tolerances enter the post-run audit only.

```bash
python -m pip install --no-index --no-deps dist/ganguereplay-0.25.0-py3-none-any.whl
python -m ganguereplay outlets examples/mass_boundary out-boundary
python -m ganguereplay replay examples/mass_interior out-interior
python examples/interval_study.py out-check
```

In the four fixtures G4 is nominally 1.000 kg and C3 is nominally 1.020 kg. The tagged pieces account for 7 kg in reject and a nominal 9 kg in product. All weights in this table are synthetic.

| Input directory | Tolerance and net bin readings (reject, product) | Compatible routes | Gangue mass / product mass |
|---|---|---:|---|
| `mass_precision` | G4 and C3 ±10 g, bins 8.00 and 10.02 kg | 1 | 100/167 |
| `mass_boundary` | G4 and C3 ±20 g, same bins | 2 | 100/167 **or** 117/167 |
| `mass_composition` | First row plus G1 and C2 each ±100 g, same bins | 1 | All values from 295/501 to 305/501 |
| `mass_interior` | G4 and C3 ±20 g, bins 8.01 and 10.03 kg | 1 | 600/1003, with G4 at 1.010 kg and C3 at 1.030 kg |

Read `mass_balance/summary.json` for `status`, `feasible_assignments` (binary ID assignments), six sharp bounds and possible zero denominators. When at least one item has bounds and a bin ticket is supplied, `attainable_mass_ranges` also gives the exact union of closed ranges for all four mass ratios. Each pair has exact rational strings. Use this field to test a proposed share. In the second row 65% is impossible even though it lies between the global extremes. In the third row 60% is possible. Each row of `extrema.csv` lists the reject IDs and a complete `object_masses_kg` mapping. The numerator and denominator encode the reduced ratio. Sum the assigned piece masses to recover the bin and class amounts.

The solver groups assignments with the same lower and upper reject masses for the target and other classes. Intersecting each bin's two class-mass intervals with its scale band yields attainable corner values. Positive mass ratios vary continuously between their extrema for a fixed allocation. Different allocations can leave gaps. The state count can grow rapidly: `--balance-budget` caps attempted split transitions. Exhaustion returns the event-only bounds and an undetermined joint result. Missing weights are identified as `incomplete_masses`. An empty class or bin can make its fraction undefined.

With any item interval and no bin ticket, the audit still computes sharp outer bounds, attaining masses, and every allowed ID route without a routing search; `attainable_mass_ranges` is then null. Without declared item intervals the original point-mass outputs are retained. Configured target classes apply to every result. The fraction *of incoming gangue* rejected and the fraction *of the product bin* labelled gangue have different denominators.

The standard-library validation enumerates all binary routes and checks continuous feasible sets for 585 small synthetic cases. It also scans 31 consecutive tolerance radii. For an independent mixed-integer formulation on 20 batches with 12–50 pieces, run `python examples/interval_milp_check.py out-mip` in an environment with NumPy and SciPy. It uses binary routes, continuous masses and iterated fractional objectives; presolve is disabled. The production wheel needs neither package. Expected results are in `examples/interval_results` and `examples/interval_milp_results`.

The separate NIST check-standard dataset shows what happens when a historical range is reused on later observations. Of 118 later laboratory readings, 108 fell within the minimum and maximum of the 99 earlier values. A band of three earlier sample standard deviations around the earlier mean covered 116. See `examples/mass_check_standard/origin.json` for the data, handbook and reference R script links. These readings do not supply a tolerance for the sorting examples.

Check the permissible outlets for G4 and C3 in `routes.csv`. Use `attainable_mass_ranges` in `summary.json` to determine whether a particular product gangue fraction is feasible. Then use the piece IDs in `extrema.csv` to recalculate both bin weights. Document the source of each piece’s mass bounds. The ±10 g and ±20 g bounds in the examples are illustrative.

### Repeated readings on one upstream scale

For pieces measured on the same scale during one stable tare session, the same offset can affect each reading. Add `scale_offset.json` to the scene. For each tagged piece, the model is true kg = indicated kg + common correction + individual residual. The correction is a signed unknown in one closed interval. Each reading has its own residual of absolute size at most `repeatability_kg` (default zero). Supply hard bounds supported by the instrument and the run. Breakage, drift during the run, multiplicative gain error and a shared offset with either bin scale would require a different measurement model. Each bin ticket describes independently tared net mass.

```json
{
  "run_id": "SYNTHETIC-OUTLET-01",
  "scale_id": "scale-A",
  "source": "Synthetic scale A, same session and tare",
  "object_ids": ["G4", "C3"],
  "correction_kg": ["-0.020", "0.020"],
  "repeatability_kg": "0",
  "checks": [
    {"check_id": "REF-2", "indicated_kg": "2.000", "reference_kg": ["1.978", "1.982"]}
  ]
}
```

Each listed ID must belong to the run. By default its `truth.csv` `mass_kg` is the instrument indication. To supply actual instrument readings separately, add `"indications_kg": {"G4":"1.000", "C3":"1.020"}`. Then a tagged piece can omit `mass_kg` altogether. Existing absolute `mass_low_kg` and `mass_high_kg` limits on true mass are enforced together with the scale model. Independently measured untagged pieces retain their original point or interval representation. All effective mass intervals must be strictly positive. Each check reading uses the same correction and residual bound as the tagged pieces. Its reference mass can be an interval or an exact value stated twice. Use an empty list or omit `checks` if no standard was measured.

```bash
python -m pip install --no-index --no-deps dist/ganguereplay-0.25.0-py3-none-any.whl
python -m ganguereplay outlets examples/scale_split out-one-bin
python -m ganguereplay outlets examples/scale_checked out-checked
python -m ganguereplay replay examples/scale_repeatability out-repeatability
python examples/scale_study.py out-validation
```

In these seven-piece synthetic batches the two uncertain IDs are G4 (gangue, indication 1.000 kg) and C3 (coal, 1.020 kg). Other pieces account for 7 kg in reject and 9 kg in product. Each of the two indications has an independent absolute envelope of ±20 g, and the possible common correction is ±20 g. All values in the table are hypothetical.

| Example | Reject / product net (kg) | Per-read residual limit | Feasible routes | Feasible common corrections | Gangue in product |
|---|---|---|---:|---|---|
| `scale_shared` | 8.00 / 10.02 | 0 | 1 | 0 g | 59.88% |
| `scale_conflict` | 8.01 / 10.01 | 0 | 0 | None | Undefined |
| `scale_repeatability` | 8.01 / 10.01 | ±10 g | 2 | 0 g | 59.94% or 70.03% |
| `scale_split` | 8.00 / unmeasured | 0 | 2 | −20 g or 0 g | 69.94% or 59.88%, respectively |
| `scale_checked` | 8.00 / unmeasured, plus REF-2 | 0 | 1 | −20 g | 69.94% |
| `scale_shift` | 8.01 / 10.03 | 0 | 1 | +10 g | 59.82% |
| `scale_check_conflict` | 8.00 / 10.02, two conflicting checks | 0 | 0 | REF-H requires ≥ +10 g and REF-L requires ≤ −10 g | Undefined |

**Read the outputs.** In `mass_balance/summary.json`, `prior_correction_kg` is the supplied interval. `checked_correction_kg` also uses reference checks. `input_correction_kg` additionally enforces absolute piece limits before any bin weights. `feasible_correction_ranges_kg` is the actual union after all observations. A list of two singletons means exactly two possible corrections. No intermediate value is implied. Every component and fraction is exact. The four `attainable_mass_ranges` and the possible correction range are *marginal* results. Do not pair an arbitrary correction and fraction from different components. Each row of `extrema.csv` supplies one jointly attainable correction, all object masses and the reject ID list. A candidate correction can be checked exactly by rerunning with identical lower and upper correction limits.

`correction_constraints` lists the allowable correction from each prior, reference reading or absolute piece limit. When their intersection is empty, `input_conflict` names the ID imposing the greatest lower bound and the ID imposing the least upper bound, and reports the gap between them. If these input intervals overlap but no routing meets both bins, `reason` records a routing inconsistency. `objects.csv` preserves indicated weights and scale membership. Its effective lower and upper weights and the event-only class shares precede bin reconciliation. `incomplete_masses` lists missing readings. On `budget_exhausted`, the joint ranges and certificates are withheld. When there is no bin ticket, all binary routes remain eligible and the audit gives sharp bounds and an attaining record for each endpoint. The mass-ratio union then remains null, as in the independent-interval mode.

For each possible correction the tagged mass bounds are the intersection of the absolute piece limits and the translated instrument interval. The solver splits where a bound changes slope. For each grouped routing it also tests bin-limit intersections and switches between active class-mass constraints. Between consecutive breakpoints the relevant masses are affine and each defined ratio is monotone or constant. This avoids gridding a continuous correction. The default ceiling of 100,000 attempted split transitions can be changed using `--balance-budget`. Many distinct curves and sharp scale or bin limits can increase the computational cost. A large-case timing guarantee is outside the release.

The public Python interface is `assess_outlets(..., scale_offset=ScaleOffset(...), weighing=...)`; validated standards use `ScaleCheck`. Replays and clock-aligned exports accept the same optional file. Ordinary point masses and independent interval runs continue to use their respective models.

The standard-library study compares the software with exact intersections of per-object inequality planes, scans 31 repeatability limits for two scenes, and computes the minimum half-range in consecutive seven-reading blocks of the public NIST laboratory check-standard file. These blocks are chronological groups of calibration sessions, not repeated weighings of seven coal pieces. A separate `python examples/scale_lp_check.py out-lp` run (NumPy and SciPy) uses enumerated binary routes and continuous linear programs on 8–42 pieces. Reproduction outputs are in `examples/scale_results/` and `examples/scale_lp_results/`.

Start with `feasible_correction_ranges_kg`. In `extrema.csv`, use the correction, piece IDs and masses from the same row to recalculate both net bin weights. In the single-scale example, −20 g and 0 g are feasible corrections, while −10 g is infeasible. Adding the independent reference-weight reading leaves −20 g as the only feasible correction.

### Electrical records

**Tagged samples.** The original command, `telemetry samples.csv result.csv`, reads `cycle_id,t_s,current_a` and optional signed real power in `active_power_w`. Timestamps must increase within each cycle. It reports the observed current extrema and the time between the first and last sample carrying that tag. The column `energy_scope=sample_span` identifies those boundaries. A status of `complete` applies to this span. Net joules retain their previous definition. Added fields give the positive area (`import_j`) and the magnitude of the negative area (`return_j`) under linear interpolation. Missing watts, too few points or a gap above the chosen limit withhold all three energies. Peak current alone cannot establish joules. The original current fixture gives 15 J for its first sampled span.

**Recorded controller cycles.** Use a continuous, signed **active-power** channel at one identified meter connection. Define positive watts as flow into the monitored equipment. Supply samples before and after cycle boundaries on the same time base as the controller. The tool interpolates instantaneous power readings. Interval-average readings or a cumulative energy register require a different measurement model.

| File | Required fields | Contract |
| --- | --- | --- |
| Meter CSV | run_id,t_s,active_power_w | One run, finite times in increasing recording order, signed watts. An empty power value marks a missing reading. |
| Controller CSV | run_id,cycle_id,start_s,end_s | The same run, one positive-duration interval per unique cycle ID. Rows may arrive out of order. Overlap is rejected for a single arm. Adjacent cycles can share a boundary. |

```text
python -m ganguereplay power-audit examples/power_cycles/meter.csv examples/power_cycles/cycles.csv my-power-run
python -m ganguereplay power-audit examples/power_cycles/meter_gap.csv examples/power_cycles/cycles.csv my-gap-run
python examples/power_study.py my-power-study
```

The audit spans the earliest and latest timestamps of the meter or controller, including any unmetered portions of a declared cycle. The output splits this interval into controller cycles and time outside those cycles. Outside time may include stand-by, unlogged activity or other loads at the same connection. Boundary power is interpolated between consecutive readings. The original sampling interval must meet `--max-gap-s` (default 0.25 s), even if the requested cycle overlaps only part of it. A sign change splits the line at its zero crossing. Net joules equal import minus return. A negative reading describes reverse flow at this meter connection. Grid export and reuse elsewhere need separate instrumentation.

- `windows.csv` gives covered time, duration, coverage fraction and the three energies for every cycle and every outside interval. Any uncovered positive-duration portion leaves the affected window's energy fields blank.
- `coverage_gaps.csv` locates each unsupported interval and gives the bracketing sample times where available. Reasons distinguish time before or after the meter, a header-only meter, an excessive sample interval and missing power. An excessive interval takes priority when a reading is also missing.
- `summary.json` gives full-span totals, totals over declared cycles and totals outside them. Each group requires complete coverage throughout that group. An unaffected group can still be complete. An empty group contributes zero joules over zero seconds and has no coverage fraction. A header-only controller file leaves all meter time outside declared cycles. A header-only meter and declared cycles report zero coverage. At least one input row is needed to identify the run.

In the two-cycle synthetic fixture, A has 10 J in each direction and 0 J net. B has 100 W over its recorded 0.20 s, giving 20 J. Its two strictly interior readings span only 0.10 s and give 10 J using the tagged-sample command. Outside the two cycles, 45 J enters and 5 J returns. Across the complete 1.20 s, the channel carries 75 J in and 15 J back, or 60 J net. Dropping the 0.50 s reading makes 0.30–0.60 s unsupported. A retains 25% coverage with no whole-cycle energy. B remains at 20 J. The released study compares 900 test windows against the exact rational integral of the generating waveform.

The meter and controller inputs describe the run that produced them. The independent power audit accepts no simulated scheduling policy. Physical energy comparisons require separate executions under declared operating conditions, a documented meter location, sign convention, sampling semantics and clock alignment.

## Python interface

```python
from pathlib import Path
from ganguereplay import assess, replay
from ganguereplay.files import load_encoder, load_scene

scene = Path("examples/encoder_slowdown")
frames, truth, cfg = load_scene(scene)
decisions, tracks, kept = replay(frames, cfg, policy="deadline")
if truth is not None:
    report = assess(decisions, truth, cfg, encoder=load_encoder(scene, cfg))
    print(report.objects, report.stats)
```

The electrical audit is also available as a Python function. Objects can be supplied as iterators.

```python
from ganguereplay import CycleWindow, PowerSample, audit_power

meter = [PowerSample("run-1", 0.0, 100), PowerSample("run-1", 0.2, 100)]
cycles = [CycleWindow("run-1", "pick-1", 0.05, 0.15)]
print(audit_power(meter, cycles).summary["declared_cycles"]["net_j"])  # about 10 J
```

## Synthetic study

The study pairs the three policies on each of two arrival patterns using seeds 0–19 and 80 objects per stream. Spaced gaps are uniform on [0.50, 0.75] s. Bursts contain groups of five with within-group gaps in [0.040, 0.125] s. Groups are separated by a spaced gap. A 25 Hz virtual camera observes x=0 to 0.75 m. Detections undergo omissions, box jitter, duplicates and occasional label errors. Object and detector generation parameters are explicit in src/ganguereplay/synthetic.py. Seeds are shared across regimes for the object draw and across policies for the entire observation stream. Nominal belt speed is 2.5 m/s. No photographs, trained weights or electrical measurements enter the synthetic study.

examples/study/paired.csv contains one row per regime, seed, association method and policy. The default study covers 40 streams and 120 replays. The bundled comparison uses --compare-association for 240 replays on the same 40 streams. examples/demo contains a separate 24-object trace and its expected results. The two-object conflict is a hand-checkable mechanism test. These three examples have distinct purposes. Recovery is a geometric measure under the stated model. Application to a site requires its clock offset, coordinates, stroke times and independent object/outcome annotations.

### Detector latency experiment

examples/delivery_study.py emits timing_limits.csv for two- and three-observation cases at nine first-frame completion times under two delivery rules. paired_streams.csv compares the ordered baseline and both asynchronous rules on the same 40 synthetic streams. Every fifth frame from index zero incurs an extra 0.30 s of detector latency in the two asynchronous runs; all boxes, capture times and references remain fixed. The data include three pick policies for 360 rows. The head-of-line delay and discarded frames characterize the imposed perturbation. Their relevance to a physical sorter depends on its measured latency distribution and delivery rule.

## Crowding and motion examples

examples/crowding_study.py runs paired two-frame trials with six objects, true identities withheld from the tracker, three lateral spacings (25, 50 and 80 mm) and seeds 0–99. Position jitter has SD 10 mm in x and 20 mm in y. The two patterns retain all objects or replace one near its former position. IoU suppression at 1.0 isolates the association step, and both methods use the same 60 mm gate. Read examples/crowding_results/pairs.csv for correct links, wrong links, unlinked continuing objects and newly appearing objects incorrectly attached to an old track. These constructed conditions stress identity continuity; a larger link count can include more false continuations of new objects.

The encoder sensitivity script varies downstream speed after t=0.40 s while the observations and nominal contact at 0.80 s stay fixed. A 1.50 m/s downstream speed gives an independently reconstructed x of 1.60 m at contact. The example uses synthetic encoder records. No measured mine shift is included. examples/ambiguous_contact and examples/crowded_pair exercise a mixed coal/gangue contact and a two-track assignment conflict, respectively. Checked outputs are in the corresponding *_expected folders. The labelled benchmark, original two-object example, and encoder fixtures are separate experiments.

To reproduce the fourteen manuscript figures and the supplementary detector-delivery plot, install matplotlib in a plotting environment and run:

```text
python examples/make_figures.py my-figures
```

Matplotlib is optional and only used for figure generation. To examine clock margin, shift results-ready times on a supplied scene:

```text
python examples/latency_sweep.py examples/conflict 0 40 80 400
```

## Licence and project scope

The MIT licence is supplied as `Licence.txt` and `LICENSE` at the project root.

The source, synthetic fixtures and bundled host-clock measurements use the MIT licence. The package evaluates one sorting arm with a planar belt, nominal or packet-based forward motion prediction and a fixed home-return service model. It implements an independent replay workflow inspired by upstream sensing and pre-tracking in the GDRCA manuscript. Field grasp success, product recovery by mass and the electrical effect of an alternative scheduling policy require their own records.

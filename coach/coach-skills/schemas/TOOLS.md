# Coach tools (contract for code)

Tools the coach model can call in the **coach chat** and in jobs that need them. All return
pre-aggregated JSON, never raw MyFitnessPal dumps (except the live reads below). Names are suggestions; Claude Code can
rename them to fit the codebase as long as SKILL.md references are updated in the same change.

Rule for every write tool: **code validates, code applies.** The model only asks.

## Read

| Tool | Input | Returns |
| --- | --- | --- |
| `get_weekly_facts` | `iso_week` (optional, default the latest) | a stored check-in: `facts` (`weekly_facts.schema.json`), `verdict`, `rules_applied`, `counts_for_confirmation`, `skip_reason`, `code_adjustments` |
| `get_daily_facts` | `date` (optional, default today) | `daily_facts` (`daily_facts.schema.json`, kind evening) + `lift_sessions`: that day's Hevy sessions, each exercise judged |
| `get_lift_history` | `exercise_id`, `n_sessions` | sessions since last baseline: date, sets (load, reps), top set (effective load, e1RM), status, PR, streaks, notes |
| `get_tracked_exercises` | – | exercises in the synced Hevy history (16 weeks): id, title, Hevy type, bodyweight or not, sessions, last date, `classification` (`counts`/`excluded`/null = not classified yet, counts), paused |
| `get_context_notes` | `from`, `to` | list of `context_note.schema.json` |
| `get_today` | `date?` (default today) | syncs first, then the day's live balance: steps / step goal and steps to go, step kcal vs the goal (today: so far, provisional), the target build-up (base at the step goal, step kcal, each counted session, surplus), macros, eaten, left. Same view as `/today` |
| `get_targets` | – | active phase (week, glycogen window), current targets (base maintenance, surplus, expected counted activity, average daily target, MFP goal = base + surplus, a rest day) + daily targets for the current week |
| `get_training_plan` | – | the saved plan in force today (sessions per weekday with ids, exercise lists) + this week day by day with the user's reports + upcoming lasting changes |
| `get_proposals` | `status` (optional) | list of `proposal.schema.json` |
| `waist_history` | `limit` (optional, default 12) | waist values up to today, newest first: date, cm, `source` (`measured`, or `phase_start`: a phase's setup value `waist_cm_start` on its start date, unless a value was measured that day) |
| `get_block_review` | `number` (optional, default the latest) | a sent block review of the current (or latest) phase: number, period, sent at, text, `facts` (`block_facts.schema.json`) |
| `get_coach_profile` | – | `{profile: {key: value}}`: short entries (preferences, known issues); also in every call's state snapshot |
| `load_skill` | `name` | SKILL.md of another skill from the index |

## Live reads (MyFitnessPal and Hevy, through the api)

In the coach chat (every task that gets all tools) the model also gets these api MCP tools,
with the api's own descriptions and schemas, listed at start-up: `fitness_get_day`,
`fitness_get_activity`, `fitness_get_exercise`, `fitness_get_exercise_entries`,
`fitness_get_note`, `fitness_get_trends`, `fitness_search_food`, `hevy_get_account`,
`hevy_list_workouts`, `hevy_get_workout`. Raw, not aggregated: use them to look things up
and explain ("what did I eat on Tuesday?", "which entry looks like a typo?", "what did I do
on pull-ups last week?"), never to compute targets or decisions. Results over 20,000
characters come back cut (`truncated: true`). The list is read-only in code
(`fa_coach/live_tools.py`); no MFP or Hevy write is reachable, and the api may be
unreachable (then the tools are missing for a while).

## Write

| Tool | Input | What code does |
| --- | --- | --- |
| `propose_change` | `type`, `delta_kcal` or `new_values`, `reason`, `source`, `based_on_week`, `is_phase_first_change`, `counter_of`, `returning_rejected_proposal_id`, `agent_disagrees` | Runs guardrails (below). Stores a `proposal` with status `open` or `blocked_by_guardrail` and returns it with `guardrail.violations`. The user's own request or counter is never blocked by a guardrail: it opens a card, and the rules it breaks come back as `advice` (on the card as the coach's advice); only `invalid_values` (arithmetic) blocks it, and then `options` says what would fit. Never applies anything. |
| `add_rejection_reason` | `proposal_id`, `reason` | Stores `user_reason` on a rejected proposal. |
| `add_context_note` | `context_note` without `id` / `created_at` / `text` | Stores the note with the user's message as `text` (unchanged); returns the stored note. A heavy sport week is a note tagged `sport_load` covering those days. |
| `delete_context_note` | `id` | Removes a wrong note (e.g. a `sport_load` week that wasn't heavy after all). |
| `mark_baseline_reset` | `exercise_id`, `reason` (`technique_change`/`rom_change`/`exercise_swap`/`other`), `date` (default today) | The exercise's first session on or after `date` starts a new baseline (not judged, no PR); returns that session's date (null = the next session). The training-feedback reset buttons do the same for their session. One reset per exercise and day (a repeat changes nothing). |
| `unmark_baseline_reset` | `exercise_id`, `from_date` (default the latest reset's day) | Removes that reset; the history is compared as usual again. No tap. The **Not a reset** button also removes a reset recorded for that session or day in the meantime. |
| `set_exercise_paused` | `exercise_id`, `paused`, `reason` | Injury pause on/off, only after the user agreed (an injury note alone never pauses). A paused exercise is logged but not judged: no PR, stall, reset question or progression vote. |
| `classify_exercises` | `exercises`: [{`exercise_id`, `classification` (`counts`/`excluded`), `reason`}] | Stores the model's classification (or the user's flip) per exercise; the id must be in the synced Hevy history. Only counting lifts decide `progression_met`, stalls and the deload signal; excluded ones are logged and their PRs named. Unclassified exercises count. |
| `set_session_status` | `date` (this or last week), `status` (`skipped`/`done`/`extra`/`clear`), `session_id` (planned session) or `type` + `name` (extra), `extra_id` (clear an extra); for done/extra kcal: `kcal` (the user's number only) or `activity` + `duration_min`, and `kcal_estimate` only when code can't estimate | One day only: a planned session skipped or done, an extra session, or a report undone. kcal order: the user's `kcal` (always wins, `reported`); code's estimate = `activity.met_by_activity` MET × current 7-day trend weight × hours (`estimated`); the model's own `kcal_estimate` when code can't (unknown activity, no trend weight; `model_estimate`). Wrestling and lifting without the user's kcal count their setup values. Missing duration → the tool says to ask once (or pass it if the description makes it obvious). Returns that day and `reported` {kcal, kcal_source, kcal_counted, say}. |
| `update_training_plan` | `days` (weekday → full session list), `exercise_lists` (name → items or null), optional `from` | Lasting change: a new plan version from `from` (default today, this week at the earliest); earlier days keep their plan. Returns the new plan. |
| `record_setup_value` | `key` (a `phase_setup` property, `logistics.<key>` for logistics), `value` | During a phase setup: stores the value as soon as it's given or accepted (a "yes" to the model's suggestions records each one; on "you choose" the model's own pick, said to be its estimate), validated against `phase_setup.schema.json` (hard: the type and what the math needs); a value outside its sensible range (the schema's `advised`, fat outside `macros.fat_g_per_kg_min..max`, week-1 increase outside `start.week1_increase_kcal`, a cut's deficit past `cut.max_deficit_kcal`) is recorded with `advice`, never refused (`setup_advice.py`); returns what's still needed (`exercise_classification` while an exercise in the Hevy history isn't classified). During an active phase: any value changes from today (earlier days keep theirs). One that doesn't move targets (logistics, photos, time goal, waist, step goal, block weeks, end date) applies at once (`updated`, `applies_from`). One that can (`setup_targets.MOVES_TARGETS`: start values, calibration, fat, week-1 increase, a cut's level or goal: code recomputes the deficit and band; a goal clears the level, a level decides again; without targets in force it is refused, nothing recorded) becomes a `setup_change` proposal (`calibration_change` for calibration values alone) with a card: old → new targets and the MFP goal, the coach's advice (ranges, and the calorie rules for how far the average moves), approve / reject. Returns `proposal` and `targets` {before, after}; the tap applies the setup change, a targets row from today and the MFP goal once. No room for carbs: {applied: false, problem, options}. |
| `revert_setup_value` | `key` | The active phase's latest change of that value goes back to the value before (the phase's default when there was none), from today; the days it covered keep it. A direct change (`record_setup_value`) goes back without a tap (made today: removed); a change that came with new targets goes back through a card, with every value it changed (a cut's goal and level together). Refused when the value is as set at phase start. |
| `start_phase` | – | Builds the setup from the recorded values, validates it, stores it as pending and returns a **week-1 preview** computed by code (average daily target, MFP goal, daily targets by day type, macros). When protein and fat alone leave no room for carbs on the rest day it returns `{previewed: false, problem, options}` instead (not an error; options as for `propose_change`, plus `smaller_deficit` with `deficit_kcal` and `levels_that_fit` for a cut, `higher_start` otherwise). Code sends the preview card with `confirm_phase_start` / `edit_phase_start`; the phase starts only on confirm (atomic claim, once); code then sets the MFP goal once and adds to the card whether MFP shows it (no model tool can set the MFP goal). |
| `confirm_day` | `date` (today or earlier), `kind` (`complete`: a low day is all the user ate; `real`: a high day is not a typo) | Stores a day confirmation at the day's synced kcal (the coach never writes to MFP). A confirmed day counts normally: a suspected partial day is then in the totals, logging completeness, adherence and the maintenance estimate. The confirmation lapses when the day's kcal change in MFP (code checks the day again). Refused when no food is logged that day. The day-question buttons **That's all I ate** and **Real** do the same. |
| `request_phase_end` | `mode` (`end` or `undo`), `reason` | `end`: only when the user asks to end the active phase without starting a new one. Sends a confirm card with `confirm_phase_end` / `cancel_phase_end`; changes nothing itself. Confirm (atomic claim, once) ends the phase: its last day is yesterday, no target from today, open proposals withdrawn, weekly check-ins, evening reminders and measurement reminders stop, training feedback and day questions keep running; the phase stays in the history. Ended on its start day, it is erased instead (the card says so). `/endphase` sends the same card. `undo`: only when the user's message explicitly asks to undo or erase a phase. The card is about the active phase, else the latest ended one, and lists what Confirm deletes with counts (the phase and its setup, targets, proposals, weekly verdicts and reports); Confirm deletes them in one transaction, other phases and the days' day questions and confirmations stay. The MFP goal is never touched. |
| `end_block` | `reason` | Only when the user says their training block is done: ends the current block today (the next starts tomorrow and runs `block_weeks` weeks) and sends the block review right away (stored once). Refused without an active phase or when a block already ended today. |
| `record_body_fat` | `pct`, `date` (optional, default today; not in the future) | The user's own body-fat estimate (never a scale's reading); it wins over the photo estimate for its date. Returns what was stored, `photo_estimate_pct` (the photo estimate it overrides, or null) and `advice_sent`: code sent the mini-cut / end-of-bulk advice (newest estimate at the phase's `body_fat.advise_near_pct`, at most once per 4 weeks). |
| `update_coach_profile` | `patch`: `{key: value or null}` | Sets or (null) removes short entries; returns the whole profile. The reply tells the user what changed; `/profile` shows it. |

**Undo** (coach-chat CC-UNDO; no tap, none of these moves targets unless noted): a reset →
`unmark_baseline_reset`; a classification → `classify_exercises` with the other value; a
pause → `set_exercise_paused` `paused: false`; a skipped, done or extra session →
`set_session_status` `clear`; a context note → `delete_context_note`; a setup value →
`revert_setup_value` (a target-moving one comes back as a card); a plan change →
`update_training_plan` with the old plan; a profile entry → `update_coach_profile` null; a
body-fat estimate → `record_body_fat` again for that date (the latest wins); an approved
calorie change → a new `propose_change` the other way (a card); a phase →
`request_phase_end` `undo` (a card).

The plan is seeded once from the CSV in `coach/data/training_plan.csv` and afterwards
changes only through `update_training_plan` and `set_session_status`; the CSV is never re-read.

**Counted activity** (code, per day): Strava runs count at their kcal × `run_kcal_discount`
(HealthKit copies and HealthKit "Strength training" never count); a planned run marked done
counts with its reported kcal (discounted) only when Strava has no run that day. Each Hevy
session counts `lifting_kcal_per_session` (a planned lift marked done without a Hevy session
counts the same). Planned wrestling counts `wrestling_kcal_per_session` unless reported
skipped. Extras count with their stored kcal, whatever the source (runs discounted, so a run
without Strava estimated from its duration is discounted like a synced one); wrestling and
lifting extras without kcal count their setup values. Optional sessions that
didn't happen count nothing and need no report.

Buttons (`approve_proposal`, `reject_proposal`, `counter_proposal`, `confirm_phase_start`, …)
are handled by code directly; the model is only called afterwards if a reply needs writing.

## `propose_change` guardrails (code)

Code checks all of these on every proposal. The coach's own proposals (`weekly_decision`,
`phase_review`) are `blocked_by_guardrail` if any of them hold. The user's own (`user_request`,
`user_counter`) are blocked only by `invalid_values` (arithmetic): every other violation is
stored the same way but the proposal stays `open`, with the violations in `advice` (the card
lists them under "The coach advises against it"; one tap applies it).

1. `calorie_change` and `|delta_kcal| > decisions.max_change_kcal`, unless `is_phase_first_change`
   and the delta is within the phase's start range → `exceeds_max_change`.
2. Fewer than `decisions.confirmation_weeks` usable weeks since the last applied change
   (`confirmation_weeks_fast_lane` when the verdict's scenario is the phase's "too fast"
   scenario: reverse_bulk `E`, cut `too_fast`). The week after a change counts as week 1;
   for a change from a weekly check-in (or a counter to it) that is the week after the
   verdict week, whatever day the user approves → `lockout`.
3. Stored verdicts don't show the required consecutive usable weeks pointing the same
   direction → `confirmation_not_met`. A `user_counter` in the same direction as the
   proposal it replaces inherits that proposal's confirmation; a counter in the other
   direction, and any `user_request`, is checked normally. `phase_start` skips 2–4.
4. Same direction as the last rejected proposal and fewer than
   `decisions.rejected_return_weeks` usable weeks since the rejection still pointed that way
   → `rejected_return_too_early`.
5. `based_on_week` was unusable → `week_unusable`; weekly adherence failed → `adherence_gate`.
6. `calibration_change` or setup change with values outside their sensible ranges
   (`phase_setup.schema.json`'s `advised`, the phase's fat and week-1 increase ranges, a
   cut's `cut.max_deficit_kcal`; code: `setup_advice.py`) → `out_of_range` (advice on the
   user's own proposal); keys other than `run_kcal_discount`, `wrestling_kcal_per_session`,
   `lifting_kcal_per_session`, or a value below 0 → `invalid_values`. Any change that leaves
   the rest-day target (the MFP goal, the lowest target) less than protein × 4 + fat × 9 kcal
   (carbs below 0, so also a target of 0 or less) → `invalid_values`, and the result carries
   `options`: `smaller_change` (`delta_kcal`, the largest change that fits) and, when fat is
   above its floor, `fat_at_floor` (`fat_g_per_kg`, and `delta_kcal`: as asked if it fits there,
   else the largest that does). Protein has no range, so no protein option.
7. `weekly_decision` only (the verdict's own proposal; user requests and counters keep
   1–5): the direction must be the one the phase's scenario calls for (reverse_bulk: C
   increase, E decrease, every other scenario no calorie change), and the size the one the
   trend calls for: `decisions.large_step_kcal` when the 7-day rate is
   `decisions.far_off_margin_kg_per_week` or more outside the band, else
   `decisions.small_step_kcal` (±25 kcal; a phase's first change keeps its start range)
   → `size_or_direction_mismatch`, saying what code expected.

Not a guardrail: other open proposals may coexist (no stacking rule). An identical open
proposal should be referenced, not duplicated (idempotency).

Each violation also gets a line in `guardrail.details`: `{violation, text, earliest_checkin}`
(what failed and the first weekly check-in that could pass it if the weeks until then count;
null when waiting doesn't help, e.g. a too-large change). The proposal is "based on" the
given `based_on_week`, else the replaced proposal's week (counters), else the latest stored
check-in. The "too fast" scenario per phase is in code (reverse_bulk `E`, cut `too_fast`).
A `calibration_change` is checked by 6 only. A `setup_change` (from `record_setup_value`,
always the user's own, so advice) is checked by 6 for its calibration values, the phase's
ranges for fat and the week-1 increase (`out_of_range`), and 1–5 for the change of the
average daily target it makes; no room for carbs gives `invalid_values` and `options`
(`smaller_deficit` for a cut, `higher_start` otherwise, `fat_at_floor`). On approve it
updates the setup from today (`setup_changes` source `setup_change`, ref the proposal) and
adds a targets row from today: the start formula's part moves (base = maintenance minus
expected activity; the reverse's surplus from starting calories + week-1 increase; a cut's
deficit), approved calorie changes on top stay. A row that moves the average daily target
counts as a calorie change (lockout); one that doesn't is like a calibration change.

On **approve** (one atomic claim, so a double tap applies once): apply delta to
`surplus_kcal` and the average daily target from today, macros at the current macro reference
weight, then set the MyFitnessPal goal to base maintenance + the new surplus (a rest day;
activity comes on top) once, read it back, never retry (a failed or uncertain write is
reported; the coach targets stay as approved). Without MFP premium, macros may be stored
rounded to a 5 % split: calories matching and each macro within 5 % of the calories counts
as set (the card says MFP shows rounded macros; the exact grams are in the coach).
Other open calorie proposals become `superseded` (they were based on the old targets).
A calibration change updates the phase's setup value (counted from today) and recomputes
the targets from today, keeping the measured maintenance: the expected counted activity
moves by what the new values change over the last 28 days; when maintenance includes
activity, base maintenance moves the other way, so the average stays and only the days'
targets shift. The surplus never changes, so it doesn't restart the lockout. When base
moved, the MFP goal (base + surplus) moves with it and is set once like a calorie change.
The proposal card and the approval say what MyFitnessPal will show. The next weekly report lists the
change (`changes_applied`).
On **reject**: code asks for an optional reason; store it with `add_rejection_reason`.
On the **counter** button: code asks for the user's number; the proposal stays open
(`counter_awaited` in the state snapshot, for a day). A reply that is just a number
("+50", "make it 80") is code's: a bare number keeps the proposal's sign; a calibration
proposal with one value takes the number as that value. Code creates the proposal with
`source=user_counter`, `counter_of` set, and, if it differs from the coach's own proposal at
the root of the counter chain, says once on the new card what the coach would have chosen
(`agent_disagrees`). Any other reply goes to the chat (`propose_change` with
`counter_of`). When the counter is open, the old one becomes `superseded`; when it is
blocked, the old one stays open and the user is told which guardrail and when. Every tap removes that proposal's buttons from its cards
and shows the outcome (the counter tap changes nothing, so its buttons stay).

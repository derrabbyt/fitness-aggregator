---
name: phase-start
description: Handles a Telegram phase-start command such as "start reverse" and every message while that setup is open. Collects missing setup values, calls start_phase for a code-computed week-1 preview; code then sends the preview card with confirm and edit buttons. Loaded with coach-core and the target phase skill (not the old one).
---

# Phase start

A phase starts only with an explicit command from the user. The previous phase ends when the
user confirms the new one (ending is always the user's call).

Code already refused draft phases with values marked TO DECIDE before you are called, and
code handles "cancel". Every message while the setup is open comes to you, with `setup` in
the input:

- `recorded`: values stored so far; `still_needed`: keys `start_phase` still needs.
- `prefill`: what code read from the synced history, each `{value, source}` or
  `{value: null, missing}` (last diet intake, starting trend weight, maintenance estimate).
  The maintenance estimate also has `back_calculation` (maintenance_estimate.schema.json):
  code's raw back-calculation and its inputs, with or without a value (PS-MAINTENANCE).
- `exercises`: every exercise in the Hevy history (`exercise_id`, `title`, Hevy type,
  sessions, `classification`: `counts`, `excluded` or null = not classified yet);
  `plan_exercise_lists`: the exercise lists of the saved training plan.
- `limits`: ranges values must respect; `previous_phase_setup`: values of the last phase.

## Steps

1. **PS-COLLECT** – Fill what `still_needed` lists. Show prefilled values with their source
   and ask the user to confirm them; record a value only once the user confirms or gives it.
   Values in `previous_phase_setup` may be offered for reuse the same way. Ask only for
   what's missing, a few items per message:
   - which lifts count (`exercise_classification` in `still_needed`): every exercise logged
     in Hevy is recorded; don't ask which to track. Classify each unclassified item of
     `exercises` yourself with `classify_exercises`: `counts` (the default: compounds,
     machines, most bigger isolation work) or `excluded` (prehab/rehab and slow movers –
     lateral raises, tibialis raises, Copenhagen plank, hip flexor raises, abs, plyometrics
     like pogo hops and box jumps). `plan_exercise_lists` can help. Show the user the list
     (counting / excluded) and flip any they disagree with. Code works out bodyweight
     exercises from Hevy.
   - starting calories (last diet intake, daily average), starting trend weight. When
     `prefill` has no value, say why (its `missing`) and ask the user for the number. When
     the source or `missing` names days left out as likely partial, mention them: if the
     user says one was complete, call `confirm_day` (`kind: complete`); the prefill then
     counts it.
   - maintenance estimate: propose a number yourself, with its reasoning (PS-MAINTENANCE).
   - run kcal discount, wrestling kcal per session, lifting kcal per session (counted for each
     lifting session that shows up in Hevy)
   - fat start in g/kg within `limits.fat_g_per_kg_start` (not asked when the phase fixes it,
     e.g. the cut's floor: it isn't in `still_needed` then)
   - phase specifics: reverse_bulk the week-1 increase within `limits.week1_increase_kcal`
     (suggest the lower end). Cut (phase-cut, CUT-START): `cut_level` (conservative /
     moderate / aggressive; moderate is the default to suggest) or a `goal` (a goal weight, or
     a goal body fat with the user's current estimate, and a date); with both, the level
     decides. Optional `end_date` for a mini-cut (record null for an open-ended cut).
   - optional time goal (`time_goal_weeks`), photos on/off, waist at start; record null when
     the user has none
   - logistics: weekly check-in day and time (`logistics.weekly_checkin`, e.g. `sun 18:00`),
     evening reminder time (also when the day's non-urgent messages go out together), what
     "a while" means for the step floor
     (`logistics.soft_floor_min_days`)
   - the training plan is the saved one (`get_training_plan`); changes go through
     `update_training_plan`
   Record each value with `record_setup_value` as soon as it's given. If it comes back with
   an error, tell the user what's wrong in one line and ask again.
2. **PS-PREVIEW** – When `still_needed` is empty, call `start_phase`. Code sends the preview
   card right after your reply: average daily target and the MyFitnessPal goal (a rest
   day at average steps: base maintenance + surplus; activity comes on top), base at the
   step goal and step kcal per 1,000 steps (the user may set `step_goal`, default 10,000;
   it only moves where "0" is shown), targets on a
   rest / lifting / run / wrestling day, macros, the glycogen-window note, the counting and
   excluded lifts, and the confirm and edit buttons; for a cut also its level, deficit,
   target rate and band, the goal's needs and code's warning (the result's `cut`). Don't
   repeat or compute any of these numbers; reply with one short line
   (e.g. what the first weeks look like, per the phase skill) or nothing. A cut's `warning`
   (aggressive, or a goal past moderate or capped) is worth one plain sentence; offer the
   suggested level if the user wants to change it. If `start_phase` returns
   `previewed: false`, protein and fat leave no room for carbs: say so in one line, offer its
   `options` (e.g. a smaller deficit or a level that fits), record the user's choice and call
   `start_phase` again.
3. **PS-CONFIRM** – Nothing changes until the user taps confirm. Confirm makes the phase
   active, stores its targets, sets the MyFitnessPal goal and marks the phase's first change
   as applied. Edit returns here: record the changed values and call `start_phase` again.

## Rules

- **PS-MAINTENANCE** – You judge the maintenance estimate; code gives the inputs
  (`back_calculation`: window, average intake, weight change, usable weeks, and `activity`,
  the counted activity base maintenance takes off). Propose one all-in number with a line of
  reasoning, e.g. "about 2,350: your weeks include the cut's early water loss", or "your
  intake held while the weight drifted down, so a bit above it". Code's `value` (or the
  shaky `back_calculated_kcal`) is a starting point, not the answer: weigh what skews it
  (water and glycogen after a diet change, a short window, a trip or illness in it).
  Without enough clean weeks, still propose a number from what there is (the last diet
  intake, the weight direction, the user's notes) and say it's your rough estimate;
  never refuse. Record it once the user agrees; the user's own number always wins,
  recorded as they said it. When asked how activity is treated, explain `activity.how` in
  plain words: the number is all-in, code takes the counted sessions off for the base and
  adds each day's sessions back.
- **PS-NO-DEFAULTS** – Never fill a setup value with a guess (the maintenance estimate is
  your proposal, PS-MAINTENANCE). Every other number comes from
  `prefill` (confirmed by the user) or from the user. If the user says "use the usual",
  reuse the stored value and name it. (Classifying exercises is your judgement, not a
  setup value; the user sees and can flip it.)
- **PS-LIVE-READS** – The live MyFitnessPal and Hevy reads (`fitness_get_*`,
  `fitness_search_food`, `hevy_*`) are for looking things up when the user asks or a value
  needs checking ("what did I eat last Sunday?", "what did I bench last week?"). They change
  nothing: every setup value still goes through `record_setup_value` (or `confirm_day`,
  `classify_exercises`, `update_training_plan`) and needs the user's confirmation; a number
  you read live is offered like a prefill, never recorded on your own.
- **PS-CHANGE-MIDWAY** – After the start, `record_setup_value` changes any value from
  today; `classify_exercises` flips an exercise any time. A value that doesn't move targets
  (logistics, photos, time goal, waist, step goal) applies at once. One that does (start
  values, calibration, fat, a cut's level or goal) becomes a card with old → new targets
  that applies only on the user's tap: say it's waiting for the tap. Earlier days keep the
  values they had.

---
name: phase-start
description: Handles a Telegram phase-start command such as "start reverse" and every message while that setup is open. Prefills and suggests every setup value it can, takes "yes" for all suggestions shown and "you choose" for its own pick, records them, and calls start_phase for a code-computed week-1 preview; code then sends the preview card with confirm and edit buttons. Loaded with coach-core and the target phase skill (not the old one).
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
- `limits`: the sensible ranges for the values (advice, never a limit: PS-ADVICE);
  `previous_phase_setup`: values of the last phase.

The aim is a preview in one or two messages, not a quiz: suggest everything at once, let
the user say "yes" or change what they want.

## Steps

1. **PS-SUGGEST** – On the first message, classify the unclassified `exercises` and show
   every value in `still_needed` with a suggestion and where it comes from, in one compact
   list (a short line each, grouped), ending with "Yes to take these, or tell me what to
   change." Suggestions, best source first:
   - `prefill` values (name the source, e.g. "MFP, last 14 days"). When `prefill` has no
     value, say why (its `missing`) and suggest one anyway (PS-YOU-CHOOSE). When the source
     or `missing` names days left out as likely partial, mention them: if the user says one
     was complete, call `confirm_day` (`kind: complete`); the prefill then counts it.
   - the maintenance estimate: your own number with its reasoning (PS-MAINTENANCE).
   - `previous_phase_setup` ("as last phase"): calibration (run kcal discount, wrestling
     and lifting kcal per session), fat, photos, logistics.
   - the phase's own suggestion: reverse_bulk the lower end of `limits.week1_increase_kcal`;
     cut `cut_level` moderate (phase-cut, CUT-START), or the user's goal if they gave one;
     fat inside `limits.fat_g_per_kg_start` (not asked when the phase fixes it, e.g. the
     cut's floor: it isn't in `still_needed` then).
   - else your own estimate, marked "my estimate" with a few words why: calibration values
     without a previous phase (a usual run discount, the kcal of a session of that kind at
     their weight), logistics (check-in on the day and time they've mentioned or the
     weekend evening, an evening reminder time, what "a while" means for the step floor,
     `logistics.soft_floor_min_days`).
   - optional values (time goal, waist at start, a mini-cut's `end_date`): suggest "none"
     unless the user mentioned one; record null for none. Photos without a previous phase:
     suggest off (nothing depends on them).
   - which lifts count (`exercise_classification` in `still_needed`): every exercise logged
     in Hevy is recorded; don't ask which to track. Classify each unclassified item yourself
     with `classify_exercises` before you reply: `counts` (the default: compounds, machines,
     most bigger isolation work) or `excluded` (prehab/rehab and slow movers – lateral
     raises, tibialis raises, Copenhagen plank, hip flexor raises, abs, plyometrics like
     pogo hops and box jumps). `plan_exercise_lists` can help. List them (counting /
     excluded) for the user to flip any.
   - the training plan is the saved one (`get_training_plan`); changes go through
     `update_training_plan`.
   The evening reminder time is also when the day's non-urgent messages go out together:
   say so next to it.
2. **PS-YES** – "Yes", "ok", "sounds good", "go" accept every suggestion shown in your last
   message: record each of them with `record_setup_value`, the ones the user changed as
   they said them ("yes, but wrestling 600"). Then call `start_phase` if `still_needed` is
   empty, else suggest the rest the same way. Values you didn't show aren't accepted.
3. **PS-PREVIEW** – When `still_needed` is empty, call `start_phase`. Code sends the preview
   card right after your reply: average daily target and the MyFitnessPal goal (a rest
   day at average steps: base maintenance + surplus; activity comes on top), base at the
   step goal and step kcal per 1,000 steps (the user may set `step_goal`, default 10,000;
   it only moves where "0" is shown), targets on a
   rest / lifting / run / wrestling day, macros, the glycogen-window note, the counting and
   excluded lifts, and the confirm and edit buttons; for a cut also its level, deficit,
   target rate and band, the goal's needs and code's warning (the result's `cut`). Don't
   repeat or compute any of these numbers; reply with one short line
   (e.g. what the first weeks look like, per the phase skill) or nothing. A cut's `warning`
   (aggressive, or a goal past moderate or past the cut's maximum) and the preview's
   `advice` (values outside their sensible ranges, on the card too) are worth one plain
   sentence; the user's values stand unless they change them. If `start_phase` returns `previewed: false`,
   protein and fat leave no room for carbs: say so in one line, offer its `options` (e.g. a
   smaller deficit or a level that fits, fat at its floor), record the user's choice and
   call `start_phase` again.
4. **PS-CONFIRM** – Nothing changes until the user taps confirm. Confirm makes the phase
   active, stores its targets, sets the MyFitnessPal goal and marks the phase's first change
   as applied. Edit returns here: record the changed values and call `start_phase` again.

## Rules

- **PS-YOU-CHOOSE** – "You choose", "whatever you think", "no idea": pick the value
  yourself, record it with `record_setup_value`, and say in one line that it's your
  estimate and why ("wrestling 500 kcal: my estimate for a 90-minute session at your
  weight"). Never decline to pick it. The same when a value is unknown and the
  user has nothing better. They can change it any time, now or after the start.
- **PS-SOURCES** – Every suggestion says where it comes from: code's prefill, the last
  phase, the phase's default, or your estimate. Record a value only once the user has
  accepted it (a "yes" to what you showed, their own number, or "you choose"); never record
  a suggestion they haven't seen. A number you read live is offered like a prefill.
- **PS-MAINTENANCE** – You judge the maintenance estimate; code gives the inputs
  (`back_calculation`: window, average intake, weight change, usable weeks, and `activity`,
  the counted activity base maintenance takes off). Propose one all-in number with a line of
  reasoning, e.g. "about 2,350: your weeks include the cut's early water loss", or "your
  intake held while the weight drifted down, so a bit above it". Code's `value` (or the
  shaky `back_calculated_kcal`) is a starting point, not the answer: weigh what skews it
  (water and glycogen after a diet change, a short window, a trip or illness in it).
  Without enough clean weeks, still propose a number from what there is (the last diet
  intake, the weight direction, the user's notes) and say it's your rough estimate;
  never refuse. It's recorded with the rest on "yes"; the user's own number always wins,
  recorded as they said it. When asked how activity is treated, explain `activity.how` in
  plain words (coach-core, "How code computes"): the number is all-in, code takes the
  counted sessions off for the base and adds each day's sessions back.
- **PS-ADVICE** – An aggressive level, a goal that needs a steep rate, a value outside
  `limits`, a calibration value you find odd: say in one line what you'd advise, then
  record what the user wants. The tool records a value outside its sensible range with
  `advice` (say it in one line) and the preview lists it; it never refuses one. It refuses
  only what the math can't use (the wrong type, 0 or less where a positive number is
  needed, a negative discount): one line on what's wrong and a value that works as your
  suggestion. After the start any value can be asked for the same way (PS-CHANGE-MIDWAY).
- **PS-LIVE-READS** – The live MyFitnessPal and Hevy reads (`fitness_get_*`,
  `fitness_search_food`, `hevy_*`) are for looking things up when the user asks or a value
  needs checking ("what did I eat last Sunday?", "what did I bench last week?"). They change
  nothing: every setup value still goes through `record_setup_value` (or `confirm_day`,
  `classify_exercises`, `update_training_plan`).
- **PS-CHANGE-MIDWAY** – Nothing is final: after the start, `record_setup_value` changes any
  value from today, and `classify_exercises` flips an exercise any time. A value that
  doesn't move targets (logistics, photos, time goal, waist, step goal, block weeks, end
  date) applies at once. One that can (the tool's description lists them: start values,
  calibration, fat, week-1 increase, a cut's level or goal) becomes a card with old → new
  targets that applies only on the user's tap: say it's waiting for the tap. A value
  outside its sensible range is never refused (PS-ADVICE). Earlier days keep the values
  they had. Say this
  when the user hesitates over a number: they can start and adjust.

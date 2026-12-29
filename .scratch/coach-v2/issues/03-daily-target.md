# 03: Daily target maths and stored numbers

Status: ready-for-agent

Blocked by: 01

Spec: ../spec.md

## What to build

The only coaching maths in code: day target = base (at the step goal) + k x (steps - step goal) (k from weight as in v1) + lifting kcal x Hevy sessions (default 250) + Strava run kcal as is + reported activities' kcal. Macros from protein/fat g/kg, carbs the rest.
Targets and phase are stored versioned (valid_from), so past days use the numbers in force then; every change lands in `changes` with its reason. Functions to set targets/phase that tools and web Setup both call.

## Done when

- [ ] Tests: rest day, step day above/below goal, lift + run + activity day, a past day under older targets
- [ ] MFP goal = base target (rest day at the step goal), written once per approved change (port `mfp_goal.set_once`)

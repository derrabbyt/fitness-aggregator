# 05: Maintenance: code's inputs, the model's number

**What to build:** `phases.maintenance_estimate` also returns its inputs: window, average intake, weight change, activity subtracted, usable weeks. Phase start and the phase review hand them to the model, which proposes a number with reasoning (e.g. early-cut water inflating it); the user's value always wins. Without enough clean weeks the model still proposes one (no refusal).

**Blocked by:** None

**Status:** ready-for-agent

- [ ] Tests: inputs returned; phase start with too little data still gets a proposed number from the (fake) model and records the user's override
- [ ] Schema/example for the facts
- [ ] Tests green

Spec: `.scratch/coach-control/spec.md`.

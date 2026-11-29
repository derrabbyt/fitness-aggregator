# 02: Change any recorded value mid-phase

**What to build:** Drop "fixed for this phase" (`START_KEYS`) and "only through a proposal" (`CALIBRATION_KEYS`) in `record_setup_value`. A change is recorded from today; if it moves targets (maintenance, starting calories, calibration, cut level/goal -> deficit and band, fat g/kg, step goal) code computes old -> new targets and the MFP goal and sends a `setup_change` card; the tap writes the setup change, a new `targets` row from today and the MFP goal once. Values that don't move targets (logistics, photos, time goal) apply directly.

**Blocked by:** 01

**Status:** ready-for-agent

- [ ] Tests: maintenance change -> card with old/new, tap applies targets + one MFP write; cut level change recomputes deficit and band; logistics change applies directly; nothing changes before the tap
- [ ] Tests green

Spec: `.scratch/coach-control/spec.md`.

/**
 * Setup's read models (coach/coach-skills/schemas/web_setup*.schema.json).
 * A section is a part of `setup` with a one-line summary; a section the coach
 * doesn't send yet shows as coming soon (see setup-sections.ts).
 */

/** web_setup_summary.schema.json */
export interface SectionSummary {
  summary: string;
}

/** web_setup.schema.json: the envelope plus one part per section key. */
export interface SetupView {
  phase_active: boolean;
  setup_open: boolean;
  [section: string]: SectionSummary | boolean | undefined;
}

/** web_setup_phase_targets.schema.json */
export interface PhaseTargetsView {
  phase: { phase_id: string; name: string; start_date: string; week: number | null } | null;
  targets: {
    valid_from: string;
    base_maintenance_kcal: number;
    avg_day_steps: number | null;
    base_at_step_goal_kcal: number;
    surplus_kcal: number;
    avg_daily_target_kcal: number;
    mfp_goal_kcal: number;
    at_step_goal: { rest: number; lifting: number; wrestling: number };
    today: { kcal: number; protein_g: number; carbs_g: number; fat_g: number } | null;
  } | null;
  step_goal: Range & { value: number; default: number; editable: boolean; undo: Undo | null };
  /** The part `values` (web_setup_values.schema.json). */
  values: PhaseValues;
}

/** web_setup_values.schema.json: the phase's recorded values. */
export interface PhaseValues {
  editable: boolean;
  items: PhaseValue[];
  pending: { id: string; change: string; created_at: string }[];
}

/** A cut's goal (phase_setup.schema.json): body fat without the current one takes the latest estimate. */
export interface CutGoal {
  weight_kg?: number;
  body_fat_pct?: number;
  current_body_fat_pct?: number;
  date: string;
}

export interface PhaseValue {
  key: string;
  label: string;
  /** goal: a cut's goal, a weight or a body fat by a date (`CutGoal`), or null. */
  kind: 'number' | 'boolean' | 'choice' | 'date' | 'goal';
  value: number | boolean | string | null | CutGoal;
  text: string;
  unit: string;
  min?: number;
  max?: number;
  step?: number;
  options?: string[];
  /** A change can move targets: it may go to Telegram as a card (the outcome says). */
  moves_targets: boolean;
  editable: boolean;
  undo: Undo | null;
}

/**
 * The latest change of a setup value since the phase start, which
 * `setup/revert` undoes (web_setup_values.schema.json#/$defs/undo).
 * `needs_tap`: it came with new targets, so the undo is a card in Telegram.
 */
export interface Undo {
  valid_from: string;
  back_to: unknown;
  back_to_text: string;
  needs_tap: boolean;
}

/** What a setup edit did: applied, sent to Telegram as a card, or that card already waits. */
export interface Outcome {
  status: 'applied' | 'sent' | 'waiting';
  message: string;
  proposal_id?: string;
  /** The ranges the value misses: the user's call, said in `message` too. */
  advice?: string[];
}

/** POST setup/phase-value */
export interface PhaseValueResult {
  outcome: Outcome;
  section: PhaseTargetsView;
}

/** POST setup/revert */
export interface RevertResult {
  outcome: Outcome;
}

/** web_setup_messaging.schema.json */
export interface MessagingView {
  editable: boolean;
  weekly_checkin: { day: Weekday; time: string } | null;
  evening_reminder_time: string | null;
  soft_floor_min_days: number | null;
  /** By field, the values changed since the phase start. */
  undo: Partial<Record<MessagingField, Undo>>;
}

export type MessagingField = 'weekly_checkin' | 'evening_reminder_time' | 'soft_floor_min_days';

export type Weekday = 'mon' | 'tue' | 'wed' | 'thu' | 'fri' | 'sat' | 'sun';

/** web_setup_activity.schema.json */
export interface ActivityView {
  editable: boolean;
  values: Record<ActivityKey, Range & { value: number | null }>;
  pending: PendingCalibration[];
  undo: Partial<Record<ActivityKey, Undo>>;
}

export type ActivityKey = 'run_kcal_discount' | 'wrestling_kcal_per_session' | 'lifting_kcal_per_session';

export interface PendingCalibration {
  id: string;
  new_values: Partial<Record<ActivityKey, number>>;
  created_at: string;
  change: string;
}

/** POST setup/activity */
export interface ActivityResult {
  outcome: Outcome;
  proposal: (PendingCalibration & { referenced: boolean }) | null;
  section: ActivityView;
}

/** A value's hard limits (a sensible range is the coach's advice in the answer, never a limit). */
export interface Range {
  min: number;
  max?: number;
  min_exclusive?: boolean;
}

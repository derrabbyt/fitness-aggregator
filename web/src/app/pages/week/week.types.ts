/**
 * The Week read model (coach v2, coach/src/fa_coach2/views_week.py). The
 * number blocks keep v1's shape (coach-skills/schemas/web_week_*.schema.json);
 * what v2 dropped (bands, adherence tolerance, lift statuses, the plan's
 * session count, flags) is null.
 */
import { Freshness } from '../../api/types';
import { Balance } from '../../ui/format';
import { VsBand, WeightDay } from '../home/weight.types';

export type ProposalStatus = 'open' | 'approved' | 'declined' | 'superseded';

/** GET /api/coach/week?day=YYYY-MM-DD: the check-in week holding the day (default: see views_week.py). */
export interface WeekView {
  iso_week: string;
  start: string;
  end: string;
  is_current: boolean;
  /** The start of the week before / after, for ?day=; null at the first data / the week in progress. */
  prev_start: string | null;
  next_start: string | null;
  phase_week: number | null;
  /** When the weekly message was sent, or is due. */
  checkin_at: string;
  /** The weekly message as sent; null while the week runs or when none was sent. */
  message: { text: string; sent_at: string } | null;
  /** The week's proposals (on the week in progress also every open one). Decided in Telegram. */
  proposals: Proposal[];
  freshness: Freshness;
  weight: WeekWeight | null;
  intake: WeekIntake | null;
  training: WeekTraining | null;
  notes: WeekNotes | null;
}

/** check_in: a finished week; so_far: the week in progress. */
export type WeekSource = 'check_in' | 'so_far';

export interface WeekWeight {
  source: WeekSource;
  trend_kg: number | null;
  prev_trend_kg: number | null;
  weekly_rate_kg: number | null;
  /** week: a finished week's rate; last_7_days: the 7 days ending today (as on Home). */
  rate_window: 'week' | 'last_7_days';
  band: { low: number; high: number } | null;
  vs_band: VsBand | null;
  weigh_ins: number;
  weigh_ins_needed: number | null;
  days: number;
  /** The day before the week to its last day so far. */
  series: WeightDay[];
}

export interface WeekIntake {
  source: WeekSource;
  days: { date: string; eaten_kcal: number | null; target_kcal: number | null;
    logged: 'complete' | 'partial' | 'missing'; balance_kcal: number | null }[];
  balance: Balance;
  average: { eaten_kcal: number | null; target_kcal: number | null; days: number };
  adherence: {
    result: 'pass' | 'fail' | 'not_judged';
    deviation_pct: number | null;
    tolerance_pct: number | null;
    days_logged: number;
    days: number;
  };
  macros: {
    protein: WeekMacro;
    carbs: WeekMacro;
    fat: WeekMacro;
    fiber: { eaten_g: number | null; target_g: number | null; target_max_g: number | null };
  };
}

export interface WeekMacro {
  eaten_g: number | null;
  target_g: number | null;
}

export interface WeekTraining {
  source: WeekSource;
  lifts: {
    progressing: number | null;
    counted: number | null;
    stalls: { exercise_id: string; name: string }[] | null;
    prs: { exercise_id: string; name: string; date: string; e1rm_kg: number | null }[];
    deload_signal: boolean | null;
  } | null;
  sessions: { done: number; planned: number | null; skipped: number | null };
  steps: {
    goal: number;
    average: number | null;
    days_at_goal: number;
    days: { date: string; tracked: boolean; steps: number | null }[];
  };
}

export interface WeekNotes {
  context_notes: { id: string; text: string; applies_from: string; applies_to: string | null; tags: string[] }[];
  flags: { code: string; severity: 'info' | 'watch' | 'action'; detail: string }[] | null;
  deferred: { date: string; text: string }[];
  due_next_week: { date: string; kind: 'waist' | 'photos' }[];
  /** The week's body measurements and reported activities. */
  measurements: { date: string; kind: 'waist_cm' | 'body_fat_pct'; value: number; source: 'user' | 'estimate' }[];
  activities: { date: string; name: string; kcal: number }[];
}

/** A proposal, read-only: approving and declining happen in Telegram. */
export interface Proposal {
  id: number;
  text: string;
  status: ProposalStatus;
  created_at: string;
  decided_at: string | null;
  /** How it was worked out (inputs, script, result), as the coach stored it. */
  calculation: unknown;
}

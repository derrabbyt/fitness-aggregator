/** The Training tab's read model (coach/src/fa_coach2/views_training.py, GET /api/coach/training). */
import { Freshness } from '../../api/types';

/** A session's heaviest working set (4–20 reps, no warm-ups) and its Epley estimated 1RM. */
export interface TopSet {
  load_kg: number;
  reps: number;
  /** Bodyweight lifts: bodyweight plus added weight (minus assistance). */
  effective_load_kg: number;
  e1rm_kg: number;
}

/** The best estimated 1RM ever, with its session's date. */
export interface Pr extends TopSet {
  date: string;
}

export interface TrainingLift {
  id: string;
  name: string;
  bodyweight: boolean;
  last_date: string;
  /** The latest session's best set; null when it had no working set. */
  latest: TopSet | null;
  pr: Pr | null;
  /** The last sessions' estimated 1RM, oldest first. */
  series: { date: string; e1rm_kg: number }[];
}

export interface TrainingActivity {
  date: string;
  /** run: a Strava run from MFP; reported: an activity the user told the coach about. */
  kind: 'run' | 'reported';
  name: string | null;
  distance_km: number | null;
  minutes: number | null;
  pace_min_km: number | null;
  kcal: number | null;
}

export interface TrainingView {
  date: string;
  freshness?: Freshness;
  /** Lifts trained in the last 16 weeks, alphabetically. */
  lifts: TrainingLift[];
  /** The last 28 days, newest first. */
  activities: TrainingActivity[];
}

/** The lift detail's read model (coach/src/fa_coach2/views_training.py, GET /api/coach/lift?id=). */
import { Freshness } from '../../api/types';
import { Pr, TopSet } from './training.types';

export interface LiftPoint {
  date: string;
  e1rm_kg: number;
  /** Beat every earlier session. */
  pr: boolean;
}

export interface LiftSet {
  type: string | null;
  weight_kg: number | null;
  reps: number | null;
}

export interface LiftSession {
  date: string;
  session_id: string;
  sets: LiftSet[];
  best: TopSet | null;
  pr: boolean;
}

export interface LiftView {
  date: string;
  freshness?: Freshness;
  id: string;
  name: string;
  bodyweight: boolean;
  last_date: string;
  latest: TopSet | null;
  pr: Pr | null;
  /** Every session with a working set, oldest first. */
  series: LiftPoint[];
  /** Newest first. */
  sessions: LiftSession[];
}

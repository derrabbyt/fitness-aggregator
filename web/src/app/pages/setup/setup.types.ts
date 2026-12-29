/** The coach's `setup` view (coach/src/fa_coach2/views_setup.py); every setup/* command answers with it. */
export interface SetupView {
  today: string;
  phase: Phase | null;
  phase_kinds: string[];
  targets: Targets | null;
  training_plan: { text: string; updated_at: string } | null;
  notes: Note[];
  profile: { key: string; value: string; updated_at: string }[];
  measurements: Measurement[];
  measurement_kinds: string[];
  changes: Change[];
  /** The scheduled Telegram messages: switched off per message; alerts always go. */
  messages: {
    daily: { enabled: boolean; time: string };
    weekly: { enabled: boolean; when: string };
  };
  /** Only after setup/targets: how the MyFitnessPal goal write went (null when none was needed or possible). */
  mfp_goal?: { status: 'set' | 'not_set' | 'uncertain'; message: string } | null;
}

export interface Phase {
  id: number;
  kind: string;
  start_date: string;
  end_date: string | null;
  goal_rate_kg_week: number | null;
  note: string | null;
  week: number | null;
}

export interface Targets {
  valid_from: string;
  base_kcal: number;
  protein_g_per_kg: number;
  fat_g_per_kg: number;
  step_goal: number;
  lifting_kcal: number;
  kcal_per_step_at_70kg: number;
}

export type TargetField = Exclude<keyof Targets, 'valid_from'>;

export interface Note {
  id: number;
  text: string;
  created_at: string;
  updated_at: string;
}

export interface Measurement {
  id: number;
  date: string;
  kind: string;
  value: number;
  source: 'user' | 'estimate';
}

export interface Change {
  at: string;
  what: string;
  before: unknown;
  after: unknown;
  why: string | null;
  source: 'user' | 'coach' | 'web' | 'migration';
}

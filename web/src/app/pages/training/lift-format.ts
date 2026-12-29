/** Words and numbers for lifts, shared by the Training list and the lift detail. */
import { fmt } from '../../ui/format';
import { TopSet } from './training.types';

/** 100 → "100", 102.5 → "102.5". */
export function kg(n: number): string {
  return fmt(n, Number.isInteger(n) ? 0 : 1);
}

/** "100 kg × 9"; bodyweight lifts show the effective load ("90 kg × 8 · +10 kg"). */
export function setText(s: TopSet | null, bodyweight: boolean): string {
  if (!s) return '–';
  if (bodyweight) {
    const extra = s.load_kg ? `+${kg(s.load_kg)} kg` : 'bodyweight';
    return `${kg(s.effective_load_kg)} kg × ${s.reps} · ${extra}`;
  }
  return `${kg(s.load_kg)} kg × ${s.reps}`;
}

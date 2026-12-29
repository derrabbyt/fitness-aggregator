import { ChangeDetectionStrategy, Component, computed, input } from '@angular/core';
import { Card } from '../../../ui/card';
import { dayLabel, fmt } from '../../../ui/format';
import { WeekNotes, WeekView } from '../week.types';

const KIND: Record<'waist' | 'photos', string> = { waist: 'Waist', photos: 'Photos' };

/**
 * Week's notes: the measurements and activities logged during the week, and
 * (from v1, when present) the check-in's flags (a dot coloured by severity:
 * red needs action, amber to watch, gray for information), the context notes
 * of the week, the observations held back for the report, and the
 * measurements due the week after. Empty groups are left out; nothing at all, no card.
 */
@Component({
  selector: 'app-week-notes-block',
  imports: [Card],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    @if (notes(); as n) {
      @if (!empty()) {
      <app-card [label]="n.flags ? 'Notes and flags' : 'Notes'">
        <div class="body">
        @if (n.measurements.length) {
          <div class="group">
            <div class="sub label">Measurements</div>
            <ul class="list">
              @for (m of n.measurements; track $index) {
                <li><span class="when t2 small num">{{ day(m.date) }}</span><span class="num">{{ measurement(m) }}</span></li>
              }
            </ul>
          </div>
        }
        @if (n.activities.length) {
          <div class="group">
            <div class="sub label">Activities</div>
            <ul class="list">
              @for (a of n.activities; track $index) {
                <li><span class="when t2 small num">{{ day(a.date) }}</span><span>{{ a.name }} <span class="t2 num">· {{ fmt(a.kcal) }} kcal</span></span></li>
              }
            </ul>
          </div>
        }
        @if (n.flags?.length) {
          <ul class="list">
            @for (f of n.flags; track $index) {
              <li><i class="dot" [class]="f.severity"></i><span>{{ f.detail }}</span></li>
            }
          </ul>
        }
        @if (n.context_notes.length) {
          <div class="group">
            <div class="sub label">Context</div>
            <ul class="list">
              @for (c of n.context_notes; track c.id) {
                <li class="stacked"><span class="when t2 small num">{{ span(c.applies_from, c.applies_to) }}</span><span>{{ c.text }}</span></li>
              }
            </ul>
          </div>
        }
        @if (n.deferred.length) {
          <div class="group">
            <div class="sub label">Held for the report</div>
            <ul class="list">
              @for (d of n.deferred; track $index) {
                <li class="stacked"><span class="when t2 small num">{{ day(d.date) }}</span><span>{{ d.text }}</span></li>
              }
            </ul>
          </div>
        }
        @if (n.due_next_week.length) {
          <div class="group">
            <div class="sub label">Due next week</div>
            <ul class="list">
              @for (d of n.due_next_week; track $index) {
                <li><span>{{ kind[d.kind] }}</span><span class="t2 num">{{ day(d.date) }}</span></li>
              }
            </ul>
          </div>
        }
        </div>
      </app-card>
      }
    }
  `,
  styles: `
    .list { list-style: none; margin: 0; padding: 0; display: grid; gap: 8px; }
    .list li { display: grid; grid-template-columns: auto minmax(0, 1fr); gap: 10px; align-items: baseline; overflow-wrap: anywhere; }
    .body { display: grid; gap: 16px; }
    .sub { margin-bottom: 8px; }
    .list li.stacked { display: flex; flex-direction: column; gap: 2px; }
    .when { white-space: nowrap; }
    .dot { width: 8px; height: 8px; border-radius: 99px; background: var(--fill-2); transform: translateY(-1px); }
    .dot.watch { background: var(--warning); }
    .dot.action { background: var(--destructive); }
  `,
})
export class WeekNotesBlock {
  readonly view = input.required<WeekView>();

  protected readonly kind = KIND;
  protected readonly notes = computed(() => this.view().notes ?? null);
  protected readonly empty = computed(() => {
    const n: WeekNotes | null = this.notes();
    return !n || (!n.flags?.length && !n.context_notes.length && !n.deferred.length && !n.due_next_week.length
      && !n.measurements.length && !n.activities.length);
  });
  protected readonly day = (d: string) => dayLabel(d);
  protected readonly fmt = fmt;
  /** "Waist 87 cm", "Body fat 18.5 % (estimate)". */
  protected readonly measurement = (m: WeekNotes['measurements'][number]) =>
    (m.kind === 'waist_cm' ? `Waist ${fmt(m.value, 1)} cm` : `Body fat ${fmt(m.value, 1)} %`)
    + (m.source === 'estimate' ? ' (estimate)' : '');
  /** "Thu 19 Nov", "Mon 16 – Sun 22 Nov", "from Mon 16 Nov". */
  protected readonly span = (from: string, to: string | null) => {
    if (to == null) return `from ${dayLabel(from)}`;
    if (to === from) return dayLabel(from);
    return `${dayLabel(from)} – ${dayLabel(to)}`;
  };
}

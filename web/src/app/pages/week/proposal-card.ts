import { ChangeDetectionStrategy, Component, computed, input } from '@angular/core';
import { Card } from '../../ui/card';
import { dayLabel } from '../../ui/format';
import { Icon } from '../../ui/icon';
import { Proposal } from './week.types';

const STATUS: Record<Proposal['status'], string> = {
  open: 'Decide in Telegram',
  approved: 'Approved',
  declined: 'Declined',
  superseded: 'Replaced',
};

/**
 * One proposal, read-only: what the coach proposed, its outcome and when,
 * and how it was worked out (collapsed). No actions: approving and declining
 * happen in Telegram.
 */
@Component({
  selector: 'app-proposal-card',
  imports: [Card, Icon],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    @let p = proposal();
    <app-card label="Proposal">
      <div class="head">
        <span class="small t2">{{ when() }}</span>
        <span class="status small" [class.open]="p.status === 'open'">{{ status() }}</span>
      </div>
      <p class="text" [class.t2]="p.status === 'declined' || p.status === 'superseded'">{{ p.text }}</p>
      @if (parts().length) {
        <details class="calc">
          <summary><span class="t2 small">How it was worked out</span><app-icon name="right" class="chev" /></summary>
          @for (part of parts(); track part.key) {
            @if (part.key) { <div class="key label">{{ part.key }}</div> }
            <pre class="small">{{ part.value }}</pre>
          }
        </details>
      }
    </app-card>
  `,
  styles: `
    .head { display: flex; align-items: baseline; justify-content: space-between; gap: 12px; }
    .status { color: var(--text-2); white-space: nowrap; }
    .status.open { display: inline-flex; align-items: center; gap: 6px; padding: 2px 8px; border-radius: 999px;
      background: var(--inset); color: var(--text); }
    .status.open::before { content: ''; width: 6px; height: 6px; border-radius: 50%; background: var(--text-2); }
    .text { margin: 8px 0 0; white-space: pre-wrap; overflow-wrap: anywhere; }
    .calc { margin-top: 12px; border-top: 1px solid var(--divider); }
    .calc summary { display: flex; align-items: center; justify-content: space-between; padding: 10px 0 0;
      cursor: pointer; list-style: none; }
    .calc summary::-webkit-details-marker { display: none; }
    .chev { --icon: 16px; color: var(--text-3); transition: transform .15s ease; }
    .calc[open] .chev { transform: rotate(90deg); }
    .key { margin-top: 12px; }
    pre { margin: 6px 0 0; padding: 8px 10px; border-radius: var(--radius-inner); background: var(--inset);
      color: var(--text-2); white-space: pre-wrap; overflow-wrap: anywhere; }
  `,
})
export class ProposalCard {
  readonly proposal = input.required<Proposal>();

  protected readonly status = computed(() => STATUS[this.proposal().status]);
  /** "Proposed Sun 6 Dec · declined Mon 7 Dec". */
  protected readonly when = computed(() => {
    const p = this.proposal();
    const made = `Proposed ${dayLabel(p.created_at.slice(0, 10))}`;
    if (!p.decided_at || p.status === 'open') return made;
    return `${made} · ${this.status().toLowerCase()} ${dayLabel(p.decided_at.slice(0, 10))}`;
  });
  /** The calculation by its top-level keys (inputs, script, result, ...); text as is, the rest as JSON. */
  protected readonly parts = computed(() => {
    const c = this.proposal().calculation;
    if (c == null) return [];
    const show = (v: unknown) => (typeof v === 'string' ? v : JSON.stringify(v, null, 2));
    if (typeof c !== 'object' || Array.isArray(c)) return [{ key: '', value: show(c) }];
    return Object.entries(c as Record<string, unknown>).map(([key, value]) => ({ key, value: show(value) }));
  });
}

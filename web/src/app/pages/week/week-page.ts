import { ChangeDetectionStrategy, Component, computed, effect, inject, untracked } from '@angular/core';
import { NgComponentOutlet } from '@angular/common';
import { toSignal } from '@angular/core/rxjs-interop';
import { ActivatedRoute, Router } from '@angular/router';
import { viewResource } from '../../api/view-resource';
import { PageHeader } from '../../shell/page-header';
import { RefreshButton } from '../../shell/refresh-button';
import { StaleLine } from '../../shell/stale-line';
import { Card } from '../../ui/card';
import { dayLabel, isIsoDate } from '../../ui/format';
import { Icon } from '../../ui/icon';
import { State } from '../../ui/state';
import { ProposalCard } from './proposal-card';
import { WEEK_BLOCKS } from './week-blocks';
import { WeekView } from './week.types';

/**
 * Week: the check-in week (the 7 days the weekly message looks back at), by
 * default the one in progress (or the one just looked back at, the day of
 * its message and the day after), `?day=` for older ones. A "So far" card on
 * the week in progress or the weekly message as sent (collapsible, open), then
 * the week's proposals (read-only) and the number blocks (WEEK_BLOCKS).
 */
@Component({
  selector: 'app-week-page',
  imports: [PageHeader, RefreshButton, StaleLine, State, Card, Icon, ProposalCard, NgComponentOutlet],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <div class="page">
      <app-page-header [title]="title()" [sub]="sub()">
        <button prev type="button" class="iconbtn" aria-label="Previous week"
                [disabled]="!week.data()?.prev_start" (click)="go(week.data()?.prev_start)">
          <app-icon name="left" />
        </button>
        <button next type="button" class="iconbtn" aria-label="Next week"
                [disabled]="!week.data()?.next_start" (click)="go(week.data()?.next_start)">
          <app-icon name="right" />
        </button>
        <app-refresh-button actions [busy]="week.refreshing()" [done]="week.refreshed()" (refresh)="week.refresh()" />
      </app-page-header>
      <app-stale-line [freshness]="week.data()?.freshness" [refreshError]="week.refreshError()" />

      @if (week.data(); as w) {
        <main class="grid">
          @if (w.is_current) {
            <app-card label="So far">
              <div class="big num">{{ range(w) }}</div>
              <p class="line t2 num">{{ soFar(w) }}</p>
              <p class="meta t2 small">Weekly message {{ clock(w.checkin_at) }}</p>
            </app-card>
          } @else if (!w.message) {
            <app-card label="Weekly message">
              <p class="line note t2">No weekly message was sent for this week.</p>
            </app-card>
          }
          @if (w.message; as m) {
            <details class="report" open>
              <summary>
                <span class="label">Weekly message</span>
                <span class="end"><span class="t2 small num">{{ clock(m.sent_at) }}</span><app-icon name="right" class="chev" /></span>
              </summary>
              <div class="text">{{ m.text }}</div>
            </details>
          }

          @for (p of w.proposals; track p.id) {
            <app-proposal-card [proposal]="p" />
          }

          @for (block of blocks; track $index) {
            <ng-container *ngComponentOutlet="block; inputs: { view: w }" />
          }
        </main>
      } @else if (week.error(); as err) {
        <app-state kind="error" [message]="err" (retry)="week.load()" />
      } @else {
        <app-state kind="loading" [blocks]="2" />
      }
    </div>
  `,
  styles: `
    .line { margin: 8px 0 0; }
    .line.note { margin: 0; }
    .meta { margin: 12px 0 0; }
    .of { font-size: 18px; font-weight: 400; letter-spacing: 0; }
    .report { grid-column: 1 / -1; background: var(--container); border-radius: var(--radius); box-shadow: var(--ring); }
    .report summary { display: flex; align-items: center; justify-content: space-between; padding: 16px;
      cursor: pointer; list-style: none; }
    .report summary::-webkit-details-marker { display: none; }
    .end { display: inline-flex; align-items: center; gap: 8px; }
    .chev { --icon: 16px; color: var(--text-3); transition: transform .15s ease; }
    .report[open] .chev { transform: rotate(90deg); }
    .text { padding: 0 16px 16px; white-space: pre-wrap; overflow-wrap: anywhere; color: var(--text-2); }
    @media (min-width: 900px) {
      .report summary { padding: 20px; }
      .text { padding: 0 20px 20px; }
    }
  `,
})
export class WeekPage {
  private readonly route = inject(ActivatedRoute);
  private readonly router = inject(Router);
  private readonly params = toSignal(this.route.queryParamMap, { initialValue: this.route.snapshot.queryParamMap });
  /** `?day=` or null for the default week. */
  protected readonly param = computed(() => {
    const raw = this.params().get('day');
    return isIsoDate(raw) ? raw : null;
  });
  protected readonly week = viewResource<WeekView>('week');
  protected readonly blocks = WEEK_BLOCKS;

  /** Tab name as the title, the week's range (and phase week) underneath, as on every tab. */
  protected readonly title = computed(() => 'Check-in');
  protected readonly sub = computed(() => {
    const w = this.week.data();
    if (!w) return '';
    // The week in progress shows its dates big in the "So far" card instead.
    const parts = w.is_current ? [] : [this.range(w)];
    if (w.phase_week != null && w.phase_week > 0) parts.push(`Phase week ${w.phase_week}`);
    return parts.join(' · ');
  });

  constructor() {
    effect(() => {
      const day = this.param();
      untracked(() => this.week.load(day ? { day } : {}));
    });
  }

  protected go(day: string | null | undefined): void {
    if (!day) return;
    void this.router.navigate([], { relativeTo: this.route, queryParams: { day }, replaceUrl: true });
  }

  /** "Sun 6 Dec, 18:00". */
  protected clock(at: string): string {
    return `${dayLabel(at.slice(0, 10))}, ${at.slice(11, 16)}`;
  }

  /** "3 weigh-ins · food logged on 2 days", from the number blocks. */
  protected soFar(w: WeekView): string {
    const weighIns = w.weight?.weigh_ins ?? 0;
    const food = w.intake?.adherence.days_logged ?? 0;
    return `${weighIns} ${weighIns === 1 ? 'weigh-in' : 'weigh-ins'} · food logged on ${food} ${food === 1 ? 'day' : 'days'}`;
  }

  protected range(w: WeekView): string {
    return `${dayLabel(w.start, false)} – ${dayLabel(w.end, false)}`;
  }
}

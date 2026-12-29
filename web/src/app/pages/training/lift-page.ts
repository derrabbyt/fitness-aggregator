import { ChangeDetectionStrategy, Component, computed, effect, inject, signal, untracked } from '@angular/core';
import { toSignal } from '@angular/core/rxjs-interop';
import { ActivatedRoute } from '@angular/router';
import { map } from 'rxjs';
import { viewResource } from '../../api/view-resource';
import { PageHeader } from '../../shell/page-header';
import { RefreshButton } from '../../shell/refresh-button';
import { StaleLine } from '../../shell/stale-line';
import { Card } from '../../ui/card';
import { dayLabel } from '../../ui/format';
import { State } from '../../ui/state';
import { LiftChart } from './lift-chart';
import { kg, setText } from './lift-format';
import { LiftSession, LiftView } from './lift.types';

const FIRST = 5; // sessions shown before "show all"

/**
 * Training › a lift, as of today: its estimated-1RM history (PRs marked;
 * bodyweight lifts on bodyweight plus added weight), the PR, and its
 * sessions newest first (heaviest working set, working sets) with "show all".
 */
@Component({
  selector: 'app-lift-page',
  imports: [PageHeader, RefreshButton, StaleLine, Card, State, LiftChart],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <div class="page">
      <app-page-header [title]="lift.data()?.name ?? 'Lift'" back="/training">
        <app-refresh-button actions [busy]="lift.refreshing()" [done]="lift.refreshed()" (refresh)="lift.refresh()" />
      </app-page-header>
      <app-stale-line [freshness]="lift.data()?.freshness" [refreshError]="lift.refreshError()" />
      @if (lift.data(); as v) {
        <div class="cols">
          <div class="stack">
            <app-card label="Estimated 1RM">
              <div class="head">
                <div>
                  <span class="big num">{{ v.latest ? kg(v.latest.e1rm_kg) : '–' }}</span>
                  @if (v.latest) { <span class="t2"> kg</span> }
                  <div class="t2 small num">{{ v.latest ? 'Heaviest set ' + setText(v.latest, v.bodyweight) : 'No working set last time' }}</div>
                </div>
                @if (v.pr; as pr) {
                  <div class="pr-head num">
                    <div class="m">PR {{ kg(pr.e1rm_kg) }} kg</div>
                    <div class="t2 small">{{ dayLabel(pr.date, false) }} · {{ setText(pr, v.bodyweight) }}</div>
                  </div>
                }
              </div>
              <app-lift-chart [points]="v.series" tone="neutral" [label]="v.name + ' estimated 1RM history'" />
              <p class="foot t2 small">Heaviest working set (4–20 reps, no warm-ups), Epley.@if (v.bodyweight) { On bodyweight plus added weight.}</p>
            </app-card>
          </div>

          <div class="stack">
            <app-card label="Sessions">
              <ul class="sessions">
                @for (s of shown(); track s.session_id) {
                  <li>
                    <span class="when t2 small num">{{ dayLabel(s.date) }}</span>
                    <span class="set num">{{ setText(s.best, v.bodyweight) }}
                      @if (s.pr) { <span class="pr small m">PR</span> }
                    </span>
                    <span class="st t2 small num">{{ working(s) }}</span>
                  </li>
                } @empty {
                  <li class="t2">No sessions yet.</li>
                }
              </ul>
              @if (!all() && v.sessions.length > FIRST) {
                <button type="button" class="more m" (click)="all.set(true)">Show all {{ v.sessions.length }}</button>
              }
            </app-card>
          </div>
        </div>
      } @else if (lift.error(); as err) {
        <app-state kind="error" [message]="err" (retry)="lift.load()" />
      } @else {
        <app-state kind="loading" [blocks]="3" />
      }
    </div>
  `,
  styles: `
    .cols { display: grid; gap: 12px; }
    .head { display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; margin-bottom: 16px; }
    .pr-head { text-align: right; padding-top: 6px; }
    .foot { margin: 10px 0 0; }
    .sessions { list-style: none; margin: 0; padding: 0; }
    .sessions li { display: flex; align-items: baseline; gap: 12px; padding: 10px 0; border-top: 1px solid var(--divider); }
    .sessions li:first-child { border-top: 0; padding-top: 0; }
    .when { width: 84px; flex: none; }
    .set { flex: 1; min-width: 0; }
    .pr { margin-left: 6px; color: var(--success); }
    .st { flex: none; text-align: right; white-space: nowrap; }
    .more { display: block; margin: 8px 0 0 -10px; padding: 6px 10px; border-radius: var(--radius-inner); }
    @media (hover: hover) { .more:hover { background: var(--inset); } }
    @media (pointer: coarse) { .more { min-height: 44px; } }
    @media (min-width: 900px) {
      .cols { grid-template-columns: 3fr 2fr; gap: 16px; align-items: start; }
    }
  `,
})
export class LiftPage {
  private readonly id = toSignal(inject(ActivatedRoute).paramMap.pipe(map((p) => p.get('id') ?? '')), {
    initialValue: '',
  });
  protected readonly lift = viewResource<LiftView>('lift');
  protected readonly all = signal(false);
  protected readonly shown = computed(() => {
    const sessions = this.lift.data()?.sessions ?? [];
    return this.all() ? sessions : sessions.slice(0, FIRST);
  });

  protected readonly FIRST = FIRST;
  protected readonly kg = kg;
  protected readonly setText = setText;
  protected readonly dayLabel = dayLabel;

  constructor() {
    effect(() => {
      const query = { id: this.id() };
      untracked(() => {
        this.all.set(false);
        this.lift.load(query);
      });
    });
  }

  /** "3 sets": the working sets (warm-ups left out). */
  protected working(s: LiftSession): string {
    const n = s.sets.filter((x) => x.type !== 'warmup').length;
    return n === 1 ? '1 set' : `${n} sets`;
  }
}

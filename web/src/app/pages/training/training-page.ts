import { ChangeDetectionStrategy, Component } from '@angular/core';
import { RouterLink } from '@angular/router';
import { viewResource } from '../../api/view-resource';
import { PageHeader } from '../../shell/page-header';
import { RefreshButton } from '../../shell/refresh-button';
import { StaleLine } from '../../shell/stale-line';
import { Card } from '../../ui/card';
import { dayLabel, fmt } from '../../ui/format';
import { LineChart } from '../../ui/line-chart';
import { SectionHeader } from '../../ui/section-header';
import { State } from '../../ui/state';
import { kg, setText } from './lift-format';
import { TrainingActivity, TrainingLift, TrainingView } from './training.types';

/**
 * The Training tab, always as of today: every lift trained in the last 16
 * weeks alphabetically (latest heaviest set, a small estimated-1RM chart,
 * the current estimated 1RM and the PR), then the runs and reported
 * activities of the last 4 weeks with their kcal. No verdicts: the coach
 * judges progress.
 */
@Component({
  selector: 'app-training-page',
  imports: [PageHeader, RefreshButton, StaleLine, Card, LineChart, SectionHeader, State, RouterLink],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <div class="page">
      <app-page-header title="Training">
        <app-refresh-button actions [busy]="training.refreshing()" [done]="training.refreshed()" (refresh)="training.refresh()" />
      </app-page-header>
      <app-stale-line [freshness]="training.data()?.freshness" [refreshError]="training.refreshError()" />
      @if (training.data(); as t) {
        <div class="cols">
          <div class="stack main">
            <app-section-header title="Lifts" [aside]="t.lifts.length ? String(t.lifts.length) : ''" />
            @if (t.lifts.length) {
              <app-card>
                <ul class="list">
                  @for (l of t.lifts; track l.id) {
                    <li class="lift">
                      <a class="row" [routerLink]="['lift', l.id]">
                        <div class="what">
                          <div class="m name">{{ l.name }}</div>
                          <div class="t2 small num">{{ dayLabel(l.last_date, false) }} · {{ setText(l.latest, l.bodyweight) }}</div>
                        </div>
                        <div class="spark">
                          <app-line-chart [points]="spark(l)" [height]="28" tone="muted" emptyText="" [label]="l.name + ' history'" />
                        </div>
                        <div class="e1rm num">
                          <div class="m">{{ l.latest ? kg(l.latest.e1rm_kg) + ' kg' : '–' }}</div>
                          <div class="t2 small">{{ l.pr ? 'PR ' + kg(l.pr.e1rm_kg) : '' }}</div>
                        </div>
                      </a>
                    </li>
                  }
                </ul>
              </app-card>
              <p class="foot t2 small">Estimated 1RM of each session's heaviest working set.</p>
            } @else {
              <app-state kind="empty" message="No lifts logged in Hevy in the last 16 weeks." />
            }
          </div>

          <div class="stack side">
            <app-section-header title="Runs & other" />
            @if (t.activities.length) {
              <app-card>
                <ul class="list">
                  @for (a of t.activities; track $index) {
                    <li class="act">
                      <div class="when t2 small num">{{ dayLabel(a.date) }}</div>
                      <div class="what">
                        <div class="m name">{{ a.name || (a.kind === 'run' ? 'Run' : 'Activity') }}</div>
                        <div class="t2 small num">{{ details(a) }}</div>
                      </div>
                      <div class="kcal num">
                        @if (a.kcal != null) { <span class="m">{{ fmt(a.kcal) }}</span><span class="t2 small"> kcal</span> }
                      </div>
                    </li>
                  }
                </ul>
              </app-card>
            } @else {
              <app-state kind="empty" message="No runs or other activities in the last 4 weeks." />
            }
          </div>
        </div>
      } @else if (training.error(); as err) {
        <app-state kind="error" [message]="err" (retry)="training.load()" />
      } @else {
        <app-state kind="loading" [blocks]="3" />
      }
    </div>
  `,
  styles: `
    .cols { display: grid; gap: 12px; }
    .list { list-style: none; margin: 0; padding: 0; }
    .list li { display: flex; align-items: center; gap: 12px; padding: 10px 0; border-top: 1px solid var(--divider); }
    .list li:first-child { border-top: 0; padding-top: 0; }
    .list li:last-child { padding-bottom: 0; }
    .list li.lift { display: block; }
    .row { display: flex; align-items: center; gap: 12px; color: inherit; text-decoration: none; border-radius: var(--radius-inner); }
    .row:hover .name { text-decoration: underline; text-underline-offset: 3px; }
    .row:focus-visible { outline: 2px solid var(--info); outline-offset: 4px; }
    .what { flex: 1; min-width: 0; }
    .name { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    .spark { width: 64px; flex: none; }
    .e1rm { width: 80px; flex: none; text-align: right; white-space: nowrap; }
    .when { width: 76px; flex: none; }
    .kcal { flex: none; text-align: right; white-space: nowrap; }
    .foot { margin: 0 4px; }
    @media (min-width: 900px) {
      .cols { grid-template-columns: 3fr 2fr; gap: 16px; align-items: start; }
    }
  `,
})
export class TrainingPage {
  protected readonly training = viewResource<TrainingView>('training');
  protected readonly fmt = fmt;
  protected readonly kg = kg;
  protected readonly setText = setText;
  protected readonly dayLabel = dayLabel;
  protected readonly String = String;

  constructor() {
    this.training.load({});
  }

  protected spark(l: TrainingLift): number[] {
    return l.series.map((p) => p.e1rm_kg);
  }

  /** "10.0 km · 55 min · 5:30 /km", or nothing for a reported activity. */
  protected details(a: TrainingActivity): string {
    const parts: string[] = [];
    if (a.distance_km) parts.push(`${fmt(a.distance_km, 1)} km`);
    if (a.minutes) parts.push(`${fmt(a.minutes)} min`);
    if (a.pace_min_km) parts.push(`${pace(a.pace_min_km)} /km`);
    if (a.kind === 'reported') parts.push('Reported');
    return parts.join(' · ');
  }
}

/** 5.5 → "5:30". */
function pace(minPerKm: number): string {
  let m = Math.floor(minPerKm);
  let s = Math.round((minPerKm - m) * 60);
  if (s === 60) { m += 1; s = 0; }
  return `${m}:${String(s).padStart(2, '0')}`;
}

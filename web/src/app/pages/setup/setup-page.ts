import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import { NgTemplateOutlet } from '@angular/common';
import { CoachApi } from '../../api/coach-api';
import { viewResource } from '../../api/view-resource';
import { PageHeader } from '../../shell/page-header';
import { Card } from '../../ui/card';
import { dayLabel, fmt, signed } from '../../ui/format';
import { State } from '../../ui/state';
import { EditRow, EditState } from './edit-row';
import { Change, Note, SetupView, TargetField } from './setup.types';

const TARGET_ROWS: readonly { key: TargetField; label: string; unit: string; step: string }[] = [
  { key: 'base_kcal', label: 'Base', unit: 'kcal (rest day at the step goal)', step: '10' },
  { key: 'protein_g_per_kg', label: 'Protein', unit: 'g/kg', step: '0.1' },
  { key: 'fat_g_per_kg', label: 'Fat', unit: 'g/kg', step: '0.1' },
  { key: 'step_goal', label: 'Step goal', unit: 'steps', step: '500' },
  { key: 'lifting_kcal', label: 'Lifting', unit: 'kcal per session', step: '10' },
  { key: 'kcal_per_step_at_70kg', label: 'Per step', unit: 'kcal at 70 kg', step: '0.001' },
];

const KIND_NAMES: Record<string, string> = {
  cut: 'Cut', reverse_bulk: 'Reverse bulk', bulk: 'Bulk', maintenance: 'Maintenance',
  waist_cm: 'Waist', body_fat_pct: 'Body fat',
};

/**
 * Setup: phase & targets, training plan, notes, profile, measurements and the
 * recent change history, on one page. Edits apply directly (they're the
 * user's own) and show in the history as "web"; a new base or macros also
 * set the MyFitnessPal goal. Every setup/* command answers with the whole view.
 * Kept small on purpose: most changes go through the coach.
 */
@Component({
  selector: 'app-setup-page',
  imports: [NgTemplateOutlet, PageHeader, Card, State, EditRow],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styleUrls: ['./setup-forms.css', './setup-records.css'],
  template: `
    <div class="page">
      <app-page-header title="Setup" />
      @if (view.data(); as v) {
        <div class="stack">
          <app-card label="Phase">
            @if (v.phase; as p) {
              <div class="row top">
                <div class="grow txt">
                  <div class="mid">{{ kind(p.kind) }}</div>
                  <div class="t2 small num">
                    @if (p.week != null) { Week {{ p.week }} · since {{ day(p.start_date) }} } @else { Starts {{ day(p.start_date) }} }
                    @if (p.goal_rate_kg_week != null) { · goal {{ signed(p.goal_rate_kg_week, 2) }} kg/week }
                  </div>
                  @if (p.note) { <div class="small wrap">{{ p.note }}</div> }
                </div>
                @if (edit.open() !== 'end') {
                  <button type="button" class="link small" (click)="edit.start('end')" [disabled]="!!edit.busy()">End</button>
                }
              </div>
              @if (edit.open() === 'end') {
                <div class="confirm">
                  <span class="small grow">End the {{ kind(p.kind).toLowerCase() }} today?</span>
                  <button type="button" class="btn" (click)="edit.cancel()" [disabled]="!!edit.busy()">Keep</button>
                  <button type="button" class="btn danger" (click)="send('end', 'setup/phase/end', {}, 'Phase ended.')"
                          [disabled]="!!edit.busy()">{{ edit.busy() === 'end' ? 'Ending…' : 'End phase' }}</button>
                </div>
              }
            } @else {
              <div class="t2">No phase running.</div>
            }
            @if (edit.open() === 'phase') {
              <form class="form gap" (submit)="$event.preventDefault(); startPhase()">
                <div class="pair">
                  <label class="field"><span>Kind</span>
                    <select (change)="phaseKind.set(value($event))">
                      @for (k of v.phase_kinds; track k) { <option [value]="k" [selected]="k === phaseKind()">{{ kind(k) }}</option> }
                    </select>
                  </label>
                  <label class="field"><span>Starts</span>
                    <input type="date" required [value]="phaseStart()" (input)="phaseStart.set(value($event))" />
                  </label>
                </div>
                <label class="field"><span>Goal rate, kg/week (negative = loss; optional)</span>
                  <input type="number" inputmode="decimal" step="0.05" [value]="phaseRate()" (input)="phaseRate.set(value($event))" />
                </label>
                <label class="field"><span>Note (optional)</span>
                  <textarea rows="2" [value]="phaseNote()" (input)="phaseNote.set(value($event))"></textarea>
                </label>
                <div class="btns">
                  <button type="button" class="btn" (click)="edit.cancel()" [disabled]="!!edit.busy()">Cancel</button>
                  <button type="submit" class="btn primary" [disabled]="!!edit.busy()">
                    {{ edit.busy() === 'phase' ? 'Saving…' : 'Start phase' }}
                  </button>
                </div>
              </form>
            } @else {
              <div class="add gap"><button type="button" class="btn" (click)="openPhase(v.today)">Start a new phase</button></div>
            }
            @for (k of ['phase', 'end']; track k) { <ng-container *ngTemplateOutlet="msgs; context: { $implicit: k }" /> }
          </app-card>

          <app-card label="Targets">
            @if (v.targets; as t) {
              @for (r of targetRows; track r.key) {
                <app-edit-row [label]="r.label" [value]="fmt(t[r.key], digits(r.key)) + ' ' + r.unit" [editable]="true"
                              editLabel="Change"
                              [editing]="edit.open() === r.key" [busy]="edit.busy() === r.key"
                              [error]="edit.errorFor(r.key)" [notice]="edit.noticeFor(r.key)"
                              (edit)="startDraft(r.key, t[r.key])" (cancel)="edit.cancel()" (save)="saveTarget(r.key)">
                  <input type="number" inputmode="decimal" min="0" [attr.step]="r.step" [attr.aria-label]="r.label"
                         [value]="draft()" (input)="draft.set(value($event))" />
                  <span class="unit">{{ r.unit }}</span>
                </app-edit-row>
              }
              <p class="t2 small foot">In force since {{ day(t.valid_from) }}.</p>
            } @else {
              <div class="t2">No targets yet. Ask the coach to set them.</div>
            }
          </app-card>

          <app-card label="Training plan">
            @if (edit.open() === 'plan') {
              <form class="form" (submit)="$event.preventDefault(); send('plan', 'setup/training-plan', { text: draft() }, 'Saved.')">
                <textarea rows="8" aria-label="Training plan" [value]="draft()" (input)="draft.set(value($event))"></textarea>
                <div class="btns">
                  <button type="button" class="btn" (click)="edit.cancel()" [disabled]="!!edit.busy()">Cancel</button>
                  <button type="submit" class="btn primary" [disabled]="!!edit.busy()">{{ edit.busy() === 'plan' ? 'Saving…' : 'Save' }}</button>
                </div>
              </form>
            } @else {
              <div class="row top">
                <div class="grow wrap" [class.t2]="!v.training_plan?.text">{{ v.training_plan?.text || 'No plan yet.' }}</div>
                <button type="button" class="link small" (click)="startDraft('plan', v.training_plan?.text ?? '')"
                        [disabled]="!!edit.busy()">Edit</button>
              </div>
            }
            <ng-container *ngTemplateOutlet="msgs; context: { $implicit: 'plan' }" />
          </app-card>

          <app-card [label]="'Notes · ' + v.notes.length">
            @if (!v.notes.length) { <p class="t2 small empty">No notes yet.</p> }
            <ul class="rows">
              @for (n of v.notes; track n.id) {
                <li>
                  @if (edit.open() === 'note:' + n.id) {
                    <form class="form" (submit)="$event.preventDefault(); send('note:' + n.id, 'setup/notes/edit', { id: n.id, text: draft() }, 'Saved.')">
                      <textarea rows="3" aria-label="Note" [value]="draft()" (input)="draft.set(value($event))"></textarea>
                      <div class="btns">
                        <button type="button" class="btn" (click)="edit.cancel()" [disabled]="!!edit.busy()">Cancel</button>
                        <button type="submit" class="btn primary" [disabled]="!!edit.busy() || !draft().trim()">Save</button>
                      </div>
                    </form>
                  } @else {
                    <div class="row top">
                      <div class="grow txt">
                        <div class="t2 small">{{ noteDate(n) }}</div>
                        <div class="wrap">{{ n.text }}</div>
                      </div>
                      <button type="button" class="link small" (click)="startDraft('note:' + n.id, n.text)" [disabled]="!!edit.busy()">Edit</button>
                      <button type="button" class="link small" (click)="edit.start('del:' + n.id)" [disabled]="!!edit.busy()">Delete</button>
                    </div>
                    @if (edit.open() === 'del:' + n.id) {
                      <div class="confirm">
                        <span class="small grow">Delete this note? The coach stops seeing it.</span>
                        <button type="button" class="btn" (click)="edit.cancel()" [disabled]="!!edit.busy()">Keep</button>
                        <button type="button" class="btn danger" [disabled]="!!edit.busy()"
                                (click)="send('notes', 'setup/notes/delete', { id: n.id }, 'Note deleted.')">Delete</button>
                      </div>
                    }
                  }
                  <ng-container *ngTemplateOutlet="msgs; context: { $implicit: 'note:' + n.id }" />
                </li>
              }
            </ul>
            @if (edit.open() === 'note') {
              <form class="form gap" (submit)="$event.preventDefault(); send('note', 'setup/notes/add', { text: draft() }, 'Note added.')">
                <textarea rows="3" aria-label="New note" placeholder="Something the coach should keep in mind"
                          [value]="draft()" (input)="draft.set(value($event))"></textarea>
                <div class="btns">
                  <button type="button" class="btn" (click)="edit.cancel()" [disabled]="!!edit.busy()">Cancel</button>
                  <button type="submit" class="btn primary" [disabled]="!!edit.busy() || !draft().trim()">Add note</button>
                </div>
              </form>
            } @else {
              <div class="add gap"><button type="button" class="btn" (click)="startDraft('note', '')">Add note</button></div>
            }
            @for (k of ['note', 'notes']; track k) { <ng-container *ngTemplateOutlet="msgs; context: { $implicit: k }" /> }
          </app-card>

          <app-card label="Profile">
            @if (!v.profile.length) { <p class="t2 small empty">Empty.</p> }
            <ul class="rows">
              @for (e of v.profile; track e.key) {
                <li>
                  @if (edit.open() === 'p:' + e.key) {
                    <form class="form" (submit)="$event.preventDefault(); send('p:' + e.key, 'setup/profile', { key: e.key, value: draft() }, 'Saved.')">
                      <label class="field"><span>{{ e.key }} (empty removes it)</span>
                        <input type="text" [value]="draft()" (input)="draft.set(value($event))" />
                      </label>
                      <div class="btns">
                        <button type="button" class="btn" (click)="edit.cancel()" [disabled]="!!edit.busy()">Cancel</button>
                        <button type="submit" class="btn primary" [disabled]="!!edit.busy()">Save</button>
                      </div>
                    </form>
                  } @else {
                    <div class="row">
                      <div class="grow txt">
                        <div class="label">{{ e.key }}</div>
                        <div class="wrap">{{ e.value }}</div>
                      </div>
                      <button type="button" class="link small" (click)="startDraft('p:' + e.key, e.value)" [disabled]="!!edit.busy()"
                              [attr.aria-label]="'Change ' + e.key">Edit</button>
                    </div>
                  }
                  <ng-container *ngTemplateOutlet="msgs; context: { $implicit: 'p:' + e.key }" />
                </li>
              }
            </ul>
            @if (edit.open() === 'profile') {
              <form class="form gap" (submit)="$event.preventDefault(); addProfile()">
                <div class="pair">
                  <label class="field"><span>Name</span>
                    <input type="text" placeholder="e.g. height_cm" [value]="draftKey()" (input)="draftKey.set(value($event))" />
                  </label>
                  <label class="field"><span>Value</span>
                    <input type="text" [value]="draft()" (input)="draft.set(value($event))" />
                  </label>
                </div>
                <div class="btns">
                  <button type="button" class="btn" (click)="edit.cancel()" [disabled]="!!edit.busy()">Cancel</button>
                  <button type="submit" class="btn primary" [disabled]="!!edit.busy() || !draftKey().trim() || !draft().trim()">Add</button>
                </div>
              </form>
            } @else {
              <div class="add gap"><button type="button" class="btn" (click)="draftKey.set(''); startDraft('profile', '')">Add entry</button></div>
            }
            <ng-container *ngTemplateOutlet="msgs; context: { $implicit: 'profile' }" />
          </app-card>

          <app-card label="Messages">
            <ul class="rows">
              @for (m of [
                { key: 'daily', label: 'Daily message', when: v.messages.daily.time, on: v.messages.daily.enabled },
                { key: 'weekly', label: 'Weekly check-in', when: v.messages.weekly.when, on: v.messages.weekly.enabled }
              ]; track m.key) {
                <li>
                  <div class="row">
                    <div class="grow txt">
                      <div class="label">{{ m.label }}</div>
                      <div class="t2 small">{{ m.on ? 'On' : 'Off' }} · {{ m.when }}</div>
                    </div>
                    <button type="button" class="btn" [disabled]="!!edit.busy()"
                            (click)="send('m:' + m.key, 'setup/messages', messageSwitch(m.key, !m.on), m.on ? 'Switched off.' : 'Switched on.')">
                      {{ m.on ? 'Turn off' : 'Turn on' }}
                    </button>
                  </div>
                  <ng-container *ngTemplateOutlet="msgs; context: { $implicit: 'm:' + m.key }" />
                </li>
              }
            </ul>
            <p class="t2 small">Alerts about data or the model always come. Ask the coach to change the times.</p>
          </app-card>

          <app-card label="Measurements">
            @if (!v.measurements.length) { <p class="t2 small empty">None yet.</p> }
            <ul class="rows">
              @for (m of v.measurements; track m.id) {
                <li class="row">
                  <span class="grow">{{ day(m.date) }}</span>
                  <span class="t2">{{ kind(m.kind) }}@if (m.source === 'estimate') { · estimate }</span>
                  <span class="m num">{{ fmt(m.value, 1) }} {{ m.kind === 'waist_cm' ? 'cm' : '%' }}</span>
                </li>
              }
            </ul>
            @if (edit.open() === 'measure') {
              <form class="form gap" (submit)="$event.preventDefault(); addMeasurement()">
                <div class="pair">
                  <label class="field"><span>Date</span>
                    <input type="date" required [value]="draftKey()" (input)="draftKey.set(value($event))" />
                  </label>
                  <label class="field"><span>Kind</span>
                    <select (change)="measureKind.set(value($event))">
                      @for (k of v.measurement_kinds; track k) { <option [value]="k" [selected]="k === measureKind()">{{ kind(k) }}</option> }
                    </select>
                  </label>
                </div>
                <label class="field"><span>{{ measureKind() === 'waist_cm' ? 'Centimetres' : 'Percent' }}</span>
                  <input type="number" inputmode="decimal" step="0.1" min="0" [value]="draft()" (input)="draft.set(value($event))" />
                </label>
                <div class="btns">
                  <button type="button" class="btn" (click)="edit.cancel()" [disabled]="!!edit.busy()">Cancel</button>
                  <button type="submit" class="btn primary" [disabled]="!!edit.busy() || !draft().trim()">Add</button>
                </div>
              </form>
            } @else {
              <div class="add gap"><button type="button" class="btn" (click)="openMeasure(v)">Add measurement</button></div>
            }
            <ng-container *ngTemplateOutlet="msgs; context: { $implicit: 'measure' }" />
          </app-card>

          <app-card label="Recent changes">
            @if (!v.changes.length) { <p class="t2 small empty">No changes yet.</p> }
            <ul class="rows">
              @for (c of v.changes; track $index) {
                <li class="txt">
                  <div class="row">
                    <span class="m grow">{{ c.what }}</span>
                    <span class="t2 small num">{{ when(c.at) }} · {{ c.source }}</span>
                  </div>
                  <div class="small wrap">
                    @if (c.before != null) { <span class="t2">{{ show(c.before) }} → </span> }{{ c.after != null ? show(c.after) : 'removed' }}
                  </div>
                  @if (c.why) { <div class="t2 small wrap">{{ c.why }}</div> }
                </li>
              }
            </ul>
          </app-card>
        </div>
      } @else if (view.error(); as err) {
        <app-state kind="error" [message]="err" (retry)="view.load()" />
      } @else {
        <app-state kind="loading" [blocks]="3" />
      }
    </div>

    <ng-template #msgs let-k>
      @if (edit.errorFor(k)) { <p class="msg bad small" role="alert">{{ edit.errorFor(k) }}</p> }
      @if (edit.noticeFor(k)) { <p class="msg ok small" role="status">{{ edit.noticeFor(k) }}</p> }
    </ng-template>
  `,
  styles: `
    .row { display: flex; align-items: center; gap: 8px; }
    .row.top { align-items: flex-start; }
    .grow { flex: 1; min-width: 0; }
    .txt { display: grid; gap: 4px; }
    .wrap { white-space: pre-wrap; overflow-wrap: anywhere; }
    .gap { margin-top: 12px; }
    .add { display: grid; justify-items: start; }
    .foot { margin: 12px 0 0; }
    .confirm { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; margin-top: 10px; padding: 10px 12px;
      border-radius: var(--radius-inner); background: var(--inset); }
    @media (min-width: 900px) { .stack { max-width: 640px; } }
  `,
})
export class SetupPage {
  private readonly api = inject(CoachApi);
  protected readonly view = viewResource<SetupView>('setup');
  protected readonly edit = new EditState();
  protected readonly draft = signal('');
  protected readonly draftKey = signal('');
  protected readonly phaseKind = signal('cut');
  protected readonly phaseStart = signal('');
  protected readonly phaseRate = signal('');
  protected readonly phaseNote = signal('');
  protected readonly measureKind = signal('waist_cm');
  protected readonly targetRows = TARGET_ROWS;
  protected readonly fmt = fmt;
  protected readonly signed = signed;
  protected readonly day = (d: string) => dayLabel(d);

  constructor() {
    this.view.load();
  }

  protected value(e: Event): string {
    return (e.target as HTMLInputElement).value;
  }

  protected kind(k: string): string {
    return KIND_NAMES[k] ?? k;
  }

  protected digits(key: TargetField): number {
    return key === 'kcal_per_step_at_70kg' ? 3 : key.endsWith('_per_kg') ? 1 : 0;
  }

  protected startDraft(key: string, value: string | number): void {
    this.draft.set(String(value));
    this.edit.start(key);
  }

  protected messageSwitch(key: string, on: boolean): object {
    return { [key]: on };
  }

  /** Run a setup/* command under `key` (busy, error, notice); the answer is the whole view. */
  protected send(key: string, command: string, body: object, notice: string): void {
    this.edit.save(key, this.api.command<SetupView>(command, body), (v) => {
      this.view.data.set(v);
      return notice;
    });
  }

  protected saveTarget(key: TargetField): void {
    const raw = this.draft().trim();
    if (raw === '' || Number.isNaN(Number(raw))) {
      this.edit.error.set({ key, text: 'Enter a number.' });
      return;
    }
    this.edit.save(key, this.api.command<SetupView>('setup/targets', { changes: { [key]: Number(raw) } }), (v) => {
      this.view.data.set(v);
      return v.mfp_goal ? `Saved. ${v.mfp_goal.message}` : 'Saved.';
    });
  }

  protected openPhase(today: string): void {
    this.phaseStart.set(today);
    this.phaseRate.set('');
    this.phaseNote.set('');
    this.edit.start('phase');
  }

  protected startPhase(): void {
    const rate = this.phaseRate().trim();
    this.send('phase', 'setup/phase', {
      kind: this.phaseKind(), start_date: this.phaseStart(),
      goal_rate_kg_week: rate === '' ? null : Number(rate), note: this.phaseNote().trim() || null,
    }, 'Phase started.');
  }

  protected addProfile(): void {
    this.send('profile', 'setup/profile', { key: this.draftKey().trim(), value: this.draft().trim() }, 'Added.');
  }

  protected openMeasure(v: SetupView): void {
    this.draftKey.set(v.today);
    this.startDraft('measure', '');
  }

  protected addMeasurement(): void {
    this.send('measure', 'setup/measurements/add',
      { date: this.draftKey(), kind: this.measureKind(), value: Number(this.draft()) }, 'Added.');
  }

  protected noteDate(n: Note): string {
    const created = n.created_at.slice(0, 10);
    const updated = n.updated_at.slice(0, 10);
    return updated !== created ? `${this.day(created)} · edited ${this.day(updated)}` : this.day(created);
  }

  protected when(at: string): string {
    return `${dayLabel(at.slice(0, 10))} ${at.slice(11, 16)}`;
  }

  /** A change's before/after in a few words: a note's text, a phase's kind and dates, a goal's kcal, else the value. */
  protected show(value: Change['after']): string {
    if (value == null) return '–';
    if (typeof value === 'number') return fmt(value, Number.isInteger(value) ? 0 : 2);
    if (typeof value !== 'object') return clip(String(value));
    const o = value as Record<string, unknown>;
    if (typeof o['text'] === 'string') return clip(o['text']);
    if (typeof o['kind'] === 'string' && o['start_date']) {
      return `${this.kind(o['kind'])} from ${o['start_date']}${o['end_date'] ? ` to ${o['end_date']}` : ''}`;
    }
    if (typeof o['kind'] === 'string' && o['value'] != null) return `${this.kind(o['kind'])} ${o['value']} on ${o['date']}`;
    const goal = o['requested'] as Record<string, number> | undefined;
    if (goal) return `MFP goal ${fmt(goal['kcal'])} kcal: ${o['status']}`;
    return clip(JSON.stringify(value));
  }
}

function clip(text: string, max = 140): string {
  return text.length > max ? `${text.slice(0, max - 1)}…` : text;
}

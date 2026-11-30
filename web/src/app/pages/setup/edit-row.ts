import { ChangeDetectionStrategy, Component, DestroyRef, inject, input, output, signal } from '@angular/core';
import { NgTemplateOutlet } from '@angular/common';
import { Observable, Subscription } from 'rxjs';
import { errorMessage } from '../../api/coach-api';
import { dayLabel } from '../../ui/format';
import { Undo } from './setup.types';

/**
 * Which row of a Setup page is being edited, and how its last save went.
 * One per page; rows read it through `app-edit-row`'s inputs.
 *
 *   readonly edit = new EditState();
 *   this.edit.save('step', this.api.command(...), (v) => { this.view.data.set(v); return 'Saved.'; });
 */
export class EditState {
  readonly open = signal<string | null>(null);
  readonly busy = signal<string | null>(null);
  readonly error = signal<{ key: string; text: string } | null>(null);
  readonly notice = signal<{ key: string; text: string } | null>(null);
  private sub?: Subscription;

  constructor() {
    inject(DestroyRef).onDestroy(() => this.sub?.unsubscribe());
  }

  start(key: string): void {
    this.open.set(key);
    this.error.set(null);
    this.notice.set(null);
  }

  cancel(): void {
    this.open.set(null);
    this.error.set(null);
  }

  /** Send once (the button is disabled while busy); on success close the row and show `ok`'s text. */
  save<T>(key: string, request: Observable<T>, ok: (value: T) => string): void {
    if (this.busy()) return;
    this.busy.set(key);
    this.error.set(null);
    this.notice.set(null);
    this.sub = request.subscribe({
      next: (value) => {
        this.busy.set(null);
        this.open.set(null);
        this.notice.set({ key, text: ok(value) });
      },
      error: (err: unknown) => {
        this.busy.set(null);
        this.error.set({ key, text: errorMessage(err) });
      },
    });
  }

  errorFor(key: string): string {
    const e = this.error();
    return e && e.key === key ? e.text : '';
  }

  noticeFor(key: string): string {
    const n = this.notice();
    return n && n.key === key ? n.text : '';
  }
}

/**
 * One editable value in a Setup card: label (+ a data line) and the value;
 * when editable the whole row is one tap target (labelled "Change <label>")
 * that opens the projected editor with Cancel / Save. The confirmation or the
 * coach's reason for refusing shows inline underneath. With `undo` (the
 * value's latest change since the phase start) an "Undo · back to …" line
 * shows too; it emits `undone` (the page runs `setup/revert`).
 *
 *   <app-edit-row label="Step goal" [value]="'10,000'" [editable]="true"
 *                 [editing]="edit.open() === 'step'" [busy]="edit.busy() === 'step'"
 *                 [error]="edit.errorFor('step')" [notice]="edit.noticeFor('step')"
 *                 (edit)="…" (cancel)="edit.cancel()" (save)="…">
 *     <input …/>
 *   </app-edit-row>
 */
@Component({
  selector: 'app-edit-row',
  imports: [NgTemplateOutlet],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    @if (editable() && !editing()) {
      <button type="button" class="row tap" (click)="edit.emit()" [attr.aria-label]="'Change ' + label()">
        <ng-container *ngTemplateOutlet="main" />
        <span class="edit">{{ editLabel() }}</span>
      </button>
    } @else {
      <div class="row"><ng-container *ngTemplateOutlet="main" /></div>
    }
    <ng-template #main>
      <span class="txt">
        <span class="m">{{ label() }}</span>
        @if (hint()) { <span class="t2 small">{{ hint() }}</span> }
      </span>
      @if (!editing()) {
        <span class="val m num" [class.t2]="!value()">{{ value() || 'Not set' }}</span>
      }
    </ng-template>
    @if (editing()) {
      <form class="editor" (submit)="$event.preventDefault(); save.emit()">
        <div class="fields"><ng-content /></div>
        <div class="btns">
          <button type="button" class="btn" (click)="cancel.emit()" [disabled]="busy()">Cancel</button>
          <button type="submit" class="btn primary" [disabled]="busy()">{{ busy() ? 'Saving…' : saveLabel() }}</button>
        </div>
      </form>
    }
    @if (undo(); as u) {
      @if (!editing()) {
        <div class="undo small">
          <span class="t2">Changed {{ day(u.valid_from) }}</span>
          <button type="button" class="undo-btn" (click)="undone.emit()" [disabled]="busy()"
                  [attr.aria-label]="'Undo ' + label() + ': back to ' + u.back_to_text">
            Undo <span class="t2">· back to {{ u.back_to_text }}</span>
          </button>
        </div>
      }
    }
    @if (error()) { <p class="msg bad small" role="alert">{{ error() }}</p> }
    @if (notice()) { <p class="msg ok small" role="status">{{ notice() }}</p> }
  `,
  styles: `
    :host { display: block; }
    .row { display: flex; align-items: center; gap: 12px; min-height: 32px; width: 100%; text-align: left; }
    .tap { margin: -6px -8px; padding: 6px 8px; width: calc(100% + 16px); border-radius: var(--radius-inner); }
    @media (hover: hover) { .tap:hover { background: var(--inset); } }
    @media (pointer: coarse) { .tap { min-height: 44px; } }
    .txt { flex: 1; min-width: 0; display: flex; flex-direction: column; }
    .val { text-align: right; }
    .edit { color: var(--text-2); font-weight: 500; }
    .editor { margin-top: 10px; display: grid; gap: 10px; }
    .fields { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
    .btns { display: flex; justify-content: flex-end; gap: 8px; }
    .btn { height: 36px; padding: 0 14px; border-radius: var(--radius-inner); font-weight: 500;
      background: var(--inset); color: var(--text); }
    .btn.primary { background: var(--fill); color: var(--container); }
    .btn[disabled] { opacity: .5; cursor: default; }
    @media (pointer: coarse) { .btn { height: 44px; } }
    .msg { margin: 8px 0 0; }
    .undo { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 2px 12px;
      margin-top: 4px; }
    .undo-btn { margin-right: -8px; padding: 4px 8px; border-radius: var(--radius-inner); font-weight: 500;
      text-align: right; }
    .undo-btn[disabled] { opacity: .5; cursor: default; }
    @media (hover: hover) { .undo-btn:not([disabled]):hover { background: var(--inset); } }
    @media (pointer: coarse) { .undo-btn { min-height: 44px; } }
  `,
})
export class EditRow {
  readonly label = input.required<string>();
  readonly hint = input('');
  readonly value = input('');
  readonly editable = input(false);
  readonly editing = input(false);
  readonly busy = input(false);
  readonly error = input('');
  readonly notice = input('');
  readonly editLabel = input('Edit');
  readonly saveLabel = input('Save');
  /** The value's latest change since the phase start; shows "Undo · back to …" under the row. */
  readonly undo = input<Undo | null | undefined>(null);
  readonly edit = output<void>();
  readonly cancel = output<void>();
  readonly save = output<void>();
  readonly undone = output<void>();
  protected readonly day = (d: string) => dayLabel(d, false);
}

# Coach: you're in control (advisory guardrails, editable everything, voice, memory)

Status: ready-for-agent

Sources: the evaluation and questions of 2026-11-29 (the coach database's stored proposals, phase-setup
turns, notes, resets and messages from the cut, 13–28 Nov, and the pasted Telegram chat of 10–12 Nov),
`CLAUDE.md`, `.scratch/coach/spec.md`, `.scratch/coach-followups/spec.md`, `GLOSSARY.md`.

## Problem Statement

The coach works, but it refuses too often.

- **Code guardrails block my own requests.** On 13 Nov I asked twice to soften the cut from −750 to
  −500 kcal (rest days had about 29 g carbs). Code blocked both proposals: the change was larger than
  ±200 kcal, fewer than 2 usable weeks had passed since the last change, and fewer than 2 weeks pointed
  that way. In a 2-week mini-cut no change could ever pass.
- **Recorded values are frozen mid-phase.**
  - Start values (starting calories, maintenance estimate, starting weight, fat at start, week-1
    increase) are "fixed for this phase".
  - Calibration (run discount, wrestling kcal, lifting kcal) changes only through a guarded proposal.
  - The cut's level and goal can't change.
- **Some things can't be undone.** A baseline reset can't be removed. The coach reset Overhead Triceps
  from a note on 17 Nov; I tapped "not a reset" on 19 Nov and the reset stayed. The adductor reset was
  recorded twice.
- **Skills refuse too.**
  - "choose yourself" got "I can't pick these for you".
  - The coach wouldn't even suggest a maintenance number without 3 clean weeks.
  - Phase start took 7 back-and-forths.
- **The 2-message limit hides things.** It held back 45 items during the cut, including an "is that all
  you ate?" question that was dropped and a 16 % over-target warning.
- **The coach forgets.** It keeps only the last 6 messages (12 h), so it forgets the conversation, and
  nothing is left for an audit.
- **No voice notes.** The coach can't take them; the food bot can.
- **The maintenance numbers don't agree.** The coach gave 2,000 (mine), 1,924 (code's base), 2,358
  (phase review) and 2,577 (reverse setup), and couldn't explain how activity is treated.

## Solution

- **My requests: warn, apply on a tap.**
  - **The card:** anything I ask for that changes targets (a calorie change of any size at any time, a
    new maintenance, a new deficit level) becomes a proposal card. Rules it breaks are listed as the
    coach's advice ("I'd advise against: …"). One tap applies it.
  - **Not blocked:** nothing I ask for is blocked by a rule.
  - **The one exception is pure arithmetic:** if protein and fat would exceed the target (carbs below 0),
    the card offers options (lower protein or fat, a smaller change) instead of a dead end.
- **The coach's own decisions keep their guardrails:** 2-week confirmation, ±200 kcal, the lockout and
  the adherence gate, so it doesn't flip-flop on its own.
- **Every recorded value can change any time, from today.**
  - **Values that move targets:** a card shows old → new targets and the MFP goal, and one tap applies.
    This keeps the "targets only after a tap" rule in `CLAUDE.md`.
  - **Values that don't:** applied directly. The step goal is one: it moves no stored number, only
    where 0 is shown.
  - **Covers:** start values, calibration, cut level and goal, step goal, fat g/kg, logistics.
  - **Ranges are advice:** a value outside its sensible range (starting calories ≥ 800, maintenance
    1,000–7,000, run discount ≤ 1, step goal ≥ 1,000, fat in the phase's range, a cut's deficit up to its
    maximum, …) is listed as the coach's advice on the card, the preview or the answer, never refused,
    at phase start, mid-phase and on the web.
- **Undo by saying it.** "Don't reset triceps after all", "that wasn't skipped", "count lateral raises
  again", "unpause leg press", "delete that note" are undone directly, without a tap. None of these move
  targets.
- **The model may fill values in.** When I say "you choose" or a value is unknown, it suggests a sensible
  number, says it's its own estimate and why, and records it. I can change it any time. Phase start
  prefills what it can and reads "yes" as accepting every suggestion shown.
- **Maintenance is judged by the model.** Code gives the raw back-calculation, with its window, intake,
  weight change and how activity is handled. The model proposes a number with reasoning (e.g. "about
  2,350: your 4 weeks include the cut's early water loss"), and I confirm or override. The skills explain
  all-in vs base in plain words.
- **No message limit, but bundling.** The cap is removed. Everything that isn't urgent goes into one
  evening message. Urgent questions go out right away: day checks, reset questions, proposals.
- **The MFP goal stays the rest-day target** (unchanged).
- **Voice notes, as in the food bot:** whisper.cpp transcribes and the coach handles the result as typed
  text. When it acts on one, the reply quotes what it heard in one line.
- **Memory:**
  - **Kept:** every message, mine and the coach's, in a chat log.
  - **Seen by the model:** the last ~20 messages from the last 3 days.
  - **Not on the web.**
- **The web follows the same rules:** Setup edits and undo on the web behave like chat. Anything that
  moves targets still becomes a Telegram tap.
- **Out-of-scope stays** (medical, supplements, technique, tips get one line).

## User Stories

1. As the user, I want any calorie change I ask for to become a card I can apply with one tap, with the coach's objections listed as advice, so that I'm never stuck with targets I can't live with.
2. As the user, I want the coach's own weekly decisions to keep their guardrails, so that it doesn't change things too eagerly on its own.
3. As the user, I want to change maintenance, starting calories, calibration values, the cut level or goal, the step goal and fat g/kg mid-phase, so that a wrong number at the start doesn't stick for the whole phase.
4. As the user, I want a change that moves my targets to show old → new and apply after one tap, and other changes to apply directly.
5. As the user, I want to undo any reset, classification, pause, skipped or extra session, note or setup value by saying so.
6. As the user, I want "you choose" to make the coach pick, record and explain a value.
7. As the user, I want phase start to prefill what it can and accept "yes" for all suggestions shown.
8. As the user, I want the coach to propose a maintenance number with its reasoning when the calculation is shaky, and to explain how activity is treated.
9. As the user, I want no daily message cap, with non-urgent things bundled into one evening message and urgent questions sent right away.
10. As the user, I want to send voice notes to the coach.
11. As the user, I want the coach to remember the last few days of our chat, and every message to be kept for audits.
12. As the user, I want the web Setup edits to follow the same rules.
13. As the user, when protein and fat alone exceed a target, I want options instead of an error.

## Implementation Decisions

- **Proposals** (`proposals.py`): a proposal with `source = user_request` (and `user_counter`) is never
  `blocked_by_guardrail`.
  - **Violations:** still computed and stored, with status `open` and the violations as advice. The card
    lists them under "The coach advises against", plus `agent_disagrees` when set.
  - **Unchanged:**
    - `invalid_values`, now only the arithmetic: carbs ≥ 0, and a target above 0.
    - Weekly-decision and phase-review proposals.
- **The carbs ≥ 0 conflict:** instead of `invalid setup` or a block, the tool returns the options
  (protein at the lower end of its range, fat at its floor, the largest change that fits), and the model
  offers them.
- **Setup values mid-phase** (`phase_start.record_setup_value`, `phases`):
  - **What goes away:** `START_KEYS` "fixed for this phase" and `CALIBRATION_KEYS` "only through a
    proposal".
  - **New flow:** a change is recorded in `setup_changes` from today. If it changes targets (start
    values, calibration, cut level and goal, fat, maintenance: `setup_targets.MOVES_TARGETS`, the one
    list), code computes the new targets and sends a `setup_change` proposal card (old → new, MFP
    goal). The tap applies it: a new `targets` row from today, the setup change, and an MFP goal write.
    The step goal applies directly (it moves no stored number).
  - **Without targets:** values that don't touch targets (logistics, photos, time goal) apply directly.
    A value that can move targets fails closed when no targets are in force to compute from: nothing
    is recorded.
  - **Hard:** only the value's type and what the math needs (a positive number where one is needed, a
    discount ≥ 0; the phase_setup schema), carbs ≥ 0 and a target > 0. The sensible ranges (the
    schema's `advised`, the phase's fat and week-1 increase, the cut's `max_deficit_kcal`) are advice
    (`setup_advice.py`, violation `out_of_range` on a card).
  - **Cut level or goal:** recomputes the deficit and band. The latest thing said wins: a goal clears
    the level and drives the deficit (past the maximum too, as advice); a level set later decides
    again.
- **Undo tools:** every recording tool gets its reverse, as chat tools and web commands.
  - `unmark_baseline_reset(exercise_id, from_date?)` deletes the reset row(s). The "not a reset" button
    also deletes a reset made earlier for that same session or day.
  - `classify_exercises`, `set_exercise_paused` and `set_session_status` already take the opposite value.
    The skills say so.
  - New: delete an extra session, revert a setup change (back to the value before, or the phase's
    default when there was none). It goes back from today: a new row, never deleting one that covers
    past days; a direct change made today is simply removed. A change that came with new targets goes
    back through a card, with every value it changed.
  - The duplicate reset on the same day becomes idempotent: one row per exercise and date.
- **Skills:**
  - `coach-chat`:
    - CC-REQUEST: apply on a tap with advice.
    - New CC-UNDO and CC-YOU-CHOOSE.
    - CC-SETUP: any value, any time.
  - `phase-start`:
    - Prefill and suggest every value it can.
    - "yes" accepts everything shown.
    - "you choose" picks and records, saying so.
  - `coach-core`: a short "how code computes" section (maintenance all-in vs base, activity, steps,
    MFP goal = rest day) so the model can explain.
  - Out of scope stays.
- **Maintenance:** `phases.maintenance_estimate` also returns its inputs (window, average intake, weight
  change, activity subtracted, usable weeks). Phase start and the phase review give these to the model,
  which proposes a number with reasoning. A user value always wins.
- **Messaging** (`messaging.py`):
  - The cap goes, along with the `max_unprompted_messages_per_day` setup value.
  - Non-urgent senders (evening recap, training feedback, new exercise, tomorrow's measurement
    reminder) add to a day bundle, sent once at the evening reminder time.
  - Urgent senders send right away: day questions, reset questions, proposals, phase cards, the weekly
    check-in, reviews, and a measurement reminder due today (the baseline photos, a missed evening).
  - Quiet hours, 22:00–08:00: day questions the 4-hourly sync finds then wait until 08:00. Anything
    answering a user action (replies, cards) is never held.
  - `deferred_items` stays for the weekly report.
- **Voice** (`telegram_adapter.py`): a VOICE/AUDIO handler downloads the note, transcribes it with the
  same `whisper-cli` and model as the food bot (it's in the same image), and passes the text to
  `on_text`.
  - **The reply:** `🎤 "<transcript>"` in one line before the answer.
  - **Shared code:** the transcription helper is factored so the bot and the coach share it, or copied
    small; whichever keeps both projects' dependencies apart.
- **Chat log:** a new `chat_log` table (migration `26_chat_log.sql`) stores every user message and
  coach reply, never trimmed. `chat_history` stays as the model's window: ~20 turns, 3 days
  (`HISTORY_TURNS`, `HISTORY_MAX_AGE`).
- **Web:** the Setup edits go through the same tools; target-moving changes answer "sent to Telegram for
  your tap". Undo buttons where a list shows a recorded item (resets on the lift page, notes, sessions).
  A cut's goal (weight or body fat, and a date) is edited there too, through the same tool. The
  inputs carry only the hard limits; the answer carries the advice.
- **The running reverse:** no reset. The changes apply from the deploy date, and existing rows need no
  migration except the new chat log.

## Testing Decisions

- Through the Coach seam with the fakes, test-first:
  - a user request breaking every rule opens a card with all advice, and the tap applies it;
  - weekly-decision proposals still block;
  - carbs < 0 returns options;
  - a mid-phase maintenance change gives a card with old → new, the tap writes targets and the MFP goal
    once, and a logistics change applies directly;
  - undo of a reset, a session status and a setup change, and "not a reset" removing an earlier reset;
  - the reset row is idempotent;
  - bundling (non-urgent items held until evening, urgent ones sent);
  - voice (the fake transcriber feeds `on_text`);
  - the chat log keeps everything while the model window is 20 turns / 3 days.
- Skills validator green; `docker compose run --rm test` green.

## Out of Scope

- Changing the MFP goal shape (it stays the rest day).
- Showing the chat on the web.
- Loosening the out-of-scope rule.
- Changing the coach's own weekly guardrails.
- Replay tests.

## Further Notes

- The 13–29 Nov Telegram chat wasn't available. The cut's refusals come from the stored proposals and
  setup turns.
- "Nothing else" stays hard: only arithmetic limits remain (carbs ≥ 0, a value's type, a positive number
  where the math needs one). Even a very low target, or a value outside its usual range, is my call.
- Code-review fixes (on `coach-control`): ranges as advice, fail closed without targets, a cut goal
  drives the deficit, undo from today with defaults, quiet hours, same-day reminders, the cut goal on
  the web, and cleanups (one helper for a setup value, one activity-window average, `MOVES_TARGETS`,
  status and setup-history writes in `proposals.py` / `phases.py`).

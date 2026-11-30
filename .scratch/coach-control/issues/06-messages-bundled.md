# 06: No daily cap; bundle the non-urgent

**What to build:** Remove the cap and the `max_unprompted_messages_per_day` setup value (phase start stops asking). Non-urgent senders (evening recap, training feedback, new exercise, measurement reminders) add to a day bundle sent once at the evening reminder time; urgent ones send right away (day questions, reset questions, proposals, phase cards, weekly check-in, reviews). `deferred_items` stays for the weekly report.

**Blocked by:** None

**Status:** ready-for-agent

- [x] Tests: non-urgent items held until evening and sent as one message; urgent sent immediately; nothing dropped (the day question case)
- [x] Tests green

## Comments

- **Where the bundle lives:** no new table. Held items are `deferred_items` rows with source
  `bundle:<kind>`; when the bundle goes out they become `bundled:<kind>` (kept as a record).
  `messaging.deferred` (the weekly report, the Week page) leaves both out.
- **API** (`messaging.py`): `send` (urgent, right away; the `exempt` flag, `limit`, `can_send`
  and the `after_send` hook are gone), `bundle(coach, day, text, now, kind=)` (non-urgent),
  `send_bundle` (run by the new `features/day_bundle.py` job, order 1000, so the evening recap
  and the measurement reminder of the same tick join it), `held`.
- **When the bundle goes out:** once a day, at the first tick from the evening reminder time when
  something is held. If nothing was held at 20:30, a later item (a late session) goes out at the
  next tick as that day's bundle; once the day's bundle went out, later items wait for the next
  evening. Without an evening reminder time (no active phase, or set to null) a non-urgent item
  goes out right away, as before.
- **Urgent:** day questions found by a sync are now asked right after that sync (they used to wait
  for the next unprompted message); reset questions, reviews, the weekly check-in and the photo
  body-fat advice (follows the photo review) go out right away. Proposals and phase cards never
  went through `messaging` and are unchanged.
- **The old setup value:** removed from `phase_setup`, `core_params`, `web_setup_messaging`
  schemas, params, the phase-start tool, the web Messaging page ("Evening message" row; summary
  "evening message 20:30") and the skills. Setups stored with
  `logistics.max_unprompted_messages_per_day` still load: `phases.current_setup` drops it when a
  phase or setup is read, so changes to an old phase still validate. Its `setup_changes` rows are
  left in place and ignored.
- `messages_sent_today` stays in `daily_facts` (now counts every unprompted message; informational).
- **Open questions:** (1) a sync runs every 4 h from start-up, so a day question can now arrive at
  night; quiet hours would be a small addition if wanted. (2) A due-day measurement reminder at
  07:00 (the start date's baseline photos, a missed evening) now waits for the evening message,
  although the photo protocol asks for the morning.

Spec: `.scratch/coach-control/spec.md`.

**Review fixes (later, on coach-control), the open questions:** quiet hours 22:00-08:00 for day
questions a sync finds (job `day-questions` sends them at 08:00); a measurement reminder due today or
missed goes out right away (tomorrow's stays in the bundle).

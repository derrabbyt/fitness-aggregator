# 06: No daily cap; bundle the non-urgent

**What to build:** Remove the cap and the `max_unprompted_messages_per_day` setup value (phase start stops asking). Non-urgent senders (evening recap, training feedback, new exercise, measurement reminders) add to a day bundle sent once at the evening reminder time; urgent ones send right away (day questions, reset questions, proposals, phase cards, weekly check-in, reviews). `deferred_items` stays for the weekly report.

**Blocked by:** None

**Status:** ready-for-agent

- [ ] Tests: non-urgent items held until evening and sent as one message; urgent sent immediately; nothing dropped (the day question case)
- [ ] Tests green

Spec: `.scratch/coach-control/spec.md`.

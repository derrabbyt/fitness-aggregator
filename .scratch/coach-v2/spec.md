# Coach v2: a slim agent instead of coded coaching

Status: agreed in grilling (2026-12-29); the Decisions section at the end overrides the draft above it.

## Why

The coach is 13.9k lines of Python, 7.9k lines of skills, schemas and
examples, 12k lines of tests (the coach's take 7.5 min) and 40 tables. Code
makes nearly every decision (two-week confirmation rules, ±200 kcal
guardrails, 20+ "assumption" thresholds, proposal cards with taps, typo and
partial-day questions, undo flows); the model mostly fills in JSON schemas.

It also forgets. Each message sees the last 20 text turns of the last 3 days
(`features/chat.py`): tool calls and their results are never kept, and the
coach's own scheduled messages (weekly report, questions, recaps) never enter
that window. So it really doesn't know what it looked up or sent.

Current models can coach from the data, a few guidelines and the user's
notes. The user wants that: more freedom for the model, far less code.

## Goals

- One agent that coaches from the data history, short guidelines and the
  user's notes, and remembers the conversation, its tool calls and its own
  messages.
- The agent decides the numbers: maintenance estimate, base calories, macros,
  phase changes. It may write and run small Python scripts on the data to work
  them out.
- Broad tools: read everything, all MFP and Hevy tools (MFP diary and goal
  writes included), change targets, phase and settings when the user says so.
- A daily and a weekly message with suggestions. Nothing else unprompted (no
  question notifications).
- Keep the web UI as it is for the user; it's the deterministic part they like
  (aggregated data, the check-in page).
- Prune hard: skills, schemas, proposal machinery, most tables and tests. The
  remaining tests run in well under a minute.

## Non-goals

- The food bot (`bot/`) stays as it is: separate app, separate Telegram bot.
- The api (MFP/Hevy connectors, sync endpoints, health inbox, steps) stays.
- No multi-user support; safety is not the first priority (personal use, only
  MFP and Hevy behind it).

## What stays deterministic (code)

- Sync: MFP days (food, weight, steps from the api, exercises), Hevy sessions,
  Apple Health steps (done: runs left out by time, per-minute dedupe).
- The daily target from the stored numbers: base calories (at the step goal)
  + steps (k × (steps − goal), above and below) + 250 kcal per lifting session
  (changeable) + runs (Strava kcal × discount) + other sessions. Code computes
  it so the web page shows the same number every time; the agent owns the base,
  the macros, the step goal and the per-activity values.
- Read models for the web page (Home, Week, Training, Setup), simplified where
  they show decision machinery (proposals, pending cards).
- Data aggregation the views and the agent both use: weight trend, weekly
  averages, lift history and estimated 1RMs.

## What goes

- `coach-skills/`: 15 skills, 43 schemas, 36 examples, params files, the
  validator. Replaced by one guidelines file (about a page).
- Decision code: weekly decision, phase review, block review, training
  feedback, cut planning, setup advice, proposals and cards, confirmation
  weeks, guardrails, day questions, typo/partial-day checks, stale-data and
  measurement reminders, undo flows, the decision model split.
- Tables behind them (proposals, cards, counter taps, deferred items, day
  questions, reset questions, setup changes, reviews, …).
- Most tests: what's left covers the daily target maths, the sync and the
  web read models, plus a smoke test of the agent loop with a fake model.
- Old specs and tickets in `.scratch/coach*`, ADRs that no longer hold.

## New design

### Agent

- Anthropic SDK tool loop, one model (see open questions).
- System prompt: the guidelines file + the user's profile and notes + current
  phase and targets + a compact data summary (last weeks' weight trend,
  intake, steps, training).
- Tools:
  - `query`: read-only SQL on the coach db (and the step db).
  - `python`: run a script with the db mounted read-only (pandas/numpy
    available), for estimates and anything ad hoc.
  - MFP and Hevy: every tool the api's MCP server offers, writes included.
  - `set_targets` (base kcal, protein, fat, step goal, activity values, and the
    MFP goal), `set_phase` (start/end, kind, goal rate), with the reason stored.
  - `note` / `forget`: the user's lasting notes ("remember that …").
- Memory: every message, tool call and tool result is stored and replayed.
  When the history gets long, older turns are folded into a running summary
  (by the model) and dropped from the replay; the summary stays in the prompt.
  Scheduled messages go into the same history.

### Messages

- Daily (evening): how the day went against the target, anything worth acting
  on, tomorrow's suggestion.
- Weekly (check-in time): the week's numbers, the trend against the phase
  goal, and a suggestion (e.g. base calories ±x); it applies a change only
  when the user agrees in chat (see open questions).
- Free chat any time, with the same memory.

### Guidelines (the only coaching text)

Short and editable, from the current params, condensed:

| Phase | Calories | Weight rate | Protein / fat |
|---|---|---|---|
| Reverse into bulk | +300–400 kcal week 1 over the last diet intake | 0.1–0.3 kg/wk (weeks 1–6) | 2.0 / 0.8–1.0 g/kg |
| Bulk | small surplus, adjusted weekly | 0.2–0.4 kg/wk; over 0.5 too fast | 2.0 / 0.8–1.0 g/kg |
| Cut | −500 / −750 / −1000 kcal | follows from the deficit | 2.5 / 0.6 g/kg |
| Maintenance | ±0 | ±0.1 kg/wk; act beyond ±0.2 | 2.0 / 0.8–1.0 g/kg |

Plus: judge on weekly averages, not single days; treat weeks with poor
logging, holidays (Christmas 2026) or illness as unreliable; December 2026
steps before the 20th double-count two phones in MFP's old numbers (the
Apple Health ones are deduped).

### Web

- Home, Week (check-in), Training, Setup stay; their data comes from the
  kept read models.
- Setup edits write the same stored values the agent's tools write.
- Proposal cards, pending changes and undo buttons go (or become a simple
  history list of changes with their reasons).

### Data

- Keep: synced history (MFP days, exercises, weigh-ins, Hevy sessions, sets),
  profile, context notes (become the notes), training plan if still used,
  waist measurements, photos, phases and targets history.
- New: `messages` (full agent history with tool calls), `summary`.
- Drop the rest. Migrate in place on deploy; keep a copy of the old
  `coach.db` next to it.

## Open questions (for grilling)

1. Autonomy: may the agent change targets/phase/MFP goal on its own after
   the weekly check-in, or only after a "yes" in chat?
2. Model: one model for everything (Opus or Sonnet), or Sonnet for chat and
   Opus for the weekly decision?
3. Memory: how long a replayed history (tokens), and what the summary keeps.
4. The `python` tool: in the coach container (simple) or a separate sandbox
   container?
5. Web Setup: which pages stay editable (profile, phase targets, activity,
   step goal, training plan, exercises, measurements, messaging, notes)?
6. Training: keep the training plan (planned sessions per weekday) and the
   lift progression views, or only show what Hevy has?
7. Photos and waist measurements: keep the reminders, or only on request?
8. Daily message time and weekly check-in time (today: 20:30 evening, Sunday
   18:00 check-in).
9. The MFP goal: set it to the base (rest-day) target, or to each day's
   target every morning?
10. Rewrite in place (prune the existing package) or a new package next to it
    and switch over?

## Decisions (grilling)

Round 1 (2026-12-29):

1. Autonomy: every change is proposed and needs the user's approval, calorie
   changes included. Approval in any form counts ("yes", "do it", "ok but
   100 less", a tap); a direct instruction is its own approval. Then it acts.
2. Model: Opus for everything (chat, daily, weekly). The user watches usage
   and may switch later; the model stays a setting.
3. Python scripts run in the coach container: subprocess, timeout, databases
   read-only.
4. Training plan: kept as plain data, a rough weekly outline (the user
   switches things around), context for the coach, editable by the user and
   through the coach. Done/skipped only from Hevy and Strava; no status
   tracking.
5. Photos, waist, body fat: stored when sent, no reminders; the coach uses
   them when relevant.
6. Times: daily message 20:30, weekly check-in Sunday 18:00; changeable via
   the coach.
7. MFP goal: the base target (rest day at the step goal), set when the base
   changes (after approval).
8. New slim package next to the old one; copy over what stays, switch over
   in one deploy, the old coach kept as a fallback until then. Be efficient.

Round 2:

9. Approval: a chat reply, or an optional ✅ button on a proposal in
   Telegram. The web shows open proposals read-only. Edits made in web Setup
   are the user's own and apply directly.
10. Memory: the full conversation (tool calls, results, scheduled messages)
    replayed up to ~60k tokens (a setting); older turns folded into a running
    summary by the model. Notes always in the prompt, never summarised. The
    raw log stays in the db.
11. Training plan: plain text, converted once from the current plan; no
    structure, IDs or exercise lists.
12. Activities outside Hevy/Strava: the user tells the coach, it logs the
    activity with kcal for that day (a known value or its estimate); added to
    the day's target. A reported activity needs no extra confirmation.
13. Training page: estimated 1RM per lift over time, last session, PRs,
    recent activities. No status labels, no counting/excluded/paused
    settings; the coach judges progress.
14. Week page: the number blocks as now, the weekly message as sent, the
    week's proposals with their outcome. Decision, review and skip-reason
    blocks go.
15. Setup: minimal, don't over-build it (the user will often change things
    through the coach or an agent on the repo). Phase & targets (incl.
    lifting kcal), training plan, notes, profile, measurements, a history of
    changes. No run discount (runs count at Strava's kcal), no wrestling
    value (Q12), no exercises page.

Round 3:

16. Runs add Strava's kcal as they are (no discount); their steps are
    already left out.
17. Telegram commands: all dropped except /start; everything else is chat.
18. Voice notes transcribed and handled as text; photos stored and shown to
    the model.
19. Alerts, sent by code (no model involved, so they work when the model is
    down): MFP, Hevy or the health export not synced for 36 h, the model
    failing (e.g. the proxy login expired), a sync erroring. A plain
    Telegram message from the coach bot, at most once a day per problem plus
    one when it's resolved, and a banner on the web page while it lasts.
    Not covered: the coach container itself down (Docker restarts it; the
    server's own alerting doesn't watch this VM).

## Risks (critical review, 2026-12-29) and how the plan handles them

1. **Usage and rate limits.** Opus with ~60k tokens of replayed history, and
   every tool round re-sends the context. The proxy already returned 429s on
   Dec 21 and 24. Handling: cache breakpoints on the system prompt and the
   history (the old model.py did this), at most 15 tool rounds per turn,
   tool results capped (~8k tokens, truncated with a note), the 60k budget a
   setting. Log input/output/cached tokens per turn so usage can be watched.
2. **Numbers that jump around.** A model that re-derives maintenance with a
   fresh script each week can land somewhere different every time. Handling:
   the guidelines give a reference method (trend weight change over 3-4
   weeks against logged intake, 7,700 kcal/kg, unreliable weeks left out);
   every proposal stores its calculation (inputs, script, result) and the
   Week page shows it; the previous proposals are in the prompt.
3. **MFP writes aren't idempotent.** With every MFP tool, a retry adds a
   second diary entry. Handling: the tool wrapper refuses an identical write
   within 10 minutes; the guidelines say never retry a write, read the day
   back instead.
4. **The web changes aren't backend-only.** Week, Training and Setup change
   shape (Q13-15), so the Angular pages change too: this is a large share of
   the work. Home keeps its JSON so its page doesn't change.
5. **Agent behaviour can't be unit-tested, and the switch is one deploy.**
   Handling: tests cover the maths, sync, storage and the loop with a fake
   model; before the switch, v2 runs as a shadow for a few days on a second
   Telegram bot with a copy of coach.db (needs a bot token from the user),
   then takes over the real bot.
6. **The model goes through the subscription proxy.** The login already
   expired once (Dec 25-29). Alerts (Q19) now catch that. An API key
   (`COACH_ANTHROPIC_API_KEY`) is the sanctioned and steadier route; the
   user's call, nothing in the plan depends on it.
7. **"Copy what stays" may be more than ~3k lines.** The web read models
   lean on history, weekdata and weight-trend code. Accepted: port them as
   they are where the page doesn't change, simplify the rest.
8. **Subagent bottleneck.** Everything depends on the package skeleton,
   schema and test harness (ticket 01). After it, three lanes run in
   parallel (sync+alerts, target maths, agent core), then tools/proposals,
   then the web tickets in parallel. Worktrees use their own FA_IMAGE tag
   and never `up` services.

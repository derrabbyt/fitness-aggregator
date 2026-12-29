# fitness-aggregator

| Connector | What | Source |
|---|---|---|
| `mfp` | MyFitnessPal: diary, food search and logging, exercise, weight, water, trends, export | [Mason-Levyy/myfitnesspal-mcp](https://github.com/Mason-Levyy/myfitnesspal-mcp) (pinned) |
| `hevy` | Hevy workouts, read-only | `src/fitness_aggregator/hevy_mcp.py` on [hevy-unofficial](https://github.com/Sahil624/hevy-unofficial) (pinned) |

Both use unofficial APIs, which can break or get an account flagged.

## Services

| Service | What |
|---|---|
| `api` (`fa-api`) | FastAPI + web UI on `:8000` (`/api/day?date=YYYY-MM-DD`, `/api/today`, `/api/sync/{mfp,hevy}` for the coach, `/api/coach/*` passed through to the coach), and the MFP/Hevy MCP tools on `:8001` (`/mfp/mcp`, `/hevy/mcp`). The only user of the MFP session. |
| `bot` (`fa-bot`) | Food bot (Telegram). Pydantic AI agent on `BOT_MODEL` with the api's MCP tools; voice notes via whisper.cpp. |
| `coach` (`fa-coach`) | The coach (its own Telegram bot). Syncs MFP and Hevy data through the api into `state/coach/coach.db`, calls Claude through the Anthropic SDK. Serves the web page's API on `:8002` inside the compose network only. |

`:8000` is published on `FA_BIND`. `:8001` is published on the host's
`127.0.0.1` only, for Claude Code: anything that reaches it can write to the
diary. The coach's `:8002` isn't published at all: the api passes
`/api/coach/*` through to it.

## Development

Everything runs in the one image; the host needs only Docker and git.

```bash
docker compose up -d --build        # rebuild + restart after any code change
docker compose logs -f coach        # or api, bot
docker compose run --rm test        # tests on the working tree, no rebuild needed
```

- **Tests:** `docker compose run --rm test` runs the food bot's tests, the
  coach's tests and the coach-skills validator against the mounted sources,
  with no network. Rebuild first only when dependencies change.
- **Bot code** (`bot/src/fa_bot`): edit, `docker compose run --rm test`, then
  `docker compose up -d --build bot`. Only the last layers rebuild.
- **Coach code** (`coach/src/fa_coach`, skills in `coach/coach-skills`): edit,
  `docker compose run --rm test`, then `docker compose up -d --build coach`.
- **Api code** (`src/fitness_aggregator`): `docker compose up -d --build api`
  (this restarts the bot too, since it depends on the api).
- **Web UI** (`web/`): the coach page (tabs Home · Week · Training · Setup);
  the old day view is at `/legacy` (by URL only). `docker compose up -d --build api`
  rebuilds it. No Node on the host; for a live dev server use
  `docker run --rm -it -v ./web:/web -w /web -p 4200:4200 node:22-bookworm-slim sh -c "npm ci && npx ng serve --host 0.0.0.0"`
  (its `/api` proxy expects the api on the same host's `:8000`). A production
  build alone: `docker run --rm -u "$(id -u):$(id -g)" -e HOME=/tmp -v ./web:/web -w /web node:22-bookworm-slim sh -c "npm ci && npx ng build"`.
  Shared pieces live in `web/src/app/ui/` (tokens, card, meter, line chart,
  states), `shell/` (tabs, page header, day navigation, refresh, stale line)
  and `api/` (the coach API client); each tab has `pages/<tab>/<tab>.routes.ts`.
- **Coach HTTP API** (`/api/coach/`): the web page reads the coach's data and
  edits its setup only through it. The coach serves it from its own process
  (`coach/src/fa_coach/web_adapter.py`, `:8002`, not published) and the api
  passes `/api/coach/*` through unchanged (`FA_COACH_URL`). `GET
  /api/coach/<view>?day=…` returns a read model, `POST
  /api/coach/refresh/<view>` syncs first, `POST /api/coach/<command>` is an
  edit, and `GET /api/coach/photos/<date>/<n>` serves one progress photo
  read-only. Read models are views registered in `coach/src/fa_coach/views.py`'s
  pattern (`@registry.view`, `@registry.view_part`, `@registry.web_command`),
  each with a schema `coach/coach-skills/schemas/web_*.schema.json`, tested
  through the Coach core like everything else.
- **Dependencies:** `uv.lock`, `bot/uv.lock` and `coach/uv.lock` are pinned.
  To change one, e.g.
  `docker run --rm -u "$(id -u):$(id -g)" -e HOME=/tmp -v ./coach:/w -w /w ghcr.io/astral-sh/uv:0.11.29-debian-slim uv lock --upgrade-package <pkg>`
  (or `uv add <pkg>`), then rebuild.
- **Second checkout or worktree:** every service uses the image named by
  `FA_IMAGE` (default `fitness-aggregator:latest`). Give other checkouts their
  own tag so their builds don't replace the image the running services use,
  and pass dummies for the required variables if that checkout has no `.env`:

  ```bash
  export FA_IMAGE=fitness-aggregator:mybranch MFP_USERNAME=x TELEGRAM_BOT_TOKEN=x \
    TELEGRAM_ALLOWED_USER_ID=1 COACH_TELEGRAM_BOT_TOKEN=x
  docker compose build api && docker compose run --rm test
  ```

  Never `up` the services from a second checkout: each bot token and the MFP
  session may have only one user.
- **Deploying from another machine:** push to `main`, then
  `scripts/deploy.sh` (`--dry-run` first to see what would change). Over SSH it
  fast-forwards the server's main checkout, builds and tests a candidate image,
  and only then restarts the services; a failed build or test leaves them
  untouched. The server is reached on the LAN or through Tailscale's subnet
  route; `FA_DEPLOY_HOST`/`FA_DEPLOY_DIR` override the target.
- **Calling the tools from a shell** (goes through the running api):

  ```bash
  docker compose exec api python scripts/mcp_call.py mfp --list
  docker compose exec api python scripts/mcp_call.py hevy '[["hevy_list_workouts", {"limit": 3}]]'
  ```

- **Claude Code** on the host gets the same tools from `.mcp.json`
  (`http://127.0.0.1:8001`), so it needs the api running. That includes MFP
  write tools, unlike the bot.

## Connecting accounts

Both are one-off containers, run with the api stopped so only one process
touches the sessions:

```bash
docker compose stop api bot coach
# MyFitnessPal: put MFP_COOKIE (the __Secure-next-auth.session-token value from
# a private-window login) in .env, then:
docker compose run --rm --no-deps -v ./.env:/app/.env:ro api python scripts/mfp_auth.py
# Hevy: paste the auth2.0-token cookie from hevy.com (no browser login on the server):
docker compose run --rm --no-deps -T api python scripts/hevy_auth.py --cookie < cookie.txt
docker compose up -d
```

`scripts/mfp_auth.py --check` tests the saved MFP session. Remove `MFP_COOKIE`
from `.env` (and `cookie.txt`) afterwards.

## Telegram bot

- **Only you:** messages from anyone but `TELEGRAM_ALLOWED_USER_ID` are ignored.
  Only one process may poll a bot token.
- **Nothing is written without a tap.** The model has read-only MFP tools plus
  `propose_diary_change`, which shows a card (date, foods, kcal, P/C/F) with
  ✅/❌. The bot's own code runs the writes after ✅, once, never retried, and
  then shows what is actually in the diary. Cards expire after 30 minutes; a
  new card replaces an older pending one; dates more than 7 days back get a ⚠️.
- **Finding foods:** your diary history first (`find_past_foods`), then the MFP
  search. If nothing fits (restaurant or homemade food), the card offers an
  estimated **Quick Add** (kcal + macros, marked "≈ estimate"); "add 300 kcal"
  is a plain Quick Add. Quick Add uses MFP's v2 API (`fitness_quick_add` on the
  api's tools endpoint; only the bot's code calls it, after ✅).
- **Memory:** the last 10 exchanges from the last 6 hours (`state/bot/bot.db`).
- **Costs:** at most 15 model calls per message; usage per message in
  `state/bot/usage.jsonl`.
- **Model:** `BOT_MODEL` is any Pydantic AI model string
  (`anthropic:claude-sonnet-5-5`, `openai:…`); set that provider's API key, and
  `*_BASE_URL` for a proxy or an OpenAI-compatible server.

### More tracker users

Other people can have the food bot too (not the coach), fully separate from
yours: their own `api-<name>` (the only owner of *their* MFP session), their own
`bot-<name>` with their own Telegram bot, and their own `state/users/<name>/`.
Their bot has no Hevy tools (`BOT_HEVY=off`) and uses your `BOT_MODEL` and API key;
its usage is in `state/users/<name>/bot/usage.jsonl`. Their api publishes no
ports, so they get no web page.

```sh
scripts/add_tracker_user.sh anna      # users/anna.env + services in docker-compose.override.yml
# fill in users/anna.env: their MFP username, a new @BotFather token, their Telegram user id
docker compose run --rm --no-deps -T api-anna python scripts/mfp_auth.py --stdin < cookie.txt
rm cookie.txt                         # their __Secure-next-auth.session-token, private-window login
docker compose up -d api-anna bot-anna
```

`users/` and `docker-compose.override.yml` are gitignored (names and tokens stay
local); compose loads the override with the main file, so `docker compose up -d`
starts everyone. To remove someone: `docker compose rm -sf api-anna bot-anna`,
delete their block from the override, `users/anna.env` and `state/users/anna/`.

## Coach

- **Its own bot:** `COACH_TELEGRAM_BOT_TOKEN` is a second bot, not the food
  bot's. Only one process may poll it. It answers only
  `TELEGRAM_ALLOWED_USER_ID`, like the food bot.
- **Data:** it syncs from the api (never from MFP or Hevy directly) into
  `state/coach/coach.db`, which only the coach opens.
- **Claude:** `COACH_MODEL` for chat and daily messages, `COACH_DECISION_MODEL`
  for the weekly decision; `COACH_ANTHROPIC_API_KEY` / `COACH_ANTHROPIC_BASE_URL`
  fall back to `ANTHROPIC_*`.
- **Sync:** on start and every 4 hours (and `/sync`, which says what came in),
  the coach reads MFP and Hevy through the api's sync endpoints below. The
  first sync loads 16 weeks; later ones read from where the last one stopped
  and re-read the last 7 days so late edits land. Weigh-ins far from their
  neighbours (`data.weight_outlier_*` in coach-core params) are marked as
  outliers, silently, and left out of the trend. If no sync has succeeded for
  `data.sync_max_age_hours`, the coach says so once.
- **Training plan:** seeded once, on first start, from
  `coach/data/training_plan.csv` (the export of the training sheet: week grid
  with times and optional runs, exercise lists per session). After that it
  lives in the database and changes only in the chat, for good or for single
  days this week; editing the CSV has no effect on a seeded coach. Counted
  activity per day: Strava runs × run discount (HealthKit copies never count),
  a fixed kcal per Hevy session, wrestling as planned unless skipped, and
  reported extras (`features/training_plan.py`, `counted_activity`).
- **Commands:** `/profile` shows the coach profile; `/sync` syncs now; `/today`
  syncs and shows the live balance (steps vs the step goal, step kcal so far, the
  target build-up, eaten and left).
- **You're in control:** the coach never refuses your own request. A calorie
  change of any size, a new maintenance, starting calories, calibration value,
  fat, cut level or goal becomes a card with old → new targets and the MFP
  goal; the rules it breaks are listed as the coach's advice, and one tap
  applies it. Only arithmetic stops one (protein and fat must leave room for
  carbs), and then the coach offers what would fit. Values that don't move
  targets (logistics, photos, step goal, block length, a mini-cut's end date)
  apply at once. Say "you choose" and the coach picks a value, records it and
  says it's its estimate; at phase start it suggests every value and "yes"
  takes them all. Undo by saying it: a reset, a classification, a pause, a
  skipped or extra session, a note or a setup change. The coach's own weekly
  decisions keep their guardrails.
- **Chat:** free text goes to the model with the coach-chat and context-log
  skills. Context (sick, travel, camp week, creatine) is stored as a dated,
  tagged context note in your words; preferences go into the profile. Memory:
  the model sees the last 10 exchanges from the last 3 days; every message, yours
  and the coach's, is kept in the chat log (`chat_log` in `state/coach/coach.db`, for
  audits, not shown on the web).
- **Voice notes:** voice notes and audio files are transcribed with the same
  whisper.cpp binary and model as the food bot (`WHISPER_CLI`, default
  `whisper-cli`; `WHISPER_MODEL`, default the image's
  `/usr/local/share/whisper-cpp/models/ggml-small.bin`; language
  auto-detected) and handled as typed text. The reply starts with a one-line
  quote of what it heard (`🎤 "…"`); a failed transcription says so.
- **Live reads:** the chat model can also read MFP and Hevy live through the
  api's MCP tools on `:8001` (what was eaten on a day, a food search, a Hevy
  workout), for looking things up only. The allowlist
  (`coach/src/fa_coach/live_tools.py`, `READ_TOOLS`) is read-only and must
  stay so: no `fitness_log_*`, `fitness_delete_*`, `fitness_modify_food`,
  `fitness_quick_add`, `fitness_clear_food_pin`, `fitness_set_goal`, and no
  `fitness_draft_food` or `fitness_bulk_export`. Definitions come from the
  api's `tools/list` at start-up (retried every 10 minutes while the api is
  down); results are cut to 20,000 characters.
- **Code:** `coach/src/fa_coach/core.py` is the `Coach` core: no Telegram or
  network code, driven by tests with fakes. Model tasks run through
  `coach.ask(...)` (`ask.py`: prompt layout, tool loop, schema-checked JSON);
  `model.py` maps them onto the Anthropic SDK. Features are modules in
  `coach/src/fa_coach/features/` that register commands, buttons, jobs,
  syncers, state-snapshot entries and model tools (`registry.py`); tables come from
  `coach/src/fa_coach/migrations/NN_<name>.sql`. The skills package
  (`coach/coach-skills`: skills, params, schemas, validator) ships in the image.

### Sync endpoints (api, read-only)

The coach's only way to MFP and Hevy. Both read through the api's single
MFP session and Hevy client, and change nothing. `end` defaults to today;
dates are local (`TZ`). By hand, inside the api container:

```bash
docker compose exec api curl -s 'http://127.0.0.1:8000/api/sync/mfp?start=2026-11-02&end=2026-11-08'
docker compose exec api curl -s 'http://127.0.0.1:8000/api/sync/hevy?start=2026-10-01'
```

- `GET /api/sync/mfp?start=&end=` (at most 31 days; MFP is read day by day,
  two requests per day, so a month takes a while):
  `{"start", "end", "days": [{"date", "food": {"kcal", "protein_g", "carbs_g",
  "fat_g", "fiber_g", "produce_g", "complete", "entries"}, "weight_kg",
  "steps", "exercises": [{"name", "source", "run", "kcal", "distance_km",
  "minutes", "start"}], "error"}]}`, oldest first. Food totals are null on a
  day without entries; `fiber_g` is the sum of the food entries' fiber
  from the same `/v2/diary` read (grams; entries without a value are
  skipped, null when none has one; a Fiber column on the diary page is the
  fallback); `produce_g` is always null (not derivable); `complete` is MFP's
  "Complete this entry"; `weight_kg` is that day's weigh-in in the account's
  unit (kg); `run` = the exercise name says run or jog. A day MFP fails on
  has `error` set and null data; a dead session fails the request (502).
- `GET /api/sync/hevy?start=&end=` (at most 400 days; read in pages of 5):
  `{"start", "end", "sessions": [{"id", "name", "date", "start", "end",
  "minutes", "exercises": [{"exercise_id", "title", "exercise_type", "sets":
  [{"type", "weight_kg", "reps", "distance_m", "duration_s", "rpe"}]}]}]}`,
  newest first. `exercise_id` is Hevy's exercise template id, `type` its set
  indicator (normal, warmup, ...); missing fields are null.

### MFP goal (api tools, coach code only)

Confirming a phase start, approving a calorie change, or approving a
calibration or setup change that moves the rest-day target sets the MFP goal to base
maintenance + surplus (a rest day at average steps; activity and steps off
the average come on top, exact in the
coach's daily targets) and macros at that kcal. Without MFP premium, MFP
may store macros as a 5 % split: the write counts as set when the calories
match and each macro is within 5 % of the calories. Coach code
(`coach/src/fa_coach/mfp_goal.py`, `set_once`) sends it once per change,
reads it back once, says on the card whether MFP shows it, and never retries;
the coach's targets stand either way. The tools on `:8001/mfp/mcp`
(`src/fitness_aggregator/mfp_goal.py`):

- `fitness_get_goal(date?)`: `{"date", "goal": {"valid_from", "calories",
  "protein", "carbs", "fat"}}` (grams; null if MFP has none).
- `fitness_set_goal(calories, protein, carbs, fat)`: the same goal on every
  weekday, valid from today. One POST, made outside mfp-mcp's
  refresh-and-retry wrapper; returns `{"ok", "write": "sent" | "rejected" |
  "uncertain" | "not_sent", "requested", "stored", "matches", "error"}`.
  Never in the food bot's allowlist or the coach model's tools. Never re-run
  it to "retry": an uncertain write may still land. Read the goal instead.

```bash
docker compose exec api python scripts/mcp_call.py mfp '[["fitness_get_goal", {}]]'
docker compose exec api python scripts/mcp_call.py mfp '[["fitness_set_goal", {"calories": 2300, "protein": 161, "carbs": 251, "fat": 72}]]'
```

## Layout

```
src/fitness_aggregator/    api: REST + UI, MCP tools over HTTP (tools_server.py),
                           MFP launcher, Hevy client and MCP server
bot/                       fa-bot, its own uv project (pydantic-ai can't share
  src/fa_bot/              mfp-mcp's pinned deps): agent, cards, changes, memory
  tests/                   card/confirmation logic
coach/                     fa-coach, its own uv project: Coach core, features,
  src/fa_coach/            Telegram adapter, scheduler
  coach-skills/            skills, params, schemas, validator
  tests/                   through the Coach core, with fakes
web/                       Angular UI
scripts/                   auth and shell helpers
state/                     sessions, tokens, bot data, logs (gitignored, 0700)
```

Moving machines: the repo, `.env`, and `state/`, with the old copy stopped
first (one MFP session owner, one poller per bot).

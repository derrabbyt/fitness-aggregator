#!/bin/sh
# Add a tracker user (the food bot only, no coach): their own api (the only
# owner of THEIR MFP session) and bot, their own state/users/<name>/, their own
# users/<name>.env. README, "More tracker users".
#
#   scripts/add_tracker_user.sh <name>      name: lowercase letters and digits
#
# Writes (never overwrites) users/<name>.env and appends api-<name> and
# bot-<name> to docker-compose.override.yml, which compose loads together with
# docker-compose.yml. Both files are gitignored: names and tokens stay local.
set -eu
cd "$(dirname "$0")/.."

name="${1:-}"
case "$name" in
  "" | *[!a-z0-9]*) echo "usage: $0 <name>   (lowercase letters and digits)" >&2; exit 2 ;;
esac

umask 077
mkdir -p users "state/users/$name"

env_file="users/$name.env"
if [ -e "$env_file" ]; then
  echo "kept existing $env_file"
else
  cat > "$env_file" <<EOF
# Tracker user $name. Never commit (users/ is gitignored).
# Their MyFitnessPal username (not email).
MFP_USERNAME=
# A bot from @BotFather for them (not yours). Only one process may poll it.
TELEGRAM_BOT_TOKEN=
# Their numeric Telegram user id (e.g. from @userinfobot); everyone else is ignored.
TELEGRAM_ALLOWED_USER_ID=
TZ=Europe/Vienna
EOF
  echo "wrote $env_file: fill it in"
fi

override=docker-compose.override.yml
if [ ! -e "$override" ]; then
  cat > "$override" <<'EOF'
# Tracker users: one api + bot pair each, written by scripts/add_tracker_user.sh.
# Gitignored. README, "More tracker users". The api publishes no ports: only
# its own bot reaches it, inside the compose network.

x-tracker: &tracker
  image: ${FA_IMAGE:-fitness-aggregator:latest}
  pull_policy: never
  restart: unless-stopped
  logging:
    driver: json-file
    options: { max-size: 10m, max-file: "3" }

x-tracker-api: &tracker-api
  <<: *tracker
  command: ["fa-api"]
  healthcheck:
    test: ["CMD", "curl", "-fsS", "http://127.0.0.1:8000/api/health"]
    interval: 30s
    timeout: 5s
    retries: 3

x-tracker-bot: &tracker-bot
  <<: *tracker
  command: ["/app/bot/.venv/bin/fa-bot"]

services:
EOF
fi

if grep -q "^  api-$name:" "$override"; then
  echo "api-$name is already in $override"
else
  cat >> "$override" <<EOF
  api-$name:
    <<: *tracker-api
    env_file: $env_file
    environment:
      FA_HOST: 0.0.0.0
      FA_TOOLS_HOST: 0.0.0.0
    volumes:
      - ./state/users/$name:/app/state

  bot-$name:
    <<: *tracker-bot
    depends_on:
      api-$name: { condition: service_healthy }
    env_file: $env_file
    environment:
      FA_TOOLS_URL: http://api-$name:8001
      BOT_HEVY: "off"
      BOT_MODEL: \${BOT_MODEL:-anthropic:claude-sonnet-5-5}
      ANTHROPIC_API_KEY: \${ANTHROPIC_API_KEY:-}
      OPENAI_API_KEY: \${OPENAI_API_KEY:-}
      ANTHROPIC_BASE_URL: \${ANTHROPIC_BASE_URL:-}
      OPENAI_BASE_URL: \${OPENAI_BASE_URL:-}
    volumes:
      - ./state/users/$name:/app/state

EOF
  echo "added api-$name and bot-$name to $override"
fi

cat <<EOF

Next:
  1. Fill in $env_file.
  2. Connect their MFP (cookie from their private-window login, in a file only):
       docker compose run --rm --no-deps -T api-$name python scripts/mfp_auth.py --stdin < cookie.txt
       rm cookie.txt
  3. docker compose up -d api-$name bot-$name
EOF

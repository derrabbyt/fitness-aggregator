#!/usr/bin/env bash
# Deploy origin/main to the home server, from any machine with SSH access to it
# (LAN, or Tailscale through the subnet router). Push first: this deploys what
# is on GitHub, never your working tree.
#
#   scripts/deploy.sh [--dry-run] [--skip-tests] [service...]
#   scripts/deploy.sh --follow
#
#   --dry-run     show what would be deployed and what runs now; change nothing
#   --skip-tests  don't run the test suite on the candidate image
#   --follow      reattach to the deploy that is running (or show the last log)
#   service...    only recreate these (api, bot, coach); default: all
#
# On the server, in the main checkout: fast-forward to origin/main, build the
# image as fitness-aggregator:candidate, run the tests on it, and only then tag
# it latest and `docker compose up -d`. If the build or the tests fail, the
# checkout goes back to where it was and the running services are untouched.
#
# The deploy runs detached on the server (log in ~/.fa-deploy/log there), so a
# dropped connection doesn't stop it: this script reconnects and keeps
# following, and running it again while a deploy runs reattaches.
#
# FA_DEPLOY_HOST (default debian@192.168.188.22) and FA_DEPLOY_DIR (default
# projects/fitness-aggregator, relative to the remote home) override the target.
set -euo pipefail

HOST="${FA_DEPLOY_HOST:-debian@192.168.188.22}"
DIR="${FA_DEPLOY_DIR:-projects/fitness-aggregator}"
STATE=.fa-deploy  # on the server, relative to its home

dry_run=0 skip_tests=0 follow=0 services=()
for arg; do
  case "$arg" in
    --dry-run) dry_run=1 ;;
    --skip-tests) skip_tests=1 ;;
    --follow) follow=1 ;;
    -h | --help) sed -n '2,/^set /{/^set /d;s/^# \{0,1\}//p}' "$0"; exit 0 ;;
    api | bot | coach | api-* | bot-*) services+=("$arg") ;;
    *) echo "unknown argument: $arg (see --help)" >&2; exit 2 ;;
  esac
done

remote() { ssh -o ConnectTimeout=10 "$HOST" "$@"; }
# On the server, "kill -0 $(cat pid || echo none)" tests for a running deploy:
# "none" (no deploy yet) fails where "0" would match our own process group.

# Print the server's deploy log from line $1 on until the deploy ends,
# reconnecting when the connection drops. Exits with the deploy's status.
follow_log() {
  local seen=0 line tries=0
  while :; do
    while IFS= read -r line; do
      printf '%s\n' "$line"; seen=$((seen + 1)); tries=0
    done < <(remote "pid=\$(cat $STATE/pid 2>/dev/null || echo none)
      if kill -0 \$pid 2>/dev/null; then tail -n +$((seen + 1)) --pid=\$pid -f $STATE/log
      else tail -n +$((seen + 1)) $STATE/log; fi" 2>/dev/null || true)
    if status=$(remote "pid=\$(cat $STATE/pid 2>/dev/null || echo none)
        kill -0 \$pid 2>/dev/null && echo running || cat $STATE/status 2>/dev/null || echo none" 2>/dev/null); then
      case "$status" in
        running) ;;  # tail ended with the connection: reattach
        0) return 0 ;;
        none) echo "no deploy has run on $HOST yet" >&2; return 1 ;;
        *) echo "deploy failed (exit $status)" >&2; return 1 ;;
      esac
    else
      tries=$((tries + 1))
      if ((tries > 20)); then
        echo "lost the server; the deploy goes on there: scripts/deploy.sh --follow" >&2
        return 1
      fi
      echo "(connection lost, reconnecting...)" >&2
      sleep 15
    fi
  done
}

if ((follow)); then follow_log; exit; fi

cd "$(git rev-parse --show-toplevel)"
git fetch --quiet origin main
if ! git merge-base --is-ancestor HEAD origin/main; then
  echo "HEAD has commits that aren't on origin/main: push them first." >&2
  exit 1
fi
if [[ -n "$(git status --porcelain --untracked-files=no)" ]]; then
  echo "note: uncommitted local changes are not deployed."
fi

if remote "kill -0 \$(cat $STATE/pid 2>/dev/null || echo none) 2>/dev/null"; then
  echo "a deploy is already running on $HOST; following it."
  follow_log; exit
fi

echo "deploying origin/main ($(git rev-parse --short origin/main)) to $HOST:$DIR"
# The part that runs on the server: $1 dir, $2 dry run, $3 skip tests, then
# the services.
read -r -d '' REMOTE <<'EOF' || true
set -euo pipefail
dir=$1 dry_run=$2 skip_tests=$3; shift 3
cd ~ && cd "$dir"

if [[ "$(git branch --show-current)" != main ]]; then
  echo "server checkout is not on main; refusing." >&2; exit 1
fi
if [[ -n "$(git status --porcelain --untracked-files=no)" ]]; then
  echo "server checkout has local changes; refusing:" >&2
  git status --short --untracked-files=no >&2; exit 1
fi

git fetch --quiet origin main
old=$(git rev-parse HEAD) new=$(git rev-parse origin/main)
if [[ "$old" == "$new" ]]; then
  echo "server code is already at $(git rev-parse --short "$new")"
else
  echo "server code $(git rev-parse --short "$old") -> $(git rev-parse --short "$new"):"
  git log --oneline "$old..$new" | sed 's/^/  /'
fi

if [[ "$dry_run" == 1 ]]; then
  latest=$(docker image inspect -f '{{.Id}}' fitness-aggregator:latest 2>/dev/null || true)
  echo "running now:"
  docker compose ps --format '{{.Service}}\t{{.Status}}' | while IFS=$'\t' read -r svc status; do
    run=$(docker inspect -f '{{.Image}}' "$(docker compose ps -q "$svc")")
    note=""; [[ "$run" != "$latest" ]] && note="  (not on fitness-aggregator:latest)"
    echo "  $svc: $status$note"
  done
  echo "dry run: nothing changed."
  exit 0
fi

git merge --quiet --ff-only origin/main
rollback() {
  echo "$1 failed: checkout back to $(git rev-parse --short "$old"), services untouched." >&2
  git reset --quiet --keep "$old"
  exit 1
}

export FA_IMAGE=fitness-aggregator:candidate
echo "$(date +%T) building..."
docker compose build --quiet api || rollback build
if [[ "$skip_tests" != 1 ]]; then
  echo "$(date +%T) testing..."
  docker compose run --rm test || rollback tests
fi
unset FA_IMAGE

echo "$(date +%T) restarting..."
docker tag fitness-aggregator:candidate fitness-aggregator:latest
docker compose up -d "$@"

echo "waiting for the api to be healthy..."
status=""
for _ in $(seq 30); do
  status=$(docker inspect -f '{{.State.Health.Status}}' "$(docker compose ps -q api)" 2>/dev/null || true)
  [[ "$status" == healthy ]] && break
  sleep 2
done
docker compose ps --format '  {{.Service}}: {{.Status}}'
[[ "$status" == healthy ]] || { echo "api is not healthy: docker compose logs api" >&2; exit 1; }
echo "$(date +%T) deployed $(git rev-parse --short HEAD)."
EOF

if ((dry_run)); then
  # shellcheck disable=SC2029  # the arguments are meant to expand here
  remote bash -s -- "$DIR" 1 0 <<<"$REMOTE"
  exit
fi

# shellcheck disable=SC2029
remote "mkdir -p $STATE && cat > $STATE/run.sh" <<<"$REMOTE"
# shellcheck disable=SC2029
remote "cd $STATE && rm -f status && : > log &&
  setsid nohup bash -c 'bash run.sh \"\$@\" >> log 2>&1; echo \$? > status' _ \
    $DIR $dry_run $skip_tests ${services[*]} < /dev/null > /dev/null 2>&1 &
  echo \$! > pid"
follow_log

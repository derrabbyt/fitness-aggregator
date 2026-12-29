#!/usr/bin/env bash
# Deploy origin/main to the home server, from any machine with SSH access to it
# (LAN, or Tailscale through the subnet router). Push first: this deploys what
# is on GitHub, never your working tree.
#
#   scripts/deploy.sh [--dry-run] [--skip-tests] [service...]
#
#   --dry-run     show what would be deployed and what runs now; change nothing
#   --skip-tests  don't run the test suite on the candidate image
#   service...    only recreate these (api, bot, coach); default: all
#
# On the server, in the main checkout: fast-forward to origin/main, build the
# image as fitness-aggregator:candidate, run the tests on it, and only then tag
# it latest and `docker compose up -d`. If the build or the tests fail, the
# checkout goes back to where it was and the running services are untouched.
#
# FA_DEPLOY_HOST (default debian@192.168.188.22) and FA_DEPLOY_DIR (default
# projects/fitness-aggregator, relative to the remote home) override the target.
set -euo pipefail

HOST="${FA_DEPLOY_HOST:-debian@192.168.188.22}"
DIR="${FA_DEPLOY_DIR:-projects/fitness-aggregator}"

dry_run=0 skip_tests=0 services=()
for arg; do
  case "$arg" in
    --dry-run) dry_run=1 ;;
    --skip-tests) skip_tests=1 ;;
    -h | --help) sed -n '2,/^set /{/^set /d;s/^# \{0,1\}//p}' "$0"; exit 0 ;;
    api | bot | coach | api-* | bot-*) services+=("$arg") ;;
    *) echo "unknown argument: $arg (see --help)" >&2; exit 2 ;;
  esac
done

cd "$(git rev-parse --show-toplevel)"
git fetch --quiet origin main
if ! git merge-base --is-ancestor HEAD origin/main; then
  echo "HEAD has commits that aren't on origin/main: push them first." >&2
  exit 1
fi
if [[ -n "$(git status --porcelain --untracked-files=no)" ]]; then
  echo "note: uncommitted local changes are not deployed."
fi

echo "deploying origin/main ($(git rev-parse --short origin/main)) to $HOST:$DIR"
# shellcheck disable=SC2029  # the arguments are meant to expand here
ssh -o ConnectTimeout=10 "$HOST" bash -s -- "$DIR" "$dry_run" "$skip_tests" "${services[@]}" <<'REMOTE'
set -euo pipefail
dir=$1 dry_run=$2 skip_tests=$3; shift 3
cd "$dir"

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
  docker compose ps --format '{{.Service}}\t{{.Image}}\t{{.Status}}' | while IFS=$'\t' read -r svc img status; do
    cid=$(docker compose ps -q "$svc")
    run=$(docker inspect -f '{{.Image}}' "$cid")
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
echo "building..."
docker compose build --quiet api || rollback build
if [[ "$skip_tests" != 1 ]]; then
  echo "testing..."
  docker compose run --rm test || rollback tests
fi
unset FA_IMAGE

docker tag fitness-aggregator:candidate fitness-aggregator:latest
docker compose up -d "$@"

echo "waiting for the api to be healthy..."
for _ in $(seq 30); do
  status=$(docker inspect -f '{{.State.Health.Status}}' "$(docker compose ps -q api)" 2>/dev/null || true)
  [[ "$status" == healthy ]] && break
  sleep 2
done
docker compose ps --format '  {{.Service}}: {{.Status}}'
[[ "$status" == healthy ]] || { echo "api is not healthy: docker compose logs api" >&2; exit 1; }
echo "deployed $(git rev-parse --short HEAD)."
REMOTE

#!/bin/bash
# Switch how garmrr runs on this machine. Usage: see the end of this file, or run it without arguments.
set -eu
cd "$(dirname "$0")/.."

mode() {
  case "$1" in
    local) files=(-f compose.yaml -f local/compose.yaml) ;;
    full) files=(-f compose.yaml) ;;
    *) echo "The mode is local or full, not $1" >&2; exit 2 ;;
  esac
}

case "${1:-}" in
  local | full)
    mode "$1"
    docker compose "${files[@]}" up -d --build
    ;;
  try)
    mode "${3:-local}"
    docker compose "${files[@]}" build -q
    docker compose "${files[@]}" run --rm --no-deps garmrr /app/start.sh review "${2:?which pull request?}"
    ;;
  test)
    docker build -q -t garmrr-sandbox -f local/Dockerfile . >/dev/null
    git=$(cd "$(git rev-parse --git-common-dir)" && pwd)
    docker run --rm -i --network=none -v "$PWD:$PWD:ro" -v "$git:$git:ro" -w "$PWD" -e PYTHONPATH=src \
      -e GIT_CONFIG_COUNT=1 -e GIT_CONFIG_KEY_0=safe.directory -e GIT_CONFIG_VALUE_0="*" garmrr-sandbox bash -s <<'TESTS'
failed=0
find tests -name "test_*.py" | sed "s|/|.|g; s|.py$||" | xargs -P 4 -n 4 python -m unittest -q || failed=1
node --test --test-reporter=dot "tests/*/*.test.mjs" || failed=1
ruff check --no-cache || failed=1
[ $failed = 0 ] && echo "Everything passed" || echo "Something failed"
exit $failed
TESTS
    ;;
  signin) docker compose exec -T -u 10001 garmrr python -u - < local/signin.py ;;
  tunnel) shift; local/tunnel.sh "$@" ;;
  status)
    docker compose ps
    docker compose exec -T garmrr sh -c 'echo "Sandboxes: $EXECUTION_BACKEND. Posts to GitHub: $PUBLISH"'
    ;;
  stop) docker compose -f compose.yaml -f local/compose.yaml down ;;
  *)
    cat <<'HELP'
local/run.sh local              Server, with sandboxes in this machine's Docker
local/run.sh full               Server, with sandboxes on Fly, as in production
local/run.sh try PR [full]      One review of a pull request, printed and not posted. Costs a model run
local/run.sh test               Every test. No server, no keys, no cost
local/run.sh signin             Sign garmrr in to Grok
local/run.sh tunnel             New public address for GitHub, and the events it missed
local/run.sh status | stop      What is running, or stop it
HELP
    ;;
esac

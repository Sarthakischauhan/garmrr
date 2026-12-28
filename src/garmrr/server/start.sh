#!/bin/bash
# Volumes mount as root, so fix their owner and then drop privileges. DOCKER_GROUP is the group that may use Docker's socket.
set -eu
for path in "$(dirname "$STATE_DB")" "$SNAPSHOT_ROOT" ${SESSION_DIR:-}; do
  mkdir -p "$path"
  chown 10001 "$path"
done
if [ -z "${APP_PRIVATE_KEY:-}" ] && [ -f "${APP_PRIVATE_KEY_PATH:-}" ]; then
  APP_PRIVATE_KEY=$(cat "$APP_PRIVATE_KEY_PATH")
  export APP_PRIVATE_KEY
fi
HOME=$(dirname "$STATE_DB")
export HOME
groups=--clear-groups
[ -z "${DOCKER_GROUP:-}" ] || groups=--groups=$DOCKER_GROUP
exec setpriv --reuid=10001 --regid=10001 "$groups" garmrr "${@:-serve}"

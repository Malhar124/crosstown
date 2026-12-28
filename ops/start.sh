#!/bin/bash
# Runs the web app and the gateway in one container. If one of them stops, the container stops, and the host
# starts it again.
set -uo pipefail

# The disk of the host belongs to root. Give it to the user "app", then continue without root permissions.
if [ "$(id -u)" = 0 ]; then
  chown -R app:app /data
  exec setpriv --reuid=app --regid=app --init-groups "$0"
fi

stopped=false
trap 'stopped=true; kill $(jobs -p)' TERM INT

# Both programs read PORT. Only the web app is open to the internet.
PORT=8000 python -m crosstown.app &
HOSTNAME=0.0.0.0 node web/server.js &

wait -n
$stopped || echo "One program stopped, so the container stops." >&2
kill $(jobs -p) 2>/dev/null
wait # the gateway saves the answers that run
$stopped

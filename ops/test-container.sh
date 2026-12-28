#!/bin/bash
# Tests the container with fake models: health, one answer, other visitors and sites, many visitors with little
# memory, and the chats after a restart.
set -euo pipefail
name=crosstown-test site=http://localhost:3100
fail() { echo "FAIL: $1"; docker logs --tail 30 $name; exit 1; }
clean() { docker rm -f $name; docker volume rm $name; } > /dev/null 2>&1
healthy() { for _ in $(seq 60); do curl -sf $site/health > /dev/null && return; sleep 0.5; done; fail "health"; }
trap 'clean || true' EXIT
clean || true

docker build -t $name .
docker run -d --name $name --memory "${MEMORY:-512m}" --memory-swap "${MEMORY:-512m}" -p 127.0.0.1:3100:8080 \
  -v $name:/data -e PORT=8080 -e CROSSTOWN_WEB_ORIGIN=$site -e CROSSTOWN_TOTAL_DAY=9999 \
  -e CROSSTOWN_SMALL_MODEL=fake -e CROSSTOWN_MEDIUM_MODEL=fake -e CROSSTOWN_LARGE_MODEL=fake $name > /dev/null
healthy

question='{"id":"c1","message":{"id":"m1","role":"user","parts":[{"type":"text","text":"Name a river"}]}}'
reply=$(curl -si -H 'content-type: application/json' -d "$question" $site/api/chat)
[[ $reply == *'"finishReason": "stop"'* ]] || fail "no complete answer"
cookie=$(grep -io 'crosstown=[^;]*' <<< "$reply" | head -1)
sees_chat() { [[ $(curl -s -H "cookie: $1" $site/api/chats) == *"Name a river"* ]]; }
sees_chat "$cookie" || fail "the visitor does not see the chat"
if sees_chat "crosstown=other"; then fail "a different visitor sees the chat"; fi
status=$(curl -s -o /dev/null -w '%{http_code}' -H 'origin: https://evil.example' $site/api/status)
[ "$status" = 403 ] || fail "a different site can use the gateway"
owners=$(docker exec $name sh -c 'for p in $(grep -lE "^(node|next|python)" /proc/[0-9]*/comm); do stat -c %U "${p%/comm}"; done')
[ "$(sort -u <<< "$owners")" = app ] || fail "a program does not run as the user app: $owners"

# 400 visitors, 20 at the same time. Each one opens two pages and asks one question.
visit() {
  curl -sfL -o /dev/null $site/new && curl -sf -o /dev/null $site/history &&
    curl -sf -H 'content-type: application/json' -d "${question/c1/load$1}" $site/api/chat | grep -c '"finishReason": "stop"'
}
export -f visit && export site question
complete=$(seq 400 | xargs -P 20 -I{} bash -c 'visit {} || true' | grep -c '^1$' || true)
memory=$(docker exec $name sh -c 'grep "^anon " /sys/fs/cgroup/memory.stat; echo "peak $(cat /sys/fs/cgroup/memory.peak)"')
echo "Complete answers: $complete of 400. Memory in bytes: "$memory
[ "$complete" = 400 ] || fail "some visitors got no answer"
[ "$(docker inspect -f '{{.RestartCount}} {{.State.Running}}' $name)" = "0 true" ] || fail "the container stopped"

docker stop -t 15 $name > /dev/null
[ "$(docker inspect -f '{{.State.ExitCode}}' $name)" = 0 ] || fail "a normal stop is not clean"
docker start $name > /dev/null
healthy
sees_chat "$cookie" || fail "the chat is lost after a restart"
echo "The container works."

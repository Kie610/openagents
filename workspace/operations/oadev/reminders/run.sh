#!/bin/sh
# OAdev fork, prototype 3: one pass of the stall-reminder runner.
# Reads OADEV_API, OADEV_NETWORK and OADEV_TOKEN from the environment
# (systemd loads them from /etc/oadev/reminders.env, root-only).
set -eu
: "${OADEV_API:?}" "${OADEV_NETWORK:?}" "${OADEV_TOKEN:?}"
curl -fsS --max-time 60 -X POST "$OADEV_API/v1/oadev/reminders/run" \
  -H "X-Workspace-Token: $OADEV_TOKEN" -H "Content-Type: application/json" \
  -d "{\"network\":\"$OADEV_NETWORK\"}"
echo

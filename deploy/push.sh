#!/usr/bin/env bash
# Ship the committed code to the server and restart it. The server keeps its own .env.
#   CONVOX_HOST=user@server deploy/push.sh
set -euo pipefail
cd "$(dirname "$0")/.."
: "${CONVOX_HOST:?set it to user@server}"
git archive HEAD | ssh "$CONVOX_HOST" 'mkdir -p /opt/convox-sarvam && tar -x -C /opt/convox-sarvam'
ssh "$CONVOX_HOST" 'cd /opt/convox-sarvam && docker compose -f deploy/compose.yml up -d --build'

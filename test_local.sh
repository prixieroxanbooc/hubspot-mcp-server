#!/usr/bin/env bash
# Smoke-test the deployed (or local) MCP server.
#
# Local (no API key needed for /healthz, but /mcp will return 401):
#   ./test_local.sh
#
# Deployed:
#   URL=https://hubspot-mcp-xxxx.a.run.app API_KEY=hsmcp_xxx ./test_local.sh
set -euo pipefail

URL="${URL:-http://localhost:8080}"
ENDPOINT="${URL%/}/mcp"

echo "== GET ${URL}/healthz =="
curl -sS "${URL%/}/healthz"
echo
echo

if [[ -z "${API_KEY:-}" ]]; then
  echo "(API_KEY not set — skipping authenticated MCP calls. Install the app"
  echo " at ${URL%/}/oauth/install to obtain a key.)"
  exit 0
fi

AUTH="Authorization: Bearer ${API_KEY}"

echo "== POST initialize -> ${ENDPOINT} =="
curl -sS -X POST "${ENDPOINT}" \
  -H 'Content-Type: application/json' \
  -H 'Accept: application/json, text/event-stream' \
  -H 'MCP-Protocol-Version: 2025-06-18' \
  -H "${AUTH}" \
  -d '{
    "jsonrpc":"2.0","id":1,"method":"initialize",
    "params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"smoke","version":"0.1"}}
  }'
echo
echo

echo "== POST tools/list =="
curl -sS -X POST "${ENDPOINT}" \
  -H 'Content-Type: application/json' \
  -H 'Accept: application/json, text/event-stream' \
  -H 'MCP-Protocol-Version: 2025-06-18' \
  -H "${AUTH}" \
  -d '{"jsonrpc":"2.0","id":2,"method":"tools/list"}'
echo

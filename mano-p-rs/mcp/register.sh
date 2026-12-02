#!/usr/bin/env bash
# Register the Mano-P MCP server with Claude Code.
# Idempotent: removes any previous "mano-p" entry before adding.
set -euo pipefail

SERVER_NAME="${SERVER_NAME:-mano-p}"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SERVER_PATH="${SERVER_PATH:-$(dirname "$HERE")/mcp/mano_mcp_server.py}"
SCOPE="${SCOPE:-user}"

if [ ! -f "$SERVER_PATH" ]; then
  echo "error: server not found at $SERVER_PATH" >&2
  exit 1
fi

chmod +x "$SERVER_PATH" 2>/dev/null || true

# Remove first so re-running never leaves a stale/duplicated entry.
if claude mcp list 2>/dev/null | grep -q "^${SERVER_NAME} "; then
  echo "→ removing existing '${SERVER_NAME}' entry"
  claude mcp remove "$SERVER_NAME" --scope "$SCOPE" >/dev/null 2>&1 || \
    claude mcp remove "$SERVER_NAME" >/dev/null 2>&1 || true
fi

echo "→ registering '${SERVER_NAME}' (scope: ${SCOPE})"
claude mcp add "$SERVER_NAME" --scope "$SCOPE" -- "$SERVER_PATH"

cat <<EOF

✔ Registered '${SERVER_NAME}'.

Verify with:
  claude mcp list

Then ask Claude Code: "用 mano 在备忘录新建一条笔记" — the
mano_run / mano_stop / mano_status tools are exposed.

Remove with:
  claude mcp remove ${SERVER_NAME} --scope ${SCOPE}
EOF

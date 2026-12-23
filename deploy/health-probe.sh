# Sourced by self-update.sh and update-db.sh: is the service answering the way
# the public reaches it?
#
# The probe goes to the loopback port but sends the PUBLIC host names. On
# 2026-12-18 a library update began refusing every Host but localhost: the
# probe, which sent a localhost Host, passed, and the site answered 421 to
# everyone for 13 minutes.
PUBLIC_HOSTS="${PUBLIC_HOSTS:-ndlaw.org mcp.ndconst.org}"
PROBE_PAGE="${PROBE_PAGE:-/2020ND30}"      # a page that reads the database

_probe_once() {
  local h
  for h in $PUBLIC_HOSTS; do
    curl -fsS -m 10 -X POST "http://127.0.0.1:${PORT:-8000}/mcp" -H "Host: $h" \
         -H 'Content-Type: application/json' \
         -H 'Accept: application/json, text/event-stream' \
         -d '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"ndlaw-deploy","version":"0"}}}' \
         >/dev/null 2>&1 || return 1
  done
  [ -z "$PROBE_PAGE" ] || curl -fsS -m 10 -o /dev/null \
    -H "Host: ${PUBLIC_HOSTS%% *}" "http://127.0.0.1:${PORT:-8000}$PROBE_PAGE" 2>/dev/null
}

health_probe() {   # 0 once every probe succeeds, 1 after ~15 tries
  local i
  for i in $(seq 1 "${PROBE_TRIES:-15}"); do
    _probe_once && return 0
    sleep 1
  done
  return 1
}

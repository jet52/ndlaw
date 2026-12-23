#!/usr/bin/env bash
# Install the deploy scripts root runs, root-owned, outside the checkout.
#
#   sudo deploy/install-root-scripts.sh
#
# The checkout under /srv/ndcourts belongs to the service user, and the public
# MCP server runs as that user. Root must not execute files from it. Run this by
# hand after READING the scripts, on first setup and whenever a deploy email
# says a release changed them. It does not restart anything.
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "run as root" >&2; exit 1; }
SRC="$(dirname "$(readlink -f "$0")")"
DEST="${DEST:-/usr/local/lib/ndlaw}"
install -d -o root -g root -m 755 "$DEST"
for f in self-update.sh update-db.sh; do install -o root -g root -m 755 "$SRC/$f" "$DEST/$f"; done
install -o root -g root -m 644 "$SRC/health-probe.sh" "$DEST/health-probe.sh"
echo "installed to $DEST"
echo "The systemd unit and any sudoers rule must name $DEST/self-update.sh, not the checkout:"
echo "  /etc/systemd/system/ndlaw-update.service   ExecStart="
echo "  /etc/sudoers.d/ndlaw-selfupdate"
grep -ls '/deploy/self-update.sh' /etc/systemd/system/ndlaw-update.service /etc/sudoers.d/* 2>/dev/null \
  | sed 's/^/  STILL NAMES THE CHECKOUT: /' || true

#!/usr/bin/env bash
# Scheduled self-update for the deployed MCP server.
#
# Polls GitHub for the latest release tag (via the releases/latest redirect —
# no API token, no rate-limit concern). When the tag differs from what's
# deployed, it:
#   1. pins the repo to that tag's commit (as the service user) and reinstalls
#      the package — REQUIRED because the venv is a non-editable install, so a
#      bare `git checkout` does NOT change the running code;
#   2. activates the new code, one of two ways:
#        * DB release (ships *.db.zip assets): runs deploy/update-db.sh to
#          download + verify + validate + swap the DBs and restart the service
#          (with its own health-probe + auto-rollback of the DBs);
#        * code-only release (NO DB assets — a patch that changes only server
#          code, so no ~600 MB DB re-upload is needed): restarts the service to
#          load the new code and health-probes it, rolling the CODE back to the
#          previously-deployed tag and restarting if the probe fails;
#   3. records the new tag and emails the result.
# When already current it exits silently (no download, no restart, no email).
#
# Runs as ROOT so it can systemctl; git/uv steps, and every write under the
# service user's directories, drop to that user (the unit's User=, e.g.
# ndcourts) via sudo.
#
# INSTALL IT ROOT-OWNED: deploy/install-root-scripts.sh copies it, update-db.sh
# and health-probe.sh to /usr/local/lib/ndlaw. Run from the checkout, root would
# execute files the service account can rewrite, so a compromise of the public
# server would be a compromise of the machine. A release that changes these
# scripts says so in its deploy email; review them and run the installer again.
#
# Config via env (defaults match deploy/SETUP.md's /srv/ndcourts layout):
#   APP_HOME, REPO, RUN_USER, SERVICE, SLUG, STATE_DIR, MAIL_TO, MAIL_FROM, LOCK,
#   PUBLIC_HOSTS
# A release that was swapped in and failed its probe is not tried again by the
# timer (it would take the site down daily); RETRY=1 tries it once more.
# Set MAIL_TO (and configure a sendmail-compatible MTA) to get email; without
# it, results go to journald only (journalctl -u ndlaw-update).
set -euo pipefail
SELF_DIR="$(dirname "$(readlink -f "$0")")"
. "$SELF_DIR/health-probe.sh"

APP_HOME="${APP_HOME:-/srv/ndcourts}"
REPO="${REPO:-$APP_HOME/ndlaw-mcp}"
RUN_USER="${RUN_USER:-ndcourts}"
SERVICE="${SERVICE:-ndlaw-mcp}"
SLUG="${SLUG:-jet52/ndlaw}"
STATE_DIR="${STATE_DIR:-/var/lib/ndlaw-update}"         # root-owned
MARKER="$STATE_DIR/deployed-release"
FAILED="$STATE_DIR/failed-release"
OLD_MARKER="$APP_HOME/.deployed-release"                # before 2026-12-21
MAIL_TO="${MAIL_TO:-}"
MAIL_FROM="${MAIL_FROM:-ndlaw-update@$(hostname -f 2>/dev/null || hostname)}"
LOCK="${LOCK:-/run/ndlaw-update.lock}"
PORT="${PORT:-8000}"                                       # local health-probe port
REPO_BASE="${REPO_BASE:-https://github.com/$SLUG/releases/latest/download}"

log() { echo "[self-update] $*"; }

notify() {  # subject, body
  local subject="$1" body="$2" sm
  log "$subject"
  [ -n "$MAIL_TO" ] || { log "no MAIL_TO set — emailing skipped"; return 0; }
  sm="$(command -v sendmail || echo /usr/sbin/sendmail)"
  if [ -x "$sm" ]; then
    printf 'To: %s\nFrom: %s\nSubject: %s\n\n%s\n' \
      "$MAIL_TO" "$MAIL_FROM" "$subject" "$body" | "$sm" -t \
      || log "WARN: sendmail failed — see journald for the result"
  else
    log "WARN: no sendmail found — cannot email '$subject'"
  fi
}

# Reinstall the package at a git ref as the service user (non-editable venv ⇒
# checkout alone does not change the running code). Used for both the forward
# install and the code-only rollback. Returns nonzero on any step's failure.
reinstall_code() {
  sudo -u "$RUN_USER" git -C "$REPO" -c advice.detachedHead=false checkout --quiet "$1" \
    && sudo -u "$RUN_USER" bash -lc "cd '$REPO' && PATH=\"\$HOME/.local/bin:\$PATH\" uv pip install . >/dev/null 2>&1"
}

# Does the latest release ship DB assets? A one-byte ranged GET of
# opinions.db.zip: 200/206 yes, 404 no (a code-only release), anything else is
# unknown. An unreachable asset used to read as "code-only", which put new code
# on old databases.
release_db_assets() {
  local code
  code="$(curl -sL -r 0-0 -o /dev/null -w '%{http_code}' "$REPO_BASE/opinions.db.zip" 2>/dev/null)" || code=000
  case "$code" in 200|206) echo yes ;; 404) echo no ;; *) echo "unknown (HTTP $code)" ;; esac
}

# Put the previous release's code back after a failed deploy; restart if asked.
restore_code() {  # restart?(1/0) — sets CODE_STATE for the email
  if [ "$deployed" = none ] || ! reinstall_code "$deployed"; then
    CODE_STATE="THE CODE COULD NOT BE ROLLED BACK (was: $deployed) — it is at $tag over the previous databases. Investigate now."
    return 1
  fi
  CODE_STATE="Code rolled back to $deployed."
  [ "$1" = 1 ] || return 0
  systemctl restart "$SERVICE"
  if health_probe; then CODE_STATE="$CODE_STATE Service healthy."
  else CODE_STATE="$CODE_STATE THE SERVICE IS STILL FAILING ITS PROBE — investigate now."; return 1; fi
}

main() {
  # Serialize: a slow run must not overlap the next timer tick.
  exec 9>"$LOCK"
  flock -n 9 || { log "another run holds the lock — exiting"; exit 0; }

  command -v git  >/dev/null || { log "ABORT: git not found"; exit 1; }
  command -v curl >/dev/null || { log "ABORT: curl not found"; exit 1; }

  # Full hostname (e.g. mcp.ndconst.org) for notification messages; falls
  # back to the short name if the box has no FQDN configured.
  local host
  host="$(hostname -f 2>/dev/null || hostname)"

  # Latest release tag from the releases/latest redirect target.
  local latest_url tag deployed
  latest_url="$(curl -fsS -o /dev/null -w '%{url_effective}' -L \
    "https://github.com/$SLUG/releases/latest")" \
    || { log "ABORT: cannot reach GitHub"; exit 1; }
  tag="${latest_url##*/}"
  case "$tag" in
    v[0-9]*) ;;
    *) log "ABORT: unexpected tag '$tag' from '$latest_url'"; exit 1 ;;
  esac

  install -d -m 755 "$STATE_DIR"
  if [ ! -f "$MARKER" ] && [ -f "$OLD_MARKER" ]; then
    sudo -u "$RUN_USER" head -c 40 "$OLD_MARKER" | tr -cd 'v0-9.\n' > "$MARKER"
  fi
  deployed="$(cat "$MARKER" 2>/dev/null || echo none)"
  if [ "$tag" = "$deployed" ]; then
    log "already at $tag — nothing to do"
    exit 0
  fi
  if [ "$tag" = "$(cat "$FAILED" 2>/dev/null || true)" ] && [ "${RETRY:-0}" != 1 ]; then
    log "$tag failed its health probe before; not retrying (RETRY=1 to force)"
    exit 0
  fi
  local assets
  assets="$(release_db_assets)"
  case "$assets" in yes|no) ;; *) log "ABORT: cannot tell whether $tag ships databases: $assets"; exit 1 ;; esac
  log "new release detected: $deployed -> $tag"

  # 1) Pin code to the tag and reinstall (non-editable venv ⇒ reinstall is mandatory).
  sudo -u "$RUN_USER" git -C "$REPO" fetch --tags --prune --quiet origin \
    || { notify "ndlaw deploy FAILED ($tag): git fetch" \
         "git fetch failed on $host deploying $tag. No change made."; exit 1; }
  sudo -u "$RUN_USER" git -C "$REPO" -c advice.detachedHead=false checkout --quiet "$tag" \
    || { notify "ndlaw deploy FAILED ($tag): git checkout" \
         "git checkout $tag failed on $host. No change made."; exit 1; }
  sudo -u "$RUN_USER" bash -lc "cd '$REPO' && PATH=\"\$HOME/.local/bin:\$PATH\" uv pip install . >/dev/null 2>&1" \
    || { notify "ndlaw deploy FAILED ($tag): pip install" \
         "uv pip install . failed on $host deploying $tag. The service was not restarted. $(restore_code 0 >&2 || true; echo "$CODE_STATE")"; exit 1; }

  # 1b) Refresh the static landing page so the per-release stamped counts
  # (scripts/stamp_counts.py, push-db stage 0) reach the live site. Non-fatal.
  if [ -d /var/www/ndlaw.org ] && [ -d "$REPO/deploy/ndlaw-landing" ]; then
    # Read as the service user, so a symlink there cannot publish a root file.
    local f
    for f in "$REPO"/deploy/ndlaw-landing/*; do
      sudo -u "$RUN_USER" cat "$f" > "$STATE_DIR/landing.tmp" \
        && install -m 644 "$STATE_DIR/landing.tmp" "/var/www/ndlaw.org/$(basename "$f")" \
        || log "WARN: landing-page refresh failed for $(basename "$f")"
    done
    rm -f "$STATE_DIR/landing.tmp"
  fi

  # 1c) The root-owned deploy scripts do not update themselves. Say when they differ.
  local s stale=""
  for s in self-update.sh update-db.sh health-probe.sh; do
    sudo -u "$RUN_USER" cat "$REPO/deploy/$s" 2>/dev/null | cmp -s - "$SELF_DIR/$s" || stale="$stale $s"
  done
  [ -z "$stale" ] || stale=" NOTE: $tag changes the root deploy scripts ($stale ). Review them, then run: sudo $REPO/deploy/install-root-scripts.sh"

  # 2) Activate the new code. Two paths, chosen by whether the release ships DBs.
  if [ "$assets" = yes ]; then
    # DB release: update-db.sh verifies sha256, validates, swaps (keeping .bak),
    # restarts the service (loading the new code), health-probes, and
    # auto-rolls-back the DB on probe failure (exit 3; exit 1 = nothing swapped).
    local rc=0
    "$SELF_DIR/update-db.sh" || rc=$?
    if [ "$rc" = 0 ]; then
      echo "$tag" > "$MARKER"; rm -f "$FAILED"
      local n
      n="$(sudo -u "$RUN_USER" sqlite3 "$APP_HOME/opinions.db" 'SELECT COUNT(*) FROM opinions;' 2>/dev/null || echo '?')"
      notify "ndlaw deployed $tag" \
        "Server $host is now on $tag (opinions=$n). Code pinned to the tag and reinstalled; DB swapped and health-probed OK. Prior DB kept at $APP_HOME/opinions.db.bak.$stale"
    elif [ "$rc" = 3 ]; then
      echo "$tag" > "$FAILED"
      restore_code 1 || true
      notify "ndlaw deploy FAILED ($tag): rolled back" \
        "$tag was swapped in on $host and failed; the databases were restored from .bak. $CODE_STATE $tag will not be retried by the timer (RETRY=1 to force). Logs: journalctl -u $SERVICE -n 50."
      exit 1
    else
      # Nothing was swapped or restarted, but the new code is installed: a
      # crash-restart would run it over the old databases.
      restore_code 0 || true
      notify "ndlaw deploy FAILED ($tag): databases not updated" \
        "update-db.sh stopped before swapping anything on $host (download or validation). $CODE_STATE The next run tries $tag again. Logs: journalctl -u ndlaw-update -n 50."
      exit 1
    fi
  else
    # Code-only release (no DB assets): the DBs are unchanged, so just restart
    # the service to load the reinstalled code and health-probe it. On failure,
    # roll the CODE back to the previously-deployed tag (the DBs were untouched).
    log "code-only release (no DB assets) — restart service + health-probe"
    systemctl restart "$SERVICE"
    if health_probe; then
      echo "$tag" > "$MARKER"; rm -f "$FAILED"
      notify "ndlaw deployed $tag (code-only)" \
        "Server $host is now on $tag. Code reinstalled and the service restarted + health-probed OK; databases unchanged (no DB assets in this release).$stale"
    else
      log "health probe FAILED after code-only deploy — rolling code back to $deployed"
      echo "$tag" > "$FAILED"
      restore_code 1 || true
      notify "ndlaw deploy FAILED ($tag): code-only release" \
        "Health probe failed after the code-only deploy of $tag on $host. $CODE_STATE $tag will not be retried by the timer (RETRY=1 to force). Logs: journalctl -u $SERVICE -n 50."
      exit 1
    fi
  fi
}

main "$@"

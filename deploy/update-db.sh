#!/usr/bin/env bash
# Update the deployed databases from the latest GitHub release — multi-corpus,
# idempotent, and self-healing.
#
# Ships opinions.db PLUS the primary-law corpus DBs (constitution / rules /
# statutes / admincode). The server's corpus.attach_corpora() serves whatever
# corpus DBs are present, so the ONLY thing needed to light up a new corpus on
# the live server is to land its file where the installed package looks — which
# this script does by querying ndlaw_mcp.corpus.resolve_corpus_db_path (no
# systemd-unit/env change required, even though self-update.sh does not reinstall
# the unit).
#
# Behavior:
#   * opinions.db is REQUIRED — download / verify-sha256 / quick_check / row-floor;
#     a failure aborts before any swap (and the swap half auto-rolls-back).
#   * each corpus DB is OPTIONAL — if its release asset is absent (404) it is
#     skipped with a warning (so a release that ships only some corpora degrades
#     gracefully, and a corpus missed on one run is picked up on the NEXT run);
#     if present it is fully validated and a failure aborts.
#   * all validated DBs are staged first, then swapped in one service stop/start,
#     each keeping a .bak; a failed end-to-end health probe rolls ALL of them back.
#
#   update-db.sh             # pull latest, validate, swap
#   update-db.sh --dry-run   # download + validate only, no swap
#
# Exit status: 0 swapped and healthy; 1 stopped BEFORE any swap (the running
# service was not touched); 3 swapped, failed, and rolled back to the .bak files.
#
# Runs as root, from the root-owned copy deploy/install-root-scripts.sh makes.
# Every file under the service user's directories is written AS that user: root
# must not follow a path the service account could have replaced with a symlink.
#
# Overridable via env (defaults match deploy/SETUP.md's /srv/ndcourts layout):
#   APP_HOME, DB_PATH, VENV, SERVICE, PORT, MIN_OPINIONS, REPO_BASE, PUBLIC_HOSTS
set -Eeuo pipefail      # -E: the rollback trap below must fire inside as_run_user too
. "$(dirname "$(readlink -f "$0")")/health-probe.sh"

APP_HOME="${APP_HOME:-/srv/ndcourts}"
DB_PATH="${DB_PATH:-$APP_HOME/opinions.db}"
VENV="${VENV:-$APP_HOME/ndlaw-mcp/.venv}"
SERVICE="${SERVICE:-ndlaw-mcp}"
PORT="${PORT:-8000}"
MIN_OPINIONS="${MIN_OPINIONS:-19000}"   # floor; current corpus ~19,792
REPO_BASE="${REPO_BASE:-https://github.com/jet52/ndlaw/releases/latest/download}"
DRY_RUN=0; [ "${1:-}" = "--dry-run" ] && DRY_RUN=1

if [ "$(id -u)" -ne 0 ]; then SUDO=sudo; else SUDO=; fi
say() { echo "[update-db] $*"; }
die() { echo "[update-db] ABORT: $*" >&2; exit 1; }

command -v sqlite3 >/dev/null || die "sqlite3 not found"
[ -x "$VENV/bin/python" ] || die "venv python not found at $VENV/bin/python"

# The systemd service runs as this user (no User= ⇒ root). Corpus DB paths are
# resolved per-user (platformdirs keys off $HOME), so they MUST be resolved as the
# SERVICE user — resolving as root (this script's user) places them under
# /root/.local/share where the service user cannot read them.
RUN_USER="$(systemctl show "$SERVICE" -p User --value 2>/dev/null)"
[ -n "$RUN_USER" ] || RUN_USER=root
RUN_HOME="$(getent passwd "$RUN_USER" | cut -d: -f6)"; [ -n "$RUN_HOME" ] || RUN_HOME=/root
as_run_user() { sudo -u "$RUN_USER" env HOME="$RUN_HOME" "$@"; }

# Resolve where the INSTALLED package expects a corpus DB (env -> bundled -> user
# data), AS THE SERVICE USER so $HOME-based user-data paths match what the running
# service opens.
resolve() { as_run_user "$VENV/bin/python" -c "from ndlaw_mcp import corpus; print(corpus.resolve_corpus_db_path('$1'))" 2>/dev/null; }

# Manifest rows: name|dbfile|count_sql|floor|required|dest
declare -a ROWS=()
ROWS+=("opinions|opinions.db|SELECT COUNT(*) FROM opinions|$MIN_OPINIONS|1|$DB_PATH")
# corpus alias : db filename : provisions floor
for spec in "const:constitution.db:150" "rule:rules.db:500" "ndcc:statutes.db:25000" "admin:admincode.db:12000"; do
  alias="${spec%%:*}"; rest="${spec#*:}"; file="${rest%%:*}"; floor="${rest##*:}"
  dest="$(resolve "$alias")" || dest=""
  [ -n "$dest" ] || { say "WARN: cannot resolve dest for corpus '$alias' — skipping"; continue; }
  ROWS+=("$alias|$file|SELECT COUNT(*) FROM provisions|$floor|0|$dest")
done
# AG opinions is a separate immutable-doc DB (not in corpus.CORPORA); resolve via
# ag_corpus and count ag_opinions rather than provisions.
ag_dest="$(as_run_user "$VENV/bin/python" -c "from ndlaw_mcp.ag_corpus import resolve_ag_db_path; print(resolve_ag_db_path())" 2>/dev/null)" || ag_dest=""
if [ -n "$ag_dest" ]; then
  ROWS+=("ag|ag_opinions.db|SELECT COUNT(*) FROM ag_opinions|6000|0|$ag_dest")
else
  say "WARN: cannot resolve dest for AG opinions DB — skipping"
fi
# JEAC opinions — separate immutable-doc DB (like AG); resolve via jeac_corpus.
jeac_dest="$(as_run_user "$VENV/bin/python" -c "from ndlaw_mcp.jeac_corpus import resolve_jeac_db_path; print(resolve_jeac_db_path())" 2>/dev/null)" || jeac_dest=""
if [ -n "$jeac_dest" ]; then
  ROWS+=("jeac|jeac_opinions.db|SELECT COUNT(*) FROM jeac_opinions|20|0|$jeac_dest")
else
  say "WARN: cannot resolve dest for JEAC opinions DB — skipping"
fi
# Session laws — acts as dated events, its own tables; resolve via sl_corpus.
# Optional: a server whose code predates sl_corpus skips it.
sl_dest="$(as_run_user "$VENV/bin/python" -c "from ndlaw_mcp.sl_corpus import resolve_sl_db_path; print(resolve_sl_db_path())" 2>/dev/null)" || sl_dest=""
if [ -n "$sl_dest" ]; then
  ROWS+=("sl|sessionlaws.db|SELECT COUNT(*) FROM sl_chapters|30000|0|$sl_dest")
else
  say "WARN: cannot resolve dest for session laws DB — skipping"
fi
# Figures — reproduced-figure image DB; resolve via figures_corpus.
fig_dest="$(as_run_user "$VENV/bin/python" -c "from ndlaw_mcp.figures_corpus import resolve_figures_db_path; print(resolve_figures_db_path())" 2>/dev/null)" || fig_dest=""
if [ -n "$fig_dest" ]; then
  ROWS+=("fig|figures.db|SELECT COUNT(*) FROM opinion_figures|20|0|$fig_dest")
else
  say "WARN: cannot resolve dest for figures DB — skipping"
fi
# Tables — reproduced numeric-table DB; resolve via tables_corpus.
tbl_dest="$(as_run_user "$VENV/bin/python" -c "from ndlaw_mcp.tables_corpus import resolve_tables_db_path; print(resolve_tables_db_path())" 2>/dev/null)" || tbl_dest=""
if [ -n "$tbl_dest" ]; then
  ROWS+=("tbl|tables.db|SELECT COUNT(*) FROM opinion_tables|100|0|$tbl_dest")
else
  say "WARN: cannot resolve dest for tables DB — skipping"
fi

# Pattern jury instructions — the Commission's 2026 edition, shipped from v4.5.0; resolve via
# ndji_corpus. Optional: a server whose code predates the release skips it.
ndji_dest="$(as_run_user "$VENV/bin/python" -c "from ndlaw_mcp.ndji_corpus import resolve_ndji_db_path; print(resolve_ndji_db_path())" 2>/dev/null)" || ndji_dest=""
if [ -n "$ndji_dest" ]; then
  ROWS+=("ndji|ndji.db|SELECT COUNT(*) FROM ndji_instructions|700|0|$ndji_dest")
else
  say "WARN: cannot resolve dest for pattern jury instructions DB — skipping"
fi

# On disk, never /tmp: Ubuntu 26.04 mounts /tmp in memory (479 MB on this server),
# and v4.6.0's first deploy failed there with "disk full" while unpacking.
STAGE="$(mktemp -d "${TMPDIR:-/var/tmp}/ndlaw-db.XXXXXX")"
chmod 755 "$STAGE"          # the service user copies out of it
trap 'rm -rf "$STAGE"' EXIT
cd "$STAGE"

# ---- Phase 1: download + validate everything into staging (no swaps yet) ----
declare -a SWAP=()   # "stagefile|dest|name"
for row in "${ROWS[@]}"; do
  IFS='|' read -r name dbfile sql floor required dest <<<"$row"
  zip="$dbfile.zip"; url="$REPO_BASE/$zip"
  say "fetch $name ($zip)"
  # Only a 404 means "not in this release". Anything else is a failed download,
  # and treating it as absence left new code on last week's copy of that corpus.
  rc=0
  code="$(curl -sL --retry 3 -o "$zip" -w '%{http_code}' "$url" 2>/dev/null)" || rc=$?
  if [ "$rc" != 0 ] || [ "$code" != 200 ]; then
    [ "$required" = "1" ] && die "required asset missing: $url (HTTP $code, curl $rc)"
    [ "$rc" = 0 ] && [ "$code" = 404 ] || die "$name: download failed (HTTP $code, curl $rc)"
    rm -f "$zip"
    say "  $name not in release (skip)"; continue
  fi
  curl -fL --retry 3 -o "$zip.sha256" "$REPO_BASE/$zip.sha256" || die "$name: sha download failed"
  sha256sum -c "$zip.sha256" >/dev/null 2>&1 || die "$name: sha256 mismatch — download corrupt/truncated"
  unzip -oq "$zip"
  [ -f "$dbfile" ] || die "$name: zip did not contain $dbfile"
  qc="$(sqlite3 "$dbfile" 'PRAGMA quick_check;' 2>&1 | head -1)"
  [ "$qc" = "ok" ] || die "$name: quick_check failed: $qc"
  n="$(sqlite3 "$dbfile" "$sql" 2>/dev/null || echo 0)"
  [ "$n" -ge "$floor" ] 2>/dev/null || die "$name: row count $n below floor $floor (wrong/empty/truncated DB?)"
  rm -f "$dbfile-wal" "$dbfile-shm"
  say "  $name ok (quick_check ok, rows=$n) -> $dest"
  # Integrity here is quick_check + sha256 + row-floor above. The corpus itself
  # is validated (invariants + audit gates) in the private build before release;
  # `invariants` is deliberately NOT a shipped module, so re-checking it here
  # could only ever no-op.
  [ "$name" = "opinions" ] && rm -f "$STAGE/$dbfile-wal" "$STAGE/$dbfile-shm"
  SWAP+=("$STAGE/$dbfile|$dest|$name")
done
say "validated ${#SWAP[@]} database(s)"

if [ "$DRY_RUN" = "1" ]; then
  say "dry-run: validated — not swapping (staging cleaned on exit)"; exit 0
fi

# ---- Phase 2: stop service, swap all (keeping .bak), clean WAL ----
declare -a DONE=()          # dests whose swap has begun, for the rollback
rollback() {
  say "rolling back ${#DONE[@]} DB(s)"
  $SUDO systemctl stop "$SERVICE" || true
  local d
  for d in ${DONE[@]+"${DONE[@]}"}; do
    as_run_user rm -f "$d-wal" "$d-shm"
    if as_run_user test -f "$d.bak"; then as_run_user mv -f "$d.bak" "$d"
    else as_run_user rm -f "$d"; fi      # this release added it
  done
  $SUDO systemctl start "$SERVICE"
}
# Anything that fails between the stop and the start (a full disk, say) used to
# leave the service down with half the DBs swapped.
trap 'trap - ERR; say "swap FAILED"; rollback; rm -rf "$STAGE"; exit 3' ERR

# A run killed mid-swap leaves a DB only as its .bak: put it back before a new
# .bak is cut from nothing.
for s in "${SWAP[@]}"; do
  IFS='|' read -r src dest name <<<"$s"
  as_run_user mkdir -p "$(dirname "$dest")"
  if ! as_run_user test -f "$dest" && as_run_user test -f "$dest.bak"; then
    say "restoring $dest from .bak (an earlier swap was interrupted)"
    as_run_user mv "$dest.bak" "$dest"
  fi
done

say "stop service, swap"
$SUDO systemctl stop "$SERVICE"
for s in "${SWAP[@]}"; do
  IFS='|' read -r src dest name <<<"$s"
  as_run_user rm -f "$dest-wal" "$dest-shm" "$dest.bak"   # sidecars of the old DB
  DONE+=("$dest")
  if as_run_user test -f "$dest"; then as_run_user mv "$dest" "$dest.bak"; fi
  as_run_user cp "$src" "$dest"
done
$SUDO systemctl start "$SERVICE"

# ---- Phase 3: health probe; roll ALL back on failure ----
say "health probe"
if ! health_probe; then
  say "health probe FAILED"
  trap - ERR
  rollback
  echo "[update-db] rolled back; check: journalctl -u $SERVICE -n 50" >&2
  exit 3
fi
trap - ERR
say "DONE — service healthy on ${#SWAP[@]} updated DB(s). Prior copies kept at <db>.bak"

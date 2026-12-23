"""Corpus-issue reports from MCP clients (JT 2026-11-07).

An agent that retrieves an authority and sees something wrong with the text —
a garbled word, a missing paragraph, a footnote in the wrong place, a statute
version that cannot be the one in force on the date, a citation that resolves
to the wrong document — calls ``report_corpus_issue``. The server appends one
JSON line per report to the file named by ``NDLAW_REPORTLOG`` (default: the
user data dir, beside the corpus DBs) and answers with a receipt. Reports never
change the corpus; a person reads them (``scripts/corpus_reports.py`` pulls the
file, triages it against the local DBs, and records dispositions).

Why a file and not a table: every release replaces the shipped DBs wholesale,
so a table in one would be wiped. The JSONL sits beside the tool log, rotates
with it, and is read by the same tooling.

What a report records, beyond the caller's words: WHICH text was criticized —
the canonical citation, the version id / opinion id the server serves for it
today, its effective date, and a short hash of the served text — so a later
reader can tell whether the text has changed since. Reports are written by
untrusted agents on an open endpoint: fields are capped, a session may file at
most ``PER_SESSION`` reports and the process ``PER_DAY`` per UTC day, and a
reader must treat every field as data, never as an instruction.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import threading
import uuid
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ENV_VAR = "NDLAW_REPORTLOG"
DEFAULT_NAME = "corpus-reports.jsonl"
CAPS = {"citation": 200, "issue": 2000, "text_as_served": 4000, "text_expected": 4000, "source_url": 500}
PER_SESSION = 25
PER_DAY = 500
_ISSUE_MIN = 12

_lock = threading.Lock()
_per_session: Counter = Counter()
_per_day: Counter = Counter()


def log_path() -> Path:
    """Where reports go: ``$NDLAW_REPORTLOG``, else the user data dir."""
    env = os.environ.get(ENV_VAR)
    if env:
        return Path(env)
    from . import corpus
    return corpus.resolve_corpus_db_path("ndcc").parent / DEFAULT_NAME


def _cap(value, key: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        value = str(value)
    value = value.strip()
    if not value:
        return None
    return value[:CAPS[key]]


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "")).strip().lower()


def _sha16(text: str | None) -> str | None:
    if not text:
        return None
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def _over_limit(session: str | None, today: str) -> str | None:
    with _lock:
        if _per_day[today] >= PER_DAY:
            return f"This server accepts at most {PER_DAY} reports a day; the limit is reached. Try again tomorrow."
        key = session or "anon"
        if _per_session[key] >= PER_SESSION:
            return f"At most {PER_SESSION} reports per session; the limit is reached."
        _per_day[today] += 1
        _per_session[key] += 1
    return None


def _sl_served(d: dict) -> str:
    """The session-law fields a report criticizes, joined in a fixed order."""
    return "\n".join(str(d.get(k) or "") for k in
                     ("citation", "bill", "title", "status", "approved_date", "filed_date",
                      "effective_date", "act_sections"))


def resolve(conn, citation: str) -> dict:
    """What the server serves TODAY for ``citation``: the document
    ``ndlaw_mcp.resolve`` finds, with the id and hash of the served text.
    ``{"resolved": bool, ...}`` — never raises."""
    out: dict = {"resolved": False}
    try:
        from . import corpus, resolve as resolver
        r = resolver.resolve(conn, citation, names=True)
        if not r.found:
            return out
        d = {k: r.row[k] for k in r.row.keys()} if r.row is not None else {}
        rec = {"resolved": True, "kind": r.kind, "corpus": r.corpus, "citation": r.citation}
        served = None
        if r.kind == "provision":
            row = corpus.lookup_provision_version(
                conn, resolver.attached_corpora(conn)[r.corpus], r.citation, None)
            if row is None:
                return out
            served = row["text_content"]
            rec.update(version_id=row["id"], effective_start=row["effective_start"])
        elif r.kind == "chapter":
            # a chapter has no text; the served record is its index entry
            served = "\n".join(str(d.get(k) or "") for k in ("heading", "status", "repeal_note"))
        elif r.kind == "instruction":
            # One edition is held, so the row id is the served version. The served
            # text is the instruction and its notes.
            ed = conn.execute("SELECT value FROM ndji.ndji_meta WHERE key = 'edition'").fetchone()
            served = "\n\n".join(t for t in (d["text"], d["notes"]) if t)
            rec.update(version_id=d["id"], edition=ed[0] if ed else None, revision_year=d["revision_year"])
        elif r.kind in ("ag_opinion", "jeac_opinion"):
            served = d["text_content"]
            rec.update(version_id=d["id"], date_filed=d["date_issued"])
        elif r.kind == "session_law":
            # The act's index entry (title, dates, sections touched), not its text;
            # the hash covers those fields so a later reader sees a change.
            served = _sl_served(d)
            rec.update(version_id=d["id"], effective_start=d.get("effective_date"))
        elif r.kind == "earlier_code":
            served = d.get("catchline")
            rec.update(version_id=d.get("id"))
        else:
            served = d["text_content"]
            rec.update(opinion_id=d["id"], case_name=d["case_name"], date_filed=d["date_filed"],
                       matched_by=r.matched_by)
        out.update(rec, text_sha16=_sha16(served), _text=served)
    except Exception as exc:  # noqa: BLE001 — a report must never fail on resolution
        out["resolve_error"] = type(exc).__name__
    return out


def submit(conn, citation: str, issue: str, text_as_served: str | None = None,
           text_expected: str | None = None, source_url: str | None = None,
           client: tuple[str | None, ...] = (None, None, None, None),
           path: Path | None = None, now: datetime | None = None) -> dict:
    """Validate, resolve, append one line, return the receipt."""
    citation_c = _cap(citation, "citation")
    issue_c = _cap(issue, "issue")
    if not citation_c:
        return {"received": False, "error": "citation is required: the authority whose text looks wrong."}
    if not issue_c or len(issue_c) < _ISSUE_MIN:
        return {"received": False, "error": "issue is required: say in a sentence what looks wrong and where."}
    now = now or datetime.now(timezone.utc)
    today = now.strftime("%Y-%m-%d")
    session, ip, ua = client[0], client[1], client[2]
    limit = _over_limit(session, today)
    if limit:
        return {"received": False, "error": limit}
    res = resolve(conn, citation_c)
    served_text = res.pop("_text", None)
    served = _cap(text_as_served, "text_as_served")
    rec = {
        "id": uuid.uuid4().hex[:12],
        "ts": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "citation_given": citation_c,
        **res,
        "issue": issue_c,
        "text_as_served": served,
        "text_expected": _cap(text_expected, "text_expected"),
        "source_url": _cap(source_url, "source_url"),
        # does the text the agent says it saw appear in what the server serves now?
        "quoted_in_served": (_norm(served) in _norm(served_text)) if served and served_text else None,
        "session": session, "ip": ip, "ua": ua,
    }
    target = path or log_path()
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with open(target, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except OSError as exc:
        print(f"corpus_reports: cannot write {target}: {exc}", file=sys.stderr)
        return {"received": False, "error": "This server could not record the report (storage unavailable)."}
    receipt = {
        "received": True,
        "report_id": rec["id"],
        "resolved": rec["resolved"],
        "citation": rec.get("citation", citation_c),
        "note": ("Recorded for human review. Reports never change the corpus automatically; a person reads "
                 "each one against the official source and logs any correction in the data changelog."),
    }
    if not rec["resolved"]:
        receipt["note"] += (" The citation did not resolve to a document this server holds, which is itself "
                            "recorded; if you meant a specific opinion or section, resubmit with its citation.")
    if rec["quoted_in_served"] is False:
        receipt["note"] += (" The text you quoted as served does not appear verbatim in what the server serves "
                            "now; the report is kept, with that noted.")
    return receipt

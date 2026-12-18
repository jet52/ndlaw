"""Citation aliases: a citation that finds an opinion without being one of its citations.

JT rulings 2026-12-06 (alias rows) and 2026-12-15 (a separate table). 77 N.D.
prints the N.W.2d parallel of three opinions one page too high (`42 N.W.2d
217` for an opinion that begins at 216). A reader holding the bound volume
looks up the printed page, so it must resolve; it is not the opinion's
citation, so it must stay out of the formatted citation, the parallel-cite
set, the dedup matcher and the star-page bands.

Hence a table of its own. `citations` and everything that reads it are
untouched; only the LOOKUP paths consult `citation_aliases`, and only after
`citations` has no answer: `server._rows_for_citation` (lookup_opinion,
verify_citation, get_opinion_text, check_draft …), `get_citing_opinions`,
`web._rows_for_cite` (which then redirects to the canonical URL) and the
citing-opinion resolver's index in `cite_extract`. A path that does not
consult it simply fails to resolve the alias.

Every function tolerates a database without the table (an older release
asset): no table, no aliases.
"""
from __future__ import annotations

import sqlite3

DDL = """
CREATE TABLE IF NOT EXISTS citation_aliases (
    id         INTEGER PRIMARY KEY,
    opinion_id INTEGER NOT NULL REFERENCES opinions(id),
    citation   TEXT NOT NULL,          -- the alias, in the canonical citation form
    kind       TEXT NOT NULL,          -- 'printed_parallel': a parallel the official print gives
    basis      TEXT NOT NULL,          -- where it is printed, and what the opinion's cite is
    UNIQUE(opinion_id, citation)
);
CREATE INDEX IF NOT EXISTS idx_citation_aliases_citation ON citation_aliases(citation);
"""


def ensure_table(conn: sqlite3.Connection) -> None:
    conn.executescript(DDL)


def has_table(conn: sqlite3.Connection) -> bool:
    return conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='citation_aliases'").fetchone() is not None


def aliases(conn: sqlite3.Connection, cite: str) -> list[dict]:
    """Alias rows for ``cite``: ``[{opinion_id, citation, kind, basis}]``; empty without the table."""
    if not cite or not has_table(conn):
        return []
    return [{"opinion_id": r[0], "citation": r[1], "kind": r[2], "basis": r[3]} for r in conn.execute(
        "SELECT opinion_id, citation, kind, basis FROM citation_aliases WHERE citation = ?", (cite,))]


def all_aliases(conn: sqlite3.Connection) -> list[tuple[str, int]]:
    """``[(citation, opinion_id)]`` for an index builder; empty without the table."""
    if not has_table(conn):
        return []
    return [(r[0], r[1]) for r in conn.execute("SELECT citation, opinion_id FROM citation_aliases")]


def note_for(conn: sqlite3.Connection, cite: str | None, opinion_id: int) -> dict | None:
    """``{"citation", "kind", "note"}`` when ``cite`` reached ``opinion_id`` as an alias, else None."""
    for a in aliases(conn, cite or ""):
        if a["opinion_id"] == opinion_id:
            return {"citation": a["citation"], "kind": a["kind"], "note": a["basis"]}
    return None

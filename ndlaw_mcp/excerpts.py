"""Search hits with their excerpts, whatever FTS5's snippet() does.

snippet() can fail over a whole result set with "database disk image is
malformed" when the search joins several NEAR groups with OR. The file is
sound: FTS5's integrity-check passes, the same search without snippet() runs,
and so does snippet() on each hit taken by itself. Measured 2026-12-31 on
SQLite 3.54.1: 26 of 1,304 random searches failed over the set, and 0 of 22,025
one-row excerpts. So on that error the hits are fetched without excerpts and
each excerpt is asked for alone. The search is never loosened to get one.
"""
from __future__ import annotations

import sqlite3


def _call(table: str, spec: tuple) -> str:
    column, before, after, ellipsis, tokens = spec
    return f"snippet({table}, {column:d}, '{before}', '{after}', '{ellipsis}', {tokens:d})"


def fetch(conn: sqlite3.Connection, sql: str, params, excerpts: dict[str, tuple], *,
          table: str, source: str | None = None) -> list:
    """Run ``sql`` and return its rows, each with the named excerpts.

    ``sql`` holds ``{excerpts}`` where the excerpt columns go, and its first
    parameter is the MATCH expression. ``excerpts`` maps a column name to
    snippet()'s arguments: (column, before, after, ellipsis, tokens). ``table``
    is the FTS table as ``sql`` names it ("opinions_fts", "f.provisions_fts");
    ``source`` is its FROM item where that differs ("code.provisions_fts f").

    An OperationalError (a search FTS5 rejects) is the caller's to handle.
    """
    columns = ", ".join(f"{_call(table, spec)} AS {name}" for name, spec in excerpts.items())
    try:
        return conn.execute(sql.replace("{excerpts}", columns), params).fetchall()
    except sqlite3.OperationalError:
        raise
    except sqlite3.DatabaseError:
        pass
    alias = table.split(".")[0] + "." if "." in table else f"{table}."
    rows = conn.execute(sql.replace("{excerpts}", f"{alias}rowid AS excerpt_rowid"), params).fetchall()
    one = f"SELECT {columns} FROM {source or table} WHERE {table} MATCH ? AND {alias}rowid = ?"
    out = []
    for row in rows:
        hit = dict(row)
        try:
            got = conn.execute(one, (params[0], hit.pop("excerpt_rowid"))).fetchone()
        except sqlite3.DatabaseError:
            got = None
        # A hit without its excerpt is still a hit.
        out.append(hit | {name: (got[i] if got else None) or "" for i, name in enumerate(excerpts)})
    return out

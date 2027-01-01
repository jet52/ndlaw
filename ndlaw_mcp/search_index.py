"""The search indexes of the court, Attorney General and ethics opinions, built from the text with storage markers left out.

Until 2026-12-29 an index read ``text_content`` as stored, so the number in a page marker was a word:
``the [*636] motion`` did not match "the motion", and ``him[*76]self`` was two words. Each index now reads
a view that leaves out star pages, paragraph markers and footnote sigils, and joins a word a star page
divides. Storage is unchanged.

The view is stock SQL on purpose. The release script, the CLI and every apply script write these tables
through the triggers, so it cannot depend on a Python function; and FTS5 prepares its content query with
virtual tables disallowed, which rules out json_each.
"""
import sqlite3

# Left out: [*N] and [**N] up to 1999, [¶N], [nN]. A larger star number is the court's own text, not a
# page (2023 ND 23 prints account numbers as [*9919] and [*7773]). Each marker leaves a space, except a
# star page with a letter before it and a lower-case letter after it, which divides a word.
# r = what is still unread after a "["; p = the last character before that "[".
_LETTER = "[A-Za-zÀ-ɏ]"
_LOWER = "[a-zß-ɏ]"
_NUM = "{0} <> '' AND {0} NOT GLOB '*[^0-9]*'"
_STAR = "ltrim(substr(seg, 1, c - 1), '*')"
_PARA = "trim(substr(seg, 2, c - 2))"
_NOTE = "substr(seg, 2, c - 2)"
_TEXT = f"""  (WITH RECURSIVE s(k, p, seg, r) AS (
     SELECT 0, '', CASE WHEN instr(t, '[') THEN substr(t, 1, instr(t, '[') - 1) ELSE t END,
            CASE WHEN instr(t, '[') THEN substr(t, instr(t, '[') + 1) END
       FROM (SELECT replace(o.text_content, '*[*', '[*') AS t)
     UNION ALL
     SELECT k + 1, substr(seg, -1), CASE WHEN instr(r, '[') THEN substr(r, 1, instr(r, '[') - 1) ELSE r END,
            CASE WHEN instr(r, '[') THEN substr(r, instr(r, '[') + 1) END
       FROM s WHERE r IS NOT NULL)
   SELECT group_concat(CASE
       WHEN k = 0 THEN seg
       WHEN c BETWEEN 3 AND 7 AND seg GLOB '[*]*' AND c - 1 - length({_STAR}) <= 2 AND {_NUM.format(_STAR)}
            AND CAST({_STAR} AS INTEGER) < 2000
         THEN CASE WHEN p GLOB '{_LETTER}' AND ltrim(substr(seg, c + 1, 2), '*') GLOB '{_LOWER}*'
                   THEN ltrim(substr(seg, c + 1, 1), '*') || substr(seg, c + 2)
                   ELSE ' ' || substr(seg, c + 1) END
       WHEN c BETWEEN 3 AND 7 AND seg GLOB '¶*' AND {_NUM.format(_PARA)} THEN ' ' || substr(seg, c + 1)
       WHEN c BETWEEN 3 AND 5 AND seg GLOB 'n*' AND {_NUM.format(_NOTE)} THEN ' ' || substr(seg, c + 1)
       ELSE '[' || seg END, '')
   FROM (SELECT k, p, seg, instr(substr(seg, 1, 8), ']') AS c FROM s))"""


class Index:
    """The FTS5 table ``<table>_fts`` over ``<table>``: its content view, its triggers, and how to build and check them."""

    def __init__(self, table: str, columns: tuple[str, ...], nullable: tuple[str, ...] = ()):
        self.table, self.fts, self.view = table, f"{table}_fts", f"{table}_fts_content"
        col = {c: f"COALESCE(o.{c}, '')" if c in nullable else f"o.{c}" for c in (*columns, "text_content")}
        text = _TEXT.replace("o.text_content", col["text_content"])
        heads = ", ".join(f"{col[c]} AS {c}" for c in columns)
        names = ", ".join((*columns, "text_content"))
        self.create_view = f"\nCREATE VIEW {self.view} AS\nSELECT o.id AS id, {heads},\n{text} AS text_content\nFROM {table} o"
        self.create_fts = (f"\nCREATE VIRTUAL TABLE {self.fts} USING fts5(\n    " + ",\n    ".join((*columns, "text_content"))
                           + f",\n    content='{self.view}',\n    content_rowid='id',\n    tokenize='porter unicode61'\n)")
        # The index row is removed before the change, while the view still shows the old text, and added after it.
        add = f"INSERT INTO {self.fts}(rowid, {names}) SELECT id, {names} FROM {self.view} WHERE id = new.id;"
        drop = (f"INSERT INTO {self.fts}({self.fts}, rowid, {names}) "
                f"SELECT 'delete', id, {names} FROM {self.view} WHERE id = old.id;")
        of = f"UPDATE OF id, {names} ON {table}"
        self.triggers = {f"{table}_{k}": f"CREATE TRIGGER {table}_{k} {when} BEGIN {body} END" for k, when, body in (
            ("ai", f"AFTER INSERT ON {table}", add), ("bd", f"BEFORE DELETE ON {table}", drop),
            ("bu", f"BEFORE {of}", drop), ("au", f"AFTER {of}", add))}

    def is_current(self, conn: sqlite3.Connection) -> bool:
        """True when the view, the index and the four triggers are exactly the ones defined here."""
        want = {self.view: self.create_view, self.fts: self.create_fts, **self.triggers}
        names = (*want, f"{self.table}_ad")          # _ad: the delete trigger of the older form
        have = conn.execute(f"SELECT name, sql FROM main.sqlite_master WHERE name IN ({','.join('?' * len(names))})", names)
        return {r[0]: r[1].strip() for r in have} == {k: v.strip() for k, v in want.items()}

    def ensure(self, conn: sqlite3.Connection) -> bool:
        """Create or replace the view, index and triggers, and rebuild. No-op (False) when current. The caller commits."""
        if self.is_current(conn):
            return False
        for t in (f"{self.table}_ad", *self.triggers):
            conn.execute(f"DROP TRIGGER IF EXISTS main.{t}")
        conn.execute(f"DROP TABLE IF EXISTS main.{self.fts}")
        conn.execute(f"DROP VIEW IF EXISTS main.{self.view}")
        for sql in (self.create_view, self.create_fts, *self.triggers.values()):
            conn.execute(sql)
        conn.execute(f"INSERT INTO {self.fts}({self.fts}) VALUES('rebuild')")
        return True

    def check(self, conn: sqlite3.Connection) -> str | None:
        """None when the index matches the view, else SQLite's error. Needs a writable handle; writes nothing."""
        try:
            conn.execute(f"INSERT INTO {self.fts}({self.fts}, rank) VALUES('integrity-check', 1)")
        except sqlite3.DatabaseError as e:
            return str(e)
        return None


OPINIONS = Index("opinions", ("case_name",))
AG = Index("ag_opinions", ("opinion_number", "issued_to"), nullable=("issued_to", "text_content"))
JEAC = Index("jeac_opinions", ("opinion_number", "digest"), nullable=("digest", "text_content"))

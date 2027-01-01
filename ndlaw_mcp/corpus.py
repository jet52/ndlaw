"""Versioned primary-law corpora (Constitution, court rules, statutes, admin code).

Opinions are immutable point-in-time events and live in ``opinions.db`` (see
``db.py``). The other ND primary-law sources are *living, amendable* documents:
a provision has a stable identity (e.g. ``N.D.C.C. § 12.1-20-03``) and a chain
of dated *versions*. This module models that valid-time history in a separate
SQLite file per corpus, which the MCP server ``ATTACH``-es onto the opinions
connection so a single session can answer cross-corpus, point-in-time questions
("what did this statute say on the date that opinion applied it").

Design notes:
  * Valid-time only. We track when each version was *in force*
    (``effective_start`` .. ``effective_end``), not transaction time.
  * One file per corpus keeps ``opinions.db`` pristine for its public goal and
    lets each corpus build/release on its own cadence.
  * Provenance/changelog mirror the opinions discipline (every version carries a
    source; corrections are logged) — the foundation for the rules' higher bar.
"""

from __future__ import annotations

import os
import re
import sqlite3
from datetime import date
from pathlib import Path

from platformdirs import user_data_path

# Corpus registry: name -> (db filename, ATTACH schema alias, display label).
# The schema alias is how attached tables are qualified in SQL, e.g.
# ``SELECT * FROM const.provisions``.
CORPORA: dict[str, dict[str, str]] = {
    "const": {"file": "constitution.db", "alias": "const", "label": "ND Constitution"},
    "rule": {"file": "rules.db", "alias": "rules", "label": "ND Court Rules"},
    # ``derived``: a build artifact that READERS prefer when it sits beside the
    # source file (the Stage 2 point-in-time build; option 1, JT 2026-11-08).
    # Writers (ingest, stamps, xrefs) never resolve to it.
    "ndcc": {"file": "statutes.db", "alias": "statutes", "label": "N.D.C.C. (statutes)",
             "derived": "statutes.stage2.db"},
    "admin": {"file": "admincode.db", "alias": "admin", "label": "ND Admin. Code"},
}

# Far-future sentinel for "still in force" so BETWEEN comparisons are total.
OPEN_ENDED = "9999-12-31"


def in_force_now(v: str = "v") -> str:
    """SQL: version alias ``v`` is in force today (half-open window). The test
    for "current" since Stage 2 rulings 23–24 (JT 2026-11-07): a posted FUTURE
    version is the open row (effective_end NULL) of its provision but is not yet
    the law, so `effective_end IS NULL` no longer means in force. Shipped DBs
    carry no future-dated rows, so for them this equals the old test. ``v`` ''
    means the bare column names."""
    p = f"{v}." if v else ""
    return (f"COALESCE({p}effective_start,'0000-01-01') <= date('now') "
            f"AND COALESCE({p}effective_end,'{OPEN_ENDED}') > date('now')")


def row_in_force(row, today: str | None = None) -> bool:
    """Python twin of ``in_force_now`` for a fetched version row."""
    t = today or date.today().isoformat()
    start = _row_get(row, "effective_start") or "0000-01-01"
    end = _row_get(row, "effective_end") or OPEN_ENDED
    return start <= t < end

# Provision → provision cross-reference edges, extracted from version text by
# ``xref_extract`` (jetcite). Edges live in the SOURCE provision's DB and are
# keyed by version (point-in-time) with canonical-citation targets (re-ingest
# safe, resolved across corpora via the cross-link contract). Fully derived —
# rebuildable at any time from text.
XREF_SCHEMA = """
    CREATE TABLE IF NOT EXISTS provision_xrefs (
        id INTEGER PRIMARY KEY,
        provision_id INTEGER NOT NULL REFERENCES provisions(id),
        version_id INTEGER NOT NULL REFERENCES provision_versions(id),
        to_corpus TEXT NOT NULL,      -- 'ndcc' | 'admin' | 'const' | 'rule'
        to_citation TEXT NOT NULL,    -- canonical (jetcite normalized) cite
        to_cite_key TEXT NOT NULL,    -- corpus.cite_key(to_citation)
        raw_text TEXT NOT NULL,       -- the reference as printed
        role TEXT NOT NULL DEFAULT 'body',  -- body | authority | implemented
        UNIQUE(version_id, to_citation, role)
    );
    CREATE INDEX IF NOT EXISTS idx_xrefs_version
        ON provision_xrefs(version_id);
    CREATE INDEX IF NOT EXISTS idx_xrefs_provision
        ON provision_xrefs(provision_id);
    CREATE INDEX IF NOT EXISTS idx_xrefs_target
        ON provision_xrefs(to_corpus, to_cite_key);
"""


# Where in the citing provision a cross-reference stands (JT 2026-11-30).
# An N.D.A.C. section closes with two notes the agency writes itself:
# "General Authority" (the statute it says lets it make rules) and "Law
# Implemented" (the statute the rule carries out). Those are different
# relations from a mention in the rule's text, and the question "which rules
# implement chapter 38-22" is answerable only if the edge says which it is.
# One target may be cited in more than one place, so the role is part of the
# key: a rule citing § 28-32-02 in its text and as its general authority
# holds two rows.
XREF_ROLES = ("body", "authority", "implemented")


def xrefs_have_role(conn: sqlite3.Connection, alias: str = "") -> bool:
    """True when ``alias``'s provision_xrefs carries the ``role`` column. A
    corpus DB built before 2026-11-30 does not, and every reader must still
    serve it: its edges are all of unknown place, read as 'body'."""
    q = f"{alias}." if alias and alias != "main" else ""
    try:
        return any(r[1] == "role" for r in
                   conn.execute(f"PRAGMA {q}table_info(provision_xrefs)"))
    except sqlite3.OperationalError:
        return False


# ---------------------------------------------------------------------------
# chapters — the unit between a title and a section, in the two numbered codes
# ---------------------------------------------------------------------------

# The N.D.C.C. and the N.D.A.C. are cited by chapter as often as by section
# (5,022 opinion edges and 2,914 provision cross-references name an N.D.C.C.
# chapter), but a chapter is not a provision: it has a number, a catchline and
# a repeal status, and no text of its own. It gets its own table rather than a
# ``provisions`` row so chapter numbers stay out of the section counts and out
# of the short-key uniqueness invariant.
#
# Populated for BOTH corpora, including chapters that repealed entirely: those
# are absent from ``provisions`` (a wholly repealed chapter contributes no
# sections) but present in the sources, and 228 of them are cited by name in
# the opinions. See scripts/build_chapters.py.
CHAPTER_SCHEMA = """
    CREATE TABLE IF NOT EXISTS chapters (
        id INTEGER PRIMARY KEY,
        corpus TEXT NOT NULL,         -- 'ndcc' | 'admin'
        citation TEXT NOT NULL,       -- canonical, e.g. 'N.D.C.C. ch. 28-32'
        cite_key TEXT NOT NULL,       -- corpus.cite_key(citation)
        chapter_num TEXT NOT NULL,    -- as the code prints it, '28-32' / '1-01'
        chapter_key TEXT NOT NULL,    -- corpus.chapter_key(chapter_num), '28-32'
        title_num TEXT,               -- '28'
        title_name TEXT,
        parent_num TEXT,              -- N.D.A.C. article ('75-02'); NULL for NDCC
        parent_name TEXT,
        heading TEXT,                 -- the chapter's catchline
        status TEXT NOT NULL DEFAULT 'active',   -- active | repealed
        repeal_note TEXT,             -- '[Repealed by S.L. 2021, ch. 245, § 45]'
        source_url TEXT,
        seq INTEGER NOT NULL,         -- code order, for prev/next browse
        UNIQUE(corpus, chapter_key)
    );
    CREATE INDEX IF NOT EXISTS idx_chapters_key
        ON chapters(corpus, chapter_key);
    CREATE INDEX IF NOT EXISTS idx_chapters_seq ON chapters(corpus, seq);
"""

# ---------------------------------------------------------------------------
# current_since — when each current N.D.C.C. section's text took effect
# ---------------------------------------------------------------------------

# statutes.db holds one version of each section, dated by the export
# (2025-07-01), not by the session law that produced its words. This table
# says which act did and when its text took effect (PLAN-session-laws § 4a,
# Stage 1), so a reader knows whether an older opinion construed the same
# words. Derived: loaded from data/ndcc_current_since.tsv by
# scripts/build_current_since.py, which marks a row stale when the section's
# current text no longer matches the text the stamp describes. Wording and the
# citator relation live in ndlaw_mcp/current_since.py.
CURRENT_SINCE_SCHEMA = """
    CREATE TABLE IF NOT EXISTS current_since (
        id INTEGER PRIMARY KEY,
        provision_id INTEGER NOT NULL REFERENCES provisions(id),
        citation TEXT NOT NULL,       -- 'N.D.C.C. § 12.1-32-09'
        kind TEXT NOT NULL,           -- act | unchanged | reviser | directive | uncaptured
        acts TEXT,                    -- 'S.L. 2025, ch. 124' ('; ' between several)
        effective TEXT,               -- ISO date the current text took (or takes) effect; NULL = none found / contingent
        basis TEXT,                   -- how the date was found: council, council-note, default-aug1, contingent, ...
        rule TEXT,                    -- an applicability / retroactivity / contingency clause, in the source's words
        window_lo TEXT,               -- YYYYMMDD capture before the last change (kind act / reviser)
        window_hi TEXT,               -- YYYYMMDD capture after it
        unchanged_since TEXT,         -- YYYYMMDD first capture holding today's text (kind unchanged)
        record_floor TEXT,            -- YYYYMMDD earliest capture of the section's chapter
        flags TEXT,
        text_sha256 TEXT NOT NULL,    -- the current text the stamp describes
        stale INTEGER NOT NULL DEFAULT 0,   -- 1: the section's text has changed since; do not show
        UNIQUE(provision_id)
    );
"""

# corpus name -> (section citation prefix, chapter citation prefix, the number
# of hyphen-separated components in a CHAPTER number). Section numbers carry
# exactly one component more, which is what makes a bare number in a URL
# unambiguous: every N.D.C.C. section is 3 components and every chapter 2;
# every N.D.A.C. section is 4 and every chapter 3 (verified corpus-wide,
# 29,107 and 14,030 provisions, 2026-09-10).
NUMBERED_CODES: dict[str, tuple[str, str, int]] = {
    "ndcc": ("N.D.C.C. \u00a7 ", "N.D.C.C. ch. ", 2),
    "admin": ("N.D.A.C. \u00a7 ", "N.D.A.C. ch. ", 3),
}


def chapter_key(number: str) -> str:
    """Zero-insensitive match key for a chapter or section number.

    The sources are not consistent about leading zeros: the code prints
    ``1-01`` but opinions cite ``ch. 09-03``, and three N.D.C.C. sections
    carry a zero-padded TITLE in their own citation (``\u00a7 01-03-19``,
    ``05-02-10.1``, ``06-09-46.1`` \u2014 an upstream century_code.json defect;
    each contradicts its own ``hierarchy``, which says title 1, 5, 6).
    Stripping leading zeros from every component collapses exactly those
    variants and nothing else: on the authoritative 2,517-chapter export the
    key is collision-free, and in the DBs the only collapses are those three
    defects, which is the point.
    """
    return "-".join(p.lstrip("0") or "0" for p in number.split("-"))


def chapter_natkey(number: str) -> list:
    """Sort key putting chapter/section numbers in code order (``12.1-20``
    after ``12-20``, ``28-32`` before ``28-32.1``)."""
    out: list = []
    for part in number.split("-"):
        for bit in re.split(r"(\d+)", part):
            out.append(int(bit) if bit.isdigit() else bit)
    return out


def chapter_citation(corpus_name: str, number: str) -> str:
    """('ndcc', '28-32') -> 'N.D.C.C. ch. 28-32'."""
    return NUMBERED_CODES[corpus_name][1] + number


def split_chapter_citation(citation: str) -> tuple[str, str] | None:
    """'N.D.C.C. ch. 28-32' -> ('ndcc', '28-32'), or None when the citation
    does not name a chapter of a numbered code."""
    for name, (_sec, chap, arity) in NUMBERED_CODES.items():
        if citation.startswith(chap):
            num = citation[len(chap):].strip()
            if num and num.count("-") + 1 == arity:
                return name, num
    return None


def chapter_of_section(corpus_name: str, section_num: str) -> str | None:
    """The chapter a section belongs to: its number minus the last component
    ('12.1-20-03' -> '12.1-20'). None when the arity is wrong."""
    arity = NUMBERED_CODES[corpus_name][2]
    parts = section_num.split("-")
    if len(parts) != arity + 1:
        return None
    return "-".join(parts[:arity])


def number_variants(number: str) -> list[str]:
    """Every leading-zero spelling of a chapter/section number that the corpus
    might actually store, canonical form first.

    Needed because three N.D.C.C. sections carry a zero-padded title in their
    own citation while their chapter does not (``\u00a7 01-03-19`` in chapter
    ``1-03``). Only all-digit components can be padded, and only to two digits,
    which is the one padding width the sources use \u2014 so this stays a
    handful of spellings, not a combinatorial fan-out.
    """
    parts = number.split("-")
    out = [""]
    for part in parts:
        forms = [part]
        if part.isdigit():
            for alt in (part.lstrip("0") or "0", part.zfill(2)):
                if alt not in forms:
                    forms.append(alt)
        out = [(acc + "-" if acc else "") + f for acc in out for f in forms]
    seen: list[str] = []
    for cand in out:
        if cand not in seen:
            seen.append(cand)
    return seen


def section_number_ranges(corpus_name: str,
                          chapter_num: str) -> list[tuple[str, str]]:
    """Half-open ``cite_key`` bounds covering every section of a chapter, one
    range per spelling, so membership is an index range scan rather than a
    LIKE over the whole corpus. ``'.'`` (0x2E) is the first character above
    ``'-'`` (0x2D) and no section number contains a character between them, so
    ``[prefix + '-', prefix + '.')`` is exactly that chapter's sections."""
    out = []
    for num in number_variants(chapter_num):
        prefix = cite_key(NUMBERED_CODES[corpus_name][0] + num)
        out.append((prefix + "-", prefix + "."))
    return out


def resolve_corpus_db_path(corpus: str, *, serve: bool = False) -> Path:
    """Locate a corpus DB file independent of working directory or install layout.

    Resolution order mirrors ``db.resolve_db_path``:
      1. ``NDLAW_<CORPUS>_DB`` env var (e.g. ``NDLAW_NDCC_DB``), or the
         deprecated ``NDCOURTS_<CORPUS>_DB`` spelling — either selects a
         different file for one corpus. Wins for readers and writers alike.
      2. ``serve=True`` only: the corpus's ``derived`` build artifact (the
         Stage 2 point-in-time ``statutes.stage2.db``) when it exists beside
         the source file — in the source tree or the per-user data directory.
         The derived file is what ships (as ``statutes.db``, v4.0.0), so a
         dev server that prefers it serves what the public gets; a deployed
         install has no derived file beside its asset and nothing changes.
         Writers resolve with the default ``serve=False`` and never touch it
         (option 1, JT 2026-11-08; the single-file layout is the later step).
      3. The file bundled alongside the source tree / release tarball.
      4. The per-user data directory.
    """
    if corpus not in CORPORA:
        raise ValueError(f"unknown corpus {corpus!r}; expected one of {list(CORPORA)}")
    env = (os.environ.get(f"NDLAW_{corpus.upper()}_DB")
           or os.environ.get(f"NDCOURTS_{corpus.upper()}_DB"))
    if env:
        return Path(env).expanduser()
    filename = CORPORA[corpus]["file"]
    bundled = Path(__file__).resolve().parent.parent / filename
    source = bundled if bundled.exists() else user_data_path("ndcourts-mcp", appauthor=False) / filename
    if serve:
        derived_name = CORPORA[corpus].get("derived")
        if derived_name:
            derived = source.parent / derived_name
            if derived.exists():
                return derived
    return source


def served_corpus_files() -> dict[str, dict[str, object]]:
    """What a READER opens for each corpus: ``{name: {path, exists, derived}}``.
    ``derived`` is True when the path is the corpus's build artifact rather
    than its source file (so a log line or ``get_database_stats`` can say which
    N.D.C.C. file answered — the 2026-11-08 confusion this exists to prevent)."""
    out: dict[str, dict[str, object]] = {}
    for name, meta in CORPORA.items():
        p = resolve_corpus_db_path(name, serve=True)
        out[name] = {"path": p, "exists": p.exists(),
                     "derived": bool(meta.get("derived")) and p.name == meta.get("derived")}
    return out


def cite_key(citation: str) -> str:
    """Normalize a citation to a stable lookup key.

    Collapses whitespace, lowercases, and drops punctuation that varies by
    source (periods, section signs, non-breaking spaces) while keeping the
    alphanumerics and hyphens that carry meaning in ND numbering
    (``12.1-20-03``, ``art. I § 8``). Conservative on purpose: two citations
    map to the same key only if they differ solely in cosmetic punctuation.
    """
    s = citation.lower().replace("§", " ")
    # Normalize the spelled-out "article(s)" to the stored "art." abbreviation so
    # "N.D. Const. article I" keys the same as the canonical "art. I". No stored
    # citation uses the full word, so this only ever maps query input onto the
    # existing key, never shifts a stored key.
    s = re.sub(r"\barticles?\b", "art", s)
    # Drop abbreviation dots ("n.d." -> "nd", "art." -> "art") but keep decimal
    # dots inside ND numbering ("12.1-20-03"): only remove a dot that follows a
    # letter, never one between digits.
    s = re.sub(r"(?<=[a-z])\.", "", s)
    # Drop section/subsection filler words so "art VI sec 8" == "art. VI, § 8".
    s = re.sub(r"\b(?:sec|section|subsec|subsection|subdiv|subdivision)\b", " ", s)
    # Keep alphanumerics, hyphens, and (decimal) dots; everything else -> space.
    s = re.sub(r"[^a-z0-9.\- ]+", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def short_key(citation: str) -> str:
    """``cite_key`` with its spaces removed — the compact single-token form
    of a citation, used by the short URLs (``/ndrappp4``).

    Whitespace is the only thing separating the two forms, so this is also
    what ``resolve_cite_key``'s second tier compares. Verified 2026-07-31
    across all 44,104 provisions in the four corpora: short keys are unique
    within each corpus AND across all four, and none collides with the
    opinion neutral-cite token pattern (``\\d{4}nd\\d+``).
    """
    return cite_key(citation).replace(" ", "")


# ---------------------------------------------------------------------------
# court-rule sets
# ---------------------------------------------------------------------------

# Every canonical citation prefix in the rules corpus. Verified to partition
# rules.db exactly (661/661 provisions, 2026-07-31); ``ingest_rules`` maps its
# mirror directories onto these and a test asserts the two stay in step.
RULE_SET_PREFIXES: tuple[str, ...] = (
    "N.D.R.App.P.",
    "N.D.R.Civ.P.",
    "N.D.R.Crim.P.",
    "N.D.R.Ev.",
    "N.D.R.Juv.P.",
    "N.D.R.Ct.",
    "N.D.R. Prof. Conduct",
    "N.D. Code Jud. Conduct",
    "N.D.R. Lawyer Discipl.",
    "Admission to Practice R.",
    "N.D.R. Continuing Legal Educ.",
    "N.D. Stds. Imposing Lawyer Sanctions",
    "N.D. Sup. Ct. Admin. R.",
    "N.D. Sup. Ct. Admin. Order",
    "R. Jud. Conduct Comm.",
    "N.D.R. Proc. R.",
    "N.D.R. Local Ct. Pr.",
    "N.D. Local Ct. R.",
    "Ltd. Practice of Law by Law Students R.",
)

# Connectives kept lowercase inside a word-numbered rule designator.
_NUM_CONNECTIVES = {"to", "of", "by", "for", "and", "in", "the"}


def case_rule_num(num: str) -> str:
    """Designator-case a word-numbered rule identifier the mirror spells
    lowercase: 'appendix a' -> 'Appendix A', 'appendix a to rule 8.9' ->
    'Appendix A to Rule 8.9', 'canon 1' -> 'Canon 1'. Numeric tokens and
    already-cased tokens pass through; cite_key is case-insensitive, so the
    cased citation resolves identically."""
    out = []
    for i, w in enumerate(num.split()):
        if any(c.isdigit() for c in w) or not w.islower():
            out.append(w)
        elif i > 0 and w in _NUM_CONNECTIVES:
            out.append(w)
        else:
            out.append(w[0].upper() + w[1:])
    return " ".join(out)


# Full display names for the rule-set index pages, keyed by citation prefix.
RULE_SET_NAMES: dict[str, str] = {
    "N.D.R.App.P.": "North Dakota Rules of Appellate Procedure",
    "N.D.R.Civ.P.": "North Dakota Rules of Civil Procedure",
    "N.D.R.Crim.P.": "North Dakota Rules of Criminal Procedure",
    "N.D.R.Ev.": "North Dakota Rules of Evidence",
    "N.D.R.Juv.P.": "North Dakota Rules of Juvenile Procedure",
    "N.D.R.Ct.": "North Dakota Rules of Court",
    "N.D.R. Prof. Conduct": "North Dakota Rules of Professional Conduct",
    "N.D. Code Jud. Conduct": "North Dakota Code of Judicial Conduct",
    "N.D.R. Lawyer Discipl.": "North Dakota Rules for Lawyer Discipline",
    "Admission to Practice R.": "Admission to Practice Rules",
    "N.D.R. Continuing Legal Educ.":
        "North Dakota Rules for Continuing Legal Education",
    "N.D. Stds. Imposing Lawyer Sanctions":
        "North Dakota Standards for Imposing Lawyer Sanctions",
    "N.D. Sup. Ct. Admin. R.":
        "North Dakota Supreme Court Administrative Rules",
    "N.D. Sup. Ct. Admin. Order":
        "North Dakota Supreme Court Administrative Orders",
    "R. Jud. Conduct Comm.": "Rules of the Judicial Conduct Commission",
    "N.D.R. Proc. R.": "Rules on Procedural Rules, Administrative Rules "
                       "and Administrative Orders",
    "N.D.R. Local Ct. Pr.": "Rules on Local Court Procedural Rules "
                            "and Administrative Rules",
    "N.D. Local Ct. R.": "Local Court Procedural and Administrative Rules",
    "Ltd. Practice of Law by Law Students R.":
        "Limited Practice of Law by Law Students",
}

# URL slugs that are not the mechanical ``short_key`` of their prefix: the six
# friendly slugs v3.0.x served (kept so published links keep working) and the
# two mirror directory names that diverge from the citation they produce.
# Every one 301s to the canonical slug.
RULE_SET_SLUG_ALIASES: dict[str, str] = {
    "civ": "ndrcivp",
    "crim": "ndrcrimp",
    "app": "ndrappp",
    "ev": "ndrev",
    "ct": "ndrct",
    "juv": "ndrjuvp",
    "ndrcontinuinglegaled": "ndrcontinuinglegaleduc",
    "rltdpracticeoflawbylawstudents": "ltdpracticeoflawbylawstudentsr",
}

# Rule-set spellings the citation graph carries that the corpus does not.
# jetcite normalizes what the court PRINTED, so these are real variants in the
# opinions, not extraction errors — mapped at serve time rather than rewritten
# in ``text_citations`` (the extracted form stays as extracted).
RULE_PREFIX_ALIASES: dict[str, str] = {
    "N.D. Admission to Practice R.": "Admission to Practice R.",
    "N.D.R. Continuing Legal Ed.": "N.D.R. Continuing Legal Educ.",
    "N.D.R. Jud. Conduct Commission": "R. Jud. Conduct Comm.",
}


def rule_set_slug(prefix: str) -> str:
    """Canonical URL slug for a rule-set prefix ('N.D.R.App.P.' ->
    'ndrappp'). Mechanically derived, so ``/rule/<slug>/<num>`` and the short
    ``/<slug><num>`` are the same two facts in the same spelling."""
    return short_key(prefix)


def rule_sets() -> dict[str, str]:
    """slug -> canonical prefix, for every rule set in the corpus."""
    return {rule_set_slug(p): p for p in RULE_SET_PREFIXES}


# Mirror directory (the ndcourts.gov URL slug the rules-scraper files each
# set under) -> canonical citation prefix. The VALUES are RULE_SET_PREFIXES;
# a test asserts the two stay identical. Lived in ``ingest_rules`` until
# 2026-11-02; moved here so the serve-time ``rule_notes`` module can map a
# sidecar path to its provision without importing the ingest module (the
# publish gate's import closure).
RULE_SET_DIRS: dict[str, str] = {
    "ndrappp": "N.D.R.App.P.",
    "ndrcivp": "N.D.R.Civ.P.",
    "ndrcrimp": "N.D.R.Crim.P.",
    "ndrev": "N.D.R.Ev.",
    "ndrjuvp": "N.D.R.Juv.P.",
    "ndrct": "N.D.R.Ct.",
    "ndrprofconduct": "N.D.R. Prof. Conduct",
    "ndcodejudconduct": "N.D. Code Jud. Conduct",
    "ndrlawyerdiscipl": "N.D.R. Lawyer Discipl.",
    "admissiontopracticer": "Admission to Practice R.",
    "ndrcontinuinglegaled": "N.D.R. Continuing Legal Educ.",
    "ndstdsimposinglawyersanctions": "N.D. Stds. Imposing Lawyer Sanctions",
    "ndsupctadminr": "N.D. Sup. Ct. Admin. R.",
    "ndsupctadminorder": "N.D. Sup. Ct. Admin. Order",
    "rjudconductcomm": "R. Jud. Conduct Comm.",
    "ndrprocr": "N.D.R. Proc. R.",
    "ndrlocalctpr": "N.D.R. Local Ct. Pr.",
    "local": "N.D. Local Ct. R.",
    "rltdpracticeoflawbylawstudents": "Ltd. Practice of Law by Law Students R.",
}


# The eight judicial districts whose local rules the court publishes at
# /legal-resources/rules/local/<district>/<n>, longest name first. "Local
# Rule 1" exists in seven of them, so the district is part of the citation:
# 'N.D. Local Ct. R. East Central 1'. The court has no form of its own (18
# opinions since 1985 say "Local Rule 3" or name the district in words).
LOCAL_RULE_DISTRICTS: tuple[str, ...] = (
    "northeast-central", "east-central", "north-central", "south-central",
    "northeast", "northwest", "southeast", "southwest",
)


def rule_number_from_filename(filename: str) -> str:
    """'rule-56.md' -> '56', 'rule-1.0.md' -> '1.0', 'rule-Table-B.md' -> 'Table B',
    'rule-1-0.md' -> '1.0', 'rule-east-central-1.md' -> 'East Central 1',
    'rule-9-jury-selection-plan.md' -> '9 Jury Selection Plan'.

    The last form is the Standards for Imposing Lawyer Sanctions, whose mirror
    files spell the decimal point as a hyphen ('rule-1-0.md' for standard 1.0).
    Without the digit-hyphen-digit case they ingested as 'Sanctions 1 0' — a
    citation no opinion could ever match, orphaning all 268 graph cites to that
    set. Safe because no ND rule number contains a hyphen: of 631 mirror files
    only the 9 sanctions ones are digit-hyphen-digit (checked 2026-07-31), and
    word-numbered files ('rule-appendix-a-to-rule-8.6.md') never match.
    """
    stem = filename[len("rule-"):-len(".md")]
    if re.fullmatch(r"[0-9.]+", stem):
        return stem
    # District local rules (JT 2026-12-15): 'rule-east-central-1.md' ->
    # 'East Central 1', 'rule-southeast-91-1.md' -> 'Southeast 91-1'. The
    # district is spelled out and the number kept as the court writes it:
    # two of them carry a hyphen (91-1, 1998-1) that the digit-hyphen-digit
    # rule below would turn into a decimal point. Longest district first,
    # so 'northeast-central' is not read as 'northeast' + 'central-1'.
    for district in LOCAL_RULE_DISTRICTS:
        if stem.startswith(district + "-"):
            return f"{district.replace('-', ' ').title()} {stem[len(district) + 1:]}"
    if re.fullmatch(r"\d+-\d+", stem):
        return stem.replace("-", ".")
    # word-numbered instruments carry the designator cased ('Appendix A',
    # not the mirror filename's 'appendix a') — the court's own citation
    # form ("N.D.R.Ct. Appendix G", so cited in the opinions); cite_key is
    # case-insensitive, so existing provisions match either way
    return case_rule_num(stem.replace("-", " "))


def split_rule_citation(citation: str) -> tuple[str, str] | None:
    """'N.D.R.App.P. 4' -> ('ndrappp', '4'), or None if no rule set matches.
    Longest prefix wins ('N.D. Sup. Ct. Admin. Order' before '... Admin. R.'
    can never mis-split, but 'N.D.R.Ct.' vs 'N.D.R.Ct. appendix' would)."""
    for prefix in sorted(RULE_SET_PREFIXES, key=len, reverse=True):
        if citation.startswith(prefix + " "):
            return rule_set_slug(prefix), citation[len(prefix) + 1:]
    return None


# ---------------------------------------------------------------------------
# Code of Judicial Conduct — rules live INSIDE their Canon's provision
# ---------------------------------------------------------------------------

# The corpus stores the Code at Canon granularity ('N.D. Code Jud. Conduct
# Canon 2'); each Canon's text carries its rules as '## RULE 2.11 …' heading
# lines, each followed by the rule's '## COMMENT'. Opinions cite the RULE
# ('N.D. Code Jud. Conduct 2.11', jetcite's normalized form — 20 such edges,
# none to a Canon), so a rule citation resolves to its Canon's page at the
# rule's anchor, and lookup_authority serves the rule's own block.
JUD_CONDUCT_PREFIX = "N.D. Code Jud. Conduct"
_JUD_RULE_NUM = re.compile(r"^(?:Rule\s+)?(\d+)\.(\d+)$", re.I)
_JUD_RULE_HEADING = re.compile(r"^##\s+RULE\s+(\d+\.\d+)\b", re.I)
_JUD_HEADING = re.compile(r"^##\s+")


def jud_conduct_rule(citation: str) -> tuple[str, str] | None:
    """'N.D. Code Jud. Conduct 2.11' -> ('N.D. Code Jud. Conduct Canon 2',
    '2.11'); None for a Canon, the Preamble, or any other rule set."""
    c = canonical_cite(citation).strip()
    if not c.startswith(JUD_CONDUCT_PREFIX + " "):
        return None
    m = _JUD_RULE_NUM.match(c[len(JUD_CONDUCT_PREFIX) + 1:].strip())
    if not m:
        return None
    return f"{JUD_CONDUCT_PREFIX} Canon {m.group(1)}", f"{m.group(1)}.{m.group(2)}"


def jud_conduct_anchor(rule_num: str) -> str:
    """The page anchor of a rule inside its Canon: 'rule-2.11'."""
    return f"rule-{rule_num}"


def jud_conduct_rule_slice(text: str, rule_num: str) -> str | None:
    """The rule's own block of its Canon's text — its heading line, text and
    COMMENT, up to the next rule heading — or None when the Canon's text has
    no such heading (a rule number the Code does not use)."""
    lines = text.split("\n")
    start = next((i for i, ln in enumerate(lines)
                  if (m := _JUD_RULE_HEADING.match(ln)) and m.group(1) == rule_num), None)
    if start is None:
        return None
    end = next((i for i in range(start + 1, len(lines))
                if _JUD_RULE_HEADING.match(lines[i])), len(lines))
    return "\n".join(lines[start:end]).strip()


def lookup_chapter(conn: sqlite3.Connection, corpus_alias: str,
                   corpus_name: str, number: str) -> sqlite3.Row | None:
    """The ``chapters`` row a number names, however it is spelled, or None.
    Returns None (rather than raising) on a corpus DB built before the table
    existed, so a stale asset degrades to "no chapter pages" not "no server"."""
    q = f"{corpus_alias}." if corpus_alias and corpus_alias != "main" else ""
    try:
        return conn.execute(
            f"SELECT * FROM {q}chapters WHERE corpus=? AND chapter_key=?",
            (corpus_name, chapter_key(number))).fetchone()
    except sqlite3.OperationalError:
        return None


def chapter_sections(conn: sqlite3.Connection, corpus_alias: str,
                     corpus_name: str, chapter_num: str) -> list[sqlite3.Row]:
    """Every section of a chapter, in code order."""
    q = f"{corpus_alias}." if corpus_alias and corpus_alias != "main" else ""
    rows: dict[str, sqlite3.Row] = {}
    for lo, hi in section_number_ranges(corpus_name, chapter_num):
        for r in conn.execute(
                f"""SELECT citation, heading, status FROM {q}provisions
                    WHERE corpus=? AND cite_key >= ? AND cite_key < ?""",
                (corpus_name, lo, hi)):
            rows[r["citation"]] = r
    prefix = NUMBERED_CODES[corpus_name][0]
    return sorted(rows.values(),
                  key=lambda r: chapter_natkey(r["citation"][len(prefix):]))


def cite_variants(citation: str) -> list[str]:
    """The canonical citation plus every alternate spelling the citation
    graph may carry for it. Queries against ``text_citations.normalized``
    should match on all of them or they undercount (7 opinions cite
    'N.D. Admission to Practice R. 3'; the corpus stores no such string)."""
    out = [citation]
    for foreign, canon in RULE_PREFIX_ALIASES.items():
        if citation.startswith(canon + " "):
            out.append(foreign + citation[len(canon):])
    return out


def canonical_cite(citation: str) -> str:
    """Map an alternate rule-set spelling onto the corpus's canonical one;
    returns ``citation`` unchanged when it is already canonical."""
    for foreign, canon in RULE_PREFIX_ALIASES.items():
        if citation.startswith(foreign + " "):
            return canon + citation[len(foreign):]
    return citation


def cite_key_variants(key: str) -> list[str]:
    """A cite key plus its leading-zero spellings, canonical first.

    Only the trailing NUMBER is varied, and only when it is a hyphen-numeric
    designation — so rule and constitutional keys ('ndrcivp 56', 'nd const art
    i 8') come back unchanged.
    """
    head, _, tail = key.rpartition(" ")
    if not head or not re.fullmatch(r"[0-9][0-9.]*(?:-[0-9][0-9.]*)+", tail):
        return [key]
    return [f"{head} {v}" for v in number_variants(tail)]


def resolve_cite_key(
    conn: sqlite3.Connection, corpus_alias: str, citation: str
) -> str | None:
    """Return the *stored* ``cite_key`` for ``citation``, or None if no provision
    matches.

    Two-tier so the common path stays index-backed: first an exact
    ``cite_key = ?`` equality (an index hit — covers Constitution, N.D.C.C.,
    admin code, and the compact-dotted rule sets), then a whitespace-insensitive
    fallback for citations whose *stored* form spaces its abbreviations
    differently from the query (e.g. stored "N.D. Sup. Ct. Admin. R. 22" vs a
    compact "N.D.Sup.Ct.Admin.R. 22"). ``cite_key`` itself is whitespace-
    *sensitive*, so the fallback compares both sides with spaces removed; a
    corpus-wide check confirmed this collapses no two distinct provisions
    together. Returning the canonical stored key lets callers re-query by
    indexed equality.
    """
    q = f"{corpus_alias}." if corpus_alias and corpus_alias != "main" else ""
    key = cite_key(citation)
    hit = conn.execute(
        f"SELECT cite_key FROM {q}provisions WHERE cite_key = ? LIMIT 1", (key,)
    ).fetchone()
    if hit:
        return hit["cite_key"]
    hit = conn.execute(
        f"SELECT cite_key FROM {q}provisions WHERE REPLACE(cite_key, ' ', '') = ? LIMIT 1",
        (key.replace(" ", ""),),
    ).fetchone()
    if hit:
        return hit["cite_key"]
    # Third tier: leading zeros. ``cite_key`` is whitespace- and punctuation-
    # insensitive but not zero-insensitive, and the sources are not consistent
    # — three N.D.C.C. sections are STORED with a zero-padded title
    # (``§ 01-03-19``, ``05-02-10.1``, ``06-09-46.1``; each contradicts its own
    # ``hierarchy``, an upstream century_code.json defect), so the ordinary
    # spelling of a real statute resolved to nothing. Only the number is
    # varied, and only where the stored form differs solely in padding — a
    # corpus-wide check confirms this collapses no two distinct provisions
    # together (the only three collisions ARE those defects).
    for cand in cite_key_variants(key):
        if cand == key:
            continue
        hit = conn.execute(
            f"SELECT cite_key FROM {q}provisions WHERE cite_key = ? LIMIT 1",
            (cand,)).fetchone()
        if hit:
            return hit["cite_key"]
    return None


def get_corpus_connection(
    db_path: Path, *, must_exist: bool = True, read_only: bool = False
) -> sqlite3.Connection:
    if read_only:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    else:
        conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    if not read_only:
        conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    if must_exist:
        # quick existence probe: the schema must have been created
        have = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='provisions'"
        ).fetchone()
        if not have:
            raise FileNotFoundError(
                f"corpus database at {db_path} has no schema; run the corpus "
                f"ingest or call create_corpus_schema()."
            )
    return conn


def create_corpus_schema(conn: sqlite3.Connection) -> None:
    """Create the versioned-provision schema for a single corpus DB."""
    conn.executescript("""
        -- Stable identity of a provision (one row per article/section/rule).
        CREATE TABLE IF NOT EXISTS provisions (
            id INTEGER PRIMARY KEY,
            corpus TEXT NOT NULL,        -- 'const' | 'rule' | 'ndcc' | 'admin'
            citation TEXT NOT NULL,      -- canonical, e.g. 'N.D.C.C. § 12.1-20-03'
            cite_key TEXT NOT NULL,      -- normalized lookup key (see corpus.cite_key)
            hierarchy TEXT,              -- JSON path: title/chapter/section | article/section | ruleset/number
            heading TEXT,                -- catchline / rule title
            status TEXT NOT NULL DEFAULT 'active',  -- active | repealed | superseded | expired | redesignated | disapproved | omitted | reserved
            current_version_id INTEGER REFERENCES provision_versions(id),
            UNIQUE(corpus, cite_key)
        );

        -- Dated text versions. effective_end NULL == currently in force.
        -- effective_start NULL == original/unknown (treat as in force from -inf).
        CREATE TABLE IF NOT EXISTS provision_versions (
            id INTEGER PRIMARY KEY,
            provision_id INTEGER NOT NULL REFERENCES provisions(id),
            effective_start TEXT,        -- ISO date or NULL
            effective_end TEXT,          -- ISO date or NULL (= current)
            text_content TEXT NOT NULL,
            source_authority TEXT,       -- enacting/amending authority (session law, rule order, ballot measure)
            source_url TEXT,
            source_path TEXT,
            added_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S', 'now')),
            batch TEXT,
            html TEXT,                   -- authoritative structured markup where the source gives one
            -- 'compiled': the text as the code reviser compiled it (every row so
            -- far); 'enacted': the words of the act itself (PLAN-session-laws
            -- § 4a Stage 2 ruling 1, all four corpora).
            provenance TEXT NOT NULL DEFAULT 'compiled'
        );

        CREATE INDEX IF NOT EXISTS idx_provisions_cite_key ON provisions(cite_key);
        CREATE INDEX IF NOT EXISTS idx_provisions_corpus ON provisions(corpus);
        CREATE INDEX IF NOT EXISTS idx_pv_provision ON provision_versions(provision_id);
        CREATE INDEX IF NOT EXISTS idx_pv_effective ON provision_versions(effective_start, effective_end);

        -- Pipeline run provenance (mirrors opinions.db provenance table).
        CREATE TABLE IF NOT EXISTS provenance (
            id INTEGER PRIMARY KEY,
            timestamp TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S', 'now')),
            operation TEXT NOT NULL,
            command TEXT,
            source_paths TEXT,
            rows_affected INTEGER,
            notes TEXT
        );

        -- Auditable corrections (mirrors opinions.db changelog discipline).
        CREATE TABLE IF NOT EXISTS changelog (
            id INTEGER PRIMARY KEY,
            timestamp TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S', 'now')),
            batch TEXT NOT NULL,
            provision_id INTEGER REFERENCES provisions(id),
            version_id INTEGER REFERENCES provision_versions(id),
            field TEXT NOT NULL,
            old_value TEXT,
            new_value TEXT,
            authority TEXT
        );

        CREATE INDEX IF NOT EXISTS idx_corpus_changelog_batch ON changelog(batch);

        -- Amendment EVENTS, distinct from full-text versions. We often know an
        -- amendment occurred (date + enacting authority) before we have captured
        -- the full prior text as a provision_version. This table records the
        -- complete amendment chronology; get_authority_history merges it with
        -- whatever provision_versions exist. version_id links an event to its
        -- captured full text when available (else NULL).
        CREATE TABLE IF NOT EXISTS amendments (
            id INTEGER PRIMARY KEY,
            provision_id INTEGER REFERENCES provisions(id),  -- NULL if not mapped to a current provision
            version_id INTEGER REFERENCES provision_versions(id),
            action TEXT,                 -- 'adopted' | 'amended' | 'repealed' | ...
            effective_date TEXT,         -- ISO date (NULL if only a raw label parsed)
            raw_date TEXT,               -- the source's human date string, verbatim
            election_date TEXT,          -- date the amendment was voted on (where known)
            affected TEXT,               -- affected section(s) as the source states them
            amendment_number TEXT,       -- sequential amendment number (where known)
            authority TEXT,              -- enacting authority, e.g. 'S.L. 1985, ch. 702'
            source_url TEXT,
            raw TEXT,                    -- the source annotation / subject, verbatim
            UNIQUE(provision_id, raw, effective_date)
        );

        CREATE INDEX IF NOT EXISTS idx_amendments_provision ON amendments(provision_id);
        CREATE INDEX IF NOT EXISTS idx_amendments_date ON amendments(effective_date);

        -- FTS over version text + citation/heading for full-text search.
        -- External-content FTS5 whose content source is a VIEW joining each
        -- version to its provision: citation/heading live on `provisions`,
        -- text on `provision_versions`, and FTS5 can only read one table. A
        -- content source that lacks an indexed column (the pre-2026-08-29
        -- DDL named provision_versions directly) breaks 'rebuild',
        -- 'integrity-check', count(*), column reads, snippet()/highlight().
        -- Rows are still indexed explicitly (index_version_fts); no triggers.
        CREATE VIEW IF NOT EXISTS provisions_fts_content AS
            SELECT v.id AS id,
                   p.citation AS citation,
                   COALESCE(p.heading, '') AS heading,
                   v.text_content AS text_content
            FROM provision_versions v
            JOIN provisions p ON p.id = v.provision_id;
        CREATE VIRTUAL TABLE IF NOT EXISTS provisions_fts USING fts5(
            citation,
            heading,
            text_content,
            content='provisions_fts_content',
            content_rowid='id',
            tokenize='porter unicode61'
        );

        -- Structured subsection index: one row per <li> node parsed from a
        -- version's authoritative `html` (NDCC only, so far). Enables subsection
        -- pinpoint resolution (§ X(1)(a)) and a numbered-vs-lettered oracle.
        -- `text` is the node's OWN text (excludes nested children); assemble a
        -- full subtree by prefix-matching `pincite`.
        CREATE TABLE IF NOT EXISTS provision_subsections (
            id INTEGER PRIMARY KEY,
            provision_id INTEGER NOT NULL REFERENCES provisions(id),
            version_id INTEGER NOT NULL REFERENCES provision_versions(id),
            pincite TEXT NOT NULL,        -- Redbook pinpoint path, e.g. '(1)(a)(1)'
            printed_label TEXT NOT NULL,  -- as printed: '1.' 'a.' '(1)' '(a)'
            label_type TEXT NOT NULL,     -- 'num' | 'alpha' | 'pnum' | 'palpha'
            depth INTEGER NOT NULL,       -- 1..N nesting level
            seq INTEGER NOT NULL,         -- document order within the version
            text TEXT NOT NULL,
            UNIQUE(version_id, pincite)
        );
        CREATE INDEX IF NOT EXISTS idx_subsec_provision ON provision_subsections(provision_id, pincite);
        CREATE INDEX IF NOT EXISTS idx_subsec_version ON provision_subsections(version_id);
    """)
    # Additive migrations for pre-existing corpus DBs (CREATE TABLE IF NOT EXISTS
    # won't add columns to a table that already exists).
    have = {r[1] for r in conn.execute("PRAGMA table_info(amendments)")}
    for col in ("election_date", "affected", "amendment_number"):
        if col not in have:
            conn.execute(f"ALTER TABLE amendments ADD COLUMN {col} TEXT")
    # provision_versions.html: authoritative structured markup (ndlegis.gov JSON).
    pv_cols = {r[1] for r in conn.execute("PRAGMA table_info(provision_versions)")}
    if "html" not in pv_cols:
        conn.execute("ALTER TABLE provision_versions ADD COLUMN html TEXT")
    # provision_versions.provenance: compiled | enacted (Stage 2 ruling 1,
    # D6 2026-11-07). Existing rows are all compiled text, which the DEFAULT
    # states; no row changes.
    if "provenance" not in pv_cols:
        conn.execute("ALTER TABLE provision_versions ADD COLUMN provenance TEXT "
                     "NOT NULL DEFAULT 'compiled'")
    migrate_provisions_fts(conn)
    conn.executescript(XREF_SCHEMA)
    conn.commit()


PROVISIONS_FTS_CONTENT = "provisions_fts_content"


# ---------------------------------------------------------------------------
# Stage 2 (derived statutes.stage2.db): loader-only columns and the reader
# warning they imply. The shipped corpus DBs carry none of these columns, so
# every consumer probes first and composes the wording in ONE place (D2).
STAGE2_COLUMNS = ("date_basis", "date_estimated", "loader_flags")


def stage2_select_cols(conn: sqlite3.Connection, alias: str = "") -> str:
    """', date_basis, date_estimated, loader_flags' when the attached corpus
    carries the loader columns, else '' — for splicing into a SELECT."""
    q = f"{alias}." if alias and alias != "main" else ""
    try:
        have = {r[1] for r in conn.execute(f"PRAGMA {q}table_info(provision_versions)")}
    except sqlite3.OperationalError:
        return ""
    if all(c in have for c in STAGE2_COLUMNS):
        return ", " + ", ".join(STAGE2_COLUMNS)
    return ""


def _row_get(row, name):
    try:
        return row[name]
    except (IndexError, KeyError, TypeError):
        return None


def recital_of(row) -> dict | None:
    """``{"act", "unverified"}`` when a version row is a RECITAL (Stage 4: the existing law as
    a later amending act printed it), read from ``loader_flags``; None for any other row."""
    m = re.search(r"recited-by:([^|]+)", _row_get(row, "loader_flags") or "")
    if not m:
        return None
    return {"act": m.group(1).strip(), "unverified": "unverified-recital" in (_row_get(row, "loader_flags") or "")}


# ---------------------------------------------------------------------------
# The capture gap: a date asked that precedes the earliest captured version
# ---------------------------------------------------------------------------
# An N.D.A.C. section prints its own chronology at its foot:
#   History: Effective December 1, 1996; amended effective May 1, 2004; April 1, 2024.
# The note runs to the General Authority / Law Implemented notes, a blank line,
# or the end of the text. A few print the date without its space ("May 1,1990").
_HISTORY_NOTE = re.compile(
    r"^[ \t]*History[ \t]*:[ \t]*(.*?)"
    r"(?=\n[ \t]*\n|^[ \t]*(?:General Authority|Law Implemented)[ \t]*:|\Z)",
    re.S | re.M)
_LONG_MONTHS = ("january", "february", "march", "april", "may", "june", "july",
                "august", "september", "october", "november", "december")
_LONG_DATE = re.compile(r"\b(" + "|".join(_LONG_MONTHS) + r")\s+(\d{1,2}),\s*(\d{4})\b", re.I)


def history_note_dates(text: str | None) -> tuple[list[str], bool]:
    """The dates an N.D.A.C. section's own ``History:`` note names.

    Returns ``(dates, opens_effective)``: the dates as sorted, distinct ISO
    strings, and whether the note opens ``Effective <date>`` (its first date is
    then the section's first effective date; a note opening ``Amended
    effective`` does not say when the section began). ``([], False)`` when the
    text has no note or the note names no date. The LAST note in the text is
    read, the one at the section's foot.
    """
    notes = list(_HISTORY_NOTE.finditer(text or ""))
    if not notes:
        return [], False
    note = " ".join(notes[-1].group(1).split())
    dates = set()
    for m in _LONG_DATE.finditer(note):
        mon, day, year = _LONG_MONTHS.index(m.group(1).lower()) + 1, int(m.group(2)), int(m.group(3))
        try:
            dates.add(date(year, mon, day).isoformat())
        except ValueError:
            continue
    return sorted(dates), bool(re.match(r"effective\b", note, re.I)) and bool(dates)


def capture_gap_warning(corpus_kind: str, as_of_date: str, effective_start: str | None,
                        text: str | None = None) -> str:
    """The warning ``lookup_authority`` sends when the date asked precedes the earliest
    captured version and that version is served in its place.

    For N.D.A.C. the section's own history note decides what can be said
    (corpus-issue report 66698577c528, 2026-12-03: § 43-02-03-16.3 asked as of
    2024-01-15, served the 2025 text, the note naming an April 1, 2024 amendment):

    - the note opens ``Effective <date>`` and that date is after the date asked:
      the section was not yet in force;
    - the note names a change after the date asked: the text served is NOT the
      text then in force, and the warning names the dates;
    - every date the note names is on or before the date asked: the text served
      was in force then, if the note is complete.

    Any other corpus, or an N.D.A.C. section with no dated note, gets the general
    warning.
    """
    head = f"No captured text is dated on or before {as_of_date}. "
    dates, opens_effective = history_note_dates(text) if corpus_kind == "admin" else ([], False)
    if dates:
        later = [d for d in dates if d > as_of_date]
        if opens_effective and dates[0] > as_of_date:
            return (head + f"This is the EARLIEST captured version (dated {effective_start}), and it is "
                    f"NOT the text in force on {as_of_date}: the section's own history note gives its "
                    f"first effective date as {dates[0]}, so the section was not yet in force on "
                    f"{as_of_date}.")
        if later:
            n = "a change" if len(later) == 1 else f"{len(later)} changes"
            return (head + f"This is the EARLIEST captured version (dated {effective_start}), and it is "
                    f"NOT the text in force on {as_of_date}: the section's own history note lists "
                    f"{n} after that date, effective {', '.join(later)}. The corpus holds no earlier "
                    f"version of this section; for the text in force on {as_of_date}, consult the "
                    f"Legislative Council's Administrative Code supplements. get_authority_history "
                    f"lists what the corpus records.")
        return (head + f"This is the EARLIEST captured version (dated {effective_start}). The section's "
                f"own history note lists its last change as effective {dates[-1]}, on or before "
                f"{as_of_date}, so this is the text that was in force on {as_of_date} if that note is "
                f"complete. The corpus holds no earlier version to confirm it.")
    where = ("in the Legislative Council's Administrative Code supplements" if corpus_kind == "admin"
             else "in the session laws")
    return (head + f"This is the EARLIEST captured version (effective {effective_start}), not "
            f"necessarily the text in force on {as_of_date}: the corpus holds no earlier version of "
            f"this provision. Many provisions go unamended for years, but before relying on this "
            f"text as the law on {as_of_date}, confirm the provision's revision history between "
            f"{as_of_date} and {effective_start} (e.g., {where}). get_authority_history lists what "
            f"the corpus records, which may not include every amendment.")


FLOOR_1997 = "1997-01-01"
PRE_1997_COVERAGE = ("Few N.D.C.C. sections are held for a date before 1997: only those whose text is dated to an "
                     "earlier act. This is not a search of the whole Code as it then stood.")


def definitions_date(row, as_of: str | None) -> str | None:
    """The date to take a section's defined terms from. A row opened at its 1961-1995 act can be
    asked for by a date at which most definition sections, still on the 1997 floor, are not held;
    their 1997 text is used and the reader told."""
    if as_of and as_of < FLOOR_1997 and "act-1961-95:" in (_row_get(row, "loader_flags") or ""):
        return FLOOR_1997
    return as_of


def inferred_floor_of(row) -> str | None:
    """The ISO date of a version's first capture when the row opens at the 1997 floor by
    inference (``loader_flags`` ``floor-1997:cap<YYYYMMDD>``, JT 2026-12-15): no indexed act
    touched the section between 1997-01-01 and that capture, so the captured text is served
    back to 1997-01-01. None for any other row. Before the returned date the text is inferred;
    from it on, the row is the compiled Code as captured. Also a row opened at the 1961-1995 act
    that wrote its words (``act-1961-95:cap<YYYYMMDD>``, JT 2026-12-21), which is still the
    captured text."""
    m = re.search(r"(?:floor-1997|act-1961-95):cap(\d{4})(\d{2})(\d{2})", _row_get(row, "loader_flags") or "")
    return f"{m.group(1)}-{m.group(2)}-{m.group(3)}" if m else None


# An act held void in whole (JT 2026-12-15): tag -> (the act, the decision, its date, who
# reenacted it, when). The loader's `void-act-*` flags carry the tag.
_VOID_ACTS = {
    "2023/47": ("S.L. 2023, ch. 47 (S.B. 2015)", "2023 ND 185", "September 28, 2023",
                "the October 2023 special session (S.L. 2023 (sp.), chs. 636-649)", "October 25, 2023"),
}


def void_act_warning(row) -> str | None:
    """What a reader must know where a void act's text touches a version."""
    flags = _row_get(row, "loader_flags") or ""
    m = re.search(r"void-act-(text-followed|text-dropped|reenacted|text):(\d{4}(?:ss)?/\d+)(?::cap(\d{8}))?(:differs)?", flags)
    if not m or m.group(2) not in _VOID_ACTS:
        return None
    act, cite, held, by, when = _VOID_ACTS[m.group(2)]
    kinds = set(re.findall(r"void-act-(text-followed|text-dropped|reenacted|text):", flags))
    cap = m.group(3) and f"{m.group(3)[:4]}-{m.group(3)[4:6]}-{m.group(3)[6:]}"
    if "text-followed" in kinds:
        return (f"The compiled Code went on to print a different text for this section, written by {act} "
                f"(first captured {cap}). The Court held that act VOID on {held} ({cite}), so this version is "
                f"served as the law until {by} took effect on {when}. Some of the reenacting acts apply "
                f"retroactively to July 1, 2023; see the next version.")
    if "text" in kinds:
        return (f"The compiled text of this version also carries a change made by {act}, which the Court held "
                f"VOID on {held} ({cite}). That change was not law until {by} reenacted it, effective {when}; "
                f"some of the reenacting acts apply retroactively to July 1, 2023. The text without the change "
                f"is in no capture of the Code.")
    w = (f"This text is dated from the act that reenacted it. {act} made the change first"
         + (f", and the compiled Code printed it (first captured {cap}) before this act took effect" if cap else "")
         + f", but the Court held that act VOID on {held} ({cite}).")
    if "differs" in flags:
        w += " The text the Code printed under the void act differed from this one."
    return w


def version_date_warning(row) -> str | None:
    """The reader warning for a version: its dating, and a void act's text where one touches it."""
    parts = [w for w in (void_act_warning(row), _date_warning(row)) if w]
    return " ".join(parts) or None


def _date_warning(row) -> str | None:
    """The reader warning for a version's dating (Stage 2 rulings 2, 17; D2–D4),
    composed from ``date_basis`` / ``loader_flags``; None when the row carries
    no basis or the date is act-traced with nothing to warn about."""
    basis = _row_get(row, "date_basis")
    if not basis:
        return None
    start = _row_get(row, "effective_start") or "its first capture"
    flags = _row_get(row, "loader_flags") or ""
    auth = _row_get(row, "source_authority")
    # Stage 4 (rulings 2, 4): a version recited by a later amending act, not compiled
    m = re.search(r"recited-by:([^|]+)", flags)
    if m:
        act = m.group(1).strip()
        w = (f"This text is a RECITAL, not a compiled version: it is the existing law as {act} printed it "
             f"when amending the section (the act's struck words kept, its added words left out). ")
        w += ("No other source in the corpus confirms it. " if "unverified-recital" in flags else
              "The previous act's text for this section says the same. ")
        w += (f"{start} is a FLOOR, not an effective date: the text was in force no later than the act and "
              f"may have been in force long before." if basis == "floor" else
              f"It is dated from {start}, the effective date of the previous act indexed for this section.")
        c = re.search(r"catchline-then:([^|]+)", flags)
        if c:
            w += f" The section's catchline was then: {c.group(1).strip()}"
        return w
    # hand-ruled version chains (JT 2026-12-28, version-corrections.jsonl)
    if "text-not-held" in flags:
        end = _row_get(row, "effective_end")
        return (f"This is a notation, not statutory text. The words in force from {start} until {end} are not "
                f"held: {auth or 'an act'} changed the section on {start}, and no capture of the compiled Code "
                f"shows the result. Read the acts.")
    m = re.search(r"act-text:([^|]+)", flags)
    if m:
        return (f"This text is taken from the ACT, not from a capture of the compiled Code: {m.group(1).strip()} set out "
                f"the whole section, and this is the section as that act printed it (struck words left out, added words "
                f"kept). No capture of the Code shows these dates.")
    m = re.search(r"composed-from:([^|]+)", flags)
    if m:
        return (f"This text is COMPOSED, not captured: it is the compiled section with the amendment made by "
                f"{m.group(1).strip()} written in from the act. A later capture combines it with another act's change.")
    # the 2012 referendum on S.L. 2011 (sp.), ch. 580 (JT 2026-12-15): rows entered by hand
    if "referendum-suspended" in flags:
        return ("This is a notation, not statutory text: the section was SUSPENDED for this period by a "
                "referendum petition against the act that created it (N.D. Const. art. III, § 5; N.D. State "
                "Bd. of Higher Educ. v. Jaeger, 2012 ND 64, ¶ 6). N.D.C.C. § 15-10-46 was in force meanwhile.")
    if "referendum-revived" in flags:
        return ("This text was in force for this period because the act that repealed it was SUSPENDED by a "
                "referendum petition (N.D. Const. art. III, § 5; 2012 ND 64, ¶ 6). The text is S.L. 2011, "
                "ch. 118, § 1, as the Court quotes it at ¶ 4; no capture of the compiled Code holds it.")
    if "referendum-resumed" in flags:
        return (f"{start} is thirty days after the election of June 12, 2012, at which the voters approved "
                "S.L. 2011 (sp.), ch. 580 (N.D. Const. art. III, § 8; S.L. 2013, ch. 514). The act first took "
                "effect December 1, 2011 and was suspended from February 7, 2012 by a referendum petition.")
    # the 1997 floor (JT 2026-12-15, rulings 1 and 5): served back to 1997 on an inference
    cap = inferred_floor_of(row)
    if cap and "act-1961-95:" in flags:
        return (f"Dated to the effective date ({start}) of {auth or 'the act'}, the last act of 1961-1995 "
                f"found to touch this section. The text is the compiled Code's, first captured on {cap}; the "
                f"act as printed in the session laws has the same words. That does not mean the words were new "
                f"with the act. The session laws of 1961-1995 were read by machine from scanned volumes, which "
                f"do not include the special sessions of 1981, 1991 and 1994, and an act can be missed. For a "
                f"date before {cap}, confirm against the session laws.")
    if cap:
        return (f"The start of this version is INFERRED, not recorded. The text was first captured in the "
                f"compiled Code on {cap}. It is served for dates back to 1997-01-01 because the index "
                f"of 1997 and later session laws holds no act that amended, created or repealed "
                f"the section before that capture. The index for 1997-2003 is read from the acts' text and can "
                f"miss an act, and a code reviser's change would not appear in it. 1997-01-01 is where the "
                f"index begins, not an effective date: the text may be older. For a date before {cap}, "
                f"confirm against the session laws.")
    # closing rows of dead / repealed sections (hand read 2026-11-10; CORPUS-SCHEMA § loader_flags)
    m = re.search(r"posted-long-after-act:([^@|]+)@(\d{4}-\d{2}-\d{2})", flags)
    if m:
        return (f"The date this section left the code is NOT established. The chapter's note names "
                f"{m.group(1).strip()}, effective {m.group(2)}, but the compiled code kept printing the "
                f"section for more than two years after that, so the note may not describe this "
                f"section's repeal; {start} is the first capture showing the notation. Read the act.")
    if "repeal-act:heading-note" in flags:
        return (f"Dated by the Council's own \"(Repealed effective {start})\" note printed in the "
                f"section's catchline; no act clause or Council footnote names this section's repeal date.")
    m = re.search(r"posted-after-repeal:cap(\d{4})(\d{2})(\d{2})", flags)
    if m:
        return (f"The act's date governs ({start}); the compiled code kept printing the section's text "
                f"until at least {m.group(1)}-{m.group(2)}-{m.group(3)}, a stale posting, which is not served "
                f"for dates on or after {start}.")
    if "stale-posting-dropped:" in flags:
        return (f"The act's date governs ({start}); the compiled code printed this section only in "
                f"captures made after that date, a stale posting of text in force earlier, which is "
                f"not served. No earlier capture holds the text.")
    # the compiled code's note and the act disagree about when this text took effect; the act
    # governs (rulings of 2026-11-25, § 50-06-43.1, and 2026-12-06, § 11-28.3-09: the reader who
    # may rely on the date is told). Both versions at the seam say so.
    m = re.search(r"posted-note-vs-act:(\d{4}-\d{2}-\d{2})", flags)
    if m:
        return (f"SOURCES DISAGREE on this version's start. It is dated {start} by the act"
                f"{' (' + auth + ')' if auth else ''}; the compiled code printed this text under a note "
                f"dating it from {m.group(1)}. The act's date is served. If the period between "
                f"{m.group(1)} and {start} matters, read the act's effective-date section.")
    m = re.search(r"posted-note-vs-act-next:(\d{4}-\d{2}-\d{2})", flags)
    if m:
        end = _row_get(row, "effective_end")
        return (f"SOURCES DISAGREE on when this version ended. It is served until "
                f"{end or 'the next version begins'}, the date the amending act gives; the compiled code's "
                f"note dated the next version from {m.group(1)}. If the period after {m.group(1)} "
                f"matters, read the amending act's effective-date section.")
    if basis == "reviser-estimated":
        return (f"The effective date of this version is ESTIMATED. Its text cannot be "
                f"traced to legislation: the last legislation-supported text differs from "
                f"it in ways consistent with code-reviser changes. {start} is the date the "
                f"compiled code was first captured showing this text; it may have been in "
                f"force earlier.")
    if basis == "floor" and ("dead-stub-in-chain" in flags or "stub-rows-dropped" in flags):
        return (f"The date this section left the code is NOT established: every capture of the "
                f"compiled code, from the first ({start}), already prints the notation, so it left "
                f"no later than that day and may have left long before. No text was captured.")
    if basis == "floor":
        if "uncaptured" in flags:
            return (f"No capture of this section's compiled text is held; {start} is the "
                    f"code export it was taken from, not an effective date. The text may "
                    f"have been in force long before.")
        return (f"{start} is a FLOOR, not an effective date: the text was in force no "
                f"later than that (its first capture in the compiled code) and may have "
                f"been in force long before. No earlier version is captured.")
    if basis == "repeal-estimated":
        return (f"The date this section's text left the code is NOT established: {start} is the day "
                f"after its last capture still showing text in the compiled code"
                + (f"; the chapter's note names {auth}, whose effective date for this section is not compiled"
                   if auth else "; the chapter's note names no datable act")
                + ". The text may have remained in force after that day.")
    if basis == "contingent-undated":
        return (f"This version is the text of a contingent act ({auth or 'act not named'}) "
                f"whose effective date is not established; it is dated to the first "
                f"capture showing it ({start}). Confirm the contingency before relying "
                f"on the date.")
    if "folded-reviser:" in flags:
        return (f"Dated to the act's effective date ({start}); the text as captured also "
                f"carries later code-reviser changes that cannot be traced to "
                f"legislation.")
    if "act-at-record-start" in flags:
        # D3: the record's first version is the FIRST CAPTURE's text dated back to the
        # last act before it. Any code-reviser change made between that act and the
        # capture rides along under the act's date — the 2003 renaming of the Workers
        # Compensation Bureau to Workforce Safety and Insurance ("the organization") is
        # the measured case: 2002 ND 85 quotes "The bureau shall deduct … workers'
        # compensation laws", the 2001-dated version reads "The organization … workforce
        # safety and insurance laws" (hand read 2026-11-08, PLAN § 4a ruling 30).
        return (f"Dated to the act's effective date ({start}); the text is the compiled code's "
                f"first capture of this section, so code-reviser changes made between that act "
                f"and the capture, if any, are included under the act's date.")
    return None
_LEGACY_FTS_CONTENT = "content='provision_versions'"


def provisions_fts_is_legacy(conn: sqlite3.Connection) -> bool | None:
    """True if provisions_fts still names provision_versions as its content
    table (the misconfigured pre-2026-08-29 DDL); False if view-backed; None
    if the table does not exist."""
    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='provisions_fts'"
    ).fetchone()
    if row is None:
        return None
    return _LEGACY_FTS_CONTENT in (row[0] or "")


def migrate_provisions_fts(conn: sqlite3.Connection) -> bool:
    """Re-point a legacy provisions_fts at the content view and rebuild it.

    Idempotent: returns False (no-op) unless the stored DDL still says
    content='provision_versions'. Dropping an external-content FTS5 table
    touches only its shadow tables; 'rebuild' re-derives every posting from
    the view, so the index afterwards matches the live citation/heading/text
    exactly (rows indexed before a later heading or citation edit did not).
    Runs inside the caller's transaction; the caller commits."""
    if not provisions_fts_is_legacy(conn):
        return False
    conn.executescript(f"""
        CREATE VIEW IF NOT EXISTS {PROVISIONS_FTS_CONTENT} AS
            SELECT v.id AS id,
                   p.citation AS citation,
                   COALESCE(p.heading, '') AS heading,
                   v.text_content AS text_content
            FROM provision_versions v
            JOIN provisions p ON p.id = v.provision_id;
        DROP TABLE provisions_fts;
        CREATE VIRTUAL TABLE provisions_fts USING fts5(
            citation,
            heading,
            text_content,
            content='{PROVISIONS_FTS_CONTENT}',
            content_rowid='id',
            tokenize='porter unicode61'
        );
        INSERT INTO provisions_fts(provisions_fts) VALUES('rebuild');
    """)
    return True


def provisions_fts_integrity_check(conn: sqlite3.Connection) -> str | None:
    """Verify provisions_fts against its content view. Returns None when
    clean, else the SQLite error text.

    Uses the `rank`=1 form: FTS5's default 'integrity-check' validates only the
    index structure and PASSES an index whose postings disagree with the
    content table; the `, 1` argument makes it read the content back and
    compare (verified 2026-08-29 against a deliberately wrong row). The
    statement is an INSERT, so SQLite demands a writable handle even though
    nothing is written — a mode=ro connection fails with 'attempt to write a
    readonly database'. A legacy (provision_versions-backed) index fails here
    with 'no such column: T.citation', which is the defect this reports."""
    try:
        conn.execute(
            "INSERT INTO provisions_fts(provisions_fts, rank) VALUES('integrity-check', 1)"
        )
    except sqlite3.DatabaseError as e:
        return str(e)
    return None


def index_version_fts(
    conn: sqlite3.Connection, version_id: int, citation: str, heading: str | None, text: str
) -> None:
    """Add one provision_version row to the FTS index.

    FTS is content-backed by the provisions_fts_content view (version joined to
    its provision). Rows are indexed explicitly at insert time rather than via
    triggers, so the values passed here MUST equal what the view returns for
    this version once the caller's writes land — `heading` is stored as '' when
    NULL, exactly as the view COALESCEs it. provisions_fts_integrity_check
    catches any drift; 'rebuild' repairs it."""
    conn.execute(
        "INSERT INTO provisions_fts(rowid, citation, heading, text_content) VALUES (?, ?, ?, ?)",
        (version_id, citation, heading or "", text),
    )


def lookup_provision_version(
    conn: sqlite3.Connection,
    corpus_alias: str,
    citation: str,
    as_of_date: str | None = None,
) -> sqlite3.Row | None:
    """Resolve a citation to the version in force on ``as_of_date``.

    ``corpus_alias`` is the ATTACH schema alias (e.g. 'const', 'statutes') or
    '' / 'main' when querying a corpus DB opened directly. ``as_of_date`` is an
    ISO date; None means the current version (effective_end IS NULL).
    """
    q = f"{corpus_alias}." if corpus_alias and corpus_alias != "main" else ""
    key = resolve_cite_key(conn, corpus_alias, citation)
    if key is None:
        return None
    if as_of_date is None:
        sql = (
            f"SELECT p.citation, p.heading, p.status, v.* "
            f"FROM {q}provisions p JOIN {q}provision_versions v "
            f"  ON v.id = p.current_version_id "
            f"WHERE p.cite_key = ?"
        )
        return conn.execute(sql, (key,)).fetchone()
    # Version windows are half-open [start, end): a version's effective_end is
    # its successor's effective_start (the seam invariant pins end[i] ==
    # start[i+1]), so a version that ends on date D is NOT in force on D.
    # `end > ?`, not `>=` — the inclusive form returned repealed text on the
    # repeal's own effective date (PROJECT.md, lookup_authority bug 2026-08-07).
    sql = (
        f"SELECT p.citation, p.heading, p.status, v.* "
        f"FROM {q}provisions p JOIN {q}provision_versions v "
        f"  ON v.provision_id = p.id "
        f"WHERE p.cite_key = ? "
        f"  AND COALESCE(v.effective_start, '0000-01-01') <= ? "
        f"  AND COALESCE(v.effective_end, ?) > ? "
        f"ORDER BY v.effective_start DESC LIMIT 1"
    )
    return conn.execute(sql, (key, as_of_date, OPEN_ENDED, as_of_date)).fetchone()


# A trailing subsection pinpoint on a statute cite: normalize any of "(1)(a)",
# "(1)(a)", "1(a)", " subsec. (1)" into the canonical parenthesized path "(1)(a)".
_PIN_TOKEN = re.compile(r"\(?([0-9]+|[a-z]+|[ivxlc]+)\)?", re.I)


def normalize_pincite(pin: str) -> str:
    """'(1)(a)', '1(a)', '(1) (a)' -> '(1)(a)'. Empty/garbage -> ''."""
    if not pin:
        return ""
    return "".join(f"({m.group(1).lower()})" for m in _PIN_TOKEN.finditer(pin.strip()))


def pincite_to_anchor(pin: str) -> str:
    """A pincite path's URL-fragment form: '(e)(1)' -> 'e-1'.

    The same ids the web renderer stamps on rule subdivision paragraphs
    (web_templates.render_provision_body), so /ndrcivp56#e-1 scrolls to
    Rule 56(e)(1). Accepts anything normalize_pincite accepts."""
    if not pin:
        return ""
    return "-".join(m.group(1).lower() for m in _PIN_TOKEN.finditer(pin.strip()))


def lookup_subsection(
    conn: sqlite3.Connection,
    corpus_alias: str,
    citation: str,
    pincite: str,
    as_of_date: str | None = None,
) -> list[sqlite3.Row]:
    """Resolve a subsection pinpoint (§ X(1)(a)) to its node and subtree.

    Returns the matching subsection row plus every descendant, in document
    order (prefix-match on `pincite`). Empty list if the provision, version, or
    pincite is unknown / not indexed. `text` on each row is that node's own
    text; concatenate the returned rows to assemble the full subtree.
    """
    version = lookup_provision_version(conn, corpus_alias, citation, as_of_date)
    if version is None:
        return []
    path = normalize_pincite(pincite)
    if not path:
        return []
    q = f"{corpus_alias}." if corpus_alias and corpus_alias != "main" else ""
    sql = (
        f"SELECT pincite, printed_label, label_type, depth, seq, text "
        f"FROM {q}provision_subsections "
        f"WHERE version_id = ? AND (pincite = ? OR pincite LIKE ? ESCAPE '\\') "
        f"ORDER BY seq"
    )
    like = path.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "(%"
    return conn.execute(sql, (version["id"], path, like)).fetchall()


def printed_pincite(
    conn: sqlite3.Connection,
    corpus_alias: str,
    citation: str,
    pincite: str,
    as_of_date: str | None = None,
) -> str:
    """A pincite path in the provision's own printed case: '(b)(7)(a)' ->
    '(b)(7)(A)' for N.D.R.App.P. 28.

    `pincite` is stored and matched lowercase (`normalize_pincite`), which is
    right for a key and wrong for a citation: 4,162 rule subdivisions print a
    capital. Each level's `printed_label` is read from the index. Returns ''
    when a level is not indexed or its label is not a bare parenthesized
    token, so a caller never shows a path it had to guess at.
    """
    version = lookup_provision_version(conn, corpus_alias, citation, as_of_date)
    tokens = re.findall(r"\([^)]*\)", normalize_pincite(pincite))
    if version is None or not tokens:
        return ""
    paths = ["".join(tokens[:i]) for i in range(1, len(tokens) + 1)]
    q = f"{corpus_alias}." if corpus_alias and corpus_alias != "main" else ""
    got = dict(conn.execute(
        f"SELECT pincite, printed_label FROM {q}provision_subsections "
        f"WHERE version_id = ? AND pincite IN ({', '.join('?' * len(paths))})",
        (version["id"], *paths)).fetchall())
    out = []
    for path, token in zip(paths, tokens):
        label = (got.get(path) or "").strip()
        if label.lower() != token:
            return ""
        out.append(label)
    return "".join(out)


def attach_corpora(conn: sqlite3.Connection, *, read_only: bool = False) -> list[str]:
    """ATTACH every available corpus DB onto an existing connection.

    Returns the list of corpus names successfully attached. Missing corpus
    files are skipped silently (a chambers install may have only some corpora).
    Safe to call repeatedly: re-attaching an already-attached alias is ignored.

    read_only=True attaches each corpus with mode=ro; this requires the main
    connection to have been opened with URI filenames enabled (uri=True), as
    db.get_connection(read_only=True) does.
    """
    attached: list[str] = []
    existing = {r["name"] for r in conn.execute("PRAGMA database_list")}
    for name, meta in CORPORA.items():
        alias = meta["alias"]
        if alias in existing:
            attached.append(name)
            continue
        path = resolve_corpus_db_path(name, serve=True)
        if not path.exists():
            continue
        target = f"file:{path}?mode=ro" if read_only else str(path)
        conn.execute(f"ATTACH DATABASE ? AS {alias}", (target,))
        attached.append(name)
    return attached

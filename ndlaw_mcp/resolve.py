"""One citation in, one answer out: which document does this server hold for it?

``lookup_authority``, ``check_draft``, corpus-issue reports and the web's citation
box each used to decide this for themselves and disagreed: check_draft called
Code of Judicial Conduct Rule 2.11 a typo that lookup_authority answered, and
the web did not know "N.D. Cent. Code". They now ask here.

RESOLVING is this module's whole job. It takes one citation as a string; it does
not find citations in running text (``draftcheck``, ``citeshape``) and does not
choose a version, build an answer or make a URL (its callers).

The forms are tried most distinctive first, and a string that IS one of the named
forms stops there, held or not: a jury instruction this edition lacks must never
fall through and match some case by name.
"""
from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass, field
from typing import Any

from . import (ag_corpus, cite_alias, corpus, hist_corpus, jeac_corpus, ndji_corpus, proofread,
               research, sl_corpus)

FOUND, AMBIGUOUS, NOT_HELD, UNRECOGNIZED = "found", "ambiguous", "not_held", "unrecognized"

# Map a normalize_authority() kind to a versioned-law corpus name (corpus.CORPORA).
KIND_TO_CORPUS = {
    "constitution": "const",
    "court_rule": "rule",
    "statute": "ndcc",
    "admin": "admin",
}


@dataclass(frozen=True)
class Resolution:
    """``status``: found | ambiguous (several opinions share it; ``candidates``) |
    not_held (a form we know, a document we lack) | unrecognized.

    ``kind``: session_law, instruction, earlier_code, ag_opinion, jeac_opinion,
    chapter, provision or opinion. ``citation`` is the stored citation when found.
    ``installed`` is False when the whole corpus is absent from this server.
    ``row`` is the document's own row (a chapter, instruction or opinion); a
    provision has none, because which version is meant is the caller's question:
    pass ``citation`` to corpus.lookup_provision_version."""
    status: str
    kind: str | None = None
    corpus: str | None = None
    citation: str | None = None
    spec: dict = field(default_factory=dict)
    row: Any = None
    matched_by: str | None = None
    candidates: list = field(default_factory=list)
    installed: bool = True

    @property
    def found(self) -> bool:
        return self.status == FOUND


def attached(conn: sqlite3.Connection) -> set[str]:
    return {r[1] for r in conn.execute("PRAGMA database_list")}


def attached_corpora(conn: sqlite3.Connection) -> dict[str, str]:
    """{corpus_name: alias} for the versioned-law corpora attached to ``conn``."""
    present = attached(conn)
    return {name: meta["alias"] for name, meta in corpus.CORPORA.items() if meta["alias"] in present}


# --------------------------------------------------------------------------- #
# provisions
# --------------------------------------------------------------------------- #

_RULE_PINPOINT_TAIL_RE = re.compile(
    r"\s*(?:,\s*)?(?:(?:§|subsec\.?|subdiv\.?|subdivision)\s*[\w.()\-]*|\([0-9a-zA-Z]{1,4}\))\s*$",
    re.I,
)


def strip_rule_pinpoint(citation: str) -> str:
    """Drop a trailing subsection pinpoint from a court-rule citation.

    "N.D. Sup. Ct. Admin. R. 22, § 3(c)" -> "N.D. Sup. Ct. Admin. R. 22";
    "N.D. Code Jud. Conduct canon 1, § 3(c)" -> "...canon 1" (the parser's
    prefix+number canonical would drop the "canon" word, so stripping the
    pinpoint off the *raw* cite and resolving that is what makes pinpoints work
    for every rule set, not just the clean "prefix number" ones)."""
    prev = None
    out = citation
    while out != prev:
        prev = out
        out = _RULE_PINPOINT_TAIL_RE.sub("", out).rstrip()
    return out


def best_cite(conn, alias: str, spec: dict, citation: str) -> str:
    """The citation string to resolve a provision by: raw first, then fallbacks.

    Try the caller's raw citation first — ``corpus.resolve_cite_key`` matches it
    space-insensitively, which already handles the common forms and, crucially,
    any provision whose *stored* citation has idiosyncratic formatting (a 4th
    admin segment like ``10-01-01-01``, a stray space, …) that a regex-rebuilt
    canonical can't reproduce. On a miss, for court rules drop a trailing
    subsection pinpoint and retry (rules are stored whole-rule). Finally fall
    back to the parser's ``exact`` canonical, which rescues alias/word-order
    variants the raw form can't match ("AR 22", "Rule 56 NDRCivP"). Preferring
    canonical first would regress the raw/idiosyncratic class; raw first costs
    at most a couple of extra indexed lookups.
    """
    if corpus.resolve_cite_key(conn, alias, citation):
        return citation
    if spec.get("kind") == "court_rule":
        stripped = strip_rule_pinpoint(citation)
        if stripped != citation and corpus.resolve_cite_key(conn, alias, stripped):
            return stripped
        # A Code of Judicial Conduct RULE ('… 2.11') is stored inside its
        # Canon; resolve to the Canon (lookup_authority then serves the
        # rule's own block — see corpus.jud_conduct_rule_slice).
        jr = corpus.jud_conduct_rule(stripped)
        if jr and corpus.resolve_cite_key(conn, alias, jr[0]):
            return jr[0]
    exact = spec.get("exact")
    if exact and corpus.resolve_cite_key(conn, alias, exact):
        return exact
    return citation


_CENT_CODE = re.compile(r"\bN(?:orth\b|\.)?\s?D(?:akota\b|\.)?\s*Cent(?:ury|\.)?\s+Code\b(?:\s+Ann\.)?", re.I)
_ADMIN_CODE = re.compile(r"\bN(?:orth\b|\.)?\s?D(?:akota\b|\.)?\s*Admin(?:istrative|\.)?\s+Code\b\.?", re.I)
_NUMBER_FIRST = re.compile(
    r"^(?:§+|sec(?:tion|\.)|ch(?:apter|\.))\s*(?P<num>\d[\d.\-]*\d(?:\([^()\s]{1,6}\))*)\s*,?\s*(?:of\s+the\s+)?"
    r"(?P<code>N\.\s?D\.\s?[CA]\.\s?C\.)$", re.I)


def respell(text: str) -> str:
    """The Bluebook and number-first names of the two codes in the corpus's own
    form: 'N.D. Cent. Code § 1-02-05' and 'section 1-02-05, N.D.C.C.' are
    'N.D.C.C. § 1-02-05'. Anything else comes back unchanged."""
    text = _ADMIN_CODE.sub("N.D.A.C.", _CENT_CODE.sub("N.D.C.C.", text))
    m = _NUMBER_FIRST.match(text.strip())
    if not m:
        return text
    mark = "ch." if text.strip()[:2].lower() == "ch" else "§"
    return f"{re.sub(r'\s', '', m.group('code')).upper()} {mark} {m.group('num')}"


def _authority(conn, text: str) -> Resolution:
    spec = research.normalize_authority(text)
    name = KIND_TO_CORPUS.get(spec["kind"])
    if not name:
        return Resolution(UNRECOGNIZED)
    alias = attached_corpora(conn).get(name)
    if alias is None:
        return Resolution(NOT_HELD, "provision", name, spec=spec, installed=False)
    if name in corpus.NUMBERED_CODES:
        split = (corpus.split_chapter_citation(spec.get("exact") or "")
                 or corpus.split_chapter_citation(text))
        if split and split[0] == name:
            ch = corpus.lookup_chapter(conn, alias, name, split[1])
            if ch is not None:
                return Resolution(FOUND, "chapter", name, corpus.chapter_citation(name, ch["chapter_num"]),
                                  spec, ch, "citation")
    cite = best_cite(conn, alias, spec, text)
    key = corpus.resolve_cite_key(conn, alias, cite)
    if key is None:
        return Resolution(NOT_HELD, "provision", name, spec=spec)
    pid, stored = conn.execute(f"SELECT id, citation FROM {alias}.provisions WHERE cite_key = ?", (key,)).fetchone()
    # A Code of Judicial Conduct rule lives inside its Canon. The Canon being held
    # does not make the rule real: some version must print a heading for it.
    jr = corpus.jud_conduct_rule(strip_rule_pinpoint(text)) if name == "rule" else None
    if jr and jr[0] == stored and not any(
            corpus.jud_conduct_rule_slice(r[0] or "", jr[1]) for r in conn.execute(
                f"SELECT text_content FROM {alias}.provision_versions WHERE provision_id = ?", (pid,))):
        return Resolution(NOT_HELD, "provision", name, spec=spec)
    return Resolution(FOUND, "provision", name, stored, spec, None, "citation")


# --------------------------------------------------------------------------- #
# the smaller corpora, each with its own citation form
# --------------------------------------------------------------------------- #

def _named_form(conn, text: str) -> Resolution | None:
    """The resolution when ``text`` is a session-law, jury-instruction, earlier-code,
    Attorney General or ethics-committee citation; None when it is none of them."""
    s = re.sub(r"\s+", " ", text).strip().rstrip(".")
    here = attached(conn)

    def of(kind, name, spec, row, cite=None):
        if row is None:
            return Resolution(NOT_HELD, kind, name, spec=spec, installed=name in here)
        return Resolution(FOUND, kind, name, cite or row["citation"], spec, row, "citation")

    spec = sl_corpus.parse_cite(s)
    if spec:
        row = sl_corpus.find_chapter(conn, spec) if "sl" in here else None
        return of("session_law", "sl", spec, row,
                  row and row["citation"] + (f", § {spec['section']}" if spec.get("section") else ""))
    spec = ndji_corpus.parse_cite(s)
    if spec:
        row = conn.execute("SELECT * FROM ndji.ndji_instructions WHERE number = ?",
                           (spec["number"],)).fetchone() if "ndji" in here and spec.get("number") else None
        return of("instruction", "ndji", spec, row)
    spec = hist_corpus.parse_cite(s)
    if spec:
        row = conn.execute("SELECT * FROM hist.hc_sections WHERE citation = ?",
                           (spec["citation"],)).fetchone() if "hist" in here else None
        if row is None and "hist" in here and conn.execute(
                "SELECT 1 FROM hist.hc_successors WHERE from_citation = ? AND served = 1 LIMIT 1",
                (spec["citation"],)).fetchone():
            # known only through later codes' derivation notes: an answer, with no row
            return Resolution(FOUND, "earlier_code", "hist", spec["citation"], spec, None, "citation")
        return of("earlier_code", "hist", spec, row)
    num = ag_corpus.parse_cite(s)
    if num:
        row = ag_corpus.find_opinion(conn, num, table="ag.ag_opinions") if "ag" in here else None
        return of("ag_opinion", "ag", {"number": num}, row, row and row["ag_cite"])
    num = jeac_corpus.parse_cite(s)
    if num:
        row = conn.execute("SELECT * FROM jeac.jeac_opinions WHERE cite_key = ? OR opinion_number = ?",
                           (jeac_corpus.cite_key(num), num)).fetchone() if "jeac" in here else None
        return of("jeac_opinion", "jeac", {"number": num}, row, row and row["jeac_cite"])
    return None


# --------------------------------------------------------------------------- #
# court opinions
# --------------------------------------------------------------------------- #

def rows_for_citation(conn, cite: str) -> list:
    """Every opinion holding ``cite``, oldest first. A citation no opinion holds
    is tried as an alias (``cite_alias``: a parallel the official print gives
    one page off), which finds the opinion without being one of its cites."""
    rows = conn.execute(
        """SELECT o.* FROM opinions o
           JOIN citations c ON c.opinion_id = o.id
           WHERE c.citation = ? ORDER BY o.date_filed, o.id""",
        (cite,),
    ).fetchall()
    if rows:
        return rows
    ids = [a["opinion_id"] for a in cite_alias.aliases(conn, cite)]
    if not ids:
        return rows
    return conn.execute(
        f"SELECT * FROM opinions WHERE id IN ({','.join('?' * len(ids))}) ORDER BY date_filed, id",
        ids).fetchall()


def name_from(query: str, cite: str) -> str:
    """The caption text left in ``query`` once the citation, pinpoints and
    court/year parentheticals are removed."""
    rest = query.replace(cite, " ")
    rest = re.sub(r"\([^)]*\)", " ", rest)
    rest = re.sub(r"[\d¶§,;]+", " ", rest)
    return re.sub(r"\s+", " ", rest).strip(" .")


def pick_by_name(rows: list, hint: str | None):
    """The one row whose case name the hint names best, or None when the hint
    is empty or does not single one out."""
    if not hint:
        return None
    from .name_match import match_score
    scored = sorted(((match_score(hint, r["case_name"]), i) for i, r in enumerate(rows)), reverse=True)
    if scored[0][0] >= 1 and scored[0][0] > scored[1][0]:
        return rows[scored[0][1]]
    return None


def resolve_opinion(conn, text: str, *, names: bool = False, name_hint: str | None = None) -> Resolution:
    """The court opinion ``text`` names: an exact citation, then one embedded in it
    ('Green v. Gustafson, 482 N.W.2d 842'), then, with ``names``, a case name. A page
    shared by several opinions is settled by the case name given with it, or is ambiguous."""
    raw = text.strip()
    embedded = proofread.extract_cite(raw)
    rows, cite = rows_for_citation(conn, raw), raw
    if not rows and embedded:
        rows, cite = rows_for_citation(conn, embedded), embedded
    how = "citation"
    if not rows and names:
        how = "case_name"
        rows = conn.execute("SELECT * FROM opinions WHERE lower(case_name) = lower(?) "
                            "ORDER BY date_filed", (raw,)).fetchall()
        if not rows:
            rows = conn.execute("SELECT * FROM opinions WHERE case_name LIKE ? ORDER BY date_filed "
                                "LIMIT 11", (f"%{raw}%",)).fetchall()
    if not rows:
        return (Resolution(NOT_HELD, "opinion", "opinions", spec={"cite": embedded}) if embedded
                else Resolution(UNRECOGNIZED))
    if len(rows) > 1:
        pick = pick_by_name(rows, name_hint or name_from(raw, cite)) if how == "citation" else None
        if pick is None:
            return Resolution(AMBIGUOUS, "opinion", "opinions", matched_by=how, candidates=rows,
                              spec={"cite": cite})
        rows = [pick]
    stored = conn.execute("SELECT citation FROM citations WHERE opinion_id = ? "
                          "ORDER BY is_primary DESC, id LIMIT 1", (rows[0]["id"],)).fetchone()
    return Resolution(FOUND, "opinion", "opinions", stored[0] if stored else cite, {"cite": cite},
                      rows[0], how)


# --------------------------------------------------------------------------- #

def resolve(conn: sqlite3.Connection, text: str, *, names: bool = False,
            name_hint: str | None = None) -> Resolution:
    """What ``text``, one citation, names. ``names`` also tries it as a case name."""
    text = respell((text or "").strip())
    if not text:
        return Resolution(UNRECOGNIZED)
    named = _named_form(conn, text)
    if named is not None:
        return named
    law = _authority(conn, text)
    if law.found:
        return law
    op = resolve_opinion(conn, text, names=names, name_hint=name_hint)
    if op.status in (FOUND, AMBIGUOUS):
        return op
    return law if law.status == NOT_HELD else op

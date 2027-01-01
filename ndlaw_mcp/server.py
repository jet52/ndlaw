"""MCP server for North Dakota Supreme Court opinions."""

import datetime
import importlib.metadata
import json
import os
import re
import sqlite3
import sys
from pathlib import Path

from fastmcp import FastMCP
from mcp.types import ToolAnnotations

_READ_ONLY_TOOL = ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=False)
_WRITE_REPORT_TOOL = ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=False)

from . import (ag_corpus, corpus, corpus_reports, current_since, draftcheck, figures_corpus, jeac_corpus,
               tables_corpus, memo, notes, posted_text, proofread, research, rule_notes, sl_corpus, hist_corpus,
               ndji_corpus)
from . import defined_terms as defterms
from . import provision_crosswalk as xwalk
from . import cite_alias, citeshape
from . import resolve as resolver
from .resolve import (KIND_TO_CORPUS, attached_corpora as _attached_corpora, best_cite as _best_cite,
                      name_from as _name_hint, pick_by_name as _pick_by_name,
                      rows_for_citation as _rows_for_citation,
                      strip_rule_pinpoint as _strip_rule_pinpoint)
from . import excerpts, toolargs
from fastmcp.exceptions import ToolError
from .db import DEFAULT_DB_PATH, get_connection

# Public deployments (ndlaw.org) set NDLAW_RATE_NOTE=1 so connected LLM
# clients are told to pace themselves. MCP has no protocol-level rate
# negotiation, but clients DO read server instructions — this is the one
# channel that reaches the model before it plans its tool calls. Keep the
# numbers in sync with deploy/fail2ban/jail.d/apache-ndlaw.conf and the
# NDLAW_MCP_RATE budget (ratelimit.py, deploy/ndlaw-mcp-resources.conf).
_RATE_NOTE = (
    " ETIQUETTE FOR THIS SHARED PUBLIC SERVER: it runs on modest hardware, "
    "free for everyone. Issue tool calls sequentially, not in parallel "
    "bursts, and stay under roughly one request per second sustained. "
    "Per-IP limit: 60 tool calls a minute; past it a call returns an error "
    "naming the seconds to wait — wait that long before the next call. An "
    "IP that keeps calling after that error, or exceeds 900 requests in 15 "
    "minutes, is temporarily banned at the firewall, and its requests then "
    "fail at the network level with no retryable error. Plan research to minimize "
    "calls: prefer one targeted lookup_authority/lookup_opinion over "
    "repeated broad searches, use limit= parameters instead of paging "
    "through everything, and reuse results already in context. For bulk "
    "analysis, download the full CC0 database from "
    "https://github.com/jet52/ndlaw/releases instead of crawling this API."
) if os.environ.get("NDLAW_RATE_NOTE") or os.environ.get("NDCOURTS_RATE_NOTE") else ""

# serverInfo.version in the MCP handshake. Without this FastMCP reports its own
# library version (the live server said "3.4.5" while running ndlaw v3.5.2).
try:
    _VERSION = importlib.metadata.version("ndlaw-mcp")
except importlib.metadata.PackageNotFoundError:
    _VERSION = None

mcp = FastMCP(
    "ndlaw",
    version=_VERSION,
    instructions=(
        "North Dakota primary law. Opinions (1889–present): use lookup_opinion "
        "for citation-based retrieval, search_opinions for full-text search, and "
        "get_citing_opinions to find cases that cite a given opinion. Constitution, "
        "court rules, statutes (N.D.C.C.), and administrative code (where installed): "
        "use lookup_authority for the text of a provision (with as_of_date for the "
        "version in force on a given date — for N.D.C.C. sections the dated versions "
        "reach back to 1997: recorded from the first capture of the compiled code "
        "(2003–2004 for most sections), and before it inferred where no indexed act "
        "touched the section, each with a date_basis and a warning where the date is "
        "estimated or the start inferred; some sections reach back further, to the "
        "1961–1995 act that wrote the text), get_authority_history "
        "for its amendment history and dated versions, get_provision_xrefs for the cross-references between provisions "
        "(what a provision cites and everything that cites it, across corpora), "
        "search_authority for full-text search across these sources, and "
        "get_notes_of_decisions for an annotated notes-of-decisions view of the "
        "opinions applying a provision (citing sentences, subsection outline, "
        "treatment-depth signals), and check_draft for a one-call cite-check of "
        "a draft opinion or brief (citation/quotation verification, citator "
        "pass, authority currency). "
        "Attorney General opinions (where installed): use search_ag_opinions for "
        "full-text search, lookup_ag_opinion for a specific opinion by number, and "
        "get_ag_opinions_citing for the AG opinions that cite a given authority, "
        "and get_court_opinions_citing_ag for the court opinions that cite a given "
        "AG opinion; lookup_authority also reports how many AG opinions construe a "
        "provision. Judicial Ethics Advisory Committee opinions (where installed): "
        "use search_jeac_opinions / lookup_jeac_opinion for the committee's "
        "advisory opinions on the Code of Judicial Conduct (recusal, campaign "
        "conduct, extra-judicial activities), get_jeac_opinions_citing for the "
        "opinions construing a canon or rule, and get_court_opinions_citing_jeac "
        "for court references to the committee. "
        "Session laws (where installed): lookup_authority also takes a session-law "
        "citation ('2019 N.D. Sess. Laws ch. 404', 'S.L. 2019, ch. 404', with ', § 2' "
        "for one act section) and answers with the act's record: bill, title, "
        "status, approval and effective dates, its sections, the Century Code "
        "sections it amended, created or repealed, and the court and AG opinions "
        "citing it. Sessions from 1997 carry that detail; earlier chapters are "
        "index-only. The text of an amending section is not served. "
        "If text you retrieve looks wrong — garbled words, a missing or misplaced "
        "paragraph or footnote, a statute version that cannot be the one in force "
        "on the date, a citation resolving to the wrong document — call "
        "report_corpus_issue with the citation and what you saw; a person reviews "
        "every report against the official source." + _RATE_NOTE
    ),
)

# Per-call tool log (one JSON line per tools/call; NO arguments or results) when
# NDLAW_TOOLLOG names a file — feeds the daily traffic report's § 8. See toollog.py.
from .toollog import install_tool_log  # noqa: E402
install_tool_log(mcp)

DB_PATH = DEFAULT_DB_PATH


def tool(**kwargs):
    """``mcp.tool`` with the shared argument guard (toolargs.py) under it."""
    register = mcp.tool(**kwargs)
    return lambda fn: register(toolargs.guard(fn))


def _passage(column: int, tokens: int = 40) -> dict[str, tuple]:
    """The one excerpt most searches return, for ``excerpts.fetch``."""
    return {"snippet": (column, ">>>", "<<<", "...", tokens)}


def _fts(query: str) -> str:
    """User search text -> an FTS5 MATCH expression that parses.

    research.fts_query keeps AND/OR/NOT, quoted phrases, parentheses, and
    prefix '*', and quotes any other term carrying FTS5 syntax characters
    ('self-represented', 'N.D.C.C. § 29-32.1-09'). Its output is checked
    against a scratch in-memory FTS5 table; anything that still fails to parse
    (e.g. a malformed NEAR) falls back to every term quoted. A raw query used
    to surface 'no such column: represented' to the caller instead."""
    q = research.fts_query(query)
    probe = sqlite3.connect(":memory:")
    try:
        probe.execute("CREATE VIRTUAL TABLE t USING fts5(x)")
        try:
            probe.execute("SELECT 1 FROM t WHERE t MATCH ?", (q,)).fetchall()
            return q
        except sqlite3.OperationalError:
            return research.fts_query_quoted(query)
    finally:
        probe.close()

COURTLISTENER_BASE = "https://www.courtlistener.com"

# A subsection pinpoint trailing a court-rule citation, e.g. "§ 3(c)", "(c)",
# "subsec. 2" — used to tell the caller we returned the whole rule, not the cited
# subsection (rules are stored whole-rule).
_PINPOINT_RE = re.compile(r"\(\s*[0-9a-zA-Z]{1,4}\s*\)|§|\bsubsec|\bsubdiv", re.I)

# A trailing subsection pinpoint on a *court-rule* cite, to be stripped so the
# whole rule resolves: a "§ …"/"subsec."/"subdiv." clause, or a parenthesized
# "(c)" group, at the end of the string. Rule-only — N.D.C.C./const use "§" for
# the section identifier itself, so this must never run against those corpora.
def _chapter_answer(conn, alias: str, ckind: str, spec: dict, citation: str,
                    as_of_date: str | None) -> dict | None:
    """``lookup_authority``'s answer for a CHAPTER citation, or None when the
    citation does not name one.

    A chapter is a container, not a provision: it has a catchline, a status and
    a list of sections, and no text of its own. Returning its section index —
    rather than the error a chapter cite used to get, or the whole chapter's
    text, which runs to 341 KB at the largest — is what lets a caller holding
    "N.D.C.C. ch. 28-32" find the section it actually needs.
    """
    if ckind not in corpus.NUMBERED_CODES:
        return None
    split = corpus.split_chapter_citation(spec.get("exact") or "")
    if split is None:
        split = corpus.split_chapter_citation(citation)
    if split is None:
        return None
    name, number = split
    if name != ckind:
        return None
    ch = corpus.lookup_chapter(conn, alias, ckind, number)
    if ch is None:
        return None
    canonical = corpus.chapter_citation(ckind, ch["chapter_num"])
    sections = corpus.chapter_sections(conn, alias, ckind, ch["chapter_num"])
    construing = conn.execute(
        "SELECT COUNT(DISTINCT opinion_id) AS n FROM text_citations "
        "WHERE normalized = ?", (canonical,)).fetchone()["n"]
    result = {
        "found": True,
        "unit": "chapter",
        "corpus": ckind,
        "citation": canonical,
        "heading": ch["heading"],
        "status": ch["status"],
        "title": {"number": ch["title_num"], "name": ch["title_name"]},
        "section_count": len(sections),
        "sections": [{"citation": r["citation"], "heading": r["heading"],
                      "status": r["status"]} for r in sections],
        "opinions_construing": construing,
        "source_url": ch["source_url"],
        "note": "A chapter has no text of its own. Call lookup_authority on a "
                "section for its text.",
    }
    if ch["parent_num"]:
        result["article"] = {"number": ch["parent_num"],
                             "name": ch["parent_name"]}
    if ch["repeal_note"]:
        result["chapter_note"] = ch["repeal_note"]
    if ch["status"] != "active":
        result["warning"] = (
            f"{canonical} is {ch['status']}"
            + (f" — {ch['repeal_note']}" if ch["repeal_note"] else "")
            + ". Sections listed below, where any survive in the corpus, are "
              "shown with their own status.")
    if as_of_date:
        # Chapter membership is not versioned: the table is a current-code
        # index, so a dated question about a chapter can only be answered
        # section by section. Say so rather than implying the list is dated.
        result["as_of_date"] = as_of_date
        result["as_of_warning"] = (
            "The section list is the CURRENT membership of this chapter; it is "
            "not point-in-time. Call lookup_authority with as_of_date on a "
            "section for the text in force on that date."
        )
    return result


def _conn_with_corpora() -> sqlite3.Connection:
    """Opinions connection with every available primary-law corpus ATTACHed.

    Missing corpus DBs are skipped, so this works on a chambers install that
    has only some corpora (or none — then it behaves like get_connection)."""
    conn = get_connection(DB_PATH, read_only=True)
    try:
        corpus.attach_corpora(conn, read_only=True)
    except Exception:
        pass
    try:
        ag_corpus.attach_ag(conn, read_only=True)
    except Exception:
        pass
    try:
        jeac_corpus.attach_jeac(conn, read_only=True)
    except Exception:
        pass
    try:
        sl_corpus.attach_sl(conn, read_only=True)
    except Exception:
        pass
    try:
        hist_corpus.attach_hist(conn, read_only=True)
    except Exception:
        pass
    try:
        ndji_corpus.attach_ndji(conn, read_only=True)
    except Exception:
        pass
    try:
        figures_corpus.attach_figures(conn, read_only=True)
    except Exception:
        pass
    try:
        tables_corpus.attach_tables(conn, read_only=True)
    except Exception:
        pass
    return conn


def _ag_attached(conn: sqlite3.Connection) -> bool:
    """True if the ND Attorney General opinions corpus is attached to ``conn``."""
    return "ag" in {r["name"] for r in conn.execute("PRAGMA database_list")}


def _add_modified(payload, row):
    """Contract 6b: an opinion the court re-issued under the same neutral
    cite carries the later date in date_modified (+ modified_kind)."""
    dm = _col(row, "date_modified")
    if dm:
        payload["date_modified"] = dm
        payload["modified_kind"] = _col(row, "modified_kind")
    return payload


def _col(row, name):
    """Safely read a column that may be absent from a leaner SELECT."""
    try:
        return row[name]
    except (IndexError, KeyError):
        return None


def _best_url(row) -> dict:
    """Return the best available source URL, preferring the court's own site.

    ndcourts.gov (`opinion_url`) is the North Dakota courts' official copy and
    is preferred whenever present — *regardless of which source the text came
    from*. A 1997+ opinion whose text was sourced from West reporter still links to
    its ndcourts.gov page, because the URL is stored independently of
    `source_reporter`. Falls back to the CourtListener cluster URL, fully
    qualified from the stored relative path. Returns {} if neither exists
    (e.g. pre-1997 opinions, where ndcourts.gov has no page).

    Shape: {"url": str, "url_source": "ndcourts.gov" | "courtlistener"}.
    """
    gov = _col(row, "opinion_url")
    if gov:
        return {"url": gov, "url_source": "ndcourts.gov"}
    cl = _col(row, "absolute_url")
    if cl:
        url = cl if cl.startswith("http") else COURTLISTENER_BASE + cl
        return {"url": url, "url_source": "courtlistener"}
    return {}


def _opinion_summary(row) -> dict:
    """Format an opinion row as a summary dict (no full text)."""
    result = {
        "id": row["id"],
        "case_name": row["case_name"],
        "case_name_full": row["case_name_full"],
        "date_filed": row["date_filed"],
        "author": row["author"],
        "per_curiam": bool(row["per_curiam"]),
        "docket_number": row["docket_number"],
        "judges": row["judges"],
        "court": row["court"],
    }
    # Include enriched fields when available
    for field in ("case_type", "highlight", "unanimous", "disposition",
                  "date_rehearing", "date_modified", "modified_kind"):
        try:
            val = row[field]
            if val is not None:
                result[field] = bool(val) if field == "unanimous" else val
        except (IndexError, KeyError):
            pass
    result.update(_best_url(row))
    return result


DEFAULT_MAX_RESPONSE_BYTES = 45_000


def _response_bytes(obj) -> int:
    return len(json.dumps(obj, default=str, ensure_ascii=False).encode("utf-8"))


def _cap_response(
    payload,
    max_bytes: int = DEFAULT_MAX_RESPONSE_BYTES,
    *,
    list_key: str | None = None,
    guidance: str = "Narrow filters, lower limit, or paginate with offset.",
):
    """Gracefully cap oversized single-tool payloads without crashing callers.

    Not applied to get_opinion_text (which enforces its own 50k char contract
    for ndlaw_export.py).
    """
    if _response_bytes(payload) <= max_bytes:
        return payload

    if isinstance(payload, list):
        # Every element stays a result: trim from the end, then mark the last
        # kept result (rather than appending a note object of another shape
        # that a caller iterating the hits would trip over).
        trimmed = [dict(x) if isinstance(x, dict) else x for x in payload]
        omitted = 0
        note = f"Response capped at {max_bytes} bytes. {guidance}"
        while len(trimmed) > 1:
            last = trimmed[-1]
            if isinstance(last, dict):
                marked = {**last, "truncated": True, "results_omitted": omitted,
                          "truncation_note": note}
                if _response_bytes([*trimmed[:-1], marked]) <= max_bytes:
                    return [*trimmed[:-1], marked]
            trimmed.pop()
            omitted += 1
        if trimmed and isinstance(trimmed[0], dict):
            return [{**trimmed[0], "truncated": True, "results_omitted": omitted,
                     "truncation_note": note}]
        return trimmed

    if isinstance(payload, dict):
        out = dict(payload)
        out["truncated"] = True
        out["truncation_note"] = f"Response capped at {max_bytes} bytes. {guidance}"
        candidate_keys = [list_key] if list_key else ["entries", "results", "amendments", "captured_versions"]
        for key in candidate_keys:
            if key and isinstance(out.get(key), list):
                items = list(out[key])
                omitted = 0
                while items and _response_bytes(out) > max_bytes:
                    items.pop()
                    omitted += 1
                    out[key] = items
                    out[f"{key}_omitted"] = omitted
                    if "returned" in out and key == "entries":
                        out["returned"] = len(items)
                        if isinstance(out.get("offset"), int):
                            out["next_offset"] = out["offset"] + len(items)
                    if "count" in out and key == "results":
                        out["count"] = len(items)
                if _response_bytes(out) <= max_bytes:
                    return out
        return out

    return payload


def _compact_opinion_hit(row, citations: list[str], snippet: str) -> dict:
    """Compact search hit for search_opinions(compact=True)."""
    if snippet and len(snippet) > 220:
        snippet = snippet[:217].rstrip() + "..."
    hit = {
        "case_name": row["case_name"],
        "date_filed": row["date_filed"],
        "author": row["author"],
        "citations": citations,
        "snippet": snippet,
    }
    try:
        disp = row["disposition"]
        if disp:
            hit["disposition"] = disp
    except (IndexError, KeyError):
        pass
    return hit


def _get_citations(conn, opinion_id: int) -> list[str]:
    rows = conn.execute(
        "SELECT citation FROM citations WHERE opinion_id = ? ORDER BY is_primary DESC",
        (opinion_id,),
    ).fetchall()
    return [r["citation"] for r in rows]


def _citation_rows(conn, opinion_id: int) -> list[dict]:
    rows = conn.execute(
        "SELECT citation, reporter, is_primary FROM citations WHERE opinion_id = ?",
        (opinion_id,),
    ).fetchall()
    return [{"citation": r["citation"], "reporter": r["reporter"],
             "is_primary": r["is_primary"]} for r in rows]


def _resolve_opinion(conn, query: str, name_hint: str | None = None):
    """Resolve a query to a single opinion row.

    Tries a citation match first (the query may embed a cite); falls back to
    case-name match. Returns (row, matched_by, candidates) where matched_by is
    'citation' | 'case_name' | None, and candidates is a list of summary dicts
    when a case-name query is ambiguous (row is None in that case).

    A reporter citation can belong to more than one opinion: West prints short
    per curiam dispositions on the page where another case begins (482 N.W.2d
    842 is both Kerian and Green v. Gustafson; 383 citations are shared). Then
    the case name in the query (or ``name_hint``) picks the opinion when it
    names exactly one of them; otherwise every sharer comes back as a
    candidate rather than an arbitrary one."""
    r = resolver.resolve_opinion(conn, query, names=True, name_hint=name_hint)
    if r.found:
        return r.row, r.matched_by, []
    return None, None, [_name_candidate(conn, c) for c in r.candidates[:10]]


SHARED_CITE_NOTE = ("This reporter citation belongs to more than one opinion (West prints short "
                    "dispositions on the page where another case begins). Give the case name with "
                    "the citation (e.g. 'Green v. Gustafson, 482 N.W.2d 842') or the neutral "
                    "citation to choose one.")


def _alias_note(conn, query: str, opinion_id: int) -> dict | None:
    """The alias record when ``query`` (a citation, or text embedding one)
    reached ``opinion_id`` through ``citation_aliases``."""
    q = query.strip()
    return (cite_alias.note_for(conn, q, opinion_id)
            or cite_alias.note_for(conn, proofread.extract_cite(q), opinion_id))


_PAGE_PIN = re.compile(r"\s*,\s*(?:at\s+)?(\d{1,4})\b")
# Between two cites of one citation string ("2018 ND 78, ¶ 7, 908 N.W.2d 732"):
# pinpoints and commas, never a semicolon, a closing parenthesis or a sentence end.
_PARALLEL_GAP = re.compile(r"^[\s,¶§\d\-–]*$")


def _resolve_case_span(conn, text: str, span: dict, spans: list[dict]):
    """``(row, rows)`` for one case citation in a draft: the opinion it names,
    and every opinion holding the cite. ``row`` is None when no opinion holds
    it, or when several do and nothing in the draft picks one.

    A reporter page shared by several opinions (West prints a short
    disposition on the page where another case begins: 908 N.W.2d 732 is
    both State v. Mbulu, 2018 ND 73, and State v. Terrill, 2018 ND 78) is
    settled, in order, by the case name written with the cite, by a parallel
    cite in the same citation that only one of them holds, or by a page
    pinpoint only one of them prints as a star page. Corpus report
    f8c02d4cdac8 (2026-12-14): the first row used to win."""
    rows = _rows_for_citation(conn, span["citation"])
    if len(rows) <= 1:
        return (rows[0] if rows else None), rows
    pick = _pick_by_name(rows, span.get("antecedent"))
    if pick is not None:
        return pick, rows
    ids = {r["id"] for r in rows}
    for o in spans:
        if o is span or o.get("kind") != "case":
            continue
        a, b = (o, span) if o["start"] < span["start"] else (span, o)
        if not _PARALLEL_GAP.match(text[a["end"]:b["start"]]) or b["start"] - a["end"] > 40:
            continue
        owners = {r["opinion_id"] for r in conn.execute(
            "SELECT opinion_id FROM citations WHERE citation = ?", (o["citation"],))}
        hit = owners & ids
        if len(hit) == 1:
            return next(r for r in rows if r["id"] in hit), rows
    m = _PAGE_PIN.match(text[span["end"]:span["end"] + 16])
    first = re.search(r"(\d+)$", span["citation"])
    if m and first and int(m.group(1)) > int(first.group(1)):
        star = re.compile(r"\[\*{1,2}%s\]" % m.group(1))
        hit = [r for r in rows if star.search(r["text_content"] or "")]
        if len(hit) == 1:
            return hit[0], rows
    return None, rows


def _opinion_for_citation(conn, citation: str):
    """``(row, error_dict)`` for the tools that take a citation string.

    Exact citation first; failing that, a citation embedded in the string
    ('Green v. Gustafson, 482 N.W.2d 842'). A citation shared by several
    opinions is settled by the case name given with it, else reported as
    ambiguous with the candidates."""
    r = resolver.resolve_opinion(conn, citation)
    if r.found:
        return r.row, None
    if r.status != resolver.AMBIGUOUS:
        return None, {"error": f"No opinion found for citation: {citation}"}
    return None, {"error": f"Ambiguous: {len(r.candidates)} opinions share the citation {r.spec['cite']}.",
                  "note": SHARED_CITE_NOTE,
                  "candidates": [_name_candidate(conn, c) for c in r.candidates[:10]]}


def _name_candidate(conn, row) -> dict:
    ordered, synthetic = proofread.order_citations(_citation_rows(conn, row["id"]))
    return {
        "id": row["id"],
        "case_name": row["case_name"],
        "date_filed": row["date_filed"],
        "citations": [r["citation"] for r in ordered] + synthetic,
    }


def _cite_payload(conn, row) -> dict:
    """Canonical-citation block shared by verify_citation / get_parallel_citations."""
    rows = _citation_rows(conn, row["id"])
    ordered, synthetic = proofread.order_citations(rows)
    payload = {
        "canonical_case_name": row["case_name"],
        "case_name_full": row["case_name_full"],
        "date_filed": row["date_filed"],
        "author": row["author"],
        "per_curiam": bool(row["per_curiam"]),
        "court": row["court"],
        "docket_number": row["docket_number"],
        "cites_redbook": [
            {"cite": r["citation"], "reporter": r["reporter"],
             "is_primary": bool(r["is_primary"])}
            for r in ordered
        ],
        "synthetic_cites": synthetic,
        "formatted": proofread.format_redbook(row["case_name"], ordered, row["date_filed"]),
        **_best_url(row),
    }
    reh = _col(row, "date_rehearing")
    if reh:
        payload["date_rehearing"] = reh
    _add_modified(payload, row)
    return payload


@tool(description="Look up an ND court opinion by citation (neutral, N.W./N.W.2d/N.W.3d, or N.D. Reports). Returns metadata, parallel cites, and optional text (max 50,000 chars).", annotations=_READ_ONLY_TOOL)
def lookup_opinion(citation: str, include_text: bool = False, text_limit: int = 5000) -> dict:
    """Look up an opinion by any citation (neutral cite, N.W.2d, N.W., etc.).

    Returns metadata and all known citations. Text is excluded by default
    to keep responses manageable — use include_text=True for the first
    text_limit characters, or get_opinion_text() to read in chunks.

    Args:
        citation: A legal citation like "2024 ND 156", "585 N.W.2d 129", etc.
        include_text: Include opinion text in the response (default False).
        text_limit: Max characters of text to include (default 5000, max 50000). Use get_opinion_text for full text.
    """
    text_limit = min(max(text_limit, 1), 50000)
    conn = get_connection(DB_PATH, read_only=True)
    try:
        row, err = _opinion_for_citation(conn, citation)
        if err:
            return err

        result = _opinion_summary(row)
        result["citations"] = _get_citations(conn, row["id"])
        result["text_length"] = len(row["text_content"])
        alias = _alias_note(conn, citation, row["id"])
        if alias:
            result["matched_by_alias"] = alias

        if include_text:
            text = row["text_content"]
            if len(text) > text_limit:
                result["text"] = text[:text_limit]
                result["text_truncated"] = True
                result["text_remaining"] = len(text) - text_limit
            else:
                result["text"] = text
                result["text_truncated"] = False

        return result
    finally:
        conn.close()


@tool(description="Read opinion text by offset/limit chunks (max 50,000 chars), by paragraph range (paragraphs='17-23'), or by pre-1997 star-page range (star_pages='240-245').", annotations=_READ_ONLY_TOOL)
def get_opinion_text(
    citation: str,
    offset: int = 0,
    limit: int = 10000,
    paragraphs: str | None = None,
    star_pages: str | None = None,
) -> dict:
    """Read opinion text in chunks, or by paragraph/star-page range.

    Use offset/limit to paginate through the full opinion, or pass
    paragraphs (e.g. "17-23", "17", "¶17-¶23") or star_pages (e.g. "240-245")
    to read a targeted slice.

    Args:
        citation: A legal citation like "2024 ND 156".
        offset: Character offset to start reading from (default 0).
        limit: Maximum characters to return (default 10000, max 50000).
        paragraphs: Optional inclusive paragraph range (e.g. "17-23" or "17").
        star_pages: Optional inclusive star-page range for pre-1997 opinions (e.g. "240-245").
    """
    if paragraphs is not None and star_pages is not None:
        return {"error": "Provide at most one of paragraphs or star_pages."}
    limit = min(max(limit, 1), 50000)
    conn = get_connection(DB_PATH, read_only=True)
    try:
        row, err = _opinion_for_citation(conn, citation)
        if err:
            return err

        text = row["text_content"]
        if paragraphs is not None:
            parsed = proofread.parse_range_spec(paragraphs, allow_para_symbol=True)
            if parsed is None:
                return {"error": f"Invalid paragraphs range: {paragraphs!r}. Expected e.g. '17-23' or '17'."}
            sliced = proofread.extract_paragraph_range(text, parsed[0], parsed[1], cap=limit)
            if "error" in sliced:
                sliced["citation"] = citation
                return sliced
            chunk = sliced["text"]
            return {
                "citation": citation,
                "total_length": len(text),
                "offset": sliced["start_offset"],
                "chunk_length": len(chunk),
                "has_more": sliced["truncated"],
                "truncated": sliced["truncated"],
                "paragraphs": paragraphs,
                "paragraphs_returned": sliced["paragraphs_returned"],
                "text": chunk,
            }

        if star_pages is not None:
            parsed = proofread.parse_range_spec(star_pages, allow_star=True)
            if parsed is None:
                return {"error": f"Invalid star_pages range: {star_pages!r}. Expected e.g. '240-245' or '240'."}
            sliced = proofread.extract_star_page_range(text, parsed[0], parsed[1], cap=limit)
            if "error" in sliced:
                sliced["citation"] = citation
                return sliced
            chunk = sliced["text"]
            return {
                "citation": citation,
                "total_length": len(text),
                "offset": sliced["start_offset"],
                "chunk_length": len(chunk),
                "has_more": sliced["truncated"],
                "truncated": sliced["truncated"],
                "star_pages": star_pages,
                "star_pages_returned": sliced["star_pages_returned"],
                "series": sliced["series"],
                "text": chunk,
            }

        chunk = text[offset : offset + limit]

        return {
            "citation": citation,
            "total_length": len(text),
            "offset": offset,
            "chunk_length": len(chunk),
            "has_more": offset + limit < len(text),
            "text": chunk,
        }
    finally:
        conn.close()


@tool(description="Full-text FTS5 search across ND opinions ranked by relevance with snippets. Compact metadata by default (compact=False for full summaries).", annotations=_READ_ONLY_TOOL)
def search_opinions(
    query: str,
    date_from: str | None = None,
    date_to: str | None = None,
    author: str | None = None,
    limit: int = 20,
    compact: bool = True,
) -> list[dict]:
    """Full-text search across all opinions, ranked by relevance with snippets.

    Args:
        query: Search terms (supports AND, OR, NOT, quoted phrases).
        date_from: Filter to opinions filed on or after this date (YYYY-MM-DD).
        date_to: Filter to opinions filed on or before this date (YYYY-MM-DD).
        author: Filter by authoring justice's last name.
        limit: Maximum results to return (default 20, max 50).
        compact: If True (default), return concise metadata and shorter snippets; False returns full opinion summaries.
    """
    limit = min(limit, 50)
    snippet_tokens = 20 if compact else 40
    conn = get_connection(DB_PATH, read_only=True)
    try:
        sql = """
            SELECT o.*, {excerpts}, rank
            FROM opinions_fts
            JOIN opinions o ON o.id = opinions_fts.rowid
            WHERE opinions_fts MATCH ?
        """
        params: list = [_fts(query)]

        if date_from:
            sql += " AND o.date_filed >= ?"
            params.append(date_from)
        if date_to:
            sql += " AND o.date_filed <= ?"
            params.append(date_to)
        if author:
            sql += " AND o.author LIKE ?"
            params.append(f"%{author}%")

        sql += " ORDER BY rank LIMIT ?"
        params.append(limit)

        rows = excerpts.fetch(conn, sql, params, _passage(1, snippet_tokens), table="opinions_fts")

        results = []
        for row in rows:
            cites = _get_citations(conn, row["id"])
            if compact:
                results.append(_compact_opinion_hit(row, cites, row["snippet"]))
            else:
                result = _opinion_summary(row)
                result["citations"] = cites
                result["snippet"] = row["snippet"]
                results.append(result)

        return _cap_response(results)
    finally:
        conn.close()



@tool(description="List ND court opinions filed within a YYYY-MM-DD date range, newest first, optionally filtered by authoring justice.", annotations=_READ_ONLY_TOOL)
def list_opinions_by_date(
    date_from: str,
    date_to: str,
    author: str | None = None,
    limit: int = 50,
) -> list[dict]:
    """List opinions filed within a date range.

    Returns opinions in reverse chronological order.

    Args:
        date_from: Start date (YYYY-MM-DD).
        date_to: End date (YYYY-MM-DD).
        author: Optional filter by authoring justice's last name.
        limit: Maximum results (default 50, max 200).
    """
    limit = min(limit, 200)
    conn = get_connection(DB_PATH, read_only=True)
    try:
        sql = """SELECT * FROM opinions
                 WHERE date_filed >= ? AND date_filed <= ?"""
        params: list = [date_from, date_to]

        if author:
            sql += " AND author LIKE ?"
            params.append(f"%{author}%")

        sql += " ORDER BY date_filed DESC LIMIT ?"
        params.append(limit)

        rows = conn.execute(sql, params).fetchall()

        results = []
        for row in rows:
            result = _opinion_summary(row)
            result["citations"] = _get_citations(conn, row["id"])
            results.append(result)

        return results
    finally:
        conn.close()


@tool(description="Return ND opinion database counts, date range, and corpus freshness. Pass brief=True for a compact Step 0 liveness/freshness check.", annotations=_READ_ONLY_TOOL)
def get_database_stats(brief: bool = False) -> dict:
    """Get summary statistics about the opinion database.

    Args:
        brief: If True, return a compact liveness/freshness payload (version,
            latest opinion date, core counts). Default False returns full stats.
    """
    conn = get_connection(DB_PATH, read_only=True)
    try:
        total = conn.execute("SELECT COUNT(*) as n FROM opinions").fetchone()["n"]
        date_range = conn.execute(
            "SELECT MIN(date_filed) as earliest, MAX(date_filed) as latest FROM opinions"
        ).fetchone()
        citations_count = conn.execute(
            "SELECT COUNT(*) as n FROM citations"
        ).fetchone()["n"]

        if brief:
            try:
                srv_ver = importlib.metadata.version("ndlaw-mcp")
            except Exception:
                srv_ver = "unknown"
            return {
                "server_version": srv_ver,
                "total_opinions": total,
                "total_citations": citations_count,
                "earliest_date": date_range["earliest"],
                "latest_date": date_range["latest"],
                "brief": True,
            }

        top_authors = conn.execute(
            """SELECT author, COUNT(*) as n FROM opinions
               WHERE author IS NOT NULL
               GROUP BY author ORDER BY n DESC LIMIT 15"""
        ).fetchall()

        by_decade = conn.execute(
            """SELECT (CAST(substr(date_filed, 1, 3) AS INTEGER) * 10) || '0s' as decade,
                      COUNT(*) as n
               FROM opinions
               GROUP BY decade ORDER BY decade"""
        ).fetchall()

        # Maintainer-only tables. The distribution build drops them: the
        # served corpus is the court's own text, and where a witness copy of
        # that text was obtained is a development-pipeline fact, not a
        # property of the opinion. Each block below is therefore OPTIONAL —
        # absent table means the key is omitted from the payload entirely,
        # never reported as zero. See scripts/make_release.sh.
        def _optional(sql, one=False):
            try:
                cur = conn.execute(sql)
                return cur.fetchone() if one else cur.fetchall()
            except sqlite3.OperationalError:
                return None

        # Acquisition-source breakdown (dev builds only)
        by_source = _optional(
            """SELECT source_reporter, COUNT(*) as n FROM opinions
               WHERE source_reporter IS NOT NULL AND source_reporter != ''
               GROUP BY source_reporter ORDER BY n DESC"""
        )

        # Correction count (dev builds only)
        corrections_row = _optional("SELECT COUNT(*) as n FROM changelog", one=True)
        corrections = corrections_row["n"] if corrections_row else None

        # Data freshness from provenance (dev builds only)
        last_runs = _optional(
            """SELECT operation, timestamp, rows_affected, notes
               FROM provenance ORDER BY timestamp DESC LIMIT 5"""
        )

        # Quality summary (dev builds only)
        quality = _optional(
            """SELECT AVG(overall_score) as avg_score,
                      MIN(overall_score) as min_score,
                      MAX(overall_score) as max_score
               FROM quality_scores""", one=True
        )

        # Cited-by count
        cited_by_count = conn.execute(
            "SELECT COUNT(*) as n FROM cited_by"
        ).fetchone()["n"]

        # Validation coverage by decade: an opinion counts as validated when
        # its text has been cross-checked against a named authority
        # (cross_checked), found divergent and fixed (corrected), or accepted
        # as the only obtainable source with that limitation recorded
        # (single_source_accepted). See ndlaw_mcp/validation_status.py.
        validated_by_decade = None
        try:
            validated_by_decade = conn.execute(
                """SELECT (CAST(substr(o.date_filed, 1, 3) AS INTEGER) * 10) || '0s' AS decade,
                          COUNT(*) AS total,
                          SUM(CASE WHEN v.crosscheck_state IN
                              ('cross_checked', 'corrected', 'single_source_accepted')
                              THEN 1 ELSE 0 END) AS validated
                   FROM opinions o
                   LEFT JOIN validation_status v ON v.opinion_id = o.id
                   GROUP BY decade ORDER BY decade"""
            ).fetchall()
        except sqlite3.OperationalError:
            pass  # validation_status not present in this DB build

        stats = {
            "total_opinions": total,
            "total_citations": citations_count,
            "cited_by_links": cited_by_count,
            "earliest": date_range["earliest"],
            "latest": date_range["latest"],
            "top_authors": [
                {"author": r["author"], "count": r["n"]} for r in top_authors
            ],
            "by_decade": [
                {"decade": r["decade"], "count": r["n"]} for r in by_decade
            ],
        }

        # Optional maintainer-only sections. A key is present only when the
        # build it came from actually carries the table; a distribution build
        # omits the key rather than reporting an empty or zero value.
        if validated_by_decade:
            stats["validated_by_decade"] = [
                {"decade": r["decade"], "total": r["total"],
                 "validated": r["validated"],
                 "pct": round(100.0 * r["validated"] / r["total"], 1) if r["total"] else 0.0}
                for r in validated_by_decade
            ]
        if by_source:
            stats["by_source"] = [
                {"source": r["source_reporter"], "count": r["n"]} for r in by_source
            ]
        if corrections is not None:
            stats["corrections_applied"] = corrections
        if quality is not None and quality["avg_score"] is not None:
            stats["quality"] = {
                "avg_score": round(quality["avg_score"], 1),
                "min_score": quality["min_score"],
                "max_score": quality["max_score"],
            }
        if last_runs:
            stats["recent_pipeline_runs"] = [
                {"operation": r["operation"], "timestamp": r["timestamp"],
                 "rows_affected": r["rows_affected"], "notes": r["notes"]}
                for r in last_runs
            ]
        # Which file answers for each primary-law corpus, and whether the
        # N.D.C.C. corpus is point-in-time (dated versions) or a single
        # snapshot. Basename only: a path is a deployment fact, not data.
        stats["corpora"] = _corpora_stats()
        return stats
    finally:
        conn.close()


def _corpora_stats() -> dict:
    out: dict = {}
    for name, info in corpus.served_corpus_files().items():
        if not info["exists"]:
            continue
        entry: dict = {"file": info["path"].name, "derived": info["derived"]}
        try:
            c = sqlite3.connect(f"file:{info['path']}?mode=ro", uri=True)
            try:
                entry["provisions"] = c.execute("SELECT COUNT(*) FROM provisions").fetchone()[0]
                entry["versions"] = c.execute("SELECT COUNT(*) FROM provision_versions").fetchone()[0]
                entry["multi_version_provisions"] = c.execute(
                    "SELECT COUNT(*) FROM (SELECT provision_id FROM provision_versions "
                    "GROUP BY provision_id HAVING COUNT(*) > 1)").fetchone()[0]
                entry["earliest_version_start"] = c.execute(
                    "SELECT MIN(effective_start) FROM provision_versions WHERE effective_start IS NOT NULL").fetchone()[0]
            finally:
                c.close()
        except sqlite3.Error:
            pass
        entry["point_in_time"] = entry.get("multi_version_provisions", 0) > 0
        out[name] = entry
    # Session laws: acts are dated events, not versioned provisions, so the
    # block reports its own counts. Omitted when the file is not installed.
    sl_path = sl_corpus.resolve_sl_db_path()
    if sl_path.exists():
        try:
            c = sqlite3.connect(f"file:{sl_path}?mode=ro", uri=True)
            try:
                one = lambda q: c.execute(q).fetchone()[0]
                out["sl"] = {
                    "file": sl_path.name,
                    "sessions": one("SELECT COUNT(*) FROM sl_sessions"),
                    "chapters": one("SELECT COUNT(*) FROM sl_chapters"),
                    "chapters_with_detail": one("SELECT COUNT(*) FROM sl_chapters WHERE detail='full'"),
                    "detail_from": one("SELECT MIN(year) FROM sl_sessions WHERE detail='full'"),
                    "earliest_session": one("SELECT MIN(year) FROM sl_sessions"),
                    "latest_session": one("SELECT session FROM sl_sessions ORDER BY year DESC, session DESC LIMIT 1"),
                    "act_sections": one("SELECT COUNT(*) FROM sl_sections"),
                    "sections_affected_rows": one("SELECT COUNT(*) FROM sl_affected"),
                }
            finally:
                c.close()
        except sqlite3.Error:
            pass
    return out


def _justice_surname(conn, name: str) -> str | None:
    """The surname the voting records use for a justice named any usual way
    ('Justice Tufte', 'Jerod Tufte', 'Tufte, J.'), or None when no record has it.
    An unmatched name used to come back as a justice with zero cases."""
    words = re.findall(r"[^\W\d_][\w'’\-]*", name)
    words = [x for x in words if len(x) > 1
             and x.lower() not in {"justice", "chief", "judge", "hon", "jr", "sr", "cj", "ii", "iii"}]
    for cand in reversed(words):
        row = conn.execute(
            "SELECT j.value FROM opinions o, json_each(o.all_justices) j "
            "WHERE o.all_justices LIKE ? AND lower(j.value) = lower(?) LIMIT 1",
            (f"%{cand}%", cand)).fetchone()
        if row:
            return row[0]
    return None


@tool(description="Look up ND Supreme Court justice tenure, opinion counts, or who sat on a specific case or date range.", annotations=_READ_ONLY_TOOL)
def justice_info(
    justice: str,
    citation: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
) -> dict:
    """Get justice information — voting record for a specific case, or
    aggregate statistics across cases.

    If citation is provided, returns the voting record for that opinion.
    Otherwise, returns aggregate stats (authorship count, dissent rate, etc.)
    for the justice across all cases (optionally filtered by date range).
    ``dissent`` counts full dissents plus dissents in part (broken out as
    ``dissent_full`` / ``dissent_in_part``); ``concurring`` includes special
    concurrences and concurrences in the result (also broken out).
    ``plurality`` counts votes joining a lead opinion that commanded no
    majority of the panel; they are not included in ``majority``.

    Only covers opinions from 1997–present (neutral-cite era with voting data).

    Args:
        justice: Justice's last name (e.g., "Tufte", "Crothers").
        citation: Optional citation for a specific opinion's voting record.
        date_from: Optional start date (YYYY-MM-DD) for aggregate stats.
        date_to: Optional end date (YYYY-MM-DD) for aggregate stats.
    """
    import json as _json

    conn = get_connection(DB_PATH, read_only=True)
    try:
        # Single-opinion voting record
        if citation:
            row, err = _opinion_for_citation(conn, citation)
            if err:
                return err

            return {
                "citation": citation,
                "case_name": row["case_name"],
                "date_filed": row["date_filed"],
                "author": row["author"],
                "unanimous": bool(row["unanimous"]) if row["unanimous"] is not None else None,
                "justices": _json.loads(row["all_justices"]) if row["all_justices"] else None,
                "voting_record": _json.loads(row["voting_record"]) if row["voting_record"] else None,
            }

        justice = _justice_surname(conn, justice)
        if justice is None:
            return {"error": "No justice by that name is in the voting records. "
                             "Give the last name, for example 'Tufte'."}

        # Aggregate stats
        sql = """SELECT voting_record, author, date_filed FROM opinions
                 WHERE all_justices LIKE ?"""
        params: list = [f"%{justice}%"]

        if date_from:
            sql += " AND date_filed >= ?"
            params.append(date_from)
        if date_to:
            sql += " AND date_filed <= ?"
            params.append(date_to)

        rows = conn.execute(sql, params).fetchall()
        return {"justice": justice, **_tally_votes(rows, justice)}
    finally:
        conn.close()


# Stored voting_record labels (panel_extract) → justice_info buckets. The
# aggregate once compared against "dissent", a label the corpus never uses,
# so every justice reported 0 dissents; the concurring variants fell into no
# bucket at all. `plurality` (JT 2026-10-25) is its own bucket, never counted
# as a majority vote: the lead opinion it joined spoke for no majority.
_VOTE_BUCKETS = {
    "majority": "majority",
    "plurality": "plurality",
    "dissenting": "dissent",
    "concurring_and_dissenting": "dissent_in_part",
    "concurring": "concurring",
    "concurring_specially": "concurring",
    "concurring_in_result": "concurring",
    "separate": "separate",
}


def _tally_votes(rows, justice: str) -> dict:
    """Aggregate one justice's votes over opinion rows carrying
    ``voting_record`` (JSON) and ``author``.

    ``dissent`` counts full dissents plus dissents in part;
    ``dissent_in_part`` breaks out the latter. Labels outside
    ``_VOTE_BUCKETS`` land in ``other`` rather than vanishing.
    """
    import json as _json

    counts = {"majority": 0, "plurality": 0, "dissent_full": 0, "dissent_in_part": 0,
              "concurring": 0, "concurring_in_result": 0,
              "concurring_specially": 0, "separate": 0, "other": 0}
    total = authored = 0
    key = justice.lower()
    for row in rows:
        vr = _json.loads(row["voting_record"]) if row["voting_record"] else {}
        vote = next((v for name, v in vr.items() if name.lower() == key), None)
        if vote is None:
            continue
        total += 1
        bucket = _VOTE_BUCKETS.get(vote)
        if bucket == "dissent":
            counts["dissent_full"] += 1
        elif bucket is None:
            counts["other"] += 1
        else:
            counts[bucket] += 1
            if vote in ("concurring_in_result", "concurring_specially"):
                counts[vote] += 1
        if row["author"] and row["author"].lower() == key:
            authored += 1

    dissent = counts["dissent_full"] + counts["dissent_in_part"]
    return {
        "cases_participated": total,
        "authored": authored,
        "majority": counts["majority"],
        "plurality": counts["plurality"],
        "dissent": dissent,
        "dissent_full": counts["dissent_full"],
        "dissent_in_part": counts["dissent_in_part"],
        "concurring": counts["concurring"],
        "concurring_specially": counts["concurring_specially"],
        "concurring_in_result": counts["concurring_in_result"],
        "separate": counts["separate"],
        "other": counts["other"],
        "dissent_rate": round(dissent / total, 3) if total else 0,
    }


@tool(description="Find ND opinions by case-type classification (e.g. criminal, civil, family, administrative) with optional date range.", annotations=_READ_ONLY_TOOL)
def search_by_case_type(
    case_type: str,
    date_from: str | None = None,
    date_to: str | None = None,
    limit: int = 30,
) -> list[dict]:
    """Search opinions by case type classification.

    Case types include values like 'Appeal - Criminal - Misc. Felony',
    'Appeal - Civil - Constitutional Law', 'Original Jurisdiction', etc.
    Partial matches are supported.

    Args:
        case_type: Case type to search for (partial match, case-insensitive).
        date_from: Optional start date (YYYY-MM-DD).
        date_to: Optional end date (YYYY-MM-DD).
        limit: Maximum results (default 30, max 100).
    """
    limit = min(limit, 100)
    conn = get_connection(DB_PATH, read_only=True)
    try:
        sql = "SELECT * FROM opinions WHERE case_type LIKE ?"
        params: list = [f"%{case_type}%"]

        if date_from:
            sql += " AND date_filed >= ?"
            params.append(date_from)
        if date_to:
            sql += " AND date_filed <= ?"
            params.append(date_to)

        sql += " ORDER BY date_filed DESC LIMIT ?"
        params.append(limit)

        rows = conn.execute(sql, params).fetchall()
        results = []
        for row in rows:
            result = _opinion_summary(row)
            result["citations"] = _get_citations(conn, row["id"])
            results.append(result)
        return results
    finally:
        conn.close()


@tool(description="Find ND opinions that cite a given opinion, newest first (citation graph inbound links).", annotations=_READ_ONLY_TOOL)
def get_citing_opinions(citation: str, limit: int = 20) -> list[dict]:
    """Find opinions that cite a given opinion.

    Returns opinions that reference the given citation in their text,
    ordered by date (newest first). Requires citation extraction to have
    been run (python -m ndlaw_mcp.cite_extract).

    Args:
        citation: A legal citation like "2024 ND 156" or "585 N.W.2d 129".
        limit: Maximum results (default 20, max 100).
    """
    limit = min(limit, 100)
    conn = get_connection(DB_PATH, read_only=True)
    try:
        row, err = _opinion_for_citation(conn, citation)
        if err:
            # raised, not returned: this tool's schema is a list, and a client
            # that checks the schema rejects an error dict
            raise ToolError(err["error"] + "".join(
                f" [{c['case_name']}: {', '.join(c['citations'])}]"
                for c in err.get("candidates", ())))
        cited_id = row["id"]

        # Get citing opinions via cited_by
        citing_rows = conn.execute(
            """SELECT o.*, cb.citation as matched_citation
               FROM cited_by cb
               JOIN opinions o ON o.id = cb.citing_opinion_id
               WHERE cb.cited_opinion_id = ?
               ORDER BY o.date_filed DESC
               LIMIT ?""",
            (cited_id, limit),
        ).fetchall()

        results = []
        for r in citing_rows:
            result = _opinion_summary(r)
            result["citations"] = _get_citations(conn, r["id"])
            result["matched_citation"] = r["matched_citation"]
            results.append(result)

        return results
    finally:
        conn.close()


@tool(description="Verify an ND case citation or case name, returning canonical name, Redbook-ordered parallel cites, name-drift check, and writing attribution for pinpoint ¶.", annotations=_READ_ONLY_TOOL)
def verify_citation(
    query: str | None = None,
    expected_case_name: str | None = None,
    citation: str | None = None,
) -> dict:
    """Verify a citation or case name and return its canonical form.

    Confirms the case exists and returns the exact case name, filing date,
    authoring justice, and the full parallel-cite set in Redbook order, plus a
    ready-to-paste formatted citation. Catches wrong volume/page, wrong year,
    and name drift. If expected_case_name is supplied alongside a citation, the
    name as-written is compared to the canonical name and any drift is flagged.

    Args:
        query: A citation ("2024 ND 156", "585 N.W.2d 129") or a case name.
        expected_case_name: Optional — the case name as it appears in the draft,
            to check against the canonical name for drift.
    """
    query = query if query is not None else citation
    if not query:
        return {"found": False, "error": "Provide `query` (or `citation`)."}
    conn = get_connection(DB_PATH, read_only=True)
    try:
        row, matched_by, candidates = _resolve_opinion(conn, query, name_hint=expected_case_name)
        if row is None:
            result = {"found": False, "query": query}
            if candidates:
                result["error"] = "Ambiguous — multiple opinions match."
                result["candidates"] = candidates
            else:
                result["error"] = f"No opinion found for: {query}"
            return result

        result = {"found": True, "matched_by": matched_by}
        result.update(_cite_payload(conn, row))
        alias = _alias_note(conn, query, row["id"])
        if alias:
            result["matched_by"] = "citation_alias"
            result["alias"] = alias

        if expected_case_name:
            result["expected_case_name"] = expected_case_name
            result["name_matches"] = proofread.names_match(
                expected_case_name, row["case_name"]
            )
            result["name_similarity"] = proofread.name_similarity(
                expected_case_name, row["case_name"]
            )
        pin_para = proofread.extract_pinpoint_paragraph(query)
        if pin_para is not None:
            for pnum, pos in proofread.paragraph_markers(row["text_content"]):
                if pnum == pin_para:
                    result["pinpoint_paragraph"] = pin_para
                    result["writing"] = proofread.attribute_writing(row["text_content"], pos)
                    break
        return result
    finally:
        conn.close()


@tool(description="Return all parallel citations for an ND case in Redbook order (neutral, N.D., N.W./2d/3d), keeping synthetic pre-1997 cites separate.", annotations=_READ_ONLY_TOOL)
def get_parallel_citations(citation: str) -> dict:
    """Return the complete parallel-cite set for a case, in Redbook order.

    Feed any one citation (or a case name) and get every known parallel cite so
    a draft's missing neutral or N.W. parallel can be auto-filled. Synthetic
    back-assigned [YYYY ND nnn] identifiers for pre-1997 opinions are returned
    separately and never folded into the formatted citation.

    Args:
        citation: Any citation ("44 N.W. 301", "1 N.D. 1") or a case name.
    """
    conn = get_connection(DB_PATH, read_only=True)
    try:
        row, _matched_by, candidates = _resolve_opinion(conn, citation)
        if row is None:
            result = {"found": False, "query": citation}
            if candidates:
                result["error"] = "Ambiguous — multiple opinions match."
                result["candidates"] = candidates
            else:
                result["error"] = f"No opinion found for: {citation}"
            return result
        result = {"found": True}
        result.update(_cite_payload(conn, row))
        return result
    finally:
        conn.close()


@tool(description="Verify a quoted passage against an ND opinion verbatim (modulo typography/marked alterations), returning pinpoint ¶, word diff, and writing attribution.", annotations=_READ_ONLY_TOOL)
def verify_quotation(citation: str, quote: str) -> dict:
    """Confirm a quoted passage appears verbatim in a case, with pinpoint ¶.

    Locates the quote in the opinion text. Differences in whitespace, curly vs.
    straight quotes, and dash style are treated as still-verbatim. So are the
    writer's marked alterations: a bracketed letter for a change of case
    ("[O]nly") and an ellipsis for omitted words, listed in `alterations`.
    `spacing_differs` marks a match that differs only in spacing, usually a
    space lost in the stored text. Dropped, changed, or inserted words are
    flagged with a word-level diff and the closest actual text. Returns the pinpoint paragraph (¶) when the opinion
    carries paragraph markers (generally 1997+ opinions).

    Args:
        citation: A citation or case name identifying the opinion.
        quote: The quoted passage attributed to the case.
    """
    conn = get_connection(DB_PATH, read_only=True)
    try:
        row, matched_by, candidates = _resolve_opinion(conn, citation)
        if row is None:
            result = {"found_opinion": False, "query": citation}
            if candidates:
                result["error"] = "Ambiguous — multiple opinions match."
                result["candidates"] = candidates
            else:
                result["error"] = f"No opinion found for: {citation}"
            return result

        cite_rows = _citation_rows(conn, row["id"])
        located = proofread.locate_quote(row["text_content"], quote, cite_rows)
        primary = proofread.primary_cite(cite_rows)
        result = {
            "found_opinion": True,
            "matched_by": matched_by,
            "case_name": row["case_name"],
            "primary_citation": primary,
        }
        result.update(located)
        if located.get("char_start") is not None:
            result["writing"] = proofread.attribute_writing(
                row["text_content"], located["char_start"]
            )
        suffix = proofread.pinpoint_suffix(located)
        if suffix and primary:
            result["pinpoint"] = f"{primary}, {suffix}"
        rep = proofread.reporter_pinpoint(
            cite_rows, located.get("reporter_page"),
            located.get("reporter_page_2"), row["text_content"])
        if rep:
            result["reporter_pinpoint"] = rep
        if located.get("in_footnote") and located.get("paragraph") is None:
            result["paragraph_note"] = (
                f"Quote is in footnote {located['footnote']}, whose call site "
                "could not be recovered from the stored text; cite n."
                f"{located['footnote']} (paragraph unavailable)."
            )
        elif located.get("paragraph") is None and not located.get("in_footnote"):
            result["paragraph_note"] = (
                "No paragraph markers in this opinion (typical of pre-1997 "
                "text); pinpoint by ¶ is unavailable."
            )
        return result
    finally:
        conn.close()


PINPOINT_MAX_RANGE = 20  # longer stretches belong to get_opinion_text(paragraphs=...)


def _pinpoint_range(text: str, primary: str | None, para_range: tuple[int, int], base: dict) -> dict:
    """get_pinpoint for an inclusive ¶ range: each ¶ with its text and writing."""
    markers = proofread.paragraph_markers(text)
    if not markers:
        base["error"] = ("No paragraph markers in this opinion (typical of "
                         "pre-1997 text); cannot pinpoint by ¶.")
        return base
    first, last = para_range
    entries, missing = [], []
    for n in range(first, last + 1):
        extracted = proofread.extract_paragraph(text, n)
        if extracted is None:
            missing.append(n)
            continue
        para_text, truncated = extracted
        offset = next((pos for num, pos in markers if num == n), None)
        e = {"paragraph": n, "text": para_text, "truncated": truncated}
        if offset is not None:
            e["writing"] = proofread.attribute_writing(text, offset)
        entries.append(e)
    if not entries:
        nums = [num for num, _ in markers]
        base["error"] = f"Paragraph range ¶{first}-¶{last} not found."
        base["available_range"] = [min(nums), max(nums)]
        return base
    lo, hi = entries[0]["paragraph"], entries[-1]["paragraph"]
    suffix = f"¶ {lo}" if lo == hi else f"¶¶ {lo}-{hi}"
    base.update({
        "paragraph_range": [first, last],
        "pinpoint": f"{primary}, {suffix}" if primary else None,
        "paragraphs": entries,
    })
    if missing:
        base["paragraphs_not_found"] = missing
    return base

@tool(description="Resolve an ND opinion pinpoint: paragraph number or range ('16-18') to text, or quote to pinpoint ¶, with separate-writing attribution. Read adjacent ¶¶ as one range; longer stretches: get_opinion_text(paragraphs=...). Accepts citation or query.", annotations=_READ_ONLY_TOOL)
def get_pinpoint(
    citation: str | None = None,
    paragraph: int | str | None = None,
    quote: str | None = None,
    query: str | None = None,
) -> dict:
    """Resolve a pinpoint: paragraph number → its text, or quote → its ¶.

    Provide exactly one of `paragraph` or `quote`. With `paragraph`, returns
    that ¶'s text and a pinpoint cite. With `quote`, locates the passage and
    returns the ¶ it lives in (with verbatim status). Paragraph pinpoints
    require ¶ markers, present on most 1997+ opinions but not pre-1997 text.

    `paragraph` also takes an inclusive range ("16-18", "¶16-¶18"), at most
    PINPOINT_MAX_RANGE paragraphs: the answer then lists each ¶ with its own
    text and writing attribution (a range can cross from the majority into a
    separate writing), plus one pinpoint for the whole range. Models were
    reading adjacent ¶¶ one call at a time (2026-12 transcripts: 312 of 1,537
    requested ¶¶ sat next to another request), and they reach for this tool,
    not get_opinion_text, to read paragraphs.

    Args:
        citation: A citation or case name identifying the opinion.
        paragraph: Paragraph number (e.g. 5 for ¶ 5) or range (e.g. "16-18").
        quote: A quoted passage whose paragraph should be located.
    """
    citation = citation if citation is not None else query
    if not citation:
        return {"error": "Provide `citation` (or `query`)."}
    if (paragraph is None) == (quote is None):
        return {"error": "Provide exactly one of `paragraph` or `quote`."}
    para_range = None
    if isinstance(paragraph, str):
        parsed = proofread.parse_range_spec(paragraph, allow_para_symbol=True)
        if parsed is None:
            return {"error": f"Invalid paragraph: {paragraph!r}. Expected e.g. 5 or '16-18'."}
        if parsed[0] == parsed[1]:
            paragraph = parsed[0]
        elif parsed[1] - parsed[0] + 1 > PINPOINT_MAX_RANGE:
            return {"error": (
                f"Range ¶{parsed[0]}-¶{parsed[1]} is longer than {PINPOINT_MAX_RANGE} paragraphs; "
                f"use get_opinion_text(paragraphs='{parsed[0]}-{parsed[1]}').")}
        else:
            para_range = parsed

    conn = get_connection(DB_PATH, read_only=True)
    try:
        row, matched_by, candidates = _resolve_opinion(conn, citation)
        if row is None:
            result = {"found_opinion": False, "query": citation}
            if candidates:
                result["error"] = "Ambiguous — multiple opinions match."
                result["candidates"] = candidates
            else:
                result["error"] = f"No opinion found for: {citation}"
            return result

        text = row["text_content"]
        cite_rows = _citation_rows(conn, row["id"])
        primary = proofread.primary_cite(cite_rows)
        base = {
            "found_opinion": True,
            "matched_by": matched_by,
            "case_name": row["case_name"],
            "primary_citation": primary,
        }

        if para_range is not None:
            return _pinpoint_range(text, primary, para_range, base)

        if paragraph is not None:
            extracted = proofread.extract_paragraph(text, paragraph)
            if extracted is None:
                if not proofread.paragraph_markers(text):
                    base["error"] = (
                        "No paragraph markers in this opinion (typical of "
                        "pre-1997 text); cannot pinpoint by ¶."
                    )
                else:
                    base["error"] = f"Paragraph ¶{paragraph} not found."
                return base
            para_text, truncated = extracted
            para_offset = next(
                (pos for num, pos in proofread.paragraph_markers(text) if num == paragraph),
                None,
            )
            base.update({
                "paragraph": paragraph,
                "pinpoint": f"{primary}, ¶ {paragraph}" if primary else None,
                "text": para_text,
                "truncated": truncated,
            })
            if para_offset is not None:
                base["writing"] = proofread.attribute_writing(text, para_offset)
            return base

        located = proofread.locate_quote(text, quote, cite_rows)
        base.update(located)
        if located.get("char_start") is not None:
            base["writing"] = proofread.attribute_writing(text, located["char_start"])
        suffix = proofread.pinpoint_suffix(located)
        if suffix and primary:
            base["pinpoint"] = f"{primary}, {suffix}"
        rep = proofread.reporter_pinpoint(
            cite_rows, located.get("reporter_page"),
            located.get("reporter_page_2"), text)
        if rep:
            base["reporter_pinpoint"] = rep
        para = located.get("paragraph")
        if para is not None:
            extracted = proofread.extract_paragraph(text, para)
            if extracted is not None:
                base["paragraph_text"], base["paragraph_truncated"] = extracted
        return base
    finally:
        conn.close()


def _scan_treatment(conn, cited_oid: int, scan_limit: int):
    """Scan opinions citing ``cited_oid`` for sentence-local treatment signals.

    Shared by check_treatment and detect_overruled_in_draft. Returns
    ``(total_citing, scanned, signal_counts, entries)`` where each entry has the
    citing case/cite/date, paragraph, citing context, and conservative signal.
    """
    total = conn.execute(
        "SELECT COUNT(*) AS n FROM cited_by WHERE cited_opinion_id = ?",
        (cited_oid,),
    ).fetchone()["n"]
    # Every string the citing opinions may print for this case: its parallel
    # cites, and the text jetcite recorded at each citing site (the older
    # opinions space the reporter, "58 N. W. 454", which no stored cite does).
    own_cites = _get_citations(conn, cited_oid)
    as_printed: dict[int, set[str]] = {}
    if own_cites:
        for t in conn.execute(
                f"SELECT opinion_id, raw_text FROM text_citations "
                f"WHERE normalized IN ({','.join('?' * len(own_cites))})", own_cites):
            as_printed.setdefault(t["opinion_id"], set()).add(t["raw_text"])
    citing_rows = conn.execute(
        """SELECT o.id, o.case_name, o.date_filed, o.text_content,
                  cb.citation AS matched_citation,
                  (SELECT c.citation FROM citations c
                    WHERE c.opinion_id = o.id AND c.is_primary = 1
                    ORDER BY c.id LIMIT 1) AS citing_primary
           FROM cited_by cb
           JOIN opinions o ON o.id = cb.citing_opinion_id
           WHERE cb.cited_opinion_id = ?
           ORDER BY o.date_filed DESC
           LIMIT ?""",
        (cited_oid, scan_limit),
    ).fetchall()

    entries = []
    counts = {memo.NEGATIVE: 0, memo.DISTINGUISHED: 0,
              memo.POSITIVE: 0, memo.NEUTRAL: 0, memo.NOT_READ: 0}
    for r in citing_rows:
        ctx = memo.strongest_context(
            r["text_content"],
            [r["matched_citation"], *own_cites, *sorted(as_printed.get(r["id"], ()))])
        context, signal = ctx["context"], ctx["signal"]
        counts[signal] += 1
        entries.append({
            # the citing opinion's own cite; `cited_as` is the string it used
            # for the target (corpus report b63bcdd6f60d, 2026-12-10: this
            # field used to carry the target's cite, e.g. 2025 ND 189 for
            # State v. Bartlette, 2026 ND 161)
            "citing_case": r["case_name"],
            "citing_citation": r["citing_primary"],
            "cited_as": r["matched_citation"],
            "date_filed": r["date_filed"],
            "paragraph": ctx["paragraph"],
            "context": context,
            "signal": signal,
            "mentions": ctx["mentions"],
        })
    return total, len(citing_rows), counts, entries


@tool(description="Scan citing ND opinions for sentence-local negative/positive treatment signals (overruled, distinguished, followed, etc.) with verbatim context.", annotations=_READ_ONLY_TOOL)
def check_treatment(citation: str, limit: int = 50, scan_limit: int = 300) -> dict:
    """Citator: how later opinions have treated a case (KeyCite/Shepard's-style).

    Aggregates opinions citing the target and reads EVERY place each one cites
    it, returning the passage with the strongest signal, its paragraph, and a
    CONSERVATIVE, NON-AUTHORITATIVE treatment signal scanned from that passage
    alone. A citing opinion whose citation could not be found in its stored
    text is reported as "not read", never as neutral. Possible-negative and
    distinguished items are surfaced first so they are never truncated away.

    IMPORTANT: signals are heuristic — a citing sentence may use a treatment
    word about a different case. This is NOT a "still good law" verdict. Always
    read the returned sentence and the full citing opinion before relying on it.

    Args:
        citation: A citation or case name identifying the case to check.
        limit: Max citing entries to return (default 50, max 200).
        scan_limit: Max (most-recent) citing opinions to scan for signals
            (default 300) — counts are reported over the scanned set.
    """
    limit = min(limit, 200)
    conn = get_connection(DB_PATH, read_only=True)
    try:
        row, matched_by, candidates = _resolve_opinion(conn, citation)
        if row is None:
            result = {"found": False, "query": citation}
            if candidates:
                result["error"] = "Ambiguous — multiple opinions match."
                result["candidates"] = candidates
            else:
                result["error"] = f"No opinion found for: {citation}"
            return result

        total, scanned, counts, entries = _scan_treatment(conn, row["id"], scan_limit)

        # Stable: newest-first within each signal bucket, negatives surfaced first.
        entries.sort(key=lambda e: e["date_filed"] or "", reverse=True)
        entries.sort(key=lambda e: memo.SIGNAL_ORDER[e["signal"]])

        return {
            "found": True,
            "matched_by": matched_by,
            "case_name": row["case_name"],
            "primary_citation": proofread.primary_cite(_citation_rows(conn, row["id"])),
            "total_citing": total,
            "scanned": scanned,
            "signal_counts": counts,
            "citations": entries[:limit],
            "returned": min(limit, len(entries)),
            "note": (
                "Treatment signals are heuristic and sentence-local, NOT a "
                "still-good-law verdict. A citing sentence may use a treatment "
                "word about a different case. Read each sentence — and the full "
                "citing opinion — before relying on it. Possible-negative and "
                "distinguished items are listed first."
            ),
        }
    finally:
        conn.close()


@tool(description="List all authorities cited by an ND opinion: ND cases, N.D.C.C. statutes, court rules, constitution, and admin code.", annotations=_READ_ONLY_TOOL)
def get_cited_authorities(citation: str) -> dict:
    """Outbound authorities a case relies on, grouped by type.

    Maps the authority graph around a case: cited cases (in-corpus ND opinions
    resolved to name/date/oid; others with a source URL), statutes (N.D.C.C.),
    court rules, constitutional provisions, and regulations — each with an
    official-source link where available.

    Args:
        citation: A citation or case name identifying the opinion.
    """
    conn = get_connection(DB_PATH, read_only=True)
    try:
        row, matched_by, candidates = _resolve_opinion(conn, citation)
        if row is None:
            result = {"found": False, "query": citation}
            if candidates:
                result["error"] = "Ambiguous — multiple opinions match."
                result["candidates"] = candidates
            else:
                result["error"] = f"No opinion found for: {citation}"
            return result

        tcs = conn.execute(
            """SELECT normalized, cite_type, jurisdiction, raw_text, url
               FROM text_citations WHERE opinion_id = ?
               ORDER BY cite_type, jurisdiction, normalized""",
            (row["id"],),
        ).fetchall()

        other_cases, statutes, court_rules, constitution, regulations = (
            [], [], [], [], []
        )
        other: dict[str, list[dict]] = {}   # any other cite_type, under its own name
        # Resolved in-corpus cases are deduped by opinion id: a case cited by
        # both its neutral and N.W. parallel is ONE authority, not two. The
        # canonical `cite` prefers the neutral form; the rest go in
        # `parallel_cites`. The subject opinion's own id is excluded (a case is
        # not an authority it cites).
        cases_by_oid: dict[int, dict] = {}
        cases_order: list[dict] = []
        for t in tcs:
            entry = {"cite": t["normalized"], "url": t["url"]}
            if t["cite_type"] == "case":
                resolved = conn.execute(
                    """SELECT o.id, o.case_name, o.date_filed
                       FROM citations c JOIN opinions o ON o.id = c.opinion_id
                       WHERE c.citation = ?""",
                    (t["normalized"],),
                ).fetchone()
                if resolved:
                    roid = resolved["id"]
                    if roid == row["id"]:
                        continue
                    d = cases_by_oid.get(roid)
                    if d is None:
                        d = {
                            "case_name": resolved["case_name"],
                            "date_filed": resolved["date_filed"],
                            "oid": roid,
                            "url": t["url"],
                            "_cites": [],
                        }
                        cases_by_oid[roid] = d
                        cases_order.append(d)
                    if t["normalized"] not in d["_cites"]:
                        d["_cites"].append(t["normalized"])
                else:
                    other_cases.append({**entry, "jurisdiction": t["jurisdiction"]})
            elif t["cite_type"] == "statute":
                statutes.append(entry)
            elif t["cite_type"] == "court_rule":
                court_rules.append(entry)
            elif t["cite_type"] == "constitution":
                constitution.append(entry)
            elif t["cite_type"] == "regulation":
                regulations.append(entry)
            else:
                other.setdefault(t["cite_type"], []).append(entry)

        # Finalize deduped cases: canonical cite (neutral preferred) + parallels.
        def _is_neutral(cite: str) -> bool:
            parts = cite.split()
            return len(parts) >= 3 and parts[1] == "ND" and parts[0].isdigit()

        cases = []
        for d in cases_order:
            cites = d.pop("_cites")
            neutral = [x for x in cites if _is_neutral(x)]
            canonical = neutral[0] if neutral else cites[0]
            d["cite"] = canonical
            d["parallel_cites"] = [x for x in cites if x != canonical]
            cases.append(d)

        return {
            "found": True,
            "matched_by": matched_by,
            "case_name": row["case_name"],
            "primary_citation": proofread.primary_cite(_citation_rows(conn, row["id"])),
            "counts": {
                "in_corpus_cases": len(cases),
                "other_cases": len(other_cases),
                "statutes": len(statutes),
                "court_rules": len(court_rules),
                "constitution": len(constitution),
                "regulations": len(regulations),
                **{k: len(v) for k, v in other.items()},
            },
            "nd_cases": cases,
            "other_cases": other_cases,
            "statutes": statutes,
            "court_rules": court_rules,
            "constitution": constitution,
            "regulations": regulations,
            "other_authorities": other,
        }
    finally:
        conn.close()


@tool(description="Return a structured overview of an ND opinion: metadata, parallel cites, disposition, voting record, syllabus/highlight, and citation counts.", annotations=_READ_ONLY_TOOL)
def case_summary(citation: str) -> dict:
    """One-call bench-memo front matter for a case.

    Returns name, full caption, all parallel cites (Redbook-ordered; synthetic
    [YYYY ND nnn] separate), date, author, panel, voting record, disposition,
    paragraph count, syllabus points (pre-1953), and citation-graph counts.
    `disposition` and `syllabus_points` are DERIVED/heuristic — verify against
    the opinion.

    Args:
        citation: A citation or case name identifying the opinion.
    """
    import json as _json

    conn = get_connection(DB_PATH, read_only=True)
    try:
        row, matched_by, candidates = _resolve_opinion(conn, citation)
        if row is None:
            result = {"found": False, "query": citation}
            if candidates:
                result["error"] = "Ambiguous — multiple opinions match."
                result["candidates"] = candidates
            else:
                result["error"] = f"No opinion found for: {citation}"
            return result

        oid = row["id"]
        text = row["text_content"]
        cite_rows = _citation_rows(conn, oid)
        ordered, synthetic = proofread.order_citations(cite_rows)
        para_count = len(proofread.paragraph_markers(text))

        cited_out = conn.execute(
            "SELECT COUNT(*) AS n FROM cited_by WHERE citing_opinion_id = ?", (oid,)
        ).fetchone()["n"]
        cited_by_n = conn.execute(
            "SELECT COUNT(*) AS n FROM cited_by WHERE cited_opinion_id = ?", (oid,)
        ).fetchone()["n"]

        return {
            "found": True,
            "matched_by": matched_by,
            "case_name": row["case_name"],
            "case_name_full": row["case_name_full"],
            "date_filed": row["date_filed"],
            **({"date_rehearing": _col(row, "date_rehearing")}
               if _col(row, "date_rehearing") else {}),
            **_add_modified({}, row),
            "author": row["author"],
            "per_curiam": bool(row["per_curiam"]),
            "court": row["court"],
            "docket_number": row["docket_number"],
            "case_type": row["case_type"],
            "cites_redbook": [
                {"cite": r["citation"], "reporter": r["reporter"],
                 "is_primary": bool(r["is_primary"])}
                for r in ordered
            ],
            "synthetic_cites": synthetic,
            "formatted": proofread.format_redbook(row["case_name"], ordered,
                                                  row["date_filed"]),
            "panel": _json.loads(row["all_justices"]) if row["all_justices"] else None,
            "voting_record": (_json.loads(row["voting_record"])
                              if row["voting_record"] else None),
            "unanimous": bool(row["unanimous"]) if row["unanimous"] is not None else None,
            "paragraph_count": para_count or None,
            "disposition": memo.extract_disposition(text),
            "syllabus_points": memo.extract_syllabus(text),
            "cited_by_count": cited_by_n,
            "cites_out_count": cited_out,
            "text_length": len(text),
            **_best_url(row),
            "derived_note": (
                "`disposition` and `syllabus_points` are heuristically extracted "
                "from the opinion text; verify before relying on them. Panel and "
                "voting data exist for 1997+ opinions only."
            ),
        }
    finally:
        conn.close()


@tool(description="Trace subsequent procedural history of an ND opinion (rehearings, modifications, later appeals, and negative treatment signals).", annotations=_READ_ONLY_TOOL)
def get_subsequent_history(citation: str) -> dict:
    """Related opinions sharing the case's docket (rehearings, supplemental, etc.).

    Finds other opinions on the same docket number, ordered by date, with a
    relation hint. Docket-linking also surfaces companion opinions and same-
    docket duplicates, so this is a research aid — verify the relationship.

    Args:
        citation: A citation or case name identifying the opinion.
    """
    conn = get_connection(DB_PATH, read_only=True)
    try:
        row, matched_by, candidates = _resolve_opinion(conn, citation)
        if row is None:
            result = {"found": False, "query": citation}
            if candidates:
                result["error"] = "Ambiguous — multiple opinions match."
                result["candidates"] = candidates
            else:
                result["error"] = f"No opinion found for: {citation}"
            return result

        docket = (row["docket_number"] or "").strip()
        base = {
            "found": True,
            "matched_by": matched_by,
            "case_name": row["case_name"],
            "date_filed": row["date_filed"],
            "docket_number": docket or None,
        }
        reh = _col(row, "date_rehearing")
        if reh:
            base["date_rehearing"] = reh
            base["rehearing_note"] = (
                "This record is a composite: the original opinion and an "
                "opinion (or order) on rehearing are printed together. "
                "date_filed is the original decision date; date_rehearing "
                "is the printed rehearing date."
            )
        if _col(row, "date_modified"):
            _add_modified(base, row)
            base["modified_note"] = (
                f"The court re-issued this opinion under the same citation "
                f"({_col(row, 'modified_kind')} {_col(row, 'date_modified')}); "
                "the stored text is the re-issued form (Contract 6b)."
            )
        if not docket:
            base["related"] = []
            base["note"] = "No docket number recorded; cannot link related opinions."
            return base

        related_rows = conn.execute(
            """SELECT id, case_name, date_filed FROM opinions
               WHERE docket_number = ? AND id != ?
               ORDER BY date_filed""",
            (docket, row["id"]),
        ).fetchall()

        target_date = row["date_filed"] or ""
        related = []
        for r in related_rows:
            d = r["date_filed"] or ""
            if d > target_date:
                hint = "later (rehearing / supplemental / remand?)"
            elif d < target_date:
                hint = "earlier (prior decision?)"
            else:
                hint = "same date (companion or duplicate?)"
            related.append({
                "oid": r["id"],
                "case_name": r["case_name"],
                "date_filed": r["date_filed"],
                "citations": _get_citations(conn, r["id"]),
                "relation_hint": hint,
            })

        base["related"] = related
        base["note"] = (
            "Linked by shared docket number. This also catches companion "
            "opinions and same-docket duplicates — confirm the actual "
            "relationship before citing as subsequent history."
        )
        return base
    finally:
        conn.close()


@tool(description="Find ND opinions authored by a specific justice addressing a legal issue or search query, ranked by relevance.", annotations=_READ_ONLY_TOOL)
def authoring_justice_on_issue(
    justice: str,
    issue: str,
    limit: int = 15,
) -> dict:
    """Opinions a justice has authored on an issue (predictive bench-memo signal).

    Full-text searches `issue` and filters to opinions authored by `justice`,
    newest first, with snippets. Reflects authored majority/lead opinions
    (the `author` field); separate writings are most fully attributed 1997+.

    Args:
        justice: Authoring justice's last name (e.g. "VandeWalle").
        issue: Search terms for the issue (supports AND/OR/NOT, quoted phrases).
        limit: Max results (default 15, max 50).
    """
    limit = min(limit, 50)
    conn = get_connection(DB_PATH, read_only=True)
    try:
        rows = excerpts.fetch(
            conn,
            """SELECT o.*, {excerpts}
               FROM opinions_fts
               JOIN opinions o ON o.id = opinions_fts.rowid
               WHERE opinions_fts MATCH ? AND o.author LIKE ?
               ORDER BY rank LIMIT ?""",
            (_fts(issue), f"%{justice}%", limit),
            _passage(1), table="opinions_fts",
        )

        total = conn.execute(
            """SELECT COUNT(*) AS n FROM opinions_fts
               JOIN opinions o ON o.id = opinions_fts.rowid
               WHERE opinions_fts MATCH ? AND o.author LIKE ?""",
            (_fts(issue), f"%{justice}%"),
        ).fetchone()["n"]

        results = []
        for r in rows:
            summary = _opinion_summary(r)
            summary["citations"] = _get_citations(conn, r["id"])
            summary["snippet"] = r["snippet"]
            results.append(summary)

        return {
            "justice": justice,
            "issue": issue,
            "total_authored_matching": total,
            "returned": len(results),
            "opinions": results,
            "note": (
                "Matches opinions where `author` contains the justice's name "
                "(authored majority/lead opinions). Separate concurrences/"
                "dissents are most fully attributed for 1997+."
            ),
        }
    finally:
        conn.close()


@tool(description="Terms-and-connectors search of ND opinions (|, /N, /s, /p, &, %, !, quotes, parens). Binds as Westlaw does, tightest first: |, /N, /s, /p, &, %. Words side by side join by AND, tighter than |.", annotations=_READ_ONLY_TOOL)
def search_boolean(
    query: str,
    date_from: str | None = None,
    date_to: str | None = None,
    author: str | None = None,
    limit: int = 20,
) -> dict:
    """Terms-and-connectors Boolean / proximity search.

    Connectors: `&` (AND), `|` or `OR` (OR), `%` or `NOT` (BUT NOT), `/N`
    (within N words), `/s` (same sentence ≈ NEAR/20), `/p` (same paragraph ≈
    NEAR/50), `!` truncation (e.g. `negligen!` → negligen*), and "quoted
    phrases". Because FTS5 has no sentence/paragraph unit, /s and /p are
    token-distance approximations — the translated FTS query and any
    approximation notes are returned for transparency.

    Connectors bind in Westlaw's processing order, tightest first: `|`, then
    `/N`, then `/s`, then `/p`, then `&`, then `%`; parentheses override. So
    `a | b /5 c` is `(a | b) /5 c` and `a /p b & c` is `(a /p b) & c`. Words
    side by side with no connector are joined by AND (not OR, as Westlaw
    reads a space) and bind tighter than `|`: `pro se | self-represented` is
    `(pro AND se) | self-represented`. `+N`/`+s`/`+p` are not supported.
    If FTS5 still rejects the translation, the search falls back to the
    query's words as literal terms and says so in `notes`.

    Args:
        query: A terms-and-connectors query, e.g. `warrant /s nighttime % consent`.
            Binding, tightest first: |, /N, /s, /p, &, %; parentheses override;
            words side by side are ANDed tighter than |.
        date_from: Filter to opinions filed on/after this date (YYYY-MM-DD).
        date_to: Filter to opinions filed on/before this date (YYYY-MM-DD).
        author: Filter by authoring justice's last name.
        limit: Maximum results (default 20, max 50).
    """
    limit = min(limit, 50)
    fts, notes = research.translate_boolean(query)
    if not fts:
        return {"error": "Query is empty after translation.",
                "translated_query": fts, "notes": notes}

    conn = get_connection(DB_PATH, read_only=True)
    try:
        sql = """
            SELECT o.*, {excerpts}
            FROM opinions_fts JOIN opinions o ON o.id = opinions_fts.rowid
            WHERE opinions_fts MATCH ?
        """
        params: list = [fts]
        if date_from:
            sql += " AND o.date_filed >= ?"
            params.append(date_from)
        if date_to:
            sql += " AND o.date_filed <= ?"
            params.append(date_to)
        if author:
            sql += " AND o.author LIKE ?"
            params.append(f"%{author}%")
        sql += " ORDER BY rank LIMIT ?"
        params.append(limit)

        fallback_used = False
        original_fts = fts
        try:
            try:
                rows = excerpts.fetch(conn, sql, params, _passage(1), table="opinions_fts")
            except sqlite3.OperationalError:
                raise  # a rejected query: retrying it cannot help
            except sqlite3.DatabaseError as e:
                # Not a syntax rejection, and not snippet()'s failure over a
                # result set, which excerpts.fetch deals with. Ask the same
                # question again on a fresh connection before settling for a
                # looser one. Logged because a recovered call looks clean in
                # the tool log; the query itself is never logged.
                print(f"ndlaw-mcp: search_boolean: {type(e).__name__}: {e}; "
                      "retrying on a new connection", file=sys.stderr)
                conn.close()
                conn = get_connection(DB_PATH, read_only=True)
                rows = excerpts.fetch(conn, sql, params, _passage(1), table="opinions_fts")
        except sqlite3.DatabaseError as e:  # OperationalError included
            if not isinstance(e, sqlite3.OperationalError):
                print(f"ndlaw-mcp: search_boolean: retry failed: "
                      f"{type(e).__name__}: {e}", file=sys.stderr)
            fallback_fts = research.fts_query_quoted(query)
            if not fallback_fts:
                return {"error": f"The translated query failed: {e}",
                        "translated_query": fts, "notes": notes}
            params[0] = fallback_fts
            try:
                rows = excerpts.fetch(conn, sql, params, _passage(1), table="opinions_fts")
            except sqlite3.DatabaseError as e2:
                return {"error": f"Both the translated and fallback queries failed: {e2}",
                        "translated_query": fallback_fts, "notes": notes}
            fallback_used = True
            fts = fallback_fts
            notes = [*notes, f"The translated query failed ({e}); fell back to literal quoted terms."]

        results = []
        for row in rows:
            r = _opinion_summary(row)
            r["citations"] = _get_citations(conn, row["id"])
            r["snippet"] = row["snippet"]
            results.append(r)

        resp = {
            "query": query,
            "translated_query": fts,
            "notes": notes,
            "count": len(results),
            "results": results,
        }
        if fallback_used:
            resp["fallback_used"] = True
            resp["original_translated_query"] = original_fts
        return resp
    finally:
        conn.close()


@tool(description="Faceted ND opinion search combining optional full-text query with date, author, case type, disposition, and 1997+ dissent/concurrence/unanimity filters.", annotations=_READ_ONLY_TOOL)
def search_faceted(
    query: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    author: str | None = None,
    case_type: str | None = None,
    disposition: str | None = None,
    has_dissent: bool | None = None,
    has_concurrence: bool | None = None,
    unanimous: bool | None = None,
    limit: int = 30,
) -> list[dict]:
    """Faceted opinion search: filter by metadata, optionally with full text.

    Any combination of facets may be supplied. With `query`, results are FTS
    relevance-ranked; otherwise newest first. Disposition is a partial match
    (e.g. "REVERSED" matches "REVERSED AND REMANDED"). Dissent/concurrence/
    unanimity derive from voting data present for 1997+ opinions only.

    Args:
        query: Optional full-text query (plain FTS5 syntax).
        date_from: Filed on/after (YYYY-MM-DD).
        date_to: Filed on/before (YYYY-MM-DD).
        author: Authoring justice's last name (partial).
        case_type: Case-type classification (partial).
        disposition: Disposition substring (e.g. "REVERSED", "AFFIRMED", "DISMISSED").
        has_dissent: Require (or exclude) a dissenting vote.
        has_concurrence: Require (or exclude) a concurring/separate writing.
        unanimous: Require (or exclude) a unanimous decision.
        limit: Maximum results (default 30, max 100).
    """
    limit = min(limit, 100)
    conn = get_connection(DB_PATH, read_only=True)
    try:
        params: list = []
        if query:
            sql = """
                SELECT o.*, {excerpts}
                FROM opinions_fts JOIN opinions o ON o.id = opinions_fts.rowid
                WHERE opinions_fts MATCH ?
            """
            params.append(_fts(query))
        else:
            sql = "SELECT o.* FROM opinions o WHERE 1=1"

        if date_from:
            sql += " AND o.date_filed >= ?"
            params.append(date_from)
        if date_to:
            sql += " AND o.date_filed <= ?"
            params.append(date_to)
        if author:
            sql += " AND o.author LIKE ?"
            params.append(f"%{author}%")
        if case_type:
            sql += " AND o.case_type LIKE ?"
            params.append(f"%{case_type}%")
        if disposition:
            sql += " AND o.disposition LIKE ?"
            params.append(f"%{disposition.upper()}%")
        if has_dissent is not None:
            sql += (" AND o.voting_record LIKE '%dissent%'" if has_dissent
                    else " AND (o.voting_record IS NULL OR o.voting_record NOT LIKE '%dissent%')")
        if has_concurrence is not None:
            sql += (" AND o.voting_record LIKE '%concurring%'" if has_concurrence
                    else " AND (o.voting_record IS NULL OR o.voting_record NOT LIKE '%concurring%')")
        if unanimous is not None:
            sql += " AND o.unanimous = ?"
            params.append(1 if unanimous else 0)

        sql += " ORDER BY rank LIMIT ?" if query else " ORDER BY o.date_filed DESC LIMIT ?"
        params.append(limit)

        try:
            rows = (excerpts.fetch(conn, sql, params, _passage(1), table="opinions_fts") if query
                    else conn.execute(sql, params).fetchall())
        except sqlite3.OperationalError as e:
            return [{"error": f"Query rejected: {e}"}]

        results = []
        for row in rows:
            r = _opinion_summary(row)
            r["citations"] = _get_citations(conn, row["id"])
            try:
                if row["snippet"] is not None:
                    r["snippet"] = row["snippet"]
            except (IndexError, KeyError):
                pass
            results.append(r)
        return results
    finally:
        conn.close()


_LINEAGE_FROM_RE = re.compile(r"lineage_from=(\d{4}-\d{2}-\d{2})")


def _const_predecessor_cites(conn, canonical: str) -> list[dict]:
    """Era-gated predecessor (1889-numbering) cites for a modern const cite.

    ``const_crosswalk`` rows (source_table 'parallel'/'adjudicated', old_kind
    'section') map the pre-1981 sequential numbering to modern article-form
    cites. A ``lineage_from=DATE`` note means the old section number belonged
    to a DIFFERENT provision before that date (e.g. § 89 was the old
    judicial-article supreme-court section before the 1976 replacement made it
    the lineage of art. VI, § 5) — an old-cite match counts only for opinions
    filed on/after that date. No note = continuous lineage, no gate.

    Returns ``[{normalized, lineage_from}]``; empty when the constitution
    corpus is not attached or the cite has no recorded predecessor.
    """
    calias = _attached_corpora(conn).get("const")
    if not calias:
        return []
    try:
        rows = conn.execute(
            f"SELECT old_cite, note FROM {calias}.const_crosswalk "
            f"WHERE new_cite = ? AND source_table IN ('parallel', 'adjudicated') "
            f"AND old_kind = 'section'",
            (canonical,),
        ).fetchall()
    except sqlite3.OperationalError:
        return []
    preds = []
    for r in rows:
        note = (r["note"] or "").strip()
        m = _LINEAGE_FROM_RE.fullmatch(note)
        if note and not m:
            # any other note is a non-lineage annotation (appendix routing,
            # caveats) — not a cite-union mapping
            continue
        preds.append({"normalized": r["old_cite"],
                      "lineage_from": m.group(1) if m else None})
    return preds


def _const_citing_where(normalized: str, preds: list[dict],
                        date_col: str = "o.date_filed") -> tuple[str, list]:
    """WHERE fragment matching ``tc`` rows citing a const provision under
    its modern cite OR an era-gated predecessor cite. Requires the query to
    join the citation table tc with the document table supplying ``date_col``
    (opinions o.date_filed; AG opinions a.date_issued) for the lineage_from
    date gate."""
    clauses = ["tc.normalized = ?"]
    params: list = [normalized]
    for p in preds:
        if p["lineage_from"]:
            clauses.append(f"(tc.normalized = ? AND {date_col} >= ?)")
            params += [p["normalized"], p["lineage_from"]]
        else:
            clauses.append("tc.normalized = ?")
            params.append(p["normalized"])
    return "(" + " OR ".join(clauses) + ")", params


def _match_cited_authorities(conn, spec: dict, authority: str) -> list[dict] | None:
    """Resolve an authority reference to the canonical normalized string(s) it
    appears under in ``text_citations``.

    ``conn`` must have the primary-law corpora attached (``_conn_with_corpora``).
    Returns a list of ``{normalized, url}`` (possibly empty), or None when no
    statute/rule/const/admin reference could be parsed at all.
    """
    if spec["kind"] in ("constitution", "admin"):
        # Constitution and admin-code cites match text_citations by canonical
        # normalized string (jetcite's normalized form == the canonical
        # citation). Canonicalize via the corpus if installed so varied input
        # still matches; report the provision even if no opinion cites it.
        canonical = spec["exact"] or authority
        ckind = KIND_TO_CORPUS[spec["kind"]]
        calias = _attached_corpora(conn).get(ckind)
        if calias:
            prow = conn.execute(
                f"SELECT citation FROM {calias}.provisions WHERE cite_key = ?",
                (corpus.cite_key(authority),),
            ).fetchone()
            if prow:
                canonical = prow["citation"]
        row = conn.execute(
            "SELECT normalized, url FROM text_citations WHERE normalized = ? LIMIT 1",
            (canonical,),
        ).fetchone()
        return [{"normalized": canonical, "url": row["url"] if row else None}]

    if not spec["token"]:
        return None
    # Prefer an exact canonical match; else token-boundary matches.
    matched: list[dict] = []
    if spec["exact"]:
        row = conn.execute(
            "SELECT normalized, url FROM text_citations WHERE cite_type = ? AND normalized = ? LIMIT 1",
            (spec["kind"], spec["exact"]),
        ).fetchone()
        if row:
            matched = [{"normalized": row["normalized"], "url": row["url"]}]
    if not matched:
        cands = conn.execute(
            "SELECT DISTINCT normalized, url FROM text_citations "
            "WHERE cite_type = ? AND normalized LIKE ?",
            (spec["kind"], f"%{spec['token']}"),
        ).fetchall()
        matched = [
            {"normalized": c["normalized"], "url": c["url"]}
            for c in cands
            if research.authority_token_matches(c["normalized"], spec["token"])
        ]
    return matched


@tool(description="Find ND opinions citing an N.D.C.C. section, court rule, or constitutional provision, newest first, with construed_version status. Accepts authority or citation.", annotations=_READ_ONLY_TOOL)
def find_opinions_construing(
    authority: str | None = None,
    limit: int = 50,
    citation: str | None = None,
) -> dict:
    """Find opinions that cite/construe an N.D.C.C. section, court rule, or
    constitutional provision.

    Accepts forms like "14-09-06.2", "N.D.C.C. § 14-09-06.2", "chapter 28-32",
    "N.D.R.Crim.P. 12", "Rule 56 NDRCivP", or "N.D. Const. art. I, § 8".
    Returns the matched authority (or authorities, if the reference is
    ambiguous) and the opinions citing it, newest first. When the cited
    provision's corpus is installed, also returns the provision's own text.
    For an N.D.C.C. section, each opinion carries ``construed_version``:
    'current' (filed after the current text took effect), 'earlier', or
    'unknown'.

    Args:
        authority: A statutory, court-rule, or constitutional reference.
        limit: Max opinions per matched authority (default 50, max 200).
    """
    authority = authority if authority is not None else citation
    if not authority:
        return {"error": "Provide `authority` (or `citation`)."}
    limit = min(limit, 200)
    spec = research.normalize_authority(authority)

    conn = _conn_with_corpora()
    try:
        matched = _match_cited_authorities(conn, spec, authority)
        if matched is None:
            return {"error": f"Couldn't parse a statute, court-rule, or constitutional reference from: {authority}"}

        if not matched:
            # no opinion cites it under its own number; opinions may still cite
            # a provision whose text was carried here (provision crosswalk)
            moved_here = _crosswalk_cite(conn, spec)
            if not moved_here:
                return {"found": False, "authority": authority,
                        "parsed": spec,
                        "error": f"No opinions cite {spec['exact'] or spec['token']}."}
            matched = [{"normalized": moved_here, "url": None}]

        groups = []
        for a in matched:
            preds = (_const_predecessor_cites(conn, a["normalized"])
                     if spec["kind"] == "constitution" else [])
            where, wparams = _const_citing_where(a["normalized"], preds)
            ops = conn.execute(
                f"""SELECT DISTINCT o.id, o.case_name, o.date_filed
                    FROM text_citations tc JOIN opinions o ON o.id = tc.opinion_id
                    WHERE {where}
                    ORDER BY o.date_filed DESC LIMIT ?""",
                (*wparams, limit),
            ).fetchall()
            total = conn.execute(
                f"""SELECT COUNT(DISTINCT tc.opinion_id) AS n
                    FROM text_citations tc JOIN opinions o ON o.id = tc.opinion_id
                    WHERE {where}""",
                wparams,
            ).fetchone()["n"]
            group = {
                "authority": a["normalized"],
                "url": a["url"],
                "total_opinions": total,
                "returned": len(ops),
                "opinions": [
                    {"oid": o["id"], "case_name": o["case_name"],
                     "date_filed": o["date_filed"],
                     "citations": _get_citations(conn, o["id"])}
                    for o in ops
                ],
            }
            if preds:
                group["historical_cites"] = [
                    p["normalized"] + (f" (from {p['lineage_from']})"
                                       if p["lineage_from"] else "")
                    for p in preds
                ]
                group["note"] = (
                    "Includes opinions citing the provision's pre-1981 "
                    "(1889 sequential numbering) cite, era-gated by the "
                    "renumbering crosswalk."
                )
            if spec["kind"] == "statute":
                group.update(_crosswalk_opinion_groups(conn, a["normalized"], limit))
            groups.append(group)

        result = {"found": True, "authority": authority, "parsed": spec,
                  "matched_authorities": [g["authority"] for g in groups],
                  "results": groups}
        if len(groups) > 1:
            result["note"] = (
                "The reference matched multiple authorities (no rule-set/§ prefix "
                "given); each is listed separately."
            )

        # If the cited primary-law corpus is installed, attach the provision's
        # own text (point-in-time aware) so the caller sees what was construed.
        ckind = KIND_TO_CORPUS.get(spec["kind"])
        alias = _attached_corpora(conn).get(ckind) if ckind else None
        if alias:
            prov = corpus.lookup_provision_version(
                conn, alias, _best_cite(conn, alias, spec, authority))
            if prov:
                result["provision"] = {
                    "citation": prov["citation"],
                    "heading": prov["heading"],
                    "status": prov["status"],
                    "current_text": prov["text_content"],
                    "note": "Use lookup_authority(..., as_of_date=) for the version in force on a given date.",
                }
                # N.D.C.C.: whether each opinion construed the current text
                # ('current') or an earlier version ('earlier'), by its filing
                # date against the date the current text took effect.
                stamp = (current_since.fetch(conn, alias, prov["provision_id"])
                         if ckind == "ndcc" else None)
                if stamp:
                    result["provision"]["current_since"] = current_since.sentence(stamp)
                    for g in groups:
                        if g["authority"] == prov["citation"]:
                            for o in g["opinions"]:
                                o["construed_version"] = current_since.opinion_relation(
                                    stamp, o["date_filed"])
        return result
    finally:
        conn.close()


def _crosswalk_cite(conn, spec: dict) -> str | None:
    """The canonical N.D.C.C. citation `spec` names, when the provision
    crosswalk records text carried INTO it; else None."""
    if spec.get("kind") != "statute" or not spec.get("exact"):
        return None
    alias = _attached_corpora(conn).get("ndcc")
    if not alias:
        return None
    return spec["exact"] if xwalk.predecessors(conn, alias, spec["exact"]) else None


def _crosswalk_opinion_groups(conn, cite: str, limit: int) -> dict:
    """For find_opinions_construing: the opinions citing each PREDECESSOR of an
    N.D.C.C. section, kept apart from the section's own and labeled, and a
    pointer from a repealed section to where its text went."""
    alias = _attached_corpora(conn).get("ndcc")
    if not alias:
        return {}
    out: dict = {}
    preds = xwalk.predecessors(conn, alias, cite)
    if preds:
        groups = []
        for r in preds:
            ops = conn.execute(
                """SELECT DISTINCT o.id, o.case_name, o.date_filed
                   FROM text_citations tc JOIN opinions o ON o.id = tc.opinion_id
                   WHERE tc.normalized = ? ORDER BY o.date_filed DESC LIMIT ?""",
                (r["old_cite"], limit)).fetchall()
            groups.append({
                "predecessor": r["old_cite"] + r["old_pincite"],
                "now_at": r["new_cite"] + r["new_pincite"],
                "relation": r["relation"], "effective_date": r["effective_date"],
                "authority": r["authority"], "reviewed": bool(r["reviewed"]),
                "total_opinions": _citing_count(conn, [r["old_cite"]]),
                "returned": len(ops),
                "opinions": [
                    {"oid": o["id"], "case_name": o["case_name"], "date_filed": o["date_filed"],
                     "citations": _get_citations(conn, o["id"]),
                     "construed": "predecessor", "cited_as": r["old_cite"]}
                    for o in ops],
            })
        out["predecessor_authorities"] = groups
        out["predecessor_note"] = (
            "Opinions under `predecessor_authorities` cite a repealed provision whose text was "
            "carried into this section. They construed the predecessor as it then stood and are "
            "not counted in `total_opinions`. " + xwalk.NOT_A_REDIRECT)
    succ = xwalk.successors(conn, alias, cite)
    if succ:
        out["successor"] = [xwalk.block(r, "successor", with_changes=False) for r in succ]
        out["successor_note"] = xwalk.NOT_A_REDIRECT
    return out


def _version_for_date(versions, date_filed: str | None):
    """The provision version row in force on ``date_filed``, or None."""
    if not date_filed:
        return None
    for v in versions:
        start = v["effective_start"] or "0000-01-01"
        end = v["effective_end"] or corpus.OPEN_ENDED
        # half-open [start, end), as everywhere else: an opinion filed the day
        # new text took effect was filed under the new text
        if start <= date_filed < end:
            return v
    return None


def _sole_rule_set(conn, opinion_id: int, number: str) -> str | None:
    """The ONE rule-set prefix under which this opinion is recorded as citing
    rule ``number`` — or None when its recorded citations show several sets
    (ambiguous) or none. The last-resort attribution for bare 'Rule N'."""
    rows = conn.execute(
        "SELECT normalized FROM text_citations "
        "WHERE opinion_id = ? AND cite_type = 'court_rule'",
        (opinion_id,),
    ).fetchall()
    sets = {
        r["normalized"].rsplit(" ", 1)[0]
        for r in rows
        if research.authority_token_matches(r["normalized"], number)
    }
    return next(iter(sets)) if len(sets) == 1 else None


_NOTES_ORDERS = ("weight", "recency", "depth")


@tool(description="Annotated Notes of Decisions for an ND statute, rule, constitution, or admin-code section: ranked citing opinions, verbatim context, and subsection outline. Full by default; compact=True trims each opinion's citing sentences.", annotations=_READ_ONLY_TOOL)
def get_notes_of_decisions(
    authority: str | None = None,
    subsection: str | None = None,
    order: str = "weight",
    date_from: str | None = None,
    date_to: str | None = None,
    limit: int = 20,
    offset: int = 0,
    scan_limit: int = 300,
    compact: bool = False,
    citation: str | None = None,
) -> dict:
    """Annotated "Notes of Decisions" for a statute, court rule, constitutional
    provision, or admin-code section: every citing opinion with its citing
    sentences (verbatim, with ¶ pinpoints), the SUBSECTION each mention cites,
    and depth-of-treatment signals — a research view of how courts have applied
    the provision, grouped and ranked (vs find_opinions_construing's bare list).

    Per citing opinion: `mentions` (in-text occurrence count), `construes`
    (interpretive vocabulary near a mention — heuristic), `quotes_provision`
    (reproduces ≥8 consecutive words of the provision's text),
    `subsections_cited` (parsed pinpoints, oracle-validated against the
    provision's structured subsection index where available), the opinion's own
    cited-by count, and the provision VERSION in force when it was filed (for an
    N.D.C.C. section, ``construed_version``: 'current' / 'earlier' / 'unknown',
    from the date the current text took effect). The
    header aggregates a per-subsection citation outline and the provision's
    amendment timeline, so notes can be read against text changes.

    Signals are heuristic and NON-authoritative — read the returned context
    (and the full opinion) before relying on any of them.

    Args:
        authority: e.g. "N.D.C.C. § 14-09-06.2", "N.D.R.Civ.P. 56",
            "N.D. Const. art. I, § 8", "N.D.A.C. § 75-02-04.1-02".
        subsection: Optional pinpoint filter, e.g. "(1)(j)" — only opinions
            whose mentions cite that subsection (or a child of it).
        order: "weight" (construes > quotes > mentions > cited-by > recency),
            "recency", or "depth" (mention count).
        date_from: Optional ISO date — only opinions filed on/after.
        date_to: Optional ISO date — only opinions filed on/before.
        limit: Max entries returned per call (default 20, max 100).
        offset: Pagination offset into the ordered entry list.
        scan_limit: Max (most-recent) citing opinions scanned (default 300);
            aggregates cover the scanned set.
        compact: If True, keep each opinion's fields but return at most two
            citing sentences, each cut to 240 characters (default False: full).

    For an N.D.C.C. section that took in the text of repealed sections (the
    provision crosswalk), ``predecessor_entries`` lists the opinions citing
    each predecessor, labeled and apart from ``entries``: three a predecessor,
    or up to ``limit`` when ``subsection`` names where the text now sits.
    """
    authority = authority if authority is not None else citation
    if not authority:
        return {"error": "Provide `authority` (or `citation`)."}
    return _notes_of_decisions(authority, subsection, order, date_from, date_to,
                               limit, offset, scan_limit, compact=compact)


PREDECESSOR_PREVIEW = 3     # entries a predecessor shown when no subsection is asked for


def _notes_of_decisions(authority, subsection, order, date_from, date_to, limit, offset,
                        scan_limit, *, follow: bool = True, compact: bool = False) -> dict:
    """get_notes_of_decisions. `follow` False: do not walk the provision
    crosswalk (the call is itself a walk to a predecessor)."""
    limit = min(limit, 100)
    scan_limit = min(scan_limit, 500)
    if order not in _NOTES_ORDERS:
        return {"error": f"order must be one of {_NOTES_ORDERS}"}
    spec = research.normalize_authority(authority)
    if spec["kind"] is None:
        return {"error": f"Couldn't parse a statute, court-rule, constitutional, "
                         f"or admin-code reference from: {authority}"}

    conn = _conn_with_corpora()
    try:
        matched = _match_cited_authorities(conn, spec, authority)
        if matched is None:
            return {"error": f"Couldn't parse a statute, court-rule, constitutional, "
                             f"or admin-code reference from: {authority}"}
        if not matched:
            moved_here = _crosswalk_cite(conn, spec) if follow else None
            if not moved_here:
                return {"found": False, "authority": authority, "parsed": spec,
                        "error": f"No opinions cite {spec['exact'] or spec['token']}."}
            matched = [{"normalized": moved_here, "url": None}]
        if len(matched) > 1:
            return {"found": False, "authority": authority,
                    "matched_authorities": [m["normalized"] for m in matched],
                    "error": "Ambiguous reference — it matched multiple "
                             "authorities. Re-call with one precise citation."}
        normalized = matched[0]["normalized"]
        kind = spec["kind"]
        const_preds = (_const_predecessor_cites(conn, normalized)
                       if kind == "constitution" else [])

        # --- provision layer: versions, subsection oracle, amendment timeline.
        ckind = KIND_TO_CORPUS.get(kind)
        alias = _attached_corpora(conn).get(ckind) if ckind else None
        provision = None
        versions: list = []
        stamp = None                         # N.D.C.C. current-since stamp
        oracle: dict[int, set[str]] = {}   # version_id -> stored pincites
        amendments: list = []
        if alias:
            q = f"{alias}."
            stored_key = corpus.resolve_cite_key(
                conn, alias, _best_cite(conn, alias, spec, authority))
            prow = conn.execute(
                f"SELECT id, citation, heading, status FROM {q}provisions "
                f"WHERE cite_key = ?", (stored_key,),
            ).fetchone() if stored_key else None
            if prow:
                provision = {"citation": prow["citation"],
                             "heading": prow["heading"], "status": prow["status"]}
                if ckind == "ndcc":
                    stamp = current_since.fetch(conn, alias, prow["id"])
                    if stamp:
                        provision["current_since"] = current_since.sentence(stamp)
                versions = conn.execute(
                    f"""SELECT id, effective_start, effective_end, text_content
                        FROM {q}provision_versions WHERE provision_id = ?
                        ORDER BY COALESCE(effective_start, '0000-01-01')""",
                    (prow["id"],),
                ).fetchall()
                # Subsection oracle — only where the corpus DB carries the
                # structured index (NDCC today; others validate as 'no_index').
                has_subsec = conn.execute(
                    f"SELECT 1 FROM {q}sqlite_master WHERE type='table' "
                    f"AND name='provision_subsections'").fetchone() is not None
                for v in versions if has_subsec else []:
                    pins = {
                        p["pincite"] for p in conn.execute(
                            f"SELECT pincite FROM {q}provision_subsections "
                            f"WHERE version_id = ?", (v["id"],))
                    }
                    if pins:
                        oracle[v["id"]] = pins
                amendments = conn.execute(
                    f"""SELECT amendment_number, action, effective_date, authority
                        FROM {q}amendments WHERE provision_id = ?
                        ORDER BY COALESCE(effective_date, '0000-01-01')""",
                    (prow["id"],),
                ).fetchall()
        version_words = {v["id"]: notes.norm_words(v["text_content"])
                         for v in versions}
        current_version = versions[-1] if versions else None

        # --- occurrence scanner for this authority's kind.
        if kind in ("statute", "admin"):
            token_pat = notes.section_token_re(normalized.split()[-1])
            def spans_for(text, oid):
                return [(m.start(), m.end()) for m in token_pat.finditer(text)]
        elif kind == "constitution":
            ct = notes.const_target(normalized)
            # Scan for the modern article-form AND any predecessor
            # (1889-numbering) form; candidates are already era-gated in SQL,
            # so within a candidate every recorded form is fair to scan for.
            const_targets = [t for t in
                             [ct] + [notes.const_target(p["normalized"])
                                     for p in const_preds]
                             if t]
            if const_targets:
                def spans_for(text, oid):
                    spans: list[tuple[int, int]] = []
                    for t in const_targets:
                        spans.extend(notes.const_occurrences(
                            text, t["article"], t["section"]))
                    return sorted(set(spans))
            else:
                def spans_for(text, oid):
                    return []
        else:  # court_rule
            rt = notes.rule_target(normalized)
            if rt:
                def spans_for(text, oid):
                    sole = _sole_rule_set(conn, oid, rt["number"])
                    return notes.rule_occurrences(
                        text, rt["prefix"], rt["number"], sole)
            else:
                def spans_for(text, oid):
                    return []

        # --- candidate citing opinions (newest first, date-window in SQL).
        # Constitution provisions union in their era-gated predecessor
        # (1889-numbering) cites; GROUP BY dedups an opinion recorded under
        # both forms (MIN keeps a deterministic raw_text for the fallback).
        cite_where, cite_params = _const_citing_where(normalized, const_preds)
        total_citing = conn.execute(
            f"SELECT COUNT(DISTINCT tc.opinion_id) AS n FROM text_citations tc "
            f"JOIN opinions o ON o.id = tc.opinion_id WHERE {cite_where}",
            cite_params,
        ).fetchone()["n"]
        cand_sql = (
            "SELECT o.id, o.case_name, o.date_filed, o.author, "
            "o.per_curiam, o.court, o.text_content, o.opinion_url, "
            "o.absolute_url, MIN(tc.raw_text) AS raw_text, "
            "(SELECT COUNT(*) FROM cited_by cb WHERE cb.cited_opinion_id = o.id)"
            " AS inbound "
            "FROM text_citations tc JOIN opinions o ON o.id = tc.opinion_id "
            f"WHERE {cite_where}"
        )
        params: list = list(cite_params)
        if date_from:
            cand_sql += " AND o.date_filed >= ?"
            params.append(date_from)
        if date_to:
            cand_sql += " AND o.date_filed <= ?"
            params.append(date_to)
        cand_sql += " GROUP BY o.id ORDER BY o.date_filed DESC LIMIT ?"
        params.append(scan_limit)
        rows = conn.execute(cand_sql, params).fetchall()

        # --- scan every candidate; aggregate the subsection outline.
        pin_filter = corpus.normalize_pincite(subsection) if subsection else None
        subsection_counts: dict[str, int] = {}
        entries: list[dict] = []
        for r in rows:
            text = r["text_content"] or ""
            spans = spans_for(text, r["id"])
            if spans:
                occs, pincites = notes.occurrence_entries(text, spans,
                                                          want_pincite=True)
                mentions = len(spans)
                occ_source = "text_scan"
            else:
                # The stored text uses a form the scanner doesn't recognize —
                # fall back to the citation string recorded at extraction time.
                ctx = memo.citing_context(text, (r["raw_text"] or "").strip())
                occs = ([{"paragraph": ctx.get("paragraph"),
                          "context": ctx["context"]}] if ctx.get("found") else [])
                pincites = []
                mentions = 1 if occs else 0
                occ_source = "recorded_citation"

            vrow = _version_for_date(versions, r["date_filed"])
            oracle_pins = (oracle.get(vrow["id"]) if vrow else None) or \
                          (oracle.get(current_version["id"]) if current_version else None)
            subsections_cited = []
            for p in pincites:
                if oracle_pins is None:
                    status = "no_index"
                elif p in oracle_pins:
                    status = "verified"
                else:
                    status = "not_in_index"
                subsections_cited.append({"pincite": p, "oracle": status})
                subsection_counts[p] = subsection_counts.get(p, 0) + 1

            if pin_filter and not any(
                p == pin_filter or p.startswith(pin_filter + "(")
                for p in pincites
            ):
                continue

            pw = (version_words.get(vrow["id"]) if vrow else None) or \
                 (version_words.get(current_version["id"]) if current_version else None)
            entry = {
                "oid": r["id"],
                "case_name": r["case_name"],
                "date_filed": r["date_filed"],
                "author": r["author"],
                "per_curiam": bool(r["per_curiam"]),
                "mentions": mentions,
                "construes": any(notes.classify_construes(o["context"])
                                 for o in occs),
                "quotes_provision": (notes.quotes_provision(text, pw)
                                     if pw else None),
                "cited_by_count": r["inbound"],
                "subsections_cited": subsections_cited,
                "occurrence_source": occ_source,
                "occurrences": occs,
            }
            if vrow is not None:
                entry["provision_version_in_force"] = {
                    "effective_start": vrow["effective_start"],
                    "effective_end": vrow["effective_end"],
                    "is_current": corpus.row_in_force(vrow),
                }
            elif versions:
                entry["provision_version_in_force"] = {
                    "note": "predates the earliest captured version of this "
                            "provision; its text then is not in the corpus",
                }
            if stamp:
                # the N.D.C.C. has one captured version, dated by the export;
                # the stamp says whether this opinion construed today's words
                entry["construed_version"] = current_since.opinion_relation(
                    stamp, r["date_filed"])
            entry.update(_best_url(r))
            entries.append(entry)

        # --- order, paginate, and fill parallel cites for the page only.
        if order == "depth":
            entries.sort(key=lambda e: e["date_filed"] or "", reverse=True)
            entries.sort(key=lambda e: -e["mentions"])
        elif order == "weight":
            entries.sort(key=lambda e: e["date_filed"] or "", reverse=True)
            entries.sort(key=lambda e: (
                not e["construes"], not e["quotes_provision"],
                -e["mentions"], -e["cited_by_count"]))
        # "recency": already newest-first from SQL; filtering preserved order.
        page = entries[offset:offset + limit]
        for e in page:
            e["citations"] = _get_citations(conn, e["oid"])

        result = {
            "found": True,
            "authority": normalized,
            "corpus": ckind,
            "url": matched[0]["url"],
            "total_citing_opinions": total_citing,
            "scanned": len(rows),
            "matching_entries": len(entries),
            "returned": len(page),
            "offset": offset,
            "order": order,
            "subsection_outline": [
                {"pincite": p, "opinions": n}
                for p, n in sorted(subsection_counts.items(),
                                   key=lambda kv: (-kv[1], kv[0]))
            ],
            "entries": page,
            "note": (
                "Signals (construes / quotes_provision / subsections_cited) are "
                "heuristic, scanned from the stored text — read each context and "
                "the full opinion before relying on them. subsection_outline "
                "counts cover the scanned set; filter with subsection= and page "
                "with offset=. Use find_opinions_construing for a plain list, "
                "lookup_authority(..., as_of_date=) to read any version's text."
            ),
        }
        if const_preds:
            result["historical_cites"] = [
                p["normalized"] + (f" (from {p['lineage_from']})"
                                   if p["lineage_from"] else "")
                for p in const_preds
            ]
            result["historical_cites_note"] = (
                "Citing opinions include the provision's pre-1981 (1889 "
                "sequential numbering) cite, era-gated by the renumbering "
                "crosswalk."
            )
        if provision:
            result["provision"] = provision
        if versions:
            result["captured_versions"] = [
                {"effective_start": v["effective_start"],
                 "effective_end": v["effective_end"],
                 "is_current": corpus.row_in_force(v)}
                for v in versions
            ]
        if amendments:
            result["amendment_count"] = len(amendments)
            result["amendments"] = [
                {"amendment_number": a["amendment_number"], "action": a["action"],
                 "effective_date": a["effective_date"], "authority": a["authority"]}
                for a in amendments[:40]
            ]
            if ckind == "const":
                result["amendments_note"] = (
                    "For the full merged amendment chronology across the 1981 "
                    "reorganization, use get_authority_history."
                )
        if date_from or date_to:
            result["date_window"] = {"from": date_from, "to": date_to}
        if follow and ckind == "ndcc" and alias:
            # the case law follows the text: opinions citing a predecessor,
            # labeled; and from a repealed section, where its text went
            groups = []
            seen_old: set[str] = set()
            for r in xwalk.predecessors(conn, alias, normalized, pin_filter):
                if r["old_cite"] in seen_old:
                    continue
                seen_old.add(r["old_cite"])
                sub = _notes_of_decisions(
                    r["old_cite"], None, order, date_from, date_to,
                    limit if pin_filter else PREDECESSOR_PREVIEW, 0, scan_limit, follow=False)
                got = sub.get("entries", []) if sub.get("found") else []
                for e in got:
                    e["construed"] = "predecessor"
                    e["cited_as"] = r["old_cite"]
                groups.append({
                    "predecessor": r["old_cite"] + r["old_pincite"],
                    "now_at": r["new_cite"] + r["new_pincite"],
                    "relation": r["relation"], "effective_date": r["effective_date"],
                    "authority": r["authority"], "reviewed": bool(r["reviewed"]),
                    "wording_changes": json.loads(r["diff"]) if r["diff"] else [],
                    "total_citing_opinions": sub.get("total_citing_opinions", 0) if sub.get("found") else 0,
                    "returned": len(got),
                    "entries": got,
                })
            if groups:
                result["predecessor_entries"] = groups
                result["predecessor_note"] = (
                    "`predecessor_entries` holds opinions that cite a repealed provision whose text "
                    "was carried into this section. Each construed the predecessor's words as they "
                    "then stood (`wording_changes` shows what the move altered) and is not counted in "
                    "`total_citing_opinions` or ranked with `entries`. "
                    + ("" if pin_filter else f"Up to {PREDECESSOR_PREVIEW} a predecessor are shown; "
                       "pass subsection= (the `now_at` subsection) for the full list. ")
                    + xwalk.NOT_A_REDIRECT)
            succ = xwalk.successors(conn, alias, normalized)
            if succ:
                result["successor"] = [xwalk.block(r, "successor", with_changes=False) for r in succ]
                result["successor_note"] = xwalk.NOT_A_REDIRECT
        if compact:
            # Trim only the bulky part (the citing sentences). Every other field
            # stays, so callers that key on oid / occurrence_source / url /
            # per_curiam / pincite see the same entry shape in both modes.
            compact_entries = []
            for e in result["entries"]:
                occs = e.get("occurrences") or []
                trimmed_occs = []
                for occ in occs[:2]:
                    occ = dict(occ)
                    ctx = occ.get("context", "")
                    if len(ctx) > 240:
                        occ["context"] = ctx[:237].rstrip() + "..."
                    trimmed_occs.append(occ)
                ce = dict(e)
                ce["occurrences"] = trimmed_occs
                if len(occs) > 2:
                    ce["occurrences_truncated"] = len(occs) - 2
                compact_entries.append(ce)
            result["entries"] = compact_entries
            if len(result["subsection_outline"]) > 20:
                result["subsection_outline_total"] = len(result["subsection_outline"])
                result["subsection_outline"] = result["subsection_outline"][:20]
            if "amendments" in result and len(result["amendments"]) > 10:
                result["amendments_truncated"] = True
                result["amendments"] = result["amendments"][-10:]
            result["compact"] = True
        return _cap_response(result, list_key="entries")
    finally:
        conn.close()


_REORG_SOURCE = (
    "1981 constitutional reorganization (N.D.C.C. Replacement Vol. 13 disposition tables)"
)


def _const_crosswalk_available(conn, alias) -> bool:
    q = f"{alias}." if alias and alias != "main" else ""
    return conn.execute(
        f"SELECT 1 FROM {q}sqlite_master WHERE type='table' AND name='const_crosswalk'"
    ).fetchone() is not None


def _const_crosswalk_links(conn, alias, cite):
    """Return (predecessors, successors) for a constitutional cite across the 1981
    reorganization, as lists of the linked live provisions' citations.

    predecessors: original §-cites that were renumbered *into* a modern cite
    (populated only for a modern ``art.`` cite).
    successors: modern art./§ cites an original §-cite / amendment article became
    (populated for an original §-cite or ``amend. art.`` cite); ``('__appendix__',)``
    signals the provision was retained in the appendix with no live successor.
    """
    q = f"{alias}." if alias and alias != "main" else ""
    if cite.startswith("N.D. Const. art."):
        preds = [r["old_cite"] for r in conn.execute(
            f"SELECT DISTINCT old_cite FROM {q}const_crosswalk "
            f"WHERE new_cite=? AND source_table='parallel' AND new_kind='modern'", (cite,))]
        return preds, []
    rows = conn.execute(
        f"SELECT DISTINCT new_cite, new_kind FROM {q}const_crosswalk WHERE old_cite=?",
        (cite,),
    ).fetchall()
    live = [r["new_cite"] for r in rows if r["new_kind"] == "modern" and r["new_cite"]]
    if not live and any(r["new_kind"] in ("appendix", "appendix_amendment") for r in rows):
        return [], ["__appendix__"]
    return [], live


_AMD_ROMAN = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100, "D": 500, "M": 1000}


def _amend_number_key(num) -> int | None:
    """Normalize an amendment number ('XLIII' / '43' / 'Amd. I') to an int."""
    s = (num or "").replace("Amd.", "").strip()
    if re.fullmatch(r"\d+", s):
        return int(s)
    if s and re.fullmatch(r"[IVXLCDM]+", s):
        v = 0
        for i, ch in enumerate(s):
            n = _AMD_ROMAN[ch]
            v += -n if i + 1 < len(s) and _AMD_ROMAN[s[i + 1]] > n else n
        return v
    return None


def _amend_affected_covers(affected: str, cites: list[str]) -> bool:
    """Does an *unlinked* amendment-index row's ``affected`` string cover any of
    ``cites``? Old-numbering conventions only (the unlinked rows are all
    pre-1981): bare numbers / ranges = original sections; 'Art. N' / bare Roman
    = articles of amendment. Precision-first — used only for rows that have no
    linked counterpart anywhere."""
    want_secs, want_amds = set(), set()
    for c in cites:
        m = re.fullmatch(r"N\.D\. Const\. § (\d+)", c)
        if m:
            want_secs.add(int(m.group(1)))
        m = re.fullmatch(r"N\.D\. Const\. amend\. art\. ([IVXLCDM]+[A-Z]?)", c)
        if m:
            want_amds.add(m.group(1))
    for tok in (t.strip() for t in (affected or "").split(",")):
        m = re.fullmatch(r"(\d+)-(\d+)", tok)
        if m and want_secs & set(range(int(m.group(1)), int(m.group(2)) + 1)):
            return True
        if re.fullmatch(r"\d+", tok) and int(tok) in want_secs:
            return True
        m = re.fullmatch(r"(?:Art\.\s*)?([IVXLCDM]+[A-Z]?)", tok)
        if m and m.group(1) in want_amds:
            return True
    return False


def _const_merged_amendments(conn, alias, prov_id, citation):
    """One coherent amendment chronology for a constitutional provision across
    the 1981 renumbering seam (TODO-const-history-validation.md #3).

    Merges three event families: (a) session-law events keyed to the original
    §-numbering, (b) ndconst.org events keyed to the modern art./§ numbering,
    and (c) the pre-1981 amendment-index rows that could not be linked at ingest
    (their old-§ targets were not in the modern provision index) — attached here
    only when the measure has no linked row anywhere. Events recorded under both
    numberings for the same measure are deduplicated by normalized amendment
    number + effective-date proximity (<= 550 days, so a deferred effective date
    like amend. 53's 1939-07-01 merges with its 1938 election-keyed twin, while
    same-numbered events years apart — the amendment-I identity conflict — stay
    distinct). Session-law rows win on effective_date/authority; ndconst.org
    rows contribute source_url/subject."""
    q = f"{alias}." if alias and alias != "main" else ""
    ev_sql = ("SELECT action, effective_date, raw_date, election_date, affected, "
              "amendment_number, authority, source_url, raw FROM {q}amendments "
              "WHERE provision_id {op} ORDER BY COALESCE(effective_date,'0000-01-01')")

    def fetch(where_op, args, recorded_under):
        out = []
        for r in conn.execute(ev_sql.format(q=q, op=where_op), args):
            d = dict(r)
            d["recorded_under"] = recorded_under
            out.append(d)
        return out

    events = fetch("= ?", (prov_id,), citation)

    # crosswalk counterparts (both parallel- and amendment-table links)
    if citation.startswith("N.D. Const. art."):
        cp_cites = [r[0] for r in conn.execute(
            f"SELECT DISTINCT old_cite FROM {q}const_crosswalk "
            f"WHERE new_cite=? AND new_kind='modern'", (citation,))]
    else:
        cp_cites = [r[0] for r in conn.execute(
            f"SELECT DISTINCT new_cite FROM {q}const_crosswalk "
            f"WHERE old_cite=? AND new_kind='modern' AND new_cite IS NOT NULL",
            (citation,))]
    for cite in cp_cites:
        r = conn.execute(f"SELECT id FROM {q}provisions WHERE citation=?", (cite,)).fetchone()
        if r:
            events += fetch("= ?", (r["id"],), cite)

    # unlinked amendment-index rows, attached only for measures with no linked
    # row anywhere. A linked row suppresses an unlinked twin only when their
    # dates are close ("same measure"); the amendment-I identity conflict (the
    # 1889 census event vs the 1894 lottery amendment, same number) stays
    # distinct. Combined numbers ("5 & 6") expand to every number they name.
    def number_keys(num):
        keys = set()
        for tok in re.findall(r"\d+|[IVXLCDM]+", (num or "").replace("Amd.", "")):
            k = _amend_number_key(tok)
            if k is not None:
                keys.add(k)
        return keys

    def day(d):
        try:
            return datetime.date.fromisoformat(d).toordinal()
        except (TypeError, ValueError):
            return None

    linked_dates: dict[int, list] = {}
    for num, eff in conn.execute(
            f"SELECT DISTINCT amendment_number, effective_date FROM {q}amendments "
            f"WHERE provision_id IS NOT NULL"):
        for k in number_keys(num):
            linked_dates.setdefault(k, []).append(day(eff))

    def has_linked_twin(num, eff):
        d = day(eff)
        for k in number_keys(num):
            for ld in linked_dates.get(k, ()):
                if d is None or ld is None or abs(d - ld) <= 550:
                    return True
        return False

    probe_cites = [citation] + cp_cites
    for r in conn.execute(ev_sql.format(q=q, op="IS NULL"), ()):
        if has_linked_twin(r["amendment_number"], r["effective_date"]):
            continue
        if _amend_affected_covers(r["affected"], probe_cites):
            d = dict(r)
            d["recorded_under"] = "(amendment index)"
            events.append(d)

    # dedup: cluster by normalized number + effective-date proximity
    groups: dict = {}
    for e in events:
        k = _amend_number_key(e["amendment_number"])
        groups.setdefault(k if k is not None else (e["amendment_number"], e["effective_date"]),
                          []).append(e)
    merged = []
    for _, grp in groups.items():
        grp.sort(key=lambda e: e["effective_date"] or "0000-01-01")
        clusters, cur = [], []
        for e in grp:
            d = day(e["effective_date"])
            if cur:
                prev = next((day(x["effective_date"]) for x in reversed(cur)
                             if day(x["effective_date"]) is not None), None)
                if d is not None and prev is not None and abs(d - prev) > 550:
                    clusters.append(cur)
                    cur = []
            cur.append(e)
        if cur:
            clusters.append(cur)
        for cl in clusters:
            base = next((e for e in cl if e["authority"]), cl[0])
            dates = sorted({e["effective_date"] for e in cl if e["effective_date"]})
            out = {
                "amendment_number": base["amendment_number"],
                "action": base["action"],
                "effective_date": base["effective_date"],
                "election_date": next((e["election_date"] for e in cl if e["election_date"]), None),
                "affected": max((e["affected"] or "" for e in cl), key=len) or None,
                "subject": max((e["raw"] or "" for e in cl), key=len) or None,
                "authority": next((e["authority"] for e in cl if e["authority"]), None),
                "source_url": next((e["source_url"] for e in cl if e["source_url"]), None),
                "recorded_under": sorted({e["recorded_under"] for e in cl}),
            }
            if len(dates) > 1:
                out["effective_date_variants"] = dates
            merged.append(out)
    merged.sort(key=lambda e: e["effective_date"] or "0000-01-01")
    return merged


# Articles replaced WHOLESALE after the 1981 reorganization, reusing their
# section numbers for rewritten/renumbered content. A reverse lookup that
# chains an original cite through its 1981 slot to a date at or past the
# replacement is slot-faithful but may no longer show the original content —
# no official post-1981 disposition table has been captured (the 1997 art V
# revision rewrote sections; text similarity cannot establish lineage — same
# doctrine as the 1981 crosswalk), so content-level chaining is NOT asserted.
_CONST_ARTICLE_REPLACEMENTS = {
    "IV": ("1986-12-01", "the 1986 legislative-article revision (measures #119/#120)"),
    "V": ("1997-07-01", "the 1997 executive-article replacement (measure #135)"),
    "VII": ("1982-07-08", "the 1982 home-rule article (measure #110)"),
}


def _const_replacement_caveat(linked_cite, linked_row, as_of_date):
    """A caveat sentence when a crosswalk-returned successor version postdates a
    wholesale article replacement (content may have moved/been rewritten)."""
    m = re.match(r"N\.D\. Const\. art\. ([IVXL]+),", linked_cite or "")
    if not m:
        return None
    rep = _CONST_ARTICLE_REPLACEMENTS.get(m.group(1))
    if not rep:
        return None
    rep_date, measure = rep
    start = linked_row["effective_start"] if linked_row else None
    if not start or start < rep_date:
        return None
    if as_of_date is not None and as_of_date < rep_date:
        return None
    eve = (datetime.date.fromisoformat(rep_date)
           - datetime.timedelta(days=1)).isoformat()
    return (f" CAVEAT: article {m.group(1)} was replaced wholesale effective "
            f"{rep_date} by {measure}, reusing its section numbers for rewritten "
            f"content — the text shown follows the 1981-slot lineage but may no "
            f"longer carry the original section's content. The slot's "
            f"pre-replacement text is available with as_of_date='{eve}'. No "
            f"official post-1981 disposition table has been captured; "
            f"content-level lineage past {rep_date} is not asserted.")


def _const_crosswalk_resolve(conn, alias, lookup_cite, as_of_date):
    """When a constitutional cite has no captured version covering ``as_of_date``
    because of the 1981 renumbering, follow ``const_crosswalk`` to the linked
    provision. Returns a dict with an optional ``row`` (the linked version to
    auto-return) + ``provenance``, and/or a ``note``; or ``None`` if inapplicable.
    """
    if not _const_crosswalk_available(conn, alias):
        return None
    q = f"{alias}." if alias and alias != "main" else ""
    key = corpus.resolve_cite_key(conn, alias, lookup_cite)
    prov = conn.execute(
        f"SELECT citation FROM {q}provisions WHERE cite_key=?", (key,)
    ).fetchone() if key else None
    if not prov:
        return None
    cite = prov["citation"]
    is_modern = cite.startswith("N.D. Const. art.")
    preds, succs = _const_crosswalk_links(conn, alias, cite)
    links = preds if is_modern else succs
    if links == ["__appendix__"]:
        return {"note": (
            f"{cite} was repealed and retained in the appendix in the 1981 "
            f"constitutional reorganization; it has no successor in the modern "
            f"article/section text. (Crosswalk: N.D.C.C. Replacement Vol. 13.)")}
    if not links:
        return None
    if len(set(links)) == 1:
        linked = links[0]
        linked_row = corpus.lookup_provision_version(conn, alias, linked, as_of_date)
        if linked_row:
            if is_modern:
                note = (f"{cite} did not exist on {as_of_date}. Showing its predecessor "
                        f"{linked} — the provision renumbered to {cite} in the 1981 "
                        f"constitutional reorganization — as it read on {as_of_date}.")
            else:
                note = (f"{cite} was renumbered to {linked} in the 1981 constitutional "
                        f"reorganization. Showing {linked} as it read on {as_of_date}.")
                caveat = _const_replacement_caveat(linked, linked_row, as_of_date)
                if caveat:
                    note += caveat
            return {"row": linked_row, "provenance": {
                "requested_citation": cite, "returned_provision": linked,
                "relation": "predecessor" if is_modern else "successor",
                "linked_via": _REORG_SOURCE, "note": note}}
        return {"note": (
            f"{cite} links to {linked} across the 1981 reorganization, but no captured "
            f"text of {linked} covers {as_of_date}.")}
    rel = "predecessors" if is_modern else "successors"
    return {"note": (
        f"{cite} maps across the 1981 reorganization to multiple {rel} "
        f"({', '.join(sorted(set(links)))}); look one up directly to read its text. "
        f"(Crosswalk: N.D.C.C. Replacement Vol. 13.)")}


def _has_xrefs(conn, alias: str) -> bool:
    """True if ``alias``'s corpus DB carries the provision_xrefs edge table."""
    q = f"{alias}." if alias and alias != "main" else ""
    return conn.execute(
        f"SELECT 1 FROM {q}sqlite_master WHERE type='table' "
        f"AND name='provision_xrefs'").fetchone() is not None


def _inbound_xref_where(as_of_date: str | None) -> tuple[str, list]:
    """SQL fragment selecting citing VERSIONS in force (current or at a date)."""
    if as_of_date is None:
        # in force TODAY, not "open": a posted future version is the open row
        # of its provision and its references are not yet the law (rulings 23–24)
        return corpus.in_force_now("v"), []
    # Half-open windows: a version ending on D was not in force on D (see
    # corpus.lookup_provision_version).
    return ("COALESCE(v.effective_start,'0000-01-01') <= ? "
            "AND COALESCE(v.effective_end, ?) > ?",
            [as_of_date, corpus.OPEN_ENDED, as_of_date])


def _xref_role_sql(conn, alias: str, x: str,
                   role: str | None) -> tuple[str, str, list]:
    """(role column expr, ' AND ...' filter, params) for a provision_xrefs
    read. A corpus DB built before the role column reads as all 'body'."""
    if not corpus.xrefs_have_role(conn, alias):
        if role in (None, "body"):
            return "'body'", "", []
        return "'body'", " AND 0", []
    col = f"{x}.role" if x else "role"
    if role is None:
        return col, "", []
    return col, f" AND {col} = ?", [role]


def _xref_chapter(conn, alias: str, ckind: str, spec: dict,
                  citation: str) -> dict | None:
    """The chapter a citation names, when it names a chapter of a numbered
    code and not a provision: a chapter has no text, so it has references in
    and none out."""
    if ckind not in corpus.NUMBERED_CODES:
        return None
    m = re.search(r"\bch(?:s|ap(?:ter)?)?\.?\s*([0-9][0-9.]*(?:-[0-9][0-9.]*)+)\s*$",
                  citation.strip(), re.I)
    if not m:
        return None
    try:
        row = conn.execute(
            f"SELECT citation, chapter_num, heading, status FROM {alias}.chapters "
            "WHERE corpus = ? AND chapter_key = ?",
            (ckind, corpus.chapter_key(m.group(1)))).fetchone()
    except sqlite3.OperationalError:
        return None
    return dict(row) if row else None


def _chapter_xrefs(conn, attached: dict, ckind: str, chapter: dict,
                   as_of_date: str | None, limit: int,
                   role: str | None) -> dict:
    """get_provision_xrefs for a chapter: every provision whose in-force text
    names the chapter or, in its own count, a section of it."""
    key = corpus.cite_key(chapter["citation"])
    prefix = f"{'ndac' if ckind == 'admin' else 'ndcc'} {chapter['chapter_num']}-"
    where, wparams = _inbound_xref_where(as_of_date)
    direct: list[dict] = []
    sections: list[dict] = []
    for name, al in attached.items():
        if not _has_xrefs(conn, al):
            continue
        rcol, rwhere, rparams = _xref_role_sql(conn, al, "x", role)
        rows = conn.execute(
            f"""SELECT DISTINCT p.citation, p.heading, p.status, x.raw_text,
                       x.to_citation, x.to_cite_key = ? AS direct, {rcol} AS role
                FROM {al}.provision_xrefs x
                JOIN {al}.provisions p ON p.id = x.provision_id
                JOIN {al}.provision_versions v ON v.id = x.version_id
                WHERE x.to_corpus = ?
                  AND (x.to_cite_key = ?
                       OR (x.to_cite_key >= ? AND x.to_cite_key < ?))
                  AND {where}{rwhere}
                ORDER BY p.citation""",
            [key, ckind, key, prefix, prefix[:-1] + "."] + wparams + rparams,
        ).fetchall()
        for r in rows:
            (direct if r["direct"] else sections).append({
                "corpus": name, "citation": r["citation"],
                "heading": r["heading"], "status": r["status"],
                "names": r["to_citation"], "as_printed": r["raw_text"],
                "role": r["role"]})
    for lst in (direct, sections):
        lst.sort(key=lambda e: (e["corpus"], e["citation"]))
    return {
        "found": True, "corpus": ckind, "citation": chapter["citation"],
        "heading": chapter["heading"], "status": chapter["status"],
        "unit": "chapter", "as_of_date": as_of_date, "role": role,
        "note": "A chapter has no text of its own, so it has references in "
                "and none out.",
        "referenced_by": {"count": len(direct),
                          "returned": min(limit, len(direct)),
                          "references": direct[:limit]},
        "sections_referenced_by": {
            "count": len(sections), "returned": min(limit, len(sections)),
            "note": "Provisions naming a section of this chapter.",
            "references": sections[:limit]},
    }


@tool(description="Trace cross-references from and to an ND statutory, constitutional, rule, or admin-code provision, optionally as_of_date or filtered by role.", annotations=_READ_ONLY_TOOL)
def get_provision_xrefs(
    citation: str, as_of_date: str | None = None, limit: int = 50,
    role: str | None = None,
) -> dict:
    """Cross-references between primary-law provisions: what a statute / court
    rule / constitutional / admin-code provision cites, and what cites it.

    Outbound: every provision this one's text references ("as defined in
    section 44-04-17.1", "subject to chapter 54-55"), resolved with heading and
    status where the target corpus is installed. Inbound: every provision —
    across ALL installed corpora — whose in-force text references this one:
    the admin-code rules implementing an enabling statute, every section
    incorporating a definition (the blast radius of amending it), rules citing
    a constitutional provision.

    Point-in-time: edges are asserted per text version, so `as_of_date`
    returns the references in (and to) the versions in force on that date;
    default is current text. Unresolved outbound targets (e.g. a chapter cite
    — chapters aren't provisions — or a reference to a repealed section) are
    listed with resolved=false rather than dropped.

    Each reference carries a `role`: where in the citing provision it stands.
    'body' is a mention in the text. An N.D.A.C. section also closes with two
    notes the agency writes: 'implemented' (its "Law Implemented" note — the
    statute the rule carries out) and 'authority' (its "General Authority"
    note — the statute it says lets it make rules). To find the regulations
    implementing a statute, ask for the N.D.C.C. section or chapter with
    role='implemented' and read `referenced_by`; a chapter also returns the
    rules naming any section of it. The role is the agency's statement, not a
    finding that the statute delegates anything.

    Args:
        citation: A statutory, court-rule, constitutional, or admin-code
            reference.
        as_of_date: Optional ISO date (default: current versions).
        limit: Max entries per direction (default 50, max 200).
        role: Optional filter: 'body', 'implemented' or 'authority'.
    """
    limit = min(limit, 200)
    if role is not None and role not in corpus.XREF_ROLES:
        return {"error": f"role must be one of {list(corpus.XREF_ROLES)}, "
                         f"not {role!r}"}
    spec = research.normalize_authority(citation)
    ckind = KIND_TO_CORPUS.get(spec["kind"])
    if not ckind:
        return {"error": f"Couldn't recognize a ND primary-law citation in: {citation}"}
    conn = _conn_with_corpora()
    try:
        attached = _attached_corpora(conn)
        alias = attached.get(ckind)
        if not alias:
            return {"found": False, "citation": citation, "corpus": ckind,
                    "error": f"The {corpus.CORPORA[ckind]['label']} corpus is "
                             "not installed."}
        chapter = _xref_chapter(conn, alias, ckind, spec, citation)
        if chapter is not None:
            return _chapter_xrefs(conn, attached, ckind, chapter, as_of_date,
                                  limit, role)
        prov = corpus.lookup_provision_version(
            conn, alias, _best_cite(conn, alias, spec, citation), as_of_date)
        if prov is None:
            asof = f" in force on {as_of_date}" if as_of_date else ""
            return {"found": False, "citation": citation, "corpus": ckind,
                    "error": f"No provision matching {citation!r}{asof}."}
        q = f"{alias}."
        result = {
            "found": True, "corpus": ckind, "citation": prov["citation"],
            "heading": prov["heading"], "status": prov["status"],
            "as_of_date": as_of_date,
            "version_window": {"effective_start": prov["effective_start"],
                               "effective_end": prov["effective_end"]},
        }

        # ---- outbound: what this version cites ---------------------------
        if _has_xrefs(conn, alias):
            rcol, rwhere, rparams = _xref_role_sql(conn, alias, "", role)
            rows = conn.execute(
                f"""SELECT to_corpus, to_citation, to_cite_key, raw_text,
                           {rcol} AS role
                    FROM {q}provision_xrefs WHERE version_id = ?{rwhere}
                    ORDER BY to_corpus, to_citation""",
                [prov["id"]] + rparams,
            ).fetchall()
            outbound = []
            for r in rows[:limit]:
                entry = {"corpus": r["to_corpus"], "citation": r["to_citation"],
                         "as_printed": r["raw_text"], "role": r["role"],
                         "resolved": False}
                tal = attached.get(r["to_corpus"])
                if tal:
                    trow = conn.execute(
                        f"SELECT citation, heading, status FROM {tal}.provisions "
                        f"WHERE cite_key = ?", (r["to_cite_key"],),
                    ).fetchone()
                    if trow:
                        entry.update({"resolved": True,
                                      "citation": trow["citation"],
                                      "heading": trow["heading"],
                                      "status": trow["status"]})
                outbound.append(entry)
            result["cross_references"] = {
                "count": len(rows), "returned": len(outbound),
                "references": outbound,
            }
        else:
            result["cross_references"] = {
                "note": "provision_xrefs not extracted in this corpus DB "
                        "(run xref_extract)."}

        # ---- inbound: what cites this provision --------------------------
        my_key = corpus.cite_key(prov["citation"])
        where, wparams = _inbound_xref_where(as_of_date)
        inbound: list[dict] = []
        total_in = 0
        for name, al in attached.items():
            if not _has_xrefs(conn, al):
                continue
            rcol, rwhere, rparams = _xref_role_sql(conn, al, "x", role)
            rows = conn.execute(
                f"""SELECT DISTINCT p.citation, p.heading, p.status, x.raw_text,
                           {rcol} AS role
                    FROM {al}.provision_xrefs x
                    JOIN {al}.provisions p ON p.id = x.provision_id
                    JOIN {al}.provision_versions v ON v.id = x.version_id
                    WHERE x.to_cite_key = ? AND {where}{rwhere}
                    ORDER BY p.citation""",
                [my_key] + wparams + rparams,
            ).fetchall()
            total_in += len(rows)
            for r in rows:
                inbound.append({"corpus": name, "citation": r["citation"],
                                "heading": r["heading"], "status": r["status"],
                                "as_printed": r["raw_text"], "role": r["role"]})
        inbound.sort(key=lambda e: (e["corpus"], e["citation"]))
        result["referenced_by"] = {
            "count": total_in, "returned": min(limit, len(inbound)),
            "references": inbound[:limit],
        }

        # ---- the court's explanatory notes (rules.db, 2026-11-04) ---------
        # Note citations are not provision text and are not version-keyed,
        # so they ride beside the graph rather than inside it: what this
        # rule's note cites (CROSS REFERENCE, STATUTES AFFECTED, derivation),
        # and every rule whose note cites this provision.
        ral = attached.get("rule")
        if ral and rule_notes.has_notes(conn, ral):
            if ckind == "rule":
                out_n = []
                for x in rule_notes.note_xrefs(conn, ral, prov["id"])[:limit]:
                    entry = {"kind": x["kind"], "corpus": x["to_corpus"],
                             "citation": x["to_citation"], "as_printed": x["raw_text"],
                             "resolved": False}
                    tal = attached.get(x["to_corpus"]) if x["to_corpus"] else None
                    if tal and x["to_cite_key"]:
                        trow = conn.execute(
                            f"SELECT citation, heading, status FROM {tal}.provisions "
                            f"WHERE cite_key = ?", (x["to_cite_key"],)).fetchone()
                        if trow:
                            entry.update({"resolved": True, "citation": trow["citation"],
                                          "heading": trow["heading"], "status": trow["status"]})
                    out_n.append(entry)
                result["explanatory_note_references"] = {
                    "count": len(out_n), "references": out_n,
                    "note": "Authorities the court's explanatory note for this rule cites "
                            "(cross_reference / superseded / considered / derived_from); "
                            "not version-keyed; corpus null = a non-ND target."}
            citing = rule_notes.notes_citing(conn, ral, ckind, my_key)
            result["cited_in_explanatory_notes"] = {
                "count": len(citing), "returned": min(limit, len(citing)),
                "rules": [{"citation": c["citation"], "heading": c["heading"],
                           "status": c["status"], "kind": c["kind"],
                           "as_printed": c["raw_text"]} for c in citing[:limit]],
                "note": "Court rules whose explanatory note names this provision — "
                        "the statute a rule superseded or considered, or a rule cited "
                        "under CROSS REFERENCE."}
        result["note"] = (
            "Edges are extracted from the provision text in force "
            f"({'on ' + as_of_date if as_of_date else 'currently'}); "
            "resolved=false outbound targets are chapter-level cites or "
            "references to provisions not in the corpus (incl. official-source "
            "danglers preserved verbatim). Use lookup_authority to read any "
            "referenced provision."
            + (" " + corpus.PRE_1997_COVERAGE if as_of_date and as_of_date < corpus.FLOOR_1997 else "")
        )
        return result
    finally:
        conn.close()


def _citing_count(conn, cites: list[str]) -> int:
    """Distinct opinions citing any of `cites` (canonical citations)."""
    if not cites:
        return 0
    marks = ",".join("?" * len(cites))
    return conn.execute(
        f"SELECT COUNT(DISTINCT opinion_id) AS n FROM text_citations WHERE normalized IN ({marks})",
        cites).fetchone()["n"]


def _relocation_fields(conn, alias: str, citation: str, as_of_date: str | None,
                       *, with_changes: bool = True) -> dict:
    """The provision-crosswalk blocks for one provision (N.D.C.C. issue #1).

    ``successor``           where the provision's text was carried, when the
                            move had taken effect by `as_of_date` (today if None)
    ``later_relocated_to``  the same pointer on a lookup dated BEFORE the move:
                            the text served is still the law on that date
    ``predecessor``         per subsection, the repealed provision whose text
                            now sits here, with the count of opinions that
                            construed it under its old number

    A pointer in every case, never a redirect: the caller gets the provision
    it asked for, and is told where else to look."""
    out: dict = {}
    ref = as_of_date or datetime.date.today().isoformat()
    succ = xwalk.successors(conn, alias, citation)
    then = [r for r in succ if (r["effective_date"] or "") <= ref]
    later = [r for r in succ if (r["effective_date"] or "") > ref]
    if then:
        out["successor"] = [xwalk.block(r, "successor", with_changes=with_changes) for r in then]
    if later:
        out["later_relocated_to"] = [xwalk.block(r, "successor", with_changes=with_changes) for r in later]
    pred = [r for r in xwalk.predecessors(conn, alias, citation) if (r["effective_date"] or "") <= ref]
    if pred:
        blocks = []
        for r in pred:
            b = xwalk.block(r, "predecessor", with_changes=with_changes)
            b["opinions_construing"] = _citing_count(conn, [r["old_cite"]])
            blocks.append(b)
        out["predecessor"] = blocks
        out["opinions_construing_predecessors"] = _citing_count(
            conn, sorted({r["old_cite"] for r in pred}))
    if out:
        out["relocation_note"] = xwalk.NOT_A_REDIRECT + (
            " `opinions_construing` counts opinions citing this provision under its own number; "
            "`opinions_construing_predecessors` counts those citing a predecessor, and the two are "
            "not added together. get_notes_of_decisions lists them, labeled." if pred else "")
    return out


_CORPUS_LABELS = {**{k: v["label"] for k, v in corpus.CORPORA.items()},
                  "sl": sl_corpus.SL_CORPUS["label"], "ndji": ndji_corpus.NDJI_CORPUS["label"],
                  "hist": hist_corpus.HIST_CORPUS["label"], "ag": ag_corpus.AG_CORPUS["label"],
                  "jeac": jeac_corpus.JEAC_CORPUS["label"]}
_RECORD_ANSWERS = {"session_law": sl_corpus.chapter_answer,
                   "instruction": ndji_corpus.instruction_answer,
                   "earlier_code": hist_corpus.section_answer}
_OTHER_TOOL = {"ag_opinion": ("an Attorney General opinion", "lookup_ag_opinion"),
               "jeac_opinion": ("an ethics-committee opinion", "lookup_jeac_opinion"),
               "opinion": ("a court opinion", "lookup_opinion")}


@tool(description="Look up ND primary law text (N.D.C.C., Constitution, Court Rules, N.D.A.C., NDJI, Session Laws, or historical codes) with optional as_of_date and defined_terms.", annotations=_READ_ONLY_TOOL)
def lookup_authority(citation: str, as_of_date: str | None = None,
                     defined_terms: bool = True) -> dict:
    """Retrieve the text of a ND constitutional, statutory, court-rule, or
    administrative provision — optionally as it read on a specific date.

    Resolves citations like "N.D. Const. art. I, § 8", "N.D.C.C. § 12.1-20-03",
    "N.D.R.Civ.P. 56", or "N.D. Admin. Code § 75-02-01". A CHAPTER of either
    numbered code ("N.D.C.C. ch. 28-32", "N.D.A.C. ch. 75-02-04.1") answers
    with ``unit: "chapter"`` — its catchline, status, and the index of its
    sections with their catchlines — rather than text, because a chapter has
    none of its own; call this tool again on the section you want. Chapters
    that repealed entirely are answerable too, with the repealing authority.
    When ``as_of_date`` is
    given (ISO ``YYYY-MM-DD``), returns the version in force on that date; this
    is what lets you read a statute "as the court applied it" in an older
    opinion. Omit ``as_of_date`` for the current text.

    For the Constitution, the 1889<->1981 renumbering is bridged automatically: a
    modern cite (``art. V, § 2``) at a pre-1981 date returns its original-section
    predecessor (``§ 72``), and an original §-cite (or ``amend. art.``) at a
    post-1981 date returns its modern successor — each with ``requested_citation``,
    ``returned_provision``, ``relation``, and a ``note`` explaining the link
    (source: NDCC Replacement Vol. 13 disposition tables).

    A SESSION-LAW citation ("2019 N.D. Sess. Laws ch. 404", "S.L. 2019, ch. 404",
    with ", § 2" for one act section) answers with the act's record: bill, title,
    status, approval and effective dates with their basis, the act's sections and
    the Code sections it amended, created or repealed (1997 on; earlier sessions
    are index-only). The text of an amending section is not served.

    Returns the provision text, heading, effective window, enacting/amending
    authority, source URL, and a count of opinions construing it. For a
    current N.D.C.C. section, ``current_since`` says which session law wrote
    the current text and when it took effect (the version's own
    effective_start is the code export's date, not the act's). If the
    relevant corpus is not installed, says so. Chapter answers carry the
    section index and the chapter's own construing count (opinions citing the
    chapter as a whole) in place of text and effective dates.

    For an N.D.C.C. section, ``defined_terms`` lists the terms the section uses
    that the Code defines ELSEWHERE with a reach covering this section (its
    chapter's or title's definitions section, a definition aimed at it by
    number, the code-wide definitions of N.D.C.C. § 1-01-49): each with the
    defining subsection, its reach, the definition text in force on
    ``as_of_date``, and any "unless the context otherwise requires" qualifier.
    Read them before giving a term its ordinary meaning (N.D.C.C. § 1-02-02).
    Three things can ride with an entry. ``deemed``: provisions that put
    something inside the term for a reach covering this section ("a bicycle ...
    must be deemed a vehicle", N.D.C.C. § 39-07-01); such a provision is the
    more specific text and can displace the definition, so read both.
    ``incorporates``: where the definition points elsewhere for its meaning
    ("has the meaning provided in section ..."), the definition it points to,
    as it read on ``as_of_date``; a pointer outside the Code (U.S.C., C.F.R.)
    is named and not followed. ``via``: the entry is listed because the named
    term's own definition uses it (one level only). An entry's ``condition``
    is a clause its definition carries between the term and the verb
    ("Park", when prohibited, means ...): the definition holds only on that
    condition, and the match, made by word, cannot tell whether it is met.
    A term used as a modifier is matched across its hyphen ("good-faith
    attempt" for "good faith"); ``hyphenated_uses`` counts those uses.
    The list is a floor: definitions in other chapters that may carry over
    under N.D.C.C. § 1-01-09, and definitions written without quotation
    marks, are not listed; ``scope_note`` says so.

    Where an act repealed an N.D.C.C. section and carried its text elsewhere,
    the repealed section returns ``successor``: the new location to the
    subsection, the relation (word for word, or reworded), the act and date,
    the ``wording_changes``, and a ``context_note`` where the text now sits
    under a lead-in it did not have. Asked as of a date before the move, the
    old text is returned with ``later_relocated_to``. The new location returns
    ``predecessor`` for each subsection that has one, and
    ``opinions_construing_predecessors`` beside ``opinions_construing``. These
    are pointers, not redirects: the repealed section is the correct citation
    for conduct before the effective date, and whether the move changed the
    law is for the reader. ``reviewed`` false means the link was made by
    matching text and no one has checked it.

    Args:
        citation: A constitutional, statutory, court-rule, or admin-code reference.
        as_of_date: Optional ISO date; the version in force then (default: current).
        defined_terms: Include the governing definitions for an N.D.C.C. section
            (default True); pass False for the section text alone.
    """
    conn = _conn_with_corpora()
    try:
        r = resolver.resolve(conn, citation)
        if not r.installed:
            return {"found": False, "citation": citation, "corpus": r.corpus,
                    "error": f"The {_CORPUS_LABELS[r.corpus]} corpus is not installed on this server."}
        # Three kinds with a record of their own and no versions, so as_of_date does
        # not apply: an act is a dated event; one edition of the jury instructions is
        # held; a section of a code before the Century Code is a derivation chain. Each
        # answers for a number it lacks, too (a withdrawn instruction, a section known
        # only from later notes).
        if r.kind in _RECORD_ANSWERS:
            return _RECORD_ANSWERS[r.kind](conn, r.spec, citation)
        if r.kind in _OTHER_TOOL:
            what, tool = _OTHER_TOOL[r.kind]
            return {"found": False, "citation": citation,
                    "error": f"{citation} is {what}, not a provision: use {tool}."}
        spec = r.spec
        ckind = r.corpus
        if r.kind not in ("chapter", "provision"):
            return {"error": f"Couldn't recognize a ND primary-law citation in: {citation}"}
        alias = _attached_corpora(conn)[ckind]
        if r.kind == "chapter":
            return _chapter_answer(conn, alias, ckind, spec, citation, as_of_date)
        lookup_cite = _best_cite(conn, alias, spec, citation)
        row = corpus.lookup_provision_version(conn, alias, lookup_cite, as_of_date)
        warning = None
        provenance = None
        if not row and as_of_date:
            # No captured version covers as_of_date. For the Constitution, first
            # try the 1889<->1981 renumbering crosswalk: a modern cite at a
            # pre-reorganization date (or an original §-cite / amendment article at
            # a post-reorg date) resolves to its linked provision's then-current
            # text, with provenance.
            cw = _const_crosswalk_resolve(conn, alias, lookup_cite, as_of_date) \
                if ckind == "const" else None
            if cw and cw.get("row"):
                row = cw["row"]
                provenance = cw["provenance"]
            else:
                # A dated lookup can miss three different ways, and they need
                # different answers (the 2026-08-07 bug collapsed all three
                # into "return the earliest version", serving 1987 text for a
                # 2026 query on a repealed rule):
                #   1. as_of predates our earliest capture — a capture gap;
                #      the earliest version plus a warning is the best answer.
                #   2. as_of falls between versions — a window gap (repeal-
                #      and-readoption seam); report not in force, with the
                #      flanking dates.
                #   3. as_of is on/after the final effective_end of a
                #      provision with no open version — repealed/expired;
                #      report that and return no operative text.
                q = f"{alias}."
                cw_note = cw["note"] if cw and cw.get("note") else None
                stored_key = corpus.resolve_cite_key(conn, alias, lookup_cite)
                prov = conn.execute(
                    f"SELECT id, citation, heading, status FROM {q}provisions "
                    f"WHERE cite_key = ?", (stored_key,),
                ).fetchone() if stored_key else None
                b = conn.execute(
                    f"SELECT MIN(COALESCE(effective_start,'0000-01-01')) AS lo, "
                    f"       MAX(COALESCE(effective_end,'9999-12-31')) AS hi, "
                    f"       COUNT(*) AS n, "
                    f"       SUM(effective_end IS NULL) AS open_n "
                    f"FROM {q}provision_versions WHERE provision_id = ?",
                    (prov["id"],),
                ).fetchone() if prov else None
                if b and b["n"] and as_of_date < b["lo"] and b["lo"] > datetime.date.today().isoformat():
                    # a future-only section (Stage 2 ruling 24): its only text is
                    # posted for a day still ahead; nothing was in force on as_of
                    return {
                        "found": True, "corpus": ckind, "citation": prov["citation"],
                        "heading": prov["heading"], "status": prov["status"],
                        "as_of_date": as_of_date, "in_force": False, "text": None,
                        "takes_effect": b["lo"],
                        "warning": (f"{prov['citation']} takes effect {current_since.fmt_date(b['lo'])}; "
                                    f"no text was in force on {as_of_date}. lookup_authority without "
                                    f"as_of_date returns the posted text."),
                    }
                if b and b["n"] and as_of_date >= b["lo"]:
                    base = {
                        "found": True, "corpus": ckind,
                        "citation": prov["citation"],
                        "heading": prov["heading"],
                        "status": prov["status"],
                        "as_of_date": as_of_date,
                        "in_force": False, "text": None,
                    }
                    if not b["open_n"] and as_of_date >= b["hi"]:
                        verb = ("repealed" if prov["status"] == "repealed"
                                else "no longer in force")
                        base["final_effective_end"] = b["hi"]
                        base["warning"] = (
                            f"{prov['citation']} was {verb} effective "
                            f"{b['hi']}; no text was in force on {as_of_date}."
                            f" See get_authority_history for the amendment "
                            f"chronology."
                            + (f" {cw_note}" if cw_note else ""))
                        if ckind == "ndcc":
                            base.update(_relocation_fields(conn, alias, prov["citation"], as_of_date))
                        return base
                    pred = conn.execute(
                        f"SELECT effective_start, effective_end "
                        f"FROM {q}provision_versions WHERE provision_id = ? "
                        f"AND effective_end IS NOT NULL AND effective_end <= ? "
                        f"ORDER BY effective_end DESC LIMIT 1",
                        (prov["id"], as_of_date)).fetchone()
                    nxt = conn.execute(
                        f"SELECT MIN(COALESCE(effective_start,'0000-01-01')) AS s "
                        f"FROM {q}provision_versions WHERE provision_id = ? "
                        f"AND COALESCE(effective_start,'0000-01-01') > ?",
                        (prov["id"], as_of_date)).fetchone()
                    if pred and nxt and nxt["s"]:
                        base["warning"] = (
                            f"No version of {prov['citation']} was in force "
                            f"on {as_of_date}: the version effective "
                            f"{pred['effective_start']} ended "
                            f"{pred['effective_end']}, and the next took "
                            f"effect {nxt['s']}. See get_authority_history."
                            + (f" {cw_note}" if cw_note else ""))
                        return base
                # capture gap: fall back to the provision's earliest captured
                # version with a clear warning rather than nothing — earlier
                # text may exist but is not yet captured.
                if prov:
                    row = conn.execute(
                        f"SELECT p.citation, p.heading, p.status, v.* "
                        f"FROM {q}provisions p JOIN {q}provision_versions v "
                        f"  ON v.provision_id = p.id WHERE p.id = ? "
                        f"ORDER BY COALESCE(v.effective_start,'0000-01-01') ASC LIMIT 1",
                        (prov["id"],),
                    ).fetchone()
                    if row:
                        # N.D.A.C.: the section's own History note says
                        # whether it changed after the date asked.
                        warning = corpus.capture_gap_warning(
                            ckind, as_of_date, row["effective_start"],
                            row["text_content"])
                if cw_note:
                    warning = (warning + " " if warning else "") + cw_note
        if not row:
            asof = f" in force on {as_of_date}" if as_of_date else ""
            return {"found": False, "citation": citation, "corpus": ckind,
                    "error": f"No provision matching {citation!r}{asof}."}
        # An act inside a capture bracket that also holds a later act: its text was
        # never captured on its own. The loader records it as an amendments row with
        # no version, by two paths: `unwitnessed:` (Stage 2 ruling 2(b), the fold
        # path) and `multi-act:` (ruling 36). JT ruled 2026-11-20 that both answer
        # alike: a dated lookup inside the act's window serves the last captured
        # text WITH a warning naming the act, and `text_predates_amendment` marks
        # the text as not the text in force, for a client that reads fields and
        # not warnings. (Until then the fold path withheld the text.)
        intervening = []
        if ckind == "ndcc" and as_of_date:
            intervening = [dict(u) for u in conn.execute(
                f"SELECT effective_date, authority FROM {alias}.amendments "
                f"WHERE provision_id = ? AND version_id IS NULL "
                f"AND (raw LIKE 'multi-act:%' OR raw LIKE 'unwitnessed:%') "
                f"AND effective_date IS NOT NULL "
                f"AND effective_date > COALESCE(?, '0000-01-01') AND effective_date <= ? "
                f"ORDER BY effective_date",
                (row["provision_id"], row["effective_start"], as_of_date)).fetchall()]
            if intervening:
                acts = "; ".join(f"{u['authority']} (effective {u['effective_date']})" for u in intervening)
                ma_note = (f"{row['citation']} was amended by {acts}, after this version's date and "
                           f"before {as_of_date}, but the amended text was not captured on its own: the "
                           f"next captured version ({row['effective_end'] or 'current'}) carries that "
                           f"change together with later ones. The text below is the last one captured "
                           f"BEFORE the amendment and is not the text in force on {as_of_date}; "
                           f"read the act itself (session laws) for the words in force on that date. "
                           f"See get_authority_history.")
                warning = (warning + " " if warning else "") + ma_note
        # cross-link: how many opinions construe this authority (jetcite's
        # normalized form equals the canonical citation). Constitution
        # provisions union in their era-gated pre-1981 predecessor cites.
        la_preds = (_const_predecessor_cites(conn, row["citation"])
                    if ckind == "const" else [])
        la_where, la_params = _const_citing_where(row["citation"], la_preds)
        construing = conn.execute(
            f"SELECT COUNT(DISTINCT tc.opinion_id) AS n FROM text_citations tc "
            f"JOIN opinions o ON o.id = tc.opinion_id WHERE {la_where}",
            la_params,
        ).fetchone()["n"]
        result = {
            "found": True,
            "corpus": ckind,
            "citation": row["citation"],
            "heading": row["heading"],
            "status": row["status"],
            "as_of_date": as_of_date,
            "effective_start": row["effective_start"],
            "effective_end": row["effective_end"],
            "is_current": corpus.row_in_force(row),
            "source_authority": row["source_authority"],
            "source_url": row["source_url"],
            "text": row["text_content"],
            "opinions_construing": construing,
        }
        # The export prints every pending version of an N.D.C.C. section in
        # one text (JT 2026-11-07). `text` stays whole (quotation checks run
        # against stored text); `versions_in_text` says where it splits and
        # what each note means, so a reader does not take a future text for
        # the law in force.
        if ckind in corpus.NUMBERED_CODES and corpus.row_in_force(row):
            blocks = posted_text.split_versions(row["text_content"], row["heading"])
            if len(blocks) > 1:
                result["versions_in_text"] = [
                    {"status": posted_text.describe(b["note"]), "note": b["note"],
                     "header": b["header"], "text": b["text"]}
                    for b in blocks]
                result["text_in_force"] = blocks[0]["text"]
                warning = ((warning + " " if warning else "")
                           + f"`text` holds {len(blocks)} versions of this section as the code prints "
                             f"them; only the first is in force. See `versions_in_text`.")
        # Defined terms (JT 2026-11-20 / 12-01): the definitions elsewhere in
        # the Code whose stated reach covers this section, for the words it
        # uses. A DB built before the tables existed adds nothing.
        if ckind == "ndcc" and defined_terms and " § " in row["citation"]:
            # Where the date asked precedes the earliest captured version, the
            # text served is that earliest version (with a warning); its
            # definitions are taken for the same date, not for a date on which
            # the corpus holds nothing.
            defs_date = corpus.definitions_date(row, as_of_date)
            start = result.get("effective_start")
            if as_of_date and start and start > as_of_date and start > defs_date:
                defs_date = start
            governing = defterms.governing(
                conn, alias, row["citation"].split(" § ", 1)[1],
                result.get("text_in_force") or row["text_content"] or "", defs_date)
            if governing and governing["count"]:
                if defs_date != as_of_date:
                    governing["as_of_note"] = (
                        f"Definitions are those held for {defs_date}, not {as_of_date}: few definitions "
                        "are held for a date before 1997, and these may have been different then."
                        if defs_date == corpus.FLOOR_1997 and defs_date != start else
                        f"Definitions are those in force on {defs_date}, the start of the earliest "
                        f"captured version of this section served here, not on {as_of_date}.")
                result["defined_terms"] = governing
        # Stage 2 (the derived statutes.stage2.db): the loader's date basis
        # and the reader warning it implies (D2). The shipped DBs carry no
        # such columns, and then nothing is added.
        if _col(row, "date_basis"):
            result["date_basis"] = row["date_basis"]
            result["date_estimated"] = bool(_col(row, "date_estimated"))
            dw = corpus.version_date_warning(row)
            if dw:
                warning = (warning + " " if warning else "") + dw
            # Posted future text as its own version (Stage 2 rulings 23–26, JT
            # 2026-11-07): a row dated ahead is the code's posting of a pending
            # amendment, and a current row with a successor has one coming.
            today_iso = datetime.date.today().isoformat()
            start = row["effective_start"] or ""
            if start > today_iso:
                result["takes_effect"] = start
                how = ("per the effective-date note the code posts with it; no act is identified"
                       if row["date_basis"] == "posted-note" else f"({row['source_authority']})")
                if as_of_date is None:
                    result["in_force"] = False
                    msg = (f"This text is NOT yet in force: it takes effect "
                           f"{current_since.fmt_date(start)} {how}. No earlier text of this "
                           f"section is compiled.")
                else:
                    msg = (f"This is posted text that takes effect {current_since.fmt_date(start)} "
                           f"{how}; it is in force on {as_of_date} but not today.")
                warning = (warning + " " if warning else "") + msg
            elif as_of_date is None and row["effective_end"]:
                nxt = conn.execute(
                    f"SELECT effective_start, source_authority, date_basis, loader_flags "
                    f"FROM {alias}.provision_versions WHERE provision_id = ? "
                    f"AND effective_start >= ? ORDER BY effective_start LIMIT 1",
                    (row["provision_id"], row["effective_end"])).fetchone()
                if nxt:
                    note = posted_text.flag_note(nxt["loader_flags"])
                    reversion = "posted-reversion" in (nxt["loader_flags"] or "")
                    result["pending_version"] = {
                        "effective_start": nxt["effective_start"],
                        "source_authority": nxt["source_authority"] if nxt["date_basis"] == "act" else None,
                        "date_basis": nxt["date_basis"], "note": note,
                        **({"reversion": True} if reversion else {})}
                    by = (f"{nxt['source_authority']}" if nxt["date_basis"] == "act"
                          else "per the effective-date note the code posts with it; no act is identified")
                    what = ("The current text is a temporary amendment; the prior text returns on "
                            if reversion else "A later version of this section takes effect ")
                    warning = ((warning + " " if warning else "")
                               + f"{what}{current_since.fmt_date(nxt['effective_start'])} ({by}). "
                                 f"lookup_authority with as_of_date on or after that day returns it; "
                                 f"get_authority_history lists both.")
        # Code of Judicial Conduct: a RULE citation resolved to its Canon.
        # Serve the rule's own block (heading, text, COMMENT) as the text,
        # count the opinions citing the RULE, and say what happened.
        jr = corpus.jud_conduct_rule(_strip_rule_pinpoint(citation)) \
            if ckind == "rule" else None
        if jr and row["citation"] == jr[0]:
            rule_cite = f"{corpus.JUD_CONDUCT_PREFIX} {jr[1]}"
            block = corpus.jud_conduct_rule_slice(row["text_content"], jr[1])
            result["rule"] = {
                "citation": rule_cite,
                "canon": jr[0],
                "anchor": corpus.jud_conduct_anchor(jr[1]),
                "note": ("The Code is stored by Canon; this rule is a block "
                         "of its Canon's text. 'text' is that block"
                         + ("" if block else " — not found under this number; "
                            "the whole Canon is returned")
                         + "; 'canon_text' has the whole Canon."),
            }
            if block:
                result["canon_text"] = row["text_content"]
                result["text"] = block
            result["opinions_construing"] = conn.execute(
                "SELECT COUNT(DISTINCT tc.opinion_id) AS n FROM text_citations tc "
                "WHERE tc.normalized = ?", (rule_cite,)).fetchone()["n"]
        # N.D.C.C.: the version is dated by the code export (2025-07-01), not by
        # the act that wrote its words; say which act did and when. The stamp
        # describes the row IN FORCE — which, where a later version is posted
        # (Contract 2, rulings 23–24), has an effective_end and is not the open
        # row; `effective_end IS NULL` dropped the stamp on every such section
        # (11-23-02, 57-39.2-26, 57-40.2-03.3 …; found 2026-11-08).
        if ckind == "ndcc" and corpus.row_in_force(row):
            stamp = current_since.fetch(conn, alias, row["provision_id"])
            if stamp:
                result["current_since"] = {
                    "statement": current_since.sentence(stamp),
                    "kind": stamp["kind"],
                    "acts": stamp["acts"],
                    "effective": stamp["effective"],
                    "basis": stamp["basis"],
                    **({"rule": stamp["rule"]} if stamp["rule"] else {}),
                }
        if la_preds:
            result["historical_cites"] = [
                p["normalized"] + (f" (from {p['lineage_from']})"
                                   if p["lineage_from"] else "")
                for p in la_preds
            ]
        # N.D.C.C.: where a repealed section's text went, and where a
        # subsection's text came from (provision crosswalk; a pointer only).
        if ckind == "ndcc":
            result.update(_relocation_fields(conn, alias, row["citation"], as_of_date))
        # cross-link: provision → provision references (where extracted).
        if _has_xrefs(conn, alias):
            result["cross_references"] = conn.execute(
                f"SELECT COUNT(DISTINCT to_citation) AS n "
                f"FROM {alias}.provision_xrefs "
                f"WHERE version_id = ?", (row["id"],),
            ).fetchone()["n"]
        # Court rules: the court's explanatory note is served in full by
        # get_authority_history; say here that one exists and how long it is.
        if ckind == "rule":
            n_paras = rule_notes.paragraph_count(conn, alias, row["provision_id"])
            if n_paras is not None:
                result["explanatory_note_paragraphs"] = n_paras
        my_key = corpus.cite_key(row["citation"])
        in_where, in_params = _inbound_xref_where(as_of_date)
        referenced_by = 0
        any_xrefs = False
        for _name, al in _attached_corpora(conn).items():
            if not _has_xrefs(conn, al):
                continue
            any_xrefs = True
            referenced_by += conn.execute(
                f"""SELECT COUNT(DISTINCT x.provision_id) AS n
                    FROM {al}.provision_xrefs x
                    JOIN {al}.provision_versions v ON v.id = x.version_id
                    WHERE x.to_cite_key = ? AND {in_where}""",
                [my_key] + in_params,
            ).fetchone()["n"]
        if any_xrefs:
            result["referenced_by_provisions"] = referenced_by
        # cross-link: how many ND Attorney General opinions cite this authority.
        # Constitution provisions union in the era-gated predecessor cites
        # (the AG corpus reaches back to 1942, four decades pre-renumbering).
        if _ag_attached(conn):
            ag_where, ag_params = _const_citing_where(
                row["citation"], la_preds, date_col="a.date_issued")
            result["ag_opinions_construing"] = conn.execute(
                f"SELECT COUNT(DISTINCT tc.ag_opinion_id) AS n "
                f"FROM ag.ag_text_citations tc "
                f"JOIN ag.ag_opinions a ON a.id = tc.ag_opinion_id "
                f"WHERE {ag_where}",
                ag_params,
            ).fetchone()["n"]
        # cross-link: how many JEAC opinions cite this authority (chiefly the
        # Code of Judicial Conduct canons).
        if _jeac_attached(conn):
            n_jeac = conn.execute(
                "SELECT COUNT(DISTINCT jeac_opinion_id) AS n FROM jeac.jeac_text_citations WHERE normalized = ?",
                (row["citation"],),
            ).fetchone()["n"]
            if n_jeac:
                result["jeac_opinions_construing"] = n_jeac
        if warning:
            result["warning"] = warning
        if intervening:
            result["intervening_amendments"] = intervening
            result["text_predates_amendment"] = True
        if provenance:
            # The returned text is a provision linked across the 1981 reorganization,
            # not the literal citation asked for — say so explicitly.
            result["requested_citation"] = provenance["requested_citation"]
            result["returned_provision"] = provenance["returned_provision"]
            result["relation"] = provenance["relation"]
            result["linked_via"] = provenance["linked_via"]
            result["note"] = provenance["note"]
        # NDCC subsection pinpoint: if the citation carries a glued subsection
        # path (e.g. "§ 12.1-20-03(2)(a)"), resolve it against the structured
        # subsection index and return just that subtree's text.
        if ckind == "ndcc":
            tail = ""
            tok = spec.get("token")
            if tok:
                idx = citation.find(tok)
                if idx >= 0:
                    m = re.match(r"((?:\([0-9a-zA-Z]{1,4}\))+)", citation[idx + len(tok):])
                    if m:
                        tail = m.group(1)
            if tail:
                subs = corpus.lookup_subsection(conn, alias, row["citation"], tail, as_of_date)
                pin = corpus.normalize_pincite(tail)
                if subs:
                    result["pinpoint"] = {
                        "pincite": f"{row['citation']}{pin}",
                        "text": " ".join(s["text"] for s in subs),
                        "subsections": [
                            {"pincite": s["pincite"], "label": s["printed_label"], "text": s["text"]}
                            for s in subs
                        ],
                    }
                    ref = as_of_date or datetime.date.today().isoformat()
                    pin_preds = [r for r in xwalk.predecessors(conn, alias, row["citation"], pin)
                                 if (r["effective_date"] or "") <= ref]
                    if pin_preds:
                        result["pinpoint"]["predecessor"] = [
                            {**xwalk.block(r, "predecessor"),
                             "opinions_construing": _citing_count(conn, [r["old_cite"]])}
                            for r in pin_preds]
                else:
                    result["pinpoint_note"] = (
                        f"Subsection {pin} is not separately indexed for "
                        f"{row['citation']} (some complex sections — compacts, "
                        f"schedules — are stored whole); read it within the full text."
                    )
        # Court-rule subsection pinpoint: a parenthesized chain glued to the
        # rule number ("N.D.R.Civ.P. 56(e)(1)") resolves against the rules
        # subsection index exactly like the NDCC branch above, and carries the
        # web anchor ("e-1") that deep-links the provision page. §-style rule
        # pinpoints ("Admin. R. 22, § 3(c)") and versions the precision gate
        # held out of the index fall back to the whole-rule note. (Statutes/
        # const use "§" for the section itself, so only flag the rule corpus.)
        if ckind == "rule" and _PINPOINT_RE.search(citation):
            tail = ""
            tok = spec.get("token")
            if tok:
                idx = citation.find(tok)
                if idx >= 0:
                    m = re.match(r"((?:\([0-9a-zA-Z]{1,4}\))+)", citation[idx + len(tok):])
                    if m:
                        tail = m.group(1)
            subs = corpus.lookup_subsection(
                conn, alias, row["citation"], tail, as_of_date) if tail else []
            if subs:
                pin = corpus.normalize_pincite(tail)
                result["pinpoint"] = {
                    "pincite": f"{row['citation']}{pin}",
                    "anchor": corpus.pincite_to_anchor(pin),
                    "text": " ".join(s["text"] for s in subs),
                    "subsections": [
                        {"pincite": s["pincite"], "label": s["printed_label"], "text": s["text"]}
                        for s in subs
                    ],
                }
                # `pincite` is the lowercase key; the rule prints some levels
                # in capitals, and that is the form to cite (Rule 28(b)(7)(A))
                printed = corpus.printed_pincite(conn, alias, row["citation"], tail, as_of_date)
                if printed:
                    result["pinpoint"]["as_printed"] = f"{row['citation']}{printed}"
            else:
                result["note"] = (
                    f"Subsection not separately indexed for {row['citation']}; "
                    "returning the full rule text. Read the relevant subsection "
                    "within it."
                )
        return result
    finally:
        conn.close()


@tool(description="List ND Constitutional amendment events chronologically with optional date range, election dates, and affected provisions.", annotations=_READ_ONLY_TOOL)
def constitutional_amendments(
    date_from: str | None = None, date_to: str | None = None, limit: int = 200,
) -> dict:
    """List the chronology of amendments to the ND Constitution.

    Returns every amendment from ndconst.org's authoritative table (1889–present,
    ~167 amendments) with its effective date, election date, affected section(s),
    subject, and a link to the enacting session law. Optionally filter by
    effective-date range (ISO ``YYYY-MM-DD``). Note: amendments before the 1981
    reorganization cite the original sequential section numbers in effect at
    the time, not today's article/section citations; lookup_authority bridges
    the two numberings.

    Args:
        date_from: Only amendments effective on/after this ISO date.
        date_to: Only amendments effective on/before this ISO date.
        limit: Max amendments to return (default 200).
    """
    conn = _conn_with_corpora()
    try:
        alias = _attached_corpora(conn).get("const")
        if not alias:
            return {"found": False,
                    "error": "The ND Constitution corpus is not installed on this server."}
        where = ["effective_date IS NOT NULL"]
        params: list = []
        if date_from:
            where.append("effective_date >= ?"); params.append(date_from)
        if date_to:
            where.append("effective_date <= ?"); params.append(date_to)
        params.append(min(limit, 500))
        rows = conn.execute(
            f"""SELECT DISTINCT amendment_number, effective_date, election_date,
                       affected, raw AS subject, source_url
                FROM {alias}.amendments
                WHERE {' AND '.join(where)}
                ORDER BY effective_date DESC, amendment_number LIMIT ?""",
            params,
        ).fetchall()
        return {
            "found": True,
            "date_from": date_from,
            "date_to": date_to,
            "count": len(rows),
            "note": ("Amendments before the 1981 reorganization cite the original "
                     "sequential section numbers in effect at the time, not today's "
                     "article/section citations; lookup_authority bridges the two "
                     "numberings."),
            "amendments": [
                {
                    "amendment_number": r["amendment_number"],
                    "effective_date": r["effective_date"],
                    "election_date": r["election_date"],
                    "affected": r["affected"],
                    "subject": r["subject"],
                    "source_url": r["source_url"],
                }
                for r in rows
            ],
        }
    finally:
        conn.close()


@tool(description="Show amendment chronology and captured versions of an ND constitutional, statutory, rule, or admin-code provision. Compact by default (compact=False for excerpts).", annotations=_READ_ONLY_TOOL)
def get_authority_history(citation: str, compact: bool = True) -> dict:
    """Show the amendment history of a ND constitutional, statutory, court-rule,
    or administrative provision — every version with its effective dates and the
    authority that enacted or amended it.

    Use this to see how a provision changed over time, then call
    ``lookup_authority`` with a specific ``as_of_date`` to read any version in
    full. Version text is truncated here; full text comes from lookup_authority.

    Args:
        citation: A constitutional, statutory, court-rule, or admin-code reference.
    """
    spec = research.normalize_authority(citation)
    ckind = KIND_TO_CORPUS.get(spec["kind"])
    if not ckind:
        return {"error": f"Couldn't recognize a ND primary-law citation in: {citation}"}

    conn = _conn_with_corpora()
    try:
        alias = _attached_corpora(conn).get(ckind)
        if not alias:
            return {"found": False, "citation": citation, "corpus": ckind,
                    "error": f"The {corpus.CORPORA[ckind]['label']} corpus is not installed."}
        q = f"{alias}."
        stored_key = corpus.resolve_cite_key(conn, alias, _best_cite(conn, alias, spec, citation))
        prov = conn.execute(
            f"SELECT id, citation, heading, status FROM {q}provisions WHERE cite_key = ?",
            (stored_key,),
        ).fetchone() if stored_key else None
        if not prov:
            return {"found": False, "citation": citation, "corpus": ckind,
                    "error": f"No provision matching {citation!r}."}
        s2cols = corpus.stage2_select_cols(conn, alias)
        versions = conn.execute(
            f"""SELECT effective_start, effective_end, source_authority, source_url,
                       substr(text_content, 1, 240) AS excerpt, length(text_content) AS len
                       {s2cols}
                FROM {q}provision_versions WHERE provision_id = ?
                ORDER BY COALESCE(effective_start, '0000-01-01')""",
            (prov["id"],),
        ).fetchall()
        # Amendment events — the full chronology, including amendments whose
        # prior full text has not yet been captured as a provision_version.
        # For the constitution, merge the parallel chronologies (session-law
        # events under the original §-numbering + ndconst.org events under the
        # modern numbering + the unlinked pre-1981 index rows) into one deduped
        # timeline across the 1981 renumbering seam.
        merged_events = None
        if ckind == "const" and _const_crosswalk_available(conn, alias):
            merged_events = _const_merged_amendments(conn, alias, prov["id"],
                                                     prov["citation"])
        amendments = conn.execute(
            f"""SELECT action, effective_date, raw_date, election_date, affected,
                       amendment_number, authority, source_url, raw
                FROM {q}amendments WHERE provision_id = ?
                ORDER BY COALESCE(effective_date, '0000-01-01')""",
            (prov["id"],),
        ).fetchall() if merged_events is None else []
        result = {
            "found": True,
            "corpus": ckind,
            "citation": prov["citation"],
            "heading": prov["heading"],
            "status": prov["status"],
            "version_count": len(versions),
            "captured_versions": [
                {
                    "effective_start": v["effective_start"],
                    "effective_end": v["effective_end"],
                    "is_current": corpus.row_in_force(v),
                    **({"not_yet_in_force": True}
                       if (v["effective_start"] or "") > datetime.date.today().isoformat() else {}),
                    "source_authority": v["source_authority"],
                    "source_url": v["source_url"],
                    "excerpt": v["excerpt"] + ("…" if v["len"] > 240 else ""),
                    # Stage 2 derived DB only: how the date was found
                    **({"date_basis": v["date_basis"],
                        "date_estimated": bool(v["date_estimated"]),
                        **({"warning": w} if (w := corpus.version_date_warning(v)) else {})}
                       if s2cols else {}),
                }
                for v in versions
            ],
            "amendment_count": len(merged_events if merged_events is not None
                                   else amendments),
            "amendments": merged_events if merged_events is not None else [
                {
                    "amendment_number": a["amendment_number"],
                    "action": a["action"],
                    "effective_date": a["effective_date"],
                    "election_date": a["election_date"],
                    "affected": a["affected"],
                    "subject": a["raw"],
                    "authority": a["authority"],
                    "source_url": a["source_url"],
                }
                for a in amendments
            ],
        }
        has_events = bool(result["amendments"])
        dated_acts = sum(1 for v in versions if v["source_authority"])
        if versions and not has_events and (len(versions) > 1 or dated_acts):
            # The point-in-time corpora (N.D.C.C. Stage 2 derived DB; const /
            # rules / admin with several versions) carry the chronology IN the
            # versions: each names the act that wrote it. Saying "no amendment
            # events recorded" there misreads a full history as an empty one.
            result["note"] = (
                f"{len(versions)} dated version(s), {dated_acts} with a named enacting authority "
                "(source_authority); the chronology is the captured_versions list, "
                "not a separate amendment table. A version's date_basis says how "
                "its start date is known (act, floor, reviser-estimated, ...). "
                "Use lookup_authority(..., as_of_date=...) for any version's full text."
            )
        elif versions and not has_events:
            result["note"] = (
                "No amendment events recorded and a single captured version with no "
                "enacting authority: the text as published, history not compiled."
            )
        elif has_events:
            result["note"] = (
                "Amendment events list the chronology; full prior text is only "
                "available for captured_versions. Use lookup_authority(..., "
                "as_of_date=) to read a captured version."
            )
            if merged_events is not None:
                result["note"] += (
                    " Events recorded under this provision's pre-1981 and modern "
                    "numberings are merged into one timeline (see each event's "
                    "recorded_under)."
                )
        # 1889<->1981 renumbering lineage: link an original §-cite / amendment
        # article to its modern home, or a modern cite to its original predecessor.
        if ckind == "const" and _const_crosswalk_available(conn, alias):
            preds, succs = _const_crosswalk_links(conn, alias, prov["citation"])
            reorg = {}
            if preds:
                reorg["renumbered_from"] = sorted(set(preds))
            if succs == ["__appendix__"]:
                reorg["renumbered_to"] = "repealed / retained in appendix (no modern successor)"
            elif succs:
                reorg["renumbered_to"] = sorted(set(succs))
            if reorg:
                reorg["source"] = _REORG_SOURCE
                reorg["note"] = (
                    "The 1981 reorganization renumbered the Constitution; read either "
                    "citation at any date via lookup_authority(..., as_of_date=)."
                )
                result["reorganization"] = reorg
        # Court rules: the court's cumulative explanatory note, verbatim,
        # with its dated paragraphs, SOURCES rows and cross references.
        if ckind == "rule":
            note = rule_notes.fetch(conn, alias, prov["id"])
            if note:
                result["explanatory_note"] = note
        if compact:
            result["compact"] = True
            for v in result.get("captured_versions", []):
                v.pop("excerpt", None)
                v.pop("source_url", None)
            amends = result.get("amendments", [])
            compact_amends = []
            for a in amends[-25:]:
                ca = {
                    k: a[k]
                    for k in ("amendment_number", "action", "effective_date", "authority", "recorded_under")
                    if k in a and a[k] is not None
                }
                compact_amends.append(ca)
            if len(amends) > 25:
                result["amendments_truncated"] = True
            result["amendments"] = compact_amends
        return _cap_response(result, list_key="amendments")
    finally:
        conn.close()


@tool(description="Full-text search across ND primary-law corpora (N.D.C.C., Constitution, Court Rules, N.D.A.C., NDJI), optionally filtered by corpus_name or as_of_date.", annotations=_READ_ONLY_TOOL)
def search_authority(
    query: str, corpus_name: str | None = None,
    as_of_date: str | None = None, limit: int = 20,
) -> dict:
    """Full-text search across ND primary law (Constitution, court rules,
    statutes, administrative code).

    Searches provision text and headings. By default returns the version
    currently in force; pass ``as_of_date`` (ISO ``YYYY-MM-DD``) to search the
    text as it read on that date. Restrict to one corpus with ``corpus_name``
    ('const', 'rule', 'ndcc', or 'admin'). Each hit's ``excerpt`` is the
    matched passage with the matching terms marked ``>>>term<<<`` (the same
    convention as search_opinions); when the match falls only in the citation
    or heading, the excerpt is that field instead.

    Args:
        query: Search terms (FTS5 syntax; e.g. 'search seizure', '"probable cause"').
        corpus_name: Optional corpus filter ('const' | 'rule' | 'ndcc' | 'admin';
            'ndji', the pattern jury instructions, where installed and only when named).
        as_of_date: Optional ISO date; search text in force then (default: current).
        limit: Max results across all corpora (default 20, max 100).
    """
    limit = min(limit, 100)
    conn = _conn_with_corpora()
    try:
        if corpus_name == "ndji":
            if "ndji" not in {r["name"] for r in conn.execute("PRAGMA database_list")}:
                return {"found": False, "query": query,
                        "error": f"The {ndji_corpus.NDJI_CORPUS['label']} corpus is not installed on this server."}
            try:
                hits = ndji_corpus.search(conn, _fts(query), limit)
            except sqlite3.OperationalError as e:
                return {"error": f"search failed for corpus ndji: {e}"}
            return {"found": bool(hits), "query": query, "as_of_date": None,
                    "corpora_searched": ["ndji"], "count": len(hits), "results": hits}
        attached = _attached_corpora(conn)
        if corpus_name:
            if corpus_name not in corpus.CORPORA:
                return {"error": f"Unknown corpus {corpus_name!r}; expected one of {list(corpus.CORPORA)}."}
            attached = {k: v for k, v in attached.items() if k == corpus_name}
        if not attached:
            return {"found": False, "query": query,
                    "error": "No matching primary-law corpus is installed on this server."}

        # Collect each corpus's best matches separately, then round-robin merge
        # so no single corpus crowds the others out of a small result set.
        per_corpus: dict[str, list[dict]] = {}
        for name, alias in attached.items():
            q = f"{alias}."
            if as_of_date is None:
                where = "v.id = p.current_version_id"
                params: tuple = (_fts(query), limit)
            else:
                where = ("COALESCE(v.effective_start,'0000-01-01') <= ? "
                         "AND COALESCE(v.effective_end, ?) > ?")
                params = (_fts(query), as_of_date, corpus.OPEN_ENDED, as_of_date, limit)
            # Two snippets: the text-column passage is what a reader wants,
            # but when the only match is in the citation/heading column it
            # comes back unmarked, so fall back to the best-scoring column.
            sql = (
                f"SELECT p.citation, p.heading, v.effective_start, v.effective_end, "
                f"       {{excerpts}} "
                f"FROM {q}provisions_fts f "
                f"JOIN {q}provision_versions v ON v.id = f.rowid "
                f"JOIN {q}provisions p ON p.id = v.provision_id "
                f"WHERE f.provisions_fts MATCH ? AND {where} "
                f"ORDER BY rank LIMIT ?"
            )
            try:
                rows = excerpts.fetch(
                    conn, sql, params,
                    {"excerpt": (2, ">>>", "<<<", "…", 40), "excerpt_any": (-1, ">>>", "<<<", "…", 40)},
                    table="f.provisions_fts", source=f"{q}provisions_fts f")
            except sqlite3.OperationalError as e:
                return {"error": f"search failed for corpus {name}: {e}"}
            per_corpus[name] = [{
                "corpus": name,
                "citation": r["citation"],
                "heading": r["heading"],
                "effective_start": r["effective_start"],
                "is_current": corpus.row_in_force(r),
                "excerpt": r["excerpt"] if ">>>" in r["excerpt"] else r["excerpt_any"],
            } for r in rows]

        # Round-robin: take the i-th best from each corpus in turn until full.
        hits: list[dict] = []
        for i in range(max((len(v) for v in per_corpus.values()), default=0)):
            for name in attached:
                if i < len(per_corpus[name]):
                    hits.append(per_corpus[name][i])
            if len(hits) >= limit:
                break
        hits = hits[:limit]
        return {
            "found": bool(hits),
            "query": query,
            "as_of_date": as_of_date,
            "corpora_searched": list(attached),
            "count": len(hits),
            "results": hits,
            **({"coverage_note": corpus.PRE_1997_COVERAGE}
               if as_of_date and as_of_date < corpus.FLOOR_1997 and "ndcc" in attached else {}),
        }
    finally:
        conn.close()


@tool(description="Find ND opinions textually and citation-wise similar to a seed opinion.", annotations=_READ_ONLY_TOOL)
def more_like_this(citation: str, limit: int = 10) -> list[dict]:
    """Find opinions doctrinally similar to a given case (hybrid ranking).

    Blends two signals: co-citation (sharing the same cited authorities) and
    keyword overlap (shared salient terms). Each result reports both sub-scores
    so the ranking is explainable.

    Args:
        citation: A citation or case name identifying the seed opinion.
        limit: Maximum related opinions (default 10, max 30).
    """
    limit = min(limit, 30)
    conn = get_connection(DB_PATH, read_only=True)
    try:
        row, _matched_by, candidates = _resolve_opinion(conn, citation)
        if row is None:
            err = {"error": (f"No opinion found for: {citation}" if not candidates
                             else "Ambiguous — multiple opinions match.")}
            if candidates:
                err["candidates"] = candidates
            return [err]

        oid = row["id"]

        cocite = conn.execute(
            """SELECT tc2.opinion_id AS oid, COUNT(*) AS shared
               FROM text_citations tc1
               JOIN text_citations tc2 ON tc2.normalized = tc1.normalized
               WHERE tc1.opinion_id = ? AND tc2.opinion_id != ?
               GROUP BY tc2.opinion_id HAVING shared >= 2
               ORDER BY shared DESC LIMIT 60""",
            (oid, oid),
        ).fetchall()
        cocite_map = {r["oid"]: r["shared"] for r in cocite}

        kw_map: dict[int, float] = {}
        terms = research.salient_terms(row["text_content"], 12)
        if terms:
            fts = " OR ".join(f'"{t}"' for t in terms)
            try:
                kw_rows = conn.execute(
                    """SELECT opinions_fts.rowid AS oid, rank
                       FROM opinions_fts WHERE opinions_fts MATCH ?
                       ORDER BY rank LIMIT 80""",
                    (fts,),
                ).fetchall()
                for r in kw_rows:
                    if r["oid"] != oid:
                        kw_map[r["oid"]] = -float(r["rank"])  # higher = better
            except sqlite3.OperationalError:
                pass

        cands = set(cocite_map) | set(kw_map)
        if not cands:
            return []
        max_shared = max(cocite_map.values()) if cocite_map else 1
        kw_vals = list(kw_map.values())
        kw_lo, kw_hi = (min(kw_vals), max(kw_vals)) if kw_vals else (0.0, 1.0)
        kw_span = (kw_hi - kw_lo) or 1.0

        scored = []
        for cid in cands:
            shared = cocite_map.get(cid, 0)
            n_cite = shared / max_shared
            n_kw = ((kw_map[cid] - kw_lo) / kw_span) if cid in kw_map else 0.0
            scored.append((0.5 * n_cite + 0.5 * n_kw, shared, n_kw, cid))
        scored.sort(reverse=True)

        results = []
        for score, shared, n_kw, cid in scored[:limit]:
            crow = conn.execute(
                "SELECT id, case_name, date_filed FROM opinions WHERE id = ?", (cid,)
            ).fetchone()
            results.append({
                "oid": cid,
                "case_name": crow["case_name"],
                "date_filed": crow["date_filed"],
                "citations": _get_citations(conn, cid),
                "shared_authorities": shared,
                "keyword_score": round(n_kw, 3),
                "score": round(score, 3),
            })
        return results
    finally:
        conn.close()


@tool(description="Scan draft text for ND case citations and flag any with negative treatment signals (overruled, abrogated, superseded) in citing opinions.", annotations=_READ_ONLY_TOOL)
def detect_overruled_in_draft(
    draft_text: str,
    scan_limit: int = 200,
    max_cases: int = 60,
) -> dict:
    """Proofreading pass: flag cited cases that later opinions may have
    overruled, superseded, abrogated, or distinguished.

    Extracts every ND / N.W. / N.D. case citation in the draft, resolves each
    to a corpus opinion, and runs it through the citator. Cases with a possible-
    negative or distinguished signal are flagged with the citing context for
    human verification; the rest are reported as clear.

    IMPORTANT (same caution as the citator): signals are heuristic and
    sentence-local, NOT a "still good law" verdict. ALWAYS read each flagged
    entry — and the full citing opinion — before relying on it. Citations that
    don't resolve to a corpus opinion (foreign/federal cases, or typos) are
    listed under `unresolved` and were NOT checked; absence of a flag is not
    assurance a case is good law.

    Args:
        draft_text: The text of the draft opinion or memo.
        scan_limit: Max citing opinions to scan per cited case (default 200).
        max_cases: Max distinct cited cases to check (default 60).
    """
    conn = get_connection(DB_PATH, read_only=True)
    try:
        spans = draftcheck.case_cite_spans(draft_text)
        for s in spans:
            s["antecedent"] = draftcheck.antecedent_name(draft_text, s["start"])
        resolved: dict[int, str] = {}
        unresolved: list[str] = []
        ambiguous: dict[str, dict] = {}
        for s in spans:
            c = s["citation"]
            row, rows = _resolve_case_span(conn, draft_text, s, spans)
            if row is not None:
                resolved.setdefault(row["id"], c)
            elif not rows:
                if c not in unresolved:
                    unresolved.append(c)
            elif c not in ambiguous:
                ambiguous[c] = {"cited_as": c, "note": SHARED_CITE_NOTE,
                                "candidates": [_name_candidate(conn, r) for r in rows[:10]]}
        # a shared cite some other span in the draft settled is not ambiguous
        for c in [c for c, a in ambiguous.items()
                  if any(x["id"] in resolved for x in a["candidates"] if "id" in x)]:
            del ambiguous[c]

        oids = list(resolved)[:max_cases]
        flagged, clear = [], []
        for oid in oids:
            total, scanned, counts, entries = _scan_treatment(conn, oid, scan_limit)
            neg = [e for e in entries
                   if e["signal"] in (memo.NEGATIVE, memo.DISTINGUISHED)]
            crow = conn.execute(
                "SELECT case_name FROM opinions WHERE id = ?", (oid,)
            ).fetchone()
            item = {
                "case_name": crow["case_name"],
                "cited_as": resolved[oid],
                "primary_citation": proofread.primary_cite(_citation_rows(conn, oid)),
                "oid": oid,
                "total_citing": total,
                "scanned": scanned,
                "signal_counts": counts,
            }
            if neg:
                neg.sort(key=lambda e: e["date_filed"] or "", reverse=True)
                neg.sort(key=lambda e: memo.SIGNAL_ORDER[e["signal"]])
                item["treatment_entries"] = neg
                flagged.append(item)
            else:
                clear.append(item)

        flagged.sort(key=lambda i: i["signal_counts"][memo.NEGATIVE], reverse=True)

        return {
            "cases_cited": len(resolved),
            "checked": len(oids),
            "flagged_count": len(flagged),
            "flagged": flagged,
            "clear": clear,
            "unresolved": unresolved,
            "ambiguous": list(ambiguous.values()),
            "truncated": len(resolved) > max_cases,
            "note": (
                "Heuristic proofreading aid, NOT a still-good-law verdict. "
                "Treatment signals are sentence-local and a citing sentence may "
                "use a treatment word about a different case — ALWAYS read each "
                "flagged entry and the full citing opinion. `unresolved` cites "
                "(foreign/federal or not in the corpus) were NOT checked, and an "
                "absent flag is not assurance a case remains good law. "
                "`ambiguous` cites are reporter pages shared by several opinions "
                "that nothing in the draft (case name, parallel cite, pinpoint) "
                "singles out; they were NOT checked."
            ),
        }
    finally:
        conn.close()


_SEVERITY_RANK = {"S1": 1, "S2": 2, "S3": 3, "S4": 4, "S5": 5}
_DRAFT_CHECKS = ("citations", "quotations", "treatment", "currency")


def _draft_ctx(draft_text: str, start: int, end: int) -> str:
    return memo.context_window(draft_text, start, end, before=100, after=100)


def _flag(severity: str, ftype: str, message: str, **evidence) -> dict:
    return {"severity": severity, "type": ftype, "message": message, **evidence}


@tool(description="Run automated checks on draft text: citation verification, quotation accuracy, negative treatment, and point-in-time statutory currency (checks configurable).", annotations=_READ_ONLY_TOOL)
def check_draft(
    draft_text: str,
    as_of_date: str | None = None,
    checks: list[str] | None = None,
    max_cases: int = 60,
    max_quotes: int = 40,
    scan_limit: int = 200,
) -> dict:
    """One-call cite-check of a draft opinion, memo, or brief: verify every
    citation, every attributed quotation, negative treatment of cited cases,
    and the currency of cited authorities — a severity-ranked flag report.

    Checks (all on by default, select with `checks`):
      citations  — every ND case cite resolves (typo catch), case-name drift
                   vs the canonical caption, missing neutral cite, statutory
                   subsection pinpoints validated against the provision;
      quotations — every quotation attributed to a nearby cite is located in
                   that authority's text (typography-tolerant; word-level diff
                   on mismatch); statutes/rules/const quotes are also retried
                   against OTHER captured versions to catch quoting since-
                   amended text;
      treatment  — cited cases run through the citator; possible-negative /
                   distinguished citing sentences surface (same engine as
                   detect_overruled_in_draft, which remains the cheap
                   treatment-only pass);
      currency   — repealed / superseded / not-in-force authorities, checked
                   at `as_of_date` when given (offense/contract date); and a
                   cited case that cites an N.D.C.C. section but was filed
                   before the section's current text took effect
                   (`construed_earlier_version`, S4).

    Severities: S1 misquotation or quote-of-superseded-text · S2 citation
    doesn't resolve · S3 possible negative treatment · S4 authority currency /
    bad pinpoint · S5 name drift / missing neutral cite.

    What it saw and did NOT check is in `unchecked.citations_seen_not_checked`,
    by kind: federal and other states' cases, statutes and rules, and North
    Dakota forms this tool does not verify (session laws, jury instructions,
    Attorney General and ethics opinions, earlier codes), these last with the
    tool to check them with. No flags means nothing wrong was found in what WAS
    checked; report this list along with the flags.

    Heuristic and NON-authoritative throughout: extraction is regex-based, quote
    attribution follows the nearest-cite convention and can misattribute,
    bracketed alterations and ellipses in quotes surface as differences, and
    treatment signals are sentence-local. Read every flag's context before
    acting on it. A draft spanning several operative dates needs per-authority
    lookup_authority calls — `as_of_date` anchors the whole draft.

    Args:
        draft_text: The draft's full text.
        as_of_date: Optional ISO date anchoring authority currency (default:
            current law).
        checks: Subset of ["citations","quotations","treatment","currency"]
            (default all).
        max_cases: Citator budget — max distinct cases scanned (default 60).
        max_quotes: Max attributed quotations verified (default 40).
        scan_limit: Citing-opinion scan cap per case (default 200).
    """
    active = set(checks) if checks else set(_DRAFT_CHECKS)
    unknown = active - set(_DRAFT_CHECKS)
    if unknown:
        return {"error": f"Unknown checks {sorted(unknown)}; "
                         f"valid: {list(_DRAFT_CHECKS)}"}

    ext = draftcheck.extract_all(draft_text)
    flags: list[dict] = []
    clear_citations: list[dict] = []
    unchecked: dict = {}

    conn = _conn_with_corpora()
    try:
        attached = _attached_corpora(conn)

        # ---- cases: resolve every distinct cite --------------------------
        by_cite: dict[str, list[dict]] = {}
        for c in ext["cases"]:
            by_cite.setdefault(c["citation"], []).append(c)
        # Resolved per SPAN, not per cite string: a reporter page shared by
        # several opinions can name a different case at each place it is cited
        # (_resolve_case_span; corpus report f8c02d4cdac8, 2026-12-14).
        resolved_cite_to_oid: dict[str, int] = {}   # cites every span resolved alike
        span_oid: dict[int, int] = {}               # span start -> opinion id
        op_info: dict[int, dict] = {}
        ambiguous_spans: dict[str, tuple[dict, list]] = {}
        for cite, spans in by_cite.items():
            oids_for_cite: set[int | None] = set()
            for s in spans:
                row, rows = _resolve_case_span(conn, draft_text, s, ext["cases"])
                if row is None and not rows:
                    oids_for_cite.add(None)
                    continue
                if row is None:
                    ambiguous_spans.setdefault(cite, (s, rows))
                    oids_for_cite.add(None)
                    continue
                oids_for_cite.add(row["id"])
                span_oid[s["start"]] = row["id"]
                info = op_info.setdefault(
                    row["id"], {"row": row, "cites": set(), "antecedents": set(),
                                "paragraphs": set(), "first_span": s})
                info["cites"].add(cite)
                info["paragraphs"].update(s.get("paragraphs") or ())
                if s.get("antecedent"):
                    info["antecedents"].add(s["antecedent"])
            if len(oids_for_cite) == 1 and None not in oids_for_cite:
                resolved_cite_to_oid[cite] = next(iter(oids_for_cite))
            if oids_for_cite == {None} and cite not in ambiguous_spans:
                if "citations" in active:
                    flags.append(_flag(
                        "S2", "unresolved_case_cite",
                        f"Citation {cite!r} does not resolve to any ND opinion "
                        "— possible typo (or a non-ND case in an ND reporter "
                        "format).",
                        cited_as=cite,
                        draft_context=_draft_ctx(draft_text, spans[0]["start"],
                                                 spans[0]["end"]),
                    ))
        if "citations" in active:
            for cite, (s, rows) in ambiguous_spans.items():
                # another place in the draft settled this cite (e.g. the case
                # name given once in full): a bare repeat is not flagged
                if any(r["id"] in op_info and cite in op_info[r["id"]]["cites"]
                       for r in rows):
                    continue
                flags.append(_flag(
                    "S2", "ambiguous_shared_cite",
                    f"Citation {cite!r} is a reporter page shared by "
                    f"{len(rows)} opinions, and nothing with it (case name, "
                    "parallel cite, page pinpoint) says which is meant — it "
                    "was not checked. " + SHARED_CITE_NOTE,
                    cited_as=cite,
                    candidates=[_name_candidate(conn, r) for r in rows[:10]],
                    draft_context=_draft_ctx(draft_text, s["start"], s["end"]),
                ))

        if "citations" in active:
            for oid, info in op_info.items():
                row = info["row"]
                canon_cmp = draftcheck.strip_caption_annotations(
                    row["case_name"])
                for name in sorted(info["antecedents"]):
                    if not (proofread.names_match(name, row["case_name"])
                            or proofread.names_match(name, canon_cmp)):
                        flags.append(_flag(
                            "S5", "case_name_drift",
                            f"Draft cites {sorted(info['cites'])[0]} as "
                            f"{name!r} but the canonical caption is "
                            f"{row['case_name']!r} — verify the right case is "
                            "cited.",
                            written_name=name,
                            canonical_name=row["case_name"],
                            similarity=round(proofread.name_similarity(
                                name, row["case_name"]), 3),
                            cited_as=sorted(info["cites"]),
                        ))
                crows = _citation_rows(conn, oid)
                neutral = next((c["citation"] for c in crows
                                if c["reporter"] == "ND-neutral"), None)
                if neutral and neutral not in info["cites"]:
                    flags.append(_flag(
                        "S5", "missing_neutral_cite",
                        f"{row['case_name']} is cited without its neutral "
                        f"cite {neutral}.",
                        cited_as=sorted(info["cites"]),
                        suggested_citation=proofread.format_redbook(
                            row["case_name"],
                            proofread.order_citations(crows)[0],
                            row["date_filed"]),
                    ))
                # A paragraph past the last one is a wrong pinpoint. One missing
                # from the middle may be a marker our text lost, so it is
                # reported as unchecked. An opinion with no markers has none to test.
                have = {n for n, _ in proofread.paragraph_markers(row["text_content"] or "")}
                for n in sorted(info["paragraphs"] - have):
                    if have and n > max(have):
                        flags.append(_flag(
                            "S4", "paragraph_not_in_opinion",
                            f"The draft pinpoints ¶ {n} of {row['case_name']}, but "
                            f"the opinion ends at ¶ {max(have)}.",
                            cited_as=sorted(info["cites"]), paragraph=n,
                        ))
                    else:
                        unchecked.setdefault("paragraph_pinpoints", []).append({
                            "cited_as": sorted(info["cites"]), "paragraph": n,
                            "reason": ("the stored text has no marker for this paragraph" if have
                                       else "the stored text has no paragraph numbers"),
                        })
                clear_citations.append({
                    "type": "case",
                    "cited_as": sorted(info["cites"]),
                    "canonical": row["case_name"],
                    "primary_citation": proofread.primary_cite(crows),
                })

        # ---- authorities: resolve + currency + pinpoint oracle -----------
        by_auth: dict[tuple[str, str], list[dict]] = {}
        for a in ext["authorities"]:
            by_auth.setdefault((a["kind"], a["citation"]), []).append(a)
        auth_provisions: dict[str, sqlite3.Row] = {}   # citation -> version row
        rule_blocks: dict[str, tuple[str, str]] = {}   # Jud. Conduct rule cite -> (number, text)
        for (kind, citation), spans in sorted(by_auth.items(),
                                              key=lambda kv: kv[0][1]):
            alias = attached.get(KIND_TO_CORPUS[kind])
            if not alias:
                unchecked.setdefault("corpora_not_installed", set()).add(
                    corpus.CORPORA[KIND_TO_CORPUS[kind]]["label"])
                continue
            q = f"{alias}."
            res = resolver.resolve(conn, citation)
            split = corpus.split_chapter_citation(citation)
            if split:
                ckind, chnum = split
                # a chapter repealed whole has no section left in
                # `provisions`, but the resolver knows it
                ch = res.row if res.kind == "chapter" else None
                exists = ch is not None or conn.execute(
                    f"SELECT 1 FROM {q}provisions WHERE citation LIKE ? LIMIT 1",
                    (f"{corpus.NUMBERED_CODES[ckind][0]}{chnum}-%",),
                ).fetchone()
                if ch is not None and ch["status"] != "active" and "currency" in active:
                    flags.append(_flag(
                        "S4", "authority_not_active",
                        f"{citation} is {ch['status']}"
                        + (f" — {ch['repeal_note']}" if ch["repeal_note"] else "")
                        + ". Confirm the draft means the chapter as it stood, not current law.",
                        cited_as=citation, status=ch["status"],
                    ))
                if exists:
                    clear_citations.append({"type": kind, "cited_as": citation,
                                            "canonical": citation,
                                            **({"status": ch["status"]} if ch is not None else {})})
                elif "citations" in active:
                    flags.append(_flag(
                        "S2", "unresolved_authority",
                        f"No {citation.split(' ch. ')[0]} chapter {chnum} exists — possible typo.",
                        cited_as=citation,
                        draft_context=_draft_ctx(draft_text, spans[0]["start"],
                                                 spans[0]["end"]),
                    ))
                continue
            stored = res.citation if res.found and res.kind == "provision" else citation
            prov = corpus.lookup_provision_version(conn, alias, stored, as_of_date)
            # A Code of Judicial Conduct rule is stored inside its Canon: a
            # number the Canon has no heading for does not exist, and a
            # quotation is checked against the rule's own text.
            jr = corpus.jud_conduct_rule(citation) if prov is not None and kind == "court_rule" else None
            if jr and prov["citation"] == jr[0]:
                block = corpus.jud_conduct_rule_slice(prov["text_content"], jr[1])
                if block is None:
                    if "citations" in active:
                        flags.append(_flag(
                            "S2", "unresolved_authority",
                            f"{jr[0]} has no Rule {jr[1]} — possible typo.",
                            cited_as=citation,
                            draft_context=_draft_ctx(draft_text, spans[0]["start"], spans[0]["end"]),
                        ))
                    continue
                rule_blocks[citation] = (jr[1], block)
            if prov is None:
                key = corpus.resolve_cite_key(conn, alias, stored)
                floor = (conn.execute(
                    f"SELECT MIN(COALESCE(v.effective_start, '0000-01-01')) "
                    f"FROM {alias}.provisions p JOIN {alias}.provision_versions v "
                    f"  ON v.provision_id = p.id WHERE p.cite_key = ?",
                    (key,)).fetchone()[0] if key is not None else None)
                if (key is not None and "currency" in active and as_of_date
                        and floor and as_of_date < floor):
                    # A date before the earliest captured version is a gap in
                    # the corpus, not a finding about the law: the provision
                    # may well have been in force then (JT 2026-10-24).
                    unchecked.setdefault("currency_capture_gap", []).append({
                        "cited_as": citation,
                        "reason": f"no text captured before {floor}",
                    })
                elif key is not None and "currency" in active:
                    flags.append(_flag(
                        "S4", "no_version_in_force",
                        f"{citation} exists but has no version in force on "
                        f"{as_of_date or 'the current date'} (repealed, or "
                        "enacted later).",
                        cited_as=citation, as_of_date=as_of_date,
                        draft_context=_draft_ctx(draft_text, spans[0]["start"],
                                                 spans[0]["end"]),
                    ))
                elif key is None and "citations" in active:
                    flags.append(_flag(
                        "S2", "unresolved_authority",
                        f"{citation} does not match any provision in the "
                        "corpus — possible typo.",
                        cited_as=citation,
                        draft_context=_draft_ctx(draft_text, spans[0]["start"],
                                                 spans[0]["end"]),
                    ))
                continue
            auth_provisions[citation] = prov
            # With no date asked, a section whose only text is posted for a day
            # still ahead resolves to that text. It is not the law yet.
            if ("currency" in active and as_of_date is None
                    and (prov["effective_start"] or "") > datetime.date.today().isoformat()):
                flags.append(_flag(
                    "S4", "not_yet_in_force",
                    f"{prov['citation']} takes effect {prov['effective_start']}; the text "
                    "held for it is not yet in force.",
                    cited_as=citation, effective_start=prov["effective_start"],
                    draft_context=_draft_ctx(draft_text, spans[0]["start"], spans[0]["end"]),
                ))
            # A cited case that itself cites this N.D.C.C. section but was filed
            # before the section's current text took effect construed an earlier
            # version. Skipped when the draft is anchored before that date: then
            # the earlier text is the one the draft means.
            if ("currency" in active and KIND_TO_CORPUS[kind] == "ndcc"
                    and prov["effective_end"] is None and op_info):
                stamp = current_since.fetch(conn, alias, prov["provision_id"])
                if stamp and stamp["effective"] and not (
                        as_of_date and as_of_date < stamp["effective"]):
                    for oid, info in sorted(op_info.items()):
                        row = info["row"]
                        if current_since.opinion_relation(stamp, row["date_filed"]) != "earlier":
                            continue
                        if not conn.execute(
                                "SELECT 1 FROM text_citations WHERE opinion_id = ? "
                                "AND normalized = ? LIMIT 1",
                                (oid, prov["citation"])).fetchone():
                            continue
                        flags.append(_flag(
                            "S4", "construed_earlier_version",
                            f"{row['case_name']} ({row['date_filed'][:4]}) cites "
                            f"{prov['citation']} but was filed before its current "
                            f"text took effect: "
                            f"{current_since.sentence(stamp)} Confirm the case "
                            "construed language the current text keeps.",
                            cited_as=sorted(info["cites"]),
                            authority=prov["citation"],
                            current_text_effective=stamp["effective"],
                            acts=stamp["acts"],
                        ))
            if "currency" in active and prov["status"] != "active":
                # where the text went, as a suggestion: the old cite is right
                # for conduct before the move, so the draft is never rewritten
                moved = (xwalk.successors(conn, alias, prov["citation"])
                         if KIND_TO_CORPUS[kind] == "ndcc" else [])
                suggestion = ""
                if moved:
                    suggestion = (
                        " " + " ".join(xwalk.summary(r) for r in moved)
                        + f" {prov['citation']} is the correct citation for conduct before "
                        + (moved[0]["effective_date"] if len(moved) == 1 else "the effective date")
                        + "; for later conduct, consider the new location. Compare the wording "
                          "before treating the two as the same.")
                flags.append(_flag(
                    "S4", "authority_not_active",
                    f"{prov['citation']} is {prov['status']}"
                    + (f" (a version was in force on {as_of_date})"
                       if as_of_date else "")
                    + " — confirm the draft means the provision as it stood, "
                      "not current law." + suggestion,
                    cited_as=citation, status=prov["status"],
                    **({"successor": [xwalk.block(r, "successor") for r in moved]} if moved else {}),
                ))
            if "citations" in active and kind == "statute":
                pins = {s["pincite"] for s in spans if s.get("pincite")}
                if pins:
                    stored = {
                        r["pincite"] for r in conn.execute(
                            f"SELECT pincite FROM {q}provision_subsections "
                            f"WHERE version_id = ?", (prov["id"],))
                    } if conn.execute(
                        f"SELECT 1 FROM {q}sqlite_master WHERE type='table' "
                        f"AND name='provision_subsections'").fetchone() else set()
                    for p in sorted(pins - stored) if stored else []:
                        flags.append(_flag(
                            "S4", "pincite_not_in_provision",
                            f"The draft pinpoints {prov['citation']}{p}, but "
                            "the provision's subsection index has no such "
                            "path — verify the subsection.",
                            cited_as=f"{citation}{p}",
                        ))
            clear_citations.append({
                "type": kind, "cited_as": citation,
                "canonical": prov["citation"], "status": prov["status"],
            })

        # ---- quotations --------------------------------------------------
        unattributed: list[dict] = []
        quotes_checked = quotes_clear = quotes_over_budget = 0
        if "quotations" in active:
            for qt in ext["quotes"]:
                cite = qt.get("cite")
                if cite is None:
                    unattributed.append({
                        "quote": qt["quote"][:160]
                        + ("…" if len(qt["quote"]) > 160 else ""),
                        "draft_context": _draft_ctx(draft_text, qt["start"],
                                                    qt["end"]),
                    })
                    continue
                if quotes_checked >= max_quotes:
                    quotes_over_budget += 1
                    continue
                quotes_checked += 1
                attributed_to = cite["citation"]
                if cite["kind"] == "case":
                    oid = (span_oid.get(cite.get("ref_start", cite.get("start")))
                           or resolved_cite_to_oid.get(attributed_to))
                    if oid is None:
                        unchecked.setdefault(
                            "quotes_with_unresolved_target", []).append(
                                attributed_to)
                        continue
                    target_text = op_info[oid]["row"]["text_content"]
                    target_label = (f"{op_info[oid]['row']['case_name']}, "
                                    f"{attributed_to}")
                else:
                    prov = auth_provisions.get(attributed_to)
                    if prov is None:
                        unchecked.setdefault(
                            "quotes_with_unresolved_target", []).append(
                                attributed_to)
                        continue
                    target_text = prov["text_content"]
                    target_label = prov["citation"]
                    if attributed_to in rule_blocks:
                        target_text = rule_blocks[attributed_to][1]
                        target_label = attributed_to

                loc = proofread.locate_quote(target_text, qt["quote"])
                if loc.get("found"):
                    if loc.get("omits_negation"):
                        flags.append(_flag(
                            "S1", "ellipsis_omits_negation",
                            f"The quotation attributed to {target_label} replaces words that "
                            "include a negation with an ellipsis. Check that the omission does "
                            "not change the meaning.",
                            attributed_to=target_label, quote=qt["quote"][:200],
                            omitted=loc["omits_negation"],
                            draft_context=_draft_ctx(draft_text, qt["start"], qt["end"]),
                        ))
                        continue
                    # Stage 4 ruling 4: a version no source confirms (the old side of an
                    # amending act, tier 2) cannot VERIFY a quotation; it can only agree
                    recital = (corpus.recital_of(prov) if cite["kind"] != "case" else None)
                    if recital and recital["unverified"]:
                        unchecked.setdefault("quotes_matching_unverified_recital", []).append({
                            "attributed_to": target_label,
                            "quote": qt["quote"][:160],
                            "recited_by": recital["act"],
                            "reason": "the quotation matches, but the only text held for "
                                      f"{as_of_date or 'that date'} is the existing law as "
                                      f"{recital['act']} recited it when amending the section; "
                                      "no other source confirms it. Read the act.",
                        })
                        continue
                    # JT 2026-12-15 (ruling 1): a version served back to 1997 on the inference
                    # that no act touched the section cannot VERIFY a quotation for a date
                    # before its first capture; it can only agree
                    cap = (corpus.inferred_floor_of(prov) if cite["kind"] != "case" else None)
                    if cap and as_of_date and as_of_date < cap:
                        unchecked.setdefault("quotes_matching_inferred_text", []).append({
                            "attributed_to": target_label,
                            "quote": qt["quote"][:160],
                            "first_captured": cap,
                            "reason": "the quotation matches, but the text held for "
                                      f"{as_of_date} was first captured on {cap} and is served for "
                                      "earlier dates only because "
                                      + (f"{prov['source_authority']}, as read by machine from the printed "
                                         "volume, has the same words and no later act was found to change "
                                         "them before then."
                                         if "act-1961-95:" in (corpus._row_get(prov, "loader_flags") or "") else
                                         "no act in the session-law index touched the section before then.")
                                      + " Confirm against the session laws.",
                        })
                        continue
                    quotes_clear += 1
                    continue
                # Provision miss: retry every other captured version — a hit
                # means the draft quotes text that has since been amended.
                drifted = None
                # the text compared is itself inferred before its first capture: say so
                cap = (corpus.inferred_floor_of(prov) if cite["kind"] != "case" else None)
                inferred = (f" The text held for {as_of_date} was first captured on {cap} and its use for an "
                            "earlier date is an inference: confirm against the session laws."
                            if cap and as_of_date and as_of_date < cap else "")
                if cite["kind"] != "case":
                    prov = auth_provisions[attributed_to]
                    rule_no = rule_blocks.get(attributed_to, (None,))[0]
                    for v in conn.execute(
                        f"SELECT * "
                        f"FROM {attached[KIND_TO_CORPUS[cite['kind']]]}."
                        f"provision_versions WHERE provision_id = ? AND id != ?",
                        (prov["provision_id"], prov["id"]),
                    ):
                        old_text = (corpus.jud_conduct_rule_slice(v["text_content"], rule_no) or ""
                                    if rule_no else v["text_content"])
                        if proofread.locate_quote(old_text, qt["quote"]).get("found"):
                            drifted = v
                            break
                if drifted is not None:
                    flags.append(_flag(
                        "S1", "quotes_superseded_text",
                        f"The quotation attributed to {target_label} matches "
                        f"the version in force {drifted['effective_start'] or '?'}"
                        f" – {drifted['effective_end'] or 'present'}, not the "
                        f"version in force on "
                        f"{as_of_date or 'the current date'} — the text has "
                        "been amended."
                        + (f" The matched version is a recital: the existing law as "
                           f"{corpus.recital_of(drifted)['act']} printed it"
                           + (", confirmed by no other source." if corpus.recital_of(drifted)["unverified"] else ".")
                           if corpus.recital_of(drifted) else "")
                        + inferred,
                        attributed_to=target_label,
                        quote=qt["quote"][:200],
                        matched_version={
                            "effective_start": drifted["effective_start"],
                            "effective_end": drifted["effective_end"],
                            **({"recited_by": corpus.recital_of(drifted)["act"],
                                "unverified_recital": corpus.recital_of(drifted)["unverified"]}
                               if corpus.recital_of(drifted) else {})},
                        draft_context=_draft_ctx(draft_text, qt["start"],
                                                 qt["end"]),
                    ))
                else:
                    flags.append(_flag(
                        "S1", "misquotation",
                        f"The quotation attributed to {target_label} is not a "
                        "verbatim match — see the word-level differences (or "
                        "the attribution heuristic picked the wrong cite)." + inferred,
                        attributed_to=target_label,
                        quote=qt["quote"][:200],
                        similarity=loc.get("similarity"),
                        differences=loc.get("differences"),
                        closest_text=(loc.get("closest_text") or "")[:300] or None,
                        draft_context=_draft_ctx(draft_text, qt["start"],
                                                 qt["end"]),
                    ))

        # ---- treatment ---------------------------------------------------
        treatment_checked = 0
        if "treatment" in active:
            oids = list(op_info)[:max_cases]
            treatment_checked = len(oids)
            for oid in oids:
                total, scanned, counts, entries = _scan_treatment(
                    conn, oid, scan_limit)
                if scanned < total or counts[memo.NOT_READ]:
                    unchecked.setdefault("citing_opinions_not_read", []).append({
                        "cited_as": sorted(op_info[oid]["cites"]),
                        "total_citing": total,
                        "read": scanned - counts[memo.NOT_READ],
                    })
                neg = [e for e in entries
                       if e["signal"] in (memo.NEGATIVE, memo.DISTINGUISHED)]
                if not neg:
                    continue
                neg.sort(key=lambda e: e["date_filed"] or "", reverse=True)
                neg.sort(key=lambda e: memo.SIGNAL_ORDER[e["signal"]])
                row = op_info[oid]["row"]
                flags.append(_flag(
                    "S3", "possible_negative_treatment",
                    f"{row['case_name']} has "
                    f"{counts[memo.NEGATIVE]} possible-negative and "
                    f"{counts[memo.DISTINGUISHED]} distinguished citing "
                    "sentences — read them before relying on the case.",
                    cited_as=sorted(op_info[oid]["cites"]),
                    signal_counts=counts, total_citing=total, scanned=scanned,
                    treatment_entries=neg[:5],
                ))
            if len(op_info) > max_cases:
                unchecked["cases_over_budget"] = len(op_info) - max_cases

        # ---- report ------------------------------------------------------
        flags.sort(key=lambda f: _SEVERITY_RANK[f["severity"]])
        if ext["federal_rules"]:
            unchecked["federal_rules"] = sorted(
                {a["citation"] for a in ext["federal_rules"]})
        seen = citeshape.report(citeshape.unchecked_citations(
            draft_text, ext["cases"] + ext["authorities"] + ext["federal_rules"]
            + ext["ambiguous_rules"]))
        if seen:
            unchecked["citations_seen_not_checked"] = seen
        if ext["ambiguous_rules"]:
            unchecked["ambiguous_rule_references"] = [
                _draft_ctx(draft_text, a["start"], a["end"])
                for a in ext["ambiguous_rules"][:10]
            ]
        if quotes_over_budget:
            unchecked["quotes_over_budget"] = quotes_over_budget
        if "corpora_not_installed" in unchecked:
            unchecked["corpora_not_installed"] = sorted(
                unchecked["corpora_not_installed"])

        flag_counts: dict[str, int] = {}
        for f in flags:
            flag_counts[f["severity"]] = flag_counts.get(f["severity"], 0) + 1

        return {
            "summary": {
                "checks_run": sorted(active),
                "as_of_date": as_of_date,
                "case_citations": len(by_cite),
                "cases_resolved": len(op_info),
                "authority_citations": len(by_auth),
                "quotations": len(ext["quotes"]),
                "quotations_checked": quotes_checked,
                "quotations_clear": quotes_clear,
                "treatment_checked": treatment_checked,
                "citations_seen_not_checked": sum(k["count"] for k in seen.values()),
                "flag_counts": flag_counts,
            },
            "flags": flags,
            "clear_citations": clear_citations,
            "unattributed_quotes": unattributed,
            "unchecked": unchecked,
            "note": (
                "Heuristic proofreading aid, NOT a verdict. Extraction is "
                "regex-based; citations_seen_not_checked (under unchecked) lists "
                "what was not verified, foreign and federal authority included; quote "
                "attribution follows the nearest-cite convention and can "
                "misattribute (a misquotation flag may mean wrong attribution); "
                "bracketed alterations and ellipses surface as differences; "
                "treatment signals are sentence-local. Block quotes without "
                "quotation marks are not detected. Read each flag's context — "
                "and drill down with verify_citation / verify_quotation / "
                "check_treatment / lookup_authority — before acting."
            ),
        }
    finally:
        conn.close()


# ── ND Attorney General opinions ───────────────────────────────────


def _ag_conn_or_none():
    """A read-only connection to the AG opinions DB, or None if not installed."""
    path = ag_corpus.resolve_ag_db_path()
    if not path.exists():
        return None
    return ag_corpus.get_ag_connection(path, read_only=True)


_AG_NOT_INSTALLED = {
    "error": "The ND Attorney General opinions corpus is not installed on this server."
}


def _ag_opinion_summary(row) -> dict:
    return {
        "opinion_number": row["opinion_number"],
        "citation": row["ag_cite"],
        "date_issued": _col(row, "date_issued"),
        "issued_to": _col(row, "issued_to"),
        "type": _col(row, "opinion_type"),
        "source_url": _col(row, "source_url"),
    }


@tool(description="Full-text search across ND Attorney General opinions, optionally filtered by opinion_type (L, O, F, etc.) or year.", annotations=_READ_ONLY_TOOL)
def search_ag_opinions(
    query: str,
    opinion_type: str | None = None,
    year: int | None = None,
    limit: int = 20,
) -> list[dict]:
    """Full-text search across ND Attorney General opinions (1942–present).

    The AG's published opinions construe ND statutes, the Constitution, court
    rules, and the open-records/open-meetings law. Returns matching opinions
    ranked by relevance with snippets.

    Args:
        query: Search terms (FTS5: supports AND, OR, NOT, quoted phrases).
        opinion_type: Filter by type code — "L" (Legal), "O" (Open
            Records/Meetings), "F" (Formal), "A" (Advisory).
        year: Filter to opinions issued in this calendar year.
        limit: Maximum results (default 20, max 50).
    """
    limit = min(limit, 50)
    conn = _ag_conn_or_none()
    if conn is None:
        return _AG_NOT_INSTALLED
    try:
        sql = """
            SELECT a.*, {excerpts}, rank
            FROM ag_opinions_fts
            JOIN ag_opinions a ON a.id = ag_opinions_fts.rowid
            WHERE ag_opinions_fts MATCH ?
        """
        params: list = [ag_corpus.search_expr(_fts(query))]
        if opinion_type:
            sql += " AND a.type_code = ?"
            params.append(opinion_type.strip().upper()[:1])
        if year:
            sql += " AND substr(a.date_issued, 1, 4) = ?"
            params.append(str(year))
        sql += " ORDER BY rank LIMIT ?"
        params.append(limit)
        out = []
        for r in excerpts.fetch(conn, sql, params, _passage(2), table="ag_opinions_fts"):
            d = _ag_opinion_summary(r)
            d["snippet"] = r["snippet"]
            out.append(d)
        return out
    finally:
        conn.close()


@tool(description="Look up an ND Attorney General opinion by number (e.g. '2015-L-12') with metadata, cited authorities, and optional text (max 50,000 chars).", annotations=_READ_ONLY_TOOL)
def lookup_ag_opinion(
    opinion_number: str | None = None,
    include_text: bool = False,
    text_limit: int = 5000,
    citation: str | None = None,
) -> dict:
    """Retrieve a ND Attorney General opinion by its number (e.g. "2015-L-12").

    Returns the opinion's metadata, the ND primary-law authorities it cites
    (extracted cross-links), and optionally its text.

    Args:
        opinion_number: The AG opinion number, e.g. "2024-O-01" or "96-L-205".
        include_text: If true, include the opinion text (truncated to text_limit).
        text_limit: Max characters of text to return (default 5000).
    """
    opinion_number = opinion_number if opinion_number is not None else citation
    if not opinion_number:
        return {"found": False, "error": "Provide `opinion_number` (or `citation`)."}
    text_limit = min(max(text_limit, 1), 50000)
    conn = _ag_conn_or_none()
    if conn is None:
        return _AG_NOT_INSTALLED
    try:
        row = ag_corpus.find_opinion(conn, opinion_number)
        if not row:
            return {"found": False, "error": f"No AG opinion matching {opinion_number!r}."}
        result = {"found": True, **_ag_opinion_summary(row), "text_source": _col(row, "text_source")}
        cites = conn.execute(
            "SELECT normalized, cite_type FROM ag_text_citations "
            "WHERE ag_opinion_id = ? ORDER BY cite_type, normalized",
            (row["id"],),
        ).fetchall()
        result["cites_authorities"] = [
            {"citation": c["normalized"], "type": c["cite_type"]} for c in cites
        ]
        # inbound: how many court opinions cite THIS AG opinion (see
        # get_court_opinions_citing_ag for the list). Table may be absent on an
        # older DB that predates ag_backlink.
        has_cbc = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='ag_cited_by_court'"
        ).fetchone()
        if has_cbc:
            result["cited_by_court_count"] = conn.execute(
                "SELECT COUNT(*) FROM ag_cited_by_court WHERE ag_opinion_id = ?", (row["id"],)
            ).fetchone()[0]
        if include_text and row["text_content"]:
            result["text"] = row["text_content"][:text_limit]
            result["text_truncated"] = len(row["text_content"]) > text_limit
        return result
    finally:
        conn.close()


@tool(description="Find ND Attorney General opinions that cite a given statute, rule, constitutional provision, or court opinion.", annotations=_READ_ONLY_TOOL)
def get_ag_opinions_citing(citation: str, limit: int = 20) -> dict:
    """Find ND Attorney General opinions that cite a given authority.

    Reverse index: give a statute, constitutional, court-rule, admin-code, or
    case citation and get the AG opinions that cite it. Statutory/constitutional
    citations are canonicalized against the installed corpora first, so
    "N.D.C.C. § 44-04-18" and "44-04-18" both resolve.

    Args:
        citation: e.g. "N.D.C.C. § 44-04-18", "N.D. Const. art. XI, § 6",
            "N.D.R.Civ.P. 56", or a case cite like "2020 ND 5".
        limit: Maximum opinions to return (default 20, max 100).
    """
    limit = min(limit, 100)
    conn = _conn_with_corpora()
    try:
        if not _ag_attached(conn):
            return _AG_NOT_INSTALLED
        # Canonicalize an authority citation to the stored normalized form.
        target = citation
        spec = research.normalize_authority(citation)
        ckind = KIND_TO_CORPUS.get(spec.get("kind"))
        if ckind:
            alias = _attached_corpora(conn).get(ckind)
            if alias:
                lookup_cite = _best_cite(conn, alias, spec, citation)
                prov = corpus.lookup_provision_version(conn, alias, lookup_cite, None)
                if prov:
                    target = prov["citation"]
        # Constitution cites union in the era-gated pre-1981 predecessor
        # numbering (the AG corpus reaches back to 1942).
        preds = (_const_predecessor_cites(conn, target)
                 if ckind == "const" else [])
        ag_where, ag_params = _const_citing_where(
            target, preds, date_col="a.date_issued")
        rows = conn.execute(
            f"""SELECT a.*, tc.cite_type, tc.normalized AS cited_as
               FROM ag.ag_text_citations tc
               JOIN ag.ag_opinions a ON a.id = tc.ag_opinion_id
               WHERE {ag_where}
               ORDER BY a.date_issued DESC LIMIT ?""",
            ag_params + [limit],
        ).fetchall()
        total = conn.execute(
            f"""SELECT COUNT(DISTINCT tc.ag_opinion_id) AS n
               FROM ag.ag_text_citations tc
               JOIN ag.ag_opinions a ON a.id = tc.ag_opinion_id
               WHERE {ag_where}""",
            ag_params,
        ).fetchone()["n"]
        result = {
            "citation": target,
            "count": total,
            "ag_opinions": [
                {**_ag_opinion_summary(r), "cite_type": r["cite_type"],
                 **({"cited_as": r["cited_as"]} if r["cited_as"] != target else {})}
                for r in rows
            ],
        }
        if preds:
            result["historical_cites"] = [
                p["normalized"] + (f" (from {p['lineage_from']})"
                                   if p["lineage_from"] else "")
                for p in preds
            ]
        return result
    finally:
        conn.close()


@tool(description="Find ND court opinions that cite a given Attorney General opinion number, newest first.", annotations=_READ_ONLY_TOOL)
def get_court_opinions_citing_ag(
    opinion_number: str | None = None,
    limit: int = 20,
    citation: str | None = None,
) -> dict:
    """Find ND Supreme Court / Court of Appeals opinions that cite a given AG opinion.

    The inbound direction of the AG citation graph. Court opinions cite AG
    opinions two ways — a docket cite (`N.D. Op. Att'y Gen. 2003-L-11`) or, more
    often historically, a date reference (`Attorney General's opinion of
    February 18, 1975`); both are captured (see ag_backlink). Returns the citing
    court opinions, newest first.

    Args:
        opinion_number: The AG opinion number, e.g. "2015-O-13" or "75-18".
        limit: Maximum court opinions to return (default 20, max 100).
    """
    opinion_number = opinion_number if opinion_number is not None else citation
    if not opinion_number:
        return {"found": False, "error": "Provide `opinion_number` (or `citation`)."}
    limit = min(limit, 100)
    conn = _conn_with_corpora()
    try:
        if not _ag_attached(conn):
            return _AG_NOT_INSTALLED
        has_cbc = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='ag_cited_by_court'"
        ).fetchone() or conn.execute(
            "SELECT name FROM ag.sqlite_master WHERE type='table' AND name='ag_cited_by_court'"
        ).fetchone()
        if not has_cbc:
            return {"error": "Inbound AG edges not built on this DB (run ag_backlink)."}
        ag_row = ag_corpus.find_opinion(conn, opinion_number,
                                        table="ag.ag_opinions", cols="id, ag_cite")
        if not ag_row:
            return {"found": False, "error": f"No AG opinion matching {opinion_number!r}."}
        rows = conn.execute(
            """SELECT o.id, o.case_name, o.date_filed, o.docket_number,
                      cbc.raw_text, cbc.match_kind, cbc.resolution
               FROM ag.ag_cited_by_court cbc
               JOIN opinions o ON o.id = cbc.court_opinion_id
               WHERE cbc.ag_opinion_id = ?
               ORDER BY o.date_filed DESC LIMIT ?""",
            (ag_row["id"], limit),
        ).fetchall()
        total = conn.execute(
            "SELECT COUNT(*) FROM ag.ag_cited_by_court WHERE ag_opinion_id = ?", (ag_row["id"],)
        ).fetchone()[0]
        return {
            "ag_opinion": ag_row["ag_cite"],
            "count": total,
            "court_opinions": [
                {
                    "case_name": r["case_name"],
                    "date_filed": r["date_filed"],
                    "docket_number": r["docket_number"],
                    "matched_reference": r["raw_text"],
                    "match_kind": r["match_kind"],
                    # 'exact' = the court's cite matched an opinion number/date
                    # directly; 'fuzzy' = matched via year-width/leading-zero/
                    # type-letter/near-date normalization (verify if it matters).
                    "resolution": _col(r, "resolution") or "exact",
                }
                for r in rows
            ],
        }
    finally:
        conn.close()


# ── ND Judicial Ethics Advisory Committee opinions ─────────────────


def _jeac_conn_or_none():
    """A read-only connection to the JEAC opinions DB, or None if not installed."""
    path = jeac_corpus.resolve_jeac_db_path()
    if not path.exists():
        return None
    return jeac_corpus.get_jeac_connection(path, read_only=True)


_JEAC_NOT_INSTALLED = {
    "error": "The ND Judicial Ethics Advisory Committee opinions corpus is not installed on this server."
}


def _jeac_attached(conn: sqlite3.Connection) -> bool:
    return "jeac" in {r["name"] for r in conn.execute("PRAGMA database_list")}


def _jeac_opinion_summary(row) -> dict:
    return {
        "opinion_number": row["opinion_number"],
        "citation": row["jeac_cite"],
        "year": _col(row, "year"),
        "date_issued": _col(row, "date_issued"),
        "digest": _col(row, "digest"),
        "status": _col(row, "status"),
        "source_url": _col(row, "source_url"),
    }


JEAC_CODE_NOTE = (
    "Per the committee: before relying on an opinion, compare its rule/canon references "
    "with the current Code of Judicial Conduct; the Code has been restructured since many "
    "were issued."
)


@tool(description="Full-text search across ND Judicial Ethics Advisory Committee (JEAC) opinions, optionally filtered by year. Per the committee: compare an opinion's canon/rule references with the current Code before relying on it.", annotations=_READ_ONLY_TOOL)
def search_jeac_opinions(query: str, year: int | None = None, limit: int = 20) -> list[dict]:
    """Full-text search across ND Judicial Ethics Advisory Committee opinions
    (1990–present).

    The committee's advisory opinions construe the N.D. Code of Judicial
    Conduct — recusal/disqualification, campaign conduct, extra-judicial
    activities. NOTE (per the committee): before relying on an opinion,
    compare its rule/canon references with the current Code — the Code has
    been restructured since many were issued.

    Args:
        query: Search terms (FTS5: supports AND, OR, NOT, quoted phrases).
        year: Filter to opinions issued in this calendar year.
        limit: Maximum results (default 20, max 50).
    """
    limit = min(limit, 50)
    conn = _jeac_conn_or_none()
    if conn is None:
        return _JEAC_NOT_INSTALLED
    try:
        sql = """
            SELECT j.*, {excerpts}, rank
            FROM jeac_opinions_fts
            JOIN jeac_opinions j ON j.id = jeac_opinions_fts.rowid
            WHERE jeac_opinions_fts MATCH ?
        """
        params: list = [_fts(query)]
        if year:
            sql += " AND j.year = ?"
            params.append(year)
        sql += " ORDER BY rank LIMIT ?"
        params.append(limit)
        out = []
        for r in excerpts.fetch(conn, sql, params, _passage(2), table="jeac_opinions_fts"):
            d = _jeac_opinion_summary(r)
            d["snippet"] = r["snippet"]
            out.append(d)
        return out
    finally:
        conn.close()


@tool(description="Look up an ND Judicial Ethics Advisory Committee (JEAC) opinion by number (e.g. '96-1') with digest, cited authorities, and optional text (max 50,000 chars).", annotations=_READ_ONLY_TOOL)
def lookup_jeac_opinion(
    opinion_number: str | None = None,
    include_text: bool = False,
    text_limit: int = 8000,
    citation: str | None = None,
) -> dict:
    """Retrieve a ND Judicial Ethics Advisory Committee opinion by number
    (e.g. "96-1" or "2016-2").

    Returns the opinion's metadata (including the committee's question
    digest), the authorities it cites (Code of Judicial Conduct canons/rules,
    cases, statutes), and optionally its text. Two-digit and four-digit year
    forms both resolve ("96-1" == "1996-1").

    Args:
        opinion_number: The opinion number, e.g. "90-1" or "2019-3".
        include_text: If true, include the opinion text (truncated to text_limit).
        text_limit: Max characters of text to return (default 8000).
    """
    opinion_number = opinion_number if opinion_number is not None else citation
    if not opinion_number:
        return {"found": False, "error": "Provide `opinion_number` (or `citation`)."}
    text_limit = min(max(text_limit, 1), 50000)
    conn = _jeac_conn_or_none()
    if conn is None:
        return _JEAC_NOT_INSTALLED
    try:
        key = jeac_corpus.cite_key(opinion_number)
        row = conn.execute(
            "SELECT * FROM jeac_opinions WHERE cite_key = ? OR opinion_number = ?",
            (key, opinion_number),
        ).fetchone()
        if not row:
            return {"found": False, "error": f"No JEAC opinion matching {opinion_number!r}."}
        result = {"found": True, **_jeac_opinion_summary(row),
                  "text_source": _col(row, "text_source")}
        cites = conn.execute(
            "SELECT normalized, cite_type FROM jeac_text_citations "
            "WHERE jeac_opinion_id = ? ORDER BY cite_type, normalized",
            (row["id"],),
        ).fetchall()
        result["cites_authorities"] = [
            {"citation": c["normalized"], "type": c["cite_type"]} for c in cites
        ]
        result["cited_by_court_count"] = conn.execute(
            "SELECT COUNT(*) FROM jeac_cited_by_court WHERE jeac_opinion_id = ?",
            (row["id"],),
        ).fetchone()[0]
        if include_text and row["text_content"]:
            result["text"] = row["text_content"][:text_limit]
            result["text_truncated"] = len(row["text_content"]) > text_limit
        result["note"] = JEAC_CODE_NOTE
        return result
    finally:
        conn.close()


@tool(description="Find ND JEAC opinions that cite a given judicial conduct canon, statute, rule, or court opinion.", annotations=_READ_ONLY_TOOL)
def get_jeac_opinions_citing(citation: str, limit: int = 20) -> dict:
    """Find ND Judicial Ethics Advisory Committee opinions that cite a given
    authority.

    Reverse index over the committee's citations — most useful for Code of
    Judicial Conduct provisions ("N.D. Code Jud. Conduct canon 3"), but any
    rule/statute/case citation works. Old-form Canon citations (pre-2007 Code)
    are indexed at canon granularity.

    Args:
        citation: e.g. "N.D. Code Jud. Conduct canon 2", "N.D.R.Civ.P. 63",
            or a case cite.
        limit: Maximum opinions to return (default 20, max 100).
    """
    limit = min(limit, 100)
    conn = _conn_with_corpora()
    try:
        if not _jeac_attached(conn):
            return _JEAC_NOT_INSTALLED
        target = citation
        spec = research.normalize_authority(citation)
        ckind = KIND_TO_CORPUS.get(spec.get("kind"))
        if ckind:
            alias = _attached_corpora(conn).get(ckind)
            if alias:
                lookup_cite = _best_cite(conn, alias, spec, citation)
                prov = corpus.lookup_provision_version(conn, alias, lookup_cite, None)
                if prov:
                    target = prov["citation"]
        rows = conn.execute(
            """SELECT j.*, tc.cite_type
               FROM jeac.jeac_text_citations tc
               JOIN jeac.jeac_opinions j ON j.id = tc.jeac_opinion_id
               WHERE tc.normalized = ?
               ORDER BY j.year DESC LIMIT ?""",
            (target, limit),
        ).fetchall()
        total = conn.execute(
            "SELECT COUNT(DISTINCT jeac_opinion_id) AS n FROM jeac.jeac_text_citations "
            "WHERE normalized = ?", (target,),
        ).fetchone()["n"]
        return {
            "citation": target,
            "count": total,
            "jeac_opinions": [
                {**_jeac_opinion_summary(r), "cite_type": r["cite_type"]} for r in rows
            ],
        }
    finally:
        conn.close()


@tool(description="Find ND court opinions referencing a JEAC opinion number (or omit to list all court references to JEAC).", annotations=_READ_ONLY_TOOL)
def get_court_opinions_citing_jeac(
    opinion_number: str | None = None,
    limit: int = 20,
    citation: str | None = None,
) -> dict:
    """Find ND Supreme Court / Court of Appeals opinions that reference a JEAC
    opinion (or the committee at all).

    The inbound direction of the JEAC citation graph. Courts rarely cite these
    by number — most references are descriptive prose ("The trial court
    contacted the Judicial Ethics Advisory Committee..."), captured with the
    surrounding text. Call with no opinion_number to list ALL court references
    to the committee, including unresolved prose references.

    Args:
        opinion_number: Optional JEAC opinion number, e.g. "2005-2". Omit to
            list every court reference to the committee.
        limit: Maximum court opinions to return (default 20, max 100).
    """
    if opinion_number is None and citation is not None:
        opinion_number = citation
    limit = min(limit, 100)
    conn = _conn_with_corpora()
    try:
        if not _jeac_attached(conn):
            return _JEAC_NOT_INSTALLED
        params: list = []
        where = ""
        label = "any JEAC reference"
        if opinion_number:
            jrow = conn.execute(
                "SELECT id, jeac_cite FROM jeac.jeac_opinions WHERE cite_key = ? OR opinion_number = ?",
                (jeac_corpus.cite_key(opinion_number), opinion_number),
            ).fetchone()
            if not jrow:
                return {"found": False, "error": f"No JEAC opinion matching {opinion_number!r}."}
            where = "WHERE cbc.jeac_opinion_id = ?"
            params.append(jrow["id"])
            label = jrow["jeac_cite"]
        rows = conn.execute(
            f"""SELECT o.id, o.case_name, o.date_filed, o.docket_number,
                       cbc.raw_text, cbc.match_kind, cbc.resolution
                FROM jeac.jeac_cited_by_court cbc
                JOIN opinions o ON o.id = cbc.court_opinion_id
                {where}
                ORDER BY o.date_filed DESC LIMIT ?""",
            (*params, limit),
        ).fetchall()
        return {
            "jeac_opinion": label,
            "count": len(rows),
            "court_opinions": [
                {
                    "case_name": r["case_name"],
                    "date_filed": r["date_filed"],
                    "docket_number": r["docket_number"],
                    "matched_reference": r["raw_text"],
                    "match_kind": r["match_kind"],
                    "resolution": _col(r, "resolution") or "unresolved",
                }
                for r in rows
            ],
        }
    finally:
        conn.close()


def _figure_cites(conn, citation: str) -> list[str]:
    """The cites to match in ``fig.opinion_figures`` for ``citation``.

    A figure row is keyed by one cite of its opinion. An opinion before 1997
    is cited by either reporter (`76 N.D. 763` or `39 N.W.2d 505`), so the
    string given is widened to every citation of the opinion it resolves to.
    A string that resolves to no single opinion is matched as given."""
    cite = citation.strip()
    row, _err = _opinion_for_citation(conn, cite)
    if row is None:
        return [cite]
    return list(dict.fromkeys([cite] + [r["citation"] for r in _citation_rows(conn, row["id"])]))


@tool(description="List figures, diagrams, or maps embedded in an ND opinion with captions and indices.", annotations=_READ_ONLY_TOOL)
def get_opinion_figures(citation: str) -> dict:
    """List the figures reproduced in an opinion (plat maps, survey drawings, photos,
    diagrams, tables-as-image).

    Returns lightweight metadata for each figure — its index, kind, a descriptive
    caption, the page (a slip-PDF page from 1997 on, the reporter page before), and dimensions. Fetch the actual image bytes for one figure
    with get_opinion_figure_image(citation, fig_index). The captions are our editorial
    descriptions (what the figure is), not the court's own text. Returns an empty list
    if the opinion has no figures (or if figures.db is not installed).

    Args:
        citation: A legal citation like "2021 ND 152".
    """
    conn = get_connection(DB_PATH, read_only=True)
    try:
        if not figures_corpus.attach_figures(conn, read_only=True):
            return {"citation": citation, "figures": [], "note": "figures.db not installed"}
        cites = _figure_cites(conn, citation)
        rows = conn.execute(
            "SELECT fig_index, kind, caption, page, width, height, ext, source "
            f"FROM fig.opinion_figures WHERE cite IN ({','.join('?' * len(cites))}) "
            "ORDER BY fig_index",
            cites,
        ).fetchall()
        return {
            "citation": citation,
            "count": len(rows),
            "figures": [
                {
                    "fig_index": r["fig_index"],
                    "kind": r["kind"],
                    "caption": r["caption"],
                    "page": r["page"],
                    "dimensions": f"{r['width']}x{r['height']}",
                    "format": r["ext"],
                }
                for r in rows
            ],
        }
    finally:
        conn.close()


@tool(description="Retrieve a specific figure image from an ND opinion by citation and 1-based fig_index.", annotations=_READ_ONLY_TOOL)
def get_opinion_figure_image(citation: str, fig_index: int = 1):
    """Return one figure's image from an opinion, as viewable image content.

    Use get_opinion_figures(citation) first to see how many figures exist and their
    captions/kinds, then call this for a specific figure. One image per call keeps
    responses manageable.

    Args:
        citation: A legal citation like "2021 ND 152".
        fig_index: 1-based figure index within the opinion (default 1).
    """
    from fastmcp.utilities.types import Image

    conn = get_connection(DB_PATH, read_only=True)
    try:
        if not figures_corpus.attach_figures(conn, read_only=True):
            return {"error": "figures.db not installed"}
        cites = _figure_cites(conn, citation)
        row = conn.execute(
            "SELECT caption, ext, image FROM fig.opinion_figures "
            f"WHERE cite IN ({','.join('?' * len(cites))}) AND fig_index = ?",
            (*cites, fig_index),
        ).fetchone()
        if not row:
            return {"error": f"No figure {fig_index} for {citation}"}
        fmt = "jpeg" if row["ext"] == "jpeg" else "png"
        return Image(data=row["image"], format=fmt)
    finally:
        conn.close()


@tool(description="Extract structured tables from an ND opinion in markdown or structured format.", annotations=_READ_ONLY_TOOL)
def get_opinion_tables(citation: str, format: str = "markdown") -> dict:
    """Return the reconstructed data tables in an opinion, structured for reading.

    Some opinions contain tables — numeric ones (apportionment counts, tax-
    redemption schedules, caseload statistics) and, from 2026 ND 34 on, tables
    whose cells are running text (a grid of case citations) — that flat opinion
    text renders as a scrambled run of cells. Those tables are reconstructed from a geometry-bearing
    source and served here structured. The opinion's own text_content carries the
    same table inline as a fixed-width block under a "[Table N]" anchor; this tool
    gives you a cleaner rendering for display or parsing.

    Args:
        citation: A legal citation like "113 N.W.2d 679" or "1999 ND 226".
        format: "markdown" (default), "html", "monospace", or "cells" (raw grid).

    Each table reports a "layout": "mono" (a numeric grid, best read as the
    fixed-width block) or "prose" (long-text cells, best read as markdown/html).

    Returns an empty list if the opinion has no reconstructed tables (or tables.db
    is not installed).
    """
    import json as _json
    col = {"markdown": "render_markdown", "html": "render_html",
           "monospace": "render_monospace", "cells": "cells_json"}.get(format, "render_markdown")
    conn = get_connection(DB_PATH, read_only=True)
    try:
        if not tables_corpus.attach_tables(conn, read_only=True):
            return {"citation": citation, "tables": [], "note": "tables.db not installed"}
        oid_row = conn.execute(
            "SELECT opinion_id FROM citations WHERE citation = ? LIMIT 1",
            (citation.strip(),)).fetchone()
        if not oid_row:
            return {"citation": citation, "tables": [], "note": "citation not found"}
        try:
            rows = conn.execute(
                f"SELECT table_index, caption, ncols, layout, {col} AS body "
                "FROM tbl.opinion_tables WHERE opinion_id = ? ORDER BY table_index",
                (oid_row["opinion_id"],)).fetchall()
        except sqlite3.OperationalError:     # tables.db predates the layout column
            rows = conn.execute(
                f"SELECT table_index, caption, ncols, 'mono' AS layout, {col} AS body "
                "FROM tbl.opinion_tables WHERE opinion_id = ? ORDER BY table_index",
                (oid_row["opinion_id"],)).fetchall()
        return {
            "citation": citation,
            "count": len(rows),
            "format": format,
            "tables": [
                {"table_index": r["table_index"], "caption": r["caption"],
                 "columns": r["ncols"], "layout": r["layout"],
                 "content": _json.loads(r["body"]) if format == "cells" else r["body"]}
                for r in rows
            ],
        }
    finally:
        conn.close()


# Citation-URL web interface (PLAN-web-interface.md): mounts /2020ND30-style
# opinion pages, /cite resolver, and /citing//cited subpages on the same app
# that serves /mcp. No-op for stdio transport (routes are never hit).
@tool(description="Report a defect in this corpus's stored text (garbled words, misplaced paragraph, wrong version or document) for human review. Not for disagreement with the law or questions. Append-only write.", annotations=_WRITE_REPORT_TOOL)
def report_corpus_issue(
    citation: str, issue: str, text_as_served: str | None = None,
    text_expected: str | None = None, source_url: str | None = None,
) -> dict:
    """Report an apparent defect in this corpus's text so a person can check it.

    Use it when an authority you retrieved from this server looks wrong: garbled
    or OCR-mangled words, a paragraph or footnote missing or in the wrong place,
    a syllabus or caption that does not belong, a statute or rule version that
    cannot be the one in force on the date you asked for, a citation that
    resolves to the wrong document, a quotation the court made that this
    server's text cannot match. Do NOT use it for disagreement with what the
    law says, for questions, or for anything but the fidelity of the stored text
    to the official source.

    The report is recorded with the canonical citation and the exact version
    this server serves today, and is read by a person; nothing changes
    automatically. You get a receipt with a report id.

    Args:
        citation: The authority whose text looks wrong (opinion, N.D.C.C.
            section, rule, constitutional provision, admin-code section,
            pattern jury instruction such as "NDJI-Criminal K-5.60") —
            as precise as you can (include as_of_date context in `issue`).
        issue: One to three sentences: what looks wrong, where in the text
            (paragraph / subsection), and why you think so.
        text_as_served: The passage as this server returned it (optional,
            up to 4,000 characters).
        text_expected: The passage as the official source has it, if you
            checked (optional, up to 4,000 characters).
        source_url: Where the expected text can be seen (optional).
    """
    conn = _conn_with_corpora()
    try:
        try:
            from fastmcp.server.dependencies import get_context
            ctx = get_context()
        except Exception:  # noqa: BLE001 — outside a live call
            ctx = None
        from .toollog import client_info
        return corpus_reports.submit(conn, citation, issue, text_as_served, text_expected, source_url,
                                     client=client_info(ctx))
    finally:
        conn.close()


from . import web as _web  # noqa: E402  (needs mcp + DB_PATH defined above)

_web.register(mcp, DB_PATH)


def main():
    """Run the MCP server.

    Defaults to stdio (how local MCP clients launch the server as a
    subprocess — they pass no env, so this path is unchanged). For a
    remote/team deployment set:

      NDLAW_TRANSPORT=http   serve Streamable HTTP (or `sse`)
      NDLAW_HOST=127.0.0.1   bind address (default localhost-only;
                                front it with a TLS+auth reverse proxy)
      NDLAW_PORT=8000        bind port
      NDLAW_MAX_INFLIGHT=N   server-wide in-flight request cap (concurrency.py)

    The server exposes read-only tools; auth/TLS belong in the proxy.
    """
    transport = (os.environ.get("NDLAW_TRANSPORT") or os.environ.get("NDCOURTS_TRANSPORT", "stdio")).lower()
    # Name the file each corpus is served from (stderr: the MCP host's log for
    # stdio, the journal for http). "derived" marks the Stage 2 point-in-time
    # build picked over its source file; a missing corpus is reported too.
    for name, info in corpus.served_corpus_files().items():
        state = ("derived" if info["derived"] else "source") if info["exists"] else "MISSING"
        print(f"ndlaw-mcp: corpus {name}: {info['path']} [{state}]", file=sys.stderr)
    if transport in ("http", "streamable-http", "sse"):
        norm = "sse" if transport == "sse" else "http"
        host = os.environ.get("NDLAW_HOST") or os.environ.get("NDCOURTS_HOST", "127.0.0.1")
        port = int(os.environ.get("NDLAW_PORT") or os.environ.get("NDCOURTS_PORT", "8000"))
        print(
            f"ndcourts-mcp: serving {norm} on {host}:{port} "
            "(front with a TLS+auth reverse proxy; tools are read-only)",
            file=sys.stderr,
        )
        from . import concurrency, ratelimit

        # Rate limits first (outermost): an over-budget request is refused
        # before it waits for an in-flight slot.
        #
        # host_origin_protection=False: fastmcp >= 3.4.16 guards Host/Origin
        # in "auto" mode whenever the server binds a loopback address, which
        # is exactly how it runs behind the reverse proxy (127.0.0.1), so
        # every request carrying the public Host (ndlaw.org, mcp.ndconst.org)
        # got 421 Misdirected Request: the v4.5.0 deploy was down for ~13
        # minutes on 2026-12-18 until a drop-in set
        # FASTMCP_HTTP_HOST_ORIGIN_PROTECTION=false. The guard defends a
        # LOCAL server from DNS rebinding; this one is public and the proxy
        # already routes by host. tests/test_host_guard.py starts this entry
        # point on loopback and sends a public Host.
        mcp.run(transport=norm, host=host, port=port,
                host_origin_protection=False,
                middleware=ratelimit.middleware_from_env()
                + concurrency.middleware_from_env())
    else:
        mcp.run()


if __name__ == "__main__":
    main()

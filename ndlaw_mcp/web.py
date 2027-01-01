"""Citation-URL web interface — ndlaw.org/<citation> (PLAN-web-interface.md).

Phase A: opinions. Mounts on the same FastMCP app that serves ``/mcp`` via
``@mcp.custom_route`` (fastmcp registers ``/mcp`` first, so nothing here can
shadow it). Zero new dependencies; read-only connections per request.

URL scheme (canonical = the opinion's primary citation):

    /2020ND30            neutral cite (1997+); /2024NDApp5 for the COA
    /ND/13/359           N.D. Reports primary (pre-1954)
    /NW2d/604/458        N.W.2d primary (1953-1996)
    /NW/{vol}/{page}     N.W. 1st-series primary (4 opinions)
    /{canonical}/citing  paginated citing list (50/page); /cited likewise
    /cite/{free text}    resolver -> 301 to canonical (also /cite?q=)

Provisions (Phase B) answer to a structured path and a short one, both 200:

    /rule/{set}/{num}    /rule/ndrappp/4  — canonical; also /ndcc/, /ndac/,
                         /const/{art}/{sec}
    /{shortkey}          /ndrappp4, /ndcc12.1-20-03, /ndconstarti8 — the
                         citation as one token, carrying <link rel=canonical>
                         to the structured form

The short key is ``corpus.short_key`` (``cite_key`` minus spaces), so it needs
no grammar: normalize the token, look it up. Verified unique across all 44,104
provisions in the four corpora and disjoint from opinion tokens (2026-07-31).
Rule-set slugs come from ``corpus.RULE_SET_PREFIXES`` — all 18 sets, not the
six that v3.0.x hardcoded; the old friendly slugs 301 to the canonical ones.

Loose forms (case, hyphens, spaces, parallel cites, pre-1997 synthetic
neutral cites) 301-redirect to canonical. Shared reporter pages render a
disambiguation page; each candidate links ``?id=<opinion id>``.

Every response carries ``X-Robots-Tag: noindex, nofollow`` (unlisted policy)
and ``Cache-Control``/``ETag`` keyed on the DB build stamp.
"""
from __future__ import annotations

import html
import os
import re
import sqlite3
import sys
from datetime import date
from urllib.parse import quote

from starlette.requests import Request
from starlette.responses import HTMLResponse, RedirectResponse, Response

from . import corpus, current_since, posted_text, proofread, rule_notes, tables_corpus, web_templates
from . import defined_terms as defterms
from . import provision_crosswalk as xwalk
from . import cite_alias
from . import resolve as resolver
from .db import DEFAULT_DB_PATH, get_connection

PAGE_SIZE = 50

# set by register(); ETag stamp is the DB mtime at process start (the corpus
# only changes via the weekly self-update, which restarts the service).
_DB_PATH = DEFAULT_DB_PATH
_STAMP = "dev"

_NEUTRAL_TOKEN = re.compile(r"^(\d{4})[\s_-]*nd[\s_-]*(app)?[\s_-]*(\d{1,4})$",
                            re.IGNORECASE)
# Internal opinion id as a URL token ("/id5780", "/cite/id5780"): the ids
# are how work logs, worklists, and changelog rows name opinions, so a page
# must be reachable from one. Never canonical — always 301 to the citation.
_ID_TOKEN = re.compile(r"^id[\s_-]*(\d{1,7})$", re.IGNORECASE)
_ND_LOOSE = re.compile(r"^(\d{1,2})\s*n\.?\s*d\.?\s*(\d{1,4})$", re.IGNORECASE)
_NW_LOOSE = re.compile(r"^(\d{1,4})\s*n\.?\s*w\.?\s*(2d|3d)?\.?\s*(\d{1,4})$",
                       re.IGNORECASE)


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def _conn() -> sqlite3.Connection:
    return get_connection(_DB_PATH, read_only=True)


def _headers(*, max_age: int = 86400, etag_key: str | None = None) -> dict:
    h = {"X-Robots-Tag": "noindex, nofollow",
         "Cache-Control": f"public, max-age={max_age}"}
    if etag_key is not None:
        h["ETag"] = f'"{_STAMP}:{etag_key}"'
    return h


def _maybe_304(request: Request, etag_key: str) -> Response | None:
    inm = request.headers.get("if-none-match")
    if inm and inm.strip() == f'"{_STAMP}:{etag_key}"':
        return Response(status_code=304, headers=_headers(etag_key=etag_key))
    return None


def _html(request: Request, content: str, *, status: int = 200,
          max_age: int = 86400) -> Response:
    key = request.url.path + (f"?{request.url.query}" if request.url.query else "")
    # header values must be ASCII-safe: a free-text /cite path carries '¶',
    # '§', or an en dash ('612, 615–16'), which latin-1 header encoding
    # either mangles or (outside latin-1) cannot encode at all -- a 500
    key = quote(key, safe="/?=&:;,+@!$'()*")
    not_mod = _maybe_304(request, key)
    if not_mod:
        return not_mod
    return HTMLResponse(content, status_code=status,
                        headers=_headers(max_age=max_age, etag_key=key))


def _redirect(path: str) -> Response:
    return RedirectResponse(path, status_code=301,
                            headers=_headers(max_age=86400))


def token_to_id(token: str) -> int | None:
    """'id5780' / 'id 5780' / 'id-5780' -> 5780, else None."""
    m = _ID_TOKEN.match(token.strip())
    return int(m.group(1)) if m else None


def token_to_cite(token: str) -> str | None:
    """Loose URL token -> exact DB citation string, or None."""
    t = token.strip()
    m = _NEUTRAL_TOKEN.match(t)
    if m and 1889 <= int(m.group(1)) <= 2099:
        y, app, n = m.group(1), m.group(2), int(m.group(3))
        return f"{y} ND App {n}" if app else f"{y} ND {n}"
    return None


def free_text_to_cite(q: str) -> str | None:
    """Free text (the /cite resolver) -> exact DB citation string."""
    t = re.sub(r"\s+", " ", q).strip()
    cite = token_to_cite(t)
    if cite:
        return cite
    m = _NW_LOOSE.match(t)
    if m:
        series = {"2d": "N.W.2d", "3d": "N.W.3d", None: "N.W."}[
            m.group(2).lower() if m.group(2) else None]
        return f"{m.group(1)} {series} {m.group(3)}"
    m = _ND_LOOSE.match(t)
    if m:
        return f"{m.group(1)} N.D. {m.group(2)}"
    extracted = proofread.extract_cite(t)
    if extracted:
        return extracted
    return None


def canonical_path(conn, opinion_id: int) -> str:
    """Canonical URL path for an opinion (its primary citation)."""
    row = conn.execute(
        "SELECT citation, reporter FROM citations "
        "WHERE opinion_id = ? AND is_primary = 1", (opinion_id,)).fetchone()
    if row is None:                      # defensive; invariant guarantees one
        return f"/cite/id{opinion_id}"
    c, rep = row["citation"], row["reporter"]
    if rep == "ND-neutral":
        m = re.match(r"^(\d{4}) ND (\d+)$", c)
        return f"/{m.group(1)}ND{m.group(2)}"
    if rep == "ND-App-neutral":
        m = re.match(r"^(\d{4}) ND App (\d+)$", c)
        return f"/{m.group(1)}NDApp{m.group(2)}"
    m = re.match(r"^(\d+) N\.(D|W)\.(?:(2d|3d))? ?(\d+)$", c.replace("  ", " "))
    if m:
        fam = {"D": "ND", "W": "NW"}[m.group(2)] + (m.group(3) or "")
        return f"/{fam}/{m.group(1)}/{m.group(4)}"
    return f"/cite/id{opinion_id}"


# A volume, page, id or chapter number out of a URL. str.isdigit() also accepts
# '²', which int() refuses, and any length, which int() and SQLite refuse: each
# was a 500.
_NUM = re.compile(r"[0-9]{1,9}")


def _is_iso_date(s: str) -> bool:
    try:
        return date.fromisoformat(s).isoformat() == s
    except ValueError:
        return False


def _is_num(s: str | None) -> bool:
    return s is not None and _NUM.fullmatch(s) is not None


def opinion_url(conn, opinion_id: int, sub: str | None = None, page: int | None = None) -> str:
    """An opinion's URL, or its ``/citing`` / ``/cited`` page's, that names THAT
    opinion. Where the primary cite is printed with another opinion's, the bare
    path is a page of choices (and its sub-page was the first sharer's), so the
    id goes in the query."""
    path = canonical_path(conn, opinion_id)
    shared = conn.execute(
        "SELECT COUNT(*) FROM citations WHERE citation = (SELECT citation FROM citations "
        "WHERE opinion_id = ? AND is_primary = 1 LIMIT 1)", (opinion_id,)).fetchone()[0] > 1
    query = [f"id={opinion_id}"] if shared else []
    if page is not None:
        query.append(f"page={page}")
    return path + (f"/{sub}" if sub else "") + ("?" + "&".join(query) if query else "")


def _rows_for_cite(conn, cite: str) -> list[sqlite3.Row]:
    rows = conn.execute(
        """SELECT o.* FROM opinions o JOIN citations c ON c.opinion_id = o.id
           WHERE c.citation = ? ORDER BY o.id""", (cite,)).fetchall()
    if rows:
        return rows
    # a citation alias (cite_alias) finds its opinion; _serve_cite then
    # redirects to the canonical URL, so the alias never titles a page
    ids = [a["opinion_id"] for a in cite_alias.aliases(conn, cite)]
    if not ids:
        return rows
    return conn.execute(
        f"SELECT * FROM opinions WHERE id IN ({','.join('?' * len(ids))}) ORDER BY id", ids).fetchall()


# ---------------------------------------------------------------------------
# page assembly
# ---------------------------------------------------------------------------

def _official_url(row) -> str:
    """The document's own official URL (ndcourts.gov opinion page) when it
    has one; the corpus landing page otherwise. Feeds the footer
    disclaimer's 'an official source' link."""
    url = row["opinion_url"] if "opinion_url" in row.keys() else None
    return url or web_templates.OFFICIAL_FALLBACK["opinions"]


_NDCC_SECTION = re.compile(
    r"^(\d+(?:\.\d+)?)-(\d+(?:\.\d+)?)-(\d+(?:\.\d+)?[a-z]?)$")


def _ndcc_official_url(section: str) -> str:
    """ndlegis.gov Century Code deep link — the same pattern jetcite emits
    into text_citations.url (t12-1c20.pdf#nameddest=12p1-20-03p1: dots
    become dashes in the title/chapter path, 'p' in the nameddest)."""
    m = _NDCC_SECTION.match(section)
    if not m:
        return web_templates.OFFICIAL_FALLBACK["ndcc"]
    title, chapter, _ = m.groups()
    return (f"https://ndlegis.gov/cencode/t{title.replace('.', '-')}"
            f"c{chapter.replace('.', '-')}.pdf"
            f"#nameddest={section.replace('.', 'p')}")



# The two numbered codes publish one PDF per chapter, and a section's deep
# link is that same PDF plus a named destination — so a chapter's official
# source is the section URL minus the fragment.
def _ndcc_chapter_official_url(number: str) -> str:
    title, _, chapter = number.partition("-")
    if not (title and chapter):
        return web_templates.OFFICIAL_FALLBACK["ndcc"]
    return (f"https://ndlegis.gov/cencode/t{title.replace('.', '-')}"
            f"c{chapter.replace('.', '-')}.pdf")


def _chapter_official_url(corpus_name: str, number: str) -> str:
    if corpus_name == "admin":
        return f"https://ndlegis.gov/information/acdata/pdf/{number}.pdf"
    return _ndcc_chapter_official_url(number)


_ROMAN = re.compile(r"^[IVXLC]+$", re.IGNORECASE)
_CONST_CITE = re.compile(r"^N\.D\. Const\. art\. ([IVXLC]+), § (.+)$")
# Constitutional provisions that no article/section path can name: the
# 1889-numbering sections ('N.D. Const. § 148'), the preamble, the Schedule,
# and the standalone amendment articles. 218 + 26 + 21 real provisions.
_CONST_SHORT_ONLY = re.compile(
    r"^N\.D\. Const\. (?:§ \d+[\w.]*|pmbl\.|Schedule, § \d+[\w.]*"
    r"|amend\. art\. [IVXLC]+)$")


def _chapter_url(corpus_name: str, number: str) -> str:
    """Canonical page path for a chapter ('/ndcc/28-32', '/ndac/75-02-04.1').
    The URL kind is the corpus's public name, which for the admin code is
    'ndac' rather than the internal corpus name 'admin'."""
    kind = "ndac" if corpus_name == "admin" else "ndcc"
    return f"/{kind}/{quote(number)}"


def _prov_url(corpus_name: str, citation: str) -> str | None:
    """Canonical page path for a provision, or None when this corpus and
    citation shape have no page. Rule numbers can contain spaces
    ('N.D.R.Civ.P. Table B'), so the number is percent-encoded."""
    # A chapter citation gets a URL only when the chapter is one this corpus
    # actually carries. 44 of the 906 chapters the opinions name resolve to
    # nothing at all — mostly bare 'ch. 75-02' forms that belong to the admin
    # code, plus title-26 chapters replaced wholesale in 1983 — and linking
    # those would manufacture 404s where plain text is the honest answer.
    chapter = corpus.split_chapter_citation(citation)
    if chapter is not None:
        hit = _chapter_index()["by_key"].get(
            (chapter[0], corpus.chapter_key(chapter[1])))
        return _chapter_url(chapter[0], hit["num"]) if hit else None
    if corpus_name == "ndcc" and citation.startswith("N.D.C.C. § "):
        return "/ndcc/" + quote(citation[11:])
    if corpus_name == "admin" and citation.startswith("N.D.A.C. § "):
        return "/ndac/" + quote(citation[11:])
    if corpus_name == "const":
        m = _CONST_CITE.match(citation)
        if m:
            return f"/const/{m.group(1)}/{quote(m.group(2))}"
        # For provisions no article/section path can name, the short form IS
        # the canonical URL — and /{short}/construing follows from the
        # bare-token route without a new route shape. A three-segment
        # /const/148/construing could not be told apart from /const/I/8.
        if _CONST_SHORT_ONLY.match(citation):
            return _short_url(citation)
        return None
    if corpus_name == "rule":
        canonical = corpus.canonical_cite(citation)
        # A Code of Judicial Conduct RULE is a block inside its Canon's
        # page: link to the Canon at the rule's anchor.
        jr = corpus.jud_conduct_rule(canonical)
        if jr:
            split = corpus.split_rule_citation(jr[0])
            return (f"/rule/{split[0]}/{quote(split[1])}"
                    f"#{corpus.jud_conduct_anchor(jr[1])}")
        split = corpus.split_rule_citation(canonical)
        if split:
            return f"/rule/{split[0]}/{quote(split[1])}"
    return None


def _jud_conduct_redirect(citation: str) -> str | None:
    """Where a Code of Judicial Conduct RULE citation should send the reader:
    its Canon's page at the rule's anchor — or None when the citation is not
    such a rule or the corpus does not carry the Canon."""
    jr = corpus.jud_conduct_rule(citation)
    if not jr or corpus.short_key(jr[0]) not in _short_index():
        return None
    return _prov_url("rule", citation)


def _short_url(citation: str) -> str:
    """The compact single-token URL for a provision ('/ndrappp4')."""
    return "/" + corpus.short_key(citation)


def _prov_link(corpus_name: str, citation: str) -> str:
    """Cross-reference list item: link corpora that have pages. The citation
    is displayed as the citing document spelled it; only the href is
    canonicalized."""
    esc = html.escape(citation)
    url = _prov_url(corpus_name, citation)
    return f'<a href="{url}">{esc}</a>' if url else esc


def _ndac_official_url(section: str) -> str:
    """ndlegis.gov Admin Code chapter PDF (acdata/pdf/75-02-04.1.pdf) —
    the chapter is the section minus its last component."""
    parts = section.rsplit("-", 1)
    if len(parts) != 2:
        return web_templates.OFFICIAL_FALLBACK["ndac"]
    return f"https://ndlegis.gov/information/acdata/pdf/{parts[0]}.pdf"


def _rule_official_fn(ver):
    """Rules versions carry per-rule ndcourts.gov source URLs."""
    if ver is not None and ver["source_url"] and \
            ver["source_url"].startswith("https://www.ndcourts.gov/"):
        return ver["source_url"]
    return web_templates.OFFICIAL_FALLBACK["rule"]


def _spec_for(corpus_name: str, citation: str):
    """(corpus_name, citation, canonical path, official-url fn) — everything a
    provision page needs, derived from the corpus and citation alone. Every
    URL form funnels through here, so all of them render identical pages."""
    canon = _prov_url(corpus_name, citation)
    if canon is None:
        return None
    if corpus_name == "ndcc":
        official = lambda ver, s=citation[11:]: _ndcc_official_url(s)  # noqa: E731
    elif corpus_name == "admin":
        official = lambda ver, s=citation[11:]: _ndac_official_url(s)  # noqa: E731
    elif corpus_name == "const":
        official = lambda ver: web_templates.OFFICIAL_FALLBACK["const"]  # noqa: E731
    else:
        official = _rule_official_fn
    return (corpus_name, citation, canon, official)


_JUD_TOKEN = re.compile(r"^ndcodejudconduct(?:rule)?(\d+\.\d+)$")


def _rule_cite_from_params(params: dict) -> str:
    """The citation a /rule/{set}/{num} URL names ('' when the set is unknown)."""
    slug = params["set"].lower()
    prefix = corpus.rule_sets().get(corpus.RULE_SET_SLUG_ALIASES.get(slug, slug))
    return f"{prefix} {params['num']}" if prefix else ""


def _date_note(inner: str) -> str:
    """Box the editorial dating notes (the current-since sentence, an
    estimated-date warning) so they cannot be read as the provision's text."""
    if not inner:
        return ""
    return ('<aside class="date-note" aria-label="About this version\'s date">'
            '<span class="date-note-label">Effective-date note</span>'
            f'{inner}</aside>')


def _prov_spec(kind: str, params: dict):
    """(corpus_name, citation, canon, official_fn) for a provision URL,
    or None when the URL can't name a provision."""
    if kind == "ndcc":
        return _spec_for("ndcc", f"N.D.C.C. § {params['section']}")
    if kind == "ndac":
        return _spec_for("admin", f"N.D.A.C. § {params['section']}")
    if kind == "const":
        art = params["art"].upper()
        if not _ROMAN.match(art):
            return None
        return _spec_for("const", f"N.D. Const. art. {art}, § {params['sec']}")
    if kind == "rule":
        slug = params["set"].lower()
        prefix = corpus.rule_sets().get(
            corpus.RULE_SET_SLUG_ALIASES.get(slug, slug))
        if not prefix:
            return None
        return _spec_for("rule", f"{prefix} {params['num']}")
    return None


# ---------------------------------------------------------------------------
# short-form URLs (/ndrappp4) — one flat namespace over every corpus
# ---------------------------------------------------------------------------

# short key -> (corpus name, canonical citation). Built lazily and cached for
# the process: the corpus only changes via the weekly self-update, which
# restarts the service (the same assumption _STAMP rests on).
_SHORT_INDEX: dict[str, tuple[str, str]] | None = None


def _build_short_index() -> dict[str, tuple[str, str]]:
    """Index every provision in every installed corpus by its short key.

    Keys were verified unique within and across all four corpora (44,104
    provisions, 2026-07-31), but a future ingest could introduce a clash, so a
    collision drops BOTH entries: an ambiguous short URL must 404 rather than
    guess. ``invariants`` carries the standing zero-collision check.
    """
    idx: dict[str, tuple[str, str]] = {}
    clashed: set[str] = set()
    conn = _conn()
    try:
        try:
            attached = corpus.attach_corpora(conn, read_only=True)
        except sqlite3.Error:
            return idx
        for name in attached:
            al = corpus.CORPORA[name]["alias"]
            try:
                rows = conn.execute(
                    f"SELECT cite_key, citation FROM {al}.provisions "
                    "WHERE corpus = ?", (name,)).fetchall()
            except sqlite3.OperationalError:
                continue                # corpus DB without the expected schema
            for row in rows:
                short = row["cite_key"].replace(" ", "")
                entry = (name, row["citation"])
                if idx.get(short, entry) != entry:
                    clashed.add(short)
                idx[short] = entry
    finally:
        conn.close()
    for short in clashed:
        idx.pop(short, None)
        print(f"web: ambiguous short key {short!r} — dropped from short URLs",
              file=sys.stderr)
    return idx


def _short_index() -> dict[str, tuple[str, str]]:
    global _SHORT_INDEX
    if _SHORT_INDEX is None:
        _SHORT_INDEX = _build_short_index()
    return _SHORT_INDEX


def _intra_set_url(key: str) -> str | None:
    """URL for a short-form reference resolved against the page's own rule set.

    `key` is a citation-ish string the renderer builds from the page's set and
    the reference it found — "ndrcivp 4", "ndrcivp table a", "ndrct appendix k".
    Returns a URL only when that provision EXISTS: the renderer links nothing
    it cannot resolve, so a reference to a rule this corpus does not carry
    (the ~45 versionless pages, the Admin. R. 9 sub-pages) stays plain text
    rather than becoming a 404.
    """
    hit = _short_index().get(corpus.short_key(key))
    if not hit:
        # "See Rule 2.11(A)(1)" inside a Canon: the rule is a block of a
        # Canon's page, not a provision of its own.
        set_slug, _, num = key.partition(" ")
        if set_slug == "ndcodejudconduct":
            return _jud_conduct_redirect(f"{corpus.JUD_CONDUCT_PREFIX} {num}")
        return None
    return _prov_url(*hit)



# ---------------------------------------------------------------------------
# chapters — the unit between a title and a section in the two numbered codes
# ---------------------------------------------------------------------------

# Built once per process, like the short index and for the same reason (the
# corpora change only via the weekly self-update, which restarts the service).
# Three views over the same ~4,500 rows: lookup by zero-insensitive key,
# lookup by short-URL token, and per-corpus code order for prev/next.
_CHAPTER_INDEX: dict | None = None


def _build_chapter_index() -> dict:
    by_key: dict[tuple[str, str], dict] = {}
    by_token: dict[str, tuple[str, str]] = {}
    order: dict[str, list[dict]] = {}
    conn = _conn()
    try:
        try:
            attached = corpus.attach_corpora(conn, read_only=True)
        except sqlite3.Error:
            attached = []
        for name in attached:
            if name not in corpus.NUMBERED_CODES:
                continue
            al = corpus.CORPORA[name]["alias"]
            try:
                rows = conn.execute(
                    f"""SELECT chapter_num, chapter_key, title_num, title_name,
                               parent_num, parent_name, heading, status,
                               repeal_note, source_url
                        FROM {al}.chapters WHERE corpus=? ORDER BY seq""",
                    (name,)).fetchall()
            except sqlite3.OperationalError:
                continue        # corpus built before the chapters table
            seq = []
            for r in rows:
                citation = corpus.chapter_citation(name, r["chapter_num"])
                entry = {"corpus": name, "num": r["chapter_num"],
                         "key": r["chapter_key"], "citation": citation,
                         "title_num": r["title_num"],
                         "title_name": r["title_name"],
                         "parent_num": r["parent_num"],
                         "parent_name": r["parent_name"],
                         "heading": r["heading"], "status": r["status"],
                         "repeal_note": r["repeal_note"],
                         "source_url": r["source_url"]}
                by_key[(name, r["chapter_key"])] = entry
                by_token[corpus.short_key(citation)] = (name, r["chapter_key"])
                seq.append(entry)
            order[name] = seq
    finally:
        conn.close()
    return {"by_key": by_key, "by_token": by_token, "order": order}


def _chapter_index() -> dict:
    global _CHAPTER_INDEX
    if _CHAPTER_INDEX is None:
        _CHAPTER_INDEX = _build_chapter_index()
    return _CHAPTER_INDEX


def _chapter_entry(corpus_name: str, number: str) -> dict | None:
    """The indexed chapter a number names, however it is spelled ('09-03' and
    '9-03' are the same chapter)."""
    return _chapter_index()["by_key"].get(
        (corpus_name, corpus.chapter_key(number)))


# A chapter in compact short-key form: 'ndccch28-32', and the spellings that
# reduce to the same thing ('N.D.C.C. chapter 28-32', 'NDAC ch 75-02-04.1').
# Matching the compact key rather than the prose means every punctuation and
# spacing variant is already normalized away by ``corpus.cite_key``.
_CHAPTER_TOKEN = re.compile(
    r"^(ndcc|ndac|ndadmincode|ndadmincd)(?:ch|chap|chapter)"
    r"([0-9][0-9.\-]*)$")
_TOKEN_CORPUS = {"ndcc": "ndcc", "ndac": "admin",
                 "ndadmincode": "admin", "ndadmincd": "admin"}


def _chapter_for_text(text: str) -> dict | None:
    """The chapter free text or a short token names, or None.

    Recognizes it only when the corpus actually carries the chapter, so an
    unknown number falls through to the ordinary not-found path rather than
    resolving to an empty page.
    """
    m = _CHAPTER_TOKEN.match(corpus.short_key(text))
    if not m:
        return None
    return _chapter_entry(_TOKEN_CORPUS[m.group(1)], m.group(2))


def _chapter_neighbors(entry: dict) -> tuple[dict | None, dict | None]:
    """(previous, next) chapter in code order, for the browse nav."""
    seq = _chapter_index()["order"].get(entry["corpus"], [])
    try:
        i = next(i for i, e in enumerate(seq) if e["key"] == entry["key"])
    except StopIteration:
        return None, None
    return (seq[i - 1] if i > 0 else None,
            seq[i + 1] if i + 1 < len(seq) else None)


def _chapter_sections(conn, entry: dict) -> list[sqlite3.Row]:
    """Every section of a chapter, in code order."""
    return corpus.chapter_sections(conn, corpus.CORPORA[entry["corpus"]]["alias"],
                                   entry["corpus"], entry["num"])


# Section order for the section-to-section browse nav, built once per process
# like the chapter index. corpus name -> {"order": [citation, ...],
# "pos": {citation: index}} over every section of the two numbered codes
# (~43,000 rows; one SELECT per corpus, then an in-memory sort).
_SECTION_INDEX: dict | None = None


def _build_section_index() -> dict:
    """Every section of each numbered code, in code order.

    Chapters run in ``chapters.seq`` order — the order the chapter nav
    walks — and sections within a chapter in ``corpus.chapter_natkey`` order,
    the order the chapter page lists them in, so the two navs never disagree
    (``28-32-02.1`` between ``-02`` and ``-03``; ``.10`` after ``.9``). The
    sequence runs straight across chapter boundaries: next after a chapter's
    last section is the first section of the next chapter that has any (a
    chapter repealed whole has no section rows and is simply passed over).

    Every section is in the sequence whatever its status, as on the chapter
    page: a repealed section is a page with its repeal notation, not a hole.
    A section whose chapter is not in the ``chapters`` table (none as of
    2026-10-31), or every section on a DB built before that table existed,
    falls back to number order after the indexed chapters.
    """
    chapters = _chapter_index()["order"]
    out: dict[str, dict] = {}
    conn = _conn()
    try:
        try:
            attached = corpus.attach_corpora(conn, read_only=True)
        except sqlite3.Error:
            attached = []
        for name in attached:
            if name not in corpus.NUMBERED_CODES:
                continue
            prefix = corpus.NUMBERED_CODES[name][0]
            rank = {e["key"]: i for i, e in enumerate(chapters.get(name, []))}
            try:
                cites = [r[0] for r in conn.execute(
                    f"SELECT citation FROM {corpus.CORPORA[name]['alias']}"
                    ".provisions WHERE corpus=?", (name,))]
            except sqlite3.OperationalError:
                continue

            def key(cite: str, prefix=prefix, rank=rank, name=name):
                num = cite[len(prefix):]
                chap = corpus.chapter_of_section(name, num)
                r = rank.get(corpus.chapter_key(chap)) if chap else None
                return ((0, r) if r is not None else (1, 0),
                        corpus.chapter_natkey(num))

            order = sorted((c for c in cites if c.startswith(prefix)), key=key)
            out[name] = {"order": order,
                         "pos": {c: i for i, c in enumerate(order)}}
    finally:
        conn.close()
    return out


def _section_index() -> dict:
    global _SECTION_INDEX
    if _SECTION_INDEX is None:
        _SECTION_INDEX = _build_section_index()
    return _SECTION_INDEX


def _section_neighbors(corpus_name: str,
                       citation: str) -> tuple[str | None, str | None]:
    """(previous, next) section citation in code order, for the browse nav;
    (None, None) for anything that is not an indexed section."""
    idx = _section_index().get(corpus_name)
    i = idx["pos"].get(citation) if idx else None
    if i is None:
        return None, None
    seq = idx["order"]
    return (seq[i - 1] if i > 0 else None,
            seq[i + 1] if i + 1 < len(seq) else None)


def _section_nav_entry(corpus_name: str, citation: str | None) -> dict | None:
    if citation is None:
        return None
    url = _prov_url(corpus_name, citation)
    if url is None:
        return None
    return {"num": citation[len(corpus.NUMBERED_CODES[corpus_name][0]):],
            "url": url}


def _reset_short_index() -> None:
    """Drop the cached index (tests that swap corpus DBs mid-process)."""
    global _SHORT_INDEX
    _SHORT_INDEX = None
    global _RULE_SET_INDEX
    _RULE_SET_INDEX = None
    global _CHAPTER_INDEX
    _CHAPTER_INDEX = None
    global _SECTION_INDEX
    _SECTION_INDEX = None


# ---------------------------------------------------------------------------
# rule-set index pages (/rules, /rule/{set})
# ---------------------------------------------------------------------------

# slug -> provision rows, built once per process like the short index (the
# corpus changes only via the weekly self-update, which restarts the
# service). One fixed page per set, no query parameters: index pages are
# rendered from this cache and served with the standard long-cache headers,
# so repeat traffic stays at the CDN edge.
_RULE_SET_INDEX: dict[str, list[dict]] | None = None


def _rule_group_key(num: str):
    """(group, numeric key, text key) — rules first (dotted-numeric, '9A',
    'canon N'), then Tables, Appendices, Forms, then front/back matter."""
    low = num.lower()
    m = re.fullmatch(r"(\d+(?:\.\d+)*)([a-z])?", low)
    if m:
        return (0, tuple(int(p) for p in m.group(1).split(".")),
                m.group(2) or "")
    m = re.fullmatch(r"canon (\d+)", low)
    if m:
        return (0, (int(m.group(1)),), "canon")
    if low.startswith("table"):
        return (1, (), low)
    if low.startswith("appendix"):
        return (2, (), low)
    m = re.fullmatch(r"form (\d+)([a-z]?)", low)
    if m:
        return (3, (int(m.group(1)),), m.group(2))
    return (4, (), low)


_RULE_GROUP_LABELS = {0: "", 1: "Tables", 2: "Appendices", 3: "Forms",
                      4: "Other provisions"}


def _rule_set_index() -> dict[str, list[dict]]:
    global _RULE_SET_INDEX
    if _RULE_SET_INDEX is not None:
        return _RULE_SET_INDEX
    out: dict[str, list[dict]] = {}
    conn = _conn()
    try:
        try:
            attached = corpus.attach_corpora(conn, read_only=True)
        except sqlite3.Error:
            return out
        if "rule" not in attached:
            return out
        al = corpus.CORPORA["rule"]["alias"]
        rows = conn.execute(
            f"""SELECT p.citation, p.heading, p.status,
                       (SELECT pv.effective_start
                        FROM {al}.provision_versions pv
                        WHERE pv.provision_id = p.id
                          AND pv.effective_end IS NULL
                        ORDER BY pv.effective_start DESC LIMIT 1)
                       AS effective_start
                FROM {al}.provisions p
                WHERE p.corpus = 'rule'""").fetchall()
    finally:
        conn.close()
    for r in rows:
        split = corpus.split_rule_citation(r["citation"])
        if split is None:
            continue
        slug, num = split
        out.setdefault(slug, []).append({
            "num": num,
            "url": f"/rule/{slug}/{quote(num)}",
            "heading": r["heading"],
            "status": r["status"],
            "effective": r["effective_start"],
        })
    for rows_ in out.values():
        rows_.sort(key=lambda r: _rule_group_key(r["num"]))
    _RULE_SET_INDEX = out
    return out


def _rule_set_groups(rows: list[dict]) -> list[tuple[str, list[dict]]]:
    groups: list[tuple[str, list[dict]]] = []
    for r in rows:
        label = _RULE_GROUP_LABELS[_rule_group_key(r["num"])[0]]
        if not groups or groups[-1][0] != label:
            groups.append((label, []))
        groups[-1][1].append(r)
    return groups


_SUBDIVISION = re.compile(r"\s*\([^()]*\)\s*$")

# Deepest subdivision chain the resolver will peel off a citation before
# giving up. Sized well above the corpus's observed maximum (5, in
# text_citations as of 2026-07-31) because the cost of being too high is one
# extra dict miss and the cost of being too low is a silent 404.
_MAX_SUBDIVISION_DEPTH = 12


def _provision_spec_for_text(text: str):
    """Resolve free text or a short token to a provision spec, or None.

    Trailing subdivisions are stripped so a pinpoint reaches its provision
    ('N.D.R.App.P. 4(a)' -> rule 4). The subdivision is dropped here; the
    /cite resolver restores it as a fragment for a court rule whose current
    text anchors it (_rule_fragment). N.D.C.C., N.D.A.C., and Constitution
    bodies have no subsection anchors, and a fragment that scrolls nowhere is
    worse than none.
    """
    idx = _short_index()
    t = re.sub(r"\s+", " ", text).strip()
    # Strip until the text stops changing rather than a fixed number of times:
    # a count bounds the DEPTH it can resolve, and silently 404s anything
    # deeper. The graph carries citations 5 subdivisions deep
    # ('Rule 32(f)(3)(A)(iii), N.D.R.Crim.P.'), and nothing stops a future one
    # from going deeper still. The cap is only a runaway guard — _SUBDIVISION
    # is anchored and shrinks the string every pass, so it cannot spin.
    for _ in range(_MAX_SUBDIVISION_DEPTH + 1):
        hit = idx.get(corpus.short_key(corpus.canonical_cite(t)))
        if hit:
            return _spec_for(*hit)
        stripped = _SUBDIVISION.sub("", t)
        if stripped == t:
            return None
        t = stripped
    return None


# Citation-shaped text pasted out of a sentence carries its surroundings:
# 'N.D.C.C. § 16.1-08.1-05(1).', 'See 2020 ND 30, ¶ 12', '(N.D.R.Ev. 803)'.
# Trailing punctuation alone defeats the exact-match resolvers (a final '.'
# keeps _SUBDIVISION from peeling '(1)'), so the resolver also scans
# whitespace windows of the query. Every provision short key carries its
# corpus prefix ('ndcc…', 'ndrcivp…'), so a window can only resolve if it
# actually names an authority.
_EDGE_LEAD = "\"'“‘([{<"
_EDGE_TRAIL = "\"'”’]}>.,;:!?"
_MAX_CITE_QUERY = 600       # no citation is longer; past it the query is cut
_MAX_WINDOW_TOKENS = 12     # longest citation is ~6 tokens; headroom is cheap
_MAX_SCAN_TOKENS = 60       # bound the work on a pasted paragraph


def _trim_edges(text: str) -> str:
    """Strip sentence punctuation and wrapping from both ends, keeping a
    trailing ')' only while it closes a '(' in the text (a subdivision)."""
    prev = None
    while text != prev:
        prev = text
        text = text.strip().lstrip(_EDGE_LEAD).rstrip(_EDGE_TRAIL)
        if text.endswith(")") and text.count(")") > text.count("("):
            text = text[:-1]
    return text


# AG and JEAC opinions. A letter-form AG number ('2026-L-04', '99-O-10') is
# unambiguous on its own; the all-digit AG numbers ('92-9') and every JEAC
# number ('2019-3') are not, so they resolve only after a naming prefix.
_AG_BARE = re.compile(r"^(?:\d{2}|\d{4})-(?:SO|[A-Z])-\d{1,3}$", re.I)


def _document_for_text(text: str) -> str | None:
    """The /ag/… or /jeac/… path for an AG or JEAC opinion citation that
    exists in the installed corpus, or None."""
    from . import ag_corpus, jeac_corpus
    t = re.sub(r"\s+", " ", text).strip()
    num = jeac_corpus.parse_cite(t)
    if num:
        kind, key = "jeac", jeac_corpus.cite_key(num)
    else:
        num = ag_corpus.parse_cite(t) or (t if _AG_BARE.match(t) else None)
        if num is None:
            return None
        kind, key = "ag", ag_corpus.cite_key(num)
    conn = _conn()
    try:
        attach, tbl = ((ag_corpus.attach_ag, "ag.ag_opinions") if kind == "ag"
                       else (jeac_corpus.attach_jeac, "jeac.jeac_opinions"))
        if not attach(conn, read_only=True):
            return None
        row = (ag_corpus.find_opinion(conn, num, table=tbl, cols="opinion_number")
               if kind == "ag" else
               conn.execute(f"SELECT opinion_number FROM {tbl} WHERE cite_key=? "
                            "OR opinion_number=?", (key, num)).fetchone())
        return f"/{kind}/{quote(row[0])}" if row else None
    finally:
        conn.close()


def _session_law_for_text(text: str) -> str | None:
    """The /sl/<session>/<chapter> path for a session-law citation in any
    form sl_corpus.parse_cite reads ('2019 N.D. Sess. Laws ch. 404',
    'S.L. 2019, ch. 404', 'S.L. 2021 (sp.), ch. 553'), with '#s<N>' for an
    act-section pinpoint; None when the text is not one or the index does
    not carry the chapter."""
    from . import sl_corpus
    spec = sl_corpus.parse_cite(text)
    if spec is None:
        return None
    conn = _conn()
    try:
        if not sl_corpus.attach_sl(conn, read_only=True):
            return None
        ch = sl_corpus.find_chapter(conn, spec)
        if ch is None:
            return None
        frag = f"#s{spec['section']}" if spec["section"] else ""
        return f"/sl/{ch['session']}/{ch['chapter']}{frag}"
    finally:
        conn.close()


def _resolve_exact(text: str):
    """('chapter', entry) | ('spec', spec) | ('doc', path) | ('cite', cite)
    for text that is itself a citation, or None. Provisions before opinions —
    no provision short key can spell an opinion neutral cite, so the order is
    safe and it keeps 'N.D.C.C. § …' out of the opinion patterns."""
    if not text:
        return None
    text = resolver.respell(text)
    # a session law first: its forms carry 'ch. N', which the code-chapter
    # matcher must not get to read
    sl_path = _session_law_for_text(text)
    if sl_path is not None:
        return ("doc", sl_path)
    # a jury instruction has its own page, which says so when it is not held
    from . import ndji_corpus
    ji = ndji_corpus.parse_cite(text)
    if ji and ji["number"]:
        return ("doc", f"/ndji/{ji['number']}")
    chapter = _chapter_for_text(text)
    if chapter is not None:
        return ("chapter", chapter)
    spec = _provision_spec_for_text(text)
    if spec is not None:
        return ("spec", spec)
    # a Code of Judicial Conduct RULE (with or without a pinpoint): its
    # Canon's page at the rule's anchor
    t0 = re.sub(r"\s+", " ", text).strip()
    for _ in range(_MAX_SUBDIVISION_DEPTH + 1):
        target = _jud_conduct_redirect(corpus.canonical_cite(t0))
        if target:
            return ("url", target)
        stripped = _SUBDIVISION.sub("", t0)
        if stripped == t0:
            break
        t0 = stripped
    doc = _document_for_text(text)
    if doc is not None:
        return ("doc", doc)
    t = re.sub(r"\s+", " ", text).strip()
    cite = token_to_cite(t)
    if cite:
        return ("cite", cite)
    m = _NW_LOOSE.match(t)
    if m:
        series = {"2d": "N.W.2d", "3d": "N.W.3d", None: "N.W."}[
            m.group(2).lower() if m.group(2) else None]
        return ("cite", f"{m.group(1)} {series} {m.group(3)}")
    m = _ND_LOOSE.match(t)
    if m:
        return ("cite", f"{m.group(1)} N.D. {m.group(2)}")
    return None


_RULE_NUMBER_FIRST = re.compile(
    r"\bRules?\s+(\d+(?:\.\d+)*)((?:\(\s*[A-Za-z0-9]{1,6}\s*\))*)\s*,\s*"
    r"(N\.\s?D\.\s?(?:R\.|Sup\.\s?Ct\.|Code)[^,;()]*)")
# 'N.D.C.C. tit. 12.1' / 'N.D.C.C. title 12.1' / 'N.D.A.C. tit. 75'
_CODE_TITLE = re.compile(
    r"\b(N\.\s?D\.\s?C\.\s?C\.|N\.\s?D\.\s?A\.\s?C\.|N\.\s?D\.\s?Admin\.\s?Code)"
    r"\s+tit(?:le|\.)\s+(\d+(?:\.\d+)?)\b", re.I)


def resolve_free_text(q: str):
    """The first citation in free text, as _resolve_exact's tuple, or None.

    The whole query is tried first (as typed, then edge-trimmed); failing
    that, whitespace windows are scanned leftmost first and, at each start,
    longest first — so the first citation in the text wins, in its fullest
    form ('N.D.C.C. § 1-02-05' rather than a shorter prefix of it). Last
    resort is the opinion extractor, which also finds cites glued to
    punctuation ('2020 ND 30,¶5').
    """
    q = re.sub(r"\s+", " ", q[:_MAX_CITE_QUERY]).strip()
    for text in (q, _trim_edges(q)):
        hit = _resolve_exact(text)
        if hit:
            return hit
    # the court's own rule form puts the number first: 'Rule 11(b)(1),
    # N.D.R.Crim.P.' is 'N.D.R.Crim.P. 11(b)(1)'
    m = _RULE_NUMBER_FIRST.search(q)
    if m:
        # the set's name runs to the next delimiter; try it longest first,
        # cut back at each period ('N.D. Sup. Ct. Admin. R. and …')
        tail = m.group(3)
        for end in sorted((i + 1 for i, ch in enumerate(tail) if ch == "."),
                          reverse=True):
            hit = _resolve_exact(f"{tail[:end]} {m.group(1)}{m.group(2)}")
            if hit:
                return hit
    m = _CODE_TITLE.search(q)
    if m:
        code = ("ndcc" if re.sub(r"[\s.]", "", m.group(1)).upper() == "NDCC"
                else "ndac")
        return ("url", f"/{code}/{m.group(2)}")
    tokens = q.split(" ")[:_MAX_SCAN_TOKENS]
    for i in range(len(tokens)):
        for j in range(min(len(tokens), i + _MAX_WINDOW_TOKENS), i, -1):
            if i == 0 and j == len(tokens):
                continue                    # the whole query, tried above
            hit = _resolve_exact(_trim_edges(" ".join(tokens[i:j])))
            if hit:
                return hit
    cite = proofread.extract_cite(q)
    return ("cite", cite) if cite else None


def _document_page(request: Request, kind: str, number: str) -> Response:
    """AG / JEAC opinion page: immutable dated document with its
    court-citations list; footer links the authoritative source PDF."""
    from . import ag_corpus, jeac_corpus
    conn = _conn()
    try:
        if kind == "ag":
            ok = ag_corpus.attach_ag(conn, read_only=True)
            tbl, bk, fk = "ag.ag_opinions", "ag.ag_cited_by_court", \
                "ag_opinion_id"
            cite_col, fallback = "ag_cite", "ag"
        else:
            ok = jeac_corpus.attach_jeac(conn, read_only=True)
            tbl, bk, fk = "jeac.jeac_opinions", "jeac.jeac_cited_by_court", \
                "jeac_opinion_id"
            cite_col, fallback = "jeac_cite", "jeac"
        if not ok:
            return _not_found(request, f"{kind}/{number}")
        row = conn.execute(
            f"SELECT * FROM {tbl} WHERE opinion_number=? "
            "OR cite_key=?", (number, number)).fetchone()
        if row is None and kind == "ag":
            # the O/SO twin of a stored number ('/ag/2026-O-22' for 2026-SO-22,
            # the form the AG's index used): send it to the stored form
            twin = ag_corpus.find_opinion(conn, number, table=tbl,
                                          cols="opinion_number, text_content")
            if twin is not None and twin["text_content"]:
                return _redirect(f"/ag/{quote(twin['opinion_number'])}")
        if not row or not row["text_content"]:
            return _not_found(request, f"{kind}/{number}")
        meta = []
        if row["date_issued"]:
            meta.append(f"<b>Issued</b> {html.escape(row['date_issued'])}")
        for col, label in (("issued_to", "Issued to"),
                           ("opinion_type", "Type"), ("status", "Status"),
                           ("digest", "Digest")):
            if col in row.keys() and row[col]:
                meta.append(f"<b>{label}</b> {html.escape(str(row[col]))}")
        citers = [r[0] for r in conn.execute(
            f"""SELECT DISTINCT cb.court_opinion_id FROM {bk} cb
                JOIN opinions o ON o.id = cb.court_opinion_id
                WHERE cb.{fk} = ?
                ORDER BY o.date_filed DESC""", (row["id"],))]
        cited = (f"<h2>Cited by the court</h2>{_link_list(conn, citers)}"
                 if citers else "")
        if "text_layout" in row.keys() and row["text_layout"] == "reflow":
            text_html = web_templates.render_document_body(row["text_content"])
        else:                       # raw PDF lines: one line, one paragraph
            paras = "".join(f"<p>{html.escape(ln)}</p>"
                            for ln in row["text_content"].split("\n")
                            if ln.strip())
            text_html = f'<div class="prov">{paras}</div>'
        body = f'<p class="meta">{" · ".join(meta)}</p>{text_html}{cited}'
        official = (row["source_url"]
                    or web_templates.OFFICIAL_FALLBACK[fallback])
        title = row[cite_col]
        return _html(request, web_templates.page(
            title, body, h1=title, official_url=official))
    finally:
        conn.close()


_SL_ACTIONS = {"amend": "amends", "create": "creates", "repeal": "repeals",
               "amend-session-law": "amends a session law", "effective-date": "effective date",
               "expiration-date": "expiration date", "emergency": "emergency clause",
               "application": "application", "appropriation": "appropriation", "other": ""}


def _session_law_page(request: Request, session: str, chapter: str) -> Response:
    """A session-law chapter: the act's record, its sections, the Code sections
    it touched, and the opinions citing it. ``session`` is a year (``2019``)
    or a session key (``2021ss``, ``1889t``). The text of an amending section
    is never shown (the volume prints struck and added words unmarked)."""
    from . import ag_corpus, sl_corpus
    token = f"sl/{session}/{chapter}"
    if not _is_num(chapter):
        return _not_found(request, token)
    conn = _conn()
    try:
        if not sl_corpus.attach_sl(conn, read_only=True):
            return _not_found(request, token)
        try:
            ag_corpus.attach_ag(conn, read_only=True)
        except Exception:
            pass
        ch = conn.execute("SELECT * FROM sl.sl_chapters WHERE session=? AND chapter=?",
                          (session, int(chapter))).fetchone()
        if ch is None:
            ch = sl_corpus.find_chapter(conn, {"year": session, "chapter": int(chapter),
                                               "special": False, "territorial": False})
        if ch is None:
            return _not_found(request, token)
        ans = sl_corpus.chapter_answer(
            conn, {"year": "", "chapter": 0, "section": None, "special": False, "territorial": False},
            ch["citation"], row=ch)
        e = html.escape
        meta = [f"<b>{e(ch['bill'])}</b>"] if ch["bill"] else []
        if ch["status"]:
            meta.append(e(ch["status"].replace("-", " ")))
        for col, label in (("approved_date", "Approved"), ("filed_date", "Filed")):
            if ch[col]:
                meta.append(f"<b>{label}</b> {e(ch[col])}")
        if ch["effective_date"]:
            meta.append(f"<b>Effective</b> {e(ch['effective_date'])}")
        body = [f'<p class="meta">{" · ".join(meta)}</p>'] if meta else []
        if ch["title"]:
            body.append(f"<p>An Act {e(ch['title'])}{'' if not ch['title_truncated'] else ' …'}</p>")
        for w in ans.get("warnings", []):
            body.append(f'<p class="meta">{e(w)}</p>')

        def code_link(cite):
            url = _prov_url("ndcc", cite) if not cite.startswith("N.D.C.C. tit.") else None
            return f'<a href="{url}">{e(cite)}</a>' if url else e(cite)

        secs = conn.execute("SELECT * FROM sl.sl_sections WHERE chapter_id=? ORDER BY section_no",
                            (ch["id"],)).fetchall()
        if secs:
            tg = {}
            for sid, target in conn.execute(
                    "SELECT t.section_id, t.target FROM sl.sl_section_targets t JOIN sl.sl_sections s "
                    "ON s.id=t.section_id WHERE s.chapter_id=? ORDER BY t.rowid", (ch["id"],)):
                tg.setdefault(sid, []).append(target)
            items = []
            for s_ in secs:
                what = _SL_ACTIONS.get(s_["action"], s_["action"])
                targets = ", ".join(code_link(t) for t in tg.get(s_["id"], []))
                head = f"<b>§ {s_['section_no']}.</b> " + " ".join(
                    x for x in (e(s_["caption"].title()) + "." if s_["caption"] else "", what if targets else "",
                                targets) if x)
                text = "".join(f"<p>{e(par)}</p>" for par in (s_["text"] or "").split("\n\n") if par.strip())
                items.append(f'<li id="s{s_["section_no"]}">{head}{text}</li>')
            body.append(f'<h2>Sections of the act</h2><ul class="candidates">{"".join(items)}</ul>')
        aff = ans.get("sections_affected") or []
        if aff:
            rows = "".join(
                f"<li>{code_link(a['ndcc_section'])}{' ' + e(a['sub']) if a['sub'] else ''} — {e(a['action'])}"
                f"{', effective ' + e(a['effective_date']) if a['effective_date'] else ''}"
                f"{' (' + e(a['rule']) + ')' if a['rule'] else ''}</li>" for a in aff)
            body.append(f'<h2>Century Code sections affected</h2><ul class="candidates">{rows}</ul>')
        forms = [r[0] for r in conn.execute(
            "SELECT alias FROM sl.sl_chapter_aliases WHERE chapter_id=? AND form='canonical'", (ch["id"],))]
        marks = ",".join("?" * len(forms))
        citers = [r[0] for r in conn.execute(
            f"SELECT DISTINCT o.id FROM text_citations t JOIN opinions o ON o.id=t.opinion_id "
            f"WHERE t.cite_type='session_law' AND lower(t.normalized) IN ({marks}) "
            f"ORDER BY o.date_filed DESC", forms)] if forms else []
        if citers:
            body.append(f"<h2>Cited by the court</h2>{_link_list(conn, citers)}")
        ags = ans.get("citing_ag_opinions") or []
        if ags:
            body.append("<h2>Cited by the Attorney General</h2><ul class=\"candidates\">" + "".join(
                f"<li>{e(a['citation'])} <span class=\"meta\">({e(a['date_issued'] or '')})</span></li>"
                for a in ags) + "</ul>")
        return _html(request, web_templates.page(
            ch["citation"], "".join(body), h1=ch["citation"],
            official_url=ch["source_url"] or web_templates.OFFICIAL_FALLBACK["sl"],
            canonical=f"/sl/{ch['session']}/{ch['chapter']}"))
    finally:
        conn.close()


_NDJI_NUM = re.compile(r"^([CKck])-?(\d{1,3}\.\d{1,3})$")
_NDJI_BOLD = re.compile(r"\*\*(.+?)\*\*")
_NDJI_ITAL = re.compile(r"(?<![*\w])\*(?!\s)([^*]+?)(?<!\s)\*(?![*\w])")


def _ndji_par(par: str) -> str:
    """One stored paragraph of an instruction as HTML: ``**bold**``, ``*italic*``, a
    ``> `` blockquote, the source's table rows (cells joined by `` | ``)."""
    e = html.escape
    quote = par.startswith("> ")
    t = e(par[2:] if quote else par)
    t = _NDJI_BOLD.sub(r"<b>\1</b>", t)
    t = _NDJI_ITAL.sub(r"<em>\1</em>", t)
    return f"<blockquote><p>{t}</p></blockquote>" if quote else f"<p>{t}</p>"


def _ndji_page(request: Request, number: str) -> Response:
    """A pattern jury instruction (a server without ndji.db answers 404):
    text, notes, the authorities it cites, related instructions, and the opinions citing it."""
    from . import ndji_corpus
    token = f"ndji/{number}"
    m = _NDJI_NUM.match(number)
    if not m:
        return _not_found(request, token)
    conn = _conn()
    try:
        if not ndji_corpus.attach_ndji(conn, read_only=True):
            return _not_found(request, token)
        spec = {"letter": m.group(1).upper(), "number": f"{m.group(1).upper()}-{m.group(2)}",
                "citation": ndji_corpus.canonical(m.group(1), m.group(2))}
        r = ndji_corpus.instruction_answer(conn, spec, spec["citation"])
        if not r.get("found"):
            return _not_found(request, token)
        e = html.escape
        meta = [f"<b>{e(r['edition'])}</b>", f"revised {r['revision_year']}" if r["revision_year"] else ""]
        if r["status"] != "current":
            meta.append(f"<b>{e(r['status'].upper())}</b>"
                        + (f" — see <a href=\"/ndji/{e(r['successor'].split()[-1])}\">{e(r['successor'])}</a>"
                           if r["successor"] else ""))
        body = [f'<p class="meta">{" · ".join(x for x in meta if x)}</p>']
        if r.get("warning"):
            body.append(f'<p class="meta">{e(r["warning"])}</p>')
        body += [_ndji_par(p) for p in (r["text"] or "").split("\n\n") if p.strip()]
        if r["notes"]:
            body.append("<h2>Notes and authorities</h2>")
            body += [_ndji_par(p) for p in r["notes"].split("\n\n") if p.strip()]

        def cite_link(c):
            return f'<a href="/cite/{quote(c)}">{e(c)}</a>'
        if r["cites"]:
            body.append('<h2>Authorities cited</h2><ul class="candidates">' + "".join(
                f"<li>{cite_link(c['citation']) if c['resolved'] else e(c['citation'])}"
                f"{'' if c['resolved'] else ' <span class=meta>(not held)</span>'}</li>" for c in r["cites"]) + "</ul>")
        rel = [(x["citation"], x.get("title")) for x in r["refers_to"]] + \
              [(x["citation"], x.get("title")) for x in r["referred_by"]]
        if rel:
            body.append('<h2>Related instructions</h2><ul class="candidates">' + "".join(
                f'<li><a href="/ndji/{e(c.split()[-1])}">{e(c)}</a> {e(t or "")}</li>' for c, t in dict(rel).items())
                + "</ul>")
        if r["cited_by_opinions"]:
            body.append('<h2>Cited by the court</h2><ul class="candidates">' + "".join(
                f"<li>{cite_link(c['citation'])} <i>{e(c['case_name'] or '')}</i> "
                f"<span class=\"meta\">({e(c['date_filed'] or '')}"
                f"{'; before this revision' if c['predates_revision'] else ''})</span></li>"
                for c in r["cited_by_opinions"]) + "</ul>")
        body.append(f'<p class="meta">{e(r["notice"])} {e(r["source"] or "")}</p>')
        return _html(request, web_templates.page(
            f"{r['citation']} {r['title']}", "".join(body), h1=f"{r['citation']} — {r['title']}",
            canonical=f"/ndji/{spec['number']}"))
    finally:
        conn.close()


def _find_provision(conn, alias: str, name: str, citation: str):
    """The provision row for ``citation`` — exact match first, then by
    ``cite_key`` so spacing, punctuation, and case variants of the same
    citation all land on the same page."""
    row = conn.execute(
        f"SELECT id, citation, heading, status, current_version_id FROM {alias}.provisions "
        "WHERE corpus=? AND citation=?", (name, citation)).fetchone()
    if row is not None:
        return row
    key = corpus.resolve_cite_key(conn, alias, citation)
    if key is None:
        return None
    return conn.execute(
        f"SELECT id, citation, heading, status, current_version_id FROM {alias}.provisions "
        "WHERE corpus=? AND cite_key=?", (name, key)).fetchone()


def _construing_cond(citation: str, col: str = "normalized") -> tuple[str, list]:
    """(SQL condition over ``col``, bound parameters) matching every spelling
    the citation graph uses for ``citation`` — see corpus.cite_variants. A
    Code of Judicial Conduct CANON also matches the rules it contains
    ('N.D. Code Jud. Conduct 2.11' construes Canon 2's page), since the
    opinions cite rules and the corpus pages Canons."""
    variants = corpus.cite_variants(citation)
    cond = f"{col} IN ({','.join('?' * len(variants))})"
    params: list = list(variants)
    cm = _JUD_CANON_CITE.match(citation)
    if cm:
        cond = f"({cond} OR {col} LIKE ?)"
        params.append(f"{corpus.JUD_CONDUCT_PREFIX} {cm.group(1)}.%")
    return cond, params


_JUD_CANON_CITE = re.compile(
    re.escape(corpus.JUD_CONDUCT_PREFIX) + r" Canon (\d+)$")


_MD_LINK = re.compile(r"\[([^\]]*)\]\((https?://[^)\s]*)\)")


def _render_explanatory_note(note: dict) -> str:
    """The court's cumulative explanatory note as a section: each paragraph
    escaped, the court's own links kept (the opening line links each
    amendment date to that version's page), a provenance line last."""
    paras = []
    for p in re.split(r"\n\s*\n", note["text_content"].strip()):
        p = html.escape(p.strip())
        if not p:
            continue
        p = _MD_LINK.sub(lambda m: f'<a href="{m.group(2)}" rel="nofollow">{m.group(1)}</a>', p)
        paras.append(f"<p>{p}</p>")
    prov = []
    if note.get("source_url"):
        prov.append(f'<a href="{html.escape(note["source_url"])}" rel="nofollow">'
                    "ndcourts.gov</a>")
    if note.get("observed_at"):
        prov.append(f"as published {html.escape(note['observed_at'])}")
    prov_html = (f'<p class="meta">Source: {" · ".join(prov)}</p>' if prov else "")
    return (f'<h2>Explanatory Note</h2><div class="note">{"".join(paras)}</div>'
            f"{prov_html}")


def _construing_count(conn, citation: str) -> int:
    cond, params = _construing_cond(citation)
    return conn.execute(
        "SELECT COUNT(DISTINCT opinion_id) FROM text_citations "
        f"WHERE {cond}", params).fetchone()[0]


_ACT_YEAR = re.compile(r"\bS\.L\. (\d{4})\b")


def _ndcc_current_window(ver, stamp: dict | None, today: date | None = None) -> str:
    """The window line for the OPEN N.D.C.C. version (JT 2026-11-06).

    The export dates every section 2025-07-01, which is the compilation date,
    not the section's effective date, so the line reads "Code as compiled
    July 1, 2025" (derived from the version's own ``effective_start``, so a
    promoted export relabels itself). A section an act LATER than that
    compilation wrote (the 2026 special sessions, as things stand) carries
    its own act's date instead: "effective Jan. 23, 2026 – current" — or
    "takes effect Aug. 1, 2027" while the date is still ahead, matching the
    current_since sentence beneath it. Keyed on the act's year being after
    the compilation year, not on a literal 2026, so the exception closes by
    itself once an export that carries those acts is promoted."""
    compiled = ver["effective_start"] or ""
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", compiled):
        return f"effective {compiled or 'date not published by the court'} – current"
    if corpus._row_get(ver, "date_basis"):
        # Stage 2 derived DB (D5): the row's start IS the act's (or estimated)
        # date, which the current_since sentence beneath already states; the
        # "Code as compiled" label is the shipped DB's, not this one's.
        when = current_since.fmt_date(compiled)
        if compiled > (today or date.today()).isoformat():
            return f"takes effect {when}"
        end = corpus._row_get(ver, "effective_end")
        if end and re.fullmatch(r"\d{4}-\d{2}-\d{2}", end):
            # rulings 23–24: the current row closes where a posted version begins
            return f"effective {when} – current; a later version takes effect {current_since.fmt_date(end)}"
        return f"effective {when} – current"
    if stamp and stamp.get("kind") == "act" and stamp.get("effective"):
        years = [int(y) for y in _ACT_YEAR.findall(stamp.get("acts") or "")]
        if years and max(years) > int(compiled[:4]):
            eff = stamp["effective"][:10]
            when = current_since.fmt_date(eff)
            if eff > (today or date.today()).isoformat():
                return f"takes effect {when}"
            return f"effective {when} – current"
    return f"Code as compiled {current_since.fmt_date(compiled)}"


_RELATION_WORDS = {"relocated-verbatim": "carried word for word", "relocated-reworded": "carried, reworded,",
                   "consolidated": "consolidated", "split": "carried in part"}


def _word_diff_html(old: str, new: str) -> str:
    """`old` rewritten into `new`, word by word: struck words in <del>, added
    words in <ins> (the redline classes: a line through and an underline, so
    the two are told apart without color)."""
    import difflib
    a, b = xwalk.tokens(old), xwalk.tokens(new)
    ka = [t.lower() if i == 0 else t for i, t in enumerate(a)]
    kb = [t.lower() if i == 0 else t for i, t in enumerate(b)]
    out = []
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, ka, kb, autojunk=False).get_opcodes():
        if op == "equal":
            out.append(html.escape(xwalk._join(b[j1:j2])))
            continue
        if i2 > i1:
            out.append(f'<del class="redline">{html.escape(xwalk._join(a[i1:i2]))}</del>')
        if j2 > j1:
            out.append(f'<ins class="redline">{html.escape(xwalk._join(b[j1:j2]))}</ins>')
    return re.sub(r"\s+([,.;:])", r"\1", " ".join(out))


def _relocation_html(conn, al: str, citation: str, as_of: str, ver) -> tuple[str, str]:
    """(banner, formerly) for an N.D.C.C. section page, from the provision
    crosswalk. The banner stands on a section whose text was carried elsewhere:
    a pointer with the wording changes, never a redirect. `formerly` lists, on
    the page that took the text in, the subsections that came from a repealed
    section. Both are empty where the table is absent or silent."""
    ref = as_of if re.fullmatch(r"\d{4}-\d{2}-\d{2}", as_of or "") else date.today().isoformat()
    banner = ""
    for r in xwalk.successors(conn, al, citation):
        eff = r["effective_date"] or ""
        new = r["new_cite"] + r["new_pincite"]
        url = _prov_url("ndcc", r["new_cite"]) or "#"
        when = current_since.fmt_date(eff) if eff else "an unrecorded date"
        verb = _RELATION_WORDS.get(r["relation"], "carried")
        lead = ("The text of this section " + ("was" if eff <= ref else "was later")
                + f' {verb} to <a href="{url}">{html.escape(new)}</a> by {html.escape(r["authority"] or "an act")}, '
                + f"effective {html.escape(when)}. This section remains the citation for conduct before that date.")
        if not r["reviewed"]:
            lead += " The link was made by matching the text and has not been reviewed."
        banner += f"<p>{lead}</p>"
        if r["old_text"] and r["new_text"]:
            banner += ('<p><b>What changed</b> (struck: this section; underlined: the new location)</p>'
                       f'<p class="reloc-diff">{_word_diff_html(r["old_text"], r["new_text"])}</p>')
        note = xwalk.context_note(r)
        if note:
            banner += f"<p>{html.escape(note)}</p>"
    if banner:
        banner = ('<aside class="date-note" aria-label="Where this text went">'
                  f'<span class="date-note-label">Relocation note</span>{banner}</aside>')
    items = []
    for r in xwalk.predecessors(conn, al, citation):
        eff = r["effective_date"] or ""
        if eff > ref or (ver["effective_end"] is not None and ver["effective_end"] <= eff):
            continue                    # the version on the page predates the move
        url = _prov_url("ndcc", r["old_cite"]) or "#"
        n = _construing_count(conn, r["old_cite"])
        where = f"Subsection {r['new_pincite'].strip('()').replace(')(', ' ')}" if r["new_pincite"] else "This section"
        cases = (f' · <a href="{url}/construing">{n} opinion{"s" if n != 1 else ""}</a> cite it under that number'
                 if n else "")
        items.append(
            f'<li>{html.escape(where)}: formerly <a href="{url}">{html.escape(r["old_cite"] + r["old_pincite"])}</a>'
            f' ({html.escape(_RELATION_WORDS.get(r["relation"], "carried").rstrip(","))} here by '
            f'{html.escape(r["authority"] or "an act")}, effective {html.escape(current_since.fmt_date(eff) if eff else "?")}'
            f'{"" if r["reviewed"] else "; matched by text, not reviewed"}){cases}</li>')
    formerly = (f'<h2>Formerly</h2><ul class="formerly">{"".join(items)}</ul>' if items else "")
    return banner, formerly


def _ndcc_cite_link(ref: str | None) -> str:
    """'N.D.C.C. § 1-01-49(9)' as a link to its section page (the pincite stays
    in the text; N.D.C.C. pages carry no subsection anchors)."""
    if not ref:
        return ""
    url = _prov_url("ndcc", ref.split("(", 1)[0].strip())
    return f'<a href="{url}">{html.escape(ref)}</a>' if url else html.escape(ref)


def _quoted_term(term: str, text: str | None = None) -> str:
    """A defined term as the page names it: in quotation marks, and in lower
    case where the Code uses it so. A definitions list capitalizes every term
    because the term opens its item ("Owner" means ...), which says nothing
    about the word. The section's own use decides: one lower-case use and the
    term is lower case ("owner", "commission", "good faith"); used only with a
    capital it stays as printed ("United States"). With no use to go by (a
    term brought in by another definition), a capital inside the term is taken
    for a proper name or an acronym and kept ("Class A authorized emergency
    vehicles", "DNA")."""
    shown = term
    if term[:1].isupper():
        uses = [m.group(0) for m in defterms._use_pattern(defterms.term_key(term)).finditer(text)] \
            if text else []
        if uses:
            lower = any(u[:1].islower() for u in uses)
        else:
            lower = not any(c.isupper() for c in term[1:])
        if lower:
            shown = term[:1].lower() + term[1:]
    return html.escape(f'"{shown}"')


# Marking the uses of a defined term in the section text. The text is rendered
# by a function that escapes, links and paragraphs it, so the uses are carried
# through as private-use characters set in the raw text (one opening character
# a term, one closing character) and turned into spans afterward. The marked
# render must equal the plain one once the characters are taken out, or the
# plain one is served: a mark may never change what the page says or links.
_USE_CLOSE = "\ue000"
_USE_OPEN0 = 0xE100
_USE_MAX = 0x300
_USE_ANY = re.compile("[\ue000\ue100-\ue3ff]")
_USE_PAIR = re.compile("([\ue100-\ue3ff])([^<>\ue000\ue100-\ue3ff]+)\ue000")
_USE_IN_TAG = re.compile("<[^>]*[\ue000\ue100-\ue3ff]")


def _mark_uses(render, text: str, spans: dict[int, list]) -> str:
    """`render(text)` with each use in `spans` (term number -> [(start, end)])
    wrapped in <span class="du du-N">. Falls back to the plain render when the
    marks would change it."""
    plain = render(text)
    flat = sorted((a, b, n) for n, lst in spans.items() if n < _USE_MAX for a, b in lst)
    if not flat or _USE_ANY.search(text):
        return plain
    out, at = [], 0
    for a, b, n in flat:
        if a < at:            # uses never overlap; skip one that would
            continue
        out += [text[at:a], chr(_USE_OPEN0 + n), text[a:b], _USE_CLOSE]
        at = b
    out.append(text[at:])
    marked = render("".join(out))
    if _USE_ANY.sub("", marked) != plain or _USE_IN_TAG.search(marked):
        return plain
    marked = _USE_PAIR.sub(
        lambda m: f'<span class="du du-{ord(m.group(1)) - _USE_OPEN0}">{m.group(2)}</span>', marked)
    return _USE_ANY.sub("", marked)   # a use cut by a tag or a paragraph break goes unmarked


def _deftext(t: str) -> str:
    return html.escape(t or "").replace("\n", "<br>")


def _defined_terms_html(conn, al: str, citation: str, text: str, as_of_date: str | None,
                        uses: dict | None = None) -> str:
    """The "Defined terms" block of an N.D.C.C. section page: the terms the
    section uses that the Code defines elsewhere with a reach covering it,
    exactly as `lookup_authority` returns them (`defined_terms.governing`).
    One collapsed entry a term; the summary line says where it is defined and
    how far the definition reaches. Empty when nothing governs or the tables
    are absent.

    `uses`, when a dict is passed, is filled with entry number -> [(start,
    end)], where each use of that entry's term sits in `text`. The entry is
    `<details id="dt-N">` and the block carries the style rule that shows the
    `.du-N` spans (`_mark_uses`) while that entry is open."""
    if " § " not in citation:
        return ""
    where: dict = {}
    try:
        g = defterms.governing(conn, al, citation.split(" § ", 1)[1], text or "", as_of_date, spans=where)
    except sqlite3.Error:
        return ""
    if not g or not g.get("count"):
        return ""

    def pointer(inc: list) -> str:
        out = []
        for i in inc:
            if "outside_the_code" in i:
                out.append(f"<p>Defined by reference to {html.escape(i['outside_the_code'])} "
                           f"(outside the Code; not followed).</p>")
            elif "points_to" in i:
                out.append(f"<p>Points to {html.escape(i['points_to'])}: {html.escape(i.get('note', ''))}.</p>")
            else:
                out.append(f"<p>Incorporates <b>{_quoted_term(i['term'])}</b>, {_ndcc_cite_link(i['defined_in'])}:</p>"
                           f"<blockquote>{_deftext(i['definition'])}{' …' if i.get('definition_truncated') else ''}"
                           f"</blockquote>"
                           + (f"<p><b>Qualifier:</b> {html.escape(i['qualifier'])}</p>" if i.get("qualifier") else "")
                           + pointer(i.get("incorporates", [])))
        return "".join(out)

    items, lit = [], []
    for num, t in enumerate(g["terms"]):
        here = where.get(defterms.term_key(t["term"])) if not t.get("via") else None
        if here and uses is not None:
            uses[num] = here
            lit.append(num)
        bits = [f"<b>{_quoted_term(t['term'], text)}</b>"]
        if t.get("defined_in"):
            bits.append(f"{_ndcc_cite_link(t['defined_in'])} ({html.escape(t['reach'])}"
                        + (", implied" if t.get("reach_basis") == "implied" else "") + ")")
        if t.get("via"):
            bits.append(f"used in the definition of {_quoted_term(t['via'], text)}")
        elif t.get("uses_in_section"):
            n, h = t["uses_in_section"], t.get("hyphenated_uses", 0)
            use = f"{n} use{'s' if n != 1 else ''}"
            if h:
                use += (", as a hyphenated modifier" if h == n else f", {h} as a hyphenated modifier")
            bits.append(use)
        body = []
        if t.get("definition"):
            body.append(f"<blockquote>{_deftext(t['definition'])}"
                        f"{' …' if t.get('definition_truncated') else ''}</blockquote>")
        elif t.get("note"):
            body.append(f"<p>{html.escape(t['note'])}</p>")
        elif t.get("defined_in"):
            body.append("<p>Definition text not shown (the list is long); follow the link.</p>")
        if t.get("qualifier"):
            body.append(f"<p><b>Qualifier:</b> {html.escape(t['qualifier'])}</p>")
        if t.get("condition"):
            body.append(f"<p><b>Condition:</b> {html.escape(t['condition'])}</p>")
        body.append(pointer(t.get("incorporates", [])))
        for d in t.get("deemed", []):
            body.append(f"<p><b>Deemed</b> ({_ndcc_cite_link(d['provision'])}, {html.escape(d['reach'])}):</p>"
                        f"<blockquote>{_deftext(d['text'])}</blockquote>")
        if t.get("also_defined"):
            body.append("<p><b>Also defined</b> at a wider reach: " + "; ".join(
                f"{_ndcc_cite_link(o['defined_in'])} ({html.escape(o['reach'])})" for o in t["also_defined"]) + "</p>")
        items.append(f'<details class="defterm" id="dt-{num}"><summary>{" · ".join(bits)}</summary>'
                     f'<div class="defterm-body">{"".join(body)}</div></details>')
    # the tool's notes name its JSON fields; the page says the same in its own words
    page_notes = {
        "context_note": "A definition whose lead-in says \"unless the context otherwise requires\" (or the like) "
                        "yields where the context requires. This list matches words; it cannot tell whether the "
                        "context does. Each entry shows its qualifier.",
        "condition_note": "A \"Condition\" is a clause the definition carries between the term and the verb "
                          "(\"Park\", when prohibited, means ...). The definition holds only on that condition, "
                          "which a word match cannot test.",
        "deemed_note": "A \"Deemed\" line is a provision that puts something inside the term for a reach "
                       "covering this section. It is the more specific text and can displace the general "
                       "definition (City of Lincoln v. Johnston, 2012 ND 139, ¶¶ 9-10). Read both.",
        "nested_note": "An entry marked \"used in the definition of\" is listed because another listed "
                       "definition uses it, read as that definition's own section defines it. One level only.",
        "hyphen_note": "\"As a hyphenated modifier\" means the section prints the term with a hyphen between "
                       "its words (\"good-faith attempt\" for the defined term \"good faith\"). Whether the "
                       "definition governs the modifier is for the reader.",
    }
    notes = [g["scope_note"]] + [page_notes[k] for k in page_notes if k in g]
    if g.get("nested_not_shown"):
        notes.append("Also used by a listed definition, not shown: " + ", ".join(g["nested_not_shown"]) + ".")
    when = f" Each is shown as it read on {html.escape(as_of_date)}." if as_of_date else ""
    # one rule a page: the uses of a term are shown while its entry is open
    style = ("<style>" + ",".join(f"body:has(#dt-{n}[open]) .du-{n}" for n in lit)
             + "{background:var(--du-bg);border-bottom:2px solid var(--du-line);"
               "border-radius:2px;padding:0 .1em}</style>") if lit else ""
    return (f'{style}<h2 id="defined-terms">Defined terms</h2>'
            f'<aside class="date-note" aria-label="About the defined terms">'
            f'<span class="date-note-label">Editorial aid, not part of the statute</span>'
            f"<p>Terms this section uses that the Code defines elsewhere in terms that suggest application "
            f"here. Open a term for its text.{when}</p></aside>"
            f'<div class="defterms">{"".join(items)}</div>'
            f'<details class="defterm-notes"><summary>How to read this list</summary>'
            + "".join(f"<p>{html.escape(n)}</p>" for n in notes) + "</details>")


def _prov_page(request: Request, name: str, citation: str, canon: str,
               official_fn) -> Response:
    """Phase B provision page (PLAN-web-interface §4.2) — version text
    with ?as_of handling, effective window, amendment history,
    xref/construing counts linked to subpages. Thin wrappers over corpus
    queries; 404s when the corpus DB is not installed. ``official_fn``
    maps the selected version row to the footer official-source URL."""
    conn = _conn()
    try:
        try:
            attached = corpus.attach_corpora(conn, read_only=True)
        except sqlite3.Error:
            attached = []
        if name not in attached:        # corpus NAMES, not ATTACH aliases
            return _not_found(request, citation)
        al = corpus.CORPORA[name]["alias"]
        prov = _find_provision(conn, al, name, citation)
        if not prov:
            return _not_found(request, citation)
        # a cite_key hit can spell the citation differently from the URL
        # ('/rule/ndrcivp/tableb' -> 'N.D.R.Civ.P. Table B'); the corpus's own
        # spelling governs the heading, the counts, and rel=canonical.
        citation = prov["citation"]
        canon = _prov_url(name, citation) or canon
        versions = conn.execute(
            f"""SELECT id, effective_start, effective_end,
                       source_authority, source_url
                       {corpus.stage2_select_cols(conn, al)}
               FROM {al}.provision_versions WHERE provision_id=?
               ORDER BY effective_start""", (prov["id"],)).fetchall()
        if not versions:
            return _not_found(request, citation)
        as_of = request.query_params.get("as_of", "")
        ver = None
        as_of_note = ""
        if as_of and not _is_iso_date(as_of):
            as_of_note = (f"The date asked for, {as_of[:40]}, is not a date in the form "
                          "YYYY-MM-DD. This is the current text.")
            as_of = ""
        if as_of:
            for v in versions:
                if (v["effective_start"] or "") <= as_of and \
                        (v["effective_end"] is None
                         or as_of < v["effective_end"]):
                    ver = v
                    break
        if ver is None and as_of:
            # No version held covers the date. Before the first one this is a
            # gap in what was captured: serve the earliest, as lookup_authority
            # does. Otherwise nothing was in force. Either way, say so.
            first = versions[0]
            if first["effective_start"] and as_of < first["effective_start"]:
                ver = first
                as_of_note = corpus.capture_gap_warning(
                    name, as_of, first["effective_start"],
                    conn.execute(f"SELECT text_content FROM {al}.provision_versions "
                                 "WHERE id=?", (first["id"],)).fetchone()[0])
            else:
                as_of_note = (f"No version of {citation} held here was in force on {as_of}. "
                              "The text below is not the text for that date.")
        if ver is None:
            # the row in force today is current_version_id, not the open row:
            # a posted future version is open and not yet the law (Stage 2
            # rulings 23–24); a future-only section's cvid is its future row
            cvid = prov["current_version_id"]
            ver = (next((v for v in versions if v["id"] == cvid), None)
                   or next((v for v in versions if v["effective_end"] is None),
                           versions[-1]))
        # (a seed with no cvid — cvid_integrity forbids it in a shipped DB — falls
        # back to the open row, as before the posted-version rows existed)
        is_cur = ver["id"] == (prov["current_version_id"]
                               if prov["current_version_id"] is not None
                               else next((v["id"] for v in versions if v["effective_end"] is None), None))
        today_iso = date.today().isoformat()
        text = conn.execute(
            f"SELECT text_content FROM {al}.provision_versions "
            "WHERE id=?", (ver["id"],)).fetchone()[0]
        construing = _construing_count(conn, citation)
        try:
            xrefs_out = conn.execute(
                f"SELECT COUNT(DISTINCT to_citation) FROM {al}.provision_xrefs "
                "WHERE version_id=?", (ver["id"],)).fetchone()[0]
        except sqlite3.OperationalError:
            xrefs_out = 0
        regs_n = (_regs_count(conn, attached, citation)
                  if name == "ndcc" else 0)

        # A NULL start is the court's own gap: its version table dates the
        # page 01/01/0001 (45 rules as of 2026-08-30; CLERK-ERRATA.md).
        start = ver["effective_start"] or "date not published by the court"
        window = f"effective {start} – {ver['effective_end'] or 'current'}"
        # The N.D.C.C. version is dated by the export, not by the act that
        # wrote its words: say which act did and when (current text only).
        since = ""
        if name == "ndcc" and is_cur:
            stamp = current_since.fetch(conn, al, prov["id"])
            window = _ndcc_current_window(ver, stamp)
            line = current_since.sentence(stamp)
            if line:
                since = f'<p class="current-since">{html.escape(line)}</p>'
        meta = [f"<b>{html.escape(window)}</b>"]
        if prov["status"] != "active":
            meta.append(f"<b>Status</b> {html.escape(prov['status'])}")
        if as_of_note:
            since += f'<p class="date-warning">{html.escape(as_of_note)}</p>'
        # Stage 2 derived DB: an estimated or floored date carries its warning
        date_warning = corpus.version_date_warning(ver)
        if date_warning:
            since += f'<p class="date-warning">{html.escape(date_warning)}</p>'
        # A court rule whose date, status or kind is our reading and not the
        # court's page says so on the page, not only in the History table
        # (which a one-version rule does not have).
        editor = (rule_notes.editor_note_of(ver["source_authority"])
                  if name == "rule" else None)
        if editor:
            since += f'<p class="date-warning">{html.escape(editor)}</p>'
        since = _date_note(since)
        history = ""
        if len(versions) > 1:
            # The authority column is the note's slice for the version's
            # date (several paragraphs, markdown links): show the first
            # paragraph, links reduced to their text, the rest on hover; the
            # whole note is printed below the table (2026-11-04).
            def _auth_td(v):
                short, full = rule_notes.authority_cell(v["source_authority"])
                title = f' title="{html.escape(full, quote=True)}"' if full != short else ""
                return f"<td{title}>{html.escape(short)}</td>"
            hrows = "".join(
                f"<tr><td>{html.escape(v['effective_start'] or '?')}</td>"
                f"<td>{html.escape(v['effective_end'] or 'current')}</td>"
                f"{_auth_td(v)}</tr>"
                for v in versions)
            history = (f"<h2>History</h2><table class=\"meta\">"
                       f"<tr><th>from</th><th>to</th><th>authority</th>"
                       f"</tr>{hrows}</table>")
        # Court rules: the court's cumulative explanatory note, verbatim,
        # after the history (it is one document for every version).
        note_html = ""
        if name == "rule":
            note = rule_notes.fetch_text(conn, al, prov["id"])
            if note and note["text_content"]:
                note_html = _render_explanatory_note(note)
        rule_split = corpus.split_rule_citation(citation) if name == "rule" \
            else None
        def _paras(t):
            return web_templates.render_provision_body(
                t, anchors=(name == "rule"),
                set_slug=rule_split[0] if rule_split else None,
                resolve_ref=_intra_set_url if name == "rule" else None,
                self_url=canon if name == "rule" else None,
                unwrap=(name == "admin"))
        # The export prints every pending version of an N.D.C.C. section in
        # one text (JT 2026-11-07): cut it at each repeated catchline + note
        # and head each later version with what its note means.
        blocks = posted_text.split_versions(text, prov["heading"]) \
            if name in corpus.NUMBERED_CODES and is_cur else None
        defterms_html = ""
        if name == "ndcc":
            # the definitions in force on the date the page shows: the date
            # asked when a version covers it, else today (the page then shows
            # the current text)
            dated = (bool(as_of)
                     and (ver["effective_start"] or "") <= as_of
                     and (ver["effective_end"] is None or as_of < ver["effective_end"]))
            in_force = blocks[0]["text"] if blocks and len(blocks) > 1 else text
            term_uses: dict = {}
            defs_date = corpus.definitions_date(ver, as_of) if dated else None
            defterms_html = _defined_terms_html(conn, al, citation, in_force, defs_date, term_uses)
            if defterms_html and dated and defs_date != as_of:
                defterms_html = ('<p class="date-warning">The definitions below are those held for January 1, 1997; '
                                 'few are held for an earlier date.</p>' + defterms_html)
            if term_uses:
                # the text in force carries a span on each use of a listed term
                # (the later posted versions, rendered by the same call, do not)
                _plain = _paras
                def _paras(t, _plain=_plain, _text=in_force, _uses=term_uses):
                    return _mark_uses(_plain, t, _uses) if t == _text else _plain(t)
        if blocks and len(blocks) > 1:
            paras = web_templates.render_posted_blocks(blocks, _paras)
        else:
            # Stage 2 derived DB (rulings 23–26): the posted future versions are
            # their own rows; show them beneath the text in force the way the
            # export prints them, each under its note
            future = [v for v in versions
                      if is_cur and not as_of and v["id"] != ver["id"]
                      and (v["effective_start"] or "") > today_iso] \
                if name in corpus.NUMBERED_CODES else []
            if future:
                fb = [{"note": posted_text.heading_note(prov["heading"]), "header": None, "text": text}]
                for v in future:
                    frow = conn.execute(
                        f"SELECT text_content, loader_flags FROM {al}.provision_versions WHERE id=?",
                        (v["id"],)).fetchone()
                    note = posted_text.flag_note(frow["loader_flags"])
                    fb.append({"note": note, "text": frow["text_content"],
                               "header": posted_text.posted_header(prov["heading"], note) if note else None})
                paras = web_templates.render_posted_blocks(fb, _paras)
            else:
                paras = _paras(text)
        # Section-to-section browse, numbered codes only. The links are bare
        # (no ?as_of) and the sequence is not filtered by date: neither code
        # records when a section came into existence — every N.D.C.C. section
        # has one version dated 2025-07-01, the snapshot date — so a date
        # filter would empty the N.D.C.C. sequence for any earlier as_of. A
        # neighbor with no version in force on a date would in any case show
        # its current version, exactly as this page does.
        pager = ""
        if name in corpus.NUMBERED_CODES:
            prev, nxt = _section_neighbors(name, citation)
            pager = web_templates.browse_nav(_section_nav_entry(name, prev),
                                             _section_nav_entry(name, nxt))
        reloc_banner, reloc_formerly = (_relocation_html(conn, al, citation, as_of, ver)
                                        if name == "ndcc" else ("", ""))
        body = f"""
<p class="meta">{' · '.join(meta)}</p>
{pager}
{reloc_banner}
<div class="prov">{paras}</div>
<div class="counts">
  Construed by <a href="{canon}/construing">{construing} opinion{'s' if construing != 1 else ''}</a>
  · <a href="{canon}/xrefs">{xrefs_out} cross-reference{'s' if xrefs_out != 1 else ''}</a>{web_templates.regs_count_link(canon, regs_n)}
</div>
{reloc_formerly}
{defterms_html}
{since}
{history}
{note_html}
"""
        heading = prov["heading"]
        if rule_split:
            # 'N.D.R.Ct. Appendix A — APPENDIX A. SUMMONS …' reads twice;
            # drop the heading's designator where it repeats the number
            heading = web_templates.dedup_designator(rule_split[1], heading)
        h1 = citation + (f" — {heading}" if heading else "")
        return _html(request, web_templates.page(
            citation, body, h1=h1, official_url=official_fn(ver),
            canonical=canon))
    finally:
        conn.close()


def _chapter_official(entry: dict) -> str:
    return entry.get("source_url") or _chapter_official_url(entry["corpus"],
                                                            entry["num"])


def _chapter_section_rows(conn, entry: dict) -> list[dict]:
    prefix = corpus.NUMBERED_CODES[entry["corpus"]][0]
    out = []
    for r in _chapter_sections(conn, entry):
        num = r["citation"][len(prefix):]
        out.append({"num": num, "citation": r["citation"],
                    "url": _prov_url(entry["corpus"], r["citation"]) or "#",
                    "heading": r["heading"], "status": r["status"]})
    return out


def _chapter_referenced_by(conn, attached, citation: str) -> list[tuple[str, str]]:
    """(corpus, citation) of every provision whose current version cites this
    chapter. A chapter has no text of its own, so unlike a section page there
    is no 'references out' half — only what points at it."""
    out: list[tuple[str, str]] = []
    for name in attached:
        al = corpus.CORPORA[name]["alias"]
        try:
            rows = conn.execute(
                f"""SELECT DISTINCT p.corpus, p.citation
                    FROM {al}.provision_xrefs x
                    JOIN {al}.provisions p ON p.id = x.provision_id
                    JOIN {al}.provision_versions v
                         ON v.id = x.version_id AND {corpus.in_force_now('v')}
                    WHERE x.to_citation = ?""", (citation,)).fetchall()
        except sqlite3.OperationalError:
            continue
        out += [(r["corpus"], r["citation"]) for r in rows]
    out.sort(key=lambda t: _natkey(t[1]))
    return out


# ---------------------------------------------------------------------------
# Implementing regulations — statute -> the N.D.A.C. rules under it
# ---------------------------------------------------------------------------
# Every N.D.A.C. section closes with the agency's own "Law Implemented" and
# "General Authority" notes; xref_extract stores them as roles on the edge.
# Read from the statute's side they answer "which rules carry this out".
# The relation is the AGENCY'S STATEMENT, never a finding that the statute
# delegates anything, and every page that shows it says so.
_REG_ROLES = ("implemented", "authority")


def _regs_where(citation: str) -> tuple[str, list] | None:
    """SQL condition on ``x.to_cite_key`` for the edges that name an N.D.C.C.
    section, or a chapter or any section of it. A chapter's sections are a key
    RANGE ('ndcc 38-22-' up to 'ndcc 38-22.'): '-' sorts just below '.', so
    the range holds 38-22-01 and not 38-22.1-01, and stays on the index."""
    key = corpus.cite_key(citation)
    if citation.startswith("N.D.C.C. ch. "):
        sec = "ndcc " + citation[len("N.D.C.C. ch. "):] + "-"
        return ("(x.to_cite_key = ? OR (x.to_cite_key >= ? AND x.to_cite_key < ?))",
                [key, sec, sec[:-1] + "."])
    if citation.startswith("N.D.C.C. § "):
        return "x.to_cite_key = ?", [key]
    return None


def _regs_available(conn, attached) -> bool:
    return "admin" in attached and corpus.xrefs_have_role(
        conn, corpus.CORPORA["admin"]["alias"])


def _regs_count(conn, attached, citation: str) -> int:
    """N.D.A.C. sections in force whose Law Implemented note names this."""
    cond = _regs_where(citation)
    if cond is None or not _regs_available(conn, attached):
        return 0
    al = corpus.CORPORA["admin"]["alias"]
    return conn.execute(
        f"""SELECT COUNT(DISTINCT x.provision_id)
            FROM {al}.provision_xrefs x
            JOIN {al}.provisions p ON p.id = x.provision_id AND p.status = 'active'
            JOIN {al}.provision_versions v
                 ON v.id = x.version_id AND {corpus.in_force_now('v')}
            WHERE x.to_corpus = 'ndcc' AND x.role = 'implemented'
              AND {cond[0]}""", cond[1]).fetchone()[0]


def _implementing_regs(conn, attached, citation: str) -> dict[str, list[dict]]:
    """The N.D.A.C. rules under an N.D.C.C. chapter or section, by role and
    rolled up by N.D.A.C. chapter: {'implemented': [...], 'authority': [...]}.

    Each group: num, citation, heading, url, total (active sections in that
    N.D.A.C. chapter) and sections — dicts with citation, url, heading and
    ``via``, the targets its note names ('N.D.C.C. ch. 38-22')."""
    out: dict[str, list[dict]] = {r: [] for r in _REG_ROLES}
    cond = _regs_where(citation)
    if cond is None or not _regs_available(conn, attached):
        return out
    al = corpus.CORPORA["admin"]["alias"]
    rows = conn.execute(
        f"""SELECT DISTINCT p.citation, p.heading, x.role, x.to_citation
            FROM {al}.provision_xrefs x
            JOIN {al}.provisions p ON p.id = x.provision_id AND p.status = 'active'
            JOIN {al}.provision_versions v
                 ON v.id = x.version_id AND {corpus.in_force_now('v')}
            WHERE x.to_corpus = 'ndcc' AND x.role IN ('implemented', 'authority')
              AND {cond[0]}""", cond[1]).fetchall()
    prefix = corpus.NUMBERED_CODES["admin"][0]
    by: dict[tuple[str, str], dict[str, dict]] = {}
    for r in rows:
        num = r["citation"][len(prefix):].rsplit("-", 1)[0]
        sec = by.setdefault((r["role"], num), {}).setdefault(
            r["citation"], {"citation": r["citation"],
                            "url": _prov_url("admin", r["citation"]) or "#",
                            "heading": r["heading"], "via": []})
        sec["via"].append(r["to_citation"])
    totals: dict[str, int] = {}
    for (role, num), secs in by.items():
        if num not in totals:
            totals[num] = conn.execute(
                f"""SELECT COUNT(*) FROM {al}.provisions
                    WHERE corpus = 'admin' AND status = 'active'
                      AND cite_key >= ? AND cite_key < ?""",
                (f"ndac {num}-", f"ndac {num}.")).fetchone()[0]
        entry = _chapter_entry("admin", num) or {}
        out[role].append({
            "num": num, "citation": f"N.D.A.C. ch. {num}",
            "heading": entry.get("heading"),
            "url": _chapter_url("admin", num), "total": totals[num],
            "sections": sorted(
                ({**s, "via": sorted(set(s["via"]), key=_natkey)}
                 for s in secs.values()),
                key=lambda s: _natkey(s["citation"]))})
    for role in out:
        out[role].sort(key=lambda g: _natkey(g["num"]))
    return out


def _chapter_implements(conn, attached, entry: dict) -> dict[str, list[tuple[str, str, int]]]:
    """The reverse, for an N.D.A.C. chapter page: what its sections' notes
    name, as {'implemented': [(corpus, citation, n_sections), ...], ...},
    most-named first."""
    out: dict[str, list] = {r: [] for r in _REG_ROLES}
    if entry["corpus"] != "admin" or not _regs_available(conn, attached):
        return out
    al = corpus.CORPORA["admin"]["alias"]
    num = entry["num"]
    rows = conn.execute(
        f"""SELECT x.role, x.to_corpus, x.to_citation,
                   COUNT(DISTINCT x.provision_id) AS n
            FROM {al}.provision_xrefs x
            JOIN {al}.provisions p ON p.id = x.provision_id AND p.status = 'active'
            JOIN {al}.provision_versions v
                 ON v.id = x.version_id AND {corpus.in_force_now('v')}
            WHERE x.role IN ('implemented', 'authority')
              AND p.cite_key >= ? AND p.cite_key < ?
            GROUP BY x.role, x.to_corpus, x.to_citation""",
        (f"ndac {num}-", f"ndac {num}.")).fetchall()
    for r in rows:
        out[r["role"]].append((r["to_corpus"], r["to_citation"], r["n"]))
    for role in out:
        out[role].sort(key=lambda t: (-t[2], _natkey(t[1])))
    return out


def _regs_page(request: Request, conn, attached, citation: str, canon: str,
               official_url: str) -> Response:
    """{canon}/regs — every N.D.A.C. section whose notes name the statute."""
    regs = _implementing_regs(conn, attached, citation)
    back = (f'<p class="meta"><a href="{canon}">'
            f"← {html.escape(citation)}</a></p>")
    title = f"Implementing regulations — {citation}"
    return _html(request, web_templates.page(
        title, back + web_templates.render_regs(regs, citation, full=True),
        h1=title, official_url=official_url, canonical=f"{canon}/regs"))


def _chapter_nav_entry(e: dict | None) -> dict | None:
    return None if e is None else {"num": e["num"],
                                   "url": _chapter_url(e["corpus"], e["num"])}


# ---------------------------------------------------------------------------
# corpus index pages — PLAN-web-interface.md §6 as amended 2026-11-20
# (Phase 1: /const, /ndcc, /ndac and their title pages, /jeac; /rules is
# older). The opinion, AG and session-law indexes are Phase 2.
# ---------------------------------------------------------------------------

_CODE_KIND = {"ndcc": "ndcc", "admin": "ndac"}
_KIND_CODE = {v: k for k, v in _CODE_KIND.items()}
_CODE_NAMES = {"ndcc": ("North Dakota Century Code", "N.D.C.C."),
               "admin": ("North Dakota Administrative Code", "N.D.A.C.")}

# Article titles of the current numbering, from the Legislative Council's
# table of contents (https://ndlegis.gov/constitution, read 2026-11-20). The
# corpus stores sections only; no table carries the article names.
_CONST_ARTICLE_TITLES = {
    "I": "Declaration of Rights",
    "II": "Elective Franchise",
    "III": "Powers Reserved to the People",
    "IV": "Legislative Branch",
    "V": "Executive Branch",
    "VI": "Judicial Branch",
    "VII": "Political Subdivisions",
    "VIII": "Education",
    "IX": "Trust Lands",
    "X": "Finance and Public Debt",
    "XI": "General Provisions",
    "XII": "Corporations Other Than Municipal",
    "XIII": "Compact with the United States",
    "XIV": "Ethics",
    "XV": "Term Limits",
    "XVI": "Congressional Age Limits",
}
_ROMAN_VALUES = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100}


def _roman_int(s: str) -> int:
    vals = [_ROMAN_VALUES.get(c, 0) for c in s.upper()]
    return sum(-v if i + 1 < len(vals) and v < vals[i + 1] else v
               for i, v in enumerate(vals))


def _title_key(num: str) -> str:
    """'04.1' and '4.1' are the same title, as '09-03' and '9-03' are the
    same chapter."""
    return ".".join(str(int(p)) if _is_num(p) else p.lower()
                    for p in num.split("."))


def _title_url(corpus_name: str, num: str) -> str:
    return f"/{_CODE_KIND[corpus_name]}/{quote(num)}"


def _code_titles(corpus_name: str) -> list[dict]:
    """The code's titles in code order, each with its chapters (from the
    chapter index, so repealed-whole chapters count)."""
    titles: dict[str, dict] = {}
    for e in _chapter_index()["order"].get(corpus_name, []):
        if not e["title_num"]:
            continue
        t = titles.setdefault(_title_key(e["title_num"]),
                              {"num": e["title_num"], "name": e["title_name"],
                               "chapters": []})
        t["chapters"].append(e)
    # numeric title order ('4' < '4.1' < '12' < '12.1'), whatever seq says
    return sorted(titles.values(), key=lambda t: _natkey(t["num"]))


def _code_titles_page(request: Request, corpus_name: str) -> Response:
    """/ndcc, /ndac: every title, linking its chapter list."""
    kind = _CODE_KIND[corpus_name]
    titles = _code_titles(corpus_name)
    if not titles:
        return _not_found(request, kind)
    rows = [{"num": t["num"], "url": _title_url(corpus_name, t["num"]),
             "name": t["name"], "chapters": len(t["chapters"]),
             "active": sum(1 for c in t["chapters"]
                           if c["status"] == "active")}
            for t in titles]
    name, abbrev = _CODE_NAMES[corpus_name]
    intro = (f"Cited as <strong>{abbrev}</strong> Each title lists its "
             "chapters; each chapter, its sections. Chapters no longer in "
             "force are listed with their status.")
    return _html(request, web_templates.page(
        name, web_templates.render_code_titles(intro, rows), h1=name,
        official_url=web_templates.OFFICIAL_FALLBACK[kind],
        canonical=f"/{kind}"))


def _code_title_page(request: Request, corpus_name: str,
                     num: str) -> Response | None:
    """/ndcc/{title}, /ndac/{title}: one title's chapters, or None when the
    code has no such title (the caller falls through to its 404)."""
    titles = _code_titles(corpus_name)
    key = _title_key(num)
    i = next((i for i, t in enumerate(titles)
              if _title_key(t["num"]) == key), None)
    if i is None:
        return None
    t = titles[i]
    canon = _title_url(corpus_name, t["num"])
    if request.url.path != canon:
        return _redirect(canon)          # '/ndcc/04.1' -> '/ndcc/4.1'
    groups: list[tuple[str | None, list[dict]]] = []
    for e in t["chapters"]:
        label = None
        if e["parent_num"]:
            label = f'Article {e["parent_num"]}'
            if e["parent_name"]:
                label += f' — {e["parent_name"]}'
        if not groups or groups[-1][0] != label:
            groups.append((label, []))
        groups[-1][1].append({"num": e["num"],
                              "url": _chapter_url(corpus_name, e["num"]),
                              "heading": e["heading"], "status": e["status"]})

    def nav(j):
        if 0 <= j < len(titles):
            return {"num": f'Title {titles[j]["num"]}',
                    "url": _title_url(corpus_name, titles[j]["num"])}
        return None

    name, abbrev = _CODE_NAMES[corpus_name]
    h1 = f'{abbrev} Title {t["num"]}' + (f' — {t["name"]}' if t["name"]
                                          else "")
    body = web_templates.render_code_title(
        groups, up=(f"/{_CODE_KIND[corpus_name]}", f"{name}: all titles"),
        prev=nav(i - 1), nxt=nav(i + 1))
    return _html(request, web_templates.page(
        f'{abbrev} Title {t["num"]}', body, h1=h1,
        official_url=web_templates.OFFICIAL_FALLBACK[_CODE_KIND[corpus_name]],
        canonical=canon))


def _const_index_page(request: Request) -> Response:
    """/const: every section of the current numbering, by article. The 1889
    numbering's sections keep their own pages, reached by citation."""
    conn = _conn()
    try:
        try:
            attached = corpus.attach_corpora(conn, read_only=True)
        except sqlite3.Error:
            attached = []
        if "const" not in attached:
            return _not_found(request, "const")
        al = corpus.CORPORA["const"]["alias"]
        rows = conn.execute(
            f"SELECT citation, heading, status FROM {al}.provisions "
            "WHERE corpus = 'const'").fetchall()
    finally:
        conn.close()
    arts: dict[str, list[dict]] = {}
    preamble = None
    for r in rows:
        m = _CONST_CITE.match(r["citation"])
        if m:
            heading, status = r["heading"], r["status"]
            # a repealed section's stored heading is the bare word, which
            # the status tag already says
            if status != "active" and (heading or "").strip().lower() \
                    == "repealed":
                heading = None
            arts.setdefault(m.group(1).upper(), []).append(
                {"num": m.group(2), "heading": heading, "status": status,
                 "url": _prov_url("const", r["citation"]) or "#"})
        elif r["citation"] == "N.D. Const. pmbl.":
            preamble = _prov_url("const", r["citation"])
    if not arts:
        return _not_found(request, "const")
    articles = [{"roman": roman, "title": _CONST_ARTICLE_TITLES.get(roman),
                 "sections": sorted(secs, key=lambda s: _natkey(s["num"]))}
                for roman, secs in sorted(arts.items(),
                                          key=lambda kv: _roman_int(kv[0]))]
    title = "Constitution of North Dakota"
    return _html(request, web_templates.page(
        title, web_templates.render_const_index(articles, preamble),
        h1=title, official_url=web_templates.OFFICIAL_FALLBACK["const"],
        canonical="/const"))


def _jeac_number_key(num: str) -> tuple:
    """'2019-3' -> (2019, 3); the 1990s numbers carry two-digit years."""
    parts = num.split("-")
    year = int(parts[0]) if parts[0].isdigit() else 0
    if year < 100:
        year += 1900 if year >= 50 else 2000
    seq = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 0
    return (year, seq)


def _jeac_index_page(request: Request) -> Response:
    """/jeac: every committee opinion that has a page, newest first."""
    from . import jeac_corpus
    conn = _conn()
    try:
        if not jeac_corpus.attach_jeac(conn, read_only=True):
            return _not_found(request, "jeac")
        rows = conn.execute("SELECT * FROM jeac.jeac_opinions").fetchall()
    finally:
        conn.close()
    # only what /jeac/{number} will serve: it 404s an opinion with no text
    items = [{"num": r["opinion_number"],
              "url": f"/jeac/{quote(r['opinion_number'])}",
              "digest": r["digest"] if "digest" in r.keys() else None}
             for r in rows if r["text_content"]]
    if not items:
        return _not_found(request, "jeac")
    items.sort(key=lambda d: _jeac_number_key(d["num"]), reverse=True)
    title = "Judicial Ethics Advisory Committee Opinions"
    return _html(request, web_templates.page(
        title, web_templates.render_jeac_index(items), h1=title,
        official_url=web_templates.OFFICIAL_FALLBACK["jeac"],
        canonical="/jeac"))


# AG opinion numbers carry their year: '2015-O-04', '94-L-199', '71-461',
# and the advisory letters' MMDDYY-Name form ('031490-Koppy_0'). Used only to
# file the few opinions with no recorded date under a year; never displayed
# as a date.
_AG_ADVISORY_NUM = re.compile(r"^\d{4}(\d{2})-")
_AG_YEAR_NUM = re.compile(r"^(\d{4}|\d{2})-")
_YEAR_TOKEN = re.compile(r"^\d{4}$")


def _ag_year(date_issued: str | None, number: str) -> int | None:
    if date_issued and date_issued[:4].isdigit():
        return int(date_issued[:4])
    m = _AG_ADVISORY_NUM.match(number) or _AG_YEAR_NUM.match(number)
    if not m:
        return None
    yy = int(m.group(1))
    if yy >= 1000:
        return yy
    return 1900 + yy if yy >= 42 else 2000 + yy     # the series opens 1942


def _ag_by_year() -> dict[int, list[dict]] | None:
    """Every AG opinion that has a page, by year; None without the corpus.
    An opinion with no text is left out: /ag/{number} 404s it."""
    from . import ag_corpus
    conn = _conn()
    try:
        if not ag_corpus.attach_ag(conn, read_only=True):
            return None
        rows = conn.execute(
            "SELECT * FROM ag.ag_opinions WHERE text_content IS NOT NULL "
            "AND text_content != ''").fetchall()
    finally:
        conn.close()
    years: dict[int, list[dict]] = {}
    for r in rows:
        keys = r.keys()
        y = _ag_year(r["date_issued"], r["opinion_number"])
        if y is None:
            continue
        years.setdefault(y, []).append({
            "num": r["opinion_number"],
            "url": f"/ag/{quote(r['opinion_number'])}",
            "date": r["date_issued"] or None,
            "issued_to": r["issued_to"] if "issued_to" in keys else None,
            "type": r["opinion_type"] if "opinion_type" in keys else None})
    return years


def _ag_years_page(request: Request) -> Response:
    """/ag: every year, newest first, with its count."""
    years = _ag_by_year()
    if not years:
        return _not_found(request, "ag")
    rows = [{"year": y, "url": f"/ag/{y}", "count": len(years[y])}
            for y in sorted(years, reverse=True)]
    title = "Attorney General Opinions"
    return _html(request, web_templates.page(
        title, web_templates.render_ag_years(rows), h1=title,
        official_url=web_templates.OFFICIAL_FALLBACK["ag"], canonical="/ag"))


def _ag_year_page(request: Request, year: int) -> Response:
    """/ag/{year}: the year's opinions, by date then number."""
    years = _ag_by_year()
    if not years or year not in years:
        return _not_found(request, f"ag/{year}")
    rows = sorted(years[year],
                  key=lambda r: (r["date"] or "9999", _natkey(r["num"])))
    order = sorted(years)
    i = order.index(year)

    def nav(j):
        return ({"num": str(order[j]), "url": f"/ag/{order[j]}"}
                if 0 <= j < len(order) else None)

    title = f"Attorney General Opinions, {year}"
    return _html(request, web_templates.page(
        title, web_templates.render_ag_year(rows, prev=nav(i - 1),
                                            nxt=nav(i + 1)),
        h1=title, official_url=web_templates.OFFICIAL_FALLBACK["ag"],
        canonical=f"/ag/{year}"))


def _chapter_page(request: Request, entry: dict) -> Response:
    """A chapter index: its sections, its place in the code, and the two
    counts that make it a research page rather than a table of contents."""
    canon = _chapter_url(entry["corpus"], entry["num"])
    conn = _conn()
    try:
        try:
            attached = corpus.attach_corpora(conn, read_only=True)
        except sqlite3.Error:
            attached = []
        if entry["corpus"] not in attached:
            return _not_found(request, entry["citation"])
        sections = _chapter_section_rows(conn, entry)
        prev, nxt = _chapter_neighbors(entry)
        body = web_templates.render_chapter_index(
            entry, sections,
            prev=_chapter_nav_entry(prev), nxt=_chapter_nav_entry(nxt),
            construing=_construing_count(conn, entry["citation"]),
            referenced_by=len(_chapter_referenced_by(
                conn, attached, entry["citation"])),
            regs=(_implementing_regs(conn, attached, entry["citation"])
                  if entry["corpus"] == "ndcc" else None),
            implements=_chapter_implements(conn, attached, entry),
            prov_link=_prov_link,
            canon=canon,
            title_url=(_title_url(entry["corpus"], entry["title_num"])
                       if entry.get("title_num") else None))
        h1 = entry["citation"] + (f" — {entry['heading']}"
                                  if entry["heading"] else "")
        return _html(request, web_templates.page(
            entry["citation"], body, h1=h1,
            official_url=_chapter_official(entry), canonical=canon))
    finally:
        conn.close()


def _chapter_text_page(request: Request, entry: dict) -> Response:
    """{chapter}/text — every section's current text, in order.

    A sibling of the index rather than the chapter page itself: the median
    chapter is 9 KB but the largest is 341 KB (ch. 10-19.1, the Business
    Corporation Act), and the index is what a reader scanning for a section
    wants. Whoever asks for the whole chapter gets the whole chapter.
    """
    canon = _chapter_url(entry["corpus"], entry["num"])
    conn = _conn()
    try:
        try:
            attached = corpus.attach_corpora(conn, read_only=True)
        except sqlite3.Error:
            attached = []
        if entry["corpus"] not in attached:
            return _not_found(request, entry["citation"])
        al = corpus.CORPORA[entry["corpus"]]["alias"]
        sections = _chapter_section_rows(conn, entry)
        if not sections:
            return _not_found(request, f"{entry['citation']}/text")
        for sec in sections:
            row = conn.execute(
                f"""SELECT v.text_content FROM {al}.provisions p
                    JOIN {al}.provision_versions v ON v.id = p.current_version_id
                    WHERE p.corpus=? AND p.citation=?""",
                (entry["corpus"], sec["citation"])).fetchone()
            sec["body"] = web_templates.render_provision_body(
                row["text_content"] if row else "",
                unwrap=(entry["corpus"] == "admin"))
            sec["anchor"] = "s" + sec["num"]
        title = f"{entry['citation']} — full text"
        body = web_templates.render_chapter_text(entry, sections, canon=canon)
        return _html(request, web_templates.page(
            title, body, h1=title, official_url=_chapter_official(entry),
            canonical=f"{canon}/text"))
    finally:
        conn.close()


def _chapter_sub(request: Request, entry: dict, sub: str) -> Response:
    """{chapter}/construing (opinions citing the chapter by name),
    {chapter}/xrefs (provisions that cite it) and, for an N.D.C.C. chapter,
    {chapter}/regs (the N.D.A.C. rules whose notes name it)."""
    if sub == "text":
        return _chapter_text_page(request, entry)
    if sub not in ("construing", "xrefs") and not (
            sub == "regs" and entry["corpus"] == "ndcc"):
        return _not_found(request, f"{entry['citation']}/{sub}")
    canon = _chapter_url(entry["corpus"], entry["num"])
    citation = entry["citation"]
    conn = _conn()
    try:
        try:
            attached = corpus.attach_corpora(conn, read_only=True)
        except sqlite3.Error:
            attached = []
        if sub == "regs":
            return _regs_page(request, conn, attached, citation, canon,
                              _chapter_official(entry))
        back = (f'<p class="meta"><a href="{canon}">'
                f"← {html.escape(citation)}</a></p>")
        if sub == "construing":
            total = _construing_count(conn, citation)
            pages = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)
            try:
                pageno = int(request.query_params.get("page", "1"))
            except ValueError:
                pageno = 0
            if not (1 <= pageno <= pages):
                return _not_found(request, f"{citation} construing page")
            cond, params = _construing_cond(citation, "tc.normalized")
            oids = [r[0] for r in conn.execute(
                f"""SELECT DISTINCT tc.opinion_id FROM text_citations tc
                    JOIN opinions o ON o.id = tc.opinion_id
                    WHERE {cond}
                    ORDER BY o.date_filed DESC, o.id
                    LIMIT ? OFFSET ?""",
                (*params, PAGE_SIZE, (pageno - 1) * PAGE_SIZE))]
            pager = ""
            if pages > 1:
                bits = []
                if pageno > 1:
                    bits.append(f'<a href="{canon}/construing'
                                f'?page={pageno-1}">← newer</a>')
                bits.append(f"page {pageno} of {pages}")
                if pageno < pages:
                    bits.append(f'<a href="{canon}/construing'
                                f'?page={pageno+1}">older →</a>')
                pager = f'<p class="pager">{" · ".join(bits)}</p>'
            body = (back + f'<p class="meta">{total} total — opinions citing '
                    'this chapter as a whole; an opinion citing only one of '
                    'its sections is listed on that section\'s page.</p>'
                    + _link_list(conn, oids) + pager)
            title = f"Opinions construing {citation}"
        else:
            items = "".join(
                f"<li>{_prov_link(c, cite)}</li>"
                for c, cite in _chapter_referenced_by(conn, attached, citation))
            body = (back + "<h2>Referenced by</h2>"
                    + (f'<ul class="candidates">{items}</ul>' if items
                       else '<p class="meta">none</p>'))
            title = f"Cross-references — {citation}"
        return _html(request, web_templates.page(
            title, body, h1=title, official_url=_chapter_official(entry),
            canonical=f"{canon}/{sub}"))
    finally:
        conn.close()


def _prov_sub(request: Request, name: str, citation: str, canon: str,
              official_fn, sub: str) -> Response:
    """{canon}/construing (paginated citing opinions), {canon}/xrefs
    (outbound + inbound provision cross-refs) and, for an N.D.C.C. section,
    {canon}/regs (the N.D.A.C. rules whose notes name it)."""
    if sub not in ("construing", "xrefs") and not (
            sub == "regs" and name == "ndcc"):
        return _not_found(request, f"{canon}/{sub}")
    conn = _conn()
    try:
        try:
            attached = corpus.attach_corpora(conn, read_only=True)
        except sqlite3.Error:
            attached = []
        if name not in attached:
            return _not_found(request, citation)
        al = corpus.CORPORA[name]["alias"]
        prov = _find_provision(conn, al, name, citation)
        if not prov:
            return _not_found(request, citation)
        citation = prov["citation"]
        canon = _prov_url(name, citation) or canon
        back = (f'<p class="meta"><a href="{canon}">'
                f"← {html.escape(citation)}</a></p>")

        if sub == "regs":
            return _regs_page(request, conn, attached, citation, canon,
                              official_fn(None))
        if sub == "construing":
            total = _construing_count(conn, citation)
            pages = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)
            try:
                pageno = int(request.query_params.get("page", "1"))
            except ValueError:
                pageno = 0
            if not (1 <= pageno <= pages):
                return _not_found(request, f"{citation} construing page")
            cond, params = _construing_cond(citation, "tc.normalized")
            oids = [r[0] for r in conn.execute(
                f"""SELECT DISTINCT tc.opinion_id FROM text_citations tc
                   JOIN opinions o ON o.id = tc.opinion_id
                   WHERE {cond}
                   ORDER BY o.date_filed DESC, o.id
                   LIMIT ? OFFSET ?""",
                (*params, PAGE_SIZE, (pageno - 1) * PAGE_SIZE))]
            pager = ""
            if pages > 1:
                parts = []
                if pageno > 1:
                    parts.append(f'<a href="{canon}/construing'
                                 f'?page={pageno-1}">← newer</a>')
                parts.append(f"page {pageno} of {pages}")
                if pageno < pages:
                    parts.append(f'<a href="{canon}/construing'
                                 f'?page={pageno+1}">older →</a>')
                pager = f'<p class="pager">{" · ".join(parts)}</p>'
            # N.D.C.C.: mark the opinions filed before the current text took effect
            stamp = (current_since.fetch(conn, al, prov["id"])
                     if name == "ndcc" else None)
            mark, since = None, ""
            if stamp:
                line = current_since.sentence(stamp)
                if line:
                    since = _date_note(
                        f'<p class="current-since">{html.escape(line)}</p>')

                def mark(date_filed):
                    if current_since.opinion_relation(stamp, date_filed) == "earlier":
                        return ' <span class="earlier-version">construed an earlier version</span>'
                    return ""
            body = (back + since + f'<p class="meta">{total} total</p>'
                    + _link_list(conn, oids, mark=mark) + pager)
            title = f"Opinions construing {citation}"
        else:
            cur = conn.execute(
                f"""SELECT id, effective_start, effective_end, source_url
                   FROM {al}.provision_versions
                   WHERE provision_id=? AND {corpus.in_force_now('')}
                   ORDER BY effective_start DESC LIMIT 1""",
                (prov["id"],)).fetchone()
            items = []
            xrows = []
            if cur:
                try:
                    xrows = conn.execute(
                        f"""SELECT DISTINCT to_corpus, to_citation
                           FROM {al}.provision_xrefs WHERE version_id=?
                           ORDER BY to_citation""",
                        (cur["id"],)).fetchall()
                except sqlite3.OperationalError:
                    xrows = []
            if True:
                for r in xrows:
                    items.append(f"<li>{_prov_link(r['to_corpus'], r['to_citation'])}</li>")
            out_html = ("<h2>References out</h2>"
                        + (f"<ul>{''.join(items)}</ul>" if items
                           else "<p class=\"meta\">none</p>"))
            inbound = []
            alias_by_name = {n: m["alias"]
                            for n, m in corpus.CORPORA.items()}
            for name in attached:
                al = alias_by_name[name]
                try:
                    rows = conn.execute(
                        f"""SELECT DISTINCT p.corpus, p.citation
                            FROM {al}.provision_xrefs x
                            JOIN {al}.provisions p ON p.id = x.provision_id
                            JOIN {al}.provision_versions v
                                 ON v.id = x.version_id
                                 AND {corpus.in_force_now('v')}
                            WHERE x.to_citation = ?
                            ORDER BY p.citation""",
                        (citation,)).fetchall()
                except sqlite3.OperationalError:
                    continue            # corpus without xref tables
                for r in rows:
                    inbound.append(f"<li>{_prov_link(r['corpus'], r['citation'])}</li>")
            in_html = ("<h2>Referenced by</h2>"
                       + (f"<ul>{''.join(inbound)}</ul>" if inbound
                          else "<p class=\"meta\">none</p>"))
            body = back + out_html + in_html
            title = f"Cross-references — {citation}"
        return _html(request, web_templates.page(
            title, body, h1=title,
            official_url=official_fn(None),
            canonical=f"{canon}/{sub}"))
    finally:
        conn.close()


def _citation_dicts(conn, oid: int) -> list[dict]:
    """The opinion's ``citations`` rows, for the star-page band test."""
    return [dict(r) for r in conn.execute(
        "SELECT citation, reporter, is_primary FROM citations "
        "WHERE opinion_id = ?", (oid,))]


def _cites_line(conn, oid: int) -> str:
    rows = [dict(r) for r in conn.execute(
        "SELECT citation, reporter, is_primary FROM citations "
        "WHERE opinion_id = ?", (oid,))]
    ordered, synthetic = proofread.order_citations(rows)
    parts = [html.escape(r["citation"]) for r in ordered]
    parts += [html.escape(s) for s in synthetic]
    return " · ".join(parts)


def _opinion_tables(conn, oid: int) -> dict:
    """tables.db rows for one opinion, keyed by the inline ``[Table N]`` index.

    Only the LAYOUT decides how render_body draws a table, so an install with
    no tables.db (or a table with no row) just falls back to the fixed-width
    block already inline in text_content."""
    if not tables_corpus.attach_tables(conn, read_only=True):
        return {}
    try:
        rows = conn.execute(
            "SELECT table_index, layout, render_html FROM tbl.opinion_tables "
            "WHERE opinion_id = ?", (oid,)).fetchall()
    except sqlite3.OperationalError:
        return {}                            # tables.db predates the layout column
    return {r["table_index"]: {"layout": r["layout"],
                               "render_html": r["render_html"]} for r in rows}


def _strip_duplicate_caption(text: str, h1: str | None) -> str:
    """Drop a leading body paragraph that IS the page's <h1> caption.

    4,095 opinions (the 1890s reporter-derived text and the 1990s–2010s
    CourtListener text) store the caption as their first paragraph; the
    page already prints it as the heading, so on a long caption — 2018 ND
    180's fifty-party quiet-title action — the reader met it twice (JT web
    review 2026-09-11). Storage is untouched; equality is letters-and-digits
    only, and anything short of identity is left alone.
    """
    if not h1 or not text:
        return text
    m = re.match(r"\s*(.+?)(?:\n\s*\n|\Z)", text, re.S)
    if not m:
        return text
    norm = lambda s: re.sub(r"[^a-z0-9]", "", s.lower())  # noqa: E731
    if norm(m.group(1)) == norm(h1):
        return text[m.end():]
    return text


def _opinion_page(conn, request: Request, row) -> Response:
    oid = row["id"]
    cited_by_n = conn.execute(
        "SELECT COUNT(*) FROM cited_by WHERE cited_opinion_id = ?",
        (oid,)).fetchone()[0]
    cites_out_n = conn.execute(
        "SELECT COUNT(*) FROM cited_by WHERE citing_opinion_id = ?",
        (oid,)).fetchone()[0] + _noncase_authority_count(conn, oid)
    canon = canonical_path(conn, oid)

    def col(name):
        try:
            return row[name]
        except (IndexError, KeyError):
            return None

    meta = []
    date_line = f"<b>Filed</b> {html.escape(row['date_filed'])}"
    if col("date_rehearing"):
        date_line += (f" · <b>On rehearing</b> "
                      f"{html.escape(col('date_rehearing'))}")
    if col("date_modified"):
        kind = (col("modified_kind") or "modified").capitalize()
        date_line += (f" · <b>{html.escape(kind)}</b> "
                      f"{html.escape(col('date_modified'))}")
    meta.append(date_line)
    if row["author"]:
        meta.append(f"<b>Author</b> {html.escape(row['author'])}")
    if row["per_curiam"]:
        meta.append("<b>Per curiam</b>")
    if col("all_justices"):
        try:
            import json as _json
            meta.append("<b>Panel</b> " + html.escape(
                ", ".join(_json.loads(col("all_justices")))))
        except Exception:
            pass
    if row["docket_number"]:
        meta.append(f"<b>Docket</b> {html.escape(row['docket_number'])}")
    if col("disposition"):
        meta.append(f"<b>Disposition</b> {html.escape(col('disposition'))}")
    if col("precedential_status"):
        meta.append(f"<b>Status</b> {html.escape(col('precedential_status'))}")

    srcs = []
    if col("opinion_url"):
        srcs.append(f'<a href="{html.escape(col("opinion_url"), quote=True)}">'
                    "Original PDF (ndcourts.gov)</a>")
    if col("absolute_url"):
        url = col("absolute_url")
        if not url.startswith("http"):
            url = "https://www.courtlistener.com" + url
        srcs.append(f'<a href="{html.escape(url, quote=True)}">CourtListener</a>')

    body = f"""
<p class="meta cites">{_cites_line(conn, oid)}</p>
<p class="meta">{' · '.join(meta)}</p>
<div class="counts">
  Cited by <a href="{html.escape(opinion_url(conn, oid, 'citing'))}">{cited_by_n} opinion{'s' if cited_by_n != 1 else ''}</a>
  · Cites <a href="{html.escape(opinion_url(conn, oid, 'cited'))}">{cites_out_n} authorit{'ies' if cites_out_n != 1 else 'y'}</a>
</div>
{web_templates.render_body(_strip_duplicate_caption(row['text_content'], row['case_name_full'] or row['case_name']), _opinion_tables(conn, oid), _citation_dicts(conn, oid))}
{f'<p class="srcs">Source: {" · ".join(srcs)}</p>' if srcs else ''}
"""
    title = f"{row['case_name']}"
    return _html(request, web_templates.page(
        title, body, h1=row["case_name_full"] or row["case_name"],
        official_url=_official_url(row)))


def _disambiguation(conn, request: Request, cite: str, rows,
                    frags: dict[int, str] | None = None,
                    sub: str | None = None) -> Response:
    items = []
    for r in rows:
        canon = canonical_path(conn, r["id"])
        frag = (frags or {}).get(r["id"], "")
        items.append(
            f'<li><a href="{canon}{"/" + sub if sub else ""}?id={r["id"]}{frag}">'
            f'{html.escape(r["case_name"])}</a> '
            f'<span class="meta">({html.escape(r["date_filed"])})</span></li>')
    body = (f"<p>More than one opinion is printed at "
            f"<b>{html.escape(cite)}</b> (a shared reporter page):</p>"
            f'<ul class="candidates">{"".join(items)}</ul>')
    return _html(request, web_templates.page(
        f"{cite} — multiple opinions", body, h1=cite), max_age=3600)


def _not_found(request: Request, token: str) -> Response:
    body = f"""
<p>Nothing in the corpus answers to <b>{html.escape(token[:80])}</b>.</p>
<p>Accepted citation forms:</p>
<p><code>2020 ND 30</code> · <code>604 N.W.2d 458</code> ·
<code>13 N.D. 359</code> — as URLs: <code>/2020ND30</code>,
<code>/NW2d/604/458</code>, <code>/ND/13/359</code>.</p>
<p>Statutes, rules, the Constitution, and the administrative code:
<code>/ndcc/12.1-20-03</code> · <code>/rule/ndrappp/4</code> ·
<code>/const/I/8</code> · <code>/ndac/75-02-04.1-01</code>, or the short form
<code>/ndrappp4</code>.</p>
<p>Indexes: <a href="/const">Constitution</a> ·
<a href="/ndcc">Century Code</a> · <a href="/rules">court rules</a> ·
<a href="/ndac">Administrative Code</a> ·
<a href="/ag">Attorney General opinions</a> ·
<a href="/jeac">judicial ethics opinions</a>.</p>
<p>Anything else: <code>/cite/&lt;citation&gt;</code>.</p>
"""
    return _html(request, web_templates.page("Not found", body, h1="Not found"),
                 status=404, max_age=3600)


def _id_redirect(request: Request, opinion_id: int,
                 sub: str | None = None) -> Response:
    """/id<N> -> 301 to the opinion's canonical citation page."""
    conn = _conn()
    try:
        if conn.execute("SELECT 1 FROM opinions WHERE id = ?",
                        (opinion_id,)).fetchone() is None:
            return _not_found(request, f"id{opinion_id}")
        path = opinion_url(conn, opinion_id, sub)
        bare = canonical_path(conn, opinion_id)
    finally:
        conn.close()
    if bare == f"/cite/id{opinion_id}":     # no primary cite: nothing to go to
        return _not_found(request, f"id{opinion_id}")
    return _redirect(path)


def _serve_cite(request: Request, cite: str, current_path: str) -> Response:
    """Resolve an exact citation string and serve/redirect appropriately."""
    conn = _conn()
    try:
        rows = _rows_for_cite(conn, cite)
        if not rows:
            return _not_found(request, cite)
        want_id = request.query_params.get("id")
        if _is_num(want_id):
            picked = [r for r in rows if r["id"] == int(want_id)]
            if picked:
                return _opinion_page(conn, request, picked[0])
        if len(rows) > 1:
            return _disambiguation(conn, request, cite, rows)
        row = rows[0]
        if current_path != canonical_path(conn, row["id"]):
            # reached by a cite only it holds; its primary may still be shared
            return _redirect(opinion_url(conn, row["id"]))
        return _opinion_page(conn, request, row)
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# citing / cited subpages
# ---------------------------------------------------------------------------

def _link_list(conn, oids: list[int], mark=None) -> str:
    """Opinion links; ``mark(date_filed)`` returns trailing HTML per item."""
    items = []
    for oid in oids:
        r = conn.execute(
            "SELECT id, case_name, date_filed FROM opinions WHERE id = ?",
            (oid,)).fetchone()
        if r is None:
            continue
        canon = html.escape(opinion_url(conn, r["id"]))
        items.append(f'<li><a href="{canon}">{html.escape(r["case_name"])}</a> '
                     f'<span class="meta">({html.escape(r["date_filed"])}) — '
                     f'{_cites_line(conn, r["id"])}</span>'
                     f'{mark(r["date_filed"]) if mark else ""}</li>')
    return f'<ul class="candidates">{"".join(items)}</ul>'


_AUTH_SECTIONS = (("constitution", "Constitution", "const"),
                  ("statute", "Statutes", "ndcc"),
                  ("court_rule", "Court rules", "rule"),
                  ("regulation", "Administrative code", "admin"))


def _natkey(s: str):
    return [int(p) if p.isdigit() else p for p in re.split(r"(\d+)", s)]


def _noncase_authority_count(conn, oid: int) -> int:
    """Distinct cited authorities beyond in-corpus case edges: provisions
    (statutes/const/rules/admin code) plus out-of-corpus cases (deduped by
    parallel group)."""
    prov = conn.execute(
        "SELECT COUNT(DISTINCT normalized) FROM text_citations "
        "WHERE opinion_id = ? AND cite_type != 'case'", (oid,)).fetchone()[0]
    other = conn.execute(
        """SELECT COUNT(DISTINCT COALESCE('g' || parallel_group,
                                          'n' || normalized))
           FROM text_citations
           WHERE opinion_id = ? AND cite_type = 'case'
             AND normalized NOT IN (SELECT citation FROM citations)""",
        (oid,)).fetchone()[0]
    return prov + other


_OLDCONST = re.compile(r"^N\.D\. Const\. § \d+[\w.]*$")


def _const_item(conn, citation: str) -> str:
    """Constitution list item: modern art/§ cites link directly; 1889-
    numbering cites resolve through const.const_crosswalk to the modern
    provision ('N.D. Const. § 148 — now art. VIII, § 2')."""
    if not _OLDCONST.match(citation):
        return _prov_link("const", citation)
    try:
        row = conn.execute(
            "SELECT new_cite FROM const.const_crosswalk "
            "WHERE old_cite = ? AND new_cite IS NOT NULL "
            "ORDER BY new_kind = 'modern' DESC LIMIT 1",
            (citation,)).fetchone()
    except sqlite3.Error:
        row = None
    esc = html.escape(citation)
    if row is None:
        return esc
    new_cite = row["new_cite"]
    m = re.match(r"^N\.D\. Const\. art\. ([IVXLC]+), § (.+)$", new_cite)
    tail = html.escape(new_cite[12:])  # strip "N.D. Const. "
    if m:
        tail = (f'<a href="/const/{m.group(1)}/{html.escape(m.group(2))}">'
                f"{tail}</a>")
    return f'{esc} <span class="meta">— now {tail}</span>'


def _session_law_items(conn, cites: list[str]) -> list[str]:
    """Session-law list items, each linked to its /sl/<session>/<chapter>
    page. A cite resolves through the chapter's canonical alias — the same
    match _session_law_page uses for its "Cited by the court" list, so the
    two directions agree. Unresolved cites (or no sessionlaws.db) stay text."""
    from . import sl_corpus
    paths: dict[str, str] = {}
    try:
        if sl_corpus.attach_sl(conn, read_only=True):
            marks = ",".join("?" * len(cites))
            for r in conn.execute(
                    "SELECT a.alias, c.session, c.chapter "
                    "FROM sl.sl_chapter_aliases a "
                    "JOIN sl.sl_chapters c ON c.id = a.chapter_id "
                    f"WHERE a.form = 'canonical' AND a.alias IN ({marks})",
                    [c.lower() for c in cites]):
                paths[r["alias"]] = f"/sl/{r['session']}/{r['chapter']}"
    except sqlite3.Error:
        pass
    items = []
    for c in sorted(cites, key=_natkey):
        p = paths.get(c.lower())
        items.append(f'<a href="{html.escape(p, quote=True)}">{html.escape(c)}</a>'
                     if p else html.escape(c))
    return items


def _jury_instruction_items(conn, cites: list[str]) -> list[str]:
    """Pattern-jury-instruction list items ("NDJI-Civil C-2.05"), each linked to
    its /ndji/<number> page where ndji.db is installed and holds the number.
    Without that file (it is not distributed), or for a number the held edition
    lacks, the cite stays text: /ndji/<number> would 404."""
    from . import ndji_corpus
    held: set[str] = set()
    try:
        if ndji_corpus.attach_ndji(conn, read_only=True):
            marks = ",".join("?" * len(cites))
            held = {r[0] for r in conn.execute(
                f"SELECT citation FROM ndji.ndji_instructions WHERE citation IN ({marks})",
                cites)}
    except sqlite3.Error:
        pass
    items = []
    for c in sorted(cites, key=_natkey):
        esc = html.escape(c)
        items.append(f'<a href="/ndji/{html.escape(c.split()[-1], quote=True)}">{esc}</a>'
                     if c in held else esc)
    return items


def _authority_sections(conn, oid: int) -> str:
    """Non-case authorities cited by an opinion, grouped by type, plus
    out-of-corpus cases — the /cited page's sections above the in-corpus
    case list (which cited_by alone can't provide)."""
    by_type: dict[str, list[str]] = {}
    for r in conn.execute(
            "SELECT DISTINCT cite_type, normalized, jurisdiction FROM text_citations "
            "WHERE opinion_id = ? AND cite_type != 'case'", (oid,)):
        ctype = r["cite_type"]
        # Pub. L. and Stat. cites go with the U.S.C. cites under Statutes; the
        # session-law section is North Dakota's (JT 2026-12-21)
        if ctype == "session_law" and r["jurisdiction"] == "us":
            ctype = "statute"
        by_type.setdefault(ctype, []).append(r["normalized"])
    if by_type.get("constitution"):
        try:  # 1889-numbering crosswalk lives in the const corpus DB
            corpus.attach_corpora(conn, read_only=True)
        except Exception:
            pass
    parts = []
    for ctype, label, corpus_name in _AUTH_SECTIONS:
        cites = sorted(by_type.get(ctype, []), key=_natkey)
        if not cites:
            continue
        if ctype == "constitution":
            items = "".join(f"<li>{_const_item(conn, c)}</li>"
                            for c in cites)
        else:
            items = "".join(f"<li>{_prov_link(corpus_name, c)}</li>"
                            for c in cites)
        parts.append(f'<h2>{label}</h2>'
                     f'<ul class="candidates">{items}</ul>')
    sl_cites = by_type.get("session_law")
    if sl_cites:
        parts.append('<h2>Session laws</h2><ul class="candidates">'
                     + "".join(f"<li>{x}</li>"
                               for x in _session_law_items(conn, sl_cites))
                     + "</ul>")
    ji_cites = by_type.get("jury_instruction")
    if ji_cites:
        parts.append('<h2>Pattern jury instructions</h2><ul class="candidates">'
                     + "".join(f"<li>{x}</li>"
                               for x in _jury_instruction_items(conn, ji_cites))
                     + "</ul>")
    # out-of-corpus cases: one entry per parallel group, named where jetcite
    # captured an antecedent, linked to the external source when known
    groups: dict = {}
    order = []
    for r in conn.execute(
            """SELECT normalized, parallel_group, antecedent_name, url
               FROM text_citations
               WHERE opinion_id = ? AND cite_type = 'case'
                 AND normalized NOT IN (SELECT citation FROM citations)
               ORDER BY id""", (oid,)):
        key = ("g", r["parallel_group"]) if r["parallel_group"] is not None \
            else ("n", r["normalized"])
        g = groups.get(key)
        if g is None:
            g = {"name": r["antecedent_name"], "cites": [], "url": r["url"]}
            groups[key] = g
            order.append(g)
        if r["normalized"] not in g["cites"]:
            g["cites"].append(r["normalized"])
        if not g["url"] and r["url"]:
            g["url"] = r["url"]
        if not g["name"] and r["antecedent_name"]:
            g["name"] = r["antecedent_name"]
    if order:
        items = []
        for g in sorted(order, key=lambda g: _natkey(
                (g["name"] or "") + " " + g["cites"][0])):
            label = ", ".join(g["cites"])
            if g["name"]:
                label = f'<i>{html.escape(g["name"])}</i>, {html.escape(label)}'
            else:
                label = html.escape(label)
            if g["url"]:
                label = (f'<a href="{html.escape(g["url"], quote=True)}">'
                         f"{label}</a>")
            items.append(f"<li>{label}</li>")
        parts.append(f'<h2>Other cases</h2>'
                     f'<ul class="candidates">{"".join(items)}</ul>')
    return "".join(parts)


def _sub_page(request: Request, cite: str, direction: str) -> Response:
    conn = _conn()
    try:
        rows = _rows_for_cite(conn, cite)
        if not rows:
            return _not_found(request, cite)
        want_id = request.query_params.get("id")
        picked = ([r for r in rows if r["id"] == int(want_id)]
                  if _is_num(want_id) else [])
        if not picked and len(rows) > 1:
            return _disambiguation(conn, request, cite, rows, sub=direction)
        row = picked[0] if picked else rows[0]
        oid = row["id"]
        canon = html.escape(opinion_url(conn, oid))
        if direction == "citing":
            col_match, col_get = "cited_opinion_id", "citing_opinion_id"
            label = "Opinions citing"
        else:
            col_match, col_get = "citing_opinion_id", "cited_opinion_id"
            label = "Authorities cited by"
        total = conn.execute(
            f"SELECT COUNT(*) FROM cited_by WHERE {col_match} = ?",
            (oid,)).fetchone()[0]
        display_total = total
        if direction == "cited":
            display_total = total + _noncase_authority_count(conn, oid)
        pages = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)
        try:
            pageno = int(request.query_params.get("page", "1"))
        except ValueError:
            pageno = 0
        if not (1 <= pageno <= pages):
            return _not_found(request, f"{cite} {direction} page")
        oids = [r[0] for r in conn.execute(
            f"""SELECT cb.{col_get} FROM cited_by cb
                JOIN opinions o ON o.id = cb.{col_get}
                WHERE cb.{col_match} = ?
                ORDER BY o.date_filed DESC, o.id
                LIMIT ? OFFSET ?""",
            (oid, PAGE_SIZE, (pageno - 1) * PAGE_SIZE))]
        pager = ""
        if pages > 1:
            parts = []
            if pageno > 1:
                parts.append(f'<a href="{html.escape(opinion_url(conn, oid, direction, pageno - 1))}">← newer</a>')
            parts.append(f"page {pageno} of {pages}")
            if pageno < pages:
                parts.append(f'<a href="{html.escape(opinion_url(conn, oid, direction, pageno + 1))}">older →</a>')
            pager = f'<p class="pager">{" · ".join(parts)}</p>'
        sections = cases_h2 = ""
        if direction == "cited":
            if pageno == 1:
                sections = _authority_sections(conn, oid)
            if sections or pages > 1 or pageno > 1:
                cases_h2 = "<h2>Cases</h2>"
        body = (f'<p class="meta"><a href="{canon}">'
                f"← {html.escape(row['case_name'])}</a> · "
                f"{display_total} total</p>"
                + sections + cases_h2 + _link_list(conn, oids) + pager)
        return _html(request, web_templates.page(
            f"{label} {row['case_name']}", body,
            h1=f"{label} {row['case_name']}",
            official_url=_official_url(row)))
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# route registration
# ---------------------------------------------------------------------------

def _build_stamp(db_path) -> str:
    """ETag stamp: BOTH the data build (DB mtime) and the code version —
    a code-only deploy must invalidate cached renders (stale-HTML 304s
    caught by JT 2026-07-30)."""
    try:
        from importlib.metadata import version
        code_v = version("ndlaw-mcp")
    except Exception:
        code_v = "dev"
    try:
        return f"{int(os.path.getmtime(db_path))}-{code_v}"
    except OSError:
        return f"dev-{code_v}"


def _data_stamp(db_path) -> str | None:
    """Footer data-currency line: DB-file mtime = when this instance's data
    was last refreshed (each release installs a new file), plus
    MAX(date_filed) = how current the corpus itself is."""
    import datetime
    try:
        refreshed = datetime.date.fromtimestamp(os.path.getmtime(db_path))
        conn = get_connection(db_path, read_only=True)
        try:
            latest = conn.execute(
                "SELECT MAX(date_filed) FROM opinions").fetchone()[0]
        finally:
            conn.close()
        parts = [f"Data last refreshed {refreshed:%B %-d, %Y}"]
        if latest:
            y, m, d = (int(x) for x in latest.split("-"))
            parts.append(f"opinions current through "
                         f"{datetime.date(y, m, d):%B %-d, %Y}")
        return " · ".join(parts) + "."
    except Exception:
        return None


# ---------------------------------------------------------------------------
# /cite pinpoints (2026-11-28)
#
# A full citation pasted into /cite carries more than the document: its
# pinpoint, and (for a shared first page) the case name. The resolver turns
# each into something the reader can use -- a fragment that scrolls to the
# pinpoint, a choice between opinions printed on one page -- and drops it
# when it cannot be honored exactly. A wrong anchor is worse than none, so
# every fragment below is checked against the target document's own anchors.
# ---------------------------------------------------------------------------

_PARA_PIN = re.compile(r"¶¶?\s*(\d{1,4})")
_STAR_MARK = re.compile(r"\[(\*\*?)(\d{1,5})\]")
_STAR_SLACK = 5
# '510 N.W.2d 612, 616' / '71 N.D. 363, at 365' / '612, 616-17'. The pin may
# not be followed by a reporter abbreviation, so a parallel cite
# ('2019 ND 140, 930 N.W.2d 1') or a court-year parenthetical is never read
# as a page pin; the neutral 'ND' (no periods) is never a page reporter.
_REPORTER_PIN = re.compile(
    r"(?<!\d)(\d{1,4})\s+(N\.\s?W\.(?:\s?[23]d)?|N\.\s?D\.)\s+(\d{1,5})"
    r"\s*,\s*(?:at\s+)?(\d{1,5})(?:\s*[-–]\s*\d{1,5})?(?!\d|\s*(?:N\.?\s?[WD]\b|¶))")
_PIN_SERIES = {"N.W.": "N.W.", "N.W.2d": "N.W.2d", "N.W.3d": "N.W.3d",
               "N.D.": "N.D."}
# words a case name shares with every other case name: no use in telling two
# opinions on one page apart
_NAME_STOP = frozenset(
    "v vs the of in re a an and for matter interest estate state north dakota "
    "nd n d city county inc co corp llc ltd et al ex rel guardianship "
    "adoption marriage people united states".split())
_RULE_SUBDIVS = re.compile(r"((?:\(\s*[A-Za-z0-9]{1,6}\s*\))+)")


def _reporter_pins(q: str) -> list[tuple[str, int, int]]:
    """[(canonical reporter cite, first page, pin page)] for every
    reporter cite in ``q`` that carries a page pin."""
    out = []
    for m in _REPORTER_PIN.finditer(q):
        series = _PIN_SERIES.get(re.sub(r"\s", "", m.group(2)))
        if series is None:
            continue
        first, pin = int(m.group(3)), int(m.group(4))
        if pin < first:
            continue                    # '612, 6' is not a pin to page 6
        out.append((f"{int(m.group(1))} {series} {first}", first, pin))
    return out


def _star_anchor(text: str, first: int, pin: int) -> str | None:
    """The star-page anchor for ``pin`` in the reporter whose first page is
    ``first``, or None. Which marker family ([*N] or [**N]) carries which
    reporter varies across the corpus (N.W.-only opinions use [*N]; some
    two-reporter opinions put N.D. pages in [*N] and N.W. pages in [**N]),
    so the family is identified by its numbering: the one whose first marker
    falls within a few pages of the cited first page (an opinion that opens
    mid-page on a shared page can show its first marker two pages on:
    167 N.W.2d 754 -> [*756]). Both families in range, or a pin with no
    marker, yields no anchor."""
    fams: dict[str, set[int]] = {"*": set(), "**": set()}
    for stars, n in _STAR_MARK.findall(text or ""):
        fams[stars].add(int(n))
    hits = [f for f, ns in fams.items()
            if ns and first <= min(ns) <= first + _STAR_SLACK]
    if len(hits) != 1 or pin not in fams[hits[0]]:
        return None
    return f"star{pin}" if hits[0] == "*" else f"star2-{pin}"


def _opinion_fragment(conn, row, q: str) -> str:
    """'#pN' / '#starN' / '#star2-N' for the pinpoint ``q`` carries, when the
    opinion has that anchor; '' otherwise. A paragraph pin wins over a page
    pin (the court's own pinpoint form since 1997)."""
    text = row["text_content"] or ""
    m = _PARA_PIN.search(q)
    if m and f"[¶{int(m.group(1))}]" in text:
        return f"#p{int(m.group(1))}"
    mine = {r[0] for r in conn.execute(
        "SELECT citation FROM citations WHERE opinion_id = ?", (row["id"],))}
    for cite, first, pin in _reporter_pins(q):
        if cite in mine:
            a = _star_anchor(text, first, pin)
            if a:
                return f"#{a}"
    return ""


def _name_words(s: str) -> set[str]:
    return {w for w in re.findall(r"[a-z]+", s.lower())
            if w not in _NAME_STOP and len(w) > 1}


def _narrow_shared(conn, rows, q: str, cite: str):
    """The one row of a shared reporter page that ``q`` picks out -- by the
    case name typed before the citation, then by which opinion's pages hold
    the pin -- or None when ``q`` does not settle it."""
    cands = list(rows)
    head = q.split(cite.split(" ")[0], 1)[0] if cite else ""
    words = _name_words(head)
    if words:
        scored = [(len(words & _name_words(r["case_name"] or "")), r)
                  for r in cands]
        best = max(n for n, _ in scored)
        if best:
            cands = [r for n, r in scored if n == best]
    if len(cands) > 1:
        pins = [(first, pin) for c, first, pin in _reporter_pins(q) if c == cite]
        if pins:
            first, pin = pins[0]
            cands = [r for r in cands
                     if _may_hold_page(r["text_content"], first, pin)]
    return cands[0] if len(cands) == 1 else None


# Under this many characters an opinion with no star markers is taken to sit
# on its first page and the next (the corpus's unmarked shared-page opinions
# are one-page memoranda of ~1,500 characters; a printed N.W.2d page holds
# well over 4,000). A longer unmarked opinion's span is unknown.
_ONE_PAGE_CHARS = 4000


def _may_hold_page(text: str, first: int, pin: int) -> bool:
    """False only when ``text`` provably does not reach page ``pin``: its
    star markers for the cited reporter omit the pin, or it is unmarked and
    too short to run past the page after its first."""
    text = text or ""
    if _STAR_MARK.search(text):
        if _star_anchor(text, first, pin):
            return True
        fams = {"*": set(), "**": set()}
        for stars, n in _STAR_MARK.findall(text):
            fams[stars].add(int(n))
        mine = [ns for ns in fams.values()
                if ns and first <= min(ns) <= first + _STAR_SLACK]
        # the cited reporter's markers are identified and omit the pin: only
        # a pin past the last marked page provably lies beyond the opinion
        # (a pin before the first marker is its unmarked first page; one
        # between markers is a gap in the paging, not proof)
        if len(mine) == 1:
            return pin <= max(mine[0])
        return True                     # cannot tell which family is ours
    return not (len(text) < _ONE_PAGE_CHARS and pin >= first + 2)


def _rule_fragment(citation: str, q: str) -> str:
    """'#b-1' for 'N.D.R.Crim.P. 11(b)(1)' when the rule's current text
    carries that subdivision anchor; the deepest anchored prefix of the
    pinpoint when only that much is anchored ('(b)(1)(Z)' -> '#b-1'); ''
    when the pinpoint names no anchored subdivision."""
    from . import rule_subsections
    num = citation.rsplit(" ", 1)[-1]
    m = re.search(rf"(?<![\w.]){re.escape(num)}\s*{_RULE_SUBDIVS.pattern}", q)
    if not m:
        return ""
    labels = re.findall(r"\(\s*([A-Za-z0-9]{1,6})\s*\)", m.group(1))
    conn = _conn()
    try:
        try:
            attached = corpus.attach_corpora(conn, read_only=True)
        except sqlite3.Error:
            return ""
        if "rule" not in attached:
            return ""
        al = corpus.CORPORA["rule"]["alias"]
        prov = _find_provision(conn, al, "rule", citation)
        if not prov:
            return ""
        # the version the page serves by default: current_version_id, else
        # (a seed without one) the open row -- as _prov_page chooses
        row = conn.execute(
            f"""SELECT text_content FROM {al}.provision_versions
                WHERE provision_id=?
                ORDER BY (id = ?) DESC, (effective_end IS NULL) DESC,
                         effective_start DESC LIMIT 1""",
            (prov["id"], prov["current_version_id"])).fetchone()
    finally:
        conn.close()
    have = set(rule_subsections.anchor_map(row[0] if row else "").values())
    for n in range(len(labels), 0, -1):
        a = rule_subsections.path_to_anchor(labels[:n])
        if a in have:
            return f"#{a}"
    return ""


def register(mcp, db_path=None) -> None:
    """Attach the web routes to the FastMCP app. Called from server.main()."""
    global _DB_PATH, _STAMP
    if db_path is not None:
        _DB_PATH = db_path
    _STAMP = _build_stamp(_DB_PATH)
    web_templates.set_data_stamp(_data_stamp(_DB_PATH))

    async def _resolve_free(request: Request, q: str) -> Response:
        """The /cite resolver: any citation in any corpus, however spelled,
        301s to its canonical page — including one embedded in surrounding
        text or punctuation (see resolve_free_text)."""
        oid = token_to_id(q)
        if oid is not None:
            return _id_redirect(request, oid)
        hit = resolve_free_text(q)
        if hit is None:
            return _not_found(request, q)
        kind, val = hit
        if kind == "chapter":
            return _redirect(_chapter_url(val["corpus"], val["num"]))
        if kind == "spec":
            frag = _rule_fragment(val[1], q) if val[0] == "rule" else ""
            return _redirect(val[2] + frag)
        if kind == "url":
            return _redirect(val)
        if kind == "doc":
            return _redirect(val)
        cite = val
        conn = _conn()
        try:
            rows = _rows_for_cite(conn, cite)
            if not rows:
                return _not_found(request, cite)
            if len(rows) > 1:
                row = _narrow_shared(conn, rows, q, cite)
                if row is None:
                    return _disambiguation(
                        conn, request, cite, rows,
                        {r["id"]: _opinion_fragment(conn, r, q) for r in rows})
                return _redirect(opinion_url(conn, row["id"])
                                 + _opinion_fragment(conn, row, q))
            return _redirect(opinion_url(conn, rows[0]["id"])
                             + _opinion_fragment(conn, rows[0], q))
        finally:
            conn.close()

    @mcp.custom_route("/cite/{free:path}", methods=["GET"])
    async def cite_path(request: Request) -> Response:
        return await _resolve_free(request, request.path_params["free"])

    @mcp.custom_route("/cite", methods=["GET"])
    async def cite_query(request: Request) -> Response:
        return await _resolve_free(request, request.query_params.get("q", ""))

    def _redirect_dated(request: Request, url: str) -> Response:
        """A redirect that keeps the date asked for: '/rule/civ/56?as_of=…'
        used to land on the current text."""
        as_of = request.query_params.get("as_of", "")
        if as_of and _is_iso_date(as_of):
            path, _, frag = url.partition("#")
            url = f"{path}?as_of={as_of}" + (f"#{frag}" if frag else "")
        return _redirect(url)

    def _alias_redirect(kind: str, params: dict, sub: str | None) -> str | None:
        """Legacy/mirror rule slugs ('/rule/civ/56') 301 to the canonical
        slug rather than serving a second copy of the page."""
        if kind != "rule":
            return None
        slug = params["set"].lower()
        canon_slug = corpus.RULE_SET_SLUG_ALIASES.get(slug)
        if canon_slug is None:
            return None
        tail = f"/{sub}" if sub else ""
        return f"/rule/{canon_slug}/{quote(params['num'])}{tail}"

    # One path shape serves both units of a numbered code, told apart by how
    # many components the number has: every N.D.C.C. section is 3 and every
    # chapter 2, every N.D.A.C. section 4 and every chapter 3 (verified over
    # all 43,137 provisions). So '/ndcc/28-32' can only be a chapter and
    # '/ndcc/28-32-46' can only be a section — no prefix or disambiguator
    # needed, and the guessable URL is the right one.
    def _chapter_in_path(kind: str, params: dict) -> dict | None:
        name = {"ndcc": "ndcc", "ndac": "admin"}.get(kind)
        if name is None or "section" not in params:
            return None
        num = params["section"]
        if num.count("-") + 1 != corpus.NUMBERED_CODES[name][2]:
            return None
        return _chapter_entry(name, num)

    def _prov_routes(kind, *segs):
        path = "/" + kind + "".join("/{%s}" % g for g in segs)
        chaptered = kind in ("ndcc", "ndac")

        async def prov(request: Request) -> Response:
            alias = _alias_redirect(kind, request.path_params, None)
            if alias:
                return _redirect_dated(request, alias)
            if chaptered and "-" not in request.path_params["section"]:
                # one component: a title ('/ndcc/12.1', '/ndac/75')
                page_ = _code_title_page(request, _KIND_CODE[kind],
                                         request.path_params["section"])
                if page_ is not None:
                    return page_
            if chaptered:
                entry = _chapter_in_path(kind, request.path_params)
                if entry is not None:
                    canon = _chapter_url(entry["corpus"], entry["num"])
                    if request.url.path != canon:
                        return _redirect(canon)   # '/ndcc/09-03' -> '/ndcc/9-03'
                    return _chapter_page(request, entry)
            if kind == "rule":
                # '/rule/ndcodejudconduct/2.11' names a rule that is a block
                # of its Canon's page: send the reader to the anchor.
                target = _jud_conduct_redirect(_rule_cite_from_params(
                    request.path_params))
                if target:
                    return _redirect_dated(request, target)
            spec = _prov_spec(kind, request.path_params)
            if spec is None:
                return _not_found(request, request.url.path)
            return _prov_page(request, *spec)

        async def prov_sub(request: Request) -> Response:
            sub = request.path_params["sub"]
            alias = _alias_redirect(kind, request.path_params, sub)
            if alias:
                return _redirect_dated(request, alias)
            if chaptered:
                entry = _chapter_in_path(kind, request.path_params)
                if entry is not None:
                    canon = _chapter_url(entry["corpus"], entry["num"])
                    if not request.url.path.startswith(canon + "/"):
                        return _redirect(f"{canon}/{sub}")
                    return _chapter_sub(request, entry, sub)
            spec = _prov_spec(kind, request.path_params)
            if spec is None:
                return _not_found(request, request.url.path)
            return _prov_sub(request, *spec, sub)

        mcp.custom_route(path, methods=["GET"])(prov)
        mcp.custom_route(path + "/{sub}", methods=["GET"])(prov_sub)

    _prov_routes("ndcc", "section")
    _prov_routes("ndac", "section")
    _prov_routes("const", "art", "sec")
    _prov_routes("rule", "set", "num")

    @mcp.custom_route("/rules", methods=["GET"])
    async def rule_sets_master(request: Request) -> Response:
        idx = _rule_set_index()
        sets = []
        for prefix in corpus.RULE_SET_PREFIXES:
            slug = corpus.rule_set_slug(prefix)
            rows = idx.get(slug)
            if not rows:
                continue
            sets.append({"slug": slug, "prefix": prefix,
                         "name": corpus.RULE_SET_NAMES.get(prefix, prefix),
                         "count": len(rows)})
        if not sets:
            return _not_found(request, "rules")
        body = web_templates.render_rule_sets_master(sets)
        return _html(request, web_templates.page(
            "North Dakota Court Rules", body, h1="North Dakota Court Rules",
            official_url=web_templates.OFFICIAL_FALLBACK["rule"]))

    @mcp.custom_route("/rule/{set}", methods=["GET"])
    async def rule_set_index_page(request: Request) -> Response:
        raw = request.path_params["set"]
        slug = corpus.RULE_SET_SLUG_ALIASES.get(raw.lower(), raw.lower())
        prefix = corpus.rule_sets().get(slug)
        if prefix is None:
            return _not_found(request, raw)
        if raw != slug:
            return _redirect(f"/rule/{slug}")
        rows = _rule_set_index().get(slug)
        if not rows:
            return _not_found(request, raw)
        name = corpus.RULE_SET_NAMES.get(prefix, prefix)
        body = web_templates.render_rule_set_index(
            prefix, name, _rule_set_groups(rows))
        return _html(request, web_templates.page(
            name, body, h1=name,
            official_url=web_templates.OFFICIAL_FALLBACK["rule"],
            canonical=f"/rule/{slug}"))

    # Corpus indexes (Phase 1). Registered before the bare-token catch-all,
    # which would otherwise answer '/ndcc' with its not-found page.
    @mcp.custom_route("/const", methods=["GET"])
    async def const_index(request: Request) -> Response:
        return _const_index_page(request)

    @mcp.custom_route("/ndcc", methods=["GET"])
    async def ndcc_index(request: Request) -> Response:
        return _code_titles_page(request, "ndcc")

    @mcp.custom_route("/ndac", methods=["GET"])
    async def ndac_index(request: Request) -> Response:
        return _code_titles_page(request, "admin")

    @mcp.custom_route("/jeac", methods=["GET"])
    async def jeac_index(request: Request) -> Response:
        return _jeac_index_page(request)

    @mcp.custom_route("/ag", methods=["GET"])
    async def ag_index(request: Request) -> Response:
        return _ag_years_page(request)

    @mcp.custom_route("/ag/{number}", methods=["GET"])
    async def ag_doc(request: Request) -> Response:
        number = request.path_params["number"]
        # a bare four-digit year is a year index: no AG opinion number is
        # four digits alone ('2026-L-04', '94-L-199', '71-461')
        if _YEAR_TOKEN.match(number):
            return _ag_year_page(request, int(number))
        return _document_page(request, "ag", number)

    @mcp.custom_route("/sl/{session}/{chapter}", methods=["GET"])
    async def session_law_doc(request: Request) -> Response:
        return _session_law_page(request, request.path_params["session"],
                                 request.path_params["chapter"])

    @mcp.custom_route("/ndji/{number}", methods=["GET"])
    async def ndji_doc(request: Request) -> Response:
        return _ndji_page(request, request.path_params["number"])

    @mcp.custom_route("/jeac/{number}", methods=["GET"])
    async def jeac_doc(request: Request) -> Response:
        return _document_page(request, "jeac",
                              request.path_params["number"])

    @mcp.custom_route("/robots.txt", methods=["GET"])
    async def robots(request: Request) -> Response:
        # unlisted policy (§7): landing page findable, content disallowed.
        # In production Apache serves the static copy; this covers local runs.
        return Response("User-agent: *\nAllow: /$\nDisallow: /\n",
                        media_type="text/plain",
                        headers=_headers(max_age=86400))

    for fam in ("ND", "NW", "NW2d"):
        series = {"ND": "N.D.", "NW": "N.W.", "NW2d": "N.W.2d"}[fam]

        def _mk(series=series, fam=fam):
            async def reporter_page(request: Request) -> Response:
                vol = request.path_params["vol"]
                pg = request.path_params["page"]
                if not (_is_num(vol) and _is_num(pg)):
                    return _not_found(request, f"{fam}/{vol}/{pg}")
                cite = f"{int(vol)} {series} {int(pg)}"
                return _serve_cite(request, cite, request.url.path)

            async def reporter_sub(request: Request) -> Response:
                vol = request.path_params["vol"]
                pg = request.path_params["page"]
                sub = request.path_params["sub"]
                if not (_is_num(vol) and _is_num(pg)) or sub not in (
                        "citing", "cited"):
                    return _not_found(request, f"{fam}/{vol}/{pg}/{sub}")
                cite = f"{int(vol)} {series} {int(pg)}"
                return _sub_page(request, cite, sub)
            return reporter_page, reporter_sub

        rp, rs = _mk()
        mcp.custom_route(f"/{fam}/{{vol}}/{{page}}", methods=["GET"])(rp)
        mcp.custom_route(f"/{fam}/{{vol}}/{{page}}/{{sub}}", methods=["GET"])(rs)

    # One bare token serves two namespaces: opinion neutral cites (/2020ND30)
    # and provision short keys (/ndrappp4, /ndcc12.1-20-03). They cannot
    # collide — an opinion token always leads with four digits, no provision
    # short key does — so the order is a formality, not a precedence rule.
    @mcp.custom_route("/{token}", methods=["GET"])
    async def bare_token(request: Request) -> Response:
        token = request.path_params["token"]
        oid = token_to_id(token)
        if oid is not None:
            return _id_redirect(request, oid)
        cite = token_to_cite(token)
        if cite is not None:
            return _serve_cite(request, cite, request.url.path)
        chapter = _chapter_for_text(token)
        if chapter is not None:
            return _chapter_page(request, chapter)
        spec = _provision_spec_for_text(token)
        if spec is not None:
            return _prov_page(request, *spec)
        # bare rule-set token ("/ndrappp", "/civ") -> the set's index page
        set_slug = corpus.RULE_SET_SLUG_ALIASES.get(token.lower(),
                                                    token.lower())
        if set_slug in corpus.rule_sets():
            return _redirect(f"/rule/{set_slug}")
        # "/ndcodejudconduct2.11" — a Code of Judicial Conduct rule, which
        # is a block of its Canon's page
        jm = _JUD_TOKEN.match(token.lower())
        if jm:
            target = _jud_conduct_redirect(
                f"{corpus.JUD_CONDUCT_PREFIX} {jm.group(1)}")
            if target:
                return _redirect_dated(request, target)
        return _not_found(request, token)

    @mcp.custom_route("/{token}/{sub}", methods=["GET"])
    async def bare_token_sub(request: Request) -> Response:
        token = request.path_params["token"]
        sub = request.path_params["sub"]
        oid = token_to_id(token)
        if oid is not None:
            if sub not in ("citing", "cited"):
                return _not_found(request, f"{token}/{sub}")
            return _id_redirect(request, oid, sub)
        cite = token_to_cite(token)
        if cite is not None:
            if sub not in ("citing", "cited"):
                return _not_found(request, f"{token}/{sub}")
            return _sub_page(request, cite, sub)
        chapter = _chapter_for_text(token)
        if chapter is not None:
            return _chapter_sub(request, chapter, sub)
        spec = _provision_spec_for_text(token)
        if spec is not None and sub in ("construing", "xrefs", "regs"):
            return _prov_sub(request, *spec, sub)
        return _not_found(request, f"{token}/{sub}")

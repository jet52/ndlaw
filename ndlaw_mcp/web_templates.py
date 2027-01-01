"""HTML assembly for the citation-URL web interface (PLAN-web-interface.md).

Hand-rolled template strings + ``html.escape`` — zero new dependencies. All DB
text is escaped BEFORE any markup transformation; the renderer then recognizes
only the corpus's closed marker grammar (fidelity spike 2026-07-28,
``scripts/web_fidelity_spike_2026-07-28.py``):

- ``[¶N]`` paragraph markers (the court prints these literally) → self-linking
  anchors ``id="pN"``. Bare ``¶ N`` in running text is a *reference*, not a
  marker — left untouched.
- ``[*N]`` star-page markers → anchors ``id="starN"``.
- exactly four ``##`` section labels corpus-wide (Concurrence / Dissent /
  On Rehearing / Concurrence in Part) → ``<h2>``.
- ``FOOTNOTES`` heading + inline ``[N]`` refs + ``N.`` bodies (ratified
  footnote convention) → bidirectional links, gated on the heading and the
  collected footnote numbers so bracketed numbers elsewhere stay text.
- Standalone section-furniture lines (``Syllabus of/by the Court``,
  ``Synopsis``, ``Attorneys and Law Firms``, ``Opinion``) → ``<h2>``.
- ``[Figure N: …]`` captions → styled paragraph.
- Lines that begin with whitespace are *continuations* of the previous line
  (the CL-era converter split italic spans and their following cites onto
  their own space-indented lines) — they are rejoined into one paragraph
  before rendering. Verified corpus-wide 2026-07-28: every leading-space
  line class is a continuation; none are tables or block layout.
- Single-asterisk pairs ``*…*`` are West italic markup → ``<em>``, guarded
  so ``***`` omissions, ``* * *`` spaced omissions, and ``**85``-style
  second-series star pages can never match (content must start with a
  letter/quote/paren and contain a letter). Anything unpaired stays
  verbatim; nothing else is ever treated as markdown.
"""
from __future__ import annotations

import html
import re
from collections.abc import Callable
from urllib.parse import quote

from ndlaw_mcp import corpus, proofread, rule_subsections

# ---------------------------------------------------------------------------
# page shell
# ---------------------------------------------------------------------------

_STYLE = """
  body { font-family: Georgia, 'Times New Roman', serif; max-width: 46rem;
         margin: 2.5rem auto; padding: 0 1.25rem; line-height: 1.55; color: #1a1a1a; }
  h1 { font-size: 1.35rem; margin-bottom: .2rem; line-height: 1.3; }
  h2 { font-size: 1.1rem; margin-top: 1.8rem; }
  h3.section { font-size: 1rem; margin: 1.5rem 0 .3rem; text-align: center; }
  h4.subsection { font-size: 1rem; font-weight: normal; margin: 1.2rem 0 .3rem; text-align: center; }
  /* a page marker glued to a heading (`[*241] I`) sits at the left margin so the
     numeral itself stays centred, as the print sets it */
  h3.section, h4.subsection { position: relative; }
  h3.section .star, h4.subsection .star { position: absolute; left: 0; }
  a { color: #1a5276; }
  .meta { color: #444; font-size: .95em; margin: .15rem 0; }
  .meta b { color: #1a1a1a; }
  .cites { margin: .3rem 0 .1rem; }
  /* editorial dating notes above the text: boxed, small and sans-serif so
     they are not taken for the provision's own words */
  .date-note { margin: .7rem 0 1rem; padding: .45em .9em .5em; border: 1px solid #c9c9c4;
               border-left: 4px solid #888; border-radius: 3px; color: #555;
               font: .82em/1.45 system-ui, -apple-system, "Segoe UI", sans-serif; }
  .date-note p { margin: .3em 0; }
  .date-note-label { display: block; font-size: .85em; font-weight: 600; color: #666;
                     text-transform: uppercase; letter-spacing: .06em; }
  /* defined terms under an N.D.C.C. section: one collapsed entry a term */
  .defterms { margin: .4rem 0 .6rem; }
  body { --du-bg: #ffe9a8; --du-line: #b07a00; }
  details.defterm { border-bottom: 1px solid #ddd; padding: .3em 0; }
  details.defterm > summary { cursor: pointer; font-size: .95em; }
  .defterm-body { margin: .3em 0 .5em 1.2em; font-size: .93em; }
  .defterm-body blockquote { margin: .35em 0; padding: .1em .9em; border-left: 3px solid #999; }
  .defterm-body p { margin: .35em 0; }
  details.defterm-notes { color: #555; font: .82em/1.45 system-ui, -apple-system, "Segoe UI", sans-serif; }
  details.defterm-notes > summary { cursor: pointer; }
  .counts { margin: 1rem 0; padding: .5em .9em; background: #f4f4f2;
            border-radius: 4px; font-size: .95em; }
  .body p { margin: .65em 0; }
  .posted-status { color: #444; font-size: .95em; margin: .3rem 0 .6rem; font-style: italic; }
  .posted { margin-top: 1.6rem; padding: .7rem 1rem .4rem; border-top: 3px double #777;
            border-left: 4px solid #1a5276; background: #f4f6f8; }
  .posted-head { margin: 0 0 .25rem; font-weight: bold; }
  .posted-badge { display: inline-block; padding: 0 .45em; margin-right: .5em; border: 1px solid #1a5276;
                  border-radius: 3px; font-size: .8em; letter-spacing: .03em; text-transform: uppercase;
                  color: #1a5276; vertical-align: middle; }
  .posted-catchline { margin: 0 0 .5rem; color: #444; font-size: .95em; }
  .pm { text-decoration: none; color: inherit; font-weight: bold; }
  .pm:hover { color: #1a5276; }
  .star { color: #8a6d1a; font-size: .85em; vertical-align: super; }
  del.redline { text-decoration: line-through; color: #8b2500; }
  ins.redline { text-decoration: underline; color: #1a5f2a; }
  .fn-ref { text-decoration: none; }
  .fn { font-size: .93em; }
  .figure { font-style: italic; color: #555; }
  pre.tbl { font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
            font-size: .85em; overflow-x: auto; line-height: 1.45; }
  pre.cols { font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
             font-size: .8em; overflow-x: auto; line-height: 1.4; }
  .tblwrap { overflow-x: auto; margin: 1em 0; }
  table.tbl-prose { border-collapse: collapse; font-size: .88em;
                    line-height: 1.4; min-width: 100%; }
  table.tbl-prose caption { caption-side: top; text-align: left;
                            font-weight: bold; padding-bottom: .4em; }
  table.tbl-prose th, table.tbl-prose td { border: 1px solid #ccc;
            padding: .4em .55em; text-align: left; vertical-align: top; }
  table.tbl-prose th { background: #f4f4f2; font-weight: bold; }
  blockquote { margin: .8em 0 .8em 2.2em; padding-left: .9em;
               border-left: 2px solid #ccc; }
  .srcs { margin-top: 1.2rem; font-size: .95em; }
  .ind1 { margin-left: 1.6rem; }
  .ind2 { margin-left: 3.2rem; }
  .ind3 { margin-left: 4.8rem; }
  .ind4 { margin-left: 6.4rem; }
  .candidates li { margin: .4em 0; }
  .pager { margin: 1.2rem 0; }
  td.num, td.eff { white-space: nowrap; }
  span.status { color: #a33; font-size: .85em; }
  span.earlier-version { color: #8a6d1a; font-size: .85em; font-style: italic; }
  p.bulk { margin-top: 2rem; font-size: .9em; color: #666; }
  footer { margin-top: 3rem; padding-top: 1rem; border-top: 1px solid #ddd;
           color: #666; font-size: .85em; }
  @media (prefers-color-scheme: dark) {
    body { background: #16181d; color: #d8d8d4; }
    .meta { color: #aaa; } .meta b { color: #d8d8d4; }
    a { color: #7fb3d5; }
    .counts { background: #23262d; }
    .date-note { border-color: #3a3e47; border-left-color: #777; color: #a8a8a4; }
    .date-note-label { color: #999; }
    body { --du-bg: #5a4500; --du-line: #e0b040; }
    details.defterm { border-color: #3a3e47; }
    details.defterm-notes { color: #a8a8a4; }
    .defterm-body blockquote { border-color: #666; }
    .posted { background: #1e2228; border-top-color: #777; border-left-color: #7fb3d5; }
    .posted-badge { color: #7fb3d5; border-color: #7fb3d5; }
    .posted-status, .posted-catchline { color: #aaa; }
    .star { color: #c9a227; }
    span.earlier-version { color: #c9a227; }
    del.redline { color: #e07a5f; } ins.redline { color: #7fd58a; }
    .figure { color: #999; }
    blockquote { border-color: #444; }
    table.tbl-prose th, table.tbl-prose td { border-color: #3a3e47; }
    table.tbl-prose th { background: #23262d; color: #d8d8d4; }
    footer { border-color: #333; color: #999; }
  }
"""

# Wording RATIFIED by JT 2026-07-30 (PLAN-web-interface §4.1).
DISCLAIMER = (
    "Unofficial copy, served from the <a href=\"https://ndlaw.org/\">ndlaw</a> "
    "corpus (<a href=\"https://creativecommons.org/publicdomain/zero/1.0/\">CC0</a>), "
    "compiled from public sources with extensive validation. Validation is "
    "not complete and some work remains to verify clean text from imperfect "
    "and inconsistent sources. Not an official publication of the State of "
    "North Dakota or its courts. Verify against an official source before "
    "citing in an official filing with a court or other tribunal."
)

_OFFICIAL_PHRASE = "an official source"

# Per-corpus official-source fallbacks for the footer link, used when a
# document carries no URL of its own. Phase B extends per-document links
# from jetcite's official-URL generators (text_citations.url already
# proves the pattern: ndlegis.gov/cencode/tNNcNN.pdf#nameddest=...).
OFFICIAL_FALLBACK = {
    "opinions": "https://www.ndcourts.gov/supreme-court/opinions",
    "ndcc": "https://ndlegis.gov/general-information/north-dakota-century-code",
    "ndac": "https://ndlegis.gov/agency-rules/north-dakota-administrative-code",
    "const": "https://ndlegis.gov/constitution",
    "rule": "https://www.ndcourts.gov/legal-resources/rules",
    "ag": "https://attorneygeneral.nd.gov/",
    "jeac": "https://www.ndcourts.gov/committees/judicial-ethics-advisory-committee",
    "sl": "https://ndlegis.gov/research-center/library/session-laws",
}


# Data-currency line for the footer, set once at server startup by
# web.register() (DB-file mtime + MAX(date_filed)). None outside the
# server (CLI renderers, tests that never call register), and the footer
# then omits the line rather than guessing.
DATA_STAMP: str | None = None


def set_data_stamp(stamp: str | None) -> None:
    global DATA_STAMP
    DATA_STAMP = stamp


def disclaimer_html(official_url: str | None = None) -> str:
    """The footer disclaimer; when a document-specific (or per-corpus)
    official URL is known, the ratified phrase 'an official source'
    becomes the link — the instruction and its destination live in the
    same sentence."""
    if not official_url:
        return DISCLAIMER
    link = (f'<a href="{html.escape(official_url, quote=True)}">'
            f"{_OFFICIAL_PHRASE}</a>")
    return DISCLAIMER.replace(_OFFICIAL_PHRASE, link, 1)


def page(title: str, body: str, *, h1: str | None = None,
         official_url: str | None = None, canonical: str | None = None) -> str:
    """Wrap ``body`` (already-safe HTML) in the shared page shell.

    ``canonical`` names the preferred URL when a document is reachable at more
    than one (a provision answers to both ``/rule/ndrappp/4`` and the short
    ``/ndrappp4``); both serve 200, and this is what tells a tool which one to
    quote."""
    link = ""
    if canonical:
        link = (f'\n<link rel="canonical" '
                f'href="{html.escape(canonical, quote=True)}">')
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex, nofollow">
<title>{html.escape(title)}</title>{link}
<style>{_STYLE}</style>
</head>
<body>
{f'<h1>{html.escape(h1)}</h1>' if h1 else ''}
{body}
<footer>{disclaimer_html(official_url)}{f'<br>{html.escape(DATA_STAMP)}' if DATA_STAMP else ''}</footer>
</body>
</html>
"""


# ---------------------------------------------------------------------------
# opinion-body renderer
# ---------------------------------------------------------------------------

_H2_LABELS = {"Concurrence", "Dissent", "On Rehearing", "Concurrence in Part"}
_MD_HEAD = re.compile(r"^##\s*(.+?)\s*$")
# standalone section-furniture lines render as headings (JT 2026-08-06, the
# syllabus-restore eyeball round): both syllabus forms as printed, plus the
# West structural labels the texts carry. Full-line anchored so body prose
# mentioning "opinion" is never caught.
_SYLLABUS = re.compile(
    r"^(?:Syllabus (?:of|by) the Court\.?"
    r"|Synopsis"
    r"|Attorneys and Law Firms"
    r"|Opinion)$")
_FOOTNOTES_HEAD = re.compile(r"^FOOTNOTES?$")
_FIGURE = re.compile(r"^\[Figure \d+")
# body opener, both notations: the `[nN]` corpus form and the legacy `N.`
_FN_BODY = re.compile(r"^(?:\[n(\d{1,3})\]|(\d{1,3})\.)\s")
_PARA = re.compile(r"\[¶\s?(\d+)\]")
_STAR = re.compile(r"\[\*(\d+)\]")
# Second-series star page in dual-paginated West texts. BRACKETED as of
# 2026-08-04 (JT: both series in square brackets) — the storage now matches
# what this renderer always displayed. The bare `**NNN` form is gone from the
# corpus; nothing should reintroduce it.
_STAR2 = re.compile(r"\[\*\*(\d{1,4})\]")
# Redline notation (JT 2026-08-17): where the court PRINTED a struck/underlined
# amendment — a quoted bill in session-law form, a rule-amendment order — the
# storage keeps both states in CriticMarkup: `{--struck--}` and `{++added++}`.
# The braces are collision-free in this corpus (0 hits before adoption); the
# renderer shows them as <del>/<ins>. Struck spans are the court's text too
# (an opinion may argue from the deleted words), so nothing is dropped.
_CRITIC_DEL = re.compile(r"\{--(.+?)--\}", re.S)
_CRITIC_INS = re.compile(r"\{\+\+(.+?)\+\+\}", re.S)
# Inline footnote CALL — the sigilled `[nN]` form only (JT 2026-08-04). The
# bare `[N]` must not be linked: treatise subdivisions (`§ 34.11[5]`),
# bracketed pages (`490 U.S. [163]`) and the courts' own enumerators
# ("described in [1] or [2]") share that shape, and linking them silently
# turned the court's own text into footnote references.
_FN_REF = re.compile(r"\[n(\d{1,3})\]")
# West italics: *span* where the span starts with a letter/quote/paren and
# contains a letter. (?<![\w*]) / (?![\w*]) keep ** star pages and ***
# omissions out; the no-digit start keeps "[*458] text [*463]" out.
# Closing star: the CL lineage often GLUES the close to the next word
# ("*Amegard v. Cayko,*2010 ND 83"), so a following word char is allowed;
# (?<!\[) keeps a [*N] star-page marker from serving as a fake closer,
# (?!\*) keeps ** pairs out, and the 250-char content cap keeps a
# mis-paired stray star from minting an absurd page-long "span"
# (italicized law-review titles, the longest genuine class, run ~160).
# `$` is in the opening class because emphasis legitimately begins with it:
# forfeiture case names (*State v. $33,000.00 U.S. Currency*) and appropriation
# amounts the court italicized (2018 ND 189 ¶ 29, archive `<em>$300,000 to an
# organization that provides workplace safety</em>`). 8 such spans across 4
# opinions rendered as literal asterisks until it was added. Digits stay OUT —
# a leading digit is a star page, not a span.
_ITAL = re.compile(
    r"(?<![\w*])\*(?=[^*\n]*[A-Za-z])"
    r"([A-Za-z(\"'‘“§$][^*\n]{0,250}?[^\s*]|[A-Za-z])(?<!\[)\*(?!\*)")


_BARE_ITAL_LINE = re.compile(r"^\*[^*\n]{1,80}\*[,.;:]?$")
_TERMINAL = re.compile(r"[.?!:;\"'’”)\]]$")


def _logical_lines(text: str) -> list[str]:
    """Rejoin space-indented continuation lines onto their predecessor.

    Tab-leading lines are Contract-7 block-quote paragraphs — never joined.
    A column-0 line that is a BARE italic span ("*may*") is a CL-lineage
    mid-sentence split: it joins the previous line when that line ends
    mid-sentence, and pulls the next line up when it starts lowercase.
    """
    out: list[str] = []
    pulled_span = False
    for raw in text.split("\n"):
        if (raw[:1] == " " and raw.strip()
                and out and out[-1].strip()):
            out[-1] = out[-1].rstrip() + " " + raw.strip()
            pulled_span = False
        elif (_BARE_ITAL_LINE.match(raw) and out and out[-1].strip()
                and not _TERMINAL.search(out[-1].rstrip())):
            out[-1] = out[-1].rstrip() + " " + raw.strip()
            pulled_span = True
        elif (pulled_span and raw[:1].isalpha() and raw[:1].islower()
                and out):
            out[-1] = out[-1].rstrip() + " " + raw.strip()
            pulled_span = False
        else:
            out.append(raw)
            pulled_span = False
    return out


# ---------------------------------------------------------------------------
# front matter (JT 2026-10-14, ndlaw.org/2023ND103 review): the caption block
# above the first [¶N] / byline is stored with the slip's PDF line breaks.
# Through _logical_lines every wrapped line rendered as its own paragraph
# ("…East Central Judicial District," / "the Honorable…"; "MacKenzie L." /
# "Hertz…"), a space-led " v." fused onto the plaintiff's line, and in 554
# 2019–23 slips the space-led running caption fused onto the last counsel line
# ("…submitted on brief. State v. Heinrich No. 20220339"). Render-side only;
# storage untouched. Each blank-line stanza is either LINE-SET (caption, court
# title, filed stamp, running caption + docket: breaks kept as <br>) or PROSE
# (appeal-from, byline, counsel: wrapped lines rejoined).
# ---------------------------------------------------------------------------

_BR = "\x01"  # in-paragraph line break, emitted as <br> after escaping
_FM_MAX_LINES = 120
_FM_MAX_CHARS = 400
_ROLE = re.compile(
    r"\b(?:Plaintiffs?|Defendants?|Petitioners?|Respondents?|Appellants?|Appellees?"
    r"|Intervenors?|Claimants?|Garnishees?|Movants?|Complainants?)\b")
_CONNECTOR = re.compile(r"^(?:v\.?|vs\.?|and|-and-|-vs-)$")
_COURT_TITLE = re.compile(
    r"^(?:FILED\b|IN THE (?:SUPREME )?COURT|I N +T H E\b|STATE OF NORTH DAKOTA$"
    r"|(?:NORTH DAKOTA )?COURT OF APPEALS)")
_DOCKET = re.compile(r"^(?:Civil |Criminal |Crim\. |Civ\. )?Nos?\.\s?\d")
# a rule, a table sentinel or a figure line is a block of its own, never
# joined into the prose around it
_RULE_LINE = re.compile(r"^(?:-{3,}|\x00TBL\d+\x00|\[Figure \d+.*)$")
_INITIAL_END = re.compile(r"(?:^|[\s(])[A-Z]\.$")
# a line that is a block by itself: the neutral cite, an all-caps disposition
# or title ("REVERSED.", "INTERIM SUSPENSION ORDERED"), the per curiam line
_CITE_LINE = re.compile(r"^\d{4} ND (?:App )?\d+$")


def _standalone(s: str) -> bool:
    letters = re.sub(r"[^A-Za-z]", "", s)
    return bool(_CITE_LINE.match(s) or re.match(r"Per Curiam\.?$", s)
                or (len(letters) >= 4 and letters.isupper()))


def _front_matter_end(raw: list[str]) -> int | None:
    """Index of the first line past the front matter — the first [¶N] line,
    writing byline, syllabus heading (star-prefixed too: "[*582] Syllabus by
    the Court") or ## label — or None when none falls within the first
    _FM_MAX_LINES lines, or a line on the way is paragraph-long (an opinion
    body with no caption block: the early CL lineage), or nothing above it
    reads as a caption (court title, cite, docket, party role or "v.")."""
    for i, ln in enumerate(raw[:_FM_MAX_LINES]):
        s = ln.strip()
        s2 = _HEAD_STAR.sub("", s, count=1)
        if (re.match(r"\[¶\s?\d+\]", s) or WRITING_SEP.match(ln.lstrip("\t"))
                or _SYLLABUS.match(s2) or re.match(r"Syllabus\b", s2)
                or _MD_HEAD.match(s)
                or _FOOTNOTES_HEAD.match(s)):
            caption = any(
                _COURT_TITLE.match(x) or _CITE_LINE.match(x) or _DOCKET.match(x)
                or _ROLE.search(x) or _CONNECTOR.match(x)
                for x in (r.strip() for r in raw[:i]))
            return i if caption else None
        if len(s) > _FM_MAX_CHARS:
            return None
    return None


def _is_line_set(stanza: list[str]) -> bool:
    ss = [ln.strip() for ln in stanza]
    return bool(_COURT_TITLE.match(ss[0]) or _DOCKET.match(ss[-1])
                or any(_ROLE.search(s) or _CONNECTOR.match(s) for s in ss)
                or (len(ss) == 1 and _standalone(ss[0])))


def _prose_lines(stanza: list[str]) -> list[str]:
    """Rejoin a prose stanza's wrapped lines. A line ending a sentence (., :)
    still ends its paragraph when the next line opens uppercase — the archive
    era stores one paragraph per line with no blank between ("…Judge." /
    "AFFIRMED." / "Opinion of the Court by…"; two counsel entries) — unless it
    ends on an initial ("MacKenzie L." / "Hertz")."""
    paras: list[str] = []
    cur = ""
    for ln in stanza:
        s = ln.strip()
        if not cur:
            cur = s
            continue
        if ((re.search(r"[.:]$", cur) and not _INITIAL_END.search(cur)
                and not s[:1].islower())
                or _standalone(cur) or _standalone(s)):
            paras.append(cur)
            cur = s
        else:
            cur = cur + " " + s
    if cur:
        paras.append(cur)
    return paras


def _caption_stop(st: list[str]) -> bool:
    """A stanza that can never be part of a party name."""
    s = st[0].strip()
    return bool(_COURT_TITLE.match(s) or _DOCKET.match(st[-1].strip()) or _RULE_LINE.match(s)
                or _CONNECTOR.match(s) or (len(st) == 1 and _standalone(s)))


def _bare_role(st: list[str]) -> bool:
    """A stanza of role words only, stranded from the party it belongs to
    (the slip right-aligns roles; extraction can drop them below the caption)."""
    rest = _ROLE.sub("", " ".join(ln.strip() for ln in st))
    return bool(_ROLE.search(" ".join(st))) and not re.sub(r"[\s,.;]|\band\b", "", rest)


def _glue_caption(stanzas: list[list[str]]) -> list[list[str]]:
    """Rejoin a caption stored one slip line per blank-separated stanza (2,857
    opinions, 1997–2026: "A, Plaintiff" / "" / "v." / "" / "B, Defendant"; 2026
    ND 67's defendants over six stanzas). A lone connector stanza glues the
    party before it to the party after it into one line-set. A party spread
    over several stanzas runs to its first role-bearing stanza (at most 12);
    without a role, the party is the next stanza alone. Its wrapped lines
    rejoin with spaces; the connectors keep their own lines. The party before
    the connector must read as one (a role, a connector, or a trailing comma):
    not a disposition ("MOTION TO DISMISS APPEAL GRANTED." / "and"). A
    connector between two complete captions (consolidated cases: "A v. B" /
    "and" / "C v. D") is left alone."""
    def has_conn(s: list[str]) -> bool:
        return any(_CONNECTOR.match(ln.strip()) for ln in s)

    out: list[list[str]] = []
    i = 0
    while i < len(stanzas):
        st = stanzas[i]
        left = out[-1] if out else None
        if (len(st) == 1 and _CONNECTOR.match(st[0].strip()) and left
                and not _caption_stop(left)
                and (any(_ROLE.search(ln) for ln in left) or has_conn(left)
                     or left[-1].strip().endswith(","))):
            j, party = i + 1, []
            while j < len(stanzas) and j <= i + 12 and not _caption_stop(stanzas[j]):
                if _bare_role(stanzas[j]):
                    break  # a stranded role ("Petitioner and Appellee") is not this party's
                if has_conn(stanzas[j]):
                    party = []
                    break
                party.append(stanzas[j])
                if any(_ROLE.search(ln) for ln in stanzas[j]):
                    break
                j += 1
            if party and not any(_ROLE.search(ln) for ln in party[-1]):
                party = party[:1]
            if party and has_conn(left) and not any(_ROLE.search(ln) for ln in party[-1]):
                party = []  # "A v. B" / "and" / "In the Interest of X" / "C v. D"
            if party:
                lines = (party[0] if len(party) == 1
                         else [" ".join(ln.strip() for p in party for ln in p)])
                out[-1] = out[-1] + [st[0]] + lines
                i += 1 + len(party)
                continue
        out.append(st)
        i += 1
    return out


def _front_matter_lines(raw: list[str]) -> list[str]:
    """Logical lines for the front matter: one per paragraph, blank between,
    line-set breaks carried as _BR. Front matter is never quoted matter, so
    leading tabs go (the 45 tab-led running captions/titles, 2026-10-14)."""
    stanzas: list[list[str]] = []
    cur: list[str] = []
    for ln in raw:
        s = ln.strip()
        if not s:
            if cur:
                stanzas.append(cur)
                cur = []
            continue
        if cur and (
                # a space-led line after a sentence end opens a new block:
                # the 2019–23 running caption under the counsel lines
                (ln[:1] in " \t" and re.search(r"[.;:]$", cur[-1].strip())
                 and not _INITIAL_END.search(cur[-1].strip()))
                or _RULE_LINE.match(s) or _RULE_LINE.match(cur[-1].strip())):
            stanzas.append(cur)
            cur = []
        cur.append(ln)
    if cur:
        stanzas.append(cur)

    # A prose stanza cut mid-sentence by a stored blank line (the 2010s
    # archive form: "…South Central Judicial" / "" / "District, the
    # Honorable…"; "…N.D. 58501," / "" / "for plaintiff and appellant.")
    # continues into the next prose stanza.
    merged: list[list[str]] = []
    for st in stanzas:
        if (merged and not _is_line_set(merged[-1]) and not _is_line_set(st)
                and not _RULE_LINE.match(st[0].strip())
                and not _RULE_LINE.match(merged[-1][-1].strip())
                and (re.search(r"[\w,]$", merged[-1][-1].strip())
                     or st[0].strip()[:1].islower())):
            merged[-1].extend(st)
        else:
            merged.append(st)

    out: list[str] = []
    for st in _glue_caption(merged):
        paras = ([_BR.join(ln.strip() for ln in st)] if _is_line_set(st)
                 else _prose_lines(st))
        for p in paras:
            out.extend([p, ""])
    return out


# Separate-writing author line ("VANDE WALLE, Justice, concurring specially.",
# "LEVINE, Justice, dissenting.") — the boundary that ends a per-writing
# FOOTNOTES section (convention ratified by JT 2026-07-29: each writing keeps
# its own FOOTNOTES section, numbering as printed, placed at the end of that
# writing). Shared by the renderer and the section-lift tooling.
# `^ *` (spaces only, never tab): space-led separators exist in storage
# (134 sites, 2019–24 band) and must still read as boundaries; a tab-led
# author line is block-quoted text and must keep failing.
WRITING_SEP = re.compile("^ *" + proofread.WRITING_SEP_PAT)


# Top-level section numeral on its own line — "I", "II.", "XI". The corpus
# stores section furniture as bare lines in every era (census 2026-08-09:
# 4,576 opinions, zero heading forms), so heading-ness is a RENDER decision
# (JT 2026-08-14: renderer-side, storage untouched).
_ROMAN_LINE = re.compile(r"^(?=[IVX])(X{0,3})(IX|IV|V?I{0,3})\.?$")
# A heading may carry the page break it opens on: `[*241] I` (both `I`s of
# 265 N.W.2d 239 do; 81 pre-1997 and 83 modern opinions, 2026-09-18). The
# marker is stripped for the heading test and kept in the render (its anchor
# survives because heads render AFTER the star substitution).
_HEAD_STAR = re.compile(r"^\[\*\*?\d{1,4}\]\s*")
# Second-level letter heading under a promoted Roman section — "A", "B.".
_ALPHA_LINE = re.compile(r"^[A-H]\.?$")


def _head_token(raw: str) -> str | None:
    """The heading candidate on a column-0 line, or None: strips one leading
    star marker and returns the remaining text when it is a bare numeral or
    letter; tab-led lines are quoted material and never candidates."""
    if raw.startswith("\t"):
        return None
    s = _HEAD_STAR.sub("", raw.strip(), count=1)
    return s if (_ROMAN_LINE.match(s) or _ALPHA_LINE.match(s)) else None


def _roman_val(s: str) -> int:
    s = s.rstrip(".")
    vals = {"I": 1, "V": 5, "X": 10}
    total, prev = 0, 0
    for ch in reversed(s):
        v = vals[ch]
        total = total - v if v < prev else total + v
        prev = max(prev, v)
    return total


def _roman_section_heads(lines: list[str], sections) -> set[int]:
    """Line indexes to render as ``<h3 class="section">`` (JT 2026-08-14).

    Top-level Roman section numerals sit one level below the ``<h2>``
    byline. Promotion is deliberately strict — a missed heading renders as
    the plain ``<p>`` it always was, but a wrongly promoted enumerator
    would restyle the court's quoted material — so every gate errs toward
    NOT promoting:

    * modern-format opinions only (a ``[¶N]`` marker present). Pre-1997
      texts quote complaints and findings with column-0 Roman paragraph
      enumerators ("XI." / "That Defendant has not…"), the exact false
      positive; the modern band tab-indents quotes (Contract 7).
    * column 0 only — a tab-led numeral is inside a block quote.
    * outside FOOTNOTE sections.
    * strict arithmetic sequence from I within a writing segment
      (WRITING_SEP resets; a fresh "I" may also restart a run mid-segment,
      e.g. an appended rehearing), with at least two members — a lone "I"
      is as likely an OCR fragment as a heading. Sequences broken by a
      mis-stored sibling (census 2026-08-14: ~640 lines corpus-wide, the
      space-led/one-line storage defect queues) stay plain paragraphs and
      heal automatically as those storage repairs land.
    * one sequence exception (JT 2026-08-14, 2017 ND 152): a numeral
      EQUAL to the last accepted one — the court's own duplicate section
      heading, confirmed against the slip PDF — promotes too, but only
      when body content (a ``[¶N]`` line) still follows it. The census of
      the whole class is 18 lines: 15 are genuine duplicate headings
      flanked by body paragraphs; 3 are stray trailing numerals after the
      signature block at end-of-document (a storage artifact, not a
      heading), and the content-follows condition is exactly what
      separates them. ``expected`` does not advance on a duplicate, so a
      court that recovers its numbering afterward still sequences.

    **2026-09-18 (JT: "build both"):** the modern-band gate (a ``[¶N]``
    marker present) is gone — the sequence gate alone decides. Two things
    changed since 08-14: Contract 7 tab-led every block quote in every
    era, so a quoted complaint's enumerators are excluded by the column-0
    rule, not the era; and the CAP page image for 265 N.W.2d 239 shows the
    print centring a standalone numeral whether it heads an analysis
    section or an enumerated summary of contentions — the display is the
    same either way, so promotion is print fidelity. A star marker glued
    to the numeral (``[*241] I``) no longer breaks the run.
    """
    fn_ranges = [(h, end) for h, _, end in sections]
    seg_at = _segments(lines)
    cands: list[tuple[int, int]] = []          # (line_idx, numeral value)
    for i, raw in enumerate(lines):
        tok = _head_token(raw)
        if (tok and _ROMAN_LINE.match(tok)
                and not any(h < i < e for h, e in fn_ranges)):
            cands.append((i, _roman_val(tok)))
    return _sequence_heads(lines, seg_at, cands, key=lambda i: seg_at[i])


def _segments(lines: list[str]) -> list[int]:
    """Writing-segment index per line (a byline starts a new segment)."""
    seg = 0
    out: list[int] = []
    for raw in lines:
        if WRITING_SEP.match(raw):
            seg += 1
        out.append(seg)
    return out


def _sequence_heads(lines: list[str], seg_at: list[int],
                    cands: list[tuple[int, int]], key) -> set[int]:
    """Promote the candidates that form a strict run 1, 2, 3 … within each
    group ``key(line_idx)`` (a writing segment for Roman heads, an enclosing
    Roman section for letter heads), at least two members per group. A value
    equal to the last accepted one is the court's own duplicate heading and
    promotes when body content still follows in the same segment (2017 ND
    152); ``expected`` does not advance on it."""
    def _body_follows(i: int) -> bool:
        sg = seg_at[i]
        for j in range(i + 1, len(lines)):
            if seg_at[j] != sg:
                return False
            if lines[j].strip() and _head_token(lines[j]) is None:
                return True
        return False

    expected: dict = {}
    last: dict = {}                            # group -> last accepted value
    ok: dict[int, object] = {}                 # line_idx -> group
    for i, v in cands:
        g = key(i)
        if g is None:
            continue
        if v == 1:
            expected[g] = 2
            last[g] = 1
            ok[i] = g
        elif expected.get(g) == v:
            expected[g] = v + 1
            last[g] = v
            ok[i] = g
        elif last.get(g) == v and _body_follows(i):
            ok[i] = g                          # duplicate heading; expected stays
    per_group: dict = {}
    for g in ok.values():
        per_group[g] = per_group.get(g, 0) + 1
    return {i for i, g in ok.items() if per_group[g] >= 2}


def _alpha_section_heads(lines: list[str], sections, roman_heads: set[int]) -> set[int]:
    """Line indexes to render as ``<h4 class="subsection">`` (JT 2026-09-18,
    "build both"): the letter sub-headings "A", "B", "C" one level below the
    Roman sections. The slip centres them exactly as it centres the
    numerals (2025 ND 8: I/II/III and A/B/C at the same column, body at
    column 0), so left-justified letters were the renderer's defect, not
    the court's layout. Same strictness as the Roman rule, plus one more
    gate: a letter run counts only INSIDE a promoted Roman section (its
    group is the nearest promoted numeral above it in the same writing
    segment); a run that follows a byline directly, or a lone "A", stays
    the plain paragraph it was — erring toward not promoting."""
    if not roman_heads:
        return set()
    fn_ranges = [(h, end) for h, _, end in sections]
    seg_at = _segments(lines)
    heads = sorted(roman_heads)
    cands: list[tuple[int, int]] = []
    for i, raw in enumerate(lines):
        tok = _head_token(raw)
        if (tok and _ALPHA_LINE.match(tok)
                and not any(h < i < e for h, e in fn_ranges)):
            cands.append((i, ord(tok[0]) - ord("A") + 1))

    def enclosing(i: int):
        best = None
        for h in heads:
            if h < i and seg_at[h] == seg_at[i]:
                best = h
            elif h > i:
                break
        return best
    return _sequence_heads(lines, seg_at, cands, key=enclosing)


def _collect_footnote_sections(lines: list[str]):
    """``[(head_idx, nums, end_idx)]`` for every FOOTNOTES heading.

    A section's region runs from its heading to the next separate-writing
    author line (per-writing sections, JT 2026-07-29) or the next heading /
    end of document. Numbers are the ``N.`` body openers inside the region.
    """
    heads = [i for i, ln in enumerate(lines)
             if _FOOTNOTES_HEAD.match(ln.strip())]
    sections = []
    for k, h in enumerate(heads):
        limit = heads[k + 1] if k + 1 < len(heads) else len(lines)
        end = limit
        for j in range(h + 1, limit):
            # a following writing ends the section — byline form, or the
            # signature-form concurrence ("I concur in the result." + name)
            # that WRITING_SEP cannot see (JT web review 2026-08-06)
            if WRITING_SEP.match(lines[j]) or re.match(
                    r"I (?:respectfully )?(?:concur|dissent)",
                    lines[j].strip()):
                end = j
                break
        nums = {(m.group(1) or m.group(2)) for ln2 in lines[h + 1:end]
                if (m := _FN_BODY.match(ln2.strip()))}
        sections.append((h, nums, end))
    return sections


_TABLE_ANCHOR = re.compile(r"^\[Table \d+\]$")
_DASH_RULE = re.compile(r"^-{3,}(\s+-+)*\s*$")


def _extract_table_blocks(text: str):
    """Pull ``[Table N]`` + monospace block out before line-joining.

    The block is the anchor line plus following non-blank lines; a single
    blank line continues the block only in the title pattern (title, blank,
    header, dash rule). Right-aligned cells give the block leading-space
    lines that ``_logical_lines`` would otherwise merge away.
    """
    lines = text.split("\n")
    blocks: list[str] = []
    out: list[str] = []
    i = 0
    while i < len(lines):
        if not _TABLE_ANCHOR.match(lines[i].strip()):
            out.append(lines[i])
            i += 1
            continue
        blk = [lines[i]]
        j = i + 1
        while j < len(lines):
            if lines[j].strip():
                blk.append(lines[j])
                j += 1
                continue
            nxt = lines[j + 1].strip() if j + 1 < len(lines) else ""
            nxt2 = lines[j + 2].strip() if j + 2 < len(lines) else ""
            if nxt and (_DASH_RULE.match(nxt) or _DASH_RULE.match(nxt2)
                        # headerless title pattern (2026-08-17): title, blank,
                        # then rows with two-space column gaps and no rule
                        or (len(blk) == 2 and re.search(r"\S {2,}\S", nxt))):
                blk.append(lines[j])
                j += 1
                continue
            break
        blocks.append("\n".join(blk))
        out.append(f"\x00TBL{len(blocks) - 1}\x00")
        i = j
    return "\n".join(out), blocks


def render_body(text: str, tables: dict | None = None, cite_rows=None) -> str:
    """Escape-then-transform ``text_content`` into fidelity-first HTML.

    ``tables`` maps a ``[Table N]`` index to its tables.db row (``layout`` and
    ``render_html``). A ``layout='prose'`` table renders as that real HTML
    table instead of the fixed-width ``<pre>``: its cells are sentences, so
    a monospace grid is both far too wide and silently shows the corpus's
    ``*…*`` emphasis markers as literal asterisks (JT 2026-08-24). Numeric
    tables — every table before 2026 ND 34 — keep the ``<pre>`` verbatim, and
    an install with no tables.db falls back to it for everything.
    """
    text, tbl_blocks = _extract_table_blocks(text)
    raw_lines = text.split("\n")
    fm_end = _front_matter_end(raw_lines)
    if fm_end:
        lines = (_front_matter_lines(raw_lines[:fm_end])
                 + _logical_lines("\n".join(raw_lines[fm_end:])))
    else:
        lines = _logical_lines(text)
    sections = _collect_footnote_sections(lines)
    head_idxs = {h for h, _, _ in sections}
    roman_heads = _roman_section_heads(lines, sections)
    alpha_heads = _alpha_section_heads(lines, sections, roman_heads)

    # Headingless opinions (the 2026-08-05 witness batches) carry `[nN]`
    # definitions with no FOOTNOTES heading to section them. When no heading
    # exists, every line-leading `[nN]` label is a definition anchor and the
    # inline calls link to it (JT 2026-08-05) — first occurrence per number
    # wins, matching the sectioned path's duplicate discipline.
    headless_defs: dict[str, int] = {}
    if not sections:
        for i, ln in enumerate(lines):
            if ln.startswith("\t"):
                continue  # tab-opened = quoted material, never a def anchor
            m = re.match(r"\[n(\d{1,3})\]\s", ln.strip())
            if m and m.group(1) not in headless_defs:
                headless_defs[m.group(1)] = i

    # A body may span several paragraphs (quoted policy text, a./b. lists):
    # every line from one opener to the next keeps the fn styling and the ↩
    # back-link sits on the body's LAST paragraph (JT 2026-08-05).
    # {line_idx: (kind, n, is_last)} for the headingless path.
    headless_rng: dict[int, tuple[str, str, bool]] = {}
    if headless_defs:
        order = sorted((i, n) for n, i in headless_defs.items())
        for k, (i, n) in enumerate(order):
            end = order[k + 1][0] if k + 1 < len(order) else len(lines)
            # Contract 9 places defs at the end of their WRITING, so a
            # following separate writing (byline or signature-form
            # concurrence) is NOT def-body continuation — 10 fleet opinions
            # carry one (the 2021 ND 228 ↩ landed after "I concur in the
            # result. Gerald W. VandeWalle"; JT web review 2026-08-06)
            for j in range(i + 1, end):
                s = lines[j].strip()
                # a [¶N] body paragraph is never definition continuation
                # either — 1999 ND 150 stores its ¶30 signature panel AFTER
                # the defs, and the fn2 body swallowed it plus the following
                # label line, parking the ↩ on "Concurrence" (JT web review
                # 2026-08-14)
                if (WRITING_SEP.match(lines[j])
                        or re.match(r"I (?:respectfully )?(?:concur|dissent)", s)
                        or re.match(r"\[¶\d+\]", s)):
                    end = j
                    break
            last_nb = max((j for j in range(i, end) if lines[j].strip()),
                          default=i)
            headless_rng[i] = ("open", n, last_nb == i)
            for j in range(i + 1, end):
                headless_rng[j] = ("cont", n, j == last_nb)

    # sectioned-path body ranges, same one-opener-to-the-next rule
    sec_rng: dict[int, tuple[str, int, str, bool]] = {}
    for k, (h, nums, end) in enumerate(sections):
        openers: list[tuple[int, str]] = []
        seen_nums: set[str] = set()
        for i2 in range(h + 1, end):
            if lines[i2].startswith("\t"):
                # tab-opened = quoted material inside a def body (Wold's
                # fn5 committee list), never a def opener — stripping the
                # tab made inner list numbers steal the anchors from the
                # real defs below (JT web review 2026-08-06)
                continue
            bm2 = _FN_BODY.match(lines[i2].strip())
            if bm2:
                n2 = bm2.group(1) or bm2.group(2)
                if n2 in nums and n2 not in seen_nums:
                    seen_nums.add(n2)
                    openers.append((i2, n2))
        for j2, (i2, n2) in enumerate(openers):
            bend = openers[j2 + 1][0] if j2 + 1 < len(openers) else end
            last_nb = max((j3 for j3 in range(i2, bend) if lines[j3].strip()),
                          default=i2)
            sec_rng[i2] = ("open", k, n2, last_nb == i2)
            for j3 in range(i2 + 1, bend):
                sec_rng[j3] = ("cont", k, n2, j3 == last_nb)

    def sec_prefix(k: int) -> str:
        # section 1 keeps the legacy unsuffixed ids (#fn1); later writings'
        # sections are namespaced (#fn2-1)
        return "" if k == 0 else f"{k + 1}-"

    def ref_section(i: int, n: str) -> int | None:
        """Section a ``[n]`` ref at line ``i`` resolves to: its own region's
        section if inside one, else the first following section carrying n."""
        for k, (h, nums, end) in enumerate(sections):
            if h < i < end and n in nums:
                return k
            if h > i and n in nums:
                return k
        return None

    seen_para: set[str] = set()
    seen_star: set[str] = set()
    star_bands = proofread.star_bands(cite_rows)   # JT 2026-12-15: out of band = the court's text
    seen_star2: set[str] = set()
    seen_ref: set[tuple[int, str]] = set()
    seen_fn: set[tuple[int, str]] = set()
    out: list[str] = ['<div class="body">']
    quote_depth = 0

    def set_quote_depth(want: int):
        """Open/close <blockquote> so the nesting matches the leading-tab count.

        Contract 7 stores one tab per quote level, and a quotation that quotes
        something further in — a statute's lettered subdivisions, an opinion
        quoting a record that quotes a rule — carries two or three. Rendering
        every depth as one flat <blockquote> loses the structure the court set:
        2021 ND 190 ¶7 prints its N.D.C.C. 30.1-19-03(2) body at one level and
        its `a.`/`b.` items at the next (JT, 2026-08-09).
        """
        nonlocal quote_depth
        while quote_depth < want:
            out.append("<blockquote>")
            quote_depth += 1
        while quote_depth > want:
            out.append("</blockquote>")
            quote_depth -= 1

    def close_quote():
        set_quote_depth(0)

    prev_blank, prev_depth = True, 0
    for i, raw in enumerate(lines):
        stripped = raw.strip()
        if not stripped:
            prev_blank = True
            continue
        # Contract 7: tab-leading paragraph = block quote; consecutive quote
        # paragraphs (blank lines between) group into one <blockquote>, and a
        # deeper tab run nests inside the level above it.
        depth = len(raw) - len(raw.lstrip("\t"))
        # A col-0 line with NO blank line between it and a quote line above
        # is a hard line break inside that quoted paragraph (the archive's
        # <br>: a transcript's Q/A, a verdict form's answer line), not a
        # return to body text. Until 2026-09-11 it closed the blockquote and
        # the rest of the quote rendered as unquoted body paragraphs
        # (2004 ND 104 ¶3, JT web review). A [¶N] paragraph or a writing
        # byline is never continuation.
        if (depth == 0 and not prev_blank and prev_depth > 0
                and not re.match(r"\[¶\s?\d+\]", stripped)
                and not WRITING_SEP.match(raw)):
            depth = prev_depth
        prev_blank, prev_depth = False, depth
        is_quote = depth > 0
        set_quote_depth(depth)
        esc = html.escape(raw.lstrip("\t") if is_quote else raw, quote=False)

        m = _MD_HEAD.match(stripped)
        if m and m.group(1) in _H2_LABELS:
            out.append(f"<h2>{html.escape(m.group(1))}</h2>")
            continue
        if _SYLLABUS.match(stripped):
            out.append(f"<h2>{html.escape(stripped)}</h2>")
            continue
        if i in head_idxs:
            out.append(f"<h2>{html.escape(stripped)}</h2>")
            continue
        if _FIGURE.match(stripped):
            out.append(f'<p class="figure">{esc}</p>')
            continue
        tm = re.fullmatch(r"\x00TBL(\d+)\x00", stripped)
        if tm:
            blk = tbl_blocks[int(tm.group(1))]
            anchor, _, body_blk = blk.partition("\n")
            # the [Table N] line is OUR anchor (tables.db key), not the
            # court's text — never display it (JT 2026-07-29); it survives
            # only as the element id for deep links
            am = re.search(r"\d+", anchor)
            aid = f' id="table{am.group(0)}"' if am else ""
            meta = (tables or {}).get(int(am.group(0))) if am else None
            if meta and meta["layout"] == "prose" and meta["render_html"]:
                out.append(f'<div class="tblwrap"{aid}>{meta["render_html"]}</div>')
                continue
            cells = _CRITIC_DEL.sub(r"<del>\1</del>", html.escape(body_blk))   # a figure the print strikes through
            out.append(f'<pre class="tbl"{aid}>{cells}</pre>')
            continue

        in_sec = next((k for k, (h, _, end) in enumerate(sections)
                       if h < i < end), None)

        def para_sub(m: re.Match) -> str:
            n = m.group(1)
            if n in seen_para:
                return m.group(0)
            seen_para.add(n)
            return (f'<a class="pm" id="p{n}" href="#p{n}">'
                    f"[¶{n}]</a>")

        def star_sub(m: re.Match) -> str:
            n = m.group(1)
            if not proofread.in_star_band(int(n), star_bands):
                # the court's own bracketed number (2023 ND 23's `[*9919]`),
                # not a page of this opinion: plain text, no anchor
                return m.group(0)
            if n in seen_star:
                return f'<span class="star">[*{n}]</span>'
            seen_star.add(n)
            return f'<span class="star" id="star{n}">[*{n}]</span>'

        def star2_sub(m: re.Match) -> str:
            # stored and displayed bracketed (JT 2026-08-04)
            n = m.group(1)
            if not proofread.in_star_band(int(n), star_bands):
                return m.group(0)
            if n in seen_star2:
                return f'<span class="star">[**{n}]</span>'
            seen_star2.add(n)
            return f'<span class="star" id="star2-{n}">[**{n}]</span>'

        # CL splits a case name and its trailing punctuation into two
        # ADJACENT spans ("*Serr**,*at ¶ 12"): close+open collapse into
        # one span, and the print-space returns after it
        esc = re.sub(r"(?<=\S)\*\*([,.;:])\*\s*", r"\1* ", esc)

        def _ital_sub(m):
            # glued close ("*Cayko,*2010") gets its print-space back
            nxt = m.string[m.end():m.end() + 1]
            sp = " " if (nxt.isalnum() or nxt == "(") else ""
            return f"<em>{m.group(1)}</em>{sp}"
        esc = _ITAL.sub(_ital_sub, esc)
        esc = _CRITIC_DEL.sub(r'<del class="redline">\1</del>', esc)
        esc = _CRITIC_INS.sub(r'<ins class="redline">\1</ins>', esc)
        esc = _PARA.sub(para_sub, esc)
        esc = _STAR.sub(star_sub, esc)
        esc = _STAR2.sub(star2_sub, esc)

        # section headings render AFTER the marker substitutions so a
        # numeral that opens on a page break (`[*241] I`) keeps its star
        # anchor; the numeral itself is centred by the stylesheet
        if i in roman_heads:
            # top-level section numeral, one level below the byline <h2>
            out.append(f'<h3 class="section">{esc.strip()}</h3>')
            continue
        if i in alpha_heads:
            out.append(f'<h4 class="subsection">{esc.strip()}</h4>')
            continue

        # separate-writing byline ("LEVINE, Justice, dissenting.",
        # "ERICKSTAD, Chief Justice.", star-page-prefixed forms) renders as
        # a heading (JT 2026-07-29) — after the marker substitutions so a
        # leading [*N] keeps its anchor
        if WRITING_SEP.match(raw):
            out.append(f'<h2 class="byline">{esc.lstrip(" ")}</h2>')
            continue

        if in_sec is not None:
            rng = sec_rng.get(i)
            if rng:
                kind, sk, n, last = rng
                pre = sec_prefix(sk)
                back = (f' <a href="#fnref{pre}{n}">↩</a>'
                        if last and (sk, n) in seen_ref else "")
                if kind == "open":
                    seen_fn.add((sk, n))
                    # strip the stored label — the renderer supplies its own
                    # "N." Both notations: `[nN]` and the legacy `N.`
                    lbl = f"[n{n}]"
                    cut = esc.find(lbl)
                    if cut >= 0:
                        body_esc = esc[cut + len(lbl):]
                    else:
                        cut = esc.find(f"{n}.")
                        body_esc = esc[cut + len(n) + 1:] if cut >= 0 else esc
                    out.append(f'<p class="fn" id="fn{pre}{n}"><b>{n}.</b>'
                               f"{body_esc}{back}</p>")
                else:
                    # continuation paragraph of a multi-paragraph body
                    out.append(f'<p class="fn">{esc}{back}</p>')
                continue
        elif sections:
            def ref_sub(m: re.Match) -> str:
                n = m.group(1)
                k = ref_section(i, n)
                if k is None:
                    return m.group(0)
                pre = sec_prefix(k)
                anchor = ("" if (k, n) in seen_ref
                          else f' id="fnref{pre}{n}"')
                seen_ref.add((k, n))
                return (f'<a class="fn-ref"{anchor} href="#fn{pre}{n}">'
                        f"<sup>[{n}]</sup></a>")
            esc = _FN_REF.sub(ref_sub, esc)
        elif headless_defs:
            rng = headless_rng.get(i)
            if rng:
                kind, n, last = rng
                back = (f' <a href="#fnref{n}">↩</a>'
                        if last and ("h", n) in seen_ref else "")
                if kind == "open":
                    # definition opener: anchor + renderer-supplied label
                    lbl = f"[n{n}]"
                    cut = esc.find(lbl)
                    body_esc = esc[cut + len(lbl):] if cut >= 0 else esc
                    out.append(f'<p class="fn" id="fn{n}"><b>{n}.</b>'
                               f"{body_esc}{back}</p>")
                else:
                    # continuation paragraph of a multi-paragraph body
                    out.append(f'<p class="fn">{esc}{back}</p>')
                continue

            def href_sub(m: re.Match) -> str:
                n = m.group(1)
                if n not in headless_defs or headless_defs[n] <= i:
                    return m.group(0)   # no def below to land on
                anchor = ("" if ("h", n) in seen_ref
                          else f' id="fnref{n}"')
                seen_ref.add(("h", n))
                return (f'<a class="fn-ref"{anchor} href="#fn{n}">'
                        f"<sup>[{n}]</sup></a>")
            esc = _FN_REF.sub(href_sub, esc)

        # Any `[nN]` still standing is a footnote this renderer cannot link —
        # a legacy-form or duplicate site. Display it the way the pre-notation
        # text read rather than leaking the sigil: a line-leading label
        # becomes "N.", an inline call a bare superscript.
        esc = re.sub(r"^\[n(\d{1,3})\](\s)", r"<b>\1.</b>\2", esc)
        esc = _FN_REF.sub(lambda m: f"<sup>[{m.group(1)}]</sup>", esc)

        out.append(f"<p>{esc}</p>")

    close_quote()
    out.append("</div>")
    return "\n".join(out).replace(_BR, "<br>")


_DOC_COLS = re.compile(r"\S {3,}\S|^ +\S", re.M)
_DOC_FN_HEAD = "\n\nFOOTNOTES\n\n"


def render_document_body(text: str) -> str:
    """HTML for a reflowed Attorney General opinion (``text_layout='reflow'``).

    The stored conventions are the court opinions' own (paragraphs parted by a
    blank line, a block quote opening with a tab, ``[nN]`` for a footnote call
    and its definition under ``FOOTNOTES``) plus two a letter needs: a
    paragraph of several lines is a stanza (letterhead, address, signature)
    and keeps its line breaks, and a paragraph whose lines carry runs of
    spaces is a row of columns, drawn in fixed-width type so they stay
    aligned. Deliberately not ``render_body``: that one reads court front
    matter, writings and section heads, none of which a letter has."""
    body, _, notes = text.partition(_DOC_FN_HEAD)
    defs = set(re.findall(r"^\[n(\d{1,3})\]", notes, re.M))
    seen: set[str] = set()

    def calls(esc: str) -> str:
        def sub(m: re.Match) -> str:
            n = m.group(1)
            if n not in defs:
                return f"<sup>[{n}]</sup>"
            anchor = "" if n in seen else f' id="fnref{n}"'
            seen.add(n)
            return f'<a class="fn-ref"{anchor} href="#fn{n}"><sup>[{n}]</sup></a>'
        return _FN_REF.sub(sub, esc)

    out = ['<div class="body">']
    for para in body.split("\n\n"):
        if not para.strip():
            continue
        if para.startswith("\t"):
            inner = calls(html.escape(para[1:])).replace("\n", "<br>")
            out.append(f"<blockquote><p>{inner}</p></blockquote>")
        elif _DOC_COLS.search(para):
            out.append(f'<pre class="cols">{calls(html.escape(para))}</pre>')
        else:
            out.append("<p>" + calls(html.escape(para)).replace("\n", "<br>") + "</p>")
    if notes:
        out.append("<h2>FOOTNOTES</h2>")
        for para in notes.split("\n\n"):
            m = re.match(r"\[n(\d{1,3})\] ?", para)
            if not m:
                out.append(f'<p class="fn">{html.escape(para)}</p>')
                continue
            n = m.group(1)
            back = f' <a href="#fnref{n}">↩</a>' if n in seen else ""
            out.append(f'<p class="fn" id="fn{n}"><b>{n}.</b> '
                       f"{html.escape(para[m.end():])}{back}</p>")
    out.append("</div>")
    return "\n".join(out)


_BOLD = re.compile(r"\*\*([^*\n]+)\*\*")
_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
_RULE_HEADING = re.compile(r"^RULE\s+(\d+\.\d+)\b", re.I)


# ---------------------------------------------------------------------------
# rule-set index pages (/rules, /rule/{set})
# ---------------------------------------------------------------------------

_BULK_DATA_LINE = (
    '<p class="bulk">Bulk data: the complete SQLite databases are a '
    '<a href="https://github.com/jet52/ndlaw/releases">free download</a> — '
    'no need to crawl these pages.</p>')


def render_rule_sets_master(sets: list[dict]) -> str:
    """Body for /rules: every rule set with its provision count.

    ``sets``: dicts with slug, prefix, name, count.
    """
    rows = "".join(
        f'<tr><td><a href="/rule/{html.escape(s["slug"])}">'
        f'{html.escape(s["name"])}</a></td>'
        f'<td>{html.escape(s["prefix"])}</td>'
        f'<td class="num">{s["count"]}</td></tr>'
        for s in sets)
    return (
        '<p>Current North Dakota court rules, served as point-in-time '
        'versioned provisions. Each set\'s index lists its rules with the '
        'effective date of the version now in force.</p>'
        '<table class="tbl-prose"><thead><tr><th>Rule set</th>'
        '<th>Cited as</th><th>Provisions</th></tr></thead>'
        f'<tbody>{rows}</tbody></table>' + _BULK_DATA_LINE)


def dedup_designator(num: str, heading: str | None) -> str | None:
    """Drop a heading's leading designator when it repeats the provision
    number ('Appendix A' + 'APPENDIX A. SUMMONS …' -> 'SUMMONS …'). The
    stored heading stays the court's H1 verbatim; this is display only.
    None when the heading is ONLY the designator."""
    if not heading:
        return heading
    h = heading.strip()
    if h.upper().startswith(num.strip().upper()):
        rest = h[len(num.strip()):].lstrip(" .:—–-")
        return rest or None
    return heading


def render_rule_set_index(prefix: str, name: str,
                          groups: list[tuple[str, list[dict]]]) -> str:
    """Body for /rule/{set}: the set's provisions grouped (Rules / Tables /
    Appendices / Forms), each row linking its canonical page.

    Group rows: dicts with num, url, heading, status, effective.
    """
    dot = "" if prefix.endswith(".") else "."
    parts = [f'<p>Cited as <strong>{html.escape(prefix)}</strong>{dot} '
             'Dates show when the version now in force took effect; '
             'each page carries the provision\'s full version history.</p>']
    for label, rows in groups:
        if not rows:
            continue
        if label:
            parts.append(f"<h2>{html.escape(label)}</h2>")
        body = []
        for r in rows:
            status = ""
            if r["status"] and r["status"] != "active":
                status = (f' <span class="status">'
                          f'[{html.escape(r["status"])}]</span>')
            eff = html.escape(r["effective"] or "date not published")
            heading = dedup_designator(r["num"], r["heading"])
            body.append(
                f'<tr><td class="num"><a href="{html.escape(r["url"])}">'
                f'{html.escape(r["num"])}</a></td>'
                f'<td>{html.escape(heading or "")}{status}</td>'
                f'<td class="eff">{eff}</td></tr>')
        parts.append(
            '<table class="tbl-prose"><thead><tr><th></th><th>Title</th>'
            '<th>Effective</th></tr></thead>'
            f'<tbody>{"".join(body)}</tbody></table>')
    parts.append(_BULK_DATA_LINE)
    return "".join(parts)


# ---------------------------------------------------------------------------
# corpus index pages (/const, /ndcc, /ndcc/{title}, /ndac, /ndac/{title},
# /jeac) — PLAN-web-interface.md §6 as amended 2026-11-20 (Phase 1)
# ---------------------------------------------------------------------------

def _status_tag(status: str | None) -> str:
    if status and status != "active":
        return f' <span class="status">[{html.escape(status)}]</span>'
    return ""


def render_code_titles(intro: str, titles: list[dict]) -> str:
    """Body for /ndcc and /ndac: every title with its chapter counts.

    ``titles``: dicts with num, url, name, chapters (total), active.
    """
    rows = []
    for t in titles:
        counts = f'{t["active"]} of {t["chapters"]}'
        if t["active"] == t["chapters"]:
            counts = str(t["chapters"])
        rows.append(f'<tr><td class="num"><a href="{html.escape(t["url"])}">'
                    f'{html.escape(t["num"])}</a></td>'
                    f'<td>{html.escape(t["name"] or "")}</td>'
                    f'<td class="num">{counts}</td></tr>')
    return (f"<p>{intro}</p>"
            '<table class="tbl-prose"><thead><tr><th>Title</th><th>Name</th>'
            '<th>Chapters in force</th></tr></thead>'
            f'<tbody>{"".join(rows)}</tbody></table>' + _BULK_DATA_LINE)


def render_code_title(groups: list[tuple[str | None, list[dict]]], *,
                      up: tuple[str, str], prev: dict | None,
                      nxt: dict | None) -> str:
    """Body for /ndcc/{title} and /ndac/{title}: the title's chapters in code
    order, grouped under their article where the code has articles (the
    admin code does, the Century Code does not).

    ``groups``: (label or None, rows); rows are dicts with num, url,
    heading, status. ``up``: (url, label) of the corpus index.
    """
    parts = [f'<p class="meta"><a href="{html.escape(up[0])}">'
             f'{html.escape(up[1])}</a></p>']
    for label, rows in groups:
        if label:
            parts.append(f"<h2>{html.escape(label)}</h2>")
        body = "".join(
            f'<tr><td class="num"><a href="{html.escape(r["url"])}">'
            f'{html.escape(r["num"])}</a></td>'
            f'<td>{html.escape(r["heading"] or "")}'
            f'{_status_tag(r["status"])}</td></tr>'
            for r in rows)
        parts.append('<table class="tbl-prose"><thead><tr><th>Chapter</th>'
                     '<th>Heading</th></tr></thead>'
                     f'<tbody>{body}</tbody></table>')
    parts.append(browse_nav(prev, nxt))
    parts.append(_BULK_DATA_LINE)
    return "".join(parts)


def render_const_index(articles: list[dict],
                       preamble_url: str | None) -> str:
    """Body for /const: the Constitution in its current numbering, article
    by article.

    ``articles``: dicts with roman, title, sections; sections are dicts with
    num, url, heading, status.
    """
    toc = " · ".join(
        f'<a href="#art-{html.escape(a["roman"])}">{html.escape(a["roman"])}</a>'
        for a in articles)
    parts = ['<p>The Constitution of North Dakota in its current numbering. '
             'Each section\'s page carries its amendment history and '
             'point-in-time versions.</p>']
    if preamble_url:
        parts.append(f'<p><a href="{html.escape(preamble_url)}">Preamble</a>'
                     '</p>')
    parts.append(f'<p class="meta">Articles: {toc}</p>')
    for a in articles:
        head = f'Article {a["roman"]}'
        if a["title"]:
            head += f' — {a["title"]}'
        parts.append(f'<h2 id="art-{html.escape(a["roman"])}">'
                     f'{html.escape(head)}</h2>')
        body = "".join(
            f'<tr><td class="num"><a href="{html.escape(s["url"])}">'
            f'§&nbsp;{html.escape(s["num"])}</a></td>'
            f'<td>{html.escape(s["heading"] or "")}'
            f'{_status_tag(s["status"])}</td></tr>'
            for s in a["sections"])
        parts.append('<table class="tbl-prose"><thead><tr><th>Section</th>'
                     '<th>Heading</th></tr></thead>'
                     f'<tbody>{body}</tbody></table>')
    parts.append(_BULK_DATA_LINE)
    return "".join(parts)


def render_ag_years(years: list[dict]) -> str:
    """Body for /ag: every year with its opinion count, newest first.

    ``years``: dicts with year, url, count.
    """
    rows = "".join(
        f'<tr><td class="num"><a href="{html.escape(y["url"])}">'
        f'{y["year"]}</a></td><td class="num">{y["count"]}</td></tr>'
        for y in years)
    return ('<p>Opinions of the North Dakota Attorney General, 1942 to the '
            'present: legal and advisory opinions and open records and '
            'meetings opinions. Each page lists the court opinions that cite '
            'it.</p>'
            '<table class="tbl-prose"><thead><tr><th>Year</th>'
            '<th>Opinions</th></tr></thead>'
            f'<tbody>{rows}</tbody></table>' + _BULK_DATA_LINE)


def render_ag_year(rows: list[dict], *, prev: dict | None,
                   nxt: dict | None) -> str:
    """Body for /ag/{year}: the year's opinions in date order.

    ``rows``: dicts with num, url, date, issued_to, type.
    """
    body = "".join(
        f'<tr><td class="num"><a href="{html.escape(r["url"])}">'
        f'{html.escape(r["num"])}</a></td>'
        f'<td class="eff">{html.escape(r["date"] or "not recorded")}</td>'
        f'<td>{html.escape(r["issued_to"] or "")}</td>'
        f'<td>{html.escape(r["type"] or "")}</td></tr>'
        for r in rows)
    return ('<p class="meta"><a href="/ag">Attorney General opinions: all '
            'years</a></p>'
            '<table class="tbl-prose"><thead><tr><th>Opinion</th>'
            '<th>Issued</th><th>Issued to</th><th>Type</th></tr></thead>'
            f'<tbody>{body}</tbody></table>'
            + browse_nav(prev, nxt) + _BULK_DATA_LINE)


def render_jeac_index(rows: list[dict]) -> str:
    """Body for /jeac: every committee opinion, newest first.

    ``rows``: dicts with num, url, digest.
    """
    body = "".join(
        f'<tr><td class="num"><a href="{html.escape(r["url"])}">'
        f'{html.escape(r["num"])}</a></td>'
        f'<td>{html.escape(r["digest"] or "")}</td></tr>'
        for r in rows)
    return ('<p>Advisory opinions of the North Dakota Judicial Ethics '
            'Advisory Committee on the Code of Judicial Conduct, newest '
            'first. Each page lists the court opinions that cite it.</p>'
            '<table class="tbl-prose"><thead><tr><th>Opinion</th>'
            '<th>Question</th></tr></thead>'
            f'<tbody>{body}</tbody></table>' + _BULK_DATA_LINE)


# ---------------------------------------------------------------------------
# chapter pages (/ndcc/28-32, /ndac/75-02-04.1)
# ---------------------------------------------------------------------------

# What a chapter with no sections of its own is: the number left the code, or
# was never filled. The reason matters to a reader holding an older opinion —
# "repealed" sends them to the session law, "reserved" tells them there was
# never anything there — so the states are worded, not collapsed.
_CHAPTER_STATE = {
    "repealed": "This chapter has been repealed.",
    "reserved": "This chapter number is reserved — no sections have been "
                "promulgated under it.",
    "transferred": "This chapter has been redesignated.",
    "expired": "This chapter has expired under its own terms.",
    "disapproved": "This chapter was enacted and then disapproved at a "
                   "referendum; it never took effect.",
    "unconstitutional": "This chapter was held unconstitutional.",
}

# A notation may name the opinion that did the work — 15-55.1 reads
# "[Unconstitutional - Nord v. Guy (1966) 141 N.W.2d 395]" — and that opinion
# is in this corpus, so the citation becomes a link rather than a dead string.
_NOTE_CITE = re.compile(r"\b(\d{1,3}) (N\.W\.(?:2d|3d)?|N\.D\.) (\d{1,4})\b")
_NOTE_FAM = {"N.W.": "NW", "N.W.2d": "NW2d", "N.W.3d": "NW2d", "N.D.": "ND"}


def link_note_citations(escaped: str) -> str:
    """Link ND reporter citations inside an already-escaped notation."""
    def sub(m):
        fam = _NOTE_FAM.get(m.group(2))
        if fam is None:
            return m.group(0)
        return (f'<a href="/{fam}/{m.group(1)}/{m.group(3)}">'
                f"{m.group(0)}</a>")
    return _NOTE_CITE.sub(sub, escaped)


def chapter_state_note(status: str, note: str | None) -> str:
    """The banner for a chapter that is not active law, or '' when it is."""
    if status == "active":
        return ""
    words = _CHAPTER_STATE.get(status, f"This chapter is {status}.")
    if note:
        words += f" {link_note_citations(html.escape(note))}"
    return f'<p class="counts">{words}</p>'


def browse_nav(prev: dict | None, nxt: dict | None) -> str:
    """Previous/next unit in code order — the browse rail that makes a
    chapter or section page a place in the code rather than an isolated hit.
    ``prev``/``nxt``: dicts with num and url, or None at either end."""
    parts = []
    if prev:
        parts.append(f'<a href="{html.escape(prev["url"])}">← '
                     f'{html.escape(prev["num"])}</a>')
    if nxt:
        parts.append(f'<a href="{html.escape(nxt["url"])}">'
                     f'{html.escape(nxt["num"])} →</a>')
    return f'<p class="pager">{" · ".join(parts)}</p>' if parts else ""


# How many groups a chapter page lists before it sends the reader to /regs,
# and how many N.D.A.C. chapters /regs opens out section by section. Chapter
# 28-32 is named as general authority by most of the Administrative Code; a
# page listing those eleven thousand sections helps nobody.
_REGS_INDEX_CAP = 8
_REGS_DETAIL_CAP = 60

_REGS_HEAD = {
    "implemented": (
        "Implementing regulations",
        "N.D.A.C. rules whose <em>Law Implemented</em> note names {what}. "
        "The note is the agency’s own statement of what the rule carries out."),
    "authority": (
        "Rules citing this as general authority",
        "N.D.A.C. rules whose <em>General Authority</em> note names {what}. "
        "The note is the agency’s own statement of its rulemaking power."),
}


def regs_count_link(canon: str, n: int) -> str:
    """' · N implementing regulations' for a counts line, or '' at zero."""
    if not n:
        return ""
    return (f'\n  · <a href="{canon}/regs">{n} implementing '
            f'regulation{"" if n == 1 else "s"}</a>')


def render_regs(regs: dict[str, list[dict]], citation: str, *,
                full: bool, canon: str | None = None) -> str:
    """The N.D.A.C. rules under a statute, Law Implemented first and General
    Authority second, each rolled up by N.D.A.C. chapter.

    ``full``: the /regs page (every group, sections opened out); otherwise
    the block on a chapter page (the first few groups and a link onward)."""
    what = ("this chapter or a section of it"
            if citation.startswith("N.D.C.C. ch. ") else "this section")
    parts = []
    for role in ("implemented", "authority"):
        groups = regs.get(role) or []
        if not groups:
            continue
        head, blurb = _REGS_HEAD[role]
        nsec = sum(len(g["sections"]) for g in groups)
        shown = groups if full else groups[:_REGS_INDEX_CAP]
        detail = full and len(groups) <= _REGS_DETAIL_CAP
        items = []
        for g in shown:
            n = len(g["sections"])
            line = (f'<a href="{html.escape(g["url"])}">'
                    f'{html.escape(g["citation"])}</a>')
            if g.get("heading"):
                line += f' — {html.escape(g["heading"])}'
            line += (f' <span class="meta">· {n} of {g["total"]} '
                     f'section{"" if g["total"] == 1 else "s"}</span>')
            if detail:
                rows = "".join(
                    f'<li><a href="{html.escape(s["url"])}">'
                    f'{html.escape(s["citation"])}</a>'
                    + (f' — {html.escape(s["heading"])}' if s["heading"] else "")
                    + f' <span class="meta">· names '
                      f'{html.escape(", ".join(s["via"]))}</span></li>'
                    for s in g["sections"])
                line = (f"<details><summary>{line}</summary>"
                        f'<ul class="candidates">{rows}</ul></details>')
            items.append(f"<li>{line}</li>")
        more = ""
        if not full and canon:
            label = (f"all {len(groups)} N.D.A.C. chapters"
                     if len(groups) > len(shown) else "section by section")
            more = f' <a href="{canon}/regs">{label} →</a>'
        parts.append(
            f"<h2>{head}</h2>"
            f'<p class="meta">{blurb.format(what=what)} {nsec} '
            f'section{"" if nsec == 1 else "s"} in {len(groups)} '
            f'N.D.A.C. chapter{"" if len(groups) == 1 else "s"}.{more}</p>'
            f'<ul class="candidates">{"".join(items)}</ul>')
    if full and not parts:
        parts.append('<p class="meta">No N.D.A.C. rule in force names '
                     f"{what} in its Law Implemented or General Authority "
                     "note.</p>")
    return "".join(parts)


def render_implements(implements: dict[str, list[tuple[str, str, int]]],
                      prov_link) -> str:
    """For an N.D.A.C. chapter page: what its sections' notes name."""
    lines = []
    for role, label in (("implemented", "Law implemented"),
                        ("authority", "General authority")):
        targets = implements.get(role) or []
        if not targets:
            continue
        bits = [f'{prov_link(c, cite)} <span class="meta">({n})</span>'
                for c, cite, n in targets[:12]]
        if len(targets) > 12:
            bits.append(f'<span class="meta">and {len(targets) - 12} more</span>')
        lines.append(f"<strong>{label}:</strong> " + ", ".join(bits))
    if not lines:
        return ""
    return ('<p class="counts">' + "<br>".join(lines)
            + '<br><span class="meta">As the agency states in each section’s '
              "notes; the number is how many sections of this chapter name "
              "it.</span></p>")


def render_chapter_index(entry: dict, sections: list[dict], *,
                         prev: dict | None, nxt: dict | None,
                         construing: int, referenced_by: int,
                         canon: str, title_url: str | None = None,
                         regs: dict | None = None,
                         implements: dict | None = None,
                         prov_link=None) -> str:
    """Body for a chapter page: what the chapter contains, and where it sits.

    ``sections``: dicts with num, url, heading, status. ``entry``: the indexed
    chapter (num, heading, status, title/parent names, repeal_note).
    ``title_url``: the title's index page, which the "Title N" label links.
    """
    meta = []
    if entry.get("title_num"):
        label = html.escape(f'Title {entry["title_num"]}')
        if title_url:
            label = f'<a href="{html.escape(title_url)}">{label}</a>'
        if entry.get("title_name"):
            label += f' — {html.escape(entry["title_name"])}'
        meta.append(label)
    if entry.get("parent_num"):
        bits = f'Article {entry["parent_num"]}'
        if entry.get("parent_name"):
            bits += f' — {entry["parent_name"]}'
        meta.append(html.escape(bits))
    parts = []
    if meta:
        parts.append('<p class="meta">' + " · ".join(meta) + "</p>")
    parts.append(chapter_state_note(entry["status"], entry.get("repeal_note")))

    counts = [f'Construed by <a href="{canon}/construing">{construing} '
              f'opinion{"" if construing == 1 else "s"}</a>',
              f'<a href="{canon}/xrefs">{referenced_by} cross-'
              f'reference{"" if referenced_by == 1 else "s"}</a>']
    if sections:
        counts.append(f'<a href="{canon}/text">full text of all '
                      f'{len(sections)} sections</a>')
    parts.append(f'<div class="counts">{" · ".join(counts)}</div>')
    if implements and prov_link:
        parts.append(render_implements(implements, prov_link))
    regs_block = (render_regs(regs, entry["citation"], full=False, canon=canon)
                  if regs else "")

    if sections:
        rows = []
        for sec in sections:
            status = ""
            if sec["status"] and sec["status"] != "active":
                status = (f' <span class="status">'
                          f'[{html.escape(sec["status"])}]</span>')
            rows.append(f'<tr><td class="num">'
                        f'<a href="{html.escape(sec["url"])}">'
                        f'{html.escape(sec["num"])}</a></td>'
                        f'<td>{html.escape(sec["heading"] or "")}'
                        f'{status}</td></tr>')
        parts.append('<table class="tbl-prose"><thead><tr><th>Section</th>'
                     '<th>Catchline</th></tr></thead>'
                     f'<tbody>{"".join(rows)}</tbody></table>')
    elif entry["status"] == "active":
        # An active chapter with nothing in it is a defect, not a state; say
        # so rather than rendering a page that silently looks empty.
        parts.append('<p class="meta">No sections are recorded for this '
                     'chapter in this corpus.</p>')

    parts.append(regs_block)
    parts.append(browse_nav(prev, nxt))
    parts.append(_BULK_DATA_LINE)
    return "".join(parts)


def render_chapter_text(entry: dict, sections: list[dict], *,
                        canon: str) -> str:
    """Body for {chapter}/text: every section's current text in order, each
    under its own linked heading and anchored by section number, so a pinpoint
    into the chapter page lands on the section it names."""
    parts = [f'<p class="meta"><a href="{canon}">← '
             f'{html.escape(entry["citation"])}</a>'
             f' · {len(sections)} sections</p>']
    parts.append(chapter_state_note(entry["status"], entry.get("repeal_note")))
    for sec in sections:
        head = html.escape(sec["num"])
        if sec.get("heading"):
            head += f' — {html.escape(sec["heading"])}'
        status = ""
        if sec["status"] and sec["status"] != "active":
            status = (f' <span class="status">'
                      f'[{html.escape(sec["status"])}]</span>')
        parts.append(
            f'<h2 id="{html.escape(sec["anchor"], quote=True)}">'
            f'<a href="{html.escape(sec["url"])}">{head}</a>{status}</h2>'
            f'<div class="prov">{sec["body"]}</div>')
    parts.append(_BULK_DATA_LINE)
    return "".join(parts)


# Markdown links the rules mirror writes into provision text: mirror-file
# targets ("rule-Form-1.md", "../ndrct/rule-6.1.md") and absolute
# ndcourts.gov URLs. Rendered as real anchors; a target of any other shape
# stays literal text (never build an href from an unrecognized scheme).
_MD_LINK = re.compile(r"\[([^\]\n]+)\]\(([^()\s]+)\)")
_RULE_FILE_TARGET = re.compile(r"(?:\.\./([a-z]+)/)?rule-([^/]+)\.md$")


def _rule_file_url(target: str, set_slug: str | None) -> str | None:
    """'rule-Form-1.md' -> '/rule/{set_slug}/Form 1';
    '../ndrct/rule-6.1.md' -> '/rule/ndrct/6.1'. None if not a mirror file
    link or no set context. Mirrors ingest_rules.rule_number's stem rules."""
    m = _RULE_FILE_TARGET.fullmatch(target)
    if not m:
        return None
    slug = m.group(1) or set_slug
    if not slug:
        return None
    stem = m.group(2)
    if re.fullmatch(r"[0-9.]+", stem):
        num = stem
    elif re.fullmatch(r"\d+-\d+", stem):
        num = stem.replace("-", ".")
    else:
        num = stem.replace("-", " ")
    return f"/rule/{slug}/{quote(num)}"


def _render_md_links(escaped: str, set_slug: str | None) -> str:
    """Convert markdown links in an ALREADY-ESCAPED line to anchors."""
    def repl(m: re.Match) -> str:
        text, target = m.group(1), m.group(2)
        url = _rule_file_url(target, set_slug)
        if url is None and target.startswith(("https://", "http://")):
            url = target
        if url is None:
            return m.group(0)
        return f'<a href="{html.escape(url, quote=True)}">{text}</a>'
    return _MD_LINK.sub(repl, escaped)


# ---------------------------------------------------------------------------
# intra-set references (JT 2026-08-29)
# ---------------------------------------------------------------------------

# A rule refers to its own set's rules, tables and appendices in short form —
# "as provided by Rule 11", "the form in Table A" — and the reader gets plain
# text. `provision_xrefs` cannot help: jetcite writes only the cross-set edges
# it can attribute, so N.D.R.Civ.P. 81 has ZERO xref rows despite naming
# Table A. Resolving the short form needs the page's own set as context, which
# is exactly what the renderer has and the extractor does not.
#
# Renderer regexes are not storage regexes (the `[¶N]`/`[nN]` rule): a false
# link is cheap to fix and invisible in the corpus, but it must still never
# point somewhere wrong, so nothing is linked unless the target provision
# EXISTS in this set.
_INTRA_RULE = re.compile(r"\bRule\s+(\d+(?:\.\d+)*[A-Za-z]?)\b")
_INTRA_TABLE = re.compile(r"\bTable\s+([A-Z])\b")
_INTRA_APPENDIX = re.compile(r"\bAppendix\s+([A-Z])\b")
# "Rule 32(f), N.D.R.Crim.P." names its OWN set and is not an intra-set
# reference; linking it against the page's set would point at the wrong rule
# of the wrong body. An optional subdivision may sit between.
_NAMES_A_SET = re.compile(r"\s*(?:\([^)]{1,12}\)\s*)*,?\s*(?:N\.D\.R|F\.R|Fed\.R|"
                          r"N\.D\.C\.C|of\s+the\s+(?:North\s+Dakota|Federal))")
# Split an escaped line into tag / anchor-element / text runs so a reference
# already inside a link (the mirror's `[Rule 3](rule-3.md)`) is left alone.
_HTML_RUN = re.compile(r"(<a\b[^>]*>.*?</a>|<[^>]+>)", re.S)


def _link_intra_set_refs(escaped: str, set_slug: str | None,
                         resolve: Callable[[str], str | None] | None,
                         self_url: str | None = None) -> str:
    """Link short-form references to this rule set's own provisions.

    A reference to the rule's OWN number is left plain: 255 of the first 788
    links measured were self-references (`Rule 513(a)` inside N.D.R.Ev. 513),
    and a link back to the page you are reading is clutter, not navigation.
    Pointing those at the subdivision anchor instead — `#a`, via
    `rule_subsections` / `corpus.pincite_to_anchor` — would be the useful
    version and is left for later.
    """
    if not set_slug or resolve is None:
        return escaped

    def one(chunk: str) -> str:
        def repl(pat_name: str):
            def f(m: re.Match) -> str:
                ident = m.group(1)
                if pat_name == "rule" and _NAMES_A_SET.match(chunk[m.end():]):
                    return m.group(0)
                key = f"{set_slug} {ident}" if pat_name == "rule" \
                    else f"{set_slug} {pat_name} {ident}"
                url = resolve(key)
                if not url or (self_url and url == self_url):
                    return m.group(0)
                return (f'<a class="xref" href="{html.escape(url, quote=True)}">'
                        f'{m.group(0)}</a>')
            return f
        chunk = _INTRA_RULE.sub(repl("rule"), chunk)
        chunk = _INTRA_TABLE.sub(repl("table"), chunk)
        chunk = _INTRA_APPENDIX.sub(repl("appendix"), chunk)
        return chunk

    return "".join(part if i % 2 else one(part)
                   for i, part in enumerate(_HTML_RUN.split(escaped)))


# A markdown pipe row: `| cell | cell |`. Cells may carry escaped pipes
# (`\|`, written by the scraper's cell flattener).
_PIPE_ROW = re.compile(r"^\|.*\|$")
_PIPE_SEP_ROW = re.compile(r"^\|(?:\s*-{3,}\s*\|)+$")


def _pipe_cells(row: str) -> list[str]:
    inner = row.strip()[1:-1]
    return [c.replace("\\|", "|").strip()
            for c in re.split(r"(?<!\\)\|", inner)]


def _pipe_rows_to_html(rows: list[str]) -> str:
    """Consecutive `| … |` lines -> a real HTML table. If the second row is
    a `| --- |` separator, the first renders as a header row."""
    header: list[str] | None = None
    body = list(rows)
    if len(body) >= 2 and _PIPE_SEP_ROW.match(body[1]):
        header, body = _pipe_cells(body[0]), body[2:]
    parts = ['<table class="tbl-prose">']
    if header:
        parts.append("<thead><tr>" + "".join(
            f"<th>{html.escape(c)}</th>" for c in header) + "</tr></thead>")
    parts.append("<tbody>")
    for r in body:
        if _PIPE_SEP_ROW.match(r):
            continue
        parts.append("<tr>" + "".join(
            f"<td>{html.escape(c)}</td>" for c in _pipe_cells(r)) + "</tr>")
    parts.append("</tbody></table>")
    return "".join(parts)


def render_posted_blocks(blocks: list[dict], render) -> str:
    """The export's several versions of one section, each under its own status
    line (posted_text.split_versions → describe). The first block is the text
    in force; its note comes from the page heading. Every later block keeps
    the Council's repeated catchline line as its header, then the plain
    reading of the note ("Takes effect July 1, 2029 — not yet in force")."""
    from . import posted_text
    out = []
    first = blocks[0]
    d0 = posted_text.describe(first["note"])
    if d0:
        out.append(f'<p class="posted-status in-force">{html.escape(d0)}</p>')
    out.append(render(first["text"]))
    for b in blocks[1:]:
        d = posted_text.describe(b["note"]) or ""
        badge = "Not yet in force" if "not yet in force" in d else "Later version"
        out.append(
            f'<section class="posted">'
            f'<p class="posted-head"><span class="posted-badge">{html.escape(badge)}</span> '
            f'{html.escape(d.replace(" — not yet in force", ""))}</p>'
            f'<p class="posted-catchline">{html.escape(b["header"] or "")}</p>'
            f'{render(b["text"])}'
            f'</section>')
    return "".join(out)


# --- N.D.A.C. display unwrap (JT 2026-12-11) --------------------------------
# admincode.db stores most sections as the chapter PDF's printed lines, one
# per "\n" (the storage reflow is the parked § 1.5 arc, blocked on a witness
# rule). Rendering each line as its own <p> breaks every sentence at the
# margin, so the page joins soft wraps for DISPLAY ONLY; the stored text and
# the MCP output are untouched. A wrong join costs a reader little; a wrong
# storage edit would cost the corpus, which is why this lives here.
#
# A line starts its own paragraph when it opens with a subdivision label or
# a footer note, or follows a line ending in a colon. Otherwise it joins the
# line before when that line nearly fills the section's measure (the longest
# line), or when that line reaches half the measure, does not end a sentence,
# and this one opens in lowercase. Letterless rows and all-caps headings
# never join.
_ADMIN_LABEL = re.compile(
    r"^(?:\d+(?:\.\d+)*\.\s|(?!(?:ch|no)\.)[a-z]{1,2}\.\s|[A-Z]\.\s|\(\d+\)|\([a-z]{1,4}\)"
    r"|\([A-Z]{1,3}\)|[•\-–—*]\s|§|History:|General Authority:"
    r"|Law Implemented:|Statutory Authority:|Note:|NOTE:|Repealed\b)")
_ADMIN_FILL = 0.8          # share of the measure a wrapped line reaches
_ADMIN_MIN_MEASURE = 50    # below this the section is a table or a list
_ADMIN_LOWER_MIN = 0.5     # shortest line a lowercase continuation may join
_ADMIN_MAX_LINE = 125      # no printed N.D.A.C. line is longer (2026-12-11
                           # census: 12 of 14,033 sections reach 120); a
                           # longer line is a stored paragraph and never joins


def _admin_joinable(prev: str, nxt: str, measure: int) -> bool:
    p, n = prev.strip(), nxt.strip()
    if not p or not n:
        return False
    if _ADMIN_LABEL.match(n) or p.endswith(":") or len(p) > _ADMIN_MAX_LINE:
        return False
    if _PIPE_ROW.match(p) or _PIPE_ROW.match(n) \
            or prev.startswith(">") or nxt.startswith(">") \
            or _HEADING.match(prev) or _HEADING.match(nxt):
        return False
    filled = measure >= _ADMIN_MIN_MEASURE and len(p) >= _ADMIN_FILL * measure
    if filled and p.endswith(",") and re.match(r"\d", n):
        return True                 # a wrapped list of section numbers
    for s in (p, n):
        if not re.search(r"[A-Za-z]", s):
            return False            # numbers-only rows, rules, pure blanks
        if not re.search(r"[a-z]", s) and len(re.findall(r"[A-Z]", s)) > 1:
            return False            # an all-caps heading
    if filled:
        return True
    # a lowercase continuation catches the wrap an indent or a long next
    # word kept short of the fill line; a line under half the measure is an
    # address, a signature block or a narrow table cell, and stays put
    return (n[:1].islower() and len(p) >= _ADMIN_LOWER_MIN * measure
            and not re.search(r"[.;!?]['\")\]]?$", p))


def unwrap_admin_lines(text: str) -> str:
    """Join an N.D.A.C. section's soft-wrapped PDF lines into paragraphs
    (one per ``\\n``) for display. Every character of every line is kept;
    only line breaks become spaces. A stored line longer than any printed
    line is already a paragraph: it sets no measure and joins nothing."""
    lines = text.split("\n")
    if len(lines) < 2:
        return text
    measure = max((len(ln.strip()) for ln in lines
                   if len(ln.strip()) <= _ADMIN_MAX_LINE), default=0)
    out = [lines[0]]
    for prev, ln in zip(lines, lines[1:]):
        # the fill test reads the previous PRINTED line, not the paragraph
        # built so far
        if _admin_joinable(prev, ln, measure):
            out[-1] = out[-1].rstrip() + " " + ln.strip()
        else:
            out.append(ln)
    return "\n".join(out)


def render_provision_body(text: str, *, anchors: bool = False,
                          set_slug: str | None = None,
                          resolve_ref: Callable[[str], str | None] | None = None,
                          self_url: str | None = None,
                          unwrap: bool = False) -> str:
    """Provision text -> HTML. The rules corpus stores markdown-lite:
    ``**bold**`` subdivision labels and ``> ``/``> > `` indent levels
    (N.D.C.C./N.D.A.C. text is plain and passes through unchanged).
    Escape first; then only the closed grammar transforms.

    ``anchors=True`` (rules corpus only) stamps each subdivision paragraph
    with a stable id derived from its pincite path — ``id="e-1"`` for
    Rule X(e)(1) — and makes the printed label a self-link, so
    ``/ndrcivp56#e-1`` scrolls to the subsection. Ids come from
    ``rule_subsections.anchor_map``, which anchors nothing unless the
    whole version parses clean (a wrong anchor is worse than none).

    ``unwrap=True`` (N.D.A.C. only) first joins the stored PDF lines'
    soft wraps; see ``unwrap_admin_lines``."""
    if unwrap:
        text = unwrap_admin_lines(text)
    amap = rule_subsections.anchor_map(text) if anchors else {}
    out = []
    lines = text.split("\n")
    idx = 0
    last_rule_anchor: str | None = None
    while idx < len(lines):
        ln = lines[idx]
        # Heading lines. Only the Code of Judicial Conduct carries them: each
        # Canon's text holds its rules as '## RULE 2.11 Disqualification'
        # followed by '## COMMENT'. A rule heading gets the anchor the
        # citation resolver sends readers to ('/…canon2#rule-2.11'); its
        # COMMENT gets 'rule-2.11-comment'; the Canon's own statement line
        # and anything else heads without an id.
        hm = _HEADING.match(ln)
        if hm:
            idx += 1
            level, title = len(hm.group(1)), hm.group(2).strip()
            rm = _RULE_HEADING.match(title)
            hid = ""
            if rm:
                last_rule_anchor = corpus.jud_conduct_anchor(rm.group(1))
                hid = f' id="{last_rule_anchor}"'
            elif title.upper() == "COMMENT" and last_rule_anchor:
                hid = f' id="{last_rule_anchor}-comment"'
                level = max(level, 3)
            tag = f"h{min(max(level, 2), 4)}"
            t_esc = _ITAL.sub(r"<em>\1</em>", html.escape(title))
            if hid:
                t_esc = f'<a class="pm" href="#{hid[5:-1]}">{t_esc}</a>'
            out.append(f"<{tag}{hid}>{t_esc}</{tag}>")
            continue
        # Consecutive pipe rows (the rules corpus's inline tables: Table A,
        # the statutes-superseded tables, appendix form captions) render as
        # a real table. A `| --- |` second row marks the first as a header.
        if _PIPE_ROW.match(ln.strip()):
            run = []
            while idx < len(lines) and _PIPE_ROW.match(lines[idx].strip()):
                run.append(lines[idx].strip())
                idx += 1
            out.append(_pipe_rows_to_html(run))
            continue
        ln_idx, idx = idx, idx + 1
        if not ln.strip():
            continue
        depth = 0
        while ln.startswith("> ") or ln == ">":
            depth += 1
            ln = ln[2:] if ln.startswith("> ") else ""
        esc = html.escape(ln.strip())
        esc = _BOLD.sub(r"<strong>\1</strong>", esc)
        # Single-star emphasis — the Code of Judicial Conduct's '*Reference*:'
        # lines and the rules' occasional italic phrase. The opinions' span
        # grammar applies: its opening star must not follow a word character,
        # so the Code's trailing defined-term stars ('impartiality*') never
        # open a span.
        if esc.count("*") >= 2:
            esc = _ITAL.sub(r"<em>\1</em>", esc)
        esc = _render_md_links(esc, set_slug)
        esc = _link_intra_set_refs(esc, set_slug, resolve_ref, self_url)
        aid = ""
        a = amap.get(ln_idx)
        if a:
            aid = f' id="{a}"'
            # the paragraph's leading printed label becomes its self-link;
            # first occurrence only, and the label text is escape-inert
            label = f"({a.rsplit('-', 1)[-1]})"
            for cand in (label, label.upper()):
                pos = esc.find(cand)
                if pos >= 0:
                    esc = (esc[:pos]
                           + f'<a class="pm" href="#{a}">{cand}</a>'
                           + esc[pos + len(cand):])
                    break
        cls = f' class="ind{min(depth, 4)}"' if depth else ""
        out.append(f"<p{cls}{aid}>{esc}</p>")
    return "".join(out)

"""Defined terms of the Century Code: what each definition says and where it applies.

N.D.C.C. § 1-02-02 has words "explained in this code ... understood as thus
explained". A reader handed one section gives a defined term its ordinary
meaning, and the error looks correct. This module extracts the definitions
(``defined_terms``) and the reach each one states (``defined_term_scopes``),
so a lookup can hand over, with a section, the definitions that govern it.

What is a definition here (stage 1, JT 2026-12-01):

  list     a subsection that opens with a quoted term and a defining verb
           (``1. "Coal" means ...``; ``"A" or "B" means``); ``"X":`` with the
           definition in its sub-items is the same form (verb ``:``)
  inline   a scope phrase, then a quoted term and a defining verb, inside
           running text (``For purposes of this section, "X" means ...``)
  deemed   a provision that puts something inside a defined term for a stated
           reach, with no quotation marks: "For the purposes of chapters 39-08
           through 39-13, a bicycle or a ridden animal must be deemed a
           vehicle" (N.D.C.C. § 39-07-01; City of Lincoln v. Johnston, 2012
           ND 139, turned on it against the title's definition). Kept only
           where the sentence states its reach and the category is a term the
           Code defines somewhere. ``term`` is the category ("vehicle")

Definitions written without quotation marks (the Field Code's "Libel is a
false and unprivileged publication") are a second pass and are not here.

Scope. The reach is read from the lead-in the definition sits under ("In this
title", "As used in this chapter", "For purposes of sections 6-08-16 through
6-08-16.2") and stored as rows of (kind, ref): ``code``; ``title`` 39;
``chapter`` 39-01; ``section`` 39-01-01; ``subsection`` 39-01-01(2). A
range of sections is expanded to the sections that exist. ``scope_basis``:

  stated      the text names the reach, and every part of it resolved
  implied     no lead-in. A section headed "Definitions" is read as defining
              for its chapter; a definition inside any other section, for that
              section. Three sections of chapter 1-01 define for the whole code
              with no lead-in (`CODE_WIDE_SECTIONS`)
  unresolved  the text names a reach this module cannot place ("this Act",
              "this part", "this compact"); stored with no scope rows

``refers_to`` (JSON) records a definition made by pointing elsewhere: "has
the meaning provided in section 12.1-05-12", "fireworks as defined by section
23-15-01", "as defined in 43 U.S.C. 1606". A pointer into the Code is followed
at lookup, for the date asked, because the target is amended on its own
schedule; a pointer outside the Code is reported and not followed.

``qualifier`` keeps the lead-in's escape clause as printed ("unless the
context otherwise requires"). No program can decide whether the context
requires otherwise; a consumer must show the clause, not resolve it.

Derived and rebuildable: every run wipes and re-extracts, keyed by
``version_id`` so a definition is asserted only for the text that carries it.

    python -m ndlaw_mcp.defined_terms            # dry run: counts
    python -m ndlaw_mcp.defined_terms --apply
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from collections import Counter
from dataclasses import dataclass, field

from . import corpus

SCHEMA = """
CREATE TABLE IF NOT EXISTS defined_terms (
    id INTEGER PRIMARY KEY,
    provision_id INTEGER NOT NULL REFERENCES provisions(id),
    version_id INTEGER NOT NULL REFERENCES provision_versions(id),
    pincite TEXT NOT NULL DEFAULT '',   -- subsection holding it, '' = the section body
    term TEXT NOT NULL,                 -- as printed, without the quotation marks
    term_key TEXT NOT NULL,             -- lower case, single spaces
    verb TEXT NOT NULL,                 -- means | includes | does not include | ':' ...
    form TEXT NOT NULL,                 -- list | inline | deemed | hand
    scope_basis TEXT NOT NULL,          -- stated | implied | unresolved
    scope_raw TEXT,                     -- the reach as printed, NULL when implied
    qualifier TEXT,                     -- "unless the context otherwise requires", as printed
    text TEXT NOT NULL,                 -- the definition, sub-items included
    refers_to TEXT,                     -- JSON: sections / chapters / outside law the definition points to
    UNIQUE(version_id, pincite, term_key, form)
);
CREATE INDEX IF NOT EXISTS idx_defterm_key ON defined_terms(term_key);
CREATE INDEX IF NOT EXISTS idx_defterm_version ON defined_terms(version_id);
CREATE TABLE IF NOT EXISTS defined_term_scopes (
    defined_term_id INTEGER NOT NULL REFERENCES defined_terms(id),
    kind TEXT NOT NULL,                 -- code | title | chapter | section | subsection
    ref TEXT NOT NULL,                  -- '' | '39' | '39-01' | '39-01-01' | '39-01-01(2)'
    PRIMARY KEY (defined_term_id, kind, ref)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS idx_defscope_ref ON defined_term_scopes(kind, ref);
"""

_Q = '"“”'
_TERM = rf'[{_Q}]([^{_Q}\n]{{1,90}})[{_Q}]'
_VERB = (r'means and includes|mean and include|shall mean|shall include|'
         r'does not include|do not include|'
         r'ha(?:s|ve) the (?:same )?meanings?|refers? to|means?|includes?')
# at the head of a list item a bare "is" / "are" also defines:  "Kind of soil" is a group ...
_HEAD_VERB = _VERB + r'|is|are'

# `"A"`, `"A" or "B"`, `"A", "B", and "C"`, and words that finish the term after
# the closing mark (`"Class A" authorized emergency vehicles means`)
_HEAD = re.compile(
    rf'^\s*(?:The (?:terms?|words?|phrases?) )?{_TERM}'
    rf'((?:\s*(?:,\s*(?:and|or)?|and|or)\s*{_TERM})*)'
    rf'((?:\s+[A-Za-z][\w\-]*){{0,6}}?)'
    rf'(?:,\s*(?P<cond>[^,:{_Q}]{{1,110}}),)?'          # "Park", when prohibited, means
    rf'\s*(?:(?P<verb>{_HEAD_VERB})\b|(:)\s*$)', re.I)

_NUM = r'\d+(?:\.\d+)?(?:-\d+(?:\.\d+)?)*'
_REACH = (rf'this (?:section|subsection|subdivision|paragraph|chapter|title|code|article|part|Act|compact)'
          rf'|sections? {_NUM}(?:(?:,? (?:through|and|to|or) |, ){_NUM})*'
          rf'|chapters? {_NUM}(?:(?:,? (?:through|and|to|or) |, ){_NUM})*'
          rf'|titles? {_NUM}(?:(?:,? (?:and|or) |, ){_NUM})*')
_SCOPE = re.compile(
    rf'\b(?:As used in|As used throughout|In|For (?:the )?purposes? of|When(?:ever)? used in|'
    rf'The following words and phrases,? when used in)\s+'
    rf'((?:{_REACH})(?:(?:,? and |, | or )(?:{_REACH}))*)', re.I)
# a head's own clause that states a reach: "Rehabilitation", as used in sections
# 40-63-04 and 40-63-05, means
_COND_REACH = re.compile(
    rf'(?:as used in|when used in|for (?:the )?purposes? of|specific to)\s+'
    rf'((?:{_REACH})(?:(?:,? and |, | or )(?:{_REACH}))*)\s*', re.I)
_QUALIFIER = re.compile(
    r'\b((?:unless|except (?:when|where|as))\b[^:;' + _Q + r']{3,160}?)\s*(?=:|,\s*(?:the (?:term|word)s? )?[' + _Q + r']|$)', re.I)
_INLINE_VERB = _VERB.replace("|refers? to", "")
_INLINE = re.compile(
    rf'({_SCOPE.pattern})([^.;{_Q}]{{0,160}}?)[,:]?\s*(?:the (?:terms?|words?|phrases?) )?{_TERM}'
    rf'((?:\s*(?:,\s*(?:and|or)?|and|or)\s*{_TERM})*)\s*(?:,[^,{_Q}]{{0,60}},)?\s*({_INLINE_VERB})\b', re.I)


# a definition that points elsewhere for its meaning
_REF_CUE = (r'(?:ha(?:s|ve) the (?:same )?meanings?|as (?:(?:that|the|those|such) terms? (?:is|are) )?defined'
            r'|(?:is|are) defined|within the meaning of|as (?:described|provided|set forth|specified) (?:in|by|under))')
_REF_IN = re.compile(
    rf'{_REF_CUE}[^.;{_Q}]{{0,90}}?\b(sections?|chapters?|title)\s+({_NUM}(?:(?:,? (?:and|or) |, ){_NUM})*)', re.I)
_REF_OUT = re.compile(
    rf'{_REF_CUE}[^.;{_Q}]{{0,60}}?((?:(?:title )?\d+,? (?:U\.S\.C\.|United States Code|Code of Federal Regulations|C\.F\.R\.)'
    r'|\[?\d+ U\.S\.C\.|Public Law|Pub\. L\.|(?:the )?(?:federal )?Internal Revenue Code|section \d+[\w()]* of the [A-Z])'
    r'[^.;]{0,90})', re.I)
# "X must be deemed a Y" / "X is considered to be a Y", with a stated reach in the sentence
_DEEMED = re.compile(
    r'\b(?:must|shall|is|are|may)\s+(?:be\s+)?(deemed|considered)\s+(?:to be\s+)?(?:an?|the)\s+'
    r'([a-z][a-z \-]{2,60}?)(?=[,.;]|\s+(?:for|under|within|as|and|if|when|of|in|by|to|unless|until|subject|only|which|who|that)\b)',
    re.I)
_DEEM_REACH = re.compile(
    rf'\b(?:for (?:the )?purposes? of|as used in)\s+(?:[a-z ]{{0,40}}? under\s+)?((?:{_REACH})(?:(?:,? and |, | or )(?:{_REACH}))*)', re.I)

# Sections that define a word for the whole code with no lead-in to say so:
# "usual", "customary" (§ 1-01-32); "week", "month", "year" (§ 1-01-33);
# "writing", "written" (§ 1-01-37). They are the Field Code's general
# definitions, and N.D.C.C. § 1-02-02 has "any words explained in this code ...
# understood as thus explained". JT 2026-12-05 (ruling 14): these three reach
# the code. Nothing here is read off the text, so the list is closed; a fourth
# section is a ruling, not an edit.
CODE_WIDE_SECTIONS = frozenset({"1-01-32", "1-01-33", "1-01-37"})

# The same reach for nine sections of chapter 1-01 that S.L. 2025, ch. 64
# repealed on August 1, 2025, when it set their definitions down in
# § 1-01-49: "children" (§ 1-01-18), "paper" (-27), "several" (-29), "third
# persons" (-30), "compound interest" (-36), "verdict" (-41), "verified"
# (-42), "decree" (-46), "population" (-47). Headed "Definition" and stating
# no reach, they were read as defining their words for chapter 1-01 alone,
# so a lookup dated before the repeal listed none of them anywhere else. JT
# 2026-12-14: they reach the code, as the three above do. They are every
# quoted-term definition in chapter 1-01 that had the chapter's reach, in any
# version, and all nine are repealed, so this list is closed too. They carry
# no qualifier but their own: they stood outside § 1-01-49 and its "unless
# the context otherwise requires". Kept apart from CODE_WIDE_SECTIONS
# because that list also turns on the sentence-by-sentence reading.
CODE_WIDE_REPEALED = frozenset({"1-01-18", "1-01-27", "1-01-29", "1-01-30", "1-01-36",
                                "1-01-41", "1-01-42", "1-01-46", "1-01-47"})

# Four more that ch. 64 repealed define their term without quotation marks at
# the head, which the extractor does not read: "A valuable consideration
# means ...", "Good faith shall consist in ...". Entered by hand (JT
# 2026-12-14), form 'hand'. Their text is repealed and cannot change, so the
# entries need no upkeep; the unquoted definitions still in force
# (§§ 1-01-15, -17, -19, -23, -24, -31, -38, -44, 1-02-36) wait for the
# extractor. An entry is made only for a version whose text uses the term,
# and its text is the section's. § 1-01-40 states its own reach and
# qualifier; the others state neither.
#   section -> (terms as printed, verb, reach as printed, qualifier)
HAND_DEFINITIONS = {
    "1-01-20": (("valuable consideration", "value"), "means", None, None),
    "1-01-21": (("Good faith",), "shall consist in", None, None),
    "1-01-40": (("coal",), "means", "the laws of this state",
                "unless a contrary intention plainly appears"),
    "1-01-45": (("corporate surety",), "is", None, None),
}

# § 1-01-33 is running prose: a later sentence opens a definition of its own
# (`... a calendar month. The word "year" means twelve consecutive months.`),
# and a second term shares the first one's verb (`The word "week" means seven
# consecutive days and the word "month" a calendar month.`). Read this way in
# the code-wide sections only. Tried on every prose definitions section
# (2026-12-06) it found 21 more definitions in the current Code, about half
# with the reach swallowed into the term (`"Safe distance" as used in this
# section means`); that is a pass of its own.
_SENTENCE_HEAD = re.compile(rf'(?<=[.;])\s+(?=(?:The (?:terms?|words?|phrases?) )?[{_Q}])')
_ELIDED = re.compile(rf'\band the (?:terms?|words?|phrases?) {_TERM}\s+(?!(?:{_VERB})\b)(?=\w)', re.I)


def references(text: str) -> list[dict]:
    """Where a definition points for its meaning: Code sections, chapters, titles, outside law."""
    out, seen = [], set()
    for m in _REF_IN.finditer(text):
        kind = m.group(1).lower().rstrip("s")
        want = {"section": 3, "chapter": 2, "title": 1}[kind]
        for num in re.findall(_NUM, m.group(2)):
            if len(num.split("-")) == want and (kind, num) not in seen:
                seen.add((kind, num))
                out.append({"kind": kind, "ref": num})
    for m in _REF_OUT.finditer(text):
        raw = " ".join(m.group(1).split()).strip(" ,[")
        if raw and ("outside", raw) not in seen:
            seen.add(("outside", raw))
            out.append({"kind": "outside", "ref": raw[:140]})
    return out


@dataclass
class Definition:
    term: str
    pincite: str
    verb: str
    form: str
    scope_basis: str
    scope_raw: str | None
    qualifier: str | None
    text: str
    scopes: list[tuple[str, str]] = field(default_factory=list)
    refers: list[dict] = field(default_factory=list)

    @property
    def term_key(self) -> str:
        return term_key(self.term)


def term_key(term: str) -> str:
    return " ".join(term.lower().split())


def natkey(number: str) -> tuple:
    """Sort key for a section or chapter number: '6-08-16.2' -> ((6,0),(8,0),(16,2))."""
    out = []
    for part in number.split("-"):
        a, _, b = part.partition(".")
        out.append((int(a) if a.isdigit() else 0, int(b) if b.isdigit() else 0))
    return tuple(out)


def _numbers(s: str) -> list[tuple[str, str | None]]:
    """'6-08-16 through 6-08-16.2, and 6-09-01' -> [(a, b), (c, None)] ranges."""
    toks = re.findall(rf'{_NUM}|through|to\b', s)
    out: list[tuple[str, str | None]] = []
    i = 0
    while i < len(toks):
        if toks[i] in ("through", "to"):
            i += 1
            continue
        if i + 2 < len(toks) and toks[i + 1] in ("through", "to"):
            out.append((toks[i], toks[i + 2]))
            i += 3
        else:
            out.append((toks[i], None))
            i += 1
    return out


# A chapter that sets up a code of its own: "A code of fair procedure for
# legislative investigating committees is hereby established" (N.D.C.C.
# § 54-03.2-01). "As used in this code" in such a chapter means the chapter.
_OWN_CODE = re.compile(r"\bA code of [^.]{1,80}? is hereby established\b")


def resolve_scope(raw: str, section: str, pincite: str,
                  known_sections: list[str] | None = None,
                  own_code: bool = False) -> tuple[list[tuple[str, str]], bool]:
    """The (kind, ref) rows a printed reach names, and whether all of it resolved.

    `section` is the defining section's number; `pincite` the subsection whose
    text states the reach ('' for the section's lead-in), which is what "this
    subsection" means. `known_sections` (sorted by `natkey`) expands a range.
    `own_code`: the chapter establishes a code of its own, so "this code" is
    the chapter."""
    parts = section.split("-")
    chapter, title = "-".join(parts[:-1]), parts[0]
    rows: list[tuple[str, str]] = []
    ok = True
    for m in re.finditer(_REACH, raw, re.I):
        piece = m.group(0)
        low = piece.lower()
        if low.startswith("this "):
            what = low[5:]
            if what == "section":
                rows.append(("section", section))
            elif what in ("subsection", "subdivision", "paragraph"):
                rows.append(("subsection", section + pincite) if pincite else ("section", section))
            elif what == "chapter":
                rows.append(("chapter", chapter))
            elif what == "title":
                rows.append(("title", title))
            elif what == "code":
                rows.append(("chapter", chapter) if own_code else ("code", ""))
            else:                               # Act, part, article, compact
                ok = False
            continue
        kind = "section" if low.startswith("section") else "chapter" if low.startswith("chapter") else "title"
        for a, b in _numbers(piece):
            want = {"section": 3, "chapter": 2, "title": 1}[kind]
            if len(a.split("-")) != want or (b and len(b.split("-")) != want):
                ok = False                      # "section 3 of this Act", another code's numbering
                continue
            if b is None:
                rows.append((kind, a))
            elif kind in ("section", "chapter") and known_sections is not None:
                lo, hi = natkey(a), natkey(b)
                pool = known_sections if kind == "section" else sorted(
                    {s.rsplit("-", 1)[0] for s in known_sections}, key=natkey)
                hit = [s for s in pool if lo <= natkey(s) <= hi]
                rows += [(kind, s) for s in hit] or [(kind, a), (kind, b)]
            else:
                rows += [(kind, a), (kind, b)]
    seen, out = set(), []
    for r in rows:
        if r not in seen:
            seen.add(r)
            out.append(r)
    return out, ok and bool(out)


def _is_lead(m: re.Match) -> bool:
    """A lower-case "in" opens a lead-in only before "this ..." ("Unless the
    context otherwise requires, in this title:"). "The definitions in section
    14-02.4-02 may be used" names a section; it does not state a reach."""
    return not (m.group(0).startswith("in ") and not m.group(1).lower().startswith("this "))


def _lead_scope(text: str) -> tuple[str | None, str | None]:
    """(reach as printed, qualifier as printed) of a lead-in, or (None, None).
    The first that is one: "when used in this title ... have the meanings
    ascribed to them in this chapter" states the title."""
    m = next((m for m in _SCOPE.finditer(text) if _is_lead(m)), None)
    if m is None:
        return None, None
    q = _QUALIFIER.search(text[m.end():m.end() + 260])
    return m.group(1), (q.group(1).strip(" ,") if q else None)


def _terms(first: str, more: str, tail: str) -> list[str]:
    terms = [first] + re.findall(_TERM, more or "")
    tail = (tail or "").strip()
    if tail and len(terms) == 1 and not re.fullmatch(r"(?:shall|does|do|also|not|only|generally)(?: not)?", tail, re.I):
        terms = [f"{first} {tail}"]             # "Class A" authorized emergency vehicles
    return [" ".join(t.split()).strip(" ,.") for t in terms if t.strip(" ,.")]


def extract(section: str, heading: str | None, text: str,
            subsections: list[tuple[str, int, str, str]],
            known_sections: list[str] | None = None,
            known_terms: set[str] | None = None,
            own_code: bool = False) -> list[Definition]:
    """Definitions in one version of a section.

    `subsections`: (pincite, depth, printed_label, text) in document order.
    `known_terms`: term keys defined anywhere in the Code; with it, deeming
    provisions are extracted too (a second pass, once the terms are known)."""
    defs: list[Definition] = []
    seen: set[tuple[str, str]] = set()
    is_def_section = bool(re.search(r"\bdefinitions?\b", heading or "", re.I))

    def add(term, pin, verb, form, raw, qual, body, scope_pin):
        key = (pin, term_key(term))
        if key in seen or not term_key(term):
            return
        seen.add(key)
        if raw is None:
            basis = "implied"
            parts = section.split("-")
            if section in CODE_WIDE_SECTIONS or section in CODE_WIDE_REPEALED:
                scopes = [("code", "")]
            else:
                scopes = [("chapter", "-".join(parts[:-1]))] if is_def_section else [("section", section)]
        else:
            scopes, ok = resolve_scope(raw, section, scope_pin, known_sections, own_code)
            basis = "stated" if ok else "unresolved"
            if not ok:
                scopes = []
        defs.append(Definition(term, pin, verb.lower(), form, basis, raw, qual, body.strip(), scopes,
                               references(body)))

    # the section's lead-in: the text before its first subsection
    first = subsections[0][3] if subsections else None
    cut = text.find(first) if first else -1
    lead = text[:cut] if cut > 0 else (text if not subsections else "")
    # drop the first printed label that trails the lead-in ("...requires:\n1. ")
    lead_reach = _lead_scope(lead[-600:]) if lead else (None, None)
    stated: dict[str, tuple[str | None, str | None, str]] = {"": (*lead_reach, "")}

    for i, (pin, depth, _label, t) in enumerate(subsections):
        # the reach in force here: the nearest enclosing unit that states one
        parent = pin
        reach = None
        while True:
            parent = re.sub(r"\([^()]*\)$", "", parent)
            if parent in stated and stated[parent][0]:
                reach = stated[parent]
                break
            if not parent:
                break
        m = _HEAD.match(t)
        if m:
            verb = m.group("verb") or ":"
            if verb.lower() in ("is", "are") and not (reach or is_def_section):
                m = None                        # '"X" is ...' outside a definitions list is prose
        if m:
            body = [t]
            for pin2, depth2, label2, t2 in subsections[i + 1:]:
                if depth2 <= depth:
                    break
                body.append(f"{label2} {t2}")
            r = reach or (None, None, "")
            own = _COND_REACH.fullmatch((m.group("cond") or "").strip())
            if own:                             # the head states its own reach; it governs
                r = (own.group(1), r[1], pin)
            for term in _terms(m.group(1), m.group(2), m.group(4)):
                add(term, pin, verb, "list", r[0], r[1], "\n".join(body), r[2])
        else:
            own = _lead_scope(t)
            # a lead-in is a unit that states a reach and ends on a colon
            if own[0] and t.rstrip().endswith(":"):
                stated[pin] = (*own, pin)

    # a definitions section with no numbered items: one definition to a
    # paragraph; in the code-wide sections, to a sentence
    if not subsections and (is_def_section or lead_reach[0]):
        by_sentence = section in CODE_WIDE_SECTIONS
        for para in text.split("\n"):
            for sent in (_SENTENCE_HEAD.split(para) if by_sentence else [para]):
                m = _HEAD.match(sent)
                if m and (m.group("verb") or "").lower() not in ("is", "are", ""):
                    own = _COND_REACH.fullmatch((m.group("cond") or "").strip())
                    raw = own.group(1) if own else lead_reach[0]
                    for term in _terms(m.group(1), m.group(2), m.group(4)):
                        add(term, "", m.group("verb"), "list", raw, lead_reach[1], para, "")
                    for m2 in (_ELIDED.finditer(sent, m.end()) if by_sentence else ()):   # a term sharing the verb
                        add(" ".join(m2.group(1).split()), "", m.group("verb"), "list", raw, lead_reach[1], para, "")

    # inline: a reach, then a quoted term and a verb, in running text
    units = [("", lead)] + [(pin, t) for pin, _d, _l, t in subsections]
    if not subsections:
        units = [("", text)]
    for pin, t in units:
        for m in _INLINE.finditer(t):
            if not _is_lead(m):
                continue
            raw = m.group(2)
            q = _QUALIFIER.search(m.group(3) or "")
            end = t.find("\n", m.end())
            body = t[m.start():end if end != -1 else len(t)]
            # groups: 1 scope phrase, 2 reach, 3 words between, 4 term, 5 more terms, 7 verb
            for term in [m.group(4)] + re.findall(_TERM, m.group(5) or ""):
                term = " ".join(term.split())
                if (pin, term_key(term)) not in seen and not any(
                        d.term_key == term_key(term) and d.form == "list" for d in defs):
                    add(term, pin, m.group(7), "inline", raw, q.group(1).strip(" ,") if q else None, body, pin)
    if section in HAND_DEFINITIONS:
        terms, verb, raw, qual = HAND_DEFINITIONS[section]
        for term in terms:
            if ("", term_key(term)) not in seen and _use_pattern(term_key(term)).search(text):
                seen.add(("", term_key(term)))
                defs.append(Definition(term, "", verb, "hand", "stated" if raw else "implied", raw, qual,
                                       text.strip(), [("code", "")], references(text)))
    if known_terms:
        defs += deemed(section, text, subsections, known_sections, known_terms, own_code)
    return defs


def deemed(section: str, text: str, subsections: list[tuple[str, int, str, str]],
           known_sections: list[str] | None, known_terms: set[str],
           own_code: bool = False) -> list[Definition]:
    """Deeming provisions: a sentence that states its reach and puts something
    inside a term the Code defines ("... must be deemed a vehicle")."""
    out: list[Definition] = []
    seen: set[tuple[str, str]] = set()
    units = [(pin, t) for pin, _d, _l, t in subsections] or [("", text)]
    if subsections:
        first = text.find(subsections[0][3])
        if first > 0:
            units.insert(0, ("", text[:first]))
    for pin, t in units:
        for sent in re.split(r"(?<=[.;])\s+(?=[A-Z(])|\n", t):
            m = _DEEMED.search(sent)
            r = _DEEM_REACH.search(sent)
            if not m or not r or _HEAD.match(sent):
                continue
            if re.search(r"\b(?:no|not|never|nor)\b[^.]{0,60}$", sent[:m.start()], re.I):
                continue                        # "shall not be deemed a ..." excludes; it does not define
            words = " ".join(m.group(2).lower().split()).split()
            cat = next((" ".join(words[:n]) for n in range(len(words), 0, -1)
                        if " ".join(words[:n]) in known_terms), None)
            if cat is None or (pin, cat) in seen:
                continue
            scopes, ok = resolve_scope(r.group(1), section, pin, known_sections, own_code)
            if not ok:
                continue
            seen.add((pin, cat))
            out.append(Definition(cat, pin, m.group(1).lower(), "deemed", "stated", r.group(1), None,
                                  " ".join(sent.split()), scopes, []))
    return out


_LABEL = re.compile(r"^(?:(\d{1,3})\.|([a-z]{1,2})\.|\((\d{1,3})\)|\(([a-z]{1,2})\)|\[(\d{1,3})\]|\[([a-z]{1,2})\])\s+(.*)$")


def subsections_from_text(text: str) -> list[tuple[str, int, str, str]]:
    """(pincite, depth, printed_label, text) read off the printed labels.

    The Code numbers `1.` `a.` `(1)` `(a)` `[1]` `[a]`, one level each, and the
    stored text sets each item on its own line. `provision_subsections` holds
    the parse made from the Council's HTML, but only for versions that came
    with HTML; a point-in-time version rebuilt from the session laws has text
    alone, and this reads the same structure from it. A line with no label
    continues the item above it."""
    out: list[list] = []
    path: list[str] = []
    for line in text.split("\n"):
        m = _LABEL.match(line.strip())
        if not m:
            if out and line.strip():
                out[-1][3] += "\n" + line.strip()
            continue
        level = next(i for i in range(6) if m.group(i + 1) is not None)
        value = m.group(level + 1)
        if level > len(path):                   # a level skipped: not this hierarchy
            if out:
                out[-1][3] += "\n" + line.strip()
            continue
        path = path[:level] + [value]
        printed = line.strip()[:len(line.strip()) - len(m.group(7))].strip()
        out.append(["".join(f"({v})" for v in path), level + 1, printed, m.group(7)])
    return [tuple(r) for r in out]


def extract_all(conn, *, apply: bool = False) -> dict:
    known = sorted((c.split("§ ", 1)[1] for (c,) in conn.execute(
        "SELECT citation FROM provisions WHERE citation LIKE 'N.D.C.C. § %'")), key=natkey)
    subs: dict[int, list] = {}
    for vid, pin, depth, label, t in conn.execute(
            "SELECT version_id, pincite, depth, printed_label, text FROM provision_subsections "
            "ORDER BY version_id, seq"):
        subs.setdefault(vid, []).append((pin, depth, label, t))
    if apply:
        conn.executescript("DROP TABLE IF EXISTS defined_term_scopes; DROP TABLE IF EXISTS defined_terms;")
        conn.executescript(SCHEMA)
    tally: Counter = Counter()
    t0 = time.time()
    versions = conn.execute(
        "SELECT p.id, v.id, p.citation, p.heading, v.text_content FROM provision_versions v "
        "JOIN provisions p ON p.id = v.provision_id WHERE p.citation LIKE 'N.D.C.C. § %'").fetchall()

    def units_of(vid: int, text: str):
        units = subs.get(vid)
        if units is None:
            units = subsections_from_text(text or "")
            subs[vid] = units
            tally["versions parsed from text"] += bool(units)
        return units

    own_code = {cite.split("§ ", 1)[1].rsplit("-", 1)[0] for _p, _v, cite, _h, text in versions
                if _OWN_CODE.search(text or "")}
    tally["chapters that establish a code of their own"] = len(own_code)

    # pass 1: the quoted-term definitions; pass 2: deeming provisions, which
    # need to know what the Code's defined terms are
    found: dict[int, list[Definition]] = {}
    terms: set[str] = set()
    for pid, vid, cite, heading, text in versions:
        tally["versions scanned"] += 1
        sec = cite.split("§ ", 1)[1]
        got = extract(sec, heading, text or "", units_of(vid, text), known,
                      own_code=sec.rsplit("-", 1)[0] in own_code)
        if got:
            found[vid] = got
            terms.update(d.term_key for d in got)
    for pid, vid, cite, heading, text in versions:
        if "deemed" not in (text or "") and "considered" not in (text or ""):
            continue
        sec = cite.split("§ ", 1)[1]
        got = deemed(sec, text or "", units_of(vid, text), known, terms, sec.rsplit("-", 1)[0] in own_code)
        if got:
            found.setdefault(vid, []).extend(got)
    for pid, vid, cite, heading, text in versions:
        if vid not in found:
            continue
        tally["versions with definitions"] += 1
        for d in found[vid]:
            tally["definitions"] += 1
            tally[f"form: {d.form}"] += 1
            tally[f"scope: {d.scope_basis}"] += 1
            for kind in {k for k, _ in d.scopes}:
                tally[f"reach: {kind}"] += 1
            if d.qualifier:
                tally["with a context qualifier"] += 1
            for kind in {r["kind"] for r in d.refers}:
                tally[f"points to: {kind}"] += 1
            if apply:
                cur = conn.execute(
                    "INSERT OR IGNORE INTO defined_terms (provision_id, version_id, pincite, term, term_key, verb, "
                    "form, scope_basis, scope_raw, qualifier, text, refers_to) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                    (pid, vid, d.pincite, d.term, d.term_key, d.verb, d.form, d.scope_basis,
                     d.scope_raw, d.qualifier, d.text, json.dumps(d.refers) if d.refers else None))
                if cur.rowcount:
                    conn.executemany("INSERT OR IGNORE INTO defined_term_scopes VALUES (?,?,?)",
                                     [(cur.lastrowid, k, r) for k, r in d.scopes])
    stats = dict(sorted(tally.items()))
    stats["seconds"] = round(time.time() - t0, 1)
    stats["applied"] = apply
    if apply:
        conn.execute("INSERT INTO provenance (operation, command, rows_affected, notes) VALUES (?,?,?,?)",
                     ("defined_terms", " ".join(sys.argv), tally["definitions"], json.dumps(stats)))
        conn.commit()
    return stats


# ---------------------------------------------------------------------------
# Reading: the definitions that govern a section
# ---------------------------------------------------------------------------
# narrowest reach first: a section's own definition displaces its chapter's
_RANK = {"subsection": 0, "section": 1, "chapter": 2, "title": 3, "code": 4}
TEXT_CAP = 1500             # characters of one definition returned
MAX_TERMS = 30              # definitions returned with their text
CONTEXT_NOTE = ("A definition whose lead-in says \"unless the context otherwise requires\" (or the "
                "like) yields where the context requires. This service matches words; it cannot "
                "tell whether the context does. Read the `qualifier` of each entry.")
DEEMED_NOTE = ("An entry's `deemed` list holds provisions that put something inside the term for a "
               "reach covering this section. A deeming provision is the more specific text and can "
               "displace the general definition (City of Lincoln v. Johnston, 2012 ND 139, ¶¶ 9-10: a "
               "bicycle is a \"vehicle\" under N.D.C.C. § 39-08-01 although the title's definition "
               "excepts devices moved by human power). Read both.")
NESTED_NOTE = ("Entries marked `via` are terms that another listed definition uses, read as its own "
               "section defines them. One level only: a definition may use further defined terms "
               "that are not listed.")
CONDITION_NOTE = ("An entry's `condition` is a clause its definition carries between the term and the "
                  "verb (\"Park\", when prohibited, means ...). The definition holds only on that "
                  "condition; this service matches the word and cannot tell whether it is met.")
HYPHEN_NOTE = ("`hyphenated_uses` counts the uses of a term printed with a hyphen between its words "
               "(\"good-faith attempt\" for the defined term \"good faith\"); `matched_form` "
               "\"hyphenated\" means every use in the section is of that kind. The term is then a "
               "modifier, and whether the definition governs it is for the reader.")
READ_FIRST_NOTE = ("Read these definitions before giving a term its ordinary meaning "
                   "(N.D.C.C. § 1-02-02: \"any words explained in this code are to be "
                   "understood as thus explained\").")
SCOPE_NOTE = ("Only definitions whose own stated reach covers this section are listed (its "
              "section, chapter, title, or the whole code). A definition in another chapter may "
              "still carry over under N.D.C.C. § 1-01-09 unless a contrary intention plainly "
              "appears; those are not listed. Definitions written without quotation marks are "
              "not yet indexed, so the list is a floor.")


def has_tables(conn, alias: str = "") -> bool:
    q = f"{alias}." if alias and alias != "main" else ""
    try:
        return conn.execute(f"SELECT 1 FROM {q}sqlite_master WHERE name='defined_term_scopes'").fetchone() is not None
    except Exception:  # noqa: BLE001
        return False


# Between the words of a term: white space, or one hyphen. A term of two words
# used as a modifier is printed with a hyphen ("an unsuccessful, good-faith
# attempt", N.D.C.C. § 38-08-08(3)(c), is a use of "good faith"). The guards
# outside the term stay, so a term never matches inside a longer compound
# ("non-motor-vehicle" is no use of "motor vehicle").
_WORD_GAP = r"(?:[\s\u00a0]+|-)"


def _use_pattern(key: str) -> re.Pattern:
    """The term as a whole phrase, any case, with a regular plural or possessive;
    the words of a term may be joined by a hyphen in place of the space."""
    words = [re.escape(w) for w in key.split()]
    last = words[-1]
    if re.search(r"[a-z]$", key):
        if key.endswith("y") and not re.search(r"[aeiou]y$", key):
            last = f"(?:{last}|{re.escape(key.split()[-1][:-1])}ies)"
        last += r"(?:e?s)?(?:'s|\u2019s|s'|s\u2019)?"
    return re.compile(r"(?<![\w-])" + _WORD_GAP.join(words[:-1] + [last]) + r"(?![\w-])", re.I)


def is_hyphenated_use(key: str, matched: str) -> bool:
    """True when `matched`, a use of the term `key`, joins the term's words with
    a hyphen the term itself does not have ("good-faith" for "good faith")."""
    return matched.count("-") > key.count("-")


def condition(text: str) -> str | None:
    """The clause a definition's head carries between the term and the verb:
    `"Park", when prohibited, means` -> "when prohibited". The definition
    holds only on that condition, which no word match can test."""
    m = _HEAD.match(text.split("\n", 1)[0])
    return " ".join(m.group("cond").split()) if m and m.group("cond") else None


def _after_head(text: str) -> int:
    """Where a definition's own words begin: past the term(s) being defined."""
    m = _HEAD.match(text.split("\n", 1)[0]) or re.search(_TERM, text[:400])
    return m.end() if m else 0


# "Will" includes codicils (N.D.C.C. § 1-01-49), and the word is far more often
# the auxiliary ("the department will adopt"). The noun follows a determiner
# or a possessive; the plural is always the noun.
_NOUN_WILL = re.compile(
    r"(?:\b(?:a|the|any|no|each|every|such|said|this|that|last|living|valid|written|holographic|international|"
    r"prior|later|former|joint|mutual|lost|whose|his|her|their|its)|['’]s|s['’])[ \u00a0]+$", re.I)


MAX_NESTED = 6              # terms brought in because a returned definition uses them
MAX_HOPS = 2                # pointers followed from one definition


def _reach(r) -> str:
    return r["kind"] if r["kind"] == "code" else f"{r['kind']} {r['ref']}"


class _Reader:
    """Definitions in force on one date, fetched by the reach that covers a section."""

    def __init__(self, conn, alias: str, as_of_date: str | None):
        self.conn = conn
        self.q = f"{alias}." if alias and alias != "main" else ""
        if as_of_date is None:
            self.when, self.args = "v.id = p.current_version_id", []
        else:
            self.when = "COALESCE(v.effective_start,'0000-01-01') <= ? AND COALESCE(v.effective_end, ?) > ?"
            self.args = [as_of_date, corpus.OPEN_ENDED, as_of_date]
        self._cache: dict[str, list] = {}
        self._pat: dict[str, re.Pattern] = {}

    def pattern(self, key: str) -> re.Pattern:
        if key not in self._pat:
            self._pat[key] = _use_pattern(key)
        return self._pat[key]

    def covering(self, section: str) -> list:
        """Every definition and deeming provision whose reach covers `section`."""
        if section not in self._cache:
            parts = section.split("-")
            self._cache[section] = self.conn.execute(
                f"SELECT t.*, s.kind, s.ref, p.citation FROM {self.q}defined_term_scopes s "
                f"JOIN {self.q}defined_terms t ON t.id = s.defined_term_id "
                f"JOIN {self.q}provision_versions v ON v.id = t.version_id "
                f"JOIN {self.q}provisions p ON p.id = t.provision_id "
                f"WHERE ((s.kind='code') OR (s.kind='title' AND s.ref=?) OR (s.kind='chapter' AND s.ref=?) "
                f"   OR (s.kind='section' AND s.ref=?)) AND {self.when}",
                [parts[0], "-".join(parts[:-1]), section] + self.args).fetchall()
        return self._cache[section]

    def in_section(self, section: str, key: str | None = None) -> list:
        """Definitions made IN a section (any reach), optionally of one term."""
        sql = (f"SELECT t.*, COALESCE(s.kind, 'section') AS kind, COALESCE(s.ref, ?) AS ref, p.citation "
               f"FROM {self.q}defined_terms t "
               f"JOIN {self.q}provision_versions v ON v.id = t.version_id "
               f"JOIN {self.q}provisions p ON p.id = t.provision_id "
               f"LEFT JOIN {self.q}defined_term_scopes s ON s.defined_term_id = t.id "
               f"WHERE p.citation = ? AND t.form != 'deemed' AND {self.when}")
        args = [section, f"N.D.C.C. § {section}"] + self.args
        if key:
            sql += " AND t.term_key = ?"
            args.append(key)
        # one row a definition, at its widest reach (a definition with no
        # resolved reach reads as made for its own section)
        best: dict[int, object] = {}
        for r in self.conn.execute(sql, args):
            if r["id"] not in best or _RANK[r["kind"]] > _RANK[best[r["id"]]["kind"]]:
                best[r["id"]] = r
        return list(best.values())

    def named(self, near: str, cands: list) -> list:
        """The candidates a pointer names: the phrase that ends where the
        pointing words begin, and the phrases joined to it by "or" / "and" / a
        comma. "a motor vehicle or a recreational vehicle as defined in section
        39-01-01" names two; "directed to an obligor's employer or income
        payer, as defined by section 14-09-09.10" names two, and not
        "obligor", which is merely nearby. An item of the series that is no
        candidate ("sexual conduct") is stepped over."""
        tail = near[-240:]
        out: list = []
        by_len = sorted(cands, key=lambda c: -len(c["term_key"]))
        while True:
            tail = tail.rstrip(" \u00a0,\"“”")
            hit = None
            for c in by_len:
                for m in self.pattern(c["term_key"]).finditer(tail):
                    if m.end() == len(tail):
                        hit = (c, m.start())
                        break
                if hit:
                    break
            if hit:
                if all(o["id"] != hit[0]["id"] for o in out):
                    out.append(hit[0])
                tail = tail[:hit[1]]
            else:                               # an item that is no candidate: at most four words
                m = re.search(r"(?<![\w'’\-])(?:(?!(?:or|and)\b)[\w'’\-]+[ \u00a0]+){0,3}"
                              r"(?!(?:or|and)\b)[\w'’\-]+$", tail)
                if not m:
                    break
                tail = tail[:m.start()]
            j = re.search(r"(?:,?\s+(?:or|and)\s+|,\s+)(?:(?:an?|the|any)\s+)?$", tail)
            if not j:
                break
            tail = tail[:j.start()]
        return out

    def in_chapter(self, chapter: str, key: str) -> list:
        return self.conn.execute(
            f"SELECT t.*, 'chapter' AS kind, ? AS ref, p.citation FROM {self.q}defined_terms t "
            f"JOIN {self.q}provision_versions v ON v.id = t.version_id "
            f"JOIN {self.q}provisions p ON p.id = t.provision_id "
            f"WHERE p.citation LIKE ? AND t.term_key = ? AND t.form != 'deemed' AND {self.when}",
            [chapter, f"N.D.C.C. § {chapter}-%", key] + self.args).fetchall()

    def follow(self, row, hops: int = MAX_HOPS, seen: set | None = None) -> list[dict]:
        """Where a definition points for its meaning, resolved for the date.

        A pointer to a section brings back that section's definition of the
        term itself, or of any term the pointing text names (`fireworks as
        defined by section 23-15-01`). A pointer outside the Code is reported."""
        if not row["refers_to"]:
            return []
        seen = seen if seen is not None else set()
        seen.add(row["id"])
        out = []
        for ref in json.loads(row["refers_to"]):
            if ref["kind"] == "outside":
                out.append({"outside_the_code": ref["ref"],
                            "note": "defined by reference to law this corpus does not hold; not followed"})
                continue
            if ref["kind"] == "section":
                cands = self.in_section(ref["ref"])
                where = f"N.D.C.C. § {ref['ref']}"
            elif ref["kind"] == "chapter":
                cands = self.in_chapter(ref["ref"], row["term_key"])
                where = f"N.D.C.C. ch. {ref['ref']}"
            else:
                out.append({"points_to": f"N.D.C.C. title {ref['ref']}", "note": "a whole title; not followed"})
                continue
            # the term itself, and the terms the pointing text names ("a
            # snowmobile as defined in section 39-24-01")
            at = next((m for m in _REF_IN.finditer(row["text"])
                       if m.group(1).lower().rstrip("s") == ref["kind"]
                       and ref["ref"] in re.findall(_NUM, m.group(2))), None)
            cands = [c for c in cands if c["id"] not in seen]
            kept = [c for c in cands if c["term_key"] == row["term_key"]]
            if at:
                kept += [c for c in self.named(row["text"][:at.start()], cands)
                         if all(k["id"] != c["id"] for k in kept)]
            if not kept:
                out.append({"points_to": where,
                            "note": "no quoted-term definition of this term is indexed there; read the section"})
            for c in kept[:3]:
                e = {"term": c["term"], "defined_in": c["citation"] + (c["pincite"] or ""),
                     "definition": c["text"][:TEXT_CAP]}
                if len(c["text"]) > TEXT_CAP:
                    e["definition_truncated"] = True
                if c["qualifier"]:
                    e["qualifier"] = c["qualifier"]
                if hops > 1:
                    more = self.follow(c, hops - 1, seen)
                    if more:
                        e["incorporates"] = more
                out.append(e)
        return out


def governing(conn, alias: str, section: str, text: str, as_of_date: str | None = None,
              *, with_text: bool = True, spans: dict | None = None) -> dict | None:
    """The defined terms a section uses, each with the definition that reaches it.

    `section` is the section number ('39-08-01'); `text` its text. A definition
    reaches the section when its stated (or implied) scope names the section,
    its chapter, its title or the code, and it is in force on `as_of_date`
    (today when None). Where a term is defined at more than one reach the
    narrowest governs and the others are listed under `also_defined`. A phrase
    that is itself a defined term is matched first, so "motor vehicle" does not
    count as a use of "vehicle". Definitions made in the section itself are left
    out: the reader has them.

    Three things ride with an entry:
      deemed        provisions that put something inside the term for a reach
                    covering this section ("a bicycle ... must be deemed a
                    vehicle"); they can displace the definition
      incorporates  the definition a pointer leads to ("has the meaning
                    provided in section ..."), followed up to two steps
      via           the entry is here because the named term's definition uses
                    it (one level; terms defined for the whole code are not
                    brought in this way)

    `spans`, when a dict is passed, is filled with term key -> [(start, end)],
    the offsets in `text` of each use counted (the section page marks them).

    Returns None when the tables are absent."""
    if not has_tables(conn, alias):
        return None
    rd = _Reader(conn, alias, as_of_date)
    own = f"N.D.C.C. § {section}"

    def split(rows, exclude: str | None):
        defs: dict[str, list] = {}
        deem: dict[str, list] = {}
        for r in rows:
            if exclude and r["citation"] == exclude:
                continue
            (deem if r["form"] == "deemed" else defs).setdefault(r["term_key"], []).append(r)
        for v in list(defs.values()) + list(deem.values()):
            v.sort(key=lambda r: (_RANK[r["kind"]], r["citation"], r["pincite"]))
        return defs, deem

    def uses(body: str, keys, spend=(), *, start: int = 0, names: bool = True,
             where: dict | None = None) -> list[tuple[str, int, int]]:
        """(term key, count, hyphenated count) for the keys `body` uses from
        `start` on; longest phrase first, a matched span spent. The third
        number counts the uses printed with a hyphen between the term's words. `spend`: keys that take their span
        and are not reported ("United States" is not a use of "state").
        `names=False` leaves out a capitalized word that follows another
        capitalized word: a proper name ("the Federal Food, Drug and Cosmetic
        Act" is not a use of "act")."""
        spent = [False] * len(body)
        out = []
        keys = set(keys)
        for key in sorted(keys | set(spend), key=lambda k: (-len(k), k)):
            n = hyph = 0
            for m in rd.pattern(key).finditer(body, start):
                if not any(spent[m.start():m.end()]):
                    spent[m.start():m.end()] = [True] * (m.end() - m.start())
                    if key == "will" and m.group(0).lower() == "will" and not _NOUN_WILL.search(body[:m.start()]):
                        continue
                    if not names and body[m.start()].isupper() and re.search(
                            r"\b[A-Z][\w'’\-]*,?(?: and| of)?[ \u00a0]+$", body[:m.start()]):
                        continue
                    n += 1
                    hyph += is_hyphenated_use(key, m.group(0))
                    if where is not None and key in keys:
                        where.setdefault(key, []).append((m.start(), m.end()))
            if n and key in keys:
                out.append((key, n, hyph))
        return out

    def entry(key: str, cands: list, deems: list, give_text: bool) -> dict:
        e: dict = {}
        if cands:
            r = cands[0]
            e = {"term": r["term"], "defined_in": r["citation"] + (r["pincite"] or ""),
                 "reach": _reach(r), "reach_basis": r["scope_basis"], "verb": r["verb"]}
            if r["qualifier"]:
                e["qualifier"] = r["qualifier"]
            cond = condition(r["text"])
            if cond:
                e["condition"] = cond
            if give_text:
                e["definition"] = r["text"][:TEXT_CAP]
                if len(r["text"]) > TEXT_CAP:
                    e["definition_truncated"] = True
                inc = rd.follow(r)
                if inc:
                    e["incorporates"] = inc
            elif r["refers_to"]:
                e["points_elsewhere"] = True
            others, seen = [], {e["defined_in"]}
            for o in cands[1:]:
                ref = o["citation"] + (o["pincite"] or "")
                if ref not in seen:
                    seen.add(ref)
                    others.append({"defined_in": ref, "reach": _reach(o)})
            if others:
                e["also_defined"] = others
        else:
            e = {"term": deems[0]["term"], "defined_in": None,
                 "note": "no quoted-term definition reaches this section; see `deemed`"}
        if deems:
            seen = set()
            e["deemed"] = []
            for d in deems:
                ref = d["citation"] + (d["pincite"] or "")
                if ref not in seen:
                    seen.add(ref)
                    e["deemed"].append({"provision": ref, "reach": _reach(d), "text": d["text"][:TEXT_CAP]})
        return e

    defs, deem = split(rd.covering(section), own)
    found = uses(text, set(defs) | set(deem), where=spans)
    if not found:
        return {"count": 0, "terms": [], "scope_note": SCOPE_NOTE}

    def rank(key):
        rows = defs.get(key) or deem[key]
        return _RANK[rows[0]["kind"]]

    found.sort(key=lambda f: (rank(f[0]), -f[1], f[0]))
    terms, have = [], set()
    for key, n, hyph in found:
        e = entry(key, defs.get(key, []), deem.get(key, []), with_text and len(terms) < MAX_TERMS)
        e["uses_in_section"] = n
        if hyph:
            # found as a modifier: say so, and how many of the uses were
            e["hyphenated_uses"] = hyph
            if hyph == n:
                e["matched_form"] = "hyphenated"
        terms.append(e)
        have.add(key)

    # one level down: terms a returned definition itself uses, read in the
    # DEFINING section's context (its own sibling definitions included)
    nested, omitted = [], []
    if with_text:
        for key, _n, _h in found:
            rows = defs.get(key)
            if not rows:
                continue
            r = rows[0]
            dsec = r["citation"].split("§ ", 1)[1]
            ddefs, ddeem = split(list(rd.covering(dsec)) + list(rd.in_section(dsec)), None)
            ddefs = {k: [x for x in v if x["id"] != r["id"]] for k, v in ddefs.items()}
            # not brought in this way: a term defined for the whole code, and a
            # definition that holds only on a condition ("Park", when
            # prohibited); each still takes the words it matches
            wide = {k for k, v in ddefs.items() if v and (
                _RANK[v[0]["kind"]] >= _RANK["code"] or condition(v[0]["text"]))}
            ddefs = {k: v for k, v in ddefs.items() if v and k not in wide}
            for k2, _c, _h in uses(r["text"], set(ddefs) - have - {key}, wide,
                               start=_after_head(r["text"]), names=False):
                have.add(k2)
                if len(nested) >= MAX_NESTED or len(terms) + len(nested) >= MAX_TERMS:
                    omitted.append(ddefs[k2][0]["term"])
                    continue
                e = entry(k2, ddefs[k2], ddeem.get(k2, []), True)
                e["via"] = r["term"]
                nested.append(e)
    terms += nested

    out = {"count": len(terms), "terms": terms, "scope_note": SCOPE_NOTE}
    if terms:
        out["read_first_note"] = READ_FIRST_NOTE
    if any("qualifier" in t for t in terms):
        out["context_note"] = CONTEXT_NOTE
    if any("condition" in t for t in terms):
        out["condition_note"] = CONDITION_NOTE
    if any("deemed" in t for t in terms):
        out["deemed_note"] = DEEMED_NOTE
    if any("hyphenated_uses" in t for t in terms):
        out["hyphen_note"] = HYPHEN_NOTE
    if nested or omitted:
        out["nested_note"] = NESTED_NOTE
    if omitted:
        out["nested_not_shown"] = sorted(set(omitted))
    if with_text and len(found) > MAX_TERMS:
        out["text_omitted_after"] = MAX_TERMS
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--apply", action="store_true", help="write the tables (default: dry-run counts)")
    args = ap.parse_args()
    path = corpus.resolve_corpus_db_path("ndcc")
    conn = corpus.get_corpus_connection(path, read_only=not args.apply)
    try:
        for k, v in extract_all(conn, apply=args.apply).items():
            print(f"{k}: {v}")
    finally:
        conn.close()


if __name__ == "__main__":
    main()

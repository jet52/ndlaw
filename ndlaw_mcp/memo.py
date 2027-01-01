"""Pure helpers for the jetmemo authority-research tools.

Disposition/syllabus extraction, citing-sentence location, and the
conservative treatment-signal classifier. No DB access here; ``server.py``
holds the ``@mcp.tool()`` wrappers that aggregate over the citation graph.

Treatment classification is deliberately conservative and NON-authoritative:
it scans only the citing sentence, never emits an overall "still good law"
verdict, and the wrapper always returns the underlying sentence for human
verification. A misclassified negative treatment is worse than none.
"""

import re

from .proofread import find_paragraph

# --- disposition (modern opinions) ------------------------------------------

_DISPOSITION_WORDS = (
    "AFFIRMED", "REVERSED", "REMANDED", "VACATED", "DISMISSED", "MODIFIED",
    "REINSTATED", "GRANTED", "DENIED",
)
# Discipline and certified-question slips print their own outcomes ("SUSPENSION ORDERED.",
# "CERTIFIED QUESTION ANSWERED."). Whole-line patterns, not words: "ORDERED" and "SUSPENDED"
# also stand alone in the caps of an order's operative paragraphs.
_OUTCOME_LINE = re.compile(
    r"(?!IT IS |ORDERED)[A-Z ,]*(?:DISBARMENT|SUSPENSION|REPRIMAND|CENSURE|ADMONITION|DISCIPLINE|"
    r"REINSTATEMENT|RESTITUTION|REFUND|PROBATION|REMAND|CONDITIONS)[A-Z ,]*(?:ORDERED|LIFTED|CONTINUED)"
    r"|TRANSFER TO [A-Z ]+ STATUS(?: ORDERED)?"
    r"|(?:DISBARRED|SUSPENDED|REPRIMANDED)"
    r"|REMAND WITH INSTRUCTIONS"
    r"|(?:CERTIFIED )?QUESTIONS? (?:NOT )?ANSWERED[A-Z ,]*"
)


def extract_disposition(text: str) -> str | None:
    """Return the disposition line from a modern opinion's header, or None.

    Modern ND opinions print the disposition as a standalone all-caps line
    (e.g. ``REVERSED AND REMANDED.``) between the "Appeal from..." line and the
    "Opinion of the Court by..." byline. Derived/heuristic — callers should
    label it as such."""
    # Header is everything before the first paragraph marker (¶1); fall back to
    # a generous prefix when the opinion carries no markers.
    head_end = text.find("[¶")
    head = text[: head_end if head_end != -1 else 4000]
    lines = [ln.strip() for ln in head.splitlines()]
    for k, line in enumerate(lines):
        if not (8 <= len(line) <= 80):
            continue
        core = line.rstrip(".")
        # All-caps line (letters/spaces/punctuation only) naming a disposition.
        if core != core.upper():
            continue
        if not (any(w in core for w in _DISPOSITION_WORDS) or _OUTCOME_LINE.fullmatch(core)):
            continue
        if re.fullmatch(r"[A-Z0-9 ,;.'\-/]+", core):
            # A long disposition wraps onto the next line(s) of the slip
            # ("AFFIRMED IN PART, REVERSED IN PART, AND REMANDED WITH" /
            # "INSTRUCTIONS."); until 2026-11-20 only the first line was read.
            # Join all-caps continuation lines until one ends with a period.
            j = k
            while not lines[j].endswith(".") and j + 1 < len(lines):
                step = 1 if lines[j + 1] or j + 2 >= len(lines) else 2  # double-spaced slip text
                nxt = lines[j + step]
                if not nxt or nxt.startswith("PER CURIAM") or nxt != nxt.upper() or not re.fullmatch(r"[A-Z0-9 ,;.'\-/]+", nxt):
                    break
                j += step
                core = f"{core} {nxt.rstrip('.')}"
            return core
    return None


# --- syllabus (pre-1953 opinions) -------------------------------------------

_SYLLABUS_END = re.compile(
    r"\n(?:Attorneys and Law Firms|OPINION\b|West Headnotes)", re.IGNORECASE
)


def extract_syllabus(text: str) -> list[str] | None:
    """Return the court's syllabus points (pre-1953), or None if absent.

    Pre-1953 ND opinions publish a "Syllabus by the Court" — numbered holdings
    separated by non-breaking-space-only lines — before the opinion body."""
    m = re.search(r"Syllabus by the Court\.?", text)
    if not m:
        return None
    block = text[m.end():]
    end = _SYLLABUS_END.search(block)
    if end:
        block = block[: end.start()]
    block = block[:4000]
    # Points are separated by blank/nbsp-only lines.
    raw_points = re.split(r"\n[\s ]*\n", block)
    points = []
    for p in raw_points:
        cleaned = re.sub(r"[\s ]+", " ", p).strip()
        # Drop stray leading page markers ("*942" or bracketed "[*942]") and empties.
        cleaned = re.sub(r"^\[?\*\d+\]?\s*", "", cleaned)
        if len(cleaned) > 20:
            points.append(cleaned)
    return points or None


# --- citing sentence (citator) ----------------------------------------------

def context_window(text: str, idx: int, end: int,
                   before: int = 260, after: int = 220) -> str:
    """A ¶-bounded, whitespace-collapsed context window around ``text[idx:end]``.

    The window is NOT trimmed on ". " — legal abbreviations ("v.", "N.W.",
    initials) create false sentence breaks, and a treatment verb usually sits
    *before* the case name ("We overrule X v. Y, <cite>"), so naive trimming
    would drop the very signal we need. It is bounded by paragraph markers so
    it never bleeds across ¶s."""
    start = max(0, idx - before)
    # Don't cross a paragraph boundary on the left: start after the nearest
    # preceding [¶N] marker if one falls inside the window.
    pm = text.rfind("[¶", start, idx)
    if pm != -1:
        close = text.find("]", pm)
        start = close + 1 if 0 <= close < idx else pm
    stop = min(len(text), end + after)
    # Stop before the next paragraph marker so context stays within this ¶.
    nm = text.find("[¶", end, stop)
    if nm != -1:
        stop = nm
    return re.sub(r"\s+", " ", text[start:stop]).strip()


def _cite_pattern(cite_str: str) -> str:
    """``cite_str`` with flexible whitespace, never inside a longer number:
    '249 N.W.2d 92' is not found in '249 N.W.2d 921'."""
    body = r"\s+".join(re.escape(p) for p in cite_str.split())
    return rf"(?<!\d){body}(?!\d)"


def citing_context(text: str, cite_str: str, before: int = 260, after: int = 220) -> dict:
    """Locate ``cite_str`` in a citing opinion and return surrounding context + ¶.

    Returns ``{found, paragraph, context}``; see ``context_window`` for the
    windowing rules. The context is always returned for human verification."""
    m = re.search(_cite_pattern(cite_str), text) if cite_str.strip() else None
    if not m:
        return {"found": False}
    idx, end = m.start(), m.end()

    return {"found": True, "paragraph": find_paragraph(text, idx),
            "context": context_window(text, idx, end, before, after)}


# --- treatment signal (conservative) ----------------------------------------

NEGATIVE = "possible negative — verify"
DISTINGUISHED = "distinguished — verify"
POSITIVE = "possible positive"
NEUTRAL = "neutral"
# The graph has the edge but the citation was not found in the stored text, so
# no sentence was scanned. Reported as itself: "neutral" would say the passage
# was read and carried no signal.
NOT_READ = "not read — citation not located in the stored text"

# Order for surfacing: negatives must never be truncated away below positives.
SIGNAL_ORDER = {NEGATIVE: 0, DISTINGUISHED: 1, NOT_READ: 2, POSITIVE: 3, NEUTRAL: 4}

_NEG_TERMS = (
    "overrul", "abrogat", "supersed", "disapprov", "repudiat",
    "receded from", "recede from", "declined to follow", "decline to follow",
    "no longer good law", "called into question", "we reject", "is not good law",
)
# A trial court's ruling on an objection, motion or demurrer is "overruled" in
# the older opinions far more often than a case is; those are not treatment.
_RULED_ON = (r"(?:demurrers?|objections?|motions?|exceptions?|contentions?|pleas?|"
             r"assignments?|petitions?|challenges?)")
_PROCEDURAL_OVERRULE = re.compile(
    rf"\boverrul\w*\s+(?:[\w'’]+\s+){{0,4}}?{_RULED_ON}\b"
    rf"|\b{_RULED_ON}\b[^.;]{{0,60}}?\b(?:is|was|were|be|been|being|are|and|properly|court)\s+"
    r"(?:\w+\s+)?overrul\w*", re.I)
_DIST_TERMS = ("distinguish",)
_POS_TERMS = (
    "we follow", "reaffirm", "we adhere", "adhered to", "we agree with",
)


def classify_treatment(sentence: str) -> str:
    """Conservative, sentence-local treatment signal. Negative dominates.

    NOT authoritative — the citing sentence may use a treatment word about a
    different case, or quote another court. Always read the sentence."""
    low = _PROCEDURAL_OVERRULE.sub(" ", sentence).lower().replace("supersedeas", " ")
    if any(t in low for t in _NEG_TERMS):
        return NEGATIVE
    if any(t in low for t in _DIST_TERMS):
        return DISTINGUISHED
    if any(t in low for t in _POS_TERMS):
        return POSITIVE
    return NEUTRAL


def strongest_context(text: str, cite_strs: list[str]) -> dict:
    """The most telling passage in which ``text`` cites a case.

    ``cite_strs`` are every string the case may be cited by. An opinion often
    recites a case first and overrules it pages later (*State v. Herauf*,
    2012 ND 151, ¶ 15 on *Gietzen* and *Friedt*), so every occurrence is read
    and the strongest signal wins; among equals the first occurrence does.
    Returns ``{signal, context, paragraph, mentions}``, with ``NOT_READ`` and
    no context when none of the strings is in the text."""
    pats = {_cite_pattern(c) for c in cite_strs if c and c.strip()}
    spans = sorted({(m.start(), m.end()) for p in pats for m in re.finditer(p, text)})
    best, mentions, last_end = None, 0, -1
    for start, end in spans:
        if start >= last_end:
            mentions += 1
        last_end = max(last_end, end)
        context = context_window(text, start, end)
        signal = classify_treatment(context)
        if best is None or SIGNAL_ORDER[signal] < SIGNAL_ORDER[best[0]]:
            best = (signal, context, start)
    if best is None:
        return {"signal": NOT_READ, "context": None, "paragraph": None, "mentions": 0}
    return {"signal": best[0], "context": best[1],
            "paragraph": find_paragraph(text, best[2]), "mentions": mentions}

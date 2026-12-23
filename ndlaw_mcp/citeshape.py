"""What a draft cites that ``check_draft`` did not check.

The draft checker verifies North Dakota cases and primary law. Everything else
it used to pass over in silence, so a draft resting on *Strickland* and 42
U.S.C. § 1983 came back clean without a word about either. This module finds
text SHAPED like a citation and returns what no checker's span covers.

It names shapes, not authorities: it never says a citation exists or is right.
Leaning toward too much is deliberate; an extra line in a list headed "not
checked" costs a glance, a missing one is the fault this exists to end. It is
regex-only because the full extractor (jetcite) is an ingest-time dependency
and took 70 seconds on 950,000 characters. tests/test_citeshape.py and
scripts/measure_citeshape.py hold it against jetcite's results instead.

Every quantifier is bounded: the input is a stranger's text.
"""
from __future__ import annotations

import re

_SEC = r"(?:§{1,2}|[Ss]ections?|[Ss]ecs?\.)"
_NUM = r"\d[\w.:\-–]{0,24}(?:\([0-9A-Za-z]{1,5}\)){0,6}"
_STATES = ("AL|AK|AZ|AR|CA|CO|CT|DE|FL|GA|HI|ID|IL|IA|KS|KY|LA|ME|MD|MA|MI|MN|MS|MO|MT|NE|NV|NH|NJ|"
           "NM|NMSC|NMCA|NY|NC|ND|OH|OK|OR|PA|RI|SC|SD|TN|TX|UT|VT|VA|WA|WV|WI|WY|DC|CIV|CR")
# One word of a reporter's name: "U.S.", "P.3d", "Cal.", "App.", "&", "4th".
_REP_WORD = r"(?:App['’]x\.?|St\.\s?\dd|[A-Z][A-Za-z'’]{0,12}\.(?:[A-Z]\.|[a-z]\.){0,4}(?:\d[a-z]{1,2})?|&|\d[a-z]{1,2}|[A-Z]{1,3}\d[a-z])"
_NOT_REPORTER = re.compile(
    r"^(?:Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sept?|Oct|Nov|Dec|No|Nos|Dr|Mr|Mrs|Ms|St|Ave|Blvd|Rd|Inc|Co|Corp|Ltd|"
    r"Dkt|Doc|Ex|Exh|App|Tr|Vol|Ch|Art|Div|Dist|Judge|Id|R|Rec|Index|Supp|Br|See|Stat\.? Ann|N\.\s?D\.\s?R|"
    r"N\.\s?D\.\s?C\.\s?C|N\.\s?D\.\s?A\.\s?C)\b\.?(?!\s?\d[a-z])", re.I)

# Order matters: the first kind to claim a span keeps it.
_YEAR = r"(?:1[89]|20)\d\d"
_SHAPES: list[tuple[str, re.Pattern]] = [
    # number first, as the older opinions write them: "section 7483, C. L. 1913",
    # "chapter 133, Laws 1921", "section 61 of the Constitution"
    ("nd_earlier_code", re.compile(
        rf"(?:\b[Ss]ections?|\b[Ss]ecs?\.|§{{1,2}})\s*{_NUM}(?:(?:,|\s+and|,\s+and)\s*{_NUM}){{0,6}},?\s+(?:of\s+(?:the\s+)?)?(?:N\.?\s?D\.?\s?)?"
        rf"(?:Rev(?:\.|ised)\s+Codes?|Comp(?:\.|iled)\s+Laws|C\.\s?L\.|R\.\s?C\.|RC|CL)(?:\s+of)?(?:\s+{_YEAR})?")),
    ("nd_session_law", re.compile(
        rf"\b(?:[Cc]h(?:\.|apters?)|c\.)\s*\d{{1,4}},?\s+(?:of\s+(?:the\s+)?)?(?:N\.\s?D\.\s+)?(?:Sess(?:ion|\.)\s+)?(?:Laws|S\.\s?L\.)(?:\s+(?:of\s+)?{_YEAR})?")),
    ("nd_session_law", re.compile(
        rf"\bLaws\s+(?:of\s+)?{_YEAR},?\s+(?:[Cc]h(?:\.|apter)|c\.)\s*\d{{1,4}}")),
    ("federal_constitution", re.compile(
        r"\b[Aa]rt(?:\.|icle)\s*[IVX]{1,5}\s+of\s+the\s+(?:United\s+States|U\.\s?S\.|[Ff]ederal)\s+Const", )),
    ("nd_constitution", re.compile(
        r"(?:\b[Ss]ections?|\b[Ss]ecs?\.|§{1,2})\s*\d{1,3}(?:(?:,|\s+and|,\s+and)\s*\d{1,3}){0,4},?\s+(?:of\s+)?(?:the\s+|our\s+)?(?:[Ss]tate\s+|N\.\s?D\.\s+|North\s+Dakota\s+)?[Cc]onstitution")),
    ("nd_session_law", re.compile(
        r"\b(?:(?:1[89]|20)\d\d\s+)?(?:N\.\s?D\.\s+)?(?:Sess(?:ion|\.)\s+Laws|S\.\s?L\.)(?:\s+(?:of\s+)?(?:1[89]|20)\d\d)?"
        r"(?:\s*\([^)]{1,20}\))?,?\s*(?:[Cc]h(?:\.|apter)\s*\d{1,4}(?:,?\s*§{1,2}\s*\d{1,3})?)?")),
    ("nd_jury_instruction", re.compile(
        r"\b(?:North\s+Dakota|N\.\s?D\.)\s+Pattern\s+Jury\s+Instructions?,?\s*(?:[-–]\s*)?(?:(?:Civil|Criminal|Civ\.|Crim\.),?\s*)?(?:No\.\s*)?[CK]?\s?[-–]?\s?\d[\d.]{0,7}")),
    ("nd_jury_instruction", re.compile(
        r"\bN\.?\s?D\.?\s?J\.?\s?I\.?(?:[\s,–—-]{0,3}(?:Civil|CIVIL|Civ\.|Criminal|CRIMINAL|Crim\.))?[\s,–-]{0,3}(?:No\.\s*)?[CK]?\s?[-–]?\s?\d[\d.]{0,7}")),
    ("nd_attorney_general_opinion", re.compile(
        r"\b(?:N\.\s?D\.\s+)?(?:Op(?:\.|s\.|inion)?\s+(?:N\.\s?D\.\s+)?)?Att(?:['’]y|orney)\s+Gen(?:\.|eral)(?:['’]s)?\s+(?:Op(?:\.|inion)?\s+)?"
        r"(?:No\.\s*)?(?:\d{2,4}-(?:SO|[A-Z])-\d{1,3}|\d{2,4}-\d{1,3}|\d{1,4}\b)", re.I)),
    ("nd_judicial_ethics_opinion", re.compile(
        r"\b(?:N\.\s?D\.\s+)?Jud(?:\.|icial)\s+Ethics\s+Advisory\s+Comm(?:\.|ittee|['’]n)?,?\s+(?:Advisory\s+)?Op(?:\.|inion)\s*(?:No\.\s*)?\d{2,4}-\d{1,3}", re.I)),
    ("nd_constitution", re.compile(
        rf"\bN\.\s?D\.\s?Const\.?,?\s*(?:(?:amend\.\s*)?art(?:\.|icle)\s*[IVXLC\d]{{1,8}}(?:,?\s*{_SEC}\s*{_NUM})?|{_SEC}\s*{_NUM})", re.I)),
    ("nd_constitution", re.compile(
        rf"\bart(?:\.|icle)\s*[IVXLC]{{1,7}},?\s*{_SEC}\s*\d[\d.]{{0,5}},?\s+of\s+the\s+(?:North\s+Dakota|N\.\s?D\.|[Ss]tate)\s+Const", re.I)),
    ("nd_rule", re.compile(
        r"\bN\.?\s?D\.?\s?(?:Sup\.\s?Ct\.\s?)?(?:Admin\.\s?)?R\.?\s?(?!C\.)(?:[A-Z][A-Za-z.]{0,10}\s?){0,4}\d{1,3}\b(?:\.\d{1,2})?(?:\([0-9A-Za-z]{1,5}\)){0,5}")),
    ("nd_rule", re.compile(
        r"\bNorth\s+Dakota\s+Rules?\s+(?:of|for)\s+[A-Z][A-Za-z]{2,14}(?:\s+[A-Z][A-Za-z]{2,14}){0,2},?\s+(?:Rule\s+)?\d{1,3}(?:\.\d{1,2})?(?:\([0-9A-Za-z]{1,5}\)){0,5}")),
    ("nd_earlier_code", re.compile(
        rf"\b(?:N\.\s?D\.\s?R\.\s?C\.|N\.\s?D\.\s?C\.\s?L\.|C\.\s?L\.|(?:N\.\s?D\.\s+)?(?:Comp(?:\.|iled)|Rev(?:\.|ised))\s+(?:Laws|Codes?)|R\.\s?C\.)"
        rf"\s*(?:(?:of\s+)?(?:1[89]\d\d)(?:\s+Supp\.)?,?\s*)?{_SEC}\s*{_NUM}")),
    ("nd_code", re.compile(
        r"\bN\.\s?D\.\s?(?:C\.\s?C\.|A\.\s?C\.|Admin\.\s?Code|Cent\.\s?Code)\s*(?:tit(?:\.|le)|art(?:\.|icle)|ch(?:\.|s\.|apters?)|§{1,2})?\s*\d[\d.\-]{0,14}", re.I)),
    ("federal_statute_or_regulation", re.compile(
        rf"\b\d{{1,2}}\s+(?:U\.?\s?S\.?\s?C\.?(?:\s?[AS]\.)?|C\.?\s?F\.?\s?R\.?),?\s*(?:(?:{_SEC}|[Pp]arts?|[Pp]t\.|[Cc]h\.)\s*)?{_NUM}")),
    ("federal_statute_or_regulation", re.compile(
        r"\bPub(?:\.|lic)\s?L(?:\.|aw)\s*(?:No\.\s*)?\d{1,3}[-–—]\d{1,4}")),
    ("federal_constitution", re.compile(
        rf"\bU\.\s?S\.?\s?Const\.?,?\s*(?:art\.|amend\.|pmbl\.)\s*[IVX\d]{{0,6}}(?:,?\s*{_SEC}\s*\d{{1,2}})?", re.I)),
    ("federal_rule", re.compile(
        r"\b(?:Fed(?:\.|eral)\s?R(?:\.|ules?)\s?(?:of\s)?(?:Civ|Crim|App|Evid|Bankr)[a-z]{0,8}\.?\s?(?:P(?:\.|rocedure))?|F\.\s?R\.\s?(?:Civ|Crim|App|Bankr)\.\s?P\.|F\.\s?R\.\s?E(?:vid)?\.)"
        r"\s*\d{1,4}(?:\.\d)?(?:\([0-9A-Za-z]{1,5}\)){0,5}")),
    ("unreported_or_database", re.compile(
        r"\b(?:1[89]|20)\d\d\s+(?:WL\s+\d{4,9}|(?:[A-Z][A-Za-z.]{0,8}\s+){0,4}LEXIS\s+\d{1,7})")),
    ("other_reporter", re.compile(
        rf"\b(?:1[89]|20)\d\d\s+(?:{_STATES})(?:\s+(?:Super|Commw|App)\.?(?:\s+\([^)]{{1,8}}\))?)?\s+(?:\([^)]{{1,8}}\)\s*)?\d{{1,7}}(?:-U)?\b"
        rf"|\b(?:1[89]|20)\d\d-(?:Ohio|NMSC|NMCA|NCSC|NCCOA)-\d{{1,6}}\b")),
    # a state's code: "Minn. Stat. § 645.16", "Iowa Code § 147.164", "A.R.S. § 25-403"
    ("other_statute", re.compile(
        rf"(?:\b[A-Z][A-Za-z.&'’]{{0,14}}\s?){{1,6}}{_SEC}\s*{_NUM}")),
    ("other_reporter", re.compile(
        rf"\b\d{{1,4}}\s+(?P<rep>(?:(?:Ohio|Iowa|Utah|Idaho|Alaska|Maine|Texas|Hawai[‘’']i)\s+)?(?!&){_REP_WORD}(?:\s?{_REP_WORD}){{0,4}})\s+(?:\d{{1,5}}\b|_{{2,4}})")),
    ("restatement", re.compile(
        rf"\bRestatement\s+(?:\([A-Z][a-z]{{2,8}}\)\s+)?(?:of\s+)?[A-Z][A-Za-z ]{{2,40}}{_SEC}\s*{_NUM}")),
    ("section_reference", re.compile(rf"§{{1,2}}\s*{_NUM}")),
]
_LEAD = re.compile(r"^(?:See|Compare|Under|In|The|And|But|Of|Both|Cf\.|Accord|Citing|Quoting|Section|Also)\s+", re.I)
_CODE_WORD = re.compile(r"Code|Stat|Law|Rev|Ann|R\.\s?S|C\.|Act|Const|G\.\s?S|O\.\s?S|P\.\s?S|R\.\s?C|Comp|Gen")

HOW = {
    "nd_session_law": "lookup_authority",
    "nd_jury_instruction": "lookup_authority",
    "nd_constitution": "lookup_authority",
    "nd_rule": "lookup_authority",
    "nd_earlier_code": "lookup_authority",
    "nd_code": "lookup_authority",
    "nd_attorney_general_opinion": "lookup_ag_opinion",
    "nd_judicial_ethics_opinion": "lookup_jeac_opinion",
}


def unchecked_citations(text: str, handled: list[dict]) -> list[dict]:
    """Citation-shaped spans of ``text`` that overlap nothing in ``handled``
    (dicts with start/end), as ``[{start, end, kind, text}]`` in order."""
    covered = bytearray(len(text) + 1)
    for h in handled:
        for i in range(max(0, h["start"]), min(len(text), h["end"])):
            covered[i] = 1
    out: list[dict] = []
    for kind, pat in _SHAPES:
        for m in pat.finditer(text):
            start, end = m.start(), m.end()
            s = m.group(0)
            if any(covered[start:end]):
                continue
            this = kind
            if "rep" in m.groupdict() and _NOT_REPORTER.match(m.group("rep")):
                continue
            if kind == "nd_session_law" and not re.search(r"\d", s):
                continue
            if kind == "other_statute":
                while lead := _LEAD.match(s):
                    start += lead.end()
                    s = s[lead.end():]
                head = re.split(r"§|\b[Ss]ec", s, maxsplit=1)[0]
                if not _CODE_WORD.search(head) or ("." not in head and "Code" not in head):
                    continue            # prose before a bare "§": left for section_reference
            for i in range(start, end):
                covered[i] = 1
            out.append({"start": start, "end": end, "kind": this,
                        "text": re.sub(r"\s+", " ", s).strip(" ,.;")})
    out.sort(key=lambda c: c["start"])
    return out


def report(found: list[dict], limit: int = 40) -> dict[str, dict]:
    """``{kind: {count, citations, check_with?}}``, distinct texts in draft order."""
    by: dict[str, dict[str, None]] = {}
    for f in found:
        by.setdefault(f["kind"], {}).setdefault(f["text"], None)
    return {k: {"count": len(v), "citations": list(v)[:limit],
                **({"check_with": HOW[k]} if k in HOW else {})}
            for k, v in by.items()}

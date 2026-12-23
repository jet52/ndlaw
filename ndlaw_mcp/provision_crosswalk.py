"""Provision crosswalk: where a repealed provision's text went.

An act can repeal a section and carry its words to a new place in the same
breath. S.L. 2025, ch. 64 repealed N.D.C.C. § 1-01-21 ("good faith") in § 14
and set the definition down as subsection 9 of § 1-01-49 in § 1. Neither
section says so, and the opinions construing the old one cannot be reached
from the new one. This module records the link (``provision_crosswalk``) and
reads it back for the server.

The link is a POINTER, never a redirect:

  * the repealed section stays the correct citation for conduct before the
    repeal took effect; and
  * "same text" is a legal conclusion. The table stores what moved and what
    changed, word for word, and leaves "no substantive change" to the reader.

How a link is found (``basis`` ``same-act-text-match``): ``sl_affected`` shows
an act that both repeals X and amends or creates Y. Y's version on the act's
effective date is cut into units (the whole section, and each subsection one
and two levels down, with its sub-items); a unit the version before already
held is set aside. Each repealed section's last text is scored against every
unit that is left, by words in order.

Accepted without a reader (``status`` ``accepted``, ``reviewed`` 0) when the
unit is the section's best match AND the section is the unit's best match, the
runner-up trails by at least ``MARGIN`` on BOTH sides (no other unit nearly as
close to the section, no other repealed section nearly as close to the unit),
and either the similarity reaches ``SIMILARITY`` or the unit defines the term
the repealed section was about. One thing more keeps a link from being
accepted unread: the unit's own text BEFORE the act must trail the match by
``MARGIN`` too. A destination that already said nearly the same is a
sibling provision the act amended in place, and the likeness shows a shared
template, not a move (§ 15.1-36-07 against § 15.1-36-06, S.L. 2017, ch. 368:
two Bank of North Dakota school-loan programs opening with the same words).
Anything weaker that still clears ``QUEUE_FLOOR`` is stored ``queued`` and not
served. A reader's rulings live in ``data/provision-crosswalk/rulings.jsonl``,
keyed by citation, pincite and date, because the table is derived: the Stage 2
build drops and rebuilds it, and version ids do not survive a rebuild.

``relation`` is mechanical: ``relocated-verbatim`` (the same words in the same
order, quotation marks and case aside), ``relocated-reworded`` (anything
else), ``consolidated`` (two or more repealed sections accepted into one
unit), ``split`` (one repealed section accepted into two or more units).

Limits, stated so nobody infers coverage from silence:

  * ``sl_affected`` carries repeals from the 2005 session on; earlier repeals
    are not examined.
  * A repealed section with no text before the repeal in this file (never
    captured, or held out of Stage 2b) cannot be matched.
  * Only a move made by ONE act is found. A reviser's renumbering, or a
    repeal in one act and a re-enactment in another, is not.

    python -m ndlaw_mcp.provision_crosswalk                 # dry run: counts
    python -m ndlaw_mcp.provision_crosswalk --apply [--report PATH]
    python -m ndlaw_mcp.provision_crosswalk --act 2025:64   # one act, dry run
"""
from __future__ import annotations

import argparse
import difflib
import json
import re
import sqlite3
import sys
import time
from collections import Counter
from pathlib import Path

from . import corpus
from . import defined_terms as dt

SCHEMA = """
CREATE TABLE IF NOT EXISTS provision_crosswalk (
    id INTEGER PRIMARY KEY,
    corpus TEXT NOT NULL,                  -- 'ndcc' (the table is corpus-neutral; the generator is not)
    old_cite TEXT NOT NULL,                -- 'N.D.C.C. § 1-01-21'
    old_pincite TEXT NOT NULL DEFAULT '',  -- '' = the whole section
    new_cite TEXT NOT NULL,                -- 'N.D.C.C. § 1-01-49'
    new_pincite TEXT NOT NULL DEFAULT '',  -- '(9)'; '' = the whole section
    relation TEXT NOT NULL,                -- relocated-verbatim | relocated-reworded | consolidated | split
    effective_date TEXT,                   -- ISO: when the move took effect
    authority TEXT,                        -- 'S.L. 2025, ch. 64'
    repeal_section INTEGER,                -- the act section that repeals old_cite
    enact_section INTEGER,                 -- the act section that amends or creates new_cite
    basis TEXT NOT NULL,                   -- same-act-text-match | council-table | hand
    status TEXT NOT NULL,                  -- accepted | queued | rejected (only accepted rows are served)
    reviewed INTEGER NOT NULL DEFAULT 0,   -- 1: a reader ruled on it (rulings.jsonl)
    similarity REAL,                       -- 0..1, words in order
    margin REAL,                           -- similarity less the runner-up's
    term_match INTEGER NOT NULL DEFAULT 0, -- 1: the new unit defines the term the old section was about
    diff TEXT,                             -- JSON [{"was": ..., "now": ...}], the changed runs of words
    old_text TEXT,                         -- the repealed text compared
    new_text TEXT,                         -- the unit compared
    new_lead_in TEXT,                      -- the lead-in the unit sits under, when the old section had none
    note TEXT,
    UNIQUE (old_cite, old_pincite, new_cite, new_pincite, effective_date)
);
CREATE INDEX IF NOT EXISTS idx_xwalk_old ON provision_crosswalk(old_cite, status);
CREATE INDEX IF NOT EXISTS idx_xwalk_new ON provision_crosswalk(new_cite, status);
"""

PFX = "N.D.C.C. § "
SIMILARITY = 0.75          # accepted at this similarity (with the margin), or on a term match
# The runner-up must trail by this much. 0.30 until 2026-12-15: of the 77 links
# the rule accepted unread, a reader rejected two, both sibling programs written
# from one template and both with thin margins (§ 15-10-48.1 → 48.2 at 0.36;
# § 15.1-36-07 → 06 at 0.38). At 0.40 both are queued, with two links the
# reader accepted (0.31, 0.35); the next accepted whole-section link is at 0.50.
# A threshold fitted to 77 cases: a reader's ruling is still what makes a link
# `reviewed`, and no text test tells a re-enactment from a twin program written
# from the repealed section's words (the 48.1 / 48.2 pair is exactly that).
MARGIN = 0.40
QUEUE_FLOOR = 0.50         # weaker candidates down to here are queued for a reader
PREFILTER = 0.20           # shared-vocabulary floor before the ordered comparison is run
MAX_DEPTH = 2              # units: the section, and subsections this many levels down
RULINGS = Path(__file__).resolve().parent.parent / "data" / "provision-crosswalk" / "rulings.jsonl"

RELATIONS = ("relocated-verbatim", "relocated-reworded", "consolidated", "split")
_STUB = re.compile(r"^\W*(?:Repealed|Expired|Superseded|Omitted|Reserved|Transferred|Redesignated|"
                   r"Unconstitutional|Disapproved|Suspended|Executed|Obsolete)\b", re.I)
_WORD = re.compile(r"[a-z0-9]+(?:\.[0-9]+)*")
_TOKEN = re.compile(r"\w+(?:[-'’.]\w+)*|[^\w\s]")
_QUOTED = re.compile(dt._TERM)


def is_stub(text: str | None) -> bool:
    """A row that only says what became of the section ("Repealed by S.L. ...")."""
    t = (text or "").strip()
    return len(t) < 300 and (not t or _STUB.match(t) is not None)


def norm_words(text: str) -> list[str]:
    return _WORD.findall((text or "").lower())


def tokens(text: str) -> list[str]:
    """Words and punctuation marks, for a diff a reader can follow. Quotation
    marks are dropped: a definition moved into a list gains them, and nothing
    turns on it."""
    return [t for t in _TOKEN.findall(text or "") if t not in '"“”']


def similarity(a: list[str], b: list[str]) -> float:
    return difflib.SequenceMatcher(None, a, b, autojunk=False).ratio() if a and b else 0.0


def word_diff(old: str, new: str) -> list[dict]:
    """The runs of words that differ: ``[{"was": "shall consist in", "now": "means"}]``.
    An empty ``was`` is an insertion, an empty ``now`` a deletion. Case is
    compared as printed except in the first word, which a list capitalizes."""
    a, b = tokens(old), tokens(new)
    ka = [t.lower() if i == 0 else t for i, t in enumerate(a)]
    kb = [t.lower() if i == 0 else t for i, t in enumerate(b)]
    out = []
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, ka, kb, autojunk=False).get_opcodes():
        if op != "equal":
            out.append({"was": _join(a[i1:i2]), "now": _join(b[j1:j2])})
    return out


def _join(toks: list[str]) -> str:
    s = " ".join(toks)
    return re.sub(r"\s+([,.;:)\]])", r"\1", re.sub(r"([(\[])\s+", r"\1", s))


def units_of(text: str) -> tuple[str, list[tuple[str, str]]]:
    """(lead-in, [(pincite, text)]) for a section's text: the whole section as
    pincite '', then each subsection down to ``MAX_DEPTH`` with its sub-items.
    The lead-in is what stands before the first numbered item."""
    subs = dt.subsections_from_text(text or "")
    units = [("", text or "")]
    for i, (pin, depth, _label, body) in enumerate(subs):
        if depth > MAX_DEPTH:
            continue
        parts = [body]
        for pin2, _d, label2, body2 in subs[i + 1:]:
            if not pin2.startswith(pin):
                break
            parts.append(f"{label2} {body2}")
        units.append((pin, "\n".join(parts)))
    lead = []
    for line in (text or "").split("\n"):
        if dt._LABEL.match(line.strip()):
            break
        lead.append(line.strip())
    lead_in = " ".join(x for x in lead if x) if subs else ""
    return lead_in, units


def defined_terms_of(unit_text: str) -> set[str]:
    """The term(s) a unit defines, when it opens as a definition does."""
    m = dt._HEAD.match((unit_text or "").split("\n", 1)[0])
    if not m:
        return set()
    return {dt.term_key(t) for t in [m.group(1)] + _QUOTED.findall(m.group(2) or "")}


def subject_terms(heading: str | None, text: str) -> set[str]:
    """What a repealed definition section was about: its catchline before the
    dash ("Good faith - Definition"), the quoted terms in its first sentence,
    and its opening words."""
    out = set()
    head = re.split(r"\s+-\s+|\s+defined\b", heading or "", maxsplit=1, flags=re.I)[0]
    if head.strip():
        out.add(dt.term_key(head))
    first = re.split(r"(?<=[.;])\s", text or "", maxsplit=1)[0]
    out.update(dt.term_key(q) for q in _QUOTED.findall(first))
    return {t for t in out if t}


def _related(a: str, b: str) -> bool:
    """Two pincites of one section where one holds the other."""
    return a == b or not a or not b or a.startswith(b) or b.startswith(a)


def act_name(session: str, chapter: int) -> str:
    return f"S.L. {session[:4]}{' (sp.)' if 'ss' in session else ''}, ch. {chapter}"


# ---------------------------------------------------------------------------
# Building
# ---------------------------------------------------------------------------

class _Texts:
    """Versions of the N.D.C.C. file, by citation."""

    def __init__(self, conn):
        self.conn = conn
        self._v: dict[str, list] = {}

    def versions(self, cite: str) -> list:
        if cite not in self._v:
            self._v[cite] = self.conn.execute(
                "SELECT v.id, v.effective_start, v.effective_end, v.text_content, p.heading "
                "FROM provision_versions v JOIN provisions p ON p.id = v.provision_id "
                "WHERE p.citation = ? ORDER BY COALESCE(v.effective_start, '0000-01-01'), v.id",
                (cite,)).fetchall()
        return self._v[cite]

    def last_before(self, cite: str, date: str):
        """The last text a section had before `date` (stub rows passed over)."""
        for v in reversed(self.versions(cite)):
            if (v["effective_start"] or "0000-01-01") < date and not is_stub(v["text_content"]):
                return v
        return None

    def in_force(self, cite: str, date: str):
        for v in reversed(self.versions(cite)):
            if (v["effective_start"] or "0000-01-01") <= date and (v["effective_end"] or corpus.OPEN_ENDED) > date:
                return None if is_stub(v["text_content"]) else v
        return None


def _act_candidates(sl, tx: _Texts, act, tally: Counter) -> tuple[list[dict], list[str]]:
    """Candidate rows for one act, and the repealed sections with no candidate."""
    rows = sl.execute(
        "SELECT a.ndcc_section, a.action, COALESCE(a.effective_date, c.effective_date) AS eff "
        "FROM sl_affected a JOIN sl_chapters c ON c.id = a.chapter_id WHERE a.chapter_id = ?",
        (act["id"],)).fetchall()
    repeals = {r["ndcc_section"]: r["eff"] for r in rows if r["action"] == "repeal"}
    targets = {r["ndcc_section"]: (r["action"], r["eff"]) for r in rows if r["action"] in ("amend", "create")}
    if not repeals or not targets:
        return [], []
    secno = {}
    for r in sl.execute(
            "SELECT t.target, s.action, s.section_no FROM sl_sections s JOIN sl_section_targets t "
            "ON t.section_id = s.id WHERE s.chapter_id = ? AND t.unit = 'section'", (act["id"],)):
        secno.setdefault((r["target"], "repeal" if r["action"] == "repeal" else "enact"), r["section_no"])
    authority = act_name(act["session"], act["chapter"])

    # the units the act wrote: new or changed text of each amended / created section
    units: list[dict] = []
    earlier: dict[str, list[list[str]]] = {}     # an amended section's units as they stood before the act
    for cite, (action, eff) in targets.items():
        if not eff:
            tally["targets without an effective date"] += 1
            continue
        new = tx.in_force(cite, eff)
        if new is None:
            continue
        before = tx.last_before(cite, new["effective_start"] or eff) if action == "amend" else None
        earlier[cite] = [norm_words(t) for _p, t in units_of(before["text_content"])[1]] if before else []
        held = {" ".join(w) for w in earlier[cite]}
        lead_in, us = units_of(new["text_content"])
        for pin, text in us:
            words = norm_words(text)
            if len(words) < 3 or " ".join(words) in held:
                continue
            units.append({"cite": cite, "pin": pin, "text": text, "words": words, "set": set(words),
                          "terms": defined_terms_of(text), "lead_in": lead_in if pin else "", "eff": eff,
                          # an amended section with no earlier version here: nothing shows the unit is new
                          "unproved": action == "amend" and before is None})

    olds: list[dict] = []
    unmatched: list[str] = []
    for cite, eff in repeals.items():
        if not eff:
            tally["repeals without an effective date"] += 1
            unmatched.append(f"{cite} (no effective date)")
            continue
        old = tx.last_before(cite, eff)
        if old is None:
            tally["repeals with no text before the repeal"] += 1
            unmatched.append(f"{cite} (no text before the repeal in this file)")
            continue
        words = norm_words(old["text_content"])
        olds.append({"cite": cite, "eff": eff, "text": old["text_content"], "words": words, "set": set(words),
                     "subject": subject_terms(old["heading"], old["text_content"])})

    # score every repealed section against every unit the act wrote elsewhere
    score: dict[tuple[int, int], tuple[float, bool]] = {}
    for i, o in enumerate(olds):
        for j, u in enumerate(units):
            if u["cite"] == o["cite"]:
                continue
            tm = bool(o["subject"] & u["terms"])
            union = len(o["set"] | u["set"])
            if not tm and (not union or len(o["set"] & u["set"]) / union < PREFILTER):
                continue
            score[(i, j)] = (similarity(o["words"], u["words"]), tm)

    def best_for(side: int, k: int):
        """(index, similarity, term match, runner-up) of the best partner of
        old `k` (side 0) or unit `k` (side 1). A unit that holds or sits inside
        the best one is not its runner-up."""
        got = sorted(((s, tm, ij[1 - side]) for ij, (s, tm) in score.items() if ij[side] == k),
                     key=lambda x: (-x[0], not x[1]))
        if not got:
            return None
        s, tm, other = got[0]
        runner = 0.0
        for s2, _tm2, o2 in got[1:]:
            if side == 0 and units[o2]["cite"] == units[other]["cite"] \
                    and _related(units[o2]["pin"], units[other]["pin"]):
                continue
            runner = s2
            break
        return other, s, tm, runner

    out = []
    for i, o in enumerate(olds):
        b = best_for(0, i)
        if b is None or (b[1] < QUEUE_FLOOR and not b[2]):
            tally["repeals with no candidate"] += 1
            unmatched.append(o["cite"])
            continue
        j, sim, tm, runner = b
        u = units[j]
        back = best_for(1, j)
        mutual = back is not None and back[0] == i
        margin = sim - runner
        # the same test from the unit's side: a second repealed section nearly as
        # close means parallel provisions (a city's levy and a park district's,
        # S.L. 2015, ch. 439), and the text match cannot say which one moved
        rival = back[3] if mutual else 0.0
        contested = mutual and sim - rival < MARGIN
        # and from the destination's own past: a unit that read nearly the same
        # before the act did not get its words from the repealed section
        stood = max((similarity(u["words"], w) for w in earlier.get(u["cite"], ())
                     if len(u["set"] & set(w)) / len(u["set"] | set(w)) >= PREFILTER), default=0.0)
        standing = sim - stood < MARGIN
        auto = (mutual and margin >= MARGIN and not contested and not standing
                and (sim >= SIMILARITY or tm) and not u["unproved"])
        note = None
        if not auto:
            why = []
            if not mutual:
                why.append(f"the unit is better matched by {olds[back[0]]['cite']}")
            if margin < MARGIN:
                why.append(f"runner-up within {MARGIN:.2f} (margin {margin:.2f})")
            if contested:
                why.append(f"another repealed section matches the unit nearly as well ({rival:.2f})")
            if standing:
                why.append(f"the destination's own text before the act matches nearly as well ({stood:.2f}), "
                           "so the likeness may be a shared template and not a move")
            if sim < SIMILARITY and not tm:
                why.append(f"similarity {sim:.2f} below {SIMILARITY:.2f} and no term match")
            if u["unproved"]:
                why.append("the amended section has no earlier version here, so nothing shows the unit is new")
            note = "queued: " + "; ".join(why)
        same = [w for w in o["words"]] == [w for w in u["words"]]
        out.append({
            "corpus": "ndcc", "old_cite": o["cite"], "old_pincite": "", "new_cite": u["cite"],
            "new_pincite": u["pin"], "relation": "relocated-verbatim" if same else "relocated-reworded",
            "effective_date": o["eff"], "authority": authority,
            "repeal_section": secno.get((o["cite"], "repeal")), "enact_section": secno.get((u["cite"], "enact")),
            "basis": "same-act-text-match", "status": "accepted" if auto else "queued", "reviewed": 0,
            "similarity": round(sim, 3), "margin": round(margin, 3), "term_match": int(tm),
            "diff": json.dumps(word_diff(o["text"], u["text"]), ensure_ascii=False),
            "old_text": o["text"], "new_text": u["text"],
            "new_lead_in": u["lead_in"] if u["lead_in"] and " ".join(norm_words(u["lead_in"]))
            not in " ".join(o["words"]) else None,
            "note": note,
        })
    return out, unmatched


def load_rulings(path: Path | None = None) -> list[dict]:
    """A reader's rulings: one JSON object a line; blank lines and ``#`` lines skipped.

    ``{"old": "N.D.C.C. § 1-01-40", "new": "N.D.C.C. § 1-01-49", "new_pincite": "(2)",
       "effective_date": "2025-08-01", "decision": "accept", "by": "JT", "date": "2026-12-14",
       "note": "..."}``; ``old_pincite`` / ``authority`` / ``relation`` optional."""
    path = path or RULINGS
    if not path.exists():
        return []
    out = []
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        r = json.loads(line)
        missing = [k for k in ("old", "new", "effective_date", "decision") if not r.get(k)]
        if missing or r["decision"] not in ("accept", "reject"):
            raise ValueError(f"{path}:{n}: a ruling needs old, new, effective_date and decision accept|reject")
        out.append(r)
    return out


def _apply_rulings(rows: list[dict], rulings: list[dict], tx: _Texts, tally: Counter) -> None:
    by_key = {(r["old_cite"], r["old_pincite"], r["new_cite"], r["new_pincite"], r["effective_date"]): r
              for r in rows}
    for g in rulings:
        key = (g["old"], g.get("old_pincite", ""), g["new"], g.get("new_pincite", ""), g["effective_date"])
        stamp = f"ruled {g['decision']} by {g.get('by', '?')} {g.get('date', '')}".strip()
        row = by_key.get(key)
        if row is None and g["decision"] == "accept":
            # a link no text match proposed: made by hand, scored for the record
            old = tx.last_before(g["old"], g["effective_date"])
            new = tx.in_force(g["new"], g["effective_date"])
            unit = next((t for p, t in units_of(new["text_content"])[1] if p == key[3]), None) if new else None
            row = {"corpus": "ndcc", "old_cite": key[0], "old_pincite": key[1], "new_cite": key[2],
                   "new_pincite": key[3], "relation": "relocated-reworded", "effective_date": key[4],
                   "authority": g.get("authority"), "repeal_section": None, "enact_section": None,
                   "basis": "hand", "similarity": None, "margin": None, "term_match": 0, "diff": None,
                   "old_text": old["text_content"] if old else None, "new_text": unit, "new_lead_in": None,
                   "note": None}
            if old and unit:
                row["similarity"] = round(similarity(norm_words(row["old_text"]), norm_words(unit)), 3)
                row["diff"] = json.dumps(word_diff(row["old_text"], unit), ensure_ascii=False)
                if norm_words(row["old_text"]) == norm_words(unit):
                    row["relation"] = "relocated-verbatim"
            rows.append(row)
            by_key[key] = row
            tally["links made by hand"] += 1
        if row is None:
            tally["rulings that match no candidate"] += 1
            continue
        row["status"] = "accepted" if g["decision"] == "accept" else "rejected"
        row["reviewed"] = 1
        if g.get("relation") in RELATIONS:
            row["relation"] = g["relation"]
        if g.get("authority"):
            row["authority"] = g["authority"]
        row["note"] = "; ".join(x for x in (stamp, g.get("note")) if x)
        tally[f"rulings applied: {g['decision']}"] += 1


def _cardinality(rows: list[dict]) -> None:
    """consolidated / split, from the accepted rows alone."""
    acc = [r for r in rows if r["status"] == "accepted"]
    into = Counter((r["new_cite"], r["new_pincite"], r["effective_date"]) for r in acc)
    out_of = Counter((r["old_cite"], r["old_pincite"], r["effective_date"]) for r in acc)
    for r in acc:
        if into[(r["new_cite"], r["new_pincite"], r["effective_date"])] > 1:
            r["relation"] = "consolidated"
        elif out_of[(r["old_cite"], r["old_pincite"], r["effective_date"])] > 1:
            r["relation"] = "split"


def build(conn: sqlite3.Connection, sl_path: Path | str | None = None, *, apply: bool = False,
          act: str | None = None, rulings_path: Path | None = None,
          report: Path | None = None) -> dict:
    """Generate the crosswalk for the N.D.C.C. file open on `conn`.

    `act` ('2025:64') limits the run to one act, for a look; a limited run is
    never written, since the table is rebuilt whole."""
    from . import sl_corpus
    sl_path = Path(sl_path) if sl_path else sl_corpus.resolve_sl_db_path()
    sl = sqlite3.connect(f"file:{sl_path}?mode=ro", uri=True)
    sl.row_factory = sqlite3.Row
    conn.row_factory = sqlite3.Row
    t0 = time.time()
    tally: Counter = Counter()
    try:
        sql = ("SELECT c.id, c.session, c.chapter, c.citation, c.bill FROM sl_chapters c WHERE c.id IN "
               "(SELECT chapter_id FROM sl_affected WHERE action = 'repeal') AND c.id IN "
               "(SELECT chapter_id FROM sl_affected WHERE action IN ('amend', 'create'))")
        args: list = []
        if act:
            session, chapter = act.split(":")
            sql += " AND c.session = ? AND c.chapter = ?"
            args = [session, int(chapter)]
        acts = sl.execute(sql + " ORDER BY c.id", args).fetchall()
        tx = _Texts(conn)
        rows: list[dict] = []
        unmatched: dict[str, list[str]] = {}
        for a in acts:
            tally["acts that repeal and amend or create"] += 1
            got, miss = _act_candidates(sl, tx, a, tally)
            rows += got
            if miss:
                unmatched[f"{act_name(a['session'], a['chapter'])} ({a['bill']})"] = miss
    finally:
        sl.close()
    # one row a key: an act can reach a pair twice only through a data quirk
    seen: dict[tuple, dict] = {}
    for r in rows:
        k = (r["old_cite"], r["old_pincite"], r["new_cite"], r["new_pincite"], r["effective_date"])
        if k not in seen or (r["similarity"] or 0) > (seen[k]["similarity"] or 0):
            seen[k] = r
    rows = list(seen.values())
    _apply_rulings(rows, [] if act else load_rulings(rulings_path), tx, tally)
    _cardinality(rows)
    for r in rows:
        tally[f"status: {r['status']}"] += 1
        if r["status"] == "accepted":
            tally[f"relation: {r['relation']}"] += 1
            tally["accepted, reviewed" if r["reviewed"] else "accepted, not reviewed"] += 1
    tally["repealed sections with no link"] = sum(len(v) for v in unmatched.values())

    if apply:
        if act:
            raise ValueError("a one-act run is a look, not a build: the table is rebuilt whole")
        conn.executescript("DROP TABLE IF EXISTS provision_crosswalk;")
        conn.executescript(SCHEMA)
        cols = ("corpus old_cite old_pincite new_cite new_pincite relation effective_date authority "
                "repeal_section enact_section basis status reviewed similarity margin term_match diff "
                "old_text new_text new_lead_in note").split()
        conn.executemany(
            f"INSERT INTO provision_crosswalk ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
            [tuple(r[c] for c in cols) for r in rows])
    stats = dict(sorted(tally.items()))
    stats["rows"] = len(rows)
    stats["seconds"] = round(time.time() - t0, 1)
    stats["applied"] = apply
    if apply:
        conn.execute("INSERT INTO provenance (operation, command, rows_affected, notes) VALUES (?,?,?,?)",
                     ("provision_crosswalk", " ".join(sys.argv), len(rows), json.dumps(stats)))
        conn.commit()
    if report:
        _write_report(Path(report), rows, unmatched, stats)
    stats["_rows"] = rows
    stats["_unmatched"] = unmatched
    return stats


def _write_report(path: Path, rows: list[dict], unmatched: dict, stats: dict) -> None:
    def cite(r, side):
        return r[f"{side}_cite"].replace("N.D.C.C. ", "") + r[f"{side}_pincite"]

    lines = ["# Provision crosswalk — build report", "",
             f"`{' '.join(sys.argv)}`", "", "## Counts", "", "| key | n |", "|---|---|"]
    lines += [f"| {k} | {v} |" for k, v in stats.items()]
    for status, title in (("queued", "Queued for a reader (not served)"),
                          ("accepted", "Accepted"), ("rejected", "Rejected by ruling")):
        sel = sorted((r for r in rows if r["status"] == status),
                     key=lambda r: (r["effective_date"] or "", r["authority"] or "", r["old_cite"]))
        lines += ["", f"## {title}: {len(sel)}", ""]
        if not sel:
            continue
        lines += ["| old | new | relation | sim | margin | term | reviewed | authority | effective | note |",
                  "|---|---|---|---|---|---|---|---|---|---|"]
        lines += [f"| {cite(r, 'old')} | {cite(r, 'new')} | {r['relation']} | {r['similarity']} | {r['margin']} "
                  f"| {'yes' if r['term_match'] else ''} | {'yes' if r['reviewed'] else ''} | {r['authority']} "
                  f"| {r['effective_date']} | {r['note'] or ''} |" for r in sel]
    lines += ["", f"## Repealed with no link: {sum(len(v) for v in unmatched.values())}", "",
              "Sections an act repealed while it amended or created others, where nothing the act wrote "
              "matched. Most were simply repealed; a move the match missed would be here too.", ""]
    for a, secs in sorted(unmatched.items()):
        lines.append(f"- **{a}:** " + ", ".join(s.replace("N.D.C.C. ", "") for s in secs))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------

NOT_A_REDIRECT = ("A pointer, not a redirect. The repealed provision remains the correct citation for "
                  "conduct before the effective date. Whether the move changed the law is a legal "
                  "conclusion this service does not draw: read `wording_changes` and `context_note`.")


def has_table(conn, alias: str = "") -> bool:
    q = f"{alias}." if alias and alias != "main" else ""
    try:
        return conn.execute(
            f"SELECT 1 FROM {q}sqlite_master WHERE type='table' AND name='provision_crosswalk'"
        ).fetchone() is not None
    except sqlite3.Error:
        return False


def _fetch(conn, alias: str, side: str, cite: str) -> list:
    if not has_table(conn, alias):
        return []
    q = f"{alias}." if alias and alias != "main" else ""
    return conn.execute(
        f"SELECT * FROM {q}provision_crosswalk WHERE {side}_cite = ? AND status = 'accepted' "
        f"ORDER BY effective_date, id", (cite,)).fetchall()


def successors(conn, alias: str, cite: str) -> list:
    """Accepted rows that carry `cite`'s text somewhere else."""
    return _fetch(conn, alias, "old", cite)


def predecessors(conn, alias: str, cite: str, pincite: str | None = None) -> list:
    """Accepted rows that brought text INTO `cite`; with `pincite`, into that
    subsection, one above it, or one below it."""
    rows = _fetch(conn, alias, "new", cite)
    if pincite:
        rows = [r for r in rows if _related(r["new_pincite"], pincite)]
    return sorted(rows, key=lambda r: (dt.natkey(re.sub(r"[()]+", "-", r["new_pincite"]).strip("-") or "0"),
                                       r["old_cite"]))


def context_note(row) -> str | None:
    if not row["new_lead_in"]:
        return None
    return (f"At {row['new_cite']}{row['new_pincite']} the text sits under a lead-in the repealed "
            f"section did not have: \"{row['new_lead_in']}\"")


def block(row, direction: str, *, with_changes: bool = True) -> dict:
    """One link as the tools return it. `direction` 'successor': where the
    text went; 'predecessor': where it came from."""
    old = row["old_cite"] + row["old_pincite"]
    new = row["new_cite"] + row["new_pincite"]
    e: dict = {}
    if direction == "successor":
        e["citation"] = new
    else:
        e["subsection"] = row["new_pincite"] or None
        e["formerly"] = old
    e.update({"relation": row["relation"], "effective_date": row["effective_date"],
              "authority": row["authority"]})
    if row["repeal_section"] or row["enact_section"]:
        e["act_sections"] = {"repeals": row["repeal_section"], "enacts": row["enact_section"]}
    e["basis"] = row["basis"]
    e["reviewed"] = bool(row["reviewed"])
    if not row["reviewed"]:
        e["reviewed_note"] = "This link was made by matching text; no one has reviewed it."
    if row["similarity"] is not None:
        e["similarity"] = row["similarity"]
    if with_changes:
        changes = json.loads(row["diff"]) if row["diff"] else []
        e["wording_changes"] = changes
        if not changes and row["diff"] is not None:
            e["wording_note"] = "the words are the same, quotation marks and capitalization aside"
    # the lead-in matters to someone standing at the OLD section; a reader of
    # the new one has it on the page
    note = context_note(row) if direction == "successor" else None
    if note:
        e["context_note"] = note
    return e


def summary(row) -> str:
    """One sentence for a flag or a banner."""
    verb = {"relocated-verbatim": "carried word for word to", "relocated-reworded": "carried, reworded, to",
            "consolidated": "consolidated into", "split": "divided, part of it going to"}[row["relation"]]
    return (f"{row['old_cite']}{row['old_pincite']} was {verb} {row['new_cite']}{row['new_pincite']} "
            f"by {row['authority']}, effective {row['effective_date']}"
            + ("" if row["reviewed"] else " (matched by text; not yet reviewed)") + ".")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--apply", action="store_true", help="write the table (default: dry-run counts)")
    ap.add_argument("--act", help="one act, SESSION:CHAPTER (e.g. 2025:64); dry run only")
    ap.add_argument("--db", help="the N.D.C.C. file (default: the served one, statutes.stage2.db)")
    ap.add_argument("--report", help="write a markdown report here")
    ap.add_argument("--show", action="store_true", help="print each row")
    args = ap.parse_args()
    path = Path(args.db) if args.db else corpus.resolve_corpus_db_path("ndcc", serve=True)
    conn = sqlite3.connect(str(path) if args.apply else f"file:{path}?mode=ro", uri=not args.apply)
    try:
        stats = build(conn, apply=args.apply, act=args.act, report=Path(args.report) if args.report else None)
        rows, unmatched = stats.pop("_rows"), stats.pop("_unmatched")
        print(f"file: {path}")
        for k, v in stats.items():
            print(f"{k}: {v}")
        if args.show or args.act:
            for r in sorted(rows, key=lambda r: r["old_cite"]):
                print(f"  {r['status']:8s} {r['old_cite']} -> {r['new_cite']}{r['new_pincite']} "
                      f"{r['relation']} sim {r['similarity']} margin {r['margin']} term {r['term_match']}"
                      + (f" | {r['note']}" if r["note"] else ""))
            for a, secs in unmatched.items():
                print(f"  no link, {a}: {', '.join(secs)}")
    finally:
        conn.close()


if __name__ == "__main__":
    main()

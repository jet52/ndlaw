# Changelog

Public releases of the North Dakota primary-law databases and the minimal MCP
server that serves them. Each release ships the validated database assets on the
[Releases](https://github.com/jet52/ndlaw/releases) page; the code in this
repository is the serve-only runtime and its deployment/auto-update tooling.

Per-release database corrections are summarized in the corresponding GitHub
Release notes. This repository does not carry the development-correction history.

## v4.7.0 — 2026-12-31

**The opinions, in total.** The corpus holds 20,191 opinions (20,189 in v4.6.0), with
128,043 citation links between them. Three opinions were added, two entries for one
opinion (*White v. Lauder*, 10 N.D. 400) became one, and the text of 8,821 changed in some way.

**Century Code text back to the act that wrote it.** For 1,468 sections, 974 of
them in force today in the same words, the text now carries the date and citation of the act of
1961–1995 that set it out, where before it was dated only from January 1, 1997. A
lookup of N.D.C.C. § 39-05-33 for 1980 now answers with the text of S.L. 1975,
ch. 106. A section qualifies only if the act, as printed in the session laws, has
the same words as the compiled Code. The acts were read by machine from scanned
volumes, which do not include the special sessions of 1981, 1991 and 1994, so a
later act can be missed; each answer says so. `check_draft` will not verify a
quotation on this basis for a date before the Code text was first captured.
Most sections are still held only from 1997, and a search for an earlier date
says that it covers few.

**Century Code and Administrative Code repairs.** In 174 Century Code sections, versions that
printed two dated texts together, or began on the wrong date, were corrected. Among
them are the main sales and use tax sections, whose 2005 rewrite is now dated October 1,
2005, with the text before it served for earlier dates. For
July 2009, § 53-06.1-12 says that the text is not held, and so do the two "tax imposed"
sections, §§ 57-39.2-02.1 and 57-40.2-02.1, for July 2001 through June 2002. For some
dates §§ 15.1-27-35.3, 53-06.2-11 and 57-40.6-02 are given from the acts themselves, and say so. About 270
lines missing from Administrative Code tables and charts were restored, among them listed
wastes and air-quality limits, and about 610 section headings that had been cut short were
completed. Subscripts lost from about 350 lines are back, written on the line ("PM2.5").
The lottery prize limits in N.D.A.C. § 10-16-13-04 now give the text in force since
September 1, 2026.

**Administrative Code through January 1, 2027.** The January 2027 supplement is in: 86 sections
amended, 20 new and 4 repealed. The new sections include rules for onsite wastewater treatment
systems (N.D.A.C. ch. 33.1-21-01). A lookup for an earlier date gives the earlier text.

**Phrase search across page breaks and footnotes.** A search of the court, Attorney General
or judicial ethics opinions for an exact phrase now finds it where a page break, paragraph
number or footnote call falls inside it. Before, the
number in the marker counted as a word, and nearly every such phrase was missed.
Search excerpts no longer show those markers; the opinions themselves still do.

**Opinions.** Votes were added to 1,427 opinions before 1997 that had none, more than 550 of them from the
signatures on the Court's original typescripts; 28 opinions of those years still have none. Votes before 1997 were also re-read: about 600 records corrected, about 180 of them from the same typescripts, and 348
opinions whose lead has no plain majority now say whether it is a plurality. The
disposition is filled in for 251 opinions, most of them attorney-discipline
cases. About 1,550 wrong words and scanning errors were corrected in 576
opinions, and 41 filing dates of 1891–1918 were corrected from the Clerk's files.
In 1,364 opinions of 1997–2019, about 6,000 stray, misread or missing punctuation
marks were corrected against the court's own copies, and in 320 of those years'
opinions about 400 wrong words, names, section numbers and citations. In 44 more
repairs, passages that had been lost, stored twice or stored out of order were set
right. In 520 opinions, nearly all of 1890–1901, about 5,000 more scanning errors
were corrected to the N.D. Reports, and the printer's own misprints are noted; about 300
more were corrected in 248 other opinions before 1997. That
work goes on: other misreadings remain in the opinions of those years.

**Italics.** In 464 opinions of 1997–2019, a missing or stray mark had reversed the italics
for part of a paragraph. They now follow the court's own copy.

**A second round on the opinions.** About 10,600 more corrections were made in 4,247
opinions. Most restore punctuation, italics and misread words, chiefly in the
opinions of 1890–1909 and of 1997 and later. In 887 opinions of the 1940s through the
1970s, single and double quotation marks again show which words are a quotation within
a quotation. The author, votes or panel was corrected in 25 opinions. Nearly every
correction follows a printed or official source, but only samples were checked a second time.

- *Clark v. Wild Rose Special School District No. 90*, 47 N.D. 297 (1921), now remands
  "for further proceedings not inconsistent with this opinion," as the N.D. Reports and
  the Court's own judgment have it. The North Western Reporter instead has "with directions to
  enter judgment for the plaintiff," and so did this database.
- Two reporter citations were attached to the wrong case. 742 N.W.2d 839 is *State v.
  Skarsgard*, 2007 ND 174, and 756 N.W.2d 548 is *State v. Torkelsen*, 2008 ND 137.
- Three short opinions, each hidden behind a companion case on the same page, were added:
  *Northern Pacific Railroad v. Barnes*, 2 N.D. 395 (1892); *Cass County v. Certain Lands
  of Roberts*, 7 N.D. 600 (1898); and *Hawkins v. Sinclair*, 24 N.D. 325 (Nov. 20, 1912).
- Every opinion was compared with the scanned reporters for text the database lacked, and about
  14,900 words were restored in 60 opinions. *Youmans v. Hanna*, 35 N.D. 479, now includes its second
  decision, 161 N.W. 797 (March 15, 1917). *McCann v. Mortgage, Bank & Investment Co.*, 3 N.D. 172, and *Beyer
  v. North American Coal & Mining Co.*, 37 N.D. 319, are complete again, nine opinions have back
  footnotes that had been lost, and 27 have back lines skipped in copying. Omissions of a few words
  may remain.
- North Western Reporter citations were added to 32 opinions of 2017–2019.
- Five tables in 2013 ND 86 that had only been described are now given in full.
- About 95 tables, whose cells had been stored one to a line, are tables again, and quotations
  printed side by side, as in *State v. Hilling*, 219 N.W.2d 164, can be read in order. Footnotes
  that had lost their number or place were repaired in 19 opinions.
- Justice VandeWalle's name is one word everywhere, as the Court spells it. A search for
  it now finds about 2,460 more opinions.

**Attorney General opinions.** Two opinions are new, 2026-SO-41 and 2026-SO-42 (6,782 held). Thirty-five opinions were corrected against their
page images, among them ten of 2025 and a letter of February 8, 1982, whose
holding had been garbled. A search for an opinion number now finds it whether
the letter O was printed as a letter or, as the Attorney General sometimes did, as
a zero.

**Rehearing dates and docket numbers.** The date of the ruling on rehearing was
added to 1,371 opinions, most of them denials before 1946, from the N.D. Reports,
West's captions and the Clerk's files; 3,069 opinions now carry one. Where the
order in the Clerk's file clearly bears another date than the printed one, the
Clerk's date is generally used. Some dates rest on one printed source and may be off by a few days.
Docket numbers from the Clerk's files were added to 3,191 opinions of
1890–1925, and one wrong number was corrected (*Minnesota Mutual Life Insurance
v. Tagus State Bank*, 34 N.D. 566).

**Four opinions as the Court corrected them.** 2019 ND 183, 2020 ND 201, 2021 ND
183 and 2021 ND 210 now carry corrections the Clerk recorded after filing. The
first two were also reset in full from the Court's own copies.

**The Court's final pages, 1959–1996.** The Court sometimes replaced pages of an opinion after
filing it, and the bound North Western Reporter sometimes printed the page withdrawn. *Johnson v.
Estate of Zent*, 459 N.W.2d 795 (1990), *Nelson v. Trinity Medical Center*, 419 N.W.2d 886 (1988),
and *Hunt Oil Co. v. Kerbaugh*, 283 N.W.2d 131 (1979), now follow the Court's substituted pages,
and a note on each gives the withdrawn wording. *First Trust Co. v. Conway*, 423 N.W.2d 795 (1988), now says, as the Court's corrected page does, that
"future disciplinary proceedings" are beyond the scope of the probate; the bound volume lacks "future."
In all, 65 opinions were corrected from the Court's typed
originals or its web pages. For 174 opinions of 1959–1996, those four among them, the record now shows the
date the Court or its Clerk changed the opinion. Some others of these years were corrected after filing and do not say so yet.

**Bench lines and two opinions.** In 121 opinions before 1997, the line naming a
judge who sat in another's place now reads as the court printed it, without the
given names and titles West added. *Werth v. Willer*, 64 N.D. 119, and *Al G.
Barnes Amusement Co. v. District Court*, 66 N.D. 727, now follow the N.D. Reports
at four places where the stored text departed from it.

**Searches that joined several "near" conditions.** About 2 percent of Boolean
searches joining two or more proximity conditions with OR failed inside SQLite and were
answered with a stricter, literal search, which often found nothing. They are
now answered as written. The same repair covers the other searches that return
excerpts.

## v4.6.0 — 2026-12-23

**Opinions through 2026 ND 239.** Twelve opinions filed December 23, 2026
(2026 ND 228–239) bring the corpus to 20,189, with 128,001 citation links
between them. Two opinions carry the Court's later corrections: 2025 ND 116 is
now the text as corrected through August 28, 2025, in which most paragraph
numbers are one lower than in the first version, and 2026 ND 166 has the pages
corrected December 17, 2026.

**Changed defaults: shorter answers.** `search_opinions` and
`get_authority_history` now return a compact form unless asked otherwise. A
search hit has the name, date, author, citations, disposition and a short
snippet; a provision's history lists its 25 latest amendments and omits
excerpts of its versions. Pass `compact=False` for the earlier form.
`get_notes_of_decisions` is full by default and takes `compact=True`. An answer
from any of the three that passes 45,000 bytes is cut and says so.

**More of what an opinion cites.** The list of authorities each opinion cites
(its `/cited` page) now includes about 7,800 more citations to cases from other
states, chiefly in the *Minnesota*, *Montana* and *Wisconsin Reports* and the
reporters of the intermediate appellate courts, and to unreported cases by
Westlaw or Lexis number. A parallel citation to one of those reporters now sits
in one entry with the rest of its citation. Also new are 441 citations to
federal Public Laws and the Statutes at Large, listed under Statutes, and 29 to
the *Federal Register*. Attorney General opinions gain 362 citations and
Judicial Ethics Advisory Committee opinions 13. This change neither adds nor
removes a link between North Dakota opinions.

**Answers that looked clean and were not.** Several checks could miss a problem
and say nothing. The citator now reads every place an opinion cites a case, under
any of its parallel citations, and catches overrulings it used to miss; edges it
cannot read are reported as not read. `check_draft` no longer matches a quotation
in the middle of a word or excuses a dropped "not" as a scanning error; it reads
every section in a series, en dashes, and Court of Appeals citations; it flags a
paragraph number past the end of the opinion and text not yet in force; and it
names a repealed chapter as repealed instead of calling it a typo. Dates are
validated: an unreadable date is an error, not a silent answer for the wrong
day. A reporter page shared by two opinions now lists both.

**The same citation gets the same answer.** The lookup, the draft check, corpus
reports and the web's citation box read citations separately and could disagree;
they now share one reading. `check_draft` accepts Code of Judicial Conduct rules
(it called Rule 2.11 a typo) and checks a quotation against that rule's own text.
The web finds `N.D. Cent. Code`, `section 1-02-05, N.D.C.C.` and pattern jury
instructions. Reports can name a chapter. `lookup_authority`, given a case or an
Attorney General or ethics opinion, names the tool that has it.

**What the draft check did not check.** `check_draft` now lists every citation
it saw and did not verify, by kind: federal cases, statutes and rules, other
states' authority, and North Dakota forms it does not test (session laws, jury
instructions, Attorney General and ethics opinions, earlier codes), these with
the tool that will answer for them. The list is under
`unchecked.citations_seen_not_checked`, with a count in the summary. Before
this, a draft resting on a United States Supreme Court case came back without a
word about it.

**Reading by paragraph.** `get_pinpoint` takes a range of up to 20 paragraphs
("16-18") and gives each with its text. `get_opinion_text` takes a range of
paragraphs, or of star pages in an older opinion, up to 50,000 characters. `get_pinpoint`,
`verify_quotation` and `verify_citation` name the writing a paragraph belongs to,
so that a dissent is not quoted as the Court.

**Terms and connectors.** `search_boolean` now binds connectors in Westlaw's
order, tightest first: `|`, `/N`, `/s`, `/p`, `&`, `%`. A query such as
`"28-20-13" | "47-18-01" /p homestead` finds either section near the word, where
before the first stood alone. Alternatives in parentheses beside a proximity
connector work. A query the engine cannot run is tried again as plain words, and
the answer says so.

**Who wrote it, and who joined.** The author field of 721 opinions before 1997
named the wrong judge, or named one for a per curiam opinion; most errors came
from an early import. Each now follows the heading of the opinion. About 450
lists of the judges who sat are cleaned of stray words and of justices who took
no part, and about 200 voting records are corrected. A search by author or judge
in those years will return different results. Four opinions whose lead drew less
than a majority, in whole or in part, are now marked: 42 N.D. 68, 43 N.D. 135,
45 N.D. 503, and 507 N.W.2d 527. The voting records before 1997 are not finished.

**From the Clerk's files.** The Clerk of the Supreme Court's scanned case files
supplied docket numbers for 1,059 opinions of 1918–1926, and corrected the filing
date of 70 opinions of 1891–1926 for which the *North Dakota Reports* print
another date. The Clerk's filing stamp governs unless the judgment in the file
contradicts it. The numbers this project assigns to opinions before 1997 have not
been changed to match, so a few carry the wrong year for now. Five opinions of
1921–1924 are repaired: three regain paragraphs of the syllabus, and 50 N.D. 25
and 48 N.D. 894, stored from a poor scan, are corrected to the print.

**Attorney General and ethics opinions.** Ten Attorney General opinions are new,
2026-SO-31 to 2026-SO-40 (6,780 held). The 26 Judicial Ethics Advisory Committee
opinions, which had shown one printed line to a paragraph, now read as
paragraphs, with block quotations and footnotes set apart.

**Reports on more kinds of citation.** `report_corpus_issue` now recognizes
pattern jury instructions, Attorney General and ethics opinions, and session
laws.

**Captions and dates.** Forty captions from 2000 to 2019 return to their better
form (*Interest of K.M.G.*, not "In re KMG"). Two opinions stored under
January 1 have their true filing dates: 2022 ND 69 (April 1, 2022) and
2025 ND 145 (August 28, 2025).

**For those who run their own server.** The update scripts now run from a
root-owned directory; run `deploy/install-root-scripts.sh` once and see
`deploy/SETUP.md` § 8. A failed update puts back both code and databases.

## v4.5.0 — 2026-12-18

**Opinions through 2026 ND 227.** No opinion was filed in the week since
v4.4.0. With the four 1902 opinions described below, the corpus holds 20,177
opinions (20,173 in v4.4.0), with 127,826 citation links between them.

**North Dakota Pattern Jury Instructions.** A new corpus, `ndji.db`: the
Pattern Jury Instruction Commission's civil (C-) and criminal (K-)
instructions, 2026 edition, 748 instructions and the six introductory pages.
`lookup_authority` takes the citation in its usual forms (`NDJI-Civil C-2.05`,
`N.D.J.I. K-18.01`, `N.D.J.I. Civ. No. 17.05`) and returns the instruction, the
Commission's notes on use, the authorities the notes cite (linked where this
server holds them), related instructions, and the opinions that cite it by
number, with a flag on any opinion decided before the instruction's last
revision, since that opinion applied an earlier text. The ten charge and
verdict forms printed as images are given as text. `search_authority` searches
the instructions when asked with `corpus_name='ndji'`, and each instruction has
a page at `/ndji/<number>`. As the Commission's charter requires, the
instructions are published only for the benefit of the bench and bar, and
publication implies neither approval nor authoritative construction by the
Supreme Court. Only the 2026 edition is held; a number used before the C-/K-
scheme (opinions through the late 1990s) is reported as not mapped.

**Where a repealed Century Code section went.** When the Legislative Assembly
repeals a section and re-enacts its words elsewhere, `lookup_authority` now
names the successor (`successor`, or `later_relocated_to` for a section looked
up as of an earlier date) and, from the other side, the predecessor and the
opinions that construed it (`predecessor`, `opinions_construing_predecessors`).
`find_opinions_construing` and `get_notes_of_decisions` add the predecessor's
opinions, labeled as such; `check_draft` suggests the successor when a draft
cites a repealed section; and a section's page shows a relocation note with a
redline and a "Formerly" list. A link is a pointer, never a redirect: the
repealed text is still what is served for its own dates. This release carries
112 links from acts of 2005 through 2025, each read and accepted, among them the
fourteen title 1 definitions that S.L. 2025, ch. 64 gathered into § 1-01-49.
Repeals before the 2005 session are not examined, and a move spread across two
acts is not found.

**Defined terms: section pages, hyphenated uses, and dates before August 2025.**
A Century Code section's page now lists the defined terms that apply to it,
the same list `lookup_authority` returns; opening a term highlights each use of
it in the section. A term now also matches where its words are joined by a
hyphen ("good-faith purchaser"). And a lookup dated before August 1, 2025 now
finds the title 1 definitions the 2025 act moved into § 1-01-49 (children,
paper, several, verdict and the rest), which the index had limited to chapter
1-01 while they sat in their old sections.

**District local rules.** The fifteen local rules and administrative policies
the court publishes for its eight judicial districts are in the rules corpus,
each with its dated versions, cited with the district spelled out:
`N.D. Local Ct. R. Southeast 91-1`, `N.D. Local Ct. R. East Central 4`. Nine
are in force; six are closed (expired or repealed), and for four of those the
court still prints the text, as this corpus does. Administrative Rule 9's two
attachments are separate provisions: `N.D. Sup. Ct. Admin. R. 9 Appendix Jury
Standards` and `N.D. Sup. Ct. Admin. R. 9 Jury Selection Plan`. Where a date, a
status or the kind of instrument is this project's reading and not the court's
page (four provisions), the record says so in a paragraph that begins
"Editor's note:", in the tools' `source_authority` and on the rule's page.

**Special sessions since 1997 are read in full.** The special sessions of 2001,
2003, 2011 and 2016 had been indexed by chapter only. Their acts are now read
like any session's from 1997 on: each act's sections, the Century Code sections
it amended or created, and its effective date. That corrects the history of 68
Code sections, most of them amended by Senate Bill No. 2421 of the May 2003
special session (S.L. 2003 (sp.), ch. 667). The earliest stored text of a
section such as § 15.1-27-06 had been dated from July 1, 2001; it holds the
2003 act's change and now dates from July 1, 2003. Ten "Current text effective"
lines change, and § 39-24-04 gains the text that was in force from December
2004 to August 2005. Six resolutions of special sessions that had been listed
as enacted chapters are listed as resolutions, and
three acts whose later sections had been cut off (S.L. 1999, ch. 474; 2015,
ch. 297; 2021, ch. 171) now show all of them.

**Century Code text for dates back to 1997.** A section whose earliest copy
of the compiled Code dates from 2003 or 2004 used to answer "no text held" for
any earlier date. For 15,774 sections the session-law index, which begins with
the 1997 session, holds no act that amended, created or repealed the section
before that copy was made. Those sections now return that text for any date
from January 1, 1997, with a warning that the start is inferred, not recorded,
and the date of the copy. `check_draft` will not verify a quotation against
such a version for a date before the copy; it reports the match and says why
it is unconfirmed. 492 sections first copied in those years are held back,
458 of them because a second reading of the 1997–2003 volumes says an act of
those years created the section.

**Four corrections to how Code versions are dated.** Where the earliest copy
of a section predates an act that was then pending, the text is dated from
the act before it (82 sections). A section an act created is no longer shown
as in force from the day its text was posted, ahead of the act's effective
date (138 sections). Twenty public-employee retirement sections had been
credited to S.L. 2023 (sp.), ch. 644, which was to take effect on a date the
retirement board would certify before January 1, 2025; no date was certified,
and the text took effect that day under S.L. 2023, ch. 514, which the page now
names. And the 2012 referendum on S.L. 2011 (sp.), ch. 580 is in the record:
N.D.C.C. § 15-10-46.1 shows as suspended from February 7 to July 12, 2012, and
§ 15-10-46 as in force again for those months.

**An act held void is no longer credited.** Senate Bill No. 2015 of 2023 (S.L.
2023, ch. 47) was held void in *Board of Trustees of the N.D. Public Employees
Retirement System v. N.D. Legislative Assembly*, 2023 ND 185, 996 N.W.2d 873.
Fourteen Code
sections had versions dated from that act. Each is now dated from the October
2023 special-session act that reenacted the change (effective October 25, 2023,
several of them retroactive to July 1). For §§ 54-06-14.7, 54-52-03 and
54-63.1-04, where the void act alone had changed the text, the earlier text is
served through October 24, 2023, with a note that the Code printed the void
act's text in the meantime. A lookup of S.L. 2023, ch. 47 says it was held void
and lists its sections without dates.

**Rate limits answered with a 429, not a ban.** ndlaw.org pages past 40 a
minute from one address now get HTTP 429 with a `Retry-After` header, and MCP
tool calls past 60 a minute get a "wait N seconds" result, where before the
server's firewall banned the address for ten minutes on every name. Redirects
no longer count against the page limit.

**MCP sessions expire.** The HTTP server kept every MCP session in memory
until it restarted, including an orphan the protocol library opened for each
request that arrived without a session. Five days after a restart the server
was holding about 600 MB. The server now requires mcp 1.30.0 or later, which
ends a session after 30 minutes with no request (an upstream security fix), and
fastmcp 3.4.16 or later; it stays below the next major version of each. A
client that comes back later is told the session is gone and opens a new one,
as it already does after a restart.

**Shared reporter pages in the draft tools.** West sometimes prints a short
disposition on the page where another opinion begins, so one N.W. citation
belongs to two cases (908 N.W.2d 732 is both *State v. Mbulu*, 2018 ND 73, and
*State v. Terrill*, 2018 ND 78). `detect_overruled_in_draft` and `check_draft`
took whichever came first. They now settle such a page by the case name written
with it, a parallel citation in the same cite, or a page pinpoint only one of
the opinions prints; where nothing in the draft decides it, they say so
(`detect_overruled_in_draft`: a new `ambiguous` list; `check_draft`: a new flag,
`ambiguous_shared_cite`) instead of guessing. `check_draft` also no longer
reports a false case-name mismatch for the second case in a list ("*A*, …, and
*B*, …").

**Changed output: `check_treatment`'s `citing_citation`.** It had carried the
citation the citing opinion used for the target, which is the target's own
cite. It is now the citing opinion's own primary citation; the string the
citing opinion used is in a new field, `cited_as`.

**Rule subdivisions as the rule prints them.** A lookup of a rule subdivision
answers the same whether the request writes `N.D.R.App.P. 28(b)(7)(A)` or
`28(b)(7)(a)`, and its `pinpoint` now carries `as_printed`, the path in the
rule's own capitals, which is the form to cite. `pincite` remains the lowercase
key.

**Administrative Code pages read as paragraphs.** N.D.A.C. text copied from the
Legislative Council's PDFs broke lines mid-sentence; section pages now join
those lines for display. The stored text is unchanged.

**Italic abbreviations in case names.** The period of a business or
government abbreviation that closes an italic case name now sits inside the
italics, as the 12-10 release did for *Id.*: *Smith v. Jones Co.*, *Dep't of
Transp.*, *Altru Health Sys.* 10,987 places in 2,858 opinions, from a closed
list of 43 abbreviations (*Inc.*, *Co.*, *Corp.*, *Ltd.*, *Ins.*, *Dist.*,
*Bd.* and the like) and *Ibid.* No word changed. Reading the text again
afterwards, 11,122 citations gained the name of the case they cite.

**Initials in italic case names.** The same rule now reaches a caption that
ends in a party's initials: *In re G.R.H.*, *Interest of R.A.S.*, with the last
period inside the italics. 2,943 places in 918 opinions, most of them juvenile,
guardianship and discipline cases. State abbreviations at the end of a name
(*N.D.*, *U.S.*) are left for a later read, 137 places.

**Brackets inside italics.** A square bracket marks the Court's own alteration
and is set roman, while the words inside keep their typeface: *Red Arrow*
[*Towbar Sales Co.*], not the whole phrase in one italic run. 516 runs in 402
opinions were split at their brackets; no word changed. About 290 lines whose
italic marks are out of step are left for a reading against the Court's
archived pages. New opinions are stored the same way.

**Citations in the Court's own form.** Where an opinion from 1997 on cites a
case from another court, West's report often adds a parallel citation the
Court did not print, and the added citation had come into the text here: the
Court's `269 U.S. 372, 380 (1926)` read `269 U.S. 372, 380, 46 S.Ct. 160,
162, 70 L.Ed. 317 (1926)`. In 1,377 places across 629 opinions the citation
is now the one on the Court's own page. In 312 of them the Court's
parenthetical is restored as well: West drops the court from `(Minn. 1972)`
when it adds the official report, so removing the parallel alone would have
left a citation naming no court. A place was changed only where the passage,
with the addition removed, matches the Court's page letter for letter; 129
places that differ in some further way wait for a reading by hand.

**Reporter citations for 23 recent opinions.** Twenty-three opinions of 2019
through 2026 had no North Western citation on record though each has been
reported. They now carry it, so a lookup by `7 N.W.3d 302` finds the
opinion and its page markers can be tied to a reporter.

**Italic runs around signals and commas.** In 183 places across 89 opinions
the italics around a citation were set a word off: the signal and both commas
italic and the case name roman, or the comma after a name italic (*Scott,*
for *Scott*,). They now follow the Court's page: signal italic, name italic,
commas roman.

**A parallel citation the printed volume gives one page off.** Volume 77 of
the North Dakota Reports prints, under three captions, a North Western
citation one page past the page the opinion begins on (42 N.W.2d 217 for an
opinion at 216; also 43 N.W.2d 373 and 45 N.W.2d 493). A reader holding the
volume looks up the printed page, so it now finds the opinion, on the site
and in `lookup_opinion` and `verify_citation`, which say that it matched by
an alias. It is not added to the opinion's citations.

**A bracketed number the Court itself printed.** 2023 ND 23 quotes a finding
that gives two account numbers as `[*9919]` and `[*7773]`. They had the shape
of this site's page markers and were read as pages. A bracketed number is now
a page marker only if it falls in the page range of its own opinion's
reporter citation; the two display as the Court printed them, and a quotation
checked after them reports the right page.

**Corrections to the text and records of opinions.**
- *Geiger v. State*, 2026 ND 215: the Clerk's substitute pages 3 and 4, filed
  December 16, 2026, replace paragraphs 10 through 12, and the opinion records
  the substitution date.
- N.D. Reports volumes 60–66 (1930–1936): the electronic text checked against
  two readings of the printed page, 154 edits in 119 opinions, and a second pass
  over citations, numbers and words in 338 opinions. Where the print itself errs
  the print is kept and the error is recorded.
- *Cass County Drain* companions, 11 N.D. 519–525 (1902): the printed volume
  holds twelve one-paragraph opinions following *Turnquist v. Commissioners*;
  four that were missing are added (Ole Monson, Robert J. Percy, Nels Peterson,
  Charles P. Safe), and five others are re-dated from mid-1903 to November 12,
  1902, a date inferred from the volume, with the panel corrected.
- The dash the court printed between words (`relief—the plaintiff must`),
  which West's text had flattened to a hyphen, is restored at 1,927 places
  in 756 opinions, with the comma the print sets before some of them
  (`requires,—what`) where a read of the page image confirms it.
- The closing "concur" line of 71 opinions in 45–79 N.D. (1920–1952) now names
  the judges the printed volume names; most had added the opinion's own author.
- The author of 19 opinions of 1920–1952 is corrected to the judge the printed
  volume names at the head of the opinion; two of them are per curiam. In 10
  opinions of the same years the closing "concur" line gains a judge the
  printed volume names, in 9 of them the opinion's own author.
- The surrogate-judge line of 168 opinions from 1965–1996 now reads as the
  court's own records print it.
- Three Court of Appeals summary affirmances of 1988–89 gain their dockets,
  panels and dispositions, and two of them a corrected case type.
- Twelve maps and diagrams in five opinions (2018–2026) are now anchored where
  the slip prints them, and several quoted lists and citations put back in the
  court's order.
- Seven opinions of 2024–2026 now carry the text the Court substituted or
  corrected after first filing: 2024 ND 20, 113 and 227, 2025 ND 46, 129 and
  139, and 2026 ND 1. They had been served as first filed. 2024 ND 113 is
  re-dated to June 6, 2024, the day it was filed; July 3 was the day pages
  were substituted. One more, 2025 ND 116, is still served as first filed
  and will be corrected in the next release.
- Words out of order in recent opinions. In 66 opinions from mid-2019 on, a
  phrase, a list label or a line of a quotation stood a few words from where
  the court's slip prints it (`'[A] dismissal without prejudice is Scheer v.
  Altru Health System, ordinarily not appealable.'`; a quoted statute whose
  labels `1. 2. 3. 4.` came before four unlabelled items). All 1,949 opinions
  from 2019 ND 55 on were compared with two readings of the slip, and 122
  passages are set back in its order, with no word added or removed.

## v4.4.0 — 2026-12-10

**Opinions through 2026 ND 227.** The eight opinions filed December 10, 2026
(2026 ND 220–227) are added. With the three summary opinions and the *Hagman*
record described below, the corpus holds 20,173 opinions (20,161 in v4.3.0),
with 127,821 citation links between them.

**A plainer warning when an Administrative Code section is asked for as of a
date the databases do not reach.** The earliest N.D.A.C. text held is the code
as of July 1, 2025. For an earlier date `lookup_authority` still returns that
text, but its warning now reads the section's own history note. If the note
shows an amendment after the date asked, the warning says the text is not the
text then in force and names the amendment dates; if the note shows the section
did not yet exist, it says so; if the note shows no later change, it says the
text was in force then if the note is complete.

**Two case names corrected:** *Pratt v. Heartview Foundation*, 512 N.W.2d 675
(N.D. 1994), had been listed as "PARTT", and *Krump-Wootton v. Krump*, 2019 ND
275, as "Krump-Wooton". Both were reported through `report_corpus_issue`.

**Earlier versions of 2,348 Century Code sections, taken from the acts that
amended them.** When the Legislative Assembly amends a section, the session law
reprints the whole section, striking the old words and underscoring the new.
The struck-and-kept text is the section as it stood before the act. For 2,348
sections amended between 1997 and 2003 (2,413 versions) that is now served as
the version in force before the act, where no compiled copy of the code survives. Each such
version carries a warning, on its page and in `lookup_authority` and
`get_authority_history`, that names the act it was read from and says the text
is a recital, not a compiled version. 1,861 of them have no second witness and
the warning says so; `check_draft` will not count a quotation as verified
against one of those. Where a version's window opens at 1997-01-01, that date
is a floor, not an effective date: the text was in force no later than the act.

**Four full-page exhibits restored to three older opinions.** The electronic
text of *O'Connell v. Hjelle*, 143 N.W.2d 251 (N.D. 1966), *Tavis v. Higgins*,
157 N.W.2d 718 (N.D. 1968), and *Huus v. Ringo*, 76 N.D. 763, 39 N.W.2d 505
(1949), had dropped the maps and the floor plan the court reproduced. They are
taken from scans of the bound volumes and served by `get_opinion_figures` and
`get_opinion_figure_image`, which now accept any citation of the opinion.

**Three summary opinions added.** *Steffes v. Potter*, 392 N.W.2d 88 (N.D.
1986) (No. 11048), *State v. Larson*, 422 N.W.2d 98 (N.D. 1988) (No. 870332),
and *Larson v. Larson*, 461 N.W.2d 116 (N.D. Ct. App. 1990), each share a
reporter page with other summary dispositions and had been held back because
another case of the same name sits nearby.

**One opinion that had been merged into another has its own record.** *Hagman
v. Cass County Drain Com'rs*, 11 N.D. 520, 92 N.W. 1133 (1902), shares its page
with *Anderson v. Cass County Drain Com'rs* and had been filed under it.

**N.D.C.C. § 57-02-08 between 2017 and 2022 follows each act's own
effective-date section.** The farm-residence amendments of 2019 and 2021 each
applied "for taxable years beginning after December 31" of a later year than
the date the Legislative Council's list gives the bill. The section's versions
now turn on January 1, 2020 and January 1, 2022. The 2017 amendment (S.L. 2017,
ch. 171, effective April 18, 2017) has its own version; it had been served
only from September 20, 2019, in one text with the 2019 amendment printed
after it.

**Three more property-tax sections turn on the first day of the taxable year
their acts name.** N.D.C.C. §§ 57-02-27 and 57-02-27.1 (S.L. 2025, ch. 555)
now change on January 1, 2026 instead of July 1, 2025, and § 57-02-08.9
(S.L. 2023, ch. 527) begins January 1, 2024 instead of July 1, 2023. Each
act's effective-date section defers the amending section to "taxable years
beginning after December 31" of the year before.

**N.D.C.C. § 11-28.3-09 follows the act where the compiled code's note
disagrees with it, and says so.** S.L. 2023, ch. 114, § 13 makes the
amendment to this section "effective for taxable years beginning after
December 31, 2024." The compiled code printed the amended text under a note
reading "after December 31, 2023." The amended text is now served from
January 1, 2025, and the text as amended by S.L. 2023, ch. 115 from July 1,
2023 until then. Both versions carry a warning that begins "SOURCES DISAGREE,"
names both dates, and points to the act's effective-date section. The same
warning now appears on § 50-06-43.1, where a code note and S.L. 2021, ch. 352
differ by a year.

**"Year," "month," "week," "writing," "written," "usual" and "customary" are
served as code-wide definitions.** N.D.C.C. §§ 1-01-32, 1-01-33 and 1-01-37
define these words with no "as used in this code" lead-in; N.D.C.C. § 1-02-02
applies them throughout. `lookup_authority` now lists them among the
definitions governing any section that uses the word.

**Missing spaces beside italic words restored in 890 opinions.** In 522
opinions from 1890 to 1922 (nearly all 1892 to 1901) and 368 from 1983 to 2017,
the text ran an italic word into the word after it: `Greeno`*v.* for *Greeno* v.,
or *In Interest of T.M.,*`512 N.W.2d 441` with no space before the volume
number. 14,500 spaces are back, each one where another source for the same
opinion prints it. About 750 places that no second source settles are listed
for a later read and left as they were.

**Italic abbreviations keep their period in italics, and alteration brackets
are roman.** The stored text had both `*Id*.` and `*Id.*`. As the Bluebook sets
it, the period now belongs to the italicized abbreviation: *Id.*, *See, e.g.*,
*Cf.*, *i.e.*, *et al.*, *et seq.* A square bracket marking an alteration is set
roman, and the words inside keep their own typeface: [*State v.*] *McNair*.
18,518 edits in 3,788 opinions, among them 132 signals stored split (`See`
closed after the comma) and 49 *Id.* citations whose italics ran past the end
of the paragraph, each set as the Court's archived page underlines it. Three
citations the misplaced marks had hidden are now read: 522 N.W.2d 439 in 1997
ND 38, 557 F.2d 883 in 1998 ND 71, and 550 N.W.2d 411 in 1999 ND 224. New
opinions are stored the same way.

**Fifteen dispositions corrected.** Seven 1997 per curiam opinions affirmed
under N.D.R.App.P. 35.1 had been listed as reversals: 1997 ND 12, 13, 27, 53,
106 and 136 now read "Affirmed," and 1997 ND 42 "Affirmed and remanded." 2001
ND 172 now reads "Affirmed" and 2011 ND 198 "Affirmed and remanded." The
interim and final opinions on one appeal had their dispositions crossed: 2024
ND 70 now reads "Remanded; jurisdiction retained" and 2024 ND 132 "Affirmed";
2021 ND 163 now reads "Affirmed." Two cut-off values are whole: 2020 ND 168
("Reversed and administrative law judge's decision reinstated") and 2026 ND
193. *Anderson v. Foss*, 2024 ND 154, now reads "Affirmed in part, reversed in
part, and remanded with instructions."

**Ten N.W. parallel citations added.** 2020 ND 95 (942 N.W.2d 463) and 2025 ND
138 (24 N.W.3d 358), both reported through `report_corpus_issue`, and the
N.W.3d citations of 2025 ND 185, 227 and 235 and 2026 ND 70, 80, 148, 157 and
159, each taken from a later opinion that cites it. In 96 opinions from 2005 to
2009, 2018 and 2019, the neutral citation, not the N.W.2d citation, is now the
primary one.

**Opinion text.** Section headings that had run into the paragraph above are
on their own lines in 78 opinions; 40 of them, in nine opinions, had been lost
entirely because the slip prints them as images, and are restored from the
page. Block quotes that a reporter page number had cut in two are whole again
in 76 opinions. Words broken across a line in slips from 2019 on are joined, or
left hyphenated, by the opinion's own and the corpus's usage (83 opinions). In
558 opinions from 1965 to 1996, the line naming a surrogate judge or a justice
who did not participate is in the Court's archived form (606 lines). Case names
in eight scanned 2024 slips are italic as a whole (61 places). In 2022 ND 214
and 236, the N.W.2d parallel that West adds to every neutral citation is
removed where the slip cites the case short (11 places). Characters that an
earlier text-recognition pass had dropped or misread (quotation marks inside
quotations, ¶ and § symbols, stray list markers) are corrected from the slip
images in 46 opinions.

**Two Judicial Ethics Advisory Committee opinions no longer show an issuance
date.** JEAC Op. 2012-2 and 2019-3 had been listed as issued on dates taken
from inside their text: the effective date of the amended Code of Judicial
Conduct, and the date of a New York opinion cited in the analysis. Neither
opinion states its own date.

**The Century Code is current to the Legislative Council's December 9
export.** In N.D.C.C. §§ 26.1-21-01 and 26.1-22-01, the definition of "state
agency" now ends "the International Peace Garden," capitalized as the export
now prints it. The session laws that last amended both sections (S.L. 2025,
chs. 274 and 275) print it in lower case, so the change is the compiler's, not
an act's; the sections' effective dates are unchanged.

## v4.3.0 — 2026-12-04

**Statute pages list the regulations that implement them.** Each section of the
Administrative Code names, in its notes, the Century Code sections it
implements ("Law Implemented") and the ones that authorize it ("General
Authority"). Those notes are now read as typed links. A Century Code chapter
page shows an "Implementing regulations" block, grouped by Administrative Code
chapter (N.D.C.C. ch. 38-22 lists all 39 sections of N.D.A.C. ch. 43-05-01); a
section page links its count; `/ndcc/<chapter or section>/regs` lists them in
full; an Administrative Code chapter page shows the law it implements.
`get_provision_xrefs` takes `role` (`body`, `authority`, `implemented`) and a
chapter. The relation is the agency's own statement, and every page says so.
Citation extraction moves to jetcite 3.1.0, which stops reading an
Administrative Code chapter written "chapter 43-02-05" as N.D.C.C. ch. 43-02.

**Six Administrative Code sections no longer run on into the next.** In
N.D.A.C. §§ 33.1-24-02-41, 33.1-24-05-279, 33.1-24-06-13, 33.1-24-08-63,
75-02-02.1-39 and 45-06-15-13 the stored text carried on past the section's own
notes into the section that follows. Each now ends where it should. Two of the
swallowed sections had no entry of their own and are added: N.D.A.C.
§ 75-02-02.1-39.1 and § 45-06-15-14. The 1991 legislative rules committee
objections printed under N.D.A.C. §§ 27-02-14-01 and 69-09-07-09 regain their
heading and the statement naming the rule objected to.

**A Century Code section now comes with the definitions that govern it.**
`lookup_authority` on an N.D.C.C. section returns `defined_terms`: the terms
the section uses that the Code defines elsewhere with a reach covering that
section, whether in its chapter's or title's definitions section, in a
definition aimed at it by number, or in the code-wide definitions of N.D.C.C.
§ 1-01-49. Each entry gives the defining subsection, its reach, the definition
as it read on the `as_of_date`, and any "unless the context otherwise
requires" clause, which is shown and not resolved. N.D.C.C. § 12.1-20-03, for
example, now arrives with "sexual act" and "sexual contact" from § 12.1-20-02
and "offense", "actor" and "serious bodily injury" from § 12.1-01-04. The
entry also carries three things where they exist. Provisions that put
something inside the term for that section come with it: N.D.C.C. § 39-08-01
(driving under the influence) returns the title's definition of "vehicle",
which excepts devices moved by human power, together with N.D.C.C. § 39-07-01,
which deems a bicycle a vehicle for that chapter (*City of Lincoln v.
Johnston*, 2012 ND 139). A definition that points elsewhere ("has the meaning
provided in section ...") is followed to the text it points to, as that read
on the date asked. And a term that a listed definition itself uses is listed
too, one level deep, unless it is defined for the whole code. Where a
definition holds only on a condition stated between the term and the verb
("Park", when prohibited, means ...), the clause is returned as `condition`;
the match is made by word and cannot tell whether the condition is met. If the
date asked is earlier than the oldest text held for the section, the
definitions are those in force when that oldest text took effect, and
`as_of_note` says so. The
list is a floor: definitions written without quotation marks are not yet
indexed, and a definition from another chapter that may carry over under
N.D.C.C. § 1-01-09 is not listed. Pass `defined_terms=false` for the text
alone.

**Opinion text.** Century Code section numbers in opinions reported in 141 to
324 N.W.2d (about 1966 to 1982) are set with the en rule the reporter prints
(`§ 24–01–22.1`, `ch. 28–32`): 16,961 section numbers and 2,251 chapter
numbers had been stored with em dashes or hyphens, depending on the source.
Citation links are unchanged but for one false link to N.D.R.Civ.P. 27, removed.
Words that a reporter page break split after a hyphen are closed up at 287
places, 69 of them misread fragments (`con- [*468] elude`) corrected from the
Court's own archived page or slip opinion.

**Administrative Code forms and notices regain their capital-letter lines.**
Lines printed entirely in capitals had been dropped from the Administrative
Code text: form titles ("FORM A", "ITEM 1. METHOD OF ACQUISITION"), appendix
headings, required warnings and notices, and the ends of sentences that
happened to wrap onto an all-capitals line. 787 lines are restored in 118
sections, each at its place in the chapter as published. Lines inside
multi-column tables (most of them in the Medicare supplement benefit charts,
N.D.A.C. § 45-06-01.1-14) are not yet restored.

**Tax acts that reach back keep the Legislative Council's date.** Where the
Council's list dates an act before it was approved, the Century Code history
uses the act's own default date instead, but only when the act has no clause
reaching back. Clauses such as "this Act is retroactively effective" and
"effective for the 2009 tax year" were not being read, so 13 sections had been
dated August 1 instead of the Council's January 1 (S.L. 2001, ch. 510; S.L.
2015, ch. 456). They are corrected, and seven sections whose acts have no such
clause now date to August 1. Where an act reaches back, its clause is shown
beside the date.

**Attorney General summary opinions keep the number they print.** Since
September 2026 the Attorney General numbers open-records summary opinions
`2026-SO-NN`. Eight of them had been stored as `2026-O-20` … `2026-O-27`, the form
the office's index used; they are now `2026-SO-20` … `2026-SO-27`. The old form
still finds them: `lookup_ag_opinion("2026-O-22")` answers with 2026-SO-22, and
`/ag/2026-O-22` redirects. Three new summary opinions, 2026-SO-28 to -30 (issued
November 23, 2026), are added, read against their page images.

**The Century Code moves to the November 24, 2026 export.** Two sections
changed. N.D.C.C. § 23.1-08-09 now carries the amendment of S.L. 2023, ch. 254,
§ 2 (solid waste permits are transferable). That amendment took effect on a
certification whose date is not published, so the new text is dated to the first
compiled code that prints it, November 24, 2026, and says so; a dated lookup
before then returns the old text. N.D.C.C. § 32-46.1-01 takes the Legislative
Council's correction of "asbsestos" to "asbestos".

**An Attorney General letter opinion that stored one page of four is whole.**
N.D. Op. Att'y Gen. 2022-L-04 (the Professional Health Program and the
open-records law) had only its third page: the official PDF carries the other
three as images. The question, the holding and the conclusion are restored from
those images. In the opinions, four 2019 opinions that still stored one line for
each printed line are set in paragraphs (2019 ND 56, 84, 94, 95; the dissent's
footnotes in 2019 ND 94 are now footnotes), forty line-end hyphens in 2026
opinions are closed up (`pre- dispositional` to `pre-dispositional`), and five
citations that a converter had left in escaped form are restored in 2023 ND 23,
2023 ND 207 and 2024 ND 7.

**The Century Code is current to the Legislative Council's December 1 export,
and an expired section keeps its text.** N.D.C.C. §§ 54-07-14 (boards review
task force) and 61-03-26 (water well contractors advisory board) expired after
December 1, 2026, under S.L. 2025, ch. 479, § 42. Each now reads "Expired under
S.L. 2025, ch. 479, § 42." from December 2, and a lookup for an earlier date
returns the text that was in force. The same is now true of § 11-11-70, which
expired after July 31, 2025: a date inside its two years had returned the
"Expired" line. Section 49-01-12.1 prints one subsection to a line; its words
did not change.

**Three court rules no longer show superseded text as current.** N.D.R.Ct. 6.5
(masters) was repealed; it had been shown as in force. N.D.R. Proc. R. 17 and
N.D.R. Local Ct. Pr. 15 had shown their 1990 citation sentences, which the court
replaced; each now shows the current sentence, and a lookup for a date before
August 1, 1998 returns the old one. The court's site gives no effective date for
any of the three current texts, so each date is taken from the date the court
gives for the end of the text before it, and each is marked "Effective date
inferred, not verified." Two administrative rules the court's own headings mark
as repealed now show that status: N.D. Sup. Ct. Admin. R. 18 (repealed January
1, 2006) and Admin. R. 30.1 (in force January 1, 1991, to April 13, 1994, when
Admin. R. 36 repealed it).

## v4.2.0 — 2026-11-25

**Attorney General opinions read as documents.** The text of an Attorney General
opinion had been stored as the lines of its PDF, with footnotes as loose numbered
lines at each page foot and a running head between pages. 6,651 of the 6,767
opinions now store paragraphs, block quotes, and footnotes marked `[n1]` at the
call and gathered under FOOTNOTES at the end, as court opinions do; the page for
each shows linked footnotes and indented quotations. No word of any opinion
changed. The other 116 are unchanged and still show the PDF's lines.

**Session-law citations in prose are linked.** Court opinions through the 1960s
cite the session laws in running text ("chapter 67 of the Session Laws of 1897",
"chapter 70, Laws 1907", "Laws 1925, c. 169"). Those now link to the act, which
more than doubles the session-law links from court opinions (2,203 to 5,016,
in 2,838 opinions instead of 1,342) and from Attorney General opinions (850 to
1,765). A prose citation names no state, so one that follows another state's
name in the same sentence is left unlinked. A bare "Laws 1889" is read as the
last territorial session. Citation extraction moves to jetcite 2.19.1.

**A dated Century Code lookup inside an uncaptured amendment now always returns
text.** Where an act amended a section and a later act amended it again before
the compiled code was next captured, the amended text was never captured on its
own. Some of those lookups returned no text and others the earlier text with a
warning. All now return the last captured text, a warning naming the
intervening act, and `text_predates_amendment: true` with the act listed in
`intervening_amendments`. The text is the last captured before the amendment,
not the text in force on the date asked; read the act for that.

**No more phantom court-rule citations.** A rule cited after its number
("Rule 56, N.D.R.Civ.P.") was also being found where the number in that place
belonged to something else: the last part of a Century Code section ("§ 28-26-06(5),
N.D.R.Civ.P." read as Rule 6), a section of the 1943 Revised Code ("Section
32-1503, N.D.Rev.Code of 1943" read as Evidence Rule 1503), or a number in the
paragraph before. Those 20 citations in court opinions and 3 in Attorney General
opinions are gone, and no real one was lost. Citation extraction moves to
jetcite 2.19.2.

**Citations to the codes before the Century Code are recorded.** Opinions
through the 1960s cite the Revised Code of 1943, the Compiled Laws of 1913 and
its 1925 Supplement, the Revised Codes of 1905, 1899 and 1895, and the Dakota
Compiled Laws of 1887. Those are now in the citation graph under their own
code's name ("N.D.R.C. 1943 § 32-1501", "N.D.C.L. 1913 § 7412"): 13,553
citations in court opinions and 1,515 in Attorney General opinions. They are
listed among an opinion's authorities but link to no page, because the text of
those codes is not served. A chapter cited under the 1943 code's name
("Chapter 27-16, NDRC 1943") had been recorded as the Century Code chapter of
the same number; those 192 citations in court opinions and 136 in Attorney
General opinions now name the 1943 code instead. Citations to the North Dakota
Pattern Jury Instructions by number are recorded as well (47, in 35 opinions)
and listed on an opinion's "Authorities cited" page. No link between opinions
changed. The cross-references between provisions were re-extracted too: 11
between sections of the Constitution are new, and a reference now shows its
subsection as printed ("N.D.R.Civ.P. 54(b)"). Citation extraction moves to
jetcite 3.0.0.

**Index pages, and recent opinions on the landing page.** New browse pages list
the Constitution by article (`/const`, current numbering), the Century Code and
the Administrative Code by title and then by chapter (`/ndcc`, `/ndcc/12.1`,
`/ndac`, `/ndac/75`), the Attorney General's opinions by year (`/ag`,
`/ag/2026`), and the Judicial Ethics Advisory Committee's opinions (`/jeac`). A chapter page links its title. The landing page links each of these,
along with the existing court-rules index (`/rules`), and lists the ten most recent
opinions.

**Opinions link to the session laws they cite.** An opinion's "Authorities cited"
page (`/<cite>/cited`) now lists the session-law chapters the opinion cites, each
linked to its `/sl/<year>/<chapter>` page, which already lists the opinions citing
the chapter. A chapter the index does not carry is shown as text.

**The citation lookup takes session laws.** `/cite` (and the landing page's lookup
box) resolves a session-law citation in the Court's form (`2019 N.D. Sess. Laws
ch. 404`) or the Century Code's (`S.L. 2019, ch. 404`; `S.L. 2021 (sp.), ch. 553`)
to the chapter's page; an act-section pinpoint (`, § 2`) lands on that section.
The landing page lists both forms among its examples.

## v4.1.0 — 2026-11-19

**Session laws become a corpus.** A new asset, `sessionlaws.db`, indexes about
32,000 chapters of the North Dakota Session Laws across 99 sessions, 1862–2026. For
the sessions from 1997 on it carries each act's bill, title, status, approval and
filing dates, effective date and how that date was found, the act's sections with
what each does, and the Century Code sections it amended, created or repealed
(the Legislative Council's own tables from 2005; an index read from the act text
for 1997–2003). `lookup_authority` takes a session-law citation in the form the
Court prints (`2019 N.D. Sess. Laws ch. 404`, with `, § 2` for one act section) or
the Century Code's (`S.L. 2019, ch. 404`; `S.L. 2021 (sp.), ch. 553`) and answers
with that record and with the court and Attorney General opinions citing the
chapter. Each chapter has a page at `/sl/<year>/<chapter>`.

The special sessions of November 2011 and August 2016 are index-only for now
(title, bill, link), like the sessions before 1997.

Read three limits before relying on it. The text of an amending, creating or
repealing section is **not** served: the volumes print struck and added words
together and the redline is not yet captured, so only sections that print no
redline (emergency clauses, effective-date and application sections, studies,
appropriations) carry text. Sessions before 1997 are index-only (title, bill,
link), and that index has holes, about 2% of chapters by number, most of them in
1919 and the 1890s. And only reporter-style citations are linked: a prose
reference ("chapter 67 of the Session Laws of 1897") names no state and is not
extracted.

**Citation extraction** moves to jetcite 2.18.1. Besides the session-law cite
type (about 2,200 links from 1,340 court opinions, 850 from Attorney General
opinions), a citation with a reporter's page-break marker printed inside it
(`447 [*442] N.W.2d 286`) is now read, which restores 36 opinion-to-opinion links.

**`check_draft`** reads two forms it used to get wrong. A rule cited with its set
after it and no periods (`Rule 403, NDREv`; `Rule 60(b), NDRCivP`; also
`N.D.R.Evid.` and `NDROC`) is now attributed to that set instead of to whichever
set the draft had named earlier, and a trailing abbreviation the tool does not
know is reported as ambiguous. A range of old-code sections
(`Rev. Codes 1899, §§ 5034-5037`) is no longer reported as a Century Code chapter.

**Text corrections** since v4.0.0 include italics on about 2,000 cited case names
(new slips are now italicized at ingest), the court's hyphen restored in 746
statute numbers that held a dash, and about 2,000 scanner misreads corrected
against the court's archive page, the slip opinion or West's text.

**Provision pages** put the text first. On a Century Code, rule or administrative
code page the previous and next section links now sit above the text, and the
"Construed by" line follows it. The note explaining a Century Code section's
effective date comes after that, boxed, labelled and set in smaller sans-serif
type so it cannot be read as part of the section.

**The MCP endpoints no longer hold an event stream open.** `GET /mcp` now
answers 405; tool calls (POST) are unchanged. Idle streams from one
connector had occupied every web-server worker for 15 minutes on November 19.

## v4.0.0 — 2026-11-10

**The N.D.C.C. becomes point-in-time.** `statutes.db` now carries every compiled
version of every Century Code section the Legislative Council has posted since its
PDFs were first captured (1997–2004 for most chapters) — 54,576 dated versions of
32,760 sections, 21,783 of them historical (the dead sections described below included) — so `lookup_authority(…, as_of_date=)`
returns the text in force on a date, `get_authority_history` lists the versions with
the session law behind each, and `search_authority(…, as_of_date=)` searches the
text of that date. Each version carries how its date was found (`date_basis`:
`act` from the session law or the Council's effective-date list; `note-expired`;
`directive`; `reviser-estimated`, the first capture showing an untraced change —
flagged, may have been in force earlier; `floor`, the first capture of a text whose
start is unknown — flagged; `contingent-undated`; `posted-note`, the Council's own
effective-date note on text posted ahead of its date) and the tools say so in a
`warning`. Text the Council posts for a future date is its own version: the current
answer stays the text in force, with a `pending_version` note; a section whose only
text is not yet in force answers `in_force: false` with its date. Where an act
amended a section inside a capture gap and the amended text was never captured, a
dated lookup inside that gap returns no text and names the act (`text_not_compiled`)
rather than the pre-amendment version — where the loader recorded the gap (898
`unwitnessed` amendment rows). It did not record every one: 735 sections carry a
version that two acts changed between captures (`loader_flags` `multi-act`); the
version is dated by the later act, and a lookup inside the earlier act's window
serves the prior text and says so — a `warning` naming the act and its date, and an
`intervening_amendments` list — since the amended words were never captured on their
own. Stage 4 reconstructs them.

**Dead sections (Stage 2b).** 3,644 sections the code no longer prints — their whole
chapter repealed, expired, redesignated or superseded by the court rules since the captures began — now resolve:
a `provisions` row in the chapter's state (`repealed` / `expired` / `redesignated`),
their captured texts as dated versions, and the Council's own notation from the
chapter stub as the final, open version (`Repealed by S.L. 2021, ch. 245, § 45.`),
dated for the act SECTION the stub names — the Council list's footnote for it, a
contingent act's certification, or the act's own effective-date clause (a deferred
repeal keeps its deferred date: 2005 ch. 151 § 15 took effect August 1, 2007, not with
its bill) — else by the bill, else by the catchline's own "(Repealed effective D)"
note — an expiry ends the day after the act's "through" date or the last of its
taxable years, not on the act's start — and only where none of these dates it
`repeal-estimated` (one section) or, where the chain never printed text at all, a
`floor` at the stub's first capture (141 sections; flagged, with a warning). Text the
Council kept posting after a repeal took effect is a stale posting, not a version: it
ends at the act's date, or is dropped where every capture of it postdates the act (6
sections). A chain row that is itself the Council's stub is no version (168 rows), nor
is the Council's prospective-repeal note printed after a section's last sentence. Where
two acts repealed a section, the earliest in force after the text governs. The same
ladder dates the export's own repeal stubs where a captured text precedes them. The Uniform Juvenile
Court Act, ch. 27-20, is the largest: 79 sections, about 570 opinion citations.
Provisions 29,116 → 32,760. Held back, not loaded: 37 sections of chapters superseded
by the court rules whose captures still print statute text, 9 sections of active
chapters absent from the export, 20 parse-suspect captures. A 45-section hand read
against the Wayback captures, the session laws and the Council's lists (dev repo,
`CHECKPOINT-2B-2026-11-08.md` § Hand read) found the act-dated and stub classes clean
and the estimated class wrong in every sampled case; the ladder above is the fix, built
in four rounds, each re-read: a 105-section re-read of every closing row the first round
moved, an 86-section verification of the second, and the third and fourth rounds confined to
what those reads found.

**Why 4.0.** This changes the published data contract. In every `provision_versions`
table, `effective_end IS NULL` now marks the OPEN row of a provision, which may be a
posted amendment dated ahead; "in force today" is `provisions.current_version_id`
(the shipped DBs other than statutes have no future-dated row, so for them the two
coincide). Anyone reading the databases directly with `effective_end IS NULL` as
"current" should switch to `current_version_id` or the `corpus.in_force_now()`
test. **No MCP tool signature changed**; responses gained keys (`date_basis`,
`date_estimated`, `pending_version`, `takes_effect`, `in_force`,
`not_yet_in_force`).

**Measured before shipping.** 5,523 quotations of N.D.C.C. sections in 1997+ opinions
were scored against the version in force on the filing date and against the current
text: 53.6% match both, 12.9% match only the dated version (text the previous release
answered wrongly for every date), 0.2% (10) match only the current text — all ten
read, none a wrong text for the date (three are reviser-estimated dates set late, as
their warning says; one is the court quoting an amendment a month before its
effective date) — and 33.4% match neither, at the same rate for current and
historical rows (quotation-extraction noise, not dating). Full report in the dev
repo.

**Known limits, open:** 24 versions dated by the Council's own note with no act
traced to the day (`posted-note`; none is future-dated); a small number of versions
whose text still prints two postings (22 when last counted, most of them in chapters
54-52 and 54-52.6; 7 current sections whose second posting is contingent and undated
are kept whole by design); 66 dead sections held back (above); pre-1997 text not
compiled.

- **N.D.C.C. captured texts:** 781 dated versions (639 of live sections) opened with the section's own
  catchline, or the second line of a catchline that wrapped — the capture had been cut at the first
  line break after the section number. Removed; the body now begins with the section's first words.
- **New tool `report_corpus_issue`:** an agent that sees garbled text, a misplaced
  footnote, a wrong version for a date, or a citation resolving to the wrong document
  can file a report (citation, what it saw, the text as served and as expected); the
  server records it with the exact version served, for human review. Reports never
  change the corpus.
- **Tool log:** a deployment that logs tool calls now also records the `citation`
  argument of the lookup and verify tools — never search queries, draft text or
  quotations — see README § "What a public server records".
- **Opinions** and **Attorney General opinions** as of the November 6 scrape (20,146 opinions;
  no new court opinions this week).

## v3.5.5 — 2026-11-06

- **N.D.C.C. effective dates — new, and a work in progress.** Every Century Code section now carries a "Current text effective …" line naming the session law that wrote its present words and the date that text took effect, derived from the Legislative Council's effective-date lists (1997–2025; the 1999 list was located this week), the session laws, and the code's own capture history. Of 25,198 sections, 13,778 are traced to an act, 9,033 show no amendment since 1997, and 2,214 carry wording no session law accounts for. Shown on the section page and its construing list, in `lookup_authority`, `find_opinions_construing`, `get_notes_of_decisions`, and `check_draft` (which now flags a cited opinion that construed an earlier version). Contingent acts are dated where the certification has been found (the Department of Environmental Quality transfer, S.L. 2017, ch. 199, in force April 29, 2019). The version line on statute pages reads "Code as compiled July 1, 2025" instead of a per-section "effective" date the export never carried. **These stamps are incomplete and not fully reliable**: a 50-row hand check found 5 errors, each traced to a rule and corrected, with no re-check yet; reviser changes are only partly traced; pre-1997 history is not compiled; prior versions of statute text are not yet served. Treat an effective-date line as a lead to confirm in the session laws. The README and landing page carry the same notice.
- **Court rules:** the court's explanatory notes are stored verbatim for every rule page that carries one (749 notes, 3,445 paragraphs, 2,020 cross-references) and shown on the rule page and in `get_authority_history` / `lookup_authority`; the amendment dates on rule versions were restamped from the notes. Rules of the Code of Judicial Conduct are now addressable inside their Canon, so `N.D. Code Jud. Conduct 2.11` resolves and the Canon's construing list includes rule-level citations.
- **Opinions (text), every batch logged in the corpus changelog tables:**
  - the clerk's five-line e-filing stamp removed from the head of 466 opinions (2020–2024);
  - italic markup repaired at about 3,000 sites where West's conversion had split one run into two or set the court's punctuation in a run of its own;
  - 117 bare paragraph markers rejoined to their paragraphs; 1,029 non-breaking-space separators normalized in 51 opinions;
  - heading seams, glued page numbers, and duplicated paragraphs repaired across the slip and archive eras (about 730 heading seams, 95 page numbers, 137 headings);
  - 1999 ND 244 renumbered to the published paragraph numbering; the slip's departure logged as clerk errata.
  - **Opinions** through **2026 ND 204** (20 filed November 6, 2026).
- **Attorney General opinions** through **2026-O-27** (four open-meetings summary opinions of November 2, 2026, each read against its page images and repaired).
- **Court rules:** five pages the court publishes with no rule body (N.D.R.Crim.P. 6, 42, 53, 54; N.D.R.Ev. 303) are now stub provisions carrying the court's own disposition sentence; Crim.P. 42's repeal is dated by the court's note (March 1, 1994).
- **Citation graph** rebuilt from scratch under the pinned jetcite 2.15.0: the installed extractor had drifted two releases behind the pin since September. A release gate now refuses to cut under drift.

## v3.5.4 — 2026-10-30

- **Data, these two weeks** (every batch is logged in the corpus changelog tables):
  - **Voting records**, each read against the court's own text:
    - A justice who signs a lead opinion that commands no majority of the panel is now labelled `plurality`, not `majority`. All 94 signed 1997+ records that might be pluralities were read: 31 pluralities, 26 partial majorities, 37 majorities.
    - A census of all 7,268 opinions since 1997 added 49 joiners missing from their panels and rebuilt five panels.
    - Vote labels corrected in 143 more opinions, and 19 one-line concurrences relabelled as concurring in the result.
  - **Text restored:**
    - 152 concurrence lines missing from 148 opinions;
    - the closing blocks of 16 orders;
    - 19 author headings and three signature blocks;
    - 193 words split by star-page markers, across 177 opinions;
    - smaller repairs read against the print in about 40 more opinions.
  - **Opinions** through **2026 ND 184**.
- **N.D.C.C.:**
  - Repeal notes restored: 3,404 repealed sections had stored a truncated authority ("Repealed by S"), and 40 sections in force had wrongly picked up repeal notes.
  - 412 sections that print only a notation (superseded, expired, omitted, redesignated, disapproved, reserved) now carry that status instead of "active."
  - § 50-11.1-02.4 restored. The code prints it as 50-11-02.4, and that collision had dropped it. Three misprinted section numbers corrected.
- **Court rules:**
  - 23 rules the court has repealed or superseded were still served as in force, including COVID Admin. Orders 25–33, N.D.R.Civ.P. 30.1 and 82, N.D.R.Crim.P. 22, and N.D.R.Ev. 511. They now carry the court's notation.
  - Amendment: Admission to Practice R. 6, effective November 1, 2026. An applicant's qualifying MPRE score may now be up to seven years old at filing, not five.
  - Corrections to 18 more rules from the court's site.
  - N.D.R. Prof. Conduct 5.5: the court's September 11 correction.
- **Search and tools:**
  - Full-text search no longer fails on hyphenated words or section numbers (`self-represented`, `29-32.1-09`). Quoted phrases, AND/OR/NOT, parentheses and prefix `*` work as before. Affects `search_opinions`, `search_faceted`, `search_authority`, `search_ag_opinions`, `search_jeac_opinions`, and `authoring_justice_on_issue`.
  - `justice_info` reports plurality opinions as a separate count.
  - `check_draft` reports a date earlier than the first captured version of a provision as a gap in the record, not as "repealed, or enacted later."
- **Web:**
  - The lookup box resolves AG opinions, JEAC opinions, and the long "N.D. Admin. Code §" form.
  - The landing page gives citation examples for every corpus, plus connection steps for Grok.

## v3.5.3 — 2026-10-16

- **Data, these two weeks** (every batch is logged in the corpus changelog tables):
  - **Voting records:** per curiam vs. signed opinions settled under one rule (21 opinions), plus 26 pre-1997 per curiam records. Remand-pair highlights re-bound.
  - **Layout:** paragraph and layout repairs read against the slips:
    - 480 body paragraphs rejoined where a stored blank line split them mid-sentence;
    - 160 run-in `[¶N]` markers and 66 glued ones given their own paragraphs;
    - West headnote callouts dropped before the court's markers;
    - signature blocks split one signer per line;
    - stray leading tabs removed, so body lines and captions no longer render as block quotes;
    - 2023 ND 53's flattened paragraph breaks restored.
  - **Corrected re-issue:** 2026 ND 156's corrected opinion of October 12, 2026.
  - **Opinions** through **2026 ND 183**.
- **Attorney General opinions:** 2026-O-20 through 2026-O-23.
- **Court rules:** one correction to N.D. Sup. Ct. Admin. R. 58.
- **Web:**
  - Opinion front matter renders by block: caption line breaks are kept, wrapped prose is rejoined, and blank-separated caption parts render as one caption.
  - The landing page has per-tool connect instructions.
- **Server:**
  - The MCP `serverInfo.version` reports the ndlaw release.
  - There is a server-wide cap on in-flight requests.

## v3.5.2 — 2026-10-02

- **Data, this week** (every batch is logged in the corpus changelog tables):
  the North Dakota Reports print read against the stored text in rounds 8 and 9
  of **Program A** (one-word, near-word, clause, and non-citation-number passes
  across thousands of sites; print misprints recorded rather than stored, the
  court's own typos restored with registry rows); West's "Additional Syllabus by
  Editorial Staff" stripped from 357 opinions, keeping the court's own printed
  syllabus wherever West's label sat over it; the court's mixed-case author
  headings restored (3,761 headings in 3,172 opinions); court signature blocks
  restored where West's one-line concurrence stood in (112 sites); escaped and
  displaced star-page and paragraph markers reseated; voting records completed
  and corrected (`separate` labels resolved from the justices' own words, missing
  panel members restored, `justice_info` dissent counts fixed); footnote
  pinpoints resolve again (179/179); opinions through **2026 ND 171**.
- **Administrative Code:** the **October 1, 2026 supplement** — 28 amended
  sections and one new section (N.D.A.C. § 67-15-02-04.1), each as a
  point-in-time version effective 2026-10-01, plus four in-place publication
  corrections.
- **Court rules:** N.D. Sup. Ct. Admin. R. 36's September amendment re-dated to
  **September 21, 2026**, matching the court's corrected page.
- **Web:** the citation resolver (`/cite`) now finds a citation inside
  surrounding text and punctuation — `See N.D.C.C. § 16.1-08.1-05(1).` resolves
  to the section instead of returning not-found; the first citation in the text
  wins.

## v3.5.1 — 2026-09-25

- **Data, this week** (every batch is logged in the corpus changelog tables):
  the North Dakota Reports print read against the stored text in four more
  two-witness rounds (N.D. vols 46–79: 364 + 696 sites, plus hand and two-read
  lead passes); **Program A** — the cite-digit pass (131 digit corrections, 198
  print misprints recorded rather than stored) and the clause pass (314 citation
  clauses reset to the official print across 265 opinions, 189 more print
  misprints recorded, a 40-unit blind audit); the punctuation-OCR class
  (1,160+ sites), the bare-`s` section class, treatise subdivisions, and the
  re-OCR of 81 junk-layer slips (2023 ND 185 regains its lost page 24); 2025 ND
  199's February 2026 corrected re-issue; 12 N.D. 527's caption now follows the
  official volume (`State ex rel. Styles v. Beaverstad`); opinions through
  2026 ND 162, **including 2026 ND 160**, which the court's listing prints
  without a citation.
- **Release tooling:** `push-db.sh` waits up to ~17 minutes for GitHub to accept
  a just-pushed release target (the measured lag is ~11 minutes).

## v3.5.0 — 2026-09-18

- **Data, this week** (every batch is logged in the corpus changelog tables):
  the court's own captions restored on **4,933** pre-1997 West-primary opinions from
  the archive pages (`caption-restore-archive-2026-09-16`) plus 40 in 2019+ from
  the slips; West's `Attorneys and Law Firms` / `Opinion` section labels stripped
  from **12,437** opinions; the clerk's cTrack register read for every 1997+
  docket — 19 clerk-corrected opinions re-served since our scrape applied from
  the corrected PDFs and Contract 6b (`date_modified` / `modified_kind`)
  backfilled on **590** more; N.D. Reports print errata and the N.D. 1–25
  two-witness OCR rounds; the September 2026 statutes export (kratom ch. 51-38);
  N.D. Sup. Ct. Admin. R. 36 amended eff. 2026-09-16 and the N.D.R.Ct. Appendix B
  form corrected; AG opinion 2026-L-04; opinions through 2026 ND 162.
- **Web renderer: section headings centred in every era, and the letter
  sub-headings too** (JT 2026-09-18, "build both"). The Roman-numeral promotion
  (`<h3 class="section">`, centred) no longer requires a `[¶N]` marker, so
  pre-1997 opinions such as 265 N.W.2d 239 get it — the sequence gate (column 0,
  outside footnotes, strict run from I with at least two members, per writing
  segment) decides alone; a numeral glued to its page marker (`[*241] I`) now
  counts and keeps its star anchor inside the heading. Letter sub-headings
  "A", "B", "C" inside a promoted Roman section render as a centred
  `<h4 class="subsection">` under the same strictness (run from A, two members,
  never without a Roman parent). Storage untouched. Census: 591 pre-1997 and
  4,815 modern opinions carry `<h3>`; 85 + 1,409 carry `<h4>`.
- **Weekly cTrack register corrections probe** (`scripts/ctrack_corrections_probe.py`,
  `weekly_scrape.sh` stage). Re-issued opinions keep their C-Track document id, so
  the gov-link sweep never saw them; the probe refreshes the clerk's public-portal
  register for every opinion filed in the last 120 days and reports each
  `Correction - Opinion` entry not yet recorded under Contract 6b, re-reporting weekly
  until it is. `ctrack_register_sweep.sweep()` gained `refresh=` / `--refresh`; the
  reader's `classify()` is shared. Never writes the DB.
- **ndconst tripwire** (`deploy/anti-scrape/ndconst-tripwire.py`): refused POSTs to
  paths other than `doku.php` / `lib/exe/*.php` (WordPress-scanner sweeps the URL
  rewrite routes to the POST-gate) are summarised in DETAIL instead of flagged; a 301
  (the port-80 https redirect) counts as refused.
- **statutes.db promoted to the 2026-09-15 Century Code export** (special-session
  kratom chapter 51-38, 10 amended sections; chapters and cross-references rebuilt).
  See CHANGELOG-data-primarylaw.md `statutes-ingest-json-2026-09-17`.
- **Per-call tool log for the MCP server** (`ndlaw_mcp/toollog.py`). When
  `NDLAW_TOOLLOG` names a file, a FastMCP middleware appends one JSON line per
  `tools/call`: timestamp, tool name, ok/error, duration, bytes returned, MCP
  session id, client address (first `X-Forwarded-For` hop) and User-Agent —
  never the arguments or the result. A write failure is reported once and never
  fails the call. Off by default; the deploy unit turns it on with
  `LogsDirectory=ndlaw-mcp` and `deploy/logrotate-ndlaw-mcp` rotates it. It
  feeds the daily traffic report's new § 8 (calls, sessions, errors, latency and
  per-tool counts, last 24 h against the prior 14 days); § 7 adds a 14-day
  client trend from the Apache client log, with claude.ai relay traffic told
  apart from direct clients and direct clients labelled by network from the
  cron file's `REPORT_KNOWN_NETS`.

## v3.4.2 — 2026-09-11

- **Chapter citations resolve.** The two numbered codes are cited by chapter
  constantly — 5,022 opinion references and 2,914 provision cross-references
  name an N.D.C.C. chapter, `ch. 28-32` alone in 567 and 449 — and a chapter
  had no page: `/ndcc/28-32` was a 404, `lookup_authority` answered "No
  provision matching", and every chapter citation on an opinion's authorities
  list rendered as dead text. A chapter now has an index page listing its
  sections with their catchlines, its own count of the opinions construing it,
  the provisions that cross-reference it, previous/next browse in code order,
  and a sibling `/text` page carrying every section's full text. **4,934 of the
  5,110 chapter references (96.6%) now reach a page**, along with 2,911 of the
  2,914 N.D.C.C. chapter cross-references. `lookup_authority` answers a chapter
  citation with its section index rather than an error — never the text, since
  the largest chapter runs to 341 KB.
- **URLs need no new shape.** Every N.D.C.C. section number is three
  hyphen-components and every chapter two; every N.D.A.C. section is four and
  every chapter three. So `/ndcc/28-32` can only be a chapter and
  `/ndcc/28-32-46` can only be a section, and the guessable URL is the right
  one. `/ndccch28-32` and `/cite/N.D.C.C. ch. 28-32` reach the same page, and
  a leading-zero spelling (`/ndcc/09-03`, which is how the opinions cite it)
  redirects to the canonical number.
- **Chapters that left the code are answerable.** 778 N.D.C.C. chapters
  repealed whole, contribute no sections, and so were absent entirely — yet 228
  of them are still cited by name in the opinions. Each now has a page carrying
  the repealing authority (`ch. 27-20`, the Uniform Juvenile Court Act:
  "[Repealed by S.L. 2021, ch. 245, § 45]", 126 construing opinions), recovered
  from the stub the code still publishes. A chapter can leave the code six
  ways and the page says which: repealed, expired under its own sunset,
  disapproved at a referendum (ch. 15-21.3, rejected by the voters in 1989),
  held unconstitutional (ch. 15-55.1 — the page links the opinion that did it),
  reserved, or transferred. Only a chapter the corpus actually carries is
  linked, so an unresolvable citation stays plain text rather than becoming a
  broken link.

- **Citation resolution is no longer confused by a leading zero.** Three
  N.D.C.C. sections are published with a zero-padded title in their own
  citation (`§ 01-03-19`, `§ 05-02-10.1`, `§ 06-09-46.1`), so the ordinary
  spelling of a real statute resolved to nothing — `/ndcc/1-03-19` was a 404
  and `lookup_authority("N.D.C.C. § 1-03-19")` reported no such provision,
  while the padded spelling served. Both spellings now reach the section.
- **Rule pages link the rules, tables and appendices they name.** A rule refers
  to its own set in short form — "as provided by Rule 11", "the form in
  Table A" — and the reader got plain text. The citation graph could not
  supply these: jetcite writes only the cross-set edges it can attribute, so
  N.D.R.Civ.P. 81 had zero cross-reference rows despite naming Table A. The
  page's own rule set is the missing context, and the renderer is where it
  lives. **533 links across the 749 current provisions**, including the two
  cases that motivated the work: N.D.R.Civ.P. 81 → Table A and N.D.R.Ct. 3.5 →
  Appendix K. Nothing is linked unless the target provision exists, so a
  reference to a page this corpus does not carry stays plain rather than
  becoming a broken link; a reference that names its own set
  (`Rule 32(f), N.D.R.Crim.P.`) is a cross-set citation and is left alone; and
  a rule's reference to itself stays plain, since a link back to the page you
  are reading is clutter rather than navigation.

- **Multi-line block quotes render whole.** A quoted transcript, verdict
  form, or signature stack stored as one paragraph with hard line breaks
  rendered with only its first line inside the quote and the rest as body
  text. Every line now stays in the blockquote at its depth.
- **The caption prints once.** Opinions that store their caption as the
  first paragraph no longer show it twice, as heading and again as text.

### Data corrections since v3.4.1

- **The court's syllabus restored to 1,602 opinions, 1890–1979.** The N.W.2d
  text carries it under a heading with the reporter's page number glued on
  (`*1026 Syllabus by the Court.`); the ingest parser did not recognise that
  as a heading and discarded everything above the synopsis, and the synopsis
  stripper had the same flaw at its section end. Both are fixed, and the
  syllabus — about 2.6 million characters of court-authored text, with 2,409
  page markers inside it — now opens each of those opinions as the bound
  reporter prints it. Pre-1954 opinions with a stored syllabus: 6,429 of
  6,584.
- **Reporter page markers restored to 39 opinions that stored none** (185
  markers), placed at the witnessed page boundary; 4 that had landed in the
  body's restatement of a syllabus sentence were moved back into the
  syllabus with it.
- **Footnotes.** 66 footnote calls restored from a witness and 27 more from
  the page image; 18 opinions with two writings sharing one footnote section
  rebuilt per writing; 21 unpaired footnote definitions given their calls.
  Unpaired definitions corpus-wide: 1.
- **Line and word repairs in the archive-era text.** 445 words split across a
  spaced page marker rejoined (`substan[*201]tially`); 79 paragraph markers
  split from their number rejoined; 1,034 lines shattered at italic and
  citation boundaries inside one paragraph rejoined in 84 opinions (the site
  had been hiding this at render time; storage now matches); 24 shattered
  citations and detached calls in 1997–2004 repaired against the archive.
- **Vulgar fractions read from the print** — 1,500 sites across ~400
  opinions (`1/2` → `½` where the page prints the glyph), including 44 table
  cells; 36 divergences held for the print.
- **The surrogate-judge line** restored to the court's own wording in 529
  opinions on the archive's 94% agreement with the printed slip, with 11
  judges' given names West had dropped restored on two agreeing witnesses.
- **OCR two-witness gate, round 3:** 102 corrections in N.W.2d vols 147–199
  where Surya and CAP agree against the stored text.
- **OCR two-witness gate, N.D. Reports 1–25:** 404 corrections in 311 opinions
  (1890–1913). The North Dakota Reports scan is the print witness for this band;
  where the two OCR engines agreed against the stored text and the stored word
  was not a word, two independent image reads confirmed every one of 436 sites
  (0 refuted). Transposed and dropped letters (`succcessor`, `Janaury`,
  `tsetified`), garbled surnames (`Warvelk`→`Warvelle`, `Kellog`→`Kellogg`),
  a duplicated `Id.,`, a `Bl.Comm.` the reporter sets as `Blackstone Comm.`,
  and one dropped negation (21 N.D. 128: "the motion is *not* a necessary
  step"). 34 sites held where the print's form is a whole citation or the
  print carries its own error.
- **Sources:** 2,888 N.D. Reports image witnesses renamed to the CAP layout;
  57 N.D. gained a Google scan witness (112 opinions).

## v3.4.1 — 2026-09-04

- **The Constitution's paragraph structure is fixed.** 174 provisions stored
  the ndconst.org wiki's editing line-wrap rather than its paragraphs, so
  art. IV, § 13's seven paragraphs rendered as forty and `lookup_authority`
  returned the same ragged text; 1,589 stored lines are now 311 paragraphs.
  The structure comes from the upstream's own rendered page, which already
  settles it — a lone newline is nothing there, a blank line is a paragraph
  break — while every character is re-cut from the text the corpus already
  held, so the change is whitespace-only. Justification multi-space runs
  (`board  of  higher  education`) collapse in the same pass.
- **DokuWiki markup no longer appears as constitutional text.** Ten provisions
  (art. XIV §§ 1–4, art. XV §§ 1–6) opened with a `===== Section N. =====`
  wiki heading that `lookup_authority` returned as part of the section; five
  more carried `<WRAP indent>` markers, which now render as real indentation
  (art. I § 25, Marsy's Law, gains 23 paragraphs with its lettered rights
  indented; art. VIII § 6, art. X §§ 22 and 24).
- **Five new Attorney General opinions** — 2026-O-15 through 2026-O-19, all
  open records and meetings, issued August 28 and 31, 2026. AG opinions now
  number 6,758.
- **Those five also exposed, and fixed, an OCR-lineage defect.** Their PDFs are
  scans whose text layer is Acrobat's own OCR, which the pipeline could not
  distinguish from born-digital text. Read against the page images, all five
  carried errors: **2026-O-17 was missing its entire second page** (that page
  has no text layer at all, so the loss was silent), two lost their signature
  blocks, and every opinion number and cross-reference read with a digit zero
  in place of the letter O. All corrected. Extraction now identifies an OCR
  text layer from the PDF producer and flags any page that yields no text, so
  this class cannot enter the corpus unmarked again.
- **Opinions — 764 corrections across 688 opinions in 36 batches.** The
  CAP-diff guard-hold queue completed (402 of 566 sites applied, every one
  image-read); the 2020s reflow arc drained its named holds across two more
  rounds; four text-furniture classes were decided against the slip PDFs' own
  text layer (inline page numbers, LaTeX escape runs, `[.]` fragments, glued
  headings); the run-on signature-block queue closed; and the first two
  batches of a new bound-volume OCR pass landed 105 corrections in
  N.W.2d vols 56–61, each confirmed by two independent reads of the page
  image.
- **Court rules — 111 corrections**, including the September 2026 amendment
  cycle's remaining provisions, the Criminal Procedure appendix form headings
  taken from the court's own index, and Form 8's version history restored from
  two pages the court files under Form 7(a).
- **Web — rule-set index pages.** `/rules` lists every rule set with its
  provision count, and `/rule/{set}` indexes that set's rules, tables and
  appendix forms. Cross-references stored in rule text now render as links,
  and inline pipe tables render as tables.

## v3.4.0 — 2026-08-30

**Public history and release assets restart at this version.** The public
repository was deleted and recreated on 2026-08-30 after the distribution
copy was redefined on 2026-08-28 (a stripped copy of every database is what
ships; the working databases never do). Earlier release assets (v2.0.0 through
v3.3.3) carried local working-tree paths and internal batch ledgers and were
withdrawn; the full development history remains in the private dev repository.
The corpus itself is unchanged by the restart — every correction listed in
earlier entries below is in this release.

- **45 court rules the corpus never had are now served** — every rule
  whose page the court dates `01/01/0001` (N.D.R. Proc. R., N.D.R. Local Ct.
  Pr., Continuing Legal Education, Limited Practice by Law Students, most of
  the Judicial Conduct Commission rules' front and back matter, Admin. R. 4
  and 10, N.D.R.Crim.P. 40, the Crim.P. and Ev. tables of statutes, and the
  N.D.R.Ct. 8.3/8.3.1 form appendices). They carry "effective date not
  published by the court" (`effective_start` null) rather than an invented
  date; `as_of_date` lookups treat them as current for any date.
- **Six court-rules documents that the mirror had misfiled or never captured
  are now served under their own citations**: N.D.R.Civ.P. Table A (was
  stored over Rule 81's file), N.D.R.Ct. 8.3.1, N.D.R.Ct. Appendices F and K
  and Appendix A to Rule 8.9, and N.D.R.App.P. Tables (new). Rule 81's and
  Rule 8.3's headings were the misfiled documents' and are corrected. Root
  cause fixed in the scraper (page identity read from the title's leading
  designator only).
- **`search_authority` excerpts are now matched-passage snippets.** Each hit's
  `excerpt` is the passage around the matching terms, marked `>>>term<<<`
  (the `search_opinions` convention), instead of the first 280 characters of
  the provision whether or not the match was there. A hit whose only match is
  in the citation or heading returns that field marked. The key name is
  unchanged.
- **Court rules current through the September 1, 2026 cycle.** Amendments
  to N.D.R.App.P. 4 and 28 and N.D.R.Ct. 3.1, 11.2 and 8.2; N.D.R.Ct. 11.10
  is now Reliable Electronic Means Proceedings (transferred from Admin. R.
  52) and the former 11.10 is 11.11; new N.D.R.Ct. 9.2 (transferred from
  Admin. R. 16); Admin. R. 16 and 52 carry the court's transfer notation and
  status `superseded`. Point-in-time lookups (`as_of_date`) return the prior
  text before September 1.
- **Corpus full-text indexes are now derived from the shipped text.** The
  `provisions_fts` index in every primary-law DB is rebuilt from the
  distribution copy's own text at build time and verified against it
  (FTS5 `integrity-check` with content comparison) before the asset ships.
  Search results are unchanged; the index was previously carried over from
  the working database and could not be rebuilt or verified.

## v3.3.3 — 2026-08-26

- **Data — the CAP-diff sweep completed.** Two passes over the
  1953–1996 text derived from the N.W.2d edition, every applied site image-read
  against the printed page. Tier 1 (8,883 sites / 1,294 opinions): section symbols
  restored where the text had typed `s`, paragraph marks restored,
  signature-block stamps rebuilt. Tier 2 (5,248 sites / 1,647 opinions):
  keyed word errors — dropped words, wrong function words, inflection slips,
  typos, misspelled names. A correction was applied only where the reader
  ratified the independent witness word-for-word; 1,088 sites were held
  rather than guessed. Five caption-alignment slips that reached the corpus
  were reverted byte-exact the same day, and 12 corrections falling inside
  inline tables were propagated to `tables.db`.
- **Dates ruled from the print.** Murphy 1914-12-12 → 09-12 (the official
  reporter governs), Quam 1950-06-29 → 06-28, Otto's rehearing date, and
  Stark / Heart River 1953-05-25 → 05-23; a 16-row clerk-vs-print class was
  ruled KEEP after reading the bound volumes.
- **Clerk-corrected opinions now carry their own date.** New `date_modified`
  and `modified_kind` columns, 40 backfilled from the archive filed span,
  13,562 markers repaired.
- **Citations**: full graph rebuild under jetcite 2.13.0 (unresolved gap
  1,717 → 1,369), 339 parallel cites backfilled from later citing opinions,
  and 2 new N.W.3d citations recorded from the reporter for Spencer opinions.
- **First prose table in the corpus**: 2026 ND 34 ¶ 14, reconstructed from
  the slip PDF.

## v3.3.2 — 2026-08-21

- **Data**: the week's ruling-queue waves — West Synopsis residue stripped
  (911 sites, body-guarded), West-added parallel citations stripped (2,475
  sites / 780 opinions), West editorial rewrites restored to the court's
  words, nested blockquotes to print depth (35 opinions), Reporter's Notes
  reordered to print (20), space-led separators normalized (134), caption
  comma-glue (11). Caption arc completed: party/label rows regrouped (1,484
  opinions) and row geometry ruled to the slip (206 + head-span 83). OCR:
  corpus-wide JOIN/possessive repair (~900 sites) and the two-witness
  text repair (247 opinions / 715 sites). Signature-panel restorations
  (~190 opinions). G2 shatter eyeball tier drained (184 → 0).
- **Corrections pipeline**: clerk-corrected opinions now detected
  automatically — a repaired ndcourts.gov link means the Clerk replaced the
  PDF; the new weekly probe diffs the re-issued slip and files findings.
  First catch applied same-day: 2026 ND 111 (treatise-cite period) and
  2026 ND 123 (No. 20260172 caption respondent).
- **Citation graph**: full rebuild under jetcite 2.12.0.
- **Web**: footer now reports the data-refresh date and
  opinions-current-through date on every page.
- **N.D.A.C.**: 20 chapter-repeal sections applied (state-PDF-confirmed).
- Corpus: 20,105 opinions, current through 2026-08-20.

## v3.3.1 — 2026-08-14

- **Data**: block-quote restoration arc — Tier 1 (2019 zero-tab cohort) and
  archive-authorized Tier 2 slices applied; CourtListener word-order
  scrambles restored; mid-citation paragraph breaks joined under Contract
  13. CL-markdown paragraph-shatter repair began (pilot + G12 per-seam
  wave). Orphan-bracket residue drained. Caption furniture stripped with
  related-docket harvest; missing/one-line signature panels restored.
- **Citation graph**: short-form rule cites re-extracted.
- **N.D.A.C.**: db-vs-mirror sweep confirmed admincode current.

## v3.3.0 — 2026-08-10

- **Data**: header apparatus drained corpus-wide (CourtListener citation
  headers, glued caption headers, Court of Appeals headers — ~1,050
  opinions); 2020+ reflow holds released after engine gate fixes;
  mid-citation breaks joined; self-citation-edge audit closed 4 defects.
- **Citation graph**: jetcite 2.10.1 — archaic bare reporter forms
  (`16 Pac. 931`, `1 Sup. Ct. 389`) newly extracted, ~9,000 sites.
- **N.D.A.C.**: July 2026 supplement applied, including the emergency
  kratom scheduling (§ 61-13-01-03) spliced from the published chapter
  PDFs.

## v3.2.0 — 2026-08-07

- **Data**: NW2d-era syllabus gap closed — "Syllabus by the Court" restored
  to ~1,012 opinions (5,182 paragraphs) from the bound reports; table-page
  opinions ingested (corpus → 20,098); 2020+ reflow engine's first
  5,200-opinion sweep applied.
- **Statutes**: N.D.C.C. repeal modeling ratified — repealed sections carry
  a closed prior version plus an open repeal-notation version (3,506 rows),
  matching print.

## v3.1.0 — 2026-08-01

- **Web**: citation-URL interface serves **all 18 rule sets** (v3.0.x
  hardcoded six, leaving 310 rule provisions with no URL), plus a short
  URL form for every provision in all four corpora (`/ndrappp4`,
  `/ndcc12.1-20-03`, `/ndconstarti8`, `/ndac75-02-04.1-01`); 44,104 of
  44,104 provisions now resolve. `/cited` pages list every cited
  authority type, grouped, and resolve 1889-numbering constitutional
  cites through the crosswalk. Subdivision cites resolve at any depth.
- **Citation graph**: N.D. Sup. Ct. Admin. Order cites newly extracted
  (jetcite 2.7.4), incl. the COVID-19 jury-trial suspension (Order 25);
  N.D.R. Proc. R. pattern fixed; 9 Lawyer Sanctions standards re-cited
  (`1 0` → `1.0`), unblocking 258 orphaned graph citations.
- **Data**: ~90 print/PDF-verified text corrections queued since
  v3.0.1 — five inside-pool hold classes closed (atomic
  sibling-divergence, bracket/invisible/italics seams, digit-letter
  confusables) and head-pool atomic tranches 1–10 (21 opinions:
  bunched-label lists restored to N.D.C.C. § 28-32-46 and others,
  West-inserted parallels removed from quotes, deposition Q./A. blocks
  reassembled).
- **AG opinions**: 2026-L-02 and 2026-L-03 ingested (6,753 total).
- **Ops**: weekly pipeline gains AG/JEAC freshness watches and a
  figure watch (embedded images in new opinions' PDFs); update-db.sh
  learns the tables.db corpus.
- 527 tests, 102 invariants (2 new: `short_key_unique`,
  `provision_has_web_url`).

## v3.0.1 — 2026-07-30

- Deploy fix over v3.0.0: the public `pyproject.toml` had missed the
  ndcourts→ndlaw rename (caught by the cutover health probe). v3.0.0
  retracted.

## v3.0.0 — 2026-07-30

- **Citation-URL web interface** (ndlaw.org): every opinion and
  provision addressable by citation-shaped URL across all 7 corpora;
  ratified disclaimer + official-source links; renderer fixes.
- ~460 data corrections; full citation-graph rebuild (357,944 outbound
  / 126,821 inbound edges).

## v2.2.0 — 2026-07-28

Data release. No new opinions (the court filed none this cycle). The work is text
fidelity, filing dates, and the internal identifier sequence.

**Cited case names restored (439 spans, 274 opinions).** Where a reporter shortened
the name of a case the court *cites* — `State ex rel. Standish v. Nomland` printed as
`State v. Nomland`, `Bank of Park River v. Norton` as `Bank v. Norton`, `New York L.
Ins. Co. v. Fletcher` as `Insurance Co. v. Fletcher` — the court's own wording is
restored. Each restoration was confirmed twice: against a transcription of the bound
volume and against the volume's printed page itself, and applied only where both
agree. The reporter citation inside each span was never missing, so no citation
changed; what improves is the party name the court actually wrote.

Sixteen were held back rather than applied — twelve where the splice point was not
unique, four where restoring one site would have left the opinion spelling a name two
ways.

**Filing dates corrected (385).** A systematic reconciliation of every opinion's
filing date against the printed page, the reporter's own metadata, and — where they
exist — the court's published opinion page and its position in the court's own
`YYYY ND n` sequence. Agreement across the compared set rose from 97.3% to 99.6%.

The method matters for trust: no date was changed on a single source. A printed date
line and a transcription of that same line are not independent witnesses, so
corrections required a genuinely separate one — the span of dates in the surrounding
reporter volume, an independent editorial file, or, for 1997 and later, the court's
own sequence, where the opinions numbered *n−1* and *n+1* bracket the date opinion *n*
must fall in. That test reversed several corrections that the printed page alone would
have gotten wrong.

**Nine printed date errors registered rather than "fixed".** Where the volume itself
carries an impossible date — one opinion prints "Nov. 14, 2000" above a body
discussing 2007 events and its own 2007 docket number — the printed text is preserved
verbatim and the error recorded, so the served date is right without misrepresenting
what the reporter published.

**Panel membership (10 opinions).** A district judge sitting by designation —
"GEO. THOM, JR., District Judge" — had been parsed as two separate justices, giving
those opinions a six-member panel on a court that seats five. Corrected in both the
panel and the voting record.

**Internal identifiers resequenced.** The provisional `YYYY ND n` identifiers assigned
to pre-1997 opinions are ordered by filing date and reporter page; the date
corrections above moved that ordering, so the sequence was recomputed in full (3,632
identifiers). These remain provisional editorial identifiers, distinct from the
court's native neutral citations, and are marked as such.

**Citation graph rebuilt** against the corrected text: 358,215 extracted citations and
126,709 resolved links.

## v2.1.2 — 2026-07-24

Data release: nine new opinions, a panel-data correction, and continued
text-fidelity cleanup. Adds one server tool (`get_opinion_tables`) and one new
database asset (`tables.db`); all other changes ship in `opinions.db`.

**New opinions.** The nine opinions filed 2026-07-23 (**2026 ND 145–153**):
*State v. Quam*, *Wano Township v. North Dakota Public Service Commission*,
*State v. Eastgate*, *State v. Fox*, *Interest of M.W.*, *Childers v. Childers*,
*Paola v. State*, *State v. Engelking*, and *Interest of R.W.* Corpus now 19,832
opinions.

**Panel data corrected (justice names).** Restored 1,174 panel fields across
1,001 opinions where a metadata-merge bug had reverted verified panel corrections
to their raw source values — e.g. Justice Mary Muehlen Maring reverting to the OCR
typo "Making", with her middle name splitting into a phantom panel member. The
merge write-guard now protects panel membership and voting records, so the
reversion cannot recur.

**Leaked page numbers removed (mid-paragraph).** 2,101 running PDF page numbers
stranded inside paragraphs by the text-extraction era — the complement to last
release's clean-boundary sweep — removed from 431 opinions, with the split
sentences rejoined. Each removal is gated on the court PDF (the number must equal
that page's sequential number *and* sit at that page's text boundary), so footnote
markers and citation digits are never touched. (First observed in *State v.
Boger*, 2021 ND 152.)

**Wrapped citations rejoined.** 256 neutral-cite years and reporter volumes that
extraction had stranded on their own line (`Varty v. Varty, / 2019 / ND 49` →
`2019 ND 49`; `… Ins. Co., / 256 / F.3d 587` → `256 F.3d 587`) merged back into
the citation. Whitespace-only — the opinion token streams are unchanged.

**Numeric tables reconstructed, plus a new tool.** 34 tables across 15 opinions
that flat extraction had linearized into one-value-per-line runs were rebuilt as
aligned fixed-width blocks in the opinion text. A new **`get_opinion_tables`**
tool serves them as structured data (markdown / HTML / cells) from the new
**`tables.db`** release asset.

## v2.1.1 — 2026-07-23

Data-correction release. No server-code changes; every correction ships in the
database assets (`opinions.db`).

**Citation graph fully reconciled.** 604 citation edges adjudicated across the
citation-reconcile and antecedent-witness review queues — nearly all confirmed,
with a handful re-pointed to the correct target and a few false cross-state
edges (shared reporter page) suppressed. The manual review queues are now empty.

**Text-flow cleanup.**
- 2,112 leaked PDF page numbers removed from 474 opinions (each a page number
  glued onto the following page's first line by the text-extraction era);
  genuine footnotes preserved.
- 1,543 PDF-aligned mid-sentence page-break gaps rejoined (whitespace-only; the
  opinion token streams are unchanged).

**Footnote recovery (Phase 2c).** Recovered footnote numbers and de-garbled/
de-interleaved footnotes in a set of 1978–2014 opinions, all verified against
the court PDFs and West reporter sources (e.g. 1999 ND 143's 23 footnotes,
2014 ND 197's dissent footnote and microgram OCR fixes).

**`[[Image here]]` restorations complete.** Closed the last 36 image-extraction
placeholders across 24 opinions — dropped section headings, omission-asterisk
rows, a legal land description, four numeric caseload tables (verified
cell-by-cell), and a footnote whose content the court's own PDF prints as
"[IMAGES IN ORIGINAL OPINION NOT REPRODUCED HERE.]". Every restoration is
court-PDF-verified; zero placeholders remain corpus-wide.

## v2.1.0 — 2026-07-22

Research-tools + citation-graph release, and the first release serving the
free public endpoint at **https://ndlaw.org/mcp** (no account required).

**New server tools:**
- **`get_notes_of_decisions`** — an annotated "Notes of Decisions" view of a
  provision: every citing opinion with its citing sentences (¶ pinpoints),
  subsection outline, and depth-of-treatment signals.
- **`check_draft`** — one-call cite-check of a draft opinion or brief:
  citation/quotation verification, citator pass, authority currency.
- **`get_provision_xrefs`** — the provision-to-provision cross-reference
  graph (what a provision cites and everything that cites it, across
  corpora).

**Citation graph (opinions + AG databases):**
- **Pre-1981 constitution cites captured.** 1,747 old-numbering (1889
  sequential) N.D. Const. cites extracted across the opinions corpus and 521
  across the Attorney General corpus. Constitution lookups now union these
  era-gated through the renumbering crosswalk: e.g. art. X, § 18 surfaces
  its § 185 anti-gift-clause line back to the 1890s (43 court opinions and
  132 AG opinions, up from 11/86); art. VI, § 5 correctly excludes pre-1976
  § 89 cites (a different provision before the judicial article).
  Old-form citations are labeled `cited_as` in results.
- ndcourts.gov opinion links repaired and backfilled (44 URLs; dead
  document-ids from court PDF re-uploads re-resolved).

**Public deployment (deploy/):**
- Apache vhost, fail2ban rate-limit jails, systemd resource caps, and
  landing page for an unauthenticated public endpoint; the server now
  advertises rate-limit etiquette to connected LLM clients when
  `NDCOURTS_RATE_NOTE=1`.

## v2.0.1 — 2026-07-20

Constitution corpus + server feature release; the other database assets are
rebuilt from the same validated data as v2.0.0.

**Server (constitution corpus):**
- **1889↔1981 renumbering bridged.** `lookup_authority` now follows the
  official 1981 disposition tables (NDCC Replacement Vol. 13): a modern
  article/§ cite at a pre-1981 date returns its original-section predecessor;
  an original §-cite or amendment-article cite at a post-1981 date returns its
  modern successor — each with provenance fields and a source note. Lookups
  that would land past a wholesale article replacement (art. VII 1982,
  art. IV 1986, art. V 1997) carry an explicit caveat instead of implying
  content continuity.
- **One amendment chronology per provision.** `get_authority_history` merges
  the pre-1981 (session-law) and post-1981 chronologies across the renumbering
  seam, deduplicated per measure, each event tagged with the numbering it was
  recorded under; a `reorganization` block lists renumbered-from/to.

**Constitution database:**
- 1981-era coverage completed: pre-1982 article VII (§§ 1–9), and the
  repealed art. V § 14 / art. IV § 26 added as dated provisions.
- The June 2026 single-subject amendment (Constitutional Measure No. 1)
  applied: art. III § 9 and art. IV § 16 current text effective 2026-07-09,
  with the prior versions preserved.
- Amendment-series corrections against official sources: the four 1976
  measures renumbered to the official enumeration; the first amendment
  identified per the official lists (1894); several effective dates and
  events corrected (art. XVI, art. II § 2, the never-operative 1980 § 173
  amendment recorded as an event).
- Text fix: art. XIII § 4 had stray wiki markup from an upstream source;
  corrected against the official print.
- Validation: the full live constitution (arts. I–XVI + transition schedule)
  verified section-by-section against the official annotated apparatus, and
  the amendment series audited against the official 1961/1973 Blue Book
  notes and the 1981 disposition tables.

**Deploy:** `update-db.sh` now also fetches `jeac_opinions.db` and
`figures.db`, so those tools work on auto-updating servers.

## v2.0.0 — 2026-07-19 — minimal public repository

First release of the minimal public repository: a clean, serve-only runtime and
deployment, distributed separately from the development pipeline. Ships the
validated corpus as release assets —

- **Opinions** (`opinions.db`): ~19,800 North Dakota Supreme Court and Court of
  Appeals opinions, 1889–present, with the bidirectional citation graph.
- **Primary law**: the North Dakota Constitution (point-in-time), N.D.C.C.
  statutes, court rules, and Administrative Code.
- **Attorney General opinions** (`ag_opinions.db`) and **Judicial Ethics
  Advisory Committee opinions** (`jeac_opinions.db`).
- **Reproduced figures** (`figures.db`).

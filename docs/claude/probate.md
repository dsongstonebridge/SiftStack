# Tulsa probate pipeline reference (moved out of CLAUDE.md)

Moved word for word from CLAUDE.md on 2026-12-09 so it stops loading into every session. New dated status notes for this topic go here, not in CLAUDE.md.

## Tulsa Probate Pipeline (OSCN) — BUILT, FIRST LIVE RUN 2026-09-11

**Status: first live run 2026-09-11 — 2 records (PB-2026-0760 Ross,
PB-2026-0761 Johnson), $0.46 all in, every number verified tagged.** It exposed
four pipeline bugs, all fixed the same day — see "Lessons from the first live
run" below.

### What exists

| Piece | Where | State |
|---|---|---|
| `probate-info-extraction` skill | `~/.claude/skills/probate-info-extraction/` | 41 columns, one row per PROPERTY |
| Buy box | `src/buy_box.py` | single-family at minimum; gates BEFORE creation |
| Human check step | `src/batch_review.py` | BLOCK / WARN / EXCLUDE |
| Assessor over plain HTTP | `tulsa_assessor.search_assessor()`, `get_parcel_situs()`, `get_parcel_improvements()` | no Playwright |
| Assessor **owner mailing address** | Info page, regex `Owner Mailing Address</th>\s*<td...>` | spot-check tool, not a pipeline step |
| Probate Notes / Message Board | `_PROBATE_SECTIONS`, `_NOTES_SECTION_SETS`, `_signing_chain_block()` | signing chain + mailing address |
| Trace at the person's address | `resolve_subjects()` -> `trace_*` | probate never falls back to the property |
| Repeat-PR dedupe | `tracerfy_source()` | billed once, credited to every record |
| **The chain** | `_create_records_for_batch()` | enrich -> buy box -> review, all before creation; STOP-AND-ASK gates per ROW, not the whole batch |
| Probate columns into the trace | `main._trace_row()` | SIGNING CHAIN + relationship survive both paths |
| Relationship phone tag | `relationship_tag()`, `_primary_relationship_tag()` | heir's numbers: Daughter/Son/Wife/Husband/Grandchild, else Relative |
| PR + title holder on the board | `Title Holder of Record` column, `_signing_chain_block()` | PR as the filing names them; assessor owner of record, flagged when it is not the decedent |
| Trust-name search + LOCCAT | `main._trust_name_search()`, `src/tulsa_loccat.py` | trust searched BEFORE the decedent's own name |
| Treasurer true-negative fallback | `main._treasurer_true_negative_check()`, `src/tulsa_treasurer.py` | runs only when the Assessor found nothing; never trusts a name-only hit |

**The skill's column list and `_PROBATE_SECTIONS` must stay in sync.** A field
in one and not the other is extracted and then silently dropped — same trap as
the petition version.

### Two addresses, never confused

- **Property address** on the CRM record = the **decedent's house**. That is the
  thing being bought, and it is the whole point of the pipeline.
- **Mailing address** = the **PR's or heir's own address**. Used for skip
  tracing and mail only.

For probate the mailing address must **never** fall back to the property — the
PR rarely lives in the decedent's house (on one real case a grandchild did).
Foreclosure keeps the property fallback, since the owner usually lives there.
Both appear in the Message Board, labelled, with a "do NOT mail there" line when
they differ.

### Buy box (2026-09-04)

**Single-family homes at minimum**: must have a structure, must be residential.
Runs on the extracted sheet BEFORE creation, because
**`skip-trace --create` writes to the CRM whether or not `--commit` is passed** —
the dry-run gate protects spend, not the CRM. Fails OPEN on missing data.
Rejections are reported, never silently dropped.

**Second gate, after enrichment (`src/post_enrich_gate.py`, 2026-09-25).** The
user does not buy a property that is **MLS-listed, under 15% equity, or sold
within the last 2 years** (3 until 2026-09-25). Those facts come from DataSift itself
(`mls`, `equity_percent`, `last_sold` — populated at create time), so this runs
in `_create_records_for_batch()` after `upload_to_datasift()` and before any
trace: failures are DELETED from the CRM, dropped from the uuid map, never
traced, and reported under `FAILS THE BUY RULES AFTER ENRICHMENT`. Fails open on
missing data. Never deletes a record whose owner already has phones (a
pre-existing, worked record) — that one is only held out of the trace. `mls`
was validated with a positive control (2441 S Norwood Ave read `"Listed"`,
off-market reads `"Off Market"`). Equity is a snapshot: one record went
14.81% -> 36.35% between enrichments. Not applied on the trace-only
(`skip-trace` without `--create`) path.

**Not enforced, and do not imply otherwise: single-family vs duplex.**
`AcctType` reads "Residential" for both and the assessor's structure detail is
client-side from an unexposed endpoint. A duplex passes.

### Empty lots

Bare land never reaches the CRM but is **reported every run** under its own
banner. Detection is the assessor's verbatim `"This property has no
improvements"` — verified 8/8. A parcel can have a street address and still be
vacant, so check improvements directly rather than inferring from the address.
Parcels with no county-assigned address ride on the estate's addressed record
via `additional_parcels`; a parcel number is not an address.

### Cost — do not quote the dry run's total

Tracerfy (~$0.02/record) and DataSift (~$0.12/owner) are per-RECORD and
predictable. **Trestle is per unique NUMBER** and numbers-per-record swings
(4.8 then 6.4 on consecutive real batches). The dry run's Trestle line reads
~$0.00 because no trace has run. Budget **$0.21-0.26/record**, quote Trestle as
a range, and speak up when the `BILLED: TrestleIQ scoring N unique number(s)`
line implies more than was approved.

Everything below was established live against real Tulsa cases, with controls —
not inferred from docs.

### The data source: OSCN carries the whole thing

The old "OSCN probate is too thin" note was true only of the **results page**.
Docket **detail** pages link full imaged PDFs, free and public.

- **8 of 8** sampled Tulsa PB cases have imaged documents (6-14 docs each).
- PDFs are **scanned, no text layer** — same as the foreclosure petitions, so the
  existing `image_utils.ocr_page` 300dpi / psm 4 path applies unchanged.
- `Results.aspx` (discovery) has **no Turnstile**. Detail + document pages **do**,
  firing after ~12 requests. A challenge is **HTTP 201, ~2,357 bytes** — NOT an
  error and NOT an empty docket. Misreading those as empty once produced a
  confident "only 1 of 8 cases has documents," which was wrong by 8x.
- 2Captcha solves it over **plain HTTP** (no Playwright): `method=turnstile`,
  post back `cf-turnstile-response` **plus the page's hidden `source_uri`**.
  **~$0.00145/solve, and one solve covers a whole batch** — a later 4-PDF run
  used 0 solves on the warm session. The charge posts LATE, so compare balances
  across runs, not within one.

### What each document gives, and when

| Document | Lag | Present | Carries |
|---|---|---|---|
| **Petition** | **day 0** | 8/8 | heirs + relationships + **mailing addresses**, marital status, children, and the sworn *"owned an interest in real property located in Tulsa County"* |
| Order Appointing PR | +20-27d | 5/8 | the **court-adjudicated** heir list (stronger than the petition's claim); often where the **PR's own address** appears |
| Letters issued | +20-41d | 6/8 | PR authority confirmed |
| General Inventory | +41d | 3/8 | legal descriptions — **waivable by court order, never gate on it** |

Nothing you need is late: the Petition is day 0 and carries the first-to-market
payload. Treat the Inventory as optional enrichment.

### Finding the property (the part that used to be the blocker)

**Resolved.** `assessor.tulsacounty.org/Property/Search?terms={terms}&filterTag=null`
returns results as an embedded **DevExpress dxDataGrid JSON `dataSource`**, not an
HTML table — a `<table>` parse finds zero rows on a page holding thousands of
records. Parse it over plain `requests`; `tulsa_assessor.py` drives this with
Playwright and does not need to.

- Several `"data":[` arrays exist; take the one whose next few KB contain `AccountNo`.
- It is **JavaScript, not JSON** — `new Date(1, 0, 1)` literals must be replaced
  before `json.loads`.
- Subdivision names **are** searchable, so the Inventory's legal description works
  both as a query and as free corroboration.
- **Always run a gibberish control** (`ZZZQQQ NOTAREAL` -> 0) before trusting a
  negative. Unlike DataSift's ignored `search=` param, this endpoint really filters.

**THE TRAP — search the ROOT owner, not the decedent.** On a chain-of-deaths
probate the decedent held only an *undivided interest* in an undistributed parent
estate, so title never moved to them and the assessor returns a **true zero**.
`FULTON, ALFRED` -> 0 records; his father `FULTON, JOHNNIE SR` -> the property.
**A zero on the decedent is not evidence of no real property.** Search the
surviving spouse, the PR, and any earlier-deceased relative in the heir list.
This is the `probate-property-finder` skill's Tier 2, and on these cases it is the
primary path, not a fallback. Trust-held property appears as
`LAST, FIRST C/O LAST, FIRST REV LIVING TRUST`.

Tells that an upstream estate exists: `"an UNDIVIDED interest in"` in the
Inventory, heirs marked `Now Deceased/Child` in the Order, and **multiple probates
filed the same day by the same PR with the same surname** — that is one family
clearing a title chain, i.e. **one property investigation, not N leads**.

**Confidence:** the skill's token-overlap formula scores a trust-held match ~0.33
(LOW) because the trust name inflates the owner string. **Weight cross-source
agreement above token overlap** — the Inventory's `Lot 36, Block 3, SUBURBAN ACRES`
matching the assessor's `SubdivisionName` `SUBURBAN ACRES AMD` is the real signal.

### Who becomes the Owner / trace subject

**PR first, but only if we have their mailing address; otherwise the first listed
heir** (user's rule, 2026-09-02). Tracing a name with no address is useless, and
the filing usually hands us an heir whose address IS listed. The PR's address is
often absent from the petition (only the law firm's appears) but shows up in the
Order's heir table when the PR is also an heir.

Still true: **the decedent is NEVER the Owner**, and Enrich Owners / Swap Owners
stay **OFF** or DataSift will "correct" the PR back to the deceased owner of
record. Trace **one** subject per record; heirs are **captured free** from the
filing, never traced up front. A repeat PR across cases means **dedupe the trace
subject** or you bill the same person N times.

### Reference case

**Fulton — PB-2026-587/588/589** is the worked end-to-end example and the
regression case for any probate work. Johnnie Fulton Sr. (d. 2019) is the root
owner; two of his children died after him holding shares; his daughter **Jennifer
G. Faulk (2240 W. Newton Apt #A, Tulsa OK 74127)** is PR on all three. Property:
**4503 N Iroquois Ave, Tulsa OK 74106** (`R40800021305520`), plus an UNPLATTED
metes-and-bounds parcel (`R90328032815610`) with no street address. A
grandchild-heir lives in the estate property. Artifacts in
`output/probate_discovery/`.

### Lessons from the first live run (2026-09-11)

Fixed the same day. Offline tests: `tests/test_probate_pipeline_fixes.py` (25,
all mocked — nothing billed), plus a read-only check against the live CRM.

1. **DataSift's skip trace took ~11 minutes; the pipeline waited 5.** It then
   scored, tagged and posted without DataSift's numbers, and told Rhonda
   Thomas's Message Board "no numbers returned" minutes before DataSift filled
   it with two. The job IS observable: `GET /api/internal/activity/?type=skip_trace`
   (`status` processing -> complete; `meta.final_cost` is the real charge; the
   endpoint ignores `ordering`, so `list_skip_trace_jobs()` reads every page and
   sorts). `datasift_source()` now waits on the job for up to 30 minutes, and a
   job still running at the deadline marks its records `datasift_pending`, so
   the board says "still processing" instead of "no numbers returned".
2. **`set_phone_tags()` silently applied nothing to 7 of 7 numbers** (4 of 77 on
   2026-09-04). `writeback()` now goes through `apply_phone_tags_verified()`:
   send, read back, re-send ONCE to numbers whose tag list is genuinely empty,
   never to a partly-tagged one.
3. **Probate phone numbers carry the heir's relationship** (user rule). The
   traced heir/PR's numbers get the relationship the filing states, mapped onto
   the EXISTING phone tags — Daughter, Son, Wife, Husband, Grandchild — and
   anything else becomes `Relative`. Do not create Niece/Nephew tags; the user
   will. Only numbers a trace found (never Pre-existing), and only when the
   owner is the filing's Decision Maker. Foreclosure owners still get source +
   tier only.
4. **The 300s `wait_for_properties` stall was a dropped trailing directional.**
   Sent `4529 E Xyler St N`, stored `4529 E Xyler St`: the newest-50 scan never
   matched the brand-new record, and the fallback then logged it
   "pre-existing" — a guess, on the single newest record in the CRM. The scan
   now matches through a dropped directional when it is unique on both sides.
   Re-checked live: 1.3s.

Also fixed: **both trace paths passed only street/city/first/last into
`run_pipeline()`, so the Message Board's SIGNING CHAIN block had never been
posted on a live run.** `main._trace_row()` now carries the probate columns on
both paths.

**Running the billed step (2026-10-05): same command, add `--commit`.** The
`--create` dry run creates the records and posts their notes and Message Board,
and records each input row in `output/.created_rows.json` (`src/created_rows.py`,
keyed on the row's case number(s), else street + last name, read BEFORE any
lookup rewrites it). Re-running the same `--create` command with `--commit`
skips those rows (no re-create, no second notes or board) and traces them, with
every gate already applied: Owner Alive = No and post-enrichment-gate rows stay
untraced, co-borrower columns survive. Rows held for review are NOT recorded,
so a re-run after marking them Property Confirmed = Yes creates them. A new row
added to the same file is created normally. `--recreate` ignores the ledger for
one run. Tests: `tests/test_created_rows.py`. **Batches created before
2026-10-05 are not in the ledger**: for those, still run the billed half
trace-only from `output/datasift_ready_probate_<date>.csv` (CSV only, never the
`.xlsx`).

**Common names defeat the decedent search.** "Tina Johnson" returned a 26-way
tie at 0.67. The Johnson house was found by searching the creditor LLC named in
the petition and matching it to the heir's listed address. A lease-to-own
leaves title with the seller, and the buy box does not check who holds title.

### STOP AND ASK — calibrated 2026-09-14 (video walkthrough of real cases)

The 2026-09-11 rule ("stop on anything not straightforward") was correctly
motivated but wrongly coded: `batch_review.py` originally BLOCKed unless the
**decedent's own name** was the assessor's title holder — which would have
false-positive-blocked Bitson (below), a genuinely clean case. The user
recorded a Loom walkthrough of three real Tulsa cases
(`Downloads/Finding Probate Property Addresses in Tulsa.srt`) that recalibrated
the rule against real ownership patterns, not guessed ones:

- **Chu — messy.** Probate says nothing about real property. Living spouse
  Christopher lives at 7508 S Granite, but the assessor shows **Lydia Chiu**
  (the adult daughter) as owner — and the sales history shows Christopher
  quit-claimed it to her for $0 in 2022. *(Note: the family's real surname is
  **Chiu**, not "Chu" — Loom's auto-caption misheard it; verified live against
  the actual parcel, account `R27805831030640`.)* Flagged for review: an
  ownership transfer connected to the estate, not merely "hard to find."
- **Malick — clean, despite heavy digging.** No living spouse, no address in
  the probate. Decedent-name search with "Sr." fails; dropping the suffix
  finds it; cross-checked against the Tulsa County Clerk's LOCAT land-records
  tool as a second, independent source. Lands on a single, unambiguous owner
  (the decedent) with nothing surprising in the history — clean, just several
  search attempts.
- **Bitson — clean, despite title never being in the decedent's name.**
  Probate states *personal property only*. Living spouse D'Angelo is an
  heir/PR; checking HIS address (independent of what the probate claims about
  real/personal property) finds he is the assessor's owner, inherited ~2 years
  prior. No surprising history — clean.

**The corrected rule, built and tested (`tests/test_probate_review_stop.py`,
`tests/test_probate_message_board.py`):**

1. **Always check a living spouse's own address first** (`main._living_spouse_address()`),
   regardless of what "Real Property Stated" says — Bitson's probate said
   personal property only; the check is what surfaced the house anyway.
2. **Clean title holder = decedent, decedent's own trust, OR any named
   PR/heir** — not just the decedent's own name. This is what makes Bitson
   pass.
3. **New capability: sales-history lookup.**
   **Owner mailing address (2026-09-24).** The county's mailing address — where
   the tax bill physically goes, i.e. the authoritative absentee signal — is on
   the **Info** page (`ASSESSOR_INFO_URL_HTTP`, already used for improvements
   and sales history), matched by
   `r'Owner Mailing Address\s*</th>\s*<td[^>]*>(.*?)</td>'` and split on `<br>`.
   It is NOT on the search endpoint, whose `AccountMapDetails.OwnerAddress1`
   etc. come back null and whose `Owners` array is empty — that dead end is
   what made it look unavailable. **Match by PROPERTY ADDRESS, not owner name**:
   that took coverage from 11/28 to 27/28 on a real batch. Fall back to
   `"<Last>, <First>"` then `"<Last>"`, since the two strategies match
   different subsets. **Comparison must drop directionals and ordinal
   suffixes** or format variants read as false "different" (county
   `9921 E 114 PL` vs our `9921 East 114th Place South` is the same parcel).
   The endpoint 503s under load — retry with backoff, ~3s between records.
   **Kept as a SPOT-CHECK tool, not a pipeline step** (too slow, rate-limited);
   DataSift's owner enrichment supplies the mailing address in the pipeline.
   Result on the 2026-09-22 batch: 26 of 27 genuinely owner-occupied, one real
   absentee (Tipton -> `PO BOX 195`).

   `tulsa_assessor.get_parcel_sales_history()` parses the Assessor's real
   server-rendered "Sales/Documents" `<table>` (Grantor/Grantee/Sale
   Price/Deed Type/Document Number) — did not exist before this date. Scope to
   the "desktop" table only; the page repeats the same rows in a "mobile" div
   with different markup, which double-counts if both are parsed.
4. **Insider-transfer detection overrides an otherwise-clean title match.**
   `main._check_insider_transfer()` flags when the sales history's Grantor on
   the most recent sale matches the decedent/PR/an heir — **even when the
   current title holder is itself a named party** (this is the piece that
   closes the Chu/Chiu gap: Lydia could easily be a named heir on some other
   estate and still not make the transfer itself ordinary). Rendered on the
   SIGNING CHAIN Message Board block as `CAUTION - transfer connected to this
   estate: ...`. Free, read-only; only ever sets a field, `batch_review.py`
   decides what to do with it.
5. Downgrades to a `WARN` (not a `BLOCK`) once a human sets the sheet's
   `Property Confirmed` column to `Yes` — never inferred, set only by the user
   after reviewing the evidence shown.

### Trust-name search + LOCCAT (2026-09-15, second video walkthrough)

A follow-up video ("Tulsa Probate Home Ownership True Negatives") walked three cases where the
decedent turns out to have owned no real property at all (Scott, Coleman, Pruitt) — worked through
to distinguish a genuine "true negative" from a search that just gave up too early. Two real
capabilities came out of it:

1. **Search a named trust FIRST, before the decedent's own name.** A will stating "everything I
   own is in the X Revocable Trust" means the decedent's own name will never match a trust-titled
   parcel — searching it anyway (as the old order did) just wastes a step before falling through.
   New `Trust Name` extraction field; `main._trust_name_search()` tries the Assessor (full name,
   then the DTD/DATED-stripped variant), and only if that misses, falls back to `tulsa_loccat`
   (below). Runs before even the living-spouse-address check, since trust presence is the
   strongest signal when the will states one.
2. **New module: `src/tulsa_loccat.py`**, wrapping the Tulsa County Clerk's LOCCAT tool
   (`ais-usc-tulsacounty-web.azurewebsites.net`) — plain HTTP, no browser, no auth. Found by
   reading its page's own unminified JS (`/Scripts/map/map.js`) rather than guessing at its Mapbox
   map UI, the same discipline that cracked the Assessor's sales-history table. Two endpoints:
   - `search_parcel()` -> `POST /api/Parcels/Search` (owner/parcel/address/section-township-range)
     — TIGHT matching, verified: `KAISER,LARRY` returns exactly the one real hit. A second,
     complementary source to the Assessor's own search.
   - `search_advanced()` -> `POST /api/Parcels/SearchAdvanced` (document search by
     grantor/grantee, or subdivision/lot/block) — **the only source in this codebase that can find
     a trust by name without already knowing a parcel.** Its matching is **LOOSE, confirmed live**:
     `L & S GROUP LLC` returned **1,315** raw results (OR-matching on filler words like
     "GROUP"/"LLC"). This is the exact false-hit gotcha the video called out by hand ("Patricia
     Pruitt" surfacing "Patricia... Party" as a "hit"). Fixed and tested: `verified_hits()` filters
     to records whose GRANTOR/GRANTEE is a genuine normalized-substring match — token-overlap
     ("≥ 2 shared words") was tried first and is WRONG for entity names, since it let 1,153 of
     those 1,315 false hits through. **Never call `search_advanced()` and trust the raw result —
     always go through `verified_hits()`.**

   Live validation, not just synthetic tests: the corrected matching finds the exact real Johnson
   transaction (document `2014002906`, Larry Kaiser → L&S Group) that the sales-history lookup
   also found independently, and confirms L&S Group LLC holds **12** Tulsa County parcels —
   matching a fact already on record in this file from the original Johnson incident.

### Tulsa County Treasurer — true-negative fallback + per-row STOP-AND-ASK (2026-09-15, third video)

A third video ("Using Tulsa County Treasurer for Probate Properties") pointed at adapting the
downloaded `probate-property-finder` skill's Tier 1 (name search) / Tier 2 (executor family
search) / Tier 3 (people search) for Tulsa specifically — its Knox County TN tiers don't apply
directly, but Tier 1 led to checking whether Tulsa County has an equivalent, and it does: the
County **Treasurer**, not just the Assessor.

**New module: `src/tulsa_treasurer.py`**, wrapping `oktaxrolls.com` (Tulsa County Treasurer) —
plain HTTP, no login, no Playwright. Found the real name-search route by reading the site's own
`custom_data_table.js` rather than guessing: `POST /searchResult/Tulsa/owner_name` with
`first_name`/`last_name`/`business_owner_name` query params genuinely filters (gibberish control →
0 rows) — the DataTables global `search[value]` parameter on this site's OTHER endpoint
(`/searchResult/Tulsa/amount`, already used by `tulsa_tax_delinquent.py`) is silently ignored, the
same trap as DataSift's `search=` param elsewhere in this codebase; caught by testing a real name
against gibberish before trusting either.

- `search_owner_name()` — searches all years by default (the site's own "All Years" default).
  Live-tested against the Fulton reference case (Johnnie Fulton Sr., PB-2026-587/588/589):
  found **FIVE** real-estate parcels, not the two already on record from the Assessor-only
  investigation. Two were previously known (`40800-02-13-05520` = the reference property at 4503 N
  Iroquois Ave; `90328-03-28-15610` = the known unplatted parcel). **Three more
  (`02575-02-24-00480`, `06100-02-26-00100`, `11225-02-24-03090`) were never found by the
  Assessor-only search at all** — concrete proof this is a genuinely independent second source, not
  a slower path to the same answer.
- `get_owner_history()` — the site's own "History" button (real link is `owner_history/Tulsa`, not
  `history/Tulsa` — caught a self-inflicted false 404 from chopping the `owner_` prefix off via a
  sloppy regex before re-verifying against the raw HTML). Parses a real server-rendered
  `<table class="table-tax-data">`: who paid the tax, per year, for a parcel's lineage. This is a
  second, independent chain-of-title signal from the Assessor's deed-based sales history — tax
  *payer* history, not deed *grantor/grantee* history.
- **COMMON-NAME COLLISION IS REAL, confirmed live (user-flagged 2026-09-15):** searching a name
  recalled from an earlier true-negative case ("COLEMAN, ELIZABETH") returned a real, direct hit on
  an actual parcel, with nothing to say whether it was the same Elizabeth Coleman or a different
  person sharing a common name — the same trap already on record for the Assessor ("Tina Johnson",
  26-way tie at 0.67). **A name-only hit here is never trusted.** `address_corroborates()` requires
  an exact house-number match plus a shared street-name word against an address already known from
  the filing before a hit counts as anything.

**Role: fallback corroboration, not a replacement for the Assessor** — the video's own framing:
*"Do we need it if the assessor has already verified? No, of course not. But if the assessor
hasn't, then it could be very helpful."* `main._treasurer_true_negative_check()` runs ONLY when the
Assessor found nothing for anyone named in the filing (decedent, PR, every heir) — it searches the
same candidates on the Treasurer, requires `address_corroborates()` before accepting any hit, and
for a hit under an heir's/PR's own name additionally requires the decedent to appear in that
parcel's own tax-payer history (`history_contains_name()`) — otherwise it's presumed to be the
heir's own unrelated property, not an inheritance (the Coleman/Lewis case the video walked through:
Lewis Coleman had a real hit, but it was his own pre-existing property; the decedent never once
appears in that parcel's payer history).

**A corroborated finding writes the SAME fields an Assessor hit would** (Property Street/City,
Parcel ID, Title Holder of Record) — not just an informational note. This was a real bug caught by
writing the test before trusting the feature: the first version only set a side-field
(`Treasurer Check`), which meant the discovery was invisible to the rest of the pipeline —
`check_buy_box()`'s "no property address could be resolved" rule excludes any row with no Property
Street *before* `batch_review.py`'s STOP-AND-ASK section ever runs on it, so the note would sit on
a row that had already been thrown out. Fixed to populate the real fields, so a Treasurer discovery
flows into the *same*, already-tested title-holder check as an Assessor hit, rather than needing
(or getting) a separate code path.

**STOP-AND-ASK IS PER-ROW, NOT PER-BATCH (user, 2026-09-15):** *"I don't want the stop and ask
properties to slow down the work on the easy ones... the tougher ones can be saved for my manual
review last while the easy ones are running."* Before this, ANY row with a BLOCK finding halted
`_create_records_for_batch()` for the ENTIRE batch — one messy case held up every clean one behind
it. `_create_records_for_batch()` now partitions rows by whether they actually earned a BLOCK: the
clean rows proceed to creation in the same run, and only the flagged rows are held back (reported
in the review sheet) for a later manual pass. Mirrors how `apply_buy_box()` already splits
kept/rejected rows rather than failing the whole batch on one exclusion.

### Known gaps

1. ~~`--create` is not safe to re-run~~ **Fixed 2026-10-05** — see "Running
   the billed step" above. The plain trace-only path (no `--create`) still
   applies no gates.
2. Multi-parcel estates: parcels with no situs address ride on the addressed
   record as `additional_parcels`; `output/probate_template_SAMPLE.csv` still
   wrongly assumes one row per case.
3. Single-family vs duplex is not detectable from free data (see above).
4. `Signing Chain Count` / `Heirs Living` are still not computed — the Message
   Board's SIGNING CHAIN block carries the heir count and who can sign instead.
5. ~~No buy-box check for who holds title (lease-to-own, contract for
   deed).~~ **Addressed 2026-09-14** — not in the buy box, but in
   `batch_review.py`'s stop-and-ask rule (see above), which blocks on both an
   unconfirmed title holder and a transfer connected to the estate.
6. The native property fields `personal_representative` / `probate_open_date`
   stay empty — the pipeline sends them as custom fields this account does not
   have ("unknown custom field").
7. The insider-transfer name match (`main._names_overlap()`, >= 2 shared name
   tokens) and the "living spouse" signal (`PR Relationship`/`Marital Status`
   containing spouse/wife/husband/widow) are both first-pass heuristics from
   two real cases — not yet stress-tested against a wider batch.

### `--create` WRITES TO THE CRM WITHOUT `--commit`

`_create_records_for_batch()` runs in `_run_skip_trace()` **before** `dry` is
computed, and calls `upload_to_datasift()` unconditionally. **The dry-run
gate protects spend, not the CRM.** Any trial of `skip-trace --create` puts real
records in DataSift — which is exactly why the buy box and `batch_review.py` run
on the extracted sheet, before creation, rather than as a post-upload cleanup.


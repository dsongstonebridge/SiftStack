# DataSift reference (moved out of CLAUDE.md)

Moved word for word from CLAUDE.md on 2026-12-09 so it stops loading into every session. New dated status notes for this topic go here, not in CLAUDE.md.

## Knox First-to-Market Pull + DataSift API Upload (build 1.0.36, 2026-08)

`src/knox_ftm_pull.py` collects every Knox FTM source that carries a property address, enriches against SiftMap, applies the buy box, and writes an upload CSV. `src/datasift_api_upload.py` pushes it into DataSift entirely over the API. `src/knox_lien_resolve.py` turns lien debtors into parcels. `src/datasift_schema_setup.py` creates the custom fields, select options and lists (idempotent, dry-run by default).

```bash
python src/knox_lien_resolve.py --all --workers 6         # debtors -> parcels
python src/knox_ftm_pull.py --out output/knox_ftm_pull.csv
python src/datasift_schema_setup.py --commit              # schema, safe to re-run
python src/datasift_api_upload.py --limit 1 --commit      # ALWAYS verify one first
python src/datasift_api_upload.py --commit
```

**Buy box (Ty):** single family only, AVM **$1 to $700,000**. The $1 floor is deliberate and wider than the $100K floor in `_api/build-ty2-priority-siftmap.py`, because condemned and tax-distressed stock routinely falls under $100K.

**Sources and their real depth.** Liens/state tax/federal tax liens and trustee deeds come from the Register of Deeds (12 months). Notices come from tnpublicnotice (12 months). **Condemnations are one cycle only** and **evictions are one week only**: the city overwrites its agenda PDFs and the court keeps only the current week on the server (~86 back-dated URLs all 404). Both accumulate forward or not at all.

**Liens carry no parcel id** (0% of rows) because they are indexed against the person. The join is debtor name -> the open county tax API. See [[reference_knox_lien_join]] for the guards; full-run hit rate is **40%** (a 500-name sample read 64% only because it was sorted highest-lien-count first).

**Release filtering is not optional.** 27,493 release documents exist against 12 months of liens. **8% of lead debtors had EVERY lien already satisfied** and were dead leads. `load_liens` computes active = recorded minus released, drops fully-cleared debtors, and states `3 of 8 still active` in Notes. Instrument-level matching is the trustworthy signal; a name match only means that person had *something* released.

**Numbers that decide a deal, and where they come from:**
- Lien amounts live in the recorder's **Consideration** column (11,511 of 12,867 general liens, 373 of 377 federal; state tax liens carry none). Only ACTIVE liens are summed.
- **Condemnation dollar figures are PROSE in the agenda**, not API data (`"1 bill $254.00, county tax $271.36 (2025)"`). `_condemnation_money()` parses them; without it those records upload completely blank (caught on 3240 Wilson Ave).
- Tax delinquency is per-parcel and **only ~12% of parcels owe anything** — a sparse column is correct, not a fill failure. The delinquent YEAR is gated on a positive per-parcel amount, because the county API returns bills per OWNER and a multi-parcel owner would otherwise stamp one property's debt onto another.
- **No mortgage of record = free and clear = 100% equity** (Ty). Leaving equity blank made those records unjudgeable for the upside-down test.
- Upside-down records are written to `_upside_down.csv` and EXCLUDED from the upload: debt swallowing the equity is not workable.

**Date semantics here differ from the scraper.** `Date Added` holds the **county filing date** (recording date / hearing date / publication date / docket date), not the pull date, per Ty. Provenance survives as a `pulled_<date>` tag alongside `filed_<YYYY-Qn>`.

### DataSift API upload contract (hard-won, 2026-08)

**Auth: mint the JWT, never paste one.** `POST /api/token/` with `DATASIFT_EMAIL` / `DATASIFT_PASSWORD` from `.env` returns `{access, refresh}`. The uploader mints on start and re-mints every 30 minutes so long runs cannot die on expiry. **The Open API key cannot do this job** — custom fields do not exist anywhere in its 93-route surface and every write 401s. The minted user JWT reaches `/api/internal/` where they do.

Four traps, each of which fails silently or cryptically:
1. **Tags must be an ARRAY.** A comma string creates one tag literally named `"Courthouse Data, code_violation, Knox"`.
2. **A select field's value must be the OPTION'S UUID, not its label.** `"LEN"` returns `{"non_field_errors": ["'LEN' is not a valid UUID."]}`. Resolve via `custom-fields/` `options[]`.
3. **Entity owners cannot have a blank `first_name`** (the API rejects it). Send the business as `company` and OMIT the person keys; omitting a key is not the same as sending `""`.
4. **`notes` on the property payload returns 200 and is discarded.** Post it separately.

`POST /property/` is **upsert by address**, so re-runs never duplicate, and **lists accumulate** rather than overwrite (verified: a record came back with both new lists plus four it already had). Custom fields go to `PATCH /api/internal/property/{uuid}/custom-field/update-values/` with `[{"field_uuid": ..., "value": ...}]`. Creating a `select` custom field REQUIRES its options in the same POST.

**Always upload one record and read it back before releasing the file.** That single habit caught the tag format, the entity-owner rejection, the option-UUID requirement and a list-name mismatch that would have silently attached nothing for 2,512 of 2,573 records.

**THE OPEN API CREATE ROUTE DIED ON 2026-09-01 (fixed 2026-09-05).** `POST /property/` began
returning HTTP 403 "You do not have permission to perform this action" for EVERY method (GET,
POST, OPTIONS) under BOTH auth types (minted ty+2 JWT and the Api-Key), with the account itself
unchanged: super-admin, active business plan, 89 of 100,000 records used. Five scheduled runs
scraped cleanly and uploaded nothing; the ledger reverted seen-IDs each time so nothing was lost,
and the watchdog is what finally said so. Records are now created through
`POST /api/internal/property/` (`datasift_api_upload.create_property`), the same surface every
other write already used. That route's contract differs from the old one in three measured ways:
- **It does NOT upsert.** A duplicate address returns 400
  `{"non_field_errors":["Property address already exists!"],"property":["<uuid>"]}`, which hands
  the uuid back. `create_property` then ATTACHES the payload to that record: lists via
  `/add-lists/` (a STRING title, one call per list), tags as a read-modify-write PATCH of the full
  set, and the owner PATCHed only when the payload's owner differs. Lists and tags accumulate
  exactly as before; the county stage's daily re-send of the same 10 rows reports
  `created=10 (of which 10 already existed)`.
- **`owner` is validated BEFORE the duplicate check**, so an address-only body 400s whether or
  not the record exists. Callers that used the upsert as a lookup (dispo_flip_buyers' tag-by-
  address, the probate one-offs) now go through `find_property` (POST-as-GET
  `search: address_prefix:<street>`, matched on normalized street + zip5) and `attach_to_record`.
- Lists by title and tags as an array are accepted as before; DataSift standardizes the street on
  ingest ("6520 FLINT GAP RD" reads back as "6520 Flint Gap Rd"), which is why the lookup match is
  case- and punctuation-insensitive.
`create_property` falls back to the legacy route only on a 403 or 404, so a reversal at DataSift
cannot break the uploader the other way. `tests/test_datasift_api_upload.py` pins all of it with
a stubbed client. Whether `/property/` was retired on purpose is a question for DataSift
engineering; the Open API key gets the same 403, so any community user on that documented route
is broken too.

## Call Coaching Engine (2026-07)

Pulls real call recordings from the SmrtPhone web session, transcribes them with tonality notes, and routes them to three grading skills (`~/.claude/skills/`): **cold-call-coach**, **lead-manager-coach**, **closer-coach**. Each skill grades transcripts against a rubric built from the DataSift Call Playbook KB.

- **`src/call_coaching/pull_calls.py`** - SmrtPhone call log via `POST /logs/calls/filtered` (DataTables form, cookie session from `smrtphone_state.json`). Returns duration, disposition, caller, reisift record link, and a DIRECT recording URL on `rec.smrtphone.io` (public once known, no auth). Filters >= `--min-seconds` (default 60) + has recording; downloads MP3s to `output/call_coaching/recordings/`. Session expired -> exit 2; re-run `_api/smrtphone_login.py` (Deal Room Coaching Call project).
- **`src/call_coaching/transcribe.py`** - two passes per call via OpenRouter Gemini 2.5 Flash (~$0.002/audio-min): (1) audio -> diarized transcript with bracketed delivery notes + DELIVERY SUMMARY (pace/tone/talk balance; the model hears the audio), (2) text -> strict-JSON triage (call_type, pipeline cold_call|lead_management|closing, worth_grading). AGENT/SELLER labels are decided by content with the caller name as anchor (callbacks otherwise swap the labels). Outputs `transcripts/{id}.md|.json` + `review_queue.json` grouped by pipeline.
- **Grading:** Claude (in-session or via Workflow fan-out) scores each `worth_grading` transcript against the skill's `references/rubric.md`, writes per-call reports + per-caller scorecards to `output/call_coaching/reports/{pipeline}/`. Voicemails and wrong numbers are never scored.
- **Rubric sources:** DataSift Call Playbook (Cold Caller / Lead Manager / Closer scripts + trainings), LEAD-M_1.MD, playbook research corpus + elite-call transcripts.

### Tulsa call coaching: `call-coaching/` (built 2026-09, PAUSED)

**This fork's coach is `call-coaching/`, not `src/call_coaching/`** (that is Ty's
version, described above, and works differently: 60s cutoff, no spend gate).
Runbook: `call-coaching/README.md`; grader rules: `call-coaching/GRADING.md`;
Tulsa rubrics: `call-coaching/rubrics/`. Paused 2026-09-28 until a caller is
hired. OpenRouter key added to `call-coaching/.env` 2026-10-23.

**NOTHING IS TRANSCRIBED UNLESS THE USER NAMES THE CALLS; EVERY TRANSCRIBED CALL IS
SCORED** (Diego, 2026-10-26, enforced in code). Transcription is the billed step
and the only gate he opens:
- `transcribe.py --commit` REFUSES without `--call-id A,B`; there is no "all
  calls" option, and an unknown id stops the run before anything is sent.
  Without `--commit` it only prints the cost estimate.
- Scoring is free (Claude in-session), so it needs no approval: `grade.py`
  `queue`/`check` score every call that has a transcript (`is_transcribed()`),
  however it got there, and reject a report for any call that has none. Grade
  them right after transcribing without asking again.
- Voicemails, wrong numbers and dead air are sorted `not_gradeable` and go to
  the Connection Log, never scored. Diego: "we'll probably never score a voicemail".
- Do not run the coach from a branch older than commit 789a158 (e.g.
  `sms-agent-diego` as of 2026-10-26): its copy has no spend gate.
- Tests: `py -3 call-coaching/tests/test_say_so.py` (11 checks, stubbed paid
  step), `tests/test_combined.py` (24) and `tests/test_grading.py` (14).

**COMBINED CALLS (2026-10-26).** Roles for now: Diego is cold caller AND lead
manager, Jeff is the closer, no cold caller hired yet. Diego usually rolls a
cold call straight into lead management while he has the seller (booking a
callback with himself would be strange). Neither single rubric grades that
fairly: cold call 5.4 scores 0 for "no booking attempt" and lead management
1.1 scores 0 for "no prior conversation". So a fourth type, `combined`
(`rubrics/combined.md`), grades it in three parts: Part A opening on cold-call
criteria (cold cats 1 and 3, 25%), Part B the switch (new 3.1-3.3: earned it,
asked permission, set time/agenda/result; never N/A, 10%), Part C on
lead-management criteria (LM cats 2-5, 65%; tonality judged over the whole
call). JSON carries `parts` (opening / switch / lead_management, each /100),
checked by `rubric_spec.compute_parts`. Reused criteria point to the source
rubrics BY NUMBER and a test fails if their names drift. No short version.
- **The user's type always wins:** `--call-id CA1:combined` (also `cold`,
  `lm`, `closing`). Without one, the sorting step decides and suggests the
  switch line; the transcript header records who set it. Diego chose telling
  us the type as the safer route, since spotting the exact switch is the
  hard part for the model.
- Once a cold caller is hired and the roles split, calls go back to plain
  cold_call / lead_management with no rubric change needed.

Cost (live OpenRouter prices 2026-10-23, Gemini 2.5 Flash): audio $1/M tokens
(1,920 tokens per minute = $0.00192/min) plus output $2.50/M, about
$0.0025/min all in. Gemini's default "thinking" adds an unknown amount on top;
turning it off was discussed, not built.

## The Offer Sheet: the default post-walkthrough deliverable (build 1.0.49, 2026-08-28)

`src/offer_sheet.py` is THE deliverable after a walkthrough. It replaces the 8-tab post-walkthrough workbook: **one file, five tabs, Offer in front**, wholesale by default, answering exactly one question: **OFFER TO SELLER**. `--offer-only` renders just the front page.

Tabs: **Offer** (the answer) | **The House** (walk condition, seller and probate intel, priced flags, gates) | **Repair Detail** | **Comps** | **Buyers**. Repair Detail, Comps and Buyers are the post_walkthrough builders REUSED as-is; The House condenses the old Overview and Repair Logic into one. Exit Strats is gone (the Offer page supersedes it and four lanes was the confusion Ty rejected), Active-Pending and Outreach are folded away.

**`_hydrate()` is load-bearing.** The reused builders read `pack["sold"]` as live `MarketListing` objects, plus `finished` and an `exits["inputs"]` band; a saved pack carries comps SERIALIZED as `sold_comps`. Without the revive the Comps tab renders empty and reads like a thin market rather than a wiring bug. The buyers band is synthesized from the offer math, which is a truer target than the old exit spread.

```bash
python src/offer_sheet.py --pack output/<deal>_pack.json --walk walk_<deal>.json                           --out "<Address>_Offer.xlsx"
```

**Layout is the Fortune Builders "Deal Analyzer for Flips"** (the real file is `output/Copy of The Repair Estimator.xlsx`): paired left/right blocks under banded headers, a percent column beside every dollar column, and inputs INLINE on the same page. The three mortgage tranches are dropped, because financing is a lender-package concern and not an offer concern. Formatting helpers (`_band`, `_row`, `_kv`, `_para`, `_polish`, the INPUT/CALC/TOTAL palette) are IMPORTED from `lender_package.py`, never copied.

**The math is live Excel formulas off defined names**, so one blue cell moves the whole page: `BuyerMax = RulePct * ARV - Rehab`, `OfferToSeller = BuyerMax - Fee`. Rule defaults 70%, fee $15,000 (Ty runs a flat $10-15K assignment fee, per the exit-analysis rule). The "if we buy and rehab it ourselves" block carries net profit, ROI on total cost, purchase-plus-rehab ROI and annualized cash on cash, and it is deliberately subordinate to the offer, not a competing option. Comps (5 lines) and gates (4) are condensed onto the page rather than dropped: an ARV with no visible support is unauditable.

**THE STALE PACK TRAP, hit twice on one deal.** A `--save-pack` JSON is a snapshot and does NOT track later edits. On 1342 Grainger the pack still carried the original four-scenario rehab totals AND the original $481,000 engine ARV after both had been corrected, so a naive re-render produced a workbook three revisions out of date. Rules: recompute rehab via `build_rehab_matrix(subject, walk)` and NEVER read `pack["rehab"]["totals"]`; an explicit CLI `--arv` / `--as-is` WINS over the pack; and write corrections back into the pack so it stops being a landmine.

**Verify by recalculating, not by reading.** The `formulas` package loads the saved xlsx and computes it the way Excel would; assert the offer figure and assert zero formula errors, then flip `RulePct` to 0.75 and confirm the offer, buyer profit and every ROI move together. **Column widths must be set AFTER `_polish`**: `_autofit` sizes off the longest string per column and the full-width paragraphs live in column A, which blew the page to 221 width units and scrolled sideways. Fixed widths total 135 and paragraph rows are re-heighted against the width the text actually gets.

### THE WORKING PIPELINE (verified end-to-end 2026-08-21) — and the traps

Read this before touching anything DataSift. Every claim below was established
by a live test with a control, not inferred from docs. Where something is broken
it says so plainly: the expensive mistakes in this project's history all came
from a capability being assumed rather than proven.

**Proven on a real lead** (7405 S Chestnut Ave, Broken Arrow — Andrew Nordquist),
total cost **$0.185 for one record**, with an account-wide diff afterwards
confirming **zero** other records were touched.

```
petition PDF (scanned)
  -> pypdfium2 render @300dpi -> image_utils.ocr_page(psm=4)
  -> bulk_create_properties()        create - the ONLY path visible in the CRM
  -> wait_for_properties()           poll until indexed; retry ONLY the missing
  -> add_notes + post_message_board  full petition detail, both surfaces
  -> add_tags                        Courthouse Data, foreclosure, FTM
  -> enrich + post_enrich_gate       DELETE sold<3yr (equity<15% probate only); MLS = status listed, no trace
  -> tracerfy_skip_tracer            source 1   ~$0.02/record
  -> datasift submit_skip_trace      source 2   ~$0.12/owner, estimate-gated
  -> phone_validator.call_trestle    score ALL numbers  $0.015 each
  -> upsert_phones + set_phone_tags  source tag + dial tier, per number
  -> verify_phone_tags               compare TITLES, read off the record
```

One call runs it: `skip_trace_agent.run_pipeline(rows, dry_run=False)`.
`dry_run=True` does every free step and bills nothing.

```bash
# DRY RUN by default - free, prints what it would do and what it would cost
python src/main.py skip-trace --street "7405 S Chestnut Ave" --city "Broken Arrow"
python src/main.py skip-trace --csv-path leads.csv

# Raw property template -> create records + petition notes + API enrich,
# THEN trace/score/tag them. Creation and enrich are unmetered and happen
# even without --commit; every billed step still waits for it.
python src/main.py skip-trace --csv-path batch.xlsx --create --estimate
python src/main.py skip-trace --csv-path batch.xlsx --create --commit     --notice-type foreclosure --county Tulsa

# Actually run it. SPENDS MONEY - ask the user first.
python src/main.py skip-trace --csv-path leads.csv --commit
```

**THE DOUBLE SKIP TRACE IS REAL — run both sources.** They return different
numbers. On the proving run Tracerfy found two live Tulsa mobiles (both scored
100 / `Dial First`) and DataSift found an Oklahoma City number Tracerfy missed
(scored 20 / `Drop`). Running one source loses genuine coverage. Every number
carries the tag of the source that found it.

**Order is load-bearing:** Tracerfy -> DataSift -> score everything. Scoring
between the two sources leaves the second source's numbers untiered, or pays
Trestle twice.

**TRACE THE CO-BORROWER TOO (build 2026-09-24).** A foreclosure petition
routinely names a co-borrower spouse, and title sometimes carries a co-owner
the filing does not. Only the first-named individual used to be traced, so the
other decision maker — whose signature any voluntary sale needs — was never
contacted. `skip_trace_agent.co_borrower_source()` traces a second named person
at the SAME address through the same Tracerfy adapter and merges them in as a
NON-primary Person, so `writeback()`'s existing relationship-tag path labels
their numbers. Carried on rows as **`Co-Borrower First Name` / `Co-Borrower Last
Name` / `Co-Borrower Relationship`**, read by `main._trace_row()`, so both
`skip-trace` paths pick it up; `run_pipeline(co_borrowers=...)` also takes an
explicit map. DataSift's own skip trace CANNOT reach them — it is scoped to the
property's single registered owner — so a co-borrower's numbers only ever come
from Tracerfy.

Who qualifies (user's rule): **only where the filing clearly says spouse or
co-borrower AND gives a name.** Gendered wording ("husband and wife") maps to
the existing `Wife`/`Husband` phone tag; "married" or a bare co-obligor with no
stated relationship gets **no relationship tag** rather than a guessed one —
never invent a tag, they are append-only. Homestead-only defendants, ex-spouses
and unrelated title-curative parties do NOT qualify. Ran live 2026-09-23: 11
submitted, 5 returned, tags verified on the record. The county corroborated
every co-owner identified (`ALEXANDER, RICHARD ALLAN & VIRGINIA`,
`FRY, TYLER & BRITTANY`, `PEARSON, STEVEN WAYNE & GERALDINE`, ...).

**TRACERFY DOES NOT RETURN A MAILING ADDRESS.** `mail_address` / `mail_city` /
`mail_state` are INPUT columns on the upload CSV that we send blank and Tracerfy
echoes back empty — confirmed by re-downloading five real jobs (Aug 13 – Sep 23,
~78 rows), empty in every row. `tracerfy_source()` used to read `address` (the
echo of what we SUBMITTED) into `mailing_street`; it now prefers `mail_address`,
which is currently inert but correct if a provider ever supplies it. A local
`output/*_tracerfy_result.json` showing a populated, genuinely different
mail_address is NOT raw vendor output — the same job re-downloaded from Tracerfy
is blank. **A file in `output/` is not evidence of vendor behaviour; check who
wrote it before treating it as a measurement.**

**Every past Tracerfy job is retrievable FREE, forever:**
`GET https://tracerfy.com/v1/api/queues/` lists all jobs with `id`,
`created_at`, `rows_uploaded`, `credits_deducted`, `trace_type` and a
`download_url` to the full result CSV. `trace_contacts()` keeps no cache and
throws its results away, but nothing is actually lost — never re-trace to
recover a past run. Note `credits_deducted` < `rows_uploaded` is the real hit
count (28 rows -> 24 credits).

#### Capability status — do not assume beyond this table

| Capability | State | Notes |
|---|---|---|
| Upload / create | **WORKS** | `bulk_create_properties()` only |
| Address search | **WORKS** | POST-as-GET; solves cross-run dedupe |
| Tracerfy skip trace | **WORKS** | per-record, ~$0.02, billed on misses too |
| **DataSift skip trace** | **WORKS, SCOPED** | `properties` nested in `query.must` |
| Skip-trace cost preview | **WORKS, FREE** | `estimate_skip_trace()` |
| Trestle scoring + tiers | **WORKS** | 81/61/41/21; cached |
| Litigator / TCPA risk | **WORKS, default ON** | `DO NOT CALL - Litigator Risk` **replaces** the dial tier |
| Phone tags | **WORKS** | TITLES only; append-only, no removal endpoint |
| Notes / Message Board | **WORKS** | notes must be a separate call from create |
| Custom field values | **WORKS** | select/multiselect need OPTION uuids |
| Enrichment | **WORKS, SCOPED** | `properties` nested in `query.must`, same as skip trace |
| Sequences | **Playwright only** | no API in the 323-path spec |
| SiftMap sold-tagging | **blocked** | request body shape undocumented |

#### The negative findings — each cost real time or money

1. **Individual `POST` creates are invisible in the CRM, forever.** They return
   201 with a working uuid, are retrievable by uuid, appear in the API list, and
   never reach the Elasticsearch index the web UI reads. Only bulk-create does.
   Established by eliminating auth, mount and record type one variable at a
   time, including two REAL geocodable addresses both returning `type: clean`.
   **A 201 + a uuid + a clean read-back are together NOT evidence a record is
   usable.** Only presence in a list/search surface is.

2. **Skip trace goes account-wide if `properties` is at the top level.** It must
   be nested inside `query.must`. Sending it at the root is not an error the API
   reports — the key is unrecognized and scope silently becomes the whole
   account: a 2-uuid submission reported `number_of_records: 161` and billed ~29
   owners for $1.08. Nested correctly it reports 1 and bills $0.12.
   **`submit_skip_trace()` now runs the free estimate first and REFUSES if the
   count exceeds `max_records`**, so this is structurally impossible rather than
   something a human must remember.

3. **`cost` and `balance` in that response are a PROJECTION for the whole job**,
   not the charge and not your balance. Actual spend is the delta in
   `get_skip_trace_stats()["value_spent"]`, or the balance change between the
   estimate and the commit. Misreading it caused a false alarm that the account
   was nearly drained when it was fine.

4. **Phone tags need TITLES, not uuids.** Sending uuids does not error — it
   CREATES a new tag whose NAME is the uuid string, leaving junk while the real
   tag goes unapplied. The older `{"number": n, "tag_uuid": u}` payload returns
   an empty 200 and applies nothing at all. **There is no phone-tag removal
   endpoint anywhere in the spec** — tags are append-only, so this class of
   mistake can only be cleaned up manually in the UI.

5. **Emails take a BARE STRING LIST**, `{"emails": ["a@b.com"]}` — not objects.
   Sending `[{"email": ...}]` returns "Enter a valid email address", which reads
   like the address is malformed when the shape is wrong. Note the asymmetry:
   `upsert_phones` DOES take objects.

6. **Verify by the thing you asked for, not by what you sent.** A check that
   resolved titles to uuids and compared uuids "confirmed" the very junk tags
   that were wrong. Circular verification is worse than none — it manufactures
   confidence.

7. **`GET /api/internal/property/`'s `search=` query parameter is silently
   ignored** — the same unfiltered page for any value, which for days looked
   like a lagging index. The POST-as-GET body form genuinely filters.

8. **The server rewrites addresses on write.** `4920 South Troost Avenue` is
   stored `4920 S Troost Ave` (abbreviation); `17642 S Tacoma Ave` became
   `17642 S Tacoma St` (a geocoding correction). Exact matching misses both.
   `find_property_by_address()` matches house number, then normalized street,
   then falls back to ignoring the street-type suffix.

9. **Notes sent inline on create return 200 and are discarded.** Separate call.
   Tags inline on `upsert-phones` are likewise ignored.

10. **Both auth credentials must resolve to the same user.** They had drifted to
    different team seats, so the pipeline wrote as two different people
    depending on the call. Compare the `whoami()` **uuid**, not the email.

11. **Bare `POST /property/` 403s on this account** for every auth scheme
    including super-admin, on GET/OPTIONS/POST alike. Ty's
    `datasift_api_upload.py` uses it and therefore cannot run as-is.
    Re-verified live 2026-08-26 (403 on `/property/` under both auth schemes;
    200 on `/api/internal/property/` with the same credentials). **That file
    is a verbatim upstream copy and is never to be deleted** — nothing from
    Ty gets removed from this repo, whether or not it currently runs. It is
    reference, not a production path.

12. **Skip trace is asynchronous and slow.** Observed 12s on one record, 150s
    on another, and **~11 minutes** for a 2-record job on 2026-09-11. The job is
    visible at `GET /api/internal/activity/?type=skip_trace` (`status`,
    `processed`/`total`, `meta.final_cost`) via `list_skip_trace_jobs()`; the
    owner's `skiptrace_attempts` stays 0 until it finishes. Never conclude
    failure early and never re-submit to "make sure" — that is a second charge.

13. **Emails as objects make bulk-create SILENTLY DROP the record.** Owner
    emails take a bare string list. The object form `[{"email": ...}]` returns
    a loud 400 on `upsert_emails()`, but through bulk-create the job reports a
    perfectly healthy `202 accepted=1 status=enqueued` and then discards the
    record during async processing. Nothing surfaces it — the job's activity
    uuid 404s, bulk jobs never appear in the activity list, and the record is
    absent from the index under **every** `property_type`. It is
    indistinguishable from indexing lag, i.e. the exact trap behind the
    superseded platform-bug theory below. `build_api_payload()` had this wrong
    while `upsert_emails()` had it right, so it only fired on records carrying
    skip-traced emails. Fixed 2026-08-24. **When a bulk-created record never
    indexes, check the payload shape before waiting it out or re-submitting** —
    and run a positive control (an address known to exist) to prove the search
    works before blaming the index. Note the asymmetry: phones DO take objects.

14. **A source tag must never be written unless it was established.**
    `_existing_phones()` stamped `DataSift` on every number already sitting on
    a record, so numbers Tracerfy found were reported as DataSift wins. The
    user compares Tracerfy vs DataSift hit rate from these tags to decide which
    provider to keep paying, so this corrupted the one number the tags exist to
    produce. Pre-existing numbers now get `Pre-existing` — deliberately not a
    provider name, since their true origin is unknown. `datasift_source()` was
    already correct (before/after diff around the trace) and is now the ONLY
    assigner of `DataSift`. Fixed 2026-08-24. Because phone tags are
    append-only, mis-attribution is permanent without manual UI cleanup.

15. **The server rewrites addresses THREE different ways, and a real record
    then reads as "never created."** Finding 8 recorded contraction only. The
    full set, all verified live:
    - **contracts**: `4920 South Troost Avenue` -> `4920 S Troost Ave`
    - **expands**: `11300 N 118th E Ave` -> `11300 N 118Th East Ave` (2026-08-31)
    - **drops a trailing directional**: `1752 E 56th St S` -> `1752 E 56Th St`
      (2026-09-04)

    Two separate bugs fell out of this on 2026-08-31, and both made a created,
    indexed, CRM-visible record report as missing for a full 300s timeout plus
    a pointless retry — which reads exactly like a create failure:
    - `wait_for_properties.norm()` was a bare `.strip().lower()` even though
      its own docstring claimed it normalized abbreviations, and
      `datasift_uploader._addr_key()` was a **second copy** that had drifted
      identically. Both now call one shared `datasift_api.address_key()`.
      **If a match depends on both sides normalizing the same way, there must
      be exactly one function** — two copies will drift.
    - That scan reads the newest ~50 by `-created`, so a **pre-existing**
      record (bulk-create leaves an existing address alone) is structurally
      invisible to it. It now falls back to `find_property_by_address()`, which
      searches by house number. Read-only — **not** the duplicate-400 trick,
      which would create an invisible orphan.

    `find_property_by_address()` now has three tiers: exact, ignore-street-type,
    and ignore-trailing-directional. The third is **only accepted on a unique
    match** — in Tulsa `E 56th St N` and `E 56th St S` are different streets, so
    collapsing the directional could otherwise put notes, tags and skip-trace
    spend on someone else's property. Order matters inside it: strip the
    directional BEFORE the street type, or the two sides never line up.
    As of 2026-09-11 `wait_for_properties()`'s own scan applies the same rule
    (`_scan_page_matches()`, sharing `_bare_street()` with the lookup) — before
    that, every Tulsa N/S/E/W address sat out the full 300s timeout.

    **The lesson: a "not indexed" report is a claim about a LOOKUP, not about
    existence.** Before re-submitting or waiting longer, run the lookup with a
    positive control (an address known to exist) and a negative control
    (gibberish, which must return None). That separated cause from symptom in
    minutes both times.

16. **`set_phone_tags()` can return success and apply nothing.** On 2026-09-04
    it silently skipped 4 of 77 numbers on one record — same call, same payload
    shape, same batch as 73 that worked. `verify_phone_tags()` caught it by
    reading the record back; nothing in the response indicated a problem. This
    is the append-only endpoint's second silent-failure mode (finding 4 was the
    wrong payload shape). **Never treat the tagging step as done without the
    verify pass**, and when it reports gaps, re-apply only to numbers whose tag
    list is genuinely EMPTY — re-applying beside a correct tag is the
    permanent mis-attribution of finding 14. It hit 7 of 7 numbers on
    2026-09-11; `writeback()` now does the verify-and-re-send-once itself via
    `apply_phone_tags_verified()`.
    **2026-11-30: one re-send was not enough.** On the P1 Needs Skipped run, 18
    numbers on 5 of 29 records (every one a Tracerfy number, added seconds
    before tagging) stayed untagged through the 15s re-send, then all landed
    when re-sent an hour later. Likely cause: the brand-new numbers were not
    settled yet. Two fixes: `apply_phone_tags_verified()` now re-sends up to 3
    times (30s / 60s / 120s waits), and `writeback()` ends with
    `_final_tag_sweep()`, which waits 60s, re-reads each held record and
    re-sends to numbers still carrying NO tags. Anything still untagged after
    that logs `STILL UNTAGGED - fix by hand` and lands in
    `sweep_still_untagged` on the result. Both only touch numbers with an EMPTY
    tag list (append-only safety unchanged). Neither bills anything.

#### Spend discipline

**Ask the user before EVERY metered call, including Trestle** (standing
instruction 2026-08-21, which explicitly retracted an earlier "stop asking").
Do not infer authorization from a general "go ahead" earlier in a session.

**Trestle scope whenever a skip trace returns RELATIVES** (Jeff, 2026-10-23,
standing): SmartSkip, Enformion person search, or any other source, on any record
type, whenever we can tell whether the owner is alive or dead. Score only numbers
NOT already in the CRM, and only: living owner -> the owner (and co-owners on
title) + spouse; deceased owner (by our own research first, else the vendor's flag
or the record's data) -> never the dead owner's numbers, close family only
(spouse, children, parents, siblings, PR). Never catch-all relatives or in-laws.
Show Jeff a simple breakdown table before the Trestle spend. Can't tell alive from
dead -> ask. Details and the levers that enforce it in the deep prospecting runner:
the "TRESTLE SCOPE" paragraph under Deep prospecting.

| Source | Rate | Billed on |
|---|---|---|
| Tracerfy | ~$0.02/record | every submission, **hits and misses** |
| DataSift skip trace | ~$0.12/owner | prepaid credits — **NOT** an unlimited plan |
| TrestleIQ | ~$0.015/number | per unique number — **dedupe globally first** |

A full record through the whole pipeline costs roughly **$0.15–$0.25**.

**Do NOT quote a Trestle estimate by extrapolating a prior batch's phone
count.** Tracerfy and DataSift are per-record and predictable; Trestle is per
unique NUMBER, and numbers-per-record swings widely between batches — 4.8 on
2026-08-31 (43 numbers / 9 records) versus 6.4 on 2026-09-04 (77 / 12). A
projection built on the earlier batch came in 60% under on the later one and
overshot a figure the user had already approved. The dry run's own Trestle line
is **also** useless as a forecast: it reports ~$0 because no trace has run yet,
so there are no numbers to score. Either quote a range wide enough to cover
~4–8 numbers/record, or say the Trestle line cannot be known until the traces
return — and re-confirm if it lands materially above what was approved.

#### Verification discipline

- Read the record back and compare the value you intended. Never trust a 2xx.
- Use a **control**: a query that must return nothing. The `search=` parameter
  looked functional until a gibberish term returned the same results as a real one.
- Prefer an authoritative signal (`GET` by uuid, the local Trestle cache) over an
  inferred one. "Line-typed but untiered" looked like 168 failed tags; the cache
  showed the real number was 4.
- **Snapshot before, diff after.** For any run that touches the CRM, capture every
  record's phones/tags/skiptrace state first, then diff — that is the only way to
  prove "nothing else was touched", and it is free.
- `set_dry_run(True)` intercepts every mutating call in `datasift_api` at one
  point in `_request()`, so new write functions are covered automatically.
- **When a payload's shape is unknown, capture what the web app sends** —
  Playwright with `route.abort()` reads the real contract without submitting
  anything. That is how the scoped skip-trace payload was found, after the spec,
  the OPTIONS schema and the reference implementation all failed to reveal it.
- **A check over zero items is not a pass.** Assert a non-zero denominator
  before reporting success. On 2026-08-26 a verifier read `owners` (a list)
  when the real shape is `owner` (a dict), found 0 phones, and printed "no tier
  mismatches" and "every number carries a source tag" — both vacuously true and
  both read as green. Dump one real object and confirm the keys before trusting
  any reader you just wrote.
- **Never assert an absence you did not look for.** "No Message Board posts"
  and "no source tags" were inferred from a code path, not read off a record.
  The Message Board posts existed and were rich. Read the object, or say you
  have not checked.
- **A settled-sounding note here may be an unfinished investigation.** "Enrich
  must not be called blind" read like a wall for five days; it was an open
  question, and one `route.abort()` capture answered it. Check the evidence
  class before inheriting a conclusion: "captured live", "verified 3/3", "with
  a control" is a finding. "risks", "unknown", "do not" is a to-do.
- **Fix the class, then re-grep.** After renaming or deleting a command,
  search the CLI, dispatch, argparse, docstrings, CLAUDE.md, memory **and
  `.claude/skills/*/SKILL.md`** — skills chain into commands and fail silently.
  Deleting `skip-and-score-upload` left four live invocations in CLAUDE.md and
  a skill that would have died on argparse after doing all its OCR work.
- **Before saying "done" or "confirmed", run the search that would prove you
  wrong.** Each time the user asked "are you sure?" on 2026-08-26, there was
  more. Go look first.

### REST API (build 1.0.34+, live 2026-08-19)

Early access — the user's own key, not the public "coming soon" API. Two surfaces, same `Authorization: Api-Key` header:

| API | Base URL | Covers |
|---|---|---|
| Core | `apiv2.reisift.io` | properties, owners/phones, tags, lists, notes, custom fields, skip trace, filter presets, activity |
| SiftMap | `map.reisift.io` | nationwide property search, map filters with auto-add |

`DATASIFT_API_KEY` in `.env` is this key (format: `prefix.suffix`, 8+32 chars) — no longer dormant.

**Gotchas confirmed live, none of them documented in the official reference:**
- `owner.address` is **required** on property create — 400s with `{"owner":{"address":["This field is required."]}}` if omitted.
- Entity (business) owners must **omit** `first_name`/`last_name` entirely, not send `""` — 400s on a blank first_name. `build_api_payload()` in `datasift_formatter.py` is where this gets fixed; the CSV/Playwright path still leaves these blank, which the CSV importer tolerates but the API does not.
- Custom fields use `label`/`field_type`/`uuid` in real payloads, **not** `title`/`type`/`id` as the generated reference implies. Creating a field also requires `entity_type` and `group_id` — not shown in the reference's create example.
- Phone tag apply (`POST /api/internal/phone/add-phone-tag/`) takes a **bare list** of `{"number": ..., "tag_uuid": ...}` objects (key is `number`, not `phone`), not a `{"phones": [...], "tag_uuid": ...}` wrapper. The number validator wants a real area code — `865-555-0100` works, `555-555-0100` doesn't.
- Notes sent inline on property create return 200 and are silently discarded — always a separate `POST .../add-notes/` call.
- Tags must be an array; a comma-joined string creates one literal tag.
- **`GET /api/internal/property/` has no `search` parameter at all** — corrected 2026-08-19. The real, spec-declared query parameters are only `limit`/`offset`; the general "list endpoints accept `search=`" claim in the conventions doc does not hold for this endpoint, and it was never verified against this endpoint's actual schema before `find_property_by_address()` was built on it. The endpoint silently ignores an unrecognized `search=` value rather than erroring, so it always returned the same fixed, unfiltered page regardless of query — confirmed by sending a guaranteed-zero-match gibberish term and getting identical results to a real one. This was mistaken for search-index lag at first (the symptom — "not found" regardless of how long you wait — looks identical), but re-running Enrich/phone-read many minutes later never changes because there was never a real search happening. **Fix:** don't rely on server-side address search at all. `upload_to_datasift()` persists each created record's uuid to a local map (`output/.datasift_uuid_map.json`, keyed by `lower(owner_last)|lower(street)` — see `_uuid_map_key()`/`_load_uuid_map()`/`_save_uuid_map_entries()`), and every later, separate call (`skip_trace_records()`, `read_record_phone_numbers()`, `upload_datasift_split()`'s extra-note step) reads that map instead of searching. This also means **cross-run dedupe and `mode="update"` don't currently work** — there's no reliable way to find a record created in an *earlier* process invocation (only `property_exists()` via `reapi_id`/`sift_id` is real, and courthouse-sourced records don't have those). `upload_to_datasift()` always creates fresh now rather than pretending to check; a real fix needs either a working address-lookup endpoint (still undocumented — `autocomplete/` and `exists/` also have no usable declared schema) or accepting some duplicate-address risk on true re-uploads.
- **SETTLED 2026-08-21 — create ONLY via `bulk_create_properties()`, never `create_property()`.** DataSift keeps a primary DB and a separate Elasticsearch index; the CRM web UI reads ES. Individual `POST` creates write the DB alone: they return 201 with a real, correct, uuid-retrievable record that **never becomes visible in the CRM**. bulk-create runs through the activity/job queue, which indexes into ES, and appears normally. Established by single-variable tests after an earlier A/B confounded endpoint with auth:
  - **Auth is not the variable.** An individual create using the account owner's own JWT returned 201, reached the API list index, and still could not be found in that same owner's CRM UI.
  - **The mount is not the variable.** `/api/internal/property/` and `/api/internal/properties/property/` behave identically. (Bare `POST /property/`, which Ty's `datasift_api_upload.py` uses, returns **403 on this account** for GET/OPTIONS/POST under every auth scheme including a super-admin key — not a role ceiling, that mount is simply unavailable here.)
  - **Address quality is not the variable.** Two *real, geocodable* Tulsa foreclosure leads, both `type: clean`, created minutes apart: the individual-endpoint one invisible, the bulk one visible. This also disposes of the theory that `type: incomplete` (from fake test addresses) explained the earlier results.
  - **Corollary worth internalizing:** a 201, a uuid, and a clean read-back *by uuid* are together still NOT evidence a record is usable. Only presence in a list/search surface is. Every wrong conclusion in this file's history came from treating one of those as sufficient.
- **`upload_to_datasift()` is API-only as of 2026-08-21.** bulk-create in chunks → `wait_for_properties()` polls until each address indexes (bulk-create's own job activity is NOT retrievable — the returned activity uuid 404s and bulk jobs never appear in `GET /api/internal/activity/`, whose real enum value is `create_properties`, so records appearing is the only completion signal) → one retry of ONLY the missing addresses, never the whole batch → per-uuid notes + custom fields → skip trace. **No browser at all** — `enrich=True` was the last exception and became API-scoped 2026-08-26. Verified live 3/3, confirmed visible in the CRM.
- **The duplicate-400 trick is a real address lookup, with one sharp edge.** Re-POSTing an existing address returns `400 {"non_field_errors": ["Property address already exists!"], "property": ["<uuid>"]}`, which genuinely resolves an address to its uuid across process runs. **But on an address that does NOT exist it CREATES one** — an invisible DB-only orphan that also squats the address so a later bulk-create is rejected as a duplicate. Safe only on addresses known to exist; never as a speculative lookup.
- **`wait_for_properties()` stale-delete hazard.** The list index keeps returning a record for a while after deletion, so on delete-then-recreate of the same address it can hand back the DEAD uuid (hit live 2026-08-21; the follow-up GET 404'd). Pass `verify_live=True` to GET each candidate first — it also returns full detail records rather than the thinner list objects, which omit `type` and `tags`.
- **Both auth credentials must resolve to the same user.** They had silently drifted: `DATASIFT_API_KEY` belonged to a different team seat (super-admin) than the JWT minted from `DATASIFT_EMAIL`/`DATASIFT_PASSWORD` (the account owner), so the pipeline wrote as two different people depending on the call. Fixed by re-issuing the key under the owner's login. If either credential is swapped, call `whoami()` on both and compare the returned **uuid**, not the email.

<details><summary>Superseded 2026-08-19/20 investigation, kept only as a record of how the wrong conclusion was reached</summary>

Everything in this block is **wrong** and is retained solely because the shape of the mistake is instructive. It concluded that neither JSON creation endpoint ever indexes, that the Playwright wizard was the only reliable creation path, and that this was a confirmed platform-side bug worth escalating to DataSift support.

The root error: judging indexing before the index had caught up. The diagnostic did create → `sleep(2)` → re-POST → GET → list-check, a sequence completing in ~10 seconds against indexing that takes longer. A negative list-check inside the first minute means nothing, and that single measurement error produced a platform-bug theory, a support escalation, and an architecture rewritten around Playwright. A record declared "permanently invisible" that evening later showed a CRM creation timestamp exactly matching the original API call.

A second error compounded it: the follow-up A/B varied **two** things at once (bulk+JWT vs individual+Api-Key), so "bulk vs individual" and "JWT vs Api-Key" both fit the data, and the first reading was adopted without separating them. It happened to be right, but it was not established until the single-variable tests above.

</details>

- **An enrich endpoint DOES exist — and must not be called blind.** `POST /api/internal/property/enrich/` is real (corrects the earlier "no enrich endpoint exists" claim in this file). But its trigger contract is undocumented, and an empty POST reports a count of *every property in the account*. Guessing at it risks running **owner** enrichment account-wide, which would replace the personal representative on every probate record with the deceased owner of record and undo the entire point of the PR contact mapping. **SOLVED 2026-08-26 — enrichment is now API-scoped.** The contract was captured off DataSift's own web app with a Playwright route handler that ABORTED the request, the same technique that cracked the skip-trace payload. It is the identical shape: `{"query": {"must": {"property_type": "clean", "search": "<term>", "properties": ["<uuid>"]}, "ordering": ["-list_count"]}, "enrich_property": true, "enrich_owner": false, "replace_owner": false}` — ***`properties` nests inside `query.must`***, and an un-nested or empty list is what silently went account-wide. `datasift_api.enrich_properties()` refuses an empty list outright and pre-flights the same scoped query through the FREE skip-trace estimate, refusing if it matches more records than asked for. The endpoint echoes `{"count": N}`; `enrich_records()` treats a count that disagrees with the request as a failure. Verified live on 9 records: pre-flight said 9 (not the account's 962) and the response said `count: 9`. The three toggles are explicit booleans. **Corrected 2026-09-24: `enrich_owner=True` on its own is a NO-OP; `replace_owner=True` is what actually writes** (the owner name AND the real mailing address). Both are now ON by default for non-probate, behind a per-record gate plus a name-restore pass — see "Enrich toggles" in the UI-automation section. They must still never run on probate, which the gate enforces. (Also corrected: DataSift DOES populate native valuation fields at create time — a freshly bulk-created throwaway carried `equity_percent` 100.00, `estimate_value` $293,000 and `mls` "Off Market" before any enrich call. The earlier "null on create" note was wrong. And the server drops a trailing directional on write: `2213 S Gary Ave E` → `2213 S Gary Ave`.)
- **Select/multiselect custom fields need the OPTION's uuid, not its label** — 43 of this account's 80 custom fields. Sending a label 400s with `"... is not a valid UUID."`, and because the PATCH is a **batch**, one unresolvable value fails the whole request and costs that record *every other custom field with it*. `datasift_api.resolve_custom_field_value()` resolves label → option uuid and **skips + reports** unknown fields/options rather than guessing. Verification compares read-back values: the field uuid is nested at `item["custom_field"]["uuid"]` — **not** `field_uuid`, and not the row's own top-level `uuid`, either of which finds nothing and "verifies" a write that never landed.
- **Custom fields are never auto-created.** `get_or_create_custom_field()` was removed from the upload path; it used to create ~46 fields defaulted to `field_type="text"` in a "SiftStack" group. The account's custom fields are deliberately curated, so nothing is created implicitly as a side effect of an upload. (The CRM itself is in scope as of 2026-08-21 — deliberate, explicit schema changes are fine; silent ones are not.) Unmatched labels now skip with a warning — the tradeoff being that columns without a matching field no longer land at all. Note that creating a `select` field requires its options **in the same POST**.
- **No Sequence API** anywhere in the 323-path official spec or the endpoint index. `create_sold_sequence()` stays Playwright-only, permanently.
- The 18 "built-in" CSV fields (Estimated Value, Bedrooms, etc.) are routed through the custom-fields mechanism by `build_api_payload()` rather than guessed at as native property keys — a wrong native-key guess would silently drop the value, whereas a custom field write is visible and correctable later.

**Open items, not yet migrated:**
- `update_all_presets_sold_exclusion()` / `create_sold_sequence()` — the account's real preset structure (64 presets across 14 folders: "01. HOTTEST - CALL", "05. TIER 1 - FTM - CALL", "11. DEEP PROSPECTING (ALL TIERS)", etc., created 2026-07-29) no longer matches the 21-preset/2-folder "00 Niche Sequential Marketing" / "01. Bulk Sequential Marketing" layout these functions target — that structure was apparently rebuilt outside this codebase. Porting the Sold-exclusion logic needs a decision on what the *current* funnel's exclusion policy should be, not a mechanical rewrite. `discover_presets()` itself **is** migrated (API-based, reads whatever folders/presets actually exist — see `datasift_api.list_filter_presets()`/`list_filter_preset_folders()`).
- `manage_sold_properties()` / `run_manage_sold_workflow()` (SiftMap sold-property tagging) — `POST /properties/search/` on the SiftMap API rejects every address/filter/polygon payload shape tried with the same generic "must provide filter, address, or polygon" error; the official reference doesn't document the working request body. Needs either real SiftMap API docs or a DevTools capture of the app's own SiftMap search call to unblock.
- Similarly, custom field **groups** in the real account ("Qualifying Questions", "Property Condition - General", "CapEx Assessment", ...) don't match the "SiftStack" group CLAUDE.md previously described — `build_api_payload()`'s custom fields land in a new "SiftStack" group created on first write, alongside whatever pre-existing groups the account has from its own evolution.


### Key Files
- `src/datasift_formatter.py` — Transforms `NoticeData` → DataSift CSV (76 columns) and, via `build_api_payload()`, the REST API's create-property payload shape
- `src/datasift_api.py` — REST API client (Open API key auth): properties, owners/phones, tags, lists, notes, custom fields, skip trace, phone tags, filter presets, SiftMap
- `src/datasift_uploader.py` — Both the API-based functions (default) and their original Playwright implementations (kept as `*_playwright()` rollback functions, not dead code) — upload, **enrich**, skip trace, phone read, phone tags, preset discovery, plus the still-Playwright-only sequence/preset-exclusion/SiftMap-sold workflows
- `test_datasift_api.py` — Phase A proof harness: create/tag/notes/custom-field/skip-trace/phone-tag round trip against throwaway test records
- `test_datasift_cutover.py` — Phase B proof: the shared `upload_to_datasift()`/`skip_trace_records()`/`read_record_phone_numbers()`/`upload_phone_tags()` functions end to end
- `test_datasift_upload.py` — Headed browser test (legacy Playwright upload + enrich + skip trace)
- `test_manage_presets.py` — Headed browser test (preset discovery + sold exclusion + sequence creation)
- `test_manage_sold.py` — Headed browser test (SiftMap sold property tagging)

### CSV Column Structure (76 columns — CLAUDE.md said 42 through 2026-08-19; verify against `DATASIFT_COLUMNS` in `datasift_formatter.py` if this drifts again)
- **Core auto-mapped (12):** Property Street/City/State/ZIP, Owner First/Last Name, Owner Type, Company Name, Mailing Street/City/State/ZIP
- **Phone/Email (14):** Phone 1-9, Email 1-5 (Tracerfy skip trace output)
- **Tags/Lists/Notes (3)**
- **Built-in fields (18):** Estimated Value, MSL Status, Last Sale Date/Price, Equity Percentage, Tax Deliquent Value, Tax Delinquent Year, Tax Auction Date, Foreclosure Date, Probate Open Date, Personal Representative, Parcel ID, Structure Type, Year Built, Living SqFt, Bedrooms, Bathrooms, Lot (Acres)
- **Custom fields (16):** Notice Type, County, Date Added, Owner Deceased, Date of Death, Decedent Name, Decision Maker, DM Relationship, DM Confidence, DM 2/3 Name/Relationship, Obituary URL, Source URL, Notice Screenshot
- **Deep prospecting (10):** DM 1/2/3 Status, DM 1 Source, Heir Count, Heirs Living, Signing Chain Count/Names, DM Confidence Reason, Data Flags
- **Entity research (3):** Entity Type, Entity Contact, Entity Contact Role

### Contact Logic
- **Deceased owners:** Contact = decision maker (first/last name + mailing address from DM)
- **Living owners:** Contact = property owner (owner mailing address, falls back to property address)

### Post-Upload: Enrich + Skip Trace

After upload, the pipeline runs two DataSift actions, both ON by default when `--upload-datasift` is set:

1. **Enrich Property Information** (REST API as of 2026-08-26, scoped — see the REST API section; `enrich_records_playwright()` kept as rollback): Adds SiftMap property data (beds, baths, Zestimate, sqft, sale history) to uploaded records. **Owner enrichment is ON by default as of 2026-09-24, gated per record** — it is the only way to get a real mailing address, and the petition's person name is restored afterwards so nothing is lost. See "Enrich toggles" below.
2. **Skip Trace** — see "THE WORKING PIPELINE" above. Scoped over the REST API; `properties` must be nested inside `query.must` or it goes account-wide. Always `estimate_skip_trace()` first. Runs asynchronously — verify via `has_phones`/`skiptraced` on a re-read or `datasift_api.get_skip_trace_stats()`, not the submit call's response alone.

   **THIS SPENDS REAL MONEY. Corrected 2026-08-21 — this file previously claimed an "unlimited plan ($97/mo)", which is wrong.** The account runs on **prepaid credits**, so every submitted record draws down a finite balance and an over-large or repeated submission is unrecoverable spend. Treat it as a billed action under the no-unapproved-spend rule: never submit speculatively, never submit test/throwaway records, and never re-submit a batch to "make sure" — check `skiptraced`/`has_phones` first. Note that `skip_trace` defaults to **True** in `upload_to_datasift()` and its variants, so an upload spends credits unless `--no-skip-trace` is passed. `submit_skip_trace()` logs the record count as billable before sending; there is no server-side balance check available, so the count in that log line is the only pre-flight signal.

Both run in background — tracked in Activity tab.

### CLI Flags
```bash
python src/main.py daily --upload-datasift        # upload + enrich + skip trace
python src/main.py daily --upload-datasift --no-enrich       # upload only, skip enrichment
python src/main.py daily --upload-datasift --no-skip-trace   # upload + enrich, skip skip trace
python src/main.py daily --notify-slack            # send run summary to Slack/Discord
python src/main.py daily --deep-heirs               # resolve deceased-owner heirs via Enformion ($0.10/match DataSift rate, ~$0.35 rack)
```

### Environment Variables
- `DATASIFT_API_KEY` — REST API Open API key (build 1.0.34+, early access) — required for upload/tags/notes/custom-fields/skip-trace/phone-tags/`discover_presets()`
- `DATASIFT_EMAIL` / `DATASIFT_PASSWORD` — **required for the API path too**: `bulk_create_properties()` needs a Bearer JWT minted from these via `POST /api/token/`, so an API-only run still depends on them. Also used by the remaining Playwright paths (`create_sold_sequence()`, `update_all_presets_sold_exclusion()`, `manage_sold_properties()` (SiftMap)) and as a rollback for any `*_playwright()` function. Must resolve to the same user as `DATASIFT_API_KEY` — compare `whoami()` **uuid**, not email.
- `SLACK_WEBHOOK_URL` — Slack/Discord webhook for run summaries



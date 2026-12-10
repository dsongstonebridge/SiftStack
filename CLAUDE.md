# CLAUDE.md — SiftStack

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

**SiftStack** — Full-stack real estate investing operations platform built around DataSift.ai CRM. Covers the entire REI business lifecycle:

1. **Data Acquisition:** Web scraping tnpublicnotice.com (foreclosures, tax sales, probates), scanned PDF import, courthouse terminal photo import (probate, eviction, code violations, divorce), Dropbox auto-polling
2. **Enrichment Pipeline:** 10+ steps — Smarty address standardization, Zillow property data, Knox County Tax API, obituary/heir research, Ancestry.com SSDI, Tracerfy skip trace, Trestle phone scoring, entity research
3. **Deal Analysis:** Comparable sales (Two-Bucket ARV), rehab estimation (4-tier room-by-room), deal analyzer (MAO/ROI/financing scenarios)
4. **Market Intelligence:** Zip code scoring, Market Finder reports, cash buyer list building, investor portfolio analysis
5. **CRM Automation:** DataSift upload, 26 TCA sequence templates, 12 niche sequential marketing presets, filter preset management, SiftMap sold property tagging
6. **Lead Management:** 4 Pillars of Motivation auto-qualification, STABM daily routine, pipeline reporting, deep prospecting (4-level framework)
7. **Operations:** Acquisition playbook generator (SOPs, scripts, checklists), Slack/Discord notifications, Google Drive upload, Apify Actor deployment

**This fork is focused on Tulsa County, Oklahoma** (OSCN, Tulsa County Assessor/Treasurer/Clerk, Tulsa World; see the Tulsa sections below). The Knox and Blount, Tennessee material is Ty's upstream and is kept so future upstream syncs merge cleanly; it is not this operation's market. Business timezone defaults to America/Chicago here. A realtor sphere-of-influence beta runs on the Columbus OH metro (the `soi_*` modules; see "Sphere of Influence Pipeline").

**This fork (`dsongstonebridge/SiftStack`) is a PUBLIC fork of Ty's repo, and it must STAY public.** On 2026-12-01 it was switched to private (`gh repo edit --visibility private`); GitHub does not allow a fork of a public repo to stay private, disabled Actions, and deleted the repo on 2026-12-02. It was rebuilt on 2026-12-03 as a public fork with all branches and the KPI secrets restored. Never make it private, transfer it or detach it. Because it is public, `.env`, tokens, session files, photos of real people and owner/seller data stay out of it.

8. **REI Skill Library:** 21 Claude Co-Work skill files (`.skill`/`.plugin` ZIPs) for distribution to DataSift community via [learn.datasift.ai/claude-skills-rei](https://learn.datasift.ai/claude-skills-rei). Skills teach Claude specific REI workflows when uploaded to Co-Work sessions or Projects.

## Working with Jeff (read first; his frustrations, 2026-10-27/28)

Jeff has had to correct how I work several times in a row. These are standing rules:

- **Talk like a human.** Plain words, short sentences. Say what happens to his records,
  texts and money, not which function changes. No code names, jargon or internal labels
  unless he asks. If he says it doesn't make sense, rewrite it more simply; don't repeat it.
- **Don't push him for answers.** Lay out the plan, then stop and wait. Don't fire a menu
  of questions right after a long explanation. When a question is really needed, ask one
  clear question.
- **Build only what he asked for.** Don't invent rules, flags, overrides or extra
  machinery. If an idea is mine and not Jeff's or Ty's (e.g. Ty's deep-prospecting v5
  method), say so plainly and leave it out unless he says yes. On 2026-10-28 I proposed
  blocking out-of-state numbers and heirs, plus "tie/untie" override flags. Jeff:
  unnecessary, bulky, and it risked dropping real heirs. None of that came from him.
- **Don't overcorrect after a mistake.** A reprimand means fix the actual problem, not lock
  down the whole pipeline. After the wrong John Webster (2026-10-27: a same-name stranger in
  Idaho named as the heir), what he wanted was deeper research when the wrong person is
  possible, and a stop to ask him only when it is really unclear.
- **Repeat back before building** anything big, or whenever he asks. Then wait for his yes.

## Commands

```bash
# Setup
pip install -r requirements.txt
playwright install chromium
cp .env.example .env  # then fill in credentials

# Run
python src/main.py daily                          # new notices since last run
python src/main.py historical                     # last 12 months of data
python src/main.py daily --split                  # separate CSV per county+type
python src/main.py daily --counties Knox          # only Knox county
python src/main.py daily --types foreclosure,probate  # only specific types
python src/main.py daily -v                       # verbose/debug logging

# Comp package (boundary-filtered comps + dual-track ARV + rehab + buyers -> Excel)
python src/comp_package.py --address "158 Old State Rd" --zip 37914 \
    --beds 2 --baths 1 --sqft 1946 --year-built 1938 \
    --bbox "35.996,36.016,-83.895,-83.840" --streets "old state|nash rd|seahorn"

# Post-walkthrough package (comps + rehab matrix + walk findings + exits + dispo, Sift-linked)
python src/post_walkthrough.py --walkthrough-template     # writes walkthrough_template.json
python src/post_walkthrough.py --address "158 Old State Rd" --city Knoxville --zip 37914 \
    --bbox "35.996,36.016,-83.895,-83.840" --streets "old state|nash rd|seahorn" \
    --walkthrough walk_158.json --buyers output/buyer_sweep_37914_20260723.json \
    --outreach output/dispo_skiptrace_158.json
python src/post_walkthrough.py --address "..." --sold-json output/zillow_37914_sold.json  # free re-run

# DataSift preset/sequence management
python src/main.py manage-presets --discover                      # list all presets and sequences
python src/main.py manage-presets --add-sold-exclusion            # add Sold exclusion to all presets
python src/main.py manage-presets --create-sold-sequence          # create Sold cleanup sequence
python src/main.py manage-presets --all                           # discovery + update + sequence

# SiftMap sold property tagging
python src/main.py manage-sold --months-back 12                   # tag sold properties (last 12 months)
python src/main.py manage-sold --counties Knox --min-sale-price 5000

# Courthouse photo import (build 1.0.28+)
python src/main.py photo-import --folder ./photos --photo-county Knox --photo-type probate
python src/main.py photo-import --folder ./photos --photo-county Knox --photo-type eviction --skip-obituary
python src/main.py dropbox-watch                                  # auto-poll Dropbox for new photos
python src/main.py dropbox-watch --poll-interval 300 --max-polls 5  # 5-min interval, 5 cycles
python src/main.py dropbox-watch --no-delete                      # keep photos in Dropbox after processing
```

All source files are in `src/` and imports assume `src/` is the working directory. Run from project root with `python src/main.py` or set `PYTHONPATH=src`.

## Architecture

**Data flows:**
- **Web scrape:** `main.py` → `scraper.py` → `captcha_solver.py` → `notice_parser.py` + `foreclosure_filter.py` → enrichment → CSV
- **PDF import:** `main.py` → `pdf_importer.py` (pypdfium2 → `image_utils.py` OCR) → enrichment → CSV
- **Photo import:** `main.py` → `photo_importer.py` (OpenCV → `image_utils.py` OCR → `llm_parser.py`) → enrichment → CSV
- **Dropbox watch:** `dropbox_watcher.py` → `photo_importer.py` → enrichment → CSV (auto-polling loop)
- **Market Finder:** `extract_market_finder.py` → DataSift Market Finder (Playwright) → paginate all ZIP + neighborhood data → JSON → `generate_knox_report.py` → 7-sheet Excel

- **main.py** — CLI entry point. Parses args (`daily`/`historical`, `--split`, `--counties`, `--types`, `-v`). Filters saved searches by county/type, orchestrates scrape → dedup → export, logs run summary stats.
- **scraper.py** — Playwright browser automation. Reuses saved session cookies when possible, falls back to fresh login. Selects each saved search from the Smart Search dropdown (triggers ASP.NET postback), paginates results (50/page max), clicks each View button to open notice detail pages. Uses `last_run.json` for daily mode state, `cookies.json` for session persistence.
- **captcha_solver.py** — Solves reCAPTCHA v2 via **2Captcha API** on every notice detail page. Sends websiteURL + sitekey, gets back a `g-recaptcha-response` token, injects it, clicks "View Notice". Retries up to 3 times. This is the primary bottleneck (~10-30s per notice).
- **notice_parser.py** — Extracts structured fields from raw notice text using regex. There are NO structured HTML fields on the site — address, owner, dates are all embedded in free-text notice bodies. Defines the `NoticeData` dataclass used throughout.
- **foreclosure_filter.py** — Filters foreclosure search results to only keep real first-to-market trustee sales. Matches against observed title variations (substitute/successor trustee sales). Non-foreclosure notice types pass through unfiltered.
- **data_formatter.py** — Deduplicates by address (keeps most recent), then converts `NoticeData` list to Sift upload CSV. Split mode produces `{county}_{type}_{timestamp}.csv` files.
- **config.py** — Credentials (from `.env`), ASP.NET element selectors, saved search definitions, rate limiting constants, paths, image processing thresholds.
- **image_utils.py** — Shared OCR utilities used by both `pdf_importer.py` and `photo_importer.py`. Exports `fix_rotation()` (Tesseract OSD) and `ocr_page(image, psm)` with configurable page segmentation mode. Handles Tesseract binary detection.
- **photo_importer.py** — Courthouse phone photo import. OpenCV preprocessing chain (EXIF transpose → blur check → bilateral filter → perspective correction → Otsu threshold) → Tesseract OCR (PSM 4) → LLM parsing → NoticeData. Supports all 7 notice types.
- **dropbox_watcher.py** — Cursor-based Dropbox folder polling. Downloads new photos, resolves county + notice_type from folder path (`/Knox/eviction/photo.jpg`), processes through photo_importer, deletes from Dropbox after success. State persisted to `dropbox_state.json` + `photo_state.json`.
- **report_generator.py** — Generates per-record PDF deep prospecting reports using reportlab. Includes property summary, signing chain with phone tiers, valuation, deceased owner detection. Output to `output/reports/`.
- **extract_market_finder.py** — Playwright automation to extract ALL ZIP code + neighborhood data from DataSift Market Finder. Handles styled-component dropdowns, pagination (20 rows/page), Beamer popup dismissal. Outputs JSON. See "Market Finder Extraction Patterns" below.
- **market_analyzer.py** — ZIP code scoring engine. 6-factor weighted composite (Distress 30%, Value 20%, Equity 15%, Tax Delinquency 15%, Competition 10%, DOM 10%). Grades A/B/C/D, budget allocation across top ZIPs. Reads from scraped notice CSVs in `output/`.
- **drive_uploader.py** — Google Drive upload via service account. `upload_file()` (generic, returns webViewLink) and `upload_csv()` (CSV-specific, returns file ID).

## Key Domain Rules

- **Foreclosure filtering is critical.** Not all notices from "Foreclosure" saved searches are actual foreclosures. The scraper parses each notice's full text and only includes ones with trustee sale language. See `INCLUDE_PHRASES` / `EXCLUDE_PHRASES` in `foreclosure_filter.py`.
- **Probate owner_name** should be the Personal Representative/Executor/Administrator — not the deceased.
- **Owner names** in foreclosure notices typically appear after "executed by" in the deed of trust language.
- **Rate limiting:** 2-3 second random delays between requests, 3 retries per page.
- **Address dedup:** Same property can appear in multiple notices; `data_formatter.deduplicate()` keeps the most recent.

## Output

CSV files land in `output/` (gitignored). Logs go to `logs/` with timestamped filenames. Sift columns: `date_added, address, city, state, zip, owner_name, notice_type, county, source_url`.

**Date Semantics (build 1.0.30+):** `date_added` = the date WE added the record (the pipeline run date, stamped in `run_enrichment_pipeline`), so a daily run shows today. The legal notice's publication date lives in its own field/column, `date_published` / "Notice Publish Date" (parsed by `notice_parser` / the scraper results grid). PDF/photo imports set `date_added` explicitly (preserved, not re-stamped); CSV re-import preserves both columns. Downstream that needs the filing date (DOD sanity check, DataSift Probate Open Date, the month tag, dedup tie-break) uses `date_published` (fallback `date_added`).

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

## Two-Way SMS Agent (build 1.0.38, 2026-08)

`src/sms_agent/` sends outreach, reads replies in real time, classifies them, writes the result back to DataSift (phone status, opt-outs, lead status), and hands positive responses to a prospector in Slack. Full runbook: `src/sms_agent/README.md`.

**The constraint that shapes the whole build: DataSift webhooks CANNOT see an inbound text.** DataSift released webhooks as a **sequence ACTION**, so the trigger surface is exactly the ten sequence triggers, all of them CRM state changes (`Property Status Change`, `Property Assignee Change`, `Property Tags Added/Removed`, `Property Lists Added/Removed`, `Task Created/Completed`, `SiftLine Card Created/Moved`). There is no SMS-received trigger, no conversation event, and DataSift does not send SMS itself (it hands off to smrtPhone/Twilio/Plivo; drip campaigns have no documented reply-exit either). **smrtPhone's webhooks are the inbound leg**: `smsIncoming` (`smsId, from, to, message, date, callerIdName, userName, contactName, source`), `smsOutgoing`, `smsDeliveryCallback` (`status`, `failure_reason`), `addNumberToDNT`, `addNumberToDNC`. Both vendors post to the same receiver. Conversation replies go out over the smrtPhone API (`POST phone.smrt.studio/sms/send`, header `X-Auth-smrtPhone`), which is TEXT-ONLY, so only the original auction-screenshot MMS still needs the browser path in `mms_sender.py`.

**Voice comes from the `text-touch-builder` skill's message recipe**, not from defaults: warm, positive, properly capitalized, one easy question per message, under 160 chars, street line ONLY (never the full address with zip), first-real-name-token hygiene (initials-only / companies / trusts get owner-of-the-address wording), and the rule the whole program rests on, **never name the list** (foreclosure, auction, probate, inherited, tax, lien, code violation, eviction, divorce, bankruptcy, "behind on") because **the seller should feel found, not targeted**. Soft no vs hard no is noted on every NOT_INTERESTED since soft nos become follow-ups. STOP or hostility gets NO reply at all, not even an apology. `knowledge/playbook.md` is the editable system prompt.

**Identity is anchored to the ASSIGNEE, and we never say a company name** (Ty: a named company is litigation bait). The record's `assigned_to` uuid resolves through `config/sms_senders.json` to a first name, so an Adriana-assigned record signs as Adriana and Adriana is who calls; an unmapped uuid means the thread goes out UNSIGNED, never a guessed name. The agent describes itself by locality built from the record's own county ("a local buyer here in Blount County"). `cli.py senders [--record <uuid>]` shows what resolves. **The responder is given almost nothing** on purpose: owner first name, street line, city, county. Valuation, equity, distress flags, vacancy, beds/baths/sqft and every list tag are withheld from the prompt entirely, so there is nothing to leak. The validator hard-blocks any draft naming a dollar amount, naming the list, carrying a link or a zip code, over 320 chars, asking two questions, or self-identifying as automated.

**Two send transports (`SMS_AGENT_TRANSPORT`), because Ty believed smrtPhone had no API.** It does, for TEXT: `POST phone.smrt.studio/sms/send` with header `X-Auth-smrtPhone` (key from Admin > API Tokens). What has no API is **MMS**, which is what forced the browser route on the original auction-screenshot send; replies carry no image, so the API is the right transport here. `session_sender.py` is the fallback, driving the web app's Compose Message modal via `smrtphone_state.json` (reusing the mms_sender mechanics: context-level microphone permission or the dialer's Allow-microphone modal covers the compose UI and silently times out every send; the compose button is icon-only and targeted by POSITION at ~[80,63]). `auto` prefers API and falls back only on a transport failure, never a 4xx. **The session path sends from the account default caller ID only**, so sticky senders and per-number caps do not apply there and `doctor` says so.

**smrtPhone API key is VERIFIED LIVE (2026-08-10).** Auth probe: `POST /sms/send` with NO params returns 400 "Missing required parameter(s): from, to, message" on a valid key and 403 on a bogus one, so that is the clean credential check and it cannot send anything. Do NOT probe `GET /dialerConfigs`: it 405s on GET and serves the web app HTML on POST regardless of key, proving nothing. Prod transport is `api`; the browser session stays a local-only fallback.

**Cloud deployment (Fly.io, `fly.toml` + `deploy/Dockerfile`).** Four deliberate choices: ONE machine with the worker as a thread inside the receiver (`SMS_AGENT_INLINE_WORKER=1`), because SQLite is single-writer and two machines would fight over one volume; `auto_stop_machines = false`, because a stopped machine drops a webhook and there is no replay; a persistent volume at `/data` holding the event log, `sms_numbers.json` and `sms_senders.json` (editable without a redeploy via `fly ssh console`); and NO Playwright in the image since the API transport works. **`src/sms_agent/crm_standalone.py` is what makes this possible**: a self-contained reisift client (`authorization: Api-Key <key>`, `REISIFT_API_KEY`, base `apiv2.reisift.io`, 429 backoff that parses the server's "available in N seconds" hint) so the cloud box needs no Deal Room checkout on disk. `crm.py` prefers the shared CRMClient and falls back to it.

**Number pool is OWNER-BOUND, 18 numbers at 25/day = 450/day.** Pulled 2026-08-11 from smrtPhone Admin > Phone Numbers, which has NO public API: `/phoneNumbers` and `/callerIds` return the SPA shell to an API key. The route is the web session plus the FOSJsRouting trick (`GET /js/routing?callback=fos.Router.setData` dumps ~1,187 routes) which finds `POST /phoneNumbers/filtered`, a DataTables endpoint like `/logs/calls/filtered`; fields come back as HTML fragments and need parsing. 21 numbers total, 3 excluded (Website 865-324-1736 on the Inbound Calls flow, Ty - Dispo 865-338-9203 on the Ty Test flow, and Adriana Test Flow 865-273-0739), leaving Adriana 9 and Tinaa 9. **`config/sms_numbers.json` is keyed by the caller who owns each number** and `sender_pool.assign(phone, owner)` prefers that caller's numbers, because the thread is signed by the assigned person and a homeowner who calls the number back must reach the same person the text claimed to be from. A sticky number wins over owner preference: changing numbers mid-thread is the worse problem.

**Autonomy ladder (`SMS_AGENT_PHASE`), because the phone number is the asset:** 1 classify + write phone status/opt-outs, 2 + escalate and flip CRM status, 3 + draft replies held in Slack for approval, 4 + auto-send a narrow gated intent set. **Phase 2 already delivers the prospector handoff with zero AI-authored text sent.** `SMS_AGENT_DRY_RUN=1` independently blocks every CRM write and every send.

**Guardrails, each from a specific failure mode:** human takeover wins instantly (an `smsOutgoing` we did not author means a person typed it -> pause the thread, cancel every queued AND held message); opt-outs are decided by regex and never by a model, and cover natural language ("stop texting me", "take me off your list") not just the STOP keyword; 6-turn cap; **two send windows that must both agree (Ty, 2026-08-28): our own 9am-6pm Eastern in one fixed timezone (`SMS_AGENT_BUSINESS_*`, so no reply lands when nobody here can take the callback) AND 9am-6pm recipient-local from the area code (`SMS_AGENT_QUIET_*`, the compliance half, which a fixed zone cannot express since 9am Eastern is 6am in California)**, with up to 30 min of wake jitter so a night's backlog is not one 09:00:00 burst; sticky sender number per conversation (switching mid-thread reads as a spam farm); per-number daily cap + pacing; a hard output validator that blocks any draft naming a dollar amount, carrying a link, over 320 chars, asking two questions, or self-identifying as automated; a 0.80 confidence floor; and `sys_`-prefixed system tags so our own writes never re-trigger the sequences that called us.

**The loop is complete both directions.** `seed.py` renders outreach touches from `knowledge/touches.py` (the text-touch-builder pools, kept in sync with the skill) and queues them through **the same outbox as every AI reply**, so outreach gets no private send path and inherits suppression, quiet hours, per-number caps, pacing and the sticky sender. Seeding also registers `phone_map`, which is how a reply later finds its record. Staged as HELD; `release --touch N` is the deliberate go/no-go. `digest.py` is the daily readout: funnel on top, work queue underneath (drafts awaiting approval, threads a human took, soft nos old enough to rework, send failures, and a warning when webhook events sit unprocessed for a day, meaning the worker is down). Soft nos close separately from hard nos because the playbook works them again later.

**Backfill proved the classifier on REAL replies before anything was wired.** smrtPhone already syncs inbound SMS into the CRM as `owner.sms.received` activity events, so `backfill.py` replays them through the live classifier read-only. First run (24 records from the June MMS send, 9 real replies): classifier correct on all 9 (5 on rules, 4 on the model). **The finding that changed the code: 5 of the 9 replies came from a DIFFERENT number than the one we texted.** People answer from whichever line is in their hand, so mapping only the target number leaves most replies unroutable. `crm.map_all_phones()` now maps every phone on a record, called from `seed.queue` and `map --all-phones` (219 extra numbers across those 24 records). Also caught: *"I'd like it get the house tho in auction if it's cheap enough"* is a BUYER, not a seller; the model read it OTHER at 0.55, under the floor, so it drafts for a human instead of paging a prospector.

**`selftest.py` is the test harness: 69 assertions, zero network, throwaway DB, every outbound edge stubbed. Covers the engine AND the FastAPI surface (wrong secret, empty secret, IP allowlist, retry dedupe, malformed body, non-object payload, health).** Safe to run any time with production credentials loaded. It ASSERTS rather than prints, because the failure mode this codebase keeps rediscovering is a run that reports success while doing nothing. It has already caught two real bugs (both below).

**Two traps caught during the build, both silent:**
- **`numbers.py` shadowed the stdlib `numbers` module** when the CLI ran as a script (its own directory lands on `sys.path` first). That broke pydantic inside the Anthropic SDK, the exception was swallowed, and EVERY classification silently degraded to the weak keyword fallback while still returning a plausible answer. Renamed to `sender_pool.py`.
- **The model invents an identity.** With no name configured it introduced itself as "Alex". Unresolved identity now means the agent is explicitly told it has NO name and NO company name, rather than being left to fill the gap.
- **Name hygiene greeted people by their surname.** `clean_first("E A Henry")` took "the first token of length 2 or more", which walks past the initials and lands on the SURNAME, so an initials-only owner got "Hi Henry!". The fix is positional: on a multi-token name only the tokens BEFORE the surname can supply a first name, and if they are all initials there is none. **This bug was shipped in the text-touch-builder skill too** and is fixed in both.

**Knowledge base = `src/sms_agent/knowledge/playbook.md`** (the system prompt): DataSift Call Playbook, 4 Pillars of Motivation, handoff triggers, hard rules, adapted to SMS. Edit the file, not the code. The flywheel worth building next is pointing the three coach skills' grading engine at the agent's own threads, so the texter is graded by the same rubric as the humans.

**Open items:** the DataSift webhook payload shape is unverified (`handle_datasift` logs and resolves defensively, writes nothing); smrtPhone's DNT *write* route is undocumented (only the webhook is), so `add_to_dnt` tries plausible paths, always suppresses locally, and Slack-alerts on failure; smrtPhone webhooks are unsigned and its logs purge after 30 days, hence the secret URL path, optional IP allowlist, and the local SQLite event log; Slack is post-only until a real Slack app replaces the incoming webhook.

```bash
python src/sms_agent/cli.py selftest                  # 69 assertions, zero network, safe any time
python src/sms_agent/cli.py backfill --queue output/mms_send_queue.csv   # classify REAL past replies, read-only
python src/sms_agent/cli.py doctor                    # wiring check, live transports, the webhook URLs to paste
python src/sms_agent/cli.py seed --csv export.csv --touch 1   # outreach preview (--queue stages, release sends)
python src/sms_agent/cli.py digest                    # daily funnel + work queue
python src/sms_agent/cli.py senders --record <uuid>   # which caller name a record signs as
python src/sms_agent/cli.py map --csv output/mms_send_queue.csv   # phone -> record backfill
python src/sms_agent/cli.py simulate 8652548712 "how much are you offering"
python src/sms_agent/cli.py serve                     # receiver
python src/sms_agent/cli.py work --loop               # worker (separate process)
```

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

**Condos: foreclosure keeps them, probate rejects them (user, 2026-10-12).**
"If a condo passes our buy box in every way, it can stay." `check_buy_box(row,
notice_type=...)`: a foreclosure condo or townhome (unit-ownership legal
description or a unit designator in the street) passes when every other rule
passes; probate, and any call with no notice type, still rejects it, as does
probate's post-enrichment structure-type check. The one-run
`SIFTSTACK_ALLOW_CONDOS` switch used on 2026-10-12 is gone.

**Second gate, after enrichment (`src/post_enrich_gate.py`, 2026-09-25).** The
user does not buy a property that is **sold recently: within 3 years for
foreclosure, 2 for probate** (foreclosure went 3 -> 2 on 2026-09-25 and back to
3 on 2026-10-09, for all foreclosures), **or, for PROBATE ONLY, under 15%
equity**. The equity check was dropped for foreclosure on 2026-10-12 (user): the
value-spread stop-and-ask (SiftMap value minus the petition's unpaid principal,
$100k or less goes to the user) already covers it, so a low-equity foreclosure
now lands on that list instead of being deleted. **MLS-listed
foreclosures are no longer deleted (2026-10-09):** the record stays, its lead
status is set to `listed` (PATCH `status`, read back), it gets a Message Board
post, and it is NEVER skip traced, so the user can work it with the listing
agent. Every FTM call and mail preset already excludes status `listed`, so it
stays out of the call queues with no preset change. Those facts come from DataSift itself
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

**Probate differs (user, 2026-10-08, "for now"):** MLS is not checked for
probate at all (no exclusion, no tag). Instead, probate excludes by
DataSift's enriched `structure_type`: condos, mobile/manufactured homes, 3+
units and non-residential use go; Single Family and Duplex pass; unknown or
blank passes. "Residential-Vacant Land" is kept with a Message Board note,
because DataSift called Sherman's brand-new house vacant land and the Assessor
had already confirmed a structure. Foreclosure runs no property-type check here.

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

**THE TREASURER HAS REQUIRED A CAPTCHA SINCE 2026-10-27** (Cloudflare Turnstile; every search
answers HTTP 403 `captcha_required`). `search_owner_name()` used to swallow that and return
`[]`, so this fallback quietly found nothing and wrote no note. It now raises
`TreasurerBlocked`. The check stops after the first refusal and writes `Treasurer Check:
Not checked: the Treasurer site requires a captcha. The Assessor found nothing, so there is
likely no property. Check by hand if worth it: https://oktaxrolls.com/search/Tulsa`. Jeff
(2026-10-28): no paid solve. If the Assessor has nothing, there is likely no property anyway,
and he checks by hand when he thinks it's worth it. The check is passed once per browser
session (the site's `human.js`), so a paid solve would cost about $0.0015 per run, not per
search, if he ever changes his mind.

### Address already in the CRM (2026-11-02)

`processed_cases.crm_check_rows()` runs in `--create` once addresses are known,
before the buy box and before anything is written or billed. **A probate whose
address is already in the CRM is never written**, whether the record carries this
case (already processed) or anything else (a foreclosure, an older list, another
probate). A row whose check could not run is skipped too; re-run it. Skipped rows
are listed in the run's log under `ADDRESS ALREADY IN THE CRM`; clean rows carry
on. Search is by address alone, so a same-street match in another town is skipped
too. There is deliberately no override (user, 2026-11-02): do not add one, and do
not offer `Not A Duplicate`, which is a foreclosure-only column.

### Probate has no recent-sale rule; equity numbers (2026-11-02)

The post-enrichment gate's sale window is foreclosure only: on probate a recent
$0 deed is usually the inheritance itself. Under 30% equity is removed from the CRM
and never traced, on every probate run, and a record with no equity number is kept
and traced. A SiftMap disagreement is fine unless it shows a totally different
owner, which gets flagged for a human.

### Deep prospecting: our research trumps SmartSkip (Jeff, 2026-11-02)

`deep_prospect_run.py finish` refuses without `dp_research.json` in the run folder
(fields in `dp_board_split.load_research`). Research sets the labels, the real
relationships, who is dead or not family (never scored), and who SmartSkip missed. A
call-first label must name its source (filing, obit, county, deed, conversation). Read
the Message Boards and the obituaries FIRST; a probate's filing and signing chain
usually settle who holds title and who is alive, so do not ask Jeff what they already say.

- **Phone list:** a new number reaches the record only at Dial First or Second. On a
  DEEP PROSPECTED record, an older number below Second also comes off, whatever skip
  trace found it. A record NOT deep prospected never loses a number: `dp_board_split.py`
  refuses without the `SmartSkip Skipped` tag. Never removed: a number a caller marked
  (any status but UNKNOWN), or the last numbers on a record (the list is never emptied).
  A number comes off only after the post is confirmed on the board.
- **Post and PDF share one layout:** owner of record, alive or dead, who to call, then one
  line per person with numbers separated by semicolons. Earlier scores are kept in
  `state.json` (`tiers`), so re-running finish never pays Trestle twice.
- **On-record marks, board post only (Jeff, 2026-12-09, eb6ce1f):** a number that is ON the
  record AND tagged Dial First/Second is written `★ 918-555-0100 ★` every time it appears
  (also a `...0100` shared-number reference), and its person's name is in CAPITALS everywhere
  in the post. SmartSkip sends relatives in capitals, so `mark_on_record()` writes every other
  name in normal case, even on a post with nothing starred: capitals mean only "on the record".
  A key line explains the marks. The board is PLAIN TEXT: markdown `**` and HTML `<b>` /
  `<strong>` were tested live (Sold record 14795 S Hickory Pl) and print as typed. The PDF
  is unchanged. Capitals are safe for texting: `death_check` matches names case-insensitively,
  and the greeting lookup ignores all-caps names.
- **Wording trap:** `sms_agent/death_check.py` bans every first name on a line containing
  "obituary", "funeral" or "decedent". Write "obit" on any line naming a living person,
  and keep the living out of a sentence that says someone died.
- **Run folders:** `SMS_AGENT_DP_RUNS_DIR` sets the one folder for every checkout. The SMS
  agent holds a record whose run folder it cannot find.
- **Repair:** `python src/dp_board_split.py --run-dir <folder> [--commit]` brings a record
  written under the old rules up to these, using its `dp_research.json`.

### SmartSkip: one order, paid from the balance, never the card (2026-11-02)

Jeff's hard rule. `batch` puts every record in ONE order; `start` is refused without
`--only-one`, and refused within an hour of another order, so a run of singles cannot
happen. `charge` pays once with `POST /bulk-skip/payment-intent {bulkSkipId,
paymentSource: "wallet"}`, read out of the web app's own bundle, and no card is named.
A short balance, or anything but a clean balance payment, stops with the order still
open: there is no card fallback. `smartskip_trace.pay()` refuses in `src/`. `/wallet/balance`
is in CENTS. The results are split back to each record's run folder by property address.

### Deep prospecting: title check before the order, SiftMap obituary check after (2026-11-25)

Two free checks around the SmartSkip order. Neither has run on a live order yet (no new
deep prospects at the time), so read both outputs closely on the first one.

**Title check (`src/dp_title_gate.py`).** Ty's Level 2 (ownership) before Level 3
(SmartSkip relatives). `batch` compares each search person with the county title holder
from the owner profile. Only questionable records reach Jeff (his words: "I dont need to
review all failures... just close and/or questionable ones"):
- **Clean, ordered.** The person is on title at this parcel. A middle name the county has
  and the search lacks goes to SmartSkip as `Middle Name` ("John Smith" -> "John E Smith").
- **Held for Jeff, not in the order.** Middle initial or Jr/Sr differs; same surname,
  different first; initial-only or family-trust title; parcel street type differs (Pl vs
  Ave, `owner_profile.near_street`); a deed in the last 2 years out of their name; a deed
  from them to family (the Chiu case).
- **Skipped, listed only.** Different family, company with no person, no parcel, or sold
  to someone else more than 2 years ago.
- Row keys in the `batch` list: `title_ok: true` orders a held record after Jeff OKs it.
  `root_owner: true` marks a decedent or Fulton-style root owner who may not be on title;
  an off-title match is then held, not skipped.
- **After the order, the age check.** A SmartSkip subject too young to have bought the
  house is a STRONG identity finding, so `finish` waits for `--mixup-call`. 521 N Tacoma:
  the "John Smith" found was 36 and the owner bought in 1989.
- Replay on 44 past runs: 38 clean, 5 held, 1 skipped, each for a real reason.

**SiftMap obituary check (`src/siftmap_obituary.py`).** The plan upgrade put obituary data
in SiftMap. `GET map.reisift.io/properties/detail/{dataflik_id}/` carries
`obituary_history: [{full_name "SHERRI COLLINS", death_date "2026-08-13", obit_id}]`
(first and last name only) and `distressor_data.is_obituary_property`.
- **What it means:** 7 of 7 SiftMap deaths matched our research and dates. It only knows
  deaths of names on title, and it misses some (Russell Thomas, died 2026-07-30: empty;
  612 N Date: flagged, no name). **A hit confirms a death. Empty proves nothing.**
- **`charge`** runs it per record after SmartSkip. It saves `siftmap_obituary.json` and adds
  a block to `owner_profile.txt` with one of: the searched person's obituary (noting when
  SmartSkip says alive), a co-owner's, one matching a SmartSkip relative, a name-less
  flag, or "none, which proves nothing".
- **`finish`** re-runs it if missing or failed. A failed read is never "no obituary".
  It refuses, until `--siftmap-call "<Jeff's decision>"`, when:
  - the check could not run;
  - `--owner-status alive` but SiftMap has that person's obituary (when sources disagree,
    assume dead);
  - a relative SiftMap shows as dead is not in `dp_research.json` `dead` or `not_family`.
- A SiftMap death goes on the board under the owner status line, so the SMS agent's death
  check bans that name.
- SiftMap is NOT accepted as `--status-proof` for dead. An obituary confirmed against
  family, or a filing, is still required.
- **Key:** SiftMap needs the working `DATASIFT_API_KEY` from the main SiftStack `.env`. The
  deep-prospect checkout's copy was dead on apiv2 and SiftMap (401) and was replaced
  2026-11-25. Tests: `tests/test_dp_title_gate.py`, `tests/test_siftmap_obituary.py`.

### Ancestry.com free search on every death check (Jeff, 2026-12-09)

Death searches use Ancestry's FREE search in addition to Find a Grave. `src/ancestry_free.py`
does one logged-out GET of `ancestry.com/search/categories/34/` (Death, Burial, Cemetery &
Obituaries) with no account and no Playwright. Results are JSON in the page
(`window.__PRELOADED_STATE__`). It is NOT Ty's `ancestry_enricher.py` (paid All-Access
login + Playwright), which stays untouched and unused.
- **What free shows:** full name with middle name, the death YEAR and county (day and month
  are hidden), and on some rows the spouse, parents, children and siblings. Sources: the Find
  a Grave index, the cemetery/funeral home collection and the Newspapers.com indexes.
- **Wired into `obituary_check.check()`**, so `start`/`batch` run it on every record. It only
  runs when the web is used (`pages is None`). The result goes under `"ancestry"` in
  `obituary_check.json` and in its own section of the report.
- **Matching is strict** (`ancestry_matches`), because the search is fuzzy:
  - first and last name must match, and a known middle name must not conflict;
  - the visible death place must name the state.
  Relatives are shown for a human to read and are never a reason to drop a row: the index
  has the widow Pollie Soward as "Bollie".
- **Verdict:** a dated Ancestry death record lifts NO OBITUARY FOUND / UNRELATED / DIFFERENT
  PERSON / OWNER IS A SURVIVOR / SPOUSE'S OBITUARY to `POSSIBLE (Ancestry death index: ...)`
  (when sources disagree, assume dead; POSSIBLE keeps the owner's name out of texts). It
  never makes CONFIRMED. No verdict prefix is new, so the SMS agent's `_owner_maybe_dead`
  reads it unchanged.
- **Failures:** a blocked page or a sign-up wall reports "could not run", never "no records".
  An empty result proves nothing. Ancestry lags on very recent deaths: Russell Wayne Thomas
  (d. 2026-07-30) was not indexed on 12-09.
- **Measured 2026-12-09** (no death year given):
  - Soward (d. 2023) and Highfield (d. 2012) were both found, with year and county.
  - Living Rhonda Thomas and Jennifer G Faulk: 0 matches (Rhonda Thomas returned 188k raw hits).
  - A made-up name: 0 hits.
  - The same day the web search found NO obituary for Soward, and Ancestry still caught the
    death.
- Tests: `tests/test_ancestry_free.py` (fixture: trimmed real Soward page).

### Never deep prospect a record whose number was ever Primary (Jeff, 2026-12-10)

**HARD RULE:** a record where any number was EVER set as Primary is not deep prospected.
Primary means the caller reached the decision maker. The one exception: that number was
LATER marked Wrong or Wrong DNC ("we reached the wrong Kathy"). Wrong is not the same as
No Answer. A number that was Correct but never Primary does NOT block: those records are
still deep prospected. A Primary number later marked DNC or Correct DNC still blocks.
- **Why the activity log, not today's status:** a "No Answer" call result overwrites
  CORRECT with NO_ANSWER, and the presets (07A/07B/08) can filter on phone status but
  NOT on Primary (tested 12-10: no Primary filter key exists; unknown keys are silently
  ignored). On the 12-09 "08 Send to DP" run this let 15 of 137 records through, plus
  Philpot (11260 E 138th St N), whose co-owner had already said "not interested".
  Jeff declined a "Primary" phone tag as a preset fix; he trains callers to re-mark
  Correct after a No Answer on a known-good number.
- **Built:** `src/dp_primary_gate.py` reads `GET /api/internal/property/{uuid}/logs/`
  (free, read-only), collects every number ever set Primary (plus the Primary now), and
  checks each one's status now (or its last logged status). `deep_prospect_run._prepare`
  calls it first, before any order, obituary check or run folder: a blocked record prints
  `SKIPPED ... nothing created or charged` with the number, date and caller. No override.
  A failed log read raises; it is never counted as a pass.
- **Standalone check** (run it right after Jeff names a preset, before the order):
  `python src/dp_primary_gate.py --list records.json` with `[{"street","city","state"}]`
  or `[{"uuid"}]`. Prints SKIP/OK per record and a count. Report only unless `--restore`.
- **Restore (Jeff, 2026-12-10):** a blocked record gets its lead status and call attempts
  put back to what they were before the DP prep moved it. `restore_plan()` reads the log:
  status = the value before the LAST change into "deep prospecting"; attempts = the last
  reset to 0 within 24h of that move, EITHER side (the 12-09 bulk prep reset attempts
  before the move on most records and 21 minutes after it on 561 E 40th St N). Only fields
  still at the DP prep values (status Deep Prospecting, attempts 0) are written, so a later
  human change is never overwritten. Attempts go through
  `POST /api/internal/property/{uuid}/predictivecall-attempts/` (the new TOTAL) and are
  read back; status through `set_property_status`. `_prepare` restores automatically.
- **The restore also marks the Primary number Correct (Jeff, 2026-12-10: "numbers marked
  primary... mark them correct whenever you do the restoration, without touching any other
  number").** This closes the loop where a record back in Prospecting with 5+ attempts and
  its Primary number at No Answer matched 07B again. `correct_plan()` picks ONLY the number
  that is Primary right now, and only if its status is not already Correct and not Wrong,
  Wrong DNC, DNC or Dead (a person's mark; Correct must never overwrite it). A number that
  was Primary once but no longer is stays untouched. `mark_correct()` writes that one full
  phone object (tags kept), re-reads the record and raises unless ONLY that status changed:
  every other number keeps its status and tags, none is added or lost, Primary unchanged.
  This writes to the OWNER record's phones; Jeff authorized exactly this write.
- First use, 2026-12-10, on the 12/9 07B leaks: 12 restored (Prospecting, or the status Jeff
  chose: Not Interested for 8122 E 31st St and 714 W Boston Pl, Mail Only for 10164 E 4th Pl).
  Kept in DP by Jeff: 2538 E 11th Pl, 561 E 40th St N, 10007 S 87th Ave E (Berryman).
- **DNC Primary -> Mail Only (Jeff, 2026-12-10):** when the restore would put a record back
  and a blocking Primary number is DNC (the decision maker asked not to be called), the status
  goes to "Mail Only- DNC or Failed DP", never back to Prospecting. A hang-up cannot be read
  from the log, so Not Interested is still a human call.
- **Keep list (Jeff, 2026-12-10):** `output/dp_primary_keep.json` (gitignored: the repo is a
  public fork and it names addresses) lists records Jeff chose to deep prospect anyway:
  `[{"uuid", "street", "reason", "date"}]`. The gate lets them through (CLI prints KEPT) and
  never restores them. Holds 2538 E 11th Pl, 561 E 40th St N, 10007 S 87th Ave E. Add a
  record ONLY when Jeff says to keep it in DP.
- Checked 12-10: the SMS DP texting presets 09-13 need status Deep Prospecting AND 0-4 call
  attempts, so a restored record (other status, 5+ attempts) is never texted as DP.
- What the gate does NOT fix: the 07B prep still moves these records into DP; the gate only
  catches them when an order is opened. Caller training (re-mark Correct after a No Answer on
  a known-good number) is the only fix at the source (Jeff).
- Tests: `tests/test_dp_primary_gate.py` (21 offline cases).

### Server rewrites and throttling on lookups (2026-11-02)

The server can also drop a LEADING directional and re-space a name: sent
`100 S MAPLE ST W`, stored `100 Maple St`. Four of 43 rows on one batch read as
"never created" and got no notes, board or trace. `_is_server_rewrite()` now matches
these in both `find_property_by_address()` (tier 4) and the `wait_for_properties()`
scan: a direction may be dropped but never changed, and the match must be unique.
`search_by_address()` now waits out a 429. It used to raise, which the lookup read as
"no record", so 11 rows skipped the duplicate check and 8 skipped the equity gate.

### Inherited houses and trusts (2026-11-02)

**A house that came from the decedent stays a lead even if an heir or surviving
joint tenant now holds title** (TOD, survivorship, trust deed to a named person).
Read the deed history: Durbin's search went to zero because title had moved to
Regina Miller. **A home the family owned on its own, with no deed from the decedent,
is not a lead.** A "personal property only" petition can still mean a house passed
outside probate, so check heirs' addresses and deed history before calling it done.
A named trust is not an automatic exclusion unless the filing says personal only.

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

## Tulsa Buyer Finder skill (2026-10-16, built, not yet run on Tulsa)

"Find buyers for my deal", "who's buying in 74112", "refresh my buyer list" = the personal skill
`tulsa-buyer-finder` (live copy `~/.claude/skills/tulsa-buyer-finder/`, backup in
`skills/tulsa-buyer-finder/`). Read-only SiftMap sweep of single-family sales in the last 12 months,
ranks business buyers (an ORDER, never a score), CSV + PDF. Proven on Park Hill 74451 (Cherokee
County) on 2026-10-16: 24 buyers, 241 lookups, zero account changes. Rules: SiftMap only, never CRM
records; the sweep script has exactly two calls (search, detail); three control searches first;
stop and report counts before the detail lookups; every paid next step asked first.

## TinStar sheriff-sale check (weekly, 2026-10-21)

`src/tinstar_sale_check.py` + personal skill `tinstar-sale-check` (full rules there) +
the **auction-date-agent** (`.claude/agents/`), which does this job and nothing else.
**Posts go on the PROPERTY record's Message Board, NEVER the owner's.** Nothing is ever
written to an OWNER record unless Jeff explicitly says so (Jeff, 2026-10-21: "We never,
ever, ever write anything to the owner records without explicitly saying so"). The
first four posts went to owner boards via `post_message_board` and nobody could see
them; the team works on the property board. `datasift_api.post_property_message_board`
/ `get_property_message_board` (`/api/internal/property/{uuid}/message/`, the route
`probate_pr_note.py` and `obituary_crm_push.py` use; it is NOT in the published
spec.yaml, which lists only the owner board). **The CRM is otherwise READ-ONLY here**;
a test fails if the script calls any other DataSift write or any owner-board call. Not on Ty's org chart (Jeff's call).
Live copies: `~/.claude/skills/tinstar-sale-check/` and `.claude/agents/auction-date-agent.md`
(`.claude/` is gitignored). Backups committed in `skills/tinstar-sale-check/` (agent under
`agents/`); after editing a live copy, copy it there and commit. No dist archive on purpose
(private tool with machine paths; same as tulsa-buyer-finder).
The Sheriff's "Foreclosure Sales List" (tcso.org -> tinstar.io/reports) lists every
sale for the next six weeks; a sale date is the first sign an OK foreclosure is really
going to auction. Each Monday the check marks which CRM records now have one.

- **Data:** the report page loads `tinstar.io/api/cases`, plain JSON, no login, no
  CAPTCHA (verified 2026-10-21; ~93 upcoming sales over 7 Wednesdays). The feed also
  carries bidder names/phones/emails and every case since 2020: only the public-report
  columns are kept (`KEEP`). Appraisal = `appraisalTinstar` (what the report shows).
  Zero upcoming sales = failure.
- **Matching is by ADDRESS** (not every record has a CJ number): one house-number
  search per sale, compared through `datasift_api._norm_street`. Exactly one record,
  same street and city = posted to its PROPERTY Message Board (sale date + appraisal + case).
  Street type/direction/spelling/unit/city differences or two records at one address =
  FLAGGED, posted only after Jeff confirms (`post --confirm N`) or skipped for good
  (`dismiss N`). A confirmed or dismissed flag stays that way on later Mondays (the
  first re-run re-asked about a flag already posted; fixed and tested).
- **First live run 2026-10-21:** 93 sales (Oct 21 to Dec 2, 6 recalled), 3 exact
  matches posted (1834 W 64th St, 5334 Redbud Dr, 9243 S 86th E Ave), flag #67
  (TinStar typo "6306 E 24TH PL ST") posted on Jeff's yes, flag #54 (unit number
  written differently) dismissed. Those first posts landed on the OWNER boards (the
  mistake above); all four were re-posted to the PROPERTY boards the same morning and
  read back: one sheriff-sale post each, newest on the board. The four owner-board
  posts are listed in `output/tinstar/state.json` under
  `owner_board_posts_2026_10_21_MISTAKE`.
- A sale can land on a Thursday: holiday Wednesdays move to the next business day
  (Nov 11 Veterans Day -> Nov 12). The post prints the real weekday from the date.
- One post per record per sale date; moved date = change post; recalled after posting =
  one recall post; every post read back off the board.
- **Schedule:** Windows task "TinStar sale check Mondays 9 AM" (`tools/register_tinstar_task.ps1`),
  same triggers as the KPI task (Mon 9 AM, logon, unlock, wake, every 15 min, never
  wakes the PC), launched hidden via `tools/run_hidden.vbs`. Runs from THIS (foreclosure)
  worktree with the OneDrive `.venv` python. Done-state `output/tinstar/state.json`.
  When done it shows a reminder toast (`tools/toast_notify.ps1`) that stays until clicked.
- `search_by_address` has no retry of its own; one CRM 502 killed the first run.
  `_search()` retries; a failed lookup is "error", never "not in the CRM", and more
  than 10% errors fails the run so the next tick retries.
- The old `src/tinstar_scraper.py` (Playwright + regex guesses, never found the feed)
  and its `main.py`/`config.py` hooks were deleted (Jeff, 2026-10-21).

## Tulsa KPI Engine + KPI Bot (daily Slack post + Friday sheet post, 2026-10)

Two pieces, one Slack channel:

| Piece | Code | Posts |
|---|---|---|
| **KPI Engine** | `kpi-engine/pull_kpis.py` (+ `smrtphone_calls.py`) | the short daily summary, **every weekday** |
| Sheet fill | `kpi-engine/fill_sheet.py` | fills the Google Sheet "Tulsa Homebuyers KPIs" (same rules) |
| **KPI Bot** | `kpi-bot/kpi_slack_bot.py` | the big sheet summary, **Fridays only** (far more detail) |

**How it runs.** `.github/workflows/kpi-posts.yml` does the work in GitHub's cloud
(fill sheet -> daily post -> Friday sheet post, in that order). It has **no timer**:
GitHub's cron ran hours late or not at all. Manual "Run workflow" only, inputs
`what` = daily / weekly-sheet-post / both and an optional `date` (YYYY-MM-DD; posts that
day and refills the sheet from that day).

**What presses the button: Windows task "KPI posts 7 AM weekdays"** on Jeff's PC. **Since
2026-11-18 a weekday's KPIs post COMPLETE at 7:00 AM the next weekday** (Friday's, with the
weekly summary and the sheet post, on Monday 7 AM), so late calls are in the post and no
"Updated" post is needed. Before that it was 6:30 PM the same day (task "KPI posts 630 PM
weekdays", renamed). No end date. It runs
`kpi-engine/trigger_kpi_post.ps1` from `C:\Users\dsong\SiftStack-kpi-main` (see below): `gh workflow run kpi-posts.yml`, Friday = `both`,
otherwise `daily`. **It never wakes the PC** (Jeff, 2026-10-05: wait until he opens it).
Triggers: 7:00 AM weekdays, logon, unlock, wake from sleep, and every 15 minutes all day,
so a missed day posts within minutes of the PC being in use, **for the day that was missed**
(passed as `date`, always, since the day posted is never today). The workflow passes that date to the sheet bot as `KPI_AS_OF`, so a Friday post
caught up on Monday still reports Friday's day and week. State in
`kpi-engine/reports/kpi_post_last.txt` (last day posted, so no double posts), log in
`kpi-engine/reports/kpi_post_trigger.log` (written only when something is due). Needs the PC
logged in. Why the extra triggers: on 2026-10-02 the PC slept through 6:30. At 8:56 Saturday
it woke by itself for 8 seconds; Windows started the missed run (StartWhenAvailable), and
sleep killed it (0xC000013A), but Windows counted the missed run as used. Jeff then used the
PC from ~10:40 AM to 12:15 PM Saturday and nothing ran: opening the lid and unlocking is
not a logon, and logon was the only other trigger. So nothing posted until Monday. Read the
System event log (IDs 1, 42, 107, 506/507) before explaining a miss; Modern Standby logs
many wake events that are not someone using the PC.
- Do NOT re-add a GitHub `schedule:` or use a Claude session cron (expires after 7 days).
- The cloud routine that used to press the button (paused) drove Chrome, which breaks
  Jeff's no-screen-takeover rule. Leave it off.
- The older Windows tasks "DataSift KPI Engine" / "DataSift KPI Bot" ran the same engine
  and bot locally (`run_engine.bat`, `run_kpi_bot.bat`). They are disabled; turning them on
  while the GitHub path runs posts everything twice. Never delete them.

**After-hours activity + the next-morning check (Jeff, 2026-11-03). RETIRED 2026-11-18:** posting
the next morning made it unnecessary, so `trigger_kpi_post.ps1` no longer runs `kpi_recheck.py`
(the file and its test stay). History: Activity counts on the day it
happened, never rolled into the next day. Calls and replies after the post used to reach no daily
post at all (Nov 2 posted 100 dials / 11 correct / 0 replies; the full day was 124 / 18 / 5). Every
post now saves its numbers to `reports/kpi_snapshot_<from>_<to>.json`. `kpi-engine/kpi_recheck.py`,
run by the same Windows task, re-pulls each posted day from 6 AM the next day (first time the PC is
open): same numbers = nothing; different = a fresh post headed "Updated KPI's for <day>" with a
one-line list of what changed, then the sheet is refilled from that day. Fridays recheck the weekly
summary too, but not the sheet bot's big post. Checked once per day; a failed smrtPhone or text read
retries every 15 minutes rather than reporting a false change. Numbers that move just because time
passed (not called back yet, reply response time, replies that became a call) are not compared.
Test: `python tests/test_kpi_recheck.py`. Dry run: `py -3 kpi_recheck.py --dry-run`.

**Counting rules (Jeff's, all in `pull_kpis.py`; fill_sheet uses the same ones):**
- Two sources. smrtPhone call log = every call, duration, disposition -> conversations,
  talk time, inbound. DataSift = dials, Jeff's phone markings, message board notes,
  statuses, leads.
- Inbound answered calls always count. Outbound counts only if a person answered
  (smrtPhone dispo Correct/Wrong/etc., or undispositioned but the number is marked
  Correct/Wrong in DataSift). Correct numbers = only what was marked in DataSift.
- A same-day "VM / no answer" message-board note on the record = voicemail, even if the
  number was marked Correct/Wrong (the greeting said a name). "answer/answered" = talk;
  "no answer / didn't answer / nobody answered / answering machine" = voicemail.
  "VM TXT" (voicemail text; also VMTXT, VM/TXT, VM text) is only written when the owner
  did not answer, so it is always a voicemail, even if other words in the note look like talk.
- Conversation = reached a person AND (1 min+ OR an owner call with a same-day talk note or
  owner-outcome status: Not interested / a lead). This includes wrong-number calls of 1 min+.
- Slack lines must add up: Reached = owner + inbound callback + someone else (wrong #);
  Conversations + brief pickups = Reached; 2 min+ is separate. Qualified = Cold/Warm/Hot.
  Follow-up tasks = tasks with "follow" in the title.
- **Leads (Jeff, 2026-10-30) = exactly Lead, New Lead, No Contact New Lead, Nurture New Lead,
  Cold, Warm, Hot, Ghosting Lead.** Not Interested is NOT a lead. The post breaks leads down
  by those statuses.
- **The 2026-10-30 post layout:** every line carries a bracketed description (Jeff: visually
  clean, extremely clear). Sections CALLS / NUMBERS / CONTACT / LEADS / BY CALLER / TEXTS.
  Fridays post it twice: the day, and Monday-Friday (`--week-of`, "Weekly summary"), plus the
  sheet bot's summary. New numbers and their rules:
  - Call length bands (under 30s / 30-60s / 1-2 min / 2 min+) count LIVE pickups only, so they
    add up to Reached. Dial hours = first to last dial per caller per day (smrtPhone).
  - Missed callbacks = inbound calls nobody answered, one per number, and how many we have not
    called back since.
  - Correct, all = numbers newly marked that day/week (a number marked earlier is never counted
    again); Correct, live pickup = of those, a smrtPhone-counted pickup on that number that day.
  - **Right-party contact (Jeff, 2026-10-30, "it is so simple") = a person reached by a
    pickup, callback or text reply on a number whose status is Correct AND that is the
    owner's primary phone, read right before the post. Phone tags do NOT matter.** Correct
    but not primary = secondary contact (relatives / secondary decision makers), its own
    line, not in the contact rate. Not Correct = neither. Shown as total / call / text only
    (a record reached both ways counts under call). A NO_ANSWER status whose last other
    status was Correct stays Correct (`sms_kpis.contact_role`). Only PROPERTY ids count:
    smrtPhone's crm link also carries the owner's id, which once counted every owner twice.
  - Records reached out to (top of the post) = records called or texted. Contact rate = right-party
    contacts / records reached out to (was: records worked = dialed, texted, or
    reached). Contact check (Jeff's cross-check) = records newly set to a lead status or
    Not Interested / records worked.
  - Text confirmed = within 14 days after a text reply, the number was marked Correct (by
    hand or by the agent) or the record became a lead / Not Interested. Record ids travel
    from the PC to GitHub only as sha256 hashes (`sms_kpis.rec_hash`).
  - Reply rate divides by people whose text was DELIVERED. Reply response time = median from a
    reply to our first call or hand-typed text (opt-outs and wrong numbers left out). Replies
    that became a call = they called us, or our call ran 1 min+. Sending-number flags are read
    from the SMS agent's cached NumberVerifier data in its DB, never fetched by the KPI run.
  - Records reached over time (Friday post) = a hashed ledger in GitHub's Actions cache
    (`kpi-engine/reports/ledger.json`), started 2026-10-30. Back-filling it to the first
    calling day means reading every record touched since: needs Jeff's yes.
- **Audit line (2026-10-02):** every post lists `smrtPhone calls over 2 min not counted:
  time + reason` (or "none") so a miss surfaces the same night. Also a ⚠️ line when
  smrtPhone outbound calls differ from DataSift dials. If smrtPhone login fails the post
  says "DataSift only".
- Known cosmetic gap: the report file's Daily trend table does not subtract an excluded
  (admin) user's markings, so its Correct can read 1 higher than the total. The total and
  the Slack post are right.

**DataSift caps the activity log at 100 rows per request (since 2026-11-17).** `pull_kpis.get_logs`
reads each record's history (`/property/{uuid}/logs/`) to count dials, Correct marks and leads. It
asked for 250 rows at once; DataSift began answering 400 "must be <= 100", the error was swallowed,
and the 11-17 post read 0 dials / 0 Correct / 0 leads (the Texts line said "DataSift not read").
It now reads pages of 100. **A post showing 0 dials next to live pickups means the DataSift read
failed, not a quiet day**: run one record's `get_logs` and look at the HTTP error.

**Catch-up when the PC was closed at 7 AM** (verified 2026-11-18): the task starts on wake, unlock,
logon and every 15 minutes, with StartWhenAvailable on, battery and network conditions off, and
never wakes the PC itself. A late post still carries the day it covers.

**Testing locally** (Jeff's PC reaches DataSift and smrtPhone directly; skip `--slack`
unless Jeff says post): `python kpi-engine/pull_kpis.py --from 2026-09-30 --to 2026-09-30`.
Sep 30 is the regression day (as read 2026-10-08, with "vms" counted): Dials 142, VM 84,
Reached 31 = 7 + 3 + 21, Conversations 11, brief 20, 2 min+ 1, Talk 17m09s, Correct 12,
Wrong 26, Dead 27, Leads 0, NI 4, Follow-ups 7. "vms" / "left vms" = voicemails (Jeff). It drifts when Sep 30 numbers get marked later (the count reads each
record's whole history): it read Reached 31 / Talk 16m18s before. Compare old and new code
on the same run rather than against these figures alone.

**smrtPhone time zone:** Jeff set the smrtPhone account to Central on 2026-10-08, and the
call log then returns EVERY call (old ones too) in Central, with the zone named on each row
(`created_at.timezone`). `smrtphone_calls._local()` reads that field (default UTC), so the
setting can change again without breaking times. Before the fix, calls read 5 hours early.

**Texts section (Jeff, 2026-10-16).** Both posts carry a separate "💬 Texts" section (daily
= the day, Friday = Monday..Friday), kept apart from the call numbers. Jeff's picks:
sent (agent vs by hand), new starts vs follow-ups, delivered / undelivered + reasons, spam
blocks by wording, replies, reply rate by touch, interested / not interested / wrong # /
unclear / opt-outs (one outcome per person), leads within 14 days of a text reply, numbers
marked Correct after a text reply. `kpi-engine/sms_kpis.py` works them out ON THE PC (the
SMS agent's database is only there), and `trigger_kpi_post.ps1` passes them as the
workflow's `texts` input (base64 JSON, counts only, no addresses: this repo is public).
The posts only render them; a run started without the PC says so in the section.
The sheet keeps them too (Jeff: "just in case"): a **Texts** tab, one row per day keyed by
Date, written by `fill_sheet.py` (`fill_texts`; re-runs update, days with nothing are
skipped). In GitHub it writes only the day the PC sent; on the PC
`py -3 fill_sheet.py --texts-only --since D` works out every day (backfilled from 2026-10-05,
the agent's first send). The Friday post does NOT read this tab.
Sources: smrtPhone's SMS log (timestamp is the `created` column, `created_at` is always
empty; keeps ~30 days), the agent DB (touch = outbox `intent`, reply sorting = `messages`
intent), and DataSift for ONLY the records whose owner replied. Texts Diego types in
DataSift are logged as source `api` like the agent's, so "agent" = matches an agent outbox
send (number + wording). The PC copy lives in Desktop\SiftStack (branch sms-agent-diego),
so `sms_kpis.py` and `trigger_kpi_post.ps1` must be the same there as on main. Test
without posting: `python pull_kpis.py --from D --to D --slack print`,
`python sms_kpis.py --date D [--week]`.

**Every post is kept outside Slack (Jeff, 2026-11-16).** Free Slack drops messages after 90 days. The copies go to the **Stonebridge** OneDrive (`OneDrive - Stonebridge Property Solutions\KPI Posts`), NEVER his personal OneDrive. The numbers also live in the Google Sheet; this keeps the exact post wording.
- **Which posts:** `pull_kpis.archive_post()` (daily, weekly and "Updated" posts) and `kpi_slack_bot.archive_post()` (Friday sheet post) save each post's text right after it succeeds. A save failure is logged and never blocks the post.
- **On GitHub:** the copies go to `reports/posts/` and `kpi-bot/posts/`, and the workflow's last step attaches them to the run as artifact `kpi-posts-<run id>` (kept 90 days).
- **On the PC:** they're written only to `KPI_POST_ARCHIVE` (set in `kpi-engine/.env` and `kpi-bot/.env`). Unset = nothing saved, never a fallback folder.
- **Fetching the GitHub copies:** `trigger_kpi_post.ps1` -> `Run-Recheck` calls `archive_kpi_posts.ps1` on every 15-minute firing. It downloads each finished run's artifact once and keeps state in `reports/kpi_posts_archived.txt`. "No valid artifacts found to download" means that run had nothing posted.

**The task runs from its own copy of main (2026-11-17): `C:\Users\dsong\SiftStack-kpi-main`,** a git worktree DETACHED at `origin/main`, off personal OneDrive. The SMS folder (`OneDrive\Desktop\SiftStack`, branch `sms-agent-diego`) no longer runs any KPI post; its `kpi-engine/` and `kpi-bot/` copies are dead (left in place, not deleted).
- **To pick up new KPI code:** `git fetch origin` then `git checkout --detach origin/main` in that folder. Commit KPI changes there and `git push origin HEAD:main`.
- **Live files it points at, never copies** (`kpi-engine/.env`): `KPI_SMS_DB` = the SMS agent's `output\sms_agent\sms_agent.db`, and `SMRTPHONE_STATE_FILE` = the SMS folder's `smrtphone_state.json`, so one smrtPhone renewal covers both. `trigger_kpi_post.ps1` exports them, and `sms_kpis.py` / `smrtphone_calls.py` / `smrtphone_login.py` also read them from that `.env` when run by hand.
- **Its own copies (gitignored):** root `.env` (only `DATASIFT_API_KEY`, `SMRTPHONE_API_KEY`), `kpi-engine/.env`, `kpi-bot/.env`, `kpi-bot/service_account.json`, `kpi-engine/manual_calls.csv` (edit THIS one now), and all state in `kpi-engine/reports/` (`kpi_post_last.txt`, ledger, snapshots).
- **Only this one task may run `trigger_kpi_post.ps1`**, or posts go out twice. The old "DataSift KPI Engine" / "DataSift KPI Bot" tasks stay disabled.

**smrtPhone session expires ~Oct 31, 2026:** run `kpi-engine\smrtphone_login.bat`, then paste
`kpi-engine\reports\SMRTPHONE_STATE_paste_me.txt` into the `SMRTPHONE_STATE` GitHub secret.

**Cold caller call-review PDF (Jeff, 2026-11-25; generic since 2026-12-08).** `kpi-engine/call_review.py`,
Windows task "Cold caller call review PDF" (DISABLED while the role is vacant): weekdays from 8 AM (repeats every 30 min to 7 PM, plus at logon; the PC must be awake),
it uploads ONE PDF to the KPI channel for the previous weekday (Monday covers Friday) and nothing
else: no message text. Up to 10 of Eric's live calls, never voicemails: a record counts when his
board post that day is a talk note (not `_is_vm_note`) or he set a lead / not-interested status.
Each entry is the person's name linked to the recording (`rec.smrtphone.io`, from the DataSift call
event; inbound callbacks come from the smrtPhone log), the address and length, and a short summary
from his note plus the status. No note boxes: Slack's viewer never saved them. Phone width, 2 pages
max. The records search runs from the day to NOW, because `updated` holds a record's LAST change
and a day-only window missed 30 of 101 records. Needs `SLACK_BOT_TOKEN` (kpi_bot, `files:write` +
`chat:write`) and `SLACK_KPI_CHANNEL_ID` in `.env`; state `kpi-engine/reports/call_review_last.txt`.
`--date YYYY-MM-DD --dry-run` builds the PDF without posting.
Built for Eric Legaspi, who left 2026-12-08; "Eric"/"his" above means the cold caller. **Who is
reviewed is a setting, not code:** `COLD_CALLER_UUID` (DataSift user uuid) and `COLD_CALLER_NAME`
(full name exactly as DataSift shows it as an author; the PDF uses the first word) in the SiftStack
`.env`. Unset = role vacant: logs that and posts nothing. **New hire:** set both, delete
`kpi-engine/reports/call_review_last.txt` (else it catches up the last 3 weekdays, from before they
started), then `Enable-ScheduledTask "Cold caller call review PDF"`. Check first with
`--date <a day they called> --dry-run`.

**Never commit:** `.env`, `kpi-bot/.env`, `kpi-bot/service_account.json`,
`smrtphone_state.json`, `kpi-engine/manual_calls.csv`, `kpi-engine/reports/`.

## Assignee Slack Alerts (LIVE 2026-11-24)

When a DataSift property is assigned to Diego or Jeff, a private Slack channel gets an
instant alert tagging them, with the address, owner and a link
(`https://app.reisift.io/records/properties/<uuid>/details`). Runs with Jeff's PC off.

```
DataSift sequence (trigger property.assigned, condition assignee = X)
  -> "Send a webhook" action -> Google Apps Script web app -> Slack incoming webhook
```

- **Sequences** "Assignee alert - Diego" and "Assignee alert - Jeff" (default folder), created
  over the API (`POST /api/internal/sequence/`, which works). Shapes, read out of the app's own
  `main.min.js` and verified by read-back:
  trigger `property.assigned`; condition
  `{"condition":"equals_to","payload":{"field":"assigned_to","label":"property.assignee","value":"<user uuid>","resource":true}}`;
  action `{"action":"send-webhook","payload":{"label":"send.webhook","webhook_uuid":"<uuid>"}}`.
  Unassigning does not fire it (condition fails).
- **Webhooks** "Assignee alert Diego" / "Assignee alert Jeff": one per person, added BY JEFF in the
  app (Settings > Integrations > Webhooks). DataSift's acceptable-use page lists creating webhooks
  as app-only, so never create them by API or Playwright, even though
  `/api/internal/integration/webhook/` answers. Same Apps Script URL, differing only in the end:
  `?k=<token>&who=diego` or `&slack=<Slack member id>`.
- **Apps Script** (Jeff's Google account, script.google.com): secret-free copy in
  `deploy/assignee_alert_webhook.gs`; the live copy with the Slack URL + token is gitignored at
  `output/assignee_alert_webhook.gs`. Checks the `?k=` token (Apps Script cannot read headers, so
  the Ed25519 signature is not verifiable), dedupes on `event_id` (CacheService), and posts
  `webhook.test` events raw with no mention. Google answers POSTs with a 302; DataSift logged it as
  success, 1 attempt. **Updating the script: Deploy > Manage deployments > pencil > New version.
  "New deployment" makes a new URL and breaks every webhook.**
- **The Slack webhook must point at a CHANNEL the person is in (fixed 2026-11-25).** The first
  webhook link was made for the Slack app's own messages window, not a channel: the alert
  rendered "@Diego Hoemann" but only Jeff could see it, so Diego's phone never buzzed, and
  Slack offers no way to add people there. Fix: a private channel with Jeff + Diego, and a NEW
  incoming webhook for it in the SAME Slack app (api.slack.com/apps > the app > Incoming
  Webhooks > Add New Webhook > pick the channel). Each webhook link is tied to one place, so
  adding the app to a channel does not move an old link. Keep the app: it owns the link. The
  new URL is in `.env` `ASSIGNEE_SLACK_WEBHOOK` and the Apps Script's `SLACK_WEBHOOK` (Jeff
  redeployed as New version). Touched nothing in DataSift. The old link is unused, harmless.
- **Checking a delivery:** `GET /api/internal/property/{uuid}/logs/` shows
  `property.webhook.delivery.success` with `status_code` and `attempts`.
- **Adding a person:** Jeff adds a webhook with `&slack=<member id>`; clone a sequence with their
  user uuid. No script edit. Test by unassigning one of their properties and assigning it back.
- **Known behaviour:** bulk-assigning N properties sends N messages. If the Slack webhook or a
  sequence is turned off, alerts stop silently (the script still answers DataSift 200).
- **Changes made BY a sequence do not seem to fire other sequences.** "Assignee alert - Jeff"
  showed only our 2 test runs even though "Call New Lead" had moved many records to Jeff. So a
  record a sequence assigns gets no Slack alert. Jeff accepted this (Eric almost always assigns
  by hand), so no webhook step was added to Call New Lead.
- **"Call New Lead" assigned every new lead to JEFF (fixed 2026-11-25).** The Lead Management
  sequence (uuid `78ff451b-...`, trigger: status changes to New Lead) has had a
  `property-assign` step set to Jeff since it was built on 2026-06-02. When Eric assigned Diego
  and then set New Lead, the sequence put the record on Jeff in the same second, so the CRM
  disagreed with Diego's alert. Diego had been moving some back by hand. Jeff's rule: **every
  new lead goes to the lead manager (Diego today)**. Only that one value changed, Jeff -> Diego,
  via `PATCH /api/internal/sequence/{uuid}/` with `{"actions": [...]}` (the full list sent back
  with one value swapped). All 40 sequences were diffed before and after, and that value is the
  only difference. Backups are in `output/backups/*_2026-11-25.json`. The task this sequence
  creates (task preset "Call New Lead") was already assigned to Diego. Jeff went through the
  records the sequence had moved and reassigned them by hand on 2026-11-25. 4 went back to
  Diego, and the rest stay on Jeff on purpose. **Lead flow (Jeff): every new lead goes to Diego,
  the lead manager, first, and Jeff takes it over after.** So a lead sitting on Jeff later is
  normal, not a bug to flag. **When the lead manager changes, update this step.** A sequence keeps no edit
  history, so a record's `/logs/` (events with `extra_info.source.title`) is the only way to
  see what a sequence did.
- `src/assignee_alerts.py` is the earlier polling version (every 15 min, needs the PC). Its
  Windows task "Assignee alerts" is DISABLED, kept as a fallback; enabling it double-alerts.

## Backup / safety net (set up 2026-11-24/25)

Nothing important should exist only on this PC. The backup lives in the company OneDrive, and
the script is deliberately kept OUTSIDE this repo (`~/.siftstack/backup/`) because the repo is public.

- **Windows task "SiftStack nightly backup"** (name kept) runs **daily at 7:30 AM** in the
  background, and late if the PC was off (StartWhenAvailable). It does NOT wake the PC, and that
  is on purpose: do not turn on wake-to-run or change lid settings. It copies the SiftStack
  folder (minus `.venv`), every `C:\Users\dsong\SiftStack-*` worktree, `~/.siftstack`, an
  integrity-checked snapshot of the SMS agent database and every scheduled task's settings.
  Result: `LAST_BACKUP.txt` in the backup folder says OK or FAILED; restore steps in `RECOVERY.md` there.
- Claude memory, skills and agents are junctions into the company OneDrive, so they are live
  copies, not nightly ones. Don't turn them back into real folders.
- **Moving the SiftStack folder itself into the company OneDrive was DROPPED (2026-11-25):**
  too many hardcoded paths (tasks, worktree links, Claude's project/memory folder name) for
  little gain over the daily copy. Do not re-propose it.
- Vendor and account logins are recorded in a document outside the repo, never in a tracked
  file. Never print `.env` values into a chat; build files from it without echoing values.

## DataSift.ai (REISift) Integration

DataSift.ai (formerly REISift) is the CRM where scraped records land for niche sequential marketing campaigns.

**As of build 1.0.34 (2026-08-19), a real REST API is live** (early access — see "REST API" section below) and handles upload, tags, lists, notes, custom fields, skip trace, and phone tags. **As of 2026-08-21 the upload path is API-only — no browser in record creation.** **As of 2026-08-26 enrichment is API-scoped too** — the record pipeline (create → enrich → trace → read → score → tag) is now **entirely API, no browser**. Playwright remains only for surfaces with no usable API: the **Sequence builder** (no API in the 323-path spec), **SiftMap sold-tagging** (request body undocumented), and **preset-exclusion** workflows.

**Domain:** `app.reisift.io` (NOT `app.datasift.ai`). Core API at `apiv2.reisift.io`, SiftMap API at `map.reisift.io`.

### The daily foreclosure run

"Do the daily foreclosure run" / "process the new petitions" is a standing,
self-contained request — don't ask which folder or which command:

**RUN EVERY FORECLOSURE COMMAND FROM `C:\Users\dsong\SiftStack-foreclosure`,
NEVER from `C:\Users\dsong\SiftStack-probate`** (Jeff, 2026-10-12, said many
times). This covers daily runs, backpulls/backfills and foreclosure code. The
probate folder is for probate only. The OneDrive folder is the SMS agent's, on
`sms-agent-diego`. The foreclosure folder is a git worktree DETACHED at `main`,
because git refuses to check `main` out in two folders and probate holds it. It
shares `output/`, `logs/`, `.claude/` (junctions) and `.env`, the cookie files
and `smrtphone_state.json` (hardlinks) with the other folders.
- Before a run: `git checkout --detach main` there, to pick up main's latest code.
- To commit a change: commit there, then `git push origin HEAD:main` (origin
  only, never upstream). Then run `git pull --ff-only` in the probate folder,
  which syncs its `main` and runs nothing.

1. New scanned petition PDFs land in `Desktop\Foreclosure pdfs`. **No text
   layer** — OCR at 300dpi (`image_utils.ocr_page`, psm 4) for the body, and a
   higher-res page-1 crop (400-600dpi, psm 6/11) for the stamped case number
   and file date. The body is the first ~5 pages; the property address, monthly
   payment and mortgage doc number often appear only in the Note/Mortgage
   exhibits after it.
2. `petition-info-extraction` skill → `output/petition_batch.xlsx`
   (28 columns, fresh per batch, never appended).
3. `python src/main.py skip-trace --csv-path "output/petition_batch.xlsx"
   --create --notice-type foreclosure --county Tulsa` — **a dry run**. Report
   the estimate, ask before `--commit`. **Then re-run the SAME command with
   `--commit` added** (2026-10-05): rows the dry run created are skipped and go
   straight to the trace, with no second notes or board, Owner Alive and the
   post-enrichment gate still applied, co-borrowers still traced. Batches made
   before 2026-10-05 are not in the ledger; for those use the trace-only CSV
   and mind the gaps below.
4. Verify by reading records back: tags by TITLE, tiers against Trestle's own
   `assigned_tag`, **and every Message Board** (see below). Say exactly what
   was checked; a run is not "verified" until the boards are read.

**Two methods, one-command rollback (2026-09-30).** The run above is the
**9:29 method**, the proven one. The **9:30 method** only changes steps 1-2.
Details, status and rollback are in `methods/README.md`.
- **9:30 step 1:** `python src/batch_ocr.py` OCRs every page on 8 cores, caches
  the text to `output/petition_ocr/` and flags cases already processed. Adopted.
- **9:30 step 2:** the `petition-extractor` agent. PINNED: it failed its test,
  so Claude still reads each petition itself from the cached text.
- `python src/merge_petition_rows.py` turns hand-read JSON rows into the batch
  sheet. It checks types, checks evidence quotes against the OCR, and catches
  repeat cases. `--compare` diffs the Message Board text against a reference
  sheet.

**"Go back to the 9:29 method"** means: run `python methods/restore_0929.py`
(puts the 9:29 skill back), then run it the old way. Do not argue for 9:30.
The 9:29 code is also in git under the tag **`method-0929`** (commit 2a886e0).
`git diff method-0929` shows everything changed since; only roll code back if
the user asks. The new tools are separate files, and nothing in 9:30 touches
the CRM.

**Trace-only CSV gaps (both needed on 2026-09-30; avoided by re-running `--create --commit`):**
- `datasift_ready_*.csv` has no `Co-Borrower First/Last Name/Relationship`
  columns, so add them back from the petition sheet or co-borrowers are never
  traced.
- The trace-only path ignores `Owner Alive` (see below), so drop those rows by
  hand.

**MESSAGE BOARDS: read every one back (2026-09-30).** On the 2026-09-30
batch, 3 of 20 records had **no petition post** on
their board. I had already reported the run as verified, having checked only
phone tags. Property Notes were intact.
- **Likely cause:** the board is posted *before* enrichment, and those were
  exactly the records where `replace_owner` swapped the owner's name or
  mailing address. The post most likely stayed on the replaced owner. This is
  not proven, because owners carry no created time.
- **Fix:** `upload_to_datasift()` now runs `_ensure_boards_after_enrich()`. It
  re-reads each board through `datasift_api.get_message_board()` and re-posts
  the same text only where it is missing. It never duplicates, and the layout
  does not change. Offline tests: `tests/test_board_recheck.py`.
- **Check after every run anyway:**
  - Each record has exactly one petition post, equal to
    `_format_petition_notes(row)`. A deceased-owner post starts with the
    "OWNER DECEASED" note, and the petition text comes after it.
  - Each traced record has exactly one phone summary, listing the numbers on
    the record. A spouse's address line contains digits that are not phone
    numbers.
  - An untraced record has no summary.
- **Read endpoint:** `GET /api/internal/owner/{uuid}/message/`.

**The `Owner Alive` column is a real spend gate — confirmed live 2026-09-04**
(it had been built 2026-08-18 and never exercised until then). A petition whose
owner is deceased and which names **no living person at all** — only "Unknown
Heirs", "Unknown Spouse", "Unknown Occupants" — gets `Owner Alive = No`. The
record is still created, enriched, tagged `deceased` and given full petition
notes; it is simply never skip traced, because there is no one to trace. On
2026-09-04 `main.py` logged `1 record(s) flagged Owner Alive=No - created and
enriched but never traced: David Haggard` and the billable count dropped from
13 to 12. **The bar is narrow**: a named Co-Personal Representative, a
transfer-on-death beneficiary, a surviving joint tenant or a named heir all
count as living contacts (use the first-named and mark `Yes`). Only "Unknown
<anything>" means No.

**Note the gap:** `skip-trace` WITHOUT `--create` reads the CSV for
street/city/first/last only and does **not** honour `Owner Alive`. When
running the trace as a separate second step, filter the deceased-no-contact
rows out of that CSV yourself, or they get traced anyway.

**The post-enrichment gate (2026-09-25) runs inside `--create`, so it
applies to the dry run too.** Right after create + enrich it reads each record's
`mls` and `last_sold`, and **deletes** any that sold within 3 years (no equity
check for foreclosure since 2026-10-12: the value-spread list covers it); an
MLS-listed one is kept, set to status
`listed`, and never traced (see "Second gate, after enrichment" in the probate buy-box
section for the full rules). The run log's `FAILS THE
BUY RULES AFTER ENRICHMENT` banner lists them. Those rows stay in the
`datasift_ready_*.csv`, but the trace-only second step cannot bill them:
`resolve_subjects()` finds no record and lists them as unresolved. On the
2026-09-22 batch 6 of 28 would have been caught at the time. Four of them
still fail (Quick, Vivas, Fry, Alexander). **The user decided to KEEP them in
the CRM (2026-09-25). Do not propose deleting them.** The gate is for new
batches, not a cleanup tool for records already traced. Dana Miller no longer fails: a re-enrich moved her equity
from 14.81% to 36.35%. Watkins passed the 2-year window (sold 2024-09-20) and
would fail the 3-year one; she is already traced and stays.

**VALUE-SPREAD STOP-AND-ASK, every foreclosure batch (2026-10-09,
`src/spread_review.py`).** After the post-enrichment gate, before any trace:
spread = DataSift `estimate_value` (the SiftMap value) minus the petition's
`Unpaid Principal Balance`, first mortgage only (junior liens and seconds stay
on the board, never in the math). Over $100,000 goes on. $100,000 or less, or
either number missing ("CAN'T CALCULATE"), is HELD on a NUMBERED list the user
answers like "keep 1,3,4 drop 2,5". Not asked: MLS-listed (never traced),
Owner Alive = No, probate. The equity-% and 3-year rules still run first.
- **The batch is traced as ONE unit.** `--commit` refuses every billed step
  while any listed record is unanswered. Pass the answers on the same command:
  `--commit --spread-answers "keep 1,3 drop 2"`. Answers on a dry run change
  nothing. Keep -> traced with the batch. Drop -> that ONE record is deleted,
  only if the address still resolves to the uuid captured for that row right
  after creation and its owner has no phones; otherwise left untouched and
  reported.
- Numbers persist in `output/.spread_review.json` (keyed like the created-rows
  ledger), so the dry run's numbers are the ones to answer. Ledger status
  `review` -> `trace` (keep) or `excluded` (drop).
- Preview on the 10/6 records in the CRM: 4 of 6 would have been asked
  (spreads $43,768 to $95,856), 2 passed. Tests: `tests/test_spread_review.py`.

**Checks BEFORE creation (2026-10-09, `src/foreclosure_checks.py`, built for
the pre-July backfill).** Free and read-only; probate does not run them.
- **Already in the CRM -> skipped entirely.** No create, notes, board, tag or
  trace. `find_property_by_address(street, strict=True)` with no city (petition
  and CRM cities differ); a FAILED lookup holds the row rather than reading as
  "not there". Re-checked after SiftMap rewords a street. A record the gate
  deleted earlier reads as new, correctly. Live-checked on the 10/6 batch: the
  6 kept records all caught, the 8 gate-deleted ones read new, gibberish
  control new.
  Runs on every foreclosure batch.
- **Assessor ownership check: BACKFILL ONLY, `--backfill`.** User rule: daily
  (recent) runs skip it; **whenever the user calls the batch a "backfill", a
  "backpull", or "old foreclosures" (any of the three), add `--backfill` to the
  `skip-trace --create` command**
  (dry run and `--commit` alike). OSCN dockets on old cases often don't say
  whether it went to sheriff sale or changed hands, so every row's parcel is
  read off the Tulsa Assessor and the row is HELD (not created) when: the
  owner of record shares no SURNAME with Last Name / Co-Borrower Last Name /
  Co-Defendants / Owner Status / Decedent Name; the parcel's Sales/Documents
  table has a deed dated on or after `Date Foreclosure Filed`; or the parcel
  can't be pinned down (the address search is a loose word match, so house
  number, street and direction must agree and one parcel survive, street type
  breaking ties like 116th Pl vs 116th Av). Held rows go to
  `output/foreclosure_owner_review_<ts>.csv` with a Why Held column;
  `Owner Confirmed` = Yes in the batch sheet releases one. Live-checked on the
  10/6 batch: 14 of 14 matched their defendants, no deeds since filing, and a
  filed-in-2000 control flagged deeds on all 12 parcels with history.
  **A hyphenated county surname that only partly matches ("GRIFFIN-COUTEE" vs
  Coutee) is HELD and asked about, never passed automatically** (user,
  2026-10-12: keep asking). The Why Held column says "hyphenated surname ...
  only partly matches the petition - confirm it is the same person".
  Tests: `tests/test_foreclosure_checks.py`.

**Owner already in the CRM -> skipped or held (2026-10-12, every foreclosure
batch, after creation).** The property duplicate check cannot see an owner
with no property: when a property is deleted, its owner record and phones stay
in DataSift, and creating a property for the same person silently REATTACHES
that owner. That is how Kinkead, Czapansky, Carter and Huerta came in on
2026-10-12 as "new" records already carrying phones and dial tiers (tiers with
no source tag: an old pre-2026-08-26 run). **DataSift has no owner search**: the
owner list ignores every filter tried (`search`, `last_name`, `name`, `q`,
POST-as-GET body) and returns all ~700 owners, and paging it each batch would
be an account-wide read the user declined. So `main._skip_preexisting_owners()`
checks each record THIS run just created, before anything billed: records are
created with no phones, so an owner with phones or a trace on it pre-existed.
- Same first + last name AND the owner's address is the property -> **SKIP**:
  our petition post (made this run) is deleted from the old owner's board, the
  property we just made is deleted, ledger status `owner_dup`. The CRM is back
  as it was; the old owner and phones are untouched.
- Any other pre-existing owner, or a record that cannot be read -> **HELD**:
  kept, never traced, ledger status `owner_review`. `Not A Duplicate` = Yes in
  the batch sheet + the same command again releases it to the trace.
Read-only check on 2026-10-12's four: all four would have been skipped.
Probate does not run it. Tests: `tests/test_preexisting_owner.py`.

Each record ends up in the CRM, API-enriched, with grouped petition detail in
Notes *and* Message Board, double skip traced, every number scored with a dial
tier and an honest source tag. ~$0.21/record.

### THE RULE (settled 2026-08-26 — do not re-litigate)

**One pipeline. API only. `python src/main.py skip-trace`** (add `--create`
when the records don't exist yet). Dry run by default; `--commit` is the spend
gate.

- **Never use `skip-and-score-upload`.** It no longer exists — mode, handler,
  dispatch and args were all removed. It was the user's own earlier code,
  written before they received Tyler Austin's, and it applied **no phone
  source tags**. Do not resurrect it or hand-assemble its steps.
- **Never reach for Playwright for upload, create, enrich, skip trace, phone
  read, scoring, or tagging.** All of it is API. `enrich_records()` is API as
  of 2026-08-26 (`enrich_records_playwright()` is a rollback, not a fallback
  to prefer). If a browser opens during a batch run, something is wrong —
  investigate rather than accept it.
- **The only remaining Playwright surfaces** are the **Sequence builder** (no
  API exists anywhere in the 323-path spec) and **SiftMap sold-tagging**
  (request body undocumented). Neither is part of the record pipeline. Saying
  "API only" refers to the pipeline; these two are genuinely unavailable over
  the API, not a shortcut being taken.
- **"Inherited" means Tyler Austin AND Ty**, and both are in active use:
  the trace/score/tag pipeline (`skip_trace_agent`) is adapted from Tyler
  Austin's FCRE skip-trace-agent; `find_property_by_address()` and
  dry-run-by-default come from his `crm_api.py`; the enrich toggle policy is
  Ty's `run_enrich_lists.py`; `lists`-as-a-bare-string is Ty's uploader.
- **Never delete anything sourced from Ty** — not when unimported, not when
  its endpoint 403s here, not when a cleanup pass flags it as dead weight.
  `src/datasift_api_upload.py` was deleted once on 2026-08-26 and had to be
  restored. Reference copies stay byte-identical; adaptations live elsewhere.


**apiv2 JWT (shared with the Deal Room project):** any script hitting `apiv2.reisift.io` reads the shared auth store at `Deal Room Coaching Call/_api/clients/config/reisift_auth.json` (`datasift-admin` = staff ty+1, ~48h access token; NEVER hardcode a Bearer in SiftStack). Refresh: app.reisift.io DevTools -> Copy as cURL -> `python _api/clients/reisift_auth.py add datasift-admin <jwt>` (run with `PYTHONIOENCODING=utf-8`; the checkmark-glyph crash after "saved account" is cosmetic, the save succeeded). Then re-impersonate before client-account calls. Last refresh 2026-07-21, exp 2026-07-23 19:41 UTC.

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

### Single-Command Pipeline: `skip-trace --create` (build 1.0.35+)

**THIS IS THE ONLY DataSift pipeline. There is no other one to reach for.** Runs raw-CSV-to-scored-and-tagged in one command: create (bulk-create + petition notes + custom fields + lists) → API enrich → Tracerfy → DataSift skip trace → Trestle scoring → phone tags (source + tier) → Message Board. **Dry run by default; `--commit` is the spend gate.** Drop `--create` when the records already exist in the CRM. Built from the manual trial-run pipeline proven live in the 2026-08-13/14 session; every step reuses the same functions (`upload_to_datasift()`, `read_record_phone_numbers()`, `run_phone_validation()`, `upload_phone_tags()`), not a reimplementation. As of build 1.0.34, `upload_to_datasift()`, `skip_trace_records()`, `read_record_phone_numbers()`, and `upload_phone_tags()` are the REST API versions — same functions, same signatures, same per-record safety discipline (no bulk selection, exact-match lookup before any write), now backed by direct API calls instead of Playwright clicks. `enrich_records()` is also the REST API version as of 2026-08-26, so this pipeline no longer launches a browser at all.

```bash
# Estimate only — free, no CRM contact
python src/main.py skip-trace --csv-path "Property Records.xlsx" --create --estimate

# DRY RUN (the default) — creates + enriches (both unmetered), then prints exactly
# what it WOULD trace/score/tag and the total spend. Bills nothing.
python src/main.py skip-trace --csv-path "Property Records.xlsx" --create     --notice-type foreclosure --county Tulsa

# The real run. SPENDS MONEY — ask the user first.
python src/main.py skip-trace --csv-path "Property Records.xlsx" --create --commit     --notice-type foreclosure --county Tulsa

# Mark a batch as a test run (tagged/noted so it's easy to distinguish from real leads)
python src/main.py skip-trace --csv-path "Property Records.xlsx" --create --commit     --trial-tag "Pipeline_Trial_2026-08-14"
```

Input file: a raw property-upload-template `.xlsx` or `.csv` with columns `Property Street, Property City, Property State, Property Zip, First Name, Last Name[, Record Link]` — no phone numbers, no DataSift formatting. Blank template rows (these ship as fixed-size sheets, e.g. 300 rows with only a couple filled in) are skipped automatically.

**Petition detail in Notes / Message Board (expanded 2026-08-21).** When the input came from the `petition-info-extraction` skill, `datasift_formatter._format_petition_notes()` renders its columns into grouped **CASE / PROPERTY / LOAN / MODIFICATIONS / OWNER / LIENS** sections on both the property Notes and the owner Message Board. Beyond the original six loan figures it now carries legal description, plat number, plaintiff, co-defendants, original lender, initial vs current rate, recording document numbers, modification count + history, junior lienholders, and owner status — and appends an automatic **CAUTION** when the unpaid balance exceeds the original loan (arrears capitalized through repeated modification; equity may be thin or negative). `_PETITION_SECTIONS` there and the field table in the skill's `SKILL.md` **must stay in sync** — a field added to one and not the other is extracted and then silently dropped. Signals worth reading: a high modification count means a modification-exhausted borrower, and institutional co-defendants (HUD, IRS, banks, judgment creditors) are junior liens that bear directly on equity. Note also that a petition body may give only a legal description with the street address appearing solely in the Mortgage exhibit — and the two can name different towns.

**Consolidated 2026-08-26.** `skip-and-score-upload` is GONE — it carried a
second, weaker implementation of the trace/score/tag half that applied **no
phone source tags** (it DID post the petition Message Board entry — an earlier
claim that it did not was wrong; it skipped only `writeback()`'s one-line phone
summary). Only its
create/format/enrich half was worth keeping; that is now
`_create_records_for_batch()` behind `skip-trace --create`, and everything
after creation is `skip_trace_agent.run_pipeline()` — one implementation.
Records are created **without phones on purpose**: Tracerfy runs later inside
run_pipeline, so every number reaches the CRM through the same
`upsert_phones` + `set_phone_tags` path and therefore carries an honest source
tag. The old >12-phones-per-record confirmation prompt is now a logged
`OUTLIER` warning in `score_phones()`, since dry-run-by-default plus `--commit`
is the stronger gate and a prompt breaks unattended runs.

**Do not re-run a batch whose source tags are already correct.** `_existing_phones()`
stamps every number already on a record as `Pre-existing` (correct — their true
origin is unknown), so a second pass over an already-traced record appends
`Pre-existing` beside the real `Tracerfy`/`DataSift` tag. Phone tags are
append-only, so that permanently muddies the provider comparison the tags exist
to produce.

### Environment Variables
- `DATASIFT_API_KEY` — REST API Open API key (build 1.0.34+, early access) — required for upload/tags/notes/custom-fields/skip-trace/phone-tags/`discover_presets()`
- `DATASIFT_EMAIL` / `DATASIFT_PASSWORD` — **required for the API path too**: `bulk_create_properties()` needs a Bearer JWT minted from these via `POST /api/token/`, so an API-only run still depends on them. Also used by the remaining Playwright paths (`create_sold_sequence()`, `update_all_presets_sold_exclusion()`, `manage_sold_properties()` (SiftMap)) and as a rollback for any `*_playwright()` function. Must resolve to the same user as `DATASIFT_API_KEY` — compare `whoami()` **uuid**, not email.
- `SLACK_WEBHOOK_URL` — Slack/Discord webhook for run summaries


## Moved reference: Ty's upstream sections (NOT loaded at startup)

These sections are Ty's upstream (Knox/Blount, dispo, lender, SOI, enterprise, Playwright UI notes).
They were moved word for word to `docs/claude/ty-upstream.md` so they stop loading into every session.
Open that file when a task touches one of them:

- Site-Specific Details
- Saved Searches
- Notice Screenshots (proof-of-source)
- Scheduled First-to-Market Pull (build 1.0.42, 2026-08-14)
- FTM Daily Health Digest + Watchdog (build 1.0.50, 2026-08-31)
- Scraping Backend: Scrapfly (build 1.0.31+)
- Foreclosure Master List Consolidation (build 1.0.31+)
- Comp Package Engine (build 1.0.33, 2026-07)
- Dispo Stack (build 1.0.34, 2026-07)
- Post-Walkthrough Package (build 1.0.35, 2026-07)
- Obituary Opportunity Ranking (build 1.0.37, 2026-08)
- County List Playbook shards: what SiftStack consumes (2026-08-31)
- ty+1 Staging Build-Out - Franklin County OH 39049 (build 1.0.45, 2026-08-19)
- Account Blueprint: clone ty+2's structure into any account (build 1.0.52, 2026-09-10)
- Dispo Buyer Engine - Pending Flips (build 1.0.46, 2026-08-20)
- Dispo Buyer Registry + Deal-Blast SMS (build 1.0.49, 2026-08-28)
- Dispo Blast, Live: two deals, two shapes (build 1.0.51, 2026-09-03)
- Contractor Research Workflow (build 1.0.47, 2026-08-20)
- Playbook Creator v2 + Agent SOP Infrastructure (build 1.0.48, 2026-08-21)
- Enterprise Prospect Pipeline (build 1.0.46, 2026-08-19)
- Sphere of Influence Pipeline (Columbus OH beta, build 1.0.43, 2026-08-14)
- Locked Master Material List + SKU-Grounded Rehab Engine (build 1.0.39, 2026-08)
- The Lender Package (build 1.0.44, 2026-08)
- FTM Foreclosure: multi-pass skip-trace + screenshot-MMS (2026-06; orchestrated from `_api`)
- Apify Deployment
- Courthouse Photo Pipeline (build 1.0.28+)
- DataSift (Playwright/UI): Niche Sequential Marketing
- DataSift (Playwright/UI): Upload Wizard (5 Steps)
- DataSift (Playwright/UI): Column Mapping Notes
- DataSift (Playwright/UI): Login Selectors (SPA quirks, Playwright-only paths)
- DataSift (Playwright/UI): DataSift UI Automation Patterns
- REI Skill Library (21 Skills)

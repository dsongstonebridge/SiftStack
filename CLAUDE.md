# CLAUDE.md — SiftStack

> New dated status notes go in docs/claude/<topic>.md, not here.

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

8. **REI Skill Library:** 21 Claude Co-Work skill files (`.skill`/`.plugin` ZIPs) for distribution to DataSift community via [learn.datasift.ai/claude-skills-rei](https://learn.datasift.ai/claude-skills-rei). Skills teach Claude specific REI workflows when uploaded to Co-Work sessions or Projects.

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

## Hard rules and spend gates whose sections moved (verbatim excerpts)

Copied word for word from the moved sections; the full context is in the named file. The other hard rules (dry run vs `--commit`, API only / never `skip-and-score-upload`, never delete anything from Ty, the daily foreclosure run steps, read every Message Board back, the `Owner Alive` gate) are still in this file, unmoved, under "DataSift.ai (REISift) Integration".

From Spend discipline (docs/claude/datasift.md):

> **Ask the user before EVERY metered call, including Trestle** (standing
> instruction 2026-08-21, which explicitly retracted an earlier "stop asking").
> Do not infer authorization from a general "go ahead" earlier in a session.

From SMS agent (docs/claude/sms-agent.md):

> **NO DAILY TEXT CAP (Jeff, 2026-10-14; he has corrected this repeatedly).** `SMS_AGENT_CAMPAIGN_DAILY_CAP=0` (= every text that is due, up to pool capacity). Never set it to 50 or any other number, never describe the run as "capped at 50", and never pass `--limit` to `campaign` unless Jeff asks. Everyone due a touch gets it the same day.

From SMS agent (docs/claude/sms-agent.md):

> **STANDING RULE (Jeff, 2026-10-29): the agent runs every weekday from 8 AM, or
> from the first moment the PC is awake/used after 8 AM, unless Jeff explicitly
> says not to (pause = `Disable-ScheduledTask`, nothing else).** Never leave it
> off, never wait to be asked.

From SMS agent fork-switch table, row "never name a dead person" (docs/claude/sms-agent.md):

> A name goes in a text ONLY when we are confident that person is alive, else the no-name wording.

From same row:

> When sources disagree about a death, assume dead.

## Moved reference: topic files (NOT loaded at startup)

Moved word for word, nothing deleted. Open the file when a task touches the topic:

- `docs/claude/sms-agent.md`: Two-Way SMS Agent (Ty's build) and Tulsa Text Touches + SMS Agent for Diego (fork-switch table, every dated Status block). Open for any texting, touches, smrtPhone, #SMS or Tier 2 work.
- `docs/claude/probate.md`: Tulsa Probate Pipeline (OSCN), all subsections. Open for any probate run or probate code.
- `docs/claude/kpi.md`: Tulsa KPI Engine + KPI Bot. Open for KPI posts, the sheet, or the Windows trigger task.
- `docs/claude/datasift.md`: Knox FTM pull + DataSift API upload contract, Call Coaching Engine, the Offer Sheet, THE WORKING PIPELINE (capability table, negative findings 1-16, spend and verification discipline) and the REST API gotchas (incl. the superseded 2026-08-19/20 investigation). Open before touching any DataSift API code or when a DataSift call behaves strangely.
- `docs/claude/ty-upstream.md`: Ty's upstream sections (list below).

## Text Reply Playbook (Word doc for callers, started 2026-10-13)

"Edit the text reply doc" / "the reply playbook" means
**`C:\Users\dsong\OneDrive\Desktop\Text Reply Playbook.docx`**. It is the team's
copy-paste guide for answering seller text replies. It is deliberately NOT in
this repo (the repo is public and this is a team document); it syncs through
OneDrive.

- **Jeff writes the responses, not Claude.** He rejected a version where I
  filled them in. Only add response text when he dictates it or explicitly asks
  for a draft.
- **Seven types, in this order:** 1 in the process of a loan modification,
  2 not right now, 3 call this other person or number, 4 it's not for sale,
  5 unreasonably high asking price, 6 already have a buyer, 7 listed or going
  to list it. He found a 15-type version "wayyy too broad"; add a type only
  when he asks.
- **Keep it visually simple:** title + one grey line, then per type a bold
  numbered heading, the real replies in small grey italics, a bold "Response"
  label with blank lines under it, a bold "Then" label, and a thin grey rule
  between types. No tables, shaded boxes, quick finder or change log (all
  removed at his request).
- Example replies come from real inbound texts (`messages` table,
  `direction='in'`, in `output/sms_agent/sms_agent.db`), with names and
  numbers replaced by `[name]` / `[number]`.
- **Editing safely:** the file now holds Jeff's own writing, so EDIT IT IN
  PLACE with python-docx (`.venv`), never regenerate it from a script, or his
  responses are wiped. Read it first and show him what is there. Word holds an
  exclusive lock: if the save raises PermissionError, ask him to close Word
  rather than force-closing it. After saving, open it for him
  (`Start-Process` on the path) and give the link as
  `[Text Reply Playbook.docx](file:///C:/Users/dsong/OneDrive/Desktop/Text%20Reply%20Playbook.docx)`.

## DataSift.ai (REISift) Integration

DataSift.ai (formerly REISift) is the CRM where scraped records land for niche sequential marketing campaigns.

**As of build 1.0.34 (2026-08-19), a real REST API is live** (early access — see "REST API" section below) and handles upload, tags, lists, notes, custom fields, skip trace, and phone tags. **As of 2026-08-21 the upload path is API-only — no browser in record creation.** **As of 2026-08-26 enrichment is API-scoped too** — the record pipeline (create → enrich → trace → read → score → tag) is now **entirely API, no browser**. Playwright remains only for surfaces with no usable API: the **Sequence builder** (no API in the 323-path spec), **SiftMap sold-tagging** (request body undocumented), and **preset-exclusion** workflows.

**Domain:** `app.reisift.io` (NOT `app.datasift.ai`). Core API at `apiv2.reisift.io`, SiftMap API at `map.reisift.io`.

### The daily foreclosure run

"Do the daily foreclosure run" / "process the new petitions" is a standing,
self-contained request — don't ask which folder or which command:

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
`mls`, `equity_percent` and `last_sold`, and **deletes** any that is MLS-listed,
under 15% equity, or sold within 2 years (see "Second gate, after enrichment"
in the probate buy-box section for the full rules). The run log's `FAILS THE
BUY RULES AFTER ENRICHMENT` banner lists them. Those rows stay in the
`datasift_ready_*.csv`, but the trace-only second step cannot bill them:
`resolve_subjects()` finds no record and lists them as unresolved. On the
2026-09-22 batch 6 of 28 would have been caught at the time. Four of them
still fail (Quick, Vivas, Fry, Alexander). **The user decided to KEEP them in
the CRM (2026-09-25). Do not propose deleting them.** The gate is for new
batches, not a cleanup tool for records already traced. Dana Miller no longer fails: a re-enrich moved her equity
from 14.81% to 36.35%. Watkins no longer fails either: she sold 2024-09-20, just
outside the 2-year window, and has 25.18% equity.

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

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

**This fork (`dsongstonebridge/SiftStack`) is PRIVATE as of 2026-12-01** (switched with `gh repo edit --visibility private`; GitHub's settings page would not allow it). Ty's upstream is still public. Older lines below that say "this repo is PUBLIC" either are Ty's text about his upstream (left as written so upstream syncs merge cleanly) or explain why something was kept out of this repo; those things stay where they are. Private is not a reason to commit secrets: `.env`, tokens, session files and owner data stay gitignored exactly as before. Only Jeff's account can see the repo; anyone else needs to be added as a collaborator. GitHub Actions runs now count against the free private-repo minutes.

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

## Site-Specific Details

The site is **ASP.NET WebForms** — all navigation uses `__doPostBack()` with ViewState. Session IDs are embedded in URL paths (`/(S({guid}))/`). Playwright is required because direct HTTP requests would need to manage ViewState/EventValidation manually.

**reCAPTCHA v2 is required on every single notice detail page**, even when logged in. There is no CAPTCHA on login, search, or results pages. The sitekey is hardcoded in `config.py`.

## Saved Searches

8 searches defined in `config.py` as `SAVED_SEARCHES`. Each maps to an exact dropdown option name on the Smart Search dashboard:
- Knox & Blount × (Foreclosure V2, Tax Sale V2, Tax Delinquent V2, Probate V2)

Filterable via `--counties` and `--types` CLI args (comma-separated, or omit for all).

## Key Domain Rules

- **Foreclosure filtering is critical.** Not all notices from "Foreclosure" saved searches are actual foreclosures. The scraper parses each notice's full text and only includes ones with trustee sale language. See `INCLUDE_PHRASES` / `EXCLUDE_PHRASES` in `foreclosure_filter.py`.
- **Probate owner_name** should be the Personal Representative/Executor/Administrator — not the deceased.
- **Owner names** in foreclosure notices typically appear after "executed by" in the deed of trust language.
- **Rate limiting:** 2-3 second random delays between requests, 3 retries per page.
- **Address dedup:** Same property can appear in multiple notices; `data_formatter.deduplicate()` keeps the most recent.

## Output

CSV files land in `output/` (gitignored). Logs go to `logs/` with timestamped filenames. Sift columns: `date_added, address, city, state, zip, owner_name, notice_type, county, source_url`.

**Date Semantics (build 1.0.30+):** `date_added` = the date WE added the record (the pipeline run date, stamped in `run_enrichment_pipeline`), so a daily run shows today. The legal notice's publication date lives in its own field/column, `date_published` / "Notice Publish Date" (parsed by `notice_parser` / the scraper results grid). PDF/photo imports set `date_added` explicitly (preserved, not re-stamped); CSV re-import preserves both columns. Downstream that needs the filing date (DOD sanity check, DataSift Probate Open Date, the month tag, dedup tie-break) uses `date_published` (fallback `date_added`).

## Notice Screenshots (proof-of-source)

Each scraped notice gets a full-page screenshot of its detail page on tnpublicnotice.com, captured the moment the reCAPTCHA is solved and the legal notice is visible (`notice_screenshot.py::capture_notice_screenshot`, called from `scraper.py` in the kept-notice branch). The image is the actual published notice, used to add legitimacy to outreach.

- **Scope:** foreclosures only by default (`config.NOTICE_SCREENSHOT_TYPES`, comma-separated env override). Toggle the whole feature with `CAPTURE_NOTICE_SCREENSHOTS` (default on). Capture is best-effort: a screenshot failure never drops the record. PNGs land in `output/notices/` (gitignored), named `notice_{ID}.png` by the numeric notice ID.
- **Carried on `NoticeData`:** `notice_screenshot_path` (local PNG, set at scrape) → `notice_screenshot_url` (hosted link, set at output time).
- **Hosting:** Apify run pushes each PNG to the key-value store and sets a shareable URL (mirrors the deep-prospecting PDF pattern). CLI run uploads to Google Drive when `GOOGLE_DRIVE_FOLDER_ID` + `GOOGLE_SERVICE_ACCOUNT_KEY` are set, else falls back to the local path. Helpers: `host_screenshots_via_drive()`, `set_local_screenshot_urls()`.
- **Delivery to DataSift:** the URL rides along as the `Notice Screenshot` custom field plus a "Notice Screenshot:" line in record Notes (`datasift_formatter`). DataSift's CSV upload cannot push an image into the REISift Gallery panel, so the link is the supported route.

## Scheduled First-to-Market Pull (build 1.0.42, 2026-08-14)

The TN Public Notice scrape now runs unattended in the cloud instead of on a workstation, and covers **probate as well as foreclosure** for Knox and Blount. Entry points: `src/ftm_runner.py` (one run) and `src/ftm_schedule.py` (the long-lived scheduler, the container's CMD). Full runbook: `deploy/FTM_RUNBOOK.md`.

```bash
python src/ftm_runner.py --doctor              # credentials, egress, state dir, searches
python src/main.py list-searches               # dump the LIVE saved-search dropdown labels
python src/ftm_runner.py --max-notices 2       # bounded dry run, writes nothing
python src/ftm_runner.py --commit              # the real thing
python src/ftm_schedule.py --next              # next 5 fire times, business-local
```

**THE SCRAPE IS GATED ON EGRESS, NOT ON CODE. This is the finding that reframes everything else.** tnpublicnotice.com decides per-IP whether it will serve notice detail pages at all. Verified live 2026-08-14 against the same logged-in account: from the office IP the page carries **no CAPTCHA whatsoever**, just "You are not permitted to view public notices from this computer at this time"; through an Apify datacenter proxy the same notice serves the normal Turnstile gate and the text; through Scrapfly residential it serves with no gate at all. A Fly machine is a datacenter IP by definition, so `proxy_resolver.py` is mandatory infrastructure, not an optimization. Resolution order: `SIFTSTACK_PROXY_URL` -> `APIFY_PROXY_GROUPS` + `APIFY_TOKEN` (the API token is NOT the proxy password; it is used to look the password up) -> direct. Apify's RESIDENTIAL group is **not on the current plan** (`availableCount: 0`); `BUYPROXIES94952` (27 US datacenter IPs) clears the block today. A run blocked this way exits **3**, distinct from a normal failure, because no retry fixes it. The CLI path previously had no proxy support at all while the Apify Actor did, which is exactly why the scrape worked in the cloud and died on a workstation.

**The gate is Cloudflare TURNSTILE, and the old solver never solved it.** `config.py` had recorded the 2026-07-13 migration but `captcha_solver.py` still called `solver.recaptcha()` and injected into `g-recaptcha-response`, a field the page no longer reads: every solve was billed and discarded. It now selects method and response field off `CAPTCHA_KIND`, reads the sitekey off the **live page** (a rotation logs `SITEKEY ROTATED` rather than silently killing the scrape), creates the `cf-turnstile-response` input when the headless widget never renders one, and runs the blocking 2Captcha call in a thread so the browser event loop keeps servicing the page. Verified live: gate cleared, notice text visible. **The gate is session-level, so one solve covers the rest of the run.** A blocked IP now raises `NoticeAccessBlocked` and aborts the whole run instead of grinding 50 results x 3 attempts against a wall.

**Zero notices is a FAILURE.** Success requires positively seeing the notice body; there is deliberately no "the challenge markup is gone, so we must have passed" inference, which is precisely the reasoning that reported 13 consecutive dead runs as successful over 19 days. `ftm_runner` reports a 0-notice run as EMPTY and exits non-zero.

**Probate (`Probate V2 Knox` / `Probate V2 Blount`, names verified live).** `main.py list-searches` dumps the real dropdown labels and flags configured-but-missing entries, because a mistyped saved search scrapes nothing and looks exactly like a quiet day. Three parsing bugs found by running real notices through the pipeline, all now regression-tested:
- **The PR was the court.** "Notice to Creditors" names the role in prose ("issued to the referenced Personal Representative by the Chancery Court") before naming the human under a standalone `PERSONAL REPRESENTATIVE(S)` heading, so a same-line pattern set `owner_name` to "By The Chancery Court". Patterns are now tried block-form first, a rejected candidate falls through instead of ending the search, and court/clerk prose is in `_INVALID_NAMES`.
- **The courthouse became the subject property.** A probate body's only street addresses belong to the court, the attorney, or the PR, so `_parse_address` now returns immediately for probate (it was uploading "400 W. Main Street", the Knox County courthouse). The real property is resolved downstream by `property_lookup` (Knox Tax API by decedent name -> executor family search -> people search), which works: a live run resolved 4100 Landon Dr from decedent "Doris O. Young".
- **The vacant-land filter deleted the entire type.** It judges by house number and probate has no address yet, so on a mixed run every probate record vanished while the foreclosures came through and the run looked healthy. `NO_ADDRESS_TYPES = {"probate", "divorce"}` is exempt per-record, so the filter keeps doing its real job on types that do carry an address.

**Two more fixes with reach beyond probate:** `max_notices` is now enforced **within** a results page (a cap of 1 still ground through all 50 results, paying a gate solve and screenshot for each, which matters because it is the cloud run's cost ceiling); and `_clean_and_split_name` no longer folds a spelled-out middle name into the surname ("Eric Lee Sharp" uploaded as last name "Lee Sharp", breaking record matching and skip trace), with a surname-particle list so "Van Buren" and "De La Cruz" stay whole.

**Deployment: LIVE on Fly as `siftstack-ftm` (deployed 2026-08-14).** A separate app from the SMS agent's `siftstack` because the shapes are opposite: the SMS agent is a web service that must never stop, this is a 10-40 minute batch job idle the rest of the day, and sharing a machine would put a long scrape in contention with webhook handling. Four deliberate choices: the **Playwright base image is pinned to the client version** (the site is ASP.NET postbacks behind a JS gate, so there is no HTTP-only path); a **volume at `/data`** holds `seen_ids.json`, `last_run.json`, `cookies.json` and `ftm_runs.jsonl`, because losing the seen-ID cache means re-scraping and re-paying for months of notices; a **scheduler process rather than `fly machine run --schedule`**, since Fly's schedules are coarse and pick their own minute while a first-to-market pull wants a specific business-local hour; and **`FTM_ARGS` ships without `--commit`** so the first scheduled run does everything except write. `deploy/sync_ftm_secrets.py` pushes credentials from `.env` in one staged call, masked by default.

**THE 407 THAT LOOKED LIKE BAD CREDENTIALS.** The first Fly deploy could not reach the site at all: 60s timeouts, then `407 Proxy Authentication Required` from Apify on a token and password that were byte-identical to the working local ones. The cause is that **Apify session ids accept only letters, digits, `_` and `.`** and `fly.ftm.toml` set `APIFY_PROXY_SESSION = 'tnpn-fly'`. Proven live from the machine on one credential set: `session-tnpn-fly` 407s while `tnpn_fly`, `tnpnfly`, `tnpn.fly` and `tnpn` all return 200. A hyphen in a session name is indistinguishable from a rejected password in the error, so `proxy_resolver._safe_session()` now rewrites illegal characters and logs the substitution. **The VM is `shared-cpu-2x` / 2GB, not 1x/1gb**: on one shared core Chromium took 60 seconds just to launch and the backfill would have run roughly twice as long as it needs to.

**Backfill: the 1000-row cap is why 12 months was never reachable.** The site truncates EVERY result set at 20 pages / 1000 rows, newest first, so a plain 12-month search silently loses its tail: Knox foreclosure and Knox probate both sat on that ceiling showing only their most recent weeks. The site itself retains 12 months and no more ("Notices for the past 12 months are available in the current search"), so 12 is both the target and the maximum. `--backfill-months N` re-submits each saved search once per calendar month over an explicit date range (`rbRange` + `txtDateFrom`/`txtDateTo`, set after selecting the saved search so its keywords and county checkboxes stay intact), and `--backfill-offset M` shifts that window so one 19-hour job becomes twelve resumable ones. Measured monthly volume: Knox probate ~150, Knox foreclosure ~100, Blount probate ~80, Blount foreclosure ~33, about **4,350 raw notices over 12 months**. Resuming is cheap because the seen-ID check now reads the notice id out of the RESULTS GRID and skips before opening the page (was ~5s per already-seen notice, now zero).

**Blount probate was returning nothing, for two stacked silent reasons.** `property_lookup._tpad_lookup` hit TPAD with bare `requests`: TPAD **403s anything without a browser User-Agent**, so every Blount lookup failed outright. Even fixed, the HTML page only ships an EMPTY table shell whose id is `searchResultsTable`, not the `resultsTable` the parser searched for; the rows come from `POST /TPAD/Search/GetSearchResults`, which returns clean JSON. Both failures were quiet (lookup returns [], address stays empty, validation later drops the record as "missing address"), so a Blount probate backfill would have produced ~950 records and zero usable ones. Also: **TPAD prints the house number LAST** ("LAKESHORE DR  5705"), which fails validation and Smarty unless normalized to "5705 Lakeshore Dr". A live test slice went from 0 usable to 3 of 5.

**Trustee sales leak into the probate saved search.** Its keyword is "probate", which also appears in foreclosure notices, so a successor-trustee sale surfaces in probate results and uploads to the Probate list with the trustee's law firm as the personal representative (seen live: a Marinosci Law Group notice produced "PR = From Felicia F. Coalson"). `foreclosure_filter.looks_like_trustee_sale()` drops those, and requires the ABSENCE of a genuine probate anchor (notice to creditors, letters testamentary, personal representative) so a real estate filing that merely mentions a trustee still passes.

**Probate notices never carry a phone number.** Measured on 10 Knox notices: 8 had no phone at all and the 2 that did carried the LAW FIRM's ("The Ebbert Law Firm ... Telephone (865) 234-2488", a successor trustee's office line). The PR is published with a mailing address only, so every probate phone must come from skip trace against the PR name and address; a number lifted from the notice body dials the estate's attorney.

**Notice screenshots retired 2026-08-14** (Ty: not used for anything from TN Public Notice any more). Capture, Drive/Dropbox/KVS hosting and the CSV re-write are removed from the live path and the tooling is in `archive/notice_screenshots/`. It was also the slowest step in a foreclosure notice, which matters directly on a multi-thousand-notice backfill. The `notice_screenshot_path` / `notice_screenshot_url` fields, the CSV column and the DataSift custom-field mapping are deliberately KEPT so historical records retain their URLs.

**BACKFILL COMPLETE 2026-08-16: 1,226 records, 936 distinct properties, all 12 months, 48 of 48 jobs.** Probate 786 / Foreclosure 476; Knox 910 / Blount 352. The daily schedule went live with `--commit` the same day (06:30 America/New_York).

**The constraint that dictated the whole backfill shape: the site blocks an egress IP by VOLUME.** One month running all four searches through a single sticky Apify session viewed about **204 notices** before that IP began refusing, and every later month then failed in ~60s against the same dead IP. Two mechanisms fix it, and both are load-bearing: `ftm_runner` rotates to a fresh Apify session id per PROCESS (counter on the volume), and the backfill runs **one process per (saved search x month)**, 48 jobs, keeping the worst case (Knox probate ~150/month) under the threshold. Even so ~7% of jobs hit a burned IP; a retry pass that re-runs any non-zero exit with a fresh IP converged both stragglers within three passes. Do not "fix" a run of exit-3s by retrying immediately in a tight loop; the pool is 27 addresses and they need to cool.

**seen_ids is persisted ONLY after a successful upload.** The scrape no longer writes it incrementally. Ordering is the whole point: the upload happens after the entire scrape, so persisting mid-scrape meant an aborted run left notices flagged as handled that were never sent anywhere. The first egress block did exactly that to **204 notices**, and a retry would have skipped every one of them permanently. `_revert_seen()` rolls back on failure, on `--no-upload`, and on any dry run.

**Verified in production, not just in tests:** across the 675 post-fix rows checked mid-run there were 0 junk owner names, 0 courthouse addresses, 0 trustee sales on the Probate list, and 0 duplicate rows within a job, while legitimate multi-token surnames survived intact (St. John, St. Leger, Van Zandt, Van Gentry, VAN DAVIS). Repeats ACROSS months are expected and harmless: a foreclosure republished over a month boundary appears in both files and `POST /property/` upserts by address (confirmed by re-POSTing and getting the same uuid back).

**The `county` stage now runs in the container** (was workstation-only): `_stage_county` falls back to `siftmap_standalone.SiftMapClient`, which needs nothing but `REISIFT_API_KEY`, when the Deal Room `_api` checkout is absent. A `capture` stage was added alongside it to snapshot the Knox City condemnation agendas, which are **overwritten at source** and cannot be recovered later, so it is in `DEFAULT_STAGES` despite uploading nothing. Live `FTM_ARGS` is `--stages notices,capture,county --commit`.

**Also fixed here:** `python src/main.py <mode>` used to dispatch into the Apify Actor whenever `APIFY_TOKEN` was present in `.env` (it is, for `consolidate_foreclosures`), so every local CLI call died on "tn_username and tn_password are required". The Actor path now triggers only on `APIFY_IS_AT_HOME` (or an explicit `SIFTSTACK_FORCE_ACTOR=1`). `datasift_api_upload.env()` reads `os.environ` before falling back to a `.env` file, so the uploader works on a box that has no such file. State paths honor `SIFTSTACK_STATE_DIR` / `SIFTSTACK_OUTPUT_DIR` / `SIFTSTACK_LOG_DIR`. Saved-search selection and per-page postbacks wait on `domcontentloaded` rather than `networkidle`, which regularly never settles through a proxy and abandoned a working search after 30s.

## FTM Daily Health Digest + Watchdog (build 1.0.50, 2026-08-31)

`src/ftm_health.py` answers every morning whether the first-to-market data actually got pulled, and posts one short message saying so. Built because `ftm_runner._notify` fires only when a run COMPLETES: a stopped machine or a dead scheduler thread emits nothing at all, and a missing message reads exactly like a quiet morning. Measured over the nine scheduled days to 2026-08-28: five OK, three EMPTY, one egress-blocked, and nobody was told in a way that carried the trend.

```bash
python src/ftm_health.py                  # the two-line daily summary
python src/ftm_health.py --full           # detailed report: feeds, stages, inventory
python src/ftm_health.py --check          # one line, exit 1 if red (the watchdog probe)
python src/ftm_health.py --selftest       # 45 assertions, no network, no writes
python src/ftm_schedule.py --health-once  # post right now, as the scheduler would
```

**The post is deliberately two lines, three when broken** (Ty, 2026-08-31: the first version shipped at 1,490 characters and was too much to read at 8am). `WHAT GETS SAID IS NOT WHAT GETS CHECKED` — every test in `analyze()` runs on every pass; a green day just has nothing worth saying, and a red day surfaces its top finding as the single reason line, trimmed to one sentence by `_short_reason()` because the runner's empty-notices detail runs 180 chars and ends in a command to paste.

```
:white_check_mark: *FTM Aug 28* - 8 new records
Foreclosure 8 - Probate 0 - Condemned 0
```

**Three counting rules, each from what the live volume actually showed:**
- **UPLOADED IS NOT NEW.** `POST /property/` is upsert by address and the county stage re-uploads the same 10 condemnation rows every day (proven: the address column of `knox_ftm_pull_*.csv` hashes identically across 08-22, 08-25, 08-28). New is measured against `<STATE_DIR>/ftm_record_ledger.json`, seeded once from history excluding the reported day so day one does not claim 977 new records. Idempotent: re-running the same day counts zero.
- **A ZERO DAY IS NOT A DEAD FEED.** Saved searches publish in bursts (Knox probate landed 08-24 and 08-25 and nothing either side), so the metric is DAYS SINCE a feed last produced, against `FTM_FEED_STALE_DAYS` (default 7), never a single quiet day.
- **A SKIPPED STAGE IS NOT A HEALTHY STAGE.** `StageResult.ok` counts `skipped` as OK, so a county stage that loses its SiftMap client still exits 0 and Slack still shows green. The audit compares what ran against what `FTM_ARGS` asked for. Checked here rather than by changing the runner's exit contract, which the scheduler rides on.

**Per feed, not aggregate.** The runner reports notices as one number, so 2026-08-28 uploaded 19 records that were all foreclosure while both probate feeds sat silent, and it read as healthy. Counts come by county x notice type off the day's CSV.

**List names are read from the CSV's own `Lists` column, never re-derived**, because the two mappings in this repo disagree: `datasift_formatter.NOTICE_TYPE_TO_LIST` sends `code_violation` to "Code Violation" while `knox_ftm_pull.LIST_NAME` sends it to "Condemned", and knox_ftm_pull is what writes those rows.

**`_csvs_by_day` must keep EVERY CSV per day, not the last one.** A day can hold several (the backfill wrote 48), and keeping one path per day undercounted the ledger seed by an order of magnitude (105 properties instead of 977).

**Two layers, because a run cannot report on itself.** Inside the box, `ftm_schedule.py` fires the digest at `FTM_HEALTH_AT` (default 08:00 business-local, `off` disables) as a separate event kind interleaved with the run, not a second `FTM_SCHEDULE` slot, since every slot would otherwise run `FTM_ARGS`. It stays in the same process because the run history, seen-ID cache and ledger all live on one volume and Fly attaches a volume to one machine. Outside the box, `.github/workflows/ftm-heartbeat.yml` runs daily at 14:00 UTC on GitHub, SSHes in and reads `--check`; it parses the verdict off the printed line rather than trusting flyctl to propagate a remote exit code, because a watchdog that silently always passes is worse than none. **Scheduled workflows only run from the default branch, so the watchdog is inert until this is merged to `main`.** Repo secrets `FLY_API_TOKEN` (scoped `fly tokens create ssh`, one app) and `FTM_HEALTH_WEBHOOK` are already set.

**Trade-off accepted:** reporting new records only means a healthy quiet day prints all zeros and resembles a broken one, so the tick against the siren is load-bearing rather than decorative. Amber renders as the all-clear, since amber means nothing is broken and its note is exactly the noise being cut.

`FTM_HEALTH_WEBHOOK` falls back to `SLACK_WEBHOOK_URL`; register any new env var in `deploy/sync_ftm_secrets.py`'s `OPTIONAL` or it never reaches the machine.

**Also fixed here:** `main.py`'s zero-notice alert passed the webhook URL and the message in the wrong argument order, so `requests` raised on a non-URL, `_send_webhook`'s bare `except` swallowed it, and that alert had never once fired since it was written. Exactly the class of silent failure it exists to warn about.

## Scraping Backend: Scrapfly (build 1.0.31+)

The gated notice detail fetch (the "caps structure": residential proxy, anti-bot, reCAPTCHA, and the proof-of-source screenshot) can run through the **Scrapfly API** instead of the in-house Playwright + 2Captcha path. Selected by `SCRAPE_BACKEND` (defaults to `scrapfly` when `SCRAPFLY_KEY` is set, otherwise `playwright`).

- **`scrapfly_client.py`** provides `ScrapflyNoticeClient`. `login(session)` logs into Smart Search inside a Scrapfly session (forms-auth cookie + sticky residential IP), then `fetch_notice(id, session)` opens the detail page with `asp=True` + `render_js=True`, a JS scenario clicks "View Notice" (ASP solves the reCAPTCHA), and it returns rendered HTML + a full-page screenshot in one call. `fetch_notices(ids)` logs in once and yields a result per ID. Best-effort with retries; every call returns a `NoticeFetchResult`.
- **Scraper integration** (`scraper.py`): when `SCRAPE_BACKEND == "scrapfly"`, Playwright still drives login + saved-search navigation and supplies each notice ID, but the per-notice content + screenshot come from Scrapfly via `_scrapfly_notice()`. Any Scrapfly failure falls back to the 2Captcha path, so the swap is safe. Returned HTML is parsed by `notice_parser.parse_notice_html()` (shares field extraction with `parse_notice_page`).
- **Screenshots** come natively from Scrapfly (`screenshots={'notice': 'fullpage'}`), saved to `output/notices/` and hosted/linked exactly like the Playwright path.
- **Tooling:** `scrapfly_spike.py --id <id>` validates one notice (gate clears + screenshot) before relying on it. `backfill_screenshots.py [--csv ...]` logs in once and backfills screenshots for a master list (e.g. the output of `consolidate_foreclosures.py`), writing `notice_screenshot_path` / `notice_screenshot_url` back to the CSV.
- **Env:** `SCRAPFLY_KEY` (required), `SCRAPE_BACKEND`, `SCRAPFLY_COUNTRY` (default `us`), `SCRAPFLY_RENDER_WAIT_MS`, `SCRAPFLY_TIMEOUT_MS`, `SCRAPFLY_MAX_RETRIES`. Needs `scrapfly-sdk` (in requirements.txt).
- **Open validation:** whether Scrapfly's ASP clears this site's in-page reCAPTCHA "View Notice" gate is confirmed per-notice by the spike. A `gate_not_cleared` result means the JS scenario action schema or an explicit CAPTCHA step needs a tweak.
- **STATUS 2026-08-14: the route wired into `scraper.py` is the broken one.** `_scrapfly_notice()` calls `fetch_notice()` (a direct `Details.aspx?ID=` fetch), and the client's own `fetch_notice_via_search` docstring explains why that cannot work: every Scrapfly scrape gets a fresh ASP.NET cookieless session, so a detail fetch lands in a session that never ran a search and the server returns an unpopulated shell. Live result is `gate_not_cleared` on every notice, ~3 minutes each, before falling back to Playwright. `fetch_notice_via_search` (search + walk inside ONE call) **does** work: verified live returning real notice content with no gate at all from Scrapfly's residential IP. Until the saved-search equivalent of that in-session walk is built, **leave `SCRAPE_BACKEND=playwright`** (`.env` currently overrides it to `scrapfly`, which is what makes runs slow rather than wrong).

## Foreclosure Master List Consolidation (build 1.0.31+)

`consolidate_foreclosures.py` builds a master list of still-active foreclosures from the last N months of runs. It pulls each Apify run's `output.csv` from the run's key-value store (the default dataset is unused), merges local `output/` CSVs, dedupes by **property** (address + city, keeping the latest sale date so republished/postponed notices collapse to one), and removes any whose `auction_date` ("option date") has already passed. Needs `APIFY_TOKEN`. Output: `output/foreclosure_master_active_<date>.csv`.

```bash
python src/consolidate_foreclosures.py --months 3                  # Apify + local
python src/consolidate_foreclosures.py --months 3 --require-sale-date  # drop no-date junk
python src/consolidate_foreclosures.py --county Knox --no-apify     # local only, one county
```

## Comp Package Engine (build 1.0.33, 2026-07)

One-command, boundary-filtered comp package for a subject property (the "158 Old State Rd" deliverable, generalized). Pipeline: subject facts -> API sold/active pull -> boundary clip -> condition bucketing -> dual-track ARV -> rehab scenarios -> MAO math -> buyer matching -> branded Excel workbook.

- **`src/zillow_market_api.py`** — reusable OpenWeb Ninja `/search` client. THE API CONTRACT MOVED: `similar-sale-homes` (and every other comps-style endpoint) is retired and 404s; `/search` is the workhorse. Hard-won contract (verified 2026-07-21): `home_status` must be exactly `RECENTLY_SOLD`/`FOR_SALE` (else 400); every search caps at 41 rows with `totalPages=1` (~5 weeks of sales in an active zip), so `pull_sold()` partitions by `min_price`/`max_price` bands and recursively splits saturated bands (recovers 2-3 years per zip, ~50-80 calls); `price_min`/`price_max` are SILENTLY ignored — always check the echoed `parameters` object to confirm a filter applied; `dateSold` is epoch ms; `soldPrice` is a display string (use `unformattedPrice`); `homeType: LOT` can be a house sold at land value or a new build with missing sqft (verify against the county card). MLS-only: auction/wholesale/off-market transfers never appear — county records are truth for those.
- **`src/comp_package.py`** — CLI orchestrator (see Commands). Boundary = bbox AND street-regex (apply both: bbox catches street misses, streets catch bleed across I-40/highway edges). Condition bucketing by sold-price/Zestimate ratio (>=0.90 renovated/retail, <=0.70 distressed). Buyer sheet auto-matches the latest `output/buyers_datasift_*.csv` by zip. County card overrides (`--beds/--baths/--sqft/--year-built`) beat Zillow — aggregators get bedroom counts wrong.
- **`comp_analyzer.py`** `fetch_comparable_sales()` now routes through `zillow_market_api` (old endpoint dead); the ARV/adjustment/report engine on top is unchanged.

**Rollout (2026-07-21):** the API pull is the CORE comp-acquisition path across the deal-analysis stack. `deal_analyzer.py` and `main.py comps` already route through the fixed `fetch_comparable_sales`; `real-estate-comping.skill` and `deal-analyzer.plugin` now teach the API-first path (comp-package contract) with manual Zillow/Redfin browsing preserved as the no-key fallback for community users who skip the API. `property_enricher.py` is unaffected (uses the still-live `property-details-address`). Deep-prospecting v4 has no comp surface (heir resolution only). No SiftStack module calls apiv2.reisift.io directly (all CRM writes are Playwright browser automation or Deal Room `_api` scripts, which carry their own Api-Key auth per Ty's directive).

**Dual-track ARV (bedroom-band rule, Ty 2026-07-21):** a subject whose bed count is below the comp set lives in a LOWER value band than per-bedroom adjustments imply (37914 proof: renovated 2-beds capped $215-280K while same-size 3/2s ran $285-385K; a NEW 688sf 3/2 beat the whole 2-bed band at $265K). Base ARV = same-bed renovated comps only, clamped to that band's MEDIAN price (extra sqft cannot escape the band); reconfig-to-more-beds is a labeled UPSIDE track (capped at band p75) credited only after a walkthrough verifies the layout converts. Underwriting (MAO, contract targets) always uses the base track; future-value projections ride the same-bed curve. For stalled/partial renovations, underwrite full gut until walked.

## Dispo Stack (build 1.0.34, 2026-07)

Reusable buyer-finding + dispo-outreach pipeline, generalized from the 158 Old State Rd deal so ANY future property starts with deed-verified buyers and 3-source contact data instead of backfilling. Chain: `buyer_sweep` (who buys here) -> `dispo_skiptrace` (how to reach them) -> `deal_package` (one clean workbook). Runs against the shared Deal Room `_api` SiftMap client + reisift Open API key.

- **`src/buyer_sweep.py`** — SiftMap deed-level buyer sweep for a zip. Pulls the sold universe (Zillow `/search` band pull or a saved `--sold-json`), filters to the investor band (`--min-price/--max-price`, default $25K-$170K, `--months` default 18), then per sale runs SiftMap `autocomplete -> get_detail` for the DEED `sale_history` (buyer_name, is_cash_sale) + `owner_info` (portfolio size/value/equity, mailing). Aggregates + ranks buyers by purchase count, band-fit, portfolio. **Unmasks hidden principals:** when an LLC's mailing address is a residence, it reverse-lookups that address through SiftMap `owner_info` and takes the human owner as the principal (the "Harper move"), falling back to Enformion BusinessV2 officers. Live 2026-07: resolved 175/193 37914 sales -> ranked buyer list; found TN Super Props -> Jonathan Harper, Braden Family -> Joshua Braden by reverse-address. Output `output/buyer_sweep_<zip>_<date>.json|.csv`.
- **`src/dispo_skiptrace.py`** — three-source skip-trace waterfall with a built-in AUDIT MATRIX. Per contact: Source 1 Enformion Person Search (address-anchored via `_best_person` to beat common-name collisions), Source 2 Tracerfy batch ($0.02/rec), Source 3 web people-search cross-check (MANUAL: aggregators bot-block, so it merges a `--web` JSON dropped in by an agent/browser). Dedupes the union, Trestle-scores every unique number, and emits per-number `sources` + `confirm_count` (x2/x3 = cross-confirmed) plus a per-contact audit showing which source MISSED (answers "did we skip-trace this landline at both Tracerfy AND Enformion?"). Dial tiers = phone_validator standard (81-100 first, 61-80 second, 41-60 third, <=40 drop). Input = contacts JSON; output `.json|.csv` with `single_source_flag` + source-gap list.
- **`src/enformion_business.py`** — Enformion **BusinessV2** client (`galaxy-search-type: BusinessV2` on `devapi.enformion.com/BusinessV2Search`, verified live). The v1 `BusinessSearch` type is access-denied and `AddressSearch` is unlicensed on this account. `find_principals(entity, city_state)` returns human officers from `usCorpFilings`/`newBusinessFilings`, filtering out entity self-refs and commercial registered-agent fronts (Northwest Registered Agent, US Corp Agents, etc.).
- **`src/deal_package.py`** — spec-driven 6-sheet workbook generator (the consolidated 158 deliverable, generalized): 1 Deal Summary (numbers to use, value anchors, done-work story, contract gates), 2 Dial Sheet (ranked buyers with PER-BUYER open/target prices), 3 Deal Math (buyer-side + your-side, rehab detail, dual-track ARV), 4 Comps (each with its ROLE in the pitch), 5 Pitch + Sequence (30-sec script, objection answers, day-by-day plan), 6 Sources + Audit. Every section optional on its spec key. DataSift brand styling, zero em/en dashes. `--template` writes `deal_spec_template.json`; `--spec x.json --out "Addr_Deal_Package.xlsx"` renders.

**Feasibility framing (Ty, 158 run):** contract price at/above the as-is band converts a discount-wholesale into a dispo-EXECUTION play: the fee is won on the buyer side, not the buy. GC-model flippers drop out once rehab is heavy (their MAO collapses); the buyer pool becomes SELF-PERFORMERS and landlords, whose MAO/1%-rule math tolerates a higher price. Always verify the seller's real payoff at the Register of Deeds before trusting a stated "what he owes" number, and hold a novation/MLS listing as the backstop (an MLS shell sale is the true market ceiling). Per-buyer ask prices are tuned to each buyer's model (self-performer > landlord > out-of-state), not one blast number.

## Post-Walkthrough Package (build 1.0.35, 2026-07)

`src/post_walkthrough.py` is the JOIN POINT of the deal-analysis stack: the one workbook you build the hour after walking a house. It spins the comp engine, the rehab engine, the walkthrough findings, the exit engine, and the dispo stack into the exact 8 sheets of `Post Walkthrough Template.xlsx` (Overview | Exit Strats | Comps | Active-Pending | Repair Logic | Repair Numbers | Buyer Targets | Outreach Sheet), contextualized by the LIVE Sift lead. Where `comp_package.py` answers "what is it worth", this answers "we walked it, now what do we do with it and who do we call".

- **Sift lead is the anchor, not the address.** `load_lead()` runs the Deal Room `dossier.build_dossier(flow="A")` (CRM record + custom fields + message board + SIFTline cards + activity summary + SiftMap detail). Auth defaults to the **no-expiry Api-Key account** (`DEFAULT_SIFT_ACCOUNT = "datasift-apikey"`) by setting `REISIFT_ACCOUNT`, which `reisift_auth._resolve_account_name` honors ahead of `active_account`; `--sift-account` switches to a JWT account when the lead lives elsewhere. Live 2026-07-23 on 158 Old State: owner Maron Brown, status Warm Lead, SIFTline Acquisitions/Offer Accepted, 11 board messages (surfaced the real blocker: title not cleared).
- **Record field names (verified live, they are NOT the CSV upload names):** `estimate_value`, `equity_percent`, `last_sold`, `last_sale_price`, `rental_value`, `sqft`, `bedrooms`, `bathrooms`, `year`, `lot_size`, `parcel_id`/`apn`, `investor_score`, `structure_type`, `assigned_to` (bare uuid, not a dict), `address{street,city,state,postal_code,county,latitude,longitude,vacant}`, `owner{first_name,last_name,company,address{...}}` (mailing lives here). County and lat/lon come off `address`, so the comp Dist column works with **no Zillow call**; `rental_value` auto-feeds the BRRRR line.
- **Subject-fact precedence:** explicit CLI (county card) > Sift record > Zillow. Aggregators get bed counts wrong, so the human override always wins.
- **Repair Numbers = the rehab engine expanded to a 4-scenario matrix** (Cosmetic at existing config / Mid Reno / Full Gut T2 / Full Gut T3 at the reconfig target), left block category x scenario, right block itemized line items per category. Line-item labels must NOT carry tier-dependent unit rates or the same line splits into one row per tier. Walkthrough **credits** (work the seller already paid for) and **team-walk flags** are their own rows, never smeared into categories, so every dollar traces back to Repair Logic. Bottom block: materials, labor, subtotal, soft costs, GC grand total, and a **self-perform estimate** (`SELF_PERFORM_LABOR_FACTOR = 0.55`, the lane that actually buys heavy-rehab shells).
- **Exit engine scores up to six exits off the CONSERVATIVE ARV track** and prints why each is recommended AND why not: wholesale assignment, wholetail, flip same-config T2, flip reconfig T3 (gated on `reconfig_verified`, else labeled upside only), BRRRR, novation/listing. **Only the exits that clear their gate get a suggestion block** (Rami, 158 review: the template's six slots were placeholders, not a quota); everything ruled out is named in the headline and explained in the logic block. If nothing clears, the two closest misses render under an explicit "nothing cleared its gate" banner. Each exit carries `kind` (assign/resale/hold): the Outreach sheet names the **buyer's** exit (best viable `resale`), never our hold. BRRRR profit is cash out at refi, a different unit from sale profit, and the logic block says so out loud.
- **EXACT numbers, not ranges (Ty, 112 Milligan review).** `EXACT_NUMBERS = True` makes every cell print one figure; the lo/hi still drives the math and surfaces as a single "If it moves" sensitivity line under each block. A wide band is not an answer you can take to a seller or a buyer. The range machinery below still computes the downside, it just does not render in the cells.
- **Lanes we actually run: wholesale, wholetail, fix and flip, rental (dispo angle). Novation is NOT modelled** and was removed from the exit engine, not just hidden.
- **`tight_arv()` is the underwriting ARV.** The dual track gives the wide market picture; underwriting uses the tight set and overwrites `arv["base"]` with it. Three hard rules: RECENT (prefer 12 months, widen to `--months` only if that leaves under 3 comps, and say so), SIZE (`ARV_SIZE_LO/HI` 0.70-1.35x subject sqft, because $/sf does not carry across a 2x size gap: a 2,392 sqft sale cannot price a 1,400 sqft house), SAME BED (clamped to the same-bed median sale so extra sqft cannot escape the bedroom band; a +/-1 bed widen costs an 8% discount). Emits a `basis` string (comp count, bed, sqft window, date span, median $/sf) that renders on Exit Strats. **Pass a `--months` POOL wider than the preference** (24 works) or the upstream recency cut starves the widener: 0.5mi + `--months 12` left only 2 comps.
- **`--months` is enforced on the cached-pull path too.** A saved `--sold-json` spans years; without the filter, stale sales quietly set the ARV.
- **Prices ship as RANGES unless we are confident** (Marwan, 158 review: "anytime it gives us a price, can it give us a range if it's not confident"). `rng()/fmt_rng()` carry lo/hi/point/confident; a confident figure writes a numeric cell, an unconfident one writes `"$X - $Y"` (plain hyphen). Rules: rehab is always a range (-10%/+15%, overruns skew high) until a signed bid lands in `walk["bids"]`; ARV is the comp band itself and tightens to one number only at n>=5 with band width <=30%; a signed `contract_price`/`assignment_price` is a fact, a derived MAO is a range; profit pairs the low sale with the high rehab.
- **Comps sheet restructured.** The template's second date column ("Date") had drifted from "Sold" in the sample data, so both ambiguous columns are replaced by the two facts that get argued about in a dispo call: **vs Zest** (sold over Zestimate, the signal the Bucket is derived from, so the call is auditable) and **Buyer (deed)** (who actually bought it, `CASH:` prefixed, joined from the buyer sweep's `records` block via `_norm_addr`). That wires the comp table into the dispo list: the buyer of the distressed comp two streets over is the person to call.
- **Bucket refinement (`refine_bucket`), a real accuracy fix the deed join exposed.** Zillow re-anchors the Zestimate to a recent sale, so an investor buy shows a ~1.00 ratio and `comp_package.classify` reads it RENOVATED, dragging the same-bed retail median down and understating ARV. When the ratio sits in the absorbed band (0.97-1.03) OR the deed shows an entity/cash buyer, AND the $/sf is well under the retail median, the comp is rebucketed. **Size guard:** $/sf falls as houses get bigger, so a sale priced at or above the retail band's lower quartile is never demoted (this is what keeps a large renovated comp from being thrown out). Refinement runs BEFORE the ARV: demoted comps are withheld from the list passed to `dual_track_arv` (which calls `classify` internally) but still render on the Comps sheet, correctly labeled, with a footnote counting the corrections. Live 158: 4 investor buys ($105K, $105K, $132K, $163K) pulled out of the 2-bed retail set, base ARV $265K -> $280K and tight enough to publish as a single number.
- **Walkthrough JSON is the human layer** (`--walkthrough-template`). Anything filled in OVERRIDES the live record, so fields stay empty unless the walk proved the record wrong. `work_done[].credit`, `flags[].cost`, and per-item `scenarios` flow straight into the matrix; `gates` render as pre-contract verify items.
- **`single_scenario` (walk key, 2026-08-10):** once the menu phase is over (contract signed, comps dictate the finish), the walk JSON collapses the 4-column matrix to ONE plan: `{"key","label","tier","scope","gut","beds","baths","drop"}`. Exits then price every lane off that one work number (`work_rng`/self-perform/pitch all fall back when the scenario list has a single entry). Comp-driven finish upgrades ride as named `flags` rows (auditable deltas), with the evidence recorded in a `comp_finish_basis` walk field. Built for the 3014 Sanland comp-match consolidation.
- **Placeholders, never blanks (Ty, 2026-08-10):** a pending sub quote never renders as $0 or an empty cell. Walk flag `"placeholder": true` gives the line a realistic assumed cost painted RED (C00000) with a legend row, so the grand total is always a true number; replace with the signed bid and re-render. Pair with `"drop"` on the scenario when the placeholder REPLACES an engine category (Sanland: engine Roof line dropped, the red $8,500 roofer line IS the roof budget). Labor model: `"self_perform_factor"` + `"labor_model_label"` walk keys override the 0.55 own-crew factor (Sanland runs 0.75 "PM + subs (owner-managed)"), renaming the second budget line and the flip lane to the model the operator actually runs.
- **Financing in the profit + Lender Analysis sheet (2026-08-11):** a walk `"financing"` block (`kind/rate/points/term_months/ltc/draws/lender/assumed`) bakes private money into every resale lane: profit goes NET OF DEBT (points + interest on the full balance over the lane's hold, conservative vs a draw schedule) plus buy-side closing (`BUY_CLOSE_FLAT` $900 + `BUY_TITLE_PCT` 0.77% title). ROI reads as cash-on-cash when financed, and a financed flip must ALSO clear the $10K wholesale floor to stay suggested. A 9th sheet, Lender Analysis, renders sources and uses, the draw schedule, loan-to-ARV, equity cushion, day-one as-is coverage, a band-floor stress case, the payoff waterfall at the POINT ARV over the FULL term (the conservative case; Exit Strats mids the band on a faster hold, the truth lives between), and the lender's annualized yield. `"assumed": true` paints the red placeholder-terms banner. No financing block = the old cash-basis math, byte-identical.
- **Free re-runs:** `--sold-json` reuses a saved band pull (`output/zillow_37914_sold.json`) instead of paying for the 50-80 call partition again. `--save-pack` writes the assembled pack; `--spec` re-renders it. Buyers come from `buyer_sweep`'s `ranked` list (`buyer`, `n_buys`, `cash_n`, `avg_price`, `portfolio_n`, `principal`, `buys[[addr,date,price]]`), ranked by fit against THIS deal's band and capped at `--max-buyers` (default 25) with the drop count stated on the sheet.
- **As-is band is the number that decides the deal, and it is the easiest one to corrupt.** Three guards, learned on the 112 Milligan run: (1) `NON_ARMS_LENGTH_RATIO = 0.30` drops family deeds/quitclaims (a $12,000 sale on a $247,700 house); they still render on Comps with a NOT ARM'S LENGTH role note. (2) Size band 0.65-1.40x subject sqft, because $/sf does not transfer across a 2x size gap. (3) Priced BELOW the retail band floor, because "sold under Zestimate" catches ordinary $240K-$300K trades that are not as-is investor buys. Best source when available is deed-verified cash/entity purchases from the buyer sweep (needs 3+ in the size band); the distressed bucket is the fallback. When the pocket is too thin for any of it, set `as_is_value` in the walkthrough JSON with a written basis: that override exists for exactly this.
- **Boundary discipline is not optional on the ARV.** 112 Milligan at 1.0mi bled into the Chaucer/Milton/Bobwhite subdivisions and pushed base ARV to $325K; held to 0.75mi the pocket reads $300K-$395K around the next-door twin at $305K. Always test 2-3 radii and look at WHICH streets enter before accepting an ARV.
- **Degrades, never fails:** no CRM auth, no API key, no buyer sweep, no skip trace each render a stated reason in place of the section and the workbook still builds.

**`buyer_sweep.py` auth (fixed 2026-07-23):** the sweep took `reisift_auth`'s `active_account`, normally the ~48h admin JWT. With that token expired every `get_detail` threw, the per-property `except` counted it a miss, and the run exited 0 with "resolved 0/133 sales" as if the market were empty. It now pins `--account` (default `datasift-apikey`, no expiry) into `REISIFT_ACCOUNT` and logs an explicit AUTH-or-COVERAGE error when it resolves zero of a non-empty target list. Same class of failure as any other silent-degradation path: a run that "succeeds" with no data is worse than one that fails.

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

## Obituary Opportunity Ranking (build 1.0.37, 2026-08)

`src/obituary_opportunity.py` turns a reisift account's **Obituary list** into a lean-budget call order. The premise: a notice-of-default owner is on every wholesaler's mail drop because the filing is public and machine readable, but a decedent home is only reachable after somebody researches who died, who inherited and who signs. That research is the moat. Chain: pull (detail + custom fields) -> gate -> six weighted components -> branded 6-sheet Excel. Read-only, runs on the no-expiry Api-Key account (`datasift-apikey` = ty+2).

```bash
python src/obituary_opportunity.py --pull                          # refresh output/obituary_raw.json
python src/obituary_opportunity.py --out output/Obituary_Opportunities.xlsx --top 60
python src/obituary_opportunity.py --min-months 6 --mail-cost 0.75 --touches 6
```

**What the ty+2 obituary universe actually is (measured live, 740 records, 424 qualified):** NOT a distressed-debt list. 63% of qualified records are free and clear, **99% carry no auction-track flag at all**, and only ~3% carry any tax delinquency, lien, vacancy or code action. It is paid-off senior homes whose owner died. The motivation is the estate itself, so the pitch is speed, certainty and as-is, not rescue.

**Weights are set from that measured distribution, not intuition** (`W_DISTRESS 28, W_FIT 22, W_EQUITY 20, W_TIMING 12, W_SATURATION 10, W_CONTACT 8`). A first pass at equity 30 / saturation 20 produced only **11 distinct scores across the top 40** because on this list equity and quietness are near-constants. **Saturation is a LIST-level advantage, not a within-list ranking variable**: it is the reason to work obituary over foreclosure, and it is already banked the moment you pick the list. It is weighted 10 and the finding is stated on the Overview sheet rather than buried in a weight. The variables with real spread are dataflik `investor_score` (p10 18 to p100 100), `realtor_score` (inverted: a high one means an agent wins it, not you) and `year` built (older stock means rehab, which means retail hesitates).

**Gates (each counted on sheet 6, nothing silently dropped):** no obituary/death date; **under 3 months since death** (Ty's rule, give probate time to open, drops 237 of 740); already sold or an MLS sale after the death; `DEAD_STATUSES`; upside down; do-not-mail; no value; over the $700K buy box (drops 57); not single family.

**Two traps this build exists to avoid, both caught live:**
- **`Total Delinquency` is liens PLUS taxes.** 6031 Ridgeview reads 13,766.72 = 12,908.72 lien + 858.00 tax. Reading it as the tax figure double counts the lien and inflates exactly the records the model is built to surface (it put a lien-only record at rank 1). Tax amount comes from `Tax delinquency amount` or native `tax_delinquent_value`, never from Total Delinquency. Unpaid tax YEARS are often only in the `notes` prose, so `flatten()` parses "Unpaid county tax years: 2025" as a fallback.
- **Gate on lead status, not just on sold.** 205 Shasta Dr topped the ranking on perfect fundamentals (vacant, absentee, free and clear, investor score 91) while sitting at `not_interested`. `DEAD_STATUSES` drops those 22 records; `IN_PROGRESS_STATUSES` flags rather than drops the ones already being worked.

**Every row ships a "Must verify" note**, because whether the person who died is the owner of record is NOT verifiable from CRM data. Zero ty+2 obituary records carry a probate open date, decedent name or resolved heir, so the whole research layer is still ahead and the spouse-obituary trap is live on every single row. Sheet 3 isolates the ~12 records that actually carry hard distress, since that is where the lien and tax-delinquency numbers exist at all.

**Rate limit:** `/api/internal/` throttles hard. Six threads at ~7 req/s 429'd 529 of 740; single-threaded at ~2 req/s with backoff on the server's "available in N seconds" hint completed cleanly. `pull()` is resumable and checkpoints every 25 records.

## County List Playbook shards: what SiftStack consumes (2026-08-31)

`src/list_inventory.py`, `src/staging_build_39049.py`, `src/siftmap_pull.py` and
`src/list_inventory_report.py` all read `https://learn.datasift.ai/county-data/<st>.json`
(2-digit state shard, 5-digit FIPS keys inside). SiftStack is a READ-ONLY consumer: the
page, the shards and their builders live elsewhere (`Interactive Educational Websites`
for the page, `Deal Room Coaching Call/_api/` for the builders, runbook
`_api/RESOURCE-PAGE-RUNBOOK.md`).

**There are TWO shard families and they do not agree.** `/county-data/` scores each list
**standalone** and is what these modules read. `/capture-data/` is the market share ladder,
where every rung is **marginal** (it counts only the deals the rungs above did not already
reach) and the list-size column is cumulative. The site shows the ladder and HIDES the
standalone table wherever a county has one, so a segment's on-screen doors/deal is usually
NOT the number in `county-data` that these scripts rank on. That is expected: standalone
answers "is this list worth marketing to", marginal answers "what do I pull next without
paying twice for the same deal".

**THE CAVEAT THAT MOVES NUMBERS: `county-data` ships June 2026 as ZERO deals in every
county.** `trend[Jun] == 0` in 216/216 TX, 87/87 OH and 95/95 TN, while the shard labels
itself "2026-01 .. 2026-06 (6 complete months)". The window is a hard-coded constant and
both families run the same query with the same dedupe; they just called the endpoint on
different days, and deed recording lags 4 to 8 weeks (county sweep 2026-07-18, ladder
sweep 2026-08-11/13). So every `deals`, `dpd` and `lift` these scripts read sits on a FIVE
month denominator: Knox 745 against the ladder's 927, Harris 9,440 against 10,440, capture
higher in 187 of 216 TX counties and lower in zero. The 37 `deep_fips` counties are a third
generation, pinned to an older cached payload. **Anything that gates on lift (P1/P2
selection in `staging_build_39049.select_segments`, the `list_inventory_report` P1/P2 split)
is ranking on that short window.** The ordering is broadly preserved because the missing
month hits all segments, but absolute doors/deal reads about 20% high. Agreed fix, not yet
run: refill June against the same window plus a lag guard that refuses to ship a month
reading zero or far below trend. A plain re-run of `national-sweep.py` does nothing, it
skips any county already marked `"profile":"rich"`.

Shipped 2026-08-31 on the page side (commit 7367bc0 on `main`, the only branch Amplify
builds): the Excel export now mirrors the visible cards one tab each, and every displayed
count is the rolling six month read. Full contract: the learning-pages `CLAUDE.md`.

## ty+1 Staging Build-Out - Franklin County OH 39049 (build 1.0.45, 2026-08-19)

One-shot build of the ty+1@dataflik.com staging account from the 5-day challenge structure, driven by the County List Playbook shard (`learn.datasift.ai/county-data/39.json` key `39049` - state 2-digit shard URL, per-county keys inside). Driver: `src/staging_build_39049.py` (phases `preflight/sequences/size/pull/feeders/crm-clear/crm-mirror/qa`, DRY by default + `--commit`, state `output/staging_39049_state.json`, idempotent + read-back everywhere). Auth: `src/reisift_session.py` holds the target token IN PROCESS with a `verify_target()` hard gate before every write phase (email + account uuid + live read), so nothing can write to production ty+2.

**Auth reality:** ty+1 is reached by a PASTED JWT installed via `reisift_auth.py add datasift-admin <jwt>` (the Session auto-detects a valid one in the `_api` store). **Staff-to-staff impersonation is refused** - `POST /api/internal/impersonate/ty+1@.../` from the valid ty+2 staff token 403s empty-body, both raw and %2B-encoded. Password mint and refresh were also dead ends; a fresh cURL paste is THE unblock.

**What is live in ty+1:** 19 P1 doors-per-deal lists (`Franklin OH P1-01 - <seg>` ...) with pulls submitted for 44,398 records; 48 SiftMap presets (46 segment feeders with auto-add + buy box + `year_built_min/max` 1940/2010, a manual sold-pull preset "Franklin OH - Sold Since 2023-01", and the self-cleaning "Franklin OH - Recently Sold - Suppress" with `in_my_account_mode: "in"` tagging `recently sold`); the full 20-folder / 98-preset challenge CRM mirror cloned live from ty+2 (uuid -> title -> uuid translation, per-folder counts verified); 9 custom lead statuses; the active "Recently Sold to Sold Status" sequence (tag added -> status sold, Transactions folder); all test sequences/presets/quick-filters wiped (sequence backups in `output/backups/`). All 74 marketing presets (folders 01-13) carry `any_structure_type: ["Single Family Residential"]` + `year: [1940, 2010]` + a data-driven 75-neighborhood exclusion set (Market Finder Ohio/Franklin extraction scored by investor transactions, margin, and buy box; `output/franklin_neighborhood_suppress.csv`). FTM investigation: `deploy/FTM_FRANKLIN_39049.md` (Franklin has NO provider data for tax sale / eviction / code violation / divorce; county-direct is the only way in; no paid signups needed).

**Hard-won contracts (all verified live, most fail SILENTLY if wrong):**
- Records-page must grammar: the year-built range key is **`year`, NOT `year_built`** (year_built is accepted and ignored - probe by count delta, never trust acceptance). Structure enum is exactly **"Single Family Residential"** ("Single Family"/"SFR" match nothing). Records with no year/structure value are EXCLUDED by these filters.
- **Folder preset listing defaults to 10 rows** (`/filter-preset-folder/{uuid}/filter-preset/`): always pass `?limit=999` or exists-checks lie and re-creates 400 on the global unique-title constraint.
- Create-by-title works: `POST /api/internal/list/` and `/tag/` take `{title}`. **`POST /api/internal/status/` requires `color`** - clone the full status object from the source account.
- SiftMap sold/date filters are the **`extra_*` family**: `extra_last_sale_date_min`, `extra_is_last_sale_interfamily`, plus `in_my_account_mode: "in"` (scan only records already in the account) and `year_built_min/max`. Every guessed sold-date key name was silently ignored.
- `POST /properties/add-properties-by-query/` returns `"Activity created successfully"` and processes **async server-side**; the ty+1 staging worker queue was nearly stalled (68 of 44,398 landed in 40 min; a prior-day 145k vacancy check sat at processed=0). Zero lists after 20 min does NOT mean the add failed - check `/api/internal/activity/` and the queue. Pre-creating the lists by exact title is safe: the add attaches by NAME.
- ty+2's own presets carry **duplicated uuids** in `must_not.any_lists` and refs to deleted lists - dedupe and drop on any clone.
- Sequences API: full CRUD on `/api/internal/sequence/`; folders on `/api/internal/sequence-folder/`; the sold sequence shape is trigger `property.tags.added` + condition `has_all tags_uuid` + action `set-field-value status=sold`.

**Open items:** the P1 record landing (server queue; re-check with `python src/staging_build_39049.py --phase qa`); ty+1 has no AI addons so HOTTEST/STRONG `investor_score` presets read 0 until enabled; the 6 CALLER QUEUES presets point at ty+1's own user until staging callers exist; 4 named SiftMap presets left untouched (Okaloosa SFH, Karan Desai, Tyson Morrison, Nate Hirschberg); out-of-range-year records from the pre-filter pulls can be stripped from lists once landing completes.

## Account Blueprint: clone ty+2's structure into any account (build 1.0.52, 2026-09-10)

`src/clone_account.py` builds a DataSift account in the same structure as ty+2 over the API,
for a community member on their own account or for staff setting up a client. Two steps, one
portable file: `export` reads ty+2 LIVE into a title-keyed, uuid-free blueprint JSON; `apply`
takes that file plus the TARGET's own credential and creates every family in dependency order,
reads each object back, and writes a report. Package `src/account_blueprint/`; the apply side is
stdlib-only and imports nothing from the Deal Room checkout. Ships as the `account-blueprint`
skill with the current blueprint inside (`tools/sync_account_blueprint_skill.py` copies both;
a test pins the copy to the source).

```bash
python src/clone_account.py --phase export                                   # ty+2 -> output/blueprints/ty2_<date>.json
python src/clone_account.py --phase validate --blueprint <bp>
python src/clone_account.py --phase plan  --blueprint <bp> --target you@x.com --jwt <paste>   # dry diff + TODOs
python src/clone_account.py --phase apply --blueprint <bp> --target you@x.com --email you@x.com --password ... --commit
python src/clone_account.py --phase apply --blueprint <bp> --target client@x.com --impersonate --commit   # staff, non-staff client
python src/clone_account.py --phase apply ... --probe-only --commit          # one create + read-back per unverified route
python src/clone_account.py --phase apply ... --move-presets --commit        # re-folder presets a source folder rename left behind
python src/clone_account.py --phase verify --blueprint <bp> --target you@x.com --jwt <paste>   # read-only parity + counts
python tests/test_account_blueprint.py                                       # 35 checks, zero network
```

**What the live export holds (2026-09-10, 250 calls, 149s, every family under the Open API
key):** 20 preset folders / 98 presets (folders 01-06, 09-21 plus `default`, which is empty;
07/08 Tier 2 are gone), 27 sequences in 5 folders, 13 task presets in 3 groups, 37 custom
fields in 3 groups, 7 boards with their columns, 37 SiftMap auto-add presets, 56 lists, 30
statuses (4 custom), and 21 of 236 tags. Exit 0, one `$unresolved` reference (a deleted column
inside the already-inactive "Send to Deep Prospecting" sequence).

**The Api-Key reads EVERYTHING.** Verified against ty+2 for statuses, lists, tags, users,
custom fields and groups, task groups and presets, boards and columns, sequences and folders,
preset folders and presets, and `map.reisift.io/filters/`. The staff-JWT fallback in
`export._family` fired exactly once across two exports: `map.reisift.io/filters/` answered 401
to the Api-Key on the second run and 200 on the first, so keep the fallback. Shapes that differ from the docs:
`/api/internal/account/user/` returns a FLAT ARRAY (the old mirror's `_probe_map` did
`r.get("results")` on it, swallowed the AttributeError, and shipped an EMPTY user index, which
is why every ty+1 caller queue pointed at the wrong human); custom-field rows DO carry
`group {id,label}`; task presets carry `assigned_to_user` as an object; columns are
`{uuid,title,order}`; SiftMap rows carry `is_active:false` for soft-deleted filters.

**A saved preset and a records search speak different shapes.** The saved `must` stores relative
windows (`last_direct_mailed: ["36-months","month"]`, `last_updated_date`) that
`POST /api/internal/property/` refuses with "Use YYYY-MM-DD"; the UI resolves them at query
time. `count_shape()` drops those keys and flattens `ownerPropertiesOwned.show_properties`,
and any count without them is labelled "date window ignored". 26 of 98 presets are affected.

**Blueprint rules, each one a bug the old mirror had or would have had:**
- Every cross-reference is `{"$ref": kind, "title": ...}` (column refs carry `board`, task-preset
  refs carry `group`). The ONLY uuid in the file is `source.account_uuid`, kept so apply can
  refuse to clone an account onto itself. `validate()` regex-scans the dump for uuids, phone
  numbers and emails and REFUSES the file on any hit: ty+2's "Call New Lead" sequence carries a
  real phone, a real email and an integration uuid.
- Export is key-driven THEN sniffed: known keys (`any_lists`, `any_tags`, `any_boards`,
  `assigned_to`, `has_all tags_uuid`, `from_to column`, `task_preset`, `property-assign`) are
  translated by meaning, then every remaining uuid-shaped string becomes a `$ref` or an
  `$unresolved` marker. A field the hint table has never seen cannot smuggle a ty+2 uuid out.
  The `create-task` payload key literally named `uuid` holds a timestamp, so matching is by
  `UUID_RE`, never by key name.
- `send-sms` / `send-email` actions are replaced by a `$manual` marker; apply drops them and
  creates the sequence INACTIVE with a TODO. Absolute `end_of_day` timestamps are dropped
  (the one on ty+2 was six months stale). `remove` actions name lists/tags by TITLE, and 91 of
  the 114 tags in "Sold Property Cleanup V2" are cohort junk, so they are filtered to what the
  blueprint carries.
- Tags are pruned to those referenced by presets, sequences and SiftMap presets plus an anchor
  allowlist; 134 of ty+2's tags are cohort/import junk (`2026-W27`, `pulled_*`, `DataFlik_*`,
  the comma-string tag). A junk-shaped tag in a blueprint fails validation.
- Duplicated uuids in `must_not.any_lists` are deduped; the uuid-titled junk list is DROPPED,
  not remapped to "Auction" as the ty+1 build guessed. Users ship as first name + role only.

**Apply rules:**
- `verify_target` (exit 3, a `SystemExit` subclass no per-item except can swallow): token email
  == `--target`, account != blueprint source (ty+2 has 11 users, so a different email is NOT a
  different account), 30 min left, no `staff` flag unless `--allow-staff-target`, impersonated
  tokens must carry the flag and differ from the staff account, a live sequence read must
  return the claims account, Api-Key tokens refused (no claims). Verified live: the gate
  refused ty+2 as its own target; with `--allow-same-account` a dry run indexed all nine
  families of the live account with zero writes.
- Order: statuses, lists, tags, custom fields, task presets, boards (RESOLVE ONLY, never
  created), presets, sequences, SiftMap. Every listing passes `?limit=999`/`10000`; a 429 on a
  listing RAISES instead of reading as "nothing here" (which is what re-creates lists, tags and
  sequences, none of which have a unique-title constraint). A network error after a POST
  re-lists by title before any retry.
- Presets: exact `filters.must` equality on read-back (`_mk_preset` rule), `filters.account`
  rewritten to the target, `must_not.any_neighborhood` stripped by default (69 presets carry
  15 Knox strings; `--keep-neighborhoods`), a global title index across ALL folders because
  titles are account-unique, and **a preset with ANY dropped reference is not created**: Ready to
  Call minus its Priority 1 gate is every record with a phone, a different population wearing
  the same name. Unresolvable `assigned_to` (the 6 CALLER QUEUES presets) maps via
  `--user-map "Adriana=Jane"` or falls back to the applying user as a logged placeholder + TODO.
- Sequences: a missing TRIGGER reference (board/column) skips the sequence; a missing ACTION
  reference skips it too unless `--stub-inactive`, which creates it inactive minus that action.
  Read-back is sent-subset-of-got on trigger/conditions/actions/is_active.
- SiftMap presets are created with `auto_add_enabled` FORCED OFF unless `--siftmap-auto-add`,
  because auto-add spends the target's record allowance the moment it exists, and the 37 carry
  Knox/Blount addresses.
- Statuses: custom only, full object with `color`; system statuses missing in the target are a
  gap. Casefold matches (`Cold Lead` vs `cold lead`) map instead of creating and rewrite the
  preset strings.
- Unverified create routes (`task-group`, `task-preset`, `sequence-folder`, `custom-fields/group`)
  go through `probe.create`: the FIRST real object is POSTed and read back before the batch
  continues; 404/405 marks the family manual (every payload lands in the report), 400 stops it
  with the body verbatim. No sentinel objects, since the DELETE routes are equally unverified.
  `--probe-only --commit` does one create per route and stops.
- Exit codes: 0 verified (gaps reported), 1 invalid blueprint, 2 any read-back mismatch (the run
  continues so the report is complete), 3 refused. Report `.md` + `.json` per run, state file
  keyed by title with the target account pinned, resume adopts whatever already landed.

**LIVE ON ty+1 (2026-09-10, fresh ty+1 paste, `--allow-staff-target --move-presets
--skip siftmap`).** `plan` -> `--probe-only --commit` -> `--commit` (three passes, each resuming
what the previous one landed) -> `verify`, final exit 0. ty+1 now reads back at parity with the
blueprint on every applied family: 56 lists, 21 tags, 37 custom fields (33 created), 13 task
presets (all created), 7 boards (Deep Prospecting created plus 12 columns), 98 presets (14
created, 12 MOVED out of the August "05/06. TIER 1 - FTM" folders into "05/06. FTM"), 26 of 27
sequences (24 created; the missing one is "Send to Deep Prospecting", inactive at the source
and pointing at a deleted column). SiftMap was skipped on purpose: ty+1 is a Franklin OH
account and 37 Knox feeders there would be clutter. **Every unverified create route answered:**
`POST /custom-fields/group/`, `/task-group/`, `/task-group/{g}/task-preset/`,
`/sequence-folder/`, `/siftline/board/`, `/siftline/board/{b}/column/` all create and read back.

**Four server rules the live run taught, each now in code and in a test:**
- **A task preset takes EXACTLY ONE assignee key.** `assigned_to_user`, `assigned_to_users`,
  `assigned_to_role`: the other two must be ABSENT. An empty list 400s ("This list may not be
  empty"), two non-null keys 400 ("can't be not null together"). The GET shape shows all three,
  which is what misled the first payload.
- **`create-task-by-preset` REQUIRES `end_of_day` on create** even though the source GET carries
  it on only one sequence. It is the UI's 23:59:59.999 of today in the action's timezone, in
  UTC; `translate.end_of_day_iso()` reproduces ty+2's stored value to the millisecond, and
  apply always computes a fresh one rather than copying a stale timestamp.
- **List titles are unique per account ignoring case and surrounding whitespace.** ty+2 holds
  "Arrests " with a trailing space; the create 400'd against ty+1's "Arrests". Export strips
  titles and apply adopts the target's form (`Registry._same`). Tags keep case significant
  because ty+2 legitimately holds both "Foreclosure" and "foreclosure".
- **Board column titles are unique the same way.** "Send Back to Lead Management" collided with
  ty+1's "Send Back To Lead Management"; `Registry.column_uuid()` matches case-insensitively.

**Dry-run honesty needed its own fix.** Containers created in the dry pass (task groups,
sequence folders, custom-field groups, boards, columns, task presets) were not registered, so
the first plan reported 13 task presets and 20 sequences as gaps the real run would create. A
dry create now registers a `DRY-RUN-*` uuid so the plan is the plan.

**What the verify count probe says about ty+1, and why it is right:** 12 presets match records,
86 match zero, and 56 of those 86 are "gated on empty tag Priority 1 / Priority 2 / FTM".
ty+1 never ran `priority_tags.py` and its SiftMap feeders tag nothing, so the whole call/mail
system sits on tags no record carries. The structure is cloned; the tagging that feeds it is a
separate job, which is exactly what the probe was built to say out loud.

## Dispo Buyer Engine - Pending Flips (build 1.0.46, 2026-08-20)

`src/dispo_flip_buyers.py` turns SiftMap's investor-transaction data into a live dispo buyer machine on ty+2: properties whose last sale is an ACTIVE investor purchase are owned right now by a buyer, so pulling them into the CRM makes the sequential call/text flows dial people who provably buy in this market. Phases `infra/pull/trace/flippers`, DRY by default + `--commit`, resumable state `output/dispo_trace_state.json`.

```bash
python src/dispo_flip_buyers.py --phase infra --commit     # list + tags + presets (idempotent)
python src/dispo_flip_buyers.py --phase pull --commit      # bulk add pending flips
python src/dispo_flip_buyers.py --phase trace --limit 25 --commit   # principal skip trace
python src/dispo_flip_buyers.py --phase flippers --limit 300        # exited-flipper CSV (free)
```

**THE SEMANTIC TRAP: the filter key labels the LAST SALE, not the current owner.** The SiftMap key is `extra_last_sale_investor_transaction_type` (takes a LIST - a comma string 400s; options pending/wholesale/wholetail/flip/rental, dug out of the live SiftMapPage bundle, webpack module 47865 `FINANCIAL_DETAILS`). Verified on live Knox samples: **"pending" = investor bought, exit pending, current owner IS the investor** (Volhomes LLC, Weaver Doors LLC) - this is the bucket that becomes CRM records. **"flip" = the flip EXIT was the last sale, current owner is the RETAIL homebuyer** (Christine Korf bought from GDP Properties LLC) - texting those records reaches ordinary homeowners. The flipper there is the last-sale SELLER, so the flip bucket feeds `--phase flippers` (ranked exited-flipper CSV, recency-capped `--months 24`) and never a record pull. Every candidate key guess before the bundle dig was SILENTLY ignored (count identical to baseline) - probe by count delta, never trust acceptance.

**What is live in ty+2 (2026-08-20):** list "Dispo - Flip Buyers" (2,082 records landed: Knox 1,654 + Blount 430 pending, 335 new to account, rest were existing acquisition leads that got list-attached); SiftMap auto-add presets "Dispo - Pending Flips - Knox/Blount" (ids 9317/9318, auto_add ON, replace_owners OFF) so new pending flips keep flowing; CRM folder "21. Dispo Sequential Marketing" with 7 presets mirroring the P1 system (see below); tags "Dispo Buyer" + "Dispo Traced" only.

**PRESETS MIRROR THE PRIORITY 1 SYSTEM - COUNTER-DRIVEN, NO FLOW TAGS (Ty).** The first build used a tag-gated pendulum (`dispo_sms_sent` -> `dispo_called_dayN`); Ty rejected it: no underscore tags, mirror P1 exactly. P1's real grammar (read from the live "Hottest - *" presets): progression rides the DIALER'S OWN COUNTER - `predictivecall_attempts [0,0]` is Ready to Call, `[1,1]` is Call Attempt 1 - plus `skiptraced`/`phone` flags; the only tags are plain-name anchors ("Priority 1", "FTM") and must_not ("recently sold", "Mail Only"). The dispo mirror: `Dispo - 00 Needs Skipped / 01 Skipped No Numbers / 02 Ready to Text / 03 Ready to Call / 04-06 Call Attempt 1-3`, anchored on the VIP list, text and call as PARALLEL lanes (like P1's CALL and MAIL folders), text lane on `sms_attempts [0,0]` (a live counter: 415 account records carry sends), must_not "recently sold" tag + sold/not_interested status. Live counts at build: 01 = 24 (skiptraced, no numbers -> entity-trace candidates), 02 = 208, 03 = 208. A preset that gates calling behind a texted-tag shows 0 forever and reads as broken - that was the "Ready to Call is empty" bug. Tag-removal contract: `POST /api/internal/property/{uuid}/remove-tags/` takes TITLES (`{"tags": ["name"]}`); uuids return 200 with `removed_tags: []` (silent no-op). `DELETE /api/internal/tag/{uuid}/` 400s (empty body) while the tag INDEX still shows attached records - the index lags the detail truth by ~30s; wait and retry.

**The trace phase writes the BUYER's contact onto each record without touching owners.** Most pending records were already in the account as old acquisition leads, so their CRM owner is the PREVIOUS seller (PR/heir data included) - the pull deliberately keeps `replace_owners: False` and trace resolves the real buyer per record instead: SiftMap detail -> current deed owner -> if entity, reverse the mailing address through SiftMap owner_info (the Harper move, FREE - live hit: Bella Vista Customs LLC -> Paul S Blake) -> Enformion BusinessV2 officers on a miss -> person search phones anchored at the principal's mailing city -> `POST /api/internal/owner/{uuid}/upsert-phones/` (phones tagged `dispo`, merge semantics preserve existing numbers) + provenance note + `dispo_traced` tag via address-upsert (tags accumulate, owner key omitted = owner untouched). Verified live read-back on 1713 Rambling Rd: Pittman Properties Knoxville -> BusinessV2 -> Bradley C Sagraves -> 6 phones on the record. Person-owned records are skipped by default (`--all-owners` overrides) because DataSift's native unlimited skip trace covers humans; the entity principal is the part it cannot do.

**Contracts learned here:** map `GET /filters/` pages at 10 rows and IGNORES `?limit=` - follow `next` or the exists-check lies and re-creates (live duplicate id 9319, deleted); `DELETE /filters/{id}/` works (204). SiftMap search rows carry the full address as ONE string (`address`); the detail record has NO street field at all - join on the row. `owner_info` mailing is the single string `owner_mail_address`. The records search is POST `/api/internal/property/` with `x-http-method-override: GET` - a bare POST would try to CREATE a property. `/properties/search/` response rows live under `data`. Record allowance check: `POST /api/internal/upload/usage/`.

**VIP layer (`--phase vip`, Ty 2026-08-20): the campaign runs ONLY on never-contacted buyers.** Ty's read was correct and measured: **89% of the pending-flip owners were already in the marketing ecosystem** - of 2,082, only **234 qualified as VIP** (excl. reasons overlap: 1,618 carry a lead status, 1,294 owner-name-match a contacted record elsewhere in the account - the tired-landlord-owns-a-new-flip case, 406 sit on marketing lists, 14 have dial/SMS attempts). The gate per record detail: zero attempts on ALL four channels (`predictivecall_attempts`/`sms_attempts`/`rvm_attempts`/`directmail_attempts` all live on the detail), no status EVER (even sold), no outreach tags, no list beyond `CLASSIFICATION_LISTS` (DataSift auto-attaches classification lists at ingest - a brand-new record arrived already on "Absentee Owners", so bare list-membership is NOT outreach evidence), and the owner-name cross-check against 26,134 contacted-owner names (all marketing-list members + every record with a status or mail attempts). Output list **"Dispo - VIP Buyers" (234, membership verified exactly; the `count` field lags - trust the page sweep)**; the 5 sequential presets were re-pointed at it (read-back verified) and the folder renamed **"21. Dispo Sequential Marketing"** so it sorts last, after 16. Acquisitions / 17. Transactions. "Dispo - Flip Buyers" (2,082) stays as the raw intelligence layer. Re-run `--phase vip` after auto-add feeds new records - verdicts and the contacted-owner set checkpoint to `output/dispo_vip_state.json` (delete `contacted_owners` there to refresh the name set). Records-search gotchas hit here: empty `must` 400s ("Filter can't be empty" - query the worked populations directly), and pagination hard-refuses offset+limit > 10,000 ("Can't fetch more than 10000 items!" - cap and log the truncation).

## Dispo Buyer Registry + Deal-Blast SMS (build 1.0.49, 2026-08-28)

The dispo side gets what acquisitions already had: a deduped list of PEOPLE with scored phones, and an automated program that texts them. `src/dispo_buyers.py` builds the registry (phases `sweep / hydrate / aggregate / unmask / principals / skipinput / score / qa`, DRY by default, resumable state in `output/dispo_buyers/`). `src/sms_agent/dispo_campaign.py` stages the blast, modeled on `heir_campaign.py`: it reuses `seed.build()` for every guard, swaps in deal wording, and re-validates under a new buyer profile.

**The message shape is Ty's (2026-08-28): the ROAD NAME and the AREA, never the exact address, plus the PRICE.** Interest converts to a phone call with a human; the agent never negotiates and never sends the address. That one sentence drove the whole design, and the deal sheet enforces it structurally: `load_deal()` REFUSES a `road` starting with a house number or a zip anywhere, so the address cannot leak because it never enters the process.

**Filter contract, all verified live by count delta before any code was written.** `search` in the `addresses[]` block must be the bare county name: "Knox" returns 153,675, "Knox County, TN" returns **0**, which is indistinguishable from an empty segment. **An unknown filter key is SILENTLY IGNORED** (a deliberately bogus key returned a byte-identical count), so acceptance proves nothing. `extra_collapse_by_owner` is real and is the lever that makes the sweep cheap (Knox pending 1,633 -> 1,140 rows). Search rows carry **no owner name**, so hydration is unavoidable; they DO carry `saved_uuid`, the CRM record id. **`sale_history` is ordered NEWEST FIRST** (18 of 18 multi-sale properties strictly descending) and that ordering is load-bearing, because the flip branch reads `sale_history[0].seller_name`.

**The semantic trap, restated because it is the one that ruins the list.** `pending`/`wholesale`/`wholetail`/`rental` mean the investor still holds, so the CURRENT OWNER is the buyer. `flip` means the exit already happened, so the current owner is a RETAIL HOMEBUYER and the person we want is the last-sale SELLER. Hold types are swept collapsed; exit types must NOT collapse, because each sale is needed to read its seller.

**Dedupe is mailing-address clustering WITH a suite guard, and both halves are measured.** Clustering catches what name-matching misses (`DEVELOPERS TEAM 1 LLC` vs `DEVELOPERS TEAM I LLC`, digit vs letter; `GDP PROPERTIES LLC` vs `GDP PROPERTIES LLC PRO SOURCE HOME BUYERS`). Unguarded it over-merges: `9111 Cross Park Dr Ste D200` hosts NS Homes LLC and R D Properties Group LLC, unrelated companies sharing an agent. So an address carrying `STE|SUITE|UNIT|APT|BLDG|FL|PMB|RM` requires a fuzzy name match too, and every merge and every refusal is written to `merge_report.json` with its reason. Normalizers are IMPORTED from `enterprise_prospects` (`norm_name`, `strip_unit`, `ORG_RX`, `classify_one`) rather than rewritten; three incompatible ones already existed.

**Cost order: the free step runs first.** `unmask` reverses each LLC's mailing address through SiftMap (the Harper move) at $0. Only what that misses is worth Enformion BusinessV2 at $0.10 (`principals`, gated on `--commit`). `skipinput` then projects the registry into a SmartSkip upload, whose required columns (First Name, Last Name, Mailing Address) are the registry's natural key. **SmartSkip is free up to `pay`**, so the quote is read before spending.

**TWO SILENT TRAPS FOUND IN THE SCORE PHASE, both would have wasted money or corrupted records.**
- **The do-not-call flag lives ONLY on the search row.** A number returned as `doNotCall: true` by `/property/` search comes back from `/property/{uuid}/` with the field **absent**, not false. A DNC filter written against the full record can never fire, so it would pay Trestle to score numbers the seeder then refuses to text. The DNC set is built from the search rows; coverage is partial by construction, since the search returns one representative phone per record.
- **`crm.get_record` swallows a 429**, logs a warning and returns nothing, which silently drops that record's entire phone list while the run still reports success. `_get_record()` retries with backoff, and a gate fails the phase if too many stay unreadable. The fix recovered 23 phones on a 165-record cohort.
- Also caught by its own read-back test: adding a tier with a set union left a re-scored phone carrying **two** tier tags at once, matching two lanes. Other tiers are stripped before the new one is added.

**THE ENTERPRISE TAXONOMY EXCLUDES THE BEST DISPO BUYERS WE HAVE, so `local_tier()` wraps it.** `classify_one` was calibrated for a nationwide enterprise list where volume means 6-month purchases across the country and "construction" means D R Horton. On a county sweep it is wrong twice, both measured on the real registry: (1) below its volume floor of 10 any generic keyword is an outright EXCLUDE, and nearly every local investor is below that floor, so CREEKSTONE CONSTRUCTION LLC (9 buys), MCCARLEY CONSTRUCTION LLC (6) and HEMBREE BUILDERS LLC were all dropped as "homebuilders" when a local construction LLC buying 3 to 9 houses a year is a **self-performer**, the exact buyer this team's own dispo doctrine says takes a heavy-rehab deal when GC-model flippers cannot; (2) it matches keywords as SUBSTRINGS, so "BANK" inside "WILLBANKS" excluded a real buyer with 4 purchases. A generic match becomes REVIEW (kept, flagged) and any keyword failing a word-boundary re-check is a false positive. Exclusions fell from 177 to **25**, recovering 152 buyers; the 25 that remain are right (D R Horton, Clayton, Habitat for Humanity, City of Knoxville, Town of Farragut).

**Live results (ty+2, 2026-08-28), full run.** Sweep **6,508 unique properties** (Knox pending 1,140 / wholesale 33 / wholetail 159 / rental 1,930 / flip 2,013; Blount 352 / 4 / 41 / 512 / 324), hydrated 6,501 with an owner and 2 errors at ~2 req/s. Aggregate: **4,286 unique buyers** from 6,501 observations, 2,985 entities and 1,301 people, 3,513 with a mailing address, 135 buying in both counties, 277 merged by mailing address and 61 refused by the suite guard. Unmask resolved **1,173 principals for $0** (a 40% hit rate on entities, about $117 of Enformion calls avoided), leaving 1,250 entities for the paid pass. `skipinput` projects **1,916 people** ready for SmartSkip (1,052 owners plus 864 resolved principals). The output validates against known ground truth: it independently rediscovered **Jonathan Harper -> TN Super Props 1 LLC**, the principal the original 158 Old State buyer sweep found by hand.

Hydration hung once on compounding 429 backoff and had to be restarted; it is resumable and the checkpoint interval was cut to 100 so a stall costs less. Do not raise worker count to fix slowness, the detail cap is aggregate.

**Contact resolution, and the four bugs the spot-checks caught.** The paid Enformion pass runs behind `--min-buys` (default 2), because of the 1,257 unresolved entities that still carry a mailing address only 264 bought more than once: $26.40 instead of $125.70 for the part of the list that matters. It resolved **193 of 264**. Then the read-back found four things that would each have poisoned the output:
- **THE REGISTERED AGENT IS USUALLY THE COMPANY'S LAWYER.** 135 of 193 officers came back titled AGENT or REGISTERED AGENT, and texting a firm's attorney a deal blast is precisely the litigation bait this program avoids. But an agent title is not automatically wrong, since plenty of small operators are their own agent. `principal_confidence()` trusts an ownership title outright, trusts an agent title only when a name token also appears in the COMPANY name ("Turner Homes LLC -> Michael L Turner", "Smithbilt LLC -> Smith Kenneth" are obviously the owner; "New Season Properties LLC -> Dryer and Associates" is obviously not), and holds the other 122 back from the text list.
- **Local law firms wear person-shaped names.** The stock `AGENT_FRONTS` list only knows the national commercial agents, so `DRYER AND ASSOCIATES P C`, `CHAMBLISS BAHNER & STOPHEL PC` and `BENNETT LAW OFFICE PC` all arrived as "principals". `FIRM_RX` catches them. A first version matching a bare `&` was far too blunt: it threw away 32 real married couples ("Oneal Brian A & Ethel L") to catch 5 firms, so the rule now needs an explicit professional marker.
- **County records write LAST FIRST.** `clean_owner_name` read "KNOX JAMES" as first=Knox last=James. When the person came from an entity there is a free oracle: whichever of their tokens also appears in the company name is the surname. 45 rows corrected. Two portmanteau cases (Smithbilt) stay wrong and are left alone, because the prefix rule that would fix them also breaks "Aprilflipstn Llc -> April Marsh", where April really is her first name.
- **A legal-status token is not a surname.** "Morales Family Trust" resolved to first=Morales last=Tr. 85 such rows dropped.

**SmartSkip wants the STREET, not the whole address line.** SiftMap returns the mailing address as one string, and the first submission mapped that entire string to `mailingAddress` with no city, state or zip, which would have paid full price for a degraded match. `split_mail()` splits it and the re-submission mapped all six fields. Always check the `mapped` block the submit call echoes back.

**Skip trace results (2026-08-28).** Ty set the trace floor at 2+ purchases as well, so 294 people went instead of 1,892: **$44.10 ceiling, billed on 206 actual hits.** 203 returned results (69%), 882 phones and 2,560 relatives, and the join back to `buyer_key` matched **293 of 293** through the input CSV as the bridge. Trestle scored 853 numbers for ~$13 with zero errors: 365 Dial First, 53 Dial Second, and **181 of 204 traced buyers (89%) carry at least one Dial First or Second number**. 6 records carry SmartSkip's deceased flag, which is unreliable and is stored as something for a human to verify, never acted on.

**Scoring, and the reason the campaign was returning nothing.** On the existing `Dispo - 02 Ready to Text` cohort: 227 numbers scored for **$3.40**, 221 tier tags written, Dial First 151 / Second 14 / Third 19 / Fourth 25 / Drop 18. Before that, **exactly 1 of 165 records carried a dial tier**, because `dispo_flip_buyers --phase trace` writes phones tagged `dispo` and never scores them while `seed.from_preset` gates on the literal strings "Dial First"/"Dial Second". An unscored cohort is an empty cohort and looks exactly like a preset that matched nobody. After scoring, a dry blast staged **44 ready messages** from 63 mobile rows.

**67% OF THAT COHORT IS FLAGGED DO-NOT-CALL** (110 of 165, same in both lanes). The flag is DataSift's own registry scrub (`source: REISIFT`) on skip-traced numbers, not a user action. It is treated as a hard block, which is conservative and shrinks the reachable universe a lot. Whether B2B deal distribution to an investor is exempt is Ty's call, not a code default.

**The SMS side is a separate program, not a flag.** `respond.validate(program=)` gains a buyer profile where three rules invert: money is allowed **but only a figure on the approved deal sheet** (`allowed_prices`, so an invented price is still blocked and "92k" normalizes to 92000), distress vocabulary is permitted (it is ordinary deal description when selling TO an investor), and the zip check runs on the text with approved prices removed so a legitimate $92,000 does not read as a 5-digit zip. `knowledge.playbook(program)` reads a SUBFOLDER (`knowledge/dispo/playbook.md`) and REFUSES an empty prompt, because a model handed no identity invents one. `touches.render_deal()` fills `{road} {area} {price}`, deliberately a different function from `render()` so a caller cannot pass a full street address where a road name belongs. Selftest is **167 checks**, up from 143; the new ones assert that the approved price passes, an invented one is blocked, and the seller profile still blocks every price.

```bash
python src/dispo_buyers.py --phase sweep
python src/dispo_buyers.py --phase hydrate --workers 4      # ~2.9 req/s, resumable
python src/dispo_buyers.py --phase aggregate
python src/dispo_buyers.py --phase unmask                   # FREE principal resolution
python src/dispo_buyers.py --phase score --commit           # Trestle + dial tiers
python src/sms_agent/dispo_campaign.py --deal deals/<id>.json          # dry
python src/sms_agent/dispo_campaign.py --deal deals/<id>.json --queue  # stage HELD
```

**Buyer profiles (`--phase profiles`, 2026-08-28).** Per-buyer answer to "what does this person actually buy", for the **698 buyers with 2 or more purchases** (the other 3,588 bought once, where a buy box is a guess wearing a range). Output `buyer_profiles.json` plus a 5-sheet workbook (Overview / Buyer Profiles / Call List / By Type / Sources and Caveats). Types: 253 active holders, 219 exited flippers, 111 landlords, 34 self-performers, 20 wholesalers, 10 institutional, 10 not-a-target, and **181 reachable right now**. The one-line narrative per buyer is GENERATED, not modelled: 698 rows of arithmetic is a poor use of a model, and a model asked to summarise a buyer will eventually invent a detail a caller then repeats to that buyer on the phone.

**THE SWEEP HAS NO DATE BOUND, and the profiles are what exposed it.** `extra_last_sale_investor_transaction_type` selects properties whose LAST SALE was an investor transaction, with no time filter, so the observed purchases run **2019 to 2026**, not the 12 months the first narrative template claimed. Measured: only **41% of these buyers bought within the last year** and the **median last purchase is 456 days old**. Every profile now states its own first-to-last year span and carries `active_365d`, `days_since_last` and a `buys_per_year` computed over that buyer's real span. Half this list is dormant, and a deal blast that ignores recency is texting people who stopped buying three years ago.

Three more data traps fixed here, all found by reading the output rather than the code. **A house does not sell for $3,000:** 13 buyers had price bands anchored on $1,000 to $4,594 quitclaims, so `NOMINAL_SALE_FLOOR` (under $10K, or under 20% of the property's value) drops 89 nominal transfers from the bands while keeping them in the purchase count. **Bands are p10 to p90, never min to max**, and a buyer with fewer than 3 priced sales gets a single figure marked thin rather than a fake range. **`_is_human` now requires two tokens and rejects placeholders:** SiftMap returned the literal string `UNKNOWN` as one LLC's mailing-address owner and it passed every entity and firm check, and 301 more "principals" were bare surnames like "Martin" that would have greeted someone by their last name. 305 cleared in total. Also `phase_sweep` originally persisted 8 of ~35 fields and discarded exactly the buy-box dimensions; it now keeps beds, baths, sqft, lot, equity and the investor scores (92 to 100% populated). `yearBuilt` is NOT returned by this endpoint at all, so there is no property-age dimension, and `propertyUse` is constant because the sweep filters single-family.

**RECENCY IS NOW THE GATE (2026-08-28), because the sweep never had a date bound.** `phase_recent` re-runs the same sweep with `extra_last_sale_date_min` (verified by count delta: Knox 6,912 unbounded drops to 1,151 at 12 months while a bogus key returns the unfiltered 6,912) and becomes the qualification layer, while the unbounded sweep stays the history layer. Recency decides WHO is on the list; full history decides WHAT they buy. Cheap by construction: 1,129 properties in the 12-month window and 1,101 were already hydrated, so 28 detail calls, not another 75-minute run. It also surfaced **36 currently-active buyers who were not in the registry at all**, which no amount of re-reading cached data would have found. Cohort is now **active in the last 12 months AND 2+ lifetime purchases = 276 buyers** (154 hot within 182 days, 84 reachable), down from 698. 424 were dropped as no longer buying. Price bands prefer the last 24 months and widen to full history only when that leaves under 3 priced sales, recording `price_basis` on the row (169 recent, 101 widened, 6 with no priced sale) rather than hiding the widen.

**The blast copy, and the five bugs the first live render surfaced (2026-08-31).** Copy is Ty's own text voice: no "Ty here" opener, a bare `-Ty` sign-off, "I saw you were a potential buyer" rather than "I buy and sell a few houses", and the video offered ("if you're interested I can send over the walkthrough video") rather than demanded. Entities get Ty's transparency parenthetical, "Hi Smithbilt team (sorry, couldn't find the signing member)". **The location named is each buyer's OWN city from their deed history**, never the subject's, because we do not actually know the deal is in East Knoxville and claiming it is a lie a buyer can catch. Five bugs, none of which a spot check would have found:
- **"Real Estate" was read as a trust.** `ESTATE` sat in `_TRUST_TOKENS`, so "Affordable Houses and Real Estate" silently lost both its "team" and its transparency note. ESTATE now counts only when it ENDS the name and is not preceded by REAL, which still catches the "Willis Ailene B Life Est" case it was added for.
- **An unknown buyer rendered "Hi , I saw...".** `buyer_greeting("", "")` returned `" team"` and every variant opens `Hi {who},`. It now returns nothing and `render_deal` collapses the greeting to a plain "Hi,".
- **A mailing street carrying a zip held candidates for copy we throw away.** `seed.build` renders SELLER copy first and validates it under the seller profile, which blocks any 5-digit run; the buyer copy that actually ships is rendered afterwards. Two real buyers were held for a zip in a message that never existed.
- **429s and 502s were read as missing data.** The live client is the shared Deal Room `crm_api.CRMClient`, not `crm_standalone`, and it raises on both. 15 buyers were held as "could not read dial tier from the CRM", which is indistinguishable from an untagged record. Retry now lives at the SiftStack boundary (`crm._transient_wait`), honours the server's own "available in N seconds" hint, and covers whichever client is underneath since we do not own the shared one. A 404 or 400 is still a real answer and is not retried.
- **The selftest was calling a signature that no longer existed** and aborted the suite with a TypeError instead of failing a check. `render_deal`'s parameter list and `BUYER_POOLS`' shape are now asserted directly.

**THE PRICE BAND IS ASYMMETRIC, because the two directions are different constraints.** Above a buyer's band is AFFORDABILITY: a buyer whose ceiling is $120K cannot close $600K. Below it is only INTEREST: a buyer whose cheapest purchase was $140K can obviously afford a $75K house, they may just not want one that small. A symmetric 0.35 tolerance kept **68 of 199** at a $75,000 ask and dropped buyers purely for being too big, which is the wrong reason to skip anyone. The floor is now divided by `--band-floor-mult` (4x) while the ceiling keeps the tolerance, taking the cohort to **159**. Measured on this cohort at $75K: only 32 buyers have a band that covers the ask outright and **162 have never bought that cheap**, so this deal sits below the market these investors normally play in and the floor rule is doing real work.

**The copy audit runs over EVERY message, not a sample.** Variants are chosen by a hash of the record, so the four messages a sample prints are not the four that ship; three variants once shipped unsigned and only two surfaced in a sample. `dispo_campaign.audit()` asserts on all of them: signs off `-Ty`, never contains the contract price in any spelling ($65,000 / 65,000 / 65k), no em or en dash, no link, no zip, at most one question, under 320 characters, and **names a city that buyer has actually closed in**. A failing audit refuses to stage (exit 3) rather than printing a warning above a staged batch.

**"No institutional buyers" cannot be a keyword rule.** Scanning the 193-buyer cohort for HOMES / BUILDERS / CONSTRUCTION / DEVELOPMENT flags 24 names, and reading their data shows 23 are small local operators: portfolios of 1 to 11 doors on 2 to 18 purchases. A self-performing local builder is the single BEST buyer for a full gut at $75K, so the keyword sweep would delete the target audience in order to catch one name. Exactly the same failure as the earlier `BANK` matching inside `WILLBANKS`. `NAMED_EXCLUSIONS` is instead a list of firms verifiable as production builders, iBuyers or SFR funds (Ball Homes, Clayton, D.R. Horton, Lennar, Opendoor, Offerpad, HomeVestors, Progress, Tricon, Amherst, FirstKey, Truehold and the alias forms from the enterprise-prospects map), each drop logged with the name it matched. On this cohort it removes exactly one buyer, Ball Homes, and keeps all 21 local builders.

**HOW A BUYER IS ADDRESSED went wrong four separate ways, and the copy audit found all of them because it reads every message.** Each came from one real row: a BARE INITIAL is not a first name ("E J E Bourgeois" texted "Hi E,"); `clean_first` is a PERSON rule and on "J A Murphy Group Llc" it reads the surname slot as "Llc" and returns "Murphy", greeting a company as a man; COUNTY RECORDS WRITE LAST FIRST, so "Haddad Amer Michael" is Amer Michael Haddad and token zero is the surname; and a person we cannot name must get NO addressee rather than falling through to the entity branch, which produced "Hi Haddad Amer Michael team," and "Hi William David Faulkner Sr team,". The entity path has an oracle for the last-first problem (the company name) and a bare person name has none, so a person name of 3 or more tokens is treated as ambiguous and gets a plain "Hi,". That costs a correct "William" on one row to avoid a wrong "Haddad" on another, which is the right trade in a cold text: no name reads fine, the wrong name reads like a list. The registry's own `is_entity` also missed "Maker Building Co", so `_entity` is the OR of that flag and `touches.is_entity`, and it now decides whether a buyer can be called a team at all. Final split on 192: 188 entities, 2 first names, 2 with no addressee.

**THE SENDER IS FORCED, not defaulted.** `seed._resolve_sender` reads the record's CRM assignee FIRST and treats `SMS_AGENT_SENDER_NAME` as a mere fallback, so the single record in 156 that carried an assignee signed as the acquisitions prospector. On a dispo blast that is wrong twice: it is not Ty's deal voice, and a callback reaches someone who knows nothing about the property. `rows_from_registry(sender=)` pins `assigned` on every row, which uses the existing mechanism instead of special-casing seed.py, and `audit()` checks the sign-off against the chosen sender rather than a hardcoded "-Ty".

**THE DRY RUN WAS WRITING, AND NOTHING STOPPED A SECOND COPY.** Staging the batch twice left **312 held rows for 156 buyers**, and released that would have texted every one of them twice, which is the worst thing a cold number can do. Two independent causes, both silent: `SMS_AGENT_DRY_RUN` never reached `seed.queue` at all (it gates sends and CRM writes, so a dry run reported itself as a dry run while writing the whole batch to the local outbox), and `store.queue_message` is a plain INSERT while the duplicate check in `build()` only sees the CURRENT batch, so it cannot know about one staged an hour earlier. `queue()` now returns early under DRY_RUN and skips any phone that already has a `held` or `queued` row, returning a `duplicates` count so a caller cannot report more than it staged. Both are regression-tested. The selftest itself runs under DRY_RUN, so its staging tests opt out explicitly on their throwaway DB, which is the honest fix rather than weakening the guard.

**Copy says "we have a property on {road}" and names the redaction out loud** (Ty, 2026-08-31). "I've got one on Old State Rd" reads as though that IS the address, so a buyer either believes it or reads us as cagey. Every touch-1 and touch-2 variant now carries an explicit cue ("Holding the exact address for now", "Keeping the full address off text", "Not posting the exact address here"), which tells a real investor there is a real house and that the address comes with the conversation. `audit()` enforces the cue on every rendered message; touch 3 is the breakup and pivots to what else they want, so it carries the road but not the cue.

**Slack routing is per program.** `SMS_AGENT_DISPO_SLACK_WEBHOOK` carries buyer traffic and falls back to the seller webhook with a warning rather than going silent. A single webhook would have put "a price just went out to 156 buyers" in the seller text-leads channel. `escalate._post(program=)` does the routing and the selftest stub records the program, so posting dispo traffic to the seller channel is now a visible regression.

**THE SENDING NUMBERS WERE NOT REAL, AND THE REFRESH THAT WOULD HAVE CAUGHT IT WAS EXCLUDING THEM.** Every dry run and staging pass in this session used five numbers carried forward in a shell variable that **do not exist in the smrtPhone account**; a live pull of the number grid shows 25 numbers and none of them are among the five. The sends would simply have failed. The check that should have caught this had been disabled by accident: `numbers_sync.EXCLUDE_PATTERNS` carried a `dispo` rule from when the only "Dispo" line was Ty's personal test number, so once real dispo numbers were bought the refresh silently dropped the entire pool and reported a healthy "19 numbers", which looks exactly like not having bought them. Dispo is now a pool keyed on the NUMBER'S NAME and checked before the exclusions, because all five sit on a routing flow named "Ty Test" and the generic test rule would drop them. Live refresh: Adriana 19 + Dispo 5. **The live pool lives in `config/sms_numbers.json`, which is gitignored; this file is public, so the DIDs are deliberately not written here.** Re-derive them any time with `cli.py numbers --refresh`, which reads smrtPhone directly and is the only source that cannot go stale.

**THE POOL FELL BACK TO THE SELLER NUMBERS, which is the expensive version of the same class of bug.** `sender_pool.pool()` returns EVERY number in the account when the owner has no pool of their own, and the dispo sender is "Ty", who has none. A staged batch duly spread 156 messages across all 24 numbers including Adriana's 19 acquisitions lines. Three things break at once: the 10DLC per-number cap is counted per database so the seller program's budget is spent invisibly, one number carries two programs, and a buyer who calls back rings the acquisitions flow. `set_forced_pool()` pins a program to one pool and a pinned pool that is missing returns NOTHING rather than falling back, because no numbers is a loud failure and the seller pool is a silent one. Stickiness is also pinned: 89% of these buyers were already in the seller marketing ecosystem, so their sticky number is often Adriana's, and a dispo text signed `-Ty` arriving from the acquisitions number is worse than a number change.

**The dispo numbers ring the "Ty Test" flow BY DESIGN** (Ty, 2026-08-31). It looked like a misconfiguration and was raised as blocking; it is not. Dispo callbacks are meant to reach Ty exclusively, while the prospecting side stays under Adriana. The number pool is grouped by flow for everyone else because the flow is what a callback rings, so the dispo lane is keyed on the number's NAME instead.

**FLY SECRETS OVERRIDE `fly.toml` `[env]`, and reading the file told the opposite of the truth.** `fly.toml` says `SMS_AGENT_DRY_RUN = "1"` and `SMS_AGENT_PHASE = "1"`, and both are also set as SECRETS with the opposite values, so the live box runs `phase=2, dry_run=false` and has been sending for real (1,619 sent, 92 failed, 73 cancelled). `fly config env` shows only the `[env]` block, so it confirms the wrong answer. **Ask the running system: `curl https://siftstack.fly.dev/health` reports the effective phase and dry-run, and `fly ssh console -C "printenv"` shows what the process actually has.** On that box a release SENDS; there is no dry-run gate standing between a staged batch and 156 real texts.

**`SMRTPHONE_NUMBERS` (a secret) also outranks `/data/sms_numbers.json`**, so uploading the file with the new Dispo pool changed nothing and `sender_pool` correctly refused to fall back, reporting "pinned pool 'Dispo' does not exist". The supported path is `cli.py numbers --push | fly secrets import`. Live pools are now Dispo 5 and Adriana 19.

**Caps: dispo runs at 60 per number, acquisitions stays at 25** (Ty: these go to buyers, not sellers, and the whole blast has to land in one day). That is 300/day of dispo capacity against a 156-message blast. `SMS_AGENT_POOL_CAPS` carries it per pool so the two programs never share a carrier-risk setting.

**THE REPLY PATH COULD NOT TELL A BUYER THREAD FROM A SELLER THREAD, so every piece of buyer machinery was unreachable.** `respond.validate(program=)`, the dispo playbook subfolder and `_deal_facts_block` all existed and were tested; NOTHING in the live path passed `program`, and `engine.py` and `worker.py` contained not one reference to it. A buyer answering "how much?" would have been handled by the SELLER playbook ("never name a dollar amount"), validated under the SELLER profile which blocks every dollar figure so the approved asking price could never be quoted, and a hot BUYER lead would have paged the seller Slack channel rather than the dispo one. The signal is **the number the reply arrived ON**: the pools are disjoint by construction, so `sender_pool.program_for(to_number)` decides it with no schema change and nothing to keep in sync, and an unknown number falls back to seller, never buyer. It is threaded to `respond.draft`, the playbook, and `escalate.hot_lead`, which the WORKER posts after a debounce, so the worker re-derives it from the conversation's own `from_number`.

**The responder also had no deal.** `seed.queue` records owner facts only, so the dispo agent's facts block carried no price, road or specs and the price whitelist had nothing to authorize. `dispo_campaign` now writes the deal onto each thread's phone-map context after queueing.

**A KILLED OR DROPPED RUN LEAVES A PARTIAL BATCH.** Stopping the broken band-less run left **34 rows already queued**, precisely the out-of-band buyers it should never have staged, and the Fly outbox read 190 held instead of 156. Separately, `fly ssh console` dropped a 20-minute staging run mid-flight ("remote command exited without exit status"). Stage detached on the box (`nohup ... > /data/stage.log`) and poll the log, and ALWAYS read the held count back before trusting a batch.

**`SMS_AGENT_DRY_RUN` and `SMS_AGENT_PHASE` are APP-WIDE, not per program.** Flipping either to take dispo live also takes the seller agent out of dry run and up a phase in the same step, which is almost certainly not intended and is an argument for a separate Fly app for dispo.

**PRODUCTION IS THE FLY BOX, NOT THIS WORKSTATION, and the blast was staged in the wrong database.** `siftstack` on Fly holds `/data/sms_agent.db` with 1,784 outbox rows, 775 conversations and 3,667 phone maps; the local `output/sms_agent/sms_agent.db` has 609 / 763 / 3,332. Fly is where smrtPhone posts inbound texts. Releasing a locally staged batch would therefore send the texts and then lose every reply: the Fly receiver has no phone map for those buyers, so answers arrive as unknown numbers and never join a thread. Money spent, interest dropped, silently. The campaign inputs (`registry.json`, `buyer_profiles.json`, `phones.json`, `phone_scores.json`, about 5MB) have to live on the volume and the staging has to happen there, so one system owns both sending and replies. Two further gates are deliberate and are Ty's to flip, not code defaults: Fly runs `SMS_AGENT_DRY_RUN=1` (fly.toml says "flip to 0 only after a watched live send") and `SMS_AGENT_PHASE=1`, which classifies replies but never escalates, while the buyer handoff needs phase 2 or higher.

**The launch notice said "is sending" when nothing had been sent.** It fires at STAGE time, so a channel of humans read that 156 texts had gone out. It now reads "STAGED (nothing sent yet)" and names the release step as the only thing that sends. A safety notice that misstates what happened is worse than no notice, because it spends the credibility that makes people read the next one.


**STAGED AND WAITING ON A HUMAN (158 Old State Road, 2026-08-31).** 192 buyers to 158 in band to **156 held in the outbox**, 156 distinct phones so nobody is double-texted, spread 29 to 32 across the five dispo numbers (cap 60). 155 send today between 12:20pm and 5:59pm Eastern; the 156th tipped past the 6pm business cutoff and lands 9:03am tomorrow, which is the window working, not a fault. Verified by reading the DATABASE rather than the render path: every body signs `-Ty`, says "we have a property on Old State Road", carries the address-held-back cue, and quotes $75,000; none contains the $65,000 contract price in any spelling; none carries a link, zip or dash; longest is 308 characters. Nothing has been sent: `release` is the go/no-go and it is Ty's call.

```bash
python src/sms_agent/cli.py release --touch 1     # the irreversible step
```

**The launch notice is not wired yet and that is a real gap, not a cosmetic one.** `notify_staged` posts "a price just went out to 156 people", which is how a wrong road or a wrong figure gets caught in minutes rather than from a reply. The only configured webhook belongs to the seller text-leads channel, so it was suppressed for staging rather than fired at the wrong audience. The dispo channel id alone cannot be used: verified live, the Slack connector available here is installed on a different workspace and returns `channel_not_found` for it, so an incoming webhook URL for that channel is the unblock.





**THE `rental` LABEL LAGS BY OVER A YEAR, and it nearly deleted every landlord.** Measured: `rental` returns 1,930 properties in Knox unbounded, 17 at 18 months and **ZERO at 12 months** (Blount 511 / 4 / 0). SiftMap cannot classify a purchase as a rental until it observes the property being rented, so a recent buy-and-hold sits under `pending`. The old buyer-type rule required `txn_types == {"rental"}` exactly, so the moment recency entered the picture **111 landlords became 0** and reappeared mislabelled as active holders. The rule is now "any rental history AND holds at least as many as it exits", which restored 115. Related ordering fix: `wholesale`/`wholetail` describe how a buyer ACQUIRED, not their model, so that label now only fires when nothing about holding or exiting did.

**A BUSINESSV2 PRINCIPAL CANNOT BE SKIP TRACED AT THE COMPANY'S ADDRESS.** SmartSkip matches First + Last + Mailing Address, and a `siftmap-reverse-address` principal satisfies that BY CONSTRUCTION, since we found that person living at that address. An officer lifted from a corporate filing has no established link to it. Measured across two real batches: reverse-address principals hit **163 of 172 (95%)**, BusinessV2 principals hit **1 of 26 (4%)**. They are now held out of the SmartSkip batch by default (`--trace-businessv2` overrides) and need a name plus city/state person search instead. Cost of learning this was about $0.30 because the batch was small, which is the argument for small batches. Two more guards added at the same time: `skipinput` refuses to re-buy a number we already own (92 of 130 rows on the first pruned run were already-traced people, a silent double charge), and `phase_phones` now builds its join bridge from the REGISTRY and merges every downloaded batch, because the input CSV is regenerated on each run and an older download loses its bridge the moment the cohort changes.

**BUSINESSV2 CANNOT BE CONSTRAINED GEOGRAPHICALLY, AND MOST OF WHAT IT RETURNS IS THE WRONG COMPANY.** Verified live 2026-08-28: searching `SMITHBILT LLC` with no anchor, with `Addresses[{AddressLine2: "Knoxville, TN"}]`, and with `Addresses[{State: "TN"}]` returns byte-identical results. It fuzzy-matches company names nationally, and `extract_officers` accepts any filing containing the entity's first token, so a Knoxville LLC resolves to officers of a same-named company in another state: GDP Properties to West Point IA, Smithbilt to Hagerstown MD, Knox Development to Montrose SD, Vanguard Investments to Saint Albans VT. Measured on 12 cohort entities, only **2 had any Tennessee officer**. The first pass therefore put roughly 25 out-of-state strangers into the workbook as buyer names. The officer's own `address.fullAddress` is the ONLY geographic control available, and it is only available because `extract_officers` returns it: `rank_officers()` now drops any officer outside the buyer's own state, which resolved **29 of 153 (19%)** and cleared **62 unverifiable names**. An out-of-state officer is not a weaker answer, it is a different person.

**The same pass fixed the 4% skip-trace rate, and the cause was an address FORMAT.** SmartSkip matches First + Last + Mailing Address, and a BusinessV2 principal was being matched against the COMPANY's address, which is why those rows hit 1 of 26 while reverse-address principals hit 163 of 172. Tracing the officer's own address instead lifted it to **17 of 22 (77%)**. It took two attempts because Enformion writes `"4300 Hiawatha; Knoxville, TN 37919"` with a **SEMICOLON** before the city while SiftMap uses a comma, so `split_mail` glued the city onto the street and left Mailing City empty; the first paid batch came back with every result column blank. The semicolon now takes precedence over commas, since the street itself can contain a comma (`"2099 Thunderhead, Ste 204; Knoxville"`).

**Two of my own bugs in this pass are worth remembering, because both reported as findings about the data.** A `` word boundary written through a shell heredoc reached the file as a literal **backspace byte** (``), so the state filter matched nothing and the run announced "0 of 153 verified" as though BusinessV2 had failed; the check is now backslash-free tokenization (`"".join(c if c.isalnum() else " " for c in addr).split()`) because there is no escaping to get wrong. And `phase_phones` built its join bridge only from the company mailing address, so 17 newly bought hits silently failed to attach; it now indexes BOTH candidate addresses plus an unambiguous name-only fallback, which recovered 68 records.

**Coverage after the pass: 84 to 99 reachable of 268 targets**, with 222 buyers now carrying phones and 200 of those having a Dial First or Second number. Well short of the ~170 projected, because that projection assumed BusinessV2 would verify at close to 100% rather than 19%. The residue is honest and on the Overview sheet: 44 entities where BusinessV2 found no human officer at all, 71 where it found officers but none in the buyer's state, 29 where a principal resolved but the trace missed, 11 untraced people. Agent-titled principals are traced as a FALLBACK per Ty but carry a `VERIFY` flag on both the Buyer Profiles and Call List sheets (25 rows), because a caller who assumes they have the owner will open wrong on a lawyer's line. Also added: `write_profiles_xlsx` writes to a `_PENDING_` name and swaps, since Excel holds an exclusive lock and saving over an open workbook otherwise loses the whole run.

**THE NUMBERS WERE ALREADY IN THE ACCOUNT, AND A COMMENT STOPPED US LOOKING.** `dispo_flip_buyers.py` carries the line "person-owned records are skipped by default because DataSift's native unlimited skip trace covers humans; the entity principal is the part it cannot do". That was inherited as established and never measured. It is wrong: DataSift skip traces ENTITY-owned records too. Measured 2026-08-28 across the 128 unreachable target buyers holding a CRM record, **107 already carried phones** (514 rows, 316 unique mobiles) on records whose owner is the LLC itself, with GDP Properties on 9 numbers, Vanguard 7, Smithbilt 6. Only **2** had ever been Trestle scored. `--phase crm-phones` reads `owner.phones` off each record and merges it, and the whole harvest costs nothing because the account already paid for it under the unlimited plan.

**Coverage went 99 to 205 of 268 targets for $12.34 of Trestle scoring**, against roughly $105 already spent on Enformion and SmartSkip chasing identities. That vendor spend is not wasted, it answers a different question: the CRM yields NUMBERS with no person attached (the record owner is the company), while Enformion yields a NAME. Texting works from numbers alone because the buyer copy has no-name variants; calling needs the name so the caller knows who to ask for. Both columns are on the sheet now (`Phone source`, `Name known?`, and `ASK WHO` on the Call List). The residue is 33 buyers with no CRM record to harvest, 21 whose record held no usable number, and 15 whose numbers all scored too low.

Three rails on the harvest: an existing phone **disposition outranks it** (DNC, CORRECT_DNC, WRONG_DNC, WRONG and DEAD are skipped exactly as `seed.SKIP_PHONE_STATUSES` does, so nothing set by hand is overwritten); numbers **merge rather than overwrite**, so a number SmartSkip already returned keeps its place and gains a second source; and a live read-back asserted that **every harvested number is present on its source CRM record**, zero invented.

**The rule this build keeps re-learning: an assertion in a comment is not a measurement.** The same session also shipped a `` word boundary through a shell heredoc that reached the file as a literal backspace byte and made a state filter match nothing, which the run then reported as "0 of 153 verified" as though it were a finding about the data. Check what the account already holds before buying, and probe a filter with a count delta before trusting what it says.

**Open:** dedicated dispo DIDs are still unbought, so a blast shares the 18-number seller pool (450/day) and the pools must be disjoint before going live, since per-number caps are counted per database. Threads currently sign as **Adriana** because the dispo records' `assigned_to` resolves to her; the dispo program wants its own sender identity. The cross-program collision check (a buyer who is also an open seller lead) is designed but not yet built, and it matters because 89% of pending-flip owners were already in the marketing ecosystem.

## Dispo Blast, Live: two deals, two shapes (build 1.0.51, 2026-09-03)

The dispo program went from staged to sold. **158 Old State Rd**: 156 of 156
delivered, **25 replies (16.0%)**, one offer, **full ask $75,000** from Chabella
LLC against a $65,000 contract, so a $10,000 assignment. **3014 Sanland Ave**
at $104,000 (contract $92,000): 159 sent in one day, and the first response was
a **phone call from Litton Properties 12 minutes after their text**.

**The two blasts deliberately have opposite copy, and that is the finding.**
Blast 1 WITHHELD the address and let the offer do the redacting, so "send me
the address" became the call to action: 14 of the 25 repliers asked for exactly
that. Blast 2 leads WITH the full address, price and specs and offers the
lockbox. Reply rate fell and the first contact arrived as a CALL instead of a
text. Withholding buys conversation; disclosing buys showings. Watch lockbox
requests, not raw replies, when the address is public.

`disclose_address` is a per-deal opt-in and the four guards INVERT rather than
disappear: a redacted deal still refuses a house number and a zip, an
address-forward deal REQUIRES both, `audit()` asserts the exact address is
present, and `_deal_facts_block` includes it only when disclosing. **The lockbox
code is never in the deal sheet at all**, so the agent can offer it and cannot
give it; that code is physical access to a house.

**The money check is a WHITELIST, not a blocklist.** Every money-looking token
in a message must equal the approved asking price. That catches an invented
number AND the contract price without the audit ever being told what the
contract price is, which is why `deals/3014-sanland.json` carries no
`contract_price` field. Written without a regex on purpose, after a `` escape
reached a file through a shell heredoc as a literal backspace byte for the third
time in one session.

**Never imply a price relationship that is not true** (Ty, 2026-09-02). "Another
one at this price" on a $104,000 deal, to people who saw $75,000, is a factual
claim a buyer can catch. The warm variant references the RELATIONSHIP instead
("since you looked at the last one").

**A NEW DEAL may reopen a thread a human paused, but never an opt-out.** The
takeover pause is per conversation and meant the last property; on blast 2 it
held all 16 buyers who had engaged on blast 1, excluding the most valuable
audience precisely because they had been good leads. `seed.build(new_deal=True)`
allows `paused` and never `opted_out`, and `queue` reactivates the thread, since
otherwise the text goes out and the reply lands on a paused conversation where
it is never classified.

**`dispo_phonebook` turns a finished blast into an asset.** The engine already
sets phone status CORRECT with a Dial First tag when someone engages, so
verified-number capture is free; what was missing is grouping and a summary a
caller can read. Classification comes from what people actually typed: 16
verified, 131 silent, 9 suppressed (3 opt-out, 3 wrong number, 3 hard no).
**Scope it to the sending pool** or an unscoped pass classifies 947 recipients
across both programs and suppresses seller numbers as a side effect of a dispo
cleanup.

**Operational lessons that cost real time:**
- **Fly SECRETS override `fly.toml` `[env]`.** `fly config env` shows the file
  and confirms the wrong answer. Ask the running system: `/health` reports the
  effective phase and dry-run. The box was live at phase 2 the whole time.
- **`nohup` does not survive `fly ssh console`.** Use `setsid`; Fly kills the
  process group on hangup. A long run also drops mid-flight, so stage detached
  and poll the DATABASE, never the command's exit.
- **A probe whose pattern appears in its own command line always matches
  itself.** Searching `/proc` for `*dispo_campaign*` from a shell whose own
  cmdline contained that string reported a dead job as alive for twenty
  minutes. List the processes and read them instead.
- **A killed run leaves a partial batch.** Stopping the band-less run left 34
  already-queued rows, exactly the out-of-band buyers. Always read the held
  count back.
- **Carrier registration is invisible to tests.** 262 passing checks cannot know
  four of five numbers were unregistered for A2P 10DLC. Canary one message per
  number and read the result.

**Shipped public (2026-09-03).** Four agents added to the org chart under Dispo
& Buyers (`dispobuyers`, `dispoblast`, `dispobook`, `dispoflow`) plus updates to
`sender`, `classifier` and `responder`; `docs/AGENT-MAP.md` and
`docs/agent-system.html` regenerate from `docs/agents.json` and publish at
learn.datasift.ai/agent-org-chart. New community skill **`dispo-deal-blast`**
(tier none, 27 packages in the manifest) carrying the method and every guard.

**Two things the CI gates caught that a review would not.** A `.skill` archive
has no diff, so drift between what people download and what they can read is
invisible: `dist/playbook-creator.skill` was stale, and separately its
description was 1,154 characters against a hard 1,024 limit that makes Claude
Code reject the WHOLE package at install time, after the download. Both were
inherited, both are fixed. The drift itself was **line endings**: the archive is
zipped from the WORKING TREE, `.gitattributes` normalises on checkout and add
but never rewrites a file already sitting there with CRLF, so
`git add --renormalize .` is the command that actually makes them match.

**Never commit this repo blind; it is PUBLIC.** The sweep for this session found
a SmartSkip session file holding live access and refresh tokens, county eviction
records naming tenants and their court dates, vendor webpack bundles saved while
reverse-engineering filter keys, and a 39MB screen recording carrying seller
data. All now gitignored. The sending DIDs were also removed from this file and
replaced with a pointer to the gitignored pool.

## Contractor Research Workflow (build 1.0.47, 2026-08-20)

The team's contractor/sub sourcing method, imported from the Desktop Contractor-Research-Toolkit and registered as two community-safe skills: `skills/vendor-directory-builder/` (research engine: community mining -> public-record verification -> geo sweep + gap analysis + niche gatekeeper layer -> Excel via `scripts/build_directory.py`) and `skills/contractor-call-sheet/` (action layer: printable call sheet via `scripts/build_call_sheet.py` + personalized outreach drafts, never sends). Both tier none (pure openpyxl), category Operations, on the agent map under Deal Analysis (`vendordir`, `callsheet`). Internal SOP with the real Knox+Blount worked example (68 providers): `docs/contractor-research-workflow.md`.

**Rules that make it work:** never fabricate a field (unverifiable = "not found" / UNVERIFIED, someone will dial these numbers); cross-validation (2+ independent recommenders) is the call-first signal; service area is the most common silent failure (the geo sweep removed 5 of the first Knox list); ratings always carry the review COUNT; found/AI-generated lists are claims to verify, and catching their wrong numbers IS the deliverable. The distributed bundles carry fictional example data and [Your Company]/[Your Name] placeholders; the real provider data stays in the internal doc and the Desktop toolkit. Community page (learn.datasift.ai/claude-skills-rei) listing is still a follow-up.

## Playbook Creator v2 + Agent SOP Infrastructure (build 1.0.48, 2026-08-21)

The playbook-creator skill was overhauled into a three-format documentation engine modeled on two open-source systems researched for the build: **strands-agents/agent-sop** (the Agent SOPs standard: markdown SOPs an agent executes directly) and **westpoint-io/mimik** (an MIT Scribe clone; its export format defines our step-guide shape). Formats: **SOP** (human Word doc + agent-executable `.sop.md` twin), **Playbook** (strategy, unchanged), **Step Guide** (Scribe style: title under 60 chars, `N steps · Created date · Source` metadata line, zero-padded `## Step 01:` action-verb headings, one screenshot per step).

**The `.sop.md` twin contract (Agent SOPs standard):** four structural invariants: kebab-case filename ending `.sop.md`; `## Overview` (2-4 self-contained sentences, doubles as the description in every distribution channel); `## Parameters` (snake_case, required first, mandatory `**Constraints for parameter acquisition:**` block); `## Steps` as `### N. Name` headings each carrying `**Constraints:**` in RFC 2119 (You MUST / SHOULD / MAY). Every negative constraint carries a because; every producing step names its artifact path (the resumability story). Validator: `skills/playbook-creator/scripts/validate_sop.py` (stdlib port of the strands checks), run after EVERY edit. The human SOP's Inputs table and the twin's Parameters share names so the pair cannot drift.

**Team SOP library + MCP serving:** twins live in `sops/` (see its README for house rules). The project `.mcp.json` runs `python -m strands_agents_sops mcp --sop-paths sops` (pip `strands-agents-sops`, in the repo venv), so every file there is a Claude Code slash prompt (`/agent-sops:<name>`) that asks for its parameters and runs the steps. Smoke-tested over real MCP JSON-RPC. Windows note: `--sop-paths` separates with `;` on Windows, `:` on Unix.

**The video pipeline is the flagship input path (proven on the real "Remove Sold Properties" walkthrough, 8.3 min, 2026-08-21).** A narrated screen recording replaces both the transcript AND the screenshots: `scripts/transcribe_video.py` (bundled, stdlib) extracts audio via ffmpeg, transcribes through OpenRouter Gemini 2.5 Flash (`OPENROUTER_API_KEY`, ~$0.002/audio-min, the whole video cost ~2 cents), and returns three sections: TRANSCRIPT (timestamped), ACTIONS (every UI action with the exact label spoken), JUDGMENT (every decision rule stated aloud, which become the SOP's Rules and the twin's MUST NOTs). `--frames-dir` then pulls a frame per action timestamp: **the frames ARE the screenshots**. Gotchas learned live: transcription clocks drift (first pass read 9:27 on an 8:15 video; the script scales stated time onto ffprobe-real time), frames can catch a page mid-load, so every frame is VERIFIED visually before embedding and near-duplicates dropped; `--crop 1920:910:0:125` removes 1080p Chrome chrome+taskbar. No-key fallback: paste the recorder's own free transcript (Loom/Zoom/Fireflies). The key is OPTIONAL and the skill stays tier none.

**`build_docx.js` now embeds real screenshots:** a standalone markdown image line (local path or base64 data URI) lands in the Word doc at content width, alt text as caption, missing file degrades to a visible placeholder instead of breaking the build. That closes the loop: capture-tool exports and video frames flow straight to a finished doc. Screenshot placeholders were upgraded to Scribe-style capture specs (Capture / Highlight / Crop, exactly one highlighted element per shot).

**First production run:** `output/sops/sold-property-removal/` (13-step Word doc, 13 real frames + process map) and `sops/remove-sold-properties-from-marketing.sop.md` (validated twin, parameterized county/price_floor/years_back). The process itself: sequence `recently sold` tag -> status Sold (Transactions folder), SiftMap county filter at $1,000+ / 3-year window, backlog pulled 10K at a time WITH the tag and auto-add OFF, auto-add ON only after the backlog lands, verify next-day auto-upload arrives at status Sold. Frames carry real seller data + Ty's webcam bubble: fine internally, blur before community distribution.

## Enterprise Prospect Pipeline (build 1.0.46, 2026-08-19)

`src/enterprise_prospects.py` builds the DataSift SALES team's enterprise outbound list: the top property BUYERS nationwide, researched and tiered as prospects to sell DataSift enterprise contracts to. Phases `audit/classify/probe/sweep/rank/verify/queue/merge/export/qa`, state in `output/enterprise_prospects/state.json`, every phase gates on nonzero data and is resumable. Read-only against SiftMap; it must NEVER call `add-properties-by-query` (spends record allowance).

```bash
python src/enterprise_prospects.py --phase audit          # seed CSV -> 52,634 unique buyers
python src/enterprise_prospects.py --phase probe          # verify the SiftMap search contract live
python src/enterprise_prospects.py --phase sweep --counties 60 --hydrate-cap 150 --workers 4 --resume
python src/enterprise_prospects.py --phase qa             # full gate table
```

**Deliverable (2026-08-19): `output/enterprise_prospects/DataSift_Enterprise_Prospects_20260819.xlsx`.** 9 sheets: exec summary, Top 250 Master, Tier 1 Core ICP (156 independent wholesalers/flippers/landlords, 10-99 buys/6mo), Tier 2 Institutional D2S (31: Opendoor, Offerpad, HomeGo, Truehold, JWB, HomeVestors franchisees), Tier 3 Wholesale-Channel SFR funds (63, kept with a dispo-angle note), 1,000-buyer scored second-tier pool, Knox depth layer (398 buyers from the cached zip sweeps), exclusions log, methodology. 71 targets carry a confirmed direct-to-seller verdict, 138 a named principal.

**Seed = `nationwide_buyers.csv`** (84,048 buyer x county rows; canonical copy under `Skills for REI/extracted/.../buyer-prospector/data/`, the `skills/` copy differs only in line endings). Two data traps, both handled in `audit`: BuyerCity/BuyerState VALUES are swapped vs their headers (detected empirically, 100% two-letter codes in the city column), and `BuyerPurchases6MSum` is a REGIONAL total repeated on every county row, so volume = max-per-name + county-row-count, never a sum (summing gave Opendoor 442K "purchases").

**The SiftMap /properties/search/ contract (all verified live 2026-08-19, most fail SILENTLY if wrong):**
- The **Open API key works on the bulk search endpoint** (`authorization: Api-Key`), not just detail/autocomplete. No Bearer JWT needed.
- **`result_index` is a ROW OFFSET, not a page number.** Pages of 250 are result_index 1, 251, 501, ...; passing 1,2,3 returns 99.6% duplicate rows and reads exactly like broken pagination. Ordering is stable.
- `extra_last_sale_date_min/max` filter for real (Knox 188,010 -> 3,943 sold in 183 days). **`extra_last_sale_price_min` is silently IGNORED** (a $10M floor changed nothing), as are guessed keys like `corporate_owned`. Count-delta is the only proof.
- Search rows carry **NO owner name** but DO carry `id` (dataflik_id), `corporateOwned` (~15.6% of recent solds), `absenteeOwner`, value/equity/scores/distressors. So the sweep paginates each county's solds, keeps corporate-owned rows, and hydrates a capped random sample per county via `get_detail` for `sale_history[0].buyer_name` - the current owner of a recently sold property IS the buyer.
- **Detail-endpoint throughput caps near 2-4 req/s AGGREGATE regardless of worker count**, with escalating Retry-After under sustained load (1s -> 16s -> 22s). The 60-county sweep (2,317 search + 7,789 detail calls, 7,069 fresh corporate buyers, 0 empty counties) took ~3 hours; budget accordingly and use `--resume`.

**Classification polarity is INVERTED from `export_buyer_list.py`** (there institutions are excluded from a wholesale buyer list; here high volume is the signal and there is no volume auto-exclude). New taxonomy in-script: EXCLUDE groups (government, GSE/bank/servicer, homebuilder, relocation, title, estate/nonprofit, land dev; HIGH keywords drop outright, MED generics go to REVIEW near the cutline), Tier 1 core ICP, Tier 2 institutional direct-to-seller, Tier 3 SFR funds (structural patterns: `BORROWER .* LP`, `OWNER [IVX]+ LLC`, `\bSFR\b`, acquisition trusts).

**Research fan-out: rules guess, research decides.** All 500 top-ranked targets were researched by 21 parallel web agents in 2 waves (spec at `output/enterprise_prospects/research/RESEARCH_SPEC.md`, schema-fixed JSON per batch). **Measured exclusion rate in the top 200 by raw volume: 44%** (builders, lender/servicer REO takebacks, land bankers, relocation nominees, MHC operators, one university), so always over-select ~2x for attrition. Research overrode the rule tier on 286 of 500. Alias map proven by research (SEC filings, SOS records, shared-suite address matches): OP SPE * = **Offerpad** (NOT Opendoor), ARMM/MSR = Amherst/Main Street Renewal, FKH SFR = FirstKey (Cerberus), SFR JV-* = Tricon, DFH * = Dream Finders, CPT-ASL = Truehold, Hoose 18 = JWB, FREO = Progress Residential, CMH = Clayton.

**`verify` = the Harper move at list scale:** autocomplete the buyer's mailing address (strip `STE/UNIT/#...` suffixes first - suites return zero hits), house-number match, `get_detail` -> `owner_info` portfolio + reverse-address principal. A reverse-address owner only counts as a human principal if it matches no ORG word (`ORG_RX`); "State Bank Of Geneva" and "Us Postal Svc" both slipped the narrow entity regex before that guard. 373/500 resolved, 90 principals unmasked, every miss carries an explicit reason.

**Open item (deferred by Ty): the paid contact-resolution pass** - Enformion BusinessV2 principals + skip trace on the final 250. The workbook's Phone/Email columns are headered "(Enformion pass pending)" and the merge/export phases re-run cleanly once contacts exist.

## Sphere of Influence Pipeline (Columbus OH beta, build 1.0.43, 2026-08-14)

Reverse-searches a realtor's exported Facebook/LinkedIn contacts (name + email ONLY, no addresses) into a Realtor-AI-scored priority list. Built for a Columbus OH realtor partner; the architecture is metro-agnostic. Chain: `soi_intake` (normalize/dedupe) -> `soi_county_pull` + `soi_owner_db` (free county owner rolls -> SQLite) -> `soi_owner_match` (name join) -> `soi_enformion` (paid resolve for misses) -> `soi_enrich` (SiftMap detail + `realtor_score`). First live run: 848 raw rows -> 728 unique people -> 222 confirmed metro homeowners -> 191 scored.

```bash
python src/soi_intake.py                                   # exports -> output/soi_contacts_normalized.csv/.json
python src/soi_county_pull.py                              # 4 ArcGIS counties -> output/soi/raw/*.jsonl
python src/soi_owner_db.py                                 # all 6 counties -> output/soi/owners.db (811K rows)
python src/soi_owner_match.py                              # name join -> output/soi_owner_matches.csv/.json
python src/soi_enformion.py                                # PAID (~$0.10/match) resolve of status=none
python src/soi_enrich.py                                   # SiftMap realtor_score on unique matches
python src/soi_enrich.py --matches output/soi_recovered_matches.json --out output/soi_enriched_recovered
```

**The whole Columbus metro is FREE data: 811,146 owner rows across six counties, $0.** Franklin (484K) from the open file server `apps.franklincountyauditor.com` - use `/Parcel_CSV/{yyyy}/{mm}/Parcel.csv` which carries NAME1/2/3 + MAILAD1-4 + values + TRANDT/PRICE; **the newer-looking `Outside_User_Files` Tab-Delimited appraisal extract has NO owner fields at all** (its Parcel.txt is values/situs only), and **the Parcel_CSV folder path is stale on purpose** (latest folder said 2025/07 but the file's Last-Modified was 3 days old - check the header, not the path). Fairfield (76K) from the nightly full CAMA dump `share.pivotpoint.us/oh/fairfield/cama/fairfieldaa407.zip` (iasWorld OWNDAT/PARDAT/APRVAL/DWELL, join on PARID, filter DEACTIVAT). Delaware/Licking/Pickaway/Union (250K) from open ArcGIS layers (endpoints + field maps in `soi_county_pull.py`; Licking serves 100K rows per call and inlines the last 3 transfers). The vendor SEARCH UIs (Schneider Beacon, DEVNET Pivot) are bot-walled and never needed. Ohio's statewide OGRIP parcel layer strips owner fields from the public view - counts and geometry only.

**Name-join mechanics that decide the hit rate** (`soi_owner_match.py`): deeds store "LAST FIRST M" with co-owners as "... & FIRST [LAST]"; LinkedIn last names carry credentials ("Weatherford, CRS"); Facebook's middle token is usually a MAIDEN name and is searched as an alternate surname; the nickname map is multi-target (Nikki -> Nicole/Nichole, Kathy -> Katherine/Kathleen); and a **household-pair boost** rescues spouses - if two roster contacts hit the same deed, both are lifted (Charlie Wlodyka scored 2.0 alone, confirmed by Jamie Wlodyka on the same Dublin parcel). Same-name collisions group by DISTINCT owner-name string: one person on 5 parcels is a portfolio signal, five different "JOHN SMITH" strings is ambiguity. `owner_occupied` = mailing addr-key == situs addr-key; **do not fall back to Franklin's OWNER_ADD1, it sometimes echoes the situs** and false-flagged a Texas absentee as owner-occupied.

**Enformion closes the gap, and EMAIL is the verifier.** Person Search accepts name + "Columbus, OH" city/state anchor (the name-alone 400 does not apply once a metro anchor is attached). The response's `emailAddresses` (a list of DICTS, `.emailAddress` inside) is matched against the contact's exported email - an exact hit grounds identity with no address needed; name-only OH matches are kept but flagged `name_metro`. Current address = `addresses[]` with `addressOrder == 1`, read `fullAddress` + `county`. Each resolved address is cross-checked back against owners.db: surname on the deed = `owns_here` (the roll join missed a name variation or trust - 37 of 349 on the live run), someone else = renter/other-titled (74), county outside the six = `out_of_metro` (106, cleans the sphere honestly). ~$24 total, misses free.

**`realtor_score` off SiftMap `get_detail` IS the Realtor AI score. Ty's rule: 95+ is a priority call.** Enrichment runs autocomplete -> get_detail per matched address and REQUIRES a token overlap between the county deed owner and SiftMap's `owner_info` before trusting the row (8 mismatches flagged, not trusted). The live distribution is steep - 191 scored: one 95+ (97), six 80s, seventeen 60-79 - so the 95+ bar isolates a real call list rather than a third of the sphere. Rows also carry equity, mortgage, portfolio count and both investor scores for an investor-referral cut. Renters are kept on their own track (future first-time buyers), RE-industry contacts (kw.com/mortgage/title domains, 27 flagged at intake) are referral partners, not homeowner sphere.

**Outputs:** `soi_contacts_normalized` -> `soi_owner_matches` -> `soi_enformion_resolved` -> `soi_enriched` / `soi_enriched_recovered` -> **`soi_priority_list.csv`** (merged, ranked by realtor_score). Enformion/SiftMap stages checkpoint to `soi_enrich_state.json` / `soi_enformion_state.json` and are resumable.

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

## Locked Master Material List + SKU-Grounded Rehab Engine (build 1.0.39, 2026-08)

The team committed to the Master Material List as THE material source. Knox pricing is pulled fresh and FROZEN: `python src/material_list.py --master --zip 37914 --cached --lock` writes the git-tracked lock artifacts `data/master_materials_locked_37914.json` (engine-canonical) + `.csv` (skill/human twin). **Only `--lock` writes `data/`**: an ordinary re-pull refreshes `output/` cache + xlsx but can never drift prices into estimates. Current lock: 94/94 search keys priced, 88 SKU rows + 12 allowances, pulled 2026-08-10.

- **`src/sku_pricing.py`** loads the lock and prices per-category material BASKETS (quantity drivers from the MASTER catalog / `build_lines`). Grade map: tier 1/2/3 -> Budget/Standard/Upgrade; tier 4 (Premium/Custom) is off-list by definition. `estimate_rehab` (knoxville/blount, tier <= 3) takes SKU materials + engine labor per category; any missing SKU drops the WHOLE category back to the legacy table with a loud log (the "outstanding random issue" clause), and a missing/invalid lock file means full engine fallback, so nothing hard-fails.
- **THE DOUBLE-DISCOUNT TRAP: locked prices are already Knox-local. The 0.88/0.86 regional multiplier applies to LABOR ONLY in SKU mode.** Multiplying locked materials by 0.88 under-prices ~12%; `tests/test_sku_pricing.py` asserts the exact basket math to catch a leak.
- Demo reclassifies to the labor side in SKU mode (it is a service); exterior siding + driveway and Foundation/Structural stay on engine lines (no HD-SKU basket). `line_items` key contract is preserved so `post_walkthrough._line_rows` renders unchanged; `RoomEstimate`/`RehabEstimate` gained a trailing `materials_source` field and estimates stamp `locked_sku 37914 pulled <date>`.
- **Consumers needed zero changes** (post_walkthrough Repair Numbers, comp_package scenarios, deal_analyzer, main.py rehab). Knox totals SHIFTED on purpose: real SKUs raise the too-cheap tier 1 (~+17% grand) and trim the padded tier 3 (~-18%); non-Knox and tier-4 outputs are regression-tested byte-identical. `use_locked_materials=False` opts out.
- **rehab-estimator.skill + deal-analyzer.plugin** now ship `data/master_material_list_37914.csv` with the doctrine: locked list is the material source for the vast majority of items on Knox deals (off-list only for an outstanding random issue, flagged), cheat sheet keeps labor + non-Knox markets, never multiply locked material prices. The skill's `material_specs` JSON contract is now wired (the Material Specs sheet renderer always existed but was never fed). deal-analyzer's bundled `skills/rehab-estimator/` was EMPTY despite instructing Claude to read 5 files from it; it now carries the full 8-file skill. Both zips rebuilt with forward-slash entry names (Compress-Archive backslash paths are non-portable).
- Re-lock cadence: re-pull before each project cycle if desired, but re-lock (an explicit, dated, git-diffable act) only when the PM re-approves the list.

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

## The Lender Package (build 1.0.44, 2026-08)

An 8-piece set handed to a private money lender to fund ONE named property. The team hand-edited every template on 2026-08-16 and those edits are the spec; the originals live in `Lender Docs Templates-*.zip`.

```
1. Cover Letter                     lender_docs.py
2. The Private Lender Package.xlsx  lender_package.py
3. Promissory Note                  lender_docs.py
4. Personal Guarantee               lender_docs.py
5. Closing Instructions Letter      lender_docs.py
6. Insurance Request Letter         lender_docs.py
7. Investor Information Sheet       lender_docs.py
8. Satisfaction and Release Request lender_docs.py
```

```bash
python src/lender_package.py --spec deals/3014_sanland_lender.json
python src/lender_docs.py    --spec deals/3014_sanland_lender.json
```
Both write to `output/lender/<Deal_Name>/`, one folder per deal, numbered 1 through 8.

**THE FRONT END IS A BLOCK-FOR-BLOCK MIRROR OF THE REPAIR ESTIMATOR** (`Copy of The Repair Estimator`, Ty's Drive). Not "inspired by", mirrored: Property header, then `Property Values & Pricing | Holding Costs (Monthly)` with Annually and Monthly columns, then `Financing Costs | Buying Transaction Costs` and `Selling Transaction Costs` with Perc. Of Purch and Perc. Of ARV columns, then the `Estimated Net Profit and ROI Snapshot` band, then `Purchase and Deal Analysis | Lender Coverage and Return`. Six columns: label, percent, dollars on each side. Bold `Total X:` rows close every block. The single adaptation is the last right-hand block, which is the lender's coverage instead of our cash on cash, because this is their document. **Inputs live inline on that page**, never on a separate tab, for the same reason the Estimator does it: a blue cell next to the answer gets changed, a blue cell on another tab does not.

**Repair Costs is the Estimator's detail grid on its own tab** (Category / Include Y-N / Repair Type / Qty / Unit / Unit Cost / Total / Notes, banded EXTERIOR / INTERIOR / MECHANICALS / OTHER, 65 lines) and it rolls up into Estimated Repair Costs on the front page. **On a straight relist every line is switched to N and the total is zero, which is the answer rather than a missing tab.** Switch a line to Y and the budget, the loan, the LTV and every coverage ratio move with it.

**Selling costs are itemized, not a flat percentage.** Escrow, recording, realtor %, transfer %, warranty, staging, marketing, misc, exactly like the Estimator. That matters beyond cosmetics: `SellFixed` and `SellVarPct` are separate names so the band-floor case reprices commission against the LOWER sale price instead of carrying the ask's dollar figure down with it.

**THE COVER LETTER IS THE SPEC FOR THE WORKBOOK.** It tells the lender the package contains an overview of the deal, an overview of their contribution, a term sheet, the numbers on repairs and re-sell value, the comps, backups and risk, and next steps to fill out. So the tabs ARE that list, in that order, and nothing else: **Deal Overview, Your Investment, Term Sheet, Repair Costs, Resale Value, Comps, Backups and Risk, Next Steps** (repairs and resale being the two halves of one bullet). Do not add a tab without adding it to the cover letter first.

**Structure is lifted from The Repair Estimator** (`Copy of The Repair Estimator`, Ty's Drive), because that is the sheet the team actually trusts:
- **Inputs live INLINE on the summary page, not on their own tab.** The Estimator puts its blue cells right next to the results, which is why people actually change them. Build 1.0.41 had a separate Inputs tab and it was the thing Ty disliked.
- Banded full-width section headers, paired left and right blocks, dense rows.
- **A percent column beside every dollar column.** "$16,272" means nothing until it reads as 7% of ARV.
- Bold `TOTAL X` rows closing each block, and the detail page rolls UP into the summary.
- **The repair grid carries a Y/N per line.** Switch a category to N and `RehabTotal`, the loan, and every coverage ratio drop with it.

**Everything is a live Excel formula** off workbook defined names, including the sentences (`_say()` + `_t()` build `="..."&TEXT(Loan,"$#,##0")&"..."`, and the LTV paragraph is a live `IF(LTV>0.75,...)`). 240 formulas across the two live deals, verified by actually recalculating with the `formulas` pip package.

**Derived, never typed:** `DayOne = Loan - RehabTotal`. Typing the closing advance let financed closing costs land in the draw tranche, so the holdback disagreed with the repair budget ($88,800 against an $87,192 scope). Anything definitionally equal to other cells is a formula. The one deliberate exception is **`Loan`, which is a single blue input**: it is a negotiated number, not a derived one, and making it the only lever that sets the deal is what keeps the front page simple. `Borrower Cash` then falls out as `Purchase + Repairs + BuyCosts + HoldTotal - Loan`, deliberately excluding interest because that is paid from sale proceeds rather than at closing.

**Read the workbook back before regenerating over it.** Ty reviews in Excel and edits input cells directly. On the 158 review he made three changes and only mentioned one: realtor fees 6% to 5%, as-is raised to match the ask, and he deleted a comp. Diff the blue cells against the spec before overwriting, and rewrite any prose that cites a number or a comp he moved.

**Contract changes from the team's edits, all of which move numbers:**
- **The LOAN covers closing costs, document prep, recording and the lender's title policy**, repaid with interest and backed by the guarantee. It used to be borrower cash.
- **Every member of the company personally guarantees the note**, so `borrower.members` is a list and the guarantee plus closing letter render one signature block each.
- **Default is not a penalty rate and not a foreclosure lecture.** On default we liquidate immediately and the guarantee covers any shortfall including interest still owed. That framing replaced the old 15% default-rate language everywhere.
- **Minimum interest is quoted as a percent as well as months** ("3% guaranteed" at 12% over 3 months).
- `deal_type` picks the wholetail or flip branch in the cover letter; a non-zero repair budget picks builder's risk over vacant dwelling on the insurance letter. **Exactly one side of every OR gets written.**

**The templates carry a NOTES FOR CLAUDE block that must never reach a lender.** `build_all()` re-reads each rendered document and raises if the string survives, rather than trusting the code path. Same reflex as the partial-set guard: `main()` exits 1 if fewer than 7 documents write, and stale files from a previous numbering are deleted so a folder cannot grow a second copy of everything.

**No deed of trust template on purpose:** in TN the closing attorney draws it on their own form for the Register of Deeds and the title underwriter, so a downloaded form is a recording problem rather than a shortcut. Document 5 tells them exactly what to prepare instead.

**Voice** comes from `CMO Stack/context/voice-guide.md`. The note and the guarantee stay in formal legal register; the letters are in Ty's voice. Audit scans rendered formula output as well as static cells for em/en dashes, ~30 AI tell words, leaked notes and unresolved `XXXXXX` placeholders. Current state on both deals: zero.

**FORMATTING IS PART OF THE DELIVERABLE.** Nobody should drag a column or a row to read this workbook. `_polish()` runs over every sheet after the content is written: column widths come from the longest thing actually in each column, then wrapped rows get a height computed from the width they ended up with, plus landscape fit-to-width print setup. The trick that makes it work is **`_rendered_len()`, which measures what a cell will SHOW rather than what it holds.** A formula cell stores `="..."&TEXT(Loan,"$#,##0")&"..."` but displays a sentence, so sizing off the raw formula blows every column out; the function sums the quoted literals, adds 12 per `TEXT()`, and takes 62% when there is an `IF()` because only one branch ever renders. **Verify formatting against DISPLAYED text, not raw values:** a coverage cell holds 1.1176756139 and shows "1.12x", so a naive width check reports false overflows. Apply the number format first. Both live deals currently pass at zero fit problems.

**Gotcha:** Excel holds an exclusive lock, so a workbook open on the desktop makes `wb.save()` raise `PermissionError` and `formulas` cannot even read it. Write to a `_PENDING_` name and swap.

## FTM Foreclosure: multi-pass skip-trace + screenshot-MMS (2026-06; orchestrated from `_api`)

The FTM foreclosure pipeline (consolidate -> single-family filter -> wizard upload -> phone scoring -> cadence) is orchestrated by `_api/ftm_pipeline.py`; these SiftStack scripts are its skip-trace + texting building blocks. Deep detail: the `_api` CLAUDE.md + the `reisift-tagging-and-phone-scoring` / `smrtphone-mms-screenshot-texting` memories.

- **`src/tracerfy_ftm.py`** — Tracerfy re-skip for FTM records (2nd phone source after the free DataSift enrichment). `--all` traces EVERY record (not just no-phone); `--finish` merges found phones into reisift via Add-Data upsert by ADDRESS into the existing "Foreclosure" list. ~$0.02/record.
- **`src/enformion_ftm.py`** — Enformion/Endato 3rd skip-trace pass. Reuses `enformion_heir.person_search` but for the LIVING OWNER (name + property-address anchor; name alone is HTTP-400'd) -> `enf_phones` -> populate `NoticeData.PHONE_FIELDS` -> same merge path. **`clean_owner_name(raw)`** cuts messy co-owner notice strings (AND/&/AKA/C-O markers, Jr/Sr/II-IV suffixes, middle initials, punctuation) to ONE clean (First,Last) so they don't 400. `--addr "<substr,...>"` re-runs specific records; `--finish` merges. **reisift MERGES phones, so Tracerfy + Enformion ACCUMULATE** — run sequentially, then re-score (`_api/score_ftm_phones.py --commit`) + re-tag (`src/run_phone_tag_upload.py --finish`). Live 2026-06-25: 109 -> 302 phones across 33 records, 32/33 with a Dial 1/2. CWD: run `run_phone_tag_upload.py` from the SiftStack root (relative `output/` path).
- **`src/mms_sender.py`** — GATED browser sender for the foreclosure screenshot-MMS (texts each homeowner the auction-notice Dropbox image + a personal message). Built + validated, **PAUSED pre-send (needs Ty's explicit GO).** Drives the **SmrtPhone web app** (SmrtPhone's API can't do MMS): a 2-step send — the TEXT via the new-message "Compose Message" modal, then the IMAGE via the conversation reply box, which lives in the **`main-iframe`** (`page.frame(name="main-iframe")` -> set the screenshot on its hidden `input[type=file]` -> click the send arrow by `bounding_box()` screen position). Reuses `datasift_core` Playwright primitives. Session captured to `smrtphone_state.json` by `_api/smrtphone_login.py`. Recipients/compose/schedule live in `_api` (`build_mms_recipients.py` pulls from the "FTM - 02 Ready to Call" preset). Full mechanism: the `smrtphone-mms-screenshot-texting` memory.

## Apify Deployment

The project runs as an **Apify Actor** in the cloud. When `APIFY_IS_AT_HOME` or `APIFY_TOKEN` is set, `main.py` uses the Actor SDK instead of CLI args.

```bash
# Install Apify CLI
npm install -g apify-cli

# Local test (reads input.json, simulates Actor environment)
apify run --purge

# Deploy to Apify platform
apify login
apify push

# On Apify Console: set up daily schedule and configure secrets in Actor input
```

### Actor Input (configured in Apify Console or `input.json`)
- `mode`: "daily" or "historical"
- `counties` / `types`: arrays to filter saved searches (empty = all)
- `tn_username`, `tn_password`, `captcha_api_key`: secrets (required)
- `google_drive_folder_id`, `google_service_account_key`: optional Google Drive upload

### Actor Output
- **Dataset**: structured records pushed via `Actor.push_data()`
- **Key-value store**: `output.csv` backup
- **Google Drive** (optional): CSV + summary text file uploaded via service account

### Key Files
- `.actor/actor.json` — Actor manifest (name, version, Dockerfile path)
- `.actor/input_schema.json` — Input fields + validation for Apify Console UI
- `Dockerfile` — Based on `apify/actor-python-playwright:3.12`
- `src/drive_uploader.py` — Google Drive upload via base64-encoded service account key
- `input.json` — Local test input (gitignored, contains credentials)

## Courthouse Photo Pipeline (build 1.0.28+)

Courthouse terminal photos → OCR → LLM parse → enrichment → DataSift. Runner takes phone photos at Knox/Blount county terminals, uploads to Dropbox organized as `{county}/{notice_type}/`, system auto-processes.

### Notice Types (7 total)
- `foreclosure`, `tax_sale`, `tax_delinquent`, `probate` — existing from web scraper
- `eviction` — plaintiff = landlord (target contact), defendant = tenant
- `code_violation` — owner of record, violation type, compliance deadline
- `divorce` — petitioner + respondent, property from schedule page

### Critical OCR Patterns (hard-won from live testing)

**Moire pattern from terminal screens is the #1 OCR killer.** Standard Tesseract preprocessing (adaptive threshold, CLAHE) produces garbage on courthouse terminal photos. The fix:
- **Bilateral filter** (`cv2.bilateralFilter(gray, 15, 75, 75)`) removes moire while preserving text edges
- **Otsu threshold** (`cv2.THRESH_BINARY + cv2.THRESH_OTSU`) after bilateral — auto-determines optimal binary threshold
- **PSM 4** (single column variable text) for terminal screens — NOT PSM 6 (single uniform block) which was the research recommendation but fails in practice
- **Do NOT use `fix_rotation()` (Tesseract OSD) on phone photos** — EXIF transpose handles rotation. OSD on raw phone images often fails and the 270° fallback rotates correct images sideways

### Probate Deep Prospecting (from courthouse terminals)

Courthouse probate records have decedent name + PR/executor name but NO property address. Multi-tier lookup fills the gap:

**Property Address Lookup** (Step 3c in enrichment pipeline):
1. **Tier 1: Knox Tax API name search** — search `/parcels/{decedent_name}`, score by token overlap (FIRST MIDDLE LAST → LAST FIRST MIDDLE), accept >= 0.4 match. Tries multiple name variations (with/without suffix, LAST FIRST format, first+last only).
2. **Tier 2: Executor family search** — search Knox Tax API by executor name, look for properties where decedent's last name appears in owner field (family property transferred to executor).
3. **Tier 3: People search** — search TruePeopleSearch/FastPeopleSearch for decedent's last known Knox County address.

**Probate Preset** (obituary enricher):
- Triggers when court record has PR name + decedent name (no address required) — prevents wrong obituary from overriding court-named executor
- Sets DM = the named PR/executor directly, skips obituary search entirely
- Then runs DM address lookup (Knox Tax API → People Search → Tracerfy)

**DOD Sanity Check** (obituary enricher):
- Rejects obituary matches where DOD is > 3 years before the notice **publication** date (`MAX_DOD_GAP_YEARS = 3`)
- Prevents matching a 2014 obituary to a 2025 court filing (wrong person with same name)
- Applied to both full-page and snippet matches
- Anchors on `date_published` (the legal publication date), falling back to `date_added` — NOT `date_added` alone, which is now the run date (see "Date Semantics" under Output)

### Deep Prospecting v5 — SmartSkip heir engine (build 1.0.36, 2026-07-29)

**The heir engine is now SmartSkip, not Enformion.** v4 resolved relatives through the Enformion/Endato Person Search; v5 retires it after a live head-to-head on Knox/Blount records. Enformion **BusinessV2 is retained for entity owners only** (see `src/enformion_business.py`) because nothing else can resolve an LLC/trust.

**The measured case for the swap (12 owners, same records, both sources):**
- **Coverage:** Enformion returned ZERO relatives on **6 of 12** owners; SmartSkip returned relatives on 12/12.
- **Phones:** Enformion's `relativesSummary` carries names but **no phone numbers** — every relative you want to call is another $0.10 search. SmartSkip returns relatives AND their phones in one batch row.
- **Cost:** 100 owners / 682 relatives = **$15.90** (SmartSkip $15.00 + Tracerfy $0.90) vs **$78.20** the Enformion way. **4.9x.**
- **Precision:** on the validation record SmartSkip returned exactly 3 relatives and **all 3 appeared in the published obituary**; Enformion returned a capped 50-name blob plus out-of-state numbers that looked like wrong-person bleed.

**The v5 stack:** SmartSkip ($0.15/hit, relatives + phones) -> Tracerfy ($0.02, gap-fill only for relatives SmartSkip named but left phoneless, ~7%) -> **obituary/web research (mandatory, free)** for date of death + true relationships -> TrestleIQ ($0.015/number) for dial tiers. One record end to end is **~$0.24**. Skill: `Skills for REI/improved/deep-prospecting-v5.skill`; runner `scripts/smartskip_trace.py`; API contract `references/smartskip-api.md` + the `reference_smartskip_api` memory.

**v5 gotchas (all verified live, they are why the research layer stayed):**
- **SmartSkip is WRONG about death.** It returned `Deceased=false` for a man who died 12/06/2025 with a published funeral-home obituary, and it has **no DOD column at all**. Death data comes from the obituary/web pass, always.
- **THE SPOUSE-OBITUARY TRAP (highest-value check in the skill).** An obituary on the record does NOT mean the OWNER died. Live case (2026-07-29, details in the private `project_smartskip_spouse_obituary_trap` memory): a Blount County record sat on the Obituary list in Deep Prospecting status. The obituary was the **owner's husband's**, not hers; the owner was alive and owned the property. It was never an heir case, it was a living senior widow to call gently. An un-researched caller would have asked a recent widow for her dead husband. **Always match the decedent name against the owner of record before treating a record as an heir case.**
- **Relationship labels are coarse.** The column is literally "Possible Type"; **63% came back generic** ("Relative"/"In-Law") on a 100-record batch, and it labeled a 62-year husband a plain "Relative." The obituary overwrites it.
- **The wallet does NOT pay for bulk skip** — it bills the saved Stripe card via `payment-intent`. $25 sat untouched in the wallet while a batch charged the card.
- **Unpaid orders are invisible** in `GET /bulk-skip`; persist the `bulkSkipId` before paying.
- **Entities can't be name-traced** (SmartSkip needs First+Last, Tracerfy is consumer-only). **35 of 321** vacant owners were LLCs/trusts -> route to BusinessV2, filter them out of the batch up front.
- **The owner rule wins on a shared line:** a household number the owner also holds carries source + tier only, never a relationship tag, or the dial sheet labels the owner's own landline "Husband."
- **The 3-year DOD sanity check still anchors on `date_published`.** A stale 2004 index date surfaced during validation.

**Retired (kept only as a v4 reference):** `src/enformion_heir.py` / `scripts/enformion_person_search.py`. Failure modes for the record: zero relatives half the time, no phones on the graph, ~50-relative cap that silently truncates, a surname gate that drops married-out daughters, `isDeceased` flags that lag reality, and wrong-person matches when anchored on city/ZIP instead of the full street line.

### Deep prospecting for THIS fork: SmartSkip, then Trestle on a narrow scope (rule of 2026-10-23)

**LIVE since 2026-10-20** (first two records: 3316 S 144th E Ave, probate
PB-2026-856; 6306 E 24th Pl, obituary pre-probate). Jeff names each record; SmartSkip
is for deep prospecting ONLY (regular foreclosure/probate records stay on Tracerfy +
DataSift skip trace). Run from `C:\Users\dsong\SiftStack-deepprospect` (kept at main,
its own `.env` copy with `SMARTSKIP_EMAIL` / `SMARTSKIP_PASSWORD`).

**TRESTLE SCOPE (Jeff, 2026-10-23, standing; replaces the 2026-10-20 "score every
number" rule; applies to ANY skip trace that returns relatives, not only this
runner, see Spend discipline).** Only numbers NOT already in the CRM are ever scored,
and only for:
- **Living owner:** the owner (traced subject) and their spouse. Never relatives,
  children, in-laws or catch-all "Relative" rows.
- **Deceased owner:** never the dead owner's own numbers; close family only: spouse,
  children, parents, siblings, PR. No catch-all relatives, no in-laws.
"Deceased" means deceased by Claude's research first (obituary, probate, board,
SiftMap, deed history), or SmartSkip's flag, or the record's own data, not just the
CRM's Deceased Owner tag. Everyone else goes on the property board only (labelled
`board only - not on phone list`), never upserted, never scored. **Before any
Trestle spend, give Jeff a simple table:** living owners + spouses, deceased-owner
family by relationship, what is excluded, and why any record scores nothing. The
2026-10-23 batch of 58: 1,463 new numbers under the old rule, 218 under this one.

`finish` levers for the cases the labels get wrong:
- `--owner-deceased` : the owner died but the traced subject is a living relative
  (e.g. Lenord Coats Jr. on 3903 S Union): close-family scope, subject still scored.
- `--score "Name"` / `--no-score "Name"` (repeatable): force a person in or out
  (a living co-owner on title SmartSkip calls "Relative"; a parent who also died).
- `"Name@Relationship"` in `--primary`/`--score`: picks one of two same-name people
  (John Webster the owner vs John Webster his son). An exact full name beats an
  initial-only namesake automatically. `"Name#Age"` narrows two with the same name
  AND relationship (two In-law Martin Veras, 63 and 41).
- `--close-family` (Jeff's trial, 2026-11-18, "08 Send to DP" batch of 21): the
  deceased-owner scope on EVERY record, alive or dead: the owner if living, spouse,
  parents, children, siblings. A dead owner's own numbers are still never scored.
  Used only when Jeff asks for it; the default above is unchanged.
- **Initial-only names still match loosely in relationship overrides:** "E FRAZIER"
  (an in-law, 99) took "PANDI FRAZIER"'s Daughter label and would have been scored.
  Put such a person in `not_family` (exact match wins there) and give them a label.
- **A suffix is never the surname:** `split_name("Melvin R Monday Sr")` sent last
  name "Sr" to SmartSkip (caught before paying, 2026-11-18). Suffixes are now dropped.
  Always read the order's `smartskip_input.csv` before `charge`.

**Owner status, confidence and mix-up notes (2026-10-27/28).** Every board post and the PDF
open with what OUR research says about the owner, never SmartSkip's deceased flag:
`OWNER STATUS: DECEASED (high|medium confidence)`, `LIVING (high|medium confidence)`, or
`NOT VERIFIED (low confidence) ... Do not tell anyone the owner died`. `finish` needs
`--owner-status`, `--status-proof` (never citing SmartSkip), and `--confidence` for
dead/alive. Dead needs an obituary confirmed against known family, or a filing.
Underneath, when one applies, goes a mix-up line. It comes from
`owner_profile.identity_findings()`:
- **Likely** (the owner shares a number with a same-name person in another state, the
  John Webster case): `charge` prints STOP. Claude tells Jeff BEFORE any
  Trestle spend, and `finish` refuses until `--mixup-call "<Jeff's decision>"`, which is
  printed on the line.
- **Maybe** (a same-name relative in another state, no shared number): no stop. Scored
  exactly as usual, with a "worth a second look" note.
- **Out-of-state numbers or relatives on their own are NEVER flagged** (Jeff, 2026-10-28:
  real owners and heirs have them all the time, and he does not want to risk losing them).
  Nothing is blocked, removed or left unscored because of a mix-up flag. Scoring follows
  the Trestle scope above, unchanged.
`start` also writes a free owner profile (`owner_profile.txt`: Assessor title, deeds,
tax-bill mailing, exemptions by year; County Clerk land records; CRM history; web results
tied to the street, city or known family). The Treasurer is NOT searched (captcha since
2026-10-27, no paid solve per Jeff). The profile gives a link to check it by hand:
https://oktaxrolls.com/search/Tulsa

```bash
python src/deep_prospect_run.py start  --street "123 Main St" --city Tulsa \
    --search-person "Mary Smith" --search-at property --spouse "John Smith" \
    --known "Susan Smith"                                    # FREE
python src/deep_prospect_run.py batch --list records.json   # FREE: ONE order for all records (use this)
python src/deep_prospect_run.py charge --order output/deep_prospect/_orders/<id>   # BILLS the BALANCE once
python src/deep_prospect_run.py finish --run output/deep_prospect/123-main-st --decedent \
    --primary "Susan Smith" --relationship "Susan Smith=Daughter" --basis "why"  # dry run
python src/deep_prospect_run.py finish ... --commit          # BILLS Trestle, writes
```

**Two spend stops per record, and Claude asks Jeff before each** (standing
no-unapproved-spend rule; the code itself only gates on `--commit`):
1. `charge`: SmartSkip, ~$0.15 per hit. **The WALLET does work (found 2026-10-23 in
   the app's BulkSkipView bundle):** `POST /bulk-skip/payment-intent
   {"bulkSkipId": ..., "paymentSource": "wallet"}` returns `{status,
   walletTransactionId}`; `GET /wallet/balance` reports CENTS. The card is never
   used (Jeff, 2026-11-02); see "SmartSkip: one order" below.
   **Several records = ONE SmartSkip order, never one order each** (Jeff, 2026-10-23):
   run `start` per record (free), combine the one-row inputs into one CSV, submit and
   pay once, then split the vertical export back into each run's
   `smartskip_export.csv` by Input Name. 58 rows cost $8.70 from the wallet; all 58
   returned results, so no misses to refund.
2. `finish --commit`: Trestle on every NEW number, ~$0.015 each (14 numbers = $0.21
   on 6306). Run `finish` without `--commit` first and quote the count it prints.

**Before `start`, read the record (Jeff, 2026-10-20, after a miss):** its Message
Board (probate post: decedent's FULL name, PR, heirs), notes, and the county owner of
record (`tulsa_assessor.search_assessor`, free). `start` now pulls the decedent's full
name and the known family off the board automatically (`decedent_from_board`,
`known_family_from_board`), but obituary-sourced records may have an EMPTY board
(6306's heir map lives only in `output/datasift_ready_*.csv`), so pass `--spouse` /
`--known` by hand. **Who is searched:** always the owner who died or can't be
reached, never a relative; on probate that is the DECEDENT at the property
(`--search-person ... --search-at property`), or SmartSkip returns the PR's family.
One search per property: `start` refuses a repeat (`--restart` = second charge; an
unpaid order is never billed).

**Trusts and LLCs (Jeff, 2026-10-23, standing rule):** skip one ONLY when no person's
name can be found from the trust name itself ("BAKER, BONNIE MARIE PINGREY REV TRUST"),
the record's Message Boards, or SiftMap. When a person can be named, deep prospect them
like any record: `--search-person "<name>" --search-at property` (the decedent, if they
died). The search is on the person, so it costs the same as any other.

**Message Board posts go on the PROPERTY board** (`post_property_message_board`), never
the owner's (Jeff, 2026-10-21/23); phones still live on the owner, which is where
DataSift keeps them. Reads check both boards, since probate posts sit on the owner board.
`finish --notes FILE` adds a "Research notes" section to the PDF (useful facts found on a
living owner); on a living owner (no `--decedent`) the PDF leaves out obituaries that only
share the name.

**Before `finish --commit`, read the generated `Deep_Prospecting_*.md` yourself.**
On 3316 a PDF went up calling a stranger's obituary "likely" because nobody read it.

**Obituary check (`src/obituary_check.py`), rules learned on the live runs:**
- Survivors are checked against the KNOWN family (from the filing / board /
  `--spouse` / `--known`): any known name among them = **CONFIRMED** (partial
  overlap is fine; obituaries add siblings and grandkids). Ruled out as **DIFFERENT
  PERSON** only when survivors are LISTED BY NAME and none is known family, i.e.
  the lists differ drastically. A blank or nameless survivors section ("his loving
  family and many friends") keeps the obituary in play (Jeff, 2026-10-21; the
  funeral-home text after the list is cut so a director is never read as a
  survivor). A different middle name ("Russell
  Hand Thomas" vs "Russell Wayne Thomas") = DIFFERENT PERSON. Ruled-out pages are
  hidden from the report and the PDF; the PDF shows only the confirmed obituary
  when one exists. With no known family it falls back to LIKELY and says so.
- A middle initial's period ("Darrell R. Soward") broke the name match, and the
  owner's own obituary was then misread as the SPOUSE TRAP. Fixed (6908292).
- The free web search often misses the real obituary (all 10 results unrelated on
  6306). When Claude finds it by hand, feed the page through
  `obituary_check.check(..., pages=[{url, title, text}])` and rewrite the run's
  `obituary_check.json`/`.txt` so the PDF carries the confirmed obituary.
- Stay away from people-search sites (TruePeopleSearch etc.); obituary pages,
  Find a Grave, Legacy, Echovita, assessor/deed and court pages are fine. ddgs
  backends `google`/`duckduckgo`/`brave` return nothing; only `auto` works
  (`obituary_enricher` still swallows this and finds nothing; not fixed, per Jeff).

**What `finish` writes (`src/deep_prospect_smartskip.py`):**
- Every IN-SCOPE SmartSkip number (see TRESTLE SCOPE) -> phone list with tags `SmartSkip` + dial tier
  (litigator `DO NOT CALL - Litigator Risk` REPLACES the tier) + a relationship tag
  mapped onto the EXISTING tags (Wife, Husband, Son, Daughter, Grandchild, else
  Relative; never a new one). A number two people share gets no relationship tag.
  SmartSkip's past neighbors ("Associate") are dropped.
- **Numbers already on the record are never re-upserted** (the upsert replaces the
  phone object, so it could overwrite line type or a caller's status). They only
  gain the `SmartSkip` source tag, a tier only if they never had one, and never a
  relationship tag. Verified live: 11 (3316) and 5 (6306) worked numbers unchanged.
- One PROPERTY Message Board post, `SMARTSKIP FAMILY - WHO IS WHO` (older records
  carry `SMARTSKIP FAMILY - ALL NUMBERS ON THE PHONE LIST`; both are recognised), a
  dial sheet on its own, with out-of-scope numbers marked board only: `CALL FIRST|FAMILY | name | relationship | 918-555-0101 | Dial X`.
  `--decedent` (pass it whenever the obituary/filing confirms the death, always on
  probate) labels the subject "Decedent (traced subject)" instead of "Owner".
- Research PDF -> the record's **Documents tab** (proven live) + a board line
  pointing to it. Property tags `SmartSkip Skipped` + `TrestleIQ Scored`.
- `promote` only handles records written under the OLD rule (a post headed
  `SMARTSKIP RELATIVES - NOT ON THE PHONE LIST`); none exist live.

**Trestle litigator check: proven working 2026-10-20.** The account had NEVER
carried the litigator tag, and a missing answer used to read as "not a litigator"
silently. `skip_trace_agent.score_phones` now logs `litigator check answered for N
of M` and errors on any number with no answer (4fdf5cf). Live: 9 of 9 and 14 of 14
answered, none flagged. **Tags need re-sends** on most runs (DataSift's silent
`set_phone_tags` failure); `apply_phone_tags_verified` handles it, twice on 6306.
The code still estimates Trestle at $0.015/number; Jeff thinks it may be $0.02 with
the litigator add-on (unconfirmed, check the Trestle invoice).

**After every `--commit`:** snapshot the record's phones (number, status, type,
tags) BEFORE, then read back and diff: old numbers unchanged, no duplicates, new
numbers tagged, family post + PDF present.

**2026-10-23 batch (58 records, 218 numbers scored):** read-back clean on 57 of 58.
Old numbers unchanged on all 58, 1 family post + 1 PDF line on each property board,
owner boards untouched, status unchanged. 8 records needed the automatic tag
re-send. On 2028 S Olympia Ave Trestle returned no result (no tier, no litigator
answer) for 915-837-9484, which looks like a garbled 432-837-9484; tagged
`Unknown`, left alone. SmartSkip's "Child"/"Spouse" labels map to the `Relative`
phone tag, so the board post is where who-is-who lives. 4529 E Xyler St was SOLD
before the run (PR deed Ross estate -> Soup To Nuts LLC, doc 2026091276, $62,000;
warranty deed to the Guzmans, doc 2026091707, $80,000, Assessor sales history):
check `get_parcel_sales_history` on every record in a queue before spending.

- Tests (offline, nothing billed): `tests/test_deep_prospect_smartskip.py` (54),
  `tests/test_deep_prospect_run.py` (26), `tests/test_obituary_check.py` (14),
  `tests/test_obituary_check_family.py` (14).
- Tyler's `fcre-skip-trace` plugin (company-specific to Florida Cash Real Estate)
  was installed briefly on 2026-10-16 and UNINSTALLED the same day at Jeff's
  request: its skill triggers on "skip trace" and would collide with the daily
  `skip-trace` run. The original `.plugin` file is still in Downloads.

---

### Legacy: Deceased-Owner Heir Resolution — Enformion (v4, superseded by v5 above)

The default obituary path extracts survivors/heirs from obituary text with an LLM, which can hallucinate an entire heir map (see `project_obituary_heir_hallucination` memory). The **v4 Primary Path** of the `deep-prospecting` skill replaced this with the Enformion/Endato relatives graph — grounded, nothing inferred. **v5 supersedes this**: SmartSkip now supplies the grounded relative list, so the LLM never invents an heir set, and the obituary layer only confirms relationships and supplies the DOD.

- **Module:** `src/enformion_heir.py` — reusable client: `person_search()`, `relatives_to_survivors()`, `required_signers()` (cost gate: living closest-kin `relativeLevel == "ab"` + decedent surname + DOB), `dedupe_phones()`, and `resolve_heirs_enformion(notice, parsed)` which returns `(ranked_dms, error_info)` shaped exactly like `build_heir_map()` so the rest of the pipeline is unchanged. Heir signing authority reuses `obituary_enricher.rank_decision_makers` (TN intestacy).
- **Pipeline (Step A only, 1 call/record):** `python src/main.py daily --deep-heirs`. In `obituary_enricher` Phase B, a new **Path E** runs Enformion FIRST for confirmed-deceased owners that no cheaper high-confidence path resolved (surviving co-owner on title, court-named executor). Falls through to the obituary-survivor waterfall on a miss or when creds are absent. Default (no flag, and the Apify daily Actor) keeps the old behavior — Enformion is never auto-billed.
- **Full waterfall (one record):** `python src/run_deep_prospect.py --first X --last Y --street "..." --city Knoxville --state TN --zip 37917` runs Steps A-E (decedent → required signers → per-signer search → phone dedupe → Trestle scoring) and prints a master dial sheet. Consolidates the one-off `run_brice_*` scripts.
- **Creds:** `ENFORMION_AP_NAME` / `ENFORMION_AP_PASSWORD` in `.env` + `config.py`. Billed per match ($0.10/search on the DataSift/affiliate rate the community gets; ~$0.35 public rack); misses are free. Detect API failure by HTTP status, NOT the always-present `error` object.
- **DOD conflict:** Enformion's death-index DOD can disagree with the obituary DOD (often a second household death). Surfaced via a `dod_conflict` flag in `missing_data_flags`; never silently resolved.
- **Live-run gotchas (build 1.0.32, from the 7619 Trey Oaks / James G. Key run):**
  - **Anchor with the full street line on common names.** A name + city/ZIP search returned the WRONG person as `persons[0]` (an Alabama "James B Key"); only `Addresses:[{"AddressLine1":"7619 Trey Oaks Ln","AddressLine2":"Knoxville, TN 37918"}]` pinned the exact record. `enformion_heir.person_search()` currently sends only `AddressLine2` (city/ST/ZIP), so on a common name pass the street line and confirm the match via address history + a cross-referenced relative before trusting `first_match`.
  - **`relativesSummary[].isDeceased` lags and is unreliable** — it showed the decedent, his late wife, and both long-deceased sons as "living." Trust the obituary + the person-level `dod` (the person index had a son's 2014 DOD even though the relatives-summary flag said living).
  - **The relatives graph is capped (~50) and misses married-out daughters** (different surname). Worse, `enformion_heir.required_signers()` gates on a surname match, so it DROPS married-out daughters who are required signers; the skill's shipped `scripts/enformion_person_search.py` correctly gates on `relativeType` (Son/Daughter/Child) and catches them. Always reconcile the signer set against the published obituary's survivor list, not the graph alone.
- **L3 fallback fetcher (Scrapfly ASP, build 1.0.32+):** `src/scrapfly_browser.py` (`ScrapflyBrowserClient.fetch(url)`, plus a `python src/scrapfly_browser.py <url>` CLI) clears Cloudflare/JS walls on county-record + genealogy pages (assessor & deed datalets, FindAGrave, Legacy, court info pages) that plain fetches and sandboxed agent WebFetch fail on. Reuses the `asp=True, render_js=True` core of `scrapfly_client.py` but is URL-generic. `run_deep_prospect.py --fallback-urls "<deed>,<obit>,<docket>"` pulls them inline in the same heir waterfall. **Sweet spot = county/records/genealogy portals** (e.g. recovered deed instrument + joint-owner names when the assessor datalet was blocking plain fetch). **Limits:** hardened people-search aggregators (TruePeopleSearch/FastPeopleSearch) frequently IP-ban ASP (`SHIELD_PROTECTION_FAILED`), and records a county doesn't publish online (Knox TN estate/probate cases, ROD deed images behind a paid subscription) can't be fetched at all (phone/in-person). Residential proxy via `SCRAPFLY_PROXY_POOL` (default `public_residential_pool`). The distributed skill ships a self-contained `scripts/scrapfly_fetch.py` (requests-only, no repo/SDK) for community users.
- **Deliverable = PDF (build 1.0.32+):** deep-prospecting research packs render to a branded PDF via `python src/deep_prospect_pdf.py <pack>.md` (reportlab; no new deps) so they upload cleanly into DataSift/Sift as a record attachment. The renderer keeps the heir map + master dial sheet monospaced and strips em/en dashes + non-WinAnsi glyphs to ASCII.

### Dropbox Folder Structure
```
{DROPBOX_ROOT_FOLDER}/
├── Knox/
│   ├── eviction/
│   ├── code_violation/
│   ├── divorce/
│   ├── foreclosure/
│   ├── tax_sale/
│   └── probate/
└── Blount/
    └── (same subfolders)
```

### Environment Variables
- `DROPBOX_APP_KEY` — Dropbox OAuth2 app key
- `DROPBOX_APP_SECRET` — Dropbox OAuth2 app secret
- `DROPBOX_REFRESH_TOKEN` — Dropbox offline refresh token (auto-rotates access tokens)
- `DROPBOX_POLL_INTERVAL` — seconds between polls (default 900 = 15 min)
- `DROPBOX_ROOT_FOLDER` — root folder path in Dropbox (e.g., "TN Public Notice")

### Dependencies (added to requirements.txt)
- `opencv-python-headless>=4.13.0` — image preprocessing (headless = no GUI, saves 26MB in Docker)
- `numpy>=1.26.0` — required by OpenCV
- `dropbox>=12.0.2` — Dropbox SDK (minimum for post-Jan-2026 API compatibility)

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

**Eric call-review PDF (Jeff, 2026-11-25).** `kpi-engine/call_review.py`, Windows task "Eric call
review PDF": weekdays from 8 AM (repeats every 30 min to 7 PM, plus at logon; the PC must be awake),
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

### Niche Sequential Marketing
DataSift's niche sequential system uses filter presets to guide records through SMS → Call → Mail → Deep Prospecting phases. Two preset folders: "00 Niche Sequential Marketing" (12 presets, courthouse data) and "01. Bulk Sequential Marketing" (9 presets, bulk data). All 21 presets exclude Sold status (build 1.0.23). A "Sold Property Cleanup" sequence in the Transactions folder auto-fires on "Sold" tag to change status, remove from lists, clear tasks, and clear assignee.

- **"Courthouse Data" tag:** Every record gets this tag — signals first-to-market county data (prioritized over bulk data in filter presets)
- **Lists column:** Maps `notice_type` → DataSift list name (`foreclosure` → "Foreclosure", `probate` → "Probate", `tax_sale` → "Tax Sale", `tax_delinquent` → "Tax Delinquent", `eviction` → "Eviction", `code_violation` → "Code Violation", `divorce` → "Divorce"). DataSift auto-creates lists from CSV.
- **Tags:** Courthouse Data, notice_type, county, YYYY-MM date, deceased/living, DM confidence level, has_auction, tax_delinquent, photo_import (for photo-sourced records)

### Upload Wizard (5 Steps)
1. **Setup:** Click "Upload File" sidebar → "Add Data" → dropdown "Uploading a new list not in DataSift yet" → enter list name → organization questions
2. **Tags:** Skip through (tags are in CSV column)
3. **Upload File:** Set file on `input[type="file"]`
4. **Map Columns:** Core address fields auto-map; Tags, Lists, and enrichment columns may need manual mapping
5. **Review + Finish Upload:** Click "Finish Upload" — processing happens in background

### Column Mapping Notes
- Only core address fields (Property Street, City, State, ZIP) reliably auto-map
- Tags, Lists, Estimated Value, and enrichment columns often stay unmapped in step 4
- Notes and MSL Status sometimes auto-map
- Custom fields (TN Public Notice group) require drag-and-drop mapping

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

### Login Selectors (SPA quirks, Playwright-only paths)
- Hidden checkboxes (Remember me, Terms) — click `<label>` elements, not `<input>`
- Use `wait_until="domcontentloaded"` (not `networkidle` — SPA keeps WebSocket connections open)
- Cookie validation: check for `/dashboard` or `/records` in URL (5s wait for SPA redirect)

### DataSift UI Automation Patterns

Hard-won patterns from build 1.0.22-1.0.23 (SiftMap, preset management, sequence builder). Follow these to avoid repeating past mistakes.

**Styled-Components (no native HTML controls)**
- No native `<select>` elements — all dropdowns are `[class*="Selectstyles__Select"]` containers
- `[class*="SelectValue"]` = current value display; `[class*="SelectOptionContainer"]` = dropdown options
- Multiple Select dropdowns exist per panel (Lists, Tags, Property Status) — always target the **LAST visible one**
- Use `x > 450` bounds check in all JS queries to avoid matching sidebar elements (sidebar is 0-400px)
- React state updates require native setter + event dispatch, not just `.value = ...`:
  ```js
  const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
  setter.call(input, 'new value');
  input.dispatchEvent(new Event('input', {bubbles: true}));
  input.dispatchEvent(new Event('change', {bubbles: true}));
  ```

**Panel Scrolling (Playwright scroll fails)**
- Filter panel is a scrollable `<div>`, NOT the viewport — `scroll_into_view_if_needed()` does nothing
- Use JS: `el.scrollIntoView({behavior: 'instant', block: 'center'})` instead
- Filter Presets section is at the BOTTOM of the filter panel — must scroll container down to reveal
- After scrollIntoView, element y-positions may be negative — don't filter by `y > 0` for the target element

**React DnD (Sequence Builder)**
- Cards have `draggable="false"` — Playwright's native drag won't work
- Must use slow mouse drag: `mouse.move()` → `mouse.down()` → 20 incremental steps (50ms each) → `mouse.up()`
- Add 500ms pauses between down/move/up phases
- "Add new Action +" button required for 2nd+ actions; first action uses initial drop zone
- Sidebar cards can scroll out of view when main area scrolls — scroll BOTH source and target into view before drag

**Pointer Interception (common blockers)**
- Beamer NPS survey iframe (`#npsIframeContainer`) blocks ALL pointer events globally — remove from DOM via `_dismiss_popups()`
- `RecordsFiltersstyles__RecordsFiltersSection` elements intercept clicks — use `page.evaluate()` JS click or `force=True`
- When Playwright click fails with "outside of viewport" or "intercept": switch to `page.evaluate(el => el.click())`
- SiftMap PropertyDetails panel blocks sidebar checkboxes — remove from DOM before interactions

**Preset Management Workflow**
- Flow: open filter panel → scroll to bottom → expand "Filter Presets" → expand folder → click preset → modify → Save (not Save New) → confirm overwrite
- Folder names have case variations ("00 Niche" vs "00 NICHE") — use `.toUpperCase()` comparison
- Preset names follow pattern `^\d{2}\.` (e.g., "00. Needs Skipped")
- 2 folders: "00 Niche Sequential Marketing" (12 presets), "01. Bulk Sequential Marketing" (9 presets)
- All 21 presets have Property Status "Do not include" → "Sold" (build 1.0.23)

**Sequence Builder Workflow**
- Flow: `/sequences` → Create → title + folder → drag trigger → condition → actions tab → drag actions → configure → save
- Duplicate name handling: detect error toast "different sequence title", retry with " V2" suffix
- Actions tab: navigate via "Set the Following Actions" button or URL (`/sequences/new/actions`)
- Autocomplete inputs: after each selection, `fill("")` + Escape to dismiss dropdown before next entry
- "Sold Property Cleanup" sequence exists in Transactions folder (build 1.0.23): Trigger (Property Tags Added) → Condition (Sold) → Actions (Status→Sold, Remove Lists, Clear Tasks, Clear Assignee)

**SiftMap Automation**
- Search by city (NOT county): Knox → "Knoxville, TN", Blount → "Maryville, TN"
- PropertyDetails panel auto-opens on search — remove from DOM before other interactions
- "Add Records to Account" modal: toggle OFF "Do not replace owners", add tags, dismiss dropdown by clicking heading (NOT Escape — clears tags)
- Known limitation: SiftMap filters (price, date) set values visually but don't trigger React re-query. Only sidebar-visible properties (~3-5) get added per run

**Market Finder Extraction Patterns (build 1.0.29+)**

Hard-won patterns from building `extract_market_finder.py`. The Market Finder UI differs significantly from the rest of DataSift.

- **NO HTML `<table>` element** — data table is entirely div-based: `Tablestyles__TableContainer` → `TableRow` → `TableCell` (styled-components). Searching for `<table>` or `<tr>/<td>` finds nothing.
- **PAGINATION, not infinite scroll** — table shows 20 rows per page with "1-20 of N" text and `PaginationInnerContainer` with prev/next `<button>` elements. Must click through ALL pages to get complete data. Knox County has 48 ZIPs (3 pages) and 120+ neighborhoods (7 pages).
- **State/County selection uses `InputMultiSearch`** — NOT styled-component Select dropdowns. Inputs have placeholders: `"Select States"`, `"Select Counties"`, `"Select ZIP Codes"`. Click input → type name → click dropdown result item (`[class*="Item"]:has-text("...")`).
- **ZIP/Neighborhood toggle is a styled Select dropdown** — at the top bar with `Selectstyles__SelectValue` showing current view. Check the displayed text BEFORE clicking — if already on the correct view, clicking toggles AWAY from it. Only click to switch if the displayed text doesn't match the desired view.
- **Beamer push modal (`#beamerPushModal`)** — appears on fresh login, blocks ALL pointer events. Different from the NPS survey (`#npsIframeContainer`). Both must be removed from DOM before any click interactions. Always call dismiss with `force=True` as fallback.
- **Page body scrolling required** — pagination controls are at `y=1867`, below the viewport (`clientH=824`). Must scroll `AdminPage__AdminPageBody` container down before pagination buttons are accessible.
- **Summary panel on right side** — shows county-level aggregates: Median Home Value, Homes on Market, Mo. Investor Transactions, Homes Sold Last Month, Market Rent, Gross Rental Yield, Homeownership Rate. Extract via regex on page text.

```bash
# Extract all Market Finder data for a county
python src/extract_market_finder.py --state "Tennessee" --county "Knox" -v
python src/extract_market_finder.py --state "Tennessee" --county "Knox,Blount" --headless

# Output: JSON file in output/market_finder_{state}_{county}_{timestamp}.json
```

**Per-Record Selection Pattern — no bulk "select all", ever (2026-08-13/14 incident)**

`_select_all_records()` was permanently deleted from `datasift_uploader.py`. Two live incidents on the user's real DataSift account — a silently-failed list filter causing a bulk action to select 78 unrelated existing records instead of the run's own 2, caught only because the user manually intervened — mean this codebase must never reintroduce any header/bulk/"select all" checkbox primitive. Every DataSift action that touches records now:

1. Reads the exact target records from the CSV actually being processed for this run (never a list name or filter alone — those have proven unreliable).
2. For each record: searches, requires an **exact 1-row match** (owner last name + property street number), selects only that row's own checkbox, then independently re-verifies via a fresh DOM query that exactly 1 checkbox is checked before proceeding to any action button. 0 or 2+ matches → skip that record, never guess.
3. Acts on that one record, then moves to the next. No batch selection step exists anywhere in this flow.

See `_select_single_verified_record()`, `enrich_records()`, `skip_trace_records()` in `datasift_uploader.py`. `manage-list` CLI mode is disabled — it had no source CSV to scope selection by, so there's no safe way to run it under this pattern.

**Checkbox clicks need `dispatch_event`, not `.click()`** — DataSift's row checkboxes are visually-hidden native `<input>` elements (width/height 0, opacity 0) with a custom-styled visual layered on top, same pattern as the login page's "Remember me"/Terms checkboxes. `Locator.click()` correctly refuses a 0×0 element ("outside of the viewport"); use `checkbox.dispatch_event("click")` instead to fire React's onChange directly.

**A table row IS the link** — clicking into a record's detail page is `row.click()` on the row itself (`<a class="...TableRowContainer">` wraps the whole row), not a nested `<a>` or `[class*="Owner"]` element inside it — there isn't one. The visible name text is a plain styled `<div>`.

**Export wizard is unreliable — read phone data off the record detail page instead.** `export_phone_enrichment()`'s Manage → Export wizard repeatedly failed in live testing (Filter Records panel silently not opening, multi-strategy download fallback maze). `read_record_phone_numbers()` sidesteps it entirely: search → verify exactly 1 match → open that one record → read the "PHONE NUMBERS ... EMAILS" block directly off the page. No selection, no wizard, no filter.

**`dismiss_popups()`'s JS fallback must never remove an active wizard.** Its overlay-removal selector (`[class*="ModalOverlay"]`, meant for stray notification popups) also matches DataSift's own step-wizard container — calling it mid-wizard silently deleted the wizard itself, and every step after that ran blind against whatever was actually on screen. Fixed by skipping any element containing "Next Step" or "Finish Upload" text, but be aware this is a generically-scoped selector shared by every automation flow in this file — if a future DataSift UI change adds another overlay containing those exact words, re-check this guard.

**DataSift's search index lags behind a just-completed upload.** A record can read as "not found" immediately after upload and then show up correctly, address and all, after nothing more than a page reload. `verify_uploaded_records()` retries with a hard reload before treating a miss as a real mismatch — don't remove that retry to "simplify" the function; it's covering a real, confirmed CRM behavior, not defensive over-engineering.

**Enrich toggles — SUPERSEDED 2026-09-24. Owner enrichment is now ON by default, gated PER RECORD.** The 2026-08-21 setting was Property ON / Owners OFF / Swap OFF, on the reasoning that owner enrichment replaces our contact with DataSift's owner of record — actively destructive on probate, where it swaps the PR for the *deceased* owner. That reasoning still holds; what changed is that the destructive half is now prevented structurally instead of by leaving the whole feature off.

What was established (throwaway records at properties whose true owner and mailing address were known in advance; both deleted afterwards, each with a 210-record control diff showing zero collateral change):

- **`enrich_owner=True` alone is a NO-OP.** It changed nothing even on a record with a fake owner name and a placeholder mailing address. Two earlier "owner enrichment does nothing" conclusions came from this plus testing on owner-occupied records where the correct result was also "no change" — a worthless test.
- **`replace_owner=True` is the toggle that actually writes**, and it wrote the county's exact owner (`Edward Slattery`) and exact mailing address (`Po Box 690240`).
- **On trust-held title it is ADDITIVE, not destructive**: first/last survived while `company` gained the trust name and `type` became `trust`. That is a gain — it names who must actually sign — and is never undone.

`upload_to_datasift(replace_owner=True)` is the default and is passed through to `enrich_records()`. Two protections make it monotonic ("only ever makes records BETTER" — the user's condition for enabling it):

1. **`datasift_uploader.owner_replace_eligible(row)`** excludes probate, `Owner Deceased=yes`, `Owner Alive=No`, a named decedent, deceased/PR/survivorship wording in `Owner Status`, and an explicit `Owner Overridden` flag. Read off the row already in hand — **no per-record lookups** — and `enrich_records()` makes two batched calls instead of one. Gated records still get property enrichment. Gates exactly 2 of 28 on the 2026-09-22 batch (Kim, Hopkins).
2. **`_restore_people()`** puts the petition's person back whenever the owner name changed at all, keeping the enriched mailing address, company and secondary owners. The petition names the *defendant being foreclosed on* — the person to reach — while the county may name a different co-owner (`BLEULER, SHERI & TIM ESTABROOK` vs our Timothy Estabrook). `update_owner_name(..., clear_company=False)` by default, so restoring the person does NOT strip the trust/LLC that enrichment added.

**Net effect: mailing address, trust/LLC, secondary owners and property data are gained; the owner name never changes.** Caveat worth keeping honest: DataSift's mailing address is proven right on ONE record and looked stale on one (SiftMap showed the property address for Tipton where the county says `PO BOX 195`). Better than the placeholder either way, but "accurate" is a one-sample claim.

`_read_csv_absentee_flags()` remains uncalled but is deliberately kept — still the only structural absentee detector in the codebase.

## REI Skill Library (21 Skills)

Distribution-ready Claude Co-Work skill files at `Skills for REI/improved/`. Each `.skill` is a ZIP containing `SKILL.md` + `references/` folder. Plugins (`.plugin`) also include `commands/` and `.claude-plugin/plugin.json`.

### Skill Inventory

| # | File | Division | Score | What It Does |
|---|------|----------|-------|-------------|
| 1 | `sift-market-research.skill` | Market Intel | 9.6 | Market Finder reports, zip code scoring (6 weights verified against `market_analyzer.py`), 7-sheet Excel output |
| 2 | `first-market-county-data.skill` | Market Intel | 9.7 | County clerk data extraction for all 7 notice types, FOIA templates, marketing windows |
| 3 | `buyer-prospector.skill` | Market Intel | 9.6 | Cash buyer list from 84K+ records, LLC/trust/corp research, 50-state SOS URLs |
| 4 | `real-estate-comping.skill` | Deal Analysis | 9.7 | Two-Bucket ARV, disclosure/non-disclosure routing (12 states), adjustments verified against `comp_analyzer.py`. API-first comp acquisition (Zillow /search per comp-package) with manual browsing fallback + bedroom-band dual-track rule (2026-07) |
| 5 | `rehab-estimator.skill` | Deal Analysis | 9.8 | 912-line skill, complete Repair Cheat Sheet verified against real contractor SOW, 4-tier system |
| 6 | `deal-analyzer.plugin` | Deal Analysis | 9.6 | Combined comp+rehab pipeline, MAO (75%/70% rules), multi-loan financing, exit strategy comparison. Phase 3 now routes comp acquisition API-first (comp-package contract) with the bedroom-band rule (2026-07) |
| 7 | `deep-prospecting-v5.skill` | Deal Analysis | v5 | **SmartSkip heir engine** (relatives + phones in one batch call) + mandatory obituary/web research for DOD and true relationships + Tracerfy gap-fill + Trestle tiers. ~$0.24/record, 4.9x cheaper than the retired Enformion person path. Ships the spouse-obituary trap, the unreliable-deceased-flag gotcha, and the owner-rule-on-shared-lines rule. Enformion BusinessV2 kept for entity owners only |
| 8 | `probate-property-finder.skill` | Deal Analysis | 9.7 | Property lookup for probate decedents, 3-tier search (Tax API→Executor→People search), confidence scoring |
| 9 | `phone-validator.skill` | Operations | 9.8 | Trestle API scoring, 5-tier dial priority, 3 tier strategies, litigator risk check, 4.75x connect rate |
| 10 | `sequential-presets.skill` | Operations | 9.5 | 12 niche + 9 bulk filter presets, Pendulum Theory (SMS→Call→Mail→DP), DataSift UI implementation steps |
| 11 | `sift-sequences.skill` | CRM | 9.5 | 26 TCA sequence templates (verified against `sequence_templates.py`), UI walkthrough, HOT A01-A16 chains |
| 12 | `sift-operations.plugin` | CRM | 9.3 | CRM operations encyclopedia, STABM routine, lead pipeline (9 statuses), task presets, team roles |
| 13 | `playbook-creator.skill` | Operations | 2026-08 | Three-format doc engine: Playbook, SOP (human Word doc + agent-executable `.sop.md` twin per the open Agent SOPs standard, RFC 2119 constraints, `scripts/validate_sop.py`), and Scribe-style Step Guide (zero-padded `Step 01:` action-verb headings, one capture/highlight/crop screenshot spec per step, title under 60 chars). 7-node chart limit, 5th grade reading level, Word doc output |
| 14 | `text-touch-builder.skill` | Operations | 2026-08 | Four-text-touch pre-call SMS sequence per ready-to-call record (identity check, drip, soft ask, breakup) with cold-email style copy rotation; CSV export -> stdlib script -> Add-Data re-import into Text Touch 1-4 custom fields. **Human-voice gate added 2026-08:** `AI_TELLS` refuses (not warns) any message or pool variant containing an em/en dash, a semicolon, a link, emoji, ALL CAPS, stacked exclamations, form-letter openers, or AI vocabulary; `--check-pools` audits the variants and runs on every invocation. Same list mirrored in `src/sms_agent/respond.py` so outbound touches and inbound replies sound like one person. Community-safe (no internal API) |
| 15 | `cold-call-coach.skill` | Operations | new | Pull SmrtPhone cold-call recordings, audio-model transcription with real tonality notes, grade vs the cold-calling rubric (measured reliability +/-3 pts, calibration examples, short calls on their own scale, JSON score footers), Excel workbook export. Self-contained scripts, config-driven roster |
| 16 | `lead-manager-coach.skill` | Operations | new | Same engine, lead-management rubric: 4 pillars qualification, roadblocks, no-ladder, next-action discipline. Call quality only (no CRM hygiene scoring) |
| 17 | `closer-coach.skill` | Operations | new | Same engine, closer rubric: money conversation, three-option offer stack, objection frameworks, commitment locking, negotiation timeline reports |
| 18 | `kpi-engine.skill` | Operations | new | Universal DataSift KPI reporting from the user's own account: activity-log pull (self-contained stdlib script, own JWT, no internal API), three distinct rates, lead counting incl new_lead statuses, funnel pacing (dials->correct->leads->appts->contracts), record-level detail mode, md/CSV/Excel/Slack outputs. Benchmarks shipped as tune-per-operation baselines; internal production version lives in Deal Room `_api/kpi-engine/` |
| 19 | `comp-package.skill` | Deal Analysis | new | Boundary-filtered comp package: /search API pull with 41-row-cap band partitioning, condition bucketing by price/Zestimate ratio, dual-track ARV (same-bed base + labeled reconfig upside), 3-scenario rehab, MAO math, buyer targeting, Excel deliverable spec. Community-safe (own OPENWEBNINJA_API_KEY, requests-only script) |
| 20 | `vendor-directory-builder.skill` | Operations | new | Vetted contractor/vendor directory for any market: community mining (FB in-group search, self-promoters + recommendation-thread comments), public-record verification (phone provenance, service area, rating with count, license board, BBB), geo sweep + gap analysis + niche gatekeeper layer (utility districts), Excel via bundled build_directory.py. Never-fabricate rule; also THE tool for vetting a found/AI-generated list. Community-safe (openpyxl only, fictional example data) |
| 21 | `contractor-call-sheet.skill` | Operations | new | Action layer on a finished directory: printable one-page call sheet (build_call_sheet.py, fuzzy column detection, call-first banner for cross-validated providers) + personalized first-contact texts/voicemails + the 6 vetting-call questions. Drafts only, never sends. Community-safe (openpyxl only) |

### Cross-Skill Verified Consistency

These values are identical across all skills that reference them:
- **Phone tiers:** 81-100 (Dial First), 61-80 (Dial Second), 41-60 (Dial Third), 21-40 (Dial Fourth), 0-20 (Drop)
- **Litigator risk:** Trestle's `litigator_checks` add-on is requested on every scoring call (default ON, `--no-litigator` disables). A flagged number gets `DO NOT CALL - Litigator Risk` **INSTEAD OF** its dial-tier tag, never beside it — a "Dial First" tag next to a litigator flag would still let a tier-filtered call list pull the number, which defeats the point. Applied in both `skip_trace_agent.writeback()` and `phone_validator.write_datasift_tags_csv()`.
- **Preset folders:** "00 Niche Sequential Marketing" (12 presets), "01. Bulk Sequential Marketing" (9 presets)
- **Sequence count:** 26 TCA templates across 5 folders (Lead Management 6, Acquisitions 6, Transactions 6, Deep Prospecting 4, Default 4)
- **Comp adjustments:** Bedroom $5,000, Bathroom $7,500, $/sqft $85, Age $500/yr (from `comp_analyzer.py`)
- **Financing defaults:** HML 12%, conventional 7%, 2 points, 2.5% closing (from `deal_analyzer.py`)
- **DOD sanity:** MAX_DOD_GAP_YEARS = 3 (from `obituary_enricher.py`)
- **Notice types:** 7 total (foreclosure, tax_sale, tax_delinquent, probate, eviction, code_violation, divorce)

### Key Corrections Made During Optimization (April 2026)
- **Hardcoded credentials removed** from sift-market-research (had email/password in SKILL.md)
- **Bedroom adjustment corrected** from $10K to $5K in real-estate-comping (matched to `comp_analyzer.py`)
- **HML points corrected** from 0% to 2% in deal-analyzer (matched to `deal_analyzer.py DEFAULT_HARD_MONEY_POINTS`)
- **Linux paths fixed** in sequential-presets (was `/home/ubuntu/skills/...`, now relative)
- **Preset names aligned** across 3 skills to match `niche_sequential.py` source code
- **Transfer tax labeled** as Tennessee-specific in deal-analyzer with state reference table for top 10 states
- **"Substantial renovation" defined** in real-estate-comping: kitchen + 1 bath minimum (~$15K spend)

### Skill File Structure
```
skill-name.skill (ZIP containing):
├── SKILL.md              # Main skill instructions
├── references/            # Domain knowledge files
│   ├── *.md              # Reference documents
│   └── *.pdf             # SOPs, guides
└── scripts/              # Optional automation scripts
    └── *.py / *.js

plugin-name.plugin (ZIP containing):
├── .claude-plugin/
│   └── plugin.json       # Plugin manifest
├── commands/             # Slash commands
│   └── *.md
├── skills/
│   └── skill-name/
│       ├── SKILL.md
│       └── references/
└── README.md
```

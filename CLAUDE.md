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
a test fails if the script calls any other DataSift write or any owner-board call. **Future owner: Atlas** (Jeff, 2026-12-21): when Atlas, the
data manager, is built, this check moves to him with every rule here intact (property
board only, CRM read-only except those posts, flags wait for Jeff). Not Russell, not
Micah. Until then it stays on the Monday Windows task.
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

## AI team Slack room (#ai-team, LIVE 2026-12-24)

The four agents on the Fly box (`stonebridge-ai-team`, code on branch `roma-agents` in
`C:\Users\dsong\SiftStack-agents`): **Dylan** (data manager, was Atlas), **Jodee** (research, was
Diggs, renamed 2026-12-24, not built yet), **Russell** (deals/leads), **Micah** (operations).
No people talk in #ai-team, so (Jeff 2026-12-24):

- **A message there that names nobody goes to Micah first.** He answers it or passes it to the
  agent who owns it. Every pass shows in the thread ("Passing to Dylan: ..."), and an agent can
  pass it back. Limit 6 passes (`AGENTS_MAX_HOPS`), then whoever has it answers or asks Jeff.
- **"Hey everyone"** (also "hey yall", "morning everyone", "good evening everyone", a one-letter typo
  OK) = free roll call (no AI): each agent says "<name> here, ..." from `team/roster.yaml`
  `introduction:`. Jeff wrote those intros; keep his wording.
- **Replying under any agent's post, including a scheduled job's report, in any channel** goes to
  the agent who posted it (unless the reply names another agent), and the agent gets the thread
  above the reply (Slack `conversations.replies`, free) so it knows what it posted. A later
  reply in that thread stays with the same agent. Only cost: the normal AI turn, a little bigger
  for the thread text.
- Naming an agent first ("Russell, ...") still goes straight to that agent.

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

## Incomplete / trust owners -> a person's name (Jeff's method, first run 2026-12-18)

"Fix the trust owners in <preset>" / "the incomplete records" = this method, done by hand with
Jeff on preset "P1- 00 Needs Skipped" (38 records, 22 incomplete; 20 renamed, 1 deleted on
his say, 1 special needs trust left alone). **Jeff's standing rule: when this is handed to an
AI agent (likely Atlas, the data manager), it must do EXACTLY these steps on his behalf**, and
still stop for his numbered answers. Jeff explicitly OK'd these owner-record edits; the
"never write to owner records" rule still applies to everything else.

1. Read ONLY the preset Jeff names (never sweep the account). Incomplete = owner `type` not
   `person` (trust, incomplete, single-name).
2. Name sources, in order: the trust name itself ("Smith John Rev Trust" -> John Smith; "Ttee"
   = the trustee; two people -> the first named); then the Tulsa Assessor owner of record
   (OwnerName1/2: "c/o James & Linda ...", "FBO <name>", full names for single-name records);
   then the Assessor Sales/Documents deed history (`tulsa_assessor.get_parcel_sales_history`)
   for insider transfers, e.g. a $0 quit claim from the couple into their family trust.
3. Free death check (`src/obituary_check.py`, search the mailing-address state, and read any
   Tulsa funeral-home hit, e.g. Floral Haven) on every name BEFORE the table, not after the
   edit. "No record found" is not proof of life. On 12-18 it ran after the edit and found 2 of
   17 names already dead (a trust's first-named husband who died in 2018; a widow who died in
   2024): a dead first-named person -> propose the living co-trustee/spouse; no living person
   named -> it is an heir case, say so in the table.
4. ONE numbered table, most obvious first: A one person named / B two+ people / C judgment
   call / D no person. Wait for Jeff's answers by number.
5. Edit only what he approves: `datasift_api.update_owner_name(first, last)` with the trust
   name KEPT in `company` (so type often stays "trust"); mailing address, phones, tags, status
   untouched. Back up each owner first, skip if it changed since read, read back owner AND
   property. A shared owner record (one trust, several houses) is one edit.
6. One PROPERTY Message Board post per property (also on ones checked but not changed),
   starting "OWNER NAME UPDATE <date>.": was -> now, where the name came from, and every
   spouse / co-trustee / co-owner found on the trust or deeds. Read each back.
7. No trustee anywhere: the deed picture via LOCCAT in Chrome
   (`ais-usc-tulsacounty-web.azurewebsites.net/ParcelDocuments?parcel=<acct without R>`),
   only with Jeff's yes that session. Delete only records Jeff names (confirm, then 404 read-back).

Judgment calls Jeff accepted: special needs trust = leave alone (the named person is usually
the beneficiary, not the decision maker); "Equity Trust Company Custodian FBO X" = X (a
self-directed IRA investor). The record list and backups stay out of the repo (owner data):
`output/backups/p1_trust_owner_backup_2026-12-18.json`.

## Micah (the ops agent on the Fly box `stonebridge-ai-team`): standing rules (2026-12-21)

Code: branch `roma-agents` in `C:\Users\dsong\SiftStack-agents`; step log `output/quinn_setup_log.md` there.
Deploy: `fly deploy -c fly.agents.toml --remote-only` after the selftest. No deploys, restarts or
secret changes 8 AM-7 PM weekdays unless Jeff okays it.

- **Turning a job on needs BOTH: `mode: "live"` in `team/autopilot.yaml` AND the job's id in the
  `AGENTS_SCHEDULE_ONLY` Fly secret** (plus `AGENTS_LIVE_STAGES` when it spends). The clock fires
  only jobs on that list. Missed twice: `new_hire_week` + `coaching_picks` (found 12-21 morning) and
  `lead_stabm` (live 12-16, never fired at 7:47 until added 12-21; Jeff noticed). After switching a
  job live, read the box secret back and check the job's next run.
- **A commit to `roma-agents` is not on Micah until deployed.** Before saying a Micah fix is done,
  check the box file matches (md5 of `/app/<path>` vs the repo). The 12-21 8 AM cold-call rubric fix
  sat undeployed until 12-21 afternoon.
- **The box KPI copy (`kpi-engine/pull_kpis.py` in roma-agents) must match main's.** Micah's KPI
  keeper tries GitHub (main's copy) first and builds the post on the box when GitHub refuses; as of
  12-21 its health reads `"via": "box"`, so the BOX copy is what posts. Change main, copy the file
  to roma-agents, then deploy, or the post does not change.
- **Diego's calls are left out of the KPI post's call numbers while a cold caller (Frank) is on the
  team** (Jeff 12-21): `calls_left_out` in `pull_kpis.py`. Details in `docs/claude/kpi.md`.

## Every program-made message board post is SIGNED (Jeff, 2026-12-21, standing rule)

Every post goes out under one CRM user's API key, so a program's note looked like a person wrote it.
**Any message board post (property or owner) that a person did not type starts with "<name> here,"
on its own first line:** an agent on Micah's box signs as itself (Atlas, Diggs, Russell, Micah; a
box job with no agent = Micah); anything run on this PC or by Claude in a session signs "Claude here,".
- Built once, in `src/board_sign.py`, called by every CRM connection that writes a board
  (`datasift_api._request`, `datasift_api_upload.Api.call`, `sms_agent/crm_standalone`). The box
  worker sets the agent per task (`agents/worker.py run_task`); a released script gets
  `AGENTS_BOARD_SIGNER`. Never hand-write the signature into a post, and never add a new CRM client
  that posts to a board without calling `board_sign.sign_request` / `strip_response`.
- Board READS come back with our signature taken off (kept in `signed_by`), so every "is my post
  already there?" check compares bare text and an old unsigned post still counts. People's posts are
  never changed; only our names (Claude, Micah, Atlas, Diggs, Russell, Quinn) are stripped.
- Left out on purpose: the dialer's note box (`src/dialer/sift.py`): a caller types those.
- Old posts are not re-signed. Tests: `agents/selftest_boardsign.py` (roma-agents).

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

From Call coaching (docs/claude/datasift.md, "Tulsa call coaching"):

> **NOTHING IS TRANSCRIBED UNLESS THE USER NAMES THE CALLS; EVERY TRANSCRIBED CALL IS
> SCORED** (Diego, 2026-10-26, enforced in code).

From Probate (docs/claude/probate.md): "SmartSkip: one order, paid from the balance, never the card (2026-11-02)" and "Never deep prospect a record whose number was ever Primary (Jeff, 2026-12-10)" are hard rules; read those subsections before any SmartSkip order or deep prospect.

Deep prospecting Trestle scope (Jeff, 2026-12-18; details in docs/claude/ty-upstream.md, "Trestle scope"): a living owner scores only the owner + spouse, BUT when the owner is alive or not verified and none of the owner + spouse numbers is Dial First/Second (and the record has no Dial First/Second from any other source), `deep_prospect_run.py finish` automatically scores close family too: parents, children, siblings, never in-laws or catch-all relatives. The property board post and the PDF say "CLOSE FAMILY ADDED" and why, and the owner's own numbers are never removed. It came from Jeffrey Whitewater. On 12-18 it was back-applied to Whitewater, Thang Lian Khup, Mitchell Hauke, Michael Monroe, Rebecca Harris and Claude Slayton (40 numbers, about $0.60). Wanda Figueroa had no close-family numbers to score. **Extended 2026-12-21 (Jeff):** a Dial First/Second number callers marked **Wrong or Dead** counts as no number, so when every one of them goes bad, close family is scored the same way; and a relative aged **100+** is never scored (likely dead; `--score` still forces one in). **The re-check is AUTOMATIC: Jeff's standing yes (2026-12-21) covers this one Trestle spend without asking.** Limits: living or not-verified owners of deep-prospected records only (the run folders, never an account sweep), only when every Dial First/Second on the record is marked Wrong or Dead, close family only (parents, children, siblings; never in-laws, catch-all relatives, research-ruled-out people or anyone 100+), ~$0.015 a number, only numbers never scored before (old scores are read off the board post). `python src/deep_prospect_run.py recheck` (dry run) / `--commit`; Windows task "Deep prospect family re-check daily" (`tools/register_dp_family_recheck_task.ps1`) runs `recheck --scheduled` from SiftStack-deepprospect once a day, one write attempt per record per day, two in all, and a toast when family is added. Results in `output/deep_prospect/family_recheck.json`. First live run 2026-12-21: 6 records, 44 numbers, ~$0.65, every board read back. **Jeff: this job moves to Diggs (skip trace / Trestle agent) when Diggs is built; the Windows task is the stopgap until then.** Tests: `tests/test_dp_family_recheck.py`.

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

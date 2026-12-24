# Ops tools reference: Buyer Finder, TinStar, Assignee Slack Alerts (moved out of CLAUDE.md)

Moved word for word from CLAUDE.md on 2026-12-24 so it stops loading into every session. New dated notes for this topic go here.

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


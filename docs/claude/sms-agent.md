# SMS agent reference (moved out of CLAUDE.md)

Moved word for word from CLAUDE.md on 2026-12-09 so it stops loading into every session. New dated status notes for this topic go here, not in CLAUDE.md.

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

## Tulsa Text Touches + SMS Agent for Diego (2026-10-02/03, IN PROGRESS)

**Goal (Jeff):** Ty's two-way SMS agent (`src/sms_agent/`) texts FTM records the
four text touches automatically, weekdays only, signed Diego from Diego's 3
smrtPhone numbers, and tags Diego in Slack `#SMS` whenever someone replies.
Runs on Jeff's PC (no Fly), with no Anthropic key. **Proceed with caution:
nothing has been texted by the agent yet.** Rollout order: dry run on real
FTM records -> one canary text to Jeff's phone -> day-1 cap ~5 -> raise.

**Text Touch fields (done 2026-10-02).** Text Touch 1-4 custom fields (text,
property) in a new `Misc.` group; written to all 78 FTM records (02 Ready to
Call + Call Attempts 1-3) and read back. They are now REFERENCE ONLY: the agent
writes its own copy, and that copy matches the fields word for word (312 of
312), because both use the same pools, the same md5 seed
(`street|owner_full`) and the same `7**i` selection. Keep the pools in sync:
the named "Hi there!" Touch 1 variant was removed from BOTH the skill and
`knowledge/touches.py`. `touches.fix_ordinals()` lowercases "103Rd" -> "103rd"
(DataSift title-cases streets; Ty's agent had no fix).

**Fork switches (all default OFF, so Ty's behaviour is unchanged upstream):**

| Env | What it does |
|---|---|
| `SMS_AGENT_STOP_ON_ANY_REPLY=1` | Any reply stops every queued + future touch to THAT number and posts to Slack tagging Diego. **Every reply posts (Jeff 2026-11-16; was once per number)**; a later one from the same number opens "Another reply from this number". The same text read twice by the log poll is deduped by content and never posts twice. Numbers on no record still never post. **Revised 2026-10-07 (Jeff): the record's OTHER numbers stop only when the reply settles the owner**: an unmistakable yes (`classify.is_unmistakable_yes`, the WHOLE reply must be yes/sure/that's me/that's my house; "yes but who is this?" and a bare "no" do not count), not interested, a positive reply, or a sensitive one. The first three also mark the replying number CORRECT in DataSift. Anything unclear ("what's your scam?", "who is this", a realtor's name) stops only the replying line; the others keep their touches until someone marks a number Correct, which the send-time check already enforces. The #SMS post tells Diego to verify and mark Correct. STOP/opt-out and wrong number stop only that number, as since 2026-10-03. Note: with no Anthropic key the classifier falls back to keywords, so most real replies land as OTHER 0.30; the strict yes check is a rule, not the model, for that reason. |
| `SMS_AGENT_SEND_TIME_PHONE_CHECK=1` | Fresh DataSift re-read right before each send: status not DNC/WRONG/DEAD, Dial First/Second, not a known landline. The build runs once a morning and sends trickle all day, so a number marked Wrong at 10am would otherwise get the 2pm text. Unreadable = hold. |
| `SMS_AGENT_REPLY_CHECK_MAX_AGE=10` | Fail closed: no send unless the smrtPhone log poll succeeded within N minutes, and the poll now runs BEFORE the outbox drains. Without webhooks the poll is the only way a reply is seen, and upstream kept sending when it failed. |
| `SMS_AGENT_CAMPAIGN_SOURCES` | `Title|share|deep;...`. Ty's sources are hard-coded with HIS preset titles ("FTM - 02 ...", "Adriana - Actively Prospecting"); ours are "FTM- 02 ...". |
| `SMS_AGENT_SLACK_FALLBACK=0` | Never fall back to `SLACK_WEBHOOK_URL` (the KPI channel). **Slack posts are NOT gated by DRY_RUN.** |
| `SMS_AGENT_CORRECT_NUMBER_FIRST=1` | **Only a number marked CORRECT AND set as the owner's `primary_phone` narrows the record (Jeff 2026-10-29).** Correct-but-not-primary means he is unsure, or it is a relative's/associate's correct number, so every other textable number keeps getting touches. A number marked CORRECT + primary is the only one the record is texted on (any tier; landline/VoIP/do-not-call = no text, never a fallback). No text at all if we already spoke on it: each board note pairs with the answered call just before it (30 min); a talk note on that call, or an answered call with no voicemail note that day, = spoken. smrtPhone logs voicemails as "answered", so the note decides. "vms" = voicemails; one "left vms" covers a whole dialing run. Build + send time. |
| `SMS_AGENT_DNC_TRY_OTHER_NUMBERS=1` | DataSift's do-not-call flag belongs to one NUMBER, not the owner. Upstream drops the whole record when the preset search row's phone is flagged; this skips that number and uses the record's best other number (whose flag is invisible in the API, Ty's accepted risk). A Correct number that is visibly flagged is NOT texted (neither upstream nor here); the record gets one board note saying why (`seed.post_skip_notes`, once per record ever, nothing under DRY_RUN), unless we already spoke with them. |
| `SMS_AGENT_NUMBER_HEALTH_CHECK=1` | `number_health.py`: a sending number flagged by more than `SMS_AGENT_NUMBER_HEALTH_MAX_FLAGS` (default 1) of AT&T / T-Mobile / Verizon on its latest NumberVerifier day is refused by `sender_pool.available()` (so `assign()` routes new threads elsewhere and the worker holds its sends). Unreadable, unmonitored, or data older than 4 days = HOLD. One #SMS alert per number per day. The public x-apikey API has NO flag fields; flags come from the dashboard's AppSync `getDates` (rows `flags: "att,tmo,vz"`), reached by signing in with `NUMBERVERIFIER_EMAIL`/`_PASSWORD` over Cognito USER_SRP_AUTH (password flow disabled on their client), stdlib only. The account id needs `listAccounts` paged with an owner filter: scan-then-filter, so page 1 is often empty. Internal API, can change. Cached 1h. |
| `SMS_AGENT_NO_RECORD_OPT_OUT_TAG=1` | Jeff, 2026-10-19: an opt-out (STOP, hostile reply, "leave me alone") blocks THAT NUMBER only: suppressed, smrtPhone do-not-text, phone status DNC/WRONG_DNC, note on the record. The record is never tagged `Do Not Market`, and a soft or bereaved reply no longer tags it `Mail Only` either (Jeff tags Mail Only himself). Upstream tags the whole record, which shut out the owner on 12308 N 107th East Pl after a stranger's wrong-number STOP). The 4 records tagged before this were left as they are (Jeff: "don't bother"). Test: `tests/test_sms_opt_out_number_only.py`. |
| `SMS_AGENT_IGNORE_DNC_FLAG=1` | Jeff, 2026-10-05 (supersedes the do-not-call handling above): DataSift's do-not-call registry flag is ignored entirely. Phone STATUS DNC / CORRECT_DNC / WRONG_DNC / WRONG / DEAD and the litigator tag still always block, at build and send time. |
| `SMS_AGENT_TEXT_ALL_BEST=1` | Every qualifying number on a record is texted (Dial First/Second, textable line, good status), best first, not just one. Expanded rows go back on the front of the build queue so caps, touch history and holds apply per number. A record with a Correct number still gets only that number. 2026-10-05 FTM book: 69 records -> 118 numbers. |
| `SMS_AGENT_FOLLOWUPS_FIRST=1` | Jeff, 2026-10-05: records already in the sequence get their next touch before anyone new gets touch 1 (`campaign.build` pass zero). Since 2026-10-09 that pass also gives touch 1 to a never-texted good number on the record (see "every good number gets 4 touches" below). Without it the per-source shares cut 6 of 23 due owners out of touch 2. |
| (always on) No Answer never trumps Correct | Jeff, 2026-10-05: a no-answer call disposition overwrites a CORRECT phone status in DataSift. `seed.correct_phones` replays `owner.phone.status.updated` from the activity log, so a number that went CORRECT -> NO_ANSWER still counts as Correct; WRONG/DEAD/DNC still override. |
| (always on) one number per record | Jeff, 2026-10-05: every phone on one record is texted from the SAME smrtPhone number. `seed.schedule()` reuses the number already texting any of the record's phones (`store.record_from_number`), else the one picked earlier in the batch. Before this, 534 E Pine Pl got three texts from three numbers within 13 seconds. |
| (always on) relative's name on a relative's number | Jeff, 2026-10-05: a number tagged Wife/Husband/Son/Daughter/Grandchild/Relative is greeted by THAT person's first name (`seed.relation_addressee`): a spouse from the record's `secondary_owners`, else a board note ("wife's name is Linda", "Linda (wife)"); none found = no-name greeting, never the primary owner's name. |
| `SMS_AGENT_ONE_NUMBER_PER_DAY=1` | Jeff, 2026-10-06: every NEW record that day starts on one number, the cleanest (fewest NumberVerifier carrier flags, then fewest sends in 7 days; a pulled or unreadable number is never picked), chosen at the first build and kept all day (`sender_pool.daily_number`). Callers dial from the number that texted, so the owner recognises it. Every later touch to a record goes out from its touch-1 number REGARDLESS of that number's health later (`store.record_texted_from` -> `available(committed=True)` skips the flag check; cap and pacing still apply). That day's number gets `SMS_AGENT_DAILY_NUMBER_CAP` (default 50) instead of the 25 per-number cap. |
| `SMS_AGENT_MIN_GAP=300` | Jeff, 2026-10-07: 5 minutes between texts from one number (default 600). With one number per day, 10 minutes stretched 34 new records to ~6 hours. |
| (always on) highest touch first | Jeff, 2026-10-07: `seed.reschedule_held` lays the day out touch 4, then 3, 2, 1 (ties keep queue order), matching how he calls (most attempts first), so each group has its texts before he reaches it. |
| (always on) a time-zone deferral waits alone | 2026-10-07: a text deferred to the recipient's own 8am (a 714/775 number opens at 10am Central) no longer starts its number's rest, so it doesn't hold every text behind it on a one-number day. That is what made the 10/7 batch start at 10:00. The worker still enforces the real gap between sends. |
| (always on) never overlap, never repeat | Jeff, 2026-10-09, after two workers sent 11 numbers the same text twice on 10/8. `work` takes an OS file lock (`instance_lock.py`), so a second worker exits. A row goes queued -> `sending` in one statement before the send (`store.claim_outbox`); a row left in `sending` by a dead worker is marked failed on the next start, never resent. The exact same text is never sent to the same number twice (`store.already_sent_text`). `windows_task.ps1` stops any leftover worker before starting, and every worker stops itself at 7 PM Central (`worker._stop_time`), so none carries yesterday's `.env` into today. Tests: `tests/test_sms_no_double_send.py`. |
| Source flag `continue` | `Title|share|deep|continue` in `SMS_AGENT_CAMPAIGN_SOURCES`: finish sequences already started from that source (touch N yesterday -> N+1 today), start nobody new. Jeff's rule: everyone advances one touch a day; new starts only where he has not said to hold them. A misspelled flag is refused, not ignored. |
| (always on) every good number gets 4 touches | Jeff, 2026-10-09: a Dial First/Second number that has never been texted gets touch 1 even when its record is already mid-sequence (the 10/5 "no new number mid-sequence" rule is gone). Exception: the 32 numbers already skipped that way on 10/9 are left alone ("no need to go back and fix it"); they are saved in the outbox DB `meta` key `untexted_good_numbers_2026_10_09` (`campaign.untexted_snapshot`). |
| (always on) delivery check | Jeff, 2026-10-09: "sent" only means smrtPhone accepted it. Every reconcile pass (5 min) `delivery.py` reads `delivery_status`/`delivery_code` off smrtPhone's SMS log (the log only returns columns that are asked for, which is why nothing saw them before), stores each undelivered text once in `delivery_failures`, posts them to #SMS (kind `delivery`, always posted), flags a wording blocked as spam (30007) 3+ times in 7 days, and puts 30005/30006 numbers on the do-not-text list. A blocked touch still counts as sent: Jeff chose not to resend it. The touch 3 wording "Hey {first}! I hope I'm not being a bother. I'm interested in {addr} ... Would a short call work?" was retired 10/9 (16 of 19 blocked 30007, while "Can I give you a quick call?" delivered 15 of 15, so the word "call" is not the trigger; it was the only touch with no sender name) then restored 10/12 with "This is {sender}." added and blocked 30007 on 2 of 2 sends that morning, so Jeff RETIRED IT FOR GOOD ("stop using it"). Do not bring it back in any form; it is out of the agent pool and both text-touch-builder copies. The delivery check also reads texts sent BY HAND from smrtPhone (e.g. the 10/9 "Totally understandable..." block), so a failure there is not necessarily the agent's. Check-ins report delivered vs undelivered, never just sent. |
| (always on) unreachable numbers | Jeff, 2026-10-12: a number with 2+ carrier 30003 failures ("phone unreachable") stops getting TEXTS (agent's local do-not-text list, queued texts cancelled) and its record gets ONE Message Board note: texts are not going through, calling is NOT affected. Never DataSift do-not-call: Jeff keeps calling these. One 30003 alone is not enough (the phone may just be off). `delivery.stop_unreachable()`; test `tests/test_sms_unreachable_stop.py`. |
| (always on) a relative's clear reply narrows their numbers | Jeff, 2026-12-11: on a deep-prospect record, a clear reply (yes / not interested / interested, `MARK_CORRECT_INTENTS`) to a text that used the person's own first name marks that number CORRECT (as before) AND sets that person's OTHER SmartSkip numbers WRONG on this record (DNC -> WRONG_DNC), adds them to the do-not-text list and posts one Message Board note. A number SmartSkip also lists under another family member is left alone (named in the note), and so is one already Correct/Wrong/Dead or the owner's primary phone. "Who is this?", a no-name text, a dead holder or a non-DP record change nothing. `engine._narrow_dp_person`, `dp_numbers.person_only_numbers`; test `tests/test_sms_dp_narrow.py`. |
| (always on) only a real send is sticky | Jeff, 2026-10-12: a phone or record is pinned to a sending number only once that number has ACTUALLY texted it (`sends` table: `store.phone_sent_from`, `store.record_from_number`). A conversation row is written at staging time, so before this a batch staged and never sent (Ready to Call 10/8, paused) came back on 10/12 with all 91 touch 1s on ...1187, which had been carrier-flagged in between. On 10/12 those 91 were hand-split across ...1187 and ...7981 (with ...0140 at its cap) so every Ready to Call touch 1 went out that day; that spread was a one-day call, not a rule. Test `tests/test_sms_sticky_number.py`. |
| `SMS_AGENT_NEW_START_MAX_FLAGS=0` | Jeff, 2026-10-12: touch 1 (a new record) only starts on a number with at most this many NumberVerifier carrier flags. 0 = only a fully clean number, and if none is clean nobody new starts that day (follow-ups still go, on their own number). -1 (default) = old behaviour. On 10/12 only ...0140 was clean (...1187 Verizon, ...7981 AT&T). |
| `SMS_AGENT_TOUCH_SOURCE=fields` | Send the Text Touch field verbatim (blank = hold). Built and tested but NOT used: pool mode matches the fields exactly. |
| Source flag `newnums` + `SMS_AGENT_DP_RUNS_DIR` | Jeff, 2026-10-26: deep-prospected records (`09 DP R2C`, `10-13 DP Call Attempt 1-4`). Texts ONLY the record's NEW SmartSkip Dial First/Second numbers, each from touch 1, same four touches as FTM; the old numbers that forced the deep prospect are never texted. `dp_numbers.py` decides "new": `SmartSkip` phone tag AND no Tracerfy/DataSift/Pre-existing tag AND in the record's own SmartSkip export (run folder `<DP_RUNS_DIR>/<addr>/state.json` + `smartskip_export.csv`, matched by property uuid) AND not texted, called, added, skip traced or given a status BEFORE the run's `started` date. **The `SmartSkip` tag alone proves nothing**: the deep prospect tags old numbers SmartSkip re-returns too, and numbers from traces older than the source tags carry no source tag at all (17248 S 91st East Ave). No run folder = record held. Copy: owner touches when the SmartSkip person is an owner of record (primary or secondary), heir touches (`touches.HEIR_POOLS`, never mentions a death) for anyone else, greeted by their own first name from the export. A record an OLD number settled (`record_replied`), or whose only Correct number is old, is held unless in `SMS_AGENT_DP_ALLOW_RECORDS`; single old numbers Jeff clears go in `SMS_AGENT_DP_ALLOW_NUMBERS`. Tests: `tests/test_sms_dp_restart.py`. |
| `SMS_AGENT_DP_SPREAD_NUMBERS=1` | Jeff, 2026-10-26: DP touch 1s split across every healthy, clean number (least loaded first, same gates as the day's number), not the old FTM number; each record then stays on its number for all four touches (`store.record_from_number(rec, phones=new numbers)`). |
| `SMS_AGENT_ROUND_ON` (default 0) | **Tier 2 Texter (Jeff named it 11-16; code module `round2.py`, env `SMS_AGENT_ROUND_*`), BUILT 2026-11-13. ON in `.env` since 11-16 with `SMS_AGENT_ROUND_START=2026-11-23` (Jeff: start next Monday); nothing runs before that date.** Its own agent in name only: same outbox, numbers, caps and reply handling as the SMS agent, so no double sends. Its #SMS posts start "Tier 2 Texter", and a reply to touch 5-10 is labelled "Replying to Tier 2 Texter, touch N". Records still uncontacted (NOT leads) after their 5 call attempts, and after the DP week when there was one, get touches 5-10 every other weekday (Jeff 11-16: one weekday skipped between texts, weekends not counted, so Fri -> Tue; the 6th lands exactly 2 weeks after the 1st; was Mon/Wed/Fri) (`round2.py`). Opt-in is the status `SMS_AGENT_ROUND_STATUS` (default "Tier 2 SMS Prospecting") via the preset `SMS_AGENT_ROUND_PRESET`; the code double-checks every record. It must still have the status, read live. Held if a reply settled the record (`record_replied`), we talked to them on any number not since marked Wrong/Dead, or it is still in a DP call preset. A record with SmartSkip numbers but no run folder IS still texted (Jeff 11-13); those numbers just get no name. A wrong-number or STOP reply stops only that number (Jeff 10-07). Old AND new numbers after the DP week. A number never gets the round if its touch 4 promised "last text", or went out before `SMS_AGENT_ROUND_TOUCH4_AFTER` (default 2026-11-14, so the 133-number backlog stays out, including the old numbers of records already deep prospected). Round texts are laid out after touches 1-4 each day. Every touch 1-4 number rule still applies (`seed.build`). Counted by the stored `seed_touch_N` intent, not wording. The first `SMS_AGENT_ROUND_HELD_DAYS` (default 2) round days stage HELD and are released by hand (`cli.py release --touch 5..10`); **Jeff set it to 0 on 11-16: setting the status is the only step, nothing is released by hand.** A daily #SMS review lists held records + reason, records that look eligible but lack the status, and records that finished the round. The worker re-checks status/reply/talk before each send (`round2.still_ok`). Preview: `cli.py tier2 [--date]` (`round` still works). Tests: `tests/test_sms_round.py`. Wording is DRAFT (`touches.ROUND_*`, mirrored in the text-touch-builder skill) until Jeff approves it. |
| `SMS_AGENT_TOUCH4_V2` (default 0) | Touch 4 wording with no "last text from me" promise (`touches.TOUCH4_V2`, heir too), needed before the Tier 2 round. DRAFT, OFF until Jeff approves; touch 4 is live. |
| (always on) never a silent cap | Jeff, 2026-10-26: #SMS alert when the morning build hits the pool cap (with records left unvetted), when a number's queued texts for today exceed its cap (`scheduler._warn_number_caps`, at queue time), and once per number per day when the worker holds a send for "daily cap". Jeff makes the call; never just let texts roll silently. |
| (always on) never name a dead person | Jeff, 2026-10-26, after two DP texts said "Hi Bonnie" to her daughter's numbers (4527 W Madison Pl; Bonnie died 01/07/2026). A name goes in a text ONLY when we are confident that person is alive, else the no-name wording. `dp_numbers.person_for` gives a number SmartSkip lists under several people to a LIVING holder (the dead subject's row often comes first); `is_dead` = SmartSkip `Deceased` true OR "<First ... Last> died" in the run's `state.json` basis; a number only the decedent holds is still texted with no name and heir copy (Jeff 10/27: a death only ever removes the NAME, never the text); any first name shared with a decedent on the record gets no name, and a namesake relative gets heir copy. `seed.dead_name` guards every text, FTM too: a record tagged deceased/obituary never greets its owner by name. Same day, 2719 S 80th E Ave: the run's summary said the owner was "believed LIVING" while its `obituary_check.json` said "LIKELY THE OWNER'S OBITUARY", and she had died. **The obituary check outranks the summary**: the owner is named only when its verdict is NO OBITUARY FOUND, DIFFERENT PERSON, UNRELATED or OWNER IS A SURVIVOR; POSSIBLE, PROBABLE, LIKELY, CONFIRMED or a missing check means no owner name, but the owner's own numbers are still texted (owner copy, no name; Jeff 10/27, 11516 E 179th St N: holding them was never his rule) (`dp_numbers._owner_maybe_dead`, `run["owner_dead"]`). When sources disagree about a death, assume dead. **Then the real cause surfaced: the PROPERTY MESSAGE BOARD said "Decedent: Carolyn J. Gray | Died: 6/9/2026" and nothing read it.** `death_check.py` now gates EVERY greeting (FTM and DP): a first name is allowed only if no source on the record ties it to a death - both Message Boards (read directly; the activity log drops system posts), record notes and tags, the activity log, and for DP the summary, DP report, research notes, obituary check and SmartSkip flags. A death sentence bans every candidate first name in it (survivor lists excepted); "owner deceased" with no name bans the owner; deep prospect template text is stripped first; ANY unreadable source = no name at all. Verified on all 60 DP records: every known decedent banned, zero unreadable. **Exception (Jeff 2026-10-28): a dead person's name is fine when it is also the living heir's name** (`dp_numbers.heir_namesake_ok`): only on that heir's own number with no dead person listed on it, only when every dead namesake is the confirmed-dead subject (SmartSkip flag or "<name> died"; an obituary check that merely failed to clear the owner does NOT count), and only with a DIFFERENT last name, because SmartSkip lists the decedent again as a "Relative" under her own full name (2719 S 80th E Ave: Carolyn Gray) and a maiden name inside the decedent's full name ("Bonnie Marie Pingrey Baker") also blocks it. Unreadable record = still no name. On the 60 DP records at build time it changed exactly one person: James Parker at 118 W Norman St (owner James Hoffmeister died). Tests: `tests/test_sms_dp_restart.py` sections 12-14. |

Set in `.env` (gitignored): `SMS_AGENT_SLACK_WEBHOOK` (#SMS),
`SMS_AGENT_HANDOFF_SLACK_ID=U0BDZ4DS1B4`, `SMS_AGENT_HANDOFF_NAME=Diego`,
`SMS_AGENT_SLACK_FALLBACK=0`. Test post to #SMS tagging Diego landed 2026-10-03.

**Bugs found in Ty's agent on this account, all fixed:**
- **The agent had no CRM at all here**: it looks for Ty's Deal Room checkout or
  `REISIFT_API_KEY`. `config.REISIFT_API_KEY` now falls back to `DATASIFT_API_KEY`.
- **5-digit Tulsa house numbers read as zip codes**: `respond.validate` blocks any
  5-digit run, so 15 of 78 FTM owners ("16547 E 2nd Pl") would have been
  silently held forever. `seed.build` now passes the record's street as
  `allowed_address`; a stray zip elsewhere is still blocked.

**Phone rules (Jeff), enforced at build AND send time:** mobile always; UNKNOWN
line type only at Dial First/Second; known LANDLINE/VOIP never; Dial Third,
Fourth, Drop and untagged never (a litigator flag carries no tier, so it is out
too); status DNC, CORRECT_DNC, WRONG_DNC, WRONG, DEAD never. Measured on all 78
FTM records: 158 of 507 phones qualify, 72 of 78 records have one. One number
per record per touch (Dial First > Second, then mobile > unknown).

**smrtPhone:** the API key SENDS only (verified with the no-send `/sms/send`
check); it cannot read messages, so replies come from the web-session log
(`smrtphone_state.json`, same session as the KPI engine, expires ~Oct 31). When it
expires the fail-closed switch holds every send and alerts #SMS. 3 numbers are
routed to Diego (`cli.py numbers --refresh --dry-run`), 25/day each.
Jeff is adding them to the newly approved A2P campaign (approved 2026-10-02).

**Tests:** `python tests/test_sms_agent_tulsa.py` (offline, stubbed). All
pass: the stale "a different record still rotates" check (outdated since
ONE_NUMBER_PER_DAY, 10-07) was removed 2026-11-16 on Jeff's ask. `cli.py selftest` run on this PC fails 23 checks on UNMODIFIED
code too (it picks up the live `.env` fork switches, plus the Eastern-time
window tests and no `fastapi`). Judge a change by diffing the FAIL list before
and after (`git stash`), not by the count.

**Gotcha hit twice this session:** a `\b` regex written through a bash heredoc
lands as a literal backspace byte and silently matches nothing. Write regex
files with the Write tool, or build the string with `chr(92)`, and assert on
known inputs.

**Daily number-health post (Jeff, 2026-11-18).** The cold caller (Ericson Legaspi, Slack `U0CHDMMLQ3F`) has no NumberVerifier login, so `src/sms_agent/number_health_post.py` posts every monitored number's carrier flags to #team-communication at 9 AM, tagging him and Diego (`NUMBER_HEALTH_TAG_SLACK_IDS`, webhook `NUMBER_HEALTH_SLACK_WEBHOOK`). Numbers still on yesterday's check are marked, and an "Updated" post follows when today's check lands; checks stop at 7 PM. If NumberVerifier stays unreadable until 11 AM, one note says so. Windows task "Number health post" runs every day (not weekdays only) at 9:00, then hourly (Jeff: 15 min was overkill), plus at logon, unlock and wake; a run within 55 min of the last check does nothing. State: `output/number_health_post_state.json`; log: `logs/number_health_post.log`. Test: `python tests/test_number_health_post.py`.

**No "a local buyer" in text touches (Jeff, 2026-10-28).** Removed from the heir touches and the "who is this?" replies (the heir touch 1 carrying it was spam-blocked 2 of 2; the standard owner texts never used it and performed well). The touch 2 "just floating my last text back up" was blocked 3 of 3 on 10/27 and is reworded. Old wordings live in `touches.RETIRED`, which only feeds the touch history so already-sent texts still count as their touch; never send from it. The AI reply prompt (`respond.py`, `knowledge/playbook.md`) may still say "a local buyer" if a model is ever connected.

**NO DAILY TEXT CAP (Jeff, 2026-10-14; he has corrected this repeatedly).** `SMS_AGENT_CAMPAIGN_DAILY_CAP=0` (= every text that is due, up to pool capacity). Never set it to 50 or any other number, never describe the run as "capped at 50", and never pass `--limit` to `campaign` unless Jeff asks. Everyone due a touch gets it the same day. The only limits are the per-number carrier-safety caps (`SMS_AGENT_DAILY_CAP` / `SMS_AGENT_DAILY_NUMBER_CAP`, both 70); if those would cut anyone off, tell Jeff the count instead of dropping people. On 10/14 the batch was exactly 50 because 50 texts were due (an uncapped audit found nobody due and not queued); that was a coincidence, not a cap.

**Status (2026-12-08): cold caller role VACANT. Eric Legaspi is no longer on the team.** Everything below that names Eric is history. Removed: Eric's Slack id `U0CHDMMLQ3F` from `SMS_AGENT_HANDOFF_SLACK_ID` and `NUMBER_HEALTH_TAG_SLACK_IDS` (Diego only); `SMS_AGENT_FORCE_SENDER_NAME` Eric -> Diego (still one name on every text); his entry in `config/sms_senders.json`; the call-review task is now "Cold caller call review PDF", DISABLED. Both `.env` files (main + SiftStack-agents) were changed; backups `*.bak_pre_eric_removal_20261208`. All 9 smrtPhone numbers route to Diego (checked with `cli.py numbers --refresh --dry-run`). **When the next caller is hired:** add their Slack id to the two tag settings, their DataSift uuid + name to `sms_senders.json` (date-gated if there is an onboarding week), set `SMS_AGENT_FORCE_SENDER_NAME`, set `COLD_CALLER_UUID` + `COLD_CALLER_NAME` in `.env` for the call review (main b0cdaba; delete `kpi-engine/reports/call_review_last.txt` in SiftStack-kpi-main, then enable the task), and route their smrtPhone numbers.

**Status (2026-11-18): Eric tagged on reply alerts; flagged numbers only if we must.**
- **Pool rule (Jeff):** a number with ANY NumberVerifier carrier flag goes into `SMRTPHONE_NUMBERS` only when the clean numbers cannot carry the day's due texts. So ...1187 (AT&T flag) stayed out after 11-16. The planned 11-17 restore was only a written note, and nothing acted on it.
  - On 11-18 the pool was ...0140 + ...7981. ...0140 showed 2 flags but only sent follow-ups, which always go from a record's touch-1 number. That day was 61 texts.
  - One of the two new numbers (...6446) carries an AT&T flag. Check this rule with Jeff before adding it on 11-23.
- **Reply alerts** in #SMS tag Diego AND Eric (`U0CHDMMLQ3F`) on every reply, live from 11-18 (see the 11-16 block). The worker was restarted that morning to load it. The "Eric Slack ID reminder" task was deleted.
- **Daily number-health post** to #team-communication for Ericson and Diego: see the "Daily number-health post" paragraph in this section.

**Status (2026-11-16): Priority 1 call presets added; Eric Legaspi onboarding.**
- **Sources:** `P1- 02 Ready to Call` and `P1- 03` to `P1- 06 Call Attempt 4` (`|deep`, same drill as FTM) are at the FRONT of `SMS_AGENT_CAMPAIGN_SOURCES`, so P1 touch 1s queue before DP. `07 Prep for DP` / `08 Send to DP` are never sources (Jeff).
- **Launch day:** 60 touch 1s (20 P1 records / 40 texts, 8 DP R2C records / 20 texts).
  - 11-16 only: sent from ...0140 + ...7981, with ...1187 pulled from `SMRTPHONE_NUMBERS` (it stays out, see the 11-18 pool rule).
  - The queue was hand re-laid so the two numbers ALTERNATED record by record. Each number kept its own 5-minute gap, and every phone on a record stayed on one number. Jeff: that moves through the records faster than one number per day. Whether to make that the default is still open.
  - To re-lay a live queue: stop the worker, update BOTH `outbox.from_number`/`not_before` AND `conversations.from_number` (the worker sends from the conversation's number first), then restart via the task.
- **New numbers:** 2 bought 11-16 (one fully clean). Neither is used until Mon 11-23, when both go in.
- **Eric Legaspi**, new cold caller (assigned_to `b3923cfc-...`). He is NOT on Diego's smrtPhone login (Jeff 2026-11-24 corrected an earlier note that said he was).
  - Onboarding week: his records are signed Diego.
  - From Mon 11-23: signed **Eric**, date-gated in gitignored `config/sms_senders.json`. A value may be `{"name": "Eric", "from": "YYYY-MM-DD"}`, and `config.senders()` maps it to "" before that date, so the fallback (`SMS_AGENT_SENDER_NAME`) signs and the API user lookup cannot fill it in early. A thread switching from Diego to Eric mid-sequence is fine (Jeff).
  - Reply alerts in #SMS tag Diego AND Eric on every reply (Jeff, 2026-11-18: nothing else about the post changes). `SMS_AGENT_HANDOFF_SLACK_ID` takes a comma list (`config.handoff_mention()`); Eric is `U0CHDMMLQ3F`.
- **Fixed:** `seed._resolve_sender` no longer signs a text with a raw user uuid when the export's assignee is an unmapped uuid.

**Status (2026-10-26): DP texting LIVE.** The 5 DP presets were added to `SMS_AGENT_CAMPAIGN_SOURCES` with `|deep|newnums`. Launch day: 55 records in `09 DP R2C` -> 102 touch 1s split 33/34/35 across ...0140/...1187/...7981 (all 0 carrier flags 10/25), 0 FTM due. 15 records untextable (new numbers only Dial Third or worse / landline, or none new). Two silent bugs fixed the same day: (1) with no cap, `take()`'s quota was the source's ROW count while `taken` counts TEXTS, so records with several good numbers ended the loop early (12 of 55 never looked at; FTM had the same latent bug) - uncapped is now unlimited; (2) the scheduler cut the plan at pool capacity with no message - now alerts (see "never a silent cap"). Before a new DP launch, run the plan on a COPY of the outbox DB (`daily_number` writes the day's number to `meta`) and simulate the next morning to prove touch 2 follows.

**Status (2026-10-12): LIVE again, Ready to Call restored** (Jeff's yes, full, no `|continue`) at the front of `SMS_AGENT_CAMPAIGN_SOURCES` as `FTM- 02 Ready to Call|0.5|deep`. Its touch 1s go out only from the clean number (see `SMS_AGENT_NEW_START_MAX_FLAGS`). The morning build had already run with Ready to Call off, so the day's guard row (`notifications` phone `YYYYMMDD`, kind `campaign_run`) was deleted and the task restarted to build again; that is the way to force a second build in one day.

**Status (2026-10-09): PAUSED by Jeff.** On 10/8 two workers overlapped and 11 numbers got the same
text twice (fixed, see "never overlap, never repeat"). The task "SMS agent weekdays" is DISABLED
and nothing sends until Jeff says resume (`Enable-ScheduledTask` then `Start-ScheduledTask`).
Ready to Call is out of `SMS_AGENT_CAMPAIGN_SOURCES` until Mon 10/12, when calls and texts start
together; restore it in full (no `|continue`) only on Jeff's yes. Daily rule (Jeff): touch N
yesterday -> N+1 today; never texted -> touch 1 unless he holds that group.

**STANDING RULE (Jeff, 2026-10-29): the agent runs every weekday from 8 AM, or
from the first moment the PC is awake/used after 8 AM, unless Jeff explicitly
says not to (pause = `Disable-ScheduledTask`, nothing else).** Never leave it
off, never wait to be asked. Windows task "SMS agent weekdays" fires
`src/sms_agent/windows_task.ps1` at 8:00 and every 15 min until 7 PM
(Mon-Fri), at logon, on unlock and on wake (Power-Troubleshooter event 1).
The script is a seconds-long idempotent check: weekday 8-19 and no worker
started today -> stop any older worker, start one detached via WMI (outside
the task's job object), note it in `logs/sms_agent_task.log`. Why: on 10/29
the PC woke at 8:34, yesterday's worker (asleep since 6:50 PM) stopped itself,
and the old single 8 AM run was used up with no worker started. If a session
finds no worker on a weekday between 8 and 7, start the task
(`Start-ScheduledTask "SMS agent weekdays"`) and say so.

**Status (2026-10-07): LIVE.** Windows task "SMS agent weekdays" starts
`cli.py work --loop` at 8:00 (it only sends while the PC is awake,
and a sleeping PC also delays reply alerts, nothing is lost). Moving it to the
cloud (~$5-7/mo on Fly) was declined for now. 10/7: 50 queued, 47 sent,
3 cancelled by a household reply; replies came from 6 numbers on 5 records
(one yes, one realtor/price, one "what's your scam?", one unclear, two wrong
numbers). Number ...7981 carried 1 of 3 carrier spam flags that day.

**Open:** no AI model is connected for sorting replies, so nearly every reply
lands as OTHER 0.30 and Diego reads them all; connecting one is a small
per-reply cost, Jeff's call. Parked ideas, not to build unprompted: text touch
N on the day of call attempt N; Slack thread per replying number (needs a
Slack app, the webhook cannot thread).


## Realtor text blast from 918-921-7981 (Jeff, 2026-12-16)

One text about a possible listing to agents at Tulsa low-fee brokerages. These people are not in
DataSift; the list lives in `output/realtor_blast/` (gitignored: names and phones never go in git)
and in the `realtor_blast` table of the SMS agent database. Code: `src/sms_agent/realtor_blast.py`.

- **921-7981 is its own "Realtor" pool** in `SMRTPHONE_NUMBERS` (box `sms.env` and PC `.env`); Diego's
  seller pool is the other 5. The fallback pool never offers a reserved pool's number
  (`SMS_AGENT_RESERVED_POOLS`, default `realtor`). About 500 seller threads already on 7981 keep it
  (sticky): their follow-ups still go out from 7981.
- **Cap 50 a day on 7981, counting every text it sends** (seller follow-ups included), rechecked before
  each text; whoever is not reached rolls to the next day (`day <= N`).
- **Wordings are Jeff's** (`<SMS_AGENT_DATA_DIR>/realtor_blast/wordings.txt`, blocks separated by `---`,
  `{first}` = first name). Nothing sends while the file is empty or holds a placeholder.
- **Replies:** `engine.handle_inbound` hands a reply from a texted agent to `realtor_blast.handle_reply`
  before any CRM lookup. Never an automatic answer. STOP / wrong number is suppressed + smrtPhone
  do-not-text; everything else posts to #SMS (webhook, not the Micah bot) tagging Jeff
  (`SMS_AGENT_REALTOR_SLACK_ID`).
- **Who is on the list:** OREC roster agents at a LOCAL branch of Platinum, Epique, HomeSmart, Realty
  ONE Group Dreamers, eXp (Tulsa branches), Fathom (Tulsa), JPAR Reliance. Numbers only when marked
  cell/mobile or of unclear type (never office/main, the office number, or one shared by 3+ agents).
  Epique's license is statewide, so an Epique agent counts as local only with a 918/539 number.
  Built by `output/realtor_blast/build_sheet.py` from `output/realtor_blast/phones/`.
- **Phone sources that worked:** HomeSmart agent finder feed (virtusmart `franchise/agents/search`),
  Epique directory feed (`epiquerealty.com/api-site/agent/search/condition`, carries the license
  number). **Blocked or none:** realtor.com (429 block page 12-16), eXp (reCAPTCHA), Platinum, Realty
  ONE Group, Fathom (no public roster found). Homes.com numbers are call-tracking proxies: never use.
- **On the box:** `python -m agents.sms_run realtor_blast load --sheet ... | stage --day N | status`;
  the send runs detached: `setsid nohup python -m agents.sms_run realtor_blast send --day N --confirm
  > /data/sms_agent/logs/realtor_blast.log 2>&1 &`. Undo the pool change: restore
  `/data/sms_agent/sms.env.before-realtor-1216` (PC: `output/env.before-realtor-1216`).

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


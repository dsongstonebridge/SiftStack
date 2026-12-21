# Tulsa KPI engine reference (moved out of CLAUDE.md)

Moved word for word from CLAUDE.md on 2026-12-09 so it stops loading into every session. New dated status notes for this topic go here, not in CLAUDE.md.

## Micah's pace check-ins: Frank's 10 AM-8 PM day (Jeff, 2026-12-21)

Jeff: Frank (Francisco) calls 10 AM to 8 PM Central with an hour of breaks in there, so the
200-dial floor is spread over 9 hours of calling. Micah's noon and 4 PM "pace check" had worked
it back over Ty's 9 AM-6 PM day, so at noon it wanted ~67 and called him behind. Now
(`src/agents/kpi_checkins.py` on `roma-agents`, the box code): about 22 dials an hour from
10 AM, so noon = ~44, 4 PM = ~133, the full 200 by 7 PM (the break hour is slack). The 8 PM
wrap is unchanged (it checks the full 200). Settings on the box if his hours change:
`AGENTS_KPI_CALLING_HOURS` (default "10:00-20:00") and `AGENTS_KPI_BREAK_MINUTES` (default 60).

## Diego's calls left out of the call numbers (Jeff, 2026-12-21)

Jeff: Diego is the lead manager and almost never cold calls, so his calls muddy the cold-call
stats while a cold caller like Frank is on the team. `DEFAULT_BENCHMARKS["calls_left_out"] =
["Diego Hoemann"]` in `kpi-engine/pull_kpis.py` (main e6530b7, box copy roma-agents 60dc550).
- Out: every call he makes or answers, from dials, dial hours, voicemails, reached,
  conversations, talk time, records reached out to, contact rate, and the call-log cross-check
  (DataSift and smrtPhone counts alike).
- Still in: his Correct marks, the leads he sets, missed callbacks. His BY CALLER line reads
  "Diego Hoemann: calls not counted (lead manager) · N correct marked · N leads".
- Team goals now scale with Frank alone (conversations goal 10 -> 5, leads 4-6 -> 2-3 on a day).
- 12-18 re-built: dials 152 -> 147, dial hours 11h03 -> 8h19, conversations 19 -> 17, talk time
  1h02 -> 23m, no cross-check warning.
- Empty the list to count him again (ask Jeff if the team is ever without a cold caller).
- Not changed: Micah's box checks (`kpi_alarms`, `daily_capture`) still list `callers: [Diego, Jeff]`.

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


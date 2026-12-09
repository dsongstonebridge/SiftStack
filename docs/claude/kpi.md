# Tulsa KPI engine reference (moved out of CLAUDE.md)

Moved word for word from CLAUDE.md on 2026-12-09 so it stops loading into every session. New dated status notes for this topic go here, not in CLAUDE.md.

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

**What presses the button: Windows task "KPI posts 630 PM weekdays"** on Jeff's PC, at
**6:30 PM** (Jeff wants 6:30, not 6:31), no end date. It runs
`kpi-engine/trigger_kpi_post.ps1`: `gh workflow run kpi-posts.yml`, Friday = `both`,
otherwise `daily`. **It never wakes the PC** (Jeff, 2026-10-05: wait until he opens it).
Triggers: 6:30 PM weekdays, logon, unlock, wake from sleep, and every 15 minutes all day,
so a missed day posts within minutes of the PC being in use, **for the day that was missed**
(passed as `date`), never as "today". On-time runs leave `date` blank, exactly like pressing
the button. The workflow passes that date to the sheet bot as `KPI_AS_OF`, so a Friday post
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

**After-hours activity + the next-morning check (Jeff, 2026-11-03).** Activity counts on the day it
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
  Conversations + brief pickups = Reached; 2 min+ is separate. Leads = any lead status incl.
  New Lead; Qualified = Cold/Warm/Hot. Follow-up tasks = tasks with "follow" in the title.
- **Audit line (2026-10-02):** every post lists `smrtPhone calls over 2 min not counted:
  time + reason` (or "none") so a miss surfaces the same night. Also a ⚠️ line when
  smrtPhone outbound calls differ from DataSift dials. If smrtPhone login fails the post
  says "DataSift only".
- Known cosmetic gap: the report file's Daily trend table does not subtract an excluded
  (admin) user's markings, so its Correct can read 1 higher than the total. The total and
  the Slack post are right.

**Testing locally** (Jeff's PC reaches DataSift and smrtPhone directly; skip `--slack`
unless Jeff says post): `python kpi-engine/pull_kpis.py --from 2026-09-30 --to 2026-09-30`.
Sep 30 is the regression day: Dials 142, VM 84, Reached 28 = 6 + 3 + 19, Conversations 10,
brief 18, 2 min+ 0, Talk 14m37s, Correct 12, Wrong 26, Dead 27, Leads 0, NI 4, Follow-ups 7.

**smrtPhone session expires ~Oct 31, 2026:** run `kpi-engine\smrtphone_login.bat`, then paste
`kpi-engine\reports\SMRTPHONE_STATE_paste_me.txt` into the `SMRTPHONE_STATE` GitHub secret.

**Never commit:** `.env`, `kpi-bot/.env`, `kpi-bot/service_account.json`,
`smrtphone_state.json`, `kpi-engine/manual_calls.csv`, `kpi-engine/reports/`.


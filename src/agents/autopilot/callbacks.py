"""The morning callback list (Ty, 2026-11-15: "setting up any other workflow that a person would be
executing and trying our best to get it autonomous"). The lesson it automates: "The lead manager's
day starts by clearing the queue: every missed call, voicemail and text message in the dialer
inboxes is called back and processed before any task preset."

Read only: it posts one list to the pipeline channel and changes nothing in DataSift, so it is
useful in plan mode from its first morning.

The window opens at the end of the last business day's hours (Friday evening, on a Monday) and
closes now. On the list: an owner who called in and reached nobody, left a voicemail or texted in,
and whom nobody has called or texted back since. Each owner is looked up once, for the house and
who it is assigned to. A quiet morning posts nothing.

The calls and texts come from the brain's shared copy of the account log (activity.py), refreshed
here first: an owner call or text is filed under the OWNER, which is why the house is looked up.
Smarter Contact replies are not in DataSift's log; the texting agent answers and escalates those.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from . import activity

INBOUND = ("owner.call.missed", "owner.call.received", "owner.sms.received")
REPLIES = ("owner.call.made", "owner.sms.sent")

# STONEBRIDGE (Jeff, 2026-12-07: "they don't check each record's activity log for the ones we actually
# have called back"). Three stage options, all off by default so Ty's account reads exactly as before:
#   answered_check  an inbound call smrtPhone logs as `owner.call.received` (duration always empty) and,
#                   when someone picks up, a second `owner.call.answered` with the SAME call uuid. Without
#                   this, every answered inbound call read as missed (16505 W 19th Pl S, Fri: 8 minute talk).
#                   One call is also counted once (received + missed was "2 missed calls"; a number on three
#                   owners was three lines).
#   texts: false    inbound texts are left off: the SMS agent already posts every reply to #SMS for Diego/Eric.
#   record_check    each owner still on the list has its record's OWN log read live. It is dropped when, after
#                   the last inbound, a person called out, a person texted (the SMS agent's sends carry no
#                   user and do not count), or a person wrote a note (the SMS agent's own notes do not count).
#                   The account copy alone missed notes entirely and counted the agent's touch texts as a reply.
MACHINE_NOTES = ("sms reply from", "positive sms reply", "sms sensitive reply", "sms: ", "sms opt-out",
                 "texts to ", "sms agent", "sheriff sale")


def window_start(now: datetime, tz: str, hours: tuple, days) -> datetime:
    """The end of the last business day's hours before `now`."""
    zone = ZoneInfo(tz)
    d = now.astimezone(zone).date()
    for _ in range(8):
        d -= timedelta(days=1)
        if d.weekday() in set(days):
            return datetime(d.year, d.month, d.day, int(hours[1]) // 60, int(hours[1]) % 60, tzinfo=zone)
    return now - timedelta(days=1)


def waiting(since: datetime, now: datetime, answered_check: bool = False, texts: bool = True,
            replies: bool = True) -> dict:
    """owner uuid -> the inbound calls and texts nobody has answered since, oldest first."""
    types = INBOUND if texts else tuple(t for t in INBOUND if t != "owner.sms.received")
    picked_up, seen = set(), set()
    if answered_check:
        for e in activity.events(("owner.call.answered",), since=since, until=now):
            d = e.get("data") or {}
            if d.get("direction") == "inbound" and d.get("call"):
                picked_up.add(d["call"])
    out: dict[str, list] = {}
    for e in activity.events(types, since=since, until=now):
        d = e.get("data") or {}
        if d.get("direction") == "outbound":
            continue
        if e["event_type"] == "owner.call.received" and int(d.get("duration") or 0) > 0:
            continue                          # an inbound call somebody picked up
        if answered_check:
            if d.get("call") and d["call"] in picked_up:
                continue                      # picked up: the answer is its own event on the same call
            key = d.get("call") or (e["event_type"], d.get("number"), e.get("at"))
            if key in seen:
                continue                      # one call: received + missed, or filed under several owners
            seen.add(key)
        out.setdefault(e["resource"], []).append(e)
    if not replies:
        return out
    for owner, evs in list(out.items()):
        last_in = max(x["when"] for x in evs)
        back = activity.events(REPLIES, resource=owner, since=last_in, until=now)
        if any((x.get("data") or {}).get("direction") != "inbound" for x in back):
            del out[owner]                    # somebody already called or texted back
    return out


def _note_text(e: dict) -> str:
    p = e.get("payload") or {}
    m = p.get("message") if "message" in p else p.get("note", "")
    if isinstance(m, dict):
        m = m.get("text") or m.get("message") or m.get("body") or ""
    return str(m or "")


def handled_on_record(crm, prop_uuid: str, last_in: datetime) -> str:
    """Why a waiting owner is not waiting, read off the record's own log; "" when nobody has followed up."""
    for e in crm.record_logs(prop_uuid, pages=2):
        at = activity.parse_ts(e.get("timestamp") or "")
        if not at or at < last_in:
            continue
        et = e.get("event_type") or ""
        p = e.get("payload") or {}
        if et.startswith("owner.call."):
            c = p.get("call") or {}
            inbound = (c.get("direction") or "").lower().startswith("in")
            if et == "owner.call.made" and not inbound:
                return "called back"
            if et == "owner.call.answered" and inbound:
                return "picked up"
        elif et == "owner.sms.sent":
            if (p.get("sms") or {}).get("user"):
                return "texted back"          # sent by a person; the SMS agent's sends carry no user
        elif et in ("property.message.added", "owner.message.added"):
            if "@" in str(e.get("author") or "") and not _note_text(e).strip().lower().startswith(MACHINE_NOTES):
                return "note"
    return ""


PARKED_TAG = "portfolio secondary"


def pick_house(crm, rows: list) -> dict:
    """The house we actually work, for an owner who holds several (Jeff, 2026-12-28).

    The search lists an owner's houses in any order. Taking rows[0] put a parked Portfolio Secondary
    house in the Slack line for a four-house owner (a parked house listed first, the one the caller works last),
    so no assignee showed and Frank was not named. The house with a lead status wins; failing that,
    one with an assignee and not tagged Portfolio Secondary; failing that, the first, as before."""
    if not rows:
        return {}
    if len(rows) == 1:
        return crm.record(rows[0]["uuid"]) or {}
    withstatus = [r for r in rows if r.get("status")]
    if withstatus:
        return crm.record(withstatus[0]["uuid"]) or {}
    recs = [crm.record(r["uuid"]) or {} for r in rows[:5]]
    def parked(x):
        return any(PARKED_TAG == str((t.get("title") or t.get("name")) if isinstance(t, dict) else t).strip().lower()
                   for t in (x.get("tags") or []))
    for x in recs:
        if x.get("assigned_to") and not parked(x):
            return x
    for x in recs:
        if not parked(x):
            return x
    return recs[0]


def handled_anywhere(crm, rows: list, main_uuid: str, last_in: datetime) -> str:
    """handled_on_record over every house the owner holds, the house we work first: a callback note
    is written on that house, not on the one the search happened to list first."""
    ids = [main_uuid] + [r["uuid"] for r in rows[:5] if r.get("uuid") and r["uuid"] != main_uuid]
    for u in ids:
        why = handled_on_record(crm, u, last_in)
        if why:
            return why
    return ""


def describe(evs: list, tz: str) -> str:
    """"missed call 7:42pm", "2 texts, last 8:05am", "voicemail 6:10pm and a text 7:00am"."""
    zone = ZoneInfo(tz)

    def at(e) -> str:
        return e["when"].astimezone(zone).strftime("%I:%M%p").lstrip("0").lower()

    def what(e) -> str:
        if e["event_type"] == "owner.sms.received":
            return "text"
        return "voicemail" if (e.get("data") or {}).get("recording") else "missed call"

    kinds: dict[str, list] = {}
    for e in evs:
        kinds.setdefault(what(e), []).append(e)
    parts = []
    for k, es in kinds.items():
        last = max(es, key=lambda x: x["when"])
        parts.append(("%s %s" % (k, at(last))) if len(es) == 1 else ("%d %ss, last %s" % (len(es), k, at(last))))
    return " and ".join(parts)


def run_callbacks(ctx) -> None:
    st = ctx.stage
    if st.get("sync", True):
        for group in ("calls", "texts"):
            try:
                activity.sync(ctx.crm, group, now=ctx.now, max_calls=int(st.get("sync_calls", 60)))
            except Exception as exc:  # noqa: BLE001  (a stale copy still says who is waiting)
                ctx.out.problem("could not refresh the %s log before the callback list (%s)" % (group, str(exc)[:80]))
    tz = ctx.policy.tz
    since = window_start(ctx.now, tz, ctx.policy.hours, ctx.policy.days)
    record_check = bool(st.get("record_check", False))
    todo = waiting(since, ctx.now, answered_check=bool(st.get("answered_check", False)),
                   texts=bool(st.get("texts", True)), replies=not record_check)
    houses: dict[str, dict] = {}
    if record_check:
        unread = {}
        for owner, evs in sorted(todo.items(), key=lambda kv: min(x["when"] for x in kv[1]))[:int(st.get("check_owners", 60))]:
            try:
                rows = ctx.crm.owner_records(owner, cap=5)
                rec = pick_house(ctx.crm, rows)
                houses[owner] = rec
                if rec and handled_anywhere(ctx.crm, rows, rec.get("uuid") or rows[0]["uuid"], max(x["when"] for x in evs)):
                    del todo[owner]
                elif not rec:
                    unread[owner] = evs
            except Exception as exc:  # noqa: BLE001
                ctx.out.problem("could not read a waiting owner's record log (%s)" % str(exc)[:80])
                unread[owner] = evs
        if unread:                            # no record to read: the account copy decides, as before
            still = waiting(since, ctx.now, answered_check=bool(st.get("answered_check", False)),
                            texts=bool(st.get("texts", True)))
            for owner in unread:
                if owner not in still:
                    todo.pop(owner, None)
    ctx.out.found = len(todo)
    if not todo:
        return                                # a quiet morning: no head, so nothing posts
    try:
        names = {u.get("uuid"): (u.get("first_name") or u.get("name") or "") for u in ctx.crm.users() or []}
    except Exception:  # noqa: BLE001
        names = {}
    lines = []
    order = sorted(todo.items(), key=lambda kv: min(x["when"] for x in kv[1]))
    for owner, evs in order[:int(st.get("max_owners", 25))]:
        where, who = "an owner with no house on file", ""
        try:
            if owner in houses:
                rec = houses[owner]
            else:
                rows = ctx.crm.owner_records(owner, cap=5)
                rec = pick_house(ctx.crm, rows)
            if rec:
                a = rec.get("address") or {}
                where = ", ".join(p for p in (a.get("street"), a.get("city")) if p) or where
                who = names.get(rec.get("assigned_to") or "", "")
        except Exception as exc:  # noqa: BLE001
            ctx.out.problem("could not look up the house for a waiting owner (%s)" % str(exc)[:80])
        lines.append("%s: %s%s" % (where, describe(evs, tz), (", " + who) if who else ""))
    loc = since.astimezone(ZoneInfo(tz))
    since_txt = "%s %d%s" % (loc.strftime("%A"), loc.hour % 12 or 12, "pm" if loc.hour >= 12 else "am")
    n = len(todo)
    ctx.out.head = "Call back first: %d owner%s reached out since %s and nobody has answered yet." % (
        n, "" if n == 1 else "s", since_txt)
    for ln in lines:
        ctx.out.line(ln)
    if n > len(lines):
        ctx.out.line("and %d more" % (n - len(lines)))

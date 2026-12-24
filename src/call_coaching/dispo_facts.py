"""dispo_facts.py: what the caller set in DataSift right after one call, for the rubric's CRM Dispo.

Jeff (2026-12-23) added a CRM Dispo category to the cold call rubric (and the relative call rubric):
the record the caller leaves behind is graded, not only the call. The grader only reads a transcript,
so this module reads the facts and hands them over as plain text. It is READ ONLY: the owner, the
owner's records, and each record's own history. Nothing is written.

The window is the one SiftStack's call-coaching/dispo_check.py uses: from five minutes before the call
(a caller often types the first note while it rings) to two hours after it ends, or the next dial on
the owner, whichever comes first. Only changes a PERSON made count (sequence and system rows are left
out: the sequence that fires on a status is not the caller's work).

What it reports, per the rubric's four checks:
  1. lead status changes in the window (old -> new, when);
  2. the called number's phone status (changed in the window, or as it stands) and whether it is Primary;
  3. who held the record when the status changed, and when the lead manager was assigned;
  4. the board notes written in the window, each in its latest version (an edited note is one note).
The grader applies the rubric's rules to these facts and to what was said on the call.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

WINDOW = timedelta(hours=2)
LEAD_IN = timedelta(minutes=5)
NOTE_CAP = 1500
MAX_RECORDS = 6


def _ts(s) -> datetime | None:
    try:
        return datetime.strptime(str(s).replace("T", " ")[:19], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def _digits(n) -> str:
    return re.sub(r"\D", "", str(n or ""))[-10:]


def _phone(d: str) -> str:
    return "(%s) %s-%s" % (d[:3], d[3:6], d[6:]) if len(d) == 10 else (d or "the called number")


def _words(s) -> str:
    return " ".join(re.sub(r"[_\-]+", " ", str(s or "")).split()).title() or "None"


def _name(u) -> str:
    u = u if isinstance(u, dict) else {}
    return " ".join(x for x in (u.get("first_name"), u.get("last_name")) if x) or "nobody"


def _person(e: dict) -> bool:
    return str(e.get("author") or "") not in ("", "system") and str(e.get("source") or "") not in (
        "sequence", "bulk", "auto-update", "data-enriching", "system", "import")


def _assigned_users(e: dict) -> tuple[str, str]:
    """(from, to) names of a property.assigned row. DataSift logs the users as [old, new]."""
    users = ((e.get("payload") or {}).get("property") or {}).get("user") or []
    if isinstance(users, list) and users:
        return (_name(users[0]) if len(users) > 1 else "nobody"), _name(users[-1])
    return "", ""


_PROGRAM_NOTE = re.compile(r"^\s*(?:(?:Claude|Micah|Dylan|Atlas|Jodee|Diggs|Russell|Quinn) here,|Lead notes from the call\b)")


def _program_note(text: str) -> bool:
    """A post our programs made (signed "<name> here," since 12-21, or the automatic lead notes, which
    were unsigned before that). The caller's own note is the one CRM Dispo grades (Jeff 2026-12-23)."""
    return bool(_PROGRAM_NOTE.match(text or ""))


def _notes(rows: list[dict]) -> list[str]:
    """Board notes in the window, each in its latest version. An edit names the version it replaced
    by its time, so the chain is followed and only each note's last text is kept."""
    posts: list[list[str]] = []
    for e in rows:
        p = e.get("payload") or {}
        if e.get("event_type") == "property.message.added":
            posts.append([str(e.get("timestamp") or "")[:19], str(p.get("message") or "")])
        elif e.get("event_type") == "property.message.updated":
            mo = p.get("message_obj") or {}
            stamps = list(mo.get("updated") or []) + ["", ""]
            old_t, new_t = str(stamps[0]).replace("T", " ")[:19], str(stamps[1]).replace("T", " ")[:19]
            text = str((mo.get("message") or [""])[-1] or "")
            prev = next((x for x in posts if x[0] == old_t), None)
            if prev:
                prev[0], prev[1] = new_t, text
            else:
                posts.append([new_t, text])
    return [t for _, t in posts if t.strip()]


def facts(crm, owner_uuid: str, call_uuid: str = "", call_at: datetime | None = None, number: str = "",
          tz: str = "America/Chicago", now: datetime | None = None) -> str:
    """The CRM FACTS block for one call, or "" when the call cannot be found on the owner's records."""
    zone = ZoneInfo(tz)

    def hm(t: datetime) -> str:
        return t.astimezone(zone).strftime("%I:%M %p").lstrip("0")

    if not owner_uuid:
        return ""
    records = [r for r in (crm.owner_records(owner_uuid, cap=MAX_RECORDS) or []) if r.get("uuid")][:MAX_RECORDS]
    if not records:
        return ""
    logs = {r["uuid"]: sorted(crm.record_logs(r["uuid"], pages=3) or [], key=lambda e: str(e.get("timestamp") or ""))
            for r in records}
    # The call: by its id, else the answered call closest to the time we were given.
    answered = [e for rs in logs.values() for e in rs if e.get("event_type") == "owner.call.answered"]
    hit = [e for e in answered if call_uuid and str(((e.get("payload") or {}).get("call") or {}).get("uuid") or "") == str(call_uuid)]
    if not hit and call_at is not None:
        near = [e for e in answered if _ts(e.get("timestamp")) and abs((_ts(e["timestamp"]) - call_at).total_seconds()) < 900]
        hit = sorted(near, key=lambda e: abs((_ts(e["timestamp"]) - call_at).total_seconds()))[:1]
    if not hit:
        return ""
    call = (hit[0].get("payload") or {}).get("call") or {}
    end = _ts(hit[0].get("timestamp"))
    start = _ts(call.get("created")) or end
    dialed = _digits(call.get("destination_number")) or _digits(number)
    open_at, close_at = start - LEAD_IN, end + WINDOW
    later = [_ts(e.get("timestamp")) for rs in logs.values() for e in rs
             if e.get("event_type") == "owner.call.made" and _ts(e.get("timestamp")) and _ts(e.get("timestamp")) > end]
    if later:
        close_at = min(close_at, min(later))
    now = now or datetime.now(timezone.utc)

    def window(rs):
        return [e for e in rs if _ts(e.get("timestamp")) and open_at <= _ts(e["timestamp"]) <= close_at and _person(e)]

    out = ["CRM FACTS (read from DataSift for this call; what the caller set after it)",
           "Call: %s to %s, number %s." % (hm(start), hm(end), _phone(dialed))]
    if now < end + WINDOW:
        out.append("Read %d minutes after the call, before the 2-hour window closed: a change made later is not seen."
                   % max(0, int((now - end).total_seconds() // 60)))

    # 2. phone status of the called number (owner level: the same on every record)
    owner = crm.owner(owner_uuid) or {}
    phones = {_digits(p.get("number")): p for p in (owner.get("phones") or []) if isinstance(p, dict)}
    all_rows = sorted({id(e): e for rs in logs.values() for e in window(rs)}.values(), key=lambda e: str(e.get("timestamp")))
    marks = [e for e in all_rows if e.get("event_type") == "owner.phone.status.updated"
             and _digits(((e.get("payload") or {}).get("owner") or {}).get("phone")) == dialed]
    prim = [e for e in all_rows if e.get("event_type") == "owner.updated"
            and "primary_phone" in ((e.get("payload") or {}).get("owner") or {})]
    status_now = str((phones.get(dialed) or {}).get("status") or "unknown")
    primary_now = _digits(owner.get("primary_phone")) == dialed
    if marks:
        old, new = (list(((marks[-1].get("payload") or {}).get("owner") or {}).get("status") or []) + [None, None])[:2]
        out.append("Phone %s: marked %s -> %s at %s. Now: %s." % (_phone(dialed), _words(old), _words(new),
                                                                   hm(_ts(marks[-1]["timestamp"])), _words(status_now)))
    else:
        out.append("Phone %s: not marked after the call. Now: %s." % (_phone(dialed), _words(status_now)))
    if prim:
        pv = (list(((prim[-1].get("payload") or {}).get("owner") or {}).get("primary_phone") or []) + [None, None])[:2]
        out.append("Primary phone changed %s -> %s at %s. The called number is %sPrimary now." % (
            _phone(_digits(pv[0])) if pv[0] else "none", _phone(_digits(pv[1])) if pv[1] else "none",
            hm(_ts(prim[-1]["timestamp"])), "" if primary_now else "NOT "))
    else:
        out.append("The called number is %sPrimary." % ("" if primary_now else "NOT "))

    # 1, 3 and 4 are per record: the records with work done on them in the window, else the first.
    worked = [r for r in records if any(e.get("event_type", "").startswith("property.") for e in window(logs[r["uuid"]]))]
    for r in (worked or records[:1]):
        rows = window(logs[r["uuid"]])
        addr = r.get("address") if isinstance(r.get("address"), dict) else {}
        out.append("")
        out.append("Record: %s" % (", ".join(x for x in (addr.get("street"), addr.get("city")) if x) or r["uuid"]))
        status = [e for e in rows if e.get("event_type") == "property.status.updated"]
        status_at = None
        if status:
            for e in status:
                old, new = (list(((e.get("payload") or {}).get("property") or {}).get("status") or []) + [None, None])[:2]
                out.append("Lead status: %s -> %s at %s." % (_words(old), _words(new), hm(_ts(e["timestamp"]))))
            status_at = _ts(status[-1]["timestamp"])
        else:
            out.append("Lead status: not changed after the call. Now: %s." % _words(r.get("status")))
        assigns = [e for e in sorted(logs[r["uuid"]], key=lambda e: str(e.get("timestamp")))
                   if e.get("event_type") == "property.assigned" and _ts(e.get("timestamp"))]
        for e in [a for a in assigns if open_at <= _ts(a["timestamp"]) <= close_at]:
            frm, to = _assigned_users(e)
            out.append("Assignee: %s -> %s at %s." % (frm, to, hm(_ts(e["timestamp"]))))
        if status_at is not None:
            before = [a for a in assigns if _ts(a["timestamp"]) < status_at - timedelta(seconds=0.5)]
            same = [a for a in assigns if abs((_ts(a["timestamp"]) - status_at).total_seconds()) < 1]
            holder = _assigned_users(before[-1])[1] if before else "nobody"
            if before:
                gap = int((status_at - _ts(before[-1]["timestamp"])).total_seconds())
                out.append("Assigned to %s when the status changed (since %s, %s seconds before it)%s." % (
                    holder, hm(_ts(before[-1]["timestamp"])), gap,
                    "; another assignment landed in the same second as the status" if same else ""))
            else:
                out.append("Assigned to nobody before the status changed.")
        notes = _notes(rows)
        mine = [n for n in notes if not _program_note(n)]
        for i, n in enumerate(notes, 1):
            n = n.strip()
            who = " (made by a program, NOT the caller; does not count as the caller's note)" if _program_note(n) else ""
            out.append("Board note %d of %d after the call%s: %s" % (i, len(notes), who, n[:NOTE_CAP] + (" [cut]" if len(n) > NOTE_CAP else "")))
        if not mine:
            out.append("Board note by the caller: none written after the call.")
    return "\n".join(out)

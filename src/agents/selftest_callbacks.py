"""The morning callback list (the lead manager's day starts by clearing every missed call, voicemail
and text). Zero network: events seeded into the log copy, a fake CRM, its own database. Every
number, street and name here is invented; the numbers use the never-assigned 865-000 exchange.
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from . import config
from .selftest_autopilot import EMPLOYEES

NOW = datetime(2026, 11, 16, 13, 15, tzinfo=timezone.utc)          # Monday 8:15am Eastern


def _ev(i, ts, kind, owner, direction="inbound", duration=0, recording=""):
    if kind.startswith("owner.sms."):
        payload = {"sms": {"direction": direction, "origin_number": "8650000001", "destination_number": "8650000099"}}
    else:
        payload = {"call": {"direction": direction, "origin_number": "8650000001", "destination_number": "8650000099",
                            "duration": duration, "recording": recording}}
    return {"id": "cb%d" % i, "timestamp": ts, "event_type": kind, "resource": owner, "payload": payload}


class FakeCRM:
    def users(self):
        return [{"uuid": "u1", "first_name": "Emerson"}]

    def owner_records(self, owner, cap=5):
        return [{"uuid": "r-" + owner}]

    def record(self, u):
        return {"uuid": u, "address": {"street": "1%s Example St" % u[-1], "city": "Knoxville"}, "assigned_to": "u1"}


def run(check, tmp: Path) -> None:
    from . import store
    keep = (config.DATA_DIR, config.DB_PATH)
    config.DATA_DIR = Path(tmp) / "callbacks"
    config.DB_PATH = config.DATA_DIR / "agents.db"
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    store.init()
    try:
        _checks(check)
        _stonebridge_checks(check)
        _multi_house_checks(check)
    finally:
        config.DATA_DIR, config.DB_PATH = keep


def _checks(check) -> None:
    from .autopilot import activity, callbacks, policy, sweep
    start = callbacks.window_start(NOW, "America/New_York", (540, 1080), {0, 1, 2, 3, 4})
    check(start.isoformat() == "2026-11-13T18:00:00-05:00", "on a Monday the window opens at the end of Friday's hours")
    activity._store([
        _ev(1, "2026-11-16 00:42:00", "owner.call.missed", "own-a"),                       # Sunday 7:42pm
        _ev(2, "2026-11-16 12:05:00", "owner.sms.received", "own-b"),                      # Monday 7:05am
        _ev(3, "2026-11-14 15:00:00", "owner.call.missed", "own-c"),                       # Saturday, then called back
        _ev(4, "2026-11-16 12:30:00", "owner.call.made", "own-c", direction="outbound"),
        _ev(5, "2026-11-14 16:00:00", "owner.call.received", "own-d", duration=120),       # somebody picked up
        _ev(6, "2026-11-13 22:00:00", "owner.call.missed", "own-e"),                       # Friday 5pm, inside hours
        _ev(7, "2026-11-15 23:10:00", "owner.call.missed", "own-f", recording="rec"),      # Sunday 6:10pm voicemail
    ])
    waiting = callbacks.waiting(start, NOW)
    check(sorted(waiting) == ["own-a", "own-b", "own-f"],
          "the list holds missed calls, voicemails and texts nobody answered; a called-back owner, an answered call "
          "and anything from inside Friday's hours are left off")
    pb = {"business": {"tz": "America/New_York", "hours": "09:00-18:00", "days": ["Mon", "Tue", "Wed", "Thu", "Fri"]},
          "caps": {"daily_usd": 25, "record_usd": 1.0}, "people": {"callers": ["Emerson"]},
          "stages": {"cb": {"kind": "callbacks", "owner": "sales", "mode": "plan", "schedule": ["08:15 Mon-Fri"], "sync": False}}}
    out = sweep.run("cb", crm=FakeCRM(), now=NOW, pol=policy.parse(pb, EMPLOYEES))
    text = "\n".join([out.head] + out.lines)
    check(out.head.startswith("Call back first: 3 owners") and "Friday 6pm" in out.head,
          "the head says how many are waiting and since when")
    check("missed call 7:42pm, Emerson" in text and "text 7:05am" in text and "voicemail 6:10pm" in text,
          "each line has the house, what came in and when, and who has the record")
    posts = sweep.posts({"id": 1, "workflow": "cb", "source": "schedule"}, out.as_dict())
    check([p["kind"] for p in posts] == ["pipeline"], "the callback list goes to the pipeline channel")
    quiet = sweep.run("cb", crm=FakeCRM(), now=datetime(2026, 11, 10, 13, 15, tzinfo=timezone.utc), pol=policy.parse(pb, EMPLOYEES))
    check(sweep.posts({"id": 2, "workflow": "cb", "source": "schedule"}, quiet.as_dict()) == [],
          "a quiet morning posts nothing")


def _sb_ev(i, ts, kind, owner, call="", direction="inbound", number="8650000001"):
    e = _ev(i, ts, kind, owner, direction=direction)
    key = "sms" if kind.startswith("owner.sms.") else "call"
    e["payload"][key]["uuid"] = call
    e["payload"][key]["origin_number"] = number
    return e


class RecordLogCRM(FakeCRM):
    """Each record's own log (newest first), as GET /property/<uuid>/logs/ returns it."""
    LOGS = {
        "r-own-g": [{"timestamp": "2026-11-16 12:40:00", "event_type": "owner.call.made", "author": "system",
                     "payload": {"call": {"direction": "outbound"}}}],
        "r-own-h": [{"timestamp": "2026-11-16 12:41:00", "event_type": "owner.sms.sent", "author": "system",
                     "payload": {"sms": {"direction": "outbound", "user": None}}},
                    {"timestamp": "2026-11-16 12:42:00", "event_type": "property.message.added", "author": "a@b.com",
                     "payload": {"message": "SMS reply from 8650000002: \"ok\""}}],
        "r-own-i": [{"timestamp": "2026-11-16 12:43:00", "event_type": "property.message.added", "author": "a@b.com",
                     "payload": {"message": "Spoke with him, wants a call Tuesday"}}],
        "r-own-j": [{"timestamp": "2026-11-16 12:44:00", "event_type": "owner.sms.sent", "author": "system",
                     "payload": {"sms": {"direction": "outbound", "user": {"first_name": "Diego"}}}}],
    }

    def record_logs(self, uuid, event_types=None, limit=100, pages=10):
        return self.LOGS.get(uuid, [])


def _stonebridge_checks(check) -> None:
    """Jeff 2026-12-07: answered inbound calls, the SMS agent's texts and notes, and each record's own log."""
    from .autopilot import activity, callbacks, policy, sweep
    from . import store
    with store._LOCK, store._db() as c:
        c.execute("DELETE FROM ap_log")
    activity._store([
        _sb_ev(11, "2026-11-16 00:57:13", "owner.call.received", "own-p", call="c1"),     # picked up
        _sb_ev(12, "2026-11-16 00:57:31", "owner.call.answered", "own-p", call="c1"),
        _sb_ev(13, "2026-11-16 00:58:13", "owner.call.received", "own-m", call="c2"),     # missed: one call, not two
        _sb_ev(14, "2026-11-16 00:58:17", "owner.call.missed", "own-m", call="c2"),
        _sb_ev(15, "2026-11-16 01:00:00", "owner.call.received", "own-x1", call="c3", number="8650000003"),
        _sb_ev(16, "2026-11-16 01:00:00", "owner.call.received", "own-x2", call="c3", number="8650000003"),
        _sb_ev(17, "2026-11-16 12:05:00", "owner.sms.received", "own-t", call="s1"),      # a text: the SMS agent's
        _sb_ev(18, "2026-11-16 02:00:00", "owner.call.missed", "own-g", call="c4"),       # called back (record log)
        _sb_ev(19, "2026-11-16 02:01:00", "owner.call.missed", "own-h", call="c5"),       # only the agent touched it
        _sb_ev(20, "2026-11-16 02:02:00", "owner.call.missed", "own-i", call="c6"),       # a person's note
        _sb_ev(21, "2026-11-16 02:03:00", "owner.call.missed", "own-j", call="c7"),       # Diego texted by hand
    ])
    start = callbacks.window_start(NOW, "America/New_York", (540, 1080), {0, 1, 2, 3, 4})
    w = callbacks.waiting(start, NOW, answered_check=True, texts=False, replies=False)
    check("own-p" not in w, "an inbound call with an answered event on the same call is not a missed call")
    check(len(w.get("own-m", [])) == 1, "received + missed on one call counts once")
    check(("own-x1" in w) != ("own-x2" in w), "one call filed under two owners is listed once")
    check("own-t" not in w, "inbound texts are left to the SMS agent")
    check("own-p" in callbacks.waiting(start, NOW), "Ty's reading is unchanged with the options off")
    pb = {"business": {"tz": "America/New_York", "hours": "09:00-18:00", "days": ["Mon", "Tue", "Wed", "Thu", "Fri"]},
          "caps": {"daily_usd": 25, "record_usd": 1.0}, "people": {"callers": ["Emerson"]},
          "stages": {"cb": {"kind": "callbacks", "owner": "sales", "mode": "plan", "schedule": ["08:15 Mon-Fri"],
                            "sync": False, "answered_check": True, "texts": False, "record_check": True}}}
    out = sweep.run("cb", crm=RecordLogCRM(), now=NOW, pol=policy.parse(pb, EMPLOYEES))
    text = "\n".join([out.head] + out.lines)
    check("1g Example" not in text, "an owner a person called back (read off the record's own log) is left off")
    check("1h Example" in text, "the SMS agent's touch text and its own reply note are not a callback")
    check("1i Example" not in text, "a person's note after the call is left off")
    check("1j Example" not in text, "a text a person sent by hand is a callback")
    check("1m Example St, Knoxville: missed call" in text, "a call nobody answered stays, as one missed call")


class MultiHouseCRM(RecordLogCRM):
    """One owner, three houses, listed the way DataSift once listed a four-house owner (2026-12-28): the parked houses
    first, the house a person works (the only one with a lead status, an assignee, a note) last."""
    LOGS = {"r-z-M": [{"timestamp": "2026-11-16 12:50:00", "event_type": "property.message.added",
                       "author": "a@b.com", "payload": {"message": "Left voicemail, calling back tomorrow"}}]}
    TAGS = {"r-q-A": ["Portfolio Secondary"], "r-q-B": ["Portfolio Secondary"], "r-z-A": ["Portfolio Secondary"],
            "r-z-M": []}

    def owner_records(self, owner, cap=5):
        key = owner[-1]
        return [{"uuid": "r-%s-A" % key, "status": None}, {"uuid": "r-%s-B" % key, "status": None},
                {"uuid": "r-%s-M" % key, "status": "Deep Prospecting"}]

    def record(self, u):
        main = u.endswith("-M")
        return {"uuid": u, "address": {"street": "%s Example St" % ("MAIN" if main else "PARKED" + u[-1]),
                                       "city": "Knoxville"},
                "assigned_to": "u1" if main else None, "tags": self.TAGS.get(u, [])}


def _multi_house_checks(check) -> None:
    """Jeff 2026-12-28: the callback line named a parked Portfolio Secondary house, so no assignee showed."""
    from .autopilot import activity, callbacks, policy, sweep
    from . import store
    with store._LOCK, store._db() as c:
        c.execute("DELETE FROM ap_log")
    activity._store([
        _sb_ev(31, "2026-11-16 02:00:00", "owner.call.missed", "own-q", call="m1"),   # nobody followed up
        _sb_ev(32, "2026-11-16 02:01:00", "owner.call.missed", "own-z", call="m2"),   # note on the worked house
    ])
    rows = MultiHouseCRM().owner_records("own-q")
    check(callbacks.pick_house(MultiHouseCRM(), rows)["uuid"] == "r-q-M",
          "an owner with several houses: the one with a lead status is the house named")
    nostatus = [{"uuid": "r-q-A"}, {"uuid": "r-q-B"}, {"uuid": "r-q-M"}]
    check(callbacks.pick_house(MultiHouseCRM(), nostatus)["uuid"] == "r-q-M",
          "with no lead status anywhere, the assigned house that is not parked is named")
    check(callbacks.pick_house(MultiHouseCRM(), [{"uuid": "r-x-A"}])["uuid"] == "r-x-A",
          "an owner with one house is read exactly as before")
    check(callbacks.pick_house(MultiHouseCRM(), []) == {}, "an owner with no house gives no house")
    pb = {"business": {"tz": "America/New_York", "hours": "09:00-18:00", "days": ["Mon", "Tue", "Wed", "Thu", "Fri"]},
          "caps": {"daily_usd": 25, "record_usd": 1.0}, "people": {"callers": ["Emerson"]},
          "stages": {"cb": {"kind": "callbacks", "owner": "sales", "mode": "plan", "schedule": ["08:15 Mon-Fri"],
                            "sync": False, "answered_check": True, "texts": False, "record_check": True}}}
    out = sweep.run("cb", crm=MultiHouseCRM(), now=NOW, pol=policy.parse(pb, EMPLOYEES))
    text = "\n".join([out.head] + out.lines)
    check("MAIN Example St, Knoxville: missed call" in text and "Emerson" in text,
          "the line names the house a person works and who has it, not a parked house")
    check("PARKED" not in text, "a parked house is never named in the callback line")
    check(out.found == 1 and "own-z" not in text,
          "a note on the worked house clears the callback even when the search lists a parked house first")

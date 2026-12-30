"""The phone-mark check (autopilot/markcheck.py): a caller's Wrong / DNC / Correct mark must land on the
number just called. Zero network: calls and marks seeded into the brain's log copy, a fake DataSift, its
own database. Every name, street, number and id here is invented; numbers use the never-assigned 865-000
exchange. The fixture is the 2026-12-28 case: the caller dialed number D, then marked a number S he never
called, then marked D.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import config
from .selftest_autopilot import EMPLOYEES

UTC = timezone.utc
NOW = datetime(2026, 12, 29, 0, 40, tzinfo=UTC)
KEY = "auto.key@example.test"
PERSON = "pat.caller@example.test"
OWNER, REC = "own-m1", "rec-m1"
OWNER2, REC2 = "own-m2", "rec-m2"
GOOD, STRAY, MEANT, OTHER = "8650000101", "8650000102", "8650000103", "8650000104"


def at(h, m, s=0, day=29, month=12):
    return datetime(2026, month, day, h, m, s, tzinfo=UTC)


def _ts(dt):
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def call_row(i, owner, when, number, kind="owner.call.made", seconds=0, inbound=False, caller="Pat", rec="https://rec.example.test/x"):
    d = {"created": when.isoformat(), "uuid": "call-%s" % i, "direction": "inbound" if inbound else "outbound",
         "origin_number": number if inbound else "8650009999", "destination_number": "8650009999" if inbound else number,
         "duration": seconds or None, "recording": rec if seconds else None, "extra": {"status": "answered"} if seconds else {},
         "source": "smrtphone", "user": {"uuid": "u-pat", "first_name": caller}, "external_user": {"name": caller}}
    return {"id": "c-%s-%s" % (i, kind), "timestamp": _ts(when), "event_type": kind, "resource": owner, "resource_type": "owner",
            "source": "smrtphone", "author": "system", "payload": {"call": d}}


def mark_row(i, owner, when, number, new, old="UNKNOWN", author=PERSON, source="internal-api"):
    return {"id": "m-%s" % i, "timestamp": _ts(when), "event_type": "owner.phone.status.updated", "resource": owner,
            "resource_type": "owner", "source": source, "author": author, "payload": {"owner": {"phone": number, "status": [old, new]}}}


class FakeCRM:
    def __init__(self):
        self.posts: list = []
        self.recs = {OWNER: {"uuid": REC, "status": "prospecting", "address": {"street": "7 Test Rd", "city": "Tulsa", "state": "OK"},
                             "owner": {"uuid": OWNER}},
                     OWNER2: {"uuid": REC2, "status": "prospecting", "address": {"street": "12 Sample Ave", "city": "Tulsa", "state": "OK"},
                              "owner": {"uuid": OWNER2}}}

    def owner_records(self, owner, cap=250):
        r = self.recs.get(owner)
        return [dict(r)] if r else []

    def message(self, uuid, text, pin=False):
        self.posts.append((uuid, text))
        return "msg-%d" % len(self.posts)

    def call(self, path, method="GET", body=None, headers=None):
        raise AssertionError("the mark check reached the account: %s %s" % (method, path))


def playbook(mode="live", **over):
    stage = {"kind": "markcheck", "owner": "sales", "mode": mode, "schedule": ["every 15 min 10:00-20:00 Mon-Sat"],
             "sync": False, "notify": ["U0TESTFRANK", "U0TESTDIEGO"], "notify_names": "Frank, Diego"}
    stage.update(over)
    return {"business": {"tz": "America/Chicago", "hours": "09:00-18:00", "days": ["Mon", "Tue", "Wed", "Thu", "Fri"]},
            "caps": {"daily_usd": 25, "record_usd": 1.0}, "people": {"callers": ["Pat"]}, "stages": {"mark_check": stage}}


def row(id, number, when, to=None, **extra):
    d = {"number": number}
    if to:
        d["to"] = to
    d.update(extra)
    return {"id": id, "data": d, "when": when}


def run(check, tmp: Path) -> None:
    from . import store
    keep = (config.DATA_DIR, config.DB_PATH, config.MODE)
    config.DATA_DIR = Path(tmp) / "markcheck"
    config.DB_PATH = config.DATA_DIR / "agents.db"
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    store.init()
    config.MODE = "live"
    try:
        _pure(check)
        _stage(check)
    finally:
        config.DATA_DIR, config.DB_PATH, config.MODE = keep


def _pure(check) -> None:
    from datetime import timedelta
    from .autopilot import markcheck as mc
    w, g = timedelta(minutes=15), timedelta(minutes=2)
    print("  the judgement")
    calls = [row("c1", GOOD, at(0, 10)), row("c2", MEANT, at(0, 19), duration=37)]
    m_ok = row("m1", GOOD, at(0, 11), "CORRECT")
    check(mc.judge(m_ok, calls, [m_ok], w, g)["verdict"] == "ok", "a mark on a number that was just called is fine")
    m_bad = row("m2", STRAY, at(0, 20), "DNC")
    r = mc.judge(m_bad, calls, [m_bad], w, g)
    check(r["verdict"] == "mismatch" and r["meant"]["data"]["number"] == MEANT,
          "a mark on a number nobody called, with the owner's other numbers dialed, is a mismatch, and names the number most likely meant")
    later = row("m3", MEANT, at(0, 21), "DNC")
    r = mc.judge(m_bad, calls, [m_bad, later], w, g)
    check(r["later_on_meant"] and r["later_on_meant"][0]["id"] == "m3", "the wrong-row click is seen when the called number is marked right after")
    ok_first = row("m0", MEANT, at(0, 19, 40), "NO_ANSWER")
    r = mc.judge(m_bad, calls, [ok_first, m_bad], w, g)
    check(r["meant"] is not None and r["meant"]["data"]["number"] == GOOD,
          "a called number that already has its own mark is not the one meant (the next unmarked one is)")
    check(mc.judge(row("m4", STRAY, at(5, 0), "WRONG"), calls, [], w, g)["verdict"] == "quiet",
          "a mark with no call anywhere near it (research, the app) is quiet, never said")
    inbound = [row("i1", STRAY, at(0, 19), caller="Pat")]
    check(mc.judge(m_bad, inbound, [m_bad], w, g)["verdict"] == "ok", "an inbound call on the number counts as the call")
    check(mc.judge(row("m5", GOOD, at(0, 10, 30), "WRONG"), [row("c9", GOOD, at(0, 10, 45))], [], w, g)["verdict"] == "ok",
          "a mark set while the call is still up (the call row lands a few seconds after) is fine")

    # second-case, 12/28: dial A, dial B, mark A DNC (the earlier number), dial B again, mark B DNC.
    fa = [row("f1", GOOD, at(1, 54, 5)), row("f2", GOOD, at(1, 54, 57), duration=50),
          row("f3", MEANT, at(1, 55, 13)), row("f4", MEANT, at(1, 55, 49), duration=35)]
    fm = row("fm1", GOOD, at(1, 56, 47), "CORRECT_DNC")
    r = mc.judge(fm, fa, [fm], w, g)
    check(r["verdict"] == "mismatch" and r.get("kind") == "earlier" and r["meant"]["data"]["number"] == MEANT,
          "a DNC on a number called earlier, after another number was dialed, is flagged (the second 12/28 case)")
    fm2 = row("fm2", MEANT, at(1, 57, 36), "CORRECT_DNC")
    r = mc.judge(fm, fa, [fm, fm2], w, g)
    check(r["later_on_meant"] and r["later_on_meant"][0]["id"] == "fm2", "...and the later DNC on the number really dialed is seen")
    fok = row("fm3", MEANT, at(1, 56, 0), "CORRECT_DNC")
    check(mc.judge(fok, fa, [fok], w, g)["verdict"] == "ok", "a DNC on the LATEST number dialed is fine")
    fcor = row("fm4", GOOD, at(1, 56, 47), "CORRECT")
    check(mc.judge(fcor, fa, [fcor], w, g)["verdict"] == "ok", "an earlier-number mark that is not a lock-out (Correct) is not said")
    fa2 = [row("g1", GOOD, at(1, 54, 5)), row("g2", GOOD, at(1, 54, 57), duration=50), row("g3", MEANT, at(1, 57, 0))]
    fm5 = row("fm5", GOOD, at(1, 56, 47), "DNC")
    check(mc.judge(fm5, fa2, [fm5], w, g)["verdict"] == "ok", "a number dialed only AFTER the mark does not make it wrong")

    # the 12/29 case: the mark on S came 30 sec after the call to D; later calls to X and Y are NOT "meant"
    ga = [row("h1", MEANT, at(1, 41, 0)), row("h2", MEANT, at(1, 41, 20), duration=20),
          row("h3", OTHER, at(1, 42, 0)), row("h4", GOOD, at(1, 43, 0))]
    gm = row("gm1", STRAY, at(1, 41, 30), "NO_ANSWER")
    r = mc.judge(gm, ga, [gm], w, g)
    check(r["verdict"] == "mismatch" and r["meant"]["data"]["number"] == MEANT and
          all(c["when"] <= gm["when"] for c in r["dialed"]),
          "the number meant is one called BEFORE the mark, never one dialed a minute after it")

    print("  reading the call")
    dnc = "AGENT: Hi is this Sam?\nSELLER: Please do not call this number again.\nAGENT: Understood."
    check(mc.read_call(dnc, "DNC")["verdict"] == "supports" and "do not call" in mc.read_call(dnc, "DNC")["quote"].lower(),
          "a seller saying do not call supports a DNC mark, with the line quoted")
    vm = "VOICEMAIL: You have reached the voicemail of Sam, leave a message."
    check(mc.read_call(vm, "DNC")["verdict"] in ("against", "unclear"), "a voicemail greeting does not support a DNC mark")
    agent_only = "AGENT: If you want us to stop, tell us do not call.\nSELLER: Who is this?"
    check(mc.read_call(agent_only, "DNC")["verdict"] != "supports", "our own caller saying the words is not the owner saying them")
    check(mc.read_call(dnc, "CORRECT")["verdict"] == "unclear", "a Correct mark is never judged from words")

    print("  the stage settings")
    class S:
        id = "mark_check"

        def get(self, k, d=None):
            return {"window_min": 0}.get(k, d)
    check(any("window_min" in p for p in mc.block_problems(S())), "a bad setting fails the playbook check")


def _seed():
    from .autopilot import activity
    rows = [
        call_row(1, OWNER, at(0, 12, 1), GOOD, "owner.call.made"),
        call_row(1, OWNER, at(0, 12, 46), GOOD, "owner.call.answered", seconds=41),
        mark_row(1, OWNER, at(0, 12, 47), GOOD, "CORRECT"),
        call_row(2, OWNER, at(0, 19, 11), MEANT, "owner.call.made"),
        call_row(2, OWNER, at(0, 19, 49), MEANT, "owner.call.answered", seconds=37),
        mark_row(2, OWNER, at(0, 20, 7), STRAY, "DNC"),            # the stray mark: never called
        call_row(3, OWNER, at(0, 20, 18), MEANT, "owner.call.made"),
        call_row(3, OWNER, at(0, 20, 34), MEANT, "owner.call.answered", seconds=13),
        mark_row(3, OWNER, at(0, 20, 52), MEANT, "DNC"),
        # a clean owner: every mark on the number called; and a machine mark that must never count
        call_row(4, OWNER2, at(0, 5), OTHER, "owner.call.made"),
        call_row(4, OWNER2, at(0, 5, 30), OTHER, "owner.call.answered", seconds=20),
        mark_row(4, OWNER2, at(0, 6), OTHER, "WRONG"),
        mark_row(5, OWNER2, at(0, 6, 5), STRAY, "DNC", author="system", source="sequence"),
    ]
    activity._store(rows, KEY)


def _stage(check) -> None:
    from . import store
    from .autopilot import ledger, policy, registry, sweep
    check(registry.problems() == [], "the registry table, with markcheck in it, has no problems: %s" % registry.problems())
    _seed()
    crm = FakeCRM()

    def go(mode, now=NOW, **over):
        return sweep.run("mark_check", crm=crm, now=now, pol=policy.parse(playbook(mode, **over), EMPLOYEES), sources={}, scorer=False)

    print("  plan mode")
    plan = go("plan")
    check(not crm.posts, "a plan run posts nothing to the board")
    check(plan.found == 1, "the 12/28 case is exactly one finding: %s (%r)" % (plan.found, plan.head))
    a = " ".join(plan.alerts)
    check("865-000-0102" in a and "was not called" in a, "the alert names the number marked and says it was not called: %s" % a)
    check("865-000-0103" in a and "wrong-row click" in a, "it names the number called just before and says the first mark looks like a wrong-row click")
    check("<@U0TESTFRANK>" in a and "<@U0TESTDIEGO>" in a, "it mentions Frank and Diego")
    check("not read" in a or "was not read" in a, "with the call check off, it says the call was not read and recommends no fix")
    check("12/28" in a and "6:20 PM" in a, "times are said in the business time zone (Central): %s" % a)
    check("Restore" not in a and "Recommend" not in a, "no fix is recommended without the call")

    print("  live mode")
    store.kv_set("autopilot:markcheck:mark_check:live", "")
    live = go("live")
    check(live.found == 1 and len(crm.posts) == 1, "a live run posts exactly one board post: %d" % len(crm.posts))
    uuid, text = crm.posts[0]
    check(uuid == REC and text.startswith("Phone mark check."), "the post goes to the PROPERTY board of the record, plain text (board_sign signs it): %r" % text[:60])
    check("865-000-0102" in text and "865-000-0103" in text, "the board post names both numbers")
    before = len(crm.posts)
    again = go("live", now=NOW + timedelta(minutes=15))
    check(len(crm.posts) == before and again.found == 0, "a re-run never posts the same finding twice")

    print("  the fallout")
    from .autopilot import activity
    activity._store([call_row(9, OWNER, at(1, 5), MEANT, "owner.call.made")], KEY)      # the meant number dialed again later
    # MEANT got a DNC mark at 00:20:52, so a redial AFTER a mark is a redial of a DNC number; a redial of a number
    # with NO mark is the case this alert is for: reseed with a finding whose meant number never got one.
    store.kv_set("autopilot:markcheck:open:mark_check:live", json.dumps([
        {"id": "m-x", "owner": OWNER, "street": "7 Test Rd", "when": at(0, 20, 7).isoformat(), "stray": STRAY, "to": "DNC",
         "meant": "8650000199", "reminded": False}]))
    activity._store([call_row(10, OWNER, at(1, 6), "8650000199", "owner.call.made")], KEY)
    fo = go("live", now=at(1, 30))
    check(any("dialed again" in x and "865-000-0199" in x for x in fo.alerts), "a redial of the number that should have been marked is said: %s" % fo.alerts)
    late = go("live", now=at(0, 20, 7) + timedelta(hours=21))
    check(any("still open" in x and "865-000-0102" in x for x in late.alerts),
          "a good number still locked out the next day is said once more: %s" % late.alerts)
    again = go("live", now=at(0, 20, 7) + timedelta(hours=22))
    check(not any("still open" in x for x in again.alerts), "the reminder is said once")
    gone = go("live", now=at(0, 20, 7) + timedelta(hours=80))
    check(json.loads(store.kv_get("autopilot:markcheck:open:mark_check:live") or "[]") == [], "a finding is dropped after redial_hours")

    # a No Answer mark on the wrong row locks nothing out: no redial alert, no "still open" reminder
    store.kv_set("autopilot:markcheck:open:mark_check:live", json.dumps([
        {"id": "m-na", "owner": OWNER, "street": "7 Test Rd", "when": at(0, 20, 7).isoformat(), "stray": STRAY, "to": "NO_ANSWER",
         "meant": "8650000199", "reminded": False}]))
    na1 = go("live", now=at(1, 31))
    na2 = go("live", now=at(0, 20, 7) + timedelta(hours=21))
    check(not any("dialed again" in x or "still open" in x for x in na1.alerts + na2.alerts),
          "a wrong No Answer mark gets no redial alert and no still-open reminder: %s" % (na1.alerts + na2.alerts))
    store.kv_set("autopilot:markcheck:open:mark_check:live", "[]")

    print("  the call check")
    from .autopilot import leadnotes
    f = leadnotes.transcript_file("call-21")
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text("AGENT: Hi, is this Sam?\nSELLER: Please do not call this number again.\n", encoding="utf-8")
    activity._store([
        call_row(21, OWNER2, at(2, 1), MEANT, "owner.call.made"), call_row(21, OWNER2, at(2, 1, 40), MEANT, "owner.call.answered", seconds=30),
        mark_row(21, OWNER2, at(2, 2), STRAY, "DNC")], KEY)
    store.kv_set("autopilot:markcheck:mark_check:live", at(1, 59).isoformat())     # start after the earlier cases
    off = go("live", now=at(2, 20))
    check(off.found == 1 and not any("Recommend" in x for x in off.alerts), "with the call check off, a finding recommends no fix")
    store.kv_set("autopilot:markcheck:mark_check:live", at(1, 59).isoformat())
    read = go("live", now=at(2, 21), read_calls=True)
    check(read.found == 0, "the same finding is not said twice when the call check is turned on later")
    # a second finding, read this time
    activity._store([
        call_row(22, OWNER2, at(3, 1), MEANT, "owner.call.made"), call_row(22, OWNER2, at(3, 1, 40), MEANT, "owner.call.answered", seconds=30),
        mark_row(22, OWNER2, at(3, 2), STRAY, "DNC")], KEY)
    f2 = leadnotes.transcript_file("call-22")
    f2.write_text("AGENT: Hi, is this Sam?\nSELLER: Please do not call this number again.\n", encoding="utf-8")
    on = go("live", now=at(3, 20), read_calls=True)
    t = " ".join(on.alerts)
    check(on.found == 1 and "supports it" in t and "Recommend" in t and "do not call this number again" in t,
          "with the call read, a call that supports the mark gets a recommendation with the line quoted: %s" % t)
    check("A person confirms first" in t, "the recommendation says a person confirms first")
    activity._store([
        call_row(23, OWNER2, at(4, 1), MEANT, "owner.call.made"), call_row(23, OWNER2, at(4, 1, 40), MEANT, "owner.call.answered", seconds=30),
        mark_row(23, OWNER2, at(4, 2), STRAY, "DNC")], KEY)
    f3 = leadnotes.transcript_file("call-23")
    f3.write_text("VOICEMAIL: You have reached the voicemail of Sam. Leave a message.\n", encoding="utf-8")
    vm = go("live", now=at(4, 20), read_calls=True)
    check(vm.found == 1 and not any("Recommend" in x for x in vm.alerts), "a call that does not support the mark gets no recommended fix: %s" % vm.alerts)
    check(all(not p[1].startswith("Russell") for p in crm.posts), "the stage never signs its own posts (board_sign does)")

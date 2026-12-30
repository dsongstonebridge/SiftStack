"""The phone-mark check: did a caller's Wrong / DNC / Dead / Correct mark land on the number just called?

Why it exists (Jeff, 2026-12-29). On 12/28 Frank marked one number Do Not Call. He never called that
number: he had just called another one and meant that one. Nothing compared the mark to the call, and
Jeff cannot watch every mark. A mark on a number nobody called wrongly locks out a good number, and the
number that was really called stays callable (the next dial reaches someone who said stop).

What a run does (reads only the brain's copy of the account log, activity.py; free):
  1. takes every phone-status mark a person set since the last run (Wrong, Dead, DNC, Correct, No Answer);
  2. looks for a call (outbound, or an inbound a caller took) to that SAME number on that owner shortly
     before it (window_min), or just after it (a mark set while the call is still up);
  3. a mark with a call on the same number is fine. A mark with NO call on that number, while the owner's
     OTHER numbers were dialed in the window, is a mismatch: the number the caller really dialed is named;
  4. keeps watching each mismatch: a redial of the number that should have been marked, and a good number
     still locked out the next day, are each said once more.

What it says (once per finding): a Slack alert naming Frank and Diego, and (live only) one signed property
Message Board post ("Russell here,", signed by board_sign, never hand-written). It changes no phone
status. A fix is for a person; auto-undo is NOT built (Jeff has not asked for it).

The call check. With `read_calls` on, the smrtPhone transcript of the call to the number the caller did
dial is read (free: smrtPhone's own transcript, nothing is bought), and a recommendation is made only when
the words support the mark (a "do not call" said on that call, for a DNC mark). Off by default: CLAUDE.md
says nothing is transcribed unless the user names the calls, so Jeff or Diego must say yes first. Off, the
alert links the recording and says the call was not read.
"""
from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from .. import store
from . import activity, budget, gate, ledger
from .stages import Ctx, addr, mask

log = logging.getLogger(__name__)

MARK = "markcheck"
PLAN_MARK = "markcheck_plan"
DONE = ("ok", "quiet", "found", "skipped")
CALL_TYPES = ("owner.call.made", "owner.call.answered", "owner.call.received", "owner.call.noanswer", "owner.call.missed")
BAD = ("WRONG", "DEAD", "DNC", "CORRECT_DNC", "WRONG_DNC")
DEFAULTS = {
    "marks": ["WRONG", "DEAD", "DNC", "CORRECT_DNC", "WRONG_DNC", "CORRECT", "NO_ANSWER"],   # marks that are checked
    "window_min": 15,           # a call this long before the mark belongs to it
    "grace_min": 2,             # a call this long after the mark still belongs to it (marked while it was up)
    "first_hours": 6,           # how far back the first run reaches
    "max_findings": 20,         # findings said a run
    "max_reads": 60,            # DataSift reads a run (owner's houses, the board)
    "redial_hours": 72,         # how long a finding is watched
    "read_calls": False,        # read smrtPhone's transcript of the dialed call (needs a yes from Jeff or Diego)
    "max_transcripts": 5,
    "notify": [],               # Slack user ids to mention, e.g. ["U0CT7N4H2A1", "U0BDZ4DS1B4"]
    "notify_names": "",         # "Frank and Diego"
    "sync": True,
    "sync_calls": 60,
}
_DNC_RX = re.compile(r"(do not|don'?t|dont)\s+call|stop\s+call|quit\s+call|take\s+me\s+off|remove\s+(me|my|this)\s+(from|number)|"
                     r"lose\s+(my|this)\s+number|never\s+call", re.I)
_WRONG_RX = re.compile(r"wrong\s+number|no\s*one\s+(here\s+)?(by|named|with)|nobody\s+(here\s+)?(by|named)|not\s+(him|her|the\s+(owner|person))|"
                       r"don'?t\s+know\s+(a|an|any)\s+\w+", re.I)
_DEAD_RX = re.compile(r"passed\s+away|\bis\s+dead\b|\bwas\s+dead\b|\bdied\b|\bdeceased\b|no\s+longer\s+with\s+us", re.I)
_OURS_RX = re.compile(r"AGENT|CALLER", re.I)


def settings(st) -> dict:
    out = {k: (list(v) if isinstance(v, list) else v) for k, v in DEFAULTS.items()}
    for k in DEFAULTS:
        v = st.get(k) if hasattr(st, "get") else None
        if v is not None:
            out[k] = v
    return out


def block_problems(st) -> list[str]:
    out = []
    for k, lo in (("window_min", 1), ("grace_min", 0), ("first_hours", 1), ("max_findings", 1), ("max_reads", 2),
                  ("redial_hours", 1), ("max_transcripts", 0), ("sync_calls", 1)):
        v = st.get(k)
        if v is not None and (isinstance(v, bool) or not isinstance(v, (int, float)) or v < lo):
            out.append("stage %s: %s must be a number, %d or more" % (st.id, k, lo))
    for k in ("marks", "notify"):
        v = st.get(k)
        if v is not None and (not isinstance(v, list) or [x for x in v if not str(x or "").strip()]):
            out.append("stage %s: %s must be a list of words" % (st.id, k))
    for k in ("read_calls", "sync"):
        if st.get(k) is not None and not isinstance(st.get(k), bool):
            out.append("stage %s: %s is true or false" % (st.id, k))
    return out


# ---------------------------------------------------------------------- the judgement (pure, tested alone)
def judge(mark: dict, calls: list[dict], marks: list[dict], window: timedelta, grace: timedelta) -> dict:
    """Judge ONE mark against the owner's calls and marks (activity rows, oldest first).

    Returns {"verdict": "ok" | "quiet" | "mismatch", ...}:
      ok        a call to the marked number sits right before (or at) the mark;
      quiet     no call on this owner anywhere near the mark (a mark from research or in the app): not said;
      mismatch  the owner's OTHER numbers were called near the mark and this one was not. Carries
                `dialed` (every number called in the window, newest first, each with its last call row) and
                `meant` (the number the caller most likely meant: the newest dialed number that had no mark
                of its own between its call and this mark; None when every dialed number was marked)."""
    n, t = mark["data"].get("number") or "", mark["when"]
    near = [c for c in calls if c["data"].get("number") and t - window <= c["when"] <= t + grace]
    kind = "uncalled"
    if any(c["data"]["number"] == n for c in near):
        # The number WAS called. A lock-out mark (Wrong / Dead / DNC) must still follow the LATEST call: if another
        # number was dialed after this one and before the mark, the caller likely clicked an earlier row
        # (one case on 12/28: marked the first number DNC after already dialing the second).
        if str(mark["data"].get("to") or "").upper() not in BAD:
            return {"verdict": "ok"}
        before: dict[str, dict] = {}
        for c in sorted(near, key=lambda c: c["when"]):
            if c["when"] <= t:
                before[c["data"]["number"]] = c
        mine = before.get(n)
        if mine is None or not [c for k, c in before.items() if k != n and c["when"] > mine["when"]]:
            return {"verdict": "ok"}
        kind = "earlier"
    # only calls made BEFORE the mark can be "the number meant" (the grace window above only lets a mark set
    # while its own call is still up count as matched); a call a minute later is not what the caller meant
    near = [c for c in near if c["when"] <= t]
    if not near:
        return {"verdict": "quiet"}
    last: dict[str, dict] = {}
    for c in sorted(near, key=lambda c: c["when"]):
        last[c["data"]["number"]] = c
    dialed = sorted(last.values(), key=lambda c: c["when"], reverse=True)
    meant = None
    for c in dialed:
        if kind == "earlier" and c["data"]["number"] == n:
            continue
        num = c["data"]["number"]
        between = [m for m in marks if m["data"].get("number") == num and c["when"] <= m["when"] < t and m["id"] != mark["id"]]
        if not between:
            meant = c
            break
    # a mark the caller set on the meant number AFTER the stray one: the classic wrong-row click
    later = []
    if meant is not None:
        later = [m for m in marks if m["data"].get("number") == meant["data"]["number"] and m["when"] > t
                 and m["when"] <= t + timedelta(minutes=30)]
    return {"verdict": "mismatch", "kind": kind, "dialed": dialed, "meant": meant, "later_on_meant": later}


def _who(rows: list[dict]) -> str:
    for c in rows:
        if c["data"].get("caller"):
            return str(c["data"]["caller"])
    return ""


def call_words(text: str) -> list[tuple[str, str]]:
    """(who, what) for the lines of a transcript the OTHER party said: our own caller's lines are left out,
    because a caller saying "do not call" while reading a script is not the owner saying it."""
    from .attemptlog import turns
    ts = turns(text)
    theirs = [(a, b) for a, b in ts if not _OURS_RX.search(a)]
    return theirs or ts


def read_call(text: str, status: str) -> dict:
    """What the call says about a mark. {"verdict": "supports" | "against" | "unclear", "quote": ...}.
    A DNC mark is supported by the other party saying stop; a WRONG one by "wrong number"; a DEAD one by a
    death said. Any other mark is not read ("unclear"): the words cannot tell a Correct from a No Answer."""
    status = str(status or "").upper()
    rx = {"DNC": _DNC_RX, "CORRECT_DNC": _DNC_RX, "WRONG": _WRONG_RX, "WRONG_DNC": _WRONG_RX, "DEAD": _DEAD_RX}.get(status)
    lines = call_words(text)
    if rx is None or not lines:
        return {"verdict": "unclear", "quote": ""}
    for _who_, what in lines:
        if rx.search(what):
            return {"verdict": "supports", "quote": what.strip()[:160]}
    return {"verdict": "against", "quote": ""}


# ---------------------------------------------------------------------- words
def fmt_number(n: str) -> str:
    n = str(n or "")
    return "%s-%s-%s" % (n[:3], n[3:6], n[6:]) if len(n) == 10 else n


def _zone(ctx) -> ZoneInfo:
    tz = getattr(ctx.policy, "tz", None) or "America/Chicago"
    return tz if isinstance(tz, ZoneInfo) else ZoneInfo(str(tz))


def _clock(dt: datetime, zone: ZoneInfo) -> str:
    return dt.astimezone(zone).strftime("%m/%d %I:%M %p").lstrip("0").replace("/0", "/").replace(" 0", " ")


def _secs(c: dict) -> str:
    d = int(c["data"].get("duration") or 0)
    return "%d sec" % d if d else "no answer"


def _status(s) -> str:
    return {"DNC": "DNC", "WRONG": "Wrong", "DEAD": "Dead", "CORRECT": "Correct", "NO_ANSWER": "No Answer",
            "CORRECT_DNC": "Correct + DNC", "WRONG_DNC": "Wrong + DNC", "UNKNOWN": "Unknown", "": "Unknown"}.get(str(s or "").upper(), str(s))


def describe(ctx, st, mark, res, street, check, answered) -> tuple[str, str]:
    """(slack text, board text) for one mismatch. The board text carries no signature: board_sign adds it."""
    zone = _zone(ctx)
    n, to = mark["data"]["number"], mark["data"].get("to")
    who = _who(res["dialed"]) or "the caller"
    dial = "; ".join("%s (%s, %s)" % (fmt_number(c["data"]["number"]), _secs(c), _clock(c["when"], zone)) for c in res["dialed"][:3])
    meant = res.get("meant")
    if res.get("kind") == "earlier":
        newer = fmt_number(meant["data"]["number"]) if meant is not None else "another number"
        head = "%s marked %s %s at %s, but %s was dialed after it, so the mark may be on the wrong number." % (
            who, fmt_number(n), _status(to), _clock(mark["when"], zone), newer)
    else:
        head = "%s marked %s %s at %s, but that number was not called." % (who, fmt_number(n), _status(to), _clock(mark["when"], zone))
    parts = [head, "Numbers called just before: %s." % dial]
    if meant is not None:
        mn = meant["data"]["number"]
        later = res.get("later_on_meant") or []
        if later:
            parts.append("%s was marked %s %d sec later, so the first mark looks like a wrong-row click." % (
                fmt_number(mn), _status(later[0]["data"].get("to")), int((later[0]["when"] - mark["when"]).total_seconds())))
        else:
            parts.append("%s was called and got no mark, so it is still callable." % fmt_number(mn))
    else:
        parts.append("Every number called already has its own mark.")
    if str(to).upper() in BAD:
        parts.append("%s may be a good number that is now locked out." % fmt_number(n))
    if check.get("verdict") == "supports":
        fix = "restore %s to Unknown" % fmt_number(n)
        if meant is not None and not (res.get("later_on_meant")):
            fix += " and mark %s %s" % (fmt_number(meant["data"]["number"]), _status(to))
        parts.append('The call on %s supports it ("%s"). Recommend: %s. A person confirms first.' % (
            fmt_number(meant["data"]["number"]) if meant else "that number", check.get("quote", ""), fix))
    elif check.get("verdict") == "not_read":
        rec = (meant or {}).get("data", {}).get("recording") if meant else ""
        parts.append("The call was not read, so no fix is recommended. A person listens%s." % (" (recording: %s)" % rec if rec else ""))
    else:
        parts.append("The call does not settle it, so no fix is recommended. A person listens.")
    board = "Phone mark check. " + " ".join(parts)
    names = st.get("notify_names") or ""
    ping = " ".join("<@%s>" % u for u in (st.get("notify") or []))
    slack = "%s %s\n%s\nRecord: %s." % (ping, ("(%s)" % names) if names else "", " ".join(parts), street)
    return re.sub(r"[ \t]+", " ", slack).strip(), board[:3900]


# ---------------------------------------------------------------------- the stage
def _when(v) -> datetime | None:
    try:
        d = datetime.fromisoformat(str(v)) if v else None
    except ValueError:
        return None
    if d is not None and d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d


def _mark_fact(subject: str, live: bool) -> dict:
    v = ledger.fact(subject, MARK if live else PLAN_MARK)
    return v if isinstance(v, dict) else {}


def _set_fact(subject: str, live: bool, status: str, now: datetime, **detail) -> None:
    ledger.set_fact(subject, MARK if live else PLAN_MARK, dict(detail, status=status, at=now.isoformat(timespec="seconds")))


def _open_key(ctx) -> str:
    return "autopilot:markcheck:open:%s:%s" % (ctx.stage.id, "live" if ctx.live else "plan")


def _verify(ctx, st, res, mark, spent: dict) -> dict:
    """The call check. {"verdict": "not_read" | "supports" | "against" | "unclear" | "no_transcript", "quote"}."""
    meant = res.get("meant")
    if not st["read_calls"] or not ctx.live or meant is None:
        return {"verdict": "not_read", "quote": ""}
    if spent["n"] >= int(st["max_transcripts"]):
        return {"verdict": "not_read", "quote": ""}
    from . import attemptlog, smrtcalls
    spent["n"] += 1
    text = attemptlog.transcript_of(meant["data"].get("call") or "")
    if not text:
        try:
            got = smrtcalls.transcript(meant["data"]["number"], meant["data"].get("recording") or "") or {}
        except Exception as exc:  # noqa: BLE001
            log.info("mark check: smrtPhone transcript failed (%s)", str(exc)[:80])
            got = {}
        text = str(got.get("text") or "") if got.get("status") == "ok" else ""
    if not text:
        return {"verdict": "not_read", "quote": ""}
    return read_call(text, mark["data"].get("to"))


def run_markcheck(ctx: Ctx) -> None:
    st = settings(ctx.stage)
    out, live = ctx.out, ctx.live
    window, grace = timedelta(minutes=float(st["window_min"])), timedelta(minutes=float(st["grace_min"]))
    if st["sync"]:
        try:
            activity.sync(ctx.crm, "calls", now=ctx.now, max_calls=int(st["sync_calls"]))
        except budget.BudgetExhausted:
            raise
        except Exception as exc:  # noqa: BLE001
            out.problem("could not read the call log (%s), so wrong phone marks may be found late" % str(exc)[:100])
    kv = "autopilot:markcheck:%s:%s" % (ctx.stage.id, "live" if live else "plan")
    start = _when(store.kv_get(kv)) or (ctx.now - timedelta(hours=float(st["first_hours"])))
    wanted = {str(m).upper() for m in st["marks"]}
    marks_in = [e for e in activity.events(activity.PHONE_STATUS, since=start - activity.OVERLAP, until=ctx.now)
                if activity.by_person(e) and str(e["data"].get("to") or "").upper() in wanted and e["data"].get("number")]
    by_owner: dict[str, list[dict]] = {}
    for e in marks_in:
        by_owner.setdefault(str(e["resource"]), []).append(e)
    found = reads = said = 0
    spent = {"n": 0}
    still_open: list[datetime] = []
    open_list = json.loads(store.kv_get(_open_key(ctx)) or "[]")
    for owner, owner_marks in sorted(by_owner.items(), key=lambda kv_: kv_[1][0]["when"]):
        lo = min(m["when"] for m in owner_marks) - window - timedelta(minutes=5)
        hi = max(m["when"] for m in owner_marks) + grace + timedelta(minutes=5)
        calls = activity.events(CALL_TYPES, resource=owner, since=lo, until=hi)
        all_marks = activity.events(activity.PHONE_STATUS, resource=owner, since=lo, until=hi + timedelta(minutes=30))
        for mark in owner_marks:
            subject = "markcheck:%s" % mark["id"]
            if _mark_fact(subject, live).get("status") in DONE:
                continue
            res = judge(mark, calls, all_marks, window, grace)
            if res["verdict"] != "mismatch":
                _set_fact(subject, live, res["verdict"], ctx.now)
                out.tally["marks on a number that was called" if res["verdict"] == "ok" else "marks with no call near them (not said)"] += 1
                continue
            if said >= int(st["max_findings"]) or reads + 3 > int(st["max_reads"]):
                out.tally["waiting for a later run (cap)"] += 1
                still_open.append(mark["when"])
                continue
            found += 1
            try:
                reads += 1
                rows = ctx.crm.owner_records(owner, cap=10) or []
                from .primaryphone import _owner_lead_first
                row = _owner_lead_first(rows)
            except budget.BudgetExhausted:
                raise
            except Exception as exc:  # noqa: BLE001
                out.problem("could not read the record of an owner whose phone mark did not match a call (%s)" % str(exc)[:80])
                still_open.append(mark["when"])
                continue
            street = addr(row) if row else "an unknown record"
            check = _verify(ctx, st, res, mark, spent)
            slack, board = describe(ctx, st, mark, res, street, check, bool(res.get("meant")))
            out.alert(slack)
            out.line("%s: %s marked %s, not called" % (street, mask(mark["data"]["number"]), _status(mark["data"].get("to"))))
            said += 1
            posted = ""
            if row and live:
                try:
                    reads += 1
                    posted = ctx.write("board post", ctx.crm.message, row["uuid"], board) or ""
                    if not posted:
                        out.problem("the phone mark check posted to the board of %s but got no post id back" % street)
                except budget.BudgetExhausted:
                    raise
                except Exception as exc:  # noqa: BLE001
                    out.problem("could not post the phone mark check to the board of %s (%s)" % (street, str(exc)[:80]))
            out.tally["wrong phone marks found"] += 1
            _set_fact(subject, live, "found", ctx.now, street=street, number=mark["data"]["number"], post=posted)
            open_list.append({"id": mark["id"], "owner": owner, "street": street, "when": mark["when"].isoformat(timespec="seconds"),
                              "stray": mark["data"]["number"], "to": str(mark["data"].get("to") or ""),
                              "meant": (res["meant"]["data"]["number"] if res.get("meant") else ""), "reminded": False})
    _fallout(ctx, st, open_list)
    store.kv_set(_open_key(ctx), json.dumps(open_list[-60:]))
    newest = min(still_open) if still_open else ctx.now
    store.kv_set(kv, newest.isoformat(timespec="seconds"))
    out.found = found
    out.acted = said
    out.head = ("%d phone mark%s did not match a call" % (found, "" if found == 1 else "s")) if found else \
        ("checked %d phone mark%s, all match a call" % (len(marks_in), "" if len(marks_in) == 1 else "s"))


def _fallout(ctx, st, open_list: list[dict]) -> None:
    """Each open finding, watched: a redial of the number that should have been marked, and a good number
    still locked out the next day. Each said once. A finding is dropped after redial_hours."""
    keep = []
    zone = _zone(ctx)
    for f in open_list:
        at = _when(f.get("when"))
        if at is None or ctx.now - at > timedelta(hours=float(st["redial_hours"])):
            continue
        owner, stray, meant = f["owner"], f["stray"], f.get("meant") or ""
        later_calls = activity.events(("owner.call.made",), resource=owner, since=at + timedelta(minutes=1), until=ctx.now)
        later_marks = activity.events(activity.PHONE_STATUS, resource=owner, since=at, until=ctx.now)
        locks = str(f.get("to") or "").upper() in BAD     # a redial / locked-out number matters only for a lock-out mark
        if meant and locks and not f.get("redial_said"):
            meant_bad = [m for m in later_marks if m["data"].get("number") == meant and str(m["data"].get("to") or "").upper() in BAD]
            redial = [c for c in later_calls if c["data"].get("number") == meant
                      and not [m for m in meant_bad if m["when"] < c["when"]]]
            if redial:
                c = redial[0]
                ctx.out.alert("Phone mark check: %s was dialed again at %s on %s after the wrong mark on %s. It was never marked %s, "
                              "so it is still being called. A person fixes the marks." % (
                                  fmt_number(meant), _clock(c["when"], zone), f["street"], fmt_number(stray), _status(f["to"])))
                f["redial_said"] = True
        stray_now = [m for m in later_marks if m["data"].get("number") == stray]
        restored = stray_now and str(stray_now[-1]["data"].get("to") or "").upper() != str(f["to"]).upper()
        if restored:
            continue                                             # fixed: stop watching
        if locks and not f.get("reminded") and ctx.now - at >= timedelta(hours=20):
            ctx.out.alert("Phone mark check, still open: %s on %s is still marked %s and was never called. Good number likely locked out "
                          "until a person restores it." % (fmt_number(stray), f["street"], _status(f["to"])))
            f["reminded"] = True
        keep.append(f)
    open_list[:] = keep

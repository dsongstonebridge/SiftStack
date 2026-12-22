"""Stonebridge (Quinn step 5b, 2026-12-15): Quinn's daytime KPI check-ins and number-rotation reminders.

Jeff, 2026-12-15: he likes Ty's three short check-ins a day "so callers can pace themselves and so I have a
pulse on what's happening during the day since they're remote", but the numbers must be OUR numbers: the
same voicemail rules, Correct/Wrong marks and right-party-contact rule as the 7 AM post. So nothing here
counts anything. Each check-in runs the KPI code itself (kpi-engine/pull_kpis.py --json-out, the 7 AM
post's own pull) for today so far and only words the result.

  * pace check-ins (all but the last time): each caller's dials against the 200 floor, worked back to
    where they should be by now, conversations against 5, plus the day's texts;
  * the last time of the day is the wrap (Ty's daily capture + KPI alarms, our way): each caller's final
    numbers and the alarms worth a look (under the dial floor, under 5 conversations, too many dials per
    Correct, callbacks not returned, a count check that disagrees);
  * rotation reminders: "switch your calling number" at the listed times.

Weekdays only. Each slot posts at most once a day (remembered on the volume, so a restart never posts
twice); a slot more than 45 minutes late is skipped, never posted stale.

AGENTS_KPI_CHECKINS: off (default) | practice (posts in #quinn-ops only) | live (posts in the team channel).
AGENTS_KPI_CHECKIN_TIMES  default "12:00,16:00,20:00" (the last one is the wrap)
AGENTS_KPI_ROTATE_TIMES   default "12:00,14:00,16:00,18:00" ("" = no reminders; noon to 6 PM, Jeff 12-22)
AGENTS_KPI_CHECKIN_CHANNEL default "ai-team"; practice always goes to "quinn-ops".

Jeff, 2026-12-15: only while a COLD CALLER is actively dialing. Diego and Jeff are not cold callers
(AGENTS_KPI_CHECKIN_NOT_CALLERS, default "Diego,Jeff"). A check-in posts only when a cold caller has dials
today; a number-switch reminder only when one dialed today or on the last weekday. The first day a new
name shows up dialing, Quinn says so once ("have Quinn remind me if I've forgotten"), so a new hire is
never left without check-ins.
"""
from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import threading
from datetime import date, datetime, time as dtime, timedelta
from pathlib import Path

from . import kpi_keeper

log = logging.getLogger(__name__)

TZ = kpi_keeper.TZ
APP = kpi_keeper.APP
KPI = kpi_keeper.KPI
STATE = KPI / "checkins_state.json"
LATE = timedelta(minutes=45)
TICK_S = 60
# The calling day the pace is worked back over. Stonebridge (Jeff 2026-12-21): Frank (Francisco), the cold
# caller, is on 10 AM to 8 PM Central with an hour of breaks in there, so 9 hours of calling for the 200-dial
# floor: about 22 dials an hour from 10 AM (noon = ~44, 4 PM = ~133), the full 200 expected by 7 PM, and the
# break hour is slack. Ty's day was 9 AM to 6 PM with no break (noon = ~67).
# AGENTS_KPI_CALLING_HOURS changes the span ("09:00-18:00"); AGENTS_KPI_BREAK_MINUTES the breaks in it.
CALLING_HOURS_DEFAULT = "10:00-20:00"
BREAK_MINUTES_DEFAULT = 60


def break_minutes() -> int:
    try:
        return max(0, int(os.environ.get("AGENTS_KPI_BREAK_MINUTES") or BREAK_MINUTES_DEFAULT))
    except ValueError:
        return BREAK_MINUTES_DEFAULT


def calling_hours() -> tuple[dtime, dtime]:
    raw = (os.environ.get("AGENTS_KPI_CALLING_HOURS") or CALLING_HOURS_DEFAULT).strip()
    try:
        a, b = (x.strip() for x in raw.split("-"))
        start, end = (dtime(int(t.split(":")[0]), int(t.split(":")[1])) for t in (a, b))
        if start < end:
            return start, end
    except ValueError:
        pass
    log.warning("AGENTS_KPI_CALLING_HOURS %r is not HH:MM-HH:MM; using %s", raw, CALLING_HOURS_DEFAULT)
    a, b = CALLING_HOURS_DEFAULT.split("-")
    return dtime(int(a[:2]), int(a[3:])), dtime(int(b[:2]), int(b[3:]))


PRACTICE_CHANNEL = "micah-ops"


def mode() -> str:
    m = (os.environ.get("AGENTS_KPI_CHECKINS") or "off").strip().lower()
    return m if m in ("off", "practice", "live") else "off"


def _times(var: str, default: str) -> list[dtime]:
    raw = os.environ.get(var)
    raw = default if raw is None else raw
    out = []
    for part in raw.split(","):
        part = part.strip()
        if part:
            h, m = part.split(":")
            out.append(dtime(int(h), int(m)))
    return sorted(out)


def checkin_times() -> list[dtime]:
    return _times("AGENTS_KPI_CHECKIN_TIMES", "12:00,16:00,20:00")


def rotate_times() -> list[dtime]:
    return _times("AGENTS_KPI_ROTATE_TIMES", "12:00,14:00,16:00,18:00")   # every 2 h, first at noon, last at 6 PM (Diego's ask, Jeff 12-22)


def not_callers() -> set[str]:
    raw = os.environ.get("AGENTS_KPI_CHECKIN_NOT_CALLERS")
    raw = "Diego,Jeff" if raw is None else raw
    return {x.strip().lower() for x in raw.split(",") if x.strip()}


def cold_callers(res: dict) -> list[dict]:
    """The callers with dials today who are not the lead manager or the owner."""
    skip = not_callers()
    out = []
    for c in res.get("callers") or []:
        n = _name(c).strip()
        if int(c.get("dials") or 0) and n and n.split()[0].lower() not in skip and n.lower() not in skip:
            out.append(c)
    return out


def _last_weekday(d: date) -> date:
    d -= timedelta(days=1)
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d


def channel() -> str:
    if mode() == "practice":
        return PRACTICE_CHANNEL
    return (os.environ.get("AGENTS_KPI_CHECKIN_CHANNEL") or "ai-team").strip().lstrip("#")


# ---------------------------------------------------------------- the numbers (the KPI code's own pull)
def pull_today(day: date) -> tuple[dict | None, str]:
    out = KPI / "reports" / ("checkin_%s.json" % day.isoformat())
    out.parent.mkdir(parents=True, exist_ok=True)
    d = day.isoformat()
    try:
        r = subprocess.run([sys.executable, "pull_kpis.py", "--from", d, "--to", d, "--json-out", str(out)],
                           cwd=str(APP / "kpi-engine"), env=kpi_keeper.child_env(), capture_output=True,
                           text=True, timeout=1800)
    except Exception as exc:  # noqa: BLE001
        return None, "%s: %s" % (type(exc).__name__, exc)
    if r.returncode != 0 or not out.exists():
        tail = (r.stderr or r.stdout or "").strip().splitlines()[-1:] or ["no output"]
        return None, "the KPI code stopped (exit %s): %s" % (r.returncode, tail[0][:200])
    try:
        return json.loads(out.read_text(encoding="utf-8")), ""
    except ValueError as exc:
        return None, "the KPI numbers could not be read: %s" % exc


# ---------------------------------------------------------------- the words
def _fraction(now: datetime) -> float:
    day_start, day_end = calling_hours()
    start = datetime.combine(now.date(), day_start, TZ)
    end = datetime.combine(now.date(), day_end, TZ)
    if now <= start:
        return 0.0
    calling = (end - start) - timedelta(minutes=break_minutes())
    if calling <= timedelta(0):
        calling = end - start
    return min(1.0, (now - start) / calling)


def _clock(t) -> str:
    return "%d:%02d %s" % ((t.hour % 12) or 12, t.minute, "am" if t.hour < 12 else "pm")


def _hm(sec: int) -> str:
    sec = int(sec or 0)
    return "%dh%02dm" % (sec // 3600, sec % 3600 // 60)


def _name(c: dict) -> str:
    n = str(c.get("name") or "")
    return n.split("@")[0] if "@" in n else n


def _texts_line(nums: dict) -> str:
    if nums.get("Texts sent") is None:
        return ""
    return ("Texts: %s sent, %s replies, %s opt-outs" %
            (nums.get("Texts sent", 0), nums.get("Text replies", 0), nums.get("Opt-outs", 0)))


def render(res: dict, now: datetime, wrap: bool) -> str:
    b = res.get("bench") or {}
    floor = int(b.get("dials_floor_per_caller") or 200)
    conv_goal = int(b.get("conversations_floor_per_caller") or 5)
    frac = 1.0 if wrap else _fraction(now)
    want = int(round(floor * frac))
    nums = res.get("numbers") or {}
    ct = res.get("contact") or {}
    callers = [c for c in res.get("callers") or [] if c.get("dials")]
    who = kpi_keeper.ops_name()
    head = ("*%s: end of day, %s %d*" % (who, now.strftime("%a %b"), now.day) if wrap
            else "*%s: pace check, %s*" % (who, _clock(now)))
    lines = [head]
    if not callers:
        lines.append("No dials yet today." if not wrap else "No dials today.")
    for c in callers:
        d, conv = int(c["dials"]), int(c["conversations"])
        if wrap:
            mark = "✅" if d >= floor else "⚠️"
            lines.append("• %s: %d dials (%s floor %d) · %d convos (%s goal %d) · %d correct · %d leads · %s dialing"
                         % (_name(c), d, mark, floor, conv, "✅" if conv >= conv_goal else "⚠️", conv_goal,
                            c["correct"], c["leads"], _hm(c["dial_seconds"])))
        else:
            mark = "✅ on pace" if d >= want * 0.9 else "⚠️ behind (should be ~%d by now)" % want
            lines.append("• %s: %d dials, %s for %d · %d convos (goal %d) · %d correct · %d leads"
                         % (_name(c), d, mark, floor, conv, conv_goal, c["correct"], c["leads"]))
    team = ("Team: %s dials · %s reached · %s right-party contacts" %
            (res.get("dials", 0), nums.get("Reached", 0), ct.get("rpc", 0)))
    lines.append(team)
    tl = _texts_line(nums)
    if tl:
        lines.append(tl)
    if wrap:
        alarms = alarms_for(res)
        if alarms:
            lines.append("*Worth a look:*")
            lines.extend("• " + a for a in alarms)
        else:
            lines.append("Nothing out of line today.")
    return "\n".join(lines)


def alarms_for(res: dict) -> list[str]:
    """The day's alarms, our KPIs' goals only (the 7 AM post's own marks): one line each."""
    b = res.get("bench") or {}
    floor = int(b.get("dials_floor_per_caller") or 200)
    conv_goal = int(b.get("conversations_floor_per_caller") or 5)
    out = []
    for c in res.get("callers") or []:
        d = int(c.get("dials") or 0)
        if not d:
            continue
        n = _name(c)
        if d < floor:
            out.append("%s dialed %d, under the %d floor" % (n, d, floor))
        if int(c.get("conversations") or 0) < conv_goal:
            out.append("%s had %d conversations, under the goal of %d" % (n, c["conversations"], conv_goal))
        if d >= 50:
            corr = int(c.get("correct") or 0)
            if not corr:
                out.append("%s: no numbers marked Correct in %d dials (goal: one per 8-10 dials): check the list "
                           "being dialed" % (n, d))
            elif d / corr > 10:
                out.append("%s: %.0f dials per Correct number (goal 8-10): check the list being dialed" % (n, d / corr))
    if int(res.get("missed_not_returned") or 0):
        out.append("%d missed callback(s) not called back yet" % res["missed_not_returned"])
    ld, d = res.get("log_dials"), int(res.get("dials") or 0)
    if ld is not None and ld != d:
        out.append("count check: DataSift's call log shows %s dials, the KPI count is %d" % (ld, d))
    sp = res.get("sp_outbound")
    if sp is not None and d and abs(sp - d) > max(5, 0.05 * d):
        out.append("count check: smrtPhone shows %s outbound calls vs %d dials in DataSift" % (sp, d))
    return out


def rotate_text(now: datetime) -> str:
    return "*%s:* %s: time to switch your calling number." % (kpi_keeper.ops_name(), _clock(now))


# ---------------------------------------------------------------- posting + state
def _load() -> dict:
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save(st: dict) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(st), encoding="utf-8")


def _post(text: str) -> str:
    from .autopilot import kpisinks
    ts, err = kpisinks._post(channel(), text, kpisinks._employee("ops"))
    return "" if ts else (err or "not posted")


def due_slots(now: datetime, done: set[str]) -> list[tuple[str, dtime]]:
    """(kind, time) slots whose time has passed today, not yet posted, at most 45 minutes late."""
    if now.weekday() >= 5:
        return []
    ci = checkin_times()
    slots = [("wrap" if t == ci[-1] else "pace", t) for t in ci] + [("rotate", t) for t in rotate_times()]
    out = []
    for kind, t in slots:
        key = "%s %s" % (kind, t.strftime("%H:%M"))
        at = datetime.combine(now.date(), t, TZ)
        if key not in done and at <= now <= at + LATE:
            out.append((kind, t))
    return sorted(out, key=lambda s: (s[1], s[0] != "rotate"))


class Checkins:
    def __init__(self) -> None:
        self.last = {}

    def tick(self, now: datetime | None = None) -> None:
        if mode() == "off":
            return
        now = (now or datetime.now(TZ)).astimezone(TZ)
        st = _load()
        today = now.date().isoformat()
        if st.get("day") != today:
            st = {"day": today, "done": [], "known": st.get("known") or [], "cold_last": st.get("cold_last") or ""}
        done = set(st["done"])
        for kind, t in due_slots(now, done):
            key = "%s %s" % (kind, t.strftime("%H:%M"))
            if kind == "rotate":
                if (st.get("cold_last") or "") < _last_weekday(now.date()).isoformat():
                    done.add(key)          # no cold caller dialing: no reminder (Jeff 2026-12-15)
                    st["done"] = sorted(done)
                    _save(st)
                    continue
                text = rotate_text(now)
            else:
                res, err = pull_today(now.date())
                if res is None:
                    text = "*%s:* the %s check-in could not be worked out: %s" % (kpi_keeper.ops_name(), _clock(t), err)
                else:
                    cold = cold_callers(res)
                    if not cold:
                        done.add(key)      # nobody cold calling today: no check-in
                        st["done"] = sorted(done)
                        _save(st)
                        continue
                    st["cold_last"] = today
                    known = {x.lower() for x in st.get("known") or []}
                    new = [_name(c) for c in cold if _name(c).lower() not in known]
                    if new:
                        note = ("*" + kpi_keeper.ops_name() + ":* %s %s making dials today. Check-ins (12, 4 and 8 PM) and number-switch "
                                "reminders are on while a cold caller is dialing. If %s a new hire, add them to the "
                                "new-hire coaching so their calls get graded." % (
                                    " and ".join(new), "is" if len(new) == 1 else "are",
                                    "this is" if len(new) == 1 else "these are"))
                        if not _post(note):
                            st["known"] = sorted(set(st.get("known") or []) | set(new))
                            _save(st)
                    text = render(res, now, wrap=(kind == "wrap"))
            err = _post(text)
            self.last = {"slot": key, "at": now.isoformat(timespec="minutes"), "error": err}
            if err:
                log.warning("kpi check-in %s not posted: %s", key, err)
                continue           # tried again next minute while the slot is still fresh
            done.add(key)
            st["done"] = sorted(done)
            _save(st)

    def status(self) -> dict:
        return {"mode": mode(), "channel": channel(),
                "checkins": [t.strftime("%H:%M") for t in checkin_times()],
                "rotate": [t.strftime("%H:%M") for t in rotate_times()], "last": self.last}


KEEPER = Checkins()


def _loop(stop: threading.Event) -> None:
    while not stop.is_set():
        try:
            KEEPER.tick()
        except Exception:  # noqa: BLE001 - must outlive any one bad tick
            log.exception("kpi check-ins tick failed")
        stop.wait(TICK_S)


def start_thread() -> tuple[threading.Thread, threading.Event]:
    stop = threading.Event()
    t = threading.Thread(target=_loop, args=(stop,), name="kpi-checkins", daemon=True)
    t.start()
    log.info("kpi check-ins thread on, mode %s", mode())
    return t, stop

"""Stonebridge (Quinn #13, Jeff 2026-12-16): "Today so far", a short snapshot of OUR KPI numbers.

Jeff: "is there a reason it can't or shouldn't just be a snapshot of MY numbers that I track? ... Obviously
not the whole huge post 3 times a day ... so that nothing breaks." So nothing here counts anything: each
run calls the 7 AM post's own code (kpi-engine/pull_kpis.py --json-out, the same pull the check-ins use)
for today so far and only words a few of its numbers. It can never disagree with the 7 AM post's rules.

ONE MESSAGE A DAY, kept current. The first time of the day posts it in the KPI channel (#kpi-tracker);
each later time EDITS that same message (an edit pings nobody). If the message is gone, a new one is posted.
Weekdays only; a slot more than 45 minutes late is skipped, never posted stale; restarts never post twice
(the day's message is remembered on the volume).

AGENTS_KPI_SNAPSHOT: off (default) | practice (posts in #quinn-ops) | live (posts in AGENTS_KPI_CHANNEL).
AGENTS_KPI_SNAPSHOT_TIMES default "12:30,19:30".
"""
from __future__ import annotations

import json
import logging
import os
import threading
from datetime import date, datetime, time as dtime, timedelta

from . import kpi_checkins, kpi_keeper

log = logging.getLogger(__name__)

TZ = kpi_keeper.TZ
STATE = kpi_keeper.KPI / "snapshot_state.json"
LATE = timedelta(minutes=45)
TICK_S = 60
PRACTICE_CHANNEL = "micah-ops"


def mode() -> str:
    m = (os.environ.get("AGENTS_KPI_SNAPSHOT") or "off").strip().lower()
    return m if m in ("off", "practice", "live") else "off"


def times() -> list[dtime]:
    return kpi_checkins._times("AGENTS_KPI_SNAPSHOT_TIMES", "12:30,19:30")


def channel() -> str:
    if mode() == "practice":
        return PRACTICE_CHANNEL
    return kpi_keeper.kpi_channel()


def _n(v) -> str:
    return "-" if v is None else str(v)


def render(res: dict, now: datetime) -> str:
    """A few of the 7 AM post's own numbers, by the names the post uses."""
    nums = res.get("numbers") or {}
    lines = ["*Today so far, %s %d* (as of %s)" % (now.strftime("%a %b"), now.day, kpi_checkins._clock(now)),
             "_Not the final count. The full post comes at 7 AM the next weekday._",
             "• Dials %s · Reached %s · Conversations %s · Right-party contacts %s" % (
                 _n(nums.get("Dials")), _n(nums.get("Reached")), _n(nums.get("Conversations")),
                 _n(nums.get("Right-party contacts"))),
             "• Correct %s · Wrong %s · Dead %s · DNC %s" % (
                 _n(nums.get("Correct, all")), _n(nums.get("Wrong")), _n(nums.get("Dead")), _n(nums.get("DNC"))),
             "• Leads %s · Not interested %s · Follow-up tasks %s" % (
                 _n(nums.get("Leads")), _n(nums.get("Not interested")), _n(nums.get("Follow-up tasks")))]
    if nums.get("Texts sent") is not None:
        lines.append("• Texts %s sent · %s delivered · %s replies · %s opt-outs" % (
            _n(nums.get("Texts sent")), _n(nums.get("Texts delivered")), _n(nums.get("Text replies")),
            _n(nums.get("Opt-outs"))))
    callers = [c for c in res.get("callers") or [] if c.get("dials")]
    if callers:
        lines.append("• By caller: " + "; ".join(
            "%s %d dials, %d convos, %d leads" % (kpi_checkins._name(c), int(c["dials"]), int(c["conversations"]),
                                                  int(c["leads"])) for c in callers))
    return "\n".join(lines)


def _load() -> dict:
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save(st: dict) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(st), encoding="utf-8")


def _send(st: dict, text: str) -> str:
    """Edit today's message if there is one, else post it. Returns "" or the error."""
    from . import slack_app
    from .autopilot import kpisinks
    # Edit only a message posted to the channel the snapshot posts to now: on 2026-12-21 the switch from
    # practice to live would have edited the 12:30 practice post in #micah-ops instead of posting in the KPI channel.
    if st.get("ts") and st.get("channel_id") and st.get("target", channel()) == channel():
        ok, err = slack_app.update(st["channel_id"], st["ts"], text)
        if ok:
            return ""
        if err not in slack_app.GONE:
            return err or "not updated"
    body = {"channel": channel(), "text": text[:3900], "unfurl_links": False, "unfurl_media": False}
    body.update(slack_app.identity(kpisinks._employee("ops")))
    r = kpisinks._slack("chat.postMessage", body)
    if r.get("error") == "not_in_channel" and kpisinks._slack("conversations.join", {"channel": channel()}).get("ok"):
        r = kpisinks._slack("chat.postMessage", body)
    if r.get("ok") and r.get("ts"):
        st["ts"], st["channel_id"], st["target"] = str(r["ts"]), str(r.get("channel") or ""), channel()
        return ""
    return str(r.get("error") or "no answer")


def due(now: datetime, done: set[str]) -> list[dtime]:
    if now.weekday() >= 5:
        return []
    out = []
    for t in times():
        at = datetime.combine(now.date(), t, TZ)
        if t.strftime("%H:%M") not in done and at <= now <= at + LATE:
            out.append(t)
    return out


class Snapshot:
    def __init__(self) -> None:
        self.last = {}

    def tick(self, now: datetime | None = None, pull=None) -> None:
        if mode() == "off" or not channel():
            return
        now = (now or datetime.now(TZ)).astimezone(TZ)
        st = _load()
        today = now.date().isoformat()
        if st.get("day") != today:
            st = {"day": today, "done": []}
        done = set(st["done"])
        for t in due(now, done):
            res, err = (pull or kpi_checkins.pull_today)(now.date())
            if res is None:
                self.last = {"slot": t.strftime("%H:%M"), "error": err}
                log.warning("kpi snapshot %s: %s", t.strftime("%H:%M"), err)
                continue                    # tried again next minute while the slot is fresh
            err = _send(st, render(res, now))
            self.last = {"slot": t.strftime("%H:%M"), "at": now.isoformat(timespec="minutes"), "error": err}
            if err:
                log.warning("kpi snapshot %s not posted: %s", t.strftime("%H:%M"), err)
                continue
            done.add(t.strftime("%H:%M"))
            st["done"] = sorted(done)
            _save(st)

    def status(self) -> dict:
        return {"mode": mode(), "channel": channel(), "times": [t.strftime("%H:%M") for t in times()],
                "last": self.last}


KEEPER = Snapshot()


def _loop(stop: threading.Event) -> None:
    while not stop.is_set():
        try:
            KEEPER.tick()
        except Exception:  # noqa: BLE001 - must outlive any one bad tick
            log.exception("kpi snapshot tick failed")
        stop.wait(TICK_S)


def start_thread() -> tuple[threading.Thread, threading.Event]:
    stop = threading.Event()
    t = threading.Thread(target=_loop, args=(stop,), name="kpi-snapshot", daemon=True)
    t.start()
    log.info("kpi snapshot thread on, mode %s", mode())
    return t, stop

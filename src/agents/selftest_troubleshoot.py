"""Crash troubleshooting notes (Jeff 2026-12-21; src/agents/troubleshoot.py) and the KPI snapshot
never editing a post that sits in another channel. Zero network: the model and Slack are fakes."""
from __future__ import annotations

import os
from pathlib import Path


def run(check, tmp: Path) -> None:
    from . import config, store, troubleshoot, voice

    saved = (config.DATA_DIR, troubleshoot.ASK, config.ANTHROPIC_API_KEY)
    saved_env = {k: os.environ.get(k) for k in ("AGENTS_TROUBLESHOOT", "AGENTS_TROUBLESHOOT_DAILY")}
    config.DATA_DIR = Path(tmp) / "troubleshoot"
    store.init()
    calls = []

    def fake(system, user):
        calls.append(user)
        return ("The lead clock stopped while reading a record.\nLikely cause: a record with no owner.\n"
                "Suggested fix: skip owner-less records in leadclock.py _speed_handoff.\n"
                "Build this fix in Claude Code.", 100, 50)

    try:
        os.environ.pop("AGENTS_TROUBLESHOOT", None)
        os.environ["AGENTS_TROUBLESHOOT_DAILY"] = "2"
        # Earlier sections crash stages too and count toward today's cap: start this one from zero.
        store.kv_set("troubleshoot:count:%s" % voice._today(), "0")
        troubleshoot.ASK = fake
        tb = 'File "leadclock.py", line 9, in _speed_handoff\nKeyError: owner\nhttps://hooks.slack.com/services/T/B/x'
        out = troubleshoot.note("lead_clock", "KeyError: 'owner' token=abc123", tb, 7)
        check(out.rstrip().endswith("*Build this fix in Claude Code.*"), "the note ends with the Claude Code reminder")
        check(out.count("Build this fix in Claude Code.") == 1, "the reminder is said once, not twice")
        check("Likely cause:" in out and "Suggested fix:" in out, "the note carries the guess and the fix")
        check("best guess" in out and "Nothing was changed" in out, "the note says it is a guess and changed nothing")
        check("hooks.slack.com" not in calls[0] and "abc123" not in calls[0], "links and tokens are hidden from the model")
        troubleshoot.note("lead_clock", "x", "", 8)
        third = troubleshoot.note("lead_clock", "KeyError: boom", "", 9)
        check(len(calls) == 2, "the daily cap stops the model calls")
        check("The error was: KeyError: boom." in third and third.rstrip().endswith("*Build this fix in Claude Code.*"),
              "over the cap the note still goes out with the bare error and the reminder")

        def broken(system, user):
            raise RuntimeError("no model")
        store.kv_set("troubleshoot:count:%s" % voice._today(), "0")
        troubleshoot.ASK = broken
        out = troubleshoot.note("lead_clock", "ValueError: bad", "", 10)
        check("The error was: ValueError: bad." in out, "a failed model call never stops the note")

        os.environ["AGENTS_TROUBLESHOOT"] = "0"
        check(troubleshoot.note("lead_clock", "x", "", 11) == "", "AGENTS_TROUBLESHOOT=0 turns it off")
    finally:
        config.DATA_DIR, troubleshoot.ASK, config.ANTHROPIC_API_KEY = saved
        for k, v in saved_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    _snapshot_checks(check)


def _snapshot_checks(check) -> None:
    from . import kpi_snapshot, slack_app
    from .autopilot import kpisinks

    saved = (slack_app.update, kpisinks._slack, kpi_snapshot.channel, slack_app.identity, kpisinks._employee)
    edits, posts = [], []
    try:
        slack_app.update = lambda ch, ts, text: (edits.append((ch, ts)) or (True, ""))
        kpisinks._slack = lambda method, body: (posts.append(body["channel"]) or {"ok": True, "ts": "2.0", "channel": "CLIVE"})
        slack_app.identity = lambda emp: {}
        kpisinks._employee = lambda dept: None
        kpi_snapshot.channel = lambda: "kpi-tracker"
        st = {"ts": "1.0", "channel_id": "CPRACTICE", "target": "micah-ops"}
        check(kpi_snapshot._send(st, "x") == "" and not edits and posts == ["kpi-tracker"],
              "a post made in practice is not edited once the snapshot is live: a new post goes to the live channel")
        check(st.get("target") == "kpi-tracker" and st.get("channel_id") == "CLIVE", "the new post's channel is kept")
        kpi_snapshot._send(st, "y")
        check(edits == [("CLIVE", "2.0")] and len(posts) == 1, "the later run edits the live post")
    finally:
        (slack_app.update, kpisinks._slack, kpi_snapshot.channel, slack_app.identity, kpisinks._employee) = saved

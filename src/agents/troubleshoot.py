"""A short troubleshooting note when a scheduled job crashes (Jeff 2026-12-21).

Jeff: "just say a quick troubleshooting recommendation that reminds me to go build the fix in Claude Code."
Micah never fixes anything himself. When a scheduled stage crashes (worker._fail, the same once-a-day
branch that posts the plain crash issue), one model call reads the error and the end of the traceback and
writes at most three short lines: what broke, the best guess why, the fix to make. The post always ends
with "Build this fix in Claude Code." and says the cause is a guess.

Kept apart from voice.rewrite on purpose: the issue voice and its judge refuse any cause or next step
the post does not state, so a recommendation would never get through there.

Settings: AGENTS_TROUBLESHOOT=0 turns it off. AGENTS_TROUBLESHOOT_DAILY caps the model calls a day
(default 5). With no model key, over the cap, or a failed call, the note still goes out with the bare
error, so the reminder is never lost.
"""
from __future__ import annotations

import logging
import os
import re

from . import config, store, voice

log = logging.getLogger(__name__)

REMINDER = "Build this fix in Claude Code."
ASK = None                       # tests: (system, user) -> (text, tokens_in, tokens_out)

SYSTEM = """You help the owner of a small real estate business. One of his automated jobs crashed.
You get the job's name, the error and the end of the Python traceback.
Write at most three short lines, plain words, no headings, no code blocks:
1. What broke, in everyday words.
2. Your best guess at why, starting with "Likely cause:". Say it is a guess when you are not sure.
3. The fix to make, starting with "Suggested fix:". Name the file and function from the traceback.
Never claim the fix is made. Never suggest turning off a safety check, spending money or texting anyone.
Never repeat a password, key, token or web link from the error."""


def enabled() -> bool:
    return (os.environ.get("AGENTS_TROUBLESHOOT") or "1").strip() != "0"


def _daily_cap() -> int:
    try:
        return max(0, int(os.environ.get("AGENTS_TROUBLESHOOT_DAILY") or 5))
    except ValueError:
        return 5


# Whole words only: "KeyError: 'owner'" is the error itself and must stay; "token=abc" and "api_key: x" go.
_SECRET = re.compile(r"(https?://\S+|\bbearer\s+\S+|\b(?:api[_-]?key|key|token|secret|password)\b\s*[=:]\s*\S+|\bxox[a-z]-\S+)", re.I)


def _scrub(text: str) -> str:
    return _SECRET.sub("[hidden]", text or "")


def _guess(stage: str, err: str, tb: str, task_id=None) -> str:
    if not (ASK or config.ANTHROPIC_API_KEY):
        return ""
    count_key = "troubleshoot:count:%s" % voice._today()
    n = int(store.kv_get(count_key) or 0)
    if n >= _daily_cap():
        return ""
    user = "Job: %s\nError: %s\n\nEnd of traceback:\n%s" % (stage, _scrub(err)[:600], _scrub(tb)[-2500:])
    try:
        text, tin, tout = (ASK or voice._ask_claude)(SYSTEM, user)
    except Exception as exc:  # noqa: BLE001  (a failed guess never stops the note)
        log.warning("troubleshoot guess failed (%s)", str(exc)[:120])
        return ""
    store.kv_set(count_key, str(n + 1))
    voice._book(task_id, tin, tout)
    lines = [ln.strip(" -*") for ln in (text or "").strip().splitlines() if ln.strip()]
    lines = [ln for ln in lines if REMINDER.lower() not in ln.lower()][:3]
    return _scrub("\n".join(lines))


def note(stage: str, err: str, tb: str = "", task_id=None) -> str:
    """The troubleshooting post for one crash, or "" when the feature is off."""
    if not enabled():
        return ""
    name = voice.stage_name(stage)
    body = _guess(stage, err, tb, task_id)
    if not body:
        body = "The error was: %s" % (_scrub(err)[:300].rstrip(". ") or "unknown") + "."
    return ":wrench: *Troubleshooting: %s crashed* (task %s)\n%s\n_A best guess, not a confirmed cause. " \
           "Nothing was changed._\n*%s*" % (name, task_id if task_id is not None else "-", body, REMINDER)

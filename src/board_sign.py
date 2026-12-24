"""Sign every message board post a program makes (Jeff, 2026-12-21).

Every post goes out under one CRM user's API key, so a program's note looked like a person typed it.
Jeff: "any time an agent posts a note to a property on its message board ... it signs its name",
globally, for every agent and for Claude. So each post a program makes starts with a line like

    Russell here,
    NEW LEAD CALL NOTES 12-21. ...

Who signs:
  * a job on Micah's Fly box: the agent the job belongs to (Dylan, Jodee, Russell, Micah), set by the
    worker around each task (signing_as); anything else on the box signs as Micah;
  * anything run on Jeff's PC or by Claude in a session: Claude.
  AGENTS_BOARD_SIGNER overrides the default for a process.

How: the CRM clients call sign_request() on every request. A POST or PATCH to a property or owner
message board (never a pin/unpin) gets the signature added to its "message"; a post already signed by
one of us keeps the one it has. A read of a board gets the signature taken back off each post (the
signer kept in "signed_by"), so every "is my post already there?" check keeps comparing the bare text and
an old unsigned post still counts as the same post. Posts people type are never changed: a write only
goes through here when a program sends it, and only our names are ever stripped.
"""
from __future__ import annotations

import os
import re
import threading
from contextlib import contextmanager

AGENT_NAMES = ("Claude", "Micah", "Dylan", "Atlas", "Jodee", "Diggs", "Russell", "Quinn")
MAX_LEN = 4000

_local = threading.local()
_BOARD = re.compile(r"/api/internal/(?:property|owner)/[^/?]+/message/(?:([^/?]+)/)?(?:\?.*)?$")
_SIG = re.compile(r"^\s*(%s) here,[ \t]*(?:\r?\n|$)" % "|".join(AGENT_NAMES))


def default_signer() -> str:
    env = (os.environ.get("AGENTS_BOARD_SIGNER") or "").strip()
    if env:
        return env
    return "Micah" if os.environ.get("FLY_APP_NAME") else "Claude"


def signer() -> str:
    return getattr(_local, "who", None) or default_signer()


@contextmanager
def signing_as(name: str | None):
    """Posts made on this thread inside the block are signed by `name` (an agent's display name)."""
    prev = getattr(_local, "who", None)
    _local.who = (name or "").strip() or None
    try:
        yield
    finally:
        _local.who = prev


def signed_by(text: str) -> str:
    m = _SIG.match(text or "")
    return m.group(1) if m else ""


def sign(text: str, who: str | None = None) -> str:
    """The text with "<who> here," on its own first line; a text one of us already signed is kept."""
    if not isinstance(text, str) or not text.strip() or signed_by(text):
        return text
    out = "%s here,\n%s" % (who or signer(), text)
    if len(out) > MAX_LEN and len(text) <= MAX_LEN:
        out = out[:MAX_LEN]
    return out


def strip(text: str) -> str:
    """The text without our signature line (people's posts come back unchanged)."""
    if not isinstance(text, str):
        return text
    m = _SIG.match(text)
    return text[m.end():] if m else text


def board_path(url: str) -> bool:
    m = _BOARD.search(url or "")
    return bool(m) and (m.group(1) or "") not in ("pin", "unpin")


def sign_request(method: str, url: str, body):
    """The body to send: a program's post or edit to a message board gets signed; anything else as is."""
    if (method or "GET").upper() not in ("POST", "PATCH", "PUT") or not board_path(url):
        return body
    if isinstance(body, dict) and isinstance(body.get("message"), str):
        body = dict(body, message=sign(body["message"]))
    return body


def _strip_row(row):
    if isinstance(row, dict) and isinstance(row.get("message"), str):
        who = signed_by(row["message"])
        if who:
            row = dict(row, message=strip(row["message"]), signed_by=who)
    return row


def strip_response(method: str, url: str, got):
    """A board read (or a post's own reply) with our signature taken off each post's message."""
    if not board_path(url):
        return got
    if isinstance(got, list):
        return [_strip_row(r) for r in got]
    if isinstance(got, dict):
        for k in ("results", "data", "items"):
            if isinstance(got.get(k), list):
                return dict(got, **{k: [_strip_row(r) for r in got[k]]})
        return _strip_row(got)
    return got

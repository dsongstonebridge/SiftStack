"""Addresses in Slack posts become links to the DataSift record (Stonebridge, Jeff 2026-12-16).

"When they mention the address it's in blue and I can just click it and it takes me there, very
similarly to how they're linked in the Assignments." Every agent post goes out through
slack_app.post / slack_app.update, so the link is added there, once, for the whole team.

HOW IT KNOWS WHICH RECORD. A record's address and its uuid are only together where a record is read
(stages.addr, the CRM reads). That moment is noted here: this street = this record. At send time an
exact match of a noted street in the post becomes <record link|the street as written>. Nothing else
changes: the stored text, the once-a-day keys, board notes, files and logs keep the plain address,
because only the two Slack send functions call link().

SAFE BY DESIGN:
  * A street noted for two different records (a duplicate, two units) is never linked.
  * A street must start with a house number, and a match must stand alone (11 Main St never links
    inside 211 Main St).
  * Text already inside <...> (a link, a mention) or inside `code` is left alone.
  * Anything that fails leaves the post exactly as it was. AGENTS_RECORD_LINKS=0 turns it off.
"""
from __future__ import annotations

import logging
import os
import re
import threading
import time

log = logging.getLogger(__name__)

RECORD_URL = "https://app.reisift.io/records/properties/%s/details"
AMBIGUOUS = "-"
_LOCK = threading.Lock()
_MAP: dict[str, str] = {}          # normalized street -> uuid, or AMBIGUOUS
_LOADED = [0.0]
_RELOAD_S = 120
_TABLE = "CREATE TABLE IF NOT EXISTS ap_reclinks (street TEXT PRIMARY KEY, uuid TEXT, at TEXT)"
_HOUSE = re.compile(r"^\d+[A-Za-z]?\s+\S")
_PROTECT = re.compile(r"```.*?```|`[^`\n]*`|<[^<>\n]*>", re.S)
_UUID = re.compile(r"^[0-9a-fA-F-]{32,36}$")


def on() -> bool:
    return (os.environ.get("AGENTS_RECORD_LINKS") or "1").strip() not in ("0", "off", "false", "no")


def norm(street: str) -> str:
    return re.sub(r"\s+", " ", str(street or "")).strip().strip(",.").lower()


def _db():
    from . import store
    return store._db()


def _load(force: bool = False) -> None:
    if not force and time.time() - _LOADED[0] < _RELOAD_S:
        return
    try:
        with _db() as c:
            c.execute(_TABLE)
            rows = c.execute("SELECT street, uuid FROM ap_reclinks").fetchall()
        with _LOCK:
            for r in rows:
                _MAP[r[0]] = r[1]
    except Exception as exc:  # noqa: BLE001  (no store: links from this process only)
        log.debug("reclinks load: %s", exc)
    _LOADED[0] = time.time()


def note(street: str, uuid: str) -> None:
    """This street belongs to this record. Never raises."""
    try:
        key, uuid = norm(street), str(uuid or "").strip()
        if not key or not _UUID.match(uuid) or not _HOUSE.match(key) or len(key) < 6:
            return
        _load()
        with _LOCK:
            had = _MAP.get(key)
            if had == uuid or had == AMBIGUOUS:
                return
            val = uuid if had is None else AMBIGUOUS
            _MAP[key] = val
        from . import store
        with _db() as c:
            c.execute(_TABLE)
            row = c.execute("SELECT uuid FROM ap_reclinks WHERE street=?", (key,)).fetchone()
            if row is not None and row[0] not in (val, uuid):
                val = AMBIGUOUS
                with _LOCK:
                    _MAP[key] = val
            c.execute("INSERT INTO ap_reclinks (street, uuid, at) VALUES (?, ?, ?) ON CONFLICT(street) DO UPDATE SET "
                      "uuid=excluded.uuid, at=excluded.at", (key, val, store.now()))
    except Exception as exc:  # noqa: BLE001
        log.debug("reclinks note: %s", exc)


def note_record(rec) -> None:
    """Note a record as the CRM returns it (address as a dict or a string, uuid on the record)."""
    try:
        if not isinstance(rec, dict):
            return
        a = rec.get("address")
        street = a if isinstance(a, str) else ((a or {}).get("street") or "")
        if isinstance(a, str):
            street = a.split(",")[0]
        note(street, rec.get("uuid") or "")
    except Exception:  # noqa: BLE001
        pass


def _bounded(text_l: str, i: int, j: int) -> bool:
    before = text_l[i - 1] if i > 0 else " "
    after = text_l[j] if j < len(text_l) else " "
    return not before.isalnum() and not after.isalnum()


def link(text: str) -> str:
    """The post with every noted street turned into a record link. Never raises; off = unchanged."""
    if not text or not on():
        return text
    try:
        _load()
        with _LOCK:
            items = [(k, u) for k, u in _MAP.items() if u != AMBIGUOUS]
        if not items:
            return text
        low = text.lower()
        guarded = [False] * len(text)
        for m in _PROTECT.finditer(text):
            for k in range(m.start(), m.end()):
                guarded[k] = True
        spans = []
        for key, uuid in sorted(items, key=lambda kv: -len(kv[0])):
            start = low.find(key)
            while start != -1:
                end = start + len(key)
                if _bounded(low, start, end) and not any(guarded[start:end]):
                    spans.append((start, end, uuid))
                    for k in range(start, end):
                        guarded[k] = True
                start = low.find(key, end)
        if not spans:
            return text
        out, last = [], 0
        for s, e, uuid in sorted(spans):
            shown = text[s:e].replace("|", "/")
            out.append(text[last:s])
            out.append("<%s|%s>" % (RECORD_URL % uuid, shown))
            last = e
        out.append(text[last:])
        return "".join(out)
    except Exception as exc:  # noqa: BLE001
        log.debug("reclinks link: %s", exc)
        return text

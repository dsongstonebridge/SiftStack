"""Did our texts actually arrive? (Jeff, 2026-10-09)

"Sent" in the outbox only means smrtPhone accepted the message. Whether the
carrier delivered it is a separate answer that arrives later, and nothing here
read it, so a wording carriers blocked as spam went out 19 times over three
days ("I hope I'm not being a bother ... Would a short call work?", 16 blocked
with 30007) and every report said "sent".

smrtPhone's SMS log carries the answer per message in `delivery_status`
(delivered / undelivered / sent) and `delivery_code` (the carrier error, Twilio
numbering). The log only returns columns that are asked for, which is why the
reply poll never saw them.

Each pass:
  * records every newly undelivered outbound text (once, by log id);
  * posts one #SMS message listing them, with what each code means;
  * names any wording carriers have blocked as spam (30007) 3+ times in 7
    days, so it can be retired before it burns more sends;
  * adds numbers the carrier says can never take a text (30005 unknown number,
    30006 landline) to the do-not-text list, like a smrtPhone landline refusal.
Read-only toward smrtPhone; the only writes are local (table + suppression)
and the Slack post.
"""
from __future__ import annotations

import html
import logging
import re
from datetime import datetime, timedelta, timezone

from . import config, store
from .knowledge import touches

log = logging.getLogger(__name__)

EXTRA_COLUMNS = ["delivery_status", "delivery_code"]

CODE_MEANING = {
    "30003": "phone unreachable (off, out of service area)",
    "30004": "recipient blocked us",
    "30005": "number does not exist",
    "30006": "landline or carrier cannot take texts",
    "30007": "BLOCKED BY CARRIER AS SPAM (message content)",
    "30008": "unknown carrier error",
}
NEVER_TEXTABLE = {"30005", "30006"}
# 30003 can be a phone that is only switched off, so one is not proof. Two on
# the same number means texts cannot reach it: stop TEXTING it and post a board
# note. Never do-not-call: Jeff keeps calling these (2026-10-12).
UNREACHABLE_CODE = "30003"
UNREACHABLE_LIMIT = 2
SPAM_CODE = "30007"
WORDING_ALARM = 3       # spam blocks of one wording within WORDING_DAYS
WORDING_DAYS = 7
# Wordings Jeff is watching himself: label -> (count blocks since, his limit).
# While watched, the general 3-in-7-days "retire it" line is not shown for it;
# every new block posts "N of LIMIT", and at the limit the post says to remove
# it. The agent does NOT remove it on its own: Jeff decides.
# Example entry (label as wording_of() gives it):
#   'touch 3: "Hey {first}! {sender} here. ..."': ("2026-12-14", 4),
# First use 2026-12-14: Jeff watched heir touch 3 "I buy houses around {city}
# and I'd take {addr} exactly as it is" (limit 4); it reached 3 the same
# morning and he retired it, so the entry was removed.
WATCHED_WORDINGS: dict[str, tuple[str, int]] = {}

SCHEMA = """
CREATE TABLE IF NOT EXISTS delivery_failures (
    log_id      INTEGER PRIMARY KEY,
    phone       TEXT,
    from_number TEXT,
    status      TEXT,
    code        TEXT,
    body        TEXT,
    wording     TEXT,
    seen_at     TEXT NOT NULL,
    posted      INTEGER NOT NULL DEFAULT 0
)
"""


def _templates() -> list[tuple[str, str]]:
    """(label, literal mark) for every owner/heir touch wording."""
    out = []
    pools = list(touches.POOLS) + list(getattr(touches, "HEIR_POOLS", []))
    for n, (named, noname) in enumerate(pools, start=1):
        touch_no = (n - 1) % 4 + 1
        for template in list(named) + list(noname):
            literals = [p.strip() for p in re.split(r"\{[a-z]+\}", template)]
            mark = max(literals, key=len).lower()
            if len(mark) >= 18:
                out.append((f"touch {touch_no}: \"{template[:70]}...\"", mark[:60]))
    return out


_TEMPLATES = _templates()


def wording_of(body: str) -> str:
    text = re.sub(r"\s+", " ", (body or "").lower())
    for label, mark in _TEMPLATES:
        if mark in text:
            return label
    # Not a current pool wording (a retired one, or a hand-typed text). Key it
    # on the words after the greeting, so "Hey Billy! I hope..." and "Hey
    # Deborah! I hope..." count as the same wording.
    words = text.split()[2:]
    key = " ".join(w for w in words if not any(ch.isdigit() for ch in w))[:45]
    return f"other: \"...{key}...\""


# Old DataTables log ids were ~142M on 2026-12-01; new-API segment ids start
# above 340M. Anything below this was keyed by the retired log.
OLD_LOG_ID_CEILING = 300_000_000


def _fetch(pages: int) -> list[dict]:
    """Recent SMS rows with delivery status (old row shape; see reconcile)."""
    from . import reconcile

    return reconcile.fetch_log(pages=pages)


def _fetch_datatables(pages: int) -> list[dict]:
    """The retired DataTables reader, kept for reference only."""
    from . import reconcile

    session = reconcile._session()
    cols = list(reconcile.COLUMNS) + EXTRA_COLUMNS
    rows: list[dict] = []
    for page in range(pages):
        form = {"draw": "1", "start": str(page * 200), "length": "200",
                "search[value]": "", "search[regex]": "false",
                "order[0][column]": "0", "order[0][dir]": "desc"}
        for i, col in enumerate(cols):
            form[f"columns[{i}][data]"] = col
            form[f"columns[{i}][name]"] = col
            form[f"columns[{i}][searchable]"] = "true"
            form[f"columns[{i}][orderable]"] = "true"
            form[f"columns[{i}][search][value]"] = ""
            form[f"columns[{i}][search][regex]"] = "false"
        resp = session.post(reconcile.BASE + reconcile.LOG_PATH, data=form, timeout=90)
        if resp.status_code != 200:
            raise RuntimeError(f"HTTP {resp.status_code} from the SMS log")
        try:
            page_rows = resp.json().get("data") or []
        except ValueError:
            raise RuntimeError("smrtPhone session expired") from None
        if not page_rows:
            break
        rows.extend(page_rows)
    return rows


def record(rows: list[dict]) -> list[dict]:
    """Store newly undelivered outbound texts. Returns the new ones."""
    new = []
    with store.tx() as c:
        c.execute(SCHEMA)
        for r in rows:
            if (r.get("direction") or "").lower() != "outbound":
                continue
            status = (r.get("delivery_status") or "").lower()
            if status not in ("undelivered", "failed"):
                continue
            body = html.unescape(r.get("content") or "")
            raw_id = str(r.get("id") or "")
            if not raw_id.isdigit():
                # An API send with no message_id (new logs API, 2026-12): key
                # it on the segment id (344M+, far above the old 142M ids).
                raw_id = str(r.get("seg_id") or "")
                # The old log already recorded some of these under an old id.
                # Same phone + text + code stored under an OLD-space id means
                # it is that same failure; do not store or post it again.
                if c.execute(
                    "SELECT 1 FROM delivery_failures WHERE phone=? AND body=? AND code=?"
                    " AND log_id < ? LIMIT 1",
                    (store.clean_phone(r.get("toNum")), body,
                     str(r.get("delivery_code") or ""), OLD_LOG_ID_CEILING)).fetchone():
                    continue
            item = {
                "log_id": int(raw_id) if raw_id.isdigit() else 0,
                "phone": store.clean_phone(r.get("toNum")),
                "from_number": r.get("fromNum") or "",
                "status": status,
                "code": str(r.get("delivery_code") or ""),
                "body": body,
                "wording": wording_of(body),
            }
            if not item["log_id"]:
                continue
            cur = c.execute(
                "INSERT OR IGNORE INTO delivery_failures"
                " (log_id, phone, from_number, status, code, body, wording, seen_at)"
                " VALUES (?,?,?,?,?,?,?,?)",
                (item["log_id"], item["phone"], item["from_number"], item["status"],
                 item["code"], item["body"], item["wording"], store.now()))
            if cur.rowcount == 1:
                new.append(item)
    return new


def blocked_wordings() -> dict[str, int]:
    """Spam-blocked (30007) count per wording over the last WORDING_DAYS."""
    since = (datetime.now(timezone.utc) - timedelta(days=WORDING_DAYS)).isoformat(timespec="seconds")
    with store.tx() as c:
        c.execute(SCHEMA)
        rows = c.execute(
            "SELECT wording, count(*) FROM delivery_failures WHERE code=? AND seen_at>=?"
            " GROUP BY wording", (SPAM_CODE, since)).fetchall()
    return {w: n for w, n in rows}


def watched_counts() -> dict[str, tuple[int, int]]:
    """Watched wording -> (spam blocks since its start date, Jeff's limit)."""
    out = {}
    with store.tx() as c:
        c.execute(SCHEMA)
        for wording, (since, limit) in WATCHED_WORDINGS.items():
            n = c.execute("SELECT count(*) FROM delivery_failures WHERE code=? AND wording=?"
                          " AND seen_at>=?", (SPAM_CODE, wording, since)).fetchone()[0]
            out[wording] = (n, limit)
    return out


def unreachable_phones(phones: set[str] | None = None) -> list[str]:
    """Numbers with UNREACHABLE_LIMIT or more 30003 failures (all, or just `phones`)."""
    with store.tx() as c:
        c.execute(SCHEMA)
        rows = c.execute(
            "SELECT phone FROM delivery_failures WHERE code=? AND phone<>''"
            " GROUP BY phone HAVING count(*)>=?", (UNREACHABLE_CODE, UNREACHABLE_LIMIT)).fetchall()
    found = [r[0] for r in rows]
    return [p for p in found if phones is None or p in phones]


def unreachable_note(phone: str) -> str:
    p = store.clean_phone(phone)
    pretty = f"({p[:3]}) {p[3:6]}-{p[6:]}" if len(p) == 10 else phone
    return (f"Texts to {pretty} are not going through: the carrier reported the phone "
            f"unreachable / out of service on {UNREACHABLE_LIMIT}+ texts. The SMS agent "
            "stopped texting this number. Calling is NOT affected, keep calling it.")


def stop_unreachable(phone: str) -> dict:
    """Stop TEXTING a number the carrier keeps calling unreachable (30003).

    Jeff, 2026-10-12: never mark it do-not-call in DataSift, he still calls it.
    The stop is the agent's own local do-not-text list; the record gets one
    Message Board note saying the texts are not going through. The note posts
    once per phone; under DRY_RUN, or if the post fails, it retries next pass.
    """
    from . import crm

    store.suppress(phone, f"carrier {UNREACHABLE_CODE} x{UNREACHABLE_LIMIT}+: texts unreachable")
    store.cancel_queued(phone, f"carrier {UNREACHABLE_CODE} repeatedly, texts unreachable")
    key = f"unreachable-note:{store.clean_phone(phone)}"
    if store.get_meta(key):
        return {"note": "already posted"}
    record_uuid = (store.lookup_phone(phone) or {}).get("record_uuid") or ""
    if not record_uuid:
        return {"note": "no record for this number"}
    if config.DRY_RUN:
        log.info("DRY_RUN board note on %s: %s", record_uuid, unreachable_note(phone))
        return {"note": "dry run"}
    res = crm.post_note(record_uuid, unreachable_note(phone))
    if isinstance(res, dict) and res.get("error"):
        log.warning("unreachable note on %s failed: %s", record_uuid, res["error"])
        return {"note": "failed", "error": res["error"]}
    store.set_meta(key, store.now())
    return {"note": "posted", "record": record_uuid}


def _message(new: list[dict]) -> str:
    lines = [f"{len(new)} text(s) NOT delivered:"]
    for it in new:
        mapped = store.lookup_phone(it["phone"]) or {}
        who = mapped.get("address") or it["phone"]
        meaning = CODE_MEANING.get(it["code"], f"code {it['code'] or 'none'}")
        lines.append(f"- {who} ({it['phone'][-4:]}) from ...{it['from_number'][-4:]}: {meaning}"
                     f" | {it['wording']}")
    # Only wordings still in the touch pools: a retired one (or a text typed by
    # hand) labels as "other:" and cannot be retired again, so naming it on
    # every alert read as if it were still being sent (Jeff, 2026-10-12).
    try:
        from .wording_retire import retired
        gone = {x.get("label") for x in retired()}
    except Exception:  # noqa: BLE001
        gone = set()
    hot = {w: n for w, n in blocked_wordings().items()
           if n >= WORDING_ALARM and not w.startswith("other:") and w not in WATCHED_WORDINGS and w not in gone}
    for w, n in sorted(hot.items(), key=lambda x: -x[1]):
        lines.append(f"WORDING BLOCKED AS SPAM {n}x in {WORDING_DAYS} days, retire it: {w}")
    new_spam = {it["wording"] for it in new if it["code"] == SPAM_CODE}
    for w, (n, limit) in watched_counts().items():
        if w not in new_spam:
            continue
        since = WATCHED_WORDINGS[w][0]
        if n >= limit:
            lines.append(f"JEFF: WATCHED WORDING HIT YOUR LIMIT, blocked as spam {n}x since {since}"
                         f" (limit {limit}). Time to remove it: {w}")
        else:
            lines.append(f"Watched wording blocked as spam {n} of {limit} since {since}: {w}")
    suppressed = [it for it in new if it["code"] in NEVER_TEXTABLE]
    if suppressed:
        lines.append(f"{len(suppressed)} number(s) can never take a text and were added to the"
                     " do-not-text list.")
    dead = unreachable_phones({it["phone"] for it in new if it["code"] == UNREACHABLE_CODE})
    if dead:
        lines.append(f"{len(dead)} number(s) unreachable {UNREACHABLE_LIMIT}+ times, texts stopped (calls"
                     " not affected) and a board note posted: "
                     + ", ".join("..." + p[-4:] for p in dead))
    return "\n".join(lines)


def run(pages: int = 2) -> dict:
    """One delivery pass. Never raises into the worker."""
    try:
        rows = _fetch(pages)
    except Exception as exc:  # noqa: BLE001
        return {"error": str(exc)}
    new = record(rows)
    for it in new:
        if it["code"] in NEVER_TEXTABLE and it["phone"]:
            store.suppress(it["phone"], f"carrier {it['code']}: {CODE_MEANING[it['code']]}")
            store.cancel_queued(it["phone"], f"carrier {it['code']}, cannot take sms")
    for phone in unreachable_phones({it["phone"] for it in new
                                     if it["code"] == UNREACHABLE_CODE and it["phone"]}):
        stop_unreachable(phone)
    retired_now = []
    if any(it["code"] == SPAM_CODE for it in new):
        # Jeff 2026-12-16: a wording blocked 3+ times and on 20%+ of its sends in 7 days is retired; Quinn posts
        # it with a proposed replacement. Done before the alert so the alert can say so.
        try:
            from . import wording_retire
            retired_now = [x["label"] for x in wording_retire.run()]
        except Exception as exc:  # noqa: BLE001
            log.warning("wording retire failed: %s", exc)
    if new:
        from . import escalate

        msg = _message(new)
        for lab in retired_now:
            msg += "\n" + f"RETIRED automatically (see {wording_retire._ops_name()}'s post for the proposed replacement): {lab}"
        ok = escalate.alert("SMS delivery problem", msg, kind="delivery")
        if ok:
            with store.tx() as c:
                c.executemany("UPDATE delivery_failures SET posted=1 WHERE log_id=?",
                              [(it["log_id"],) for it in new])
        log.warning("delivery: %s new undelivered text(s)", len(new))
    return {"new_failures": len(new), "checked": len(rows), "retired": retired_now}


def summary_today(since_utc: str) -> dict:
    """For check-ins: undelivered since a UTC timestamp, by code and wording."""
    with store.tx() as c:
        c.execute(SCHEMA)
        rows = c.execute("SELECT code, wording FROM delivery_failures WHERE seen_at>=?",
                         (since_utc,)).fetchall()
    out: dict = {}
    for code, wording in rows:
        out.setdefault(code, {}).setdefault(wording, 0)
        out[code][wording] += 1
    return out

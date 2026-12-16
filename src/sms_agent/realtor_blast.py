"""Realtor text blast: one text to agents at Tulsa discount brokerages, from one number.

Jeff, 2026-12-16. These people are NOT in DataSift, so the list lives in a spreadsheet and in the
`realtor_blast` table of the SMS agent's own database. Nothing here reads or writes the CRM.

    python src/sms_agent/realtor_blast.py load  --sheet output/realtor_blast/tulsa_discount_realtors_2026-12-17.xlsx
    python src/sms_agent/realtor_blast.py stage --day 1          # shows every text, sends nothing
    python src/sms_agent/realtor_blast.py send  --day 1 --confirm # sends, paced, from the realtor number
    python src/sms_agent/realtor_blast.py status
    python src/sms_agent/realtor_blast.py export                  # results back to a sheet

Rules (Jeff, 2026-12-16):
- Sends only from the number in the "Realtor" pool (918-921-7981), never the seller pool, and only
  over the API: the browser fallback cannot choose the sending number.
- At most SMS_AGENT_REALTOR_DAILY_CAP (default 50) texts a day from that number, counting every send
  from it that day. Whoever is not reached rolls to the next day.
- The wording is Jeff's. The wordings file holds his version plus close variations, one block per
  wording, separated by a line of three dashes; they are rotated evenly. `{first}` becomes the
  agent's first name. Nothing sends while the file is missing or still holds a placeholder.
- Anyone opted out (the agent's suppression list) is skipped. One text per agent, ever.
- A reply never gets an automatic answer. engine.handle_inbound hands it to `handle_reply()` here:
  STOP / wrong number is honored like any other, everything else is posted to #SMS tagging Jeff.
"""
from __future__ import annotations

import argparse
import csv
import logging
import random
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    __package__ = "sms_agent"  # noqa: A001

from . import config, store  # noqa: E402

log = logging.getLogger(__name__)

POOL_NAME = config._env("SMS_AGENT_REALTOR_POOL", "Realtor")
DAILY_CAP = int(config._env("SMS_AGENT_REALTOR_DAILY_CAP", "50"))
GAP_MIN = int(config._env("SMS_AGENT_REALTOR_GAP_MIN", "180"))   # seconds between texts
GAP_MAX = int(config._env("SMS_AGENT_REALTOR_GAP_MAX", "360"))
SLACK_ID = config._env("SMS_AGENT_REALTOR_SLACK_ID", "")       # Jeff
# Next to the database, so on the Fly box both live on the saved volume (/data/sms_agent/realtor_blast).
BLAST_DIR = Path(config._env("SMS_AGENT_REALTOR_DIR", str(config.DATA_DIR / "realtor_blast")))
WORDINGS = Path(config._env("SMS_AGENT_REALTOR_WORDINGS", str(BLAST_DIR / "wordings.txt")))
EXPORT = BLAST_DIR / "realtor_blast_results.csv"
PLACEHOLDER = re.compile(r"\[|\]|TODO|PLACEHOLDER|XXX|<|>", re.I)

SCHEMA = """
CREATE TABLE IF NOT EXISTS realtor_blast (
    phone       TEXT PRIMARY KEY,
    agent       TEXT,
    first       TEXT,
    brokerage   TEXT,
    license     TEXT,
    phone_label TEXT,
    source      TEXT,
    day         INTEGER,
    wording     INTEGER,
    status      TEXT DEFAULT 'ready',   -- ready | sent | failed | skipped
    note        TEXT,
    sent_at     TEXT,
    sms_id      TEXT,
    from_number TEXT,
    reply       TEXT,
    replied_at  TEXT,
    opted_out   INTEGER DEFAULT 0
);
"""


def init() -> None:
    store.init()
    store._conn().executescript(SCHEMA)  # not inside tx(): executescript commits on its own


def lookup(phone: str) -> Optional[dict]:
    """The realtor row for this number, or None. Never raises: the reply path calls it first."""
    p = store.clean_phone(phone)
    if not p:
        return None
    try:
        with store.tx() as c:
            row = c.execute("SELECT * FROM realtor_blast WHERE phone=?", (p,)).fetchone()
    except Exception:  # noqa: BLE001 - table not created yet = not a realtor
        return None
    return dict(row) if row else None


def realtor_number() -> str:
    for name, nums in config.number_pools().items():
        if (name or "").strip().lower() == POOL_NAME.strip().lower() and nums:
            return nums[0]
    return ""


# ------------------------------------------------------------------------------------------ load
def _rows_from_sheet(path: Path) -> list[dict]:
    if path.suffix.lower() in (".xlsx", ".xlsm"):
        import openpyxl
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        ws = wb["Send list"] if "Send list" in wb.sheetnames else wb.worksheets[0]
        it = ws.iter_rows(values_only=True)
        head = [str(h or "").strip() for h in next(it)]
        return [dict(zip(head, r)) for r in it if any(v not in (None, "") for v in r)]
    with open(path, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def load(path: Path) -> dict:
    """Rows with Send = Yes become the send list. Re-loading never resets a row already sent."""
    init()
    added = kept = skipped = 0
    for r in _rows_from_sheet(path):
        if str(r.get("Send") or "").strip().lower() not in ("yes", "y"):
            skipped += 1
            continue
        phone = store.clean_phone(r.get("Phone"))
        if len(phone) != 10:
            skipped += 1
            continue
        agent = str(r.get("Agent") or "").strip()
        first = agent.split()[0] if agent else ""
        with store.tx() as c:
            have = c.execute("SELECT status FROM realtor_blast WHERE phone=?", (phone,)).fetchone()
            if have:
                c.execute("UPDATE realtor_blast SET day=? WHERE phone=? AND status='ready'",
                          (int(r.get("Send day") or 1), phone))
                kept += 1
                continue
            c.execute(
                "INSERT INTO realtor_blast (phone, agent, first, brokerage, license, phone_label, source, day)"
                " VALUES (?,?,?,?,?,?,?,?)",
                (phone, agent, first, str(r.get("Brokerage") or ""), str(r.get("License") or ""),
                 str(r.get("Phone label") or ""), str(r.get("Source") or ""), int(r.get("Send day") or 1)))
            added += 1
    return {"added": added, "already_loaded": kept, "not_on_send_list": skipped}


# -------------------------------------------------------------------------------------- wordings
def wordings() -> list[str]:
    if not WORDINGS.exists():
        return []
    blocks = [b.strip() for b in re.split(r"(?m)^\s*---\s*$", WORDINGS.read_text(encoding="utf-8"))]
    return [b for b in blocks if b and not b.startswith("#")]


def wording_problems(texts: list[str]) -> list[str]:
    probs = []
    if not texts:
        probs.append(f"no wordings yet: write Jeff's message in {WORDINGS}")
    for i, t in enumerate(texts, 1):
        if PLACEHOLDER.search(t):
            probs.append(f"wording {i} still has a placeholder: {t[:60]!r}")
        if len(t.replace("{first}", "Firstname")) > 320:
            probs.append(f"wording {i} is over 320 characters (more than 2 text segments)")
    return probs


def render(text: str, first: str) -> str:
    out = text.replace("{first}", (first or "").strip().title())
    return re.sub(r"\s+([,.!?])", r"\1", out.replace("Hi ,", "Hi,")).strip()


# ------------------------------------------------------------------------------------------ plan
def due(day: int) -> list[dict]:
    with store.tx() as c:
        rows = c.execute("SELECT * FROM realtor_blast WHERE status='ready' AND day<=? ORDER BY day, rowid",
                         (day,)).fetchall()
    return [dict(r) for r in rows]


def plan(day: int) -> tuple[list[dict], list[str]]:
    """Every text that would go out for this day, with its wording assigned. Changes nothing."""
    texts = wordings()
    problems = wording_problems(texts)
    num = realtor_number()
    if not num:
        problems.append(f"no number pool named {POOL_NAME!r}: put 918-921-7981 in it (SMRTPHONE_NUMBERS)")
    else:
        for name, nums in config.number_pools().items():
            if num in nums and (name or "").strip().lower() != POOL_NAME.strip().lower():
                problems.append(f"{num} is still in the {name!r} pool too; take it out of the seller pool")
    room = max(0, DAILY_CAP - (store.sends_today(num) if num else 0))
    out = []
    counts = {}
    with store.tx() as c:
        for r in c.execute("SELECT wording FROM realtor_blast WHERE wording IS NOT NULL"):
            counts[r["wording"]] = counts.get(r["wording"], 0) + 1
    for r in due(day):
        reason = store.is_suppressed(r["phone"])
        if reason:
            r["skip"] = f"opted out ({reason})"
            out.append(r)
            continue
        if len(out) - sum(1 for x in out if x.get("skip")) >= room:
            r["skip"] = "over today's cap; rolls to the next day"
            out.append(r)
            continue
        if texts:
            w = r["wording"] or min(range(1, len(texts) + 1), key=lambda i: (counts.get(i, 0), random.random()))
            counts[w] = counts.get(w, 0) + 1
            r["wording"] = w
            r["text"] = render(texts[w - 1], r["first"])
        out.append(r)
    return out, problems


# ------------------------------------------------------------------------------------------ send
def _set(phone: str, **f) -> None:
    keys = ", ".join(f"{k}=?" for k in f)
    with store.tx() as c:
        c.execute(f"UPDATE realtor_blast SET {keys} WHERE phone=?", (*f.values(), phone))


def send(day: int, confirm: bool, limit: int = 0) -> dict:
    from . import sender_pool, smrtphone

    rows, problems = plan(day)
    if problems:
        return {"sent": 0, "problems": problems}
    num = realtor_number()
    todo = [r for r in rows if not r.get("skip")]
    if limit:
        todo = todo[:limit]
    if not confirm:
        return {"sent": 0, "problems": ["add --confirm to send (stage shows the texts first)"],
                "would_send": len(todo)}
    sent = failed = 0
    for i, r in enumerate(todo):
        phone = r["phone"]
        if store.sends_today(num) >= DAILY_CAP:
            log.info("daily cap %s reached on %s; the rest roll to the next day", DAILY_CAP, num)
            break
        while not sender_pool.within_quiet_hours(phone):
            nxt = sender_pool.next_send_window(phone)
            wait = (nxt - datetime.now(timezone.utc)).total_seconds()
            if wait > 6 * 3600:
                return {"sent": sent, "failed": failed, "stopped": "outside business hours; run again next business day"}
            log.info("outside sending hours; waiting %.0f min", wait / 60)
            time.sleep(max(60, min(wait, 1800)))
        if store.is_suppressed(phone) or (lookup(phone) or {}).get("status") != "ready":
            continue
        _set(phone, wording=r["wording"])
        if config.DRY_RUN:
            log.info("DRY RUN realtor text %s -> %s: %s", num, phone, r["text"][:80])
            res_ok, sms_id, err = True, "", "dry run"
        else:
            res = smrtphone.send_sms(phone, r["text"], num)  # API only: it honours the sending number
            res_ok, sms_id, err = res.ok, res.sms_id or "", res.error or ""
        if res_ok:
            store.ensure_conversation(phone, from_number=num)
            store.add_message(phone, "out", r["text"], num, sms_id=sms_id, author="realtor_blast")
            store.record_send(num, phone)
            _set(phone, status="sent", sent_at=store.now(), sms_id=sms_id, from_number=num,
                 note="dry run" if config.DRY_RUN else "")
            sent += 1
            log.info("realtor text %d/%d sent to %s (%s)", i + 1, len(todo), r["agent"], r["brokerage"])
        else:
            _set(phone, status="failed", note=err[:200])
            failed += 1
            log.warning("realtor text to %s failed: %s", phone, err)
        if i < len(todo) - 1:
            time.sleep(random.randint(GAP_MIN, GAP_MAX))
    return {"sent": sent, "failed": failed}


# ----------------------------------------------------------------------------------------- reply
def handle_reply(phone: str, body: str, result, row: dict) -> dict:
    """A realtor answered. Never an automatic reply. STOP / wrong number is honored; anything else
    goes to #SMS tagging Jeff. Called by engine.handle_inbound before any CRM lookup."""
    from . import escalate, engine

    acts = []
    intent = getattr(result, "intent", "")
    _set(row["phone"], reply=(body or "")[:500], replied_at=store.now())
    store.update_conversation(phone, state="paused", paused_reason="realtor reply: Jeff answers")
    if intent in engine.TERMINAL_INTENTS:
        acts += engine._suppress_unknown(phone, intent)
        _set(row["phone"], opted_out=1)
    mention = f"<@{SLACK_ID}> " if SLACK_ID else ""
    head = {"OPT_OUT": "Opted out. Suppressed and added to smrtPhone do-not-text; no action needed.",
            "WRONG_NUMBER": "Says wrong number. Suppressed; no action needed."}.get(
        intent, "Realtor replied. Answer from the smrtPhone inbox (918-921-7981). Nothing was sent automatically.")
    lines = [f"{mention}*Jeff: realtor reply - {row.get('agent') or 'agent'}, {row.get('brokerage') or ''}*",
             escalate._fmt_phone(phone),
             f"> {(body or '').strip()[:400]}",
             head]
    text = "\n".join(lines)
    ok = escalate._post(text, [{"type": "section", "text": {"type": "mrkdwn", "text": text}}], program="realtor")
    acts.append("slack: posted for Jeff" if ok else "slack: FAILED")
    return {"phone": phone, "action": "realtor_reply", "actions": acts, "intent": intent}


# ---------------------------------------------------------------------------------------- report
def status() -> dict:
    init()
    with store.tx() as c:
        rows = [dict(r) for r in c.execute("SELECT status, day, opted_out, replied_at FROM realtor_blast")]
    num = realtor_number()
    return {
        "loaded": len(rows),
        "by_status": {s: sum(1 for r in rows if r["status"] == s) for s in {r["status"] for r in rows}},
        "replies": sum(1 for r in rows if r["replied_at"]),
        "opted_out": sum(1 for r in rows if r["opted_out"]),
        "number": num, "sent_today_from_number": store.sends_today(num) if num else 0, "daily_cap": DAILY_CAP,
    }


def export(path: Path = EXPORT) -> Path:
    init()
    with store.tx() as c:
        rows = [dict(r) for r in c.execute("SELECT * FROM realtor_blast ORDER BY day, rowid")]
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()) if rows else ["phone"])
        w.writeheader()
        w.writerows(rows)
    return path


def main(argv=None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("load"); p.add_argument("--sheet", required=True)
    for name in ("stage", "send"):
        p = sub.add_parser(name); p.add_argument("--day", type=int, default=1)
        p.add_argument("--limit", type=int, default=0)
        if name == "send":
            p.add_argument("--confirm", action="store_true")
    sub.add_parser("status"); sub.add_parser("export")
    a = ap.parse_args(argv)
    init()
    if a.cmd == "load":
        print(load(Path(a.sheet)))
    elif a.cmd == "stage":
        rows, problems = plan(a.day)
        go = [r for r in rows if not r.get("skip")][: a.limit or None]
        print(f"STAGED, nothing sent. From {realtor_number() or '(no realtor number)'}; "
              f"{len(go)} would go today (cap {DAILY_CAP}, {store.sends_today(realtor_number())} already sent from it today).")
        for r in go:
            print(f"- {r['agent']} ({r['brokerage']}) {r['phone']} [wording {r.get('wording')}]: {r.get('text', '')}")
        held = [r for r in rows if r.get("skip")]
        if held:
            print(f"{len(held)} not today: " + "; ".join(sorted({r['skip'] for r in held})))
        for pr in problems:
            print("PROBLEM:", pr)
    elif a.cmd == "send":
        print(send(a.day, a.confirm, a.limit))
    elif a.cmd == "status":
        print(status())
    elif a.cmd == "export":
        print(export())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

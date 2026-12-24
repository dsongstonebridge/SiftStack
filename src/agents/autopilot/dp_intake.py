"""jodee_dp_intake (kind dpintake): Jodee's deep prospect intake, piece 4a (Stonebridge, Jeff 2026-12-24).

Plan and rules: output/jodee_setup_log.md. Jodee (code name research) runs this on weekday mornings:

  1. If a batch she staged is still waiting on a person (Jeff's yes to pay SmartSkip; later pieces add
     "waiting for Claude's research"), she posts ONE reminder for it and stops. No new batch while one waits.
  2. Otherwise she reads ONLY the "08 Send to DP" preset (never the account), leaves out records already
     deep prospected (the SmartSkip Skipped tag, or a run folder with an order in it), records sitting in
     an open batch, and records on the MLS or sold in the last 3 years (Jeff 11-16: stop and ask first).
  3. The rest go through Jeff's own runner, `deep_prospect_run.py check`: the FREE half of `batch`
     (Primary gate, owner profile, obituary check with Find a Grave and free Ancestry, title check). No
     SmartSkip order is opened. On a probate record the board's Decedent is searched, at the property.
  4. She stages the ready records as one batch and posts the count, who would be searched, the SmartSkip
     cost (up to $0.15 a record, $0.50 minimum, from the balance) and what was held or skipped, in
     #jodee-research. Paying SmartSkip on Jeff's release is piece 4b; until then nothing is ordered.

No model is used anywhere here: the runner is plain code, the post is a template.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from .. import config
from . import ledger
from .refill import _sold_or_listed, _street, preset_rows
from .stages import Ctx, _list

KIND = "dpintake"
SRC = Path(__file__).resolve().parents[2]
APP = SRC.parent
DATA = Path(os.environ.get("AGENTS_JODEE_DATA_DIR") or (Path(config.DATA_DIR) / "jodee"))
# The box's home for every deep prospect run folder: the same folder the PC copies its runs into
# (dp_cloud_sync.BOX_DIR) and the SMS agent reads, so a repeat search is seen whichever side ran it.
RUNS = Path(os.environ.get("SMS_AGENT_DP_RUNS_DIR") or "/data/sms_agent/dp_runs")
TZ = ZoneInfo("America/Chicago")
SKIPPED_TAG = "SmartSkip Skipped"
PRICE_CENTS, MIN_ORDER_CENTS = 15, 50          # deep_prospect_run.order_cost_cents
POST = None                                    # the selftest injects a fake Slack post
CHECKER = None                                 # the selftest injects a fake runner

DEFAULTS = {"preset": "08 Send to DP", "max_records": 150, "timeout_s": 3 * 3600}


def setting(st, key: str):
    v = st.get(key) if st is not None else None
    return DEFAULTS[key] if v in (None, "") else v


def slug(street: str) -> str:
    """deep_prospect_run.slug, copied so this module never imports the runner (it reads .env on import)."""
    return re.sub(r"[^a-z0-9]+", "-", (street or "").lower()).strip("-")[:60] or "record"


def order_usd(rows: int) -> float:
    return (max(rows * PRICE_CENTS, MIN_ORDER_CENTS) if rows else 0) / 100


def _tags(rec: dict) -> set[str]:
    return {t if isinstance(t, str) else (t.get("title") or t.get("name") or "") for t in rec.get("tags") or []}


def already_run(street: str, runs: Path | None = None) -> bool:
    """A run folder with a state.json = a SmartSkip order was opened there (the runner's own repeat rule)."""
    return (Path(runs or RUNS) / slug(street) / "state.json").exists()


def _post(text: str, st=None) -> str:
    if POST is not None:
        return POST(text)
    from . import kpisinks  # noqa: PLC0415
    ch = str((st.get("channel") if st is not None else "") or "jodee-research").lstrip("#")
    ts, err = kpisinks._post(ch, text, kpisinks._employee("research"))
    return "" if ts else (err or "not posted")


def _post_long(head: str, lines: list[str], tail: str, st=None) -> str:
    """One post when it fits; else the head and the lines in as many posts as needed (kpisinks cuts at
    3,900 characters), the tail on the last. Returns the first error, if any."""
    limit, chunks, cur = 3500, [], "*%s*" % head
    for ln in lines:
        if len(cur) + len(ln) + 1 > limit:
            chunks.append(cur)
            cur = "(continued)"
        cur += "\n" + ln
    if tail:
        cur += "\n" + tail
    chunks.append(cur)
    err = ""
    for c in chunks:
        e = _post(c, st)
        err = err or e
    return err


def _child_env() -> dict:
    env = dict(os.environ)
    if not env.get("DATASIFT_API_KEY") and env.get("REISIFT_API_KEY"):
        env["DATASIFT_API_KEY"] = env["REISIFT_API_KEY"]
    env["SMS_AGENT_DP_RUNS_DIR"] = str(RUNS)
    env["AGENTS_BOARD_SIGNER"] = "Jodee"
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUNBUFFERED"] = "1"
    return env


def run_check(rows: list[dict], st=None) -> list[dict]:
    """Jeff's runner, free half only. Returns its per-record results."""
    if CHECKER is not None:
        return CHECKER(rows)
    DATA.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    lst, out = DATA / ("check_%s_in.json" % stamp), DATA / ("check_%s_out.json" % stamp)
    lst.write_text(json.dumps(rows, indent=2), encoding="utf-8")
    cmd = [sys.executable, str(SRC / "deep_prospect_run.py"), "check", "--list", str(lst), "--out", str(out)]
    try:
        subprocess.run(cmd, cwd=str(SRC), env=_child_env(), capture_output=True, text=True,
                       timeout=int(setting(st, "timeout_s")))
    except subprocess.TimeoutExpired:
        pass        # whatever was checked is already in the out file (written after every record)
    return json.loads(out.read_text(encoding="utf-8")) if out.exists() else []


def _waiting(stage_id: str) -> list[dict]:
    return [b for b in ledger.batches(stage=stage_id) if b["status"] == "staged"]


def run_dpintake(ctx: Ctx) -> None:
    st = ctx.stage
    local = ctx.now.astimezone(TZ)
    today = local.date()
    if today.weekday() >= 5 or today.isoformat() in set(_list(st.get("off_days"))):
        ctx.out.head = "No deep prospect intake today (not a work day)."
        return

    # 1. A batch already waiting on a person: one reminder, no new batch.
    waiting = _waiting(st.id)
    if waiting:
        lines = ["- Batch %d: %d record(s), SmartSkip up to $%.2f from the balance, staged %s." % (
            b["id"], b["count"], b.get("usd") or 0, str(b.get("created") or "")[:10]) for b in waiting]
        head = "Reminder: %d deep prospect batch(es) still waiting for your yes." % len(waiting)
        tail = "Paying SmartSkip from Slack is the next piece being built (4b); nothing has been ordered."
        ctx.out.head = head
        ctx.out.lines += lines
        if ctx.live:
            _post_long(head, lines, tail, st)
        return

    # 2. The preset, and nothing else.
    title = str(setting(st, "preset"))
    try:
        rows = preset_rows(ctx, title)
    except KeyError:
        ctx.out.problem("no preset titled %r" % title)
        return
    staged = ledger.staged_record_uuids(st.id)
    pick, left_out = [], []
    for r in rows:
        u = r.get("uuid") or ""
        if not u or u in staged:
            continue
        try:
            rec = ctx.crm.record(u)
        except Exception:  # noqa: BLE001
            left_out.append(("(unreadable record %s)" % u[:8], "could not be read"))
            continue
        street, city = _street(rec)
        if not street:
            left_out.append(("(record %s)" % u[:8], "no street address"))
            continue
        if SKIPPED_TAG in _tags(rec) or already_run(street):
            left_out.append((street, "already deep prospected"))
            continue
        why = _sold_or_listed(rec, ctx.now)
        if why:
            left_out.append((street, why + " (ask Jeff before any spend)"))
            continue
        pick.append({"record_uuid": u, "street": street, "city": city, "state": "OK"})
    pick = pick[:int(setting(st, "max_records"))]
    ctx.out.tally["records in %s" % title] = len(rows)
    ctx.out.found = len(pick)
    if not pick:
        ctx.out.head = "Deep prospect intake: nothing new to check in %s." % title
        ctx.out.lines += ["- %s: %s" % x for x in left_out]
        return            # quiet in Slack: an empty preset is not news
    if not ctx.live:
        ctx.out.head = "Deep prospect intake (plan): would run the free check on %d record(s) from %s." % (len(pick), title)
        ctx.out.lines += ["- %s: %s" % x for x in left_out]
        return

    # 3. Jeff's runner, free half.
    results = run_check(pick, st)
    by = {"ready": [], "held": [], "skipped": [], "error": []}
    for x in results:
        by.setdefault(x.get("status") or "error", []).append(x)
    unchecked = len(pick) - len(results)

    # 4. Stage + post.
    ready = by["ready"]
    usd = order_usd(len(ready))
    lines = ["Checked %d record(s) from %s (free: Primary rule, title check, obituary check, Find a Grave, "
             "free Ancestry). Nothing was ordered." % (len(results), title)]
    bid = 0
    if ready:
        items = [{k: x.get(k, "") for k in ("record_uuid", "street", "city", "searched", "searched_at", "how", "run")}
                 for x in ready]
        bid = ledger.batch_create(st.id, KIND, items, usd)
        ctx.out.batch = bid
        lines.append("Ready for SmartSkip (%d), searching:" % len(ready))
        lines += ["- %s: %s (%s)" % (x["street"], x.get("searched", ""), x.get("how", "")) for x in ready]
    if by["held"]:
        lines.append("Held for you, title check (%d):" % len(by["held"]))
        lines += ["- %s: %s" % (x["street"], x.get("why", "")) for x in by["held"]]
    skipped = [(x["street"], x.get("why", "")) for x in by["skipped"]] + left_out
    if skipped:
        lines.append("Left out (%d):" % len(skipped))
        lines += ["- %s: %s" % x for x in skipped]
    if by["error"] or unchecked:
        lines.append("Could not check (%d):" % (len(by["error"]) + unchecked))
        lines += ["- %s: %s" % (x["street"], x.get("why", "")) for x in by["error"]]
        if unchecked:
            lines.append("- %d record(s) not reached before the time limit; they come back tomorrow." % unchecked)
            ctx.out.problem("the free check stopped before %d record(s)" % unchecked)
    if ready:
        head = "Deep prospect batch %d: %d record(s) ready, SmartSkip up to $%.2f from the balance." % (bid, len(ready), usd)
        tail = "Paying SmartSkip from Slack is the next piece being built (4b); nothing has been ordered."
    else:
        head = "Deep prospect intake: nothing ready for SmartSkip today."
        tail = ""
    ctx.out.head = head
    ctx.out.lines += lines
    err = _post_long(head, lines, tail, st)
    if err:
        ctx.out.problem("the Slack post failed: %s" % err)

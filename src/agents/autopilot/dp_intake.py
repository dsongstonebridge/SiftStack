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
from . import ledger, windows
from .refill import _sold_or_listed, _street
from .stages import Ctx, _list

KIND = "dpintake"
PREP_KIND = "dpprep"   # 4a2: Jeff's 07A / 07B prep moves, staged for his yes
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

DEFAULTS = {"preset": "08 Send to DP", "max_records": 150, "timeout_s": 3 * 3600,
            "prep_presets": ["07A Prep for DP (early)", "07B Prep for DP"], "prep_mode": "ask",
            "dp_status": "Deep Prospecting"}   # sent as DataSift shows it (read on the box 12-24)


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


def status_title(rec: dict) -> str:
    """The record's lead status exactly as DataSift shows it ("Deep Prospecting"), so an undo puts back
    the same value it read. Compared case-blind."""
    st = (rec or {}).get("status")
    if isinstance(st, dict):
        st = st.get("title") or st.get("value") or st.get("name")
    return str(st or "").strip()


def _attempts(rec: dict) -> int:
    try:
        return int(rec.get("predictivecall_attempts") or 0)
    except (TypeError, ValueError):
        return 0


# ----------------------------------------------------------------------------- 4a2: the 07A / 07B prep

def prep_items(crm, st, staged: set[str]) -> tuple[list[dict], list[str]]:
    """Records in the prep presets (Jeff's 07A / 07B), with their status and call attempts now.
    Returns (items, problems)."""
    items, problems, seen = [], [], set()
    for title in _list(setting(st, "prep_presets")):
        try:
            must, _ = windows.resolve(crm.preset_must(title), None)
            rows = crm.rows(must, cap=500)
        except KeyError:
            problems.append("no preset titled %r" % title)
            continue
        for r in rows:
            u = r.get("uuid") or ""
            if not u or u in seen or u in staged:
                continue
            seen.add(u)
            try:
                rec = crm.record(u)
            except Exception:  # noqa: BLE001
                problems.append("record %s in %s could not be read" % (u[:8], title))
                continue
            street, city = _street(rec)
            items.append({"record_uuid": u, "street": street or "(record %s)" % u[:8], "city": city, "preset": title,
                          "status_before": status_title(rec), "attempts_before": _attempts(rec)})
    return items, problems


def move_records(crm, items: list[dict], run_id: str, stage_id: str) -> tuple[list[dict], list[tuple[str, str]]]:
    """Status Deep Prospecting + call attempts 0, the two changes Jeff makes by hand, each read back and
    written to the change log (autopilot undo puts both back). A record whose status or attempts changed
    since it was listed is left alone: a person touched it."""
    target = str(DEFAULTS["dp_status"])
    moved, left = [], []
    for it in items:
        u = it["record_uuid"]
        try:
            rec = crm.record(u)
        except Exception:  # noqa: BLE001
            left.append((it["street"], "could not be read"))
            continue
        now_status, now_att = status_title(rec), _attempts(rec)
        if now_status.lower() != str(it["status_before"]).lower() or now_att != it["attempts_before"]:
            left.append((it["street"], "changed since it was listed (status %s, %d attempts): left alone"
                         % (now_status or "none", now_att)))
            continue
        try:
            if now_status.lower() != target.lower():
                crm.set_status(u, target)
                ledger.change(run_id, stage_id, u, "status", now_status, target)
            if now_att != 0:
                crm.call_attempts(u, 0)
                ledger.change(run_id, stage_id, u, "call_attempts", now_att, 0)
            back = crm.record(u)
        except Exception as e:  # noqa: BLE001
            left.append((it["street"], "the move failed: %s" % str(e)[:120]))
            continue
        if status_title(back).lower() != target.lower() or _attempts(back) != 0:
            left.append((it["street"], "the move did not stick (reads %s, %d attempts)" % (status_title(back), _attempts(back))))
            continue
        moved.append(it)
    return moved, left


def _prep_ask(items: list[dict], bid: int) -> tuple[str, list[str], str]:
    by = {}
    for it in items:
        by[it["preset"]] = by.get(it["preset"], 0) + 1
    head = "Prep for deep prospecting: %s. Move them into deep prospecting?" % ", ".join(
        "%s has %d" % (k, n) for k, n in by.items())
    lines = ["Each gets status Deep Prospecting and call attempts 0 (what you do by hand), then the free check runs "
             "right away. Nothing is spent. Every move is logged and can be undone."]
    lines += ["- %s (%s): %s, %d attempt(s) now" % (it["street"], it["preset"], it["status_before"] or "no status",
                                                     it["attempts_before"]) for it in items]
    tail = "To move them: type *release batch %d*, then *confirm %d*. Anything else = no, and nothing changes." % (bid, bid)
    return head, lines, tail


# ----------------------------------------------------------------------------- 4a: the free check of 08

def pick_records(crm, st, now, title: str) -> tuple[list[dict], list[tuple[str, str]], int]:
    """(pick, left_out, rows in the preset). KeyError when the preset does not exist."""
    must, _ = windows.resolve(crm.preset_must(title), now)
    rows = crm.rows(must, cap=500)
    staged = ledger.staged_record_uuids(st.id)
    pick, left_out = [], []
    for r in rows:
        u = r.get("uuid") or ""
        if not u or u in staged:
            continue
        try:
            rec = crm.record(u)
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
        why = _sold_or_listed(rec, now)
        if why:
            left_out.append((street, why + " (ask Jeff before any spend)"))
            continue
        pick.append({"record_uuid": u, "street": street, "city": city, "state": "OK"})
    return pick[:int(setting(st, "max_records"))], left_out, len(rows)


def check_and_post(pick: list[dict], left_out: list, st, title: str, out, pre: list[str] | None = None) -> None:
    """Jeff's runner (free half), then one staged batch and the post."""
    results = run_check(pick, st)
    by = {"ready": [], "held": [], "skipped": [], "error": []}
    for x in results:
        by.setdefault(x.get("status") or "error", []).append(x)
    unchecked = len(pick) - len(results)
    ready = by["ready"]
    usd = order_usd(len(ready))
    lines = list(pre or [])
    lines.append("Checked %d record(s) from %s (free: Primary rule, title check, obituary check, Find a Grave, "
                 "free Ancestry). Nothing was ordered." % (len(results), title))
    bid = 0
    if ready:
        items = [{k: x.get(k, "") for k in ("record_uuid", "street", "city", "searched", "searched_at", "how", "run")}
                 for x in ready]
        bid = ledger.batch_create(st.id, KIND, items, usd)
        out.batch = bid
        lines.append("Ready for SmartSkip (%d), searching:" % len(ready))
        lines += ["- %s: %s (%s)" % (x["street"], x.get("searched", ""), x.get("how", "")) for x in ready]
    if by["held"]:
        lines.append("Held for you, title check (%d):" % len(by["held"]))
        lines += ["- %s: %s" % (x["street"], x.get("why", "")) for x in by["held"]]
    skipped = [(x["street"], x.get("why", "")) for x in by["skipped"]] + list(left_out)
    if skipped:
        lines.append("Left out (%d):" % len(skipped))
        lines += ["- %s: %s" % x for x in skipped]
    if by["error"] or unchecked:
        lines.append("Could not check (%d):" % (len(by["error"]) + unchecked))
        lines += ["- %s: %s" % (x["street"], x.get("why", "")) for x in by["error"]]
        if unchecked:
            lines.append("- %d record(s) not reached before the time limit; they come back tomorrow." % unchecked)
            out.problem("the free check stopped before %d record(s)" % unchecked)
    if ready:
        head = "Deep prospect batch %d: %d record(s) ready, SmartSkip up to $%.2f from the balance." % (bid, len(ready), usd)
        tail = "Paying SmartSkip from Slack is the next piece being built (4b); nothing has been ordered."
    else:
        head = "Deep prospect intake: nothing ready for SmartSkip today."
        tail = ""
    out.head = head
    out.lines += lines
    err = _post_long(head, lines, tail, st)
    if err:
        out.problem("the Slack post failed: %s" % err)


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
        lines = []
        for b in waiting:
            if b["kind"] == PREP_KIND:
                lines.append("- Batch %d: move %d record(s) from the prep presets into deep prospecting (free), listed %s."
                             % (b["id"], b["count"], str(b.get("created") or "")[:10]))
            else:
                lines.append("- Batch %d: %d record(s), SmartSkip up to $%.2f from the balance, staged %s." % (
                    b["id"], b["count"], b.get("usd") or 0, str(b.get("created") or "")[:10]))
        head = "Reminder: %d deep prospect batch(es) still waiting for your yes." % len(waiting)
        tail = "Type *release batch N*, then *confirm N*, for the prep moves. Paying SmartSkip from Slack is the next piece being built (4b)."
        ctx.out.head = head
        ctx.out.lines += lines
        if ctx.live:
            _post_long(head, lines, tail, st)
        return

    # 2. Jeff's prep presets (07A / 07B): ask first, or move them (prep_mode auto).
    pre = []
    items, probs = prep_items(ctx.crm, st, set())
    for pr in probs:
        ctx.out.problem(pr)
    if items:
        if not ctx.live:
            ctx.out.lines.append("Would %s %d record(s) from the prep presets." % (
                "ask to move" if str(setting(st, "prep_mode")) != "auto" else "move", len(items)))
        elif str(setting(st, "prep_mode")) != "auto":
            bid = ledger.batch_create(st.id, PREP_KIND, items, 0.0)
            ctx.out.batch = bid
            head, lines, tail = _prep_ask(items, bid)
            ctx.out.head = head
            ctx.out.lines += lines
            err = _post_long(head, lines, tail, st)
            if err:
                ctx.out.problem("the Slack post failed: %s" % err)
            return            # the free check runs on the release, so nothing waits a day
        else:
            moved, left = move_records(ctx.crm, items, ctx.run_id, st.id)
            pre.append("Moved %d record(s) from the prep presets into deep prospecting%s." % (
                len(moved), (" (%d left alone)" % len(left)) if left else ""))
            pre += ["- %s: %s" % x for x in left]

    # 3. The 08 preset, and nothing else.
    title = str(setting(st, "preset"))
    try:
        pick, left_out, n_rows = pick_records(ctx.crm, st, ctx.now, title)
    except KeyError:
        ctx.out.problem("no preset titled %r" % title)
        return
    ctx.out.tally["records in %s" % title] = n_rows
    ctx.out.found = len(pick)
    if not pick:
        ctx.out.head = "Deep prospect intake: nothing new to check in %s." % title
        ctx.out.lines += pre + ["- %s: %s" % x for x in left_out]
        if pre and ctx.live:
            _post_long(ctx.out.head, pre, "", st)
        return            # otherwise quiet in Slack: an empty preset is not news
    if not ctx.live:
        ctx.out.head = "Deep prospect intake (plan): would run the free check on %d record(s) from %s." % (len(pick), title)
        ctx.out.lines += ["- %s: %s" % x for x in left_out]
        return
    check_and_post(pick, left_out, st, title, ctx.out, pre)


def release_prep(batch_id: int, *, commit: bool = False, crm=None, now=None, **_kw) -> dict:
    """Jeff's release of a prep batch: move the records, then run the free check of 08 at once."""
    from datetime import timezone  # noqa: PLC0415
    from . import policy as policy_mod  # noqa: PLC0415
    from .stages import Summary  # noqa: PLC0415
    b = ledger.batch(int(batch_id))
    if not b:
        raise SystemExit("no batch %d" % batch_id)
    if b["kind"] != PREP_KIND:
        raise SystemExit("batch %d is a %s batch" % (batch_id, b["kind"]))
    if b["status"] != "staged":
        raise SystemExit("batch %d is %s, not staged" % (batch_id, b["status"]))
    items = b["items"]
    if not commit:
        return {"would_move": len(items), "text": "%d record(s) to move into deep prospecting" % len(items)}
    if crm is None:
        from .crm import CRM  # noqa: PLC0415
        crm = CRM()
    st = policy_mod.load().stage(b["stage"])
    moved, left = move_records(crm, items, "release-%d" % int(batch_id), b["stage"])
    result = {"sent": len(moved), "of": len(items), "left": [[s_, w] for s_, w in left],
              "results": {"moved": len(moved), "left alone": len(left)}}
    ledger.batch_set(int(batch_id), "released", result)
    pre = ["Moved %d of %d record(s) into deep prospecting (batch %d)." % (len(moved), len(items), int(batch_id))]
    pre += ["- %s: %s" % x for x in left]
    out = Summary(stage=b["stage"], kind=KIND, owner="research", mode="live", live=True)
    title = str(setting(st, "preset"))
    try:
        pick, left_out, _n = pick_records(crm, st, now or datetime.now(timezone.utc), title)
    except KeyError:
        result["problems"] = ["no preset titled %r" % title]
        return result
    if pick:
        check_and_post(pick, left_out, st, title, out, pre)
        result["next"] = out.head
    else:
        _post_long("Prep done: nothing new to check in %s." % title, pre, "", st)
    result["problems"] = list(out.problems)
    return result

"""dylan_refill (kind refill): keep Francisco's call lists a little ahead of his real pace.

Stonebridge (Jeff 2026-12-23, plan in output/dylan_plan.md, rules in output/dylan_setup_log.md).
Dylan (the data manager, code name analysis) runs this Monday and Thursday at 6:30 AM Central:

  1. Count what the cold caller has left: records and CALLABLE Dial First / Dial Second numbers
     (not marked wrong, dead or DNC) on every call ladder (P1, P2, FTM 02 Ready to Call through 06
     Call Attempt 4; DP 09 R2C through 13 Call Attempt 4). Only the records inside those presets are
     read, never the whole account.
  2. Read his real pace from the KPI snapshots the 7 AM post already saves on the box (team Dials on
     full calling days, the last 10). Never below the 200 floor.
  3. Size the batch by attempt: every record gets one attempt per calling day (R2C, then Call
     Attempt 1 to 4), so each day until the next refill is worked out from what sits on each rung
     today, shrunk by the measured survival per attempt (corrects, wrongs, DNCs drop numbers). The
     batch is the smallest number of records that keeps EVERY one of those days at or above his pace
     times a cushion. Mon covers Mon, Tue, Wed; Thu covers Thu, Fri (Monday's own refill feeds Monday).
  4. Pick the records from the waiting room ("00 Needs Skipped", P1 then P2, newest first), leaving
     out any already traced, any no longer matching one of Jeff's SiftMap feeder presets, and any
     on the MLS or sold in the last 3 years (Jeff 11-16: stop and ask before any spend). The
     foreclosure waiting room is only listed: those go through Jeff's daily foreclosure command
     (Owner Alive gate, co-borrowers, value spread), never through here.
  5. Stage the batch and ask once in #dylan-data. Nothing is spent until a person on
     AGENTS_RELEASERS types "release batch N" then "confirm N" (release.py; a model never releases).
  6. The release runs Jeff's one pipeline, `python src/main.py skip-trace --csv-path` (Tracerfy +
     DataSift double trace, Trestle scoring, source tags, the board post): a dry run first, refused
     if it would trace more records than were approved, then --commit. Every record is read back
     (phones, Dial 1st/2nd numbers, the board post) and the result posted.

Learning (Jeff 12-23: "increasingly more accurate as averages tighten up"): every run and batch is
kept in /data/dylan/refill_history.json (counts only, no owner data). Survival per attempt, numbers
per traced record and the pace are rolling, weighted to recent runs; the cushion starts at 1.3 and
shrinks toward 1.1 as the predicted dials land closer to the real ones.
"""
from __future__ import annotations

import copy
import csv
import json
import math
import os
import re
import subprocess
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from .. import config
from . import gate, ledger, windows
from .stages import Ctx, _list

KIND = "refill"
SRC = Path(__file__).resolve().parents[2]
APP = SRC.parent
DATA = Path(os.environ.get("AGENTS_DYLAN_DATA_DIR") or (Path(config.DATA_DIR) / "dylan"))
HISTORY = DATA / "refill_history.json"
SNAPSHOTS = Path(os.environ.get("AGENTS_KPI_DATA_DIR", "/data/kpi")) / "reports"
TZ = ZoneInfo("America/Chicago")
RUNGS = 5                     # R2C + Call Attempt 1-4: one attempt per calling day
GOOD_TIERS = ("Dial First", "Dial Second")
MAPPER = None                 # the selftest injects a fake SiftMap
POST = None                   # the selftest injects a fake Slack post

DEFAULTS = {
    "floor": 200,                  # the dial floor; pace is never sized below it
    "max_records": 100,            # never an absurd amount in one refill
    "numbers_per_record": 2.75,    # callable Dial 1st/2nd per freshly traced record (Jeff: 2.7-2.8) until measured
    "survival": 0.85,              # share of callable numbers still callable after one attempt day, until measured
    "dials_per_number": 1.08,      # 12-21/12-22 call log: 1.07-1.09 dials per number per day
    "cushion_max": 1.3,
    "cushion_min": 1.1,
    "full_day_dials": 120,         # a day under this is a partial day, left out of the pace
    "usd_per_record": 0.02,        # Tracerfy; the DataSift trace is free (Jeff 12-23)
    "numbers_scored_per_record": 6,   # every number Trestle scores (all tiers), until measured
    "usd_per_number": 0.015,       # Trestle
}

# Jeff's 5-day calling week; refills Mon and Thu.
REFILL_DAYS = (0, 3)


# ----------------------------------------------------------------------------- settings + history

def setting(st, key: str):
    v = st.get(key) if st is not None else None
    return DEFAULTS[key] if v is None else v


def load_history() -> dict:
    try:
        return json.loads(HISTORY.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"runs": [], "batches": []}


def save_history(h: dict) -> None:
    HISTORY.parent.mkdir(parents=True, exist_ok=True)
    tmp = HISTORY.with_suffix(".tmp")
    tmp.write_text(json.dumps(h, indent=1, default=str), encoding="utf-8")
    tmp.replace(HISTORY)


def _weighted(values: list[float], default: float, keep: int = 8) -> tuple[float, int]:
    """Rolling average, newest weighted most (weights 1..n over the last `keep`)."""
    vals = [float(v) for v in values if v is not None][-keep:]
    if not vals:
        return default, 0
    w = list(range(1, len(vals) + 1))
    return sum(a * b for a, b in zip(vals, w)) / sum(w), len(vals)


# ----------------------------------------------------------------------------- calendar

def calling_days(start: date, n: int, off: set[str] | None = None) -> list[date]:
    """The next n weekdays from start (start included when it is a weekday), skipping `off` days."""
    out, d = [], start
    off = off or set()
    while len(out) < n:
        if d.weekday() < 5 and d.isoformat() not in off:
            out.append(d)
        d += timedelta(days=1)
    return out


def days_to_cover(today: date, off: set[str] | None = None) -> list[date]:
    """Calling days this refill must carry: from today up to (not including) the next refill day."""
    out, d = [], today
    off = off or set()
    while True:
        if d.weekday() < 5 and d.isoformat() not in off:
            if out and d.weekday() in REFILL_DAYS:
                return out
            out.append(d)
        d += timedelta(days=1)
        if len(out) > 6:
            return out


# ----------------------------------------------------------------------------- pace

def snapshot_dials(day: date, folder: Path | None = None) -> int | None:
    """Team dials for one day from the 7 AM post's saved snapshot (Diego's calls are already left
    out while a cold caller is on the team, 12-21). None when no snapshot was saved."""
    f = (folder or SNAPSHOTS) / ("kpi_snapshot_%s_%s.json" % (day.isoformat(), day.isoformat()))
    try:
        d = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    try:
        return int((d.get("numbers") or {}).get("Dials") or 0)
    except (TypeError, ValueError):
        return None


def pace(today: date, st=None, folder: Path | None = None, look_back: int = 28) -> dict:
    floor = int(setting(st, "floor"))
    full = int(setting(st, "full_day_dials"))
    days = []
    for back in range(1, look_back + 1):
        d = today - timedelta(days=back)
        if d.weekday() >= 5:
            continue
        n = snapshot_dials(d, folder)
        if n is not None and n >= full:
            days.append((d, n))
        if len(days) >= 10:
            break
    days.reverse()
    avg = sum(n for _, n in days) / len(days) if days else 0.0
    return {"days": len(days), "avg": round(avg, 1), "pace": max(float(floor), avg),
            "from": days[0][0].isoformat() if days else "", "to": days[-1][0].isoformat() if days else ""}


# ----------------------------------------------------------------------------- counting

def callable_numbers(rec: dict) -> int:
    n = 0
    for p in ((rec.get("owner") or {}).get("phones") or []):
        if gate.phone_tier(p) in GOOD_TIERS and str(p.get("status") or "").upper() not in gate.BAD_PHONE:
            n += 1
    return n


def preset_rows(ctx: Ctx, title: str) -> list[dict]:
    must, _ = windows.resolve(ctx.crm.preset_must(title), ctx.now)
    return ctx.crm.rows(must, cap=500)


def count_ladders(ctx: Ctx, ladders: list[list[str]]) -> dict:
    """Records and callable Dial 1st/2nd numbers on each rung, summed over the ladders. A record in
    two presets counts once (the first rung it is found on)."""
    rec_by = [0] * RUNGS
    num_by = [0] * RUNGS
    seen: set[str] = set()
    missing = []
    for ladder in ladders:
        for k, title in enumerate(ladder[:RUNGS]):
            try:
                rows = preset_rows(ctx, title)
            except KeyError:
                missing.append(title)
                continue
            for r in rows:
                u = r.get("uuid")
                if not u or u in seen:
                    continue
                seen.add(u)
                rec_by[k] += 1
                num_by[k] += callable_numbers(ctx.crm.record(u))
    return {"records": rec_by, "numbers": num_by, "missing": missing}


# ----------------------------------------------------------------------------- the math

def survival_from(prev: dict, now_numbers: list[int], days: int) -> float | None:
    """Measured survival per attempt day between two runs. `prev` is the earlier run's numbers per
    rung AFTER its batch was traced (the batch's numbers on rung 0). After `days` attempt days, what
    sat on rungs 0..4-days is now on rungs days..4."""
    if days < 1 or days >= RUNGS:
        return None
    before = sum(prev[k] for k in range(0, RUNGS - days))
    after = sum(now_numbers[k] for k in range(days, RUNGS))
    if before <= 0:
        return None
    ratio = after / before
    if ratio <= 0:
        return None
    return max(0.4, min(1.0, ratio ** (1.0 / days)))


def supply(numbers: list[int], d: int, s: float) -> float:
    """Callable numbers dialed on calling day d (0 = today): rung k is dialed while k + d <= 4."""
    return sum(numbers[k] * (s ** d) for k in range(RUNGS) if k + d < RUNGS)


def size_batch(numbers: list[int], days: int, pace_: float, cushion: float, s: float, npr: float,
               dpn: float) -> tuple[int, list[dict]]:
    """Fewest records that keep every calling day 0..days-1 at or above pace x cushion dials.
    Returns (records, per-day plan [{day, without, need, with}])."""
    target = pace_ * cushion
    need_n = 0
    for d in range(days):
        have = supply(numbers, d, s) * dpn
        per_rec = npr * (s ** d) * dpn if d < RUNGS else 0.0
        if have < target and per_rec > 0:
            need_n = max(need_n, math.ceil((target - have) / per_rec))
    plan = []
    for d in range(days):
        have = supply(numbers, d, s) * dpn
        add = need_n * npr * (s ** d) * dpn if d < RUNGS else 0.0
        plan.append({"day": d, "without": round(have), "with": round(have + add), "need": round(target)})
    return need_n, plan


def cushion_from(errors: list[float], st=None) -> float:
    """Cushion = 1.1 + the recent prediction error, between cushion_min and cushion_max. Fewer than
    two measured refills keeps the full cushion."""
    hi, lo = float(setting(st, "cushion_max")), float(setting(st, "cushion_min"))
    errs = [abs(e) for e in errors if e is not None][-4:]
    if len(errs) < 2:
        return hi
    return round(max(lo, min(hi, lo + sum(errs) / len(errs))), 2)


def prediction_errors(h: dict, today: date, folder: Path | None = None) -> list[float]:
    """For each earlier run with a prediction, how far its predicted dials were from the real ones
    (mean absolute share over the days that have a snapshot now)."""
    out = []
    for r in h.get("runs") or []:
        pred = r.get("predicted") or {}
        errs = []
        for day_s, want in pred.items():
            d = date.fromisoformat(day_s)
            if d >= today or not want:
                continue
            got = snapshot_dials(d, folder)
            if got:
                errs.append((want - got) / got)
        if errs:
            out.append(sum(abs(e) for e in errs) / len(errs))
    return out


# ----------------------------------------------------------------------------- the waiting room

def _street(rec: dict) -> tuple[str, str]:
    a = rec.get("address") or {}
    if not isinstance(a, dict):
        return str(a), ""
    return str(a.get("street") or a.get("full_address") or "").strip(), str(a.get("city") or "").strip()


def _sold_or_listed(rec: dict, now: datetime) -> str:
    mls = rec.get("mls")
    status = ""
    if isinstance(mls, dict):
        status = str(mls.get("status") or mls.get("mls_status") or "")
    elif mls:
        status = str(mls)
    if status and status.strip().lower() not in ("off market", "off_market", "none", "false", "0", "sold", "expired",
                                                 "withdrawn", "cancelled", "canceled"):
        return "on the MLS (%s)" % status
    ls = rec.get("last_sold") or rec.get("last_sale_date")
    if isinstance(ls, dict):
        ls = ls.get("date") or ls.get("sale_date")
    if ls:
        try:
            d = datetime.fromisoformat(str(ls)[:10]).date()
            if (now.date() - d).days < 3 * 365:
                return "sold %s" % d.isoformat()
        except ValueError:
            pass
    return ""


def siftmap_fits(ids: list[str], feeders: list[str], mapper=None) -> tuple[set[str], str]:
    """Which of these SiftMap ids still match at least one of the named feeder presets today. Free
    SiftMap searches restricted to the ids. Returns (ids that fit, problem or "")."""
    if not ids or not feeders:
        return set(ids), ""
    try:
        if mapper is None:
            from ..workflows.list_pull import _map  # noqa: PLC0415
            mapper = _map()
        from siftmap_pull import WORLD  # noqa: PLC0415
        rows, path = [], "/filters/?limit=100"
        for _ in range(20):                       # SiftMap pages its presets (10 a page by default)
            raw = mapper._request(path, "GET", None)
            if isinstance(raw, list):
                rows += raw
                break
            rows += (raw or {}).get("results") or (raw or {}).get("data") or []
            nxt = str((raw or {}).get("next") or "")
            if not nxt:
                break
            path = nxt[nxt.index("/filters/"):] if "/filters/" in nxt else ""
            if not path:
                break
        by_name = {str(f.get("name") or "").strip(): f for f in rows if isinstance(f, dict)}
        missing = [n for n in feeders if n not in by_name]
        if missing:
            # never hold a record against a feeder Dylan cannot see: keep them all and say so
            return set(ids), ("feeder preset(s) not found in SiftMap: %s, so the still-fits check was skipped and every "
                              "waiting record was kept" % ", ".join(missing))

        def hits(filters):
            body = {"result_index": 1, "with_boundaries": False, "filters": filters,
                    "addresses": [{"search": i, "type": "ids"} for i in ids], "polygon": WORLD}
            r = mapper._request("/properties/search/", "POST", body) or {}
            return {str(x.get("id")) for x in (r.get("data") or [])}

        # control: no filter must return them; an impossible one must return none
        if len(hits({})) == 0 or hits({"value_min": 99000000, "value_type": "est_value"}):
            return set(ids), "the SiftMap control search failed, so every waiting record was kept"
        fits: set[str] = set()
        for name in feeders:
            f = by_name.get(name)
            if not f:
                continue
            flt = copy.deepcopy((f.get("filter_data") or {}).get("filters") or {})
            flt.pop("in_my_account_mode", None)
            fits |= hits(flt)
        return fits, ""
    except Exception as exc:  # noqa: BLE001  (a SiftMap outage keeps the records rather than dropping them)
        return set(ids), "SiftMap could not be read (%s), so every waiting record was kept" % str(exc)[:120]


def waiting_room(ctx: Ctx, titles: list[str], feeders: list[str], mapper=None) -> dict:
    """Records in the waiting room that may be traced, in order, and those held with why."""
    from skip_trace_agent import already_traced  # noqa: PLC0415
    ready, held, problems = [], [], []
    recs: dict[str, dict] = {}
    for title in titles:
        try:
            rows = preset_rows(ctx, title)
        except KeyError:
            problems.append("no preset titled %r" % title)
            continue
        rows = sorted(rows, key=lambda r: str(r.get("created") or ""), reverse=True)
        for r in rows:
            u = r.get("uuid")
            if not u or u in recs:
                continue
            rec = ctx.crm.record(u)
            recs[u] = rec
            street, city = _street(rec)
            item = {"record_uuid": u, "street": street, "city": city, "preset": title,
                    "first": str((rec.get("owner") or {}).get("first_name") or "").strip(),
                    "last": str((rec.get("owner") or {}).get("last_name") or "").strip(),
                    "dataflik_id": str(rec.get("dataflik_id") or "")}
            if already_traced(rec):
                held.append({**item, "why": "already traced"})
                continue
            sl = _sold_or_listed(rec, ctx.now)
            if sl:
                held.append({**item, "why": sl})
                continue
            if not ctx.passes(rec, "trace"):
                held.append({**item, "why": "held by the suppression gate"})
                continue
            ready.append(item)
    ids = [it["dataflik_id"] for it in ready if it["dataflik_id"]]
    fits, prob = siftmap_fits(ids, feeders, mapper or MAPPER)
    if prob:
        problems.append(prob)
    keep = []
    for it in ready:
        if it["dataflik_id"] and it["dataflik_id"] not in fits:
            held.append({**it, "why": "no longer matches any SiftMap feeder preset"})
        else:
            keep.append(it)
    return {"ready": keep, "held": held, "problems": problems}


# ----------------------------------------------------------------------------- the stage

def _post(text: str, st=None) -> str:
    if POST is not None:
        return POST(text)
    from . import kpisinks  # noqa: PLC0415
    ch = str((st.get("channel") if st is not None else "") or "dylan-data").lstrip("#")
    ts, err = kpisinks._post(ch, text, kpisinks._employee("analysis"))
    return "" if ts else (err or "not posted")


def _usd(n_records: int, st, h: dict) -> float:
    scored, _ = _weighted([b.get("scored_per_record") for b in h.get("batches") or []],
                          float(setting(st, "numbers_scored_per_record")))
    return round(n_records * (float(setting(st, "usd_per_record")) + scored * float(setting(st, "usd_per_number"))), 2)


def run_refill(ctx: Ctx) -> None:
    st = ctx.stage
    local = ctx.now.astimezone(TZ)
    today = local.date()
    off = set(_list(st.get("off_days")))
    if today.weekday() >= 5 or today.isoformat() in off:
        ctx.out.head = "No refill today (not a calling day)."
        return
    ladders = [list(x) for x in (st.get("ladders") or [])]
    h = load_history()
    counts = count_ladders(ctx, ladders)
    for t in counts["missing"]:
        ctx.out.problem("no preset titled %r (a call ladder rung)" % t)
    nums = counts["numbers"]
    p = pace(today, st)
    cover = days_to_cover(today, off)
    # survival: measured from the last run with numbers-after, else the default
    meas = [r.get("survival") for r in h.get("runs") or []]
    last = (h.get("runs") or [None])[-1]
    if last and last.get("numbers_after"):
        since = [d for d in calling_days(date.fromisoformat(last["day"]), 8, off) if date.fromisoformat(last["day"]) <= d < today]
        s_now = survival_from(last["numbers_after"], nums, len(since))
        if s_now is not None:
            meas.append(s_now)
    else:
        s_now = None
    s, s_n = _weighted(meas, float(setting(st, "survival")))
    npr, npr_n = _weighted([b.get("numbers_per_record") for b in h.get("batches") or []],
                           float(setting(st, "numbers_per_record")), keep=6)
    errors = prediction_errors(h, today)
    cushion = cushion_from(errors, st)
    dpn = float(setting(st, "dials_per_number"))
    want, plan = size_batch(nums, len(cover), p["pace"], cushion, s, npr, dpn)
    want = min(want, int(setting(st, "max_records")))
    room = waiting_room(ctx, _list(st.get("waiting")), _list(st.get("feeders")))
    for pr in room["problems"]:
        ctx.out.problem(pr)
    ftm = []
    for t in _list(st.get("foreclosure_waiting")):
        try:
            ftm += preset_rows(ctx, t)
        except KeyError:
            ctx.out.problem("no preset titled %r" % t)
    take = room["ready"][:want]
    short = max(0, want - len(room["ready"]))
    usd = _usd(len(take), st, h)
    predicted = {}
    for row, d in zip(plan, cover):
        add = len(take) * npr * (s ** row["day"]) * dpn if row["day"] < RUNGS else 0.0
        predicted[d.isoformat()] = round(row["without"] + add)
    run = {"day": today.isoformat(), "at": ctx.now.isoformat(timespec="seconds"), "pace": p, "records": counts["records"],
           "numbers": nums, "survival": s_now, "survival_used": round(s, 3), "npr_used": round(npr, 2),
           "cushion": cushion, "want": want, "staged": len(take), "short": short, "predicted": predicted,
           "numbers_after": None, "batch": 0}
    ctx.out.found = len(take)
    ctx.out.tally["callable Dial 1st/2nd numbers"] = sum(nums)
    ctx.out.tally["records waiting, traceable"] = len(room["ready"])
    weekday = local.strftime("%A")
    pace_line = ("Francisco's pace: %d dials a day (%d full calling days, %s to %s), floor %d." % (
        round(p["pace"]), p["days"], p["from"], p["to"], int(setting(st, "floor")))
        if p["days"] else "No saved KPI days yet, so the pace is the %d floor." % int(setting(st, "floor")))
    learn = ("Survival per attempt %.0f%% (%s), %.2f Dial 1st/2nd numbers per traced record (%s), cushion %.2f%s." % (
        s * 100, "measured over %d run(s)" % s_n if s_n else "starting guess",
        npr, "measured over %d batch(es)" % npr_n if npr_n else "starting guess", cushion,
        (", last refills within %.0f%% of real dials" % (100 * sum(errors[-4:]) / len(errors[-4:]))) if errors else ""))
    days_line = "; ".join("%s %d -> %d" % (d.strftime("%a"), row["without"], predicted[d.isoformat()])
                          for row, d in zip(plan, cover))
    held_lines = ["- %s, %s: %s" % (it["street"], it["city"], it["why"]) for it in room["held"]]
    lines = [pace_line,
             "On his lists now: %d callable Dial 1st/2nd numbers on %d records (by rung R2C..CA4: %s)." % (
                 sum(nums), sum(counts["records"]), "/".join(str(n) for n in nums)),
             learn,
             "Dials expected each day, now -> with this batch (need %d): %s." % (round(p["pace"] * cushion), days_line)]
    if held_lines:
        lines.append("Held, not traced (%d):" % len(held_lines))
        lines += held_lines
    if ftm:
        lines.append("Foreclosures waiting for your daily foreclosure command (not traced here): %d." % len(ftm))
    if short:
        lines.append("Short %d record(s): the waiting room ran out. Pulling new records by id is the next piece; "
                     "until then, adding records in SiftMap covers it." % short)
    if not take:
        head = "%s refill: no batch needed. %s" % (weekday, "The lists cover every day until the next refill."
                                                    if not want else "Nothing traceable is waiting.")
        run["staged"] = 0
        h.setdefault("runs", []).append(run)
        if ctx.live:
            save_history(h)
        ctx.out.head = head
        ctx.out.lines += lines
        if ctx.live:
            _post("*%s*\n%s" % (head, "\n".join(lines)), st)
        return
    items = [{k: it[k] for k in ("record_uuid", "street", "city", "first", "last", "preset", "dataflik_id")} for it in take]
    if not ctx.live:
        ctx.out.would_usd = usd
        ctx.out.head = "%s refill (plan): would stage %d record(s) to trace, about $%.2f." % (weekday, len(take), usd)
        ctx.out.lines += lines
        return
    bid = ledger.batch_create(st.id, KIND, items, usd)
    run["batch"] = bid
    h.setdefault("runs", []).append(run)
    save_history(h)
    by = {}
    for it in take:
        by[it["preset"].split()[0]] = by.get(it["preset"].split()[0], 0) + 1
    mix = ", ".join("%s %d" % (k.rstrip("-"), n) for k, n in by.items())
    head = ("%s refill: trace %d records (%s) for about $%.2f (Tracerfy + Trestle; the DataSift trace is free)?"
            % (weekday, len(take), mix, usd))
    ask = ("To approve: reply *yes* right here (also: that's fine, go ahead, sure, release, refill, go, reload). "
           "*release batch %d* then *confirm %d* works too. Anything else = no, and nothing is spent." % (bid, bid))
    ctx.out.batch = bid
    ctx.out.head = head
    ctx.out.lines += lines
    _post("*%s*\n%s\n%s" % (head, "\n".join(lines), ask), st)


# ----------------------------------------------------------------------------- the release

def _child_env() -> dict:
    env = dict(os.environ)
    if not env.get("DATASIFT_API_KEY") and env.get("REISIFT_API_KEY"):
        env["DATASIFT_API_KEY"] = env["REISIFT_API_KEY"]
    env["AGENTS_BOARD_SIGNER"] = "Dylan"
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUNBUFFERED"] = "1"
    return env


_RESOLVED = re.compile(r"resolved (\d+), unresolved (\d+)")
_ALREADY = re.compile(r"ALREADY TRACED - (\d+)")


def run_trace(csv_path: Path, commit: bool, runner=None) -> dict:
    """Jeff's one pipeline on the box. Returns {ok, resolved, unresolved, already, tail}."""
    cmd = [sys.executable, str(SRC / "main.py"), "skip-trace", "--csv-path", str(csv_path)]
    if commit:
        cmd.append("--commit")
    runner = runner or (lambda c: subprocess.run(c, cwd=str(APP), env=_child_env(), capture_output=True, text=True,
                                                 timeout=3600))
    r = runner(cmd)
    text = (r.stdout or "") + "\n" + (r.stderr or "")
    m = _RESOLVED.search(text)
    a = _ALREADY.search(text)
    tail = [ln for ln in text.strip().splitlines() if ln.strip()][-3:]
    return {"ok": r.returncode == 0 and m is not None, "resolved": int(m.group(1)) if m else 0,
            "unresolved": int(m.group(2)) if m else 0, "already": int(a.group(1)) if a else 0, "tail": tail}


def _write_csv(path: Path, items: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["Property Street", "Property City", "First Name", "Last Name"])
        w.writeheader()
        for it in items:
            w.writerow({"Property Street": it["street"], "Property City": it["city"],
                        "First Name": it["first"], "Last Name": it["last"]})


def _board_since(owner_uuid: str, since: datetime) -> bool:
    # 2026-12-29: on the box the CRM key is REISIFT_API_KEY; only the child process got it copied to
    # DATASIFT_API_KEY, so this read failed every time and batches 12 and 14 reported "0 of 30" boards
    # that were really posted. Same copy as _child_env.
    if not os.environ.get("DATASIFT_API_KEY") and os.environ.get("REISIFT_API_KEY"):
        os.environ["DATASIFT_API_KEY"] = os.environ["REISIFT_API_KEY"]
    import datasift_api as api  # noqa: PLC0415
    try:
        posts = api.get_message_board(owner_uuid)
    except Exception:  # noqa: BLE001
        return False
    for p in posts or []:
        try:
            if datetime.fromisoformat(str(p.get("created")).replace("Z", "+00:00")) >= since - timedelta(minutes=2):
                return True
        except ValueError:
            continue
    return False


def release(batch_id: int, *, commit: bool = False, crm=None, runner=None, board_check=None, **_kw) -> dict:
    from skip_trace_agent import already_traced  # noqa: PLC0415
    b = ledger.batch(int(batch_id))
    if not b:
        raise SystemExit("no batch %d" % batch_id)
    if b["kind"] != KIND:
        raise SystemExit("batch %d is a %s batch" % (batch_id, b["kind"]))
    if b["status"] != "staged":
        raise SystemExit("batch %d is %s, not staged" % (batch_id, b["status"]))
    items = b["items"]
    if not commit:
        return {"would_trace": len(items), "usd": b.get("usd"), "text": "%d record(s) to trace" % len(items)}
    if crm is None:
        from .crm import CRM  # noqa: PLC0415
        crm = CRM()
    board_check = board_check or _board_since
    # re-check every record: traced since staging, or no longer findable = left out
    keep, dropped = [], []
    for it in items:
        try:
            rec = crm.record(it["record_uuid"])
        except Exception:  # noqa: BLE001
            dropped.append((it, "could not be read"))
            continue
        if already_traced(rec):
            dropped.append((it, "traced since the ask"))
            continue
        keep.append(it)
    approved = len(items)
    path = DATA / ("batch_%d.csv" % int(batch_id))
    _write_csv(path, keep)
    started = datetime.now(timezone.utc)
    result = {"approved": approved, "sent": len(keep), "dropped": [[d[0]["street"], d[1]] for d in dropped]}
    if not keep:
        result["text"] = "Batch %d: nothing left to trace (%d left out)." % (batch_id, len(dropped))
        ledger.batch_set(int(batch_id), "released", result)
        _post(result["text"])
        return result
    dry = run_trace(path, False, runner)
    result["dry"] = dry
    if not dry["ok"]:
        result["text"] = ("Batch %d NOT traced: the dry run did not finish (%s). Nothing was spent; the batch stays staged."
                          % (batch_id, " | ".join(dry["tail"])[:300]))
        _post(result["text"])
        return result
    if dry["resolved"] > approved:
        result["text"] = ("Batch %d NOT traced: the dry run would trace %d records, more than the %d approved. "
                          "Nothing was spent." % (batch_id, dry["resolved"], approved))
        _post(result["text"])
        return result
    live = run_trace(path, True, runner)
    result["commit"] = live
    # read back every record
    traced = d12 = scored = boards = with_phones = 0
    for it in keep:
        try:
            rec = crm.record(it["record_uuid"])
        except Exception:  # noqa: BLE001
            continue
        phones = (rec.get("owner") or {}).get("phones") or []
        if already_traced(rec):
            traced += 1
        if phones:
            with_phones += 1
        scored += sum(1 for p in phones if gate.phone_tier(p))
        d12 += callable_numbers(rec)
        ou = (rec.get("owner") or {}).get("uuid") or ""
        if ou and board_check(ou, started):
            boards += 1
    usd = round(len(keep) * DEFAULTS["usd_per_record"] + scored * DEFAULTS["usd_per_number"], 2)
    ledger.event("refill-%d" % int(batch_id), b["stage"], "", "trace", {"batch": int(batch_id), "records": len(keep),
                                                                       "numbers_scored": scored}, usd=usd)
    result.update({"traced": traced, "with_phones": with_phones, "dial12": d12, "scored": scored, "boards": boards,
                   "usd": usd})
    h = load_history()
    h.setdefault("batches", []).append({
        "batch": int(batch_id), "day": started.astimezone(TZ).date().isoformat(), "source": "first trace",
        "records": len(keep), "dial12": d12, "numbers_per_record": round(d12 / len(keep), 2) if keep else None,
        "scored_per_record": round(scored / len(keep), 2) if keep else None, "usd": usd})
    for r in reversed(h.get("runs") or []):
        if r.get("batch") == int(batch_id):
            after = list(r.get("numbers") or [0] * RUNGS)
            after[0] += d12
            r["numbers_after"] = after
            break
    save_history(h)
    status = "released" if live["ok"] else "failed"
    ledger.batch_set(int(batch_id), status, result)
    ok = live["ok"] and traced == len(keep) and boards == len(keep)
    lines = ["%d of %d records traced, %d with phones, %d callable Dial 1st/2nd numbers (%.2f a record), %d numbers "
             "scored, about $%.2f." % (traced, len(keep), with_phones, d12, d12 / len(keep), scored, usd),
             "Board posts read back: %d of %d." % (boards, len(keep))]
    if dropped:
        lines.append("Left out: " + "; ".join("%s (%s)" % (d[0]["street"], d[1]) for d in dropped))
    if not live["ok"]:
        lines.append("The trace command did not finish cleanly: %s" % " | ".join(live["tail"])[:300])
    head = "Batch %d %s." % (batch_id, "done and checked" if ok else "finished, NOT everything checked out (see below)")
    result["text"] = "*%s*\n%s" % (head, "\n".join(lines))
    _post(result["text"])
    return result

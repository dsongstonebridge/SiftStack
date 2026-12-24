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

  5. (4a3) Trust owners the runner sets aside ("the owner is a business or trust") go through Jeff's 12-18
     method, `trust_owner_check.py propose` (free: names from the trust, the Assessor and the deeds, the
     death check on every name). She posts ONE numbered table, A first. Jeff answers by number in Slack,
     "names N: 1 yes, 2 no, 3 Mary Smith, 4 wait", then "confirm N": only then is a name written (trust
     name kept in company, owner backed up first, read back, a PROPERTY board post on each house). A
     renamed record is a person the next morning and goes through the free check like any other. This
     batch never holds up the others.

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
TRUST_KIND = "dptrust"  # 4a3: trust owners in 08 -> a person's name (Jeff's 12-18 method), his answers by number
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
PROPOSER = None                                # the selftest injects a fake trust_owner_check propose
APPLIER = None                                 # the selftest injects a fake trust_owner_check apply
TRUST_WHY = "business or trust"                # the runner's SKIPPED line for an owner with no person name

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


# ----------------------------------------------------------------------------- 4a3: trust owners in 08

def _left_key(record_uuid: str) -> str:
    return "dptrust:left:%s" % record_uuid


def trust_left(record_uuid: str) -> str:
    """The day Jeff said leave this record's owner name alone, or ""."""
    from .. import store  # noqa: PLC0415
    return store.kv_get(_left_key(record_uuid))


def run_propose(rows: list[dict], st=None) -> list[dict]:
    """trust_owner_check.py propose (free) on the trust records. Returns its proposals."""
    if PROPOSER is not None:
        return PROPOSER(rows)
    return _tool("propose", rows, st)


def run_apply(items: list[dict], st=None) -> list[dict]:
    if APPLIER is not None:
        return APPLIER(items)
    return _tool("apply", items, st, commit=True)


LAST_TOOL_ERROR = {"text": ""}     # the child's exit code + last stderr lines, when it failed


def _tool(cmd: str, rows: list[dict], st=None, commit: bool = False) -> list[dict]:
    DATA.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    lst, out = DATA / ("trust_%s_%s_in.json" % (cmd, stamp)), DATA / ("trust_%s_%s_out.json" % (cmd, stamp))
    lst.write_text(json.dumps(rows, indent=2, default=str), encoding="utf-8")
    args = [sys.executable, str(SRC / "trust_owner_check.py"), cmd, "--list", str(lst), "--out", str(out)]
    if commit:
        args.append("--commit")
    env = _child_env()
    env.setdefault("JODEE_BACKUP_DIR", str(DATA / "backups"))
    LAST_TOOL_ERROR["text"] = ""
    try:
        cp = subprocess.run(args, cwd=str(SRC), env=env, capture_output=True, text=True, timeout=int(setting(st, "timeout_s")))
        if cp.returncode:
            LAST_TOOL_ERROR["text"] = "exit %d: %s" % (cp.returncode, " | ".join((cp.stderr or "").strip().splitlines()[-3:])[:400])
    except subprocess.TimeoutExpired:
        LAST_TOOL_ERROR["text"] = "timed out"
    return json.loads(out.read_text(encoding="utf-8")) if out.exists() else []


GROUP_WORDS = {"A": "one person named", "B": "two or more people named", "C": "judgment call", "D": "no person found",
               "E": "could not check"}


def trust_table(props: list[dict], bid: int) -> tuple[str, list[str], str]:
    head = ("Trust owners batch %d: %d record(s) in deep prospecting have no person's name on the owner "
            "(your 12-18 method). Free, nothing written yet." % (bid, len(props)))
    lines = []
    for p in props:
        g = p.get("group") or "E"
        prop = p.get("proposed") or {}
        now = prop.get("full") or ("leave it alone" if g == "C" and not prop else "nobody to propose")
        line = "%d. [%s %s] %s: %s -> *%s*" % (p.get("n"), g, GROUP_WORDS.get(g, ""), p.get("street"),
                                               p.get("was") or "(blank)", now)
        if p.get("source"):
            line += " (from %s)" % p["source"]
        lines.append(line)
        more = [n for n in (p.get("named") or []) + (p.get("others") or []) if n != prop.get("full")]
        if more:
            lines.append("    also named: %s" % "; ".join(dict.fromkeys(more)))
        for d in p.get("deaths") or []:
            if str(d.get("summary") or "").upper().startswith(("CONFIRMED", "POSSIBLE", "LIKELY")):
                lines.append("    death check: %s - %s" % (d["name"], str(d["summary"])[:140]))
        if p.get("also"):
            lines.append("    same owner on: %s (one edit covers all)" % ", ".join(a["street"] for a in p["also"]))
        if p.get("note"):
            lines.append("    note: %s" % p["note"])
    tail = ("Answer by number: *names %d: 1 yes, 2 no, 3 Mary Smith, 4 wait*, then *confirm %d*. yes = the name shown; "
            "no = leave the owner as it is (a note goes on the board); a typed name = that name; wait = ask me again "
            "later. Numbers you leave out count as wait. Nothing is written until you confirm." % (bid, bid))
    return head, lines, tail


_NAMES_RX = re.compile(r"^\s*names?\s+(?:batch\s+)?#?(\d+)\s*[:\-]?\s*(.+)$", re.I | re.S)
_ITEM_RX = re.compile(r"^\s*#?(\d+)\s*[.):=\-]?\s*(.+?)\s*$")


def parse_names(text: str):
    """(batch id, {number: decision}) for Jeff's answer to a trust table, else None.
    decision: "yes" | "no" | "wait" | {"first", "last"}."""
    m = _NAMES_RX.match(text or "")
    if not m:
        return None
    out = {}
    for part in re.split(r"[,;\n]+", m.group(2)):
        if not part.strip():
            continue
        im = _ITEM_RX.match(part)
        if not im:
            return None
        n, val = int(im.group(1)), im.group(2).strip().strip(".")
        low = val.lower()
        if low in ("yes", "y", "ok", "approve", "approved"):
            out[n] = "yes"
        elif low in ("no", "n", "leave", "leave it", "skip"):
            out[n] = "no"
        elif low in ("wait", "later", "hold"):
            out[n] = "wait"
        else:
            words = [w for w in re.split(r"\s+", val) if w]
            if len(words) < 2:
                return None
            out[n] = {"first": " ".join(words[:-1]).title(), "last": words[-1].title()}
    return (int(m.group(1)), out) if out else None


def _say_decision(d) -> str:
    if isinstance(d, dict):
        return "write %s %s" % (d["first"], d["last"])
    return {"yes": "write the name shown", "no": "leave it, board note", "wait": "wait"}.get(d, str(d))


def slack_names(parsed, user: str, channel: str, thread: str, now=None) -> dict:
    """Store Jeff's answers on the staged trust batch and arm `confirm N` (read by a pattern, never a model)."""
    from datetime import timezone  # noqa: PLC0415
    from .. import release as release_mod, slack_app, store  # noqa: PLC0415
    bid, answers = parsed
    now = now or datetime.now(timezone.utc)

    def say(t: str) -> None:
        slack_app.post(channel, t, thread_ts=thread)
    if user not in release_mod.releasers():
        say("Only a person named as a releaser can answer a trust owners table.")
        return {"names": "refused", "why": "not a releaser"}
    b = ledger.batch(bid)
    if not b or b.get("kind") != TRUST_KIND:
        say("There is no trust owners batch %d." % bid)
        return {"names": "refused", "why": "no such batch"}
    if b["status"] != "staged":
        say("Batch %d is %s, so it can no longer be answered." % (bid, b["status"]))
        return {"names": "refused", "why": "not staged"}
    items = b["items"]
    nums = {int(it.get("n") or 0) for it in items}
    bad = sorted(n for n in answers if n not in nums)
    if bad:
        say("Batch %d has no number %s. Nothing was saved; answer again." % (bid, ", ".join(map(str, bad))))
        return {"names": "refused", "why": "unknown numbers"}
    lines = []
    for it in items:
        n = int(it.get("n") or 0)
        if n in answers:
            d = answers[n]
            if d == "yes" and not it.get("proposed"):
                say("Number %d has no name to say yes to. Type a name for it, or no / wait. Nothing was saved." % n)
                return {"names": "refused", "why": "yes without a name"}
            it["decision"] = d
        lines.append("%d. %s: %s" % (n, it.get("street"), _say_decision(it.get("decision") or "wait")))
    ledger.batch_items_set(bid, items)
    store.kv_set(release_mod._key(user, bid), now.isoformat(timespec="seconds"))
    say("Saved your answers for batch %d:\n%s\nReply `confirm %d` within %d minutes to write them."
        % (bid, "\n".join(lines), bid, release_mod.CONFIRM_MINUTES))
    return {"names": "saved", "batch": bid}


def release_trust(batch_id: int, *, commit: bool = False, **_kw) -> dict:
    """Jeff's confirm on a trust batch: write only his decisions; the waits go into a new batch."""
    b = ledger.batch(int(batch_id))
    if not b:
        raise SystemExit("no batch %d" % batch_id)
    if b["kind"] != TRUST_KIND:
        raise SystemExit("batch %d is a %s batch" % (batch_id, b["kind"]))
    if b["status"] != "staged":
        raise SystemExit("batch %d is %s, not staged" % (batch_id, b["status"]))
    items = b["items"]
    decided = [it for it in items if it.get("decision") in ("yes", "no") or isinstance(it.get("decision"), dict)]
    waits = [it for it in items if it not in decided]
    if not commit:
        return {"would": len(decided), "waiting": len(waits),
                "text": "%d trust owner answer(s) to write, %d waiting" % (len(decided), len(waits))}
    if not decided:
        raise SystemExit("batch %d has no answers yet: reply names %d: 1 yes, 2 no, ... first" % (batch_id, batch_id))
    res = run_apply(decided)
    from .. import store  # noqa: PLC0415
    if len(res) < len(decided):
        # The writer crashed or stopped early: keep the batch staged, so nothing is marked done that was not.
        why = LAST_TOOL_ERROR["text"] or "it returned %d result(s) for %d answer(s)" % (len(res), len(decided))
        _post_long("Trust owners batch %d: the name writer failed, nothing marked done." % int(batch_id),
                   ["%s. The batch is still staged; tell Claude." % why] +
                   ["%s: %s" % (r.get("street"), "done" if r.get("done") else (r.get("why") or "not done")) for r in res],
                   "", None)
        raise SystemExit("batch %d: the trust owner writer failed (%s); still staged" % (int(batch_id), why))
    by_n = {it.get("n"): it for it in decided}
    for r in res:              # each name written goes in the change log: `autopilot undo release-N` puts it back
        it = by_n.get(r.get("n"))
        if it and r.get("final") and it.get("owner_uuid"):
            ledger.change("release-%d" % int(batch_id), b["stage"], it["record_uuid"], "owner",
                          {"owner_uuid": it["owner_uuid"], "first_name": it.get("was_first") or "",
                           "last_name": it.get("was_last") or "", "company": it.get("was_company") or ""},
                          {"first_name": r["final"]["first"], "last_name": r["final"]["last"]})
    today = datetime.now(TZ).date().isoformat()
    for it in decided:
        if it.get("decision") == "no":
            for pr in [it] + list(it.get("also") or []):
                store.kv_set(_left_key(pr["record_uuid"]), today)
    done = [r for r in res if r.get("done")]
    result = {"sent": len(done), "of": len(decided), "results": {"written or noted": len(done),
                                                                 "not done": len(decided) - len(done)},
              "left": [[r.get("street"), r.get("why")] for r in res if not r.get("done")]}
    new_bid = 0
    if waits:
        for i, it in enumerate(waits, 1):
            it["n"] = i
        new_bid = ledger.batch_create(b["stage"], TRUST_KIND, waits, 0.0)
        result["next_batch"] = new_bid
    ledger.batch_set(int(batch_id), "released", result)
    lines = ["%s: %s%s" % (r.get("street"), "done" if r.get("done") else "NOT done",
                           (" - " + r["why"]) if r.get("why") else (" (%s)" % r["boards"] if r.get("boards") else ""))
             for r in res]
    if new_bid:
        lines.append("%d record(s) you said wait on are now batch %d (answer them with names %d: ...)." % (len(waits), new_bid, new_bid))
    _post_long("Trust owners batch %d: %d of %d answer(s) done." % (int(batch_id), len(done), len(decided)), lines, "", None)
    return result


def stage_trust(trust: list[dict], st, out) -> list[str]:
    """Propose names for the trust records, stage one batch, post the table. Returns lines for the main post."""
    keep, said_no = [], []
    for x in trust:
        day = trust_left(x.get("record_uuid") or "")
        (said_no if day else keep).append((x, day))
    lines = ["- %s: trust owner, you said leave the name (%s)" % (x["street"], day) for x, day in said_no]
    if not keep:
        return lines
    props = run_propose([{"record_uuid": x["record_uuid"], "street": x["street"], "city": x.get("city", "")}
                         for x, _ in keep])
    todo = [p for p in props if p.get("group") != "-"]
    if not todo:
        return lines + ["- %s: owner already reads as a person now" % p.get("street") for p in props]
    for i, p in enumerate(todo, 1):
        p["n"] = i
    bid = ledger.batch_create(st.id, TRUST_KIND, todo, 0.0)
    head, tl, tail = trust_table(todo, bid)
    err = _post_long(head, tl, tail, st)
    if err:
        out.problem("the trust table post failed: %s" % err)
    lines.append("- %d trust owner(s) went to their own table, batch %d (answer there)." % (len(todo), bid))
    return lines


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
    trust = [x for x in by["skipped"] if TRUST_WHY in str(x.get("why") or "")]
    trust_lines = stage_trust(trust, st, out) if trust else []
    skipped = [(x["street"], x.get("why", "")) for x in by["skipped"] if x not in trust] + list(left_out)
    if trust_lines:
        lines.append("Trust owners (%d):" % len(trust))
        lines += trust_lines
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
    waiting_all = _waiting(st.id)
    waiting = [b for b in waiting_all if b["kind"] != TRUST_KIND]
    trust_wait = [b for b in waiting_all if b["kind"] == TRUST_KIND]
    if waiting:
        waiting = waiting_all
        lines = []
        for b in waiting:
            if b["kind"] == TRUST_KIND:
                lines.append("- Batch %d: %d trust owner name(s) waiting for your answers by number, listed %s."
                             % (b["id"], b["count"], str(b.get("created") or "")[:10]))
            elif b["kind"] == PREP_KIND:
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
    pre = ["Still waiting: trust owners batch %d (%d name(s)), answer with names %d: ..." % (b["id"], b["count"], b["id"])
           for b in trust_wait]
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

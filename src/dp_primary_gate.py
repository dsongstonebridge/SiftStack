"""Primary-number gate: never deep prospect a record whose owner we already reached.

Jeff, 2026-12-10: "I never ever want to deep prospect a record that at one point
had a correct and primary number." Primary means the caller marked that number
as the decision maker's. The one exception: that number was LATER marked Wrong
(we reached the wrong Kathy), which is different from No Answer.

Why the record history and not today's phone status: a "No Answer" call
disposition overwrites CORRECT with NO_ANSWER (Philpot, 11260 E 138th St N, and
18 of the 137 records in the 12/9 "08 Send to DP" run), and the DP presets can
only filter on phone status, not Primary. The activity log keeps every Primary
ever set, so this reads `GET /api/internal/property/{uuid}/logs/` (free,
read-only).

Rule, per number ever set as Primary (in the log, or Primary now):
    its status now (or its last logged status if it left the record) is
    WRONG or WRONG_DNC  -> ignored, the record may be deep prospected
    anything else       -> the record is NOT deep prospected
A number that was Correct but never Primary does not block (Jeff: "if the
number was never primary at any point then we will deep prospect").

    python src/dp_primary_gate.py --list records.json   # [{"street", "city", "state"} or {"uuid"}]
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

WRONG = {"WRONG", "WRONG_DNC"}
# A restore never re-marks a number already in one of these: Correct needs nothing, and a
# Wrong / DNC / Dead mark is a person's decision that Correct must never overwrite.
NO_REMARK = {"CORRECT", "WRONG", "WRONG_DNC", "DNC", "DEAD"}
MAIL_ONLY = "Mail Only- DNC or Failed DP"

# Records Jeff chose to deep prospect anyway (the gate lets them through and never restores
# them). Kept OUT of git: the repo is a public fork and this names real addresses.
KEEP_FILE = Path(__file__).resolve().parents[1] / "output" / "dp_primary_keep.json"


def load_keep(path: Path | None = None) -> dict[str, dict]:
    """uuid -> entry from KEEP_FILE ([{"uuid", "street", "reason", "date"}]). Missing file = none."""
    f = Path(path or KEEP_FILE)
    if not f.exists():
        return {}
    return {e["uuid"]: e for e in json.loads(f.read_text(encoding="utf-8")) if e.get("uuid")}


def _digits(n) -> str:
    d = re.sub(r"\D", "", str(n or ""))
    return d[-10:] if len(d) >= 10 else ""


def primaries(logs: list[dict], rec: dict) -> list[dict]:
    """Every number ever set as Primary on this record, with when/who and its latest status.
    Pure: no network, so it is tested offline."""
    owner = rec.get("owner") or {}
    now_status = {_digits(p.get("number")): (p.get("status") or "UNKNOWN").upper()
                  for p in owner.get("phones") or [] if _digits(p.get("number"))}
    last_logged: dict[str, str] = {}
    seen: dict[str, dict] = {}
    for x in sorted(logs or [], key=lambda x: str(x.get("timestamp") or "")):
        pay = x.get("payload") or {}
        o = pay.get("owner") or {}
        if x.get("event_type") == "owner.phone.status.updated":
            st = o.get("status") or []
            n = _digits(o.get("phone"))
            if n and len(st) > 1 and st[1]:
                last_logged[n] = str(st[1]).upper()
        if x.get("event_type") == "owner.updated" and "primary_phone" in o:
            ch = o.get("primary_phone") or []
            n = _digits(ch[-1] if isinstance(ch, list) and ch else ch)
            if n and n not in seen:
                seen[n] = {"number": n, "set": str(x.get("timestamp") or ""), "by": x.get("author") or ""}
    cur = _digits(owner.get("primary_phone"))
    if cur and cur not in seen:
        seen[cur] = {"number": cur, "set": "primary now", "by": ""}
    out = []
    for n, e in seen.items():
        e["status"] = now_status.get(n) or last_logged.get(n) or "UNKNOWN"
        e["blocks"] = e["status"] not in WRONG
        out.append(e)
    return out


def verdict(logs: list[dict], rec: dict) -> dict:
    p = primaries(logs, rec)
    block = [e for e in p if e["blocks"]]
    if block:
        why = "; ".join(f"{_fmt(e['number'])} set Primary {e['set'][:10]}"
                        f"{' by ' + e['by'] if e['by'] else ''}, status now {e['status']}" for e in block)
        return {"skip": True, "reason": f"a decision-maker number was marked Primary ({why})",
                "primaries": p}
    return {"skip": False, "reason": "", "primaries": p}


def _status_title(rec: dict) -> str:
    st = rec.get("status")
    if isinstance(st, dict):
        st = st.get("title") or st.get("value") or st.get("name")
    return str(st or "")


def restore_plan(logs: list[dict], rec: dict, window_hours: float = 24.0) -> dict:
    """What a blocked record looked like before it was moved into Deep Prospecting.

    Jeff, 2026-12-10: a record that wrongly reached the DP presets gets its lead status
    and call attempts put back to what they were. Read from the activity log:
      - status: the LAST change INTO "deep prospecting"; the value before it.
      - attempts: the last reset to 0 within `window_hours` of that move, either side
        (the bulk prep resets attempts before OR after the status change; 12-09 saw both).
    Only fields still showing the DP prep values are restored (status still Deep
    Prospecting, attempts still 0), so a later human change is never overwritten.
    Pure: no network."""
    from datetime import datetime

    def ts(x):
        try:
            return datetime.strptime(str(x.get("timestamp"))[:19], "%Y-%m-%d %H:%M:%S")
        except ValueError:
            return None

    L = sorted(logs or [], key=lambda x: str(x.get("timestamp") or ""))
    move = None
    for x in L:
        if x.get("event_type") == "property.status.updated":
            st = ((x.get("payload") or {}).get("property") or {}).get("status") or []
            if len(st) > 1 and str(st[1] or "").lower() == "deep prospecting":
                move = x
    plan = {"status_from": None, "status_to": None, "attempts_from": None, "attempts_to": None,
            "moved_at": None, "moved_by": None, "note": ""}
    plan["mark_correct"], plan["not_marked"] = correct_plan(rec)
    if not move:
        plan["note"] = "no move into Deep Prospecting in the log"
        return plan
    plan["moved_at"], plan["moved_by"] = str(move.get("timestamp")), move.get("author") or ""
    prev = move["payload"]["property"]["status"][0]
    cur_status = _status_title(rec)
    if prev and cur_status.lower() == "deep prospecting":
        plan["status_from"], plan["status_to"] = cur_status, prev
        # Jeff, 2026-12-10: a decision maker who asked for DNC goes to Mail Only, never
        # back to Prospecting where the record's other numbers would get called.
        dnc = [e for e in primaries(logs, rec) if e["blocks"] and e["status"] == "DNC"]
        if dnc:
            plan["status_to"] = MAIL_ONLY
            plan["note"] = "Primary " + ", ".join(_fmt(e["number"]) for e in dnc) + " is DNC"
    mt = ts(move)
    resets = []
    for x in L:
        if not str(x.get("event_type") or "").startswith("property.predictivecall.attempts"):
            continue
        ch = ((x.get("payload") or {}).get("property") or {}).get("predictivecall_attempts") or []
        t = ts(x)
        if len(ch) > 1 and ch[1] == 0 and (ch[0] or 0) > 0 and t and mt and \
                abs((t - mt).total_seconds()) <= window_hours * 3600:
            resets.append(int(ch[0]))
    cur_att = int(rec.get("predictivecall_attempts") or 0)
    if resets and cur_att == 0:
        plan["attempts_from"], plan["attempts_to"] = 0, resets[-1]
    return plan


def correct_plan(rec: dict) -> tuple[list[str], list[str]]:
    """Which number to mark Correct when a blocked record is restored (Jeff, 2026-12-10:
    "numbers marked primary... mark them correct whenever you do the restoration,
    without touching any other number").

    Only the number that is Primary RIGHT NOW, and only when its status is not already
    Correct and not Wrong / DNC / Dead. A No Answer dispo wiped its Correct mark; putting
    it back keeps the record out of the 07B DP prep next time. A number that was Primary
    once but is not any more (a person moved Primary off it) is left alone.
    Returns (numbers to mark, reasons for numbers left alone). Pure: no network."""
    owner = rec.get("owner") or {}
    cur = _digits(owner.get("primary_phone"))
    if not cur:
        return [], ["no Primary number now"]
    ph = next((p for p in owner.get("phones") or [] if _digits(p.get("number")) == cur), None)
    if ph is None:
        return [], [f"Primary {_fmt(cur)} is not in the phone list"]
    st = (ph.get("status") or "UNKNOWN").upper()
    if st in NO_REMARK:
        return [], [f"Primary {_fmt(cur)} is already {st}"]
    return [cur], []


def _phone_snapshot(owner: dict) -> dict:
    """number -> every field of that phone except status (tags sorted), plus its status."""
    out = {}
    for p in owner.get("phones") or []:
        n = _digits(p.get("number"))
        if not n:
            continue
        rest = {k: (sorted(json.dumps(t, sort_keys=True) for t in v) if k == "tags" and isinstance(v, list) else v)
                for k, v in p.items() if k not in ("status", "updated", "modified", "updated_at", "modified_at")}
        out[n] = {"status": (p.get("status") or "UNKNOWN").upper(), "rest": rest}
    return out


def mark_correct(property_uuid: str, numbers: list[str]) -> list[str]:
    """Set each number's status to CORRECT, one full phone object at a time, then read
    the whole record back and prove that ONLY those statuses changed: every other number
    keeps its status, tags and fields, no number is added or lost, and Primary is unchanged.
    Raises RuntimeError otherwise."""
    import datasift_api as api
    if not numbers:
        return []
    rec = api.get_property(property_uuid)
    owner = rec.get("owner") or {}
    owner_uuid = owner.get("uuid")
    if not owner_uuid:
        raise RuntimeError(f"no owner uuid on {property_uuid}; nothing marked")
    before = _phone_snapshot(owner)
    prim_before = _digits(owner.get("primary_phone"))
    for n in numbers:
        ph = next((p for p in owner.get("phones") or [] if _digits(p.get("number")) == n), None)
        if ph is None:
            raise RuntimeError(f"{_fmt(n)} not on {property_uuid}; nothing marked")
        new = dict(ph)
        new["status"] = "CORRECT"
        api.upsert_phones(owner_uuid, [new])
    after_rec = api.get_property(property_uuid)
    after = _phone_snapshot(after_rec.get("owner") or {})
    problems = []
    if set(after) != set(before):
        problems.append(f"phone list changed: lost {sorted(set(before) - set(after))}, "
                        f"added {sorted(set(after) - set(before))}")
    for n, b in before.items():
        a = after.get(n)
        if a is None:
            continue
        if n in numbers:
            if a["status"] != "CORRECT":
                problems.append(f"{_fmt(n)} reads {a['status']}, not CORRECT")
        elif a["status"] != b["status"]:
            problems.append(f"{_fmt(n)} status changed {b['status']} -> {a['status']}")
        if a["rest"].get("tags") != b["rest"].get("tags"):
            problems.append(f"{_fmt(n)} tags changed")
    if _digits((after_rec.get("owner") or {}).get("primary_phone")) != prim_before:
        problems.append("Primary number changed")
    if problems:
        raise RuntimeError(f"phone check failed on {property_uuid}: " + "; ".join(problems))
    return list(numbers)


def restore(property_uuid: str, plan: dict) -> dict:
    """Write the plan and read it back. Raises on a write that did not stick."""
    import datasift_api as api
    done = {}
    if plan.get("status_to"):
        api.set_property_status(property_uuid, plan["status_to"])     # reads back itself
        done["status"] = plan["status_to"]
    if plan.get("attempts_to") is not None:
        api._request("POST", f"{api.CORE_BASE}/api/internal/property/{property_uuid}/predictivecall-attempts/",
                     json_body={"predictivecall_attempts": int(plan["attempts_to"])})
        back = int(api.get_property(property_uuid).get("predictivecall_attempts") or 0)
        if back != int(plan["attempts_to"]):
            raise RuntimeError(f"call attempts did not stick on {property_uuid}: wrote "
                               f"{plan['attempts_to']}, reads {back}")
        done["attempts"] = back
    if plan.get("mark_correct"):
        done["marked_correct"] = mark_correct(property_uuid, plan["mark_correct"])
    return done


def describe(plan: dict) -> str:
    parts = []
    if plan.get("status_to"):
        parts.append(f"status {plan['status_from']} -> {plan['status_to']}"
                     + (f" ({plan['note']})" if plan.get("note") else ""))
    if plan.get("attempts_to") is not None:
        parts.append(f"call attempts {plan['attempts_from']} -> {plan['attempts_to']}")
    if plan.get("mark_correct"):
        parts.append("Primary " + ", ".join(_fmt(n) for n in plan["mark_correct"]) + " -> Correct")
    elif plan.get("not_marked"):
        parts.append("no number marked Correct (" + "; ".join(plan["not_marked"]) + ")")
    return ", ".join(parts) or (plan.get("note") or "nothing to restore (already changed since)")


def _fmt(n: str) -> str:
    return f"{n[:3]}-{n[3:6]}-{n[6:]}" if len(n) == 10 else n


def fetch_logs(property_uuid: str) -> list[dict]:
    import datasift_api as api
    return api.get_all(f"{api.CORE_BASE}/api/internal/property/{property_uuid}/logs/")


def check(property_uuid: str, rec: dict, *, restore_crm: bool = False) -> dict:
    """Live check for one record. Raises on a failed read: an unread log is not a pass.
    A blocked record gets `restore` (its pre-DP status and call attempts, and its
    current Primary number marked Correct); with restore_crm=True they are written back
    and read back (Jeff, 2026-12-10). No other number is touched."""
    kept = load_keep().get(property_uuid)
    if kept:
        return {"skip": False, "kept": True, "primaries": [],
                "reason": f"kept in DP by Jeff ({kept.get('reason') or 'no reason given'}, {kept.get('date', '')})"}
    logs = fetch_logs(property_uuid)
    v = verdict(logs, rec)
    if v["skip"]:
        v["restore"] = restore_plan(logs, rec)
        if restore_crm:
            v["restored"] = restore(property_uuid, v["restore"])
    return v


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--list", required=True, help="JSON list of {street, city, state} or {uuid}")
    ap.add_argument("--restore", action="store_true",
                    help="WRITE: put blocked records' status and call attempts back (default: report only)")
    a = ap.parse_args(argv)
    import datasift_api as api
    rows = json.loads(Path(a.list).read_text(encoding="utf-8"))
    skip = 0
    for r in rows:
        try:
            uuid = r.get("uuid")
            if not uuid:
                hit = api.find_property_by_address(r["street"], r.get("city", ""), r.get("state", "OK"),
                                                   strict=True)
                if not hit:
                    print(f"NOT FOUND {r.get('street')}")
                    continue
                uuid = hit["uuid"]
            rec = api.get_property(uuid)
            v = check(uuid, rec, restore_crm=a.restore)
        except Exception as e:  # noqa: BLE001 - reported; never counted as a pass
            print(f"ERROR     {r.get('street') or r.get('uuid')}: {e}")
            continue
        name = r.get("street") or (rec.get("address") or {}).get("street") or uuid
        if v["skip"]:
            skip += 1
            print(f"SKIP      {name}: {v['reason']}")
            print(f"          {'restored' if a.restore else 'would restore'}: {describe(v['restore'])}")
        elif v.get("kept"):
            print(f"KEPT      {name}: {v['reason']}")
        else:
            print(f"OK        {name}")
    print(f"{skip} of {len(rows)} would be skipped")
    return 0


if __name__ == "__main__":
    sys.exit(main())

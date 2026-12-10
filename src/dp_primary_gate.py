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


def _fmt(n: str) -> str:
    return f"{n[:3]}-{n[3:6]}-{n[6:]}" if len(n) == 10 else n


def fetch_logs(property_uuid: str) -> list[dict]:
    import datasift_api as api
    return api.get_all(f"{api.CORE_BASE}/api/internal/property/{property_uuid}/logs/")


def check(property_uuid: str, rec: dict) -> dict:
    """Live check for one record. Raises on a failed read: an unread log is not a pass."""
    return verdict(fetch_logs(property_uuid), rec)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--list", required=True, help="JSON list of {street, city, state} or {uuid}")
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
            v = check(uuid, rec)
        except Exception as e:  # noqa: BLE001 - reported; never counted as a pass
            print(f"ERROR     {r.get('street') or r.get('uuid')}: {e}")
            continue
        name = r.get("street") or (rec.get("address") or {}).get("street") or uuid
        if v["skip"]:
            skip += 1
            print(f"SKIP      {name}: {v['reason']}")
        else:
            print(f"OK        {name}")
    print(f"{skip} of {len(rows)} would be skipped")
    return 0


if __name__ == "__main__":
    sys.exit(main())

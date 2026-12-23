"""CRM dispo check: did the caller set the record up right after the call? (Jeff, 2026-12-23)

READ-ONLY. It reads one record's history from DataSift and changes nothing.

The call rubric grades the call. This grades what the caller did in DataSift right after it,
by Jeff's rules:

  1. Lead status, from what happened on the call (--outcome):
       new_lead        interested AND UMBC gathered            -> New Lead
       cold_lead       says interested, UMBC missing/unclear,
                       or won't cooperate when asked           -> Cold Lead
       not_interested  no, for now or forever                  -> Not Interested
       remove          "remove my number" or the like          -> Mail Only - DNC or Failed DP
  2. Phone status on the number that was called (--reached):
       decision_maker  -> Correct AND Primary
       relative        -> Correct, NOT Primary (a related non-decision maker)
       wrong_number    -> Wrong
       an opt-out (--outcome remove) -> Correct DNC, Wrong DNC or Unknown DNC
  3. Assignee: for New Lead, Cold Lead, Mail Only or Not Interested the lead manager must be
     assigned BEFORE the status changes (the right assignee + status fires the sequence that
     makes the task, so tasks are not checked).
  4. Board note: no nitpicking. Missing note on a lead = flag; anything else is printed so the
     grader can compare it with the call and flag only a huge gap.

The outcome and who answered come from the graded call (the grader reads them off the
transcript). Nothing here grades the call itself.

  python dispo_check.py --call CA... --outcome new_lead --reached decision_maker
"""
from __future__ import annotations

import argparse
import re
from datetime import datetime, timedelta, timezone

from cc_common import (CALLS_JSON, OUT, ds_request, fmt_local, load_json, log, roster,
                       utc_to_local)

WINDOW = timedelta(hours=2)          # "right after the call"
LEAD_MANAGER_DEFAULT = "Diego Hoemann"

EXPECTED_STATUS = {
    "new_lead": ["new lead"],
    "cold_lead": ["cold lead"],
    "not_interested": ["not interested"],
    "remove": ["mail only dnc", "failed dp"],
    "none": [],          # no status outcome (a relative who only gave a number or a time)
}
STATUS_LABEL = {
    "new_lead": "New Lead", "cold_lead": "Cold Lead", "not_interested": "Not Interested",
    "remove": "Mail Only - DNC or Failed DP", "none": "no status change expected",
}
NEEDS_LEAD_MANAGER = {"new_lead", "cold_lead", "not_interested", "remove"}


def norm(s: str | None) -> str:
    """'new_lead' / 'Mail Only- DNC' -> 'new lead' / 'mail only dnc'."""
    return " ".join(re.sub(r"[_\-]+", " ", (s or "").lower()).split())


def ts(s: str) -> datetime:
    return datetime.strptime(s.replace("T", " ")[:19], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)


def digits(n) -> str:
    d = re.sub(r"\D", "", str(n or ""))
    return d[-10:]


def full_name(u: dict | None) -> str:
    u = u or {}
    return " ".join(x for x in (u.get("first_name"), u.get("last_name")) if x)


def owner_uuid_from_link(link: str) -> str:
    m = re.search(r"/owners/([0-9a-f-]{36})", link or "")
    return m.group(1) if m else ""


def property_events(prop_uuid: str, since: datetime) -> list[dict]:
    """This record's history back to `since`, oldest first. One record only, never a sweep."""
    out, offset = [], 0
    while offset < 2000:
        page = ds_request(f"/api/internal/property/{prop_uuid}/logs/",
                          params={"limit": 100, "offset": offset})
        items = page.get("results", page) if isinstance(page, dict) else page
        if not items:
            break
        out.extend(items)
        if ts(items[-1]["timestamp"]) < since:
            break
        offset += len(items)
    return sorted(out, key=lambda e: e["timestamp"])


def find_property(owner_uuid: str, address: str = "") -> str:
    """The property the call was about, by the calls.json address (exact-match lookup, one record)."""
    import sys
    from cc_common import ROOT
    sys.path.insert(0, str(ROOT / "src"))
    import datasift_api  # noqa: E402
    parts = [x.strip() for x in (address or "").split(",")]
    if not parts or not parts[0]:
        return ""
    hit = datasift_api.find_property_by_address(parts[0], parts[1] if len(parts) > 1 else "",
                                                parts[2] if len(parts) > 2 else "")
    if hit and (hit.get("owner") or {}).get("uuid") in (owner_uuid, None, ""):
        return hit.get("uuid", "")
    return (hit or {}).get("uuid", "") if not owner_uuid else ""


def run(call_id: str, outcome: str, reached: str, lead_manager: str) -> tuple[list, list, str]:
    calls = load_json(CALLS_JSON, [])
    call = next((c for c in calls if c.get("call_id") == call_id), None)
    if not call:
        raise SystemExit(f"{call_id} is not in calls.json. Add the call first.")
    prop = call.get("property_uuid") or ""
    owner = owner_uuid_from_link(call.get("record_url") or "")
    if not prop and owner:
        prop = find_property(owner, call.get("address") or "")
    if not prop:
        raise SystemExit("The call has no property id, so the record cannot be found.")
    if not owner:
        owner = (ds_request(f"/api/internal/property/{prop}/").get("owner") or {}).get("uuid", "")
    if not owner:
        raise SystemExit("Could not find the owner on that property.")

    created = utc_to_local(call.get("created_utc")) if call.get("created_utc") else None
    events = property_events(prop, datetime.now(timezone.utc) - timedelta(days=60))

    # The call itself: matched by its call id, else the answered call closest to the listed time.
    answered = [e for e in events if e["event_type"] == "owner.call.answered"]
    hit = [e for e in answered if call_id in str((e.get("payload") or {}).get("call", {}).get("external_id", ""))]
    if not hit and created:
        target = created.astimezone(timezone.utc)
        answered.sort(key=lambda e: abs((ts(e["timestamp"]) - target).total_seconds()))
        hit = answered[:1]
    if not hit:
        raise SystemExit("Could not find this call in the record's history.")
    call_ev = hit[0]
    cinfo = (call_ev.get("payload") or {}).get("call", {})
    dialed = digits(cinfo.get("destination_number"))
    start = ts(cinfo.get("created") or call_ev["timestamp"])
    end = ts(call_ev["timestamp"])
    # The caller's notes can start while the call rings (Derek: "vm" typed at 5:52, call at 5:53).
    open_at = start - timedelta(minutes=5)
    close_at = end + WINDOW
    nxt = [e for e in events if e["event_type"] == "owner.call.made" and ts(e["timestamp"]) > end]
    if nxt:
        close_at = min(close_at, ts(nxt[0]["timestamp"]))
    win = [e for e in events if open_at <= ts(e["timestamp"]) <= close_at
           and e.get("author") not in (None, "system")]

    ok, flags = [], []
    rows: dict[str, tuple[str, str, int | None]] = {}    # check -> (what was done, result, score)
    when = lambda e: fmt_local(utc_to_local(e["timestamp"])).split(" ", 1)[1]  # noqa: E731

    # 1. Status
    status_ev = [e for e in win if e["event_type"] == "property.status.updated"]
    want = EXPECTED_STATUS[outcome]
    status_at = None
    if outcome == "none":
        rows["status"] = ("No status outcome on this call", "N/A", None)
    elif not status_ev:
        flags.append(f"Status: not changed after the call. It should be {STATUS_LABEL[outcome]}.")
        rows["status"] = ("Not changed after the call", f"Mistake (should be {STATUS_LABEL[outcome]})", 0)
    else:
        last = status_ev[-1]
        old, new = (last["payload"]["property"]["status"] + [None, None])[:2]
        status_at = ts(last["timestamp"])
        did = f"{norm(old).title() or 'None'} -> {norm(new).title()} at {when(last)}"
        if any(norm(new).startswith(w) for w in want):
            ok.append(f"Status: {did}. Right for this call.")
            rows["status"] = (did, "Right", 5)
        else:
            flags.append(f"Status: set to {norm(new).title()} at {when(last)}. This call should be {STATUS_LABEL[outcome]}.")
            rows["status"] = (did, f"Mistake (should be {STATUS_LABEL[outcome]})", 0)

    # 2. Phone status on the number that was called
    owner_rec = ds_request(f"/api/internal/owner/{owner}/")
    phones = {digits(p.get("number")): p for p in owner_rec.get("phones") or []}
    ph_ev = [e for e in win if e["event_type"] == "owner.phone.status.updated"
             and digits(e["payload"]["owner"].get("phone")) == dialed]
    phone_status = (ph_ev[-1]["payload"]["owner"]["status"][1] if ph_ev
                    else (phones.get(dialed) or {}).get("status"))
    marked_in_window = bool(ph_ev)
    prim_ev = [e for e in win if e["event_type"] == "owner.updated"
               and "primary_phone" in (e["payload"].get("owner") or {})]
    primary = digits(prim_ev[-1]["payload"]["owner"]["primary_phone"][1]) if prim_ev \
        else digits(owner_rec.get("primary_phone"))
    is_primary = primary == dialed
    shown = f"({dialed[:3]}) {dialed[3:6]}-{dialed[6:]}" if dialed else "the called number"
    ps = (phone_status or "none").upper()
    if outcome == "remove":
        good = "DNC" in ps
        need = "Correct DNC, Wrong DNC or Unknown DNC"
    elif reached == "decision_maker":
        good = ps == "CORRECT" and is_primary
        need = "Correct AND Primary"
    elif reached == "relative":
        good = ps == "CORRECT" and not is_primary
        need = "Correct, NOT Primary"
    else:
        good = ps == "WRONG"
        need = "Wrong"
    got = ps.replace("_", " ").title() + (" + Primary" if is_primary else ", not Primary")
    if good:
        ok.append(f"Phone {shown}: {got}. Right ({need}).")
        rows["phone"] = (f"{shown}: {got}", "Right", 5)
    else:
        note = "" if marked_in_window else " (not changed after this call)"
        flags.append(f"Phone {shown}: {got}{note}. It should be {need}.")
        rows["phone"] = (f"{shown}: {got}{note}", f"Mistake (should be {need})", 0)

    # 3. Lead manager assigned before the status change
    if outcome in NEEDS_LEAD_MANAGER:
        lm = norm(lead_manager)
        assigns = [e for e in events if e["event_type"] == "property.assigned"]

        def holder_at(t: datetime | None) -> str:
            before = [e for e in assigns if t is None or ts(e["timestamp"]) <= t]
            if not before:
                return ""
            pair = (before[-1]["payload"].get("property") or {}).get("user") or []
            return full_name(pair[-1] if pair else None)

        if status_at is None:
            if outcome == "none":
                rows["assignee"] = ("No status change to check against", "N/A", None)
            else:
                rows["assignee"] = ("No status change, so nothing was set in order", "Mistake", 0)
        else:
            # The assignee in place one second before the status change.
            who = holder_at(status_at - timedelta(seconds=1))
            same_time = [e for e in assigns if abs((ts(e["timestamp"]) - status_at).total_seconds()) < 1]
            if norm(who) == lm and not same_time:
                a_ev = [e for e in assigns if ts(e["timestamp"]) < status_at][-1]
                ok.append(f"Assignee: {who} at {when(a_ev)}, before the status change. Right.")
                gap = int((status_at - ts(a_ev["timestamp"])).total_seconds())
                rows["assignee"] = (f"{who} at {when(a_ev)}, {gap} seconds before the status change", "Right", 5)
            else:
                flags.append(f"Assignee: {who or 'nobody'} when the status changed. "
                             f"{lead_manager} must be assigned BEFORE the status.")
                rows["assignee"] = (f"{who or 'Nobody'} when the status changed",
                                    f"Mistake ({lead_manager} must be assigned first)", 0)

    rows.setdefault("assignee", ("No status change to check against", "N/A", None))

    # 4. Board note
    # An edited post shows up once per version (Derek: "vm" -> "got derek on the phone" -> full
    # note). Each edit names the version it replaced by its time, so follow that chain and keep
    # only each post's last version.
    posts: list[list[str]] = []          # [version time to the second, text]
    for e in win:
        p = e.get("payload") or {}
        if e["event_type"] == "property.message.added":
            posts.append([e["timestamp"][:19], p.get("message") or ""])
        elif e["event_type"] == "property.message.updated":
            mo = p.get("message_obj") or {}
            old_t, new_t = (list(mo.get("updated") or []) + ["", ""])[:2]
            text = (mo.get("message") or [""])[-1]
            prev = next((x for x in posts if x[0] == old_t.replace("T", " ")[:19]), None)
            if prev:
                prev[0], prev[1] = new_t.replace("T", " ")[:19], text
            else:
                posts.append([new_t.replace("T", " ")[:19], text])
    notes = [t for _, t in posts if t.strip()]
    final = max(notes, key=len) if notes else ""
    words = len(final.split())
    # A relative call must be logged too (Relatives doc step 5): who, relationship, alive or not,
    # any number, the check-back time.
    if (outcome in ("new_lead", "cold_lead") or reached == "relative") and words < 15:
        flags.append("Board note: " + ("none written after the call." if not final
                                       else f"only {words} words. The note needs what was learned on the call."))
        rows["note"] = ("None written" if not final else f"Only {words} words", "Big gap", 0)
    elif final:
        ok.append(f"Board note: written ({words} words). Compare with the call; flag only a big gap.")
        rows["note"] = (f"{len(notes)} note(s) after the call", "No big gaps (grader confirms against the call)", 5)
    else:
        rows["note"] = ("None written; none needed for this outcome", "N/A", None)
    return ok, flags, notes, rows


ROW_NAMES = [("status", "1. Lead status"), ("phone", "2. Phone"),
             ("assignee", "3. Assignee"), ("note", "4. Board note")]
# Which rubric item each check is, per rubric. The relative rubric checks only phone and note.
CRITERIA = {
    "cold_call": {"status": ("6.1", "Lead status matches the call"),
                  "phone": ("6.2", "Phone status on the number called"),
                  "assignee": ("6.3", "Lead manager assigned before the status"),
                  "note": ("6.4", "Board note covers the call")},
    "relative_call": {"phone": ("5.1", "Phone status Correct, not Primary"),
                      "note": ("5.2", "Board note covers the call")},
}


def report_block(rows: dict, rubric: str = "cold_call") -> str:
    """The CRM DISPO table and the rubric's CRM criterion rows, ready for the call report."""
    clean = lambda x: x.replace('"', "").replace("|", "/")  # noqa: E731  (no quote marks: not the call)
    out = ["CRM DISPO (from dispo_check.py; what the caller set in DataSift after the call, no quote marks)",
           "| Check | What the caller did | Result |", "|---|---|---|"]
    crit = CRITERIA[rubric]
    for k, label in ROW_NAMES:
        did, res, _ = rows[k]
        if k not in crit:
            did, res = "Not checked on a relative call", "N/A"
        out.append(f"| {label} | {clean(did)} | {clean(res)} |")
    out += ["", "Criterion rows:"]
    for k, (cid, name) in crit.items():
        did, res, sc = rows[k]
        out.append(f"| {cid} {name} | {'N/A' if sc is None else sc} | "
                   f"{'N/A' if sc is None else 'CRM'}: {clean(did)}. {clean(res)}. |")
    scored = [rows[k][2] for k in crit if rows[k][2] is not None]
    cat = next(iter(crit.values()))[0].split(".")[0]
    out += ["", "JSON: " + ", ".join(f'"{cid}": {"null" if rows[k][2] is None else rows[k][2]}'
                                    for k, (cid, _) in crit.items())
            + (f"   category {cat} = {sum(scored) / len(scored):.2f}" if scored else f"   category {cat} = N/A")]
    return "\n".join(out)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--call", required=True, help="call id (CA...) already in calls.json")
    ap.add_argument("--outcome", required=True, choices=sorted(EXPECTED_STATUS))
    ap.add_argument("--reached", required=True, choices=["decision_maker", "relative", "wrong_number"])
    # outcome "none": a call with no status outcome (a relative who only gave a number or a time)
    ap.add_argument("--lead-manager", default=roster().get("lead_manager") or LEAD_MANAGER_DEFAULT)
    ap.add_argument("--rubric", choices=sorted(CRITERIA),
                    help="default: relative_call when --reached relative and outcome none, else cold_call")
    a = ap.parse_args()
    rubric = a.rubric or ("relative_call" if a.reached == "relative" and a.outcome == "none" else "cold_call")
    ok, flags, notes, rows = run(a.call, a.outcome, a.reached, a.lead_manager)
    lines = [f"CRM check after call {a.call} (outcome: {STATUS_LABEL[a.outcome]}, reached: {a.reached})",
             "", "POSSIBLE MISTAKES:" if flags else "No possible mistakes found."]
    lines += [f"  - {f}" for f in flags]
    lines += ["", "LOOKS RIGHT:"] + [f"  - {o}" for o in ok]
    lines += ["", report_block(rows, rubric)]
    for i, n in enumerate(notes, 1):
        lines += ["", f"BOARD NOTE {i} of {len(notes)} written after the call:", n]
    text = "\n".join(lines)
    log(text)
    out = OUT / "dispo_checks" / f"{a.call}.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text + "\n", encoding="utf-8")
    log(f"\nSaved: {out}")


if __name__ == "__main__":
    main()

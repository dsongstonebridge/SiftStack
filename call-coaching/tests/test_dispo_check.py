"""Offline tests for dispo_check.py (no DataSift calls). Run: python tests/test_dispo_check.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import dispo_check as dc  # noqa: E402

CALL = "CAtest"
LM = {"first_name": "Lead", "last_name": "Manager"}
CALLER = {"first_name": "Cold", "last_name": "Caller"}
NUM = "9185550100"


def ev(t, kind, payload, author="caller@x"):
    return {"event_type": kind, "timestamp": t, "author": author, "resource": "p1", "payload": payload}


def base_events(assign_t, status_t, new_status="new_lead", phone="CORRECT", primary=True):
    e = [
        ev("2026-12-17 23:53:06", "owner.call.made", {"call": {"destination_number": NUM}}, "system"),
        ev("2026-12-17 23:58:26", "owner.call.answered",
           {"call": {"created": "2026-12-17T23:53:06+0000", "destination_number": NUM, "external_id": CALL}},
           "system"),
        ev("2026-12-17 23:59:00", "owner.phone.status.updated", {"owner": {"phone": NUM, "status": ["UNKNOWN", phone]}}),
        ev(assign_t, "property.assigned", {"property": {"user": [CALLER, LM]}}),
        ev(status_t, "property.status.updated", {"property": {"status": ["deep prospecting", new_status]}}),
        ev("2026-12-18 00:02:00", "property.message.added",
           {"message": "Owner in foreclosure, wants out in two months, mold, asking 200k, call back 7:30 pm tomorrow."}),
    ]
    if primary:
        e.append(ev("2026-12-17 23:59:00", "owner.updated", {"owner": {"primary_phone": [None, NUM]}}))
    return sorted(e, key=lambda x: x["timestamp"])


def run_with(events, outcome="new_lead", reached="decision_maker", phones_status="CORRECT"):
    dc.load_json = lambda path, default: [{"call_id": CALL, "property_uuid": "p1", "record_url":
                                           "https://app.reisift.io/records/owners/11111111-1111-1111-1111-111111111111/x",
                                           "created_utc": "2026-12-17T23:58:26+0000"}]
    dc.property_events = lambda prop, since: events
    dc.ds_request = lambda path, **k: {"phones": [{"number": NUM, "status": phones_status}], "primary_phone": None}
    return dc.run(CALL, outcome, reached, "Lead Manager")


passed = failed = 0


def check(name, cond):
    global passed, failed
    print(("PASS " if cond else "FAIL ") + name)
    passed += bool(cond)
    failed += not cond


ok, flags, _, _ = run_with(base_events("2026-12-18 00:01:40", "2026-12-18 00:01:47"))
check("right dispo -> no flags", flags == [])

ok, flags, _, _ = run_with(base_events("2026-12-18 00:01:50", "2026-12-18 00:01:47"))
check("lead manager assigned AFTER status -> flagged", any(f.startswith("Assignee") for f in flags))

ok, flags, _, _ = run_with(base_events("2026-12-18 00:01:47", "2026-12-18 00:01:47"))
check("assigned in the same second as status -> flagged", any(f.startswith("Assignee") for f in flags))

ok, flags, _, _ = run_with(base_events("2026-12-18 00:01:40", "2026-12-18 00:01:47", primary=False))
check("decision maker but not Primary -> flagged", any(f.startswith("Phone") for f in flags))

ok, flags, _, _ = run_with(base_events("2026-12-18 00:01:40", "2026-12-18 00:01:47", primary=False),
                        reached="relative")
check("relative, Correct not Primary -> phone right", not any(f.startswith("Phone") for f in flags))

ok, flags, _, _ = run_with(base_events("2026-12-18 00:01:40", "2026-12-18 00:01:47",
                                    new_status="Mail Only- DNC", phone="CORRECT_DNC", primary=False),
                        outcome="remove")
check("remove -> Mail Only- DNC + Correct DNC is right", flags == [])

ok, flags, _, _ = run_with(base_events("2026-12-18 00:01:40", "2026-12-18 00:01:47", new_status="Failed DP",
                                    phone="WRONG_DNC", primary=False), outcome="remove", reached="wrong_number")
check("remove -> Failed DP + Wrong DNC is right", flags == [])

ok, flags, _, _ = run_with(base_events("2026-12-18 00:01:40", "2026-12-18 00:01:47", new_status="not_interested",
                                    primary=False), outcome="not_interested", reached="relative")
check("not interested status right", not any(f.startswith("Status") for f in flags))

events = [e for e in base_events("2026-12-18 00:01:40", "2026-12-18 00:01:47")
          if e["event_type"] != "property.message.added"]
ok, flags, _, _ = run_with(events)
check("New Lead with no board note -> flagged", any(f.startswith("Board note") for f in flags))

events = base_events("2026-12-18 00:01:40", "2026-12-18 00:01:47")
events.append(ev("2026-12-18 00:03:00", "property.message.updated",
                 {"message_obj": {"updated": ["2026-12-18T00:02:00+0000", "2026-12-18T00:03:00+0000"],
                                  "message": ["old", "vm"]}}))
ok, flags, notes, _ = run_with(sorted(events, key=lambda x: x["timestamp"]))
check("an edited post counts once, as its last version", notes == ["vm"])

events = [e for e in base_events("2026-12-18 00:01:40", "2026-12-18 00:01:47")
          if e["event_type"] != "property.status.updated"]
ok, flags, _, _ = run_with(events)
check("no status change after the call -> flagged", any(f.startswith("Status: not changed") for f in flags))

# Relative call (2026-12-23): no status change expected; phone Correct not Primary; note required.
rel = [e for e in base_events("2026-12-18 00:01:40", "2026-12-18 00:01:47", primary=False)
       if e["event_type"] not in ("property.status.updated", "property.assigned")]
ok, flags, _, rows = run_with(rel, outcome="none", reached="relative")
check("relative call, right dispo -> no flags", flags == [])
blk = dc.report_block(rows, "relative_call")
check("relative block uses 5.1 and 5.2", "| 5.1 Phone status Correct, not Primary | 5 |" in blk
      and "| 5.2 Board note covers the call | 5 |" in blk and "6.1" not in blk)
check("relative block: status and assignee N/A", blk.count("Not checked on a relative call") == 2)
rel_nonote = [e for e in rel if e["event_type"] != "property.message.added"]
ok, flags, _, rows = run_with(rel_nonote, outcome="none", reached="relative")
check("relative call with no board note -> flagged, 5.2 = 0",
      any(f.startswith("Board note") for f in flags) and rows["note"][2] == 0)
ok, flags, _, rows = run_with(base_events("2026-12-18 00:01:40", "2026-12-18 00:01:47"))
check("cold block still 6.1-6.4", "| 6.4 Board note covers the call | 5 |" in dc.report_block(rows))

print(f"\n{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)

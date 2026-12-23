"""CRM Dispo in call grading (Jeff 2026-12-23): zero network, fakes for DataSift and Claude.

The cold call rubric gained a sixth category, CRM Dispo (what the caller set in DataSift after the
call), and a relative call rubric was added. Micah grades from a transcript, so the facts are read
from the record's history (call_coaching/dispo_facts.py) and handed to the grader; with no facts,
CRM Dispo is N/A and never a guess.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone

from .selftest_wf_ops import FakeClaude

TRANSCRIPT = ("AGENT: Hey, Sam?\nSELLER: Yes.\nAGENT: Hey, Sam. My name is Diego. I know this might seem a little "
              "random, but I was calling about your property off of Sample.\nSELLER: It's in foreclosure right now.\n")

OWNER, PROP, CALL = "own-1", "prop-1", "call-1"
DIEGO = {"uuid": "u-d", "first_name": "Diego", "last_name": "H"}
FRANK = {"uuid": "u-f", "first_name": "Frank", "last_name": "P"}


def _reply(cats: dict, crit: dict, total: float) -> str:
    js = {"call_type": "full", "pipeline": "cold_call", "auto_fail": "PASS", "total": total, "band": "Strong",
          "categories": cats, "criteria": crit, "recording_url": ""}
    note = {"focus": "fix", "criterion": "5.2", "said": "", "instead": "", "why": "x"}
    return "CALL GRADE REPORT\nfine\n```json\n%s\n```\n```json\n%s\n```\n" % (json.dumps(js), json.dumps(note))


def _ev(ts, kind, payload, author="diego@x", source="internal-api"):
    return {"timestamp": ts, "event_type": kind, "payload": payload, "author": author, "source": source}


class FakeCRM:
    def __init__(self, events, owner, rows):
        self._events, self._owner, self._rows, self.paths = events, owner, rows, []

    def owner_records(self, owner_uuid, cap=250):
        self.paths.append("records:" + owner_uuid)
        return self._rows

    def record_logs(self, uuid, event_types=None, limit=100, pages=10):
        self.paths.append("logs:" + uuid)
        return list(reversed(self._events))      # newest first, as DataSift answers

    def owner(self, owner_uuid):
        self.paths.append("owner:" + owner_uuid)
        return self._owner


def _sample_events():
    return [
        _ev("2026-12-17 23:52:20", "property.message.added", {"message": "vm"}),
        _ev("2026-12-17 23:53:06", "owner.call.made", {"call": {"uuid": CALL, "destination_number": "9185550100"}}, "system", "smrtphone"),
        _ev("2026-12-17 23:54:21", "owner.phone.status.updated", {"owner": {"phone": "9185550100", "status": ["NO_ANSWER", "CORRECT"]}}),
        _ev("2026-12-17 23:54:21", "owner.updated", {"owner": {"primary_phone": [None, "9185550100"]}}),
        _ev("2026-12-17 23:54:39", "property.message.updated",
            {"message_obj": {"updated": ["2026-12-17T23:52:20+0000", "2026-12-17T23:54:39+0000"], "message": ["vm", "got him"]}}),
        _ev("2026-12-17 23:58:26", "owner.call.answered",
            {"call": {"uuid": CALL, "created": "2026-12-17T23:53:06+0000", "destination_number": "9185550100"}}, "system", "smrtphone"),
        _ev("2026-12-18 00:01:31", "property.message.updated",
            {"message_obj": {"updated": ["2026-12-17T23:54:39+0000", "2026-12-18T00:01:31+0000"],
                             "message": ["got him", "Foreclosure, early next year, needs repairs, asking 150k, callback 7:30 pm."]}}),
        _ev("2026-12-18 00:01:40", "property.assigned", {"property": {"user": [FRANK, DIEGO]}}),
        _ev("2026-12-18 00:01:47", "property.status.updated", {"property": {"status": ["deep prospecting", "new_lead"]}}),
        _ev("2026-12-18 00:01:47", "task.created", {"task": {"title": "Call New Lead"}}, "diego@x", "sequence"),
    ]


def run(check, tmp) -> None:
    from call_coaching import dispo_facts, grade
    from .workflows import call_coaching

    print("  crm dispo in call grading")
    # 1. the team rubrics carry the new weights, read from their own headings
    cold, rel = grade.rubric("cold_call"), grade.rubric("relative_call")
    check(grade.weights(cold) == {"1": 20.0, "2": 25.0, "3": 15.0, "4": 10.0, "5": 20.0, "6": 10.0},
          "the cold call rubric's weights are 20/25/15/10/20 plus CRM Dispo 10 (Jeff 2026-12-23)")
    check(grade.weights(rel) == {"1": 20.0, "2": 40.0, "3": 20.0, "4": 10.0, "5": 10.0},
          "the relative call rubric's weights are 20/40/20/10/10, reaching the decision maker carrying 40")
    check(grade.crm_category(cold) == "6" and grade.crm_category(rel) == "5",
          "the CRM Dispo category is found by its name on both rubrics")
    check("relative_call" in grade.PIPELINES and grade.rubric_path("relative_call").name == "relative_call.md",
          "a relative call is graded on the team's relative call rubric")

    # 2. no facts: CRM Dispo is N/A, never the model's guess, and the total is recomputed without it
    cats = {"1": 4.75, "2": 4.4, "3": 4.0, "4": 4.6, "5": 4.4, "6": 5.0}
    crit = {"6.1": 5, "6.2": 5, "6.3": 5, "6.4": 5}
    fc = FakeClaude(_reply(cats, crit, 89.8))
    g = grade.grade(TRANSCRIPT, {"caller": "Diego", "kind": "best"}, "cold_call", client=fc)
    sc = g["scores"]
    msg = fc.calls[-1]["messages"][0]["content"]
    check(sc["categories"]["6"] is None and all(sc["criteria"][k] is None for k in crit)
          and any("no CRM facts" in p for p in g["problems"]),
          "with no CRM facts, CRM Dispo is set to N/A and the owner is told it was scored anyway")
    want = round((4.75 / 5 * 20 + 4.4 / 5 * 25 + 4.0 / 5 * 15 + 4.6 / 5 * 10 + 4.4 / 5 * 20) * 100 / 90, 1)
    check(sc["total"] == want, "the total is recomputed over the other 90 points (%s)" % want)
    check("CRM FACTS: none on this run" in msg, "the grader is told plainly that no CRM facts came with the call")

    # 3. with facts: they ride with the transcript, CRM Dispo counts, and a 3 is flagged
    fc = FakeClaude(_reply(cats, crit, 89.8))
    g = grade.grade(TRANSCRIPT, {"caller": "Diego", "kind": "best", "crm_facts": "CRM FACTS (x)\nLead status: A -> B"},
                    "cold_call", client=fc)
    check(g["scores"]["total"] == 89.8 and not g["problems"] and "Lead status: A -> B" in fc.calls[-1]["messages"][0]["content"],
          "with CRM facts, they go to the grader with the transcript and CRM Dispo counts: the sample call's 89.8")
    fc = FakeClaude(_reply(dict(cats, **{"6": 4.5}), dict(crit, **{"6.3": 3}), 88.8))
    g = grade.grade(TRANSCRIPT, {"kind": "best", "crm_facts": "CRM FACTS (x)"}, "cold_call", client=fc)
    check(any("5 or 0" in p for p in g["problems"]), "a CRM Dispo item that is not 5 or 0 is flagged for the owner")

    # 4. the facts, read from one record's history (a sample call, shapes as DataSift logs them)
    crm = FakeCRM(_sample_events(), {"phones": [{"number": "9185550100", "status": "CORRECT"}], "primary_phone": "9185550100"},
                  [{"uuid": PROP, "address": {"street": "100 E Sample St", "city": "Tulsa"}, "status": "new_lead"}])
    text = dispo_facts.facts(crm, OWNER, CALL, None, tz="America/Chicago",
                             now=datetime(2026, 12, 20, tzinfo=timezone.utc))
    check("Lead status: Deep Prospecting -> New Lead at 6:01 PM." in text, "the status change after the call is read")
    check("marked No Answer -> Correct at 5:54 PM" in text and "The called number is Primary now." in text,
          "the called number's mark and Primary are read")
    check("Assigned to Diego H when the status changed (since 6:01 PM, 7 seconds before it)." in text,
          "who held the record when the status changed, and how long before, is read")
    check("Foreclosure, early next year" in text and "got him" not in text and text.count("Board note") == 1,
          "an edited board note counts once, as its last version")
    check("Call New Lead" not in text, "a sequence's own rows (the task it made) are not the caller's work")
    check(all(p.split(":")[0] in ("records", "logs", "owner") for p in crm.paths),
          "the facts are read only: the owner, its records and their history, nothing written")
    early = dispo_facts.facts(crm, OWNER, CALL, None, tz="America/Chicago",
                              now=datetime(2026, 12, 18, 0, 30, tzinfo=timezone.utc))
    check("before the 2-hour window closed" in early, "a read inside the 2-hour window says so")
    check(dispo_facts.facts(crm, OWNER, "another-call", None) == "", "a call not in the history gives no facts")
    check("Board note by the caller: none" not in text and "NOT the caller" not in text,
          "the caller's own note is shown as the caller's")
    # a program's post (the automatic lead notes, or anything signed "<name> here,") never counts as the caller's note
    auto = [e for e in _sample_events() if not e["event_type"].startswith("property.message")] + [
        _ev("2026-12-18 00:02:10", "property.message.added", {"message": "Lead notes from the call on Thu Dec 17 (Diego called, 5 min)."}),
        _ev("2026-12-18 00:02:20", "property.message.added", {"message": "Russell here,\nNEW LEAD alert"})]
    crm2 = FakeCRM(auto, {"phones": [{"number": "9185550100", "status": "CORRECT"}], "primary_phone": "9185550100"},
                   [{"uuid": PROP, "address": {"street": "100 E Sample St", "city": "Tulsa"}, "status": "new_lead"}])
    t2 = dispo_facts.facts(crm2, OWNER, CALL, None, tz="America/Chicago", now=datetime(2026, 12, 20, tzinfo=timezone.utc))
    check(t2.count("NOT the caller") == 2 and "Board note by the caller: none written after the call." in t2,
          "the automatic lead notes and a signed program post are marked as not the caller's; no caller note is said plainly")

    # 5. the workflow hands the facts over only through its hook in tests, and never on lead management
    saved = call_coaching.FACTS
    try:
        call_coaching.FACTS = lambda pick, tz: "CRM FACTS (stub)"
        check(call_coaching.crm_facts({"call": "x"}, "America/Chicago") == "CRM FACTS (stub)",
              "the workflow's CRM facts come through one hook the selftest can stand in for")
    finally:
        call_coaching.FACTS = saved

"""Offline: one STOP stops every number of THAT person, never other family
members' numbers (Jeff, 2026-12-14). Throwaway DB and run folder, CRM stubbed.

    python tests/test_sms_stop_same_person.py
"""
import csv
import json
import os
import sys
import tempfile
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="sms_stop_person_"))
RUNS = TMP / "runs"
os.environ.update({
    "SMS_AGENT_DB": str(TMP / "t.db"),
    "SMS_AGENT_DATA_DIR": str(TMP),
    "SMS_AGENT_DRY_RUN": "0",
    "SMS_AGENT_SLACK_WEBHOOK": "",
    "SMS_AGENT_SLACK_FALLBACK": "0",
    "SMS_AGENT_DP_RUNS_DIR": str(RUNS),
    "ANTHROPIC_API_KEY": "",
    "SMRTPHONE_NUMBERS": '["+19180000001"]',
})
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from sms_agent import crm, engine, escalate, smrtphone, store  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (f"  [{detail}]" if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


store.init()
PLAIN, DP, DEAD, OTHER = "prop-plain", "prop-dp", "prop-dead", "prop-other"


def make_run(slug, uuid, rows):
    folder = RUNS / slug
    folder.mkdir(parents=True)
    (folder / "state.json").write_text(json.dumps({
        "street": "1 Test St", "city": "Tulsa", "property_uuid": uuid,
        "started": "2026-12-01", "export": "smartskip_export.csv"}), encoding="utf-8")
    (folder / "obituary_check.json").write_text(json.dumps({"summary": "NO OBITUARY FOUND"}), encoding="utf-8")
    with (folder / "smartskip_export.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["First Name", "Last Name", "Relationship", "Deceased",
                    "Phone 1 number", "Phone 2 number", "Phone 3 number"])
        for r in rows:
            w.writerow(r)


# DP record: owner Ruth (subject, alive) holds 0101 + 0102; old number 0100 is
# on the record but not in the run (owner's). Karen (daughter) holds 0201,
# 0202 and 0204, which is also her brother Mark's. Mark also holds 0206.
make_run("dp", DP, [
    ["Ruth", "Hale", "Subject", "false", "918-555-0101", "918-555-0102", ""],
    ["Karen", "Hale", "Daughter", "false", "918-555-0201", "918-555-0202", "918-555-0204"],
    ["Mark", "Hale", "Son", "false", "918-555-0204", "918-555-0206", ""],
])
# A number held only by a dead person.
make_run("dead", DEAD, [
    ["Ann", "Doe", "Subject", "true", "918-555-0301", "918-555-0302", ""],
])

PHONES = {
    PLAIN: ["9185550001", "9185550002", "9185550003"],
    DP: ["9185550100", "9185550101", "9185550102", "9185550201", "9185550202", "9185550204", "9185550206"],
    DEAD: ["9185550301", "9185550302"],
}
NOTES, ALERTS = [], []


def get_record(uuid, fresh=False):
    if uuid not in PHONES:
        return None
    return {"owner": {"uuid": "own-" + uuid, "phones": [{"number": n, "status": "UNKNOWN"} for n in PHONES[uuid]]}}


crm.client = lambda: object()
crm.get_record = get_record
crm.find_records_by_phone = lambda phone: []
crm.add_tags = lambda uuid, tags: {"ok": True}
crm.dnc_status = lambda uuid, phone, wrong_number=False: "DNC"
crm.set_phone_status = lambda uuid, phone, status: {"written": status, "verified": True}
crm.post_note = lambda uuid, msg, pinned=False: NOTES.append((uuid, msg)) or {"ok": True}
smrtphone.add_to_dnt = lambda phone: (True, "")
escalate.alert = lambda *a, **k: ALERTS.append(a) or True


def supp(n):
    return store.is_suppressed(n) or ""


def pending(n):
    return store._conn().execute(
        "SELECT COUNT(*) FROM outbox WHERE phone=? AND status IN ('queued','held')", (n,)).fetchone()[0]


# ---- 1. plain record: owner says STOP on one line -> every line stopped
NOTES.clear()
store.queue_message("9185550003", "touch 2 test", "+19180000001")
engine._do_opt_out("9185550001", PLAIN, None, "STOP")
check("1 replying number is an opt-out", supp("9185550001") == "opt_out", supp("9185550001"))
check("1 owner's 2nd number stopped", supp("9185550002").startswith(engine.SAME_PERSON_STOP), supp("9185550002"))
check("1 owner's 3rd number stopped", supp("9185550003").startswith(engine.SAME_PERSON_STOP), supp("9185550003"))
check("1 touch queued to the 3rd number cancelled", pending("9185550003") == 0)
check("1 one board note on that record", len(NOTES) == 2 and NOTES[-1][0] == PLAIN, str(NOTES))

# ---- 2. DP relative says STOP: only her own unshared numbers
NOTES.clear()
engine._do_opt_out("9185550201", DP, None, "stop texting me")
check("2 Karen's other number stopped", supp("9185550202").startswith(engine.SAME_PERSON_STOP), supp("9185550202"))
check("2 number shared with Mark left textable", supp("9185550204") == "", supp("9185550204"))
check("2 Mark's own number left textable", supp("9185550206") == "")
check("2 owner's numbers left textable",
      all(supp(n) == "" for n in ("9185550100", "9185550101", "9185550102")))
check("2 note names Karen and the shared number",
      any("Karen Hale" in m and "Mark Hale" in m for _, m in NOTES), str(NOTES))

# ---- 3. DP owner says STOP: owner's numbers (incl. the old one), never relatives'
NOTES.clear()
engine._do_opt_out("9185550101", DP, None, "STOP")
check("3 owner's run number stopped", supp("9185550102").startswith(engine.SAME_PERSON_STOP), supp("9185550102"))
check("3 owner's old number stopped", supp("9185550100").startswith(engine.SAME_PERSON_STOP), supp("9185550100"))
check("3 Mark still textable", supp("9185550206") == "")
check("3 shared Karen/Mark number still textable", supp("9185550204") == "")

# ---- 4. number held only by a dead person: nothing else stopped
NOTES.clear()
engine._do_opt_out("9185550301", DEAD, None, "STOP")
check("4 dead holder's other number left alone", supp("9185550302") == "")

# ---- 5. record cannot be read: nothing stopped, and an alert goes out
ALERTS.clear()
acts = engine._do_opt_out("9185550401", OTHER, None, "STOP")
check("5 alert raised", any("NOT stopped" in a[0] for a in ALERTS), str(ALERTS))
check("5 replying number still an opt-out", supp("9185550401") == "opt_out")

# ---- 6. wrong-number reply stays on its own line
check("6 wrong number does not call the same-person stop",
      "_stop_same_person" not in engine._do_wrong_number.__code__.co_names)

# ---- 7. a stranger's "not Amy, stop texting" stops only that line
PHONES["prop-amy"] = ["9185550501", "9185550502"]
engine._do_opt_out("9185550501", "prop-amy", None, "THIS IS NOT AMY. Wrong number, stop texting me")
check("7 wrong-number stop leaves the owner's other number textable", supp("9185550502") == "", supp("9185550502"))
check("7 the line that said it is stopped", supp("9185550501") == "opt_out")

print()
print(f"{len(FAILS)} failure(s)" if FAILS else "all passed")
sys.exit(1 if FAILS else 0)

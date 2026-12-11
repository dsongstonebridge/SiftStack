"""Offline: a deep-prospect relative's clear reply to a text that used their
name marks their OTHER numbers WRONG, except numbers shared with another
family member (Jeff, 2026-12-11). Throwaway DB and run folder, CRM stubbed.

    python tests/test_sms_dp_narrow.py
"""
import csv
import json
import os
import sys
import tempfile
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="sms_dp_narrow_"))
RUNS = TMP / "runs"
os.environ.update({
    "SMS_AGENT_DB": str(TMP / "t.db"),
    "SMS_AGENT_DATA_DIR": str(TMP),
    "SMS_AGENT_DRY_RUN": "0",
    "SMS_AGENT_STOP_ON_ANY_REPLY": "1",
    "SMS_AGENT_SLACK_WEBHOOK": "",
    "SMS_AGENT_SLACK_FALLBACK": "0",
    "SMS_AGENT_DP_RUNS_DIR": str(RUNS),
    "ANTHROPIC_API_KEY": "",
    "SMRTPHONE_NUMBERS": '["+19180000001"]',
})
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from sms_agent import classify, config, crm, dp_numbers, engine, store  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (f"  [{detail}]" if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


store.init()
REC, REC_DEAD = "prop-narrow-1", "prop-narrow-2"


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
                    "Phone 1 number", "Phone 2 number", "Phone 3 number", "Phone 4 number", "Phone 5 number"])
        for r in rows:
            w.writerow(r)


# Karen has 5 numbers: 0201 answers; 0202 + 0203 are hers alone; 0204 is also
# her brother Mark's; 0205 is already Correct. Mark also has 0206.
make_run("1-test-st", REC, [
    ["Karen", "Hale", "Daughter", "false", "918-555-0201", "918-555-0202", "918-555-0203",
     "918-555-0204", "918-555-0205"],
    ["Mark", "Hale", "Son", "false", "918-555-0204", "918-555-0206", "", "", ""],
])
# A dead holder: nothing is ever marked from her number.
make_run("2-test-st", REC_DEAD, [
    ["Ruth", "Hale", "Subject", "true", "918-555-0301", "918-555-0302", "", "", ""],
])


def ph(n, status="UNKNOWN"):
    return {"number": n, "type": "MOBILE", "status": status, "tags": []}


STATE = {}
WRITES, NOTES = [], []


def reset(primary=""):
    STATE.clear()
    for n in ("9185550201", "9185550202", "9185550203", "9185550204", "9185550206"):
        STATE[n] = ph(n)
    STATE["9185550205"] = ph("9185550205", "CORRECT")
    STATE["primary"] = primary
    WRITES.clear()
    NOTES.clear()


def get_record(uuid, fresh=False):
    if uuid not in (REC, REC_DEAD):
        return None
    return {"owner": {"uuid": "own-1", "primary_phone": STATE.get("primary", ""),
                      "phones": [v for k, v in STATE.items() if k != "primary"]}}


def find_phone_object(uuid, phone, fresh=False):
    return "own-1", STATE.get(store.clean_phone(phone))


def set_phone_status(uuid, phone, status):
    WRITES.append((store.clean_phone(phone), status))
    if config.DRY_RUN:
        return {"dry_run": True}
    STATE[store.clean_phone(phone)]["status"] = status
    return {"written": status, "verified": True}


crm.client = lambda: object()
crm.get_record = get_record
crm.find_phone_object = find_phone_object
crm.set_phone_status = set_phone_status
crm.post_note = lambda uuid, msg, pinned=False: NOTES.append(msg) or {"ok": True}


def sent(phone, body):
    store.add_message(phone, "out", body, sms_id=f"out-{phone}-{len(body)}")


# ---- 1. clear yes on a named text
reset()
sent("9185550201", "Hi Karen, I'm Diego. Do you know who looks after 1 Test St these days?")
acts = engine._narrow_dp_person("9185550201", REC)
check("1 her two unshared numbers set WRONG",
      sorted(WRITES) == [("9185550202", "WRONG"), ("9185550203", "WRONG")], str(WRITES))
check("1 both suppressed", bool(store.is_suppressed("9185550202")) and bool(store.is_suppressed("9185550203")))
check("1 replying number untouched here", "9185550201" not in [w[0] for w in WRITES])
check("1 one board note", len(NOTES) == 1, str(NOTES))

# ---- 2. shared number kept, named in the note
check("2 shared number not written", "9185550204" not in [w[0] for w in WRITES])
check("2 note names Mark Hale", NOTES and "also listed for Mark Hale" in NOTES[0], NOTES[0] if NOTES else "")
check("2 Mark's own number untouched", "9185550206" not in [w[0] for w in WRITES])

# ---- 6. already Correct / primary untouched
check("6 Correct number untouched", "9185550205" not in [w[0] for w in WRITES])
check("6 note says already CORRECT", NOTES and "already CORRECT" in NOTES[0])
reset(primary="9185550202")
store.add_message("9185550201", "out", "Hi Karen! Diego again, is 1 Test St yours?", sms_id="out-2")
engine._narrow_dp_person("9185550201", REC)
check("6 primary phone untouched", ("9185550202", "WRONG") not in WRITES, str(WRITES))

# ---- 4. no-name text: nothing
reset()
store.add_message("9185550206", "out", "Hi there! This is Diego. Do I have the right contact for 1 Test St?",
                  sms_id="out-3")
acts = engine._narrow_dp_person("9185550206", REC)
check("4 no-name text marks nothing", WRITES == [] and NOTES == [], str(WRITES))

# ---- 5. dead holder / non-DP record: nothing
reset()
store.add_message("9185550301", "out", "Hi Ruth, is 1 Test St yours?", sms_id="out-4")
check("5 dead holder marks nothing", engine._narrow_dp_person("9185550301", REC_DEAD) == [] and WRITES == [])
check("5 non-DP record marks nothing", engine._narrow_dp_person("9185550201", "prop-not-dp") == [] and WRITES == [])

# ---- 3. only clear replies reach it: "who is this?" is not in MARK_CORRECT_INTENTS
who = classify.classify("who is this?")
check("3 'who is this?' does not mark", engine._alert_intent(who, "who is this?") not in engine.MARK_CORRECT_INTENTS,
      who.intent)
yes = classify.classify("yes")
check("3 'yes' does mark", engine._alert_intent(yes, "yes") in engine.MARK_CORRECT_INTENTS, yes.intent)

# ---- 7. dry run: no real status change
reset()
config.DRY_RUN = True
engine._narrow_dp_person("9185550201", REC)
check("7 dry run leaves CRM statuses as they were",
      STATE["9185550202"]["status"] == "UNKNOWN" and STATE["9185550203"]["status"] == "UNKNOWN")
config.DRY_RUN = False

print()
print(f"{len(FAILS)} failure(s)" if FAILS else "all passed")
sys.exit(1 if FAILS else 0)

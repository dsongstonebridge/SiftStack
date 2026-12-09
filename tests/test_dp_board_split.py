"""Offline checks for the Dial First/Second trial. No network.

Run: python tests/test_dp_board_split.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import dp_board_split as s

OLD = """Owner status: DECEASED (high)
SMARTSKIP FAMILY - WHO IS WHO (2026-11-02)
Traced: Bruce Bear. Call first: ELISE BEAR.
Name | relationship | number | dial tier. Numbers marked 'board only - not on phone list' were not added.

CALL FIRST | ELISE BEAR | Daughter | 918-331-7781 | Dial First
CALL FIRST | ELISE BEAR | Daughter | 918-336-4181 | Dial Fourth
FAMILY | Bruce Bear | Decedent (traced subject) | 918-743-0822 | board only - not on phone list
FAMILY | Bruce Bear | Decedent (traced subject) | 918-764-9859 | board only - not on phone list
FAMILY | WILLIAM BEAR | Parent | none |  | age 92, TULSA OK
FAMILY | JAMIE BEAR | Relative | 918-231-7912 | board only - not on phone list | age 36, PERKINS OK
"""


def row(number, *tags, status="UNKNOWN"):
    return {"number": number, "tags": list(tags), "status": status, "type": "MOBILE"}


FAILS = []


def check(name, ok):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        FAILS.append(name)


rows = [row("9183317781", "SmartSkip", "Dial First", "Daughter"),
        row("9183364181", "SmartSkip", "Dial Fourth", "Daughter"),
        row("9182423770", "DataSift", "Dial Fourth", "Daughter")]
plan = s.plan_numbers(rows)
check("First/Second stay", [r["number"] for r in plan["keep"]] == ["9183317781"])
check("any source below Second goes", {r["number"] for r in plan["remove"]} == {"9183364181", "9182423770"})

odd = s.plan_numbers([row("9180000001", "DataSift"),
                      row("9180000002", "Dial Third", status="CORRECT"),
                      row("9180000003", "Drop", status="NO_ANSWER")])
check("no tier or a caller's status is held, never removed",
      not odd["remove"] and len(odd["held"]) == 3)

old = s.parse_old_post(OLD)
check("status line kept", old["status_lines"] == ["Owner status: DECEASED (high)"])
names = [p["name"] for p in old["people"]]
check("each person once", names == ["ELISE BEAR", "Bruce Bear", "WILLIAM BEAR", "JAMIE BEAR"])

check("a label for a name not on the post is caught", s.apply_labels(old, {"NOBODY": "x"}) == ["NOBODY"])
s.apply_labels(old, {"WILLIAM BEAR": "Died before him (obituary)"})
post = s.build_post(old, rows, plan, owner_of_record="BEAR, BRUCE", named=["Barbara, Mother (obituary)"],
                    statuses=["Bruce Bear: DEAD, died 05/31/2026 (filing, obituary)"],
                    today="2026-11-02")
lines = post.splitlines()
check("post opens with the owner of record", lines[0] == "OWNER OF RECORD: BEAR, BRUCE")
check("then alive or dead", lines[1] == "STATUS: Bruce Bear: DEAD, died 05/31/2026 (filing, obituary)")
check("title holder read off the owner board", s.title_holder(
    [{"message": "x"}, {"message": "DECEDENT" + chr(10) + "  Title Holder of Record: BEAR, BRUCE"}]) == "BEAR, BRUCE")
gone = s.build_post(old, rows[:1], s.plan_numbers(rows[:1]), owner_of_record="B", statuses=["x"])
ST = s.STAR
check("tier survives from the old post after removal",
      f"{ST} 918-331-7781 {ST} (Dial First); 918-336-4181 (Dial Fourth)" in gone)
check("one line per person, semicolons, best first",
      f"ELISE BEAR, Daughter: {ST} 918-331-7781 {ST} (Dial First); 918-336-4181 (Dial Fourth)" in lines)
check("unscored numbers carry no tier",
      "Bruce Bear, Decedent (traced subject): 918-743-0822; 918-764-9859" in lines)
check("corrected label replaces SmartSkip's", "William Bear, Died before him (obituary), age 92, TULSA OK: no numbers" in lines)

# Jeff, 2026-12-09: a number on the record AND Dial First/Second is starred every
# time it appears, and its person's name is in capitals every time. Everyone else
# SmartSkip sent in capitals is written in normal case, so capitals mean one thing.
check("legend line explains the stars", f"{ST} number {ST} and a name in capitals = on the record." in lines)
check("on-record person in capitals in the Traced line too", "Traced: Bruce Bear. Call first: ELISE BEAR." in lines)
check("board-only relative from SmartSkip's capitals is normal case",
      any(l.startswith("Jamie Bear, Relative") for l in lines) and "JAMIE BEAR" not in post)
check("a Dial Fourth number is never starred", f"{ST} 918-336-4181" not in post)
check("a removed number is never starred", not any(ST in l for l in lines if l.startswith("918-242-3770")))
not_on = s.build_post(old, rows, plan, owner_of_record="B", statuses=["x"], on_record={"9183364181"})
check("Dial First but not on the record: no star, no capitals, no legend",
      ST not in not_on and "Elise Bear, Daughter" in not_on)
check("nothing starred: still no capitals, so capitals never mislead",
      "ELISE BEAR" not in s.build_post(old, [], s.plan_numbers([]), owner_of_record="B", statuses=["x"]))
check("a shared-number reference to a starred number is starred",
      s.mark_on_record(["Tom Doe, Son, also holds ...7781: 918-555-0101"],
                       [{"name": "ELISE BEAR", "numbers": [{"number": "9183317781"}]}], {"9183317781"})
      == [f"Tom Doe, Son, also holds {ST} ...7781 {ST}: 918-555-0101"])
check("a longer name is a different person",
      s._caps_name(["John Smith Jr, Son", "John Smith Brown, Nephew", "Owner John Smith, alive"], "John Smith")
      == ["John Smith Jr, Son", "John Smith Brown, Nephew", "Owner JOHN SMITH, alive"])
check("people SmartSkip missed are listed", "Barbara, Mother (obituary)" in lines)
check("number from another skip trace is on the post",
      any(l.startswith("918-242-3770 (Dial Fourth)") and "DataSift" in l for l in lines))
check("every removed number is on the post",
      not s.missing_from_post(post, [r["number"] for r in plan["remove"]]))
check("gap check catches a missing number", s.missing_from_post(post, ["9185551234"]) == ["9185551234"])
check("no death word on a line naming someone else",
      not any("Decedent" in l and "ELISE" in l for l in lines))

check("kept number unchanged passes", not s.changed_kept(rows[:1], rows))
check("a lost tag is caught",
      s.changed_kept(rows[:1], [row("9183317781", "SmartSkip", "Dial First")]) == ["9183317781"])
check("a lost number is caught", s.changed_kept(rows[:1], []) == ["9183317781"])

check("a record with only low numbers keeps them", s.removable_after_post([row("9180000009", "Dial Fourth")]) == [])
check("a record with a good number loses its low ones", s.removable_after_post(
    [row("9180000009", "Dial Fourth"), row("9180000008", "Dial First")]) == ["9180000009"])


class FakeAPI:
    def get_property(self, uuid):
        return {"owner": {"phones": []}, "tags": ["Courthouse Data"]}

    def get_property_message_board(self, uuid):
        return [{"message": OLD}]


import json, tempfile  # noqa: E402
regular = Path(tempfile.mkdtemp()) / "x"
regular.mkdir()
(regular / "state.json").write_text(json.dumps({"street": "1 A St", "property_uuid": "P", "owner_uuid": "O"}))
s.api = FakeAPI()
s.api.get_property = lambda uuid: {"owner": {"phones": [
    {"number": "9180000009", "tags": ["Dial Fourth"], "status": "UNKNOWN"},
    {"number": "9180000008", "tags": ["Dial First"], "status": "UNKNOWN"}]}, "tags": ["Courthouse Data"]}
check("a record that was not deep prospected is refused", s.run(regular, commit=True) == 2)

print(f"\n{len(FAILS)} failed")
raise SystemExit(1 if FAILS else 0)

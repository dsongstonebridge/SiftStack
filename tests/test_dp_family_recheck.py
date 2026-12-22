"""Living-owner family rule, extended 2026-12-21 (Jeff):
Dial First/Second numbers callers marked Wrong/Dead count as no number, relatives
aged 100+ are never scored, and the automatic re-check reads old scores off the
board post. All offline: no CRM call, no Trestle."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import deep_prospect_run as run  # noqa: E402
import deep_prospect_smartskip as dp  # noqa: E402


def _rec():
    ph = lambda n: {"number": n, "type": "Mobile"}  # noqa: E731
    return {"first": "Test", "last": "Owner", "deceased": False,
            "subject_phones": [ph("9185550001"), ph("9185550002")],
            "relatives": [
                {"name": "OLD PARENT", "canon_rel": "Parent", "age": "105",
                 "phones": [ph("9185550003")]},
                {"name": "ADULT CHILD", "canon_rel": "Child", "age": "60",
                 "phones": [ph("9185550101")]},
                {"name": "AN INLAW", "canon_rel": "In-law", "age": "81",
                 "phones": [ph("9185550202")]},
            ]}


def _crm(statuses):
    return {"owner": {"phones": [{"number": n, "status": s, "tags": [t, "SmartSkip"]}
                                 for n, (t, s) in statuses.items()]}}


def _plans():
    rec = _rec()
    return (dp.build_plan(rec, ["subject"]),
            dp.build_plan(rec, ["subject"], close_family=True))


def test_relative_aged_100_plus_is_never_scored():
    _, fam = _plans()
    by = {b["name"]: b for b in fam["board"]}
    assert not by["OLD PARENT"]["phone_list"]
    assert "100+" in by["OLD PARENT"]["extra"]
    assert by["ADULT CHILD"]["phone_list"]          # a 60-year-old child still is
    assert not by["AN INLAW"]["phone_list"]       # in-laws never


def test_score_flag_still_forces_a_100_plus_relative_in():
    fam = dp.build_plan(_rec(), ["subject"], close_family=True, score_add=["OLD PARENT"])
    assert "9185550003" in dp.scored_numbers(fam)


def test_working_dial_first_means_family_not_needed():
    plan, fam = _plans()
    crm = _crm({"9185550001": ("Dial First", None), "9185550002": ("Dial Second", "DEAD")})
    _, _, info = dp.choose_living_plan(crm, plan, fam, {}, dry_run=True)
    assert info["status"] == "not needed"


def test_all_dial_first_second_wrong_or_dead_adds_family():
    plan, fam = _plans()
    crm = _crm({"9185550001": ("Dial First", "WRONG"), "9185550002": ("Dial Second", "DEAD")})
    out, _, info = dp.choose_living_plan(crm, plan, fam, {}, dry_run=True)
    assert info["status"] == "used" and out is fam
    assert info["family_numbers"] == 1               # Mary only: Dorothy is 105, Ken an in-law
    assert "Wrong or Dead" in info["note"] and "918-555-0001" in info["note"]
    assert set(info["owner_numbers"]) == {"9185550001", "9185550002"}   # never removed


def test_no_answer_is_not_bad():
    plan, fam = _plans()
    crm = _crm({"9185550001": ("Dial First", "NO_ANSWER"), "9185550002": ("Dial Second", "DEAD")})
    _, _, info = dp.choose_living_plan(crm, plan, fam, {}, dry_run=True)
    assert info["status"] == "not needed"


def test_board_tiers_read_old_posts():
    post = {"created": "2026-11-16", "message":
            "DEEP PROSPECT NUMBERS (2026-11-16)\nPERSON: 918-555-0101 (Dial Fourth); "
            "918-555-0104 DEAD(Dial Fourth); 918-555-0105 (Drop)\nOTHER: 918-555-0106 (Dial First)"}
    other = {"created": "2026-11-17", "message": "vm 918-111-2222 (call back)"}
    assert run.board_tiers([post, other]) == {
        "9185550101": "Dial Fourth", "9185550104": "Dial Fourth",
        "9185550105": "Drop", "9185550106": "Dial First"}


def test_status_code():
    assert run._status_code({"owner_status": "OWNER STATUS: LIVING (medium confidence) - X"}) == "alive"
    assert run._status_code({"owner_status": "OWNER STATUS: NOT VERIFIED (low confidence)"}) == "unverified"
    assert run._status_code({"owner_status": "OWNER STATUS: DECEASED (high confidence)"}) is None
    assert run._status_code({}) is None
    assert run._status_code({"finish_args": {"owner_status": "alive", "close_family": True}}) is None


def test_labelled_not_scored():
    research = {"labels": {"SAME NAME": "SmartSkip says Sibling; a different person; not scored",
                           "MARY": "Daughter (obit)"}}
    assert run.labelled_not_scored(research) == ["SAME NAME"]


def test_board_tier_never_tags_a_number_already_on_the_record(monkeypatch):
    post = {"created": "2026-11-16", "message":
            "DEEP PROSPECT NUMBERS\nA: 918-111-1111 (Dial First); 918-222-2222 (Dial Fourth)"}
    crm = {"owner": {"phones": [{"number": "9181111111", "tags": ["Dial Third"]}]}}
    known = run.recheck_tiers({"tiers": {"9183333333": "Drop", "9184444444": ""}}, crm, [post])
    assert known == {"9182222222": "Dial Fourth", "9183333333": "Drop"}


def test_posted_today():
    from datetime import date
    today = date.today().isoformat()
    assert run._posted_today([{"created": today + "T10:00:00Z", "message": "DEEP PROSPECT NUMBERS (x)"}])
    assert not run._posted_today([{"created": "2026-11-16T10:00:00Z", "message": "DEEP PROSPECT NUMBERS"}])
    assert not run._posted_today([{"created": today + "T10:00:00Z", "message": "vm left"}])


def test_posted_today_uses_local_date_not_utc():
    from datetime import datetime, timezone
    now_utc = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    assert run._posted_today([{"created": now_utc, "message": "DEEP PROSPECT NUMBERS"}])

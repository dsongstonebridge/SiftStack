"""Offline tests for the Primary-number gate (Jeff, 2026-12-10)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import dp_primary_gate as g  # noqa: E402


def _st(ts, phone, old, new):
    return {"timestamp": ts, "event_type": "owner.phone.status.updated",
            "payload": {"owner": {"phone": phone, "status": [old, new]}}}


def _pr(ts, old, new, who="caller@x"):
    return {"timestamp": ts, "event_type": "owner.updated", "author": who,
            "payload": {"owner": {"primary_phone": [old, new]}}}


def _rec(phones, primary=None):
    return {"owner": {"primary_phone": primary,
                      "phones": [{"number": n, "status": s} for n, s in phones]}}


def test_primary_then_no_answer_blocks():
    # Philpot: Correct + Primary on 11/25, a No Answer call wiped Correct on 11/30.
    logs = [_st("2026-11-25 19:16:22", "9185274113", "DEAD", "CORRECT"),
            _pr("2026-11-25 19:16:24", None, "9185274113"),
            _st("2026-11-30 19:25:52", "9185274113", "CORRECT", "NO_ANSWER")]
    v = g.verdict(logs, _rec([("9185274113", "NO_ANSWER")], primary="9185274113"))
    assert v["skip"] and "918-527-4113" in v["reason"]


def test_primary_later_wrong_does_not_block():
    logs = [_pr("2026-12-03 00:29:01", None, "2107729137"),
            _st("2026-12-03 22:21:05", "2107729137", "CORRECT", "WRONG"),
            _pr("2026-12-03 22:21:08", "2107729137", None)]
    assert not g.verdict(logs, _rec([("2107729137", "WRONG")]))["skip"]


def test_wrong_dnc_does_not_block():
    logs = [_pr("2026-11-24", None, "5408094205")]
    assert not g.verdict(logs, _rec([("5408094205", "WRONG_DNC")]))["skip"]


def test_correct_but_never_primary_does_not_block():
    logs = [_st("2026-11-16", "7022377035", "WRONG", "CORRECT"),
            _st("2026-11-20", "7022377035", "CORRECT", "NO_ANSWER")]
    assert not g.verdict(logs, _rec([("7022377035", "NO_ANSWER")]))["skip"]


def test_primary_removed_later_still_blocks():
    # Unsetting Primary does not erase that the decision maker was reached.
    logs = [_pr("2026-11-24 20:31:53", None, "9188135339"),
            _pr("2026-11-24 20:35:42", "9188135339", None)]
    assert g.verdict(logs, _rec([("9188135339", "NO_ANSWER")]))["skip"]


def test_primary_now_without_log_blocks():
    assert g.verdict([], _rec([("9186331752", "CORRECT")], primary="9186331752"))["skip"]


def test_correct_dnc_primary_blocks():
    logs = [_pr("2026-12-04", None, "4133359341")]
    assert g.verdict(logs, _rec([("4133359341", "CORRECT_DNC")]))["skip"]


def test_one_good_primary_blocks_even_if_another_went_wrong():
    logs = [_pr("2026-11-24 18:44", None, "9188510640"),
            _pr("2026-11-24 18:46", "9188510640", "9184076335")]
    rec = _rec([("9188510640", "WRONG"), ("9184076335", "NO_ANSWER")])
    assert g.verdict(logs, rec)["skip"]


def test_no_primary_ever_passes():
    assert not g.verdict([_st("2026-12-01", "9180000000", "UNKNOWN", "NO_ANSWER")],
                         _rec([("9180000000", "NO_ANSWER")]))["skip"]


def _mv(ts, old, new="deep prospecting"):
    return {"timestamp": ts, "event_type": "property.status.updated", "author": "x@y",
            "payload": {"property": {"status": [old, new]}}}


def _att(ts, old, new):
    kind = "decreased" if new < old else "increased"
    return {"timestamp": ts, "event_type": f"property.predictivecall.attempts.{kind}",
            "payload": {"property": {"predictivecall_attempts": [old, new]}}}


def test_restore_reset_before_move():
    logs = [_att("2026-12-02 18:43:37", 5, 6), _att("2026-12-09 14:28:24", 6, 0),
            _mv("2026-12-09 14:29:05", "prospecting")]
    p = g.restore_plan(logs, {"status": "Deep Prospecting", "predictivecall_attempts": 0})
    assert p["status_to"] == "prospecting" and p["attempts_to"] == 6


def test_restore_reset_after_move():
    logs = [_mv("2026-12-09 18:43:32", "prospecting"), _att("2026-12-09 19:04:39", 5, 0)]
    p = g.restore_plan(logs, {"status": {"title": "Deep Prospecting"}, "predictivecall_attempts": 0})
    assert p["status_to"] == "prospecting" and p["attempts_to"] == 5


def test_restore_never_overwrites_a_later_change():
    logs = [_att("2026-12-09 14:28:24", 6, 0), _mv("2026-12-09 14:29:05", "prospecting")]
    p = g.restore_plan(logs, {"status": "not_interested", "predictivecall_attempts": 2})
    assert p["status_to"] is None and p["attempts_to"] is None


def test_restore_ignores_an_old_reset():
    logs = [_att("2026-10-01 10:00:00", 3, 0), _mv("2026-12-09 14:29:05", "prospecting")]
    p = g.restore_plan(logs, {"status": "Deep Prospecting", "predictivecall_attempts": 0})
    assert p["status_to"] == "prospecting" and p["attempts_to"] is None


# --- Mark the Primary number Correct on restore (Jeff, 2026-12-10) ---

def test_correct_plan_marks_only_the_current_primary():
    rec = _rec([("9184076335", "NO_ANSWER"), ("9188510640", "NO_ANSWER"), ("9182412222", "UNKNOWN")],
               primary="9184076335")
    assert g.correct_plan(rec) == (["9184076335"], [])


def test_correct_plan_never_overwrites_dnc_wrong_dead_or_correct():
    for st in ("DNC", "WRONG", "WRONG_DNC", "DEAD", "CORRECT"):
        marks, why = g.correct_plan(_rec([("9189028698", st)], primary="9189028698"))
        assert marks == [] and st in why[0]


def test_correct_plan_no_primary_marks_nothing():
    assert g.correct_plan(_rec([("4133359341", "DNC")]))[0] == []


class _FakeApi:
    """A CRM stand-in: upsert changes only the phone it is sent."""
    def __init__(self, rec, wipe_other=False):
        self.rec, self.wipe_other, self.sent = rec, wipe_other, []

    def get_property(self, _uuid):
        import copy
        return copy.deepcopy(self.rec)

    def upsert_phones(self, _owner, phones):
        self.sent.append(phones)
        for new in phones:
            for p in self.rec["owner"]["phones"]:
                if p["number"] == new["number"]:
                    p["status"] = new["status"]
                elif self.wipe_other:
                    p["status"] = "UNKNOWN"


def _with_api(fake, fn):
    sys.modules["datasift_api"] = fake
    try:
        return fn()
    finally:
        del sys.modules["datasift_api"]


def test_mark_correct_touches_only_the_primary():
    rec = _rec([("9186079889", "NO_ANSWER"), ("9185004842", "NO_ANSWER"), ("9182317454", "WRONG")],
               primary="9186079889")
    rec["owner"]["uuid"] = "o1"
    rec["owner"]["phones"][0]["tags"] = [{"title": "Dial 1st"}]
    fake = _FakeApi(rec)
    assert _with_api(fake, lambda: g.mark_correct("p1", ["9186079889"])) == ["9186079889"]
    assert len(fake.sent) == 1 and len(fake.sent[0]) == 1          # one phone per write
    assert fake.sent[0][0]["tags"] == [{"title": "Dial 1st"}]         # its tags sent back unchanged
    st = {p["number"]: p["status"] for p in rec["owner"]["phones"]}
    assert st == {"9186079889": "CORRECT", "9185004842": "NO_ANSWER", "9182317454": "WRONG"}


def test_mark_correct_raises_if_another_number_changed():
    rec = _rec([("9186079889", "NO_ANSWER"), ("9185004842", "NO_ANSWER")], primary="9186079889")
    rec["owner"]["uuid"] = "o1"
    try:
        _with_api(_FakeApi(rec, wipe_other=True), lambda: g.mark_correct("p1", ["9186079889"]))
    except RuntimeError as e:
        assert "918-500-4842 status changed" in str(e)
    else:
        raise AssertionError("a changed neighbour number must fail the check")


# --- Keep list + DNC -> Mail Only (Jeff, 2026-12-10) ---

def _moved_rec(phones, primary=None):
    r = _rec(phones, primary)
    r["status"] = "Deep Prospecting"
    r["predictivecall_attempts"] = 0
    return r


def _move_logs():
    return [{"timestamp": "2026-12-09 14:28:00", "event_type": "property.status.updated",
             "payload": {"property": {"status": ["prospecting", "Deep Prospecting"]}}},
            {"timestamp": "2026-12-09 14:28:05", "event_type": "property.predictivecall.attempts.decreased",
             "payload": {"property": {"predictivecall_attempts": [5, 0]}}}]


def test_restore_dnc_primary_goes_to_mail_only():
    logs = [_pr("2026-11-25 18:54:21", None, "9189028698"),
            _st("2026-11-26 10:00:00", "9189028698", "CORRECT", "DNC")] + _move_logs()
    plan = g.restore_plan(logs, _moved_rec([("9189028698", "DNC")]))
    assert plan["status_to"] == g.MAIL_ONLY and plan["attempts_to"] == 5
    assert plan["mark_correct"] == []


def test_restore_no_answer_primary_goes_back_to_prospecting():
    logs = [_pr("2026-11-24 18:59:48", None, "9186050192")] + _move_logs()
    plan = g.restore_plan(logs, _moved_rec([("9186050192", "NO_ANSWER")], primary="9186050192"))
    assert plan["status_to"] == "prospecting" and plan["mark_correct"] == ["9186050192"]


def test_keep_list(tmp_path=None):
    import json as _j, tempfile
    d = Path(tempfile.mkdtemp())
    f = d / "keep.json"
    f.write_text(_j.dumps([{"uuid": "u1", "street": "x", "reason": "Jeff", "date": "2026-12-10"}]))
    assert set(g.load_keep(f)) == {"u1"}
    assert g.load_keep(d / "missing.json") == {}

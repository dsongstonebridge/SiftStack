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

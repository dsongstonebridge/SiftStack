"""Offline checks for the multi-house owner step (no network)."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

import portfolio_owners as po  # noqa: E402


def _rec(uuid, street, tags=("Priority 1",), status=None, attempts=0, value=100000):
    return {"uuid": uuid, "address": {"street": street}, "tags": list(tags),
            "status": status, "predictivecall_attempts": attempts,
            "estimate_value": value, "owner": {"first_name": "Jim", "last_name": "Reis"},
            "system_lists": ["Tax Delinquent"], "lists": ["Tired Landlord"],
            "equity_percent": "100.00"}


class _Api:
    def __init__(self, recs):
        self.recs = {r["uuid"]: r for r in recs}
        self.boards = {u: [] for u in self.recs}

    def get_property(self, u):
        return self.recs[u]

    def get_property_message_board(self, u):
        return list(self.boards[u])

    def add_tags(self, u, tags):
        self.recs[u]["tags"] = self.recs[u]["tags"] + tags

    def post_property_message_board(self, u, text):
        self.boards[u].append({"uuid": f"m{len(self.boards[u])}", "message": text})

    def update_property_message_board(self, u, mu, text):
        for m in self.boards[u]:
            if m["uuid"] == mu:
                m["message"] = text


def _setup():
    po.ANCHOR_TAGS.clear(); po.ANCHOR_TAGS.update({"Priority 1", "Priority 2", "FTM"})
    po.EXCLUDED_STATUSES.clear(); po.EXCLUDED_STATUSES.update({"not_interested", "deep prospecting"})


def test_main_is_in_queue_and_secondaries_tagged():
    _setup()
    api = _Api([_rec("a", "1 A St", value=500000, status="Deep Prospecting"),
                _rec("b", "2 B St", value=100000), _rec("c", "3 C St", value=90000)])
    assert po.process_owner(api, ["a", "b", "c"], commit=True) == "done"
    # The most valuable house is out of the queue, so it cannot be the main one.
    assert po.TAG not in api.recs["b"]["tags"]
    assert po.TAG in api.recs["a"]["tags"] and po.TAG in api.recs["c"]["tags"]
    for u in "abc":
        assert po.MULTI_TAG in api.recs[u]["tags"]
        notes = api.boards[u]
        assert len(notes) == 1 and "1 A St" in notes[0]["message"] and "3 C St" in notes[0]["message"]
        assert "Tax Delinquent" in notes[0]["message"]


def test_rerun_keeps_main_and_one_note():
    _setup()
    api = _Api([_rec("a", "1 A St", value=100000), _rec("b", "2 B St", value=900000)])
    po.process_owner(api, ["a", "b"], commit=True)
    main_first = "a" if po.TAG not in api.recs["a"]["tags"] else "b"
    api.recs["a"]["estimate_value"] = 999999          # values move; main must not
    api.recs["b"]["estimate_value"] = 1
    po.process_owner(api, ["a", "b"], commit=True)
    assert [u for u in "ab" if po.TAG not in api.recs[u]["tags"]] == [main_first]
    assert all(len(api.boards[u]) == 1 for u in "ab")


def test_dry_run_writes_nothing():
    _setup()
    api = _Api([_rec("a", "1 A St"), _rec("b", "2 B St")])
    po.process_owner(api, ["a", "b"], commit=False)
    assert all(po.TAG not in r["tags"] for r in api.recs.values())
    assert all(not b for b in api.boards.values())


def test_custodian_and_no_queue_skipped():
    _setup()
    recs = [_rec("a", "1 A St"), _rec("b", "2 B St")]
    for r in recs:
        r["owner"] = {"company": "Equity Trust Company Custodian"}
    assert po.process_owner(_Api(recs), ["a", "b"], commit=True) == "skipped"
    api = _Api([_rec("a", "1 A St", status="Deep Prospecting"),
                _rec("b", "2 B St", status="not_interested")])
    assert po.process_owner(api, ["a", "b"], commit=True) == "skipped"
    assert all(po.TAG not in r["tags"] for r in api.recs.values())


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn(); print("PASS", name)

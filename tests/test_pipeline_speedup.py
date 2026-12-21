"""The 2026-12-01 skip-trace speedup and the two failures that came with it.

Zero network: every HTTP call and every DataSift / Trestle function is stubbed.

1. datasift_api._pace() is shared by threads and still spaces calls.
2. A dropped connection is waited out, and a WRITE is retried only when the
   request never left the machine (no double skip-trace charge).
3. Tracerfy rows read while the job is still running are not returned
   (a 102-row job was read at 4 rows and 79 paid hits were lost).
4. Parallel resolve / score / writeback give the same answer, in input
   order, as one-at-a-time.
"""
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import requests  # noqa: E402

import datasift_api as ds  # noqa: E402
import skip_trace_agent as sta  # noqa: E402
import tracerfy_skip_tracer as tst  # noqa: E402

ds.config.DATASIFT_API_KEY = "test.key"   # headers only; requests is stubbed
ds._MIN_INTERVAL_SECONDS = 0.0

FAILS = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + (f"  ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(name)


class _Resp:
    def __init__(self, status=200, body=None):
        self.status_code = status
        self._body = body if body is not None else {}
        self.headers = {}
        self.ok = 200 <= status < 300
        self.content = b"x"
        self.text = str(self._body)

    def json(self):
        return self._body

    def raise_for_status(self):
        if not self.ok:
            raise requests.HTTPError(str(self.status_code))


# ── 1. pacer across threads ──────────────────────────────────────────
def test_pacer():
    old = ds._MIN_INTERVAL_SECONDS   # 0.0 for the rest of the suite
    ds._MIN_INTERVAL_SECONDS = 0.05
    ds._last_request_at = 0.0
    stamps, lock = [], threading.Lock()

    def worker():
        for _ in range(5):
            ds._pace()
            with lock:
                stamps.append(time.monotonic())

    ts = [threading.Thread(target=worker) for _ in range(4)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    ds._MIN_INTERVAL_SECONDS = old
    stamps.sort()
    gaps = [b - a for a, b in zip(stamps, stamps[1:])]
    check("pacer: 20 calls from 4 threads never closer than the interval",
          len(stamps) == 20 and min(gaps) >= 0.045, f"min gap {min(gaps):.3f}")


# ── 2. connection drops ──────────────────────────────────────────────
def _patch_requests(seq):
    calls = []

    def fake(method, url, **kw):
        calls.append(method)
        item = seq.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    orig_req, orig_sleep = requests.request, time.sleep
    requests.request = fake
    ds.time.sleep = lambda s: None
    return calls, (orig_req, orig_sleep)


def _unpatch(orig):
    requests.request = orig[0]
    ds.time.sleep = orig[1]


def test_connection_retry():
    connect_fail = requests.exceptions.ConnectionError(
        "HTTPSConnectionPool: Max retries exceeded (Caused by NewConnectionError("
        "'Failed to establish a new connection'))")
    read_timeout = requests.exceptions.ReadTimeout("read timed out")
    ds.set_dry_run(False)

    calls, orig = _patch_requests([connect_fail, connect_fail, _Resp(200, {"a": 1})])
    try:
        out = ds._request("GET", "https://x/api/internal/activity/")
    finally:
        _unpatch(orig)
    check("GET survives two connect failures", out == {"a": 1} and len(calls) == 3)

    calls, orig = _patch_requests([connect_fail, _Resp(200, {"ok": True})])
    try:
        out = ds._request("POST", "https://x/skip-trace/", json_body={"q": 1})
    finally:
        _unpatch(orig)
    check("POST retried when the connection never opened", out == {"ok": True} and len(calls) == 2)

    calls, orig = _patch_requests([read_timeout, _Resp(200, {"ok": True})])
    raised = False
    try:
        ds._request("POST", "https://x/skip-trace/", json_body={"q": 1})
    except requests.exceptions.ReadTimeout:
        raised = True
    finally:
        _unpatch(orig)
    check("POST NOT retried after a read timeout (could double-submit)",
          raised and len(calls) == 1)

    calls, orig = _patch_requests([connect_fail] * 20)
    raised = False
    try:
        ds._request("GET", "https://x/y/")
    except requests.exceptions.ConnectionError:
        raised = True
    finally:
        _unpatch(orig)
    check("gives up after the wait schedule instead of looping forever",
          raised and len(calls) == 9, f"calls={len(calls)}")


# ── 3. Tracerfy partial rows ─────────────────────────────────────────
def test_tracerfy_waits_for_job():
    polls = {"n": 0}
    partial = [{"first_name": "A"}] * 4
    full = [{"first_name": "A"}] * 83

    def fake_post(url, **kw):
        return _Resp(200, {"queue_id": 777})

    def fake_get(url, **kw):
        if url == tst.TRACERFY_QUEUES_URL:
            return _Resp(200, [{"id": 777, "pending": polls["n"] < 3}])
        polls["n"] += 1
        return _Resp(200, partial if polls["n"] < 3 else full)

    o = (tst.requests.post, tst.requests.get, tst.time.sleep, tst.cfg.TRACERFY_API_KEY)
    tst.requests.post, tst.requests.get = fake_post, fake_get
    tst.time.sleep = lambda s: None
    tst.cfg.TRACERFY_API_KEY = "k"
    try:
        rows = tst.trace_contacts([{"first_name": "A", "last_name": "B"}], timeout_sec=200)
    finally:
        tst.requests.post, tst.requests.get, tst.time.sleep, tst.cfg.TRACERFY_API_KEY = o
    check("Tracerfy: partial rows of a running job are not returned", len(rows) == 83,
          f"got {len(rows)}")

    def flaky_get(url, **kw):
        if url == tst.TRACERFY_QUEUES_URL:
            return _Resp(200, [{"id": 777, "pending": False}])
        polls["m"] = polls.get("m", 0) + 1
        if polls["m"] == 1:
            raise requests.exceptions.ConnectionError("wifi")
        return _Resp(200, full)

    o = (tst.requests.post, tst.requests.get, tst.time.sleep, tst.cfg.TRACERFY_API_KEY)
    tst.requests.post, tst.requests.get = fake_post, flaky_get
    tst.time.sleep = lambda s: None
    tst.cfg.TRACERFY_API_KEY = "k"
    try:
        rows = tst.trace_contacts([{"first_name": "A", "last_name": "B"}], timeout_sec=200)
    finally:
        tst.requests.post, tst.requests.get, tst.time.sleep, tst.cfg.TRACERFY_API_KEY = o
    check("Tracerfy: a failed poll does not throw away a paid job", len(rows) == 83)

    # 2026-12-21 (Maldonado): a finished job with zero hits returns an empty
    # list; it was read as "still running" and waited the full 15 minutes.
    seen = {"q": 0, "pend": 0}

    def empty_done_get(url, **kw):
        if url == tst.TRACERFY_QUEUES_URL:
            seen["pend"] += 1
            return _Resp(200, [{"id": 777, "pending": seen["pend"] < 3}])
        seen["q"] += 1
        return _Resp(200, [])

    o = (tst.requests.post, tst.requests.get, tst.time.sleep, tst.cfg.TRACERFY_API_KEY)
    tst.requests.post, tst.requests.get = fake_post, empty_done_get
    tst.time.sleep = lambda s: None
    tst.cfg.TRACERFY_API_KEY = "k"
    try:
        rows = tst.trace_contacts([{"first_name": "A", "last_name": "B"}], timeout_sec=900)
    finally:
        tst.requests.post, tst.requests.get, tst.time.sleep, tst.cfg.TRACERFY_API_KEY = o
    check("Tracerfy: an empty job keeps waiting while pending, stops once finished",
          rows == [] and seen["q"] == 3, f"rows={rows} polls={seen['q']}")


# ── 4. parallel resolve / writeback match sequential ────────────────
def _fake_record(i):
    return {"uuid": f"p{i}", "address": {"street": f"{i} Main St", "city": "Tulsa",
                                         "state": "OK", "postal_code": "74101"},
            "owner": {"uuid": f"o{i}", "first_name": f"F{i}", "last_name": f"L{i}",
                      "address": {}, "phones": []}, "tags": []}


def test_parallel_resolve_and_writeback():
    rows = [{"street": f"{i} Main St", "city": "Tulsa", "first": f"F{i}", "last": f"L{i}"}
            for i in range(30)]
    rows.insert(7, {"street": "999 Nowhere", "city": "Tulsa"})
    o = (ds.find_property_by_address, ds.get_property)

    def fake_find(street, city):
        time.sleep(0.005)
        return None if street.startswith("999") else {"uuid": "p" + street.split()[0]}

    ds.find_property_by_address = fake_find
    ds.get_property = lambda u: _fake_record(int(u[1:]))
    try:
        subjects, unresolved = sta.resolve_subjects(rows)
    finally:
        ds.find_property_by_address, ds.get_property = o
    check("resolve: all 30 found, 1 unresolved", len(subjects) == 30 and len(unresolved) == 1)
    check("resolve: output keeps input order",
          [s["property_uuid"] for s in subjects] == [f"p{i}" for i in range(30)])

    for i, s in enumerate(subjects):
        s["people"] = [{"first": s["first"], "last": s["last"], "name": s["name"],
                        "relationship": None, "is_primary": True, "sources": ["Tracerfy"],
                        "phones": [{"number": f"91855500{i:02d}", "sources": ["Tracerfy"],
                                    "type_raw": "Mobile", "tier": "Dial First", "score": 90}],
                        "emails": []}]

    posted, lock = [], threading.Lock()
    stubs = {
        "get_property": lambda u: _fake_record(int(u[1:])),
        "upsert_phones": lambda ou, ph: None,
        "apply_phone_tags_verified": lambda ou, m: (
            {"ok": False, "missing": m, "on_record": {}} if ou == "o3"
            else {"ok": True, "missing": {}}),
        "add_tags": lambda u, t: None,
        "post_message_board": lambda ou, msg: (lock.acquire(), posted.append(ou), lock.release()),
    }
    saved = {k: getattr(ds, k) for k in stubs}
    saved_sweep, saved_mail = sta._final_tag_sweep, sta._write_mailing_address
    sweeps = []
    for k, v in stubs.items():
        setattr(ds, k, v)
    sta._final_tag_sweep = lambda result: sweeps.append(result.pop("_sweep"))
    sta._write_mailing_address = lambda s, result: None
    try:
        res = sta.writeback(subjects, sources=["Tracerfy", "DataSift"], dry_run=False)
    finally:
        for k, v in saved.items():
            setattr(ds, k, v)
        sta._final_tag_sweep, sta._write_mailing_address = saved_sweep, saved_mail
        ds.set_dry_run(False)
    check("writeback: every record counted once", res["records"] == 30 and res["posted"] == 30,
          f"records={res['records']} posted={res['posted']}")
    check("writeback: one board post per owner, no duplicates",
          sorted(posted) == sorted(f"o{i}" for i in range(30)))
    check("writeback: phone totals add up", res["phones"] == 30)
    check("writeback: the untagged record reaches the end-of-run sweep",
          len(sweeps) == 1 and list(sweeps[0]) == ["o3"])
    check("writeback: the untagged record is reported skipped",
          any("did not land" in x["reason"] for x in res["skipped"]))


def test_tracerfy_unconfirmed_job_keeps_rows():
    """Job never shows up as finished: return what was read, not nothing."""
    def fake_post(url, **kw):
        return _Resp(200, {"queue_id": 888})

    def fake_get(url, **kw):
        if url == tst.TRACERFY_QUEUES_URL:
            return _Resp(500, {})          # job list unreadable the whole time
        return _Resp(200, [{"first_name": "A"}] * 12)

    o = (tst.requests.post, tst.requests.get, tst.time.sleep, tst.cfg.TRACERFY_API_KEY)
    tst.requests.post, tst.requests.get = fake_post, fake_get
    tst.time.sleep = lambda s: None
    tst.cfg.TRACERFY_API_KEY = "k"
    try:
        rows = tst.trace_contacts([{"first_name": "A", "last_name": "B"}], timeout_sec=20)
    finally:
        tst.requests.post, tst.requests.get, tst.time.sleep, tst.cfg.TRACERFY_API_KEY = o
    check("Tracerfy: an unconfirmed paid job still returns its rows", len(rows) == 12,
          f"got {len(rows)}")


def test_one_bad_record_does_not_sink_the_run():
    subjects = [{"property_uuid": f"p{i}", "owner_uuid": f"o{i}", "property_address": f"{i} Main",
                 "first": "F", "last": "L", "name": "F L", "has_results": True,
                 "existing_phones": [], "already_traced": [], "people": [
                     {"first": "F", "last": "L", "name": "F L", "relationship": None,
                      "is_primary": True, "sources": ["Tracerfy"], "emails": [],
                      "phones": [{"number": f"91855501{i:02d}", "sources": ["Tracerfy"],
                                  "type_raw": "Mobile", "tier": "Dial First", "score": 90}]}]}
                for i in range(6)]

    def get_prop(u):
        if u == "p2":
            raise KeyError("boom")      # not a DataSiftAPIError
        return _fake_record(int(u[1:]))

    stubs = {"get_property": get_prop, "upsert_phones": lambda ou, ph: None,
             "apply_phone_tags_verified": lambda ou, m: (
                 {"ok": False, "missing": m, "on_record": {}} if ou == "o4"
                 else {"ok": True, "missing": {}}),
             "add_tags": lambda u, t: None, "post_message_board": lambda ou, msg: None}
    saved = {k: getattr(ds, k) for k in stubs}
    saved_sweep, saved_mail = sta._final_tag_sweep, sta._write_mailing_address
    sweeps = []
    for k, v in stubs.items():
        setattr(ds, k, v)
    sta._final_tag_sweep = lambda result: sweeps.append(result.pop("_sweep"))
    sta._write_mailing_address = lambda s, result: None
    try:
        res = sta.writeback(subjects, sources=["Tracerfy"], dry_run=False)
    finally:
        for k, v in saved.items():
            setattr(ds, k, v)
        sta._final_tag_sweep, sta._write_mailing_address = saved_sweep, saved_mail
        ds.set_dry_run(False)
    check("writeback: one record's error leaves the other 5 counted", res["records"] == 5,
          f"records={res['records']}")
    check("writeback: the error is reported, not swallowed",
          any("writeback error" in x["reason"] for x in res["skipped"]))
    check("writeback: the end-of-run sweep still runs", len(sweeps) == 1 and "o4" in sweeps[0])

    o = (ds.find_property_by_address, ds.get_property)
    ds.find_property_by_address = lambda st, c: (_ for _ in ()).throw(ValueError("x")) \
        if st.startswith("3 ") else {"uuid": "p" + st.split()[0]}
    ds.get_property = lambda u: _fake_record(int(u[1:]))
    try:
        subs, unres = sta.resolve_subjects([{"street": f"{i} Main St", "city": "Tulsa"}
                                            for i in range(5)])
    finally:
        ds.find_property_by_address, ds.get_property = o
    check("resolve: one row's error lands in unresolved, others resolve",
          len(subs) == 4 and len(unres) == 1 and "resolve error" in unres[0]["reason"])


def test_one_board_post_per_owner_with_several_records():
    """2026-12-01: James Reis owns 4 houses, one owner uuid. 4 posts -> 1."""
    subjects = []
    for i in range(4):
        subjects.append({
            "property_uuid": f"p{i}", "owner_uuid": "oREIS", "has_results": True,
            "property_address": f"{14208 + 4 * i} S Hickory St", "name": "James Reis",
            "people": [{"name": "James Reis", "relationship": None, "is_primary": True,
                        "phones": [{"number": f"918555000{i % 2}", "sources": ["Tracerfy"],
                                    "tier": "Dial First"}]}]})
    subjects.append({"property_uuid": "pX", "owner_uuid": "oOTHER", "has_results": True,
                     "property_address": "1 Main St", "name": "Pat Other",
                     "people": [{"name": "Pat Other", "relationship": None, "is_primary": True,
                                 "phones": [{"number": "9185559999", "sources": ["Tracerfy"]}]}]})
    posted, lock = [], threading.Lock()
    active, overlap = {}, []

    def fake_upsert(ou, ph):
        with lock:
            if active.get(ou):
                overlap.append(ou)
            active[ou] = True
        time.sleep(0.01)
        with lock:
            active[ou] = False

    stubs = {
        "get_property": lambda u: {"owner": {"phones": []}},
        "upsert_phones": fake_upsert,
        "apply_phone_tags_verified": lambda ou, m: {"ok": True, "missing": {}},
        "add_tags": lambda u, t: None,
        "post_message_board": lambda ou, msg: (lock.acquire(), posted.append((ou, msg)),
                                               lock.release()),
    }
    saved = {k: getattr(ds, k) for k in stubs}
    saved_mail, saved_cur = sta._write_mailing_address, sta._current_phone_state
    for k, v in stubs.items():
        setattr(ds, k, v)
    sta._write_mailing_address = lambda s, result: None
    sta._current_phone_state = lambda u: {}
    try:
        res = sta.writeback(subjects, sources=["Tracerfy"], dry_run=False)
    finally:
        for k, v in saved.items():
            setattr(ds, k, v)
        sta._write_mailing_address, sta._current_phone_state = saved_mail, saved_cur
        ds.set_dry_run(False)
    owners = sorted(o for o, _ in posted)
    check("owner board: one post per owner", owners == ["oOTHER", "oREIS"], str(owners))
    check("owner board: all 5 records still written", res["records"] == 5)
    check("owner board: 3 duplicate posts avoided", res.get("owner_posts_saved") == 3)
    reis = next(m for o, m in posted if o == "oREIS")
    check("owner board: the one post lists numbers from every record",
          "0000" in reis and "0001" in reis, reis)
    check("owner board: one owner's records never written at the same time", not overlap)
    check("owner board: names all 4 houses",
          "SAME OWNER, 4 HOUSES" in reis and all(f"{14208 + 4 * i} S Hickory St" in reis
                                                for i in range(4)), reis)
    other = next(m for o, m in posted if o == "oOTHER")
    check("owner board: a one-house owner gets no house list", "SAME OWNER" not in other)


if __name__ == "__main__":
    test_pacer()
    test_connection_retry()
    test_tracerfy_waits_for_job()
    test_tracerfy_unconfirmed_job_keeps_rows()
    test_parallel_resolve_and_writeback()
    test_one_bad_record_does_not_sink_the_run()
    test_one_board_post_per_owner_with_several_records()
    print(f"\nFAILURES: {len(FAILS)}")
    sys.exit(1 if FAILS else 0)

"""Jodee's deep prospect intake selftest (Stonebridge, 2026-12-24): the jodee_dp_intake stage against a fake
DataSift and a fake runner. Zero network. Every id, street and name is invented.
"""
from __future__ import annotations

import copy
import re
from datetime import datetime, timezone
from pathlib import Path

from . import config
from .selftest_autopilot import EMPLOYEES

CT = __import__("zoneinfo").ZoneInfo("America/Chicago")
MON = datetime(2027, 1, 4, 6, 0, tzinfo=CT).astimezone(timezone.utc)      # a Monday
TUE = datetime(2027, 1, 5, 6, 0, tzinfo=CT).astimezone(timezone.utc)
SAT = datetime(2027, 1, 9, 6, 0, tzinfo=CT).astimezone(timezone.utc)
PRESET = "Z 08 Send to DP"
PREP_A, PREP_B = "Z 07A Prep", "Z 07B Prep"
PLAYBOOK = {
    "business": {"tz": "America/Chicago", "hours": "09:00-18:00", "days": ["Mon", "Tue", "Wed", "Thu", "Fri"]},
    "caps": {"daily_usd": 25, "record_usd": 1.0},
    "people": {"callers": []},
    "stages": {"jodee_dp_intake": {"kind": "dpintake", "owner": "research", "mode": "live", "schedule": "06:00 Mon-Fri",
                                   "preset": PRESET, "max_records": 150,
                                   "prep_presets": [PREP_A, PREP_B], "prep_mode": "ask"}},
}


def _u(n: int) -> str:
    return "00000000-0000-4000-9200-%012d" % n


class FakeCRM:
    def __init__(self):
        self.recs = {}
        self.order = []
        self.prep = {PREP_A: [], PREP_B: []}
        self.writes = []
        specs = [("1 Demo St", {}), ("2 Demo St", {}), ("3 Demo St", {}),
                 ("4 Demo St", {"tags": [{"title": "SmartSkip Skipped"}]}),     # deep prospected before
                 ("5 Demo St", {}),                                             # its run folder has an order
                 ("6 Demo St", {"mls": {"status": "Active"}}),                  # listed
                 ("7 Demo St", {"last_sold": "2025-05-01"})]                    # sold inside 3 years
        for i, (street, extra) in enumerate(specs, 1):
            u = _u(i)
            self.recs[u] = {"uuid": u, "tags": [], "address": {"street": street, "city": "Demotown"},
                            "owner": {"first_name": "Pat", "last_name": "Sample%d" % i}, **extra}
            self.order.append(u)

    def add_prep(self, n, preset, status="Prospecting", attempts=6):
        u = _u(100 + n)
        self.recs[u] = {"uuid": u, "tags": [], "address": {"street": "%d Prep Ln" % n, "city": "Demotown"},
                        "status": status, "predictivecall_attempts": attempts,
                        "owner": {"first_name": "Lee", "last_name": "Prep%d" % n}}
        self.prep[preset].append(u)
        return u

    def presets(self):
        return {t: {"uuid": t, "folder": "X"} for t in [PRESET] + list(self.prep)}

    def preset_must(self, title):
        if title != PRESET and title not in self.prep:
            raise KeyError(title)
        return {"preset": [title]}

    def rows(self, must, cap=500):
        t = must["preset"][0]
        if t in self.prep:   # a moved record leaves the prep preset, like the real filter
            return [{"uuid": u} for u in self.prep[t]
                    if not (str(self.recs[u]["status"]).lower() == "deep prospecting" and self.recs[u]["predictivecall_attempts"] == 0)][:cap]
        return [{"uuid": u} for u in self.order][:cap]

    def set_status(self, uuid, status):
        self.writes.append(("status", uuid, status))
        self.recs[uuid]["status"] = status

    def call_attempts(self, uuid, total):
        self.writes.append(("attempts", uuid, total))
        self.recs[uuid]["predictivecall_attempts"] = total

    def record(self, uuid):
        return copy.deepcopy(self.recs[uuid])


def run(check, tmp: Path) -> None:
    from . import store
    from .autopilot import dp_intake
    saved = (config.DATA_DIR, config.RUNS_DIR, config.MODE, config.DB_PATH, dp_intake.DATA, dp_intake.RUNS,
             dp_intake.POST, dp_intake.CHECKER)
    config.DATA_DIR = Path(tmp) / "dpintake"
    config.RUNS_DIR = config.DATA_DIR / "runs"
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    config.DB_PATH = config.DATA_DIR / "selftest_dpintake.db"
    dp_intake.DATA = config.DATA_DIR / "jodee"
    dp_intake.RUNS = config.DATA_DIR / "dp_runs"
    store.init()
    try:
        _stage(check, dp_intake)
    finally:
        (config.DATA_DIR, config.RUNS_DIR, config.MODE, config.DB_PATH, dp_intake.DATA, dp_intake.RUNS,
         dp_intake.POST, dp_intake.CHECKER) = saved


def _stage(check, dp) -> None:
    from .autopilot import ledger, policy, registry, sweep
    from . import release as release_mod
    print("  Jodee's deep prospect intake (piece 4a)")
    pol = policy.parse(copy.deepcopy(PLAYBOOK), EMPLOYEES)
    check(registry.EXTRA.get("dpintake") == ("dp_intake", "run_dpintake", "paid", False, False)
          and pol.stage("jodee_dp_intake").spend == "paid",
          "the intake is registered as paid, so it acts only where AGENTS_LIVE_STAGES names it")
    check("dpintake" not in release_mod.RELEASE, "4a has no release: nothing can be paid from a 4a batch")
    check(release_mod.RELEASE.get("dpprep") == ("autopilot.dp_intake", "release_prep"), "a prep batch releases through release.py")
    check("dpintake" in sweep.OWN_POST_KINDS, "Jodee posts her own batch in #jodee-research")

    # the runner's own numbers and folder names, read from its source (it is never imported here)
    runner = (Path(dp.SRC) / "deep_prospect_run.py").read_text(encoding="utf-8")
    check("PRICE_CENTS = %d" % dp.PRICE_CENTS in runner and "MIN_ORDER_CENTS = %d" % dp.MIN_ORDER_CENTS in runner,
          "the SmartSkip price matches the runner")
    check('re.sub(r"[^a-z0-9]+", "-", (street or "").lower()).strip("-")[:60] or "record"' in runner,
          "the run folder name matches the runner's slug")
    check(dp.order_usd(0) == 0 and dp.order_usd(2) == 0.5 and dp.order_usd(10) == 1.5,
          "cost = $0.15 a record, $0.50 minimum, nothing for none")

    posts, calls = [], []
    dp.POST = lambda text: posts.append(text) or ""

    def checker(rows):
        calls.append([r["street"] for r in rows])
        out = []
        for r in rows:
            if r["street"] == "3 Demo St":
                out.append({**r, "status": "held", "why": "search person not on title", "run": "x"})
            elif r["street"] == "2 Demo St":
                out.append({**r, "status": "skipped", "why": "SKIPPED 2 Demo St: Primary number found"})
            else:
                out.append({**r, "status": "ready", "searched": "Pat Sample1", "searched_at": "mailing",
                            "how": "owner of record", "run": "x"})
        return out
    dp.CHECKER = checker
    (dp.RUNS / "5-demo-st").mkdir(parents=True, exist_ok=True)
    (dp.RUNS / "5-demo-st" / "state.json").write_text("{}", encoding="utf-8")
    fake = FakeCRM()
    config.MODE = "live"

    s = sweep.run("jodee_dp_intake", crm=fake, now=MON, pol=pol, plan=True)
    check(not posts and not calls and not ledger.batches(stage="jodee_dp_intake") and "would run" in s.head,
          "a plan run checks nothing, stages nothing, posts nothing: %s" % s.head)

    s = sweep.run("jodee_dp_intake", crm=fake, now=MON, pol=pol)
    check(calls and calls[-1] == ["1 Demo St", "2 Demo St", "3 Demo St"],
          "only records not deep prospected, not listed, not sold reach the check: %s" % (calls[-1] if calls else None))
    bs = ledger.batches(stage="jodee_dp_intake")
    check(len(bs) == 1 and bs[0]["status"] == "staged" and bs[0]["count"] == 1 and bs[0]["usd"] == 0.5,
          "the ready records are staged as one batch at the SmartSkip price: %s" % bs)
    text = "\n".join(posts)
    check(len(posts) == 1 and "ready, SmartSkip up to $0.50" in text and "nothing has been ordered" in text,
          "one post: the count, the cost, and that nothing was ordered")
    check("3 Demo St: search person not on title" in text and "Primary number found" in text,
          "held and skipped records are named with why")
    check("4 Demo St: already deep prospected" in text and "5 Demo St: already deep prospected" in text
          and "6 Demo St: on the MLS" in text and "7 Demo St: sold 2025-05-01" in text,
          "records left out before the check are named with why")
    check(not re.search(r"release batch", text), "a 4a post never offers a release")

    n = len(calls)
    s2 = sweep.run("jodee_dp_intake", crm=fake, now=TUE, pol=pol)
    check(len(calls) == n and len(ledger.batches(stage="jodee_dp_intake")) == 1,
          "while a batch waits, no new check and no new batch")
    check(len(posts) == 2 and posts[-1].startswith("*Reminder: 1 deep prospect batch") and "Batch %d" % bs[0]["id"] in posts[-1],
          "while a batch waits, one reminder names it: %s" % posts[-1][:80])

    s3 = sweep.run("jodee_dp_intake", crm=fake, now=SAT, pol=pol)
    check(len(posts) == 2 and "not a work day" in s3.head, "no run on a weekend")

    ledger.batch_set(bs[0]["id"], "dropped")
    fake.order = [u for u in fake.order if fake.recs[u]["address"]["street"] not in ("1 Demo St", "2 Demo St", "3 Demo St")]
    s4 = sweep.run("jodee_dp_intake", crm=fake, now=TUE, pol=pol)
    check(len(posts) == 2 and "nothing new" in s4.head, "an empty pick is quiet in Slack: %s" % s4.head)

    long = ["- %d Long Street: Pat Sample (owner of record)" % i for i in range(300)]
    before = len(posts)
    dp._post_long("Deep prospect batch 9", long, "tail line", None)
    chunks = posts[before:]
    check(len(chunks) > 1 and all(len(c) < 3900 for c in chunks) and chunks[-1].endswith("tail line")
          and sum(c.count("Long Street") for c in chunks) == 300,
          "a long batch is split into posts under Slack's limit, nothing lost (%d posts)" % len(chunks))

    _prep(check, dp, pol, fake, posts, calls)


def _prep(check, dp, pol, fake, posts, calls) -> None:
    from .autopilot import ledger, sweep
    print("  the 07A / 07B prep (piece 4a2)")
    for b in ledger.batches(stage="jodee_dp_intake"):
        if b["status"] == "staged":
            ledger.batch_set(b["id"], "dropped")
    fake.order = [u for u in list(fake.recs) if u.endswith(("000000000001", "000000000003"))]
    a1 = fake.add_prep(1, PREP_A, "Deep Prospecting", 3)      # set DP early by a caller: only attempts change
    a2 = fake.add_prep(2, PREP_B, "Prospecting", 7)
    a3 = fake.add_prep(3, PREP_B, "Prospecting", 5)           # a person changes it before the release
    n_posts, n_calls = len(posts), len(calls)
    s = sweep.run("jodee_dp_intake", crm=fake, now=MON, pol=pol)
    bs = [b for b in ledger.batches(stage="jodee_dp_intake") if b["status"] == "staged"]
    check(len(bs) == 1 and bs[0]["kind"] == "dpprep" and bs[0]["count"] == 3 and bs[0]["usd"] == 0,
          "ask mode: the prep records are staged as one free batch: %s" % bs)
    check(len(calls) == n_calls and not fake.writes, "ask mode: nothing is moved and the check waits for the release")
    ask = posts[-1] if len(posts) > n_posts else ""
    check("Z 07A Prep has 1" in ask and "Z 07B Prep has 2" in ask and "release batch %d" % bs[0]["id"] in ask
          and "3 Prep Ln (Z 07B Prep): Prospecting, 5 attempt(s) now" in ask, "the ask names each record and how to approve")
    s2 = sweep.run("jodee_dp_intake", crm=fake, now=TUE, pol=pol)
    check("move 3 record(s) from the prep presets" in posts[-1] and len(calls) == n_calls,
          "while the prep ask waits, one reminder and nothing else")
    dry = dp.release_prep(bs[0]["id"], commit=False, crm=fake)
    check(dry.get("would_move") == 3 and not fake.writes, "release batch N (no confirm) moves nothing")
    fake.recs[a3]["predictivecall_attempts"] = 6                 # a call came in since the ask
    import agents.autopilot.policy as policy_mod
    saved_load = policy_mod.load
    policy_mod.load = lambda: pol
    try:
        r = dp.release_prep(bs[0]["id"], commit=True, crm=fake, now=TUE)
    finally:
        policy_mod.load = saved_load
    check(fake.recs[a1]["status"] == "Deep Prospecting" and fake.recs[a1]["predictivecall_attempts"] == 0
          and not any(w[0] == "status" and w[1] == a1 for w in fake.writes), "a record already in Deep Prospecting gets only its attempts reset")
    check(fake.recs[a2]["status"] == "Deep Prospecting" and fake.recs[a2]["predictivecall_attempts"] == 0,
          "a record gets status Deep Prospecting and call attempts 0")
    check(fake.recs[a3]["status"] == "Prospecting" and fake.recs[a3]["predictivecall_attempts"] == 6
          and any("3 Prep Ln" in x[0] and "changed since" in x[1] for x in r.get("left") or []),
          "a record a person changed since the ask is left alone, and named")
    ch = ledger.changes(run_id="release-%d" % bs[0]["id"])
    check(sorted((c["what"], str(c["before"])) for c in ch) == sorted([("call_attempts", "3"), ("status", "Prospecting"), ("call_attempts", "7")]),
          "every move is in the change log with what it replaced, so undo can put it back: %s" % [(c["what"], c["before"]) for c in ch])
    check(ledger.batch(bs[0]["id"])["status"] == "released" and r["sent"] == 2 and len(calls) == n_calls + 1,
          "the release moves 2 of 3 and runs the free check right away")
    check(any("Moved 2 of 3 record(s) into deep prospecting" in p for p in posts[-3:]), "the post says what moved")

    # auto mode: move then check in the same run
    pb = copy.deepcopy(PLAYBOOK)
    pb["stages"]["jodee_dp_intake"]["prep_mode"] = "auto"
    from .autopilot import policy
    pol2 = policy.parse(pb, EMPLOYEES)
    for b in ledger.batches(stage="jodee_dp_intake"):
        if b["status"] == "staged":
            ledger.batch_set(b["id"], "dropped")
    a4 = fake.add_prep(4, PREP_A, "Prospecting", 2)
    n_calls = len(calls)
    s5 = sweep.run("jodee_dp_intake", crm=fake, now=TUE, pol=pol2)
    check(fake.recs[a4]["status"] == "Deep Prospecting" and fake.recs[a4]["predictivecall_attempts"] == 0
          and fake.recs[a3]["predictivecall_attempts"] == 0
          and len(calls) == n_calls + 1 and "Moved 2 record(s) from the prep presets" in "\n".join(posts[-3:]),
          "auto mode: everything still in the prep presets moves, then the free check, in one run: %s" % s5.head)

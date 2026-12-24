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
PLAYBOOK = {
    "business": {"tz": "America/Chicago", "hours": "09:00-18:00", "days": ["Mon", "Tue", "Wed", "Thu", "Fri"]},
    "caps": {"daily_usd": 25, "record_usd": 1.0},
    "people": {"callers": []},
    "stages": {"jodee_dp_intake": {"kind": "dpintake", "owner": "research", "mode": "live", "schedule": "06:00 Mon-Fri",
                                   "preset": PRESET, "max_records": 150}},
}


def _u(n: int) -> str:
    return "00000000-0000-4000-9200-%012d" % n


class FakeCRM:
    def __init__(self):
        self.recs = {}
        self.order = []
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

    def presets(self):
        return {PRESET: {"uuid": "p", "folder": "X"}}

    def preset_must(self, title):
        if title != PRESET:
            raise KeyError(title)
        return {"preset": [title]}

    def rows(self, must, cap=500):
        return [{"uuid": u} for u in self.order][:cap]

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
    check(registry.EXTRA.get("dpintake") == ("dp_intake", "run_dpintake", "free", False, False)
          and pol.stage("jodee_dp_intake").spend == "free", "the intake is registered as free")
    check("dpintake" not in release_mod.RELEASE, "4a has no release: nothing can be paid from a 4a batch")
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

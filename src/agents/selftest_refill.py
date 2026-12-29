"""Dylan's refill selftest (Stonebridge, 2026-12-23): the dylan_refill stage and its release against a
fake DataSift, a fake SiftMap and a fake skip-trace command. Zero network. Every id, street and name
is invented.
"""
from __future__ import annotations

import copy
import json
from datetime import date, datetime, timezone
from pathlib import Path
from types import SimpleNamespace

from . import config
from .selftest_autopilot import EMPLOYEES

CT = __import__("zoneinfo").ZoneInfo("America/Chicago")
MON = datetime(2027, 1, 4, 6, 30, tzinfo=CT).astimezone(timezone.utc)      # a Monday
THU = datetime(2027, 1, 7, 6, 30, tzinfo=CT).astimezone(timezone.utc)
LADDER = ["Z1- 02 Ready to Call", "Z1- 03 Call Attempt 1", "Z1- 04 Call Attempt 2", "Z1- 05 Call Attempt 3",
          "Z1- 06 Call Attempt 4"]
PLAYBOOK = {
    "business": {"tz": "America/Chicago", "hours": "09:00-18:00", "days": ["Mon", "Tue", "Wed", "Thu", "Fri"]},
    "caps": {"daily_usd": 25, "record_usd": 1.0},
    "people": {"callers": []},
    "stages": {"dylan_refill": {"kind": "refill", "owner": "analysis", "mode": "live", "schedule": "06:30 Mon,Thu",
                                "ladders": [LADDER], "waiting": ["Z1- 00 Needs Skipped"],
                                "foreclosure_waiting": ["ZF- 00 Needs Skipped"],
                                "feeders": ["Demo Feeder"], "floor": 200, "max_records": 100}},
}


def _u(n: int) -> str:
    return "00000000-0000-4000-9100-%012d" % n


def _phones(n_good: int, n_bad: int = 0) -> list[dict]:
    out = [{"number": "555000%04d" % i, "tags": [{"title": "Dial First"}], "status": ""} for i in range(n_good)]
    out += [{"number": "555100%04d" % i, "tags": [{"title": "Dial Second"}], "status": "WRONG"} for i in range(n_bad)]
    return out


class FakeCRM:
    """presets / preset_must / rows / record, over invented records placed in presets."""

    def __init__(self, waiting: int = 40, rung_records=(4, 4, 4, 4, 4), per_rec: int = 3):
        self.recs: dict[str, dict] = {}
        self.in_preset: dict[str, list[str]] = {t: [] for t in LADDER + ["Z1- 00 Needs Skipped", "ZF- 00 Needs Skipped"]}
        n = 0
        for k, cnt in enumerate(rung_records):
            for _ in range(cnt):
                n += 1
                self._add(n, LADDER[k], _phones(per_rec, 1))
        for i in range(waiting):
            n += 1
            extra = {}
            if i == 0:
                extra = {"last_sold": "2025-06-01"}                         # sold inside 3 years: held
            if i == 1:
                extra = {"mls": {"status": "Active"}}                       # listed: held
            self._add(n, "Z1- 00 Needs Skipped", [], dataflik=str(900000 + n), created="2026-12-%02d" % (1 + i % 28),
                      **extra)
        self._add(n + 1, "ZF- 00 Needs Skipped", [])
        self.traced: set[str] = set()

    def _add(self, n, preset, phones, dataflik="", created="2026-12-01", **extra):
        u = _u(n)
        self.recs[u] = {"uuid": u, "dataflik_id": dataflik, "tags": [], "created": created,
                        "address": {"street": "%d Sample Ave" % n, "city": "Demotown"},
                        "owner": {"uuid": "own-%d" % n, "first_name": "Pat", "last_name": "Example%d" % n,
                                  "phones": phones, "skiptraced": False, "skiptrace_attempts": 0}, **extra}
        self.in_preset[preset].append(u)

    def presets(self):
        return {t: {"uuid": t, "folder": "X"} for t in self.in_preset}

    def preset_must(self, title):
        if title not in self.in_preset:
            raise KeyError(title)
        return {"preset": [title]}

    def rows(self, must, cap=500):
        t = must["preset"][0]
        return [{"uuid": u, "created": self.recs[u]["created"]} for u in self.in_preset[t]][:cap]

    def record(self, uuid):
        return copy.deepcopy(self.recs[uuid])

    def custom_fields(self, uuid):
        return {}

    def trace(self, uuids, numbers=3):
        """What the real pipeline leaves behind: phones, a Dial tier, the owner marked traced."""
        for u in uuids:
            o = self.recs[u]["owner"]
            o["phones"] = _phones(numbers) + [{"number": "5552220000", "tags": [{"title": "Dial Third"}], "status": ""}]
            o["skiptraced"] = True
            o["skiptrace_attempts"] = 1
            self.traced.add(u)


class FakeMap:
    """SiftMap: /filters/ in two pages, the ids search (a filter fits every even id)."""

    def __init__(self):
        self.calls = []

    def _request(self, path, method="POST", body=None):
        self.calls.append((path, method))
        if path.startswith("/filters/"):
            if "page=2" in path:
                return {"results": [{"name": "Demo Feeder", "filter_data": {"filters": {"demo": 1}}}], "next": None}
            return {"results": [{"name": "Some Default %d" % i} for i in range(10)],
                    "next": "https://map.example/filters/?limit=100&page=2"}
        filters = (body or {}).get("filters") or {}
        ids = [a["search"] for a in (body or {}).get("addresses") or []]
        if not filters:
            return {"data": [{"id": i} for i in ids]}
        if filters.get("value_min") == 99000000:
            return {"data": []}
        return {"data": [{"id": i} for i in ids if int(i) % 2 == 0 or int(i) % 3 == 0]}


def _snapshots(folder: Path, days: dict) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for d, n in days.items():
        (folder / ("kpi_snapshot_%s_%s.json" % (d, d))).write_text(json.dumps({"numbers": {"Dials": n}}), encoding="utf-8")


def run(check, tmp: Path) -> None:
    from . import store
    from .autopilot import refill
    saved = (config.DATA_DIR, config.RUNS_DIR, config.MODE, config.DB_PATH, refill.DATA, refill.HISTORY,
             refill.SNAPSHOTS, refill.MAPPER, refill.POST)
    config.DATA_DIR = Path(tmp) / "refill"
    config.RUNS_DIR = config.DATA_DIR / "runs"
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    config.DB_PATH = config.DATA_DIR / "selftest_refill.db"
    refill.DATA = config.DATA_DIR / "dylan"
    refill.HISTORY = refill.DATA / "refill_history.json"
    refill.SNAPSHOTS = config.DATA_DIR / "kpi" / "reports"
    store.init()
    try:
        _math(check, refill)
        _stage(check, store, refill)
        _trace_preset(check, store, refill)
    finally:
        (config.DATA_DIR, config.RUNS_DIR, config.MODE, config.DB_PATH, refill.DATA, refill.HISTORY,
         refill.SNAPSHOTS, refill.MAPPER, refill.POST) = saved


def _math(check, refill) -> None:
    print("  the refill math")
    mon, thu, wed = date(2027, 1, 4), date(2027, 1, 7), date(2027, 1, 6)
    check([d.isoformat() for d in refill.days_to_cover(mon)] == ["2027-01-04", "2027-01-05", "2027-01-06"],
          "Monday covers Mon, Tue, Wed")
    check([d.isoformat() for d in refill.days_to_cover(thu)] == ["2027-01-07", "2027-01-08"],
          "Thursday covers Thu and Fri (Monday's own refill feeds Monday)")
    check([d.isoformat() for d in refill.days_to_cover(wed)] == ["2027-01-06"], "a Wednesday run covers only Wednesday")
    check([d.isoformat() for d in refill.days_to_cover(mon, {"2027-01-05"})] == ["2027-01-04", "2027-01-06"],
          "a day off is not a calling day")
    check(refill.supply([10, 10, 10, 10, 10], 0, 1.0) == 50 and refill.supply([10, 10, 10, 10, 10], 2, 1.0) == 30,
          "a rung is dialed until its fifth attempt (rung 4 is dialed today, gone tomorrow)")
    n, plan = refill.size_batch([0] * 5, 3, 200, 1.0, 1.0, 2.0, 1.0)
    check(n == 100 and all(p["with"] >= 200 for p in plan), "an empty ladder needs pace / numbers per record: %d" % n)
    n2, _ = refill.size_batch([400, 0, 0, 0, 0], 3, 200, 1.3, 0.85, 2.75, 1.08)
    check(n2 == 0, "plenty on the ladder means no batch")
    n3, plan3 = refill.size_batch([30, 30, 30, 30, 30], 3, 200, 1.3, 0.85, 2.75, 1.08)
    check(n3 > 0 and min(p["with"] for p in plan3) >= 260 and plan3[2]["without"] < plan3[0]["without"],
          "the batch is sized for the weakest day (later days lose the rungs that finished): %d" % n3)
    check(abs(refill.survival_from([100, 100, 100, 100, 100], [50, 80, 80, 80, 80], 1) - 0.8) < 1e-9,
          "survival is measured from what moved up a rung")
    check(refill.survival_from([0, 0, 0, 0, 0], [5, 5, 5, 5, 5], 1) is None, "nothing before = nothing measured")
    check(refill.cushion_from([]) == 1.3 and refill.cushion_from([0.05]) == 1.3,
          "the cushion stays at 1.3 until two refills are measured")
    check(refill.cushion_from([0.02, 0.04]) == 1.13 and refill.cushion_from([0.5, 0.5]) == 1.3,
          "the cushion shrinks toward 1.1 as predictions land close, never past 1.3")
    check(refill._weighted([0.5, 1.0], 0.0)[0] > 0.75, "averages lean on the newest runs")


def _stage(check, store, refill) -> None:
    from .autopilot import ledger, policy, registry, sweep
    from . import release as release_mod
    print("  the stage and its release")
    pol = policy.parse(copy.deepcopy(PLAYBOOK), EMPLOYEES)
    check(registry.EXTRA.get("refill") == ("refill", "run_refill", "paid", False, False)
          and pol.stage("dylan_refill").spend == "paid", "the stage is registered as paid")
    check(release_mod.RELEASE.get("refill") == ("autopilot.refill", "release"), "a refill batch releases through release.py")
    _snapshots(refill.SNAPSHOTS, {"2026-12-28": 230, "2026-12-29": 250, "2026-12-30": 60, "2026-12-31": 240})
    p = refill.pace(date(2027, 1, 4))
    check(p["days"] == 3 and p["pace"] == 240.0, "pace = full calling days only (60 is left out): %s" % p)
    check(refill.pace(date(2027, 1, 4), {"floor": 300})["pace"] == 300, "pace never sits under the floor")

    posts = []
    refill.POST = lambda text: posts.append(text) or ""
    refill.MAPPER = FakeMap()
    fake = FakeCRM()
    config.MODE = "live"
    s = sweep.run("dylan_refill", crm=fake, now=MON, pol=pol, plan=True)
    check(not ledger.batches(stage="dylan_refill") and not posts and not refill.HISTORY.exists(),
          "a plan run stages nothing, posts nothing and keeps no history")
    check("would stage" in s.head, "the plan says what it would stage: %s" % s.head)
    held = " ".join(s.lines)
    check("sold 2025-06-01" in held and "on the MLS (Active)" in held,
          "recently sold and listed records are held and named, never traced")
    check("no longer matches any SiftMap feeder preset" in held, "records off every feeder are held")
    check(any(c[0].startswith("/filters/") and "page=2" in c[0] for c in refill.MAPPER.calls),
          "every page of SiftMap presets is read")
    check("Foreclosures waiting" in held, "the foreclosure waiting room is listed, not traced")

    # a missing feeder never holds anything
    pb = copy.deepcopy(PLAYBOOK)
    pb["stages"]["dylan_refill"]["feeders"] = ["Nope Feeder"]
    s_m = sweep.run("dylan_refill", crm=fake, now=MON, pol=policy.parse(pb, EMPLOYEES), plan=True)
    check(not any("feeder preset" in ln and "no longer" in ln for ln in s_m.lines)
          and any("still-fits check was skipped" in pr for pr in s_m.problems),
          "a feeder SiftMap does not have keeps every record and says so")

    s = sweep.run("dylan_refill", crm=fake, now=MON, pol=pol)
    bs = ledger.batches(stage="dylan_refill")
    check(len(bs) == 1 and bs[0]["status"] == "staged" and bs[0]["kind"] == "refill", "a live run stages one batch")
    b = ledger.batch(bs[0]["id"])
    n = len(b["items"])
    check(n > 0 and len(posts) == 1 and ("release batch %d" % b["id"]) in posts[0] and "confirm %d" % b["id"] in posts[0],
          "and asks once in #dylan-data with the release words")
    check(not fake.traced, "staging spends nothing: no record traced")
    check(all(it["record_uuid"] not in (_u(21), _u(22)) for it in b["items"]), "the sold and listed records are not in it")
    h = refill.load_history()
    check(h["runs"][-1]["batch"] == b["id"] and h["runs"][-1]["predicted"], "the run and its prediction are kept")
    check(not any(k in json.dumps(h) for k in ("Sample Ave", "Example", "555")), "the history holds counts only, no owner data")

    calls = []

    def runner(cmd):
        calls.append(cmd)
        commit = "--commit" in cmd
        rows = list(open(cmd[cmd.index("--csv-path") + 1], encoding="utf-8"))[1:]
        if commit:
            fake.trace([it["record_uuid"] for it in b["items"]])
        out = "resolved %d, unresolved 0, est. spend $1.00\n" % len(rows)
        return SimpleNamespace(returncode=0, stdout=out, stderr="")

    try:
        release_mod.run(b["id"], commit=False)
    except SystemExit:
        pass
    check(not calls and ledger.batch(b["id"])["status"] == "staged", "a release without confirm runs nothing")

    # a plain "yes" under the refill ask releases that batch in one step (Diego 2026-12-28)
    from . import slack_app
    from . import config as cfg
    said, saved_q = [], (slack_app.thread_messages, slack_app.post, release_mod.rule, cfg.RELEASERS)
    slack_app.thread_messages = lambda ch, th, **k: [{"who": "Dylan", "person": False,
                                                       "text": "ask ... *release batch %d*, then *confirm %d*" % (b["id"], b["id"])}]
    slack_app.post = lambda ch, t, thread_ts=None, **k: said.append(t)
    release_mod.rule = lambda *a, **k: (True, "", "")
    try:
        cfg.RELEASERS = "UBOSS"
        check(all(release_mod.is_approval(t) for t in ("yes", "Yes!", "yess", "thats fine", "that's fine", "go ahead", "go ahed",
                                                       "sure", "release", "relase", "refill", "refil", "go", "reload", "relod")),
              "every approval word and its typos reads as approval")
        check(not any(release_mod.is_approval(t) for t in ("no", "not yet", "wait", "stop", "yes but wait", "don't release", "maybe",
                                                          "yes free to do the refill. Also, give me links to the 4")),
              "a no, a wait, or a yes with another ask is not an approval")
        check(release_mod.slack_quick_approve("yes", "USTRANGER", "C1", "111.1")["why"] == "not a releaser"
              and ledger.batch(b["id"])["status"] == "staged", "someone who is not a releaser releases nothing")
        check(release_mod.slack_quick_approve("maybe", "UBOSS", "C1", "111.1") is None, "a non-approval is left to Dylan")
        q = release_mod.slack_quick_approve("yes", "UBOSS", "C1", "111.1")
        check(q and q["release"] == "queued" and q["batch"] == b["id"], "a releaser's yes under the ask queues the release")
    finally:
        slack_app.thread_messages, slack_app.post, release_mod.rule, cfg.RELEASERS = saved_q

    # the dry run would trace more than approved: refused, nothing spent
    def greedy(cmd):
        calls.append(cmd)
        return SimpleNamespace(returncode=0, stdout="resolved %d, unresolved 0" % (n + 5), stderr="")
    r = refill.release(b["id"], commit=True, crm=fake, runner=greedy, board_check=lambda o, t: True)
    check(len(calls) == 1 and "--commit" not in calls[0] and "NOT traced" in r["text"]
          and ledger.batch(b["id"])["status"] == "staged", "a dry run over the approved count stops before --commit")
    calls.clear()

    r = refill.release(b["id"], commit=True, crm=fake, runner=runner, board_check=lambda o, t: True)
    check(len(calls) == 2 and "--commit" not in calls[0] and "--commit" in calls[1],
          "the release runs Jeff's skip-trace: dry run first, then --commit")
    check(all(c[1].endswith("main.py") and c[2] == "skip-trace" for c in calls), "through main.py skip-trace, nothing else")
    check(r["traced"] == n and r["boards"] == n and r["dial12"] == 3 * n, "every record is read back: %s" % {
        k: r.get(k) for k in ("traced", "boards", "dial12")})
    check(ledger.batch(b["id"])["status"] == "released" and "done and checked" in posts[-1], "and the result is posted")
    h = refill.load_history()
    check(h["batches"][-1]["numbers_per_record"] == 3.0 and h["runs"][-1]["numbers_after"][0] >= 3 * n,
          "the batch's numbers per record and the ladder after it are kept for next time")
    ev = ledger.events(action="trace", stage="dylan_refill")
    check(len(ev) == 1 and ev[0].get("usd", 0) > 0, "the spend is in the ledger")

    # Thursday learns from Monday: measured survival and numbers per record
    s2 = sweep.run("dylan_refill", crm=fake, now=THU, pol=pol)
    check("measured over 1 batch" in " ".join(s2.lines), "the next run uses the measured numbers per record")
    for bb in ledger.batches(stage="dylan_refill"):
        if bb["status"] == "staged":
            ledger.batch_set(bb["id"], "dropped", {})
    config.MODE = "dry"


def _trace_preset(check, store, refill) -> None:
    """Dylan traces every traceable record in one named filter: quoted first, staged, spends nothing (Jeff 12-29)."""
    from .autopilot import ledger, policy
    from .workflows import trace_preset
    print("  trace one named filter")
    pol = policy.parse(copy.deepcopy(PLAYBOOK), EMPLOYEES)
    fake = FakeCRM()
    zs = fake.in_preset["Z1- 00 Needs Skipped"]
    fake.recs[zs[2]]["owner"]["last_name"] = "Example Holdings LLC"             # a company owner
    fake.recs[zs[3]]["tags"] = [{"title": "Tracerfy Skipped"}]                   # already traced
    before = len(ledger.batches(stage="dylan_refill"))

    def ask(preset):
        return {"id": 77, "subject": "", "payload": json.dumps({"inputs": {"preset": preset}})}

    r = trace_preset.run(ask("z1- 00  needs skipped"), crm=fake, pol=pol, now=MON)
    why = " ".join(h["why"] for h in r["held"])
    check(r["ok"] and r["preset"] == "Z1- 00 Needs Skipped" and r["in_filter"] == len(zs),
          "the filter is found by its title, case and spacing ignored")
    check("sold 2025-06-01" in why and "on the MLS (Active)" in why and "already traced" in why
          and "company or trust" in why, "sold, listed, already traced and company-owned records are left out and named")
    check(r["count"] == len(zs) - 4 and not fake.traced, "everything else is staged, and nothing is traced")
    check(not any("feeder" in h["why"] for h in r["held"]), "the refill's SiftMap feeder rule does not apply")
    b = ledger.batch(r["batch"])
    check(b["kind"] == "refill" and b["status"] == "staged" and len(b["items"]) == r["count"]
          and len(ledger.batches(stage="dylan_refill")) == before + 1, "one refill-kind batch is staged for a release")
    text = trace_preset.render({}, r)
    check("release batch %d" % b["id"] in text and "reply *yes*" in text and "$%.2f" % r["usd"] in text
          and "Nothing is spent yet" in text, "the quote names the cost and the words that release it")
    check(refill._usd(r["count"], pol.stage("dylan_refill"), refill.load_history()) == r["usd"], "the quote uses the refill's own cost math")
    f = trace_preset.run(ask("ZF- 00 Needs Skipped foreclosures"), crm=fake, pol=pol, now=MON)
    check(not f["ok"] and "foreclosure" in f["say"].lower() and len(ledger.batches(stage="dylan_refill")) == before + 1,
          "a foreclosure filter is refused and stages nothing")
    n = trace_preset.run(ask("No Such Filter"), crm=fake, pol=pol, now=MON)
    check(not n["ok"] and "can't find" in n["say"], "an unknown filter stages nothing")

    # a yes inside a thread a person started finds Dylan's quote there
    from . import slack_app, release as release_mod
    saved = slack_app.thread_messages
    slack_app.thread_messages = lambda ch, th, **k: [
        {"who": "Jeff", "person": True, "text": "skip trace the P1 records"},
        {"who": "Dylan", "person": False, "text": text}]
    try:
        check(release_mod.refill_batch_of_thread("C1", "5.5") == b["id"], "a quote inside a person's thread is found by a yes")
        ledger.batch_set(b["id"], "released", {})
        check(release_mod.refill_batch_of_thread("C1", "5.5") is None, "a batch already released is never found again")
    finally:
        slack_app.thread_messages = saved

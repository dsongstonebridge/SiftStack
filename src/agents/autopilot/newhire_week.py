"""The weekly best and worst calls of a caller whose onboarding is over (Stonebridge, Jeff 2026-12-23).

During a new hire's first weeks newhire.py grades every answered call each morning. After those days
are up, and only when the stage says `weekly: true`, the same person gets one pack a week instead:
the two best and the two worst calls of the week before, graded on the same rubric, with the same
free smrtPhone transcripts and voicemail check, written up as the same PDF in the same channel.

HOW THE CALLS ARE PICKED (Jeff's rules, 2026-12-23, worst calls changed 2026-12-24):

    best    a call after which the owner became a lead. Settled where it is now: Hot Lead first,
            then Warm Lead, then New Lead, then Cold Lead (a slow week fills from Cold Leads), the
            longer call breaking a tie. A lead the call set and undid (Cold Lead, then Not
            Interested eight minutes later) is not a best call. Fewer than `weekly_best` leads ->
            the rest are the week's highest SCRIPT scores (Jeff 12-24: Frank's first pack had none).
    worst   the week's lowest SCRIPT scores: where the caller struggled most with the script,
            objection handling or a relative. The script score is the call's grade with the CRM
            Dispo category left out (the rubric's other categories, re-weighted to 100), so a
            wrong status never makes a call a worst call. Jeff 12-24: the old rule (a call marked
            Not Interested that the team later made a lead goes first) picked two calls Frank had
            handled fairly well. Each worst call names its weakest category.

WHICH CALLS ARE GRADED (Jeff 12-24, "still be effective but not score so many calls"):
    - every lead call (a small pool);
    - every call already graded (reused, free): during onboarding every call is graded each
      morning, so an onboarding day's calls are only ever reused, never graded again;
    - of the rest, a FREE screen first: smrtPhone's own transcript (free), voicemails dropped,
      then a word check for where a struggle shows (an objection, a relative, "who is this").
      Only the top `weekly_screen_grade` (10) of those are graded, most signals first, then the
      longer call. `weekly_max_graded` stays the hard cap on new grades a week.

A status change is credited to the caller's last call to that owner before it, whoever set the
status: callers mark Correct, the lead manager sets the lead statuses. The statuses are read from
the shared log copy; the owner behind each record and each owner's primary phone are read from the
CRM (free reads, remembered). At most `weekly_max_graded` calls are sent to be graded a week.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta

from . import activity, budget, dealsource, lanes, ledger
from . import newhire as nh

# Jeff's four lead statuses, ranked for the best calls (stored spellings, lower case).
BEST_RANK = {"hot lead": 4, "warm lead": 3, "new_lead": 2, "cold lead": 1}
BEST_WORDS = {"hot lead": "a Hot Lead", "warm lead": "a Warm Lead", "new_lead": "a New Lead", "cold lead": "a Cold Lead"}
NOT_INTERESTED = "not_interested"
SLACK_MIN = timedelta(minutes=1)        # a status set a moment before the log stamps the call still belongs to it
WEEK_DEFAULTS = {"weekly": False, "weekly_best": 2, "weekly_worst": 2, "weekly_max_graded": 25, "weekly_screen_grade": 10}

# The free word check (Jeff 12-24): where a cold call shows the caller struggling with the script, an
# objection or a relative. Each group counts once per call; the call with the most groups goes first.
STRUGGLE_SIGNALS = {
    "who is calling": ("who is this", "who's this", "who are you", "how did you get my", "how'd you get my",
                       "where did you get my", "who gave you"),
    "not selling": ("not for sale", "not selling", "not interested", "no interest", "we're good", "i'm good",
                    "don't want to sell", "never sell"),
    "stop calling": ("stop calling", "take me off", "remove my number", "don't call", "do not call", "quit calling"),
    "distrust": ("scam", "lowball", "low ball", "vultures", "investors keep"),
    "other plans": ("realtor", "real estate agent", "listing it", "listed it", "already have a buyer",
                    "family is moving in", "renting it"),
    "price": ("how much", "what would you pay", "what would you take", "make me an offer", "what's your offer",
              "too low"),
    "put off": ("call me back", "call me later", "not a good time", "busy right now", "think about it", "talk to my"),
    "relative": ("passed away", "passed on", "died", "funeral", "the estate", "my mom", "my mother", "my dad",
                 "my father", "my husband", "my wife", "my son", "my daughter", "my brother", "my sister",
                 "my grandma", "my grandmother", "my grandpa", "doesn't live here", "does not live here",
                 "not here right now"),
}


def struggle_signals(text: str) -> list[str]:
    """The groups of STRUGGLE_SIGNALS the transcript touches, in order. Free: plain text matching."""
    t = " ".join(str(text or "").replace("\u2019", "'").split()).casefold()
    return [k for k, words in STRUGGLE_SIGNALS.items() if any(w in t for w in words)]


def week_settings(st) -> dict:
    g = lambda k: st.get(k, WEEK_DEFAULTS[k])
    return {"on": bool(g("weekly")), "best": max(0, int(g("weekly_best"))), "worst": max(0, int(g("weekly_worst"))),
            "max_graded": max(1, int(g("weekly_max_graded"))), "screen": max(0, int(g("weekly_screen_grade")))}


def last_monday(today: date) -> date:
    """The Monday of the week before this one."""
    return today - timedelta(days=today.weekday() + 7)


def week_days(monday: date, person: dict, onboarding_days: int, days) -> list[date]:
    """The business days of that week after the person's onboarding was over."""
    out = []
    for i in range(7):
        d = monday + timedelta(days=i)
        if d.weekday() in days and nh.day_number(person["start"], d, days) > onboarding_days:
            out.append(d)
    return out


def key_of(monday: date) -> str:
    return "week:%s" % monday.isoformat()


def due(person: dict, today: date, onboarding_days: int, days) -> date | None:
    """The Monday of the week to pick, when last week held any day past onboarding; else None."""
    mon = last_monday(today)
    return mon if week_days(mon, person, onboarding_days, days) else None


# ---------------------------------------------------------------------- what happened after each call
def status_changes(ctx, since: datetime, until: datetime, reads: dict) -> dict:
    """owner uuid -> [(when, record uuid, to)] for every record status change in the window."""
    out: dict = {}
    for e in activity.events("property.status.updated", since=since, until=until):
        owner = dealsource.owner_of(ctx, e["resource"], reads)
        if owner:
            out.setdefault(owner, []).append((e["when"], e["resource"], str(e["data"].get("to") or "").strip().lower()))
    for v in out.values():
        v.sort(key=lambda x: x[0])
    return out


def correct_marks(since: datetime, until: datetime) -> dict:
    """owner uuid -> [(when, number)] for every number marked CORRECT in the window."""
    out: dict = {}
    for e in activity.events("owner.phone.status.updated", since=since, until=until):
        if str(e["data"].get("to") or "").upper() == "CORRECT":
            out.setdefault(e["resource"], []).append((e["when"], _digits(e["data"].get("number"))))
    return out


def _digits(v) -> str:
    d = "".join(ch for ch in str(v or "") if ch.isdigit())
    return d[-10:]


def judge(calls: list[dict], changes: dict, marks: dict, now: datetime) -> list[dict]:
    """Each call with what followed it: kind best / missed / no / relative / "" and, for a lead, the
    status it settled at. A change is the call's when it came after the call and before the caller's
    next call to the same owner; where the owner's records stand now is read from every change since."""
    by_owner: dict = {}
    for c in calls:
        by_owner.setdefault(c["owner"], []).append(c)
    out = []
    for owner, mine in by_owner.items():
        mine.sort(key=lambda c: c["when"])
        evs = changes.get(owner) or []
        for i, c in enumerate(mine):
            start = c["when"] - SLACK_MIN
            nxt = mine[i + 1]["when"] - SLACK_MIN if i + 1 < len(mine) else now
            own = [e for e in evs if start <= e[0] < nxt]
            since = [e for e in evs if e[0] >= start]
            settled = since[-1][2] if since else ""
            reached = max((BEST_RANK.get(e[2], 0) for e in since), default=0)
            top = next((s for s, r in BEST_RANK.items() if r == reached), "")
            j = dict(c, kind="", settled=settled, top=top, rank=reached)
            if own and own[0][2] in BEST_RANK and settled in lanes.LEAD_STATUSES and reached:
                j["kind"] = "best"
            elif any(e[2] == NOT_INTERESTED for e in own):
                j["kind"] = "missed" if (settled in lanes.LEAD_STATUSES and reached) else "no"
            elif any(start <= w < nxt and (not c["number"] or n == _digits(c["number"])) for w, n in marks.get(owner) or []):
                j["kind"] = "relative"      # still to be checked against the owner's primary phone
            out.append(j)
    out.sort(key=lambda c: c["when"])
    return out


def is_primary(ctx, owner: str, number: str, cache: dict) -> bool | None:
    """Is this number the owner's primary phone now? None when the owner could not be read."""
    if owner not in cache:
        try:
            cache[owner] = _digits((ctx.crm.owner(owner) or {}).get("primary_phone"))
        except budget.BudgetExhausted:
            raise
        except Exception:  # noqa: BLE001  (unread is said, never guessed)
            cache[owner] = None
    p = cache[owner]
    return None if p is None else bool(p) and p == _digits(number)


def ranked_best(judged: list[dict]) -> list[dict]:
    return sorted([c for c in judged if c["kind"] == "best"], key=lambda c: (-c["rank"], -c["seconds"], c["when"]))


def ranked_rest(judged: list[dict], taken: set) -> list[dict]:
    """Every other call, longest first: the long conversations are where the script and objections show."""
    return sorted([c for c in judged if c["call"] not in taken], key=lambda c: (-c["seconds"], c["when"]))


def script_score(stored: dict) -> dict | None:
    """The call's score on the script alone: {"score", "weakest", "points", "weight"}, or None when the
    stored grade carries no category scores. CRM Dispo is left out and the rest re-weighted to 100
    (grade.recompute); the weakest category is the one with the lowest share of its points, the
    heavier one breaking a tie."""
    from call_coaching import grade as g
    scores = next((b for b in g.json_blocks(stored.get("report") or "") if "call_type" in b), None)
    cats = (scores or {}).get("categories") or {}
    pipeline = str(stored.get("pipeline") or "")
    try:
        text = g.rubric(pipeline)
    except (KeyError, OSError):
        return None
    w, names = g.weights(text), g.category_names(text)
    crm = g.crm_category(text)
    mine = {str(k): v for k, v in cats.items() if str(k) != crm and str(k) in w and g._number(v) is not None}
    total = g.recompute(mine, w)
    if total is None:
        return None
    k = min(mine, key=lambda k: (g._number(mine[k]) / 5.0, -w[k]))
    return {"score": total, "weakest": names.get(k, "Category %s" % k),
            "points": round(g._number(mine[k]) / 5.0 * w[k], 1), "weight": w[k]}


def _when(c: dict, tz: str) -> str:
    return "%s %s" % (c["when"].astimezone(nh.ZoneInfo(tz)).strftime("%a"), nh._clock(c["when"], tz))


def _pts(v: float) -> str:
    return ("%.1f" % v).rstrip("0").rstrip(".")


def why_line(c: dict, pick: str = "", ss: dict | None = None) -> str:
    """pick: "lead" (the owner became a lead), "top" (a high script score filling a slow week), "low" (worst)."""
    if pick == "lead":
        return "Why this call: the owner became %s after it." % BEST_WORDS.get(c["top"], "a lead")
    if pick == "top":
        return ("Why this call: one of your highest script scores this week (%s of 100). Not enough calls became a lead "
                "to fill the best calls." % _pts(ss["score"]))
    return ("Why this call: one of your lowest script scores this week (%s of 100). You struggled most with %s (%s of %s)."
            % (_pts(ss["score"]), ss["weakest"], _pts(ss["points"]), _pts(ss["weight"])))


# ---------------------------------------------------------------------- the week
def once_due(st, person: dict, local: datetime, days) -> list[tuple[date, list[date]]]:
    """A week named by hand under `weekly_once` (Stonebridge, Jeff 2026-12-23: Frank's first five calling
    days, Thu Dec 17 to Wed Dec 23, picked as one week the evening of the 23rd even though they fall in
    his onboarding). Each entry {person, from, to, after "HH:MM"} is due once its last day is over."""
    out = []
    for once in st.get("weekly_once") or []:
        if str(once.get("person") or "") != person["name"]:
            continue
        try:
            d0, d1 = date.fromisoformat(str(once["from"])), date.fromisoformat(str(once["to"]))
        except (KeyError, ValueError):
            continue
        after = str(once.get("after") or "23:59")
        if local.date() > d1 or (local.date() == d1 and local.strftime("%H:%M") >= after):
            span = [d0 + timedelta(days=i) for i in range((d1 - d0).days + 1)]
            out.append((d0, [d for d in span if d.weekday() in days and d >= person["start"]]))
    return out


def work_week(ctx, run: dict, person: dict, monday: date, cfg: dict, wk: dict, days: list[date] | None = None) -> None:
    tz, key = ctx.policy.tz, key_of(monday)
    days = days or week_days(monday, person, cfg["days"], ctx.policy.days)
    label = "%s's best and worst calls for the week of %s" % (person["first"], nh._day_label(monday))
    if not nh._caught_up(days[-1], tz, ctx.policy.hours, cfg):
        ctx.out.problem("the call log copy is still catching up, so the weekly picks wait until it holds every call of the week")
        return
    calls = []
    for d in days:
        got, skipped = nh.calls_of(person, d, tz, cfg)
        calls += got
        for why, k in skipped.items():
            ctx.out.tally["answered calls passed over: %s" % why] += k
    run["found"] += len(calls)
    if not calls:
        run["quiet"].append("%s made no answered call with a recording in the week of %s." % (person["first"], nh._day_label(monday)))
        nh._set_day(person["name"], key, ctx.live, "no_calls")
        return
    since = min(c["when"] for c in calls) - SLACK_MIN
    reads = run.setdefault("owner_reads", {"left": 400})
    judged = judge(calls, status_changes(ctx, since, ctx.now, reads), correct_marks(since, ctx.now), ctx.now)
    if reads.get("skipped"):
        ctx.out.problem("%d status changes could not be tied to an owner (the hour's CRM reads ran out); the picks may miss "
                        "a lead" % reads["skipped"])
    best = ranked_best(judged)
    lead_ids = {c["call"] for c in best}
    rest = ranked_rest(judged, lead_ids)
    in_onboarding = lambda c: nh.day_number(person["start"], c["when"].astimezone(nh.ZoneInfo(tz)).date(),
                                            ctx.policy.days) <= cfg["days"]
    graded_before = [c for c in rest if nh._stored(c["call"]).get("status") == "graded"]
    before_ids = {c["call"] for c in graded_before}
    unseen = [c for c in rest if c["call"] not in before_ids and not in_onboarding(c)]
    counts = {"best": len(best), "rest": len(rest), "before": len(graded_before), "unseen": len(unseen)}
    if not run["pay"]:
        plan = [c for c in best if nh._stored(c["call"]).get("status") != "graded"] + unseen[:wk["screen"]]
        p = nh._plan_day(ctx, run, person, key, plan, dict(cfg, max_calls=wk["max_graded"]))
        run["would"] += p["would"]
        run["would_usd"] += p["usd"]
        run["items"].append("Would pick %s: %d calls became leads, %d other calls (%d graded before, %d past onboarding "
                            "to screen free, the top %d graded); would grade up to %d new, at most about $%.2f." % (
                                label, counts["best"], counts["rest"], counts["before"], counts["unseen"], wk["screen"],
                                p["would"], p["usd"]))
        if not ctx.live:
            nh._set_day(person["name"], key, False, "planned")
        return
    # The free screen: smrtPhone's own transcript, voicemails dropped, then the word check.
    # An install without smrtPhone transcripts has no free text to check: the longest calls go first.
    screened, signals = [], {}
    for c in unseen:
        if not cfg["smrtphone"]:
            signals[c["call"]] = []
            screened.append(c)
            continue
        text, _w = nh.free_transcript(c)
        if not text or nh.looks_like_voicemail(text):
            continue
        signals[c["call"]] = struggle_signals(text)
        screened.append(c)
    screened.sort(key=lambda c: (-len(signals[c["call"]]), -c["seconds"], c["when"]))
    ctx.out.tally["weekly picks: calls screened free"] += len(unseen)
    ctx.out.tally["weekly picks: conversations found by the screen"] += len(screened)
    wcfg = dict(cfg, max_calls=wk["max_graded"])
    graded, pending = {}, 0
    for c in best + graded_before + screened[:wk["screen"]]:   # leads, reused grades, then the screen's top
        stored = nh._stored(c["call"])
        if stored.get("status") == "graded":
            # Graded before, on whichever rubric fit the call (a relative call keeps its relative grade):
            # reused as it is, never sent again. nh._live_day would regrade one off the role's own rubric.
            nh._keep(person["name"], key, c, "reused", "graded before by call coaching")
        else:
            nh._live_day(ctx, run, person, key, [c], wcfg)
            stored = nh._stored(c["call"])
        final, _why = nh._final(nh._rows(person["name"], key).get(c["call"]), stored)
        pending += final in nh.RETRY
        ss = script_score(stored) if final == "graded" else None
        if ss:
            graded[c["call"]] = {"call": c, "final": final, "why": _why, "stored": stored, "ss": ss}
    picked_best = [graded[c["call"]] for c in best if c["call"] in graded][:wk["best"]]
    for e in picked_best:
        e["pick"] = "lead"
    taken = {e["call"]["call"] for e in picked_best}
    others = [e for e in graded.values() if e["call"]["call"] not in taken]
    # The worst calls are picked first, so a thin week still shows where the caller struggled.
    picked_worst = sorted(others, key=lambda e: (e["ss"]["score"], e["call"]["when"]))[:wk["worst"]]
    for e in picked_worst:
        e["pick"] = "low"
    taken |= {e["call"]["call"] for e in picked_worst}
    if len(picked_best) < wk["best"]:
        top = sorted([e for e in others if e["call"]["call"] not in taken
                      and not str(e["stored"].get("auto_fail") or "").strip().upper().startswith("FAIL")],
                     key=lambda e: (-e["ss"]["score"], e["call"]["when"]))[:wk["best"] - len(picked_best)]
        for e in top:
            e["pick"] = "top"
        picked_best += top
    if pending and not (picked_best or picked_worst):
        ctx.out.problem("%s were not graded yet (%d calls waiting); the next run tries again" % (label, pending))
        return
    entries = picked_best + picked_worst
    if not entries:
        run["items"].append("%s: no call held a conversation to grade." % (label[0].upper() + label[1:]))
        nh._set_day(person["name"], key, True, "nothing_graded")
        return
    heads, whys = {}, {}
    for i, e in enumerate(picked_best, 1):
        heads[e["call"]["call"]] = "Best call %d" % i
        whys[e["call"]["call"]] = why_line(e["call"], e["pick"], e["ss"])
    for i, e in enumerate(picked_worst, 1):
        heads[e["call"]["call"]] = "Worst call %d" % i
        whys[e["call"]["call"]] = why_line(e["call"], e["pick"], e["ss"])
    summary = ["%d answered call%s of 30 seconds or more this week." % (len(calls), "" if len(calls) == 1 else "s"),
               "%d became a lead." % counts["best"]]
    if any(e["pick"] == "top" for e in picked_best):
        summary.append("Not enough calls became a lead, so the best calls are filled with your highest script scores.")
    summary.append("%d call%s graded to pick these. Worst calls are your lowest script scores (the CRM Dispo part is "
                   "left out)." % (len(graded), "" if len(graded) == 1 else "s"))
    week = {"key": key, "monday": monday, "heads": heads, "whys": whys, "summary": summary, "tz": tz,
            "title": "%s, here are your best and worst calls for the week of %s." % (person["first"], nh._day_label(monday)),
            "pdf_title": "%s: best and worst calls, week of %s" % (person["name"], nh._day_label(monday))}
    run["staged"].append(nh._stage_notes(ctx, run, person, monday, 0, cfg, entries, week=week))

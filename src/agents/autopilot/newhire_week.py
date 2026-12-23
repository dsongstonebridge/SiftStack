"""The weekly best and worst calls of a caller whose onboarding is over (Stonebridge, Jeff 2026-12-23).

During a new hire's first weeks newhire.py grades every answered call each morning. After those days
are up, and only when the stage says `weekly: true`, the same person gets one pack a week instead:
the two best and the two worst calls of the week before, graded on the same rubric, with the same
free smrtPhone transcripts and voicemail check, written up as the same PDF in the same channel.

HOW THE CALLS ARE PICKED (Jeff's rules, 2026-12-23):

    best    a call after which the owner became a lead. Settled where it is now: Hot Lead first,
            then Warm Lead, then New Lead, then Cold Lead (a slow week fills from Cold Leads), the
            longer call breaking a tie. Only the picked calls are graded. A lead the call set and
            undid (Cold Lead, then Not Interested eight minutes later) is not a best call.
    worst   first the missed leads, free: a call Frank marked Not Interested that the team later
            turned into a lead anyway. Then the lowest scores among every other call of the week
            that ended Not Interested or with the number marked Correct but not made the owner's
            primary (a relative, or someone who is not the decision maker).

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
WEEK_DEFAULTS = {"weekly": False, "weekly_best": 2, "weekly_worst": 2, "weekly_max_graded": 25}


def week_settings(st) -> dict:
    g = lambda k: st.get(k, WEEK_DEFAULTS[k])
    return {"on": bool(g("weekly")), "best": max(0, int(g("weekly_best"))), "worst": max(0, int(g("weekly_worst"))),
            "max_graded": max(1, int(g("weekly_max_graded")))}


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


def ranked_missed(judged: list[dict]) -> list[dict]:
    return sorted([c for c in judged if c["kind"] == "missed"], key=lambda c: (-c["rank"], -c["seconds"], c["when"]))


def _when(c: dict, tz: str) -> str:
    return "%s %s" % (c["when"].astimezone(nh.ZoneInfo(tz)).strftime("%a"), nh._clock(c["when"], tz))


def why_line(c: dict) -> str:
    if c["kind"] == "best":
        word = BEST_WORDS.get(c["top"], "a lead")
        return "Why this call: the owner became %s after it." % word
    if c["kind"] == "missed":
        return ("Why this call: it was marked Not Interested, and the team later made the owner %s. A lead that was let go."
                % BEST_WORDS.get(c["top"], "a lead"))
    if c["kind"] == "no":
        return "Why this call: the lowest score among the week's Not Interested and relative calls (it ended Not Interested)."
    return ("Why this call: the lowest score among the week's Not Interested and relative calls (the number was marked "
            "Correct but is not the owner's primary: a relative or someone who is not the decision maker).")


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
    primaries: dict = {}
    for c in judged:
        if c["kind"] == "relative":
            p = is_primary(ctx, c["owner"], c["number"], primaries)
            if p is None:
                ctx.out.problem("an owner's primary phone could not be read, so one Correct call was left out of the worst calls")
            c["kind"] = "relative" if p is False else ""
    best, missed = ranked_best(judged), ranked_missed(judged)
    pool = [c for c in judged if c["kind"] in ("no", "relative")]
    counts = {"best": len(best), "missed": len(missed), "pool": len(pool)}
    if not run["pay"]:
        plan = best[:wk["best"]] + missed[:wk["worst"]] + pool
        p = nh._plan_day(ctx, run, person, key, plan, dict(cfg, max_calls=wk["max_graded"]))
        run["would"] += p["would"]
        run["would_usd"] += p["usd"]
        run["items"].append("Would pick %s: %d calls became leads, %d were missed leads, %d ended Not Interested or with a "
                            "relative; would grade up to %d, at most about $%.2f." % (
                                label, counts["best"], counts["missed"], counts["pool"], p["would"], p["usd"]))
        if not ctx.live:
            nh._set_day(person["name"], key, False, "planned")
        return
    wcfg = dict(cfg, max_calls=wk["max_graded"])

    def grade(c: dict) -> dict:
        nh._live_day(ctx, run, person, key, [c], wcfg)
        stored = nh._stored(c["call"])
        final, why = nh._final(nh._rows(person["name"], key).get(c["call"]), stored)
        return {"call": c, "final": final, "why": why, "stored": stored}

    picked_best, picked_worst, pending = [], [], 0
    for c in best:
        if len(picked_best) >= wk["best"]:
            break
        e = grade(c)
        pending += e["final"] in nh.RETRY
        if e["final"] == "graded":
            picked_best.append(e)
    for c in missed:
        if len(picked_worst) >= wk["worst"]:
            break
        e = grade(c)
        pending += e["final"] in nh.RETRY
        if e["final"] == "graded":
            picked_worst.append(e)
    scored = []
    if len(picked_worst) < wk["worst"]:
        for c in pool:
            e = grade(c)
            pending += e["final"] in nh.RETRY
            if e["final"] == "graded" and e["stored"].get("total") is not None:
                scored.append(e)
        scored.sort(key=lambda e: (float(e["stored"]["total"]), e["call"]["when"]))
        picked_worst += scored[:wk["worst"] - len(picked_worst)]
    if pending and not (picked_best or picked_worst):
        ctx.out.problem("%s were not graded yet (%d calls waiting); the next run tries again" % (label, pending))
        return
    entries = picked_best + picked_worst
    if not entries:
        run["items"].append("%s: no call became a lead, and no Not Interested or relative call held a conversation to grade."
                            % (label[0].upper() + label[1:]))
        nh._set_day(person["name"], key, True, "nothing_graded")
        return
    heads, whys = {}, {}
    for i, e in enumerate(picked_best, 1):
        heads[e["call"]["call"]] = "Best call %d" % i
        whys[e["call"]["call"]] = why_line(e["call"])
    for i, e in enumerate(picked_worst, 1):
        heads[e["call"]["call"]] = "Worst call %d" % i
        whys[e["call"]["call"]] = why_line(e["call"])
    graded_all = sum(1 for r in nh._rows(person["name"], key).values() if r["status"] == "graded")
    summary = ["%d answered call%s of 30 seconds or more this week." % (len(calls), "" if len(calls) == 1 else "s"),
               "%d became a lead, %d %s a missed lead, %d ended Not Interested or with a relative." % (
                   counts["best"], counts["missed"], "was" if counts["missed"] == 1 else "were", counts["pool"])]
    if len(picked_best) < wk["best"]:
        summary.append("Only %d best call%s this week: no other call became a lead." % (
            len(picked_best), "" if len(picked_best) == 1 else "s"))
    summary.append("%d call%s graded to pick these." % (graded_all, "" if graded_all == 1 else "s"))
    week = {"key": key, "monday": monday, "heads": heads, "whys": whys, "summary": summary, "tz": tz,
            "title": "%s, here are your best and worst calls for the week of %s." % (person["first"], nh._day_label(monday)),
            "pdf_title": "%s: best and worst calls, week of %s" % (person["name"], nh._day_label(monday))}
    run["staged"].append(nh._stage_notes(ctx, run, person, monday, 0, cfg, entries, week=week))

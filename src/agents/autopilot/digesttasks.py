"""Overdue tasks per person, for the morning digest (Stonebridge, Jeff 2026-12-08).

The account's task presets ("0. Overdue Tasks", "0. Call New Lead Tasks") filter on tasks assigned
to "me", and the records search ignores every per-person task filter (any_assigned_to with Diego,
Jeff or a made-up id all returned the same 149 on 2026-12-08). So the digest reads the task list
itself (GET /api/internal/task/, paged) and counts, for each person, the open tasks past their due
time, and of those the ones titled like a preset's title filter.

Settings on the digest stage:
    task_lines:
      - {label: "Overdue tasks"}                          # every open task past due
      - {label: "Call New Lead overdue", title: "Call New Lead"}
    task_pages: 10                                        # 100 tasks a page

It reads only. A person is named from the task's own assignee; a task given to a role is counted
under the role.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from . import accountchecks
from . import leadroutes as routes


def _late(t: dict, now: datetime, tz: str) -> datetime | None:
    """The task's due time when it is open and past due, else None. An all-day task is late from
    the day after its date (local), the way the app shows it."""
    if t.get("completed") or (t.get("event_type") or "task") != "task":
        return None
    due = routes.parse_dt(t.get("due_date"))
    if due is None:
        return None
    if t.get("all_day"):
        z = ZoneInfo(tz)
        return due if due.astimezone(z).date() < now.astimezone(z).date() else None
    return due if due < now else None


def count_late(tasks: list[dict], now: datetime, tz: str, title: str = "") -> dict:
    """{first name: (count, oldest due)} for the open, past-due tasks (title match is exact,
    case and spacing ignored, when a title is given)."""
    want = " ".join(title.lower().split())
    out: dict = defaultdict(lambda: [0, None])
    for t in tasks:
        if not isinstance(t, dict):
            continue
        if want and " ".join(str(t.get("title") or "").lower().split()) != want:
            continue
        due = _late(t, now, tz)
        if due is None:
            continue
        _, name = accountchecks.holder_of(t, {})
        h = out[name or "nobody"]
        h[0] += 1
        h[1] = due if h[1] is None or due < h[1] else h[1]
    return {k: (v[0], v[1]) for k, v in out.items()}


def _day(d: datetime) -> str:
    return "%s %d" % (d.strftime("%b"), d.day)


def lines(ctx, tasks: list[dict] | None = None) -> list[str]:
    st = ctx.stage
    specs = st.get("task_lines") or []
    if not specs:
        return []
    now = ctx.now if ctx.now.tzinfo else ctx.now.replace(tzinfo=timezone.utc)
    tz = getattr(ctx.policy, "tz", "America/Chicago")
    complete = True
    if tasks is None:
        tasks, _, complete = accountchecks.task_listing(ctx, int(st.get("task_pages") or 10))
    z = ZoneInfo(tz)
    out = []
    for spec in specs:
        got = count_late(tasks, now, tz, str(spec.get("title") or ""))
        label = str(spec.get("label") or spec.get("title") or "Overdue tasks")
        if not got:
            out.append("%s: none" % label)
            continue
        parts = ["%s %d (oldest due %s)" % (name, n, _day(oldest.astimezone(z)) if oldest else "?")
                 for name, (n, oldest) in sorted(got.items(), key=lambda kv: -kv[1][0])]
        out.append("%s: %s" % (label, ", ".join(parts)))
    if not complete:
        out.append("(task list only partly read; counts may be low)")
    return out

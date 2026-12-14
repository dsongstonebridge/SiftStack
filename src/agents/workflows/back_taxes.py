"""back_taxes: the county back taxes on one house, asked for by a person (Jeff 2026-12-14).

The same check the lead_encumbrances stage ran on its own every 30 minutes (Tulsa County Treasurer
bills, the Assessor pinning the parcel, one 2Captcha solve to pass the Treasurer's robot check), now
on request only: one house per ask, and Russell tells the person what it costs and waits for a yes
before it runs (roster `ask_first`). The result is one "Back taxes check" note on the PROPERTY
message board, the note the stage wrote.

It acts (spends and posts) on a live box, or on a free box when AGENTS_LIVE_WORKFLOWS names it.
Anywhere else it reads the record and says what it would check, and never calls the Treasurer,
so a dry run costs nothing.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from .. import config, store

STAGE = "lead_encumbrances"


def run(task: dict, crm=None, pol=None, now: datetime | None = None) -> dict:
    from ..autopilot import encumbrance, stages
    from ..autopilot import policy as policy_mod
    record = task.get("record_uuid") or ""
    if not record:
        return {"ok": False, "say": "Name the house (its street line or record) for the back taxes check."}
    pol = pol or policy_mod.load()
    if pol is None:
        return {"ok": False, "say": "This install has no team/autopilot.yaml, so the back taxes check is not set up."}
    st = pol.stage(STAGE)
    if crm is None:
        from ..autopilot.crm import CRM
        crm = CRM()
    live = config.task_live(task)
    out = stages.Summary(stage=st.id, kind=st.kind, owner=st.owner, mode=st.mode, live=live)
    ctx = stages.Ctx(policy=pol, stage=st, crm=crm, run_id=uuid.uuid4().hex[:12],
                     now=now or datetime.now(timezone.utc), live=live, out=out, task_id=int(task.get("id") or 0))
    res = encumbrance.check_one(ctx, record, call_county=live)
    res["live"] = live
    res["usd"] = round(out.usd, 4)
    return res


def render(task: dict, result: dict) -> str:
    r = result or {}
    head = ":receipt: *Back taxes: %s*  (%s)" % (r.get("street") or task.get("subject") or "this house",
                                                 "live" if r.get("live") else "dry run")
    lines = [head, r.get("say") or "No result."]
    if r.get("live") and r.get("ran"):
        lines.append("Cost: $%.4f (captcha solves to pass the Treasurer's robot check)." % float(r.get("usd") or 0))
    return "\n".join(lines)

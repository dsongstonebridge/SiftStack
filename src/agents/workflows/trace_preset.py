"""trace_preset: skip trace and Trestle score every traceable record in one named filter (Jeff 2026-12-29).

Dylan's workflow (team/roster.yaml). Jeff: "skip trace the records in P1 needs skipped, then Trestle
score them, then write it all to the CRM." Dylan's only trace path was the Monday/Thursday refill, which
picks its own 30 by a rule, so a plain ask for the whole filter had no answer and the work drifted to
Jodee's retrace tool, which spends the moment it runs.

What it does, in order:
  1. Reads the records in the named filter (that filter's records only, never the whole account).
  2. Leaves out what the refill leaves out: already traced, on the MLS, sold in the last 3 years, held by
     the suppression gate. Plus company or trust owners (they go to the principal finder, not a person
     trace). It does NOT apply the refill's SiftMap-feeder rule: that is a refill rule, not part of this ask.
  3. Stages the rest as a batch of kind "refill" and quotes the count and the cost. NOTHING is spent here.
  4. A person on AGENTS_RELEASERS answers "yes" (or "release batch N" then "confirm N"). That release is
     the existing one (autopilot.refill.release): Jeff's one pipeline, dry run first, then --commit, then
     every record read back. A model never releases.

Foreclosure filters are refused: those go through Jeff's daily foreclosure command (Owner Alive gate,
co-borrowers, value spread), never through here.

Staging writes one row in the box's own database and nothing to DataSift, so it runs the same live or dry.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from .. import store

STAGE = "dylan_refill"


def _find_title(crm, asked: str) -> str | None:
    """The account's exact preset title for what was typed (case and spacing ignored)."""
    want = " ".join(str(asked or "").lower().split())
    for title in crm.presets():
        if " ".join(str(title).lower().split()) == want:
            return title
    return None


def run(task: dict, crm=None, pol=None, now: datetime | None = None) -> dict:
    from ..autopilot import ledger, refill, stages
    from ..autopilot import policy as policy_mod
    from ..autopilot.callscreen import _is_entity
    from skip_trace_agent import already_traced  # noqa: PLC0415

    asked = str((store.payload_of(task).get("inputs") or {}).get("preset") or task.get("subject") or "").strip()
    if not asked:
        return {"ok": False, "say": "Tell me which filter to trace, for example P1- 00 Needs Skipped."}
    if "foreclos" in asked.lower():
        return {"ok": False, "say": "Foreclosure filters go through the daily foreclosure command (Owner Alive, "
                                    "co-borrowers, value spread), not through here. Nothing was staged."}
    pol = pol or policy_mod.load()
    st = pol.stage(STAGE) if pol is not None else None
    if st is None:
        return {"ok": False, "say": "This install has no team/autopilot.yaml refill stage, so this is not set up."}
    if crm is None:
        from ..autopilot.crm import CRM
        crm = CRM()
    title = _find_title(crm, asked)
    if title is None:
        return {"ok": False, "say": "I can't find a filter titled %r in the account. Nothing was staged." % asked}
    now = now or datetime.now(timezone.utc)
    out = stages.Summary(stage=st.id, kind=st.kind, owner=st.owner, mode=st.mode, live=False)
    ctx = stages.Ctx(policy=pol, stage=st, crm=crm, run_id=uuid.uuid4().hex[:12], now=now, live=False, out=out,
                     task_id=int(task.get("id") or 0))
    rows = refill.preset_rows(ctx, title)
    ready, held = [], []
    for r in rows:
        u = r.get("uuid")
        if not u:
            continue
        rec = crm.record(u)
        street, city = refill._street(rec)
        owner = rec.get("owner") or {}
        item = {"record_uuid": u, "street": street, "city": city, "preset": title,
                "first": str(owner.get("first_name") or "").strip(), "last": str(owner.get("last_name") or "").strip(),
                "dataflik_id": str(rec.get("dataflik_id") or "")}
        if already_traced(rec):
            held.append({**item, "why": "already traced"})
        elif refill._sold_or_listed(rec, now):
            held.append({**item, "why": refill._sold_or_listed(rec, now)})
        elif _is_entity(owner):
            held.append({**item, "why": "a company or trust owns it (goes to the principal finder)"})
        elif not ctx.passes(rec, "trace"):
            held.append({**item, "why": "held by the suppression gate"})
        else:
            ready.append(item)
    res = {"ok": True, "preset": title, "in_filter": len(rows), "held": [{"street": h["street"], "city": h["city"],
                                                                         "why": h["why"]} for h in held]}
    if not ready:
        res["count"] = 0
        res["say"] = "Nothing in %s is left to trace." % title
        return res
    usd = refill._usd(len(ready), st, refill.load_history())
    items = [{k: it[k] for k in ("record_uuid", "street", "city", "first", "last", "preset", "dataflik_id")}
             for it in ready]
    res.update({"count": len(ready), "usd": usd, "batch": ledger.batch_create(st.id, refill.KIND, items, usd)})
    return res


def render(task: dict, result: dict) -> str:
    r = result or {}
    if not r.get("ok") or not r.get("count"):
        return r.get("say") or "No result."
    lines = [":mag: *%s: trace and Trestle score %d record(s) for about $%.2f* (Tracerfy + Trestle; the DataSift "
             "trace is free). %d record(s) are in the filter." % (r["preset"], r["count"], r["usd"], r["in_filter"])]
    if r.get("held"):
        lines.append("Left out (%d):" % len(r["held"]))
        lines += ["  - %s%s: %s" % (h["street"] or "(no street)", (", " + h["city"]) if h.get("city") else "", h["why"])
                  for h in r["held"]]
    lines.append("Nothing is spent yet. To run it now, reply *yes* right here. *release batch %d* then *confirm %d* "
                 "works too. Anything else = no." % (r["batch"], r["batch"]))
    return "\n".join(lines)

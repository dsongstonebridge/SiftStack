"""Retire a text wording carriers keep blocking as spam, and propose a replacement (Jeff, 2026-12-16).

Jeff 2026-12-11 (touch 2 "I reached out the other day..." blocked 11 of 34): retire it automatically "when we
build Quinn". 2026-12-16: build it, and in Quinn's post "propose a new text touch wording using the text touch
builder to replace the one we're retiring based off what's working and not working on other text touches."

THE RULE. A wording still in the touch lists is retired when, over the last 7 days, carriers blocked it as spam
(30007) at least 3 times AND on at least 20% of its sends. Retired = its exact template goes on the
"retired_wordings" list in the agent's database; touches.render() skips it from the next text on. No code change,
nothing re-sent. A wording Jeff is watching by hand (delivery.WATCHED_WORDINGS) is left to him. The last wording
of a list is never retired, so a touch never runs out of copy.

THE PROPOSAL. One new wording for the same list, written by Claude to the text-touch-builder recipe
(skills/text-touch-builder/references/message-recipe.md), given each wording's last 30 days (sent, blocked as
spam, replied) so it can lean on what works. It is checked with the skill's own human-voice rules before it is
posted. It is ONLY a proposal: nothing sends it until Jeff says yes and it is added to the lists.
One model call per retirement (rare). No key (SMS_AGENT_PROPOSAL_API_KEY) = the post says so, no proposal.
"""
from __future__ import annotations

import json
import logging
import os
import re
from collections import defaultdict
from datetime import datetime, timedelta, timezone

from . import config, store
from .knowledge import touches


def _ops_name() -> str:
    """Who posts for texting on the box (Jeff 2026-12-16: Quinn became Micah); the box sets the name."""
    return (os.environ.get("SMS_AGENT_QUINN_USERNAME") or "Micah").strip() or "Micah"

log = logging.getLogger(__name__)

MIN_BLOCKS = 3
MIN_SHARE = 0.20
DAYS = 7
STATS_DAYS = 30
REPLY_HOURS = 72
META = "retired_wordings"
PLACEHOLDERS = {"first", "addr", "city", "sender"}
JOBS = {1: "identity check only: is this your property?", 2: "the drip: not sure my first text went through",
        3: "the soft ask: ever thought about selling? offer a quick call", 4: "the breakup: last text, warm goodbye"}


def _label(touch_no: int, template: str) -> str:
    return f"touch {touch_no}: \"{template[:70]}...\""


def groups() -> list[dict]:
    """Every touch 1-4 list: owner/heir, with or without a first name."""
    out = []
    for kind, pools in (("owner", touches.POOLS), ("heir", getattr(touches, "HEIR_POOLS", []))):
        for i, (named, noname) in enumerate(pools, start=1):
            out.append({"touch": i, "kind": kind, "named": True, "pool": list(named)})
            out.append({"touch": i, "kind": kind, "named": False, "pool": list(noname)})
    return out


def label_index() -> dict[str, tuple[str, dict]]:
    """delivery.wording_of label -> (template, its list). Same label rule as delivery._templates."""
    out = {}
    for g in groups():
        for t in g["pool"]:
            out.setdefault(_label(g["touch"], t), (t, g))
    return out


def retired() -> list[dict]:
    try:
        return [x for x in json.loads(store.get_meta(META) or "[]") if isinstance(x, dict)]
    except ValueError:
        return []


def _since(days: int, now: datetime) -> str:
    return (now - timedelta(days=days)).astimezone(timezone.utc).isoformat()


def stats(days: int, now: datetime) -> dict[str, dict]:
    """Per wording label: sent, blocked as spam, replied (an inbound text within 72 hours of the send)."""
    from . import delivery
    since = _since(days, now)
    with store.tx() as c:
        sent = c.execute("SELECT phone, body, sent_at FROM outbox WHERE status='sent' AND sent_at>=?",
                         (since,)).fetchall()
        inbound = c.execute("SELECT phone, created_at FROM messages WHERE direction='in' AND created_at>=?",
                            (since,)).fetchall()
        blocks = c.execute("SELECT wording, count(*) FROM delivery_failures WHERE code=? AND seen_at>=? "
                           "GROUP BY wording", (delivery.SPAM_CODE, since)).fetchall()
    replies = defaultdict(list)
    for r in inbound:
        replies[store.clean_phone(r[0])].append(str(r[1]))
    out: dict[str, dict] = defaultdict(lambda: {"sent": 0, "blocked": 0, "replied": 0})
    for phone, body, at in sent:
        lab = delivery.wording_of(body)
        out[lab]["sent"] += 1
        try:
            t0 = datetime.fromisoformat(str(at).replace("Z", "+00:00"))
        except ValueError:
            continue
        t1 = (t0 + timedelta(hours=REPLY_HOURS)).isoformat()
        if any(str(at) < x <= t1 for x in replies.get(store.clean_phone(phone), [])):
            out[lab]["replied"] += 1
    for lab, n in blocks:
        out[lab]["blocked"] += int(n)
    return dict(out)


def due(now: datetime) -> list[dict]:
    """Wordings that meet the rule now and may be retired (never the last live one of its list)."""
    from . import delivery
    idx = label_index()
    gone = {x.get("template") for x in retired()}
    st = stats(DAYS, now)
    out = []
    for lab, s in st.items():
        if lab not in idx or lab in delivery.WATCHED_WORDINGS:
            continue
        template, g = idx[lab]
        if template in gone or s["blocked"] < MIN_BLOCKS:
            continue
        # smrtPhone also reports blocks on texts typed by hand (not in the outbox): never over 100%.
        share = s["blocked"] / max(1, s["sent"], s["blocked"])
        s = {**s, "sent": max(s["sent"], s["blocked"])}
        if share < MIN_SHARE:
            continue
        left = [t for t in g["pool"] if t not in gone and t != template]
        if not left:
            log.warning("wording meets the retire rule but is the last of its list, kept: %s", lab)
            continue
        out.append({"template": template, "label": lab, "touch": g["touch"], "kind": g["kind"],
                    "named": g["named"], "blocked": s["blocked"], "sent": s["sent"], "share": round(share, 2),
                    "left": len(left), "at": now.astimezone(timezone.utc).isoformat(timespec="seconds")})
    return out


# ---------------------------------------------------------------- the proposal
def _recipe() -> str:
    for p in (config.ROOT / "skills" / "text-touch-builder" / "references" / "message-recipe.md",):
        try:
            return p.read_text(encoding="utf-8")[:9000]
        except OSError:
            pass
    return ""


def voice_problems(text: str) -> list[str]:
    """The text-touch-builder's own human-voice check (scripts/build_text_touches.py), plus the merge fields."""
    probs = []
    try:
        import importlib.util
        path = config.ROOT / "skills" / "text-touch-builder" / "scripts" / "build_text_touches.py"
        spec = importlib.util.spec_from_file_location("ttb_check", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)  # type: ignore[union-attr]
        probs += mod.human_voice_problems(text)
    except Exception:  # noqa: BLE001  (the skill not shipped: the basic checks below still run)
        if re.search(r"[—–;]", text):
            probs.append("dash or semicolon")
    used = set(re.findall(r"\{([a-z]+)\}", text))
    if used - PLACEHOLDERS:
        probs.append("unknown merge field(s): %s" % ", ".join(sorted(used - PLACEHOLDERS)))
    if "{sender}" not in text:
        probs.append("no sender name (touch 3 without one was blocked 2 of 2, 2026-10-12)")
    sample = text.format(first="Margaret", addr="12345 E 21st Pl", city="Broken Arrow", sender="Diego") \
        if not (used - PLACEHOLDERS) else text
    if len(sample) > 320:
        probs.append("over 320 characters")
    if re.search(r"https?://|www\.", text):
        probs.append("link")
    return probs


def _table(st: dict[str, dict], touch: int) -> str:
    rows = []
    for lab, s in sorted(st.items(), key=lambda kv: -kv[1]["sent"]):
        if lab.startswith("other:") or s["sent"] < 3:
            continue
        rows.append("%s | sent %d | blocked as spam %d | replied %d (%d%%)" % (
            lab, s["sent"], s["blocked"], s["replied"], round(100 * s["replied"] / max(1, s["sent"]))))
    return "\n".join(rows[:40])


def _ask(system: str, user: str) -> str:
    key = os.getenv("SMS_AGENT_PROPOSAL_API_KEY", "").strip()
    if not key:
        raise RuntimeError("no AI key on this machine")
    import anthropic
    client = anthropic.Anthropic(api_key=key)
    msg = client.messages.create(model=os.getenv("SMS_AGENT_PROPOSAL_MODEL", "claude-sonnet-5-5"), max_tokens=1200,
                                 system=system, messages=[{"role": "user", "content": user}])
    return "".join(getattr(b, "text", "") for b in msg.content)


def propose(item: dict, now: datetime, ask=None) -> tuple[str, str]:
    """(wording, why) or ("", reason it could not)."""
    g_pool = [g for g in groups() if g["touch"] == item["touch"] and g["kind"] == item["kind"]
              and g["named"] == item["named"]][0]["pool"]
    gone = {x.get("template") for x in retired()} | {item["template"]}
    live = [t for t in g_pool if t not in gone]
    st = stats(STATS_DAYS, now)
    system = ("You write one replacement SMS wording for a real-estate investor's text touch sequence, following "
              "the text-touch-builder recipe below exactly. Reply with JSON only: "
              '{"wording": "...", "why": "one plain sentence"}.\n\n' + _recipe())
    user = "\n".join([
        "Touch %d (%s), %s, %s." % (item["touch"], JOBS.get(item["touch"], ""),
                                    "to the owner" if item["kind"] == "owner" else "to a relative or heir",
                                    "we know their first name" if item["named"] else "we do NOT know their first name"),
        "RETIRED (carriers blocked it as spam %d of %d sends in 7 days): %s" % (item["blocked"], item["sent"],
                                                                                 item["template"]),
        "", "Still in use for this same list (do not copy them, write something different):",
        *["- " + t for t in live],
        "", "Results of every wording, last %d days (what works and what does not):" % STATS_DAYS,
        _table(st, item["touch"]) or "(not enough sends yet)",
        "", "Rules for the template: merge fields only {first} {addr} {city} {sender} in curly braces. "
        + ("Use {first}." if item["named"] else "Never use {first}.")
        + " Always sign with {sender}. Under 160 characters if you can, 320 at most. No links, no prices, no list"
          " names (foreclosure, probate, tax). End with an easy question. Do not reuse the retired wording's"
          " phrasing: carriers flagged its content."])
    last = ""
    for _ in range(2):
        try:
            raw = (ask or _ask)(system, user + (("\n\nYour last try had these problems, fix them: " + last) if last else ""))
        except Exception as exc:  # noqa: BLE001
            return "", "no proposal: %s" % str(exc)[:120]
        m = re.search(r"\{.*\}", raw, re.S)
        try:
            got = json.loads(m.group(0)) if m else {}
        except ValueError:
            got = {}
        w, why = str(got.get("wording") or "").strip(), str(got.get("why") or "").strip()
        if not item["named"] and "{first}" in w:
            last = "used {first} on the no-name list"
            continue
        probs = voice_problems(w) if w else ["empty"]
        if not probs:
            return w, why
        last = "; ".join(probs)
    return "", "no clean proposal after 2 tries (%s)" % last


# ---------------------------------------------------------------- the run
def run(now: datetime | None = None, ask=None, post=None) -> list[dict]:
    """Retire what meets the rule, then post each one with its proposal. Never raises."""
    now = now or datetime.now(timezone.utc)
    try:
        new = due(now)
    except Exception as exc:  # noqa: BLE001
        log.warning("wording retire check failed: %s", exc)
        return []
    if not new:
        return []
    have = retired()
    store.set_meta(META, json.dumps(have + new))
    touches._RETIRED_CACHE[0] = 0.0          # this process picks it up on the next text
    from . import escalate
    for it in new:
        wording, why = propose(it, now, ask=ask)
        it["proposal"], it["proposal_why"] = wording, why
        who = ("owner" if it["kind"] == "owner" else "heir") + (", with first name" if it["named"] else ", no name")
        lines = ["Touch %d (%s): \"%s\"" % (it["touch"], who, it["template"]),
                 "Blocked as spam on %d of %d sends (%d%%) in the last %d days. It is out of the rotation now; "
                 "touch %d keeps using the other %d wording(s) on this list." % (
                     it["blocked"], it["sent"], round(100 * it["share"]), DAYS, it["touch"], it["left"])]
        if wording:
            lines += ["*Proposed replacement* (text-touch-builder rules; NOT in use until Jeff says yes):",
                      "\"%s\"" % wording]
            if why:
                lines.append("Why: " + why)
        else:
            lines.append("No replacement proposed: " + why)
        (post or escalate.alert)(_ops_name() + ": retired a text wording carriers keep blocking", "\n".join(lines),
                                 kind="delivery")
    store.set_meta(META, json.dumps(have + new))
    return new

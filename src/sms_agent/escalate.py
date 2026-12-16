"""Prospector handoff.

Posts to the Slack (or Discord) channel the prospectors watch. Self-contained
rather than importing src/slack_notifier.py so the receiver can be deployed on
its own without the rest of the repo.

A note on the ceiling here: an incoming webhook can only post a message. If you
want the prospector to hit "I've got this" / "not a lead" / "wrong number" from
the channel and have that write back to the CRM, that needs a real Slack app
with interactive components, not a webhook URL. This module is deliberately
shaped so that upgrade is a swap of `_post`, not a rewrite.
"""
from __future__ import annotations

import json
import logging
from typing import Optional

import requests

from . import config, store

log = logging.getLogger(__name__)

# The only alert kinds allowed to reach the channel. A live seller, and the
# daily campaign summary that was explicitly asked for. Everything else is
# bookkeeping and belongs in the digest.
ALWAYS_POST = {"handoff", "campaign", "sensitive", "delivery"}  # delivery: Jeff 2026-10-09

RECORD_URL = "https://app.reisift.io/records/properties/{uuid}/details"


def _is_discord(url: str) -> bool:
    return "discord.com" in (url or "")


def _post_as_quinn(text: str, blocks: Optional[list] = None) -> bool:
    """Jeff 2026-12-16: Quinn owns texting, so on the Stonebridge box these posts go to #quinn-ops under
    Quinn's name and picture (set only by the box in live mode). Any failure returns False and the
    webhook below is used, so an alert is never lost."""
    import os
    tok = os.getenv("SMS_AGENT_QUINN_BOT_TOKEN", "").strip()
    ch = os.getenv("SMS_AGENT_QUINN_CHANNEL", "").strip()
    if not (tok and ch):
        return False
    body: dict = {"channel": ch, "text": text, "unfurl_links": False}
    if blocks:
        body["blocks"] = blocks
    for k in ("username", "icon_url"):
        v = os.getenv("SMS_AGENT_QUINN_" + k.upper(), "").strip()
        if v:
            body[k] = v
    try:
        r = requests.post("https://slack.com/api/chat.postMessage", json=body, timeout=15,
                          headers={"Authorization": "Bearer " + tok})
        ans = r.json()
    except (requests.RequestException, ValueError) as exc:
        log.warning("post as Quinn failed (%s); using the webhook", exc)
        return False
    if ans.get("ok"):
        return True
    log.warning("post as Quinn refused (%s); using the webhook", ans.get("error"))
    return False


def _post(text: str, blocks: Optional[list] = None,
          program: str = "") -> bool:
    # program "realtor" (the realtor blast, Jeff 2026-12-16: "sms channel is fine") skips the bot and
    # goes to the #SMS webhook below.
    if program not in ("buyer", "dispo", "realtor") and _post_as_quinn(text, blocks):
        return True
    if program in ("buyer", "dispo"):
        url = (config.DISPO_SLACK_WEBHOOK_URL
               or config.SLACK_WEBHOOK_URL)
        if not config.DISPO_SLACK_WEBHOOK_URL and url:
            log.warning("no SMS_AGENT_DISPO_SLACK_WEBHOOK; posting dispo traffic to the SELLER channel")
    else:
        url = config.SLACK_WEBHOOK_URL
    if not url:
        log.warning("no SMS_AGENT_SLACK_WEBHOOK configured; escalation not delivered")
        return False
    payload: dict = {"text": text}
    if blocks and not _is_discord(url):
        payload["blocks"] = blocks
    try:
        resp = requests.post(
            url,
            data=json.dumps(payload),
            headers={"Content-Type": "application/json"},
            timeout=15,
        )
    except requests.RequestException as exc:
        log.warning("escalation post failed: %s", exc)
        return False
    if resp.status_code >= 300:
        log.warning("escalation post failed: HTTP %s %s", resp.status_code, resp.text[:160])
        return False
    return True


def _linked(where: str, record_uuid: str) -> str:
    """The address as a link to the record (Jeff 2026-12-16: "when they mention the address it's in
    blue and I can just click it"). Slack only; Discord and a missing uuid keep the plain address,
    and then the bare record link stays on its own line as before."""
    if not (where and record_uuid) or _is_discord(config.SLACK_WEBHOOK_URL):
        return where
    return "<%s|%s>" % (RECORD_URL.format(uuid=record_uuid), where.replace("|", "/").replace("<", "").replace(">", ""))


def _fmt_phone(p: str) -> str:
    d = store.clean_phone(p)
    return f"({d[:3]}) {d[3:6]}-{d[6:]}" if len(d) == 10 else p


def hot_lead(
    phone: str,
    inbound: str,
    intent: str,
    context: Optional[dict] = None,
    thread: Optional[list[dict]] = None,
    record_uuid: str = "",
    note: str = "",
    program: str = "",
) -> bool:
    """The one that matters: a positive response needs a human on it now."""
    ctx = context or {}
    who = ctx.get("owner_first") or "Unknown owner"
    where = ", ".join(x for x in (ctx.get("street"), ctx.get("city"), ctx.get("state")) if x)

    mention = config.handoff_mention()
    lines = [
        f"{mention}*{config.HANDOFF_NAME}: yours. Call within 5 minutes.*",
        f"*Positive SMS reply - {who}*",
        f"{_fmt_phone(phone)}" + (f"  {_linked(where, record_uuid)}" if where else ""),
        f"> {inbound.strip()[:400]}",
    ]
    detail = []
    for key, label in (
        ("beds", "bd"),
        ("baths", "ba"),
        ("sqft", "sqft"),
        ("year_built", "built"),
    ):
        if ctx.get(key):
            detail.append(f"{ctx[key]} {label}")
    if ctx.get("vacant"):
        detail.append("vacant")
    if detail:
        lines.append(", ".join(detail))
    lines.append(f"Read: *{intent}*" + (f" - {note}" if note else ""))
    if record_uuid and _linked(where, record_uuid) == where:
        lines.append(RECORD_URL.format(uuid=record_uuid))

    text = "\n".join(lines)
    blocks = [
        {"type": "section", "text": {"type": "mrkdwn", "text": text}},
    ]
    if thread:
        convo = "\n".join(
            f"{'them' if m.get('direction') == 'in' else 'us'}: {m.get('body', '')}"
            for m in thread[-6:]
        )
        blocks.append(
            {"type": "context", "elements": [{"type": "mrkdwn", "text": f"```{convo[:2500]}```"}]}
        )
    return _post(text, blocks, program=program)


# Unclear replies stop only the number that replied; the record's other numbers
# keep their touches until a person marks a number Correct (Jeff, 2026-10-07).
_REPLY_VERIFY = ("Can't tell yet if this is the owner. Verify it, and mark this "
                 "number Correct in DataSift if it is: that stops texts to the "
                 "record's other numbers. Until then they keep getting their texts. "
                 "This number gets no more automated texts; reply from the smrtPhone inbox.")

_REPLY_HEADLINE = {
    "INTERESTED": ("Positive reply. Call within 5 minutes. Number marked Correct; "
                   "texts to the record's other numbers are stopped."),
    "OWNER_CONFIRMED": ("Confirmed it's theirs. Number marked Correct; texts to the "
                        "record's other numbers are stopped. Reply from the smrtPhone inbox."),
    "NOT_INTERESTED": ("Not interested. Number marked Correct; texts to the record's "
                       "other numbers are stopped."),
    "OPT_OUT": ("Opted out. This number is suppressed and marked; do not text it. "
                "The record's other numbers keep their texts."),
    "WRONG_NUMBER": ("Says wrong number. This number is marked; no action needed. "
                     "The record's other numbers keep their texts."),
}


def reply_alert(phone: str, inbound: str, intent: str,
                context: Optional[dict] = None, record_uuid: str = "",
                repeat: bool = False) -> bool:
    """SMS_AGENT_STOP_ON_ANY_REPLY: every reply reaches a person, once.

    Deliberately plainer than hot_lead(): it claims nothing about selling,
    because "who is this?" is a reply too. The headline says what the agent
    already did so the reader knows what is left for them.
    """
    ctx = context or {}
    who = ctx.get("owner_first") or "Owner"
    where = ", ".join(x for x in (ctx.get("street"), ctx.get("city")) if x)
    mention = config.handoff_mention()
    headline = _REPLY_HEADLINE.get(intent, _REPLY_VERIFY)
    # Tier 2 Texter (touches 5-10) shares this engine; say which agent the
    # reply answered so it can be told apart from touches 1-4.
    touch = store.last_sent_touch(phone)
    if touch >= 5:
        headline = f"Replying to Tier 2 Texter, touch {touch}. " + headline
    if repeat:
        headline = "Another reply from this number. " + headline
    lines = [
        f"{mention}*{config.HANDOFF_NAME}: SMS reply - {who}*",
        f"{_fmt_phone(phone)}" + (f"  {_linked(where, record_uuid)}" if where else ""),
        f"> {inbound.strip()[:400]}",
        headline,
    ]
    if record_uuid and _linked(where, record_uuid) == where:
        lines.append(RECORD_URL.format(uuid=record_uuid))
    text = "\n".join(lines)
    return _post(text, [{"type": "section", "text": {"type": "mrkdwn", "text": text}}])


def draft_for_approval(
    phone: str,
    inbound: str,
    proposed: str,
    confidence: float,
    reason: str = "",
    record_uuid: str = "",
    blocked: Optional[list[str]] = None,
) -> bool:
    """Phase 3: every reply goes here before anything is sent."""
    lines = [
        f"*Draft reply - {_fmt_phone(phone)}* (confidence {confidence:.0%})",
        f"> them: {inbound.strip()[:300]}",
        f"> us:   {proposed.strip()[:300]}" if proposed else "> us:   (nothing proposed)",
    ]
    if reason:
        lines.append(f"_{reason}_")
    if blocked:
        lines.append(f":warning: blocked by validator: {', '.join(blocked)}")
    if record_uuid:
        lines.append(RECORD_URL.format(uuid=record_uuid))
    lines.append(f"Approve with: `python src/sms_agent/cli.py approve {store.clean_phone(phone)}`")
    text = "\n".join(lines)
    return _post(text, [{"type": "section", "text": {"type": "mrkdwn", "text": text}}])


def alert(title: str, detail: str = "", record_uuid: str = "",
          kind: str = "ops", program: str = "") -> bool:
    """Something a human should see that is not itself a lead.

    The channel is for interested parties (Ty, 2026-08-11). Opt-out bookkeeping
    was posting there and burying the only messages that matter: a prospector
    who scrolls past four housekeeping notes stops reading the fifth, and the
    fifth is the seller. Anything not on ALWAYS_POST is logged and left for the
    digest instead of being posted.

    `kind="campaign"` and `kind="handoff"` are the exceptions: one is the daily
    "here is what went out" that was explicitly asked for, the other is a live
    seller.
    """
    if config.SLACK_INTERESTED_ONLY and kind not in ALWAYS_POST:
        log.info("slack suppressed (%s): %s | %s", kind, title, detail[:200])
        store.set_meta(f"last_notice_{kind}", f"{title} :: {detail[:300]}")
        return True

    text = f"*{title}*" + (f"\n{detail}" if detail else "")
    if record_uuid:
        text += f"\n{RECORD_URL.format(uuid=record_uuid)}"
    return _post(text, [{"type": "section",
                         "text": {"type": "mrkdwn", "text": text}}],
                 program=program)


def unknown_number(phone: str, inbound: str) -> bool:
    """Somebody texted a pool number and we have no record for them.

    Worth surfacing rather than dropping: it is usually a reply from a second
    line on a record we already know, or a referral.
    """
    return alert(
        f"Inbound from an unmapped number - {_fmt_phone(phone)}",
        f"> {inbound.strip()[:400]}\n_No record mapped to this number; nothing was sent._",
    )

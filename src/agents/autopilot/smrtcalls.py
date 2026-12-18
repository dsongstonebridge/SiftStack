"""smrtPhone's own call transcripts, read instead of paying to transcribe (Jeff 2026-12-11).

smrtPhone already transcribes every recorded call. The lead manager's calls (Diego) and Jeff's are noted
from that transcript: their call control is solid, so there is nothing to coach and no reason to pay
OpenRouter for audio. A cold caller's calls still go through the Gemini transcriber.

Where it lives (found 2026-12-11 on the logs app's own JSON API, same login as the logs page):
  GET /api/v1/logs/segments?phone_number=+1XXXXXXXXXX&segment_type=inbound_call,outbound_call
      the calls with one number, newest first (phone_number is an exact filter; `search` is not)
  GET /api/v1/logs/segments/{id}
      one call; `transcript` is a list of {speaker, label ("Agent" / "Customer"), at ("m:ss"), text}.
      The list feed does NOT carry the transcript, only the detail does.
The CRM's call log carries smrtPhone's recording link (https://rec.smrtphone.io/RE<32 hex>.mp3), so the
call is matched by that recording id, never by time or by guess.

The login: the API key (X-Auth-smrtPhone) is refused on the logs routes (401). The logs need the web
session, so the box carries a copy of the PC's session cookies in the secret SMRTPHONE_COOKIES (a JSON
object of name -> value). Read only: this module makes GET requests and nothing else.

Every answer says what happened, so a failure is never read as "no call":
  ok         the transcript, labelled AGENT: / SELLER: so the lead notes checks read it like any other
  not_ready  smrtPhone has not listed the call or finished its transcript yet: try again later
  login      no session, an expired one, or a challenge page instead of JSON: say so out loud
  no_link    the CRM's call has no smrtPhone recording link to match on
  error      anything else (a timeout, a 5xx)
"""
from __future__ import annotations

import json
import os
import re

BASE = "https://phone.smrt.studio"
LIST_PATH = "/api/v1/logs/segments"
CALL_TYPES = "inbound_call,outbound_call"
TIMEOUT_S = 30
SID_RX = re.compile(r"RE[0-9a-f]{32}")
LABELS = {"agent": "AGENT", "customer": "SELLER"}

# Stand-in the selftest sets, so no test reaches smrtPhone. None = the real one.
LOOKUP = None       # (number, recording_url) -> a dict shaped like transcript()'s answer


def recording_sid(url: str) -> str:
    m = SID_RX.search(str(url or ""))
    return m.group(0) if m else ""


def e164(number: str) -> str:
    d = re.sub(r"\D", "", str(number or ""))[-10:]
    return ("+1" + d) if len(d) == 10 else ""


def to_text(lines: list) -> str:
    """smrtPhone's transcript lines as one labelled transcript, one turn a line, a speaker's run joined."""
    out: list[list[str]] = []
    for ln in lines or []:
        if not isinstance(ln, dict):
            continue
        text = " ".join(str(ln.get("text") or "").split())
        if not text:
            continue
        label = LABELS.get(str(ln.get("label") or "").strip().lower())
        if label is None:
            label = "AGENT" if str(ln.get("speaker")) == "0" else "SELLER"
        if out and out[-1][0] == label:
            out[-1][1] += " " + text
        else:
            out.append([label, text])
    return "\n".join("%s: %s" % (lab, txt) for lab, txt in out)


def _session():
    import requests
    raw = os.environ.get("SMRTPHONE_COOKIES", "").strip()
    if not raw:
        return None
    try:
        jar = json.loads(raw)
    except ValueError:
        return None
    if not isinstance(jar, dict) or not jar:
        return None
    s = requests.Session()
    s.cookies.update({str(k): str(v) for k, v in jar.items()})
    s.headers.update({"User-Agent": "Mozilla/5.0", "X-Requested-With": "XMLHttpRequest",
                      "Accept": "application/json, text/javascript, */*; q=0.01",
                      "Referer": BASE + "/phoneNumbers"})
    return s


def _get(s, path: str, params: dict | None = None) -> tuple[str, dict]:
    """(status, data). status: ok / login / error."""
    try:
        r = s.get(BASE + path, params=params or {}, timeout=TIMEOUT_S)
    except Exception as exc:  # noqa: BLE001
        return "error", {"why": "smrtPhone did not answer (%s)" % type(exc).__name__}
    if r.status_code in (401, 403):
        return "login", {"why": "smrtPhone refused the login (HTTP %d)" % r.status_code}
    if r.status_code != 200:
        return "error", {"why": "smrtPhone answered HTTP %d" % r.status_code}
    try:
        body = r.json()
    except ValueError:
        # A challenge or sign-in page comes back as HTML with a 200.
        return "login", {"why": "smrtPhone sent a web page instead of data (the login has likely expired)"}
    return "ok", (body.get("data") if isinstance(body, dict) else None) or {}


INBOUND = None      # selftest stand-in for inbound_calls: (number, since, until) -> its answer


def _when(v):
    from datetime import datetime
    try:
        return datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except ValueError:
        return None


def inbound_calls(number: str, since, until) -> dict:
    """The inbound calls from one number between two UTC times, from smrtPhone itself (Jeff 2026-12-18).
    The CRM's call log writes an inbound call at the ring, with no length, no person and no recording, so a
    new hire's 4-minute call back was invisible. smrtPhone keeps all three. Read only.
    {"status": ok | login | error, "calls": [{"id", "at", "seconds", "user_name", "recording", "status"}]}"""
    if INBOUND is not None:
        return INBOUND(number, since, until)
    phone = e164(number)
    if not phone:
        return {"status": "error", "why": "no phone number to look up", "calls": []}
    s = _session()
    if s is None:
        return {"status": "login", "why": "SMRTPHONE_COOKIES is not set on the box", "calls": []}
    status, data = _get(s, LIST_PATH, {"phone_number": phone, "segment_type": "inbound_call", "page": 1,
                                       "pageSize": 50, "order": "desc"})
    if status != "ok":
        return dict(data, status=status, calls=[])
    out = []
    for item in data.get("items") or []:
        at = _when(item.get("interaction_at"))
        if at is None or not (since <= at < until) or item.get("segment_type") != "inbound_call":
            continue
        st, d = _get(s, "%s/%s" % (LIST_PATH, item.get("id")))
        if st != "ok":
            return dict(d, status=st, calls=out)
        out.append({"id": str(item.get("id") or ""), "at": at, "seconds": int(d.get("duration") or 0),
                    "line": str(item.get("smrtphone_number") or d.get("smrtphone_number") or ""),
                    "user_name": str(d.get("user_name") or ""), "status": str(d.get("call_status") or ""),
                    "recording": str(d.get("recording_url") or next(iter(d.get("recording_urls") or []), "") or "")})
    return {"status": "ok", "calls": out}


def transcript(number: str, recording_url: str) -> dict:
    if LOOKUP is not None:
        return LOOKUP(number, recording_url)
    sid, phone = recording_sid(recording_url), e164(number)
    if not sid or not phone:
        return {"status": "no_link", "why": "the call has no smrtPhone recording link to match on"}
    s = _session()
    if s is None:
        return {"status": "login", "why": "SMRTPHONE_COOKIES is not set on the box"}
    status, data = _get(s, LIST_PATH, {"phone_number": phone, "segment_type": CALL_TYPES, "page": 1,
                                       "pageSize": 100, "order": "desc"})
    if status != "ok":
        return dict(data, status=status)
    seg = None
    for item in data.get("items") or []:
        urls = [str(item.get("recording_url") or "")] + [str(u) for u in (item.get("recording_urls") or [])]
        if item.get("recording_sid") == sid or any(sid in u for u in urls):
            seg = item
            break
    if seg is None:
        return {"status": "not_ready", "why": "smrtPhone does not list the call yet"}
    status, data = _get(s, "%s/%s" % (LIST_PATH, seg.get("id")))
    if status != "ok":
        return dict(data, status=status)
    text = to_text(data.get("transcript") or [])
    if not text:
        return {"status": "not_ready", "why": "smrtPhone has not finished the call's transcript"}
    return {"status": "ok", "text": text, "segment": str(seg.get("id") or ""), "caller": str(data.get("user_name") or "")}

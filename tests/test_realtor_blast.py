"""Offline: the realtor text blast (Jeff, 2026-12-16).

- A realtor's reply gets NO automatic answer and goes to Slack tagging Jeff, before any CRM lookup.
- A realtor's STOP is honored (suppressed + smrtPhone do-not-text).
- A seller's reply from an unknown number is handled exactly as before.
- The realtor number sits in its own pool: never a seller start, but a seller thread already on it
  keeps it.
- Nothing sends without Jeff's wording, over the daily cap, or to someone opted out.
"""
import csv
import json
import os
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

tmp = Path(tempfile.mkdtemp())
os.environ["SMS_AGENT_DB"] = str(tmp / "t.db")
os.environ["SMS_AGENT_DRY_RUN"] = "1"
os.environ["SMRTPHONE_NUMBERS"] = json.dumps({"Diego": ["+19180000001", "+19180000002"],
                                              "Realtor": ["+19189217981"]})
os.environ["SMS_AGENT_REALTOR_WORDINGS"] = str(tmp / "wordings.txt")
os.environ["SMS_AGENT_REALTOR_DAILY_CAP"] = "2"
os.environ["SMS_AGENT_REALTOR_GAP_MIN"] = "0"
os.environ["SMS_AGENT_REALTOR_GAP_MAX"] = "0"
os.environ["SMS_AGENT_REALTOR_SLACK_ID"] = "UJEFF"
os.environ["NUMBER_HEALTH_CHECK"] = "0"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from sms_agent import (classify, config, crm, engine, escalate, realtor_blast,  # noqa: E402
                       sender_pool, smrtphone, store)

FAILS = []


def check(name, ok):
    print(("PASS " if ok else "FAIL ") + name)
    if not ok:
        FAILS.append(name)


POSTS, CRM_LOOKUPS, DNT = [], [], []
escalate._post = lambda text, blocks=None, program="": POSTS.append(text) or True
escalate.alert = lambda *a, **k: True
crm.find_records_by_phone = lambda phone: CRM_LOOKUPS.append(phone) or []
smrtphone.add_to_dnt = lambda phone: DNT.append(phone) or (True, "")
sender_pool.within_quiet_hours = lambda phone, at=None: True
REALTOR_NUM = "+19189217981"

realtor_blast.init()

# ---------------------------------------------------------------- pools
check("seller pool has no realtor number", REALTOR_NUM not in sender_pool.pool("Diego"))
check("unbound fallback has no realtor number", REALTOR_NUM not in sender_pool.pool(""))
check("unknown caller fallback has no realtor number", REALTOR_NUM not in sender_pool.pool("Nobody"))
store.ensure_conversation("9185550100", from_number=REALTOR_NUM)
check("a seller thread already on the realtor number keeps it",
      sender_pool.assign("9185550100", "Diego") == REALTOR_NUM)
check("realtor_number() finds the Realtor pool", realtor_blast.realtor_number() == REALTOR_NUM)

# ---------------------------------------------------------------- load
sheet = tmp / "list.csv"
with open(sheet, "w", newline="", encoding="utf-8") as f:
    w = csv.writer(f)
    w.writerow(["Send", "Send day", "Brokerage", "Agent", "License", "Phone", "Phone label", "Source"])
    w.writerow(["Yes", 1, "Platinum Realty", "Tracy Dunbar", "1", "(918) 555-0001", "mobile", "x"])
    w.writerow(["Yes", 1, "Epique Realty", "Robin Wilson", "2", "918-555-0002", "", "x"])
    w.writerow(["Yes", 1, "eXp Realty", "Heather Vest", "3", "9185550003", "mobile", "x"])
    w.writerow(["No", 1, "eXp Realty", "Office Line", "4", "9185550004", "office", "x"])
    w.writerow(["Yes", 2, "Fathom Realty", "Day Two", "5", "9185550005", "mobile", "x"])
r = realtor_blast.load(sheet)
check("load: 4 on the send list, the No row left out", r["added"] == 4 and r["not_on_send_list"] == 1)
check("load again changes nothing", realtor_blast.load(sheet)["added"] == 0)

# ---------------------------------------------------------------- wording gate
rows, probs = realtor_blast.plan(1)
check("no wordings file: a problem, so nothing can send", any("no wordings" in p for p in probs))
check("send refuses with no wordings", realtor_blast.send(1, confirm=True)["sent"] == 0)
(tmp / "wordings.txt").write_text("Hi {first}, [JEFF WRITES THIS]\n", encoding="utf-8")
check("placeholder blocks sending", any("placeholder" in p for p in realtor_blast.plan(1)[1]))
(tmp / "wordings.txt").write_text("Hi {first}, test one.\n---\nHey {first}, test two.\n", encoding="utf-8")
rows, probs = realtor_blast.plan(1)
check("wordings ok: no problems", probs == [])
go = [r for r in rows if not r.get("skip")]
check("cap 2: two go today, one rolls", len(go) == 2 and sum(1 for r in rows if r.get("skip")) == 1)
check("day 2 row not due on day 1", all(r["agent"] != "Day Two" for r in rows))
check("first name filled in", go[0]["text"].startswith(("Hi Tracy", "Hey Tracy")))
check("wordings rotate", {r["wording"] for r in go} == {1, 2})

store.suppress("9185550001", "opt_out")
rows, _ = realtor_blast.plan(1)
check("opted-out agent is skipped", any(r["phone"] == "9185550001" and "opted out" in r["skip"] for r in rows))

# ---------------------------------------------------------------- send (dry run)
check("send needs --confirm", realtor_blast.send(1, confirm=False)["sent"] == 0)
res = realtor_blast.send(1, confirm=True)
check("dry-run send: 2 sent (cap 2)", res.get("sent") == 2)
check("sends counted on the realtor number", store.sends_today(REALTOR_NUM) == 2)
check("over the cap now: nothing more today", realtor_blast.send(1, confirm=True).get("sent") == 0)
sent_rows = [p for p in ("9185550002", "9185550003") if realtor_blast.lookup(p)["status"] == "sent"]
check("both non-opted-out agents marked sent", len(sent_rows) == 2)

# ---------------------------------------------------------------- replies
def inbound(phone, body, to=REALTOR_NUM):
    return engine.handle_inbound({"from": phone, "to": to, "message": body, "smsId": "id-" + phone + body[:5]})

POSTS.clear(); CRM_LOOKUPS.clear()
out = inbound("9185550002", "Sure, what is the address?")
check("realtor reply: handled as realtor_reply", out.get("action") == "realtor_reply")
check("realtor reply: Slack post tags Jeff", POSTS and "<@UJEFF>" in POSTS[-1] and "Robin Wilson" in POSTS[-1])
check("realtor reply: no CRM lookup", CRM_LOOKUPS == [])
outbox = store._conn().execute("SELECT COUNT(*) FROM outbox WHERE phone='9185550002'").fetchone()[0]
check("realtor reply: nothing queued to send back", outbox == 0)
check("realtor reply: saved on the row", "address" in (realtor_blast.lookup("9185550002")["reply"] or ""))

POSTS.clear(); DNT.clear()
out = inbound("9185550003", "STOP")
check("realtor STOP: suppressed", bool(store.is_suppressed("9185550003")))
check("realtor STOP: smrtPhone do-not-text", "9185550003" in DNT)
check("realtor STOP: Slack says opted out", POSTS and "Opted out" in POSTS[-1])

# A realtor we loaded but never texted is not intercepted.
POSTS.clear(); CRM_LOOKUPS.clear()
out = inbound("9185550005", "hello?")
check("loaded but never texted: normal path", out.get("action") == "unmapped" and CRM_LOOKUPS == ["9185550005"])

# Seller path unchanged
POSTS.clear(); CRM_LOOKUPS.clear()
out = inbound("9185559999", "who is this", to="+19180000001")
check("seller unknown number: unchanged (unmapped, CRM asked)",
      out.get("action") == "unmapped" and CRM_LOOKUPS == ["9185559999"] and not POSTS)

print("\n%d failure(s)" % len(FAILS))
sys.exit(1 if FAILS else 0)

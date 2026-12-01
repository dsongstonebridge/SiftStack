"""One call per owner who has several houses (Jeff, 2026-12-01, option 2).

DataSift keeps phones on the OWNER, but the P1 call presets count attempts
and status per PROPERTY, so an owner with 4 houses came up in Ready to Call 4
times. This picks one MAIN house per owner, tags the others
"Portfolio Secondary" (which P1 02-06 exclude), tags every house "Owns
Multiple Properties", and keeps ONE note on every house's PROPERTY Message
Board listing all the owner's houses with each one's distress lists and
fields, value, equity and record link (edited in place on a re-run).

Writes only to PROPERTY records (tags + property board) and, with
--presets, to the P1 02-06 filter presets. Never to owner records.

    python src/portfolio_owners.py --cohort output/<cohort>.json            # dry run
    python src/portfolio_owners.py --cohort output/<cohort>.json --commit
    python src/portfolio_owners.py --presets --commit                       # preset exclusion

Known gap: a status or call attempt on the main house does not move the
secondary houses. If the main house leaves the P1 queue (Not Interested,
a lead status), the secondaries stay hidden with it, which is the point.
"""
from __future__ import annotations

import argparse
import json
import os
import logging
import sys
from collections import defaultdict

log = logging.getLogger("portfolio_owners")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

TAG = "Portfolio Secondary"
NOTE_PREFIX = "SAME OWNER"
# Every preset that dials (or sends to paid Deep Prospecting) per house. Jeff,
# 2026-12-01: P1, P2 and FTM call drills, DP 07-13, and the no-answer rehash.
# Mail presets are left alone: each house still gets its own letter.
CALL_PRESETS = {
    "P1- 02 Ready to Call", "P1- 03 Call Attempt 1", "P1- 04 Call Attempt 2",
    "P1- 05 Call Attempt 3", "P1- 06 Call Attempt 4",
    "P2- 02 Ready To Call", "P2- 03 Call Attempt 1", "P2- 04 Call Attempt 2",
    "P2- 05 Call Attempt 3", "P2- 06 Call Attempt 4",
    "FTM- 02 Ready to Call", "FTM- 03 Call Attempt 1", "FTM- 04 Call Attempt 2",
    "FTM- 05 Call Attempt 3", "FTM- 06 Call Attempt 4",
    "07 Prep for DP", "08 Send to DP", "09 DP R2C", "10 DP Call Attempt 1",
    "11 DP Call Attempt 2", "12 DP Call Attempt 3", "13 DP Call Attempt 4",
    "Rehash- no answer (30d)", "Rehash- no answer (90d)",
}
# Ready to Call presets whose required tags mark a house as in a call drill.
QUEUE_ANCHORS = ("P1- 02 Ready to Call", "P2- 02 Ready To Call", "FTM- 02 Ready to Call")


def _street(rec: dict) -> str:
    return ((rec.get("address") or {}).get("street") or "").strip()


def _owner_name(rec: dict) -> str:
    o = rec.get("owner") or {}
    return (o.get("company") or
            f"{o.get('first_name') or ''} {o.get('last_name') or ''}").strip()


def _tag_titles(rec: dict) -> set[str]:
    return {(t.get("title") if isinstance(t, dict) else t) for t in rec.get("tags") or []}


ANCHOR_TAGS: set[str] = set()   # Priority 1 / P2 / FTM tag titles, read live in main()
SKIP_OWNER_WORDS = ("CUSTODIAN", " FBO", " IRA")         # one name, many investors
# Statuses P1 02-06 exclude; filled from the live Ready to Call preset in main().
EXCLUDED_STATUSES: set[str] = set()


def in_call_queue(rec: dict) -> bool:
    """Could this house show in P1 02-06? Phones and skip trace sit on the
    OWNER, so they are the same for every house; what differs is the P1 tag
    and the house's own status."""
    status = (rec.get("status") or "").strip().lower()
    tags = _tag_titles(rec)
    return bool(tags & ANCHOR_TAGS) and TAG not in tags and status not in EXCLUDED_STATUSES


def pick_main(records: list[dict]) -> dict:
    """A house that is in the call queue, then the furthest along, then the
    most valuable. Picking one outside the queue would hide the owner."""
    # A house already chosen on an earlier run (the one NOT tagged secondary)
    # keeps the role, so a re-run never swaps the main house.
    return max(records, key=lambda r: (in_call_queue(r),
                                       TAG not in _tag_titles(r),
                                       r.get("predictivecall_attempts") or 0,
                                       float(r.get("estimate_value") or 0)))


MULTI_TAG = "Owns Multiple Properties"
RECORD_URL = "https://app.reisift.io/records/properties/%s"
# Date / amount fields that mark distress, in the order a caller cares about.
DISTRESS_FIELDS = (
    ("auction_date", "Auction"), ("foreclosure_date", "Foreclosure filed"),
    ("tax_auction_date", "Tax auction"), ("tax_delinquent_value", "Taxes owed"),
    ("tax_delinquent_year", "Tax delinquent year"),
    ("year_behind_on_taxes", "Years behind on taxes"),
    ("probate_open_date", "Probate opened"), ("last_obituary_date", "Obituary"),
    ("lien_type", "Lien"), ("lien_recording_date", "Lien recorded"),
    ("bankruptcy_recording_date", "Bankruptcy"), ("divorce_file_date", "Divorce filed"),
)


def _money(v) -> str:
    try:
        return f"${float(v):,.0f}"
    except (TypeError, ValueError):
        return str(v)


def house_block(n: int, rec: dict, is_main: bool) -> str:
    """One numbered house: role, distress lists, distress fields, value, link."""
    role = "MAIN, the one in the call queue" if is_main else f"{TAG}, kept out of the call queue"
    lists = list(dict.fromkeys((rec.get("system_lists") or []) + (rec.get("lists") or [])))
    lines = [f"{n}. {_street(rec)} ({role})",
             "   Lists: " + (", ".join(lists) or "none")]
    extra = []
    for key, label in DISTRESS_FIELDS:
        v = rec.get(key)
        if v not in (None, "", 0, "0", "0.00"):
            extra.append(f"{label} {_money(v) if key == 'tax_delinquent_value' else v}")
    if (rec.get("address") or {}).get("vacant"):
        extra.append("Vacant")
    mls = rec.get("mls")
    if mls and str(mls).lower() != "off market":
        extra.append(f"MLS {mls}")
    if extra:
        lines.append("   Distress: " + "; ".join(extra))
    facts = []
    if rec.get("estimate_value"):
        facts.append(f"value {_money(rec['estimate_value'])}")
    if rec.get("equity_percent") not in (None, ""):
        facts.append(f"equity {float(rec['equity_percent']):.0f}%")
    if rec.get("status"):
        facts.append(f"status {rec['status']}")
    facts.append(f"call attempts {rec.get('predictivecall_attempts') or 0}")
    lines.append("   " + ", ".join(facts))
    lines.append("   " + RECORD_URL % rec["uuid"])
    return "\n".join(lines)


def note_text(owner: str, main: dict, records: list[dict], this: dict) -> str:
    """The note for ONE house's board: the same house list everywhere, plus a
    line saying which house this board belongs to."""
    ordered = [main] + [r for r in records if r["uuid"] != main["uuid"]]
    if this["uuid"] == main["uuid"]:
        here = (f"This is the MAIN house. The other {len(records) - 1} are tagged "
                f"{TAG} and kept out of the call presets (P1, P2, FTM, DP, rehash).")
    else:
        here = (f"This house is tagged {TAG} and kept out of the call presets "
                f"(P1, P2, FTM, DP, rehash). Work this owner from the main house, {_street(main)}.")
    return "\n".join([
        f"{NOTE_PREFIX}: {owner} owns {len(records)} houses in our CRM. "
        "Call once and ask about all of them.",
        here, "",
        *[house_block(i, r, r["uuid"] == main["uuid"]) for i, r in enumerate(ordered, 1)],
        "", f"Phones are on the owner, so every number is shared by all "
            f"{len(records)} houses. Every house is tagged {MULTI_TAG}.",
    ])


def owner_houses(api, owner_uuid: str, owner: str) -> list[str]:
    """Every property in the CRM on this exact DataSift owner. There is no
    owner -> properties route, so search by the owner's name (verified with a
    control: a made-up name returns nothing) and keep only rows whose owner
    uuid matches, so a namesake never joins the group."""
    import requests
    if not owner:
        return []
    out: list[str] = []
    for offset in (0, 50):
        h = api._headers(has_body=True)
        h["x-http-method-override"] = "GET"
        api._pace()
        r = requests.post(f"{api.CORE_BASE}/api/internal/property/", headers=h, timeout=45,
                          json={"limit": 50, "offset": offset,
                                "query": {"must": {"search": owner}}})
        r.raise_for_status()
        rows = api._page_items(r.json() or {})
        out += [x["uuid"] for x in rows if (x.get("owner") or {}).get("uuid") == owner_uuid]
        if len(rows) < 50:
            break
    return list(dict.fromkeys(out))


def process_owner(api, uuids: list[str], commit: bool, show_sample: bool = False) -> str:
    """Main house + tags + one board note per house for ONE owner. Returns
    'done', 'skipped' or 'failed'."""
    recs = [api.get_property(u) for u in dict.fromkeys(uuids)]
    if len(recs) < 2:
        return "skipped"
    owner = _owner_name(recs[0])
    if any(w in f" {owner.upper()}" for w in SKIP_OWNER_WORDS):
        log.info("%s: SKIPPED, a custodian/IRA name can hide several investors", owner)
        return "skipped"
    main = pick_main(recs)
    if not in_call_queue(main):
        where = "; ".join(_street(r) + " status=" + str(r.get("status")) for r in recs)
        log.info("%s: SKIPPED, none of the houses is in a call drill (%s)", owner, where)
        return "skipped"
    log.info("%s: %d houses, main %s", owner, len(recs), _street(main))
    failed = False
    for r in recs:
        secondary = r["uuid"] != main["uuid"]
        text = note_text(owner, main, recs, r)
        have = _tag_titles(r)
        want_tags = [MULTI_TAG] + ([TAG] if secondary else [])
        add = [t for t in want_tags if t not in have]
        board = api.get_property_message_board(r["uuid"])
        old = next((m for m in board
                    if (m.get("message") or "").startswith(NOTE_PREFIX)), None)
        note = ("post" if old is None else
                "already current" if old.get("message") == text else "update")
        log.info("  %s %s: tags %s, note %s [attempts=%s status=%s]",
                 "secondary" if secondary else "MAIN     ", _street(r), add or "ok", note,
                 r.get("predictivecall_attempts") or 0, r.get("status"))
        if show_sample:
            log.info("\n%s\n", text)
            show_sample = False
        if not commit:
            continue
        if add:
            api.add_tags(r["uuid"], add)
        if note == "post":
            api.post_property_message_board(r["uuid"], text)
        elif note == "update":
            # Edit the earlier note in place: one note per house, never a pile.
            api.update_property_message_board(r["uuid"], old["uuid"], text)
        back_tags = _tag_titles(api.get_property(r["uuid"]))
        notes = [m for m in api.get_property_message_board(r["uuid"])
                 if (m.get("message") or "").startswith(NOTE_PREFIX)]
        if not (all(t in back_tags for t in want_tags)
                and len(notes) == 1 and notes[0].get("message") == text):
            log.warning("    READ-BACK FAILED %s tags=%s notes=%d",
                        _street(r), sorted(back_tags), len(notes))
            failed = True
    return "failed" if failed else "done"


def run_houses(api, cohort: list[dict], commit: bool) -> None:
    groups: dict[str, list[str]] = defaultdict(list)
    for r in cohort:
        ou = (r.get("owner") or {}).get("uuid")
        if ou:
            groups[ou].append(r["uuid"])
    multi = {ou: uu for ou, uu in groups.items() if len(set(uu)) > 1}
    log.info("%d owner(s) with more than one house in the cohort", len(multi))
    first = True
    for uuids in multi.values():
        process_owner(api, uuids, commit, show_sample=first)
        first = False
    if not commit:
        log.info("DRY RUN: nothing written. Add --commit.")


_rules_loaded = False


def load_rules(api) -> None:
    """Read which tags put a house in a call drill and which statuses take it
    out, live from the Ready to Call presets."""
    global _rules_loaded
    if _rules_loaded:
        return
    tag_titles = {t.get("uuid"): t.get("title")
                  for t in api.get_all(f"{api.CORE_BASE}/api/internal/tag/")}
    for p in api.list_filter_presets():
        if (p.get("title") or "") in QUEUE_ANCHORS:
            must = (p.get("filters") or {}).get("must") or {}
            mn = must.get("must_not") or {}
            EXCLUDED_STATUSES.update(x.strip().lower() for x in mn.get("any_property_status") or [])
            ANCHOR_TAGS.update(tag_titles.get(u) for u in must.get("any_tags") or []
                               if tag_titles.get(u))
    if not EXCLUDED_STATUSES or not ANCHOR_TAGS:
        raise RuntimeError("Could not read the Ready to Call presets' statuses / tags.")
    _rules_loaded = True


def run_after_trace(subjects: list[dict], commit: bool) -> dict:
    """Runs at the end of every skip trace (main.py). For each traced owner,
    finds ALL of that owner's houses in the CRM (not just this batch) and,
    when there are 2+, picks the main house, tags the rest and writes the
    board notes. Never raises: a failure here leaves owners showing more than
    once, exactly as before, and never touches the trace itself."""
    import datasift_api as api
    tally = {"owners": 0, "done": 0, "skipped": 0, "failed": 0}
    try:
        load_rules(api)
    except Exception as e:                       # noqa: BLE001
        log.warning("multi-house owners: skipped, could not read presets (%s)", e)
        return tally
    seen: set[str] = set()
    for s in subjects:
        ou = s.get("owner_uuid")
        if not ou or ou in seen:
            continue
        seen.add(ou)
        try:
            o = api._request("GET", f"{api.CORE_BASE}/api/internal/owner/{ou}/") or {}
            name = (o.get("company") or
                    f"{o.get('first_name') or ''} {o.get('last_name') or ''}").strip()
            houses = owner_houses(api, ou, name)
            if len(houses) < 2:
                continue
            tally["owners"] += 1
            tally[process_owner(api, houses, commit)] += 1
        except Exception as e:                   # noqa: BLE001
            log.warning("multi-house owners: %s failed (%s)", ou, e)
            tally["failed"] += 1
    log.info("multi-house owners: %d found, %d done, %d skipped, %d failed%s",
             tally["owners"], tally["done"], tally["skipped"], tally["failed"],
             "" if commit else " (DRY RUN, nothing written)")
    return tally


def _tag_uuid(api) -> str | None:
    for t in api.get_all(f"{api.CORE_BASE}/api/internal/tag/"):
        if (t.get("title") or "") == TAG:
            return t.get("uuid")
    return None


def run_presets(api, commit: bool) -> None:
    tag_uuid = _tag_uuid(api)
    if not tag_uuid:
        sys.exit(f"Tag {TAG!r} not found. Tag the houses first.")
    for p in api.list_filter_presets():
        title = p.get("title") or ""
        if title not in CALL_PRESETS:
            continue
        filters = p.get("filters") or {}
        mn = filters.setdefault("must", {}).setdefault("must_not", {})
        tags = mn.setdefault("any_tags", [])
        if tag_uuid in tags:
            print(f"{title}: already excludes {TAG}")
            continue
        tags.append(tag_uuid)
        print(f"{title}: add {TAG} to its exclusions")
        if commit:
            api.update_filter_preset(p["uuid"], filters=filters)
            got = api.get_filter_preset(p["uuid"])
            have = (((got.get("filters") or {}).get("must") or {})
                    .get("must_not") or {}).get("any_tags") or []
            print("  read-back:", "OK" if tag_uuid in have else "FAILED")
    if not commit:
        print("DRY RUN: nothing written. Add --commit.")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--cohort", help="JSON list of property records (uuid, owner.uuid)")
    ap.add_argument("--presets", action="store_true", help="exclude the tag from P1 02-06")
    ap.add_argument("--commit", action="store_true")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    from dotenv import find_dotenv, load_dotenv
    load_dotenv(find_dotenv(usecwd=True))
    import datasift_api as api
    load_rules(api)
    print("Call-drill tags:", sorted(ANCHOR_TAGS))
    if args.cohort:
        with open(args.cohort, encoding="utf-8") as f:
            run_houses(api, json.load(f), args.commit)
    if args.presets:
        run_presets(api, args.commit)
    if not (args.cohort or args.presets):
        ap.error("give --cohort and/or --presets")


if __name__ == "__main__":
    main()

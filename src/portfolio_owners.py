"""One call per owner who has several houses (Jeff, 2026-12-01, option 2).

DataSift keeps phones on the OWNER, but the P1 call presets count attempts
and status per PROPERTY, so an owner with 4 houses came up in Ready to Call 4
times. This picks one MAIN house per owner, tags the others
"Portfolio Secondary" (which P1 02-06 exclude), and posts one note on every
house's PROPERTY Message Board naming all of them.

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
import sys
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

TAG = "Portfolio Secondary"
NOTE_PREFIX = "SAME OWNER"
P1_CALL_PRESETS = ("P1- 02", "P1- 03", "P1- 04", "P1- 05", "P1- 06")


def _street(rec: dict) -> str:
    return ((rec.get("address") or {}).get("street") or "").strip()


def _owner_name(rec: dict) -> str:
    o = rec.get("owner") or {}
    return (o.get("company") or
            f"{o.get('first_name') or ''} {o.get('last_name') or ''}").strip()


def _tag_titles(rec: dict) -> set[str]:
    return {(t.get("title") if isinstance(t, dict) else t) for t in rec.get("tags") or []}


P1_TAG = "Priority 1"                                  # every P1 preset requires it
SKIP_OWNER_WORDS = ("CUSTODIAN", " FBO", " IRA")         # one name, many investors
# Statuses P1 02-06 exclude; filled from the live Ready to Call preset in main().
EXCLUDED_STATUSES: set[str] = set()


def in_call_queue(rec: dict) -> bool:
    """Could this house show in P1 02-06? Phones and skip trace sit on the
    OWNER, so they are the same for every house; what differs is the P1 tag
    and the house's own status."""
    status = (rec.get("status") or "").strip().lower()
    return P1_TAG in _tag_titles(rec) and status not in EXCLUDED_STATUSES


def pick_main(records: list[dict]) -> dict:
    """A house that is in the call queue, then the furthest along, then the
    most valuable. Picking one outside the queue would hide the owner."""
    return max(records, key=lambda r: (in_call_queue(r),
                                       r.get("predictivecall_attempts") or 0,
                                       float(r.get("estimate_value") or 0)))


def note_text(owner: str, main: dict, records: list[dict]) -> str:
    others = [_street(r) for r in records if r["uuid"] != main["uuid"]]
    return (f"{NOTE_PREFIX} ({owner}) OWNS {len(records)} HOUSES: "
            f"{_street(main)} (main, in the call queue); " + "; ".join(others)
            + f". The others are tagged {TAG} and kept out of P1 Ready to Call "
              "and Call Attempts. Call once and ask about all of them.")


def run_houses(api, cohort: list[dict], commit: bool) -> None:
    groups: dict[str, list[str]] = defaultdict(list)
    for r in cohort:
        ou = (r.get("owner") or {}).get("uuid")
        if ou:
            groups[ou].append(r["uuid"])
    multi = {ou: uu for ou, uu in groups.items() if len(set(uu)) > 1}
    print(f"{len(multi)} owner(s) with more than one house in the cohort")
    for ou, uuids in multi.items():
        recs = [api.get_property(u) for u in dict.fromkeys(uuids)]
        owner = _owner_name(recs[0])
        if any(w in f" {owner.upper()}" for w in SKIP_OWNER_WORDS):
            print(f"\n{owner}: SKIPPED, a custodian/IRA name can hide several investors")
            continue
        main = pick_main(recs)
        if not in_call_queue(main):
            where = "; ".join(_street(r) + " status=" + str(r.get("status")) for r in recs)
            print(f"\n{owner}: SKIPPED, none of the houses is in the P1 call queue ({where})")
            continue
        text = note_text(owner, main, recs)
        print(f"\n{owner}: main {_street(main)}")
        for r in recs:
            secondary = r["uuid"] != main["uuid"]
            board = api.get_property_message_board(r["uuid"])
            has_note = any((m.get("message") or "").startswith(NOTE_PREFIX) for m in board)
            todo = []
            if secondary and TAG not in _tag_titles(r):
                todo.append("tag")
            if not has_note:
                todo.append("note")
            print(f"  {'secondary' if secondary else 'MAIN     '} {_street(r)}: "
                  f"{', '.join(todo) or 'already done'}  [in queue={in_call_queue(r)} "
                  f"attempts={r.get('predictivecall_attempts') or 0} "
                  f"status={r.get('status')}]")
            if not commit:
                continue
            if "tag" in todo:
                api.add_tags(r["uuid"], [TAG])
            if "note" in todo:
                api.post_property_message_board(r["uuid"], text)
            # Read back.
            back = api.get_property(r["uuid"])
            ok_tag = (TAG in _tag_titles(back)) if secondary else True
            ok_note = any((m.get("message") or "").startswith(NOTE_PREFIX)
                          for m in api.get_property_message_board(r["uuid"]))
            if not (ok_tag and ok_note):
                print(f"    READ-BACK FAILED tag={ok_tag} note={ok_note}")
    if not commit:
        print("\nDRY RUN: nothing written. Add --commit.")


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
        if not title.startswith(P1_CALL_PRESETS):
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
    from dotenv import find_dotenv, load_dotenv
    load_dotenv(find_dotenv(usecwd=True))
    import datasift_api as api
    for p in api.list_filter_presets():
        if (p.get("title") or "").startswith("P1- 02"):
            mn = ((p.get("filters") or {}).get("must") or {}).get("must_not") or {}
            EXCLUDED_STATUSES.update(x.strip().lower() for x in mn.get("any_property_status") or [])
    if not EXCLUDED_STATUSES:
        sys.exit("Could not read the P1- 02 Ready to Call preset's excluded statuses.")
    if args.cohort:
        with open(args.cohort, encoding="utf-8") as f:
            run_houses(api, json.load(f), args.commit)
    if args.presets:
        run_presets(api, args.commit)
    if not (args.cohort or args.presets):
        ap.error("give --cohort and/or --presets")


if __name__ == "__main__":
    main()

"""Trust / incomplete owners -> a person's name, Jeff's 12-18 method as a program (Jodee piece 4a3, 2026-12-24).

The method (CLAUDE.md "Incomplete / trust owners -> a person's name"), done by hand with Jeff on 12-18:
  1. Only records Jeff's flow hands over (Jodee: the trust owners in "08 Send to DP"), never an account sweep.
     Incomplete = no person first + last on the owner (trust, LLC, single name).
  2. Name sources, in order: the trust name itself ("Smith John Rev Trust" -> John Smith; Ttee = the trustee;
     two people -> the first named); then the Assessor owner of record (c/o, FBO); then the Assessor deed
     history (an insider transfer, e.g. a $0 quit claim from the couple into their trust).
  3. The free death check on every name BEFORE the table. "No record found" is not proof of life. A dead
     first-named person -> the next living person named; nobody living -> an heir case, said so.
  4. ONE numbered table, most obvious first: A one person / B two+ people / C judgment call / D no person.
  5. Only what Jeff approves is written: the person's first + last, the trust name KEPT in company. Each owner
     is backed up first, skipped if it changed since the table, and read back (owner and property).
  6. One PROPERTY Message Board post per property, "OWNER NAME UPDATE <date>." (or a no-change note), read back.
  7. No person anywhere: the LOCCAT deed pictures, by hand, only with Jeff's yes. Deletes stay Jeff's.

    python src/trust_owner_check.py propose --list in.json --out proposals.json     # FREE, no writes
    python src/trust_owner_check.py apply --list decided.json --out result.json     # dry run
    python src/trust_owner_check.py apply --list decided.json --out result.json --commit
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import re
import sys
from datetime import date
from pathlib import Path

logger = logging.getLogger("trust_owner_check")

ENTITY = re.compile(r"(?<![A-Z])(TRUST|TTEE|TTEES|TRUSTEE|TRUSTEES|LLC|L L C|INC|CORP|COMPANY|CO|LP|LLP|PLLC|"
                    r"FOUNDATION|ESTATE|MINISTRIES|CHURCH|HOLDINGS|PROPERTIES|PARTNERSHIP|LTD)(?![A-Z])")
BUSINESS = re.compile(r"(?<![A-Z])(LLC|L L C|INC|CORP|LP|LLP|PLLC|HOLDINGS|PROPERTIES|PARTNERSHIP|LTD|"
                      r"MINISTRIES|CHURCH|FOUNDATION|BANK|INVESTMENTS?|CAPITAL|REALTY|HOMES|GROUP)(?![A-Z])")
NOISE = {"REVOCABLE", "REV", "LIVING", "FAMILY", "FAM", "TRUST", "TRUSTEE", "TRUSTEES", "TTEE", "TTEES", "TR",
         "DATED", "DTD", "UA", "UAD", "U/A", "UTD", "AGREEMENT", "AGMT", "THE", "OF", "LT", "RLT", "RT", "IRREVOCABLE",
         "IRREV", "JOINT", "DECLARATION", "INTER", "VIVOS", "ETAL", "ET", "AL", "SURVIVORS", "SURVIVOR", "SUCCESSOR",
         "CO-TRUSTEES", "COTRUSTEES", "CO", "AS", "AND/OR", "UNDER", "AMENDED", "RESTATED", "SEPARATE", "PROPERTY",
         "TRST", "TRUSTS", "LIV", "REVOC", "REVOC.", "IRR", "SPECIAL", "NEEDS", "SUPPLEMENTAL"}
# A "LIKELY" death counts only when a hit is an obituary, grave or funeral page (12-24 replay: a LinkedIn profile
# and an advisor listing were scored as an obituary for a living investor).
OBIT_SITE = re.compile(r"legacy\.com|obit|findagrave|funeral|mortuary|memorial|tribute|cemetery|ancestry|dignity|"
                       r"echovita|everhere|tulsaworld\.com/obituaries|floralhaven|ninde|moore", re.I)
SUFFIX = {"JR", "SR", "II", "III", "IV"}
SPECIAL_NEEDS = re.compile(r"SPECIAL\s+NEEDS|SUPPLEMENTAL\s+NEEDS", re.I)
CUSTODIAN = re.compile(r"\bCUSTODIAN\b.*\bFBO\b\s+(.+)$", re.I)
CO_RE = re.compile(r"\bC/?O\b\s+(.+)$", re.I)
FBO_RE = re.compile(r"\bFBO\b\s+(.+)$", re.I)
DEAD = ("CONFIRMED", "LIKELY")          # a name-only "POSSIBLE" is shown as a check, never treated as dead
MAYBE = ("POSSIBLE",)
TODAY = date.today


def _cap(w: str) -> str:
    return w[:1].upper() + w[1:].lower() if w else w


def _tokens(text: str) -> list[str]:
    """Upper-case words, "&" and "," kept; dates and numbers dropped."""
    text = re.sub(r"\d+", " ", (text or "").upper())
    return re.findall(r"[A-Z][A-Z'\-]*|&|,", text)


def people_from_name(text: str, natural: bool = False) -> list[dict]:
    """Every person a trust or owner-of-record string names, first-named first.

    County style puts the surname first ("SMITH JOHN & MARY REV TRUST"); natural style puts it last
    ("JOHN AND MARY SMITH REVOCABLE TRUST", "John Smith Ttee"). A comma is always "LAST, FIRST".
    natural=True: the text is written first-name-first (what follows "c/o" or "FBO": "FBO Pat Green").
    Returns [] when the text names no person (a business, or only trust words)."""
    raw = (text or "").strip()
    if not raw or BUSINESS.search(raw.upper()) or re.search(r"\d", raw):
        return []                                    # a business, or an address ("325 E 40th Street Land Trust")
    if "," in raw:                                    # "SAMPLE, PAT MARIE DEMO REV TRUST"
        last_part, rest = raw.split(",", 1)
        last = [t for t in _tokens(last_part) if t not in NOISE and t not in (",", "&")]
        firsts = [t for t in _tokens(rest) if t not in NOISE and t != ","]
        if not last or not firsts:
            return []
        groups = _split_and(firsts)
        surname = last[-1]
        return [{"first": _cap(g[0]), "last": _cap(surname), "full": " ".join(_cap(x) for x in g + [surname])}
                for g in groups if g]
    toks = [t for t in _tokens(raw) if t not in NOISE and t not in SUFFIX and t != ","]
    if len(toks) < 2:
        return []
    groups = _split_and(toks)
    if not groups:
        return []
    if natural or (len(groups) >= 2 and len(groups[0]) == 1 and len(groups[-1]) >= 2):
        # natural: "JOHN & MARY SMITH" -> the surname is the last word, shared
        surname = groups[-1][-1]
        out = [{"first": _cap(g[0]), "last": _cap(surname), "full": " ".join(_cap(x) for x in g[:1] + [surname])}
               for g in groups[:-1]]
        g = groups[-1]
        out.append({"first": _cap(g[0]), "last": _cap(surname), "full": " ".join(_cap(x) for x in g)})
        return out
    # county: the first word of the first group is the shared surname
    surname = groups[0][0]
    out = []
    first_group = groups[0][1:]
    if first_group:
        out.append({"first": _cap(first_group[0]), "last": _cap(surname),
                    "full": " ".join(_cap(x) for x in first_group + [surname])})
    for g in groups[1:]:
        if len(g) >= 2 and g[0] != surname and len(groups[0]) >= 2 and g[-1] == surname:
            g = g[:-1]
        out.append({"first": _cap(g[0]), "last": _cap(surname), "full": " ".join(_cap(x) for x in g + [surname])})
    return [p for p in out if p["first"] and p["first"].upper() != p["last"].upper()]


def _split_and(toks: list[str]) -> list[list[str]]:
    groups, cur = [], []
    for t in toks:
        if t in ("&", "AND"):
            if cur:
                groups.append(cur)
            cur = []
        else:
            cur.append(t)
    if cur:
        groups.append(cur)
    return groups


def _owner_text(owner: dict) -> str:
    """What the owner record says. DataSift often copies the trust name, cut to 30 characters, into last_name
    ("Golasinski Robert E & Geraldin"): that copy is dropped, so the name is read once."""
    company = (owner.get("company") or "").strip()
    first, last = (owner.get("first_name") or "").strip(), (owner.get("last_name") or "").strip()
    if company and (not last or company.upper().startswith(last.upper())) and not first:
        return company
    return " ".join(x for x in [first, last, company] if x).strip()


def is_person(owner: dict) -> bool:
    """deep_prospect_run.person_name: a person first + last with no entity word (a trust KEPT in company still
    counts as a person: that is what this program leaves behind)."""
    first, last = (owner.get("first_name") or "").strip(), (owner.get("last_name") or "").strip()
    return bool(first and last and not ENTITY.search(("%s %s" % (first, last)).upper()))


def _mail_state(owner: dict) -> str:
    a = owner.get("address") or owner.get("mailing_address") or {}
    if isinstance(a, dict):
        return str(a.get("state") or "OK").strip() or "OK"
    return "OK"


def _dead(summary: str) -> bool:
    return str(summary or "").upper().startswith(DEAD)


def _maybe(summary: str) -> bool:
    return str(summary or "").upper().startswith(MAYBE)


def _words(p: dict) -> set:
    return {w.lower() for w in p["full"].split()}


def assessor_people(street: str, city: str, section=None, owner_text: str = "", parcel=None) -> dict:
    """The Assessor owner of record + deeds, and the people they name. section = owner_profile.assessor_section.
    When the address does not match exactly but ONE nearby parcel (same house number) is owned by the same trust
    ("110 E Forest St" vs "110 E FOREST AV S", owner CROSSMAN FAMILY TRUST), that parcel is used."""
    if section is None:
        import owner_profile  # noqa: PLC0415
        section = owner_profile.assessor_section
    sec = section(street, city, "")
    data = sec.get("data") or {}
    sit = data.get("situs") or {}
    if not sit and owner_text:
        same = [n for n in data.get("near_situs") or []
                if re.sub(r"\W", "", str(n.get("owner") or "").upper()) == re.sub(r"\W", "", owner_text.upper())]
        if len(same) == 1 and same[0].get("account"):
            if parcel is None:
                import tulsa_assessor as ta  # noqa: PLC0415
                parcel = (ta.get_parcel_situs, ta.get_parcel_sales_history)
            acct = same[0]["account"]
            sit = parcel[0](acct) or {"owner": same[0].get("owner")}
            data = {"account": acct, "situs": sit, "sales": parcel[1](acct) or []}
    title = sit.get("owner") or ""
    out = {"title": title, "account": data.get("account") or "", "co": [], "fbo": [], "deed": [], "deeds": []}
    for m, key in ((CO_RE.search(title), "co"), (FBO_RE.search(title), "fbo")):
        if m:
            out[key] = people_from_name(m.group(1), natural=True)
    for s in (data.get("sales") or [])[:8]:
        out["deeds"].append(s)
        grantee, grantor = str(s.get("grantee") or "").upper(), str(s.get("grantor") or "")
        if "TRUST" in grantee and not s.get("sale_price") and not out["deed"]:
            out["deed"] = people_from_name(grantor)       # the couple's $0 quit claim into their trust
    return out


def propose_one(r: dict, api=None, death=None, section=None) -> dict:
    """One record's proposal. No writes."""
    if api is None:
        import datasift_api as api  # noqa: PLC0415
    if death is None:
        import obituary_check  # noqa: PLC0415
        death = obituary_check.check
    rec = api.get_property(r["record_uuid"])
    owner = rec.get("owner") or {}
    was = _owner_text(owner)
    street, city = r.get("street") or "", r.get("city") or ""
    base = {"record_uuid": r["record_uuid"], "owner_uuid": owner.get("uuid") or "", "street": street, "city": city,
            "was": was, "was_first": owner.get("first_name") or "", "was_last": owner.get("last_name") or "",
            "was_company": owner.get("company") or "", "type": owner.get("type") or ""}
    if is_person(owner):
        return {**base, "group": "-", "note": "already a person's name: nothing to do"}
    state = _mail_state(owner)
    named = people_from_name(was)
    source = "the trust name itself" if named else ""
    asr = {"title": "", "co": [], "fbo": [], "deed": [], "deeds": [], "account": ""}
    try:
        asr = assessor_people(street, city, section, owner_text=was)
    except Exception as e:  # noqa: BLE001 - free source, never fatal
        logger.warning("assessor failed for %s: %s", street, e)
    note = ""
    cust = CUSTODIAN.search(was) or CUSTODIAN.search(asr["title"])
    if cust:
        named, source = people_from_name(cust.group(1), natural=True), "custodian FBO (a self-directed IRA investor, Jeff 12-18)"
    if not named and (asr["co"] or asr["fbo"]):
        named = asr["co"] or asr["fbo"]
        source = "the Assessor owner of record (%s)" % ("c/o" if asr["co"] else "FBO")
    if not named and asr["title"] and asr["title"].upper() != was.upper():
        named = people_from_name(asr["title"])
        source = "the Assessor owner of record" if named else ""
    business_title = bool(BUSINESS.search(asr["title"].upper())) and not people_from_name(asr["title"])
    if not named and asr["deed"] and not business_title:
        named, source = asr["deed"], "the Assessor deed history ($0 transfer into the trust)"
    # The county writes LAST FIRST every time; a trust name may not ("John Smith Ttee"). When the Assessor title
    # names the same two words in the other order, its order wins.
    county = people_from_name(asr["title"]) if asr["title"] else []
    fixed = []
    for p in named:
        flip = next((c for c in county if (_words(c) == _words(p) or
                                           {c["first"].lower(), c["last"].lower()} == {p["first"].lower(), p["last"].lower()})
                     and (c["first"].lower(), c["last"].lower()) != (p["first"].lower(), p["last"].lower())), None)
        fixed.append(flip or p)
    named = fixed
    others = []
    for p in (asr["co"] + asr["fbo"] + asr["deed"]):
        w = p["full"].lower().split()
        if len(w) != len(set(w)) or len(w) > 4:
            continue
        if p["full"] not in [x["full"] for x in named] + others:
            others.append(p["full"])
    deaths = []
    for p in named:
        try:
            res = death(p["full"], city=city, state=state, street=street,
                        known=[x["full"] for x in named if x is not p])
            summ = res.get("summary") or ""
            urls = [str(c.get("url") or "") for c in res.get("candidates") or []]
            if summ.upper().startswith("LIKELY") and urls and not any(OBIT_SITE.search(u) for u in urls):
                summ = "POSSIBLE (the hits are not obituary pages: %s) - %s" % (", ".join(urls[:2]), summ)
            deaths.append({"name": p["full"], "summary": summ})
        except Exception as e:  # noqa: BLE001
            deaths.append({"name": p["full"], "summary": "death check failed: %s" % str(e)[:80]})
    living = [p for p, d in zip(named, deaths) if not _dead(d["summary"])]
    proposed = living[0] if living else None
    if SPECIAL_NEEDS.search(was) or SPECIAL_NEEDS.search(asr["title"]):
        group, note, proposed = "C", "special needs trust: leave alone (the named person is usually the beneficiary, Jeff 12-18)", None
    elif not named and (BUSINESS.search(was.upper()) or business_title):
        group, note = "D", "a business (LLC / Inc), not a trust: no person on the name, the Assessor title or the deeds"
    elif not named:
        group, note = "D", "no person named in the trust name, Assessor title or deeds; LOCCAT deed pictures by hand, only with your yes"
    elif not living:
        group, note = "C", "everyone named may have died: an heir case"
    elif proposed is not named[0]:
        group, note = "C", "%s may have died; proposing the next person named" % named[0]["full"]
    elif cust:
        group = "C"
    elif len(named) == 1:
        group = "A"
    else:
        group = "B"
    maybe = [d["name"] for d in deaths if _maybe(d["summary"]) and proposed and d["name"] == proposed["full"]]
    if maybe and group in ("A", "B", "C"):
        note = ((note + "; ") if note else "") + ("a death record matches the name %s only (place not confirmed): "
                                                  "check before you say yes" % maybe[0])
    return {**base, "group": group, "proposed": proposed, "named": [p["full"] for p in named], "others": others,
            "source": source, "deaths": deaths, "assessor_title": asr["title"], "account": asr["account"],
            "deeds": asr["deeds"][:3], "note": note}


def propose(rows: list[dict], **kw) -> list[dict]:
    """Every record, one owner once (a trust with several houses is one edit), numbered A first."""
    out, by_owner = [], {}
    for r in rows:
        try:
            p = propose_one(r, **kw)
        except Exception as e:  # noqa: BLE001
            p = {"record_uuid": r.get("record_uuid", ""), "street": r.get("street", ""), "group": "E",
                 "note": "could not check: %s" % str(e)[:150]}
        ou = p.get("owner_uuid")
        if ou and ou in by_owner:
            by_owner[ou].setdefault("also", []).append({"record_uuid": p["record_uuid"], "street": p["street"]})
            continue
        if ou:
            by_owner[ou] = p
        out.append(p)
    order = {"A": 0, "B": 1, "C": 2, "D": 3, "E": 4, "-": 5}
    out.sort(key=lambda p: order.get(p.get("group"), 9))
    for i, p in enumerate(out, 1):
        p["n"] = i
    return out


def _post_text(p: dict, day: str) -> str:
    who = p["final"]
    lines = ["OWNER NAME UPDATE %s." % day,
             "Was: %s." % (p.get("was") or "(blank)"),
             "Now: %s %s (the trust name stays on the record)." % (who["first"], who["last"]),
             "Where the name came from: %s." % (p.get("source") or "Jeff's call")]
    others = [n for n in (p.get("named") or []) + (p.get("others") or []) if n != "%s %s" % (who["first"], who["last"])]
    if others:
        lines.append("Also named on the trust / deeds: %s." % "; ".join(dict.fromkeys(others)))
    for d in p.get("deaths") or []:
        if _dead(d["summary"]):
            lines.append("Death check: %s - %s." % (d["name"], d["summary"][:160]))
    return "\n".join(lines)


def _nochange_text(p: dict, day: str) -> str:
    lines = ["OWNER NAME CHECK %s. Owner name NOT changed (Jeff's call)." % day, "On the record: %s." % (p.get("was") or "(blank)")]
    if p.get("named") or p.get("others"):
        lines.append("People found on the trust / Assessor / deeds: %s." % "; ".join(dict.fromkeys((p.get("named") or []) + (p.get("others") or []))))
    if p.get("note"):
        lines.append("Note: %s." % p["note"])
    return "\n".join(lines)


def apply(items: list[dict], *, commit: bool = False, api=None, backup_dir: Path | None = None) -> list[dict]:
    """Write ONLY Jeff's decisions. item: a proposal + "decision" ("yes" | "no" | {"first","last"} | "wait")."""
    if api is None:
        import datasift_api as api  # noqa: PLC0415
    day = TODAY().strftime("%m-%d")
    backup_dir = Path(backup_dir or os.environ.get("JODEE_BACKUP_DIR") or "output/backups")
    out = []
    for p in items:
        d = p.get("decision")
        props = [{"record_uuid": p["record_uuid"], "street": p.get("street", "")}] + list(p.get("also") or [])
        res = {"n": p.get("n"), "street": p.get("street"), "decision": d, "done": False, "why": ""}
        if d in (None, "", "wait"):
            res["why"] = "waiting"
            out.append(res)
            continue
        if d == "no":
            final = None
        elif d == "yes":
            final = p.get("proposed")
            if not final:
                res["why"] = "nothing was proposed, so yes has no name to write"
                out.append(res)
                continue
        elif isinstance(d, dict) and d.get("first") and d.get("last"):
            final = {"first": d["first"], "last": d["last"]}
        else:
            res["why"] = "unreadable decision %r" % (d,)
            out.append(res)
            continue
        if not commit:
            res["why"] = "dry run: would %s" % ("write %s %s" % (final["first"], final["last"]) if final else "post a no-change note")
            out.append(res)
            continue
        try:
            if final:
                owner = api.get_owner(p["owner_uuid"])
                if ((owner.get("first_name") or "") != p.get("was_first") or (owner.get("last_name") or "") != p.get("was_last")
                        or (owner.get("company") or "") != p.get("was_company")):
                    res["why"] = "the owner changed since the table: left alone"
                    out.append(res)
                    continue
                backup_dir.mkdir(parents=True, exist_ok=True)
                (backup_dir / ("owner_%s_%s.json" % (p["owner_uuid"], TODAY().isoformat()))).write_text(
                    json.dumps(owner, indent=2, default=str), encoding="utf-8")
                api.update_owner_name(p["owner_uuid"], final["first"], final["last"])      # company kept, read back
                back = api.get_owner(p["owner_uuid"])
                if (back.get("first_name") or "").lower() != final["first"].lower() or \
                        (back.get("last_name") or "").lower() != final["last"].lower():
                    res["why"] = "the name did not stick (reads %s %s)" % (back.get("first_name"), back.get("last_name"))
                    out.append(res)
                    continue
                res["final"] = final          # written and read back: logged for undo even if a board post fails
                if (back.get("company") or "") != (p.get("was_company") or ""):
                    res["why"] = "WARNING: the trust name changed on write (was %r, reads %r)" % (p.get("was_company"), back.get("company"))
                p["final"] = final
                text = _post_text(p, day)
            else:
                text = _nochange_text(p, day)
            posted = []
            for pr in props:
                if final:
                    got = (api.get_property(pr["record_uuid"]).get("owner") or {})
                    if (got.get("first_name") or "").lower() != final["first"].lower():
                        res["why"] = (res["why"] + "; " if res["why"] else "") + "property %s does not show the new name" % pr["street"]
                api.post_property_message_board(pr["record_uuid"], text)
                board = api.get_property_message_board(pr["record_uuid"]) or []
                head = text.splitlines()[0]
                posted.append(any(head in str(m.get("message") or "") for m in board[:10]))
            res["done"] = all(posted)
            res["boards"] = "%d of %d read back" % (sum(posted), len(posted))
            res["final"] = final
        except Exception as e:  # noqa: BLE001
            res["why"] = "failed: %s" % str(e)[:150]
        out.append(res)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("propose", help="FREE: names, sources and the death check for each record; no writes")
    p.add_argument("--list", required=True, help="JSON list of {record_uuid, street, city}")
    p.add_argument("--out", required=True)
    a = sub.add_parser("apply", help="write only the decided names (dry run until --commit)")
    a.add_argument("--list", required=True, help="the proposals, each with a decision")
    a.add_argument("--out", required=True)
    a.add_argument("--commit", action="store_true")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    logging.getLogger("ddgs").setLevel(logging.ERROR)
    rows = json.loads(Path(args.list).read_text(encoding="utf-8"))
    if args.cmd == "propose":
        res = propose(rows)
    else:
        res = apply(rows, commit=args.commit)
    Path(args.out).write_text(json.dumps(res, indent=2, default=str), encoding="utf-8")
    print("%s: %d item(s)" % (args.cmd, len(res)))
    return 0


if __name__ == "__main__":
    sys.exit(main())

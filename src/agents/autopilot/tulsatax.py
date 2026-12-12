"""Tulsa County back taxes for one house, for the lead encumbrances stage (Stonebridge, Jeff 2026-12-11).

Two public county sites, plain web requests:
  1. the Tulsa County Assessor (assessor.tulsacounty.org): the address finds the ONE parcel at that
     house and its owner of record. The search is a loose word match, so a parcel counts only when its
     house number, street and direction agree and exactly one survives (foreclosure_checks.assessor_owner,
     the same rule the foreclosure backfill uses). No match or two matches is said, never guessed.
  2. the Tulsa County Treasurer (oktaxrolls.com): the owner's unpaid bills, kept to that parcel.

The Treasurer's searches sit behind Cloudflare Turnstile since 2026-10-27 (HTTP 403 "captcha_required").
The page posts a Turnstile token to /verify-human and the session is then let through. The token comes
from 2Captcha (CAPTCHA_API_KEY; Jeff 2026-12-11: "use scrapfly or 2captcha"), about $0.0015 a solve,
and one solve unlocks the session for every lookup of the run (tested 2026-12-11: solved in 24 s,
verify-human 200 {"ok":true}, two searches let through).

BACK TAXES = unpaid bills for a tax year BEFORE the current calendar year. Oklahoma's bill for a year is
due December 31 and late from January 1, so in December 2026 the 2026 bill is unpaid but not late;
counting it would mark nearly every house behind (Ty's lesson: 1,274 of 1,451 wrongly). In January 2027
the 2026 bill counts. City and school levies are on the same county bill, so there is no separate city tax.

The contract is taxwatch.county_tax's: {"amount", "years", "account", "address"}, None when there is no
parcel at the house, Unreadable when the house is found but its bills cannot be told, OSError when a
site does not answer (try again later).
"""
from __future__ import annotations

import json
import logging
import os
import re
import sys
import time
import urllib.parse
from datetime import datetime
from pathlib import Path

from .taxwatch import Unreadable

SRC = Path(__file__).resolve().parents[2]
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

log = logging.getLogger(__name__)

COUNTIES = {"tulsa"}
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
ASSESSOR_URL = "https://assessor.tulsacounty.org/Property/Search?terms={terms}&filterTag=null"
TREASURER = "https://oktaxrolls.com"
TREASURER_PAGE = TREASURER + "/searchTaxRoll/Tulsa"
SEARCH_URL = TREASURER + "/searchResult/Tulsa/owner_name"
VERIFY_URL = TREASURER + "/verify-human"
SITEKEY = "0x4AAAAAAFK5zwv9vf29dG1N"         # read live from the page each unlock; this is the fallback
TIMEOUT_S = 40
SESSION_MAX_S = 20 * 60                     # an unlocked session is reused this long, then unlocked again
_JS_DATE_RE = re.compile(r"new Date\([^)]*\)")

# Stand-ins the selftest sets, so no test reaches a county site or 2Captcha. None = the real one.
ASSESSOR = None     # (terms) -> list of Assessor grid records
UNPAID = None       # (owner name, unpaid_only) -> list of {"tax_year", "parcel_id", "amount"}

_session = {"s": None, "at": 0.0, "solves": 0}


# ---------------------------------------------------------------------- the Assessor
def _grid(html: str) -> list:
    """The DevExpress grid's dataSource array out of an Assessor search page (a JS literal, not JSON;
    the same parse as tulsa_assessor._extract_grid_records, which this box cannot import because that
    module loads Playwright)."""
    start = -1
    for m in re.finditer(r'"data":\[', html):
        if "AccountNo" in html[m.end() - 1:m.end() + 3000]:
            start = m.end() - 1
            break
    if start < 0:
        return []
    depth, in_str, esc = 0, False, False
    for j in range(start, len(html)):
        ch = html[j]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "[":
            depth += 1
        elif ch == "]":
            depth -= 1
            if depth == 0:
                try:
                    return json.loads(_JS_DATE_RE.sub("null", html[start:j + 1]))
                except ValueError:
                    raise Unreadable("the Assessor's results could not be read")
    return []


def assessor_search(terms: str) -> list:
    if ASSESSOR is not None:
        return ASSESSOR(terms)
    import requests
    try:
        r = requests.get(ASSESSOR_URL.format(terms=urllib.parse.quote(terms)), headers={"User-Agent": UA},
                         timeout=TIMEOUT_S)
    except requests.RequestException as exc:
        raise OSError("the Tulsa County Assessor did not answer (%s)" % type(exc).__name__)
    if r.status_code >= 500:
        raise OSError("the Tulsa County Assessor answered HTTP %d" % r.status_code)
    if r.status_code != 200:
        raise Unreadable("the Tulsa County Assessor answered HTTP %d" % r.status_code)
    return [x for x in _grid(r.text) if isinstance(x, dict) and x.get("AccountNo")]


def parcel_owner(street: str) -> tuple[str | None, str, str]:
    """(owner of record, why not, Assessor account) for the one parcel at this street."""
    import foreclosure_checks
    import siftmap_address
    return foreclosure_checks.assessor_owner(street, search=assessor_search, parse_street=siftmap_address.parse_street)


# ---------------------------------------------------------------------- the Treasurer
def _solve(sitekey: str) -> str:
    key = os.environ.get("CAPTCHA_API_KEY", "").strip()
    if not key:
        raise Unreadable("CAPTCHA_API_KEY is not set, so the Treasurer's captcha cannot be passed")
    from twocaptcha import TwoCaptcha
    try:
        got = TwoCaptcha(key).turnstile(sitekey=sitekey, url=TREASURER_PAGE, action="records", useragent=UA)
    except Exception as exc:  # noqa: BLE001  (2Captcha's own errors: out of balance, unsolvable, timeout)
        raise Unreadable("2Captcha could not pass the Treasurer's captcha (%s)" % str(exc)[:60])
    _session["solves"] += 1
    return str(got.get("code") or "")


def _unlocked(fresh: bool = False):
    import requests
    s = _session["s"]
    if s is not None and not fresh and time.time() - _session["at"] < SESSION_MAX_S:
        return s
    s = requests.Session()
    s.headers.update({"User-Agent": UA, "Referer": TREASURER_PAGE})
    try:
        page = s.get(TREASURER_PAGE, timeout=TIMEOUT_S).text
        m = re.search(r'"siteKey":"([^"]+)"', page)
        token = _solve(m.group(1) if m else SITEKEY)
        v = s.post(VERIFY_URL, data={"token": token}, headers={"X-Requested-With": "XMLHttpRequest"}, timeout=TIMEOUT_S)
    except requests.RequestException as exc:
        raise OSError("the Tulsa County Treasurer did not answer (%s)" % type(exc).__name__)
    if v.status_code != 200:
        raise Unreadable("the Treasurer refused the captcha answer (HTTP %d)" % v.status_code)
    _session.update(s=s, at=time.time())
    return s


def _money(v) -> float | None:
    s = re.sub(r"<[^>]+>", "", str(v or "")).replace(",", "").replace("$", "").strip()
    try:
        return float(s)
    except ValueError:
        return None


def _search(owner: str, unpaid_only: bool) -> list[dict]:
    """The owner's real-estate rows on the roll: [{"tax_year", "parcel_id", "amount"}]."""
    if UNPAID is not None:
        return UNPAID(owner, unpaid_only)
    import requests
    last, first, business = owner_parts(owner)
    params = {"from_years": "2019", "to_year": str(datetime.now().year), "first_name": first, "last_name": last,
              "business_owner_name": business, "show_unpaid_only": "1" if unpaid_only else "0",
              "total_record": "999999", "show_records": "500"}
    data = {"draw": "1", "start": "0", "length": "500", "search[value]": "", "search[regex]": "false"}
    for attempt in (0, 1):
        s = _unlocked(fresh=bool(attempt))
        try:
            r = s.post(SEARCH_URL, params=params, data=data, headers={"X-Requested-With": "XMLHttpRequest"},
                       timeout=TIMEOUT_S)
        except requests.RequestException as exc:
            raise OSError("the Tulsa County Treasurer did not answer (%s)" % type(exc).__name__)
        if r.status_code == 403 and "captcha" in r.text[:300].lower() and not attempt:
            continue                                     # the session lapsed: unlock once more, one more solve
        if r.status_code >= 500:
            raise OSError("the Tulsa County Treasurer answered HTTP %d" % r.status_code)
        if r.status_code != 200:
            raise Unreadable("the Treasurer's search answered HTTP %d" % r.status_code)
        try:
            rows = r.json().get("data") or []
        except ValueError:
            raise Unreadable("the Treasurer's search did not answer with data")
        out = []
        for row in rows:
            if not isinstance(row, list) or len(row) < 6 or str(row[4]).strip() != "Real Estate":
                continue
            try:
                year = int(str(row[0]).strip())
            except ValueError:
                continue
            due = _money(row[6]) if len(row) > 6 else None
            out.append({"tax_year": year, "parcel_id": str(row[3]).strip(),
                        "amount": due if due is not None else (_money(row[5]) or 0.0)})
        return out
    raise Unreadable("the Treasurer kept asking for the captcha")


def owner_parts(owner: str) -> tuple[str, str, str]:
    """(last, first, business) as the Treasurer's search takes them. "DRUKTENIS, JOHN C AND CHERYL J" is a
    person, last DRUKTENIS first JOHN; a name with no comma ("SMITH FAMILY TRUST") is searched whole."""
    o = " ".join(str(owner or "").split())
    if "," in o:
        last, rest = o.split(",", 1)
        first = (rest.split() or [""])[0]
        return last.strip(), first.strip(), ""
    return "", "", o


def _digits(v) -> str:
    return re.sub(r"\D", "", str(v or ""))


def same_parcel(account: str, parcel_id: str) -> bool:
    a, p = _digits(account), _digits(parcel_id)
    return bool(a) and bool(p) and (a == p or a.endswith(p) or p.endswith(a))


# ---------------------------------------------------------------------- the lookup
def county_tax(street: str, county: str, owner: str = "", now: datetime | None = None) -> dict | None:
    if str(county or "").strip().lower().replace(" county", "") not in COUNTIES:
        from .taxwatch import NoRoll
        raise NoRoll("no county roll is wired for %s" % (county or "this county"))
    holder, why, account = parcel_owner(street)
    if holder is None:
        if why.startswith("no Assessor parcel matched") or why.startswith("no house number"):
            return None
        raise Unreadable("the Assessor could not pin one parcel (%s)" % why)
    every = [r for r in _search(holder, unpaid_only=False) if same_parcel(account, r["parcel_id"])]
    if not every:
        # A zero here must not read as "nothing owed": the parcel is simply not found under that name.
        raise Unreadable("the Treasurer's roll does not list parcel %s under %s" % (account, holder))
    this_year = (now or datetime.now()).year
    late = [r for r in _search(holder, unpaid_only=True)
            if same_parcel(account, r["parcel_id"]) and r["tax_year"] < this_year and (r["amount"] or 0) > 0]
    return {"amount": round(sum(r["amount"] for r in late), 2), "years": [str(y) for y in sorted({r["tax_year"] for r in late})],
            "account": account, "address": street, "owner": holder}


def solves() -> int:
    """2Captcha solves this process has paid for (about $0.0015 each)."""
    return int(_session["solves"])

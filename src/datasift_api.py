"""DataSift/REISift REST API client (Open API key auth, early access).

Distinct from datasift_uploader.py's Playwright automation — this talks
directly to the documented REST API instead of clicking through app.reisift.io.

Two base URLs share the same Api-Key header:
    Core:    https://apiv2.reisift.io   (properties, owners, tags, lists,
             filter presets, custom fields, skip trace, activity)
    SiftMap: https://map.reisift.io     (nationwide search, map filters)

Operating rules baked in throughout, per the documented API contract:
    - Verify the data, never the exit code — every write function here reads
      back what it wrote rather than trusting a 200/201.
    - Single-threaded, ~2 req/s, exponential backoff honoring Retry-After.
      Measured: 6 threads/~7rps 429'd 529 of 740 requests; 1 thread/~2rps
      with backoff completed cleanly. Do not raise concurrency casually.
    - Tags are always an array. A comma-joined string creates one literal tag.
    - Entity (business) owners omit first_name/last_name entirely rather than
      sending "" — the API hard-rejects a blank first_name with a 400.
    - Dedupe with POST .../exists/ before every create; batch work uses
      bulk-create once, never create-in-a-loop.

Two auth schemes:
    - `Authorization: Api-Key <key>` — every read route, plus tags, notes,
      custom fields, skip trace, phone tags.
    - `Authorization: Bearer <JWT>` — required by `bulk-create`. Minted via
      POST /api/token/ with DATASIFT_EMAIL/PASSWORD.

  Both MUST resolve to the same DataSift user. On 2026-08-21 they had
  silently drifted apart: the Api-Key belonged to a different team seat than
  the JWT, so the pipeline wrote as two different people depending on which
  call it made. Re-issuing the key under the account owner's login fixed it.
  If either credential is ever swapped, call whoami() on both and compare the
  returned user *uuid*, not just the email.

THE CREATION RULE, settled by single-variable tests 2026-08-21:

    *** Create ONLY via bulk_create_properties(), even for a single record
        (total: 1 is valid). Never via create_property(). ***

  DataSift keeps a primary DB and a separate Elasticsearch index. The CRM web
  UI — the only surface the team actually works from — reads ES. Individual
  `POST` creates write the DB alone: they return 201 with a real, correct,
  uuid-retrievable record that never appears in the CRM. bulk-create runs
  through the activity/job queue, which indexes into ES, and shows up
  normally.

  This began as an A/B that confounded endpoint with auth (bulk+JWT visible,
  individual+Api-Key invisible). Both alternatives have since been eliminated
  one variable at a time:
    - auth is not it: an individual create made with the account owner's own
      JWT returned 201, reached the API list index, and still could not be
      found in that same owner's CRM UI.
    - the mount is not it: /api/internal/property/ and
      /api/internal/properties/property/ both behave that way.
    - record `type` is not it: bulk-created records on equally fake addresses
      index as `incomplete` too, and are visible.

  Corollary worth internalizing: a 201, a uuid, and a clean read-back by uuid
  are TOGETHER still not evidence a record is usable. Only presence in a
  list/search surface is. This module's history is a chain of confident
  conclusions drawn from exactly that insufficient evidence.

  Third mount warning: bare `POST /property/` returns 403 on this account for
  GET, OPTIONS and POST alike, under both auth schemes including a super-admin
  key, while /api/internal/property/ returns 200 on the same credentials.
  Not a role ceiling and not fixable by switching seats; that mount is simply
  not available here. Re-verified live 2026-08-26. It is worth knowing because
  Ty's datasift_api_upload.py creates against it, so that script cannot run
  as-is here. That file is kept as a verbatim upstream reference copy and is
  NEVER to be deleted or edited in place -- see its own header.
"""

import json as _json
import logging
import re
import threading
import time
from typing import Any

import requests

import board_sign

import config

logger = logging.getLogger(__name__)

CORE_BASE = config.DATASIFT_API_CORE_BASE
SIFTMAP_BASE = config.DATASIFT_API_SIFTMAP_BASE

# ~83 calls/min. DataSift allows 120/min AND 5,000/hr per account, and the
# live SMS agent shares this account: it re-reads DataSift before every send
# and HOLDS the text when that read fails. Single-threaded, request latency
# kept the real rate well under 120; with parallel workers (2026-12-01) the
# pacer is the real ceiling, so leave headroom for the SMS agent.
_MIN_INTERVAL_SECONDS = 0.72
_last_request_at = 0.0

_JWT_REFRESH_SECONDS = 30 * 60  # re-mint well inside the ~48h expiry, per docs' own guidance
_jwt_access_token: str | None = None
_jwt_minted_at = 0.0


class DataSiftAPIError(Exception):
    """Raised when a DataSift API call fails after retries or credentials are missing."""


# ── Core request plumbing ────────────────────────────────────────────

def _mint_jwt() -> str:
    if not config.DATASIFT_EMAIL or not config.DATASIFT_PASSWORD:
        raise DataSiftAPIError("DATASIFT_EMAIL/DATASIFT_PASSWORD not set — required to mint a JWT")
    resp = requests.post(f"{CORE_BASE}/api/token/", json={
        "email": config.DATASIFT_EMAIL, "password": config.DATASIFT_PASSWORD,
    }, timeout=30)
    if not resp.ok:
        raise DataSiftAPIError(f"JWT mint failed: {resp.status_code}: {resp.text[:300]}")
    return resp.json()["access"]


def _get_jwt() -> str:
    global _jwt_access_token, _jwt_minted_at
    if not _jwt_access_token or (time.monotonic() - _jwt_minted_at) > _JWT_REFRESH_SECONDS:
        _jwt_access_token = _mint_jwt()
        _jwt_minted_at = time.monotonic()
        logger.info("Minted a fresh DataSift JWT")
    return _jwt_access_token


def _headers(has_body: bool, auth: str = "api_key") -> dict:
    if auth == "jwt":
        headers = {"Authorization": f"Bearer {_get_jwt()}", "Accept": "application/json"}
    else:
        if not config.DATASIFT_API_KEY:
            raise DataSiftAPIError("DATASIFT_API_KEY not set in .env")
        headers = {
            "Authorization": f"Api-Key {config.DATASIFT_API_KEY}",
            "Accept": "application/json",
        }
    if has_body:
        headers["Content-Type"] = "application/json"
    return headers


_pace_lock = threading.Lock()


def _pace() -> None:
    """Enforce the ~2 req/s ceiling before every call, across ALL threads.

    2026-12-01: the trace pipeline now works several records at once. Each
    thread reserves the next free slot under the lock and sleeps outside it,
    so N threads together still never exceed one call per
    _MIN_INTERVAL_SECONDS (DataSift allows 120/min per account).
    """
    global _last_request_at
    with _pace_lock:
        now = time.monotonic()
        slot = max(now, _last_request_at + _MIN_INTERVAL_SECONDS)
        _last_request_at = slot
    if slot > now:
        time.sleep(slot - now)


def _is_connect_failure(exc: Exception) -> bool:
    """True when the request never reached DataSift (DNS / connect refused /
    connect timeout). Only then is it safe to retry a WRITE: nothing was sent,
    so a retry cannot double-submit (a second skip-trace charge, a duplicate
    board post). A read timeout after sending is NOT safe for a write."""
    if isinstance(exc, requests.exceptions.ConnectTimeout):
        return True
    if isinstance(exc, requests.exceptions.ConnectionError):
        text = repr(exc)
        return any(k in text for k in ("NewConnectionError", "NameResolutionError",
                                        "Failed to resolve", "getaddrinfo failed",
                                        "Failed to establish a new connection"))
    return False


_DRY_RUN = False


def set_dry_run(enabled: bool) -> None:
    """Global kill-switch for every mutating call in this module.

    When on, writes are logged and return a `{"_dry_run": True, ...}` descriptor
    instead of touching the CRM; reads pass through normally. Adopted from
    Tyler Austin's crm_api.py, which defaults every write to dry_run=True.

    Implemented as one interception point in _request() rather than a kwarg on
    thirty functions, so a new write function is covered automatically instead
    of being safe only if its author remembered.
    """
    global _DRY_RUN
    _DRY_RUN = enabled
    logger.warning("DataSift API dry-run mode %s", "ENABLED" if enabled else "DISABLED")


def is_dry_run() -> bool:
    return _DRY_RUN


_MUTATING_METHODS = {"POST", "PATCH", "PUT", "DELETE"}


def _request(method: str, url: str, *, json_body: Any = None,
             params: dict | None = None, max_retries: int = 5,
             timeout: int = 30, auth: str = "api_key",
             mutating: bool | None = None) -> dict | list | None:
    """One paced, retried HTTP call. Returns parsed JSON, or None for empty/204 bodies.
    auth="jwt" for the handful of endpoints (bulk-create) that reject the Api-Key scheme.

    `mutating` overrides the method-based guess — pass False for the read-only
    endpoints that happen to use POST (exists/, compile-filter/), so dry-run
    mode doesn't stub out a lookup the caller needs a real answer from.
    """
    if mutating is None:
        mutating = method.upper() in _MUTATING_METHODS
    # Jeff 2026-12-21: a program's message board post is signed ("Claude here,"); a board read comes back
    # with our signatures taken off, so every "already posted?" check keeps comparing the bare text.
    json_body = board_sign.sign_request(method, url, json_body)
    if _DRY_RUN and mutating:
        logger.info("DRY RUN - would %s %s%s", method, url,
                     f" body={_json.dumps(json_body)[:300]}" if json_body is not None else "")
        return {"_dry_run": True, "method": method, "url": url, "body": json_body}

    delay = 2.0
    # 2026-12-01: a wifi drop mid-run killed a 119-record trace AFTER it had
    # paid Tracerfy and submitted DataSift. Connection failures now wait it
    # out (~4.5 min in total) instead of crashing. Writes are retried only
    # when the request provably never left the machine.
    net_waits = [5, 10, 20, 30, 45, 60, 60, 60]
    net_attempt = 0
    attempt = 0
    while attempt < max_retries:
        attempt += 1
        _pace()
        try:
            resp = requests.request(
                method, url, headers=_headers(has_body=json_body is not None, auth=auth),
                json=json_body, params=params, timeout=timeout,
            )
        except (requests.exceptions.ConnectionError, requests.exceptions.Timeout) as e:
            retryable = (not mutating) or _is_connect_failure(e)
            if not retryable or net_attempt >= len(net_waits):
                raise
            wait = net_waits[net_attempt]
            net_attempt += 1
            attempt -= 1   # network waits do not use up the 429/5xx budget
            logger.warning("DataSift API unreachable (%s), retrying in %ds [%d/%d]: %s",
                           type(e).__name__, wait, net_attempt, len(net_waits), url)
            time.sleep(wait)
            continue
        if resp.status_code == 429:
            wait = delay
            retry_after = resp.headers.get("Retry-After")
            if retry_after:
                try:
                    wait = max(wait, float(retry_after))
                except ValueError:
                    pass
            logger.warning("DataSift API rate limited (429), waiting %.0fs [%d/%d]: %s",
                            wait, attempt, max_retries, url)
            time.sleep(wait)
            delay = min(delay * 2, 30)
            continue
        if resp.status_code >= 500 and attempt < max_retries:
            logger.warning("DataSift API server error (%d), retrying in %.0fs: %s",
                            resp.status_code, delay, url)
            time.sleep(delay)
            delay = min(delay * 2, 30)
            continue
        if not resp.ok:
            raise DataSiftAPIError(
                f"{method} {url} -> {resp.status_code}: {resp.text[:500]}"
            )
        if resp.status_code == 204 or not resp.content:
            return None
        return board_sign.strip_response(method, url, resp.json())
    raise DataSiftAPIError(f"Gave up on {method} {url} after {max_retries} attempts (rate limited)")


def _page_items(body: dict) -> list:
    return body.get("data", body.get("results", []))


def get_all(url: str, params: dict | None = None, *, siftmap_style: bool = False,
            page_size: int = 100, max_pages: int = 500) -> list[dict]:
    """Walk a paginated list endpoint to completion.

    Core API uses limit/offset with a `count` total; SiftMap uses
    offset/page_size with a `next` cursor. Pass siftmap_style=True for the
    latter.
    """
    params = dict(params or {})
    items: list[dict] = []
    if not siftmap_style:
        params["limit"] = page_size
        offset = 0
        for _ in range(max_pages):
            params["offset"] = offset
            body = _request("GET", url, params=params) or {}
            page = _page_items(body)
            items.extend(page)
            count = body.get("count", len(items))
            offset += page_size
            if offset >= count or not page:
                break
    else:
        params["page_size"] = page_size
        params["offset"] = 0
        for _ in range(max_pages):
            body = _request("GET", url, params=params) or {}
            page = _page_items(body)
            items.extend(page)
            if not body.get("next"):
                break
            params["offset"] += page_size
    return items


def whoami() -> dict:
    """Sanity-check the API key. Returns the user profile (uuid, name, email, role)."""
    return _request("GET", f"{CORE_BASE}/api/internal/user/")


# ── Properties ────────────────────────────────────────────────────────

def property_exists(*, reapi_id: str | None = None, sift_id: str | None = None) -> dict | None:
    """Dedupe gate: check whether a property already exists before creating one."""
    if not reapi_id and not sift_id:
        raise ValueError("property_exists requires reapi_id or sift_id")
    body: dict = {}
    if reapi_id:
        body["reapi_id"] = reapi_id
    if sift_id:
        body["sift_id"] = sift_id
    return _request("POST", f"{CORE_BASE}/api/internal/property/exists/", json_body=body, mutating=False) or None


def search_by_address(address_prefix: str, *, limit: int = 10, offset: int = 0,
                       ordering: str = "-list_count",
                       property_type: str = "clean") -> list[dict]:
    """Search properties by address prefix. **This actually works** — verified
    live 2026-08-21 with a control: a real prefix returns exactly its record,
    a gibberish prefix returns 0.

    Uses the undocumented POST-as-GET pattern: POST to the list endpoint with
    header `x-http-method-override: GET` and an Elasticsearch-style body. Found
    in Tyler Austin's FCRE crm_api.py, where it runs in production.

    This supersedes the long-standing claim that no address search exists. That
    claim was true of the `search=` *query parameter*, which the endpoint
    silently ignores (returning the same unfiltered page for any value — which
    is exactly why it looked like a lagging index for so long). The POST body
    form is a different mechanism and genuinely filters.

    Consequences worth acting on:
      - Cross-run dedupe is solved. A record created in an earlier process can
        now be found by address.
      - Prefer this over the duplicate-400 trick in create_property(), which
        CREATES an invisible orphan when the address does not already exist.
      - Prefer this over the local uuid map in datasift_uploader.

    `property_type` filters server-side: "clean" will NOT match records that
    failed address validation — pass "incomplete" for those, or None to skip
    the filter. Match is a PREFIX, so pass the leading portion of the street
    ("17642 S Tacoma"), not a full normalized address.
    """
    must: dict = {"search": f"address_prefix:{address_prefix}"}
    if property_type:
        must["property_type"] = property_type
    body = {"limit": limit, "offset": offset, "ordering": ordering,
            "query": {"must": must}}
    headers = _headers(has_body=True, auth="api_key")
    headers["x-http-method-override"] = "GET"
    # A 429 here used to raise straight away, and find_property_by_address turned
    # that into "no record": on 2026-11-02 it skipped 11 rows' duplicate check and
    # let 8 records through the equity gate unchecked. Wait it out like _request does.
    for attempt in range(1, 7):
        _pace()
        resp = requests.post(f"{CORE_BASE}/api/internal/property/",
                             headers=headers, json=body, timeout=45)
        if resp.status_code != 429 or attempt == 6:
            break
        hint = re.search(r"available in (\d+) second", resp.text)
        time.sleep((int(hint.group(1)) if hint else 2 ** attempt) + 1)
    if not resp.ok:
        raise DataSiftAPIError(
            f"search_by_address({address_prefix!r}) -> {resp.status_code}: {resp.text[:300]}")
    return _page_items(resp.json() or {})


def _pick_best(results: list[dict]) -> dict:
    """Duplicate resolution: prefer a record with a non-null `status` — those
    are the actively managed leads. Tyler's rule; adopted as-is."""
    with_status = [r for r in results if r.get("status")]
    return (with_status or results)[0]


#: The server rewrites streets on write — "4920 South Troost Avenue" is stored
#: as "4920 S Troost Ave", "17642 S Tacoma Ave" as "17642 S Tacoma St". So a
#: prefix built from the caller's own wording will miss. Normalize both sides
#: and match on the house number, which is the one stable token.
_STREET_ABBR = {
    "NORTH": "N", "SOUTH": "S", "EAST": "E", "WEST": "W",
    "NORTHEAST": "NE", "NORTHWEST": "NW", "SOUTHEAST": "SE", "SOUTHWEST": "SW",
    "STREET": "ST", "AVENUE": "AVE", "DRIVE": "DR", "ROAD": "RD",
    "PLACE": "PL", "LANE": "LN", "COURT": "CT", "BOULEVARD": "BLVD",
    "CIRCLE": "CIR", "TERRACE": "TER", "PARKWAY": "PKWY", "TRAIL": "TRL",
    "HIGHWAY": "HWY", "SUITE": "STE", "APARTMENT": "APT",
    "AV": "AVE", "BV": "BLVD",           # the Assessor's spellings
}


_STREET_SUFFIXES = {"ST", "AVE", "DR", "RD", "PL", "LN", "CT", "BLVD", "CIR",
                    "TER", "PKWY", "TRL", "HWY", "WAY", "LOOP", "PT", "RUN"}

#: Trailing directionals the server sometimes drops on write. Only ever used
#: for a LAST-RESORT unique match — in Tulsa "E 56th St S" and "E 56th St N"
#: are different streets, so these must never be collapsed silently.
_DIRECTIONALS = {"N", "S", "E", "W", "NE", "NW", "SE", "SW"}


_ORDINAL_RE = re.compile(r"^(\d+)(?:ST|ND|RD|TH)$")


def _norm_street(street: str) -> str:
    """Uppercase, abbreviate, and drop ordinal suffixes ("12TH" -> "12").

    The Assessor writes numbered Tulsa streets without the ordinal
    ("3012 S 12 ST E") while the server stores "3012 S 12Th St" - the same
    house, read as "never created" (300s timeout, twice, then a record with no
    notes or Message Board). Caught live 2026-09-21 on Sherman, PB-2026-777.
    Both sides pass through here, so stripping it on both makes them agree.
    """
    toks = re.sub(r"[^\w\s]", " ", (street or "").upper()).split()
    out = []
    for t in toks:
        m = _ORDINAL_RE.match(t)
        out.append(m.group(1) if m else _STREET_ABBR.get(t, t))
    # Tulsa numbered avenues are written both ways round: "449 S 112th Ave E"
    # and "449 S 112th East Ave" are the same house, and the server stores
    # whichever it likes. Put the directional AFTER the street type so both
    # read "449 S 112 AVE E". Only after a numbered street name, where the
    # directional cannot be part of the name. 3 of 33 probate records read as
    # "not found" on 2026-10-08 before this.
    if (len(out) >= 4 and out[-3].isdigit() and out[-2] in _DIRECTIONALS
            and out[-1] in _STREET_SUFFIXES):
        out[-2], out[-1] = out[-1], out[-2]
    return " ".join(out)


def address_key(street: str, city: str) -> str:
    """The canonical "street|city" key for matching an address we SENT against
    one the server STORED.

    Must be the single definition. wait_for_properties() builds its result
    keys with this, and callers index into that result with it; when the two
    were separate copies they drifted into a bare lower() on one side, and a
    server-side rewrite ("11300 N 118th E Ave" stored as "11300 N 118Th East
    Ave") then read as "the record was never created" — through a full
    timeout and a pointless retry. Verified live 2026-08-31.
    """
    return f"{_norm_street(street)}|{(city or '').strip().lower()}"


def _strip_suffix(normalized: str) -> str:
    """Drop a trailing street-type token ("17642 S TACOMA ST" -> "17642 S TACOMA")."""
    toks = normalized.split()
    if len(toks) > 2 and toks[-1] in _STREET_SUFFIXES:
        toks = toks[:-1]
    return " ".join(toks)


def _strip_dir(normalized: str) -> str:
    """Drop a trailing directional ("1752 E 56TH ST S" -> "1752 E 56TH ST").

    The server drops it on write (verified live 2026-09-04 and 2026-09-11).
    Only ever used to accept a UNIQUE match: in Tulsa "E 56th St S" and
    "E 56th St N" are different streets.
    """
    toks = normalized.split()
    if len(toks) > 2 and toks[-1] in _DIRECTIONALS:
        toks = toks[:-1]
    return " ".join(toks)


def _street_parts(normalized: str) -> tuple[str, str | None, str | None, str]:
    """(house number, leading directional, trailing directional, street name with
    its type and its spaces removed), from a _norm_street() string."""
    toks = normalized.split()
    house, rest = (toks[0], toks[1:]) if toks else ("", [])
    lead = rest.pop(0) if len(rest) > 1 and rest[0] in _DIRECTIONALS else None
    trail = rest.pop() if len(rest) > 1 and rest[-1] in _DIRECTIONALS else None
    if len(rest) > 1 and rest[-1] in _STREET_SUFFIXES:
        rest.pop()
    # _norm_street shortened "South" to "S", which "SOUTHPARK" never was.
    full = {"N": "NORTH", "S": "SOUTH", "E": "EAST", "W": "WEST"}
    return house, lead, trail, "".join(full.get(t, t) for t in rest)


def _is_server_rewrite(sent: str, stored: str) -> bool:
    """Could `stored` be what the server made of `sent`? Both _norm_street() strings.

    The server geocodes on write and can drop EITHER directional and re-space the
    name: sent "100 S MAPLE ST W", stored "100 Maple St"; sent "200 W OAKPARK BV S",
    stored "200 W Oak Park Blvd". A direction may be DROPPED but never CHANGED, since
    "E 56th St N" and "E 56th St S" are different streets. Callers also require the
    match to be unique. Four of 43 probate rows hit this on 2026-11-02: each record
    existed, read as "never created", and got no notes, no board and no trace.
    """
    s_house, s_lead, s_trail, s_name = _street_parts(sent)
    t_house, t_lead, t_trail, t_name = _street_parts(stored)
    return (bool(s_name) and s_house == t_house and s_name == t_name
            and t_lead in (None, s_lead) and t_trail in (None, s_trail))


def _bare_street(normalized: str) -> str:
    """Street with its trailing directional AND street type dropped.

    Order matters: directional FIRST, then street type. Reversed, the sent
    "1752 E 56TH ST S" keeps its "ST" (the trailing token is "S", not a street
    type, so _strip_suffix is a no-op) while the stored "1752 E 56TH ST" loses
    it - and the two never line up.

    One module-level definition, shared by find_property_by_address() and
    wait_for_properties(): when a match depends on both sides normalizing the
    same way, two copies drift and a real record reads as missing.
    """
    return _strip_suffix(_strip_dir(normalized))


def find_property_by_address(street: str, city: str = "", state: str = "", *,
                             strict: bool = False) -> dict | None:
    """Resolve one property by address, or None. Read-only — unlike the
    duplicate-400 trick, it never creates anything on a miss.

    Searches on the house number (the only token the server leaves alone) and
    then matches the full street client-side after normalizing both sides
    through _STREET_ABBR. Matching the caller's raw wording against the stored
    form fails on exactly the cases you would most want it to catch — verified
    live: "4920 South Troost Avenue" is stored as "4920 S Troost Ave".

    Checks both `property_type` buckets: "clean" first, then "incomplete",
    since a record whose address failed validation is invisible to the former.

    `strict=True` re-raises a failed search instead of returning None. Use it
    wherever "not found" lets something happen that a duplicate must never
    get (the foreclosure CRM duplicate check): a failed search is not a miss.
    """
    if not street or not street.split():
        return None
    house = street.split()[0]
    want = _norm_street(street)

    for ptype in ("clean", "incomplete"):
        try:
            results = search_by_address(house, property_type=ptype, limit=50)
        except DataSiftAPIError as e:
            logger.warning("search_by_address failed for %r: %s", house, e)
            if strict:
                raise
            return None

        def city_ok(addr):
            return (not city
                    or (addr.get("city") or "").strip().lower() == city.strip().lower())

        # Tier 1 — exact match on the normalized street.
        exact = [r for r in results
                 if _norm_street((r.get("address") or {}).get("street")) == want
                 and city_ok(r.get("address") or {})]
        if exact:
            return _pick_best(exact)

        # Tier 2 — ignore the street-type suffix. The server GEOCODES on write
        # and will correct a wrong one: "17642 S Tacoma Ave" was stored as
        # "17642 S Tacoma St" (verified live). Requiring the suffix to match
        # would miss exactly the records whose address we got slightly wrong,
        # which is the case worth catching. House number + street name + city
        # is specific enough to be safe; the suffix is the only thing dropped.
        loose = [r for r in results
                 if _strip_suffix(_norm_street((r.get("address") or {}).get("street"))) ==
                 _strip_suffix(want)
                 and city_ok(r.get("address") or {})]
        if loose:
            stored = (loose[0].get("address") or {}).get("street")
            logger.info("find_property_by_address: matched %r to stored %r "
                         "by ignoring the street suffix (server corrected it)",
                         street, stored)
            return _pick_best(loose)

        # Tier 3 — the server also DROPS a trailing directional: sent
        # "1752 E 56th St S", stored "1752 E 56Th St" (verified live
        # 2026-09-04). _strip_suffix does not help, because the trailing token
        # is a direction, not a street type.
        #
        # This is deliberately the most conservative tier. In Tulsa
        # "E 56th St S" and "E 56th St N" are DIFFERENT streets, so collapsing
        # the directional can genuinely point at the wrong property. It is
        # therefore only accepted when it resolves to exactly ONE candidate —
        # with two, there is no way to tell which was meant, and guessing
        # would put notes, tags and skip-trace spend on someone else's record.
        # Directional first, then street type - see _bare_street().
        want_nd = _bare_street(want)
        cands = [r for r in results
                 if _bare_street(_norm_street((r.get("address") or {}).get("street"))) == want_nd
                 and city_ok(r.get("address") or {})]
        if len(cands) == 1:
            stored = (cands[0].get("address") or {}).get("street")
            logger.info("find_property_by_address: matched %r to stored %r by "
                         "ignoring a trailing directional (server dropped it); "
                         "accepted because it was the only candidate",
                         street, stored)
            return cands[0]
        if len(cands) > 1:
            logger.warning(
                "find_property_by_address: %r matches %d records once a "
                "trailing directional is ignored (%s) — refusing to guess",
                street, len(cands),
                [(r.get("address") or {}).get("street") for r in cands[:4]])
            continue

        # Tier 4 - the server dropped a LEADING directional too, or re-spaced the
        # name. Same unique-candidate rule; see _is_server_rewrite().
        cands = [r for r in results
                 if _is_server_rewrite(want, _norm_street((r.get("address") or {}).get("street")))
                 and city_ok(r.get("address") or {})]
        if len(cands) == 1:
            logger.info("find_property_by_address: matched %r to stored %r (server "
                        "rewrote it; only candidate)", street,
                        (cands[0].get("address") or {}).get("street"))
            return cands[0]
        if len(cands) > 1:
            logger.warning("find_property_by_address: %r matches %d rewritten records "
                           "(%s) - refusing to guess", street, len(cands),
                           [(r.get("address") or {}).get("street") for r in cands[:4]])
    return None


def build_owner_payload(*, address: dict, first_name: str = "", last_name: str = "",
                         company: str = "", phones: list[dict] | None = None,
                         emails: list[dict] | None = None) -> dict:
    """Build an owner payload.

    `address` (the owner's mailing address) is required — confirmed live:
    omitting it 400s with `{"owner": {"address": ["This field is required."]}}`,
    which isn't documented in the API reference's create example.

    Entity (business) owners omit first_name/last_name entirely instead of
    sending "" — also confirmed live: the API 400s on a blank first_name, and
    the rejected keys aren't merely forbidden, they're absent from the entity
    shape. This is the fix for a real gap in the current CSV pipeline, where
    entity owners get blank name strings that the CSV importer tolerates but
    this API will not.
    """
    owner: dict = {"address": address, "phones": phones or [], "emails": emails or []}
    if company:
        owner["company"] = company
    else:
        owner["first_name"] = first_name
        owner["last_name"] = last_name
    return owner


def create_property(*, address: dict, owner: dict | None = None,
                     tags: list[str] | None = None, lists: str | list[str] | None = None,
                     status: dict | None = None, assigned_to: str | None = None) -> dict:
    """Create ONE property via the individual, synchronous endpoint.

    *** NOT A CREATION PATH. Use bulk_create_properties() instead. ***

    A record made here is written to the primary DB but never indexed into
    Elasticsearch, so it is invisible in the CRM web UI permanently — see the
    module docstring for the tests that established this. It returns a
    perfectly convincing 201 with a working uuid, which is exactly what makes
    it dangerous.

    Two legitimate uses remain, both of them deliberate:

    1. The duplicate-400 trick. Calling this for an address that ALREADY
       exists returns 400 naming the real uuid, which
       extract_existing_property_uuid() parses out. That is a genuine
       address-based existence check across process runs — the thing CLAUDE.md
       long claimed was impossible.

       CAUTION, and this is the whole reason it needs a warning: it is only
       safe on an address you are confident already exists. On an address
       that does NOT exist, this does not "fail to find" it — it CREATES it,
       as an invisible DB-only orphan, and squats the address so a later
       bulk-create of the same row is rejected as a duplicate. Never use it
       as a speculative lookup.

    2. Diagnostics, where DB-only creation is the thing being tested.

    Deliberately does NOT accept a `notes` kwarg: notes sent inline on create
    return 200 and are silently discarded. Use add_notes() after create.
    """
    payload: dict = {"address": address}
    if owner:
        payload["owner"] = owner
    if tags:
        payload["tags"] = tags
    if lists:
        payload["lists"] = lists
    if status:
        payload["status"] = status
    if assigned_to:
        payload["assigned_to"] = assigned_to
    created = _request("POST", f"{CORE_BASE}/api/internal/property/", json_body=payload)
    logger.info("Created property %s: %s", created.get("uuid"), address.get("street"))
    return created


_EXISTING_PROPERTY_UUID_RE = re.compile(r'"property":\s*\["([0-9a-fA-F-]{36})"\]')


def extract_existing_property_uuid(error: "DataSiftAPIError") -> str | None:
    """Parse the real uuid out of a `create_property()` 400 whose body is
    `{"non_field_errors": ["Property address already exists!"], "property": ["<uuid>"]}`.

    This dedupe check is the most reliable existence signal available —
    confirmed live 2026-08-19 to reflect a genuinely up-to-date store, unlike
    the list endpoint's search index, which can lag 10-15+ minutes or never
    catch up at all for some records. Returns None if the error isn't this
    specific shape (a real validation problem, not a duplicate)."""
    m = _EXISTING_PROPERTY_UUID_RE.search(str(error))
    return m.group(1) if m else None


#: Records per bulk-create call. The server's real ceiling is unknown — 6 is
#: the largest batch verified end to end. 100 is a deliberate guess well under
#: any plausible limit; lower it if large batches start returning short
#: `accepted` counts.
BULK_CHUNK_SIZE = 100


def bulk_create_properties(records: list[dict], *,
                            chunk_size: int = BULK_CHUNK_SIZE) -> list[dict]:
    """Create properties via the async JWT-only bulk-create job queue. THE
    creation path — see the module docstring.

    Splits into chunks and returns one job descriptor per chunk, so a caller
    can compare `accepted` against what it submitted.

    Schema notes, none documented, all confirmed live:
      - Requires `Authorization: Bearer <JWT>`; the Api-Key scheme 401s here
        specifically, even though it works on every other property endpoint.
      - Payload is `{"properties": [...], "total": N}`, not a bare list.
      - Returns 202 with `{"activity", "total", "accepted", "processed",
        "status": "enqueued"}` — a job receipt, NOT the created records. No
        uuids come back; resolve them with wait_for_properties().
      - `processed` is 0 at submit time and the job's own activity record is
        NOT retrievable: the returned activity uuid 404s on
        GET /api/internal/activity/{uuid}/, and bulk jobs never appear in
        that list (verified — `type=create_properties` returns 0 for an
        account with a completed bulk job). So there is no completion signal
        to poll. Confirm by looking for the records themselves.
    """
    if not records:
        return []
    jobs = []
    for i in range(0, len(records), chunk_size):
        chunk = records[i:i + chunk_size]
        job = _request(
            "POST", f"{CORE_BASE}/api/internal/property/bulk-create/",
            json_body={"properties": chunk, "total": len(chunk)}, auth="jwt",
        ) or {}
        accepted = job.get("accepted")
        if accepted is not None and accepted != len(chunk):
            logger.warning("bulk-create chunk %d: submitted %d but accepted %d",
                            i // chunk_size + 1, len(chunk), accepted)
        logger.info("bulk-create chunk %d/%d: %d records, activity=%s status=%s",
                     i // chunk_size + 1, (len(records) + chunk_size - 1) // chunk_size,
                     len(chunk), job.get("activity"), job.get("status"))
        jobs.append(job)
    return jobs


def _scan_page_matches(items: list[dict], remaining: set[str]) -> list[tuple[str, dict]]:
    """_scan_exact_and_directional, then any server rewrite (_is_server_rewrite)
    that is unique on both sides. Without this pass a rewritten address sits out
    the whole 300s timeout before the fallback lookup finds it."""
    hits = _scan_exact_and_directional(items, remaining)
    done = {k for k, _ in hits}
    used = {id(r) for _, r in hits}
    pairs: list[tuple[str, dict]] = []
    for rec in items:
        if id(rec) in used:
            continue
        addr = rec.get("address") or {}
        stored = _norm_street(addr.get("street"))
        city = (addr.get("city") or "").strip().lower()
        for k in remaining - done:
            street, _, want_city = k.partition("|")
            if want_city == city and _is_server_rewrite(street, stored):
                pairs.append((k, rec))
    for k, rec in pairs:
        if (sum(1 for a, _ in pairs if a == k) == 1
                and sum(1 for _, r in pairs if r is rec) == 1):
            logger.info("wait_for_properties: matched %r to stored %r (server rewrote it; "
                        "unique on both sides)", k, (rec.get("address") or {}).get("street"))
            hits.append((k, rec))
    return hits


def _scan_exact_and_directional(items: list[dict], remaining: set[str]) -> list[tuple[str, dict]]:
    """Match one page of the -created listing against the addresses still awaited.

    Returns (awaited_key, record) pairs in page order: exact address_key()
    matches first, then matches through a trailing directional the server
    dropped on write - sent "4529 E Xyler St N", stored "4529 E Xyler St"
    (verified live 2026-09-11). Before this, the scan looked straight at the
    brand-new record on every poll without recognising it, sat out the whole
    300s timeout, and the fallback lookup then found it and logged it as
    "pre-existing" - on the single newest record in the CRM. Every Tulsa
    address ending N/S/E/W paid that five minutes.

    The directional match is deliberately narrow, because in Tulsa
    "E 56th St N" and "E 56th St S" are different streets:
      - the SENT street must end in a directional and the STORED one must not
        (a stored street that still carries one is some other street);
      - the bare street+city must identify exactly ONE awaited address and
        exactly ONE otherwise-unmatched record on the page.
    Anything ambiguous is left to the timeout fallback, which applies the same
    unique-candidate rule across the whole account.
    """
    hits: list[tuple[str, dict]] = []
    unmatched: list[tuple[str, dict]] = []
    for rec in items:
        addr = rec.get("address") or {}
        key = address_key(addr.get("street"), addr.get("city"))
        (hits if key in remaining else unmatched).append((key, rec))

    exact = {k for k, _ in hits}
    awaited: dict[str, list[str]] = {}
    for k in remaining - exact:
        street, _, city = k.partition("|")
        if _strip_dir(street) != street:           # sent WITH a directional
            awaited.setdefault(f"{_bare_street(street)}|{city}", []).append(k)
    if not awaited:
        return hits

    on_page: dict[str, list[dict]] = {}
    for key, rec in unmatched:
        street, _, city = key.partition("|")
        if _strip_dir(street) == street:           # stored WITHOUT one
            on_page.setdefault(f"{_bare_street(street)}|{city}", []).append(rec)

    for bare, keys in awaited.items():
        recs = on_page.get(bare, [])
        if len(keys) == 1 and len(recs) == 1:
            logger.info("wait_for_properties: matched %r to stored %r by ignoring a "
                        "trailing directional (server dropped it; unique on both sides)",
                        keys[0], (recs[0].get("address") or {}).get("street"))
            hits.append((keys[0], recs[0]))
    return hits


def wait_for_properties(addresses: list[tuple[str, str]], *,
                         timeout_seconds: float = 300.0,
                         poll_seconds: float = 10.0,
                         verify_live: bool = False) -> dict[str, dict]:
    """Poll the property list until every (street, city) pair shows up, or
    the timeout expires. Returns {"street|city": record} for those found;
    missing addresses are simply absent, and the caller decides what to do.

    Why polling the list rather than an activity/job status: bulk-create's
    activity record is not retrievable (see bulk_create_properties). The
    records appearing IS the completion signal, and it is also the only
    signal that means what we actually care about — that they reached the
    index the CRM reads.

    Why not the duplicate-400 trick to resolve uuids: on an address the job
    has not written yet, that call CREATES an invisible DB-only orphan and
    squats the address. It is only safe on addresses known to exist.

    Matching is on normalized street+city because the server rewrites case and
    abbreviations ("4920 South Troost Avenue" comes back "4920 S Troost Ave",
    "17642 S Tacoma Ave" -> "17642 S Tacoma St"). A caller that needs to match
    its own input string must normalize the same way, or match loosely.

    **STALE-DELETE HAZARD.** The list index keeps returning a record for a
    while after it is deleted, so on a delete-then-recreate of the same
    address this can hand back the DEAD uuid — hit live 2026-08-21, where the
    follow-up GET 404'd. Pass verify_live=True to GET each candidate and keep
    only ones that actually resolve. It costs one extra request per address,
    and it also returns full detail records rather than the thinner list
    objects (the list omits `type` and `tags`), so prefer it whenever the
    result feeds subsequent per-uuid writes on an address that may have
    existed before.
    """
    # address_key(), not a bare lower(): the server rewrites abbreviations on
    # write in BOTH directions. "11300 N 118th E Ave" came back "11300 N
    # 118Th East Ave" (expansion), which a raw case-fold compare misses — it
    # read as "never indexed" for the full timeout, twice, on a record that
    # was in fact created and visible. The docstring above always claimed this
    # normalization; the code did not do it. Confirmed live 2026-08-31.
    norm = address_key

    # Keep the caller's original wording for each key — the fallback lookup
    # below needs a real street/city, not the normalized form.
    original: dict[str, tuple[str, str]] = {norm(s, c): (s, c) for s, c in addresses}
    remaining = set(original)
    found: dict[str, dict] = {}
    if not remaining:
        return found

    # Read a page comfortably larger than the batch; newest first.
    page = min(max(len(addresses) * 2, 50), 500)
    deadline = time.monotonic() + timeout_seconds
    while True:
        body = _request("GET", f"{CORE_BASE}/api/internal/property/",
                         params={"ordering": "-created", "limit": page}) or {}
        # Exact address_key() matches, then the server's dropped trailing
        # directional (unique on both sides) - see _scan_page_matches().
        for key, rec in _scan_page_matches(_page_items(body), remaining):
            if key not in remaining:
                continue
            if verify_live:
                # The index lists deleted records for a while; confirm this
                # uuid actually resolves before treating it as found.
                try:
                    rec = get_property(rec.get("uuid"))
                except DataSiftAPIError:
                    continue
            found[key] = rec
            remaining.discard(key)
        if not remaining:
            logger.info("wait_for_properties: all %d record(s) indexed", len(found))
            return found
        if time.monotonic() >= deadline:
            # Before reporting a miss: the scan above reads the newest N by
            # -created, so it structurally CANNOT see a record that already
            # existed from an earlier run — bulk-create leaves such an address
            # alone, and it never surfaces near the top of a -created listing.
            # find_property_by_address searches by house number instead, so it
            # finds those. Read-only: unlike the duplicate-400 trick it never
            # creates anything on a miss, so it is safe on an address that may
            # genuinely not exist. Hit live 2026-08-31 on a record carried over
            # from a 2026-08-18 upload.
            for key in sorted(remaining):
                street, city = original[key]
                try:
                    hit = find_property_by_address(street, city)
                except DataSiftAPIError:
                    continue
                if hit:
                    # NOT proof the record pre-existed. Until 2026-09-11 this
                    # said "pre-existing record", and on a brand-new record the
                    # scan had failed to normalize it sent a live run chasing a
                    # record history that did not exist.
                    logger.info("wait_for_properties: %r resolved by address "
                                 "lookup (not matched in the newest-%d page: "
                                 "either it pre-existed, or the server rewrote "
                                 "the address in a way the scan does not "
                                 "normalize)", street, page)
                    found[key] = hit
                    remaining.discard(key)
        if not remaining:
            logger.info("wait_for_properties: all %d record(s) resolved", len(found))
            return found
        if time.monotonic() >= deadline:
            logger.warning("wait_for_properties: %d of %d not indexed after %.0fs: %s",
                            len(remaining), len(addresses), timeout_seconds,
                            sorted(remaining)[:10])
            return found
        time.sleep(poll_seconds)


def resolve_created_properties(addresses: list[tuple[str, str]], *,
                                max_attempts: int = 20, poll_seconds: float = 15.0) -> dict[str, dict]:
    """DEPRECATED shim — use wait_for_properties().

    Kept only so nothing breaks on the old name. The original carried a long
    docstring built on two beliefs that later testing overturned: that
    indexing routinely takes 10-15+ minutes (it is seconds-to-a-minute for
    bulk-create), and that the duplicate-400 trick is a safe fallback for
    resolving anything it fails to find (it is not — on an address that does
    not exist it creates an invisible orphan; see create_property()).
    """
    return wait_for_properties(addresses,
                               timeout_seconds=max_attempts * poll_seconds,
                               poll_seconds=poll_seconds)


def get_property(property_uuid: str) -> dict:
    return _request("GET", f"{CORE_BASE}/api/internal/property/{property_uuid}/")


def delete_property(property_uuid: str) -> None:
    """Destructive — verify the exact uuid you intend to delete before calling this.
    No bulk/filter-based variant exists in this module by design; every call here
    takes one exact uuid, never a list name or filter."""
    _request("DELETE", f"{CORE_BASE}/api/internal/property/{property_uuid}/")


def add_tags(property_uuid: str, tags: list[str]) -> dict:
    """Add tags and verify they landed by reading the record back."""
    result = _request("POST", f"{CORE_BASE}/api/internal/property/{property_uuid}/add-tags/",
                       json_body={"tags": tags})
    if _DRY_RUN:
        # Nothing was written, so reading back would always "fail" — don't emit
        # a warning that reads like a real problem during a rehearsal.
        return result
    record = get_property(property_uuid)
    landed = {t.get("title") if isinstance(t, dict) else t for t in record.get("tags", [])}
    missing = [t for t in tags if t not in landed]
    if missing:
        logger.warning("add_tags: %s did not land on %s", missing, property_uuid)
    return result


def set_property_status(property_uuid: str, status: str) -> dict:
    """Set a property's lead status by its TITLE as the account lists it
    (`GET /api/internal/status/`, e.g. "listed"), then read it back.
    Same PATCH the SMS agent uses live (crm_standalone.update_status).
    Raises DataSiftAPIError if the read-back does not show it."""
    result = _request("PATCH", f"{CORE_BASE}/api/internal/property/{property_uuid}/",
                      json_body={"status": status})
    if _DRY_RUN:
        return result
    got = get_property(property_uuid).get("status")
    if isinstance(got, dict):
        got = got.get("title") or got.get("value") or got.get("name")
    if str(got or "").strip().lower() != status.strip().lower():
        raise DataSiftAPIError(f"status {status!r} did not land on {property_uuid} "
                               f"(reads {got!r})")
    return result


def add_lists(property_uuid: str, lists: list[str]) -> dict:
    return _request("POST", f"{CORE_BASE}/api/internal/property/{property_uuid}/add-lists/",
                     json_body={"lists": lists})


def add_notes(property_uuid: str, notes: str) -> dict:
    """Property notes.

    2026-11-23: `add-notes/` began returning 404 under every auth (route gone;
    OPTIONS 404 while `/message/` on the same record answers 405 GET, POST).
    DataSift's guide now says a property's `notes` "adds a message to the
    record's message board", so on a 404 the text goes to the PROPERTY
    Message Board instead. Without this, the failure aborted the board post
    and custom fields that follow it in upload_to_datasift().
    """
    try:
        return _request("POST", f"{CORE_BASE}/api/internal/property/{property_uuid}/add-notes/",
                         json_body={"notes": notes})
    except DataSiftAPIError as e:
        if "-> 404" not in str(e):
            raise
        logger.warning("add-notes is gone (404); posting the notes to the property "
                       "Message Board instead")
        return post_property_message_board(property_uuid, notes)


def post_message_board(owner_uuid: str, message: str) -> dict:
    """Owner Message Board — internal team notes, distinct from property Notes."""
    return _request("POST", f"{CORE_BASE}/api/internal/owner/{owner_uuid}/message/",
                     json_body={"message": message})


def get_message_board(owner_uuid: str) -> list[dict]:
    """Every post on an owner's Message Board, newest first. Read-only.
    Each item carries `message`, `created`, `author`, `uuid`."""
    body = _request("GET", f"{CORE_BASE}/api/internal/owner/{owner_uuid}/message/?limit=100") or {}
    return _page_items(body)


def post_property_message_board(property_uuid: str, message: str) -> dict:
    """PROPERTY Message Board: the board on the property record, where the
    team's call notes live. Not the owner's board (post_message_board above).

    Jeff, 2026-10-21: nothing is ever written to an OWNER record unless he
    says so explicitly. The TinStar check put four posts on owner boards and
    they were invisible where he works. Not in the published spec.yaml (which
    lists only the owner board); the route is the one probate_pr_note.py and
    obituary_crm_push.py use, and a GET of it returns the team's own notes."""
    return _request("POST", f"{CORE_BASE}/api/internal/property/{property_uuid}/message/",
                     json_body={"message": message})


def update_property_message_board(property_uuid: str, message_uuid: str, message: str) -> dict:
    """Edit ONE post on a PROPERTY's Message Board, by its exact uuid."""
    return _request("PATCH", f"{CORE_BASE}/api/internal/property/{property_uuid}/message/{message_uuid}/",
                     json_body={"message": message})


def get_property_message_board(property_uuid: str) -> list[dict]:
    """Every post on a PROPERTY's Message Board, newest first. Read-only."""
    body = _request("GET",
                    f"{CORE_BASE}/api/internal/property/{property_uuid}/message/?limit=100") or {}
    return _page_items(body)


_BOARD_DELETE_MIN_START = 15


def delete_property_message_board_post(property_uuid: str, message_uuid: str,
                                       expected_start: str) -> dict:
    """Delete exactly ONE post from a PROPERTY's Message Board. Destructive.

    Jeff, 2026-12-11: allowed only if it stays careful and one post at a time,
    never widespread. So, by design:
    - One property uuid and one message uuid per call, both plain strings.
      There is no list/bulk form and there must never be one: to remove two
      posts, make two calls, each with its own check.
    - `expected_start` must be the first characters of that post's text (at
      least 15). The board is read first; the post must be on it under that
      exact uuid AND start with that text, or nothing is deleted. This stops a
      wrong or stale uuid from removing a teammate's note.
    - After the delete the board is read again: exactly that one uuid must be
      gone and every other post still there. Anything else raises.
    - Dry-run mode deletes nothing.
    Returns the post that was removed. First used live 2026-12-11 to remove two
    duplicate title-research posts (Nicholson, Brown) after their content was
    folded into the original posts.
    """
    if not isinstance(property_uuid, str) or not isinstance(message_uuid, str):
        raise ValueError("one property uuid and one message uuid, as plain strings")
    property_uuid, message_uuid = property_uuid.strip(), message_uuid.strip()
    if not property_uuid or not message_uuid or "," in message_uuid or " " in message_uuid:
        raise ValueError("exactly one message uuid is required")
    start = (expected_start or "").strip()
    if len(start) < _BOARD_DELETE_MIN_START:
        raise ValueError(f"expected_start must be at least {_BOARD_DELETE_MIN_START} "
                         "characters of the post's own text")

    before = get_property_message_board(property_uuid)
    hits = [p for p in before if p.get("uuid") == message_uuid]
    if len(hits) != 1:
        raise DataSiftAPIError(f"post {message_uuid} is not on property {property_uuid}'s "
                               "board; nothing deleted")
    post = hits[0]
    if not (post.get("message") or "").strip().startswith(start):
        raise DataSiftAPIError(f"post {message_uuid} does not start with the expected text; "
                               "nothing deleted")

    if _DRY_RUN:
        logger.info("DRY RUN - would delete board post %s on property %s: %r",
                    message_uuid, property_uuid, start[:60])
        return post

    logger.info("Deleting ONE board post %s on property %s: %r",
                message_uuid, property_uuid, start[:60])
    _request("DELETE",
             f"{CORE_BASE}/api/internal/property/{property_uuid}/message/{message_uuid}/")

    after_ids = {p.get("uuid") for p in get_property_message_board(property_uuid)}
    before_ids = {p.get("uuid") for p in before}
    removed = before_ids - after_ids
    if message_uuid in after_ids or removed != {message_uuid}:
        raise DataSiftAPIError(f"board check after delete failed on property {property_uuid}: "
                               f"removed {sorted(removed)}, target still there: "
                               f"{message_uuid in after_ids}")
    return post


def upload_property_document(property_uuid: str, file_path: str) -> dict:
    """Attach a file to the record's Documents tab. A Message Board post cannot
    carry a file (the Message object has no attachment field), so a document is
    the closest place a PDF can live on the record.

    Three steps, from the spec: GET .../document/presigned-url/ returns an S3
    presigned POST (url + fields) and a storage_key; the file is POSTed straight
    to S3; then POST .../document/ registers it. The spec lists `prop` (an
    integer id) as required, but the record exposes no integer id, so it is
    left to the URL path. NOT yet proven live (2026-10-16): verify on the first
    real upload with list_property_documents().
    """
    import os as _os
    import requests as _rq
    name = _os.path.basename(file_path)
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    base = f"{CORE_BASE}/api/internal/property/{property_uuid}/document/"
    if _DRY_RUN:
        logger.info("DRY RUN - would upload %s to %s's Documents", name, property_uuid)
        return {"dry_run": True, "filename": name}
    pre = _request("GET", base + "presigned-url/") or {}
    post = pre.get("presigned_post") or {}
    if not post.get("url") or not pre.get("storage_key"):
        raise DataSiftAPIError(f"presigned-url returned no upload target: {sorted(pre)}")
    with open(file_path, "rb") as fh:
        blob = fh.read()
    r = _rq.post(post["url"], data=post.get("fields") or {},
                 files={"file": (name, blob, "application/pdf" if ext == "pdf"
                                 else "application/octet-stream")}, timeout=60)
    if r.status_code not in (200, 201, 204):
        raise DataSiftAPIError(f"S3 upload failed: HTTP {r.status_code} {r.text[:200]}")
    return _request("POST", base, json_body={"filename": name, "extension": ext,
                                             "storage_key": pre["storage_key"],
                                             "size": len(blob)}) or {}


def list_property_documents(property_uuid: str) -> list[dict]:
    """The record's Documents tab. Read-only."""
    body = _request("GET", f"{CORE_BASE}/api/internal/property/{property_uuid}/document/?limit=100") or {}
    return _page_items(body)


def delete_property_document(property_uuid: str, document_uuid: str) -> None:
    """Delete ONE document from a property's Documents tab, by its exact uuid."""
    _request("DELETE", f"{CORE_BASE}/api/internal/property/{property_uuid}/document/{document_uuid}/")


def delete_message_board_post(owner_uuid: str, message_uuid: str) -> None:
    """Delete ONE Message Board post by its exact uuid. Destructive: only ever
    called on a post this run made (see main._skip_preexisting_owners)."""
    _request("DELETE", f"{CORE_BASE}/api/internal/owner/{owner_uuid}/message/{message_uuid}/")


# ── Custom fields ─────────────────────────────────────────────────────

_custom_field_cache: dict[str, dict] = {}


def list_custom_fields(force_refresh: bool = False) -> dict[str, dict]:
    """{field_label: field_dict} for every custom field definition. Cached — field/option
    ids are stable, so resolve labels to uuids once, not per record.

    Schema note: the generated reference calls this "title"; the live payload
    actually uses "label" (and "field_type", not "type"). Confirmed live 2026-08-19.
    """
    global _custom_field_cache
    if _custom_field_cache and not force_refresh:
        return _custom_field_cache
    body = _request("GET", f"{CORE_BASE}/api/internal/custom-fields/") or {}
    _custom_field_cache = {f["label"]: f for f in _page_items(body)}
    return _custom_field_cache


_custom_field_group_cache: dict[str, dict] = {}


def list_custom_field_groups(force_refresh: bool = False) -> dict[str, dict]:
    global _custom_field_group_cache
    if _custom_field_group_cache and not force_refresh:
        return _custom_field_group_cache
    body = _request("GET", f"{CORE_BASE}/api/internal/custom-fields/group/") or {}
    _custom_field_group_cache = {g["label"]: g for g in _page_items(body)}
    return _custom_field_group_cache


def get_or_create_custom_field_group(label: str, entity_type: str = "property") -> dict:
    groups = list_custom_field_groups()
    if label in groups:
        return groups[label]
    created = _request("POST", f"{CORE_BASE}/api/internal/custom-fields/group/",
                        json_body={"label": label, "entity_type": entity_type})
    _custom_field_group_cache[label] = created
    return created


def get_or_create_custom_field(label: str, field_type: str = "text",
                                group_label: str = "API Migration Test",
                                entity_type: str = "property") -> dict:
    """Create requires entity_type + group_id — not shown in the create example in
    the docs, confirmed live 2026-08-19: `{"entity_type": [...], "group_id": [...]}`."""
    fields = list_custom_fields()
    if label in fields:
        return fields[label]
    group = get_or_create_custom_field_group(group_label, entity_type=entity_type)
    created = _request("POST", f"{CORE_BASE}/api/internal/custom-fields/",
                        json_body={"label": label, "field_type": field_type,
                                   "entity_type": entity_type, "group_id": group["id"]})
    _custom_field_cache[label] = created
    return created


def resolve_custom_field_value(label: str, value, *,
                                fields: dict[str, dict] | None = None) -> tuple[object, str]:
    """Turn one {field_label: value} pair into the value the API will accept.
    Returns (resolved_value, reason_if_unusable) — a non-empty reason means skip.

    **select / multiselect fields need the OPTION'S uuid, not its label.**
    Sending the label is rejected with
    `{"non_field_errors": ["'LEN' is not a valid UUID."]}`. 43 of this
    account's 80 custom fields are select/multiselect, so this is the common
    case, not an edge case.

    On an option that doesn't exist we report and skip — never guess a nearby
    option, never fall back to sending the raw label.
    """
    fields = fields if fields is not None else list_custom_fields()
    field = fields.get(label)
    if not field:
        return None, f"unknown custom field {label!r}"

    ftype = (field.get("field_type") or "").lower()
    if ftype not in ("select", "multiselect"):
        return value, ""

    options = {str(o.get("label")): o.get("uuid")
               for o in (field.get("options") or []) if isinstance(o, dict)}

    if ftype == "multiselect":
        wanted = value if isinstance(value, (list, tuple)) else [
            v.strip() for v in str(value).split(",") if v.strip()]
        resolved, missing = [], []
        for v in wanted:
            uuid = options.get(str(v).strip())
            (resolved if uuid else missing).append(uuid or str(v).strip())
        if missing:
            return None, (f"{label!r}: no such option(s) {missing}; "
                          f"valid: {sorted(options)[:6]}")
        return resolved, ""

    uuid = options.get(str(value).strip())
    if not uuid:
        return None, (f"{label!r}: no such option {str(value).strip()!r}; "
                      f"valid: {sorted(options)[:6]}")
    return uuid, ""


def update_custom_field_values(property_uuid: str, values: dict[str, str]) -> dict:
    """values: {field_label: value}. Resolves labels to field uuids — and
    select/multiselect values to OPTION uuids — then writes and verifies.

    Never creates a missing field: unknown labels are skipped and reported.
    Creating fields on the fly is schema mutation, and this account's custom
    fields are deliberately curated.

    Returns {"written", "skipped", "verified_ok", "mismatched"}. `skipped`
    carries a reason per dropped value, so a caller can surface it instead of
    silently losing data.
    """
    fields = list_custom_fields()
    payload, skipped = [], []
    intended: dict[str, object] = {}

    for label, value in values.items():
        resolved, reason = resolve_custom_field_value(label, value, fields=fields)
        if reason:
            logger.warning("update_custom_field_values: %s", reason)
            skipped.append({"label": label, "value": value, "reason": reason})
            continue
        field_uuid = fields[label]["uuid"]
        payload.append({"field_uuid": field_uuid, "value": resolved})
        intended[field_uuid] = resolved

    if not payload:
        return {"written": 0, "skipped": skipped, "verified_ok": None, "mismatched": []}

    _request(
        "PATCH", f"{CORE_BASE}/api/internal/property/{property_uuid}/custom-field/update-values/",
        json_body=payload,
    )

    # Verify by COMPARISON, not by "it returned 200" — this function exists
    # because a rejected value looks exactly like a successful one.
    verified = _request(
        "GET", f"{CORE_BASE}/api/internal/property/{property_uuid}/custom-field/")
    rows = _page_items(verified) if isinstance(verified, dict) else (verified or [])
    landed: dict[str, object] = {}
    for item in rows or []:
        if not isinstance(item, dict):
            continue
        # Read-back rows nest the field definition under "custom_field" and
        # carry their OWN uuid at the top level — so item["uuid"] is the value
        # row, NOT the field. Confirmed against a live response 2026-08-21;
        # reading the wrong key here silently verifies nothing.
        fid = ((item.get("custom_field") or {}).get("uuid")
               or item.get("field_uuid")
               or (item.get("field") or {}).get("uuid"))
        if fid:
            landed[fid] = item.get("value")

    mismatched = []
    if landed:
        for fid, want in intended.items():
            got = landed.get(fid)
            if got == want:
                continue
            if got is not None and str(got) == str(want):
                continue
            mismatched.append({"field_uuid": fid, "sent": want, "read_back": got})
        if mismatched:
            logger.warning("update_custom_field_values: %d value(s) did not land on %s: %s",
                            len(mismatched), property_uuid, mismatched[:5])

    return {"written": len(payload), "skipped": skipped,
            "verified_ok": (not mismatched) if landed else None,
            "mismatched": mismatched}


def _group_uuids_by_record_type(property_uuids: list[str]) -> dict[str, list[str]]:
    """{"clean": [...], "incomplete": [...]} - each record's OWN type, read from
    the CRM. The skip-trace and enrich scopes filter on `property_type`, and a
    record typed "incomplete" is invisible to a "clean" scope: on 2026-09-21
    Cape (PB-2026-778/780) estimated 0 records under "clean" and 1 under
    "incomplete", so the DataSift half of the double skip trace would have been
    silently skipped. A record whose type cannot be read is treated as "clean",
    the old behaviour."""
    groups: dict[str, list[str]] = {}
    for u in property_uuids:
        try:
            ptype = (get_property(u) or {}).get("type") or "clean"
        except Exception as e:                      # noqa: BLE001 - fall back to the old default
            logger.warning("record type unreadable for %s (%s) - assuming clean", u, e)
            ptype = "clean"
        groups.setdefault(ptype, []).append(u)
    return groups


# ── Skip trace ────────────────────────────────────────────────────────

def _skip_trace_body(property_uuids: list[str], *, address_prefix: str = "",
                      property_type: str = "clean", estimate: bool) -> dict:
    """Build the skip-trace payload in the shape DataSift's own web app sends.

    Captured 2026-08-21 by intercepting the app's request and ABORTING it, so
    the contract was learned without spending anything:

        {"query": {"must": {"property_type": "clean",
                            "search": "address_prefix:7405 S Chestnut Ave",
                            "properties": ["<uuid>"]},
                   "ordering": ["-list_count"]},
         "estimate": 1}

    *** `properties` lives INSIDE query.must, NOT at the top level. ***

    Sending it at the root — which this module did until 2026-08-21 — is not an
    error the API reports. The key is simply unrecognized and the request falls
    back to ACCOUNT-WIDE scope: a 2-uuid submission reported
    `number_of_records: 161` (the whole account) and billed ~29 owners. With a
    larger balance it would have traced everything.

    Same Elasticsearch filter DSL as search_by_address(). `search` is
    technically redundant when uuids are given, but the app sends both and so
    do we — belt and braces on a billed call.
    """
    must: dict = {"properties": list(property_uuids)}
    if property_type:
        must["property_type"] = property_type
    if address_prefix:
        must["search"] = f"address_prefix:{address_prefix}"
    return {"query": {"must": must, "ordering": ["-list_count"]},
            "estimate": 1 if estimate else 0}


def estimate_skip_trace(property_uuids: list[str], *, address_prefix: str = "",
                         property_type: str = "auto") -> dict:
    """Cost preview — **FREE**. Returns what a skip trace would cost and how
    many records it would touch, without running it.

    Returns `{"cost", "number_of_records", "cost_per_owner", "balance"}`.

    ALWAYS call this before committing and check `number_of_records` equals
    what you intended. If it reports the whole account, the scoping is wrong —
    stop. This is the pre-flight that would have prevented the 2026-08-21
    account-wide incident, and it existed the whole time.

    `property_type="auto"` (the default) reads each record's own type and sums
    the per-type estimates; pass "clean"/"incomplete" to force one scope.
    """
    if property_type == "auto":
        groups = _group_uuids_by_record_type(property_uuids)
        if len(groups) > 1:
            parts = [estimate_skip_trace(g, address_prefix=address_prefix, property_type=t)
                     for t, g in groups.items()]
            return {"number_of_records": sum(int(x.get("number_of_records") or 0) for x in parts),
                    "cost": round(sum(float(x.get("cost") or 0) for x in parts), 4),
                    "cost_per_owner": parts[0].get("cost_per_owner"),
                    "balance": parts[-1].get("balance")}
        property_type = next(iter(groups), "clean")
    body = _skip_trace_body(property_uuids, address_prefix=address_prefix,
                             property_type=property_type, estimate=True)
    result = _request("POST", f"{CORE_BASE}/api/internal/property/skip-trace/",
                       json_body=body, mutating=False) or {}
    logger.info("skip-trace ESTIMATE for %d uuid(s): records=%s cost=%s balance=%s",
                 len(property_uuids), result.get("number_of_records"),
                 result.get("cost"), result.get("balance"))
    return result


def submit_skip_trace(property_uuids: list[str], *, address_prefix: str = "",
                       property_type: str = "auto",
                       max_records: int | None = None) -> dict:
    """Skip trace SPECIFIC records. **BILLED** — prepaid credits, ~$0.12/owner.

    Verified live 2026-08-21 end to end: estimate said 1 record / $0.12, the
    commit charged exactly $0.12, and the account-wide diff afterwards showed
    zero other records touched.

    `max_records` is a hard ceiling: the free estimate runs first and the
    submission is REFUSED if it would touch more. Callers should pass
    `max_records=len(property_uuids)`, which makes an account-wide sweep
    structurally impossible rather than something a human has to remember.

    Asynchronous: the job can take ~2.5 minutes. Poll the record's
    `skiptrace_attempts`/`skiptraced` rather than concluding failure early —
    one record flipped in 12s, another took 150s.
    """
    if not property_uuids:
        logger.info("submit_skip_trace: nothing to submit")
        return {}

    if property_type == "auto":
        groups = _group_uuids_by_record_type(property_uuids)
        if len(groups) > 1:
            # Mixed clean/incomplete: one guarded submission per type, each
            # with its own ceiling, so the account-wide guard still applies.
            resps = [submit_skip_trace(g, address_prefix=address_prefix,
                                       property_type=t, max_records=len(g))
                     for t, g in groups.items()]
            return {"groups": resps}
        property_type = next(iter(groups), "clean")

    est = estimate_skip_trace(property_uuids, address_prefix=address_prefix,
                               property_type=property_type)
    n = est.get("number_of_records")
    if max_records is not None and isinstance(n, int) and n > max_records:
        raise DataSiftAPIError(
            f"REFUSING skip trace: estimate says it would touch {n} record(s), "
            f"ceiling is {max_records}. The scoping is wrong — do not retry "
            f"blindly, fix the payload (see _skip_trace_body)."
        )

    logger.warning("BILLED: skip tracing %s record(s), est. cost %s (balance %s)",
                    n, est.get("cost"), est.get("balance"))
    body = _skip_trace_body(property_uuids, address_prefix=address_prefix,
                             property_type=property_type, estimate=False)
    resp = _request("POST", f"{CORE_BASE}/api/internal/property/skip-trace/",
                     json_body=body)
    # Logged because datasift_source() used to discard it, which left no record
    # of what DataSift said when it took the job (2026-09-11).
    logger.info("submit_skip_trace: response %s", str(resp)[:300])
    return resp


def get_skip_trace_stats() -> dict:
    return _request("GET", f"{CORE_BASE}/api/internal/activity/skiptrace/stats/")


def list_skip_trace_jobs() -> list[dict]:
    """Every DataSift skip-trace job, NEWEST FIRST.

    `GET /api/internal/activity/?type=skip_trace`. Each item carries `status`
    ("processing" -> "complete"), `total`/`processed`, and `meta` with
    `total_properties`, `initial_cost` and `final_cost` - the real charge; a
    no-result record costs $0. Found 2026-09-11, and it is the ONLY place a
    running job is visible: the owner's `skiptrace_attempts` stays 0 and the
    account's `value_spent` does not move until the job finishes.

    The endpoint ignores `ordering` when filtered by type (a limit-5 read came
    back Jul, Jul, Jul, Aug, Jun), so every page is read and sorted here - with
    85+ jobs the newest is not guaranteed to be on page one. Note the spelling:
    `type=skiptrace` (no underscore) silently returns zero jobs.
    """
    jobs = get_all(f"{CORE_BASE}/api/internal/activity/", params={"type": "skip_trace"})
    return sorted(jobs, key=lambda j: j.get("created") or "", reverse=True)


def _enrich_body(property_uuids: list[str], *, search: str = "",
                 property_type: str = "clean", enrich_property: bool = True,
                 enrich_owner: bool = False, replace_owner: bool = False) -> dict:
    """Build the enrich payload in the shape DataSift's own web app sends.

    Captured 2026-08-26 by driving the real Manage -> Enrich records UI with a
    Playwright route handler that ABORTED the request, so the contract was
    learned without enriching anything:

        {"query": {"must": {"property_type": "clean",
                            "search": "Kaplan",
                            "properties": ["<uuid>"]},
                   "ordering": ["-list_count"]},
         "enrich_property": true, "enrich_owner": false, "replace_owner": false}

    *** `properties` lives INSIDE query.must, NOT at the top level -- exactly
    like _skip_trace_body. *** That nesting is the whole scoping mechanism.
    An empty or un-nested `properties` is not an error the API reports; the
    key is simply unrecognized and the job falls back to ACCOUNT-WIDE scope.
    This is why enrich sat on Playwright until the payload was captured: the
    route existed all along, its scoping contract did not.

    `enrich_owner` / `replace_owner` default to False and should stay that way
    for probate-bearing data. Owner enrichment replaces our contact with
    DataSift's owner of record, which on a probate record swaps the personal
    representative for the *deceased* owner and re-creates the recurring
    DM-contact bug. If owner enrichment is ever wanted, scope it per notice
    type -- ON for foreclosure/tax, never probate -- not as a global default.

    Note `search` is a plain term here (the app sends the text in the Records
    search box), NOT the `address_prefix:` form _skip_trace_body uses.
    """
    must: dict = {"properties": list(property_uuids)}
    if property_type:
        must["property_type"] = property_type
    if search:
        must["search"] = search
    return {"query": {"must": must, "ordering": ["-list_count"]},
            "enrich_property": bool(enrich_property),
            "enrich_owner": bool(enrich_owner),
            "replace_owner": bool(replace_owner)}


def enrich_properties(property_uuids: list[str], *, search: str = "",
                      property_type: str = "auto",
                      enrich_property: bool = True,
                      enrich_owner: bool = False,
                      replace_owner: bool = False,
                      max_records: int | None = None) -> dict:
    """Enrich SPECIFIC records via the API. Replaces the Playwright path.

    There is no estimate mode on the enrich endpoint, so the pre-flight
    borrows the skip-trace estimate, which is FREE and accepts the same
    `query.must.properties` scoping. If that estimate reports more records
    than we asked for, the `properties` key is not being honoured and this
    REFUSES rather than sending a mutating account-wide job. That makes the
    account-wide failure structurally impossible rather than something a
    human has to remember -- the same guard submit_skip_trace() carries.

    Asynchronous, like skip trace: verify by re-reading the record, not by
    this call's response.
    """
    if not property_uuids:
        # An empty list is precisely the account-wide trap -- never send it.
        raise DataSiftAPIError(
            "REFUSING enrich: empty property list. An enrich with no "
            "`properties` scopes to the ENTIRE ACCOUNT."
        )

    if property_type == "auto":
        groups = _group_uuids_by_record_type(property_uuids)
        if len(groups) > 1:
            parts = [enrich_properties(g, search=search, property_type=t,
                                       enrich_property=enrich_property,
                                       enrich_owner=enrich_owner,
                                       replace_owner=replace_owner, max_records=len(g))
                     for t, g in groups.items()]
            return {"count": sum(int((x or {}).get("count") or 0) for x in parts)}
        property_type = next(iter(groups), "clean")

    ceiling = max_records if max_records is not None else len(property_uuids)
    est = estimate_skip_trace(property_uuids, property_type=property_type)
    n = est.get("number_of_records")
    if isinstance(n, int) and n > ceiling:
        raise DataSiftAPIError(
            f"REFUSING enrich: the same scoped query matches {n} record(s), "
            f"ceiling is {ceiling}. `properties` is not being honoured -- do "
            f"not retry blindly, fix the payload (see _enrich_body)."
        )
    logger.info("enrich pre-flight OK: scoped query matches %s record(s), "
                "ceiling %s", n, ceiling)

    if enrich_owner or replace_owner:
        logger.warning("enrich: owner enrichment is ON (enrich_owner=%s "
                       "replace_owner=%s) -- this OVERWRITES the contact with "
                       "DataSift's owner of record. Never do this on probate.",
                       enrich_owner, replace_owner)

    body = _enrich_body(property_uuids, search=search, property_type=property_type,
                        enrich_property=enrich_property,
                        enrich_owner=enrich_owner, replace_owner=replace_owner)
    logger.info("enrich: submitting %d record(s) (property=%s owner=%s replace=%s)",
                len(property_uuids), enrich_property, enrich_owner, replace_owner)
    return _request("POST", f"{CORE_BASE}/api/internal/property/enrich/",
                    json_body=body)


# ── Owners / phones / emails ─────────────────────────────────────────

def get_owner(owner_uuid: str) -> dict:
    return _request("GET", f"{CORE_BASE}/api/internal/owner/{owner_uuid}/")


def update_owner_name(owner_uuid: str, first_name: str, last_name: str, *,
                       clear_company: bool = False, verify: bool = True) -> dict:
    """Set the owner's PERSON name, leaving the company/entity alone by default.

    Used after owner enrichment to put back the human the foreclosure petition
    named. User's rule (2026-09-24): a real person's name beats the county's
    trust/LLC owner of record, because a person is what actually skip traces --
    and more generally, enrichment must "only ever make our records BETTER",
    so the name we already had is never traded for a different one.

    `clear_company=False` is deliberate and load-bearing: enrichment ADDS a
    trust/LLC alongside the person (verified live: first/last survived while
    `company` gained 'Witcher Theresa Louise Trust' and `type` became 'trust').
    That is a gain -- it tells you who actually holds title and must sign --
    so it is kept. Only pass clear_company=True to genuinely strip an entity.

    NOTE: `company: ""` is REJECTED by the API
    (`{"company":["This field may not be blank."]}`) -- clearing needs None.

    Verified by read-back, not by the 2xx.
    """
    body: dict = {"first_name": first_name, "last_name": last_name}
    if clear_company:
        body["company"] = None          # "" is rejected; None works
        body["type"] = "person"
    _request("PATCH", f"{CORE_BASE}/api/internal/owner/{owner_uuid}/", json_body=body)

    if not verify or _DRY_RUN:
        return {"ok": None, "after": None}

    after = get_owner(owner_uuid) or {}
    ok = ((after.get("first_name") or "").strip().lower() == first_name.strip().lower()
          and (after.get("last_name") or "").strip().lower() == last_name.strip().lower())
    if not ok:
        logger.warning("update_owner_name: did NOT land on %s - wanted %r %r, "
                       "record reads %r %r (company=%r)", owner_uuid,
                       first_name, last_name, after.get("first_name"),
                       after.get("last_name"), after.get("company"))
    return {"ok": ok, "after": after}


def owner_is_entity(owner: dict) -> bool:
    """True when the owner record is a business/trust rather than a person.

    Entity owners carry a `company` and omit first/last (see
    build_owner_payload); a trust can also arrive as a person-shaped row whose
    name text is obviously an entity, so the name is checked too.
    """
    if not isinstance(owner, dict):
        return False
    if (owner.get("company") or "").strip():
        return True
    first = (owner.get("first_name") or "").strip()
    last = (owner.get("last_name") or "").strip()
    if not first and not last:
        return True
    blob = f"{first} {last}".upper()
    return bool(re.search(r"\b(TRUST|TTEE|TRUSTEE|LLC|L L C|INC|CORP|COMPANY|"
                          r"CO|LP|LLP|PLLC|FOUNDATION|ESTATE|MINISTRIES|CHURCH|"
                          r"DIOCESE|ASSOCIATION|PARTNERS|HOLDINGS|PROPERTIES)\b", blob))


def update_owner_address(owner_uuid: str, address: dict, *,
                          verify: bool = True) -> dict:
    """Set the owner's MAILING address — the address direct mail goes to.

    This is not cosmetic. `build_api_payload()` fills `owner.address` with the
    PROPERTY address for every non-probate record, because the petition
    carries no mailing address (see datasift_formatter's mail_falls_back_to_
    property). That fallback is often right for foreclosure and is simply a
    guess: an absentee owner is indistinguishable from an owner-occupant until
    a skip trace returns a real mailing address.

    `address` takes the same shape as elsewhere: {"street", "city", "state",
    "postal_code"}. Returns {"ok", "before", "after"}.

    VERIFIED BY READ-BACK, not by the 2xx — this endpoint's PATCH shape was
    not previously exercised anywhere in this client, and a write that returns
    200 and changes nothing is a documented failure mode on this API
    (set_phone_tags did exactly that). `verify=False` skips the re-read only
    for callers that batch their own verification.
    """
    before = {}
    try:
        before = (get_owner(owner_uuid) or {}).get("address") or {}
    except DataSiftAPIError as e:
        logger.warning("update_owner_address: pre-read failed for %s: %s", owner_uuid, e)

    _request("PATCH", f"{CORE_BASE}/api/internal/owner/{owner_uuid}/",
             json_body={"address": address})

    # On a dry run the PATCH above was intercepted and never sent, so a
    # read-back would correctly find the old value and wrongly report "did not
    # land". Nothing was written; there is nothing to verify.
    if not verify or _DRY_RUN:
        return {"ok": None, "before": before, "after": None}

    after = (get_owner(owner_uuid) or {}).get("address") or {}
    want = str(address.get("street") or "").strip().lower()
    got = str(after.get("street") or "").strip().lower()
    ok = bool(want) and want == got
    if not ok:
        logger.warning("update_owner_address: did NOT land on %s - wanted %r, "
                       "record still reads %r", owner_uuid, address.get("street"),
                       after.get("street"))
    return {"ok": ok, "before": before, "after": after}


def upsert_phones(owner_uuid: str, phones: list[dict]) -> dict:
    return _request("POST", f"{CORE_BASE}/api/internal/owner/{owner_uuid}/upsert-phones/",
                     json_body={"phones": phones})


def remove_phones(owner_uuid: str, numbers: list[str]) -> dict:
    """Remove numbers from an owner. Bare strings, unlike upsert_phones (objects 400 "Not a valid string", verified 2026-11-02); the spec does
    not document this one, so callers MUST read the record back afterwards."""
    return _request("POST", f"{CORE_BASE}/api/internal/owner/{owner_uuid}/remove-phones/",
                     json_body={"phones": list(numbers)})


def upsert_emails(owner_uuid: str, emails: list[str] | list[dict]) -> dict:
    """Emails take a BARE STRING LIST -- `{"emails": ["a@b.com"]}`.

    NOT objects. Sending `[{"email": "a@b.com"}]` returns
    `400 {"emails": {"0": ["Enter a valid email address."]}}`, which reads like
    the address is malformed when the address is fine and the shape is wrong.
    Confirmed live 2026-08-21 on a valid gmail address.

    Note the asymmetry with upsert_phones(), which DOES take objects
    (`[{"number": ...}]`). Accepts either form here and normalizes.
    """
    flat = [e.get("email") or e.get("address") if isinstance(e, dict) else e
            for e in emails]
    flat = [e for e in flat if e]
    if not flat:
        return {}
    return _request("POST", f"{CORE_BASE}/api/internal/owner/{owner_uuid}/upsert-emails/",
                     json_body={"emails": flat})


# ── Phone tags (dial-priority system) ────────────────────────────────

_phone_tag_cache: dict[str, dict] = {}


def list_phone_tags(force_refresh: bool = False) -> dict[str, dict]:
    global _phone_tag_cache
    if _phone_tag_cache and not force_refresh:
        return _phone_tag_cache
    # Every page: the account has more tags than one page holds (16 vs a
    # page of 10 on 2026-09-21), and a truncated list makes existing tags look
    # missing to get_or_create_phone_tag().
    _phone_tag_cache = {t["title"]: t for t in get_all(f"{CORE_BASE}/api/internal/phone/tag/")}
    return _phone_tag_cache


def get_or_create_phone_tag(title: str) -> dict:
    tags = list_phone_tags()
    if title in tags:
        return tags[title]
    created = _request("POST", f"{CORE_BASE}/api/internal/phone/tag/", json_body={"title": title})
    _phone_tag_cache[title] = created
    return created


def phone_tag_properties_count(tag_uuid: str) -> int:
    body = _request("GET", f"{CORE_BASE}/api/internal/phone/tag/{tag_uuid}/properties-count/") or {}
    return body.get("count", 0)


def set_phone_tags(number_to_tags: dict[str, list[str]]) -> dict:
    """Apply tags to numbers -- `{number: [tag_title, ...]}` -- in one call.

    CORRECTED 2026-08-21. The previous payload (`{"number": n, "tag_uuid": u}`)
    was accepted with an empty 200 and applied NOTHING; it had been recorded as
    "confirmed live", but that only ever confirmed it did not error. The real
    schema, from `OPTIONS /api/internal/phone/add-phone-tag/`, is a LIST whose
    items carry a **`tags` array of tag UUIDs** (not `tag_uuid`):

        [{"number": "9183107469", "tags": ["<uuid>", "<uuid>"]}]

    Verified semantics, each tested live:
      - `type` is OPTIONAL, and omitting it PRESERVES the phone's existing type.
        Do not send a guessed type -- this endpoint upserts the phone object, so
        a wrong `type` would overwrite the real one.
      - Tags APPEND. Existing tags on the number survive, so this is safe to
        call repeatedly and safe on numbers that already carry source tags.
      - Multiple tags per number in ONE item work, which is why this function
        takes a mapping rather than one tag at a time.
    """
    items, wanted = [], {}
    for number, titles in number_to_tags.items():
        titles = [t for t in titles if t]
        if not titles:
            continue
        # TITLES, not uuids. Sending uuids does not fail -- it CREATES a new
        # phone tag whose NAME is the uuid string, leaving four pieces of
        # garbage in the namespace and the real tag unapplied. Confirmed the
        # hard way on 2026-08-21. A correctly-tagged phone reads back as
        # ["Dial Third"], which is what the shape should have been inferred
        # from in the first place.
        items.append({"number": number, "tags": titles})
        wanted[number] = set(titles)
    if not items:
        return {"tagged": 0}

    result = _request("POST", f"{CORE_BASE}/api/internal/phone/add-phone-tag/",
                       json_body=items)
    if _DRY_RUN:
        return {"tagged": len(items), "dry_run": True}
    # "sent", not "applied": the endpoint returns an empty body whether it
    # worked or not, and it has silently applied nothing (7 of 7 numbers on
    # 2026-09-11). Only verify_phone_tags() knows.
    logger.info("set_phone_tags: sent tags for %d number(s) (unverified)", len(items))
    return {"tagged": len(items), "result": result, "wanted": wanted}


def add_phone_tag(phone_numbers: list[str], tag_title: str) -> dict:
    """Apply ONE tag to several numbers. Thin wrapper over set_phone_tags();
    prefer that when a number needs more than one tag, so they go in one call."""
    return set_phone_tags({n: [tag_title] for n in phone_numbers})


def verify_phone_tags(owner_uuid: str, number_to_tags: dict[str, list[str]]) -> dict:
    """Read the owner back and confirm each number carries the tags requested.

    Necessary because the tag endpoint returns an empty body whether it worked
    or silently did nothing -- the record is the only trustworthy signal.

    Compares TITLES against what the record reports, deliberately. An earlier
    version resolved each title to its uuid and compared uuids, which made the
    check circular: it "confirmed" tags that had in fact been created as junk
    tags named after a uuid. Compare the human-readable thing you asked for.
    """
    owner = get_owner(owner_uuid) or {}
    on_record = {(p.get("number") or ""): set(p.get("tags") or [])
                 for p in (owner.get("phones") or [])}
    missing = {}
    for number, titles in number_to_tags.items():
        have = on_record.get(number, set())
        gap = {t for t in titles if t not in have}
        if gap:
            missing[number] = sorted(gap)
    if missing:
        logger.warning("verify_phone_tags: %d number(s) missing tags: %s",
                        len(missing), missing)
    return {"ok": not missing, "missing": missing,
            "on_record": {n: sorted(t) for n, t in on_record.items()}}


def apply_phone_tags_verified(owner_uuid: str, number_to_tags: dict[str, list[str]], *,
                              retry_pause: float = 15.0,
                              second_pause: float = 40.0) -> dict:
    """set_phone_tags() + verify_phone_tags(), with up to TWO automatic re-sends for
    numbers that came back carrying NO tags at all.

    set_phone_tags() has returned success and applied nothing: 4 of 77 numbers
    on 2026-09-04, and all 7 of one record's numbers on 2026-09-11. Re-sending
    the same mapping worked first time on both occasions, so the retry is part
    of the pipeline now rather than a hand-run script.

    Re-sends ONLY to numbers whose tag list is genuinely EMPTY. Tags are
    append-only: a number carrying some of its tags is left alone and
    reported, because re-sending beside a tag that did land is how a number
    ends up with a permanent wrong attribution.

    Returns verify_phone_tags()'s shape plus `retried` (numbers re-sent) and
    `partial` (numbers left alone with a gap).
    """
    set_phone_tags(number_to_tags)
    if _DRY_RUN:
        return {"ok": True, "missing": {}, "on_record": {}, "retried": [],
                "partial": {}, "dry_run": True}
    check = verify_phone_tags(owner_uuid, number_to_tags)
    check.update(retried=[], partial={})
    if check["ok"]:
        return check

    on_record = check.get("on_record") or {}
    empty = {n: number_to_tags[n] for n in check["missing"] if not on_record.get(n)}
    partial = {n: gap for n, gap in check["missing"].items() if n not in empty}
    if partial:
        logger.warning("phone tags: %d number(s) PARTIALLY tagged - not re-sent "
                        "(append-only; fix by hand): %s", len(partial), partial)
    if not empty:
        check["partial"] = partial
        return check

    # REFRESH FIRST (user, 2026-09-25: "when I'm doing it manually, it seems to
    # be as simple as refreshing the page"). A brand-new number's tags can land
    # a little after the first read (Copley, 2026-09-21). Wait, re-read, and
    # re-send ONLY what is still genuinely empty - an unneeded re-send is
    # harmless for an empty list, but the re-read usually makes it unneeded.
    logger.warning("phone tags: %d number(s) read back with NO tags - re-reading in %.0fs",
                    len(empty), retry_pause)
    time.sleep(retry_pause)
    refreshed = verify_phone_tags(owner_uuid, number_to_tags)
    if refreshed["ok"]:
        refreshed.update(retried=[], partial=partial)
        logger.info("phone tags: landed on re-read - all %d number(s) verified",
                     len(number_to_tags))
        return refreshed
    on_record = refreshed.get("on_record") or {}
    empty = {n: number_to_tags[n] for n in refreshed["missing"] if not on_record.get(n)}
    if not empty:
        refreshed.update(retried=[], partial={**partial, **refreshed["missing"]})
        return refreshed

    # 2026-11-30: one re-send 15s later was not enough. 18 Tracerfy numbers on
    # 5 records stayed untagged through it, then all landed when re-sent an
    # hour later - the brand-new numbers apparently were not settled yet. So
    # re-send up to 3 times with growing waits, each time ONLY to numbers
    # whose tag list is still genuinely EMPTY (append-only safety unchanged).
    retried: set[str] = set()
    again = refreshed
    for wait in (30.0, 60.0, 120.0):
        logger.warning("phone tags: %d number(s) still have NO tags - re-sending, "
                        "re-reading in %.0fs", len(empty), wait)
        set_phone_tags(empty)
        retried.update(empty)
        time.sleep(wait)
        again = verify_phone_tags(owner_uuid, number_to_tags)
        on_record = again.get("on_record") or {}
        empty = {n: number_to_tags[n] for n in again["missing"] if not on_record.get(n)}
        if not empty:
            break
    again.update(retried=sorted(retried), partial=partial)
    if again["ok"]:
        logger.info("phone tags: re-send landed - all %d number(s) verified",
                     len(number_to_tags))
    elif empty:
        logger.error("phone tags: %d number(s) STILL UNTAGGED after 3 re-sends on owner %s: %s",
                      len(empty), owner_uuid, empty)
        return again

    # SECOND, SLOWER re-send. On 2026-10-08 all 4 of Naugle's numbers were
    # still bare after the first re-send; the same mapping sent by hand after a
    # 40s pause landed 4 of 4. Still only to numbers with NO tags at all.
    on_record = again.get("on_record") or {}
    still = {n: number_to_tags[n] for n in again["missing"] if not on_record.get(n)}
    if not still:
        return again
    slow = max(retry_pause, second_pause)
    logger.warning("phone tags: %d number(s) still have NO tags - waiting %.0fs, "
                    "then re-sending a second time", len(still), slow)
    time.sleep(slow)
    set_phone_tags(still)
    time.sleep(slow)
    last = verify_phone_tags(owner_uuid, number_to_tags)
    last.update(retried=sorted(set(empty) | set(still)), partial=partial)
    if last["ok"]:
        logger.info("phone tags: second re-send landed - all %d number(s) verified",
                     len(number_to_tags))
    return last


# ── Filter presets ────────────────────────────────────────────────────
# Schema note: list/detail responses use "title" (not "name") and "filters"
# (not "filter_data") -- confirmed live 2026-08-19 against 64 real presets.

def list_filter_presets() -> list[dict]:
    return get_all(f"{CORE_BASE}/api/internal/filter-preset/")


def list_filter_preset_folders() -> list[dict]:
    return get_all(f"{CORE_BASE}/api/internal/filter-preset-folder/")


def get_filter_preset(preset_uuid: str) -> dict:
    return _request("GET", f"{CORE_BASE}/api/internal/filter-preset/{preset_uuid}/")


def compile_filter(filter_data: dict) -> dict:
    """Pre-flight validation: resolve a filter definition server-side before creating it."""
    return _request("POST", f"{CORE_BASE}/api/internal/filter-preset/compile/",
                     json_body={"filter_data": filter_data}, mutating=False)


def create_filter_preset(*, name: str, filter_data: dict, folder_uuid: str | None = None) -> dict:
    payload: dict = {"name": name, "filter_data": filter_data}
    if folder_uuid:
        payload["folder"] = folder_uuid
    return _request("POST", f"{CORE_BASE}/api/internal/filter-preset/", json_body=payload)


def update_filter_preset(preset_uuid: str, **fields) -> dict:
    return _request("PATCH", f"{CORE_BASE}/api/internal/filter-preset/{preset_uuid}/",
                     json_body=fields)


# ── SiftMap (Phase C -- untested against a live account so far) ────────

def siftmap_search(*, polygon: list[list[float]] | None = None,
                    address: str | None = None) -> dict:
    body: dict = {}
    if polygon:
        body["polygon"] = polygon
    if address:
        body["address"] = address
    return _request("POST", f"{SIFTMAP_BASE}/properties/search/", json_body=body)


def siftmap_add_properties(ids: list[str], *, lists: list[str] | None = None,
                            tags: list[str] | None = None) -> dict:
    body: dict = {"ids": ids}
    if lists:
        body["lists"] = lists
    if tags:
        body["tags"] = tags
    return _request("POST", f"{SIFTMAP_BASE}/properties/add-properties/", json_body=body)


def siftmap_list_filters() -> list[dict]:
    return get_all(f"{SIFTMAP_BASE}/filters/", siftmap_style=True)

"""Tracerfy batch skip trace — phones + emails for all records.

Submits all records to POST /v1/api/trace/ (batch endpoint, $0.02/record),
polls for results, and populates NoticeData phone/email fields.
Runs as a separate pipeline step before DataSift CSV generation.

Signing chain support: traces ALL signing-authority heirs (not just DM #1)
so the user has full contact info for every heir who must sign to close a deal.
"""

import csv
import io
import json
import logging
import time

import requests

import config as cfg
from notice_parser import NoticeData

# Government/institutional patterns that should never go to skip trace
_GOVT_ENTITY_RE = __import__("re").compile(
    r"\b(?:SCHOOL\s+DISTRICT|COUNTY\s+(?:OF|COMMISSION)|CITY\s+OF|STATE\s+OF|"
    r"UNITED\s+STATES|DEPARTMENT\s+OF|BOARD\s+OF|MUNICIPALITY|TOWNSHIP|"
    r"FEDERAL|NATIONAL\s+ASSN|YMCA|UTILITIES)\b",
    __import__("re").IGNORECASE,
)

logger = logging.getLogger(__name__)

# Tracerfy batch response phone/email fields
PHONE_FIELDS = [
    "primary_phone", "mobile_1", "mobile_2", "mobile_3", "mobile_4",
    "mobile_5", "landline_1", "landline_2", "landline_3",
]
EMAIL_FIELDS = ["email_1", "email_2", "email_3", "email_4", "email_5"]

TRACERFY_TRACE_URL = "https://tracerfy.com/v1/api/trace/"
TRACERFY_QUEUE_URL = "https://tracerfy.com/v1/api/queue/"


TRACERFY_QUEUES_URL = "https://tracerfy.com/v1/api/queues/"


def _queue_pending(queue_id) -> bool | None:
    """Is Tracerfy job `queue_id` still running? Reads the job list
    (GET /v1/api/queues/, newest first), whose rows carry `pending`.

    Returns True/False, or None when the job cannot be found or the read
    fails - callers treat None as "not known to be finished" and keep polling.
    """
    try:
        r = requests.get(TRACERFY_QUEUES_URL,
                         headers={"Authorization": f"Bearer {cfg.TRACERFY_API_KEY}"},
                         timeout=30)
        r.raise_for_status()
        body = r.json()
    except (requests.exceptions.RequestException, ValueError) as e:
        logger.warning("Tracerfy: could not read job list: %s", e)
        return None
    rows = body if isinstance(body, list) else (body.get("results") or body.get("data") or [])
    for row in rows:
        if str(row.get("id")) == str(queue_id):
            return bool(row.get("pending"))
    return None


def trace_contacts(contacts: list[dict], timeout_sec: int = 900) -> list[dict]:
    """Batch skip-trace a list of plain contact dicts — not tied to the
    NoticeData scraper pipeline. Built for raw property-template CSVs
    (Property Street/City/State/Zip, First Name, Last Name) fed in through
    the csv-pipeline CLI mode.

    Args:
        contacts: list of {"first_name", "last_name", "address", "city",
            "state", "zip"} dicts. Extra keys are ignored.
        timeout_sec: max seconds to poll for results before giving up.

    Returns:
        Tracerfy's raw result records (list of dicts with primary_phone,
        mobile_1-5, landline_1-3, email_1-5, etc. — see PHONE_FIELDS/
        EMAIL_FIELDS). Matched back to the input by first_name/last_name.
        Empty list on failure (never raises).
    """
    if not cfg.TRACERFY_API_KEY:
        logger.error("TRACERFY_API_KEY not set — cannot skip trace")
        return []
    if not contacts:
        return []

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["first_name", "last_name", "address", "city", "state",
                      "zip", "mail_address", "mail_city", "mail_state"])
    for c in contacts:
        writer.writerow([
            c.get("first_name", ""), c.get("last_name", ""),
            c.get("address", ""), c.get("city", ""), c.get("state", ""),
            c.get("zip", ""),
            # These three were hardcoded blank, so a caller could not supply a
            # mailing address even though Tracerfy's own format accepts one.
            # Optional: omit them and the row is identical to before.
            c.get("mail_address", ""), c.get("mail_city", ""), c.get("mail_state", ""),
        ])
    csv_content = buf.getvalue()
    buf.close()

    logger.info("Tracerfy: submitting %d contact(s) — est. cost $%.2f",
                len(contacts), len(contacts) * 0.02)

    try:
        resp = requests.post(
            TRACERFY_TRACE_URL,
            headers={"Authorization": f"Bearer {cfg.TRACERFY_API_KEY}"},
            data={
                "first_name_column": "first_name",
                "last_name_column": "last_name",
                "address_column": "address",
                "city_column": "city",
                "state_column": "state",
                "zip_column": "zip",
                "mail_address_column": "mail_address",
                "mail_city_column": "mail_city",
                "mail_state_column": "mail_state",
                "mailing_zip_column": "zip",
            },
            files={"csv_file": ("contacts.csv", csv_content, "text/csv")},
            timeout=30,
        )
        if resp.status_code == 402:
            logger.error("Tracerfy: insufficient credits")
            return []
        resp.raise_for_status()
        queue_data = resp.json()
        queue_id = queue_data.get("queue_id")
        if not queue_id:
            logger.warning("Tracerfy batch returned no queue_id")
            return []

        logger.info("Tracerfy: job %s submitted (results are re-downloadable free "
                    "from /v1/api/queues/ if this run dies)", queue_id)
        elapsed = 0
        poll_interval = 5
        last_rows: list[dict] = []
        while elapsed < timeout_sec:
            time.sleep(poll_interval)
            elapsed += poll_interval
            try:
                rr = requests.get(
                    f"{TRACERFY_QUEUE_URL}{queue_id}",
                    headers={"Authorization": f"Bearer {cfg.TRACERFY_API_KEY}"},
                    timeout=15,
                )
                rr.raise_for_status()
                result_data = rr.json()
            except requests.exceptions.RequestException as e:
                # The job is already paid for: a wifi blip while polling must
                # not throw the results away.
                logger.warning("Tracerfy: poll of job %s failed (%s), retrying", queue_id, e)
                continue
            if isinstance(result_data, list):
                if not result_data:
                    # Empty = still running OR finished with zero hits. 2026-12-21:
                    # a 1-record miss (job done in seconds) waited the full 15 min
                    # because empty was always read as "still running".
                    if _queue_pending(queue_id) is False:
                        logger.info("Tracerfy: job %s finished, 0 record(s) returned", queue_id)
                        return []
                    continue
                # The queue endpoint returns rows WHILE the job is still
                # running. 2026-12-01: a 102-row job was read after 7s with 4
                # rows and the other 79 paid hits were dropped. Only return
                # once the job itself says it is finished.
                last_rows = result_data
                if _queue_pending(queue_id) is not False:
                    continue
                logger.info("Tracerfy: %d record(s) returned", len(result_data))
                return result_data
            elif isinstance(result_data, dict):
                status = result_data.get("status", "")
                if status == "completed":
                    records = result_data.get("records", [])
                    logger.info("Tracerfy: %d record(s) returned", len(records))
                    return records
                if status == "failed":
                    logger.warning("Tracerfy batch job %s failed", queue_id)
                    return []
        if last_rows:
            # The job is paid for. Better the rows we have than nothing, but
            # say loudly that they may be incomplete and how to get the rest.
            logger.error("Tracerfy job %s not confirmed finished after %ds - returning the "
                         "%d row(s) read so far. Full results stay downloadable free from "
                         "/v1/api/queues/ (job %s); do NOT re-submit.",
                         queue_id, timeout_sec, len(last_rows), queue_id)
            return last_rows
        logger.warning("Tracerfy batch job %s timed out after %ds", queue_id, timeout_sec)
        return []
    except Exception as e:
        logger.warning("Tracerfy trace_contacts failed: %s", e)
        return []


def _get_contacts_for_trace(
    notice: NoticeData, max_signing_traces: int = 5,
) -> list[tuple[str, str, str, str, str, str]]:
    """Determine who to skip-trace for this notice.

    Returns list of (first_name, last_name, address, city, zip, heir_key).
    heir_key is the full name used to match results back to the right heir.

    For deceased owners: traces DM #1 + all signing-authority heirs with addresses.
    For living owners: traces the property owner only.
    """
    contacts = []

    if (notice.owner_deceased == "yes"
            and notice.decision_maker_name
            and notice.decision_maker_name.strip()):

        # Always include DM #1 (primary contact)
        dm_name = notice.decision_maker_name.strip()
        address = notice.decision_maker_street or notice.address or ""
        city_val = notice.decision_maker_city or notice.city or ""
        zip_code = notice.decision_maker_zip or notice.zip or ""
        first, last = _split_name(dm_name)
        if first and last:
            contacts.append((first, last, address, city_val, zip_code, dm_name))

        # Add other signing-authority heirs from heir_map_json
        if notice.heir_map_json:
            try:
                heirs = json.loads(notice.heir_map_json)
            except (json.JSONDecodeError, TypeError):
                heirs = []

            seen = {dm_name.lower()}
            for heir in heirs:
                if len(contacts) >= max_signing_traces:
                    break
                heir_name = heir.get("name", "").strip()
                if not heir_name or heir_name.lower() in seen:
                    continue
                if not heir.get("signing_authority"):
                    continue
                if heir.get("status") == "deceased":
                    continue
                if not heir.get("street"):
                    continue  # No address = can't trace effectively
                seen.add(heir_name.lower())
                h_first, h_last = _split_name(heir_name)
                if h_first and h_last:
                    contacts.append((
                        h_first, h_last,
                        heir["street"],
                        heir.get("city", ""),
                        heir.get("zip", ""),
                        heir_name,
                    ))
    else:
        # Living owner — single contact
        name = (notice.owner_name or "").strip()
        if name:
            # Skip government/institutional entities
            if cfg.BUSINESS_RE.search(name) or _GOVT_ENTITY_RE.search(name):
                logger.debug("Tracerfy: skipping entity '%s'", name)
                return contacts
            first, last = _split_name(name)
            if first and last:
                contacts.append((
                    first, last,
                    notice.address or "",
                    notice.city or "",
                    notice.zip or "",
                    name,
                ))

    return contacts


def _split_name(name: str) -> tuple[str, str]:
    """Split a full name into (first, last). Returns ('', '') if unparseable.

    Handles both 'First Last' and 'LAST, FIRST MIDDLE' court formats.
    """
    name = name.strip()
    if not name:
        return ("", "")
    if "," in name:
        # "LAST, FIRST MIDDLE" court format (OSCN, county clerk records)
        last_part, _, first_part = name.partition(",")
        last = last_part.strip()
        first = first_part.strip().split()[0] if first_part.strip() else ""
    else:
        parts = name.split()
        if len(parts) < 2:
            return ("", "")
        first = parts[0]
        last = parts[-1]
    if not first or not last:
        return ("", "")
    return (first, last)


def _alt_name_splits(name: str) -> list[tuple[str, str]]:
    """Generate alternate (first, last) splits for compound surnames.

    For "DE LA TORRE, ANA" the primary split is ("ANA", "DE LA TORRE").
    Alternates try: ("ANA", "TORRE"), ("ANA DE LA", "TORRE"),
    ("ANA", "DE LA TORRE") with first two words as first name, etc.

    Returns only splits that differ from the primary.
    """
    primary = _split_name(name)
    if not primary[0]:
        return []

    alts: list[tuple[str, str]] = []
    name = name.strip()

    if "," in name:
        last_part, _, first_part = name.partition(",")
        last_words = last_part.strip().split()
        first_word = first_part.strip().split()[0] if first_part.strip() else ""
        if len(last_words) >= 2 and first_word:
            # Try just the final word of the compound last name
            alts.append((first_word, last_words[-1]))
            # Try first word of last name as part of first name
            alts.append((first_word + " " + last_words[0], last_words[-1]))
    else:
        parts = name.split()
        if len(parts) >= 3:
            # "FIRST MIDDLE LAST" — try "FIRST" + "MIDDLE" as first name
            alts.append((parts[0] + " " + parts[1], parts[-1]))
            # Try first two as first, last word as last
            alts.append((parts[0], parts[1]))

    # Deduplicate and remove primary
    seen = {primary}
    result = []
    for alt in alts:
        if alt not in seen and alt[0] and alt[1]:
            seen.add(alt)
            result.append(alt)
    return result


# Keep backward-compatible single-contact function for callers that expect it
def _get_contact_for_trace(notice: NoticeData) -> tuple[str, str, str, str, str]:
    """Legacy single-contact wrapper. Returns (first, last, address, city, zip)."""
    contacts = _get_contacts_for_trace(notice, max_signing_traces=1)
    if contacts:
        first, last, addr, city, zip_code, _ = contacts[0]
        return (first, last, addr, city, zip_code)
    return ("", "", "", "", "")


def _lookup_missing_heir_addresses(
    notice: NoticeData, api_key: str | None,
) -> int:
    """Fill in mailing addresses for signing-authority heirs that lack one.

    For each living heir with signing_authority=true but no `street`, runs the
    existing DM address waterfall (Knox Tax → Serper/Firecrawl → DDG) and stores
    the result back onto the heir. Mutates notice.heir_map_json in place.

    Returns the number of heirs that gained an address.
    """
    if not notice.heir_map_json:
        return 0
    try:
        heirs = json.loads(notice.heir_map_json)
    except (json.JSONDecodeError, TypeError):
        return 0
    if not isinstance(heirs, list):
        return 0

    # Lazy import to avoid a hard dependency cycle on obituary_enricher
    from obituary_enricher import _lookup_dm_address

    city_hint = (notice.city or "").strip()
    filled = 0
    for heir in heirs:
        if not isinstance(heir, dict):
            continue
        if not heir.get("signing_authority"):
            continue
        if heir.get("status") == "deceased":
            continue
        if (heir.get("street") or "").strip():
            continue
        heir_name = (heir.get("name") or "").strip()
        if not heir_name:
            continue

        try:
            addr = _lookup_dm_address(
                heir_name, city_hint, api_key or "", tracerfy_tier1=False,
            )
        except Exception as e:
            logger.debug("Heir address lookup failed for %s: %s", heir_name, e)
            continue
        if addr and addr.get("street"):
            heir["street"] = addr.get("street", "")
            heir["city"] = addr.get("city", "") or city_hint
            heir["state"] = addr.get("state", "") or ""
            heir["zip"] = addr.get("zip", "")
            heir["address_source"] = addr.get("source", "")
            filled += 1
            logger.info(
                "  Heir address filled: %s → %s, %s",
                heir_name, heir["street"], heir.get("city", ""),
            )

    if filled:
        notice.heir_map_json = json.dumps(heirs, ensure_ascii=False)
    return filled


def batch_skip_trace(
    notices: list[NoticeData],
    max_signing_traces: int = 5,
    lookup_heir_addresses: bool = True,
    address_lookup_api_key: str | None = None,
) -> dict:
    """Run Tracerfy batch skip trace on all records.

    Submits a single batch CSV to POST /v1/api/trace/, polls for results,
    and populates phone/email fields on each NoticeData object.

    For deceased owners, traces ALL signing-authority heirs (up to max_signing_traces
    per property). DM #1's phones go to flat NoticeData fields; other heirs'
    phones/emails are stored in their heir_map_json entry.

    When lookup_heir_addresses is True, signing-authority heirs without a known
    mailing address get one looked up (Knox Tax → people search) before the trace
    so Tracerfy has enough info to return phones. Uses ANTHROPIC_API_KEY (or the
    explicit override) for LLM-based extraction from people-search pages.

    Returns stats dict: {total, submitted, matched, phones_found, emails_found,
                         cost, signing_heirs_traced, heir_addresses_filled}.
    """
    stats = {
        "total": len(notices),
        "submitted": 0,
        "matched": 0,
        "phones_found": 0,
        "emails_found": 0,
        "cost": 0.0,
        "signing_heirs_traced": 0,
        "heir_addresses_filled": 0,
        "credits_exhausted": False,
    }

    if not cfg.TRACERFY_API_KEY:
        logger.warning("Tracerfy API key not set — skipping batch skip trace")
        return stats

    # Fill missing heir addresses BEFORE building the trace batch — otherwise
    # those heirs get silently dropped at the `if not heir.get("street")` check
    # in _get_contacts_for_trace and never get Tracerfy phones.
    if lookup_heir_addresses:
        llm_key = address_lookup_api_key or getattr(cfg, "ANTHROPIC_API_KEY", "") or None
        for notice in notices:
            if notice.owner_deceased != "yes":
                continue
            try:
                stats["heir_addresses_filled"] += _lookup_missing_heir_addresses(notice, llm_key)
            except Exception:
                logger.exception("Heir address lookup pass failed for notice")
        if stats["heir_addresses_filled"]:
            logger.info("Heir address backfill: %d heir(s) gained an address",
                        stats["heir_addresses_filled"])

    # Build lookup map: list of (notice, first, last, address, city, zip, heir_key)
    # Multiple entries per notice for signing-authority heirs
    lookup_map: list[tuple[NoticeData, str, str, str, str, str, str]] = []
    for notice in notices:
        # Skip records that already have phone data (DM #1)
        contacts = _get_contacts_for_trace(notice, max_signing_traces)
        for i, (first, last, address, city, zip_code, heir_key) in enumerate(contacts):
            # Skip DM #1 if already has phones
            if i == 0 and notice.primary_phone:
                continue
            # Skip heirs already traced (have phones in heir_map_json)
            if i > 0 and _heir_has_phones(notice, heir_key):
                continue
            lookup_map.append((notice, first, last, address, city, zip_code, heir_key))

    if not lookup_map:
        logger.info("Tracerfy: no records to skip-trace (all have phones or no valid names)")
        return stats

    stats["submitted"] = len(lookup_map)
    stats["signing_heirs_traced"] = sum(
        1 for n, _, _, _, _, _, hk in lookup_map
        if n.decision_maker_name and hk != n.decision_maker_name
    )
    logger.info("Tracerfy batch: submitting %d contacts (%d notices, %d signing heirs) — $%.2f",
                len(lookup_map),
                len(set(id(n) for n, *_ in lookup_map)),
                stats["signing_heirs_traced"],
                len(lookup_map) * 0.02)

    # Build in-memory CSV
    csv_buffer = io.StringIO()
    writer = csv.writer(csv_buffer)
    writer.writerow(["first_name", "last_name", "address", "city", "state",
                     "zip", "mail_address", "mail_city", "mail_state"])
    for notice_ref, first, last, address, city, zip_code, _ in lookup_map:
        state = notice_ref.state or ""
        writer.writerow([first, last, address, city, state, zip_code, "", "", ""])
    csv_content = csv_buffer.getvalue()
    csv_buffer.close()

    try:
        # Submit batch trace job
        resp = requests.post(
            TRACERFY_TRACE_URL,
            headers={"Authorization": f"Bearer {cfg.TRACERFY_API_KEY}"},
            data={
                "first_name_column": "first_name",
                "last_name_column": "last_name",
                "address_column": "address",
                "city_column": "city",
                "state_column": "state",
                "zip_column": "zip",
                "mail_address_column": "mail_address",
                "mail_city_column": "mail_city",
                "mail_state_column": "mail_state",
                "mailing_zip_column": "zip",
            },
            files={"csv_file": ("skip_trace_batch.csv", csv_content, "text/csv")},
            timeout=30,
        )
        if resp.status_code == 402:
            # Credits exhausted — surface explicitly so the pipeline summary
            # shows this as an account issue rather than a silent 0-match.
            stats["credits_exhausted"] = True
            logger.error(
                "Tracerfy batch 402 — INSUFFICIENT CREDITS. Response: %s",
                resp.text[:500],
            )
            return stats
        if resp.status_code != 200:
            logger.warning("Tracerfy batch %d response: %s",
                           resp.status_code, resp.text[:500])
        resp.raise_for_status()
        queue_data = resp.json()
        queue_id = queue_data.get("queue_id")
        if not queue_id:
            logger.warning("Tracerfy batch returned no queue_id")
            return stats

        est_wait = queue_data.get("estimated_wait_seconds", "unknown")
        logger.info("  Tracerfy batch job %s submitted (est. %ss)", queue_id, est_wait)

        # Poll for results (up to 15 minutes; big batches take longer than 5)
        last_rows: list[dict] = []
        for attempt in range(180):
            time.sleep(5)
            result_resp = requests.get(
                f"{TRACERFY_QUEUE_URL}{queue_id}",
                headers={"Authorization": f"Bearer {cfg.TRACERFY_API_KEY}"},
                timeout=15,
            )
            result_resp.raise_for_status()
            result_data = result_resp.json()

            # Handle both response formats
            if isinstance(result_data, list):
                if not result_data and _queue_pending(queue_id) is False:
                    result_data = []            # finished with zero hits (2026-12-21)
                    records = []
                elif not result_data:
                    # Empty list = still processing, keep polling
                    if attempt % 6 == 5:
                        logger.info("  Tracerfy batch still processing (%ds)...",
                                    (attempt + 1) * 5)
                    continue
                # Rows arrive while the job is still running - see
                # trace_contacts(). Wait for the job to say it is done.
                last_rows = result_data
                if _queue_pending(queue_id) is not False:
                    continue
                records = result_data
            elif isinstance(result_data, dict):
                status = result_data.get("status", "")
                if status == "failed":
                    logger.warning("Tracerfy batch job %s failed", queue_id)
                    return stats
                if status != "completed":
                    if attempt % 6 == 5:
                        logger.info("  Tracerfy batch still processing (%ds)...",
                                    (attempt + 1) * 5)
                    continue
                records = result_data.get("records", [])
            else:
                continue

            # Match results back to notices
            _match_results(records, lookup_map, stats)
            stats["cost"] = stats["submitted"] * 0.02
            logger.info("  Tracerfy batch complete: %d/%d matched, %d phones, %d emails, $%.2f",
                        stats["matched"], stats["submitted"],
                        stats["phones_found"], stats["emails_found"], stats["cost"])

            # Retry unmatched records with compound surnames using alternate name splits
            _retry_compound_names(notices, lookup_map, stats)

            return stats

        stats["cost"] = stats["submitted"] * 0.02  # Still charged
        if last_rows:
            logger.error("Tracerfy job %s not confirmed finished after 15 min - matching the "
                         "%d row(s) read so far. Full results stay downloadable free from "
                         "/v1/api/queues/; do NOT re-submit.", queue_id, len(last_rows))
            _match_results(last_rows, lookup_map, stats)
            return stats
        logger.warning("Tracerfy batch job %s timed out after 15 min", queue_id)
        return stats

    except Exception as e:
        logger.warning("Tracerfy batch skip trace failed: %s", e)
        return stats


def _retry_compound_names(
    notices: list[NoticeData],
    lookup_map: list,
    stats: dict,
) -> None:
    """Retry unmatched records that have multi-word last names with alternate splits.

    For compound surnames like "DE LA TORRE" or "OROZCO MUNOZ", the primary
    split may not match Tracerfy's records. This submits a small follow-up
    batch with alternate name splits for unmatched records only.
    """
    if not cfg.TRACERFY_API_KEY:
        return

    # Find unmatched records with compound last names
    matched_keys = set()
    for notice in notices:
        if notice.primary_phone:
            name = (notice.owner_name or "").strip()
            matched_keys.add(name.lower())

    retry_entries: list[tuple[NoticeData, str, str, str, str, str, str]] = []
    for notice, first, last, address, city, zip_code, heir_key in lookup_map:
        if heir_key.lower() in matched_keys:
            continue
        if notice.primary_phone:
            continue
        name = heir_key
        alts = _alt_name_splits(name)
        if not alts:
            continue
        for alt_first, alt_last in alts:
            retry_entries.append(
                (notice, alt_first, alt_last, address, city, zip_code, heir_key)
            )

    if not retry_entries:
        return

    logger.info("  Tracerfy retry: %d alternate name splits for %d unmatched compound names ($%.2f)",
                len(retry_entries),
                len(set(hk for _, _, _, _, _, _, hk in retry_entries)),
                len(retry_entries) * 0.02)

    csv_buffer = io.StringIO()
    writer = csv.writer(csv_buffer)
    writer.writerow(["first_name", "last_name", "address", "city", "state",
                     "zip", "mail_address", "mail_city", "mail_state"])
    for notice_ref, first, last, address, city, zip_code, _ in retry_entries:
        state = notice_ref.state or ""
        writer.writerow([first, last, address, city, state, zip_code, "", "", ""])
    csv_content = csv_buffer.getvalue()
    csv_buffer.close()

    try:
        resp = requests.post(
            TRACERFY_TRACE_URL,
            headers={"Authorization": f"Bearer {cfg.TRACERFY_API_KEY}"},
            data={
                "first_name_column": "first_name",
                "last_name_column": "last_name",
                "address_column": "address",
                "city_column": "city",
                "state_column": "state",
                "zip_column": "zip",
                "mail_address_column": "mail_address",
                "mail_city_column": "mail_city",
                "mail_state_column": "mail_state",
                "mailing_zip_column": "zip",
            },
            files={"csv_file": ("retry_batch.csv", csv_content, "text/csv")},
            timeout=30,
        )
        if resp.status_code != 200:
            logger.warning("  Tracerfy retry batch %d: %s", resp.status_code, resp.text[:200])
            return
        queue_data = resp.json()
        queue_id = queue_data.get("queue_id")
        if not queue_id:
            return

        logger.info("  Tracerfy retry job %s submitted", queue_id)

        for attempt in range(180):
            time.sleep(5)
            result_resp = requests.get(
                f"{TRACERFY_QUEUE_URL}{queue_id}",
                headers={"Authorization": f"Bearer {cfg.TRACERFY_API_KEY}"},
                timeout=15,
            )
            result_resp.raise_for_status()
            result_data = result_resp.json()

            if isinstance(result_data, list):
                if not result_data:
                    continue
                if _queue_pending(queue_id) is not False:   # partial rows - see trace_contacts()
                    continue
                records = result_data
            elif isinstance(result_data, dict):
                if result_data.get("status") == "failed":
                    return
                if result_data.get("status") != "completed":
                    continue
                records = result_data.get("records", [])
            else:
                continue

            _match_results(records, retry_entries, stats)
            retry_cost = len(retry_entries) * 0.02
            stats["cost"] += retry_cost
            stats["submitted"] += len(retry_entries)
            retry_matched = sum(1 for r in records if any(
                (r.get("first_name") or "").strip().lower() == f.lower()
                and (r.get("last_name") or "").strip().lower() == l.lower()
                for _, f, l, *_ in retry_entries
            ))
            logger.info("  Tracerfy retry complete: %d additional matches, $%.2f",
                        retry_matched, retry_cost)
            return

    except Exception as e:
        logger.warning("  Tracerfy retry failed: %s", e)


def _heir_has_phones(notice: NoticeData, heir_key: str) -> bool:
    """Check if a specific heir already has phone data in heir_map_json."""
    if not notice.heir_map_json:
        return False
    try:
        heirs = json.loads(notice.heir_map_json)
        for h in heirs:
            if h.get("name", "").lower() == heir_key.lower():
                return bool(h.get("phones"))
    except (json.JSONDecodeError, TypeError):
        pass
    return False


def _match_results(records: list, lookup_map: list, stats: dict) -> None:
    """Match Tracerfy batch response records back to NoticeData objects.

    DM #1's phones/emails go to flat NoticeData fields (backward compat).
    Other signing heirs' phones/emails go into their heir_map_json entry.
    """
    for rec in records:
        if not isinstance(rec, dict):
            continue

        rec_first = (rec.get("first_name") or "").strip().lower()
        rec_last = (rec.get("last_name") or "").strip().lower()
        if not rec_first or not rec_last:
            continue

        # Find matching entry in lookup_map
        for notice, first, last, address, city, zip_code, heir_key in lookup_map:
            if first.lower() != rec_first or last.lower() != rec_last:
                continue

            # Extract phones and emails from response
            phones = []
            for field in PHONE_FIELDS:
                value = (rec.get(field) or "").strip()
                if value:
                    phones.append(value)

            emails = []
            for field in EMAIL_FIELDS:
                value = (rec.get(field) or "").strip()
                if value:
                    emails.append(value)

            if not phones and not emails:
                break

            # Is this the primary DM (#1)?
            is_primary = (
                notice.decision_maker_name
                and heir_key.lower() == notice.decision_maker_name.strip().lower()
            ) or notice.owner_deceased != "yes"

            if is_primary and not notice.primary_phone:
                # Populate flat NoticeData phone/email fields (backward compat)
                for i, field in enumerate(PHONE_FIELDS):
                    if i < len(phones):
                        setattr(notice, field, phones[i])
                for i, field in enumerate(EMAIL_FIELDS):
                    if i < len(emails):
                        setattr(notice, field, emails[i])
            elif not is_primary:
                # Store on the heir's entry in heir_map_json
                _store_heir_phones(notice, heir_key, phones, emails)

            stats["matched"] += 1
            stats["phones_found"] += len(phones)
            stats["emails_found"] += len(emails)
            logger.info("    %s %s: %d phones, %d emails%s",
                        first, last, len(phones), len(emails),
                        " (signing heir)" if not is_primary else "")
            break


def _store_heir_phones(
    notice: NoticeData, heir_key: str,
    phones: list[str], emails: list[str],
) -> None:
    """Store phones/emails on a specific heir's entry in heir_map_json."""
    if not notice.heir_map_json:
        return
    try:
        heirs = json.loads(notice.heir_map_json)
        for h in heirs:
            if h.get("name", "").lower() == heir_key.lower():
                h["phones"] = phones
                h["emails"] = emails
                break
        notice.heir_map_json = json.dumps(heirs, ensure_ascii=False)
    except (json.JSONDecodeError, TypeError):
        pass

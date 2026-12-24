"""Entry point for SiftStack — full-stack REI operations platform.

Runs as either:
  - Apify Actor (when APIFY_IS_AT_HOME is set — reads input from Actor.get_input())
  - Standalone CLI (python src/main.py daily --counties Knox --types foreclosure)
"""

import argparse
import asyncio
import logging
import os
import sys
from datetime import datetime
from pathlib import Path
from typing import Optional  # used in annotations; Python 3.12 on the agents box evaluates them at load

import config
from config import (
    LOG_DIR,
    NOTICE_TYPES,
    OUTPUT_DIR,
    SAVED_SEARCHES,
    SavedSearch,
)
from data_formatter import deduplicate, write_csv, write_csv_by_type
from scraper import scrape_all

logger = logging.getLogger(__name__)


# ── Shared helpers ────────────────────────────────────────────────────


def _filter_searches(
    counties: list[str] | None,
    types: list[str] | None,
) -> list[SavedSearch]:
    """Filter SAVED_SEARCHES by county and/or notice type."""
    searches = list(SAVED_SEARCHES)

    if counties:
        county_set = {c.lower() for c in counties}
        searches = [s for s in searches if s.county.lower() in county_set]

    if types:
        type_set = {t.lower() for t in types}
        searches = [s for s in searches if s.notice_type.lower() in type_set]

    return searches


# ── Preflight health checks ─────────────────────────────────────────


def _preflight_check(mode: str, searches: list[SavedSearch] | None = None) -> list[str]:
    """Verify required API keys and service connectivity before running.

    Args:
        searches: Filtered search list for this run. When provided, credential
                  checks are scoped to the sources actually in use so that an
                  Oklahoma-only run doesn't fail on missing TN credentials.

    Returns a list of failure descriptions. Empty list = all checks passed.
    """
    failures: list[str] = []

    # ── Credential checks (mode-dependent) ──────────────────────────
    scrape_modes = {"daily", "historical"}
    enrichment_modes = scrape_modes | {"pdf-import", "photo-import", "dropbox-watch", "csv-import"}
    datasift_modes = {"manage-presets", "manage-sold", "phone-validate"}

    # list-searches logs in to tnpublicnotice but never opens a notice, so it needs
    # the site credentials without the CAPTCHA balance.
    if mode == "list-searches":
        if not config.TNPN_EMAIL or not config.TNPN_PASSWORD:
            failures.append("TNPN_EMAIL / TNPN_PASSWORD not set (required for list-searches)")
    if mode in scrape_modes:
        # Only require TNPN creds when tnpn-source searches are in scope.
        # OK searches (OSCN) are public and need no credentials.
        active = searches if searches is not None else list(SAVED_SEARCHES)
        has_tnpn = any(s.source == "tnpn" for s in active)
        if has_tnpn:
            if not config.TNPN_EMAIL or not config.TNPN_PASSWORD:
                failures.append("TNPN_EMAIL / TNPN_PASSWORD not set (required for TN scraping)")
            if not config.CAPTCHA_API_KEY:
                failures.append("CAPTCHA_API_KEY not set (CAPTCHA solving will fail)")

    if mode in enrichment_modes:
        # These are warnings, not blockers — pipeline degrades gracefully
        if not config.SMARTY_AUTH_ID or not config.SMARTY_AUTH_TOKEN:
            logger.warning("Preflight: SMARTY credentials missing — address standardization will be skipped")
        if not config.OPENWEBNINJA_API_KEY:
            logger.warning("Preflight: OPENWEBNINJA_API_KEY missing — Zillow enrichment will be skipped")
        if not config.ANTHROPIC_API_KEY:
            logger.warning("Preflight: ANTHROPIC_API_KEY missing — obituary search and LLM parsing will be skipped")

    if mode in datasift_modes:
        if not config.DATASIFT_EMAIL or not config.DATASIFT_PASSWORD:
            failures.append("DATASIFT_EMAIL / DATASIFT_PASSWORD not set (required for DataSift operations)")

    if mode == "dropbox-watch":
        if not config.DROPBOX_APP_KEY or not config.DROPBOX_APP_SECRET or not config.DROPBOX_REFRESH_TOKEN:
            failures.append("DROPBOX credentials incomplete (need APP_KEY, APP_SECRET, REFRESH_TOKEN)")

    if mode == "phone-validate":
        if not config.TRESTLE_API_KEY:
            failures.append("TRESTLE_API_KEY not set (required for phone validation)")

    # ── Connectivity checks (only for TN scrape modes) ─────────────
    if mode in scrape_modes and has_tnpn:
        import requests as _requests
        try:
            resp = _requests.head(config.BASE_URL, timeout=10, allow_redirects=True)
            if resp.status_code >= 500:
                failures.append(f"tnpublicnotice.com returned {resp.status_code} — site may be down")
        except Exception as e:
            failures.append(f"Cannot reach tnpublicnotice.com: {e}")

    # ── 2Captcha balance check (TN only) ───────────────────────────
    if mode in scrape_modes and has_tnpn and config.CAPTCHA_API_KEY:
        import requests as _requests
        try:
            resp = _requests.get(
                f"https://2captcha.com/res.php?key={config.CAPTCHA_API_KEY}&action=getbalance",
                timeout=10,
            )
            balance_text = resp.text.strip()
            try:
                balance = float(balance_text)
                if balance < 0.50:
                    failures.append(f"2Captcha balance too low: ${balance:.2f} (need at least $0.50)")
                else:
                    logger.info("Preflight: 2Captcha balance: $%.2f", balance)
            except ValueError:
                if "ERROR" in balance_text:
                    failures.append(f"2Captcha API key invalid: {balance_text}")
        except Exception as e:
            logger.warning("Preflight: Could not check 2Captcha balance: %s", e)

    return failures


# ── Apify Actor mode ─────────────────────────────────────────────────


async def actor_main() -> None:
    """Run as an Apify Actor — full automated pipeline.

    Scrape → Enrich → Tracerfy → DataSift Upload → Slack Notification.
    """
    from apify import Actor
    from time import time as _time

    # Set up Python logging so all modules output at INFO level
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    async with Actor:
        pipeline_start = _time()
        actor_input = await Actor.get_input() or {}

        # Override config credentials from Actor input.
        # Set both config.* AND os.environ so downstream modules that read
        # from either source (e.g., datasift_uploader uses os.environ) pick them up.
        _cred_map = {
            "TNPN_EMAIL": actor_input.get("tn_username", ""),
            "TNPN_PASSWORD": actor_input.get("tn_password", ""),
            "CAPTCHA_API_KEY": actor_input.get("captcha_api_key", ""),
            "ANTHROPIC_API_KEY": actor_input.get("anthropic_api_key", ""),
            "SMARTY_AUTH_ID": actor_input.get("smarty_auth_id", ""),
            "SMARTY_AUTH_TOKEN": actor_input.get("smarty_auth_token", ""),
            "OPENWEBNINJA_API_KEY": actor_input.get("openwebninja_api_key", ""),
            "SERPER_API_KEY": actor_input.get("serper_api_key", ""),
            "FIRECRAWL_API_KEY": actor_input.get("firecrawl_api_key", ""),
            "TRACERFY_API_KEY": actor_input.get("tracerfy_api_key", ""),
            "DATASIFT_EMAIL": actor_input.get("datasift_email", ""),
            "DATASIFT_PASSWORD": actor_input.get("datasift_password", ""),
            "SLACK_WEBHOOK_URL": actor_input.get("slack_webhook_url", ""),
            "TRESTLE_API_KEY": actor_input.get("trestle_api_key", ""),
        }
        for key, val in _cred_map.items():
            setattr(config, key, val)
            if val:
                os.environ[key] = val

        mode = actor_input.get("mode", "daily")
        counties = actor_input.get("counties") or None
        types = actor_input.get("types") or None
        since_date_override = actor_input.get("since_date", "").strip()
        start_page = int(actor_input.get("start_page", 1) or 1)
        drive_folder_id = actor_input.get("google_drive_folder_id", "")
        drive_key_b64 = actor_input.get("google_service_account_key", "")

        # Pipeline toggles
        do_tracerfy = actor_input.get("run_tracerfy", False)
        do_notify_slack = actor_input.get("notify_slack", True)
        # Deep prospecting (obituary/heir/DM resolution -> skip trace -> DP PDFs) is
        # OFF by default: the daily run uploads data + screenshots straight to
        # DataSift, and a separate pipeline handles deep prospecting. Flip
        # resolve_heirs on to deep-prospect inline. All modules stay in the tree.
        resolve_heirs = actor_input.get("resolve_heirs", False)

        # Buy box / filter toggles
        include_vacant = actor_input.get("include_vacant", False)
        include_commercial = actor_input.get("include_commercial", False)
        include_entities = actor_input.get("include_entities", False)

        # Validate
        if not config.TNPN_EMAIL or not config.TNPN_PASSWORD:
            Actor.log.error("tn_username and tn_password are required")
            try:
                from slack_notifier import notify_preflight_failure
                notify_preflight_failure(["TNPN credentials missing"])
            except Exception:
                pass
            await Actor.fail(status_message="Missing SiftStack credentials")
            return
        if not config.CAPTCHA_API_KEY:
            Actor.log.warning("captcha_api_key not set — CAPTCHA solving will fail")

        # Filter searches
        searches = _filter_searches(counties, types)
        if not searches:
            Actor.log.error("No saved searches match the given counties/types filters")
            await Actor.fail(status_message="No matching saved searches")
            return

        Actor.log.info(
            "Running %d saved searches: %s",
            len(searches),
            ", ".join(s.saved_search_name for s in searches),
        )

        # Set up residential proxy if requested
        proxy_url: str | None = None
        use_proxy = actor_input.get("use_residential_proxy", True)
        if use_proxy:
            try:
                proxy_config = await Actor.create_proxy_configuration(
                    groups=["RESIDENTIAL"]
                )
                proxy_url = await proxy_config.new_url()
                Actor.log.info("Residential proxy configured")
            except Exception:
                Actor.log.warning("Could not configure residential proxy — running without proxy")

        # Track seen notice IDs for incremental dedup
        seen_ids: set[str] = set()
        # One business-tz run date for the whole run so every dataset row shares
        # it (no midnight straddle across incremental pushes) and the run-window
        # cutoff matches the enrichment date_added stamp.
        run_today = config.run_date()

        def _notice_id(url: str) -> str:
            import re
            m = re.search(r"[?&]ID=(\d+)", url)
            return m.group(1) if m else ""

        async def push_batch(batch_notices):
            """Push new unique notices to dataset immediately after each search."""
            unique = []
            for n in batch_notices:
                nid = _notice_id(n.source_url)
                if nid and nid in seen_ids:
                    continue
                if nid:
                    seen_ids.add(nid)
                unique.append(n)
            if unique:
                _today = run_today  # one business-tz date for the whole run
                await Actor.push_data([
                    {
                        "date_added": n.date_added or _today,
                        "date_published": n.date_published,
                        "address": n.address,
                        "city": n.city,
                        "state": n.state,
                        "zip": n.zip,
                        "owner_name": n.owner_name,
                        "notice_type": n.notice_type,
                        "county": n.county,
                        "decedent_name": n.decedent_name,
                        "owner_street": n.owner_street,
                        "owner_city": n.owner_city,
                        "owner_state": n.owner_state,
                        "owner_zip": n.owner_zip,
                        "auction_date": n.auction_date,
                        "zip_plus4": n.zip_plus4,
                        "latitude": n.latitude,
                        "longitude": n.longitude,
                        "dpv_match_code": n.dpv_match_code,
                        "vacant": n.vacant,
                        "rdi": n.rdi,
                        "mls_status": n.mls_status,
                        "mls_listing_price": n.mls_listing_price,
                        "mls_last_sold_date": n.mls_last_sold_date,
                        "mls_last_sold_price": n.mls_last_sold_price,
                        "estimated_value": n.estimated_value,
                        "estimated_equity": n.estimated_equity,
                        "equity_percent": n.equity_percent,
                        "property_type": n.property_type,
                        "bedrooms": n.bedrooms,
                        "bathrooms": n.bathrooms,
                        "sqft": n.sqft,
                        "year_built": n.year_built,
                        "lot_size": n.lot_size,
                        "source_url": n.source_url,
                        "raw_text": n.raw_text[:5000] if n.raw_text else "",
                    }
                    for n in unique
                ])
                Actor.log.info("Pushed %d records to dataset (incremental)", len(unique))

        # Log LLM parser status
        if config.ANTHROPIC_API_KEY:
            Actor.log.info("LLM fallback enabled (Claude Haiku) for missing fields")
        else:
            Actor.log.info("LLM fallback disabled — set anthropic_api_key to enable")

        if start_page > 1:
            Actor.log.info("Starting from page %d (skipping earlier pages)", start_page)

        try:
            kvs = await Actor.open_key_value_store()

            # ── Load last_run_date from Apify KVS (persists between runs) ──
            if mode == "daily" and not since_date_override:
                stored = await kvs.get_value("last_run_date")
                if stored:
                    since_date_override = stored
                    Actor.log.info("Daily mode: using stored last_run_date = %s", stored)
                else:
                    Actor.log.info("Daily mode: no stored last_run_date, defaulting to 7 days")

            # ── Load cross-run seen-ID cache from KVS (makes daily re-runs idempotent) ──
            seen_ids = await kvs.get_value("seen_notice_ids") or {}
            Actor.log.info("Loaded %d previously-seen notice IDs from KVS", len(seen_ids))

            async def persist_seen_ids(ids: dict) -> None:
                """Mid-run persistence — if a later search crashes, progress is kept."""
                try:
                    await kvs.set_value("seen_notice_ids", ids)
                    await kvs.set_value("last_run_date", run_today)
                except Exception as e:
                    Actor.log.warning("Failed to persist seen_notice_ids to KVS: %s", e)

            # ── Scrape ────────────────────────────────────────────────
            notices = await scrape_all(
                mode=mode, searches=searches, proxy_url=proxy_url, on_batch=push_batch,
                since_date_override=since_date_override or None,
                llm_api_key=config.ANTHROPIC_API_KEY or None,
                start_page=start_page,
                seen_ids=seen_ids,
                on_search_complete=persist_seen_ids,
            )
            # Handle async probate lookup before pipeline (requires await)
            probate_notices = [n for n in notices if n.notice_type == "probate" and n.decedent_name and not n.address]
            if probate_notices:
                try:
                    from property_lookup import lookup_decedent_properties
                    Actor.log.info("Looking up property addresses for %d probate notices...", len(probate_notices))
                    await lookup_decedent_properties(probate_notices)
                except ImportError:
                    Actor.log.warning("property_lookup module not found -- skipping property lookup")
                except Exception as e:
                    Actor.log.warning("Property lookup failed: %s -- continuing without lookups", e)

            # ── Enrichment ────────────────────────────────────────────
            from enrichment_pipeline import PipelineOptions, run_enrichment_pipeline

            opts = PipelineOptions(
                skip_parcel_lookup=True,  # web scrape notices don't have parcel IDs
                skip_vacant_filter=include_vacant,
                skip_commercial_filter=include_commercial,
                skip_entity_filter=include_entities,
                skip_obituary=not resolve_heirs,  # deep prospecting off by default
                source_label="Apify Actor",
            )
            notices = run_enrichment_pipeline(notices, opts)

            if not notices:
                # A zero-notice run is a FAILURE, not a quiet success. This
                # branch used to `return` before the Slack block below, so 13
                # consecutive dead runs (2026-07-13 onward) reported nothing at
                # all while Apify marked each one SUCCEEDED. Alert loudly and
                # exit non-zero so the scheduler surfaces it.
                Actor.log.error(
                    "STALE RUN: 0 notices scraped. The upstream source is "
                    "unreachable or its gate changed. Not a normal empty day."
                )
                if do_notify_slack and config.SLACK_WEBHOOK_URL:
                    try:
                        from slack_notifier import _send_webhook
                        # Text first, URL second. These were reversed until
                        # 2026-08-28, which bound the URL to `text` and posted the
                        # message to a non-URL: requests raised, _send_webhook's
                        # bare except swallowed it, and this alert had never once
                        # fired. Exactly the class of silent failure it warns about.
                        _send_webhook(
                            ":rotating_light: *SiftStack scrape produced ZERO notices*\n"
                            "Searches ran and completed, but nothing was captured. "
                            "This is how the scrape sat broken for 19 days in July 2026 "
                            "(reCAPTCHA -> Cloudflare Turnstile migration).\n"
                            "Check: notice gate/CAPTCHA type, residential proxy, "
                            "and whether detail pages return a logged-out shell.",
                            config.SLACK_WEBHOOK_URL,
                        )
                    except Exception as exc:
                        Actor.log.warning("Slack stale-run alert failed: %s", exc)
                await Actor.fail(status_message="Zero notices scraped (stale run)")
                return

            total = len(notices)

            # ── Tracerfy Skip Trace (DP candidates only) ────────────
            # Only run Tracerfy on records that need deep prospecting
            # (deceased owners, heir maps, decision makers). Basic records
            # get skip traced for free inside DataSift's unlimited plan.
            tracerfy_stats = None
            if do_tracerfy and config.TRACERFY_API_KEY:
                dp_for_tracerfy = [
                    n for n in notices
                    if n.owner_deceased == "yes" or n.heir_map_json or n.decision_maker_name
                ]
                if dp_for_tracerfy:
                    Actor.log.info("Running Tracerfy on %d DP candidates (%d basic records skipped)...",
                                   len(dp_for_tracerfy), total - len(dp_for_tracerfy))
                    try:
                        from tracerfy_skip_tracer import batch_skip_trace
                        tracerfy_stats = batch_skip_trace(dp_for_tracerfy)
                        Actor.log.info(
                            "Tracerfy: %d/%d matched, %d phones, %d emails, $%.2f",
                            tracerfy_stats["matched"], tracerfy_stats["submitted"],
                            tracerfy_stats["phones_found"], tracerfy_stats["emails_found"],
                            tracerfy_stats["cost"],
                        )
                    except Exception as e:
                        Actor.log.warning("Tracerfy skip trace failed: %s — continuing", e)
                else:
                    Actor.log.info("No DP candidates — Tracerfy skipped (0 deceased/DM records)")
            elif do_tracerfy:
                Actor.log.info("Tracerfy skipped — no API key configured")

            # ── Generate Deep Prospecting PDFs ────────────────────────
            # Only generate PDFs for records that have deep prospecting data:
            # deceased owners with heir/DM info, or records with signing chains.
            # Basic records (just address + owner) don't need a PDF.
            pdf_urls = []
            dp_candidates = [
                n for n in notices
                if n.owner_deceased == "yes" or n.heir_map_json or n.decision_maker_name
            ]

            # Score every phone (DM #1 + all heirs) with Trestle before rendering,
            # so signing-chain phones get tier badges — not just DM #1's.
            phone_tiers: dict = {}
            if dp_candidates and config.TRESTLE_API_KEY:
                try:
                    from phone_validator import score_record_phones
                    phone_tiers = score_record_phones(dp_candidates, config.TRESTLE_API_KEY)
                    Actor.log.info("Trestle scored %d unique phones across DP candidates",
                                   len(phone_tiers))
                except Exception as e:
                    Actor.log.warning("Per-record Trestle scoring failed: %s — continuing", e)

            if dp_candidates:
                try:
                    from report_generator import generate_record_pdf
                    kvs = await Actor.open_key_value_store()
                    kvs_id = getattr(kvs, 'id', None) or getattr(kvs, '_id', '')
                    report_dir = Path("output/reports")

                    for n in dp_candidates:
                        pdf_path = generate_record_pdf(
                            n, output_dir=report_dir, phone_tiers=phone_tiers,
                        )
                        key = pdf_path.name
                        with open(pdf_path, "rb") as f:
                            await kvs.set_value(key, f.read(), content_type="application/pdf")
                        url = f"https://api.apify.com/v2/key-value-stores/{kvs_id}/records/{key}"
                        pdf_urls.append({"address": n.address, "url": url})

                    Actor.log.info("Generated %d deep prospecting PDFs (%d records skipped — no DP data)",
                                   len(pdf_urls), total - len(dp_candidates))
                except Exception as e:
                    Actor.log.warning("PDF generation failed: %s — continuing", e)
            else:
                Actor.log.info("No records need deep prospecting PDFs")

            # ── Write CSV ─────────────────────────────────────────────
            csv_path = write_csv(notices)
            if not kvs:
                kvs = await Actor.open_key_value_store()
            with open(csv_path, "rb") as f:
                await kvs.set_value("output.csv", f.read(), content_type="text/csv")
            Actor.log.info("CSV saved to key-value store as 'output.csv'")

            # ── Google Drive Upload ───────────────────────────────────
            if drive_folder_id and drive_key_b64:
                Actor.log.info("Uploading to Google Drive...")
                from drive_uploader import upload_csv, upload_summary

                by_type: dict[str, int] = {}
                by_county: dict[str, int] = {}
                for n in notices:
                    by_type[n.notice_type] = by_type.get(n.notice_type, 0) + 1
                    by_county[n.county] = by_county.get(n.county, 0) + 1

                file_id = upload_csv(csv_path, drive_folder_id, drive_key_b64, total)
                if file_id:
                    Actor.log.info("CSV uploaded to Drive (file ID: %s)", file_id)
                else:
                    Actor.log.error("CSV upload to Drive failed — CSV still in key-value store")

                upload_summary(by_type, by_county, total, drive_folder_id, drive_key_b64)
            elif drive_folder_id:
                Actor.log.warning("google_drive_folder_id set but google_service_account_key missing — skipping Drive upload")

            # ── Host notice screenshots (proof-of-source) ─────────────
            # Push each foreclosure's notice screenshot to the KVS and set a
            # shareable URL so the DataSift Notes link + "Notice Screenshot"
            # field travel with the record. Mirrors the PDF KVS pattern above.
            try:
                shots = [n for n in notices if getattr(n, "notice_screenshot_path", "")]
                if shots:
                    # Prefer DROPBOX (a PERMANENT public ?raw=1 link) so the auction
                    # image travels with the lead forever; fall back to the Apify KVS
                    # (ephemeral, ~7 days) per-image if Dropbox is unavailable.
                    import config as _cfg
                    use_dropbox = bool(_cfg.DROPBOX_REFRESH_TOKEN or os.environ.get("DROPBOX_ACCESS_TOKEN"))
                    dbx = None
                    if use_dropbox:
                        try:
                            from dropbox_uploader import upload_and_share, direct_url, _get_client
                            dbx = _get_client()
                        except Exception as e:
                            Actor.log.warning("Dropbox init failed (%s); falling back to KVS screenshots", e)
                            use_dropbox = False
                    if not kvs:
                        kvs = await Actor.open_key_value_store()
                    kvs_id = getattr(kvs, 'id', None) or getattr(kvs, '_id', '')
                    hosted = 0
                    for n in shots:
                        p = Path(n.notice_screenshot_path)
                        if not p.exists():
                            continue
                        url = ""
                        if use_dropbox and dbx is not None:
                            try:
                                link = upload_and_share(p, f"/FTM Auction Notices/{p.name}", dbx=dbx)
                                if link:
                                    url = direct_url(link)
                            except Exception as e:
                                Actor.log.warning("Dropbox upload failed for %s: %s", p.name, e)
                        if not url:  # KVS fallback (ephemeral ~7d)
                            with open(p, "rb") as f:
                                await kvs.set_value(p.name, f.read(), content_type="image/png")
                            if kvs_id:
                                url = f"https://api.apify.com/v2/key-value-stores/{kvs_id}/records/{p.name}"
                        if url:
                            n.notice_screenshot_url = url
                            hosted += 1
                    if dbx is not None:
                        try:
                            dbx.close()
                        except Exception:
                            pass
                    Actor.log.info("Hosted %d notice screenshots (%s)", hosted,
                                   "Dropbox" if use_dropbox else "KVS")
            except Exception as e:
                Actor.log.warning("Notice screenshot hosting failed: %s, continuing", e)

            # ── Re-write output.csv with screenshot URLs ───────────────
            # write_csv ran BEFORE hosting, so the first output.csv lacked
            # notice_screenshot_url. Re-write it now (the column is in SIFT_COLUMNS)
            # so the permanent Dropbox URL flows: output.csv -> consolidate -> master
            # -> filter -> upload -> reisift Notice Screenshot field + Notes.
            try:
                if any(getattr(n, "notice_screenshot_url", "") for n in notices):
                    csv_path = write_csv(notices)
                    if not kvs:
                        kvs = await Actor.open_key_value_store()
                    with open(csv_path, "rb") as f:
                        await kvs.set_value("output.csv", f.read(), content_type="text/csv")
                    Actor.log.info("Re-wrote output.csv with notice_screenshot_url populated")
            except Exception as e:
                Actor.log.warning("output.csv re-write failed: %s, continuing", e)

            # ── DataSift CSVs → KVS (manual upload) ─────────────────
            # Generate DataSift-formatted CSVs and save to Apify KVS
            # for manual download + upload to DataSift (more reliable than
            # automated Playwright upload in headless cloud containers).
            datasift_csv_urls = []
            try:
                from datasift_formatter import write_datasift_split_csvs

                csv_infos = write_datasift_split_csvs(notices, source_label=mode)
                kvs = await Actor.open_key_value_store()
                for info in csv_infos:
                    key = f"datasift_{info['label'].lower().replace(' ', '_')}.csv"
                    with open(info["path"], "rb") as f:
                        await kvs.set_value(key, f.read(), content_type="text/csv")
                    # Build public download URL
                    kvs_id = getattr(kvs, 'id', None) or getattr(kvs, '_id', '')
                    url = f"https://api.apify.com/v2/key-value-stores/{kvs_id}/records/{key}"
                    datasift_csv_urls.append({"label": info["label"], "url": url, "records": info.get("count", "?")})
                    Actor.log.info("DataSift CSV (%s) saved to KVS: %s", info["label"], key)
            except Exception as e:
                Actor.log.error("DataSift CSV generation failed: %s", e)

            # ── Slack Notification ────────────────────────────────────
            elapsed_min = (_time() - pipeline_start) / 60

            # Compute estimated run cost
            cost_breakdown = {}
            # 2Captcha: $0.003 per solve, ~1 solve per notice scraped
            captcha_count = total  # each notice detail page requires a CAPTCHA
            cost_breakdown["2Captcha"] = round(captcha_count * 0.003, 2)
            # Anthropic Haiku: ~$0.001 per record (LLM parsing + obituary search)
            if config.ANTHROPIC_API_KEY:
                cost_breakdown["Anthropic (Haiku)"] = round(total * 0.001, 3)
            # Tracerfy: actual cost from batch stats
            if tracerfy_stats and tracerfy_stats.get("cost", 0) > 0:
                cost_breakdown["Tracerfy"] = round(tracerfy_stats["cost"], 2)
            # Smarty: free tier 250/month, $0.01 after
            smarty_count = sum(1 for n in notices if n.dpv_match_code)
            if smarty_count > 0:
                cost_breakdown["Smarty"] = round(max(0, smarty_count - 250) * 0.01, 2) if smarty_count > 250 else 0.0
            # Zillow (OpenWeb Ninja): free tier 100/month, $0.01 after
            zillow_count = sum(1 for n in notices if n.estimated_value)
            if zillow_count > 0:
                cost_breakdown["Zillow"] = round(max(0, zillow_count - 100) * 0.01, 2) if zillow_count > 100 else 0.0
            # Remove zero-cost entries for cleaner display
            cost_breakdown = {k: v for k, v in cost_breakdown.items() if v > 0}

            if do_notify_slack and config.SLACK_WEBHOOK_URL:
                try:
                    from slack_notifier import (
                        send_slack_notification, send_record_package, _send_webhook,
                    )

                    # Send standard run summary with cost breakdown
                    send_slack_notification(
                        notices,
                        elapsed_min=elapsed_min,
                        cost_breakdown=cost_breakdown,
                    )

                    # Send the per-record Sift upload package: details + inline
                    # notice screenshots (hosted to KVS above), chunked into batches.
                    send_record_package(notices)

                    # Send DataSift CSV download links as a follow-up message
                    if datasift_csv_urls:
                        csv_lines = [
                            "*DataSift CSVs ready for manual upload:*",
                        ]
                        for csv_info in datasift_csv_urls:
                            csv_lines.append(f"  <{csv_info['url']}|{csv_info['label']}> ({csv_info['records']} records)")
                        csv_lines.append("_Upload at app.reisift.io → Upload File → Add Data_")
                        _send_webhook("\n".join(csv_lines))

                    # Send PDF download links
                    if pdf_urls:
                        pdf_lines = [
                            f"*Deep Prospecting PDFs ({len(pdf_urls)} records):*",
                        ]
                        for pdf_info in pdf_urls:
                            pdf_lines.append(f"  <{pdf_info['url']}|{pdf_info['address']}>")
                        pdf_lines.append("_Attach to DataSift record → Notes or Files_")
                        _send_webhook("\n".join(pdf_lines))

                    Actor.log.info("Slack notification sent")
                except Exception as e:
                    Actor.log.warning("Slack notification failed: %s", e)

            # ── Save last_run_date + seen_notice_ids to Apify KVS for next run ─────
            await kvs.set_value("last_run_date", run_today)
            await kvs.set_value("seen_notice_ids", seen_ids)
            Actor.log.info(
                "Saved last_run_date + %d seen_notice_ids to KVS for next daily run",
                len(seen_ids),
            )

            Actor.log.info("Done — %d notices exported (%.1f min)", total, elapsed_min)

        except Exception as e:
            Actor.log.error("Pipeline failed: %s", e, exc_info=True)
            try:
                from slack_notifier import notify_error
                notify_error("Apify Actor Pipeline", e, context=f"mode={mode}")
            except Exception:
                pass
            await Actor.fail(status_message=f"Pipeline error: {e}")


# ── CLI mode ──────────────────────────────────────────────────────────


def setup_logging(verbose: bool = False) -> None:
    """Configure logging to both console and date-stamped log file."""
    level = logging.DEBUG if verbose else logging.INFO
    timestamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    log_file = LOG_DIR / f"scrape_{timestamp}.log"

    # Force UTF-8 on console output to avoid cp1252 encoding errors on Windows
    console = logging.StreamHandler(
        open(sys.stdout.fileno(), mode="w", encoding="utf-8", closefd=False)
    )
    handlers: list[logging.Handler] = [
        console,
        logging.FileHandler(log_file, encoding="utf-8"),
    ]

    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=handlers,
    )
    logging.info("Logging to %s", log_file)


def _upload_notices_to_datasift(notices: list, args, source_label: str = "") -> dict | None:
    """Format notices as DataSift-ready CSV(s) and upload, if --upload-datasift set.

    Shared by every ingestion path (scrape, PDF import, photo import,
    dropbox watch, csv-import, obituary pre-probate) so no scraper we build
    can silently skip DataSift's Notes/Tags/Call Prep formatting the way
    pdf-import and photo-import previously did.

    Args:
        notices: Enriched NoticeData records to upload.
        args: Parsed CLI args.
        source_label: Scraper/source name (e.g. "acclaim", "oscn",
            "preprobate_obituary", "pdf_import") embedded in the generated
            filenames so every DataSift-ready CSV is traceable to its source.

    Returns the upload result dict, or None if --upload-datasift wasn't set.
    """
    if not getattr(args, "upload_datasift", False):
        return None

    from datasift_formatter import write_datasift_split_csvs

    csv_infos = write_datasift_split_csvs(notices, source_label=source_label)
    for info in csv_infos:
        logging.info("DataSift CSV (%s): %s", info["label"], info["path"])

    if getattr(args, "csv_only", False):
        logging.info(
            "--csv-only set — DataSift CSV(s) generated, skipping automated "
            "Playwright upload. Upload manually."
        )
        return {"success": None, "message": "CSV generated; automated upload skipped (--csv-only)"}

    from datasift_uploader import upload_datasift_split, upload_to_datasift

    do_enrich = not getattr(args, "no_enrich", False)
    do_skip_trace = not getattr(args, "no_skip_trace", False)
    update_list = getattr(args, "datasift_update_list", None)
    ds_mode = "update" if update_list else "add"

    if len(csv_infos) > 1:
        upload_result = asyncio.run(
            upload_datasift_split(csv_infos, enrich=do_enrich, skip_trace=do_skip_trace)
        )
    else:
        upload_result = asyncio.run(
            upload_to_datasift(
                csv_infos[0]["path"],
                enrich=do_enrich,
                skip_trace=do_skip_trace,
                mode=ds_mode,
                list_name=update_list,
            )
        )

    if upload_result.get("success"):
        logging.info("DataSift upload: %s", upload_result.get("message", "OK"))
        if upload_result.get("enrich_result"):
            logging.info("  Enrich: %s", upload_result["enrich_result"].get("message", ""))
        if upload_result.get("skip_trace_result"):
            logging.info("  Skip trace: %s", upload_result["skip_trace_result"].get("message", ""))
    else:
        logging.error("DataSift upload failed: %s", upload_result.get("message"))

    return upload_result


def _run_pdf_import(args) -> None:
    """Run the PDF import pipeline: OCR → parse → enrich → CSV."""
    from pdf_importer import process_pdf
    from enrichment_pipeline import PipelineOptions, run_enrichment_pipeline

    # Validate required args
    if not args.pdf_path:
        logging.error("--pdf-path is required for pdf-import mode")
        sys.exit(1)
    if not args.pdf_county:
        logging.error("--pdf-county is required for pdf-import mode")
        sys.exit(1)

    pdf_path = Path(args.pdf_path)
    if not pdf_path.exists():
        logging.error("PDF file not found: %s", pdf_path)
        sys.exit(1)

    county = args.pdf_county.strip().title()  # "knox" → "Knox"

    api_key = config.ANTHROPIC_API_KEY or None

    # OCR + parse
    notices = process_pdf(
        pdf_path=pdf_path,
        county=county,
        api_key=api_key,
        date_added=args.pdf_date,
        regex_only=args.regex_only,
    )

    if not notices:
        logging.warning("No records extracted from PDF")
        sys.exit(0)

    # Run unified enrichment pipeline
    opts = PipelineOptions(
        skip_parcel_lookup=args.skip_tax,
        skip_smarty=args.skip_smarty,
        skip_zillow=args.skip_zillow,
        skip_tax=args.skip_tax,
        skip_geocode=getattr(args, "skip_geocode", False),
        skip_obituary=args.skip_obituary,
        skip_ancestry=getattr(args, "skip_ancestry", False),
        skip_entity_research=not getattr(args, "research_entities", False),
        skip_vacant_filter=getattr(args, "include_vacant", False),
        skip_commercial_filter=getattr(args, "include_commercial", False),
        skip_entity_filter=getattr(args, "include_entities", False),
        skip_heir_verification=args.skip_heir_verification,
        max_heir_depth=args.max_heir_depth,
        skip_dm_address=args.skip_dm_address,
        tracerfy_tier1=getattr(args, "tracerfy_tier1", False),
        deep_heirs=getattr(args, "deep_heirs", False),
        source_label=f"PDF import ({pdf_path.name})",
    )
    notices = run_enrichment_pipeline(notices, opts)

    if not notices:
        logging.warning("No records remaining after pipeline")
        return

    # Write output
    timestamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    filename = f"{county.lower()}_tax_sale_{timestamp}.csv"
    path = write_csv(notices, filename=filename)
    logging.info("Output: %s", path)

    _upload_notices_to_datasift(notices, args, source_label=f"pdf_import_{county.lower()}")
    logging.info("Done — %d records exported", len(notices))


def _run_photo_import(args) -> None:
    """Run the photo import pipeline: preprocess → OCR → parse → enrich → CSV."""
    from photo_importer import process_photos
    from enrichment_pipeline import PipelineOptions, run_enrichment_pipeline

    # Validate required args
    if not args.folder:
        logging.error("--folder is required for photo-import mode")
        sys.exit(1)
    if not args.photo_county:
        logging.error("--photo-county is required for photo-import mode")
        sys.exit(1)
    if not args.photo_type:
        logging.error("--photo-type is required for photo-import mode")
        sys.exit(1)

    folder = Path(args.folder)
    if not folder.exists() or not folder.is_dir():
        logging.error("Folder not found: %s", folder)
        sys.exit(1)

    county = args.photo_county.strip().title()

    notice_type = args.photo_type.strip().lower()
    api_key = config.ANTHROPIC_API_KEY or None

    # OCR + parse
    notices = process_photos(
        folder=folder,
        county=county,
        notice_type=notice_type,
        date_added=args.photo_date,
        api_key=api_key,
        correct_perspective=not getattr(args, "no_perspective_correct", False),
    )

    if not notices:
        logging.warning("No records extracted from photos")
        sys.exit(0)

    # Run unified enrichment pipeline
    # Skip vacant land filter for notice types without property addresses
    # (probate from court terminals never has property address — would filter everything)
    no_address_types = {"probate", "divorce"}
    opts = PipelineOptions(
        skip_vacant_filter=getattr(args, "include_vacant", False) or notice_type in no_address_types,
        skip_commercial_filter=getattr(args, "include_commercial", False),
        skip_entity_filter=getattr(args, "include_entities", False),
        skip_parcel_lookup=args.skip_tax,
        skip_smarty=args.skip_smarty,
        skip_zillow=args.skip_zillow,
        skip_tax=args.skip_tax,
        skip_geocode=getattr(args, "skip_geocode", False),
        skip_obituary=args.skip_obituary,
        skip_ancestry=getattr(args, "skip_ancestry", False),
        skip_entity_research=not getattr(args, "research_entities", False),
        skip_heir_verification=args.skip_heir_verification,
        max_heir_depth=args.max_heir_depth,
        skip_dm_address=args.skip_dm_address,
        tracerfy_tier1=getattr(args, "tracerfy_tier1", False),
        deep_heirs=getattr(args, "deep_heirs", False),
        source_label=f"Photo import ({folder.name})",
    )
    notices = run_enrichment_pipeline(notices, opts)

    if not notices:
        logging.warning("No records remaining after pipeline")
        return

    # Write output
    timestamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    filename = f"{county.lower()}_{notice_type}_{timestamp}.csv"
    path = write_csv(notices, filename=filename)
    logging.info("Output: %s", path)

    _upload_notices_to_datasift(notices, args, source_label=f"photo_{notice_type}")
    logging.info("Done — %d records exported", len(notices))


def _run_csv_import(args) -> None:
    """Run the CSV re-import pipeline: read CSV → enrich → write new CSV.

    Supports multiple CSV paths (comma-separated) for merging datasets.
    Supports --upload-datasift to format and upload to DataSift after enrichment.
    """
    from data_formatter import read_csv
    from enrichment_pipeline import (
        PipelineOptions,
        detect_existing_enrichment,
        run_enrichment_pipeline,
    )

    # Validate required args
    if not args.csv_path:
        logging.error("--csv-path is required for csv-import mode")
        sys.exit(1)

    # Support multiple CSV paths (comma-separated)
    csv_paths = [Path(p.strip()) for p in args.csv_path.split(",")]
    for cp in csv_paths:
        if not cp.exists():
            logging.error("CSV file not found: %s", cp)
            sys.exit(1)

    county = None
    if args.csv_county:
        county = args.csv_county.strip().title()

    # Read all CSVs → NoticeData, merge
    all_notices = []
    for cp in csv_paths:
        batch = read_csv(cp)
        logging.info("Loaded %d records from %s", len(batch), cp.name)
        all_notices.extend(batch)

    if not all_notices:
        logging.warning("No records found in CSV(s)")
        sys.exit(0)

    # Deduplicate by source_url (notice ID) — keeps most recent
    seen_urls = {}
    for n in all_notices:
        url = getattr(n, "source_url", "") or ""
        if url and url in seen_urls:
            # Keep the one with more enrichment data
            existing = seen_urls[url]
            if (getattr(n, "estimated_value", "") or "") and not (getattr(existing, "estimated_value", "") or ""):
                seen_urls[url] = n
        elif url:
            seen_urls[url] = n
        else:
            # No source_url — keep all (dedup by address later)
            seen_urls[id(n)] = n
    notices = list(seen_urls.values())
    if len(notices) < len(all_notices):
        logging.info("Deduped %d → %d records (by source_url)", len(all_notices), len(notices))

    # Override county if provided (for CSVs without county column)
    if county:
        for n in notices:
            if not n.county.strip():
                n.county = county

    logging.info("Total: %d records from %d CSV(s)", len(notices), len(csv_paths))

    # Build pipeline options
    primary_name = csv_paths[0].name
    opts = PipelineOptions(
        skip_filter_sold=False,
        skip_vacant_filter=getattr(args, "include_vacant", False),
        skip_commercial_filter=getattr(args, "include_commercial", False),
        skip_entity_filter=getattr(args, "include_entities", False),
        skip_smarty=args.skip_smarty,
        skip_zillow=args.skip_zillow,
        skip_tax=args.skip_tax,
        skip_geocode=getattr(args, "skip_geocode", False),
        skip_obituary=args.skip_obituary,
        skip_ancestry=getattr(args, "skip_ancestry", False),
        skip_entity_research=not getattr(args, "research_entities", False),
        skip_heir_verification=args.skip_heir_verification,
        max_heir_depth=args.max_heir_depth,
        skip_dm_address=args.skip_dm_address,
        tracerfy_tier1=getattr(args, "tracerfy_tier1", False),
        deep_heirs=getattr(args, "deep_heirs", False),
        source_label=f"CSV import ({primary_name})",
    )
    detect_existing_enrichment(notices, opts)
    notices = run_enrichment_pipeline(notices, opts)

    if not notices:
        logging.warning("No records remaining after pipeline")
        return

    # Tracerfy batch skip trace (Trestle scoring deferred to phone-validate
    # post-DataSift step — see feedback-pipeline-order in memory)
    if not getattr(args, "skip_tracerfy", False) and config.TRACERFY_API_KEY:
        from tracerfy_skip_tracer import batch_skip_trace
        tracerfy_stats = batch_skip_trace(notices)
        if tracerfy_stats.get("credits_exhausted"):
            logging.error(
                "TRACERFY OUT OF CREDITS -- skip trace disabled. "
                "Add credits at https://tracerfy.com/billing"
            )
        logging.info(
            "Tracerfy: %d/%d matched, %d phones, %d emails, $%.2f",
            tracerfy_stats.get("matched", 0), tracerfy_stats.get("submitted", 0),
            tracerfy_stats.get("phones_found", 0), tracerfy_stats.get("emails_found", 0),
            tracerfy_stats.get("cost", 0.0),
        )

    # Write output
    timestamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    filename = f"{csv_paths[0].stem}_reimport_{timestamp}.csv"
    path = write_csv(notices, filename=filename)
    logging.info("Output: %s", path)

    # Derive a clean source label from the input filename for the DataSift
    # CSV name, e.g. "acclaim_consolidated_2026-07-09" -> "acclaim_consolidated"
    import re as _re_label
    csv_label = _re_label.sub(r"_\d{4}-\d{2}-\d{2}(_\d{6})?$", "", csv_paths[0].stem)
    csv_label = _re_label.sub(r"_(FINAL|reimport)$", "", csv_label, flags=_re_label.IGNORECASE)

    _upload_notices_to_datasift(notices, args, source_label=csv_label)
    logging.info("Done — %d records exported", len(notices))


def _run_phone_validate(args) -> None:
    """Run phone validation via Trestle API with DataSift export/upload."""
    import json as _json

    csv_path = getattr(args, "csv_path", None)
    list_name = getattr(args, "list_name", None)
    preset_folder = getattr(args, "preset_folder", None)
    all_records = getattr(args, "all_records", False)

    # Must specify at least one targeting mode
    if not csv_path and not list_name and not preset_folder and not all_records:
        logging.error(
            "phone-validate requires one of: --csv-path, --list-name, --preset-folder, or --all-records"
        )
        sys.exit(1)

    # Parse custom tiers if provided
    tiers = None
    custom_tiers_str = getattr(args, "custom_tiers", None)
    if custom_tiers_str:
        try:
            raw = _json.loads(custom_tiers_str)
            tiers = {k: tuple(v) for k, v in raw.items()}
            logging.info("Using custom tiers: %s", tiers)
        except (_json.JSONDecodeError, ValueError) as e:
            logging.error("Invalid --custom-tiers JSON: %s", e)
            sys.exit(1)

    # Estimate-only mode
    if getattr(args, "estimate", False):
        from phone_validator import estimate_cost, print_estimate

        if csv_path:
            est = estimate_cost(csv_path)
            print_estimate(est)
        else:
            logging.error("--estimate requires --csv-path (export from DataSift first, then estimate)")
            sys.exit(1)
        return

    # Full validation workflow
    from datasift_uploader import run_phone_validation_workflow

    run_csv = getattr(args, "run_csv", None)

    result = asyncio.run(run_phone_validation_workflow(
        list_name=list_name,
        preset_folder=preset_folder,
        all_records=all_records,
        csv_path=csv_path,
        upload_tags=not getattr(args, "no_upload", False),
        api_key=config.TRESTLE_API_KEY or None,
        tiers=tiers,
        add_litigator=getattr(args, "add_litigator", True),
        batch_size=getattr(args, "batch_size", 10),
        run_csv=run_csv,
    ))

    if result.get("success"):
        logging.info("Phone validation: %s", result.get("message", "OK"))
        if result.get("validation_result"):
            vr = result["validation_result"]
            logging.info("  Results: %d scored, %d errors", vr.get("results_count", 0), vr.get("errors_count", 0))
            for tag, count in vr.get("tier_counts", {}).items():
                logging.info("    %s: %d", tag, count)
        if result.get("run_tag_csv"):
            logging.info("  Run-specific tags: %s", result["run_tag_csv"])
        if result.get("upload_result"):
            logging.info("  Tag upload: %s", result["upload_result"].get("message", ""))
    else:
        logging.error("Phone validation failed: %s", result.get("message"))
        sys.exit(1)


def _read_property_template(path: Path) -> list[dict]:
    """Read a raw property-upload-template file (.xlsx or .csv) with columns
    Property Street, Property City, Property State, Property Zip, First
    Name, Last Name[, Record Link]. Skips blank template rows (these
    templates are typically shipped as a fixed-size sheet with only the
    first few rows actually filled in)."""
    rows: list[dict] = []
    dropped: list[dict] = []

    def _keep(row_dict: dict) -> None:
        """Keep a row, or record WHY it was dropped. Never drop silently — a
        probate parcel often has a legal description and no street address, and
        losing it without a log line is how three real parcels disappeared from
        the 2026-09-02 batch preview."""
        if row_dict.get("Property Street") and row_dict.get("Last Name"):
            rows.append(row_dict)
            return
        # A wholly empty row is expected padding — these templates ship as
        # fixed-size sheets (300+ rows, a couple filled in). Warning on those
        # would bury the real losses under hundreds of lines.
        if not any(str(v or "").strip() for v in row_dict.values()):
            return
        dropped.append({
            "reason": "no Property Street" if not row_dict.get("Property Street")
                      else "no Last Name",
            "case": str(row_dict.get("Case Number") or "").strip(),
            "parcel": str(row_dict.get("Parcel ID") or "").strip(),
            "owner": f"{row_dict.get('First Name', '')} "
                     f"{row_dict.get('Last Name', '')}".strip(),
        })

    if path.suffix.lower() in (".xlsx", ".xls"):
        import openpyxl
        wb = openpyxl.load_workbook(path, data_only=True)
        ws = wb.active
        headers = None
        for row in ws.iter_rows(values_only=True):
            if headers is None:
                headers = [str(h).strip() if h else "" for h in row]
                continue
            if not any(row):
                continue
            _keep({k: ("" if v is None else v) for k, v in zip(headers, row)})
    else:
        import csv as _csv
        with open(path, newline="", encoding="utf-8") as f:
            for row_dict in _csv.DictReader(f):
                _keep(row_dict)

    if dropped:
        logger.warning("%s: SKIPPED %d row(s) that cannot become a record:",
                       path.name, len(dropped))
        for d in dropped:
            detail = " ".join(f"{k}={v}" for k, v in
                              (("case", d["case"]), ("parcel", d["parcel"]),
                               ("owner", d["owner"])) if v)
            logger.warning("  - %s (%s)", d["reason"], detail or "blank row")
    return rows


def _filter_csv_by_owners(csv_path: Path, owner_last_names: set[str], output_path: Path) -> Path:
    """Write a copy of a DataSift-ready CSV containing only rows whose 'Owner
    Last Name' matches one of owner_last_names (case-insensitive). Scopes a
    single automatic retry pass to just the records that fell through a
    per-record verified-selection step on the first pass. Plain utf-8, no
    BOM — a BOM here silently breaks _read_csv_target_records's column
    lookup (confirmed live 2026-08-17)."""
    import csv as _csv
    wanted = {name.strip().lower() for name in owner_last_names}
    with open(csv_path, newline="", encoding="utf-8") as f:
        reader = _csv.DictReader(f)
        fieldnames = reader.fieldnames
        rows = [r for r in reader if (r.get("Owner Last Name") or "").strip().lower() in wanted]
    with open(output_path, "w", newline="", encoding="utf-8") as f:
        writer = _csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)
    return output_path


async def _retry_skipped_step(page, step_fn, csv_path: Path, skipped: list[dict],
                               retry_csv_path: Path, step_name: str) -> dict:
    """One automatic retry pass for a per-record DataSift step (enrich or
    skip trace) against whatever fell through the first pass — same
    per-record verified-selection safety as the first pass, just re-run once
    on the narrower subset. Never loops: a record still unresolved after
    this single retry is left in the returned 'skipped' list for the final
    run summary rather than retried again."""
    if not skipped:
        return {"skipped": []}
    owner_lasts = {s["owner"] for s in skipped if s.get("owner")}
    if not owner_lasts:
        return {"skipped": skipped}
    _filter_csv_by_owners(csv_path, owner_lasts, retry_csv_path)
    logging.info("%s: retrying %d record(s) skipped on the first pass", step_name, len(owner_lasts))
    retry_result = await step_fn(page, retry_csv_path)
    still_skipped = retry_result.get("skipped", [])
    if still_skipped:
        logging.warning("%s: %d record(s) still unresolved after retry: %s",
                         step_name, len(still_skipped), still_skipped)
    else:
        logging.info("%s: all previously-skipped record(s) resolved on retry", step_name)
    return retry_result


def _is_assessor_account(acct: str) -> bool:
    """Is this string shaped like an Assessor account number ("R12145940944450"),
    not an OCR'd tax-roll parcel ("12145-94-09-44450") or anything else that
    would 404 the Info page?"""
    acct = (acct or "").strip().upper()
    return len(acct) >= 10 and acct[:1].isalpha() and acct[1:].isdigit()


def _living_spouse_address(row: dict) -> str:
    """The living spouse-heir's own street address, when the filing clearly
    names one - regardless of what "Real Property Stated" says.

    User, 2026-09-14 (video walkthrough): "whenever a decedent leaves behind
    a living spouse... we always always always check the mailing address of
    that living spouse" at the Assessor. Bitson's probate stated PERSONAL
    property only; checking the spouse's address anyway is what surfaced the
    house. Only fires on an EXPLICIT living-spouse signal - a bare "married"
    statement does not confirm the spouse outlived the decedent.
    """
    pr_rel = str(row.get("PR Relationship") or "").lower()
    marital = str(row.get("Marital Status") or "").lower()
    spouse_words = ("spouse", "wife", "husband", "widow")
    if not (any(w in pr_rel for w in spouse_words)
            or any(w in marital for w in spouse_words)):
        return ""
    return str(row.get("PR Address") or row.get("Mailing Street") or "").strip()


def _trust_name_search_terms(trust_name: str) -> list[str]:
    """A few natural variants to try for a stated trust name - deed records
    phrase this inconsistently (REV LIVING TRUST vs REVOCABLE TRUST vs a
    bare TRUST), and a DTD/DATED suffix often is not repeated verbatim on
    every recorded document."""
    import re
    name = trust_name.strip()
    if not name:
        return []
    variants = [name]
    stripped = re.split(r"\bDTD\b|\bDATED\b", name, flags=re.I)[0].strip().rstrip(",")
    if stripped and stripped not in variants:
        variants.append(stripped)
    return variants


def _trust_name_search(row: dict, search_assessor, get_parcel_situs,
                       get_parcel_improvements, get_parcel_sales_history) -> bool:
    """If the filing names a trust everything is held in, search for it
    FIRST - a will stating "everything I own is in the X Revocable Trust" is
    a stronger signal than searching the decedent's own name, which a
    trust-titled parcel will not match at all.

    User, 2026-09-15 (video walkthrough, Scott/Coleman cases): both named
    their trust explicitly, and the Assessor's owner-name search for the
    trust name (tried FIRST, before the decedent's own name) is the correct
    starting point. When the Assessor search misses, `tulsa_loccat`'s
    document search by GRANTEE is a genuinely different index that can still
    find a parcel the trust holds. Its matching is LOOSE (verified live: a
    short trust/company name can return 1,000+ raw hits on common filler
    words like "GROUP"/"LLC"), so only `verified_hits()` results are ever
    used - see that module's docstring for the "L & S GROUP LLC" case this
    was built and tested against.

    Returns True if a property was resolved (row mutated in place).
    """
    import time
    trust_name = str(row.get("Trust Name") or "").strip()
    variants = _trust_name_search_terms(trust_name)
    if not variants:
        return False

    for variant in variants:
        hits = search_assessor(variant)
        time.sleep(2)
        if not hits:
            continue
        addressed = [h for h in hits if (h.get("FullPropertyStreet") or "").strip()]
        if len(hits) > 1 and not addressed:
            logging.warning("  assessor: %d hit(s) for trust %r, none addressed - "
                            "skipping rather than guessing", len(hits), variant)
            continue
        primary = addressed[0] if addressed else hits[0]
        acct = _apply_primary_hit(row, primary, f"trust name: {variant!r} (assessor)")
        _finish_parcel_lookup(row, acct, get_parcel_improvements, get_parcel_sales_history)
        extras = [h for h in hits if h.get("AccountNo") != acct]
        if extras and not row.get("Additional Parcels"):
            row["Additional Parcels"] = "; ".join(
                f"{h.get('AccountNo')} ({(h.get('FullPropertyStreet') or 'no street address').strip()})"
                for h in extras)
        return True

    # The Assessor's owner-name search missed every variant - try LOCCAT's
    # document search, a genuinely different index (see tulsa_loccat's
    # module docstring for why this can succeed where the Assessor misses).
    import tulsa_loccat
    for variant in variants:
        raw = tulsa_loccat.search_advanced(doc_grantor_grantee=variant)
        verified = tulsa_loccat.verified_hits(raw)
        if not verified:
            continue
        parcels = sorted({v["properties"].get("PARCELNB") for v in verified
                          if v["properties"].get("PARCELNB")})
        if not parcels:
            continue
        primary_acct = f"R{parcels[0]}"
        situs = get_parcel_situs(primary_acct) or {}
        time.sleep(2)
        if not situs.get("street"):
            logging.warning("  loccat: trust %r verified on document search but parcel "
                            "%s has no situs address - skipping", variant, primary_acct)
            continue
        if not str(row.get("Property Street") or "").strip():
            row["Property Street"] = situs["street"]
            row["Property City"] = (situs.get("city") or "").title()
            row["Property State"] = "OK"
            row["Property Zip"] = situs.get("zip") or ""
        row.setdefault("Parcel ID", primary_acct)
        row["Title Holder of Record"] = (row.get("Title Holder of Record")
                                         or situs.get("owner") or "")
        row["Assessor Matched On"] = f"trust name: {variant!r} (LOCCAT document search)"
        if len(parcels) > 1 and not row.get("Additional Parcels"):
            row["Additional Parcels"] = "; ".join(f"R{p}" for p in parcels[1:])
        _finish_parcel_lookup(row, primary_acct, get_parcel_improvements, get_parcel_sales_history)
        return True
    return False


def _apply_primary_hit(row: dict, primary: dict, matched_on: str) -> str:
    """Write property/title fields from a resolved assessor hit onto `row`;
    returns the account number so callers can chain into improvements/sales
    lookups. Shared by the name-search and living-spouse-address paths."""
    acct = primary.get("AccountNo") or ""
    if not str(row.get("Property Street") or "").strip():
        row["Property Street"] = (primary.get("FullPropertyStreet") or "").strip()
        row["Property City"] = (primary.get("PropertyCity") or "").strip().title()
        row["Property State"] = "OK"
        row["Property Zip"] = (primary.get("PropertyZipCode") or "").strip()[:5]
    row.setdefault("Parcel ID", acct)
    row["AcctType"] = primary.get("AcctType") or ""
    # Who holds title: the county's owner of record for the matched parcel.
    # Often NOT the decedent - a lease-to-own seller, a root owner on a
    # chain-of-deaths estate, a trust - which is why the board shows it.
    row["Title Holder of Record"] = (row.get("Title Holder of Record")
                                     or primary.get("FullPrimaryOwnerName") or "")
    row["Assessor Matched On"] = matched_on
    return acct


def _finish_parcel_lookup(row: dict, acct: str, get_parcel_improvements,
                          get_parcel_sales_history) -> None:
    """Improvements (vacant lot / land value) and insider-transfer check for a
    freshly-resolved parcel. Shared tail of the name-search and
    living-spouse-address paths."""
    import time
    if not acct:
        return
    impr = get_parcel_improvements(acct)
    time.sleep(2)
    if impr:
        row["Vacant Lot"] = "Yes" if impr["is_vacant_lot"] else "No"
        if impr.get("land_value") is not None:
            row["Land Value"] = impr["land_value"]
    if _is_assessor_account(acct):
        _check_insider_transfer(row, acct, get_parcel_sales_history)


def _fill_title_holder(row: dict, get_parcel_situs) -> None:
    """Set row["Title Holder of Record"] from the county assessor, by parcel.

    Only when it is missing and the Parcel ID is an assessor account number
    ("R12145940944450"). Leaves it blank when it cannot be found - a blank is
    honest; a guessed title holder is not.
    """
    if str(row.get("Title Holder of Record") or "").strip():
        return
    acct = str(row.get("Parcel ID") or "").strip().upper()
    if not _is_assessor_account(acct):
        return
    import time
    try:
        situs = get_parcel_situs(acct) or {}
    except Exception as e:                      # noqa: BLE001 - free lookup; never lose the row
        logging.warning("  assessor: title-holder lookup failed for %s: %s", acct, e)
        return
    finally:
        time.sleep(2)                           # the assessor rate-limits after ~15-20 hits
    owner = (situs.get("owner") or "").strip()
    if owner:
        row["Title Holder of Record"] = owner
        logging.info("  %s: title holder of record = %s", row.get("Case Number") or acct, owner)


def _names_overlap(a: str, b: str) -> tuple[bool, bool]:
    """Token-overlap match between a sales-history Grantor string and a
    decedent/PR/heir name, without the assessor-grid-tuned scoring
    `_score_name_match` needs. Returns (matches, high_confidence).

    `matches` requires the SHORTER name's full token set to be contained in
    the longer one - not just any 2 of N tokens. The old ">= 2 shared" rule
    let a 3+-token name partially match (2 of 3 tokens) a different person
    who happened to share two of them; full containment closes that.

    `high_confidence` is False for a bare 2-token (first+last) match. Unlike
    tulsa_treasurer.address_corroborates(), there is no address on the
    Assessor's sales-history table (Grantor/Grantee/Sale Price/Deed
    Type/Doc# only) to corroborate a name hit against - so a minimal
    first+last match carries the same common-name collision risk already
    confirmed live for "Tina Johnson" (26-way tie) and "Elizabeth Coleman"
    (see [[probate-stop-and-ask-nonstraightforward]]) and is surfaced as
    POSSIBLE rather than asserted as settled fact. A 3+-token match (a
    middle name/suffix also lined up) carries more identifying detail and
    is reported as a confirmed finding, as before.
    """
    import re
    def _toks(s: str) -> set[str]:
        return {t for t in re.findall(r"[a-z]+", s.lower())
                if len(t) > 1 and t not in {"jr", "sr", "ii", "iii", "iv", "v"}}
    ta, tb = _toks(a), _toks(b)
    if not ta or not tb:
        return False, False
    shorter, longer = (ta, tb) if len(ta) <= len(tb) else (tb, ta)
    if len(shorter) < 2 or not shorter <= longer:
        return False, False
    return True, len(shorter) >= 3


def _check_insider_transfer(row: dict, acct: str, get_parcel_sales_history) -> None:
    """Flag row["Insider Transfer"] when the parcel's sales history shows the
    property passing FROM someone named in this probate (the decedent, the
    PR, or a listed heir) TO its current holder.

    This matters even when the current holder IS itself a named PR/heir -
    that alone reads as clean under the ordinary title-holder check. User,
    2026-09-14 (video walkthrough): a title holder tied to someone in the
    filing is not automatically clean if it got there through a transfer
    connected to the estate. On Johnson, Larry Kaiser (the eventual
    petitioner) and his wife quit-claimed the property to L&S Group LLC for
    $0 in 2013, years before the estate existed - that transfer is the real
    "messy" signal, independent of whether L&S is tied to anyone in the
    filing. Free, read-only; only ever sets a field, never blocks by itself -
    `batch_review.py` decides what to do with it.
    """
    if not acct:
        return
    import time
    try:
        history = get_parcel_sales_history(acct)
    except Exception as e:                        # noqa: BLE001 - free lookup; never lose the row
        logging.warning("  assessor: sales history lookup failed for %s: %s", acct, e)
        return
    finally:
        time.sleep(2)                              # the assessor rate-limits after ~15-20 hits
    if not history:
        return

    named = [row.get("Decedent Name"), row.get("Personal Representative")]
    for blob in (row.get("Heirs"), row.get("Heirs Deceased")):
        for part in str(blob or "").split(";"):
            nm = part.split("(")[0].strip()
            if nm:
                named.append(nm)
    named = [str(n).strip() for n in named if str(n or "").strip()]

    # Newest first, as the Assessor lists them - the first match is the most
    # recent transfer connected to the estate, which is the one that matters.
    for sale in history:
        grantor = sale.get("grantor") or ""
        if not grantor:
            continue
        high_conf = False
        matched = False
        for n in named:
            matched, high_conf = _names_overlap(grantor, n)
            if matched:
                break
        if not matched:
            continue
        price = sale.get("sale_price")
        label = "INSIDER TRANSFER" if high_conf else (
            "POSSIBLE insider transfer - verify (common-name match, no "
            "address on the sales-history table to corroborate it against)")
        row["Insider Transfer"] = (
            f"{label}: {sale.get('sale_date') or 'unknown date'}: {grantor} -> "
            f"{sale.get('grantee') or 'unknown'} "
            f"({sale.get('deed_type') or 'unknown deed'}"
            + (f", ${price:,}" if price else "") + ")")
        logging.warning("  assessor: %s on %s - %s", label,
                        row.get("Case Number") or acct, row["Insider Transfer"])
        return


def _treasurer_true_negative_check(row: dict, candidates: list[tuple[str, str]]) -> None:
    """Last-resort corroboration when the Assessor found nothing for anyone
    named in the filing - see tulsa_treasurer.py.

    User, 2026-09-15 (video walkthrough, "Using Tulsa County Treasurer for
    Probate Properties"): the Treasurer's owner-name index is a second,
    independent source from the Assessor and has already found real parcels
    the Assessor-only search missed (Fulton: 3 additional parcels beyond the
    2 already on record). Run it as a fallback when the Assessor path came up
    completely empty, not as a replacement.

    THE DECEDENT GOES FIRST, ALONE (user, 2026-09-15): "checking the
    treasurer for the heir/pr is less valuable than checking for the
    decedent and then exploring the history." Heir/PR names are tried only
    if the decedent search returns nothing corroborated - not searched
    alongside the decedent as equal priority. Every corroborated decedent hit
    also gets its full tax-payer history pulled as supporting evidence (not
    only as the heir-hit disambiguator below) - the "what do we find"
    instruction, not just a yes/no check.

    A hit is NEVER accepted on name alone - common-name collision is real and
    confirmed live (searching a recalled "Elizabeth Coleman" returned a real
    hit with nothing to say whether it was the same person as any given
    probate). Every hit must be corroborated against a mailing address
    already known from the filing (`address_corroborates()`). And a hit under
    an heir's/PR's own name additionally needs the decedent's name to appear
    in that parcel's own tax-payer history (`history_contains_name()`) or it
    is presumed to be the heir's own pre-existing property, not an
    inheritance - the Coleman/Lewis case from the same video.

    IMPROVEMENTS == $0 IS NOT PROOF OF A VACANT LOT (live-tested 2026-09-15
    against the KNOWN, real, structure-confirmed Fulton house - it reads $0
    there too, unlike the Assessor's own reliable vacancy statement). Never
    auto-excludes on it; flags it in Treasurer Check for a human to verify
    (Zillow/Google Maps) instead.

    Free, read-only. Always sets row["Treasurer Check"] as evidence. When a
    corroborated finding carries a street address, ALSO writes it to
    Property Street/City/Parcel ID/Title Holder of Record - the same fields
    `_apply_primary_hit()` writes for an Assessor hit - so the discovery
    flows into the ordinary buy-box + STOP-AND-ASK review instead of dying
    silently: `check_buy_box()` excludes any row with no Property Street
    before review ever sees it, so a note-only field would never surface.
    Never overrides fields the Assessor already found (row.get(...) or ...
    throughout) and never sets Vacant Lot/Land Value/Insider Transfer - those
    need an Assessor-format account number, which the Treasurer's own
    dash-formatted parcel ID deliberately is not (`_is_assessor_account()`
    rejects it on sight, same as an OCR'd tax-roll parcel).
    """
    import time
    import tulsa_treasurer as treasurer

    known_addresses = [
        str(a).strip() for a in (row.get("PR Address"), row.get("Mailing Street"))
        if str(a or "").strip()
    ]
    decedent_name = str(row.get("Decedent Name") or "").strip()
    _SUFFIXES = {"JR", "SR", "II", "III", "IV", "V", "ESQ"}
    #: (label, name, detail, history) - history is the parcel's full
    #: tax-payer timeline, pulled for every corroborated hit now, not only
    #: to disambiguate an heir's own property.
    findings: list[tuple[str, str, dict, list[dict]]] = []
    blocked = []                    # set once the site answers with its captcha

    def _search_one(label: str, name: str) -> list[tuple[str, str, dict, list[dict]]]:
        name = str(name or "").strip()
        if not name or blocked:
            return []
        parts = [p.strip(".,") for p in name.replace(",", " ").split() if p.strip(".,")]
        while len(parts) > 1 and parts[-1].upper() in _SUFFIXES:
            parts.pop()
        if not parts:
            return []
        last, first = parts[-1], (parts[0] if len(parts) > 1 else "")

        try:
            hits = treasurer.search_owner_name(last, first)
        except treasurer.TreasurerBlocked:
            blocked.append(name)
            return []
        except Exception as e:                    # noqa: BLE001 - free lookup; never lose the row
            logging.debug("  treasurer: search error for %s: %s", name, e)
            return []
        time.sleep(0.5)
        if not hits:
            return []

        # One row per PARCEL, keeping its NEWEST tax year - the site returns
        # one row per (parcel, year), oldest first. Live-tested 2026-09-15:
        # the Fulton reference parcel shows Improvements=$0 for 2019-2022 and
        # a real, nonzero figure from 2023 on. Taking the first-seen (oldest)
        # row read the stale figure and would have wrongly flagged a known
        # real house as possibly vacant - keep the newest instead.
        newest_by_parcel: dict[str, dict] = {}
        for h in hits:
            pid = h["parcel_id"]
            if pid not in newest_by_parcel or h["tax_year"] > newest_by_parcel[pid]["tax_year"]:
                newest_by_parcel[pid] = h

        results: list[tuple[str, str, dict, list[dict]]] = []
        for h in newest_by_parcel.values():
            detail = treasurer.get_parcel_detail(h["tax_data_id"])
            time.sleep(0.5)
            if not any(treasurer.address_corroborates(detail, addr) for addr in known_addresses):
                continue  # name-only hit - never trusted alone (common-name risk)

            hist = treasurer.get_owner_history(h["tax_data_id"])
            time.sleep(0.5)
            if label != "decedent" and decedent_name:
                if not treasurer.history_contains_name(hist, decedent_name):
                    logging.info(
                        "  treasurer: %s (%s) owns %s but the decedent never appears "
                        "in its tax-payer history - looks like their own pre-existing "
                        "property, not an inheritance", name, label,
                        detail.get("property_street") or detail.get("parcel_id"))
                    continue

            results.append((label, name, detail, hist))
        return results

    decedent_candidates = [(label, name) for label, name in candidates if label == "decedent"]
    other_candidates = [(label, name) for label, name in candidates if label != "decedent"]

    for label, name in decedent_candidates:
        findings.extend(_search_one(label, name))

    if not findings:                # heir/PR search only when decedent search was dry
        for label, name in other_candidates:
            findings.extend(_search_one(label, name))

    if not findings:
        if blocked:
            # Say so instead of reading the refusal as "owns nothing". The
            # Assessor already found nothing, so there is likely no property;
            # this is a hand check if Jeff thinks it is worth it (2026-10-28).
            row["Treasurer Check"] = (
                "Not checked: the Treasurer site requires a captcha. The Assessor found "
                "nothing, so there is likely no property. Check by hand if worth it: "
                f"{treasurer.MANUAL_SEARCH_URL}")
            logging.warning("  treasurer: not checked for %s (captcha); Assessor found nothing, "
                            "likely no property. Hand check: %s",
                            row.get("Decedent Name") or blocked[0], treasurer.MANUAL_SEARCH_URL)
        return

    row["Treasurer Check"] = "; ".join(
        f"{label}: {name} -> "
        f"{d.get('property_street') or d.get('legal_description') or d.get('parcel_id')}"
        for label, name, d, hist in findings)

    # A decedent hit whose history shows the NEWEST payer is no longer the
    # decedent means the property has since moved - worth surfacing, not
    # silently dropped just because the parcel itself still corroborated.
    chain_notes = [
        f"{d.get('parcel_id')}: now paid by {hist[0].get('owner_name')} "
        f"as of {hist[0].get('tax_year')}, not the decedent"
        for label, name, d, hist in findings
        if label == "decedent" and hist
        and not treasurer.history_contains_name([hist[0]], decedent_name)
    ]
    if chain_notes:
        row["Treasurer Check"] += " | CHAIN: " + "; ".join(chain_notes)

    # Never auto-exclude on Improvements == $0 - see docstring. Flag only,
    # and name the SPECIFIC property - multiple findings can share the same
    # candidate label (one decedent, several parcels), so "decedent: X" alone
    # would not tell a reviewer which of several properties to double check.
    zero_impr = [d.get("property_street") or d.get("parcel_id") or "(unknown parcel)"
                for label, name, d, hist in findings if d.get("improvements_value") == 0]
    if zero_impr:
        row["Treasurer Check"] += (
            " | CHECK IMPROVEMENTS: Treasurer shows $0 improvements for "
            + "; ".join(zero_impr) + " - NOT reliable proof of a vacant lot "
            "(a known real house tested $0 too); verify via Zillow/Google "
            "Maps before assuming no structure")

    # This discovery IS the property record - write it where the rest of the
    # pipeline looks, or it never reaches review (check_buy_box excludes any
    # row with no Property Street before STOP-AND-ASK ever sees it).
    if not str(row.get("Property Street") or "").strip():
        addressed = [f for f in findings if f[2].get("property_street")]
        best_label, best_name, best_detail, best_hist = addressed[0] if addressed else findings[0]
        if best_detail.get("property_street"):
            row["Property Street"] = best_detail["property_street"]
            row["Property City"] = best_detail.get("property_city") or ""
            row["Property State"] = "OK"
            row.setdefault("Parcel ID", best_detail.get("parcel_id") or "")
            row["Title Holder of Record"] = (row.get("Title Holder of Record")
                                             or best_detail.get("owner_name") or "")
            row["Assessor Matched On"] = f"Treasurer fallback - {best_label}: {best_name}"

    logging.warning(
        "  treasurer: %d corroborated hit(s) the Assessor missed - review before "
        "concluding no real property: %s", len(findings), row["Treasurer Check"])


def _enrich_probate_rows(rows: list[dict]) -> list[dict]:
    """Fill each probate row's property facts from the county assessor.

    Probate filings name a decedent and heirs but almost never a street
    address, so this is the step that turns a court record into something the
    CRM can hold. Free, read-only, no browser.

    Fills, only where the row does not already have it:
      Property Street/City/Zip, Parcel ID, AcctType, Vacant Lot, Land Value,
      Title Holder of Record (also on rows whose address was already known)

    THE ROOT-OWNER TRAP: on a chain-of-deaths estate the decedent owns nothing
    in their own name and the assessor returns a true zero — searching Alfred
    Fulton finds nothing while his father Johnnie Sr. holds the property. So a
    miss on the decedent falls through to the PR and then the named heirs
    rather than concluding "no real property".

    ALWAYS CHECK A LIVING SPOUSE'S OWN ADDRESS FIRST (user, 2026-09-14, video
    walkthrough) — regardless of what "Real Property Stated" says. Bitson's
    probate stated personal property only; checking the spouse's own address
    anyway is what surfaced the marital home, owned by the spouse and never in
    the decedent's name at all. See `_living_spouse_address()`.

    Every resolved parcel also gets an insider-transfer check
    (`_check_insider_transfer()`): a sales-history Grantor tied to the
    decedent/PR/an heir is the real "messy" signal (Johnson: the eventual
    petitioner quit-claimed the property to the LLC years before the estate
    existed), independent of whether the current title holder is itself a
    named party.

    WHEN A TRUST IS NAMED, SEARCH IT FIRST (user, 2026-09-15, video
    walkthrough). A will stating "everything I own is in the X Revocable
    Trust" means the decedent's own name will never match a trust-titled
    parcel. See `_trust_name_search()`, which tries the Assessor first and
    falls back to `tulsa_loccat`'s document-by-grantee search (a different
    index) when the Assessor misses.

    WHEN THE ASSESSOR FINDS NOTHING FOR ANYONE NAMED, CHECK THE TREASURER
    BEFORE CALLING IT A TRUE NEGATIVE (user, 2026-09-15, second video
    walkthrough). `_treasurer_true_negative_check()` searches the Tulsa
    County Treasurer's independent owner-name index for the same candidates
    and has already found real parcels the Assessor missed on the Fulton
    reference case. Never trusts a name-only hit (common-name collision is
    real - confirmed live) - every hit must be corroborated against a known
    mailing address, and a hit under an heir's own name additionally needs
    the decedent to appear in that parcel's own tax-payer history or it is
    presumed to be the heir's own unrelated property.
    """
    import time
    from tulsa_assessor import (search_assessor, get_parcel_improvements,
                                get_parcel_situs, get_parcel_sales_history,
                                _score_name_match)

    for row in rows:
        if str(row.get("Property Street") or "").strip() and row.get("Vacant Lot"):
            # Address already known (resolved by hand, or an earlier pass) - but
            # the Message Board still needs WHO HOLDS TITLE. On 2026-09-11 the
            # Johnson house was titled to the lease-to-own seller, not the
            # decedent, and nothing on the record said so.
            _fill_title_holder(row, get_parcel_situs)
            acct = str(row.get("Parcel ID") or "").strip().upper()
            if _is_assessor_account(acct):
                _check_insider_transfer(row, acct, get_parcel_sales_history)
            continue

        if _trust_name_search(row, search_assessor, get_parcel_situs,
                              get_parcel_improvements, get_parcel_sales_history):
            logging.info("  %s -> %s [trust name]", row.get("Decedent Name"),
                         row.get("Property Street") or "(no address)")
            continue

        spouse_street = _living_spouse_address(row)
        if spouse_street:
            spouse_hits = search_assessor(spouse_street)
            time.sleep(2)
            if spouse_hits:
                primary = spouse_hits[0]
                acct = _apply_primary_hit(
                    row, primary, f"living spouse's address: {spouse_street}")
                _finish_parcel_lookup(row, acct, get_parcel_improvements,
                                     get_parcel_sales_history)
                logging.info("  %s -> %s [living spouse's address]",
                             row.get("Decedent Name"),
                             row.get("Property Street") or "(no address)")
                continue
            logging.info("  assessor: living spouse's address %r returned no "
                         "parcel - falling through to name search", spouse_street)

        # Search order: decedent, then root-owner candidates from the filing.
        candidates = [
            ("decedent", row.get("Decedent Name")),
            ("PR", row.get("Personal Representative")),
        ]
        for label, heir_blob in (("heir", row.get("Heirs")),
                                 ("deceased heir", row.get("Heirs Deceased"))):
            for part in str(heir_blob or "").split(";"):
                nm = part.split("(")[0].strip()
                if nm:
                    candidates.append((label, nm))

        hits, matched_on = [], ""
        for label, name in candidates:
            name = str(name or "").strip()
            if not name:
                continue
            # Try several name forms, widest last. "LAST, FIRST MIDDLE" gives
            # the tightest match when it hits, but a middle initial can sink it
            # outright: "Berry, Jacquilla D." returns ZERO while
            # "Berry, Jacquilla" returns three parcels. Dropping the middle is
            # not an optimisation, it is required for correctness.
            parts = [p.strip(".,") for p in name.replace(",", " ").split() if p.strip(".,")]
            # STRIP THE SUFFIX FIRST. "Johnnie Fulton, Sr." tokenizes to
            # [Johnnie, Fulton, Sr] and a naive parts[-1] makes "Sr" the
            # surname — which searched 'Sr Johnnie', returned five unrelated
            # parcels, and confidently attached the wrong house to the estate.
            # Same for "Buckley, Jr." -> 21 parcels. Caught 2026-09-04.
            _SUFFIXES = {"JR", "SR", "II", "III", "IV", "V", "ESQ"}
            while len(parts) > 1 and parts[-1].upper() in _SUFFIXES:
                parts.pop()
            forms: list[str] = []
            if len(parts) >= 2:
                last, rest = parts[-1], parts[:-1]
                forms.append(f"{last}, {' '.join(rest)}")          # LAST, FIRST MIDDLE
                if len(rest) > 1:
                    forms.append(f"{last}, {rest[0]}")             # LAST, FIRST
                forms.append(f"{last} {rest[0]}")                  # LAST FIRST
            else:
                forms.append(name)

            for query in forms:
                candidates_found = search_assessor(query)
                time.sleep(2)
                if not candidates_found:
                    continue
                # SCORE, never take the first hit. "Lovelace, Robert" returns
                # both ROBERT C (the decedent) and ROBERT L (a different man);
                # taking hits[0] attached the wrong house. _score_name_match
                # hard-gates on surname and penalises a leading first name that
                # is not in the query.
                # Score against the SUFFIX-STRIPPED "First Middle Last" form.
                # _score_name_match treats the query's LAST token as the
                # surname, so handing it "Johnnie Fulton, Sr." makes the
                # surname "Sr" and every real match scores 0.00.
                score_name = " ".join(parts)
                # Tie-break with the PR/spouse. "Lovelace, Robert" returns
                # ROBERT C (the decedent, co-owned with JULIENNE the PR) and
                # ROBERT L (an unrelated man); both score 0.67 on name alone,
                # so the deciding signal is which owner string also names the
                # person the filing says is the spouse/PR.
                pr_first = ""
                for src in (row.get("Personal Representative"), row.get("Decision Maker")):
                    tok = str(src or "").replace(",", " ").split()
                    if tok:
                        pr_first = tok[0].strip(".,")
                        break
                def _rank(h):
                    owner = h.get("FullPrimaryOwnerName") or ""
                    s = _score_name_match(score_name, owner, dm_first=pr_first.upper())
                    corroborated = bool(pr_first) and pr_first.upper() in owner.upper()
                    return (s, corroborated)
                scored = sorted(((_rank(h), h) for h in candidates_found),
                                key=lambda t: (t[0][0], t[0][1]), reverse=True)
                if len(scored) > 1 and scored[0][0][0] == scored[1][0][0]:
                    if scored[0][0][1] and not scored[1][0][1]:
                        logging.info("  assessor: tie at %.2f broken by %s appearing "
                                     "on the deed", scored[0][0][0], pr_first)
                    else:
                        logging.warning("  assessor: AMBIGUOUS - %d candidates tie at "
                                        "%.2f and nothing breaks it; verify by hand: %s",
                                        len(scored), scored[0][0][0],
                                        " | ".join((h.get("FullPrimaryOwnerName") or "")[:40]
                                                   for _, h in scored[:3]))
                scored = [(sc[0], h) for sc, h in scored]
                best_score, _ = scored[0]
                if best_score < 0.4:
                    logging.info("  assessor: %d hit(s) for %r but best name score "
                                 "%.2f < 0.40 - rejecting rather than guessing",
                                 len(candidates_found), query, best_score)
                    continue
                hits = [h for s, h in scored if s >= 0.4]
                matched_on = f"{label}: {name} (as {query!r}, score {best_score:.2f})"
                break
            if hits:
                if label != "decedent":
                    logging.info("  assessor: decedent found nothing; matched on the "
                                 "%s instead (chain-of-deaths estate)", label)
                break

        if not hits:
            logging.warning("  assessor: no parcel for %s (%s) - searched %d name(s). "
                            "This is NOT proof of no real property; check the filing.",
                            row.get("Decedent Name"), row.get("Case Number"),
                            len([c for _, c in candidates if c]))
            _treasurer_true_negative_check(row, candidates)
            continue

        addressed = [h for h in hits if (h.get("FullPropertyStreet") or "").strip()]
        primary = addressed[0] if addressed else hits[0]
        acct = _apply_primary_hit(row, primary, matched_on)
        _finish_parcel_lookup(row, acct, get_parcel_improvements, get_parcel_sales_history)

        # Extra parcels ride on this record rather than becoming their own —
        # a parcel number is not an address.
        extras = [h for h in hits if h.get("AccountNo") != acct]
        if extras and not row.get("Additional Parcels"):
            row["Additional Parcels"] = "; ".join(
                f"{h.get('AccountNo')} ({(h.get('FullPropertyStreet') or 'no street address').strip()})"
                for h in extras)
        logging.info("  %s -> %s [%s]", row.get("Decedent Name"),
                     row.get("Property Street") or "(no address)", matched_on)
    return rows


#: Probate columns that must ride along into run_pipeline(). resolve_subjects()
#: reads them off each row for the Message Board's SIGNING CHAIN block and the
#: heir's relationship phone tag. Until 2026-09-11 both trace paths passed ONLY
#: street/city/first/last, and the fallback reads CRM custom fields this
#: account does not have - so SIGNING CHAIN was never posted on a live run and
#: the relationship tag had nothing to read.
_PROBATE_TRACE_COLUMNS = (
    "Decision Maker", "DM Relationship", "Personal Representative",
    "PR Status", "Decedent Name", "Date of Death", "Heir Count", "Heirs",
    "Heirs Deceased", "Heirs Address Unknown", "Additional Parcels",
    "Title Holder of Record", "Insider Transfer", "Trust Name",
    "Treasurer Check",
)


def _trace_row(r: dict) -> dict | None:
    """One input row -> the shape run_pipeline() takes; None without a street.

    Shared by `skip-trace --create` (property template) and plain
    `skip-trace --csv-path` (DataSift-ready CSV) so the two cannot drift.
    Probate values are passed as strings: a real Excel date would otherwise
    reach _signing_chain_block() as a datetime and crash its .strip().
    """
    street = (r.get("Property Street Address") or r.get("Property Street")
              or r.get("street") or "").strip()
    if not street:
        return None
    row = {
        "street": street,
        "city": (r.get("Property City") or r.get("city") or "").strip(),
        "first": (r.get("Owner First Name") or r.get("First Name")
                  or r.get("first") or "").strip(),
        "last": (r.get("Owner Last Name") or r.get("Last Name")
                 or r.get("last") or "").strip(),
    }
    co_first = (r.get("Co-Borrower First Name") or r.get("co_borrower_first") or "").strip()
    co_last = (r.get("Co-Borrower Last Name") or r.get("co_borrower_last") or "").strip()
    from datasift_formatter import is_known_judge
    if co_first and co_last and is_known_judge(f"{co_first} {co_last}"):
        logger.warning("Co-borrower %s %s is the assigned judge, not a party - "
                       "not traced (%s)", co_first, co_last, street)
        co_first = co_last = ""
    if co_first and co_last:
        row["co_borrower_first"] = co_first
        row["co_borrower_last"] = co_last
        row["co_borrower_relationship"] = (r.get("Co-Borrower Relationship")
                                            or r.get("co_borrower_relationship") or "").strip()
    for col in _PROBATE_TRACE_COLUMNS:
        v = r.get(col)
        if v is None:
            continue
        v = v.strftime("%m/%d/%Y") if hasattr(v, "strftime") else str(v).strip()
        if v:
            row[col] = v
    return row


def _report_already_processed(repeats: list[dict]) -> None:
    """Say loudly which rows were held out because the case was already done.
    A repeat that vanishes silently is indistinguishable from one never seen."""
    import processed_cases
    if not repeats:
        return
    logging.warning("")
    logging.warning("=== ALREADY PROCESSED - NOT CREATED AGAIN (%d) ===", len(repeats))
    for r in repeats:
        logging.warning("  %s | %s", r.get("Decedent Name") or r.get("Property Street") or "?",
                        processed_cases.describe(r))
    logging.warning("  Creating them again would re-post their notes and Message Board. "
                    "Remove the filing(s) from the folder, or tell me if one is a genuine re-run.")
    logging.warning("")


def _report_existing_record_holds(held: list[dict]) -> None:
    """Rows skipped because the address is already in the CRM under something else,
    or because the check could not run. Same reason to be loud as above."""
    if not held:
        return
    logging.warning("")
    logging.warning("=== ADDRESS ALREADY IN THE CRM - SKIPPED, NOT CREATED OR TRACED (%d) ===", len(held))
    for r in held:
        e = r.get("_existing_record") or {}
        label = f"{r.get('Case Number') or '?'} {r.get('Decedent Name') or ''}".strip()
        if e.get("error"):
            logging.warning("  %s | %s | CRM check FAILED, re-run: %s",
                            label, r.get("Property Street") or "?", e["error"])
        else:
            logging.warning("  %s | %s | existing record %s: owner %s, status %s, lists %s",
                            label, r.get("Property Street") or "?", e.get("uuid") or "?",
                            e.get("owner") or "?", e.get("status") or "none",
                            e.get("lists") or "none")
    logging.warning("")


def _create_records_for_batch(args, csv_path: Path) -> list[dict] | None:
    """`--create` front end: raw property template -> CRM records, ready for
    run_pipeline() to trace and score.

    Absorbed from the retired skip-and-score-upload mode 2026-08-26. That mode
    carried its own second implementation of Tracerfy -> phone read -> Trestle
    -> tag push, which produced NO phone source tags and no Message Board
    post. Only the create/format/enrich half was worth keeping; everything
    after it is now run_pipeline()'s job, so there is exactly one
    implementation of the traced-and-scored path.

    Records are deliberately created WITHOUT phones. Tracerfy runs later
    inside run_pipeline, so every number reaches the CRM through the same
    upsert_phones + set_phone_tags path and therefore carries an honest
    source tag. See [[feedback-phone-source-tags-must-be-true]].

    STOP-AND-ASK IS PER-ROW, NOT PER-BATCH (user, 2026-09-15): a straightforward
    case - one that resolves cleanly off the Assessor, the Treasurer, or the
    probate filing itself - should never wait on a human, and must not be held
    up by an unrelated messy case elsewhere in the same batch. Only rows that
    actually earned a BLOCK finding in review_batch() are held back; every
    other row in the batch proceeds to creation in the SAME run. Held rows sit
    in the review sheet for later manual pass, re-run with --create once
    reviewed.

    SAME COMMAND, ADD --commit (2026-10-05): rows an earlier `--create` already
    created are skipped here - not created again, Notes and Message Board not
    re-posted - and go straight to the trace. See `created_rows.py`.
    `--recreate` turns that off for one run.

    Returns the rows to hand to run_pipeline, or None if the batch failed.
    """
    import created_rows

    template_rows = _read_property_template(csv_path)
    if not template_rows:
        logging.error("No valid rows in %s (need Property Street + Last Name at minimum)",
                      csv_path)
        return None
    logging.info("Read %d record(s) from %s", len(template_rows), csv_path.name)
    notice_type = getattr(args, "notice_type", "foreclosure") or "foreclosure"

    done: list[tuple[dict, dict]] = []
    if not getattr(args, "recreate", False):
        template_rows, done = created_rows.split(template_rows, notice_type)
        _report_already_created(done)

    # Keyed on the row AS READ: lookups below rewrite Property Street in place.
    originals = {id(r): dict(r) for r in template_rows}
    trace_rows: list[dict] = []
    if template_rows:
        outcome = _create_fresh_rows(args, template_rows, notice_type)
        if outcome is None and not done:
            return None
        if outcome is not None:
            entries = []
            excluded = {id(r) for r in outcome["excluded"]}
            no_trace = {id(r) for r in outcome["no_trace"]}
            listed = {id(r) for r in outcome.get("listed", [])}
            owner_dup = {id(r) for r in outcome.get("owner_dup", [])}
            owner_review = {id(r) for r in outcome.get("owner_review", [])}
            review_items = []
            for r in outcome["created"]:
                status = ("owner_dup" if id(r) in owner_dup
                          else "owner_review" if id(r) in owner_review
                          else "excluded" if id(r) in excluded
                          else "listed" if id(r) in listed
                          else "no_trace" if id(r) in no_trace
                          else "review" if r.get("_spread_review") else "trace")
                tr = _trace_row(r) if status in ("trace", "review", "owner_review") else None
                if tr and status == "trace":
                    trace_rows.append(tr)
                orig = originals.get(id(r), r)
                entries.append((orig, status, tr))
                key = created_rows.row_key(orig, notice_type)
                if status == "review" and key:
                    review_items.append((key, {
                        **r["_spread_review"],
                        "street": r.get("Property Street") or "",
                        "label": f"{r.get('First Name', '')} {r.get('Last Name', '')}".strip()
                                 + (f" | {r.get('Case Number')}" if r.get("Case Number") else ""),
                    }))
            n = created_rows.record(entries, notice_type)
            if review_items:
                import spread_review
                spread_review.add(review_items)
            logging.info("created-rows ledger: recorded %d row(s); re-running this "
                         "command with --commit will trace them without re-creating", n)

    for r, e in done:
        if (e.get("status") == "owner_review"
                and str(r.get("Not A Duplicate") or "").strip().lower() in ("yes", "y", "true", "1")):
            key = created_rows.row_key(r, notice_type)
            if key:
                created_rows.set_status(key, "trace")
                e["status"] = "trace"
                logging.info("Not A Duplicate = Yes: %s %s released to the trace",
                             r.get("First Name") or "", r.get("Last Name") or "")
    trace_rows.extend(e["trace_row"] for _, e in done
                      if e.get("status") == "trace" and e.get("trace_row"))

    if notice_type != "probate":
        batch_keys = [k for k in (created_rows.row_key(o, notice_type)
                                  for o in list(originals.values()) + [r for r, _ in done])
                      if k]
        trace_rows = _resolve_spread_reviews(args, batch_keys, trace_rows)
        if trace_rows is None:
            return None
    return trace_rows or None


def _resolve_spread_reviews(args, batch_keys: list[str], trace_rows: list[dict]):
    """The value-spread stop-and-ask (spread_review.py). Applies the user's
    `--spread-answers` on a --commit run, then:
      - nothing left open      -> returns trace_rows plus every kept row
      - still open, --commit   -> prints the numbered list, returns None:
                                  NOTHING in the batch is traced (one unit)
      - still open, dry run    -> prints the list, returns trace_rows so the
                                  dry run can show its estimate."""
    import created_rows
    import spread_review
    from datasift_api import delete_property, find_property_by_address, get_property
    from datasift_uploader import forget_uuid_map_entries

    commit = bool(getattr(args, "commit", False))
    answers_text = getattr(args, "spread_answers", None)
    open_items = spread_review.pending(batch_keys)

    if open_items and answers_text:
        by_num = {e["num"]: (k, e) for k, e in open_items}
        try:
            answers = spread_review.parse_answers(answers_text, set(by_num))
        except ValueError as e:
            logging.error("--spread-answers %r: %s. Nothing traced.", answers_text, e)
            _print_spread_list(open_items)
            return None
        if not commit:
            logging.warning("--spread-answers is applied on the --commit run only; "
                            "this dry run changes nothing. Would do: %s",
                            ", ".join(f"#{n} {a}" for n, a in sorted(answers.items())))
        else:
            ledger = created_rows.load()
            for num, answer in sorted(answers.items()):
                key, info = by_num[num]
                if answer == "keep":
                    created_rows.set_status(key, "trace")
                    tr = (ledger.get(key) or {}).get("trace_row")
                    if tr:
                        trace_rows.append(tr)
                    spread_review.record_answer(key, "keep", "traced with the batch")
                    logging.info("  #%d KEEP  %s - traced with the batch", num, info["label"])
                else:
                    outcome = spread_review.safe_delete(
                        info, get_property=get_property, delete_property=delete_property,
                        find_property=lambda s: find_property_by_address(s, "", "",
                                                                         strict=True))
                    if outcome == "deleted" and info.get("uuid"):
                        forget_uuid_map_entries([info["uuid"]])
                    created_rows.set_status(key, "excluded")
                    spread_review.record_answer(key, "drop", outcome)
                    log = logging.info if outcome in ("deleted", "already gone from the CRM") \
                        else logging.warning
                    log("  #%d DROP  %s - %s", num, info["label"], outcome)
            open_items = spread_review.pending(batch_keys)

    if not open_items:
        return trace_rows

    _print_spread_list(open_items)
    if commit:
        logging.error("NOTHING TRACED: %d record(s) above need your keep/drop answer first. "
                      "The whole batch is traced as one unit once they are answered. Re-run "
                      "with --spread-answers \"keep 1,3 drop 2\" (same command, --commit).",
                      len(open_items))
        return None
    logging.warning("Dry run: the estimate below covers only the records that passed; the "
                    "%d above are held until you answer.", len(open_items))
    return trace_rows


def _print_spread_list(open_items) -> None:
    import spread_review
    logging.warning("")
    logging.warning("=== VALUE SPREAD $%s OR LESS - YOUR CALL (%d) ===",
                    f"{spread_review.SPREAD_MIN:,}", len(open_items))
    logging.warning("  SiftMap estimated value minus the petition's unpaid principal "
                    "balance (first mortgage only).")
    for _, e in open_items:
        logging.warning("  %d. %s | %s", e["num"], e.get("label") or "?", e.get("street") or "?")
        logging.warning("       %s", spread_review.describe(e))
    logging.warning("  Answer like: keep 1,3 drop 2   (drop deletes only that record)")
    logging.warning("")


def _report_already_created(done: list[tuple[dict, dict]]) -> None:
    """Say which rows an earlier --create already made, and what happens to them."""
    if not done:
        return
    logging.info("")
    logging.info("=== ALREADY CREATED BY AN EARLIER --create (%d) - not created again, "
                 "notes and board not re-posted ===", len(done))
    what = {"trace": "goes straight to the trace",
            "no_trace": "Owner Alive = No, never traced",
            "excluded": "removed by the post-enrichment gate, never traced",
            "listed": "MLS-listed, status listed, never traced",
            "review": "value spread under review - see the numbered list",
            "owner_dup": "owner already in the CRM - skipped, property deleted",
            "owner_review": "owner already in the CRM - held; set Not A Duplicate = Yes to trace"}
    for _, e in done:
        logging.info("  %s | created %s | %s", e.get("label") or "?",
                     e.get("recorded") or "?", what.get(e.get("status"), e.get("status")))
    logging.info("  (pass --recreate to create them again)")
    logging.info("")


def _crm_duplicate_check(rows: list[dict]):
    from datasift_api import find_property_by_address
    from foreclosure_checks import crm_duplicate_check
    return crm_duplicate_check(
        rows, find_property=lambda street: find_property_by_address(street, "", "",
                                                                   strict=True))


def _report_crm_duplicates(dupes: list[dict], failed: list[dict]) -> None:
    if dupes:
        logging.warning("")
        logging.warning("=== ALREADY IN THE CRM - SKIPPED ENTIRELY (%d) ===", len(dupes))
        logging.warning("  Not created, no notes, no board post, no tag, never traced.")
        for r in dupes:
            logging.warning("  %s %s | %s | %s", r.get("Case Number") or "",
                            r.get("Last Name") or "", r.get("Property Street") or "?",
                            r["_dup_reason"])
        logging.warning("")
    if failed:
        logging.warning("")
        logging.warning("=== CRM DUPLICATE CHECK FAILED - HELD, NOT CREATED (%d) ===",
                        len(failed))
        for r in failed:
            logging.warning("  %s | %s", r.get("Property Street") or "?", r["_dup_reason"])
        logging.warning("  Re-run the same command to check them again.")
        logging.warning("")


def _foreclosure_precreate_checks(rows: list[dict], run_timer, *,
                                  backfill: bool = False) -> list[dict]:
    """Foreclosure only, before anything is created (user, 2026-10-09):
    skip every row already in the CRM (every batch). With `--backfill`, also
    run the Assessor ownership check on every row: hold it when the owner of
    record is not a party to the petition, a deed was recorded since the
    filing, or the parcel cannot be checked. See foreclosure_checks.py."""
    from foreclosure_checks import owner_of_record_check, write_owner_review
    from siftmap_address import parse_street
    from tulsa_assessor import get_parcel_sales_history, search_assessor

    _t = run_timer.start("CRM duplicate check")
    rows, dupes, failed = _crm_duplicate_check(rows)
    run_timer.stop(_t)
    _report_crm_duplicates(dupes, failed)
    if not rows:
        logging.error("Every row was already in the CRM (or could not be checked) - "
                      "nothing to create.")
        return []

    if not backfill:
        return rows

    logging.info("BACKFILL: Assessor ownership check on %d row(s) (owner of record + "
                 "deeds since filing)", len(rows))
    _t = run_timer.start("Assessor ownership check (backfill)")
    rows, held, unchecked = owner_of_record_check(
        rows, search=search_assessor, parse_street=parse_street,
        sales_history=get_parcel_sales_history, hold_unchecked=True)
    run_timer.stop(_t)
    if held:
        sheet = write_owner_review(held, Path("output"))
        logging.warning("")
        logging.warning("=== ASSESSOR OWNERSHIP CHECK - HELD FOR REVIEW, NOT CREATED (%d) ===",
                        len(held))
        for r in held:
            logging.warning("  %s %s %s | %s", r.get("Case Number") or "",
                            r.get("First Name") or "", r.get("Last Name") or "",
                            r.get("Property Street") or "?")
            logging.warning("      %s%s", r["_hold_reason"],
                            f" | county owner: {r['_owner_of_record']}"
                            if r.get("_owner_of_record") else "")
        logging.warning("  Review %s; set Owner Confirmed = Yes in the batch sheet to "
                        "create one anyway.", sheet)
        logging.warning("")
    if not rows:
        logging.error("Every remaining row is held for ownership review - nothing to create.")
    return rows


def _create_fresh_rows(args, template_rows: list[dict], notice_type: str) -> dict | None:
    """The creating half of `_create_records_for_batch`: checks, gates, create,
    enrich, post-enrichment gate. Returns {"created", "no_trace", "excluded"}
    (lists of the row dicts) or None when nothing was created."""
    import asyncio as _asyncio
    from datasift_formatter import build_datasift_csv_from_template
    from datasift_uploader import upload_to_datasift

    county = getattr(args, "county", "") or ""
    trial_tag = getattr(args, "trial_tag", None)

    # ── ALREADY PROCESSED? (user, 2026-09-21) ────────────────────────────
    # Days will come when the Probates folder is not cleared. Catch a repeat
    # here, before any lookup, from the ledger of cases already created.
    import run_timer
    if notice_type == "probate":
        import processed_cases
        template_rows, repeats = processed_cases.check_rows(template_rows)
        _report_already_processed(repeats)
        if not template_rows:
            logging.error("Every row was already processed - nothing to create.")
            return None

    # ── THE CHAIN: enrich -> buy box -> review, all BEFORE creation ──────
    # This ordering is the whole point. `--create` writes to the CRM whether
    # or not --commit is passed, so these gates cannot sit after it: by then
    # the record exists and the user has the junk they asked us to prevent.
    if notice_type == "probate":
        logging.info("Probate: resolving property from the county assessor...")
        _t = run_timer.start("lookups: Assessor/Treasurer/LOCCAT")
        template_rows = _enrich_probate_rows(template_rows)
        run_timer.stop(_t)
        # Second net, now that addresses are known: a CRM record at the address
        # whose Notes carry the case number (covers cases created before the
        # ledger existed), or any other record at that address, which is skipped
        # before anything is posted to it or billed.
        import processed_cases
        from datasift_api import find_property_by_address, get_property
        _t = run_timer.start("already-processed CRM check")
        template_rows, repeats, existing = processed_cases.crm_check_rows(
            template_rows, find_property_by_address, get_property)
        run_timer.stop(_t)
        _report_already_processed(repeats)
        _report_existing_record_holds(existing)
        if not template_rows:
            logging.error("Every row was already in the CRM - nothing to create.")
            return None

    if notice_type != "probate":
        template_rows = _foreclosure_precreate_checks(
            template_rows, run_timer, backfill=getattr(args, "backfill", False))
        if not template_rows:
            return None

    from buy_box import apply_buy_box, describe as describe_buy_box
    from batch_review import BLOCK, review_batch, print_review, write_review_sheet

    template_rows, rejected = apply_buy_box(template_rows, notice_type=notice_type)
    if rejected:
        logging.warning("")
        logging.warning("=== OUTSIDE THE BUY BOX - NOT UPLOADED (%d) ===", len(rejected))
        for r in rejected:
            logging.warning("  %s %s | %s",
                            r.get("Case Number") or "", r.get("Parcel ID") or "",
                            "; ".join(r["_buy_box_reasons"]))
            logging.warning("      %s %s",
                            r.get("Property Street") or "(no street address)",
                            f"land ${r.get('Land Value')}" if r.get("Land Value") else "")
        logging.warning("  %s", describe_buy_box())
        logging.warning("")
    if not template_rows:
        logging.error("Every row was rejected by the buy box - nothing to create.")
        return None

    findings = review_batch(template_rows, notice_type=notice_type)
    sheet = write_review_sheet(template_rows, findings)
    print_review(findings, total_rows=len(template_rows))  # logs everything; see below for the gate

    # PER-ROW gate, not all-or-nothing (user, 2026-09-15): one messy case must
    # never hold up the easy ones behind it. A row that clears the Assessor
    # (or now the Treasurer) outright needs no human input at all - only rows
    # that actually earned a BLOCK finding get held back. Everything else
    # proceeds to creation in THIS run; held rows wait for a human to review
    # `sheet`, mark Property Confirmed=Yes where appropriate, and re-run.
    blocked_rows = {f["row"] for f in findings if f["severity"] == BLOCK}
    if blocked_rows:
        held = [r for i, r in enumerate(template_rows, start=1) if i in blocked_rows]
        clean = [r for i, r in enumerate(template_rows, start=1) if i not in blocked_rows]
        logging.warning("")
        logging.warning("=== HELD FOR MANUAL REVIEW - NOT CREATED YET (%d of %d) ===",
                        len(held), len(template_rows))
        logging.warning("  %d clean row(s) proceed in this run. Review %s, mark "
                        "Property Confirmed=Yes where appropriate, and re-run "
                        "(--create) with just the held rows once satisfied.",
                        len(clean), sheet)
        logging.warning("")
        template_rows = clean
    if not template_rows:
        logging.error("Every row needs manual review - nothing to create yet. See %s.", sheet)
        return None
    list_name = (getattr(args, "list_name", None)
                 or f"SiftStack {datetime.now().strftime('%Y-%m-%d')}")

    # "Owner Alive" == "No" means the source document names no living
    # heir/spouse/co-borrower/representative at all. Those records are still
    # created and enriched, but must never be traced at either source.
    # See [[feedback-petition-deceased-owner-no-skip-trace]].
    deceased = [r for r in template_rows
                if str(r.get("Owner Alive") or "").strip().lower() == "no"]
    alive = [r for r in template_rows if r not in deceased]
    if deceased:
        logging.info("%d record(s) flagged Owner Alive=No - created and enriched "
                     "but never traced: %s", len(deceased),
                     ", ".join(f"{r.get('First Name','')} {r.get('Last Name','')}".strip()
                               for r in deceased))

    # Word each street the way SiftMap does, or DataSift cannot link the record
    # to its SiftMap parcel: no "Open in SiftMap" link, no property data, and
    # the post-enrichment gate has nothing to screen. Free; never blocks a row.
    from siftmap_address import align_rows_to_siftmap
    _t = run_timer.start("SiftMap address wording")
    aligned = align_rows_to_siftmap(template_rows)
    run_timer.stop(_t)

    # A street SiftMap reworded is checked against the CRM again in its new
    # wording, so a record stored that way is still caught as a duplicate.
    if notice_type != "probate" and aligned.get("changed"):
        reworded = {new for _, new in aligned["changed"]}
        again = [r for r in template_rows if r.get("Property Street") in reworded]
        if again:
            keep, dupes, failed = _crm_duplicate_check(again)
            _report_crm_duplicates(dupes, failed)
            drop = {id(r) for r in again} - {id(r) for r in keep}
            if drop:
                template_rows = [r for r in template_rows if id(r) not in drop]
                deceased = [r for r in deceased if id(r) not in drop]
            if not template_rows:
                logging.error("Every row was already in the CRM - nothing to create.")
                return None

    # No trace results yet, by design -- see the docstring.
    datasift_csv = build_datasift_csv_from_template(
        template_rows, [], notice_type=notice_type, county=county,
        trial_tag=trial_tag,
    )

    # skip_trace=False: run_pipeline owns the DataSift trace, scoped and
    # estimate-gated. Enrich is API-scoped as of 2026-08-26, so no browser.
    from datetime import timezone as _tz
    upload_started = datetime.now(_tz.utc)
    upload_result = _asyncio.run(upload_to_datasift(
        csv_path=datasift_csv, enrich=True, skip_trace=False,
        mode="add", list_name=list_name, batch_tag="FTM",
        # Owner replacement is for FORECLOSURE only. On probate it would swap
        # the PR/heir we found for the deceased owner of record. This is the
        # batch-level lock; owner_replace_eligible() is the per-row one.
        replace_owner=(notice_type != "probate"),
    ))
    logging.info("DataSift upload: %s", upload_result.get("message", ""))
    if not upload_result.get("success"):
        logging.error("Upload did not succeed - stopping before any billed step.")
        return None

    if notice_type == "probate":
        import processed_cases
        from datasift_api import find_property_by_address
        for r in template_rows:
            uuid = ""
            try:
                found = find_property_by_address(str(r.get("Property Street") or ""),
                                                 str(r.get("Property City") or ""), "OK")
                uuid = (found or {}).get("uuid", "")
            except Exception as e:                      # noqa: BLE001 - the ledger entry matters more than the uuid
                logging.warning("ledger: could not read the uuid for %s: %s",
                                r.get("Property Street"), e)
            recorded = processed_cases.record_row(r, uuid=uuid)
            logging.info("ledger: recorded %s", ", ".join(recorded) or "(no case number)")

    # ── POST-ENRICHMENT GATE: equity < 15% / sold recently; MLS = status ─
    # Runs after create + enrich (the data comes from DataSift) and before any
    # billed trace. Failures are deleted from the CRM and never traced. After
    # the ledger on purpose: an excluded probate case must still count as
    # processed, or tomorrow's run creates it again.
    # Probate (2026-10-08): MLS-listed is allowed, and DataSift's structure
    # type excludes condos / mobile homes / 3+ units - see post_enrich_gate.
    from datasift_api import (delete_property, find_property_by_address, get_property,
                              post_message_board, set_property_status)
    from datasift_uploader import forget_uuid_map_entries
    from post_enrich_gate import apply_post_enrich_gate, describe as describe_gate

    created = list(template_rows)
    owner_dup: list[dict] = []
    owner_review: list[dict] = []
    if notice_type != "probate":
        _t = run_timer.start("owner already in the CRM")
        template_rows, owner_dup, owner_review = _skip_preexisting_owners(
            template_rows, upload_started)
        run_timer.stop(_t)
        _report_preexisting_owners(owner_dup, owner_review)
    _t = run_timer.start("post-enrichment gate")
    template_rows, gated = apply_post_enrich_gate(
        template_rows, find_property=find_property_by_address,
        get_property=get_property, delete_property=delete_property,
        forget_uuids=forget_uuid_map_entries, notice_type=notice_type,
        post_board=post_message_board, set_status=set_property_status)
    run_timer.stop(_t)
    _report_post_enrich_exclusions(gated, describe_gate(notice_type))
    listed = [r for r in template_rows if r.get("_mls_listed")]
    if listed:
        logging.warning("")
        logging.warning("=== MLS-LISTED - KEPT, STATUS 'listed', NOT TRACED (%d) ===",
                        len(listed))
        for r in listed:
            logging.warning("  %s %s | %s%s", r.get("First Name") or "",
                            r.get("Last Name") or "", r.get("Property Street") or "?",
                            f" | {r['_mls_error']}" if r.get("_mls_error") else "")
        logging.warning("")

    # Identity, not equality: the gate returns kept rows as the same dicts and
    # excluded rows as copies, so "created but not kept" is what it excluded.
    kept_ids = {id(r) for r in template_rows}
    listed_ids = {id(r) for r in listed}
    owner_ids = {id(r) for r in owner_dup + owner_review}
    return {
        "created": created,
        "owner_dup": owner_dup,
        "owner_review": owner_review,
        "excluded": [r for r in created if id(r) not in kept_ids and id(r) not in owner_ids],
        "no_trace": [r for r in created
                     if id(r) in kept_ids and id(r) in {id(d) for d in deceased}],
        "listed": [r for r in created if id(r) in listed_ids],
        "review": [r for r in created if id(r) in kept_ids and r.get("_spread_review")],
    }


def _skip_preexisting_owners(rows: list[dict], since) -> tuple[list[dict], list[dict], list[dict]]:
    """Owner already in the CRM (user, 2026-10-12) - see foreclosure_checks.py
    check 3. Runs on records THIS run just created, before anything billed.
    Returns (go_on, skipped, held). A record that cannot be read is held, never
    passed: an unchecked owner is how 2026-10-12's four got through."""
    from datasift_api import (address_key, delete_message_board_post, delete_property,
                              find_property_by_address, get_message_board, get_property)
    from datasift_uploader import forget_uuid_map_entries
    from foreclosure_checks import preexisting_owner_verdict

    go_on, skipped, held = [], [], []
    for r in rows:
        street = str(r.get("Property Street") or "")
        try:
            # Address alone, like the duplicate check: the stored city can
            # differ from the petition's (Coutee's lookup missed on 'Tulsa').
            hit = find_property_by_address(street, "", "", strict=True)
            record = get_property(hit["uuid"]) if hit else None
        except Exception as e:                       # noqa: BLE001 - fail CLOSED
            r["_owner_reason"] = f"could not read the new record: {e}"
            held.append(r)
            continue
        if not record:
            r["_owner_reason"] = "the new record was not found to check"
            held.append(r)
            continue
        verdict, why = preexisting_owner_verdict(r, record, address_key=address_key)
        if not verdict:
            go_on.append(r)
            continue
        r["_owner_reason"], r["_owner_uuid"] = why, record.get("uuid")
        if verdict == "hold":
            held.append(r)
            continue
        # SKIP: take back only what this run added, then the property itself.
        owner_uuid = (record.get("owner") or {}).get("uuid")
        removed, notes = 0, []
        try:
            for post in get_message_board(owner_uuid) if owner_uuid else []:
                try:
                    stamp = datetime.fromisoformat(str(post.get("created") or "").replace("Z", "+00:00"))
                except ValueError:
                    continue
                if (stamp >= since and post.get("uuid")
                        and str(post.get("message") or "").lstrip().startswith("FORECLOSURE PETITION")):
                    delete_message_board_post(owner_uuid, post["uuid"])
                    removed += 1
        except Exception as e:                       # noqa: BLE001 - reported
            notes.append(f"board post not removed: {e}")
        try:
            delete_property(record["uuid"])
            forget_uuid_map_entries([record["uuid"]])
            action = "property just created was deleted"
        except Exception as e:                       # noqa: BLE001 - reported
            action = f"DELETE FAILED, record still in the CRM: {e}"
        r["_owner_action"] = "; ".join([action, f"{removed} petition post(s) removed "
                                        "from the old owner's board"] + notes)
        skipped.append(r)
    return go_on, skipped, held


def _report_preexisting_owners(skipped: list[dict], held: list[dict]) -> None:
    if skipped:
        logging.warning("")
        logging.warning("=== OWNER ALREADY IN THE CRM - SKIPPED (%d) ===", len(skipped))
        for r in skipped:
            logging.warning("  %s %s %s | %s | %s", r.get("Case Number") or "",
                            r.get("First Name") or "", r.get("Last Name") or "",
                            r.get("Property Street") or "?", r["_owner_reason"])
            logging.warning("      %s (%s)", r.get("_owner_action") or "",
                            r.get("_owner_uuid") or "no uuid")
        logging.warning("")
    if held:
        logging.warning("")
        logging.warning("=== OWNER ALREADY IN THE CRM - HELD, NOT TRACED (%d) ===", len(held))
        for r in held:
            logging.warning("  %s %s %s | %s | %s", r.get("Case Number") or "",
                            r.get("First Name") or "", r.get("Last Name") or "",
                            r.get("Property Street") or "?", r["_owner_reason"])
        logging.warning("  Set Not A Duplicate = Yes in the batch sheet and re-run the "
                        "same command to trace one.")
        logging.warning("")


def _report_post_enrich_exclusions(gated: list[dict], criteria: str) -> None:
    """Say loudly which records the post-enrichment gate took out, and what
    happened to each. A removal that vanishes silently is indistinguishable
    from one never seen."""
    if not gated:
        return
    logging.warning("")
    logging.warning("=== FAILS THE BUY RULES AFTER ENRICHMENT - NOT TRACED (%d) ===",
                    len(gated))
    for r in gated:
        logging.warning("  %s %s | %s | %s",
                        r.get("First Name") or "", r.get("Last Name") or "",
                        r.get("Property Street") or "?", "; ".join(r["_gate_reasons"]))
        logging.warning("      %s (%s)", r["_gate_action"], r.get("_gate_uuid") or "no uuid")
    logging.warning("  %s", criteria)
    logging.warning("")


def _run_skip_trace(args) -> None:
    """`skip-trace` mode — the one DataSift pipeline.

    Without --create: resolve existing CRM records -> Tracerfy -> DataSift ->
    Trestle -> phone tags (source + tier) -> Message Board.

    With --create: reads a raw property-template .xlsx/.csv, creates the
    records (bulk-create + petition notes + custom fields + lists), enriches
    them over the API, then runs the same pipeline. This replaces the retired
    skip-and-score-upload mode, which duplicated the second half in a weaker
    form (no source tags, no board post).

    DRY RUN BY DEFAULT for everything billed. --create does its own creating
    and enriching (neither is metered); every billed step waits for --commit,
    and the run prints estimated spend first.

        python src/main.py skip-trace --csv-path leads.csv
        python src/main.py skip-trace --csv-path leads.csv --commit
        python src/main.py skip-trace --csv-path batch.xlsx --create --commit
        python src/main.py skip-trace --street "7405 S Chestnut Ave" --city "Broken Arrow"
    """
    import csv as _csv
    import json as _json

    from skip_trace_agent import run_pipeline

    import run_timer
    run_timer.reset()
    rows: list[dict] = []
    if getattr(args, "create", False):
        csv_path = getattr(args, "csv_path", None)
        if not csv_path:
            logger.error("skip-trace --create requires --csv-path (raw property template)")
            return
        csv_path = Path(csv_path)
        if not csv_path.exists():
            logger.error("File not found: %s", csv_path)
            return
        if getattr(args, "estimate", False):
            n = len(_read_property_template(csv_path) or [])
            logger.info("Estimate: %d record(s) x $0.02 Tracerfy = $%.2f, plus "
                        "~$0.12/owner DataSift and $0.015 per unique number "
                        "(Trestle count is unknown until numbers come back).",
                        n, n * 0.02)
            return
        rows = _create_records_for_batch(args, csv_path) or []
        if not rows:
            return
    elif getattr(args, "csv_path", None):
        with open(args.csv_path, encoding="utf-8-sig", newline="") as fh:
            for r in _csv.DictReader(fh):
                row = _trace_row(r)
                if row:
                    rows.append(row)
    elif getattr(args, "street", None):
        rows = [{"street": args.street, "city": getattr(args, "city", "") or "",
                 "first": getattr(args, "first", "") or "",
                 "last": getattr(args, "last", "") or ""}]

    if not rows:
        logger.error("skip-trace: need --csv-path or --street")
        return

    dry = not getattr(args, "commit", False)
    logger.info("skip-trace: %d record(s), %s", len(rows),
                "DRY RUN (nothing billed)" if dry else "COMMIT - THIS SPENDS MONEY")
    res = run_pipeline(rows, dry_run=dry,
                       allow_retrace=getattr(args, "allow_retrace", False))

    logger.info("resolved %d, unresolved %d, est. spend $%.3f",
                len(res["subjects"]), len(res["unresolved"]), res["spend_estimate"])
    for u in res["unresolved"]:
        logger.warning("  unresolved: %s", _json.dumps(u)[:160])
    # Jeff, 2026-12-01: an owner with several houses shows ONCE in the call
    # presets. Finds each traced owner's other houses in the CRM, keeps one
    # main house, tags the rest Portfolio Secondary and writes one property
    # board note per house. Writes only on --commit; never breaks the trace.
    try:
        from portfolio_owners import run_after_trace
        run_after_trace(res.get("subjects") or [], commit=not dry)
    except Exception as e:                       # noqa: BLE001
        logger.warning("multi-house owners step failed (trace unaffected): %s", e)
    if res.get("already_traced"):
        logger.warning("ALREADY TRACED - %d record(s) skipped, nothing billed for them "
                       "(pass --allow-retrace only if a second trace is really wanted):",
                       len(res["already_traced"]))
        for a in res["already_traced"]:
            logger.warning("  %s at %s - %s", a["name"], a["street"], "; ".join(a["evidence"]))
    run_timer.report()
    if dry:
        logger.info("Nothing was billed. Re-run with --commit to execute.")


def _run_daily_obits(args) -> None:
    """Run the pre-probate obituary pipeline.

    Scrapes Tulsa obituaries -> Assessor lookup (property owner?) ->
    LLM heir parsing -> enrichment -> CSV output.
    """
    from tulsa_assessor import lookup_addresses_tulsa
    from enrichment_pipeline import run_enrichment_pipeline, PipelineOptions

    # Step 1: Scrape direct funeral home sites (complete heir data from day 1, no delay needed)
    import asyncio as _asyncio
    from funeral_home_scraper import scrape_all_funeral_homes, FUNERAL_HOMES, _SEEN_FILE, _load_seen, _save_seen
    headless = not getattr(args, "headed", False)

    # --rescrape: remove today's entries from the seen file so this run
    # re-processes all obituaries scraped earlier today.
    if getattr(args, "rescrape", False):
        import json as _json
        from datetime import datetime as _dt
        today = _dt.now().strftime("%Y-%m-%d")
        seen = _load_seen()
        before = len(seen)
        seen = {url: dt for url, dt in seen.items() if dt != today}
        _save_seen(seen)
        cleared = before - len(seen)
        logging.info("--rescrape: cleared %d today's seen entries (%d remaining)", cleared, len(seen))

    logging.info("Scraping direct funeral home sites (%d configured)...", len(FUNERAL_HOMES))
    obits = _asyncio.run(scrape_all_funeral_homes(headless=headless))
    logging.info("Funeral homes: %d new obituaries", len(obits))

    if not obits:
        logging.warning("No new obituaries found across funeral home sites")
        return

    # Drop obituaries with no survived-by text — without heir info we have no
    # one to contact and no DM to corroborate the Assessor property match.
    obits_with_heirs = [o for o in obits if o.get("survived_by_raw", "").strip()]
    dropped_no_heirs = len(obits) - len(obits_with_heirs)
    if dropped_no_heirs:
        logging.info(
            "Dropped %d obituaries with no survived-by text (%d remaining)",
            dropped_no_heirs, len(obits_with_heirs),
        )
    obits = obits_with_heirs
    if not obits:
        logging.warning("No obituaries with heir information — nothing to process")
        return

    property_owners = resolve_obit_leads(obits, headless=headless)
    if not property_owners:
        return

    # Step 4: Run enrichment pipeline
    logging.info("Running enrichment on %d pre-probate leads...", len(property_owners))
    skip_zillow = getattr(args, "skip_zillow", False)
    skip_tracerfy = getattr(args, "skip_tracerfy", False)

    skip_smarty = getattr(args, "skip_smarty", False)

    opts = PipelineOptions(
        skip_smarty=skip_smarty,
        skip_zillow=skip_zillow,
        skip_obituary=True,  # already have DOD + heirs from obituary
        skip_tax=True,
        skip_entity_filter=False,
        source_label="daily-obits",
    )
    enriched = run_enrichment_pipeline(property_owners, opts)

    if not enriched:
        logging.warning("No records after enrichment")
        return

    # Step 5: Tracerfy skip trace the HEIR, not the deceased
    if not skip_tracerfy and config.TRACERFY_API_KEY:
        from tracerfy_skip_tracer import batch_skip_trace
        tracerfy_stats = batch_skip_trace(enriched)
        logging.info(
            "Tracerfy: %d/%d matched, %d phones, %d emails, $%.2f",
            tracerfy_stats.get("matched", 0), tracerfy_stats.get("submitted", 0),
            tracerfy_stats.get("phones_found", 0), tracerfy_stats.get("emails_found", 0),
            tracerfy_stats.get("cost", 0.0),
        )

    # Step 6: Write output CSV
    from data_formatter import write_csv
    timestamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    csv_path = config.OUTPUT_DIR / ("ok_obits_preprobate_%s.csv" % timestamp)

    # Pre-probate/obituary tags (Pre-Probate, obituary, county, month, deceased,
    # dm_*, no_heirs, needs_deep_prospecting, etc.) are generated by
    # datasift_formatter._build_tags() -- called automatically for both this
    # raw CSV's "Tags" column and the DataSift-ready CSV below. Don't set
    # notice.tags by hand here; it's never read back out.

    write_csv(enriched, csv_path)
    logging.info("Output: %s (%d pre-probate leads)", csv_path, len(enriched))

    # DataSift upload (same logic as every other ingestion path) -- previously
    # this mode only ever wrote the raw CSV, so obituary/pre-probate leads
    # never got a DataSift-formatted Notes/Tags upload (Message Board content,
    # Call Prep, needs_deep_prospecting, etc.) unless someone manually ran
    # csv-import afterward.
    _upload_notices_to_datasift(enriched, args, source_label="preprobate_obituary")

    # Summary
    logging.info("== Pre-Probate Obituary Summary ==")
    logging.info("  Obituaries scraped: %d (direct funeral homes)", len(obits))
    logging.info("  Property owners: %d", len(property_owners))
    logging.info("  After enrichment: %d", len(enriched))
    with_dm = sum(1 for n in enriched if n.decision_maker_name)
    logging.info("  With decision maker: %d", with_dm)


def resolve_obit_leads(
    obits: list[dict], headless: bool = True, apply_buy_box: bool = True,
) -> list["NoticeData"]:
    """Resolve a list of scraped obituary dicts into property-owning leads with a DM.

    Shared by _run_daily_obits and any one-off rerun script that gathers its
    own `obits` list (e.g. re-fetching specific historical obituaries) —
    keeps the Assessor lookup + decision-maker resolution logic in one place.

    Steps: build NoticeData -> pre-seed DM from obituary -> Assessor address
    lookup -> drop non-owners -> buy box filter -> DM resolution (obituary
    text first, Assessor co-owner fallback, spouse last-name fill / SUSPECT
    swap).

    apply_buy_box: set False to keep records that fail the buy-box filter
    (e.g. an operator has manually decided a specific lead is worth pursuing
    despite failing sqft/year-built/type criteria).
    """
    from tulsa_assessor import lookup_addresses_tulsa

    # Step 2: Search Assessor for each deceased — do they own property?
    logging.info("Checking %d deceased for property ownership...", len(obits))
    notices = []
    from notice_parser import NoticeData
    for obit in obits:
        name = obit["name"]
        dod = obit.get("date_of_death", "")
        age = obit.get("age")

        # Prefix source_url so datasift_formatter._build_tags() detects
        # this as a pre-probate obituary record (not a court-filed probate)
        # and applies Pre-Probate + obituary tags instead of "probate".
        detail_url = obit.get("detail_url", "")
        source = obit.get("source", "")
        if source == "funeral_home_direct" and detail_url:
            source_url = "funeral_home_direct:" + detail_url
        else:
            source_url = detail_url

        n = NoticeData(
            date_added=datetime.now().strftime("%Y-%m-%d"),
            owner_name=name,
            decedent_name=name,
            notice_type="probate",
            county="Tulsa",
            state="OK",
            source_url=source_url,
            obituary_url=detail_url,
            owner_deceased="yes",
            date_of_death=dod,
        )
        n._obit_data = obit
        notices.append(n)

    # Step 1.5: Pre-seed DM from obituary BEFORE Assessor lookup so _dm_corroborates
    # can pick the correct property when multiple records exist for the same surname.
    # This also becomes the FINAL DM — Step 3 won't override it (obituary = authoritative
    # for who is living; Assessor deed can be years out of date with deceased co-owners).
    for n in notices:
        obit_pre = getattr(n, "_obit_data", {})
        survived_pre = obit_pre.get("survived_by_raw", "")
        if survived_pre and not n.decision_maker_name:
            heir_pre = _parse_heirs_from_obituary(survived_pre, n.owner_name or "")
            n._heir_parse_result = heir_pre  # preserve all_heirs for Step 3 SUSPECT swap
            if heir_pre.get("dm_name"):
                n.decision_maker_name = heir_pre["dm_name"]
                n.decision_maker_relationship = heir_pre.get("dm_relationship", "")

    # Run Assessor lookup to find property addresses
    import asyncio
    lookup_result = asyncio.run(lookup_addresses_tulsa(notices, headless=headless))
    found_count = lookup_result[0] if isinstance(lookup_result, tuple) else lookup_result
    logging.info("Assessor: %d/%d deceased owned property", found_count, len(notices))

    # Keep only records where an address was confirmed by Assessor.
    # Records dropped here are either renters, out-of-county owners, or
    # non-spousal DM cases where all Assessor records had unmatched co-owners
    # (can't confirm the right property — better to drop than mail wrong house).
    property_owners = [n for n in notices if n.address and n.address.strip()]
    no_property = len(notices) - len(property_owners)
    if no_property:
        logging.info(
            "Dropped %d deceased with no confirmed property "
            "(renters, out-of-county, or unconfirmed co-owner)",
            no_property,
        )

    if not property_owners:
        logging.warning("No property-owning deceased found in obituaries")
        return []

    # Buy box filter — shared logic from enrichment_pipeline
    if apply_buy_box:
        from enrichment_pipeline import filter_buy_box
        property_owners = filter_buy_box(property_owners)
        if not property_owners:
            logging.warning("No records passed buy box filter")
            return []

    # Ensure owner_name is populated (Assessor lookup may have left it blank)
    for n in property_owners:
        if not n.owner_name and n.decedent_name:
            n.owner_name = n.decedent_name

    # Step 3: Identify decision maker — obituary text first, Assessor co-owner as fallback.
    # The obituary "survived by" text is the authoritative source for who is ALIVE.
    # The Assessor deed can be years out of date (deceased spouses stay on deeds).
    # Only use Assessor co-owner when obituary gave us nothing.
    import re as _re
    for n in property_owners:
        # Priority 1: obituary text — most reliable for living heirs
        if not n.decision_maker_name:
            obit = getattr(n, "_obit_data", {})
            survived_by = obit.get("survived_by_raw", "")
            if survived_by:
                heir_info = _parse_heirs_from_obituary(survived_by, n.owner_name or n.decedent_name)
                if heir_info.get("dm_name"):
                    n.decision_maker_name = heir_info["dm_name"]
                    n.decision_maker_relationship = heir_info.get("dm_relationship", "")
                    n.dm_confidence = heir_info.get("confidence", "")
                    n.dm_confidence_reason = "obituary"
                    logging.info("  %s -> DM (obituary): %s (%s)",
                                 n.owner_name or n.decedent_name,
                                 n.decision_maker_name,
                                 n.decision_maker_relationship)

        # Priority 2: Assessor co-owner — only when obituary gave us nothing
        # e.g. obituary has no "survived by" section but deed shows joint ownership
        tax_name = n.tax_owner_name or ""
        co_owner_match = _re.search(r"\s+(?:&|AND)\s+(.+?)(?:\s+(?:TTEE|TRUST|REV\b|ET\s|CO\s)|$)",
                                    tax_name, _re.IGNORECASE)
        if co_owner_match and not n.decision_maker_name:
            co_raw = co_owner_match.group(1).strip().title()
            deceased_name_raw = n.owner_name or n.decedent_name or ""
            deceased_last = deceased_name_raw.strip().split()[-1] if deceased_name_raw else ""
            deceased_first = deceased_name_raw.strip().split()[0].upper() if deceased_name_raw else ""
            co_parts = co_raw.split()

            # If the co-owner IS the deceased (deceased listed 2nd on deed, e.g.
            # "MOORE, BILLY JAMES AND DONNA JEAN" where Donna is the decedent),
            # flip and use the primary owner (before AND) instead.
            co_first_upper = co_parts[0].upper() if co_parts else ""
            if deceased_first and co_first_upper and (
                deceased_first == co_first_upper
                or (len(deceased_first) >= 4 and len(co_first_upper) >= 4
                    and deceased_first[:4] == co_first_upper[:4])
            ):
                primary_m = _re.match(r"^(.+?)\s+(?:&|AND)\s+", tax_name, _re.IGNORECASE)
                if primary_m:
                    praw = primary_m.group(1).strip()
                    if "," in praw:
                        last_p, first_p = praw.split(",", 1)
                        praw = first_p.strip() + " " + last_p.strip()
                    co_raw = praw.title()
                    co_parts = co_raw.split()
                    logging.debug(
                        "  %s: deceased listed 2nd on deed — using primary owner '%s'",
                        deceased_name_raw, co_raw,
                    )

            # "CHELSI J" or "CHELSI" → no real last name; resolve to full name.
            # "CHELSI JOHNSON" (last name 3+ chars) → keep as-is.
            has_real_last = len(co_parts) >= 2 and len(co_parts[-1]) >= 3
            if not has_real_last:
                co_first = co_parts[0]
                # Search the obituary's survived_by text for "{co_first} LastName"
                obit_data = getattr(n, "_obit_data", {})
                obit_survived = obit_data.get("survived_by_raw", "") or ""
                stop_words = {"the", "and", "his", "her", "with", "who", "their",
                              "that", "this", "from", "was", "are", "for", "she"}
                full_match = _re.search(
                    r'\b' + _re.escape(co_first) + r'\s+([A-Z][a-z]{2,})\b',
                    obit_survived, _re.IGNORECASE,
                )
                if full_match and full_match.group(1).lower() not in stop_words:
                    co_raw = co_first + " " + full_match.group(1).title()
                elif deceased_last:
                    co_raw = co_first + " " + deceased_last.title()
            n.decision_maker_name = co_raw
            n.decision_maker_relationship = "spouse"
            n.dm_confidence = "high"
            n.dm_confidence_reason = "assessor_co_owner"
            logging.info("  %s -> DM (Assessor co-owner): %s", n.owner_name or n.decedent_name, co_raw)

        # Step 3b: spouse last-name fill + SUSPECT swap.
        # We now know the Assessor result, so we can make better decisions:
        #   corr=False  → spouse NOT on deed (likely remarried) → try child swap, no last-name fill
        #   corr=None   → sole owner (no co-owner to check)     → original spouse assumed, fill last name
        #   corr=True   → spouse confirmed on deed              → fill last name
        if n.decision_maker_relationship == "spouse":
            from tulsa_assessor import _dm_corroborates
            corr = _dm_corroborates(n.tax_owner_name or "", n.decision_maker_name)
            heir_result = getattr(n, "_heir_parse_result", {})
            all_heirs = heir_result.get("all_heirs") or []
            deceased_surname = (n.owner_name or n.decedent_name or "").strip().split()
            deceased_surname = deceased_surname[-1].upper() if deceased_surname else ""

            if corr is False:
                # Spouse not on deed — likely remarried. Prefer a same-surname child.
                swapped = False
                for heir in all_heirs:
                    heir_clean = _clean_dm_name_from_obit(heir)
                    if not heir_clean:
                        continue
                    heir_parts = heir_clean.strip().split()
                    if (len(heir_parts) >= 2
                            and deceased_surname
                            and heir_parts[-1].upper() == deceased_surname):
                        logging.info(
                            "  %s -> SUSPECT spouse '%s' swapped to child '%s' "
                            "(spouse not on Assessor deed, likely remarried)",
                            n.owner_name or n.decedent_name,
                            n.decision_maker_name, heir_clean,
                        )
                        n.decision_maker_name = heir_clean
                        n.decision_maker_relationship = "child"
                        n.dm_confidence = "medium"
                        n.dm_confidence_reason = "suspect_spouse_swap"
                        swapped = True
                        break
                if not swapped:
                    logging.info(
                        "  %s -> SUSPECT spouse '%s' — no same-surname child in all_heirs, "
                        "keeping spouse (no last-name fill — may be remarried)",
                        n.owner_name or n.decedent_name, n.decision_maker_name,
                    )
            else:
                # corr=True (on deed) or corr=None (sole owner) — original spouse, fill last name
                dm_parts = n.decision_maker_name.strip().split()
                if len(dm_parts) == 1 and deceased_surname and len(deceased_surname) > 2:
                    n.decision_maker_name = f"{dm_parts[0]} {deceased_surname.title()}"
                    logging.info(
                        "  %s -> spouse '%s' last name filled from deceased surname",
                        n.owner_name or n.decedent_name, n.decision_maker_name,
                    )

    return property_owners


_OBIT_JUNK_WORDS = frozenset({
    "of", "his", "her", "the", "a", "an", "their", "and", "or", "with",
    "by", "in", "on", "at", "to", "from", "as", "is", "was", "are", "were",
    "wife", "husband", "mother", "father", "son", "daughter", "child",
    "children", "sibling", "brother", "sister", "parent", "survivor",
    "survived", "also", "one", "two", "three", "four", "five",
})


def _clean_dm_name_from_obit(name: str) -> str:
    """Strip location/extra phrases from an obituary-parsed DM name.

    'Carisa of Collinsville'  -> 'Carisa'   (location phrase)
    'Tommy Goad and Michelle' -> 'Tommy Goad'  (joint DMs)
    'Rachel Tatro of Tulsa, OK' -> 'Rachel Tatro'
    'Debbie Denton of'        -> 'Debbie Denton'  (trailing junk word)
    'Terri Jean Hozhabri'     -> 'Terri Hozhabri'  (drop middle name, keep first+last)
    'of'  -> ''  (LLM hallucination — function word, not a name)
    """
    import re as _re
    if not name:
        return name
    # Strip " of [CityName]" and anything after
    name = _re.sub(r"\s+of\s+[A-Z][A-Za-z]+.*$", "", name).strip()
    # Strip " and ..." suffix (joint/multiple DMs — keep only first)
    name = _re.sub(r"\s+and\s+.*$", "", name, flags=_re.IGNORECASE).strip()
    # Strip trailing junk words ("Debbie Denton of" → "Debbie Denton")
    name = _re.sub(r"\s+\b(?:of|and|the|a|an|his|her)\b\s*$", "", name, flags=_re.IGNORECASE).strip()
    # Strip trailing comma/punctuation
    name = name.rstrip(",.;").strip()
    words = name.split()
    if not words:
        return ""
    # Expand CamelCase-fused tokens before further checks.
    # "JeanHozhabri" → ["Jean", "Hozhabri"]; skips Mc/Mac prefixes (McDonald, MacPherson).
    _MC_MAC = _re.compile(r"^(?:Mc|Mac)[A-Z]")
    expanded = []
    for w in words:
        parts = _re.findall(r"[A-Z][a-z]{2,}", w) if w and w[0].isupper() else []
        if len(parts) >= 2 and "".join(parts) == w and not _MC_MAC.match(w):
            expanded.extend(parts)
        else:
            expanded.append(w)
    words = expanded
    # Reject any name whose first word is a function/relation word — the LLM
    # extracted a phrase instead of a person's name ("of almost", "of 38 years")
    if words[0].lower() in _OBIT_JUNK_WORDS:
        return ""
    # Reject single tokens under 3 chars
    if len(words) == 1 and len(words[0]) <= 2:
        return ""
    # Normalize 3-word names to first + last (drop middle name).
    # "Terri Jean Hozhabri" → "Terri Hozhabri"; "Mary Louise Johnson" → "Mary Johnson".
    if len(words) == 3:
        name = f"{words[0]} {words[2]}"
    else:
        name = " ".join(words)
    return name


def _fill_spouse_lastname(result: dict, deceased_name: str) -> dict:
    """If a spouse was extracted with only a first name, append the deceased's last name.

    'Donna' + deceased 'Jay Crabb' -> 'Donna Crabb'
    Only applies when relationship == 'spouse' and dm_name is a single word.
    """
    if result.get("dm_relationship") != "spouse":
        return result
    dm = (result.get("dm_name") or "").strip()
    if not dm or len(dm.split()) >= 2:
        return result  # already has last name
    deceased_parts = deceased_name.strip().split()
    if not deceased_parts:
        return result
    deceased_last = deceased_parts[-1]
    if deceased_last.lower() in _OBIT_JUNK_WORDS or len(deceased_last) <= 2:
        return result
    result["dm_name"] = f"{dm} {deceased_last}"
    return result


def _parse_heirs_from_obituary(survived_by: str, deceased_name: str) -> dict:
    """Extract the best decision maker from 'survived by' text.

    Returns dict with dm_name, dm_relationship, confidence.
    Uses regex for now; LLM parsing available when ANTHROPIC_API_KEY is set.
    """
    import re as _re

    result = {"dm_name": "", "dm_relationship": "", "confidence": ""}

    if not survived_by:
        return result

    text = survived_by

    # Try LLM parsing first if available
    if config.ANTHROPIC_API_KEY and config.ANTHROPIC_API_KEY != "sk-ant-api03-your-key-here":
        llm_result = _llm_parse_heirs(text, deceased_name)
        if llm_result:
            llm_result["dm_name"] = _clean_dm_name_from_obit(llm_result.get("dm_name", ""))
            # If LLM chose a spouse (first-name-only) but there's a full-name child
            # with the deceased's last name in all_heirs, prefer that child.
            # Guards against in-laws: Bryan (Crabb) has a DIFFERENT last name from Jay Crabb,
            # so he won't displace Donna (spouse). But a "Moore, William" child would beat Maurice.
            if llm_result.get("dm_relationship") == "spouse":
                all_heirs = llm_result.get("all_heirs") or []
                dm_parts = (llm_result.get("dm_name") or "").strip().split()
                deceased_surname = deceased_name.strip().split()[-1].upper() if deceased_name.strip() else ""
                for heir in all_heirs:
                    heir_clean = _clean_dm_name_from_obit(heir)
                    if not heir_clean:
                        continue
                    heir_parts = heir_clean.strip().split()
                    heir_surname = heir_parts[-1].upper() if heir_parts else ""
                    # Full-name child sharing deceased's surname beats a spouse with no last name
                    if (len(heir_parts) >= 2
                            and len(dm_parts) < 2
                            and deceased_surname
                            and heir_surname == deceased_surname):
                        llm_result["dm_name"] = heir_clean
                        llm_result["dm_relationship"] = "child"
                        llm_result["confidence"] = "medium"
                        break
            return llm_result

    # Regex fallback: look for spouse first, then children
    # "his wife, Sandra" / "her beloved wife, Donna" / "her husband, John"
    # Limit to 0-2 words between pronoun and wife/husband — prevents matching
    # "his children Nicole Hooper and husband James" where James is a son-in-law.
    # Require "his/her" pronoun — the bare "husband/wife" pattern caused false
    # positives on "Nicole Hooper and husband James" (son-in-law in children list).
    spouse_patterns = [
        _re.compile(r"(?:his|her)\s+(?:\w+\s+){0,2}(?:wife|husband|spouse),?\s+([A-Z][a-z]+(?:\s+[A-Z][a-z]+)*)", _re.IGNORECASE),
    ]
    for pat in spouse_patterns:
        m = pat.search(text)
        if m:
            result["dm_name"] = _clean_dm_name_from_obit(m.group(1).strip())
            result["dm_relationship"] = "spouse"
            result["confidence"] = "high"
            return result

    # Children: "his daughter Rachel Tatro" / "her son Michael"
    child_patterns = [
        _re.compile(r"(?:his|her)\s+(?:daughter|son),?\s+([A-Z][a-z]+(?:\s+[A-Z][a-z]+)*)", _re.IGNORECASE),
        _re.compile(r"(?:children|sons|daughters),?\s+([A-Z][a-z]+(?:\s+[A-Z][a-z]+)*)", _re.IGNORECASE),
    ]
    for pat in child_patterns:
        m = pat.search(text)
        if m:
            result["dm_name"] = _clean_dm_name_from_obit(m.group(1).strip())
            result["dm_relationship"] = "child"
            result["confidence"] = "medium"
            return result

    # Sibling: "his sister Teresa" / "her brother Dean"
    sibling_patterns = [
        _re.compile(r"(?:his|her)\s+(?:sister|brother),?\s+([A-Z][a-z]+(?:\s+[A-Z][a-z]+)*)", _re.IGNORECASE),
    ]
    for pat in sibling_patterns:
        m = pat.search(text)
        if m:
            result["dm_name"] = _clean_dm_name_from_obit(m.group(1).strip())
            result["dm_relationship"] = "sibling"
            result["confidence"] = "low"
            return result

    # Parents: "his parents, Charles Leroy Martin and Ella Darlene Martin"
    parent_patterns = [
        _re.compile(r"(?:his|her)\s+parents?,?\s+([A-Z][a-z]+(?:\s+[A-Z][a-z]+)*)", _re.IGNORECASE),
    ]
    for pat in parent_patterns:
        m = pat.search(text)
        if m:
            result["dm_name"] = _clean_dm_name_from_obit(m.group(1).strip())
            result["dm_relationship"] = "parent"
            result["confidence"] = "low"
            return result

    return result


def _llm_parse_heirs(survived_by_text: str, deceased_name: str) -> Optional[dict]:
    """Use Claude Haiku to parse structured heir data from obituary text."""
    try:
        import anthropic
        client = anthropic.Anthropic(api_key=config.ANTHROPIC_API_KEY)

        prompt = (
            "From this obituary excerpt, identify the best person to contact about "
            "selling the deceased's property. Priority: spouse > adult child > sibling > parent.\n\n"
            "Deceased: %s\n\n"
            "Obituary 'survived by' text: %s\n\n"
            "Rules:\n"
            "- dm_name MUST be an actual person's name (first name or full name) literally present in the text.\n"
            "- Do NOT return generic words like 'wife', 'husband', 'of', 'his', 'her', 'children', etc.\n"
            "- Only use relationship 'spouse' if the text explicitly names a surviving husband or wife.\n"
            "- If the deceased's spouse is also mentioned as deceased (e.g. 'preceded by his husband'), "
            "do not list them as a survivor — list the children instead.\n"
            "- If you cannot find a clear name, return empty string for dm_name.\n"
            "- PRIORITY ORDER: adult child with full name (First Last) who shares the deceased's surname > "
            "spouse > adult child with only first name > sibling > parent.\n"
            "- IMPORTANT: When the text says 'X and her husband, Y', 'X and his wife, Y', or "
            "'X and husband Y' or 'X and wife Y' where X is already identified as a child of the "
            "deceased, Y is a son-in-law or daughter-in-law — do NOT list Y as the deceased's spouse or DM.\n"
            "- Example: 'his children Nicole Hooper and husband James' → Nicole Hooper is the child; "
            "James is Nicole's husband (son-in-law). The deceased has NO surviving spouse listed here.\n"
            "- Exclude sons-in-law and daughters-in-law entirely.\n\n"
            "Respond with ONLY a JSON object (no markdown):\n"
            '{"dm_name": "First Last", "dm_relationship": "spouse|child|sibling|parent", '
            '"confidence": "high|medium|low", "all_heirs": ["Name1", "Name2"]}'
        ) % (deceased_name, survived_by_text[:1000])

        resp = client.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=200,
            messages=[{"role": "user", "content": prompt}],
        )
        import json
        text = resp.content[0].text.strip()
        return json.loads(text)
    except Exception as e:
        logging.debug("LLM heir parse failed: %s", e)
        return None


def _run_manage_presets(args) -> None:
    """Run the DataSift filter preset management workflow."""
    from datasift_uploader import run_manage_presets_workflow

    discover = getattr(args, "discover", False)
    add_sold = getattr(args, "add_sold_exclusion", False)
    create_seq = getattr(args, "create_sold_sequence", False)

    # Default to discover if no flags specified
    if not (discover or add_sold or create_seq):
        discover = True

    preset_folders = None
    if getattr(args, "preset_folders", None):
        preset_folders = [f.strip() for f in args.preset_folders.split(",")]

    result = asyncio.run(run_manage_presets_workflow(
        discover=discover,
        add_sold_exclusion=add_sold,
        create_sequence=create_seq,
        preset_folders=preset_folders,
    ))

    if result.get("success"):
        logging.info("Manage presets: %s", result.get("message", "OK"))
        if result.get("discovery"):
            disc = result["discovery"]
            for folder, presets in disc.get("preset_folders", {}).items():
                logging.info("  Folder '%s': %s", folder, presets)
            logging.info("  Sequences: %s", disc.get("sequences", []))
        if result.get("presets"):
            p = result["presets"]
            logging.info("  Updated: %s", p.get("updated", []))
            logging.info("  Failed: %s", p.get("failed", []))
        if result.get("sequence"):
            logging.info("  Sequence: %s", result["sequence"].get("message"))
    else:
        logging.error("Manage presets failed: %s", result.get("message"))
        sys.exit(1)


def _run_manage_list(args) -> None:
    """Trigger enrichment and/or skip trace on an existing DataSift list.

    Disabled as of 2026-08-14. enrich_records()/skip_trace_records() are now
    scoped by reading the exact records out of a source CSV and verifying
    each one individually before selecting it — see the removal note above
    _select_single_verified_record() in datasift_uploader.py for why (two
    live incidents where a list-name-only filter silently failed to narrow
    scope and a bulk action selected dozens of unrelated existing records).
    This mode has no source CSV to verify against, so there's no safe way to
    scope it the same way. Re-run the original upload instead, or ask for a
    CSV-based version of this mode if re-triggering enrich/skip-trace on an
    existing list without the original file is something you need often.
    """
    logging.error(
        "manage-list mode is disabled — it relied on the now-removed "
        "list-filter-then-select-all pattern, which caused two incidents on "
        "2026-08-13/14 where automation acted on far more records than "
        "intended. There is no CSV to safely scope this mode by. Re-run the "
        "original CSV upload instead."
    )
    sys.exit(1)


def _run_manage_sold(args) -> None:
    """Run the SiftMap sold properties management workflow."""
    from datasift_uploader import run_manage_sold_workflow

    # Parse counties if provided, otherwise use default (Knox, Blount)
    counties = None
    if args.counties and args.counties.lower() != "all":
        counties = [c.strip().title() for c in args.counties.split(",")]

    result = asyncio.run(run_manage_sold_workflow(
        counties=counties,
        months_back=getattr(args, "months_back", 1),
        min_sale_price=getattr(args, "min_sale_price", 1000),
        sold_tag_date=getattr(args, "sold_tag_date", None),
    ))

    if result.get("success"):
        logging.info("Manage sold: %s", result.get("message", "OK"))
        logging.info("  Counties: %s", ", ".join(result.get("counties_processed", [])))
        logging.info("  Total records: %d", result.get("total_records", 0))
    else:
        logging.error("Manage sold failed: %s", result.get("message"))
        sys.exit(1)


def cli_main() -> None:
    """Run as standalone CLI."""
    parser = argparse.ArgumentParser(
        description="SiftStack — full-stack REI operations platform"
    )
    parser.add_argument(
        "mode",
        choices=[
            "daily", "historical", "list-searches", "pdf-import", "photo-import", "dropbox-watch",
            "csv-import", "phone-validate", "manage-sold", "manage-presets", "manage-list",
            "daily-obits", "skip-trace",
            # New analysis & workflow modes
            "comp", "rehab", "analyze-deal", "market-analysis", "buyer-prospect",
            "deep-prospect", "lead-manage", "setup-sequences", "niche-sequential",
            "playbook",
        ],
        help=(
            "daily/historical = scrape notices; list-searches = dump the live saved-search "
            "dropdown labels; pdf-import/photo-import = import from files; "
            "dropbox-watch = poll Dropbox; csv-import = re-enrich CSV; "
            "phone-validate = Trestle scoring; manage-sold/manage-presets = DataSift ops; "
            "skip-trace = THE DataSift pipeline (dry run unless --commit): "
            "resolve -> Tracerfy -> DataSift -> Trestle -> phone tags -> board; "
            "add --create to build the records from a raw property template first; "
            "comp = comparable sales ARV; rehab = rehab cost estimate; "
            "analyze-deal = full deal analysis; market-analysis = zip code scoring; "
            "buyer-prospect = cash buyer lists; deep-prospect = 4-level research; "
            "lead-manage = 4 Pillars qualification; setup-sequences = CRM automation; "
            "niche-sequential = marketing cycle; playbook = SOP generator"
        ),
    )
    parser.add_argument(
        "--counties",
        type=str,
        default=None,
        help='Comma-separated counties to scrape (e.g. "Knox,Blount" or "all")',
    )
    parser.add_argument(
        "--types",
        type=str,
        default=None,
        help='Comma-separated notice types (e.g. "foreclosure,probate" or "all")',
    )
    parser.add_argument(
        "--split",
        action="store_true",
        help="Output separate CSV files per notice type",
    )
    parser.add_argument(
        "--since",
        type=str,
        default=None,
        help="Override date cutoff (YYYY-MM-DD). Overrides daily/historical mode logic.",
    )
    parser.add_argument(
        "--force-tax-refresh",
        action="store_true",
        help="Ignore cached tax-delinquent scan and do a full re-scan from oktaxrolls.com",
    )
    parser.add_argument(
        "--max-notices",
        type=int,
        default=0,
        help="Stop after scraping this many notices (0 = no limit)",
    )
    parser.add_argument(
        "--no-proxy",
        action="store_true",
        help=(
            "Scrape from this machine's own IP. Only works from an IP the site "
            "allows; most get 'not permitted to view public notices'."
        ),
    )
    parser.add_argument(
        "--verbose", "-v",
        action="store_true",
        help="Enable debug logging",
    )

    # PDF import arguments
    parser.add_argument(
        "--pdf-path",
        type=str,
        default=None,
        help="Path to scanned tax sale PDF (required for pdf-import mode)",
    )
    parser.add_argument(
        "--pdf-county",
        type=str,
        default=None,
        help='County name for PDF import, e.g. "Knox" (required for pdf-import mode)',
    )
    parser.add_argument(
        "--pdf-date",
        type=str,
        default=None,
        help="Date for PDF records (YYYY-MM-DD). Defaults to today.",
    )
    parser.add_argument(
        "--regex-only",
        action="store_true",
        help="Skip LLM parsing and use regex only (pdf-import mode)",
    )
    # Photo import arguments
    parser.add_argument(
        "--folder",
        type=str,
        default=None,
        help="Path to folder of phone photos (required for photo-import mode)",
    )
    parser.add_argument(
        "--photo-county",
        type=str,
        default=None,
        dest="photo_county",
        help='County name for photo import, e.g. "Knox" (required for photo-import mode)',
    )
    parser.add_argument(
        "--photo-type",
        type=str,
        default=None,
        dest="photo_type",
        help='Notice type for photo import, e.g. "eviction" (required for photo-import mode)',
    )
    parser.add_argument(
        "--photo-date",
        type=str,
        default=None,
        help="Date for photo records (YYYY-MM-DD). Defaults to today.",
    )
    parser.add_argument(
        "--no-perspective-correct",
        action="store_true",
        dest="no_perspective_correct",
        help="Skip perspective correction in photo preprocessing (photo-import mode)",
    )
    # Dropbox watcher arguments
    parser.add_argument(
        "--poll-interval",
        type=int,
        default=None,
        dest="poll_interval",
        help="Seconds between Dropbox polls (default: 900 = 15 min)",
    )
    parser.add_argument(
        "--max-polls",
        type=int,
        default=None,
        dest="max_polls",
        help="Maximum number of poll cycles (default: infinite)",
    )
    parser.add_argument(
        "--no-delete",
        action="store_true",
        dest="no_delete",
        help="Don't delete photos from Dropbox after processing",
    )
    # CSV import arguments
    parser.add_argument(
        "--csv-path",
        type=str,
        default=None,
        help="Path to existing CSV file to re-enrich (required for csv-import mode)",
    )
    # skip-trace mode: single-record targeting + the spend gate
    parser.add_argument(
        "--street", type=str, default=None,
        help="skip-trace: property street for a single record (alternative to --csv-path)",
    )
    parser.add_argument(
        "--first", type=str, default=None,
        help="skip-trace: owner first name (optional; falls back to the CRM record)",
    )
    parser.add_argument(
        "--last", type=str, default=None,
        help="skip-trace: owner last name (optional; falls back to the CRM record)",
    )
    parser.add_argument(
        "--commit", action="store_true",
        help=("skip-trace: actually run it. WITHOUT this the run is a DRY RUN and "
              "bills nothing. Spends real money: Tracerfy ~$0.02/record, DataSift "
              "~$0.12/owner, Trestle ~$0.015/number."),
    )
    parser.add_argument(
        "--allow-retrace", action="store_true",
        help=("skip-trace: trace a record even though it has ALREADY been traced "
              "(tag 'Tracerfy Skipped' or DataSift skiptraced). Off by default: a "
              "repeat bills twice and stamps 'Pre-existing' beside every number's "
              "true source tag, permanently."),
    )
    parser.add_argument(
        "--spread-answers", default=None, metavar="TEXT",
        help=("skip-trace --create --commit, foreclosure: your answers to the "
              "numbered value-spread list, e.g. \"keep 1,3,4 drop 2,5\". keep = "
              "traced with the batch; drop = that record is deleted from the CRM "
              "(only if it is provably the one this batch created). Nothing in "
              "the batch is traced until every listed record is answered."),
    )
    parser.add_argument(
        "--backfill", action="store_true",
        help=("skip-trace --create, foreclosure: this batch is a BACKFILL of old "
              "filings. Adds the Tulsa Assessor ownership check before anything "
              "is created: a row is held for review when the owner of record is "
              "not on the petition, a deed was recorded since the filing date "
              "(e.g. sheriff's deed), or the parcel cannot be pinned down. Free. "
              "Not used on daily (recent) runs."),
    )
    parser.add_argument(
        "--recreate", action="store_true",
        help=("skip-trace --create: create every row again even if an earlier "
              "--create already made it (re-posts its notes and Message Board). "
              "Off by default: a re-run skips those rows and goes straight to "
              "the trace."),
    )
    parser.add_argument(
        "--create", action="store_true",
        help=("skip-trace: build the CRM records from --csv-path first (raw "
              "property template .xlsx/.csv), then trace and score them. "
              "Creation, petition notes, custom fields, lists and API "
              "enrichment are all unmetered and run even without --commit; "
              "every billed step still waits for --commit. Replaces the "
              "retired skip-and-score-upload mode."),
    )
    parser.add_argument(
        "--csv-county",
        type=str,
        default=None,
        help='County name for CSV import, e.g. "Knox" (sets county for records missing it)',
    )

    parser.add_argument(
        "--skip-smarty",
        action="store_true",
        help="Skip Smarty address standardization",
    )
    parser.add_argument(
        "--skip-zillow",
        action="store_true",
        help="Skip Zillow property enrichment",
    )
    parser.add_argument(
        "--skip-tax",
        action="store_true",
        help="Skip tax delinquency enrichment",
    )
    parser.add_argument(
        "--skip-obituary",
        action="store_true",
        help="Skip obituary search for deceased owner detection",
    )
    parser.add_argument(
        "--skip-ancestry",
        action="store_true",
        help="Skip Ancestry.com lookup (SSDI + obituary collection)",
    )
    parser.add_argument(
        "--skip-geocode",
        action="store_true",
        help="Skip reverse geocode retry for failed Smarty lookups",
    )
    parser.add_argument(
        "--skip-dm-address",
        action="store_true",
        help="Skip decision-maker mailing address lookup",
    )
    parser.add_argument(
        "--skip-heir-verification",
        action="store_true",
        help="Skip heir alive/dead verification loop (still runs obituary search)",
    )
    parser.add_argument(
        "--max-heir-depth",
        type=int,
        default=2,
        help="Max recursion depth for heir verification (default: 2)",
    )
    parser.add_argument(
        "--tracerfy-tier1",
        action="store_true",
        help="Use Tracerfy as primary DM address lookup ($0.02/record)",
    )
    parser.add_argument(
        "--deep-heirs",
        action="store_true",
        help="Resolve deceased-owner heirs via Enformion Person Search (grounded "
             "relatives graph, ~$0.35/match) instead of obituary survivor parsing",
    )
    parser.add_argument(
        "--skip-tracerfy",
        action="store_true",
        help="Skip Tracerfy batch skip trace (phones + emails) before DataSift upload",
    )
    parser.add_argument(
        "--headed",
        action="store_true",
        help="Run browsers in headed (visible) mode — lets you watch every click",
    )
    parser.add_argument(
        "--rescrape",
        action="store_true",
        help="daily-obits: clear today's seen-file entries and re-process all obituaries from today",
    )
    parser.add_argument(
        "--skip-acclaim",
        action="store_true",
        help="Skip Acclaim (Tulsa County Clerk) scraper — use for daily OSCN-only runs",
    )
    parser.add_argument(
        "--acclaim-only",
        action="store_true",
        help="Run Acclaim scraper only — skips OSCN, Tulsa World, and tax scraper",
    )
    parser.add_argument(
        "--llm-backend",
        choices=["anthropic", "ollama", "openrouter"],
        default=os.getenv("LLM_BACKEND", "anthropic"),
        help="LLM backend: 'anthropic' (Claude Haiku, paid) or 'ollama' (local, free)",
    )
    parser.add_argument(
        "--research-entities",
        action="store_true",
        help="Research entity-owned properties to find the person behind LLCs/Corps (web search + LLM)",
    )
    # Buy box / filter toggles — control which property types pass through
    parser.add_argument(
        "--include-vacant",
        action="store_true",
        help="Keep vacant land parcels (default: filtered out). Use if your buy box includes land deals.",
    )
    parser.add_argument(
        "--include-commercial",
        action="store_true",
        help="Keep commercial properties (default: filtered out). Use if your buy box includes commercial.",
    )
    parser.add_argument(
        "--include-entities",
        action="store_true",
        help="Keep entity-owned records (LLC, Corp, etc.) without filtering. Default: removed unless --research-entities finds a person.",
    )
    parser.add_argument(
        "--upload-datasift",
        action="store_true",
        help="Upload results to DataSift.ai via Playwright (requires DATASIFT_EMAIL/PASSWORD)",
    )
    parser.add_argument(
        "--csv-only",
        action="store_true",
        help=(
            "With --upload-datasift: generate the DataSift-ready CSV(s) but skip the "
            "automated Playwright upload step. Use while doing manual uploads."
        ),
    )
    parser.add_argument(
        "--datasift-update-list",
        metavar="LIST_NAME",
        default=None,
        help=(
            "Use DataSift 'Update Data' mode to update an existing list rather than "
            "creating a new one. Provide the exact list name, e.g. 'SiftStack 2026-06-12'. "
            "Prevents duplicate records when re-uploading with fixes."
        ),
    )
    parser.add_argument(
        "--no-enrich",
        action="store_true",
        help="Skip DataSift property enrichment after upload",
    )
    parser.add_argument(
        "--no-skip-trace",
        action="store_true",
        help="Skip DataSift skip trace after upload",
    )
    parser.add_argument(
        "--notify-slack",
        action="store_true",
        help="Send run summary to Slack/Discord webhook (requires SLACK_WEBHOOK_URL)",
    )
    parser.add_argument(
        "--audit-records",
        action="store_true",
        help="Audit DataSift for incomplete records (future: daily check via Playwright)",
    )

    # Phone validation arguments
    parser.add_argument(
        "--list-name",
        type=str,
        default=None,
        help="DataSift list name to export phones from (phone-validate mode)",
    )
    parser.add_argument(
        "--preset-folder",
        type=str,
        default=None,
        help="DataSift preset folder to export phones from (phone-validate mode)",
    )
    parser.add_argument(
        "--all-records",
        action="store_true",
        help="Export all DataSift records for phone validation (phone-validate mode)",
    )

    # skip-trace --create arguments
    parser.add_argument(
        "--notice-type",
        type=str,
        default="foreclosure",
        help="Notice type for the batch, e.g. foreclosure, probate (skip-trace --create, default: foreclosure)",
    )
    parser.add_argument(
        "--county",
        type=str,
        default="",
        help="County to tag/set on the batch (skip-trace --create)",
    )
    parser.add_argument(
        "--trial-tag",
        type=str,
        default=None,
        help='Tag/note marking this as a test batch, e.g. "Pipeline_Trial_2026-08-14" '
             "(skip-trace --create). Omit for real production runs.",
    )
    parser.add_argument(
        "--yes",
        action="store_true",
        help="Accepted for backwards compatibility; no longer gates anything. "
             "The >12-phones-per-record confirmation it used to bypass is now a "
             "logged OUTLIER warning, because skip-trace is dry-run by default "
             "and --commit is the real spend gate.",
    )
    parser.add_argument(
        "--estimate",
        action="store_true",
        help="Show phone validation cost estimate only, no API calls (phone-validate mode)",
    )
    parser.add_argument(
        "--no-upload",
        action="store_true",
        help="Skip uploading phone tags back to DataSift (phone-validate mode)",
    )
    parser.add_argument(
        "--custom-tiers",
        type=str,
        default=None,
        help='JSON custom tier boundaries, e.g. \'{"Hot": [80,100], "Cold": [0,79]}\' (phone-validate mode)',
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=10,
        help="Concurrent Trestle API requests per batch (phone-validate mode, default: 10)",
    )
    parser.add_argument(
        "--add-litigator",
        dest="add_litigator",
        action="store_true",
        default=True,
        help="Include litigator risk check in phone validation (phone-validate mode, default: on)",
    )
    parser.add_argument(
        "--no-litigator",
        dest="add_litigator",
        action="store_false",
        help="Skip the litigator risk check (phone-validate mode)",
    )
    parser.add_argument(
        "--run-csv",
        type=str,
        default=None,
        help="Path to current run's output CSV — filters phone tags to only this run's records (phone-validate mode)",
    )

    # Daily-obits arguments
    parser.add_argument(
        "--obit-pages",
        type=int,
        default=3,
        help="Max Echovita listing pages to scrape (20 obits/page, default: 3)",
    )
    parser.add_argument(
        "--obit-days",
        type=int,
        default=7,
        help="Only include obituaries with DOD within this many days (default: 7)",
    )
    parser.add_argument(
        "--obit-min-days",
        type=int,
        default=0,
        help="Skip obituaries newer than this many days (default: 0 = no minimum). "
             "Use 7 to skip fresh stubs and target 7-14 day window with better heir data.",
    )

    # Manage sold arguments
    parser.add_argument(
        "--months-back",
        type=int,
        default=1,
        help="Months of sales to pull from SiftMap (manage-sold mode, default: 1)",
    )
    parser.add_argument(
        "--min-sale-price",
        type=int,
        default=1000,
        help="Min sale price to exclude deed transfers (manage-sold mode, default: 1000)",
    )
    parser.add_argument(
        "--sold-tag-date",
        type=str,
        default=None,
        help="Tag date in YYYY-MM format (manage-sold mode, default: current month)",
    )

    # Manage presets arguments
    parser.add_argument(
        "--discover",
        action="store_true",
        help="Discover and list all preset folders, presets, and sequences (manage-presets mode)",
    )
    parser.add_argument(
        "--add-sold-exclusion",
        action="store_true",
        help="Update existing presets to exclude Sold status/tag (manage-presets mode)",
    )
    parser.add_argument(
        "--create-sold-sequence",
        action="store_true",
        help="Create Sold Property Cleanup sequence (manage-presets mode)",
    )
    parser.add_argument(
        "--preset-folders",
        type=str,
        default=None,
        help='Comma-separated preset folder names to target (manage-presets mode, default: all)',
    )

    # ── New analysis & workflow mode arguments ────────────────────────
    # Comp analysis
    parser.add_argument("--address", type=str, default=None,
                        help="Property address (comp/rehab/analyze-deal modes)")
    parser.add_argument("--city", type=str, default=None,
                        help="Property city (comp/rehab/analyze-deal modes)")
    parser.add_argument("--zip-code", type=str, default=None,
                        help="Property ZIP code (comp/rehab/analyze-deal modes)")
    parser.add_argument("--radius", type=float, default=0.5,
                        help="Comp search radius in miles (comp mode, default: 0.5)")
    parser.add_argument("--months", type=int, default=6,
                        help="Comp lookback months (comp mode, default: 6)")

    # Rehab estimation
    parser.add_argument("--tier", type=int, default=2, choices=[1, 2, 3, 4],
                        help="Finish tier 1-4 (rehab mode, default: 2)")
    parser.add_argument("--scope", type=str, default="full", choices=["full", "wholetail"],
                        help="Rehab scope (rehab mode, default: full)")
    parser.add_argument("--region", type=str, default="knoxville",
                        help="Regional pricing (rehab mode, default: knoxville)")
    parser.add_argument("--sqft", type=int, default=0,
                        help="Property sqft override (rehab mode)")
    parser.add_argument("--bedrooms", type=int, default=0,
                        help="Bedrooms override (rehab mode)")
    parser.add_argument("--bathrooms", type=float, default=0,
                        help="Bathrooms override (rehab mode)")

    # Deal analysis
    parser.add_argument("--purchase-price", type=float, default=0,
                        help="Purchase price (analyze-deal mode, default: auto-calculate MAO)")
    parser.add_argument("--rehab-tier", type=int, default=2, choices=[1, 2, 3, 4],
                        help="Rehab tier for deal analysis (default: 2)")
    parser.add_argument("--exit-strategy", type=str, default="flip",
                        choices=["flip", "wholesale", "hold"],
                        help="Exit strategy (analyze-deal mode, default: flip)")

    # Market analysis
    parser.add_argument("--zip-codes", type=str, default=None,
                        help="Comma-separated ZIP codes to analyze (market-analysis mode)")
    parser.add_argument("--monthly-budget", type=float, default=5000,
                        help="Monthly marketing budget for allocation (market-analysis mode)")

    # Buyer prospecting
    parser.add_argument("--min-transactions", type=int, default=2,
                        help="Min transactions to qualify as investor (buyer-prospect mode)")

    # Deep prospecting
    parser.add_argument("--depth", type=int, default=3, choices=[1, 2, 3, 4],
                        help="Research depth level 1-4 (deep-prospect mode, default: 3)")

    # Lead management
    parser.add_argument("--lead-action", type=str, default="qualify",
                        choices=["qualify", "report"],
                        help="Lead management action (lead-manage mode)")

    # Sequence setup
    parser.add_argument("--seq-folder", type=str, default="all",
                        choices=["lead-management", "acquisitions", "transactions",
                                 "deep-prospecting", "default", "all"],
                        help="Sequence folder to create (setup-sequences mode)")
    parser.add_argument("--dry-run", action="store_true",
                        help="Preview changes without creating (setup-sequences/niche-sequential)")

    # Niche sequential
    parser.add_argument("--channel", type=str, default="sms",
                        choices=["sms", "call", "mail", "dp"],
                        help="Marketing channel (niche-sequential mode)")
    parser.add_argument("--day", type=int, default=1, choices=[1, 2, 3],
                        help="Cycle day 1-3 (niche-sequential mode)")
    parser.add_argument("--ns-action", type=str, default="execute",
                        choices=["execute", "setup-presets", "status"],
                        help="Niche sequential action (niche-sequential mode)")

    # Playbook
    parser.add_argument("--blueprint", type=str, default="wholesale",
                        choices=["wholesale", "flip", "hold", "hybrid"],
                        help="Investment blueprint (playbook mode)")
    parser.add_argument("--market", type=str, default="knoxville",
                        help="Target market (playbook mode)")
    parser.add_argument("--team-size", type=int, default=1,
                        help="Team size 1/2/5 (playbook mode)")

    args = parser.parse_args()

    # Apply LLM backend override from CLI flag
    if hasattr(args, "llm_backend") and args.llm_backend:
        import config as cfg
        cfg.LLM_BACKEND = args.llm_backend
        if args.llm_backend == "ollama":
            logging.info("LLM backend: Ollama (%s)", cfg.OLLAMA_MODEL)
        elif args.llm_backend == "openrouter":
            logging.info("LLM backend: OpenRouter (%s)", cfg.OPENROUTER_MODEL)

    setup_logging(args.verbose)

    # ── Early search filtering (needed by preflight) ─────────────────
    # For scrape modes, filter searches now so preflight can scope its
    # credential checks to the sources actually in use this run.
    _early_counties = None
    _early_types = None
    if args.mode in {"daily", "historical"}:
        if args.counties and args.counties.lower() != "all":
            _early_counties = [c.strip() for c in args.counties.split(",")]
        if args.types and args.types.lower() != "all":
            _early_types = [t.strip() for t in args.types.split(",")]
    _preflight_searches = _filter_searches(_early_counties, _early_types) or None
    if getattr(args, "acclaim_only", False) and _preflight_searches:
        _preflight_searches = [s for s in _preflight_searches if s.source == "acclaimed"] or None

    # ── Preflight health checks ──────────────────────────────────────
    preflight_failures = _preflight_check(args.mode, _preflight_searches)
    if preflight_failures:
        for f in preflight_failures:
            logging.error("Preflight FAILED: %s", f)
        # Send Slack alert so unattended runs are visible
        try:
            from slack_notifier import notify_preflight_failure
            notify_preflight_failure(preflight_failures)
        except Exception:
            pass  # Don't fail on notification failure
        sys.exit(1)
    logging.info("Preflight checks passed")

    # ── Saved-search discovery ────────────────────────────────────────
    # SAVED_SEARCHES labels must match the site's dropdown exactly; a typo
    # scrapes zero notices and looks like an empty day. Verify, never guess.
    if args.mode == "list-searches":
        from proxy_resolver import describe as describe_proxy, resolve_proxy_url
        from scraper import list_saved_searches
        proxy_url = None if args.no_proxy else resolve_proxy_url()
        logging.info("Egress: %s", "DIRECT (--no-proxy)" if args.no_proxy else describe_proxy())
        labels = asyncio.run(list_saved_searches(proxy_url=proxy_url))
        if not labels:
            print("No saved searches found (login failed or dropdown missing).")
            sys.exit(1)
        configured = {s.saved_search_name for s in config.SAVED_SEARCHES}
        print(f"\n{len(labels)} saved search(es) on tnpublicnotice.com:\n")
        for label in labels:
            mark = "[configured]" if label in configured else "[ not used  ]"
            print(f"  {mark}  {label}")
        missing = sorted(configured - set(labels))
        if missing:
            print("\nCONFIGURED BUT NOT ON THE SITE (these scrape nothing):")
            for name in missing:
                print(f"  !!  {name}")
            sys.exit(1)
        print()
        return

    # ── New analysis & workflow modes ─────────────────────────────────

    if args.mode == "comp":
        if not args.address:
            print("ERROR: --address is required for comp mode")
            return
        from comp_analyzer import run_comp_analysis
        result = run_comp_analysis(
            address=args.address, city=args.city or "", zip_code=args.zip_code or "",
            radius=args.radius, months=args.months,
        )
        if "error" in result:
            logger.error("Comp analysis failed: %s", result["error"])
        else:
            print(f"Comp report: {result['report_path']}")
            arv = result["arv"]
            print(f"ARV: ${arv.arv_low:,.0f} (low) / ${arv.arv_mid:,.0f} (mid) / ${arv.arv_high:,.0f} (high)")
            print(f"Confidence: {arv.confidence} — {arv.confidence_reason}")
        return

    if args.mode == "rehab":
        if not args.address:
            print("ERROR: --address is required for rehab mode")
            return
        from rehab_estimator import run_rehab_estimate
        result = run_rehab_estimate(
            address=args.address, sqft=args.sqft, bedrooms=args.bedrooms or 3,
            bathrooms=args.bathrooms or 2.0, tier=args.tier, scope=args.scope,
            region=args.region,
        )
        full = result["full_estimate"]
        wt = result["wholetail_estimate"]
        print(f"Rehab report: {result['report_path']}")
        print(f"Full rehab: ${full.grand_total:,.0f} ({full.total_weeks:.0f} weeks)")
        print(f"Wholetail:  ${wt.grand_total:,.0f} ({wt.total_weeks:.0f} weeks)")
        return

    if args.mode == "analyze-deal":
        if not args.address:
            print("ERROR: --address is required for analyze-deal mode")
            return
        from deal_analyzer import run_deal_analysis
        result = run_deal_analysis(
            address=args.address, city=args.city or "", zip_code=args.zip_code or "",
            purchase_price=args.purchase_price, rehab_tier=args.rehab_tier,
            exit_strategy=args.exit_strategy, region=args.region,
            radius=args.radius, months=args.months,
        )
        if "error" in result:
            logger.error("Deal analysis failed: %s", result["error"])
        else:
            pkg = result["package"]
            print(f"Deal report: {result['report_path']}")
            print(f"Recommendation: {pkg.recommendation}")
            print(f"ARV: ${pkg.arv.arv_mid:,.0f} | Rehab: ${pkg.rehab_full.grand_total:,.0f}")
            print(f"Flip MAO: ${pkg.mao.flip_mao:,.0f} | Profit: ${pkg.flip.net_profit:,.0f} ({pkg.flip.roi_pct:.0f}% ROI)")
        return

    if args.mode == "market-analysis":
        from market_analyzer import run_market_analysis
        counties = args.counties.split(",") if args.counties else None
        zip_codes = args.zip_codes.split(",") if args.zip_codes else None
        result = run_market_analysis(
            counties=counties, zip_codes=zip_codes,
            monthly_budget=args.monthly_budget,
        )
        if "error" in result:
            logger.error("Market analysis failed: %s", result["error"])
        else:
            report = result["report"]
            print(f"Market report: {result['report_path']}")
            print(f"Analyzed {report.total_zips} zips, {report.total_notices} total notices")
            if report.top_zips:
                top = report.top_zips[0]
                print(f"Top zip: {top.zip_code} (score {top.score:.1f}, grade {top.grade})")
        return

    if args.mode == "buyer-prospect":
        from buyer_prospector import run_buyer_prospecting
        counties = args.counties.split(",") if args.counties else None
        result = run_buyer_prospecting(
            counties=counties,
            months_back=args.months_back,
            min_transactions=args.min_transactions,
        )
        if "error" in result:
            logger.error("Buyer prospecting failed: %s", result["error"])
        else:
            report = result["report"]
            print(f"Buyer report: {result['report_path']}")
            print(f"Found {report.total_investors} investors")
            print(f"CSV: {result.get('csv_path', 'N/A')}")
        return

    if args.mode == "deep-prospect":
        csv_path = args.csv_path if hasattr(args, "csv_path") and args.csv_path else ""
        if not csv_path:
            csvs = sorted(config.OUTPUT_DIR.glob("*.csv"), key=lambda p: p.stat().st_mtime, reverse=True)
            csv_path = str(csvs[0]) if csvs else ""
        if not csv_path:
            print("ERROR: --csv-path required or place CSVs in output/")
            return
        from deep_prospector import run_deep_prospecting
        result = asyncio.run(run_deep_prospecting(
            csv_path=csv_path, depth=args.depth,
            max_records=args.max_notices if hasattr(args, "max_notices") else 0,
        ))
        if "error" in result:
            logger.error("Deep prospecting failed: %s", result["error"])
        else:
            stats = result["stats"]
            print(f"Report: {result['report_path']}")
            print(f"Processed {stats['total']} records at depth {args.depth}")
            print(f"Phones: {stats['phones_found']} | Deceased: {stats['deceased_confirmed']} | DMs: {stats['dms_identified']}")
        return

    if args.mode == "lead-manage":
        from lead_manager import run_lead_management
        csv_path = args.csv_path if hasattr(args, "csv_path") and args.csv_path else ""
        result = run_lead_management(
            action=args.lead_action, csv_path=csv_path,
        )
        if "error" in result:
            logger.error("Lead management failed: %s", result["error"])
        else:
            print(f"STABM report: {result['report_path']}")
            print(f"Total: {result['total']} | Hot: {result['hot']} | Warm: {result['warm']} | Cold: {result['cold']}")
        return

    if args.mode == "setup-sequences":
        from sequence_templates import get_templates, list_templates, preview_sequence
        templates = get_templates(args.seq_folder)
        if args.dry_run:
            print(f"DRY RUN — Would create {len(templates)} sequences in DataSift:")
            for t in templates:
                preview = preview_sequence(t)
                print(f"  [{preview['folder']}] {preview['name']}")
                print(f"    Trigger: {preview['trigger']}")
                print(f"    Actions: {len(preview['actions'])}")
        else:
            print(f"Sequence creation requires Playwright — {len(templates)} templates ready")
            print("Templates defined. DataSift Playwright creation coming in next build.")
            print("\nTemplate list:")
            print(list_templates())
        return

    if args.mode == "niche-sequential":
        from niche_sequential import run_niche_sequential
        result = run_niche_sequential(
            list_name=args.list_name or "",
            channel=args.channel, day=args.day,
            csv_path=args.csv_path if hasattr(args, "csv_path") and args.csv_path else "",
            action=args.ns_action,
        )
        if "error" in result:
            logger.error("Niche sequential failed: %s", result["error"])
        elif "output" in result:
            print(f"Exported: {result['output']}")
            print(f"Channel: {result['channel']}, Day {result['day']}, {result['records']} records")
        elif "presets" in result:
            for p in result["presets"]:
                print(f"  {p['name']}: {p['description']}")
        return

    if args.mode == "playbook":
        from playbook_generator import run_playbook_generator
        result = run_playbook_generator(
            blueprint=args.blueprint, market=args.market,
            team_size=args.team_size,
        )
        print(f"Playbook: {result['playbook_path']}")
        print(f"Blueprint: {result['blueprint'].title()} | Market: {result['market'].title()} | Team: {result['team_size']}")
        return

    # Phone validation mode — separate pipeline
    if args.mode == "phone-validate":
        _run_phone_validate(args)
        return

    if args.mode == "skip-trace":
        _run_skip_trace(args)
        return

    # Manage presets mode — filter preset + sequence management
    if args.mode == "manage-presets":
        _run_manage_presets(args)
        return

    # Manage list mode — enrich/skip-trace an existing DataSift list
    if args.mode == "manage-list":
        _run_manage_list(args)
        return

    # Manage sold properties mode — SiftMap workflow
    if args.mode == "manage-sold":
        _run_manage_sold(args)
        return

    # PDF import mode — separate pipeline
    if args.mode == "pdf-import":
        _run_pdf_import(args)
        return

    # Photo import mode — separate pipeline
    if args.mode == "photo-import":
        _run_photo_import(args)
        return

    # Dropbox watcher mode — polls for new photos
    if args.mode == "dropbox-watch":
        from dropbox_watcher import run_watcher
        run_watcher(
            poll_interval=args.poll_interval,
            delete_after=not getattr(args, "no_delete", False),
            max_polls=args.max_polls,
        )
        return

    # CSV re-import mode — separate pipeline
    if args.mode == "csv-import":
        _run_csv_import(args)
        return

    # Daily obituary pre-probate pipeline
    if args.mode == "daily-obits":
        _run_daily_obits(args)
        return

    # Filter saved searches
    counties = None
    if args.counties and args.counties.lower() != "all":
        counties = [c.strip() for c in args.counties.split(",")]

    types = None
    if args.types and args.types.lower() != "all":
        types = [t.strip() for t in args.types.split(",")]

    searches = _filter_searches(counties, types)
    if not searches:
        logging.error("No saved searches match the given --counties / --types filters")
        sys.exit(1)

    logging.info(
        "Running %d saved searches: %s",
        len(searches),
        ", ".join(s.saved_search_name for s in searches),
    )

    try:
        _run_scrape_pipeline(args, searches)
    except Exception as e:
        logging.exception("Pipeline failed with unhandled error")
        try:
            from slack_notifier import notify_error
            notify_error("Pipeline (top-level)", e, context=f"mode={args.mode}")
        except Exception:
            pass
        sys.exit(1)


def _run_scrape_pipeline(args, searches) -> None:
    """Run the daily/historical scrape → enrich → export → upload pipeline."""
    from datetime import timedelta

    # ── Resolve the since_date shared across all scrapers ────────────
    since_date: str | None = args.since
    if not since_date:
        if args.mode == "daily":
            from scraper import load_last_run_date
            since_date = load_last_run_date()
            if not since_date:
                since_date = (datetime.now() - timedelta(days=7)).strftime("%Y-%m-%d")
                logging.info("No prior run state found — pulling last 7 days (%s)", since_date)
        elif args.mode == "historical":
            since_date = (datetime.now() - timedelta(days=365)).strftime("%Y-%m-%d")

    # ── Partition searches by data source ────────────────────────────
    _acclaim_only = getattr(args, "acclaim_only", False)

    tnpn_searches       = [] if _acclaim_only else [s for s in searches if s.source == "tnpn"]
    oscn_searches        = [] if _acclaim_only else [s for s in searches if s.source == "oscn"]
    oktaxrolls_searches  = [] if _acclaim_only else [s for s in searches if s.source == "oktaxrolls"]
    tulsaworld_searches  = [] if _acclaim_only else [s for s in searches if s.source == "tulsaworld"]
    acclaimed_searches   = [s for s in searches if s.source == "acclaimed"]

    all_notices: list = []
    _td_notices: list = []  # tax delinquent records — written to a separate CSV
    _acclaim_new_instrs: dict = {}  # instrument# → date; saved to cache after CSV write

    # ── TN Public Notice scraper (existing Playwright + CAPTCHA flow) ─
    if tnpn_searches:
        logging.info(
            "Scraping %d TN saved search(es) via tnpublicnotice.com",
            len(tnpn_searches),
        )
        # Egress first: the site refuses notice pages to unapproved IPs (upstream fix).
        from proxy_resolver import describe as describe_proxy, resolve_proxy_url
        proxy_url = None if getattr(args, "no_proxy", False) else resolve_proxy_url()
        logging.info("Egress: %s", "DIRECT (--no-proxy)" if getattr(args, "no_proxy", False)
                     else describe_proxy())
        tn_notices = asyncio.run(scrape_all(
            mode=args.mode, searches=tnpn_searches,
            proxy_url=proxy_url,
            llm_api_key=config.ANTHROPIC_API_KEY or None,
            since_date_override=since_date,
            max_notices=args.max_notices,
        ))
        all_notices.extend(tn_notices)

    # ── Oklahoma OSCN scraper (plain HTTP, no login/CAPTCHA) ─────────
    if oscn_searches:
        from oscn_scraper import scrape_oscn
        logging.info("Scraping %d OSCN search(es) for Tulsa County", len(oscn_searches))
        for search in oscn_searches:
            try:
                ok_notices = scrape_oscn(
                    county=search.county,
                    notice_type=search.notice_type,
                    since_date=since_date or (datetime.now() - timedelta(days=7)).strftime("%Y-%m-%d"),
                )
                all_notices.extend(ok_notices)
            except Exception:
                logging.exception("OSCN scrape failed for %s/%s", search.county, search.notice_type)

    # ── Tulsa County Treasurer tax-delinquent scraper ────────────────
    if oktaxrolls_searches:
        from tulsa_tax_delinquent import scrape_tulsa_tax_delinquent
        logging.info("Scraping Tulsa County tax-delinquent list (2+ years, Real Estate)")
        try:
            max_td = args.max_notices if getattr(args, "max_notices", 0) > 0 else 500
            td_notices = scrape_tulsa_tax_delinquent(
                min_years_delinquent=2,
                min_amount=500.0,
                max_records=max_td,
                force_refresh=getattr(args, "force_tax_refresh", False),
            )
            _td_notices.extend(td_notices)
            logging.info("Tax delinquent: %d records fetched (writing to separate CSV)", len(td_notices))
        except Exception:
            logging.exception("Tax delinquent scrape failed")

    # ── Tulsa World legal notice scraper (Column.us REST API) ────────────
    if tulsaworld_searches:
        from tulsa_world_scraper import scrape_tulsa_world
        logging.info("Scraping Tulsa World legal notices (Column.us API)")
        try:
            tw_notices = scrape_tulsa_world(
                since_date=since_date,
                days_back=30,
            )
            all_notices.extend(tw_notices)
            logging.info("Tulsa World: %d real-estate notices", len(tw_notices))
        except Exception:
            logging.exception("Tulsa World scrape failed")

    # ── Acclaim (Tulsa County Clerk) recorded document scraper ───────────
    if acclaimed_searches and not getattr(args, "skip_acclaim", False):
        if not config.ACCLAIM_EMAIL or not config.ACCLAIM_PASSWORD:
            logging.warning(
                "Acclaim: acclaim_EMAIL / acclaim_PASSWORD not set in .env -- skipping"
            )
        else:
            import json as _json
            import re as _re
            from acclaimed_scraper import scrape_acclaimed

            logging.info("Scraping Tulsa County Clerk (Acclaim) for Lis Pendens + Sheriff Deeds")

            # Acclaim database is verified ~7 days behind real-time.  Use a 14-day
            # floor so each weekly run covers a full week of verified recordings.
            _acclaim_14d = (datetime.now() - timedelta(days=14)).strftime("%Y-%m-%d")
            _acclaim_since = since_date if since_date and since_date < _acclaim_14d else _acclaim_14d

            # Load seen-IDs cache — prevents re-exporting instruments across weekly runs
            _acc_cache_path = config.ACCLAIM_SEEN_IDS_FILE
            _acc_seen: dict = {}
            if _acc_cache_path.exists():
                try:
                    _acc_seen = _json.loads(_acc_cache_path.read_text(encoding="utf-8"))
                except Exception as _e:
                    logging.warning("Acclaim: could not load seen-IDs cache: %s", _e)
            _acc_seen_keys_before: set = set(_acc_seen.keys())

            def _acc_instr(url: str) -> str:
                m = _re.search(r"instrumentNumber=(\d+)", url)
                return m.group(1) if m else ""

            try:
                acc_notices = asyncio.run(scrape_acclaimed(
                    since_date=_acclaim_since,
                    email=config.ACCLAIM_EMAIL,
                    password=config.ACCLAIM_PASSWORD,
                    max_records=args.max_notices if getattr(args, "max_notices", 0) > 0 else 500,
                    seen_ids=_acc_seen,
                    headless=not getattr(args, "headed", False),
                ))

                # All cache-filtered instruments were already skipped inside scrape_acclaimed.
                # Register new instruments for cache persistence, tagging with doc_type.
                for _n in acc_notices:
                    _instr = _acc_instr(_n.source_url)
                    if _instr and _instr not in _acc_seen_keys_before:
                        import re as _re_dt
                        _dt_m = _re_dt.search(r'\|acclaim_doc_type:(\S+)', _n.raw_text or '')
                        _dt_label = _dt_m.group(1) if _dt_m else ""
                        _acclaim_new_instrs[_instr] = (
                            f"{datetime.now().strftime('%Y-%m-%d')}|{_dt_label}"
                            if _dt_label else datetime.now().strftime("%Y-%m-%d")
                        )
                # Also save instruments dropped in OCR phase — _enrich_notices_with_pdf
                # mutated _acc_seen directly with |DROPPED entries so they skip next run.
                for _k, _v in _acc_seen.items():
                    if _k not in _acc_seen_keys_before:
                        _acclaim_new_instrs.setdefault(_k, _v)

                all_notices.extend(acc_notices)
                logging.info("Acclaim: %d new records", len(acc_notices))
            except Exception:
                logging.exception("Acclaim scrape failed")

    notices = all_notices
    logging.info("Total raw notices across all sources: %d", len(notices))

    # Cap total records when --max-notices is set (applies to all sources)
    if getattr(args, "max_notices", 0) > 0 and len(notices) > args.max_notices:
        notices = notices[: args.max_notices]
        logging.info("Truncated to %d notices (--max-notices)", args.max_notices)

    # Handle async probate lookup before pipeline (requires asyncio.run)
    probate_notices = [n for n in notices if n.notice_type == "probate" and n.decedent_name and not n.address]
    if probate_notices:
        try:
            from property_lookup import lookup_decedent_properties
            logging.info("Looking up property addresses for %d probate notices...", len(probate_notices))
            asyncio.run(lookup_decedent_properties(probate_notices))
        except ImportError:
            logging.warning("property_lookup module not found -- skipping property lookup")
        except Exception as e:
            logging.warning("Property lookup failed: %s -- continuing without lookups", e)

    # Tulsa County Assessor address lookup for:
    # 1. OK records with no address at all
    # 2. Acclaim records flagged by OCR (kept without a verified street address from the PDF)
    tulsa_no_addr = [
        n for n in notices
        if n.county == "Tulsa" and n.state == "OK"
        and (not n.address.strip() or getattr(n, "needs_assessor_lookup", False))
    ]
    if tulsa_no_addr:
        try:
            from tulsa_assessor import lookup_addresses_tulsa
            logging.info(
                "Tulsa Assessor: looking up addresses for %d records...", len(tulsa_no_addr)
            )
            found, missed = asyncio.run(lookup_addresses_tulsa(tulsa_no_addr))
            logging.info("Tulsa Assessor: %d found, %d not found", found, missed)
        except Exception as e:
            logging.warning("Tulsa Assessor lookup failed: %s -- continuing", e)

    # Drop OK records that still have no address after all lookup tiers.
    # These are genuine misses (renter, out-of-county property, pre-death transfer)
    # and cannot be mailed or uploaded to DataSift usefully.
    before_drop = len(notices)
    notices = [n for n in notices if not (n.state == "OK" and not n.address.strip())]
    dropped = before_drop - len(notices)
    if dropped:
        logging.info("Removed %d OK records with no address after all lookup tiers", dropped)

    # Run unified enrichment pipeline
    from enrichment_pipeline import PipelineOptions, run_enrichment_pipeline

    opts = PipelineOptions(
        skip_parcel_lookup=True,  # web scrape notices don't have parcel IDs
        skip_vacant_filter=getattr(args, "include_vacant", False),
        skip_commercial_filter=getattr(args, "include_commercial", False),
        skip_entity_filter=getattr(args, "include_entities", False),
        skip_smarty=getattr(args, "skip_smarty", False),
        skip_zillow=getattr(args, "skip_zillow", False),
        skip_tax=getattr(args, "skip_tax", False),
        skip_geocode=getattr(args, "skip_geocode", False),
        skip_obituary=args.skip_obituary,
        skip_ancestry=getattr(args, "skip_ancestry", False),
        skip_entity_research=not getattr(args, "research_entities", False),
        skip_heir_verification=args.skip_heir_verification,
        max_heir_depth=args.max_heir_depth,
        skip_dm_address=args.skip_dm_address,
        tracerfy_tier1=getattr(args, "tracerfy_tier1", False),
        deep_heirs=getattr(args, "deep_heirs", False),
        source_label=f"CLI {args.mode}",
    )
    notices = run_enrichment_pipeline(notices, opts)

    if not notices:
        logging.warning("No notices found")
        # Send Slack ping even on empty runs so operators know the job
        # ran successfully (vs silently dying). Previously sys.exit(0)
        # fired before the Slack block at the bottom of this function.
        if getattr(args, "notify_slack", False):
            try:
                from slack_notifier import send_slack_notification
                send_slack_notification([])
            except Exception:
                logging.exception("Slack notification for empty run failed")
        sys.exit(0)

    # Tracerfy batch skip trace (phones + emails for all records)
    tiers_map: dict = {}
    tracerfy_stats: dict = {}
    if not getattr(args, "skip_tracerfy", False):
        import config as cfg
        if cfg.TRACERFY_API_KEY:
            from tracerfy_skip_tracer import batch_skip_trace
            tracerfy_stats = batch_skip_trace(notices)
            if tracerfy_stats.get("credits_exhausted"):
                logging.error(
                    "TRACERFY OUT OF CREDITS — skip trace disabled for this run. "
                    "Add credits at https://tracerfy.com/billing to resume phone/email lookups."
                )
            logging.info(
                "Tracerfy: %d/%d matched, %d phones, %d emails, $%.2f",
                tracerfy_stats.get("matched", 0), tracerfy_stats.get("submitted", 0),
                tracerfy_stats.get("phones_found", 0), tracerfy_stats.get("emails_found", 0),
                tracerfy_stats.get("cost", 0.0),
            )
            # Trestle scoring deferred to phone-validate post-DataSift step
            # (see feedback-pipeline-order in memory)

    # Notice screenshots retired 2026-08-14 (see archive/notice_screenshots/).

    # Write output
    if args.split:
        paths = write_csv_by_type(notices)
        for p in paths:
            logging.info("Output: %s", p)
    else:
        path = write_csv(notices)
        logging.info("Output: %s", path)

    # ── Persist Acclaim seen-IDs cache (only after successful CSV write) ──
    if _acclaim_new_instrs:
        import json as _json
        _acc_cache_path = config.ACCLAIM_SEEN_IDS_FILE
        try:
            existing: dict = {}
            if _acc_cache_path.exists():
                existing = _json.loads(_acc_cache_path.read_text(encoding="utf-8"))
            existing.update(_acclaim_new_instrs)
            # Prune entries older than 60 days to prevent unbounded growth
            _cutoff = (datetime.now() - timedelta(days=60)).strftime("%Y-%m-%d")
            existing = {k: v for k, v in existing.items() if v >= _cutoff}
            _acc_cache_path.write_text(_json.dumps(existing, indent=2), encoding="utf-8")
            logging.info("Acclaim: seen-IDs cache saved (%d total entries)", len(existing))
        except Exception as _e:
            logging.warning("Acclaim: could not save seen-IDs cache: %s", _e)

    # ── Tax delinquent separate CSV (no Smarty/Zillow — preserve API credits) ──
    if _td_notices:
        try:
            from datetime import datetime as _dt
            _td_filename = f"ok_tax_delinquent_{_dt.now().strftime('%Y-%m-%d_%H%M%S')}.csv"
            _td_path = write_csv(_td_notices, filename=_td_filename)
            logging.info("Tax delinquent output: %s (%d records)", _td_path, len(_td_notices))
        except Exception:
            logging.exception("Tax delinquent CSV write failed")

    # Generate deep-prospecting PDFs for deceased/DM/heir records.
    # Matches the Apify branch behavior so CLI runs get the same reports —
    # includes the Case Summary section added for deceased-owner records.
    dp_candidates = [
        n for n in notices
        if n.owner_deceased == "yes" or n.heir_map_json or n.decision_maker_name
    ]
    if dp_candidates:
        try:
            from report_generator import generate_record_pdf
            report_dir = Path("output/reports")
            generated = 0
            for n in dp_candidates:
                try:
                    pdf_path = generate_record_pdf(
                        n, output_dir=report_dir, phone_tiers=tiers_map,
                    )
                    logging.info("Report generated: %s", pdf_path)
                    generated += 1
                except Exception:
                    logging.exception("PDF generation failed for %s", n.address)
            logging.info(
                "Generated %d/%d deep-prospecting PDFs in %s",
                generated, len(dp_candidates), report_dir,
            )
        except Exception:
            logging.exception("Report generator import failed")

    # Label the DataSift CSV by whichever scraper source(s) actually ran this
    # pass, e.g. "acclaim" for an --acclaim-only run, "tnpn_oscn_acclaim" for
    # a full mixed daily run.
    _active_sources = []
    if tnpn_searches:
        _active_sources.append("tnpn")
    if oscn_searches:
        _active_sources.append("oscn")
    if oktaxrolls_searches:
        _active_sources.append("taxrolls")
    if tulsaworld_searches:
        _active_sources.append("tulsaworld")
    if acclaimed_searches:
        _active_sources.append("acclaim")
    _scrape_source_label = "_".join(_active_sources) or args.mode

    upload_result = _upload_notices_to_datasift(notices, args, source_label=_scrape_source_label)

    # Slack/Discord notification
    if getattr(args, "notify_slack", False):
        from slack_notifier import send_slack_notification

        send_slack_notification(notices, upload_result=upload_result)

    # Audit DataSift for incomplete records (future daily check)
    if getattr(args, "audit_records", False):
        logging.info("--audit-records: Not yet implemented. "
                      "Will check DataSift Incomplete tab via Playwright in a future build.")

    # Persist last_run_date so the next daily run only pulls new records
    if args.mode == "daily":
        from scraper import save_last_run_date
        save_last_run_date()
        logging.info("Run state saved — next daily run will start from today")

    logging.info("Done — %d notices exported", len(notices))


# ── Entry point ───────────────────────────────────────────────────────


if __name__ == "__main__":
    # APIFY_IS_AT_HOME is set only by the Apify platform itself. The old check
    # also fired on APIFY_TOKEN, which lives in .env for consolidate_foreclosures
    # to read past run artifacts, so every local `python src/main.py <mode>`
    # silently ran the Actor instead of the CLI and died on "tn_username and
    # tn_password are required". Set SIFTSTACK_FORCE_ACTOR=1 for `apify run`.
    if os.environ.get("APIFY_IS_AT_HOME") or os.environ.get("SIFTSTACK_FORCE_ACTOR"):
        asyncio.run(actor_main())
    else:
        cli_main()

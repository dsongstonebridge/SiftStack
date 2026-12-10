"""Ancestry.com FREE death-index search (no login, no account, plain HTTP).

Jeff, 2026-12-09: death searches use Ancestry's free search IN ADDITION to
Find a Grave. This is the logged-out search page, not Ty's ancestry_enricher
(All-Access login + Playwright), which this deliberately does not touch.

What a logged-out search shows (verified 2026-12-09 on Darrell Raymond Soward,
d. 2023, Tulsa County): the full name with middle name, the death YEAR and the
county/state (day and month are hidden), and on obituary-index rows the
spouse / parents / children / siblings when Ancestry has them. Sources seen:
the Find a Grave index, the Cemetery and Funeral Home collection and the
Newspapers.com obituary index.

Results come as JSON embedded in the page (window.__PRELOADED_STATE__).
A page without it (e.g. a "Sign up" wall) is reported as "could not run",
never as "no records". An index hit can support a death; an empty result
proves nothing (same reading as the SiftMap obituary check).
"""
from __future__ import annotations

import json
import logging
import re
import urllib.parse

import requests

logger = logging.getLogger(__name__)

SEARCH_URL = "https://www.ancestry.com/search/categories/34/"   # Death, Burial, Cemetery & Obituaries
_UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                     "(KHTML, like Gecko) Chrome/126.0 Safari/537.36"}
_RELATIVE_LABELS = ("Spouse", "Mother", "Father", "Parent", "Parents", "Children", "Child",
                    "Sibling", "Siblings", "Relative", "Relatives")
_STATE_MARK = "window.__PRELOADED_STATE__="


def _clean(text: str) -> str:
    text = re.sub(r"<[^>]+>", "", text or "")
    return re.sub(r"\s+", " ", text).strip()


def _visible(text: str) -> str:
    """Drop Ancestry's placeholders for hidden parts ("dd mm 2023 city, ...")."""
    t = re.sub(r"\b(dd|mm|year|city|location|given name)\b", "", text or "")
    t = re.sub(r"^[\s,]+|[\s,]+$", "", re.sub(r"\s*,\s*", ", ", t))
    return re.sub(r"\s+", " ", t).strip(" ,")


def parse(html: str) -> dict:
    """{'ok': bool, 'reason': str, 'hit_count': int, 'items': [...]} from a results page."""
    i = html.find(_STATE_MARK)
    if i < 0:
        title = re.search(r"<title>(.*?)</title>", html or "", re.S)
        return {"ok": False, "reason": "no results data on the page (title: %r)"
                % (_clean(title.group(1)) if title else ""), "hit_count": 0, "items": []}
    try:
        state, _ = json.JSONDecoder().raw_decode(html[i + len(_STATE_MARK):])
        res = state["results"]["results"]
    except (ValueError, KeyError, TypeError) as e:
        return {"ok": False, "reason": f"results data unreadable: {e}", "hit_count": 0, "items": []}
    items = []
    for it in res.get("items") or []:
        if it.get("recordType") != "record":
            continue
        rec = {"collection": it.get("collectionTitle", ""), "collection_id": it.get("collectionId", ""),
               "record_id": it.get("recordId", ""), "name": "", "birth": "", "death": "",
               "relatives": {}}
        if rec["collection_id"] and rec["record_id"]:
            rec["url"] = ("https://www.ancestry.com/discoveryui-content/view/"
                          f"{rec['record_id']}:{rec['collection_id']}")
        for f in it.get("fields") or []:
            label, text = f.get("label", ""), _clean(f.get("text", ""))
            shown = _visible(text) if f.get("veiled") else text
            if label == "Name" and not rec["name"]:
                rec["name"] = text
            elif label == "Birth" and not rec["birth"]:
                rec["birth"] = shown
            elif label == "Death" and not rec["death"]:
                rec["death"] = shown
            elif label == "Publication" and not rec.get("publication"):
                rec["publication"] = shown      # obituary-index rows: no death field
            elif label in _RELATIVE_LABELS and shown:
                rec["relatives"][label] = shown
        if rec["name"]:
            items.append(rec)
    return {"ok": True, "reason": "", "hit_count": int(res.get("hitCount") or 0), "items": items}


def search(name: str, location: str = "Tulsa, Oklahoma", timeout: int = 30) -> dict:
    """One logged-out search. Never raises; failures come back ok=False."""
    # Ancestry's name param is "<given names>_<surname>"; a suffix is not a surname.
    parts = [p for p in re.findall(r"[A-Za-z'.-]+", name or "")
             if p.rstrip(".").upper() not in {"JR", "SR", "II", "III", "IV"}]
    q = {"name": f"{' '.join(parts[:-1])}_{parts[-1]}" if len(parts) >= 2 else " ".join(parts)}
    if location:
        q["location"] = location
    url = SEARCH_URL + "?" + urllib.parse.urlencode(q)
    try:
        r = requests.get(url, headers=_UA, timeout=timeout)
    except requests.RequestException as e:
        return {"ok": False, "reason": f"request failed: {e}", "hit_count": 0, "items": [], "url": url}
    if r.status_code != 200:
        return {"ok": False, "reason": f"HTTP {r.status_code}", "hit_count": 0, "items": [], "url": url}
    out = parse(r.text)
    out["url"] = url
    return out
